"""
Подбор похожих книг для витрины «Горы книг» (раздел рекомендаций).

Один модуль для обоих мест показа: карточка книги (`/api/books/<pk>/recommendations/`
и страница `/book/<id>/`) и корзина (`/api/books/recommendations/?ids=...`).

Какие признаки участвуют в сравнении и какой допуск по цене, задаёт правило
из админки — «Магазин → Рекомендации» (модель RecommendationRule, одна
запись). Признаки-галочки: автор, автор на обложке, издательство, год
издания, серия, сохранность, направление, тип переплёта, тип бумаги, язык
издания, переводчик, целевая аудитория, возрастные ограничения; цена —
допуск в процентах с шагом 10 (0 — не учитывать).

Кандидаты — книги каталога витрины в наличии (`is_published=True`, цена > 0,
`stock > 0`): проданные книги в рекомендации не попадают (решение человека
2026-12-19). Сама книга (и книги корзины) исключается; она может быть и
проданной — её признаки всё равно используются для подбора.
Каждой паре книг даём баллы по совпавшим включённым признакам (веса ниже):
серия, автор, автор на обложке и переводчик — сильные; направление —
средний; издательство, год и цена — слабее; сохранность, аудитория, возраст,
переплёт, язык и бумага — слабые (у них часто одинаковые значения по
умолчанию, поэтому вес маленький). Книги ниже порога не рекомендуем; если
совпадений меньше трёх — добираем свежими поступлениями.

Всё детерминированно: одинаковые данные → одинаковый порядок (оценка, id).
Это нужно и тестам, и кэшу (ключ включает отпечаток каталога и подпись
правила).

Сравнение строк — в Python: SQLite (локальные тесты) не умеет LOWER() для
кириллицы, а на проде книг каталога меньше тысячи — один запрос и быстрый
перебор. Кириллица в названиях и именах сравнивается через casefold().
"""

import re

from django.core.cache import cache

from admin_panel import constants
from admin_panel.models import Book, RecommendationRule

# Лимит рекомендаций: максимум 15 карточек (решение человека 2026-12-19);
# по умолчанию тоже 15 — блок показывает всё, что нашлось, вплоть до 15
RECOMMEND_LIMIT_MAX = 15
RECOMMEND_LIMIT_DEFAULT = 15
# Минимум книг после порога: меньше — добираем новинками
MIN_FILLED = 3
# Сколько id корзины принимаем в одном запросе (корзина витрины меньше)
CART_IDS_MAX = 20

# Поля для оценки схожести: лёгкие — без описаний и фото, чтобы прогон по
# всему каталогу (≈834 книги на проде) не тянул мегабайты текста.
SCORE_FIELDS = (
    'id', 'author', 'author_oblozh', 'publisher', 'publication_year', 'series',
    'condition', 'genre', 'cover_type', 'paper_type', 'language', 'translator',
    'target_audience', 'age_restrictions', 'price',
)
# Поля карточки для book_to_dict(): догружаются одним запросом только для
# выбранных книг (не больше RECOMMEND_LIMIT_MAX), а не для всего каталога.
CARD_FIELDS = (
    'id', 'sku', 'title', 'author', 'isbn', 'publication_year', 'publisher', 'pages',
    'cover_type', 'condition', 'genre', 'book_type', 'price', 'old_price',
    'description', 'photos', 'stock', 'category',
)

# Веса совпавших признаков (числа — из плана и правок 2026-12-19; менять
# осознанно: на них завязаны тесты «автор/серия сильнее издательства»).
# Ключи — имена полей Book; признак учитывается, только если включён в правиле.
WEIGHTS = {
    'series': 25,
    'author': 25,
    'author_oblozh': 20,
    'translator': 20,
    'genre': 15,
    'publisher': 8,
    # Слабые признаки: у многих книг одинаковые значения по умолчанию
    # (сохранность «хорошая», язык «русский», переплёт «твёрдый» и т. п.),
    # поэтому их сумма (12) намеренно ниже порога по умолчанию (13)
    'condition': 3,
    'target_audience': 3,
    'age_restrictions': 3,
    'cover_type': 1,
    'language': 1,
    'paper_type': 1,
}
YEAR_NEAR_DIFF = 5        # разница лет ≤ 5 → +10
YEAR_FAR_DIFF = 10        # разница лет ≤ 10 → +5
WEIGHT_YEAR_NEAR = 10
WEIGHT_YEAR_FAR = 5
WEIGHT_PRICE = 4          # цена в пределах ±N% из правила

# Текстовые признаки: значения сравниваются через _norm()
_TEXT_FIELDS = tuple(
    name for name in RecommendationRule.FEATURE_FIELDS
    if name not in ('author', 'publication_year')
)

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


def active_rule():
    """Снимок правила подбора из админки: кэш → БД (с дефолтами).

    RecommendationRule.save()/delete() сбрасывают ключ кэша в своём воркере,
    остальные ждут RECOMMENDATION_RULE_CACHE_TTL (60 с).
    """
    try:
        snapshot = cache.get(constants.RECOMMENDATION_RULE_CACHE_KEY)
    except Exception:  # noqa: BLE001 — сбой кэша не должен ронять витрину
        snapshot = None
    if snapshot:
        return snapshot
    snapshot = RecommendationRule.get_active().snapshot()
    try:
        cache.set(
            constants.RECOMMENDATION_RULE_CACHE_KEY, snapshot,
            constants.RECOMMENDATION_RULE_CACHE_TTL,
        )
    except Exception:  # noqa: BLE001 — без кэша правило просто читаем из БД
        pass
    return snapshot


def rule_signature():
    """Подпись правила: входит в ключ кэша и ETag ответов рекомендаций."""
    return active_rule()['signature']


def _profile(book):
    """Словарь нормализованных признаков книги для сравнения пар."""
    profile = {name: _norm(getattr(book, name)) for name in _TEXT_FIELDS}
    profile['author'] = _author_key(book.author)
    profile['year'] = book.publication_year or None
    profile['price'] = book.price or None
    return profile


def _pair_score(a, b, rule):
    """Баллы схожести двух профилей по признакам, включённым в правиле."""
    score = 0
    for name, weight in WEIGHTS.items():
        if rule[name] and a[name] and a[name] == b[name]:
            score += weight
    # Близкие годы издания (если у обеих книг год известен)
    if rule['publication_year'] and a['year'] and b['year']:
        diff = abs(int(a['year']) - int(b['year']))
        if diff <= YEAR_NEAR_DIFF:
            score += WEIGHT_YEAR_NEAR
        elif diff <= YEAR_FAR_DIFF:
            score += WEIGHT_YEAR_FAR
    # Цена в пределах ±N% из правила: min*100 ≥ max*(100-N).
    # Decimal умножаем на целое — без float(), чтобы не терять копейки.
    price_percent = rule['price_percent']
    if price_percent and a['price'] and b['price']:
        low, high = sorted((a['price'], b['price']))
        if high > 0 and low * 100 >= high * (100 - price_percent):
            score += WEIGHT_PRICE
    return score


def _score_threshold(rule):
    """Порог отсечения под правило: 10% от суммы весов включённых признаков.

    Все признаки включены → максимум 139, порог 13: совпадение только по
    «дефолтным» сохранности/аудитории/возрасту/переплёту/языку/бумаге даёт 12
    и не проходит, а направление (15), автор или серия — проходят. Включён
    один признак → порог 1, проходит любое совпадение по нему.
    """
    maximum = 0
    for name, weight in WEIGHTS.items():
        if rule[name]:
            maximum += weight
    if rule['publication_year']:
        maximum += WEIGHT_YEAR_NEAR
    if rule['price_percent']:
        maximum += WEIGHT_PRICE
    return max(1, maximum // 10)


def _candidates():
    """Лёгкие строки каталога витрины для оценки схожести.

    Правила те же, что у api.catalog_books() (is_published + цена > 0), плюс
    наличие: проданные книги (`stock=0`) в рекомендации не попадают (решение
    человека 2026-12-19). Дублировать фильтр приходится, чтобы не было
    циклического импорта (api.py импортирует этот модуль). Тест следит, что
    скрытые, без цены и проданные книги в рекомендации не попадают.
    """
    return (
        Book.objects
        .filter(is_published=True, price__gt=0, stock__gt=0)
        .only(*SCORE_FIELDS)
    )


def _source_profiles(ids, profiles):
    """Профили книг-источников (карточка/корзина), которых нет среди кандидатов.

    Источник может быть проданным (stock=0) — в кандидаты он не попал, но его
    признаки нужны для сравнения: догружаем по id отдельным запросом (только
    для реально отсутствующих id). Скрытые и без цены источники не берём.
    """
    missing = [pk for pk in ids if pk not in profiles]
    if not missing:
        return
    rows = (
        Book.objects
        .filter(pk__in=missing, is_published=True, price__gt=0)
        .only(*SCORE_FIELDS)
    )
    for book in rows:
        profiles[book.pk] = _profile(book)


def _full_books(picked_ids):
    """Полные карточки выбранных книг: один запрос и порядок как в picked_ids."""
    if not picked_ids:
        return []
    rows = Book.objects.filter(pk__in=picked_ids).only(*CARD_FIELDS)
    by_pk = {book.pk: book for book in rows}
    return [by_pk[pk] for pk in picked_ids if pk in by_pk]


def _sort_key(item):
    """Порядок: больше баллов, потом id — детерминированно (для тестов и кэша).

    Все кандидаты в наличии (проданные в рекомендации не попадают), поэтому
    признак наличия в сортировке не нужен.
    """
    book, score = item
    return (-score, book.pk)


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
    """Добор до лимита свежими поступлениями (только книги в наличии).

    Нужен, когда совпадений выше порога меньше трёх: пустой блок хуже, чем
    «ещё новинки». Книги того же жанра сюда попадать не обязаны — они и так
    набрали баллы выше порога (жанр даёт 15) и уже в picked. Уже выбранные
    книги и книги-источники не повторяем; свежие (новые id) выше.
    """
    chosen = {book.pk for book in picked}
    rest = [
        book for book in books
        if book.pk not in excluded and book.pk not in chosen
    ]
    # Свежие поступления — новые id (id растёт с каждой заведённой книгой)
    rest.sort(key=lambda book: -book.pk)
    for book in rest:
        if len(picked) >= limit:
            break
        picked.append(book)
    return picked


def recommend_for_ids(book_ids, limit=RECOMMEND_LIMIT_DEFAULT):
    """Похожие книги для набора книг: одна книга (карточка) или несколько (корзина).

    Для корзины баллы кандидата суммируются по всем книгам корзины: чем больше
    совпадений с разными книгами, тем выше кандидат. Признаки сравнения и
    допуск цены — из правила в админке («Магазин → Рекомендации»). Возвращает
    список ``Book`` с полями карточки (CARD_FIELDS), не длиннее ``limit``.
    id сортируем внутри: набор корзины не должен зависеть от порядка книг
    в запросе (и ключ кэша/ETag тоже).
    """
    ids = clean_ids(book_ids)
    limit = clean_limit(limit)
    if not ids:
        return []

    # Правило из админки: какие признаки включены, допуск цены и порог под них
    rule = active_rule()
    threshold = _score_threshold(rule)

    # 1) оценка схожести по лёгким полям всего каталога (только в наличии)
    books = list(_candidates())
    profiles = {book.pk: _profile(book) for book in books}
    # Книга-источник может быть проданной — её профиль догружаем отдельно
    _source_profiles(ids, profiles)
    sources = [profiles[pk] for pk in ids if pk in profiles]
    if not sources:
        return []

    excluded = set(ids)
    scored = []
    for book in books:
        if book.pk in excluded:
            continue
        profile = profiles[book.pk]
        score = sum(_pair_score(source, profile, rule) for source in sources)
        if score >= threshold:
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
