"""
JSON API витрины «Горы книг» (без DRF — только ``JsonResponse``).

Маршруты (см. ``storefront/urls.py``):

    GET  /api/books/           каталог: пагинация, поиск, фильтры, сортировка
    GET  /api/books/<id>/      одна книга
    GET  /api/books/<id>/recommendations/   похожие книги для карточки
    GET  /api/books/recommendations/?ids=   похожие книги для корзины
    GET  /api/categories/      жанры с количеством книг
    GET  /api/authors/         авторы с количеством книг
    GET  /api/conditions/      варианты сохранности с количеством книг
    GET  /api/delivery/fivepost/config/   публичные настройки виджета 5Post
    GET  /api/delivery/fivepost/points/   активные точки 5Post из справочника
    GET  /api/reservations/    список активных броней книг из корзин
    POST /api/reservations/    забронировать книгу на 1 час (заголовок X-Client-Token)
    DELETE /api/reservations/<id>/  снять свою бронь (заголовок X-Client-Token)
    POST /api/orders/          заказ: сумма и остатки считаются на сервере
    POST /api/subscribe/       подписка на письма

Правила из плана (§7): публично только чтение, ``page_size`` ≤ 60, никаких
``SELECT *`` (``only()``), ошибки одним форматом ``{"error", "detail"}``.

Кэширование чтения (слой 2): готовые ответы каталога лежат в ``django.core.cache``
под ключом с отпечатком каталога — число видимых книг + ``max(updated_at)``.
Правка книги в админке или заказ (списание остатка) сдвигают ``updated_at``,
и старые ключи перестают читаться; массовые ``queryset.update()`` проходят мимо
``auto_now``, для них есть предохранитель ``STOREFRONT_CATALOG_CACHE_TTL``.
Сам отпечаток кэшируется на ``STOREFRONT_FINGERPRINT_TTL`` (30 с) и сбрасывается
``Book.save()/delete()`` в своём воркере; Varnish кэширует API 300 с — после
публикации в админке нужен ``ban`` через ``varnishadm``.
У каждого ответа есть ETag: повторный запрос с ``If-None-Match`` получает 304.
"""

import hashlib
import json
import logging
import re
import uuid
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.db.models import Count, Max, Q, Sum
from django.db.models.functions import Trim
from django.http import JsonResponse
from django.utils import timezone
from django.utils.cache import get_conditional_response, patch_cache_control
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from admin_panel import constants
from admin_panel.models import (
    Book, BookReservation, FivePostPoint, Order, OrderItem, Subscription,
)

from .serializers import CONDITION_LABELS, GENRE_LABELS, book_to_dict
from .recommendations import (
    CARD_FIELDS,
    RECOMMEND_LIMIT_DEFAULT,
    clean_ids,
    clean_limit,
    recommend_for_ids,
    rule_signature,
)

logger = logging.getLogger(__name__)

DEFAULT_PAGE_SIZE = getattr(settings, 'STOREFRONT_PAGE_SIZE', 30)
MAX_PAGE_SIZE = getattr(settings, 'STOREFRONT_MAX_PAGE_SIZE', 60)
CACHE_TTL = getattr(settings, 'STOREFRONT_CACHE_TTL', 300)
# Кэш каталога короче справочников: данные меняются заказами (остатки).
CATALOG_CACHE_TTL = getattr(settings, 'STOREFRONT_CATALOG_CACHE_TTL', 300)
# Отпечаток каталога (COUNT + MAX(updated_at)) кэшируется отдельно: сам по себе
# это агрегат по таблице книг, а нужен он на каждом запросе до чтения кэша.
# Book.save()/delete() сбрасывают ключ в своём воркере (LocMem у каждого
# воркера свой), остальные ждут этот TTL; queryset.update() ждёт его целиком.
FINGERPRINT_TTL = getattr(settings, 'STOREFRONT_FINGERPRINT_TTL', 30)
ORDER_RATE_LIMIT = getattr(settings, 'STOREFRONT_ORDER_RATE_LIMIT', 5)
# Рекомендации: набор id корзины задаёт клиент, поэтому ограничиваем частоту,
# чтобы перебором ids нельзя было нагрузить Django и раздуть кэш
RECS_RATE_LIMIT = getattr(settings, 'STOREFRONT_RECS_RATE_LIMIT', 120)
# Бронь книги при добавлении в корзину: живёт ровно 1 час (решение человека
# 2026-12-25). Чужая активная бронь блокирует заказ и рисует «Зарезервирована».
RESERVATION_TTL_SECONDS = getattr(settings, 'STOREFRONT_RESERVATION_TTL', 60 * 60)
RESERVATION_RATE_LIMIT = getattr(settings, 'STOREFRONT_RESERVATION_RATE_LIMIT', 60)
# Сколько активных броней может держать один браузер: защита от скупки
# всего каталога анонимными токенами (у каждого токена своя корзина)
RESERVATION_MAX_PER_TOKEN = getattr(settings, 'STOREFRONT_RESERVATION_MAX_ACTIVE', 30)
# Общий кап активных броней с одного IP: токен клиент придумывает сам,
# а IP сменить в рамках одного подключения нельзя
RESERVATION_MAX_PER_IP = getattr(settings, 'STOREFRONT_RESERVATION_MAX_ACTIVE_PER_IP', 60)
# GET статусов вызывается на каждый focus/возврат вкладки, но всё равно
# ограничиваем частоту и размер выдачи
RESERVATION_STATUS_RATE_LIMIT = getattr(settings, 'STOREFRONT_RESERVATION_STATUS_RATE_LIMIT', 240)
RESERVATION_STATUS_LIMIT = 1000
# Токен браузера: uuid или случайная строка; слишком короткие не принимаем,
# чтобы чужой токен нельзя было угадать перебором
CLIENT_TOKEN_RE = re.compile(r'^[A-Za-z0-9._-]{8,64}$')
RATE_WINDOW = 60
RARE_YEAR_MAX = 1955

# CARD_FIELDS (поля карточки в JSON) живёт в recommendations.py — один
# список и для каталога, и для рекомендаций (импорт выше).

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


def catalog_books():
    """Книги каталога витрины: опубликованы и с ценой.

    Остаток не проверяем: проданная книга (``stock=0``) не исчезает с
    витрины, а показывается с плашкой «Продано» вместо кнопки «Купить»
    (решение человека 2026-12-23). Заказать её всё равно нельзя —
    ``_parse_items`` берёт только книги с ``stock__gt=0``.
    """
    return (
        Book.objects
        .filter(is_published=True, price__gt=0)
        .select_related('category')
    )


def visible_books():
    """Книги, которые можно заказать: опубликованы, есть цена и остаток.

    Каталог, справочники, страница книги и sitemap берут ``catalog_books()``
    (проданные видны), а этот набор — там, где нужна именно доступность
    к покупке.
    """
    return catalog_books().filter(stock__gt=0)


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
    """IP клиента для ограничения частоты запросов.

    X-Real-IP фронтовой nginx перезаписывает адресом настоящего клиента
    (deploy/nginx-ready-varnish.conf.example), поэтому он надёжнее
    X-Forwarded-For: первый элемент XFF клиент может подделать и обойти лимит.
    Если X-Real-IP нет (локальный runserver) — берём последний элемент XFF
    (его дописал прокси) или REMOTE_ADDR.
    """
    real = (request.META.get('HTTP_X_REAL_IP') or '').strip()
    if real:
        return real
    forwarded = request.META.get('HTTP_X_FORWARDED_FOR', '')
    if forwarded:
        return forwarded.split(',')[-1].strip()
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
# Кэш каталога и условные ответы (ETag / 304)
# ──────────────────────────────────────────────

def _catalog_fingerprint():
    """Отпечаток каталога: сколько книг видно и когда последний раз меняли.

    Входит в ключ кэша, поэтому сохранение книги в админке или заказ со
    списанием остатка (там ``save(update_fields=[..., 'updated_at'])``) сразу
    дают новый ключ, а старые записи просто истекают по TTL.

    Сам агрегат лежит в ``cache`` коротким TTL: без этого он выполнялся на
    каждом запросе каталога ещё до чтения кэша ответа. ``Book.save()`` и
    ``Book.delete()`` (admin_panel/models.py) сбрасывают ключ в своём воркере;
    остальные воркеры (LocMem у каждого свой) и массовые ``queryset.update()`` /
    ``QuerySet.delete()`` ждут ``STOREFRONT_FINGERPRINT_TTL`` (предохранитель).
    """
    cached = _cache_get(constants.CATALOG_FINGERPRINT_CACHE_KEY)
    if cached is not None:
        return cached

    # Состав тот же, что у catalog_books(): проданные книги в каталоге есть,
    # поэтому и в отпечаток входят. Сумма остатков нужна для массового
    # списания (queryset.update(stock=0)): оно не двигает auto_now, а COUNT
    # из-за проданных книг больше не меняется — без суммы витрина отдавала бы
    # старый stock из кэша до самого TTL
    row = (
        Book.objects
        .filter(is_published=True, price__gt=0)
        .aggregate(updated=Max('updated_at'), total=Count('id'), stock=Sum('stock'))
    )
    stamp = row['updated'].isoformat() if row['updated'] else 'empty'
    fingerprint = '%s:%s:%s' % (row['total'], stamp, row['stock'] or 0)
    _cache_set(constants.CATALOG_FINGERPRINT_CACHE_KEY, fingerprint, FINGERPRINT_TTL)
    return fingerprint


def _request_digest(request):
    """Короткий хэш query-строки: разные фильтры — разные ключи кэша."""
    raw = request.META.get('QUERY_STRING', '')
    return hashlib.sha1(raw.encode('utf-8')).hexdigest()[:16]


def _response_etag(*parts):
    """Слабый ETag: представление зависит от gzip (GZipMiddleware)."""
    digest = hashlib.sha1('|'.join(parts).encode('utf-8')).hexdigest()[:20]
    return 'W/"' + digest + '"'


def _cache_get(cache_key):
    """Чтение кэша: сбой бэкенда не должен ронять витрину (как и запись)."""
    try:
        return cache.get(cache_key)
    except Exception:  # noqa: BLE001 — любой сбой кэша = просто промах
        logger.warning('кэш каталога: ошибка чтения ключа %s', cache_key, exc_info=True)
        return None


def _cache_set(cache_key, payload, ttl):
    try:
        cache.set(cache_key, payload, ttl)
    except Exception:  # noqa: BLE001 — без кэша витрина работает, лишь медленнее
        logger.warning('кэш каталога: ошибка записи ключа %s', cache_key, exc_info=True)


def _cached_json(request, cache_key, etag, builder, ttl=None):
    """JSON из кэша с ETag; ``None`` — если данных нет (вызывающий отдаст 404).

    Сначала достаём данные (или собираем), и только потом сравниваем ETag:
    иначе ``If-None-Match: *`` вернул бы 304 на несуществующую книгу.
    ``Cache-Control: public, no-cache`` — браузер обязан переспросить, но при
    совпадении ETag получает пустой 304 вместо тела ответа.
    """
    payload = _cache_get(cache_key)
    if payload is None:
        payload = builder()
        if payload is not None:
            _cache_set(cache_key, payload, CATALOG_CACHE_TTL if ttl is None else ttl)
    if payload is None:
        return None

    # Сравнение по RFC 9110: слабый ETag, список тегов и «*» — силами Django
    response = get_conditional_response(request, etag=etag)
    if response is None:
        response = JsonResponse(payload, safe=False)
    response['ETag'] = etag
    patch_cache_control(response, public=True, no_cache=True)
    return response


# ──────────────────────────────────────────────
# Чтение каталога
# ──────────────────────────────────────────────

@require_GET
def books(request):
    fingerprint = _catalog_fingerprint()
    digest = _request_digest(request)
    return _cached_json(
        request,
        cache_key='storefront:books:' + fingerprint + ':' + digest,
        etag=_response_etag(fingerprint, 'books', digest),
        builder=lambda: _catalog_payload(request),
    )


def _catalog_payload(request):
    """Собирает ответ каталога: фильтры, сортировка, пагинация."""
    # Проданные книги тоже отдаём (stock=0) — витрина рисует у них плашку
    # «Продано», поэтому каталог берёт catalog_books(), а не visible_books()
    queryset = catalog_books()

    genre = (request.GET.get('category') or request.GET.get('genre') or '').strip()
    if genre and genre != 'all':
        queryset = queryset.filter(genre=genre)

    # Фильтр по автору: клик по чипу в разделе «Авторы» бургер-меню.
    # Сравниваем обрезанное имя: в базе встречаются авторы с пробелами по краям,
    # а список /api/authors/ отдаёт имена уже без них
    author = (request.GET.get('author') or '').strip()
    if author:
        queryset = queryset.annotate(author_trim=Trim('author')).filter(author_trim=author)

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

    return {
        'count': total,
        'page': page,
        'pages': pages,
        'page_size': page_size,
        'results': [book_to_dict(book) for book in chunk],
    }


@require_GET
def book_detail(request, pk):
    fingerprint = _catalog_fingerprint()
    response = _cached_json(
        request,
        cache_key='storefront:book:' + fingerprint + ':' + str(pk),
        etag=_response_etag(fingerprint, 'book', str(pk)),
        builder=lambda: _book_payload(pk),
    )
    if response is None:
        return error('not_found', 'Книга не найдена или снята с витрины.', status=404)

    return response


def _book_payload(pk):
    # Проданная книга тоже находится (stock=0 в JSON): карточка покажет
    # «Продано» вместо кнопки «Купить»
    book = catalog_books().only(*CARD_FIELDS).filter(pk=pk).first()
    return book_to_dict(book, detailed=True) if book is not None else None


# ──────────────────────────────────────────────
# Рекомендации: похожие книги для карточки и корзины
# ──────────────────────────────────────────────

def _recommendations_limit(request):
    """limit из запроса: 1..15; мусор и выход за границы — как у clean_limit()."""
    return clean_limit(request.GET.get('limit'))


def _recommendations_stamp():
    """База ключей кэша и ETag рекомендаций: отпечаток каталога + правило.

    Правило подбора («Магазин → Рекомендации») поменяли — подпись другая,
    ответы рекомендаций считаются заново, не дожидаясь TTL кэша.
    """
    return _catalog_fingerprint() + ':' + rule_signature()


@require_GET
def book_recommendations(request, pk):
    """Похожие книги для карточки ``/api/books/<pk>/recommendations/``.

    Книги нет на витрине (скрыта, без цены, несуществующая) — 404, как у
    ``/api/books/<pk>/``. Кэш свой на книгу, лимит, каталог и правило подбора.
    """
    if _rate_limited('recs', RECS_RATE_LIMIT, request):
        return error('rate_limited', 'Слишком много запросов рекомендаций. Попробуйте через минуту.', status=429)
    limit = _recommendations_limit(request)
    stamp = _recommendations_stamp()
    response = _cached_json(
        request,
        cache_key=_recommendations_cache_key(pk, stamp, limit),
        etag=_response_etag(stamp, 'recs-book', str(pk), str(limit)),
        builder=lambda: _book_recommendations_payload(pk, limit),
    )
    if response is None:
        return error('not_found', 'Книга не найдена или снята с витрины.', status=404)
    return response


def _recommendations_cache_key(pk, stamp, limit):
    """Ключ django-кэша для карточки книги: общий у API и страницы /book/<id>/."""
    return 'storefront:recs:book:' + stamp + ':' + str(pk) + ':' + str(limit)


def recommendations_payload(pk, limit=RECOMMEND_LIMIT_DEFAULT):
    """Карточки похожих книг для книги: из django-кэша или заново.

    Используется и JSON API, и серверной страницей ``/book/<id>/``, чтобы
    страница книги не делала полный проход по каталогу на каждый рендер.
    ``None`` — книги нет на витрине (API отдаст 404, страница и так 404).
    """
    limit = clean_limit(limit)
    cache_key = _recommendations_cache_key(pk, _recommendations_stamp(), limit)
    payload = _cache_get(cache_key)
    if payload is None:
        payload = _book_recommendations_payload(pk, limit)
        if payload is not None:
            _cache_set(cache_key, payload, CATALOG_CACHE_TTL)
    return payload


def _book_recommendations_payload(pk, limit):
    # Саму книгу ищем в каталоге витрины: снятая с витрины рекомендаций не имеет
    if not catalog_books().filter(pk=pk).exists():
        return None
    items = recommend_for_ids([pk], limit=limit)
    return {
        'book': pk,
        'count': len(items),
        'results': [book_to_dict(book) for book in items],
    }


@require_GET
def cart_recommendations(request):
    """Похожие книги для корзины: ``/api/books/recommendations/?ids=1,2,3``.

    Корзина живёт в браузере (localStorage), поэтому её книги приходят в ids.
    Незнакомые id (книгу сняли с витрины) молча пропускаем: корзина не должна
    ломать блок рекомендаций. Ключ кэша — отпечаток каталога + хэш набора id.
    """
    # clean_ids возвращает отсортированный набор: «1,2» и «2,1» — один и тот
    # же запрос, один ключ кэша, один ETag и одинаковый ответ
    ids = clean_ids(str(request.GET.get('ids') or '').split(','))
    if not ids:
        return error('bad_ids', 'Укажите id книг корзины через запятую.')
    if _rate_limited('recs', RECS_RATE_LIMIT, request):
        return error('rate_limited', 'Слишком много запросов рекомендаций. Попробуйте через минуту.', status=429)
    limit = _recommendations_limit(request)
    digest = hashlib.sha1(','.join(str(pk) for pk in ids).encode('utf-8')).hexdigest()[:16]
    stamp = _recommendations_stamp()
    return _cached_json(
        request,
        cache_key='storefront:recs:cart:' + stamp + ':' + digest + ':' + str(limit),
        etag=_response_etag(stamp, 'recs-cart', digest, str(limit)),
        builder=lambda: _cart_recommendations_payload(ids, limit),
    )


def _cart_recommendations_payload(ids, limit):
    items = recommend_for_ids(ids, limit=limit)
    return {
        'ids': ids,
        'count': len(items),
        'results': [book_to_dict(book) for book in items],
    }


@require_GET
def categories(request):
    """Жанры, которые реально есть на витрине, с количеством книг."""
    fingerprint = _catalog_fingerprint()
    return _cached_json(
        request,
        cache_key='storefront:categories:' + fingerprint,
        etag=_response_etag(fingerprint, 'categories'),
        builder=_categories_payload,
        ttl=CACHE_TTL,
    )


def _categories_payload():
    # Справочник считает те же книги, что и каталог: иначе счётчик у чипа
    # расходился бы с выдачей (проданные в каталоге есть — входят и сюда)
    rows = (
        catalog_books()
        .values('genre')
        .annotate(count=Count('id'))
        .order_by('-count', 'genre')
    )
    return [
        {'code': row['genre'], 'label': GENRE_LABELS.get(row['genre'], row['genre']), 'count': row['count']}
        for row in rows
        if row['genre']
    ]


@require_GET
def authors(request):
    """Авторы, которые реально есть на витрине, с количеством книг."""
    fingerprint = _catalog_fingerprint()
    return _cached_json(
        request,
        cache_key='storefront:authors:' + fingerprint,
        etag=_response_etag(fingerprint, 'authors'),
        builder=_authors_payload,
        ttl=CACHE_TTL,
    )


def _authors_payload():
    # Отдаём весь список: меню показывает топ-30, а строка поиска
    # в разделе «Авторы» ищет по всем авторам витрины (на проде ~660 имён)
    rows = (
        catalog_books()
        .exclude(author='')
        .values('author')
        .annotate(count=Count('id'))
        .order_by('-count', 'author')
    )
    # Имена с пробелами по краям склеиваем с обычным написанием, заглушки
    # («Не указан», «нет автора» и т. п.) в меню не пускаем. Склейка и
    # сортировка в Python: SQLite LOWER() не понимает кириллицу
    merged = {}
    for row in rows:
        name = (row['author'] or '').strip()
        if not name or name.lower() in constants.NO_AUTHOR_VALUES:
            continue
        merged[name] = merged.get(name, 0) + row['count']
    return [
        {'code': name, 'label': name, 'count': count}
        for name, count in sorted(merged.items(), key=lambda item: (-item[1], item[0]))
    ]


@require_GET
def conditions(request):
    """Варианты сохранности, которые реально есть на витрине."""
    fingerprint = _catalog_fingerprint()
    return _cached_json(
        request,
        cache_key='storefront:conditions:' + fingerprint,
        etag=_response_etag(fingerprint, 'conditions'),
        builder=_conditions_payload,
        ttl=CACHE_TTL,
    )


def _conditions_payload():
    rows = (
        catalog_books()
        .values('condition')
        .annotate(count=Count('id'))
        .order_by('-count', 'condition')
    )
    return [
        {
            'code': row['condition'],
            'label': CONDITION_LABELS.get(row['condition'], row['condition']),
            'count': row['count'],
        }
        for row in rows
        if row['condition']
    ]


# ──────────────────────────────────────────────
# Брони книг из корзин (1 час)
# ──────────────────────────────────────────────

def _client_token(request):
    """Токен браузера из заголовка ``X-Client-Token`` (или пустая строка).

    Серверной авторизации на витрине нет, поэтому владельца брони отличаем
    по анонимному идентификатору из localStorage. Некорректный/короткий
    токен считаем отсутствующим.
    """
    raw = (request.META.get('HTTP_X_CLIENT_TOKEN') or '').strip()
    return raw if CLIENT_TOKEN_RE.match(raw) else ''


def _reservation_dict(reservation, token):
    """Бронь → JSON для витрины. Токен владельца наружу не отдаём.

    ``expires_in`` — секунд до конца брони по часам сервера: витрина считает
    срок от него, поэтому расхождение часов браузера и сервера не сокращает
    и не продлевает бронь.
    """
    expires_in = int((reservation.expires_at - timezone.now()).total_seconds())
    return {
        'book_id': reservation.book_id,
        'reserved': True,
        # mine — только для запроса с тем же токеном; остальным false
        'mine': bool(token) and reservation.client_token == token,
        'expires_at': reservation.expires_at.isoformat(),
        'expires_in': max(0, expires_in),
    }


def _no_store_json(data, status=200):
    """JSON броней не кэшируется ни браузером, ни Varnish."""
    response = JsonResponse(data, status=status)
    response['Cache-Control'] = 'no-store'
    return response


def _reservation_error(code, detail, status=400):
    """Ошибка броней тоже без кэша: 409/429 не должны залипать в прокси."""
    return _no_store_json({'error': code, 'detail': detail}, status=status)


@require_http_methods(['GET', 'POST'])
def reservations(request):
    """GET — активные брони, POST — забронировать книгу на 1 час."""
    if request.method == 'POST':
        return _reserve_book(request)
    return _reservations_status(request)


def _reserve_book(request):
    """Забронировать книгу на 1 час. Срок не продлевается: ровно час.

    Книга блокируется ``select_for_update``: параллельные запросы двух
    браузеров не смогут одновременно занять одну книгу. Строка брони
    одна на книгу (book — PK), истёкшую перезаписываем новой бронью.
    Бронь имеет смысл только для единственного экземпляра (stock=1):
    при нескольких копиях остальные могут купить другую, поэтому
    многоэкземплярные лоты не бронируются.
    """
    if _rate_limited('reservation', RESERVATION_RATE_LIMIT, request):
        return _reservation_error(
            'rate_limited', 'Слишком много запросов. Попробуйте через минуту.',
            status=429,
        )
    payload = _json_body(request)
    if payload is None:
        return _reservation_error('bad_json', 'Ожидается JSON-объект.')
    token = _client_token(request)
    if not token:
        return _reservation_error(
            'client_token_required',
            'Не удалось определить браузер для брони. Обновите страницу.',
        )
    try:
        book_id = int(payload.get('book_id'))
    except (TypeError, ValueError):
        return _reservation_error('bad_book', 'Некорректный идентификатор книги.')
    if book_id <= 0:
        return _reservation_error('bad_book', 'Некорректный идентификатор книги.')

    now = timezone.now()
    expires_at = now + timedelta(seconds=RESERVATION_TTL_SECONDS)
    client_ip = _client_ip(request)[:45]
    created = False
    try:
        with transaction.atomic():
            # Бронировать можно только доступную к покупке книгу: проданная
            # (stock=0) и снятая с витрины получают book_unavailable
            book = (
                visible_books().select_related(None).select_for_update()
                .filter(pk=book_id).first()
            )
            if book is None:
                return _reservation_error('book_unavailable', 'Книга недоступна для бронирования.')
            if book.stock > 1:
                # Остальных копий хватает другим покупателям — не блокируем лот
                return _reservation_error(
                    'reservation_single_only',
                    'Бронь доступна только для книги в единственном экземпляре.',
                )
            reservation = (
                BookReservation.objects.select_for_update()
                .filter(book_id=book.pk).first()
            )
            if reservation is not None and reservation.expires_at > now:
                if reservation.client_token != token:
                    return _reservation_error(
                        'book_reserved',
                        'Книга уже зарезервирована другим покупателем.',
                        status=409,
                    )
                # Своя активная бронь: срок не продлеваем, иначе книгу можно
                # держать бесконечно (решение по кодревью 2026-12-25)
                data = _reservation_dict(reservation, token)
            else:
                # Новая бронь или истёкшая строка: проверяем лимиты на браузер и IP
                active_token = BookReservation.objects.filter(
                    client_token=token, expires_at__gt=now,
                ).count()
                active_ip = 0
                if client_ip:
                    active_ip = BookReservation.objects.filter(
                        client_ip=client_ip, expires_at__gt=now,
                    ).count()
                if active_token >= RESERVATION_MAX_PER_TOKEN or active_ip >= RESERVATION_MAX_PER_IP:
                    return _reservation_error(
                        'too_many_reservations',
                        'Слишком много книг в брони. Оформите или уберите часть.',
                        status=409,
                    )
                if reservation is None:
                    reservation = BookReservation.objects.create(
                        book=book, client_token=token, client_ip=client_ip,
                        expires_at=expires_at,
                    )
                else:
                    # Истёкшую строку перезаписываем новым владельцем
                    reservation.client_token = token
                    reservation.client_ip = client_ip
                    reservation.expires_at = expires_at
                    reservation.save(
                        update_fields=['client_token', 'client_ip', 'expires_at'],
                    )
                created = True
                data = _reservation_dict(reservation, token)
    except IntegrityError:
        # Гонка на уровне БД: строку на книгу успел создать другой запрос
        return _reservation_error(
            'book_reserved', 'Книга уже зарезервирована другим покупателем.',
            status=409,
        )
    return _no_store_json(data, status=201 if created else 200)


@require_http_methods(['DELETE'])
def release_reservation(request, book_id):
    """Снять бронь при удалении книги из корзины. Идемпотентно.

    Чужую активную бронь не трогаем (отвечаем 200, но строка остаётся):
    иначе любой мог бы освободить чужую книгу.
    """
    if _rate_limited('reservation_release', RESERVATION_RATE_LIMIT, request):
        return _reservation_error(
            'rate_limited', 'Слишком много запросов. Попробуйте через минуту.',
            status=429,
        )
    token = _client_token(request)
    if not token:
        return _reservation_error(
            'client_token_required',
            'Не удалось определить браузер для снятия брони.',
        )
    now = timezone.now()
    released = False
    with transaction.atomic():
        reservation = (
            BookReservation.objects.select_for_update()
            .filter(book_id=book_id).first()
        )
        if reservation is not None and (
            reservation.client_token == token or reservation.expires_at <= now
        ):
            reservation.delete()
            released = True
    return _no_store_json({'book_id': book_id, 'released': released})


def _reservations_status(request):
    """Все активные брони: витрина рисует по ним плашку «Зарезервирована».

    Отдаём одним запросом (обычно броней единицы), чтобы не зависеть от
    кэша каталога: в /api/books/ статус брони не входит, иначе Varnish
    отдавал бы устаревшую плашку до 5 минут после брони или её истечения.
    Истёкшие строки подчищаем здесь же — отдельной фоновой задачи нет.
    """
    if _rate_limited('reservation_status', RESERVATION_STATUS_RATE_LIMIT, request):
        return _reservation_error(
            'rate_limited', 'Слишком много запросов. Попробуйте через минуту.',
            status=429,
        )
    token = _client_token(request)
    now = timezone.now()
    # Ленивая чистка: бронь истекла — строка больше не нужна
    BookReservation.objects.filter(expires_at__lte=now).delete()
    rows = list(
        BookReservation.objects
        .filter(expires_at__gt=now)
        .only('book_id', 'client_token', 'expires_at')
        .order_by('book_id')[:RESERVATION_STATUS_LIMIT + 1]
    )
    truncated = len(rows) > RESERVATION_STATUS_LIMIT
    if truncated:
        rows = rows[:RESERVATION_STATUS_LIMIT]
    return _no_store_json({
        'results': [_reservation_dict(row, token) for row in rows],
        'truncated': truncated,
    })


# ──────────────────────────────────────────────
# Заказы и подписки
# ──────────────────────────────────────────────

def _parse_items(payload, client_token=''):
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

    # Заказать можно только книгу в наличии: visible_books() фильтрует
    # is_published + stock > 0 + price > 0 (проданная с витрины не исчезла,
    # но заказ с ней отклоняется — book_unavailable).
    # select_for_update нельзя вешать на select_related из catalog_books()
    # (FOR UPDATE не применяется к nullable стороне OUTER JOIN) — снимаем join.
    books_map = {
        book.pk: book
        for book in visible_books().select_related(None).select_for_update()
        .filter(pk__in=wanted.keys())
    }
    missing = [book_id for book_id in wanted if book_id not in books_map]
    if missing:
        return None, error(
            'book_unavailable',
            'Книга недоступна: ' + ', '.join(str(pk) for pk in missing),
        )

    # Активные брони этих книг: чужую бронь купить нельзя. Свою (токен
    # совпал) разрешаем — при оформлении она списывается вместе с остатком.
    now = timezone.now()
    reservations = {
        row.book_id: row
        for row in BookReservation.objects.filter(
            book_id__in=books_map.keys(), expires_at__gt=now,
        )
    }

    items = []
    for book_id, qty in wanted.items():
        book = books_map[book_id]
        reservation = reservations.get(book_id)
        # Бронь блокирует заказ только у однокопийного лота (stock=1):
        # при нескольких экземплярах остальные могут купить другой
        if (reservation is not None and book.stock <= 1
                and reservation.client_token != client_token):
            return None, error(
                'book_reserved',
                '«' + book.title + '» зарезервирована другим покупателем.',
                status=409,
            )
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

    # Токен браузера: по нему проверяем, что книга забронирована этим же
    # покупателем, а не другим. Без токена чужая бронь тоже блокирует заказ.
    client_token = _client_token(request)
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
    # 5Post: способ включается флагом FIVEPOST_ENABLED. Пока он выключен,
    # заказ с delivery=fivepost отклоняется. При включённом флаге точку
    # ищем в локальном справочнике FivePostPoint и сохраняем снимок её полей
    # в заказе (адресу из JSON клиента не доверяем).
    fivepost_point = None
    if delivery == 'fivepost':
        if not getattr(settings, 'FIVEPOST_ENABLED', False):
            return error('delivery_unavailable', 'Доставка 5Post пока недоступна.')
        raw_point_id = str(payload.get('fivepost_point_id') or '').strip()
        if not raw_point_id:
            return error('point_required', 'Выберите пункт выдачи 5Post.')
        try:
            point_uuid = uuid.UUID(raw_point_id)
        except (ValueError, AttributeError):
            return error('point_required', 'Некорректный пункт выдачи 5Post.')
        fivepost_point = FivePostPoint.objects.filter(
            point_id=point_uuid, is_active=True,
        ).first()
        if fivepost_point is None:
            return error('point_unavailable', 'Выбранный пункт выдачи 5Post недоступен.')
    if email:
        try:
            validate_email(email)
        except ValidationError:
            return error('bad_email', 'Некорректный email.')

    with transaction.atomic():
        items, failure = _parse_items(payload, client_token)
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
            # Снимок точки 5Post: серверные данные, не из JSON покупателя
            fivepost_point_id=str(fivepost_point.point_id) if fivepost_point else '',
            fivepost_point_mdm=fivepost_point.mdm_code if fivepost_point else '',
            fivepost_point_name=fivepost_point.name if fivepost_point else '',
            fivepost_point_address=fivepost_point.full_address if fivepost_point else '',
            fivepost_point_city=fivepost_point.city if fivepost_point else '',
            fivepost_point_type=fivepost_point.point_type if fivepost_point else '',
        )
        for book, qty in items:
            OrderItem.objects.create(
                order=order, book=book, title=book.title, price=book.price, qty=qty,
            )
            book.stock = book.stock - qty
            book.save(update_fields=['stock', 'updated_at'])

        # Заказ выкуплен: брони этих книг больше не нужны (истёкшие тоже
        # подчищаем — отдельной фоновой задачи нет)
        BookReservation.objects.filter(
            book_id__in=[book.pk for book, _qty in items],
        ).delete()

        number = order.assign_number()

    logger.info('Заказ витрины %s на %s (%s позиций)', number, total, len(items))
    response_data = {'number': number, 'total': float(total), 'count': len(items)}
    # Для 5Post возвращаем снимок точки, чтобы витрина показала её на экране
    # «Спасибо» без второго запроса к справочнику.
    if fivepost_point is not None:
        response_data['delivery'] = {
            'code': 'fivepost',
            'point': {
                'id': str(fivepost_point.point_id),
                'name': fivepost_point.name,
                'address': fivepost_point.full_address,
                'city': fivepost_point.city,
                'type': fivepost_point.point_type,
            },
        }
        # Номер заказа — clientOrderId для отслеживания на fivepost.ru
        # (план §4.7); витрина показывает ссылку на экране «Спасибо».
        response_data['track'] = order.number
    return JsonResponse(response_data, status=201)


# ──────────────────────────────────────────────
# 5Post: публичная конфигурация и точки выдачи
# ──────────────────────────────────────────────

def _fivepost_point_dict(point):
    """FivePostPoint → JSON для витрины (без служебных полей)."""
    return {
        'id': str(point.point_id),
        'mdm_code': point.mdm_code,
        'name': point.name,
        'partner_name': point.partner_name,
        'type': point.point_type,
        'type_label': constants.FIVEPOST_POINT_TYPE_LABELS.get(
            point.point_type, point.point_type,
        ),
        'full_address': point.full_address,
        'city': point.city,
        'region': point.region,
        'zip_code': point.zip_code,
        'lat': point.lat,
        'lon': point.lon,
        'work_hours': point.work_hours or [],
        'multiplace_delivery_allowed': point.multiplace_delivery_allowed,
    }


@require_GET
def fivepost_config(request):
    """Публичные настройки виджета/формы 5Post для витрины.

    Секретный FIVEPOST_API_KEY сюда НЕ попадает: отдаём только клиентский
    ключ виджета и URL его скрипта, а также общий признак включённости.
    """
    enabled = bool(getattr(settings, 'FIVEPOST_ENABLED', False))
    return JsonResponse({
        'enabled': enabled,
        'widget_api_key': (
            str(getattr(settings, 'FIVEPOST_WIDGET_API_KEY', '') or '')
            if enabled else ''
        ),
        'widget_script_url': (
            str(getattr(settings, 'FIVEPOST_WIDGET_SCRIPT_URL', '') or '')
            if enabled else ''
        ),
        'points_url': '/api/delivery/fivepost/points/',
    })


@require_GET
def fivepost_points(request):
    """Список активных точек 5Post из локального справочника.

    GET /api/delivery/fivepost/points/?city=Сочи&q=...&limit=50
    Нужен как запасной вариант, если виджет 5Post ещё не настроен/не загрузился.
    """
    if not getattr(settings, 'FIVEPOST_ENABLED', False):
        return error(
            'delivery_unavailable', 'Доставка 5Post пока недоступна.', status=404,
        )
    # Публичное чтение справочника ограничиваем по частоте (60 запросов/мин на IP)
    if _rate_limited('fivepost_points', 60, request):
        return error('rate_limited', 'Слишком много запросов. Попробуйте позже.', status=429)
    city = str(request.GET.get('city') or '').strip()[:120]
    query = str(request.GET.get('q') or '').strip()[:100]
    try:
        limit = int(request.GET.get('limit') or 50)
    except (TypeError, ValueError):
        limit = 50
    limit = max(1, min(limit, 50))
    point_fields = (
        'point_id', 'mdm_code', 'name', 'partner_name', 'point_type',
        'full_address', 'city', 'region', 'zip_code', 'lat', 'lon',
        'work_hours', 'multiplace_delivery_allowed',
    )
    points = FivePostPoint.objects.filter(is_active=True).only(*point_fields)
    if city:
        points = points.filter(city__icontains=city)
    if query:
        points = points.filter(
            Q(name__icontains=query)
            | Q(full_address__icontains=query)
            | Q(city__icontains=query)
        )
    total = points.order_by().count()
    rows = points.order_by('city', 'name')[:limit]
    return JsonResponse({
        'count': total,
        'results': [_fivepost_point_dict(point) for point in rows],
    })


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

