"""
Отчёт о покрытии: сколько книг из JSONSS/books.json можно заполнить
размерами и весом из локальных баз проекта (без сети и без правки файла).

Источники (только чтение):
    vBaze/JSON_AST_server/AST_book.json — каталог АСТ: format («135, 208» = ш x д), weight (кг)
    vBaze/Sexmo_books.json              — каталог Эксмо: format («125x165 мм»), thickness («20 мм»)

Скрипт НИЧЕГО не записывает в books.json: он только считает покрытие и
показывает примеры сопоставления. Целевые поля записи (как в модели Book):
    length — длина (мм), width — ширина (мм), height — толщина (мм)
    weight — граммы строкой
Старую строку `dimensions` («длинаXширинаXтолщина») скрипт тоже понимает.

Использование:
    python FFFFAILSSSS/report_book_dims.py
    python FFFFAILSSSS/report_book_dims.py --examples 20
    python FFFFAILSSSS/report_book_dims.py --out /tmp/dims_report.json
"""

import argparse
import json
import re
import sys
import time
from pathlib import Path

DEFAULT_BOOKS = 'JSONSS/books.json'
DEFAULT_AST = 'vBaze/JSON_AST_server/AST_book.json'
DEFAULT_SEXMO = 'vBaze/Sexmo_books.json'

# Строка каталога Эксмо в Sexmo_books.json — поля лежат на отдельных строках,
# поэтому читаем файл построчно и вытаскиваем нужные три поля регуляркой.
_SEXMO_FIELD_RE = re.compile(r'"(isbn|format|thickness)":\s*"([^"]*)"')
# Конец объекта в форматированном JSON — «},» или «}».
_SEXMO_END_RE = re.compile(r'^\s*},?\s*$')
# «135, 208» — формат каталога АСТ (ширина, длина), допускаем пробелы и точки.
_AST_FORMAT_RE = re.compile(r'^\s*(\d+(?:[.,]\d+)?)\s*[,xх×]\s*(\d+(?:[.,]\d+)?)\s*$', re.IGNORECASE)
# «125x165 мм» — формат каталога Эксмо.
_SEXMO_FORMAT_RE = re.compile(r'(\d+(?:[.,]\d+)?)\s*[xх×]\s*(\d+(?:[.,]\d+)?)', re.IGNORECASE)
# «20 мм» — толщина блока.
_NUMBER_RE = re.compile(r'(\d+(?:[.,]\d+)?)')


def isbn_digits(raw):
    """ISBN → только цифры (None и пустое дают пустую строку)."""
    return ''.join(c for c in str(raw or '') if c.isdigit())


def isbn10_to_13(digits):
    """ISBN-10 (9 цифр + контрольная) → ISBN-13; для остального None.

    Контрольный символ ISBN-10 может быть «X» (10) — он не попадает в
    строку цифр, поэтому принимаем и 9 цифр (X отброшен), и 10.
    """
    if len(digits) == 10:
        core = digits[:9]
    elif len(digits) == 9:
        core = digits
    else:
        return None
    body = '978' + core
    total = sum(int(d) * (1 if i % 2 == 0 else 3) for i, d in enumerate(body))
    check = (10 - total % 10) % 10
    return f'{body}{check}'


def isbn_keys(raw):
    """Все ключи, под которыми книгу можно искать в каталогах (только цифры).

    Для ISBN-10 добавляем пересчитанный ISBN-13: каталоги АСТ и Эксмо
    хранят 13-значные номера, а в books.json полно букинистики с ISBN-10.
    """
    digits = isbn_digits(raw)
    if not digits:
        return []
    keys = [digits]
    if len(digits) in (9, 10):
        converted = isbn10_to_13(digits)
        if converted:
            keys.append(converted)
    return keys


def _to_mm(raw):
    """Число из строки → целые миллиметры (0 и отрицательные отбрасываем)."""
    match = _NUMBER_RE.search(str(raw or ''))
    if not match:
        return None
    value = float(match.group(1).replace(',', '.'))
    if value <= 0:
        return None
    return int(round(value))


def parse_format(raw):
    """Формат каталога → (длина, ширина) в мм.

    В обоих каталогах первое число — ширина, второе — длина (высота книги).
    В books.json размеры записаны наоборот: сначала длина, потом ширина,
    поэтому пара сразу разворачивается под целевой порядок.
    """
    match = _AST_FORMAT_RE.match(str(raw or ''))
    if not match:
        match = _SEXMO_FORMAT_RE.search(str(raw or ''))
        if not match:
            return None, None
    width = float(match.group(1).replace(',', '.'))
    length = float(match.group(2).replace(',', '.'))
    if width <= 0 or length <= 0:
        return None, None
    return int(round(length)), int(round(width))


def parse_thickness_mm(raw):
    """«20 мм» → 20; пустое и нулевое → None."""
    return _to_mm(raw)


def parse_weight_grams(raw):
    """Вес из каталога АСТ → граммы.

    В каталоге вес в килограммах строкой («0.302»), поэтому значения
    меньше 10 считаем килограммами и переводим в граммы. Значения
    от 10 и больше уже похожи на граммы — оставляем как есть.
    """
    match = _NUMBER_RE.search(str(raw or ''))
    if not match:
        return None
    value = float(match.group(1).replace(',', '.'))
    if value <= 0:
        return None
    if value < 10:
        value *= 1000
    return int(round(value))


def current_dimensions(book):
    """Размеры записи строкой: новые поля length/width/height или старая `dimensions`.

    В books.json размеры лежат тремя полями модели Book (мм). Старую строку
    «длинаXширинаXтолщина» тоже понимаем — она осталась в старых выгрузках.
    """
    parts = [
        str(book.get(field) or '').strip()
        for field in ('length', 'width', 'height')
    ]
    if any(parts):
        return 'X'.join(part for part in parts if part)
    return str(book.get('dimensions') or '').strip()


def format_dimensions(length, width, thickness):
    """Три размера → строка «длинаXширинаXтолщина» (толщина может быть None).

    Пустая строка, если нет хотя бы длины и ширины.
    """
    if not length or not width:
        return ''
    if thickness:
        return f'{int(length)}X{int(width)}X{int(thickness)}'
    return f'{int(length)}X{int(width)}'


def build_ast_index(rows):
    """Записи каталога АСТ → {ISBN-цифры: {'length', 'width', 'weight'}}.

    Один ISBN может встретиться несколько раз: пустые поля не затирают
    уже найденные значения.
    """
    index = {}
    for row in rows or []:
        keys = isbn_keys(row.get('isbn'))
        if not keys:
            continue
        length, width = parse_format(row.get('format'))
        weight = parse_weight_grams(row.get('weight'))
        if not (length or width or weight):
            continue
        for key in keys:
            entry = index.setdefault(key, {'length': None, 'width': None, 'weight': None})
            entry['length'] = entry['length'] or length
            entry['width'] = entry['width'] or width
            entry['weight'] = entry['weight'] or weight
    return index


def scan_sexmo_index(path, wanted=None):
    """Построчный скан Sexmo_books.json (349 МБ) → индекс по ISBN.

    wanted — множество ISBN-цифр, которые вообще нужны: если оно задано,
    в индекс попадают только они, память не растёт. Файл читаем
    построчно, потому что целиком в память он не влезает.
    """
    index = {}
    current = {}
    with open(path, encoding='utf-8') as source:
        for line in source:
            match = _SEXMO_FIELD_RE.search(line)
            if match:
                current[match.group(1)] = match.group(2)
            if _SEXMO_END_RE.match(line):
                keys = isbn_keys(current.get('isbn'))
                length, width = parse_format(current.get('format'))
                thickness = parse_thickness_mm(current.get('thickness'))
                if keys and (length or thickness):
                    for key in keys:
                        if wanted and key not in wanted:
                            continue
                        entry = index.setdefault(
                            key, {'length': None, 'width': None, 'thickness': None},
                        )
                        entry['length'] = entry['length'] or length
                        entry['width'] = entry['width'] or width
                        entry['thickness'] = entry['thickness'] or thickness
                current = {}
    return index


def load_books(path):
    """books.json → список записей (ожидается JSON-список)."""
    with open(path, encoding='utf-8') as source:
        rows = json.load(source)
    if not isinstance(rows, list):
        raise SystemExit(f'{path}: ожидался список записей, получено {type(rows).__name__}')
    return rows


def _find(index, keys):
    """Первое совпадение по ключам ISBN (сначала точный номер, потом ISBN-13)."""
    for key in keys:
        entry = index.get(key)
        if entry:
            return entry
    return None


def propose(book, ast_index, sexmo_index):
    """Что можно предложить книге из локальных каталогов.

    Возвращает словарь с итоговыми dimensions/weight и источником.
    Существующие значения книги не перетираются: если поле уже заполнено,
    предложение по нему пустое.
    """
    keys = isbn_keys(book.get('isbn'))
    ast = _find(ast_index, keys) or {}
    sexmo = _find(sexmo_index, keys) or {}

    length = sexmo.get('length') or ast.get('length')
    width = sexmo.get('width') or ast.get('width')
    thickness = sexmo.get('thickness')
    weight = ast.get('weight')

    source = ''
    if length and width:
        if sexmo.get('length') and sexmo.get('width'):
            source = 'sexmo'
        else:
            source = 'ast'
    dimensions = format_dimensions(length, width, thickness)

    needs_dims = not current_dimensions(book)
    needs_weight = not (book.get('weight') or '').strip()

    return {
        'matched': bool(ast or sexmo),
        # Толщину без длины и ширины не предлагаем: это огрызок размера.
        'dimensions': dimensions if (needs_dims and dimensions) else '',
        'dimensions_source': source if (needs_dims and dimensions) else '',
        'weight': str(weight) if (needs_weight and weight) else '',
        'proposed_by': source if (needs_dims and dimensions) else ('ast' if (needs_weight and weight) else ''),
    }


def build_report(books, ast_index, sexmo_index, examples=10):
    """Сводка покрытия по всем книгам + примеры сопоставления."""
    stats = {
        'total': len(books),
        'has_isbn': 0,
        'no_isbn': 0,
        'unique_isbn': 0,
        'already_dimensions': 0,
        'already_weight': 0,
        'already_nothing': 0,
        'get_dimensions_full': 0,   # длина + ширина + толщина
        'get_dimensions_pair': 0,   # только длина + ширина
        'get_weight': 0,
        'get_nothing': 0,
        'by_source': {},
        'no_match_by_publisher': {},
    }
    seen_isbn = set()
    sample = []

    for book in books:
        digits = isbn_digits(book.get('isbn'))
        if digits:
            stats['has_isbn'] += 1
            seen_isbn.add(digits)
        else:
            stats['no_isbn'] += 1
        has_dims = current_dimensions(book)
        has_weight = (book.get('weight') or '').strip()
        if has_dims:
            stats['already_dimensions'] += 1
        if has_weight:
            stats['already_weight'] += 1
        if not has_dims and not has_weight:
            stats['already_nothing'] += 1

        item = propose(book, ast_index, sexmo_index)
        if item['dimensions']:
            parts = item['dimensions'].split('X')
            key = 'get_dimensions_full' if len(parts) == 3 else 'get_dimensions_pair'
            stats[key] += 1
            source = item['dimensions_source']
            stats['by_source'][source] = stats['by_source'].get(source, 0) + 1
        if item['weight']:
            stats['get_weight'] += 1
        # «Ничего не находится» — только про пустые книги: те, у которых
        # оба поля уже заполнены, в этот счётчик не попадают.
        if not item['dimensions'] and not item['weight'] and not has_dims and not has_weight:
            stats['get_nothing'] += 1
            publisher = book.get('publisher') or '—'
            stats['no_match_by_publisher'][publisher] = (
                stats['no_match_by_publisher'].get(publisher, 0) + 1
            )
        if (item['dimensions'] or item['weight']) and len(sample) < examples:
            sample.append({
                'sku': book.get('sku'),
                'isbn': book.get('isbn'),
                'title': (book.get('title') or '')[:60],
                'publisher': book.get('publisher'),
                'now_dimensions': current_dimensions(book) or book.get('dimensions'),
                'now_weight': book.get('weight'),
                'new_dimensions': item['dimensions'],
                'new_weight': item['weight'],
                'source': item['proposed_by'],
            })

    stats['unique_isbn'] = len(seen_isbn)
    top = sorted(stats['no_match_by_publisher'].items(), key=lambda kv: -kv[1])[:10]
    stats['no_match_by_publisher'] = dict(top)
    return {'stats': stats, 'examples': sample}


def print_report(report, ast_size, sexmo_size):
    """Отчёт в человекочитаемом виде."""
    stats = report['stats']
    print(f'Книг в books.json:               {stats["total"]}')
    print(f'  с ISBN:                        {stats["has_isbn"]} (уникальных {stats["unique_isbn"]})')
    print(f'  без ISBN:                      {stats["no_isbn"]}')
    print(f'  уже с dimensions / weight:     {stats["already_dimensions"]} / {stats["already_weight"]}')
    print(f'  без обоих полей:               {stats["already_nothing"]}')
    print()
    print(f'Записей в индексе АСТ:           {ast_size}')
    print(f'Записей в индексе Эксмо:         {sexmo_size}')
    print()
    print('Что можно заполнить из локальных каталогов:')
    print(f'  dimensions полностью (3 числа):  {stats["get_dimensions_full"]}')
    print(f'  dimensions только длина+ширина:  {stats["get_dimensions_pair"]}')
    print(f'  weight (граммы):                 {stats["get_weight"]}')
    print(f'  ничего не находится:             {stats["get_nothing"]}')
    print(f'  источник dimensions:             {stats["by_source"]}')
    print()
    print('Топ издателей без совпадений:')
    for publisher, count in stats['no_match_by_publisher'].items():
        print(f'  {count:4d}  {publisher}')
    print()
    print(f'Примеры сопоставления (первые {len(report["examples"])}):')
    for example in report['examples']:
        print(
            f'  sku={example["sku"]} isbn={example["isbn"]} [{example["source"]}] '
            f'dims {example["now_dimensions"] or "-"} → {example["new_dimensions"] or "-"} '
            f'weight {example["now_weight"] or "-"} → {example["new_weight"] or "-"} | '
            f'{example["publisher"]} | {example["title"]}'
        )


def main():
    parser = argparse.ArgumentParser(description='Отчёт покрытия размерами и весом (books.json не изменяется)')
    parser.add_argument('--books', default=DEFAULT_BOOKS, help='Выгрузка Ozon')
    parser.add_argument('--ast', default=DEFAULT_AST, help='Каталог АСТ')
    parser.add_argument('--sexmo', default=DEFAULT_SEXMO, help='Каталог Эксмо')
    parser.add_argument('--examples', type=int, default=10, help='Сколько примеров показать')
    parser.add_argument('--out', default='', help='Куда сохранить отчёт в JSON (по умолчанию только stdout)')
    args = parser.parse_args()

    started = time.time()
    books = load_books(args.books)

    # Каталог АСТ — обычный JSON, читается целиком.
    ast_rows = []
    if Path(args.ast).exists():
        with open(args.ast, encoding='utf-8') as source:
            ast_rows = json.load(source)
        if not isinstance(ast_rows, list):
            ast_rows = []
    ast_index = build_ast_index(ast_rows)

    # Каталог Эксмо — 349 МБ, поэтому только построчный скан и только нужные ISBN.
    wanted = set()
    for book in books:
        wanted.update(isbn_keys(book.get('isbn')))
    sexmo_index = {}
    if Path(args.sexmo).exists():
        print(f'Сканирую {args.sexmo} ({Path(args.sexmo).stat().st_size // 1048576} МБ)...', file=sys.stderr)
        sexmo_index = scan_sexmo_index(args.sexmo, wanted)

    report = build_report(books, ast_index, sexmo_index, examples=args.examples)
    print_report(report, len(ast_index), len(sexmo_index))
    print(f'\nВремя: {time.time() - started:.1f} с; books.json не изменялся.')
    if args.out:
        with open(args.out, 'w', encoding='utf-8') as target:
            json.dump(report, target, ensure_ascii=False, indent=2)
        print(f'Отчёт сохранён: {args.out}')


if __name__ == '__main__':
    main()
