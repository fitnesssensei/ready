"""Импорт книг из выгрузки Ozon (`JSONSS/books.json`) — логика без CLI.

Раздел «Книги из Ozon» наполняется скриптом `import_ozon_books.py` в корне
проекта (см. PLANSmd/planOzon.md §6). Здесь — вся обработка данных: перевод русских
ярлыков из файла в коды `constants.py`, разбор чисел и ISBN, сборка kwargs для
`Book` и запись пачками. При `dry_run=True` база не меняется вообще.

Правила (решения человека из PLANSmd/planOzon.md §3–§5):
- новый источник `source='ozon'`, дедупликации нет — одинаковые ISBN создаются оба;
- `sku` — артикул продавца с карточки Ozon (ключ `sku` выгрузки); пустое значение
  пишем как None, а не '', потому что поле `unique`;
- ISBN не режем: две части через запятую → `isbn` и `isbn_2`; мусор (`'0'`, `'-'`)
  пишем как есть, чтобы данные оставались сверяемыми с файлом;
- `book_type='Антикварная книга'` → пусто; неизвестный язык → `other`;
- неизвестный ярлык не роняет импорт: поле остаётся пустым и попадает в отчёт;
- размеры (`length`/`width`/`height`, мм), `weight` (г) и `price` — числами из
  файла; `illustrator`/`translator` — строками, пустое значение → None.
- книги из Ozon сразу публикуются на витрине: `is_published=True` (витрина
  `/api/books/` показывает книги с `is_published=True` и `price>0`; проданные
  `stock=0` остаются в каталоге с плашкой «Продано»; со флагом по умолчанию
  False книги лежали бы в админке невидимыми).

Тесты: `admin_panel/tests_import_ozon_books.py`.
"""

import json
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation

from django.core.management.base import CommandError
from django.db import transaction

from .constants import (
    AGE_RESTRICTIONS,
    BOOK_TYPE,
    CONDITION_CHOICES,
    COVER_TYPES,
    LANGUAGE_CHOICES,
    PAPER_TYPES,
    SOURCE_OZON,
)
from .models import Book, clean_book_title, normalize_isbn

# Файл выгрузки по умолчанию (в git не попадает, лежит рядом с проектом).
DEFAULT_SOURCE_FILE = 'JSONSS/books.json'

# Сервер слабый: пишем пачками, чтобы не копить WAL одной транзакцией.
BATCH_SIZE = 500

# Язык, которого нет в справочнике, помечаем «Другой» (§5).
UNKNOWN_LANGUAGE_CODE = 'other'

# Значение `book_type`, для которого кода нет: поле остаётся пустым (решение №4).
BOOK_TYPE_WITHOUT_CODE = 'антикварная книга'


def _labels_to_codes(choices):
    """{ярлык в нижнем регистре: код} — обратные словари строим из choices.

    Руками ярлыки не пишем: изменение справочника в `constants.py`
    автоматически подхватывается импортёром.
    """
    return {(label or '').strip().lower(): code for code, label in choices}


COVER_TYPE_BY_LABEL = _labels_to_codes(COVER_TYPES)
CONDITION_BY_LABEL = _labels_to_codes(CONDITION_CHOICES)
PAPER_TYPE_BY_LABEL = _labels_to_codes(PAPER_TYPES)
BOOK_TYPE_BY_LABEL = _labels_to_codes(BOOK_TYPE)
LANGUAGE_BY_LABEL = _labels_to_codes(LANGUAGE_CHOICES)

# У возрастных ограничений код совпадает с ярлыком («16+»), сравнение — по кодам.
AGE_RESTRICTION_CODES = {code for code, _ in AGE_RESTRICTIONS}

# Категория Ozon → код жанра (`constants.GENRE`). Ключи — ровно те 48 значений,
# что встречаются в books.json; всё прочее уйдёт в отчёт.
# Поле `category` выгрузки — это жанр, а не FK-категория модели.
# Восемь значений — названия издательств, попавшие в поле категории: жанра
# у них нет, поэтому пустая строка.
GENRE_BY_CATEGORY = {
    'Проза': 'prose',
    'Публицистика': 'journalism',
    'Детективы': 'detective',
    'Фантастика': 'fantastic',
    'Эзотерика и спиритизм': 'esoterica_spirituality',
    'Приключения': 'adventure',
    'Медицина': 'medicine',
    'История': 'history',
    'Фэнтези': 'fantasy',
    'Саморазвитие и психология': 'self_development',
    'Любовные романы': 'romance',
    'Художественная литература': 'hudozhka',
    'Энциклопедии и справочники': 'encyclopedia_reference',
    'Красота, здоровье и спорт': 'beauty_health',
    'Бизнес': 'business',
    'Научная и научно-популярная литература': 'scientific',
    'Познавательная литература': 'scientific',
    'Искусство и культура': 'art_culture',
    'Поэзия': 'poetry',
    'Ужасы и триллеры': 'thriller',
    'Дом и сад': 'home_garden',
    'Развитие детей': 'early_childhood',
    'Детская литература': 'early_childhood',
    'Военное дело': 'military',
    'Религия': 'religion',
    'Изучение иностранных языков': 'foreign_language',
    'Путешествия. Путеводители': 'travel',
    'Политика и политология': 'politics',
    'Пособия для школы': 'school',
    'Абитуриентам, студентам и аспирантам': 'university',
    'Кулинария': 'cooking',
    'Юридическая литература': 'law',
    'Досуг и творчество': 'hobby_creativity',
    'Открытки': 'hobby_creativity',
    'Подростковая литература': 'young_adult',
    'Компьютерные технологии': 'information_technology',
    'Боевики': 'boevic',
    'Педагогика и логопедия': 'pedagogy',
    'Фольклор': 'epic_folklore',
    'Драматургия': 'drama',
    # Издательства в поле «категория» — жанра нет.
    'АСТ': '',
    'Радуга': '',
    'Правда': '',
    'Белый город': '',
    'Бастион': '',
    'Попурри': '',
    'Мир': '',
    'Московский дом книги': '',
}



def clean_text(value):
    """Строка из файла: без неразрывных пробелов, лишних пробелов и None."""
    if value is None:
        return ''
    return ' '.join(str(value).replace('\xa0', ' ').split())


def split_isbn(raw):
    """`'978-5-9524-4811-7, 978-5-9524-4812-4'` → два ISBN (решение №3)."""
    parts = [clean_text(part) for part in clean_text(raw).split(',')]
    parts = [part for part in parts if part]
    if not parts:
        return None, None
    return parts[0], (parts[1] if len(parts) > 1 else None)


def to_int(raw):
    """Только цифры из значения → int (годы и страницы приходят строками)."""
    digits = ''.join(char for char in clean_text(raw) if char.isdigit())
    return int(digits) if digits else None


def to_decimal(raw):
    """Цена/вес: строка `'489.00'` → Decimal; мусор → None."""
    text = clean_text(raw).replace(',', '.')
    if not text:
        return None
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def _code(mapping, raw, field, problems, default=''):
    """Ярлык → код; неизвестный ярлык попадает в отчёт, но импорт не роняет."""
    label = clean_text(raw).lower()
    if not label:
        return default
    code = mapping.get(label)
    if code is None:
        problems[field] = clean_text(raw)
        return default
    return code


def _age_restrictions(raw, problems):
    """Возрастные ограничения: значения файла уже совпадают с кодами модели."""
    text = clean_text(raw)
    if text and text not in AGE_RESTRICTION_CODES:
        problems['age_restrictions'] = text
        return ''
    return text


def _clip(value, limit):
    """Страховка от длинных значений: значения файла в лимиты укладываются."""
    return value[:limit] if limit and len(value) > limit else value


def map_row(row):
    """Запись books.json → (kwargs для `Book`, отчёт о несмапленных значениях).

    `problems` — {поле: значение из файла} по первому нераспознанному значению
    каждого поля; сводка по всему файлу собирается в `import_rows`.
    """
    problems = {}

    isbn, isbn_2 = split_isbn(row.get('isbn'))

    book_type_label = clean_text(row.get('book_type')).lower()
    if book_type_label == BOOK_TYPE_WITHOUT_CODE:
        book_type = ''
    else:
        book_type = _code(BOOK_TYPE_BY_LABEL, row.get('book_type'), 'book_type', problems)

    category = clean_text(row.get('category'))
    genre = GENRE_BY_CATEGORY.get(category)
    if genre is None:
        problems['category'] = category
        genre = ''

    # Пустой язык оставляем пустым, нераспознанный — «Другой» (решение §5).
    language_label = clean_text(row.get('language'))
    if not language_label:
        language = ''
    else:
        language = _code(
            LANGUAGE_BY_LABEL, language_label, 'language', problems,
            default=UNKNOWN_LANGUAGE_CODE,
        )

    # Автор нужен ещё и для чистки названия: в выгрузке название склеено
    # с автором («Название | Автор»), см. clean_book_title.
    author = _clip(clean_text(row.get('author')), 100)
    title = clean_book_title(clean_text(row.get('title')), author)

    return {
        'source': SOURCE_OZON,
        # Книга из Ozon сразу идёт на витрину: /api/books/ отдаёт только
        # is_published=True + stock>0 (дефолт 1) + price>0 (из файла).
        'is_published': True,
        'title': _clip(title, 200),
        # Артикул продавца (поле «Артикул» в админке, model Book.sku).
        # Пустое значение — None, а не '': поле unique, пустая строка может быть одна.
        'sku': _clip(clean_text(row.get('sku')), 50) or None,
        'author': author,
        'author_oblozh': _clip(clean_text(row.get('author_oblozh')), 100) or None,
        # Иллюстратор и переводчик: в файле пустая строка, в БД — None.
        'illustrator': _clip(clean_text(row.get('illustrator')), 100) or None,
        'translator': _clip(clean_text(row.get('translator')), 100) or None,
        'publisher': _clip(clean_text(row.get('publisher')), 100),
        'series': _clip(clean_text(row.get('series')), 200) or None,
        'pages': to_int(row.get('pages')),
        'publication_year': to_int(row.get('year')),
        # annotation и description в файле дублируются — берём первый непустой.
        'description': clean_text(row.get('description')) or clean_text(row.get('annotation')),
        'price': to_decimal(row.get('price')),
        'weight': to_decimal(row.get('weight')),
        # Размеры с упаковкой в миллиметрах (длина, ширина, толщина) — как weight.
        'length': to_decimal(row.get('length')),
        'width': to_decimal(row.get('width')),
        'height': to_decimal(row.get('height')),
        'isbn': _clip(isbn, 60) if isbn else None,
        'isbn_2': _clip(isbn_2, 60) if isbn_2 else None,
        # bulk_create не вызывает save(), поэтому цифры ISBN считаем здесь.
        'isbn_digits': normalize_isbn(isbn),
        'genre': genre,
        'cover_type': _code(COVER_TYPE_BY_LABEL, row.get('binding'), 'binding', problems),
        'condition': _code(CONDITION_BY_LABEL, row.get('condition'), 'condition', problems),
        'paper_type': _code(PAPER_TYPE_BY_LABEL, row.get('paper_type'), 'paper_type', problems),
        'book_type': book_type,
        'age_restrictions': _age_restrictions(row.get('age_restrictions'), problems),
        'language': language,
    }, problems


def load_rows(path=DEFAULT_SOURCE_FILE):
    """Читает выгрузку: ожидается JSON-список записей."""
    with open(path, encoding='utf-8') as source:
        rows = json.load(source)
    if not isinstance(rows, list):
        raise CommandError(f'{path}: ожидался список записей, получено {type(rows).__name__}')
    return rows


def import_rows(rows, dry_run=False, limit=None, force=False):
    """Готовит и (если не dry_run) записывает книги источника `ozon`.

    Возвращает отчёт: сколько записей взято, сколько подготовлено/создано,
    сколько уже было в базе и какие значения не смаппились.
    """
    existing = Book.objects.filter(source=SOURCE_OZON).count()
    if existing and not force and not dry_run:
        # Решение №5: без --force повторный прогон запрещён.
        raise CommandError(
            f'В базе уже {existing} книг с source=\'{SOURCE_OZON}\'. '
            'Повторный прогон — только с --force.'
        )

    selected = rows[:limit] if limit else rows
    prepared = []
    problems = defaultdict(Counter)
    for row in selected:
        kwargs, row_problems = map_row(row)
        for field, value in row_problems.items():
            problems[field][value] += 1
        prepared.append(Book(**kwargs))

    stats = {
        'total_in_file': len(rows),
        'selected': len(selected),
        'prepared': len(prepared),
        'created': 0,
        'existing_before': existing,
        'dry_run': dry_run,
        'problems': {field: dict(counter) for field, counter in problems.items()},
        'sample': [
            {key: book.__dict__[key] for key in
             ('title', 'author', 'isbn', 'isbn_2', 'genre', 'price', 'publication_year')}
            for book in prepared[:3]
        ],
    }

    if dry_run or not prepared:
        return stats

    with transaction.atomic():
        Book.objects.bulk_create(prepared, batch_size=BATCH_SIZE)
    stats['created'] = len(prepared)
    return stats

