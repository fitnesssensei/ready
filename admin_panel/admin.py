import io
import logging
import re
import uuid

from django.conf import settings
from django.contrib import admin, messages
from django.contrib.admin import helpers as admin_helpers
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.core.files.storage import default_storage
from django.db import transaction
from django.db.models import BigIntegerField, Case, Count, F, Q, Value, When
from django.db.models.functions import Cast
from django.http import FileResponse, HttpResponseNotAllowed, JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils.html import format_html

from .models import (
    Book, BookReservation, Category, EksmoBook, ManualBook, Order, OrderItem, OzonBook,
    OzonTemplate, RecommendationRule, Subscription,
)
from . import photo_zip, storage_s3  # фото: облако (S3) и распаковка .zip
from .constants import MAX_BOOK_PHOTOS, MAX_CLOUD_PHOTO_DELETES  # лимиты фото
from .fivepost_service import (
    FivePostError, cancel_shipment, create_shipment,
    fivepost_requires_attention, get_labels_data, sync_statuses, tracking_url,
)
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin  # ← для кастомной админки пользователей
from django.contrib.auth.models import User  # ← стандартная модель пользователя
from .widgets import MultipleImageWidget, TagInputWidget

logger = logging.getLogger(__name__)

EKSMO_SEARCH_LIMIT = 20


def _normalize_isbn(raw: str) -> str:
    return ''.join(c for c in (raw or '') if c.isdigit())


def _is_isbn_query(query: str) -> bool:
    if not query:
        return False
    compact = re.sub(r'[\s\-]', '', query)
    if not compact:
        return False
    digits = sum(c.isdigit() for c in compact)
    return digits >= 4 and digits == len(compact)


def _photo_identity(photo):
    """Чем сравнивать фото при поиске снятых: ключ бакета, иначе строка как есть.

    Одна и та же облачная ссылка может отличаться оформлением (процент-кодирование
    кириллицы), поэтому сравниваем по ключу объекта; локальные пути — как есть.
    Нестроковый мусор в JSON (число, список) не хешируется — сравниваем по repr.
    """
    if not isinstance(photo, str):
        return repr(photo)
    key = storage_s3.object_key_from_photo_url(photo)
    return key if key is not None else photo


# Сколько фото проверяем «кто ещё ссылается» и удаляем за одну пачку:
# OR-цепочка `@>` на сотни условий растёт по времени планирования, а массовое
# удаление книг может дать тысячи фото. Пачка ограничивает и запрос, и память.
CLOUD_PHOTO_BATCH = 200

# Сколько книг удаляем за одну пачку при массовом удалении из списка: фото
# пачки сразу уходят в облако, память не зависит от размера выборки.
DELETE_QUERYSET_CHUNK = 500


def _search_all_books(query: str):
    """
    Универсальный поиск книг по всем источникам (каталог админка + база книг Эксмо).

    Используется при добавлении книги в «Каталог — админка»,
    чтобы пользователь мог найти книгу в любой базе данных.

    Логика поиска:
    - Если запрос похож на ISBN (только цифры и дефисы) → ищем по ISBN
    - Иначе → ищем по артикулу, названию или ISBN (нечёткое сравнение)

    Args:
        query: Строка поиска (артикул, название или ISBN)

    Returns:
        QuerySet с найденными книгами (макс. EKSMO_SEARCH_LIMIT)
    """
    from django.db.models import Q

    # Ищем среди ВСЕХ книг, без фильтрации по source
    qs = Book.objects.all()
    q = query.strip()
    if len(q) < 2:
        return qs.none()

     # --- ISBN-поиск через isbn_digits (с индексом) ---
    digits = ''.join(c for c in q if c.isdigit())
    if len(digits) >= 4:
        if len(digits) in (10, 13):
            # Точное совпадение — моментально через индекс
            exact = qs.filter(isbn_digits=digits)
            if exact.exists():
                return exact
            # Если точное совпадение не дало результатов — падаем ниже,
            # в Python-цикл с normalize_isbn (contains).
            # Это покрывает случаи:
            #   - isbn_digits не заполнен (пустая строка) у старых книг
            #   - ISBN-10 в БД, а пользователь ищет ISBN-13 (и наоборот)
        else:
            # Частичное совпадение — через LIKE (тоже по индексу)
            return qs.filter(isbn_digits__icontains=digits)

    # --- ISBN-поиск ---
    # Если запрос состоит только из цифр и похож на ISBN,
    # нормализуем его и сравниваем с каждым ISBN в базе.
    # Нужен ручной цикл, т.к. в БД ISBN могут храниться с дефисами/пробелами.
    
    if _is_isbn_query(q):
        query_digits = _normalize_isbn(q)
        all_books = list(qs)
        filtered_books = []
    
        for book in all_books:
            if not book.isbn:
                continue
            book_isbn_normalized = _normalize_isbn(book.isbn)
            if query_digits in book_isbn_normalized:
                filtered_books.append(book.pk)
    
        if filtered_books:
            return qs.filter(pk__in=filtered_books)
        return qs.none()

    #--- Текстовый поиск ---
    #Ищем по трём полям: артикул, название, ISBN.
    #icontains — регистронезависимое частичное совпадение.

    return qs.filter(
        Q(sku__icontains=q) |
        Q(title__icontains=q) |
        Q(isbn__icontains=q)
    )


def _book_to_form_dict(book: Book, *, for_manual_template: bool = False) -> dict:
    price = '' if for_manual_template else book.price
    old_price = '' if for_manual_template else (book.old_price or '')
    stock = 1 if for_manual_template else book.stock
    return {
        'title': book.title,
        'author': book.author,
        'author_oblozh': book.author_oblozh,
        'genre': book.genre,
        'target_audience': book.target_audience or '',
        'age_restrictions': book.age_restrictions or '',
        'publisher': book.publisher,
        'series': book.series or '',
        'publication_year': book.publication_year or '',
        'language': book.language,
        'condition': book.condition or '',
        'cover_type': book.cover_type,
        'book_type': book.book_type or 'printed book',  # строка "тип книги"
        'paper_type': book.paper_type or '',  # строка "тип бумаги"
        'hashtags': book.hashtags or '',  # строка "хештеги"
        'pages': book.pages or '',
        'description': book.description,
        'isbn': book.isbn or '',
        'price': price,
        'old_price': old_price,
        'vat_rate': book.vat_rate,
        'stock': stock,
        'weight': book.weight or '',
        'length': book.length or '',
        'width': book.width or '',
        'height': book.height or '',
        'category': book.category_id or '',
        'publication_date': book.publication_date.isoformat() if book.publication_date else '',
        'photos': book.photos or [],
    }

# поле КАТЕГРИЯ
@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ('name', 'ozon_category_id', 'created_at')
    search_fields = ('name', 'ozon_category_id')
    ordering = ('name',)

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        # Показываем только категории с заполненным Ozon ID
        return qs.exclude(ozon_category_id__isnull=True).exclude(ozon_category_id='')

@admin.register(OzonTemplate)
class OzonTemplateAdmin(admin.ModelAdmin):
    """
    Админка для управления шаблонами Ozon.

    Позволяет загружать новые шаблоны Excel из Ozon Seller
    и управлять их активностью.
    """

    # Колонки, отображаемые в списке шаблонов
    list_display = ('name', 'is_active', 'uploaded_at', 'file')

    # Фильтры в боковой панели
    list_filter = ('is_active', 'uploaded_at')

    # Поля для поиска
    search_fields = ('name', 'description')

    # Сортировка: новые шаблоны сверху
    ordering = ('-uploaded_at',)

    # Поля только для чтения (дата загрузки устанавливается автоматически)
    readonly_fields = ('uploaded_at',)

    fieldsets = (
        ('Основная информация', {
            'fields': ('name', 'file', 'description', 'is_active', 'year_from', 'year_to')
        }),
        ('Служебное', {
            'fields': ('uploaded_at',),
            'classes': ('collapse',),  # Свернутая секция по умолчанию
        }),
    )


class PublicationPeriodFilter(admin.SimpleListFilter):
    """
    Фильтр по периоду издания.

    Раньше в ``list_filter`` поле ``publication_year`` стояло напрямую, и Django
    применял AllValuesFieldListFilter: на каждом открытии списка выполнялся
    ``SELECT DISTINCT publication_year`` по всей таблице (~4 с на 726 тыс. строк).

    Периоды не требуют ни одного запроса к БД и удобнее для пользователя.
    """

    title = 'Период издания'
    parameter_name = 'period'

    # (значение, подпись, год от, год до); None — без ограничения с этой стороны
    PERIODS = (
        ('to1950', 'до 1950', None, 1950),
        ('1951-1990', '1951–1990', 1951, 1990),
        ('1991-2010', '1991–2010', 1991, 2010),
        ('from2011', '2011 и позже', 2011, None),
    )

    def lookups(self, request, model_admin):
        return [(value, label) for value, label, _, _ in self.PERIODS]

    def queryset(self, request, queryset):
        for value, _label, year_from, year_to in self.PERIODS:
            if self.value() != value:
                continue
            if year_from is not None:
                queryset = queryset.filter(publication_year__gte=year_from)
            if year_to is not None:
                queryset = queryset.filter(publication_year__lte=year_to)
            return queryset
        return queryset


class TopPublisherFilter(admin.SimpleListFilter):
    """
    Фильтр по издательству — только самые крупные.

    Поле ``publisher`` стояло в ``list_filter`` напрямую, а в базе 82 024
    уникальных издательства. Django на каждой загрузке списка делал
    ``SELECT DISTINCT publisher`` (~4.8 с) и рисовал 82 тыс. ссылок — это 15.4 МБ
    HTML, от которого виснет браузер.

    Здесь показываем TOP_N издательств по числу книг; список кэшируется,
    поэтому сайдбар не делает запросов к БД вообще.
    """

    title = 'Издательство'
    parameter_name = 'pub'

    TOP_N = 50
    CACHE_KEY = 'admin:top_publishers'
    CACHE_TTL = 6 * 60 * 60

    def lookups(self, request, model_admin):
        choices = cache.get(self.CACHE_KEY)
        if choices is None:
            choices = list(
                Book.objects
                .exclude(publisher__isnull=True)
                .exclude(publisher='')
                # order_by() без аргументов сбрасывает Meta.ordering модели
                # (['-created_at']). В этом проекте уже была авария из-за того,
                # что DISTINCT тянул за собой created_at (см. миграцию 0096) —
                # поэтому страхуемся явно.
                .order_by()
                .values_list('publisher')
                .annotate(books_count=Count('id'))
                .order_by('-books_count')[:self.TOP_N]
            )
            cache.set(self.CACHE_KEY, choices, self.CACHE_TTL)
        return [
            (publisher, f'{publisher} ({books_count})')
            for publisher, books_count in choices
        ]

    def queryset(self, request, queryset):
        if self.value():
            return queryset.filter(publisher=self.value())
        return queryset


class CreatedByFilter(admin.SimpleListFilter):
    """
    Фильтр «Кем добавлена» с выбором сразу нескольких пользователей.

    Показывает только тех пользователей, кто реально добавил книги в каталог
    (``source='manual'``), со счётчиками. Список кэшируется, как у
    ``TopPublisherFilter``, поэтому сайдбар не считает агрегат на каждое открытие.

    Мультивыбор: штатный ``SimpleListFilter`` умеет только одно значение — в
    ``__init__`` он делает ``value[-1]``. Поэтому все значения из query-строки
    читаются здесь самостоятельно: Django передаёт в фильтр словарь вида
    ``{'created_by': ['1', '7']}`` (``ChangeList.filter_params =
    dict(request.GET.lists())``), а ссылки сайдбара строит
    ``ChangeList.get_query_string()`` с ``doseq=True``.
    """

    title = 'Кем добавлена'
    parameter_name = 'created_by'

    # Значение для книг без автора: их создал импорт или скрипт, а не человек
    NO_AUTHOR = 'none'

    CACHE_KEY = 'admin:created_by_users'
    CACHE_TTL = 6 * 60 * 60

    def __init__(self, request, params, model, model_admin):
        # Все значения из query-строки (?created_by=1&created_by=7) читаем ДО
        # super(): базовый SimpleListFilter вынимает параметр из params и
        # сохраняет только последнее значение.
        raw_values = params.get(self.parameter_name) or []
        if isinstance(raw_values, str):
            # Страховка на случай, если значение пришло строкой, а не списком
            raw_values = [raw_values]
        # Оставляем только осмысленные значения: «Без автора» или цифровой id.
        # Мусор (?created_by=abc) отбрасываем — иначе он считался бы выбранным и
        # тащился бы в ссылки сайдбара; повторы (1 и 1) при этом схлопываем.
        normalized = (
            str(value) for value in raw_values
            if str(value) == self.NO_AUTHOR or str(value).isdigit()
        )
        self.selected_values = list(dict.fromkeys(normalized))
        super().__init__(request, params, model, model_admin)

    def lookups(self, request, model_admin):
        """Список «значение → подпись»; считается один раз и кладётся в кэш."""
        lookups = cache.get(self.CACHE_KEY)
        if lookups is None:
            lookups = self._build_lookups()
            cache.set(self.CACHE_KEY, lookups, self.CACHE_TTL)
        return lookups

    @classmethod
    def build_lookups(cls, rows, no_author_count):
        """
        Собирает «значение → подпись» для сайдбара.

        Чистая функция без запросов к БД: строки агрегата и количество книг без
        автора передаются снаружи, поэтому подписи легко покрыть тестами.
        """
        lookups = []
        for user_id, username, books_count in rows:
            # Имя может быть пустым — подставляем id, чтобы пункт не терялся
            label = username or f'Пользователь #{user_id}'
            lookups.append((str(user_id), f'{label} ({books_count})'))
        # Отдельный пункт для книг без автора — их добавил импорт или скрипт
        if no_author_count:
            lookups.append((cls.NO_AUTHOR, f'Без автора ({no_author_count})'))
        return lookups

    def _build_lookups(self):
        """Два запроса: авторы книг каталога и счётчик книг без автора."""
        # order_by() без аргументов сбрасывает Meta.ordering (['-created_at']):
        # иначе created_at попадёт в GROUP BY — в проекте из-за этого уже была
        # авария (см. миграцию 0096), поэтому страхуемся явно.
        rows = (
            Book.objects
            .filter(source=Book.SOURCE_MANUAL, created_by__isnull=False)
            .order_by()
            .values_list('created_by_id', 'created_by__username')
            .annotate(books_count=Count('id'))
            .order_by('-books_count', 'created_by__username')
        )
        no_author_count = Book.objects.filter(
            source=Book.SOURCE_MANUAL, created_by__isnull=True,
        ).count()
        return self.build_lookups(rows, no_author_count)

    def queryset(self, request, queryset):
        """Отбор по выбранным пользователям: можно отметить нескольких сразу."""
        if not self.selected_values:
            return queryset

        # Значения нормализованы в __init__: либо «Без автора», либо цифровой id,
        # поэтому хотя бы одно условие здесь появится всегда.
        user_ids = [
            int(value) for value in self.selected_values
            if value != self.NO_AUTHOR
        ]
        condition = Q(created_by_id__in=user_ids) if user_ids else Q()
        if self.NO_AUTHOR in self.selected_values:
            # Книги, созданные импортом/скриптом: автора у них нет
            condition |= Q(created_by__isnull=True)
        return queryset.filter(condition)

    def choices(self, changelist):
        """
        Ссылки в сайдбаре: клик по пользователю добавляет его к выбранным,
        повторный клик — убирает; «Все» сбрасывает фильтр целиком.
        """
        selected = self.selected_values
        # «Все» активно, когда не выбрано ни одного пользователя
        yield {
            'selected': not selected,
            'query_string': changelist.get_query_string(
                remove=[self.parameter_name],
            ),
            'display': 'Все',
        }
        for lookup, title in self.lookup_choices:
            value = str(lookup)
            is_selected = value in selected
            # Остальные выбранные значения сохраняем, чтобы клик не сбрасывал их
            others = [item for item in selected if item != value]
            if is_selected:
                # Сняли последнее выбранное значение — вернётся состояние «Все»
                new_values = others or None
            else:
                new_values = [*others, value]
            yield {
                'selected': is_selected,
                'query_string': changelist.get_query_string(
                    {self.parameter_name: new_values},
                    remove=[self.parameter_name],
                ),
                'display': title,
            }


class BaseBookAdmin(admin.ModelAdmin):
    """
    Базовый класс админки для книг.

    Содержит общую конфигурацию для ManualBook и EksmoBook.
    Включает настройки отображения, фильтры, поиск и действия экспорта.
    """

    change_form_template = 'admin_panel/change_form.html'

    # Действия, доступные для выбранных книг
    actions = ['export_selected_to_ozon', 'publish_selected', 'unpublish_selected']  # 'export_selected_to_excel',  удалил экспорт в ЭКСЕЛЬ
    
    # добавил - автокомплит для категории
    autocomplete_fields = ['category']  # добавил - автокомплит для категории

    list_display = ( 
        'sku', 'author', 'author_oblozh', 'title', 'publisher', 'publication_year', 'series', 'pages', 'isbn', 'isbn_2',  # 'description',
        'category', 'book_type', 'condition', 'genre', 'cover_type', 'paper_type', 'language', 'translator', 'illustrator',
        'target_audience', 'age_restrictions', 'is_adult', 'price', 'old_price', 'vat_rate', 'stock', 'is_published',  # 'tnved_code',
        'hashtags', 'display_dimensions', 'created_at',
    )
    # В боковой панели оставлен только фильтр «Период издания» (задача: убрать
    # стандартные фильтры и фильтр издательств из сайдбара).
    # Стандартные фильтры Django ('category', 'genre', 'language', 'book_type')
    # и TopPublisherFilter больше не показываются. Сами классы фильтров остаются:
    # TopPublisherFilter используется в deploy/measure_admin.py.
    list_filter = (
        PublicationPeriodFilter,
    )
    search_fields = (
        'sku', 'title', 'author', 'author_oblozh', 'illustrator', 'translator', 'genre',
        'publisher', 'series', 'language', 'isbn', 'isbn_2', 'isbn_digits', 'hashtags',  # добавил хештеги
    )
    ordering = ('-created_at',)
    show_full_result_count = False 
    readonly_fields = ('source', 'created_at', 'updated_at')

    fieldsets = (
        ('Основная информация', {
            'fields': (
                'sku', 'author', 'author_oblozh', 'title', 'publisher', 'publication_year', 'series', 'pages', 'isbn', 'isbn_2', 'description',
                'category', 'book_type', 'condition', 'genre', 'cover_type', 'paper_type', 'language', 'translator', 'illustrator', 
                'target_audience', 'age_restrictions', 'is_adult', 'price', 'old_price', 'vat_rate', 'stock', 'is_published', 'tnved_code',
                'weight', 'length', 'width', 'height', 'hashtags', 'photos',
                
            )
        }),
        #('Коммерческая информация', {
        #    'fields': ()
        #}),
        #('Логистика', {
        #    'fields': ()
        #}),
        ('Служебное', {
            'fields': ('source', 'publication_date', 'created_at', 'updated_at'),
            'classes': ('collapse',),
        }),
    )

    @admin.display(description='Размер (мм)', ordering='width')
    def display_dimensions(self, obj):
        parts = []
        if obj.width and obj.length:
            parts.append(f'{obj.width:.1f}×{obj.length:.1f}')
        elif obj.width:
            parts.append(f'{obj.width:.1f}')
        elif obj.length:
            parts.append(f'{obj.length:.1f}')
        if obj.height:
            parts.append(f'×{obj.height:.1f}' if parts else f'{obj.height:.1f}')
        return ' '.join(parts) if parts else '—'

    def formfield_for_dbfield(self, db_field, **kwargs):
        if db_field.name == 'photos':
            kwargs['widget'] = MultipleImageWidget()
            kwargs['required'] = False
        if db_field.name in ('author', 'publisher'):
            kwargs['widget'] = TagInputWidget()
        return super().formfield_for_dbfield(db_field, **kwargs)

    def save_model(self, request, obj, form, change):
        existing_photos = form.cleaned_data.get('photos') or []
        if not isinstance(existing_photos, list):
            existing_photos = []

        # Старый список нужен, чтобы после сохранения найти фото, снятые в форме:
        # из БД они уходят, а файл в бакете сам не исчезает.
        old_photos = []
        if change and obj.pk:
            old_photos = list(
                Book.objects.filter(pk=obj.pk).values_list('photos', flat=True).first() or []
            )

        # Новые файлы сохраняем ПОСЛЕ super().save_model(): папка в облаке
        # строится по pk/sku, а у новой книги pk появляется только после записи.
        # Здесь фиксируем только уже существующие пути, чтобы не потерять их.
        obj.photos = existing_photos

        # Автоопределение категории по году издания
        if obj.publication_year:
            if obj.publication_year <= 2010:
                cat_name = 'Букинистическое издание'
                cat_ozon_id = 'auto_bukinist'
            else:
                cat_name = 'Современные печатные издания'
                cat_ozon_id = 'auto_modern'
            category, _ = Category.objects.get_or_create(
                name=cat_name,
                defaults={'ozon_category_id': cat_ozon_id}
            )
            obj.category = category

        self._set_source(obj)
        super().save_model(request, obj, form, change)

        files = request.FILES.getlist('photos') if 'photos' in request.FILES else []
        # Лимит MAX_BOOK_PHOTOS проверяем ДО загрузки: иначе «лишние» файлы улетят
        # в облако и останутся там мусором, так и не попав в карточку.
        # Лимит передаём числом, а не срезом files: из .zip картинок больше, чем файлов.
        free_slots = max(0, MAX_BOOK_PHOTOS - len(existing_photos))
        new_photo_paths = self._save_uploaded_photos(request, obj, files, free_slots)
        if new_photo_paths:
            # Второй write только когда фото реально добавлены.
            final_photos = (existing_photos + new_photo_paths)[:MAX_BOOK_PHOTOS]
            obj.photos = final_photos
            obj.save(update_fields=['photos'])
        else:
            # Без новых файлов в БД остаётся ровно `existing_photos` (без обрезки),
            # поэтому и снятые считаем относительно него, а не относительно
            # гипотетического `[:MAX_BOOK_PHOTOS]`.
            final_photos = existing_photos

        # Снятые в форме фото: в БД их уже нет — убираем из бакета после коммита
        # (при откате транзакции файлы должны остаться на месте).
        kept = {_photo_identity(photo) for photo in final_photos}
        removed_photos = [
            photo for photo in old_photos if _photo_identity(photo) not in kept
        ]
        if removed_photos:
            transaction.on_commit(
                lambda: self._delete_cloud_photos(request, removed_photos)
            )

    def _save_uploaded_photos(self, request, obj, files, limit=None):
        """Сохраняет загруженные фото: сначала в Object Storage, при ошибке — локально.

        Книга к этому моменту уже сохранена (есть pk), поэтому недоступность
        облака не ломает сохранение: файл пишется в media/, а администратор
        получает предупреждение.

        Формат проверяется здесь, до облака и до локального fallback: иначе
        `.zip`/`.bmp` облако отвергает (`PhotoStorageError`), а локальный путь
        молча сохраняет файл и кладёт его в `Book.photos` (так на проде
        у книги 729922 появился `.zip`).

        `.zip` с фотографиями распаковывается (`photo_zip.extract_images`):
        в облако и в media/ уходят отдельные картинки, сам архив не сохраняется.
        `limit` — сколько фото ещё влезет в книгу (MAX_BOOK_PHOTOS минус уже
        занятые слоты); лишние не грузим и предупреждаем, сколько отбросили.
        """
        if limit is None:
            limit = MAX_BOOK_PHOTOS

        # Сначала разворачиваем архивы: .zip — это один файл формы, но много фото.
        uploads = []
        for uploaded_file in files:
            if not uploaded_file:
                continue
            name = uploaded_file.name or ''
            if not photo_zip.is_zip(name):
                uploads.append(uploaded_file)
                continue
            try:
                images, skipped = photo_zip.extract_images(uploaded_file)
            except photo_zip.ZipPhotoError as exc:
                messages.warning(request, f'Архив «{name}» не распакован: {exc}.')
                continue
            if skipped:
                messages.warning(
                    request,
                    f'В архиве «{name}» пропущено файлов не-изображений: {skipped}.',
                )
            uploads.extend(images)

        if len(uploads) > limit:
            if limit:
                messages.warning(
                    request,
                    f'Фото больше лимита: сохранены первые {limit} из {len(uploads)} — '
                    f'в книге не больше {MAX_BOOK_PHOTOS} фото.',
                )
            else:
                messages.warning(
                    request,
                    f'Фото не загружены: в книге уже {MAX_BOOK_PHOTOS} фото (лимит).',
                )
            uploads = uploads[:limit]

        saved_paths = []
        allowed = ', '.join(sorted(storage_s3.ALLOWED_EXTENSIONS))
        for uploaded_file in uploads:
            name = uploaded_file.name or ''
            ext = name.rsplit('.', 1)[-1].lower() if '.' in name else ''
            if ext not in storage_s3.ALLOWED_EXTENSIONS:
                messages.warning(
                    request,
                    f'Фото «{name}» не сохранено: поддерживаются только {allowed}.',
                )
                continue

            # Основной путь: облако. Ссылка https откроется без авторизации,
            # именно её ждёт Ozon.
            if storage_s3.is_enabled():
                try:
                    photo_url = storage_s3.upload_book_photo(uploaded_file, obj)
                except storage_s3.PhotoStorageError:
                    # Подробности уже в логе storage_s3, здесь — только для пользователя.
                    messages.warning(
                        request,
                        f'Фото «{uploaded_file.name}» сохранено локально: '
                        'Яндекс Облако недоступно.',
                    )
                else:
                    saved_paths.append(photo_url)
                    self._save_photo_thumb(request, uploaded_file, photo_url)
                    continue

            # Запасной путь (и режим PHOTO_S3_ENABLED=False): локальное media/.
            unique_name = f'{uuid.uuid4()}.{ext}'
            saved_path = default_storage.save(f'book_photos/{unique_name}', uploaded_file)
            saved_paths.append(saved_path)
            logger.debug('Saved book photo locally: %s', saved_path)

        return saved_paths

    def _save_photo_thumb(self, request, uploaded_file, photo_url):
        """Превью WebP рядом с только что залитым оригиналом (шаг 2 плана веса).

        Витрина берёт превью из поля `thumbs` API; пока его нет, карточка
        грузит оригинал. Поэтому ошибка превью не должна ломать сохранение
        книги: только предупреждение администратору и запись в лог.
        """
        try:
            uploaded_file.seek(0)
            storage_s3.upload_book_thumb(photo_url, uploaded_file.read())
        except (storage_s3.PhotoStorageError, OSError, ValueError) as exc:
            logger.warning('Превью для %s не сделано: %s', photo_url, exc)
            messages.warning(
                request,
                f'Фото «{uploaded_file.name}» сохранено, но превью не сделано — '
                'на витрине будет оригинал.',
            )

    def _photos_referenced_elsewhere(self, photos):
        """Идентичности `photos`, на которые ещё ссылается хоть одна книга.

        `photos` — JSONB без отдельной таблицы ссылок, поэтому условия `@>`
        собираются в один запрос (`Q(...) | Q(...)`): в цикле по фото был бы
        отдельный запрос на каждое. Для облачной ссылки проверяем и исходную
        строку, и канонический вид (`build_public_url`): одна и та же ссылка
        может лежать в разном процент-кодировании. `order_by()` убирает
        сортировку из Meta — она тут лишняя.
        """
        query = Q()
        base = (settings.YC_S3_PUBLIC_BASE_URL or '').rstrip('/')
        for photo in photos:
            variants = {photo}
            key = storage_s3.object_key_from_photo_url(photo)
            if key:
                # Сырой (некодированный) вид и канонический из build_public_url:
                # одна и та же ссылка может лежать в разном процент-кодировании.
                if base:
                    variants.add(f'{base}/{key}')
                try:
                    variants.add(storage_s3.build_public_url(key))
                except storage_s3.PhotoStorageError:
                    pass
            for variant in variants:
                query |= Q(photos__contains=[variant])

        referenced = set()
        rows = (
            Book.objects.filter(query)
            .order_by()
            .values_list('photos', flat=True)
            .iterator(chunk_size=1000)
        )
        for book_photos in rows:
            for photo in (book_photos or []):
                if isinstance(photo, str):
                    referenced.add(_photo_identity(photo))
        return referenced

    def _delete_cloud_photos(self, request, photos):
        """Удаляет из облака фото книги, на которые больше нет ссылок в БД.

        Вызывается после сохранения (снятые в форме фото) и после удаления книги.
        Один и тот же файл может числиться у другой книги (копия записи,
        перенос с исходными именами) — такие объекты не трогаем.

        Работаем пачками по CLOUD_PHOTO_BATCH фото: на пачку — один запрос
        «кто ещё ссылается» (быстрый благодаря GIN-индексу `book_photos_gin`)
        и один `delete_objects`, но не больше MAX_CLOUD_PHOTO_DELETES за всю
        операцию: массовое удаление книг не должно висеть на S3.

        Ошибки БД и облака не должны ломать сохранение/удаление: администратор
        видит предупреждение, подробности — в логе.
        """
        photos = list(dict.fromkeys(p for p in photos if isinstance(p, str)))
        if not photos or not storage_s3.is_enabled():
            return

        failed, skipped = [], []
        budget = MAX_CLOUD_PHOTO_DELETES
        for start in range(0, len(photos), CLOUD_PHOTO_BATCH):
            chunk = photos[start:start + CLOUD_PHOTO_BATCH]
            if budget <= 0:
                skipped.extend(chunk)
                continue
            try:
                still_used = self._photos_referenced_elsewhere(chunk)
            except Exception:  # noqa: BLE001 — уборка в облаке не важнее книги
                logger.exception('Не удалось проверить ссылки на фото: %s', chunk)
                failed.extend(chunk)
                continue

            candidates = [
                photo for photo in chunk if _photo_identity(photo) not in still_used
            ]
            if len(candidates) > budget:
                skipped.extend(candidates[budget:])
                candidates = candidates[:budget]
            if not candidates:
                continue
            budget -= len(candidates)

            try:
                _, chunk_failed = storage_s3.delete_book_photos(candidates)
            except Exception:  # noqa: BLE001 — уборка в облаке не важнее книги
                logger.exception('Не удалось удалить фото из облака: %s', candidates)
                chunk_failed = candidates
            failed.extend(chunk_failed)

        if failed:
            messages.warning(
                request,
                f'Не удалось удалить из облака фото ({len(failed)} шт.) — '
                'подробности в логе.',
            )
        if skipped:
            # Ключи в лог: иначе брошенные в бакете файлы потом нечем найти.
            # Хвост списка не печатаем — на массовом удалении это тысячи строк.
            logger.warning(
                'Фото не проверялись/не удалялись (лимит %d за операцию), %d шт. '
                'Первые: %s%s',
                MAX_CLOUD_PHOTO_DELETES, len(skipped), skipped[:10],
                f' и ещё {len(skipped) - 10}' if len(skipped) > 10 else '',
            )
            messages.warning(
                request,
                f'Ещё {len(skipped)} фото не проверялись: за одну операцию '
                f'удаляется не больше {MAX_CLOUD_PHOTO_DELETES}.',
            )

    def delete_model(self, request, obj):
        """Удаление одной книги: после коммита чистим её фото в бакете."""
        photos = list(obj.photos or [])
        super().delete_model(request, obj)
        if photos:
            transaction.on_commit(lambda: self._delete_cloud_photos(request, photos))

    def delete_queryset(self, request, queryset):
        """Массовое удаление из списка: чистим фото всех удалённых книг.

        Удаляем пачками по DELETE_QUERYSET_CHUNK книг: фото пачки сразу уходят
        в облако после её коммита, поэтому память и запросы не растут с размером
        выборки («выбрать все» — это могут быть тысячи книг). `order_by()`
        убирает сортировку из Meta — на массовой выборке она лишняя.
        """
        pks = list(queryset.order_by().values_list('pk', flat=True))
        for start in range(0, len(pks), DELETE_QUERYSET_CHUNK):
            chunk_pks = pks[start:start + DELETE_QUERYSET_CHUNK]
            chunk = Book.objects.filter(pk__in=chunk_pks)
            photos = []
            for book_photos in chunk.order_by().values_list('photos', flat=True):
                photos.extend(p for p in (book_photos or []) if isinstance(p, str))
            chunk.delete()
            if photos:
                # photos фиксируем в default-аргументе: лямбда создаётся в цикле.
                transaction.on_commit(
                    lambda photos=photos: self._delete_cloud_photos(request, photos)
                )

    def _set_source(self, obj):
        raise NotImplementedError

    #def export_selected_to_excel(self, request, queryset):
        """
        Action для экспорта выбранных книг в Excel.

        Создает стандартный Excel файл со всеми данными книг:
        - 25 колонок с полной информацией
        - Форматированные заголовки
        - Автоматическая ширина колонок
        """
        #from .views import export_books_to_excel
        #request.excel_export_queryset = queryset
        #return export_books_to_excel(request)

    #export_selected_to_excel.short_description = "Экспортировать выбранные в Excel"

    def export_selected_to_ozon(self, request, queryset):
        """
        Action для экспорта выбранных книг в шаблон(ы) Ozon.

        Использует активные шаблоны из модели OzonTemplate:
        - Распределяет книги по шаблонам согласно year_from/year_to
        - Заполняет каждый шаблон данными подходящих книг
        - Автоматически преобразует единицы измерения (кг→г, см→мм)
        - При 1 шаблоне возвращает .xlsx; при >=2 — ZIP-архив
        """
        from .views import export_books_to_ozon_template
        request.ozon_export_queryset = queryset
        return export_books_to_ozon_template(request)

    export_selected_to_ozon.short_description = "Экспортировать выбранные в шаблон Ozon"

    @admin.action(description="Показать на витрине «Горы книг»")
    def publish_selected(self, request, queryset):
        """Ставит флаг is_published: книга попадает в каталог /api/books/.

        Остаток не проверяем осознанно: проданные книги (stock=0) тоже
        попадают в каталог, но витрина показывает у них плашку «Продано»
        вместо кнопки «Купить» (решение человека 2026-12-23).
        """
        updated = queryset.update(is_published=True)
        self.message_user(request, f'На витрину добавлено книг: {updated}')

    @admin.action(description="Убрать с витрины «Горы книг»")
    def unpublish_selected(self, request, queryset):
        updated = queryset.update(is_published=False)
        self.message_user(request, f'Убрано с витрины книг: {updated}')

    # def export_selected_ozon(self, request, queryset):
    #     from .views import export_ozon_yml
    #     request.ozon_export_queryset = queryset
    #     return export_ozon_yml(request)

    # export_selected_ozon.short_description = "Экспортировать выбранные в Ozon YML"


@admin.register(Book)
class BookRedirectAdmin(admin.ModelAdmin):
    """Старые ссылки /admin/admin_panel/book/ → каталоги manual/eksmo."""

    def has_module_permission(self, request):
        return False

    def changelist_view(self, request, extra_context=None):
        return redirect('admin:admin_panel_manualbook_changelist')

    def add_view(self, request, form_url='', extra_context=None):
        return redirect('admin:admin_panel_manualbook_add')

    def change_view(self, request, object_id, form_url='', extra_context=None):
        book = Book.objects.filter(pk=object_id).only('source').first()
        if not book:
            return redirect('admin:admin_panel_manualbook_changelist')
        # object_id передаём позиционно: redirect(to, *args) иначе уходит в
        # reverse как kwargs и падает с NoReverseMatch.
        if book.source == Book.SOURCE_OZON:
            return redirect('admin:admin_panel_ozonbook_change', object_id)
        if book.source == Book.SOURCE_EKSMO:
            return redirect('admin:admin_panel_eksmobook_change', object_id)
        return redirect('admin:admin_panel_manualbook_change', object_id)

    def delete_view(self, request, object_id, extra_context=None):
        book = Book.objects.filter(pk=object_id).only('source').first()
        if not book:
            return redirect('admin:admin_panel_manualbook_changelist')
        if book.source == Book.SOURCE_OZON:
            return redirect('admin:admin_panel_ozonbook_delete', object_id)
        if book.source == Book.SOURCE_EKSMO:
            return redirect('admin:admin_panel_eksmobook_delete', object_id)
        return redirect('admin:admin_panel_manualbook_delete', object_id)


@admin.register(ManualBook)
class ManualBookAdmin(BaseBookAdmin):
    change_form_template = 'admin_panel/manualbook_change_form.html'
    change_list_template = 'admin_panel/change_list.html'

    # Фильтры «Каталог — админки»: общие из BaseBookAdmin («Период издания»)
    # плюс свой фильтр по автору записи — «Кем добавлена» (с мультивыбором).
    list_filter = (*BaseBookAdmin.list_filter, CreatedByFilter)

    # Флаг витрины (is_published) — последним полем, сразу под «Фотографиями»
    # (задача 18.12.2026): выше он стоял между «Остатком» и «Кодом ТН ВЭД»
    # и при заполнении карточки его проскакивали. Остальной порядок как в
    # BaseBookAdmin; в «Базе книг» (EksmoBookAdmin) порядок не меняли.
    fieldsets = (
        ('Основная информация', {
            'fields': (
                'sku', 'author', 'author_oblozh', 'title', 'publisher', 'publication_year', 'series', 'pages', 'isbn', 'isbn_2', 'description',
                'category', 'book_type', 'condition', 'genre', 'cover_type', 'paper_type', 'language', 'translator', 'illustrator',
                'target_audience', 'age_restrictions', 'is_adult', 'price', 'old_price', 'vat_rate', 'stock', 'tnved_code',
                'weight', 'length', 'width', 'height', 'hashtags', 'photos', 'is_published',
            )
        }),
        ('Служебное', {
            'fields': ('source', 'publication_date', 'created_at', 'updated_at'),
            'classes': ('collapse',),
        }),
    )

    def formfield_for_dbfield(self, db_field, **kwargs):
        formfield = super().formfield_for_dbfield(db_field, **kwargs)
        if db_field.name == 'is_published':
            # Крупная кнопка «ДОБАВИТЬ НА ВИТРИНУ»: подпись меняем только в
            # форме «Каталога — админка» — в списке книг колонка по-прежнему
            # «На витрине» (verbose_name модели не трогаем). Размер и рамку
            # рисует CSS в admin_panel/manualbook_change_form.html по классу
            # storefront-toggle.
            formfield.label = 'ДОБАВИТЬ НА ВИТРИНУ'
            classes = formfield.widget.attrs.get('class', '')
            formfield.widget.attrs['class'] = f'{classes} storefront-toggle'.strip()
        return formfield

    def get_queryset(self, request):
        return super().get_queryset(request).filter(source=Book.SOURCE_MANUAL)

    def _set_source(self, obj):
        obj.source = Book.SOURCE_MANUAL

    def save_model(self, request, obj, form, change):
        # При создании НОВОЙ книги (не редактировании):
        if not change:
            obj.pk = None  # сбрасываем pk, чтобы создать новый объект
            obj.created_by = request.user  # запоминаем, кто добавил книгу
        super().save_model(request, obj, form, change)

    # --- Кастомные permissions для разделения прав ---
    def has_add_permission(self, request):
        opts = self.opts
        codename = f'{opts.app_label}.add_book_manual'
        return request.user.has_perm(codename)

    def has_delete_permission(self, request, obj=None):
        opts = self.opts
        codename = f'{opts.app_label}.delete_book_manual'
        return request.user.has_perm(codename)

    def has_change_permission(self, request, obj=None):
        opts = self.opts
        codename = f'{opts.app_label}.change_book_manual'
        return request.user.has_perm(codename)

    def has_view_permission(self, request, obj=None):
        opts = self.opts
        codename = f'{opts.app_label}.view_book_manual'
        return request.user.has_perm(codename)

    def get_urls(self):
        urls = super().get_urls()
        custom = [
            path(
                'search-eksmo/',
                self.admin_site.admin_view(self.search_eksmo_view),
                name='admin_panel_manualbook_search_eksmo',
            ),
            path(
                'search-field/',
                self.admin_site.admin_view(self.search_field_view),
                name='admin_panel_manualbook_search_field',
            ),
            path(
                'eksmo-template/<int:book_id>/',
                self.admin_site.admin_view(self.eksmo_template_view),
                name='admin_panel_manualbook_eksmo_template',
            ),
        ]
        return custom + urls

    def _eksmo_admin_context(self):
        return {
            'eksmo_search_url': reverse('admin:admin_panel_manualbook_search_eksmo'),
            'search_field_url': reverse('admin:admin_panel_manualbook_search_field'),
            'eksmo_template_url_tpl': reverse(
                'admin:admin_panel_manualbook_eksmo_template',
                args=[0],
            ).replace('/0/', '/__ID__/'),
            'media_url': settings.MEDIA_URL,
        }

    def add_view(self, request, form_url='', extra_context=None):
        extra_context = {**(extra_context or {}), **self._eksmo_admin_context()}
        return super().add_view(request, form_url, extra_context)

    def search_eksmo_view(self, request):
        """
        AJAX-эндпоинт для поиска книг по всем каталогам (админка + Эксмо).

        Вызывается из JavaScript при вводе запроса в поле поиска
        на странице добавления книги в «Каталог — админка».
        Возвращает JSON со списком найденных книг (id, title, author, isbn, publication_year, publisher).
        Поиск осуществляется по артикулу, названию и ISBN.
        """
        query = (request.GET.get('q') or '').strip()
        books = (
            _search_all_books(query)
            .order_by('title')
            .values('id', 'title', 'author', 'isbn', 'publication_year', 'publisher')[:EKSMO_SEARCH_LIMIT]
        )
        return JsonResponse({'results': list(books)})

    def search_field_view(self, request):
        """
        AJAX-эндпоинт для автодополнения полей формы (title, author, author_oblozh, publisher, series).

        Ищет уникальные значения указанного поля среди ВСЕХ книг (админка + Эксмо).
        Возвращает JSON со списком подходящих значений (макс. 20).
        """
        field = (request.GET.get('field') or '').strip()
        query = (request.GET.get('q') or '').strip()

        allowed_fields = {'title', 'author', 'author_oblozh', 'publisher', 'series', 'illustrator', 'translator'}
        if field not in allowed_fields:
            return JsonResponse({'results': []})

        if len(query) < 1:
            return JsonResponse({'results': []})

        books = Book.objects.filter(
            **{f'{field}__icontains': query}
        ).exclude(
            **{f'{field}__isnull': True}
        ).exclude(
            **{f'{field}__exact': ''}
        ).values_list(field, flat=True).distinct()[:20]

        return JsonResponse({'results': list(books)})

    def eksmo_template_view(self, request, book_id):
        """
        AJAX-эндпоинт для получения данных книги по её ID.

        Вызывается, когда пользователь выбирает книгу из результатов поиска.
        Возвращает JSON со всеми полями книги для заполнения формы добавления.
        Работает с книгами из любого источника (админка или Эксмо).
        """
        book = Book.objects.filter(pk=book_id).first()
        if not book:
            return JsonResponse({'error': 'Книга не найдена'}, status=404)
        return JsonResponse({'book': _book_to_form_dict(book, for_manual_template=True)})


@admin.register(EksmoBook)
class EksmoBookAdmin(BaseBookAdmin):
    # В «База книг» показываем все книги без фото
    fieldsets = (
        ('Основная информация', { 
            'fields': (
                'sku', 'author', 'author_oblozh', 'title', 'publisher', 'publication_year', 'series', 'pages', 'isbn',
                'category', 'book_type', 'condition', 'genre', 'cover_type', 'paper_type', 'language', 'translator', 'illustrator',  # возраст огран
                'target_audience', 'age_restrictions', 'is_adult', 'price', 'old_price', 'vat_rate', 'stock', 'is_published', 'tnved_code',
                'weight', 'length', 'width', 'height', 'hashtags', 'photos',
            )
        }),
        #('Коммерческая информация', {
        #    'fields': ()
        #}),
        #('Логистика', {
        #    'fields': ()
        #}),
        ('Служебное', {
            'fields': ('source', 'publication_date', 'created_at', 'updated_at'),
            'classes': ('collapse',),
        }),
    )

    def get_queryset(self, request):
        # Показываем все книги — база книг целиком, без загрузки фото
        return super().get_queryset(request).defer('photos')

    def _set_source(self, obj):
        obj.source = Book.SOURCE_EKSMO


@admin.register(OzonBook)
class OzonBookAdmin(BaseBookAdmin):
    """Раздел «Книги из Ozon»: только книги с source='ozon'."""

    def get_queryset(self, request):
        qs = super().get_queryset(request).filter(source=Book.SOURCE_OZON)
        # Артикул хранится строкой, поэтому числовые артикулы сортируем как
        # числа (11397 > 9999), а не посимвольно; нечисловые ('q0023' и т.п.)
        # получают NULL и уходят в конец списка. Cast безопасен: он стоит
        # только в ветке WHEN, куда попадают лишь строки из цифр.
        return qs.annotate(
            sku_num=Case(
                When(sku__regex=r'^[0-9]{1,18}$', then=Cast('sku', BigIntegerField())),
                default=Value(None),
                output_field=BigIntegerField(),
            ),
        )

    def get_ordering(self, request):
        # Порядок по умолчанию — артикул по убыванию (большие номера сверху);
        # нечисловые артикулы — в конце по убыванию текста. '-pk' — чтобы
        # порядок был полностью определён.
        return [F('sku_num').desc(nulls_last=True), '-sku', '-pk']

    def _set_source(self, obj):
        obj.source = Book.SOURCE_OZON

    def get_changeform_initial_data(self, request):
        # Книга, добавленная в «Книги из Ozon» руками, тоже сразу публикуется
        # на витрине (как и импортированная): флаг по умолчанию — включён.
        initial = super().get_changeform_initial_data(request)
        initial.setdefault('is_published', True)
        return initial


# =============================================================================
# Заказы и подписки витрины «Горы книг»
# =============================================================================

class OrderItemInline(admin.TabularInline):
    """Позиции заказа: название и цена — снимок на момент оформления."""

    model = OrderItem
    extra = 0
    can_delete = False
    fields = ('book', 'title', 'price', 'qty', 'line_total')
    readonly_fields = ('book', 'title', 'price', 'qty', 'line_total')

    @admin.display(description='Сумма')
    def line_total(self, obj):
        return obj.total if obj.pk else '—'


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    change_form_template = 'admin_panel/order_change_form.html'
    list_display = (
        'number', 'customer_name', 'phone', 'items_count', 'total', 'delivery',
        'fivepost_status', 'fivepost_attention', 'fivepost_barcode',
        'status', 'created_at',
    )
    list_filter = (
        'status', 'delivery', 'fivepost_status',
        ('created_at', admin.DateFieldListFilter),
    )
    search_fields = ('number', 'customer_name', 'phone', 'email')
    readonly_fields = (
        'number', 'total', 'created_at', 'updated_at',
        'fivepost_point_id', 'fivepost_point_mdm', 'fivepost_point_name',
        'fivepost_point_address', 'fivepost_point_city', 'fivepost_point_type',
        'fivepost_sender_order_id', 'fivepost_order_id', 'fivepost_barcode',
        'fivepost_tracking_link', 'fivepost_status', 'fivepost_execution_status',
        'fivepost_mile_type', 'fivepost_status_at', 'fivepost_error',
        'delivery_cost',
    )
    date_hierarchy = 'created_at'
    ordering = ('-created_at',)
    inlines = (OrderItemInline,)
    fieldsets = (
        ('Заказ', {
            'fields': ('number', 'status', 'total', 'delivery', 'comment'),
        }),
        ('Покупатель', {
            'fields': ('customer_name', 'phone', 'email'),
        }),
        ('Доставка 5Post', {
            'fields': (
                'fivepost_point_name', 'fivepost_point_address',
                'fivepost_point_city', 'fivepost_point_type', 'fivepost_point_id',
                'fivepost_point_mdm', 'fivepost_sender_order_id',
                'fivepost_order_id', 'fivepost_barcode', 'fivepost_tracking_link',
                'fivepost_status', 'fivepost_execution_status',
                'fivepost_mile_type', 'fivepost_status_at', 'fivepost_error',
                'delivery_cost',
            ),
            'classes': ('collapse',),
        }),
        ('Служебное', {
            'fields': ('created_at', 'updated_at'),
            'classes': ('collapse',),
        }),
    )
    actions = (
        'create_fivepost_shipment', 'refresh_fivepost_status',
        'download_fivepost_labels', 'cancel_fivepost_shipment',
    )

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related('items')

    def get_actions(self, request):
        """Скрываем действия 5Post от staff без права change_order."""
        actions = super().get_actions(request)
        if not self._fivepost_change_allowed(request):
            for name in self.actions:
                actions.pop(name, None)
        return actions

    @admin.display(description='Позиций')
    def items_count(self, obj):
        return sum(item.qty for item in obj.items.all())

    @admin.display(description='5Post требует внимания')
    def fivepost_attention(self, obj):
        """REJECTED/UNCLAIMED/PROBLEM не меняют статус, но видны в списке."""
        if fivepost_requires_attention(obj.fivepost_status):
            return 'Требует внимания'
        return ''

    @admin.display(description='Отслеживание 5Post')
    def fivepost_tracking_link(self, obj):
        """Ссылка на tracking 5Post по clientOrderId (номер заказа)."""
        url = tracking_url(obj)
        if obj.delivery != 'fivepost' or not url:
            return '—'
        return format_html(
            '<a href="{}" target="_blank" rel="noopener">{}</a>', url, url,
        )

    def _fivepost_change_allowed(self, request):
        """Права staff + change_order (суперпользователь проходит всегда)."""
        user = request.user
        return bool(
            user and user.is_active and user.is_staff
            and (user.is_superuser or user.has_perm('admin_panel.change_order'))
        )

    def _fivepost_deny_message(self, request):
        self.message_user(
            request, 'Недостаточно прав для управления отправлениями 5Post.',
            messages.ERROR,
        )


    @admin.action(description='Создать отправление 5Post')
    def create_fivepost_shipment(self, request, queryset):
        """Создать отправления 5Post для выбранных заказов (идемпотентно)."""
        if not self._fivepost_change_allowed(request):
            self._fivepost_deny_message(request)
            return None
        created = 0
        errors = 0
        for order in queryset:
            if order.delivery != 'fivepost':
                continue
            try:
                create_shipment(order)
                created += 1
            except FivePostError as exc:
                errors += 1
                self.message_user(
                    request, f'Заказ {order.number}: {exc}', messages.ERROR,
                )
        if errors and not created:
            return None
        if created:
            self.message_user(
                request, f'Отправления 5Post созданы: {created}',
                messages.SUCCESS,
            )
        if not created and not errors:
            self.message_user(
                request, 'Среди выбранных заказов нет заказов с доставкой 5Post.',
                messages.WARNING,
            )
        return None

    @admin.action(description='Обновить статус 5Post')
    def refresh_fivepost_status(self, request, queryset):
        """Обновить статусы 5Post (лимит 1 раз в час на заказ)."""
        if not self._fivepost_change_allowed(request):
            self._fivepost_deny_message(request)
            return None
        stats = sync_statuses(queryset, force=False)
        summary = (
            f"Статусы 5Post: проверено {stats['checked']}, "
            f"обновлено {stats['updated']}, пропущено {stats['skipped']}"
        )
        if stats['errors']:
            first = (stats.get('error_messages') or [''])[0]
            self.message_user(
                request, f'{summary}; ошибок: {stats["errors"]}. {first}',
                messages.ERROR,
            )
        elif stats['updated']:
            self.message_user(request, summary, messages.SUCCESS)
        else:
            self.message_user(
                request,
                f'{summary}. Заказы моложе лимита 1 час или уже завершены.',
                messages.WARNING,
            )
        return None

    @admin.action(description='Скачать этикетку 5Post')
    def download_fivepost_labels(self, request, queryset):
        """Скачать PDF/ZIP этикетки для выбранных отправлений."""
        if not self._fivepost_change_allowed(request):
            self._fivepost_deny_message(request)
            return None
        try:
            body, content_type, filename = get_labels_data(queryset)
        except FivePostError as exc:
            self.message_user(request, f'5Post: {exc}', messages.ERROR)
            return None
        return FileResponse(
            io.BytesIO(body), content_type=content_type,
            as_attachment=True, filename=filename,
        )

    def get_urls(self):
        urls = super().get_urls()
        custom = [
            path(
                'fivepost/label/<int:order_id>/',
                self.admin_site.admin_view(self.fivepost_label_view),
                name='admin_panel_order_fivepost_label',
            ),
            path(
                'fivepost/create/<int:order_id>/',
                self.admin_site.admin_view(self.fivepost_create_view),
                name='admin_panel_order_fivepost_create',
            ),
            path(
                'fivepost/refresh/<int:order_id>/',
                self.admin_site.admin_view(self.fivepost_refresh_view),
                name='admin_panel_order_fivepost_refresh',
            ),
            path(
                'fivepost/cancel/<int:order_id>/',
                self.admin_site.admin_view(self.fivepost_cancel_view),
                name='admin_panel_order_fivepost_cancel',
            ),
        ]
        return custom + urls

    def fivepost_label_view(self, request, order_id):
        """Скачать этикетку одного заказа из карточки админки."""
        if not self._fivepost_change_allowed(request):
            raise PermissionDenied
        order = get_object_or_404(Order, pk=order_id)
        try:
            body, content_type, filename = get_labels_data([order])
        except FivePostError as exc:
            self.message_user(request, f'5Post: {exc}', messages.ERROR)
            return redirect('admin:admin_panel_order_change', order.pk)
        return FileResponse(
            io.BytesIO(body), content_type=content_type,
            as_attachment=True, filename=filename,
        )


    @admin.action(description='Отменить отправление 5Post')
    def cancel_fivepost_shipment(self, request, queryset):
        """Отмена с промежуточной страницей подтверждения."""
        if not self._fivepost_change_allowed(request):
            self._fivepost_deny_message(request)
            return None
        if request.POST.get('fivepost_cancel_confirmed') != '1':
            selected = [str(pk) for pk in queryset.values_list('pk', flat=True)]
            context = {
                **self.admin_site.each_context(request),
                'title': 'Отмена отправлений 5Post',
                'queryset': queryset,
                'selected': selected,
                'action_checkbox_name': admin_helpers.ACTION_CHECKBOX_NAME,
                'opts': self.model._meta,
                'action': 'cancel_fivepost_shipment',
            }
            return TemplateResponse(
                request, 'admin_panel/fivepost_cancel_confirm.html', context,
            )
        cancelled = 0
        errors = 0
        for order in queryset:
            if order.delivery != 'fivepost':
                continue
            try:
                cancel_shipment(order)
                cancelled += 1
            except FivePostError as exc:
                errors += 1
                self.message_user(
                    request, f'Заказ {order.number}: {exc}', messages.ERROR,
                )
        if cancelled:
            self.message_user(
                request, f'Отправления 5Post отменены: {cancelled}',
                messages.SUCCESS,
            )
        if not cancelled and not errors:
            self.message_user(
                request, 'Среди выбранных заказов нет заказов с доставкой 5Post.',
                messages.WARNING,
            )
        return None

    def fivepost_create_view(self, request, order_id):
        if request.method != 'POST':
            return HttpResponseNotAllowed(['POST'])
        if not self._fivepost_change_allowed(request):
            raise PermissionDenied
        order = get_object_or_404(Order, pk=order_id)
        try:
            create_shipment(order)
            self.message_user(
                request, f'Отправление 5Post создано: {order.fivepost_order_id}',
                messages.SUCCESS,
            )
        except FivePostError as exc:
            self.message_user(request, f'5Post: {exc}', messages.ERROR)
        return redirect('admin:admin_panel_order_change', order.pk)

    def fivepost_refresh_view(self, request, order_id):
        if request.method != 'POST':
            return HttpResponseNotAllowed(['POST'])
        if not self._fivepost_change_allowed(request):
            raise PermissionDenied
        order = get_object_or_404(Order, pk=order_id)
        stats = sync_statuses([order], force=False)
        if stats['errors']:
            first = (stats.get('error_messages') or [''])[0]
            self.message_user(request, f'5Post: {first}', messages.ERROR)
        elif stats['updated']:
            self.message_user(
                request, f'Статус 5Post обновлён: {order.fivepost_status}',
                messages.SUCCESS,
            )
        else:
            self.message_user(
                request,
                'Статус не обновлён: лимит 1 раз в час или заказ завершён.',
                messages.WARNING,
            )
        return redirect('admin:admin_panel_order_change', order.pk)

    def fivepost_cancel_view(self, request, order_id):
        if request.method != 'POST':
            return HttpResponseNotAllowed(['POST'])
        if not self._fivepost_change_allowed(request):
            raise PermissionDenied
        order = get_object_or_404(Order, pk=order_id)
        try:
            cancel_shipment(order)
            self.message_user(
                request, 'Отправление 5Post отменено.', messages.SUCCESS,
            )
        except FivePostError as exc:
            self.message_user(request, f'5Post: {exc}', messages.ERROR)
        return redirect('admin:admin_panel_order_change', order.pk)


@admin.register(Subscription)
class SubscriptionAdmin(admin.ModelAdmin):
    list_display = ('email', 'is_active', 'created_at')
    list_filter = ('is_active', ('created_at', admin.DateFieldListFilter))
    search_fields = ('email',)
    ordering = ('-created_at',)


@admin.register(BookReservation)
class BookReservationAdmin(admin.ModelAdmin):
    """Брони книг из корзин (живут 1 час): только просмотр и удаление.

    Администратору может понадобиться снять бронь вручную (например,
    покупатель позвонил и передумал). Создавать и править строки из админки
    нельзя — токен браузера и срок ставит только API витрины.
    """

    list_display = ('book_id', 'book_title', 'client_ip', 'expires_at', 'created_at')
    list_select_related = ('book',)
    search_fields = ('book__title', 'book__author', 'client_ip')
    list_filter = (('expires_at', admin.DateFieldListFilter),)
    ordering = ('expires_at',)
    readonly_fields = ('book', 'client_token', 'client_ip', 'expires_at', 'created_at')

    @admin.display(description='Книга')
    def book_title(self, obj):
        return obj.book.title

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


# ──────────────────────────────────────────────
# «Рекомендации» в группе «Магазин»: правило подбора «Похожих книг»
# ──────────────────────────────────────────────

@admin.register(RecommendationRule)
class RecommendationRuleAdmin(admin.ModelAdmin):
    """Единственная запись-правило: чекбоксы признаков + «Сохранить».

    Списка записей нет: changelist сразу ведёт на форму правила (запись
    создаётся с дефолтами при первом открытии). Добавлять и удалять правило
    нельзя — оно одно на сайт (singleton, pk=1).
    """

    # Порядок полей формы: все признаки-галочки из модели + допуск цены.
    # Один список FEATURE_FIELDS — и для модели, и для алгоритма, и для формы.
    fieldsets = (
        ('Признаки похожести книг', {
            'fields': RecommendationRule.FEATURE_FIELDS,
            'description': 'Отметьте один, несколько или все признаки — '
                           'по ним витрина подбирает «Похожие книги». '
                           'После выбора нажмите «Сохранить».',
        }),
        ('Цена', {
            'fields': ('price_percent',),
            'description': 'Допуск цены с шагом 10%: похожими считаются книги '
                           'в пределах ±N%. «Не учитывать» — цена не важна.',
        }),
    )

    def has_add_permission(self, request):
        # Правило одно: кнопки «Добавить» нет
        return False

    def has_delete_permission(self, request, obj=None):
        # Удалить правило нельзя — его можно только менять
        return False

    def changelist_view(self, request, extra_context=None):
        """Список записей не нужен: сразу открываем форму единственного правила.

        Права проверяем до всего: без прав на модель — 403, как в обычной
        админке. Запись pk=1 создаётся миграцией 0105, поэтому GET ничего
        не пишет в БД (get_active — только страховка, если запись удалили).
        """
        if not self.has_view_or_change_permission(request):
            raise PermissionDenied
        rule = RecommendationRule.get_active()
        return redirect(reverse('admin:admin_panel_recommendationrule_change', args=[rule.pk]))

    def change_view(self, request, object_id, form_url='', extra_context=None):
        """Форма правила; если запись удалили руками — восстанавливаем при открытии.

        Создание только для тех, у кого есть права на просмотр/правку: иначе
        чужой staff-пользователь мог бы писать в БД одним GET-запросом.
        """
        if str(object_id) == '1' and self.has_view_or_change_permission(request):
            if not RecommendationRule.objects.filter(pk=1).exists():
                RecommendationRule.get_active()
        return super().change_view(request, object_id, form_url, extra_context)

    class Media:
        # Крупные галочки, подписи и список цены — только для этой страницы
        css = {'all': ('admin_panel/css/recommendation_rule.css',)}


# =============================================================================
# Кастомная админка для пользователей — добавляем статистику по книгам
# =============================================================================

class CustomUserAdmin(BaseUserAdmin):
    """
    Расширяет стандартную админку пользователей.
    Добавляет read-only поле с количеством книг,
    которые пользователь добавил в «Каталог — админка».
    """
    readonly_fields = ('manual_books_count',)  # говорим Django, что это read-only поле

    def get_fieldsets(self, request, obj=None):
        # Берём стандартные поля из BaseUserAdmin
        fieldsets = super().get_fieldsets(request, obj)
        if obj:  # только при редактировании существующего пользователя
            fieldsets = list(fieldsets)
            # Добавляем секцию «Статистика» в самый низ формы
            fieldsets.append(
                ('Статистика', {
                    'fields': ('manual_books_count',),
                }),
            )
        return fieldsets

    @admin.display(description='Добавлено книг (каталог)')
    def manual_books_count(self, obj):
        """Считает количество книг, добавленных пользователем в Каталог — админка."""
        return Book.objects.filter(created_by=obj, source=Book.SOURCE_MANUAL).count()


# Отключаем стандартную регистрацию User и регистрируем нашу кастомную
admin.site.unregister(User)
admin.site.register(User, CustomUserAdmin)

# ──────────────────────────────────────────────
# Отдельная группа «Магазин» в индексе админки
# ──────────────────────────────────────────────
# «Заказы витрины» и «Подписки» выносим из общей группы admin_panel, чтобы они
# не терялись среди книг. Реализация — в admin_panel/shop_group.py, миграций не требует.
from .shop_group import install as _install_shop_group  # noqa: E402

_install_shop_group()

