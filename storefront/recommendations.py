"""
Подбор похожих книг для витрины «Горы книг» (раздел рекомендаций).

Один модуль для обоих мест показа: карточка книги (`/api/books/<pk>/recommendations/`
и страница `/book/<id>/`) и корзина (`/api/books/recommendations/?ids=...`).

Как считаем схожесть (вариант A из PLANSmd/rekomendacii.md, без миграций):
кандидаты — книги каталога витрины (`is_published=True` и цена > 0, проданные
тоже видны — решение 2026-12-23), сама книга исключается. Каждой паре книг
даём баллы по совпавшим полям: серия и автор — сильные признаки, жанр и
категория — средние, издательство/тип/год/цена — слабые. Книги ниже порога
не рекомендуем; если сильных совпадений меньше трёх — добираем тем же жанром,
затем свежими поступлениями, чтобы блок не выглядел случайным.

Всё детерминированно: одинаковые данные → одинаковый порядок (оценка, наличие,
id). Это нужно и тестам, и кэшу (ключ включает отпечаток каталога).

Сравнение строк — в Python: SQLite (локальные тесты) не умеет LOWER() для
кириллицы, а на проде книг каталога меньше тысячи — один запрос и быстрый
перебор. Кириллица в названиях и именах сравнивается через casefold().
"""

import re

from admin_panel import constants
from admin_panel.models import Book

# Лимит рекомендаций: по умолчанию 6, больше 12 карточек в карусель не ставим
RECOMMEND_LIMIT_DEFAULT = 6
RECOMMEND_LIMIT_MAX = 12
# Минимум книг после порога: меньше — добираем жанром и новинками
MIN_FILLED = 3
# Сколько id корзины принимаем в одном запросе (корзина витрины меньше)
CART_IDS_MAX = 20

# Поля для оценки схожести: лёгкие — без описаний и фото, чтобы прогон по
# всему каталогу (≈834 книги на проде) не тянул мегабайты текста.
# category — FK: без select_related тянется только category_id, его и хватает.
SCORE_FIELDS = (
    'id', 'series', 'author', 'genre', 'category', 'hashtags',
    'publication_year', 'publisher', 'book_type', 'price', 'stock',
)
# Поля карточки для book_to_dict(): догружаются одним запросом только для
# выбранных книг (не больше RECOMMEND_LIMIT_MAX), а не для всего каталога.
CARD_FIELDS = (
    'id', 'sku', 'title', 'author', 'isbn', 'publication_year', 'publisher', 'pages',
    'cover_type', 'condition', 'genre', 'book_type', 'price', 'old_price',
    'description', 'photos', 'stock', 'category',
)

# Веса признаков схожести (числа — из плана, менять только осознанно:
# на них завязаны тесты «автор/серия сильнее издательства»)
WEIGHT_SERIES = 25
WEIGHT_AUTHOR = 25
WEIGHT_GENRE = 15
WEIGHT_CATEGORY = 12
WEIGHT_HASHTAGS = 10
WEIGHT_YEAR_NEAR = 10     # разница лет ≤ 5
WEIGHT_YEAR_FAR = 5       # разница лет ≤ 10
WEIGHT_PUBLISHER = 8
WEIGHT_BOOK_TYPE = 5
WEIGHT_PRICE = 4          # цена в пределах ±30%
# Порог отсечения: 15. Проходят одно сильное совпадение (автор, серия, жанр
# или категория) или сумма слабых: год ±5 + издательство = 18, категория +
# цена = 16. Не проходят «только издательство и тип» (8 + 5 = 13).
SCORE_THRESHOLD = 15

# Хештеги в админке пишут через запятую и/или пробел, с решёткой и без
_TAG_SPLIT_RE = re.compile(r'[\s,;]+')
# id в запросе: строго цифры ASCII (без «+», «_», пробелов и юникод-цифр)
_ID_RE = re.compile(r'[0-9]+')


def _norm(value):
    """Нормализация строки для сравнения: без пробелов по краям, без регистра."""
    return str(value or '').strip().casefold()


def _author_key(author):
    """Ключ автора; заглушки («Не указан» и т. п.) автором не считаем."""
    key = _norm(author)
    if not key or key in constants.NO_AUTHOR_VALUES:
        return ''
    return key


def _hashtags(value):
    """Множество хештегов книги: «#фантастика, космос» → {'фантастика', 'космос'}."""
    tags = set()
    for token in _TAG_SPLIT_RE.split(_norm(value)):
        token = token.lstrip('#')
        if token:
            tags.add(token)
    return tags


def _profile(book):
    """Кортеж нормализованных признаков книги для быстрого сравнения пар."""
    return (
        _norm(book.series),
        _author_key(book.author),
        _norm(book.genre),
        book.category_id,
        _hashtags(book.hashtags),
        book.publication_year,
        _norm(book.publisher),
        book.book_type,
        book.price,
    )


def _pair_score(a, b):
    """Баллы схожести двух профилей (см. веса выше)."""
    series_a, author_a, genre_a, category_a, tags_a, year_a, pub_a, type_a, price_a = a
    series_b, author_b, genre_b, category_b, tags_b, year_b, pub_b, type_b, price_b = b
    score = 0
    # Сильные признаки: одна серия и один автор
    if series_a and series_a == series_b:
        score += WEIGHT_SERIES
    if author_a and author_a == author_b:
        score += WEIGHT_AUTHOR
    # Жанр и категория
    if genre_a and genre_a == genre_b:
        score += WEIGHT_GENRE
    if category_a and category_a == category_b:
        score += WEIGHT_CATEGORY
    # Общие хештеги: достаточно одного совпавшего тега
    if tags_a and tags_b and (tags_a & tags_b):
        score += WEIGHT_HASHTAGS
    # Близкие годы издания (если у обеих книг год известен)
    if year_a and year_b:
        diff = abs(int(year_a) - int(year_b))
        if diff <= 5:
            score += WEIGHT_YEAR_NEAR
        elif diff <= 10:
            score += WEIGHT_YEAR_FAR
    # Одно издательство
    if pub_a and pub_a == pub_b:
        score += WEIGHT_PUBLISHER
    # Один тип книги (букинистика / печатная / second-hand ...)
    if type_a and type_a == type_b:
        score += WEIGHT_BOOK_TYPE
    # Цена в пределах ±30%: min/max ≥ 0.7 (нужны обе цены).
    # Decimal умножаем на целое — без float(), чтобы не терять копейки.
    if price_a and price_b:
        low, high = sorted((price_a, price_b))
        if high > 0 and low * 10 >= high * 7:
            score += WEIGHT_PRICE
    return score


def _candidates():
    """Лёгкие строки каталога витрины для оценки схожести.

    Правила те же, что у api.catalog_books() (is_published + цена > 0).
    Дублировать фильтр приходится, чтобы не было циклического импорта
    (api.py импортирует этот модуль). Тест следит, что скрытые и без цены
    книги в рекомендации не попадают.
    """
    return (
        Book.objects
        .filter(is_published=True, price__gt=0)
        .only(*SCORE_FIELDS)
    )


def _full_books(picked_ids):
    """Полные карточки выбранных книг: один запрос и порядок как в picked_ids."""
    if not picked_ids:
        return []
    rows = Book.objects.filter(pk__in=picked_ids).only(*CARD_FIELDS)
    by_pk = {book.pk: book for book in rows}
    return [by_pk[pk] for pk in picked_ids if pk in by_pk]


def _sort_key(item):
    """Порядок: больше баллов, потом в наличии (проданные в конце), потом id."""
    book, score = item
    return (-score, 0 if book.stock else 1, book.pk)


def clean_ids(book_ids):
    """id из запроса/корзины: только положительные числа, без повторов.

    Строго цифры ASCII (``_ID_RE``): «+5», «1_2», «١٢» и «²» отбрасываются —
    ``int()`` их бы принял или упал. Ответ сортируется и обрезается до
    ``CART_IDS_MAX`` уже после чистки: у набора из >20 id порядок в запросе
    не должен менять ни подбор, ни ETag.
    """
    ids = set()
    for raw in book_ids or []:
        text = str(raw).strip()
        if not _ID_RE.fullmatch(text):
            continue
        try:
            pk = int(text)
        except ValueError:
            # строку длиннее лимита цифр Python (4300) int() не берёт — не id
            continue
        if pk > 0:
            ids.add(pk)
    return sorted(ids)[:CART_IDS_MAX]


def clean_limit(limit):
    """Лимит в допустимых границах: 1..RECOMMEND_LIMIT_MAX, мусор — по умолчанию."""
    try:
        value = int(limit)
    except (TypeError, ValueError):
        return RECOMMEND_LIMIT_DEFAULT
    return max(1, min(value, RECOMMEND_LIMIT_MAX))


def _fill(picked, books, excluded, limit):
    """Добор до лимита свежими поступлениями.

    Нужен, когда совпадений выше порога меньше трёх: пустой блок хуже, чем
    «ещё новинки». Книги того же жанра сюда попадать не обязаны — они и так
    набрали 15 баллов (жанр) и уже в picked. Уже выбранные книги и книги-
    источники не повторяем; в наличии выше проданных, свежие (новые id) выше.
    """
    chosen = {book.pk for book in picked}
    rest = [
        book for book in books
        if book.pk not in excluded and book.pk not in chosen
    ]
    # Свежие поступления — новые id (id растёт с каждой заведённой книгой)
    rest.sort(key=lambda book: (0 if book.stock else 1, -book.pk))
    for book in rest:
        if len(picked) >= limit:
            break
        picked.append(book)
    return picked


def recommend_for_ids(book_ids, limit=RECOMMEND_LIMIT_DEFAULT):
    """Похожие книги для набора книг: одна книга (карточка) или несколько (корзина).

    Для корзины баллы кандидата суммируются по всем книгам корзины: чем больше
    совпадений с разными книгами, тем выше кандидат. Возвращает список ``Book``
    с полями карточки (CARD_FIELDS), не длиннее ``limit``.
    id сортируем внутри: набор корзины не должен зависеть от порядка книг
    в запросе (и ключ кэша/ETag тоже).
    """
    ids = clean_ids(book_ids)
    limit = clean_limit(limit)
    if not ids:
        return []

    # 1) оценка схожести по лёгким полям всего каталога
    books = list(_candidates())
    profiles = {book.pk: _profile(book) for book in books}
    sources = [profiles[pk] for pk in ids if pk in profiles]
    if not sources:
        return []

    excluded = set(ids)
    scored = []
    for book in books:
        if book.pk in excluded:
            continue
        profile = profiles[book.pk]
        score = sum(_pair_score(source, profile) for source in sources)
        if score >= SCORE_THRESHOLD:
            scored.append((book, score))
    scored.sort(key=_sort_key)
    picked = [book for book, _score in scored[:limit]]

    if len(picked) < min(MIN_FILLED, limit):
        picked = _fill(picked, books, excluded, limit)
    # 2) полные карточки только для выбранных книг — одним запросом
    return _full_books([book.pk for book in picked])


def recommend_books(book_id, limit=RECOMMEND_LIMIT_DEFAULT):
    """Похожие книги для одной книги (карточка книги на витрине)."""
    return recommend_for_ids([book_id], limit=limit)
