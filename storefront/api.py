"""
JSON API витрины «Горы книг» (без DRF — только ``JsonResponse``).

Маршруты (см. ``storefront/urls.py``):

    GET  /api/books/           каталог: пагинация, поиск, фильтры, сортировка
    GET  /api/books/<id>/      одна книга
    GET  /api/categories/      жанры с количеством книг
    GET  /api/conditions/      варианты сохранности с количеством книг
    POST /api/orders/          заказ: сумма и остатки считаются на сервере
    POST /api/subscribe/       подписка на письма

Правила из плана (§7): публично только чтение, ``page_size`` ≤ 60, никаких
``SELECT *`` (``only()``), ошибки одним форматом ``{"error", "detail"}``.
"""

import json
import logging
import re

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import Count, Q
from django.http import JsonResponse
from django.views.decorators.http import require_GET, require_POST

from admin_panel import constants
from admin_panel.models import Book, Order, OrderItem, Subscription

from .serializers import CONDITION_LABELS, GENRE_LABELS, book_to_dict

logger = logging.getLogger(__name__)

DEFAULT_PAGE_SIZE = getattr(settings, 'STOREFRONT_PAGE_SIZE', 24)
MAX_PAGE_SIZE = getattr(settings, 'STOREFRONT_MAX_PAGE_SIZE', 60)
CACHE_TTL = getattr(settings, 'STOREFRONT_CACHE_TTL', 300)
ORDER_RATE_LIMIT = getattr(settings, 'STOREFRONT_ORDER_RATE_LIMIT', 5)
RATE_WINDOW = 60
RARE_YEAR_MAX = 1955

# Поля, которые реально уходят в JSON (никаких SELECT *).
CARD_FIELDS = (
    'id', 'sku', 'title', 'author', 'publication_year', 'publisher', 'pages',
    'cover_type', 'condition', 'genre', 'book_type', 'price', 'old_price',
    'description', 'photos', 'stock', 'category',
)

SORTING = {
    'popular': ('-id',),  # поля popularity в модели нет: «популярные» = новые
    'price': ('price', 'id'),
    'price_desc': ('-price', 'id'),
    'year_asc': ('publication_year', 'id'),
    'year_desc': ('-publication_year', 'id'),
    'new': ('-created_at',),
}

# Значения сортировки, которые присылает витрина (см. knigi/assets/js/api.js).
SORT_ALIASES = {
    'popular': 'popular',
    'price-asc': 'price',
    'price-desc': 'price_desc',
    'year-asc': 'year_asc',
    'year-desc': 'year_desc',
    'new': 'new',
}


def error(code, detail, status=400):
    """Единый формат ошибки: без трейсбеков и без HTML."""
    return JsonResponse({'error': code, 'detail': detail}, status=status)


def visible_books():
    """Книги, которые можно показывать: опубликованы, есть цена и остаток."""
    return (
        Book.objects
        .filter(is_published=True, stock__gt=0, price__gt=0)
        .select_related('category')
    )


def _int_param(request, name, default, minimum=None, maximum=None):
    raw = (request.GET.get(name) or '').strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    if minimum is not None:
        value = max(minimum, value)
    if maximum is not None:
        value = min(maximum, value)
    return value


def _client_ip(request):
    forwarded = request.META.get('HTTP_X_FORWARDED_FOR', '')
    if forwarded:
        return forwarded.split(',')[0].strip()
    return request.META.get('REMOTE_ADDR', '') or 'unknown'


def _rate_limited(scope, limit, request):
    """Простое ограничение частоты на LocMemCache (без Redis)."""
    key = f'storefront:rl:{scope}:{_client_ip(request)}'
    try:
        count = cache.incr(key)
    except ValueError:
        cache.set(key, 1, RATE_WINDOW)
        count = 1
    return count > limit


def _json_body(request):
    try:
        payload = json.loads(request.body.decode('utf-8') or '{}')
    except (ValueError, UnicodeDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def _phone_digits(value):
    return re.sub(r'\D', '', str(value or ''))


# ──────────────────────────────────────────────
# Чтение каталога
# ──────────────────────────────────────────────

@require_GET
def books(request):
    queryset = visible_books()

    genre = (request.GET.get('category') or request.GET.get('genre') or '').strip()
    if genre and genre != 'all':
        queryset = queryset.filter(genre=genre)

    conditions = [part.strip() for part in (request.GET.get('condition') or '').split(',') if part.strip()]
    if conditions:
        queryset = queryset.filter(condition__in=conditions)

    if (request.GET.get('rare') or '') in ('1', 'true', 'yes'):
        queryset = queryset.filter(
            Q(book_type='bookinist')
            | Q(publication_year__isnull=False, publication_year__lte=RARE_YEAR_MAX)
        )

    min_price = _int_param(request, 'min_price', None, minimum=0)
    max_price = _int_param(request, 'max_price', None, minimum=0)
    if min_price is not None:
        queryset = queryset.filter(price__gte=min_price)
    if max_price is not None:
        queryset = queryset.filter(price__lte=max_price)

    query = (request.GET.get('q') or '').strip()
    if query:
        queryset = queryset.filter(
            Q(title__icontains=query)
            | Q(author__icontains=query)
            | Q(publisher__icontains=query)
            | Q(sku__icontains=query)
        )

    sort_key = SORT_ALIASES.get((request.GET.get('sort') or '').strip(), 'popular')
    queryset = queryset.order_by(*SORTING[sort_key], 'pk')

    page_size = _int_param(request, 'page_size', DEFAULT_PAGE_SIZE, minimum=1, maximum=MAX_PAGE_SIZE)
    page = _int_param(request, 'page', 1, minimum=1)

    total = queryset.count()
    pages = max(1, -(-total // page_size))
    offset = (page - 1) * page_size
    chunk = queryset.only(*CARD_FIELDS)[offset:offset + page_size]

    return JsonResponse({
        'count': total,
        'page': page,
        'pages': pages,
        'page_size': page_size,
        'results': [book_to_dict(book) for book in chunk],
    })


@require_GET
def book_detail(request, pk):
    book = visible_books().only(*CARD_FIELDS).filter(pk=pk).first()
    if book is None:
        return error('not_found', 'Книга не найдена или снята с витрины.', status=404)
    return JsonResponse(book_to_dict(book, detailed=True))


@require_GET
def categories(request):
    """Жанры, которые реально есть на витрине, с количеством книг."""
    cache_key = 'storefront:categories'
    cached = cache.get(cache_key)
    if cached is not None:
        return JsonResponse(cached, safe=False)

    rows = (
        visible_books()
        .values('genre')
        .annotate(count=Count('id'))
        .order_by('-count', 'genre')
    )
    data = [
        {'code': row['genre'], 'label': GENRE_LABELS.get(row['genre'], row['genre']), 'count': row['count']}
        for row in rows
        if row['genre']
    ]
    cache.set(cache_key, data, CACHE_TTL)
    return JsonResponse(data, safe=False)


@require_GET
def conditions(request):
    """Варианты сохранности, которые реально есть на витрине."""
    cache_key = 'storefront:conditions'
    cached = cache.get(cache_key)
    if cached is not None:
        return JsonResponse(cached, safe=False)

    rows = (
        visible_books()
        .values('condition')
        .annotate(count=Count('id'))
        .order_by('-count', 'condition')
    )
    data = [
        {
            'code': row['condition'],
            'label': CONDITION_LABELS.get(row['condition'], row['condition']),
            'count': row['count'],
        }
        for row in rows
        if row['condition']
    ]
    cache.set(cache_key, data, CACHE_TTL)
    return JsonResponse(data, safe=False)


# ──────────────────────────────────────────────
# Заказы и подписки
# ──────────────────────────────────────────────

def _parse_items(payload):
    """Корзина из localStorage → [(Book, qty)]; возвращает (items, ошибка)."""
    raw_items = payload.get('items')
    if not isinstance(raw_items, list) or not raw_items:
        return None, error('empty_cart', 'Корзина пуста.')

    wanted = {}
    for raw in raw_items:
        if not isinstance(raw, dict):
            return None, error('bad_items', 'Некорректный формат позиции заказа.')
        try:
            book_id = int(raw.get('id'))
        except (TypeError, ValueError):
            return None, error('bad_items', 'Некорректный идентификатор книги.')
        try:
            qty = int(raw.get('qty') or 1)
        except (TypeError, ValueError):
            qty = 0
        if qty < 1:
            return None, error('bad_items', 'Количество должно быть положительным.')
        wanted[book_id] = wanted.get(book_id, 0) + qty

    if len(wanted) > 50:
        return None, error('too_many_items', 'Слишком много позиций в заказе.')

    # select_for_update нельзя вешать на select_related из visible_books()
    # (FOR UPDATE не применяется к nullable стороне OUTER JOIN) — берём только Book.
    books_map = {
        book.pk: book
        for book in Book.objects.select_for_update().filter(
            pk__in=wanted.keys(), is_published=True, stock__gt=0, price__gt=0,
        )
    }
    missing = [book_id for book_id in wanted if book_id not in books_map]
    if missing:
        return None, error(
            'book_unavailable',
            'Книга недоступна: ' + ', '.join(str(pk) for pk in missing),
        )

    items = []
    for book_id, qty in wanted.items():
        book = books_map[book_id]
        if qty > book.stock:
            return None, error(
                'not_enough_stock',
                '«' + book.title + '»: в наличии ' + str(book.stock) + '.',
            )
        items.append((book, qty))
    return items, None


# ──────────────────────────────────────────────
# Оформление заказа и подписка
# ──────────────────────────────────────────────

@require_POST
def create_order(request):
    if _rate_limited('order', ORDER_RATE_LIMIT, request):
        return error('rate_limited', 'Слишком много заказов подряд. Попробуйте через минуту.', status=429)

    payload = _json_body(request)
    if payload is None:
        return error('bad_json', 'Ожидается JSON-объект.')

    # honeypot: скрытое поле «website» заполняют только боты
    if str(payload.get('website') or '').strip():
        return error('spam', 'Заявка отклонена.')

    name = str(payload.get('name') or '').strip()
    phone = str(payload.get('phone') or '').strip()
    email = str(payload.get('email') or '').strip()
    comment = str(payload.get('comment') or '').strip()[:2000]
    delivery = str(payload.get('delivery') or 'courier').strip()

    if len(name) < 2:
        return error('name_required', 'Укажите имя.')
    if len(_phone_digits(phone)) < 10:
        return error('phone_required', 'Укажите телефон.')
    if delivery not in dict(constants.DELIVERY_CHOICES):
        delivery = 'courier'
    if email:
        try:
            validate_email(email)
        except ValidationError:
            return error('bad_email', 'Некорректный email.')

    with transaction.atomic():
        items, failure = _parse_items(payload)
        if failure is not None:
            return failure

        total = sum((book.price * qty for book, qty in items), start=0)
        order = Order.objects.create(
            customer_name=name,
            phone=phone,
            email=email,
            comment=comment,
            delivery=delivery,
            total=total,
        )
        for book, qty in items:
            OrderItem.objects.create(
                order=order, book=book, title=book.title, price=book.price, qty=qty,
            )
            book.stock = book.stock - qty
            book.save(update_fields=['stock', 'updated_at'])

        number = order.assign_number()

    logger.info('Заказ витрины %s на %s (%s позиций)', number, total, len(items))
    return JsonResponse(
        {'number': number, 'total': float(total), 'count': len(items)},
        status=201,
    )


@require_POST
def subscribe(request):
    if _rate_limited('subscribe', ORDER_RATE_LIMIT * 2, request):
        return error('rate_limited', 'Слишком много заявок подряд. Попробуйте через минуту.', status=429)

    payload = _json_body(request)
    if payload is None:
        return error('bad_json', 'Ожидается JSON-объект.')

    if str(payload.get('website') or '').strip():
        return error('spam', 'Заявка отклонена.')

    email = str(payload.get('email') or '').strip()
    try:
        validate_email(email)
    except ValidationError:
        return error('bad_email', 'Некорректный email.')

    subscription, created = Subscription.objects.get_or_create(email=email.lower())
    return JsonResponse({'email': subscription.email, 'created': created}, status=201)

