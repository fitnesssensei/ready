"""
Преобразование ``Book`` → JSON витрины «Горы книг».

Контракт ответа описан в ``ready/PLANSmd/planKnigi.md`` §7. Поля названы так, как их
ждёт фронтенд после адаптера ``knigi/assets/js/api.js``:

    id, sku, title, author, year, publisher, pages, binding, condition,
    genre, genre_label, tag, price, old_price, popularity, desc,
    photo_url, stock

Плюс два расширения, которых в контракте §6 не было (нужны вёрстке):

    cover  — цвета типографической обложки (детерминированно от id книги);
    rare   — «редкость» для фильтра «Только редкости».

И расширения для карусели фотографий:

    photos — список всех фото книги (`photo_url` = первое, для совместимости);
    thumbs — превью WebP 480px выровнены по индексу с photos ('' — превью нет,
             фронт тогда берёт оригинал). Строит их команда build_photo_thumbs
             рядом с оригиналом: `…/book_photos/<книга>/thumbs/<имя>.webp`.

И ISBN для карточки товара (раньше на его месте был выдуманный «инвентарный
номер» ГК-…):

    isbn — ISBN как в админке; пустая строка, если номера нет или в выгрузке
           вместо него мусор («0»).

Правило редкости простое и объяснимое: букинистика (``book_type='bookinist'``)
или издание не позже 1955 года. Это производное значение, а не поле в БД.
"""

import hashlib

from django.conf import settings

from admin_panel import constants, storage_s3
from admin_panel.models import clean_book_title

# Палитры обложек взяты из демо-данных knigi (data.js), чтобы вёрстка
# выглядела одинаково и на реальных книгах.
COVER_PALETTES = (
    ('#3B2F55', '#EDE4F7', '#B79BD8'),
    ('#51264B', '#F3E6F4', '#C9A4D6'),
    ('#4A3A66', '#F0E9F8', '#C6AEDF'),
    ('#3A2B44', '#F0E6F7', '#C0A0C6'),
    ('#232A4E', '#E9E3F5', '#A99BD6'),
    ('#2E3856', '#EDE6F8', '#B0A0DA'),
    ('#432C4A', '#F2E6F4', '#CDA6DA'),
    ('#2C2340', '#F2E6F5', '#C08FD0'),
)
COVER_PATTERNS = ('frame', 'lines', 'sun')
RARE_YEAR_MAX = 1955

GENRE_LABELS = dict(constants.GENRE)
CONDITION_LABELS = dict(constants.CONDITION_CHOICES)
BOOK_TYPE_LABELS = dict(constants.BOOK_TYPE)


def _stable_index(seed, modulo):
    """Детерминированный «хеш» (встроенный hash() в Python рандомизирован)."""
    digest = hashlib.md5(str(seed).encode('utf-8')).hexdigest()
    return int(digest[:8], 16) % modulo


def cover_for(book):
    bg, fg, accent = COVER_PALETTES[_stable_index(book.pk, len(COVER_PALETTES))]
    pattern = COVER_PATTERNS[_stable_index('pattern-' + str(book.pk), len(COVER_PATTERNS))]
    return {
        'bg': bg,
        'fg': fg,
        'accent': accent,
        'pattern': pattern,
        'mark': str(book.publication_year or ''),
    }


def _number(value):
    """Decimal → int, если дробной части нет (42 000, а не 42000.00)."""
    if value is None:
        return 0
    try:
        if value == int(value):
            return int(value)
    except (TypeError, ValueError):
        return 0
    return float(value)


def _photo_url(photo):
    """Один элемент ``Book.photos`` → абсолютная ссылка ('' для мусора)."""
    if isinstance(photo, dict):
        photo = photo.get('url') or photo.get('src') or ''
    url = str(photo or '')
    if not url:
        return ''
    if url.startswith(('http://', 'https://', '/')):
        return url
    base = str(getattr(settings, 'MEDIA_BASE_URL', '') or '').rstrip('/')
    return f'{base}/{url.lstrip("/")}'


def _isbn(value):
    """ISBN для карточки товара. Мусор из выгрузки («0», обрывки) — пусто."""
    text = str(value or '').strip()
    return text if len(text) >= 10 else ''


def _photo_urls(book):
    """Все фото книги для карусели витрины: порядок как в админке."""
    photos = book.photos or []
    if not isinstance(photos, list):
        return []
    return [url for url in (_photo_url(photo) for photo in photos) if url]


def _thumb_for_photo(url):
    """Ссылка на превью фото (WebP 480px) или '' — если превью не строили.

    Соглашение то же, что у `storage_s3.thumb_key_for`: превью лежит в подпапке
    `thumbs` рядом с оригиналом. Чужие домены и пути вне `book_photos/` превью
    не имеют — для них пустая строка, фронт показывает оригинал.
    """
    if not url:
        return ''
    if url.startswith(('http://', 'https://')):
        key = storage_s3.object_key_from_photo_url(url)
        if key is None:
            return ''
        try:
            return storage_s3.build_public_url(storage_s3.thumb_key_for(key))
        except storage_s3.PhotoStorageError:
            return ''
    # Локальный путь: `book_photos/x.jpg` → тот же media-префикс + thumbs/.
    base = str(getattr(settings, 'MEDIA_BASE_URL', '') or '').rstrip('/')
    path = url[len(base):] if base and url.startswith(base) else url
    path = path.lstrip('/')
    if not path.startswith(storage_s3.PHOTO_KEY_PREFIX):
        return ''
    return _photo_url(storage_s3.thumb_key_for(path))


def _photo_thumbs(book):
    """Превью для карусели: тот же порядок и фильтр, что у `_photo_urls`."""
    photos = book.photos or []
    if not isinstance(photos, list):
        return []
    urls = (_photo_url(photo) for photo in photos)
    return [_thumb_for_photo(url) for url in urls if url]


def _first_photo(book):
    """Первое фото: обложка карточки и запасной путь к карусели."""
    urls = _photo_urls(book)
    return urls[0] if urls else ''


def is_rare(book):
    if book.book_type == 'bookinist':
        return True
    return bool(book.publication_year and book.publication_year <= RARE_YEAR_MAX)


def book_to_dict(book, detailed=False):
    """Карточка каталога. ``detailed=True`` — то же плюс полное описание."""
    year = book.publication_year or ''
    pages = book.pages or ''
    genre_label = GENRE_LABELS.get(book.genre, book.genre or '')
    condition_label = CONDITION_LABELS.get(book.condition, book.condition or '')
    book_type_label = BOOK_TYPE_LABELS.get(book.book_type, '')

    data = {
        'id': book.pk,
        'sku': book.sku or '',
        # Уже загруженные из Ozon книги хранят «Название | Автор»: на витрине
        # автор в названии не нужен, он идёт отдельным полем author.
        'title': clean_book_title(book.title, book.author),
        'author': book.author or '',
        'isbn': _isbn(book.isbn),
        'year': year,
        'publisher': book.publisher or '',
        'pages': pages,
        'binding': book.get_cover_type_display() if book.cover_type else '',
        'condition': condition_label,
        'genre': book.genre or '',
        'genre_label': genre_label,
        'tag': book_type_label if book.book_type in ('bookinist', 'second', 'print_on_demand') else '',
        'price': _number(book.price),
        'old_price': _number(book.old_price),
        'popularity': 0,
        'desc': (book.description or '').strip()[:400],
        'photo_url': _first_photo(book),
        'photos': _photo_urls(book),
        'thumbs': _photo_thumbs(book),
        'stock': book.stock,
        'rare': is_rare(book),
        'cover': cover_for(book),
    }
    if detailed:
        data['desc'] = (book.description or '').strip()
        data['category'] = book.category.name if book.category_id else ''
    return data
