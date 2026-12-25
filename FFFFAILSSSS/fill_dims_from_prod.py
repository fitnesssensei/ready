"""
Перенос размеров и веса из продовой БД (книги, добавленные вручную) в
JSONSS/books.json.

Данные берутся из выгрузки продовой таблицы admin_panel_book (source='manual'):
    /tmp/prod_manual_books.json — выгрузка с сервера, поля:
        sku, isbn, isbn_2, isbn_digits, title,
        length (мм, длина), width (мм, ширина), height (мм, толщина),
        weight (г)

Как обновляется books.json:
    length = длина (мм), width = ширина (мм), height = толщина (мм) — строки;
    weight = граммы строкой. Заполняются ТОЛЬКО пустые значения — уже
    стоящие цифры не перетираются.

Сопоставление записей: сначала по sku, потом по ISBN (только цифры,
ISBN-10 пересчитывается в ISBN-13). Неоднозначные совпадения пропускаются
и попадают в отчёт.

Использование:
    python3 FFFFAILSSSS/fill_dims_from_prod.py                      # только отчёт (dry-run)
    python3 FFFFAILSSSS/fill_dims_from_prod.py --examples 20
    python3 FFFFAILSSSS/fill_dims_from_prod.py --apply              # записать books.json
"""

import argparse
import json
import re
import shutil
import time
from collections import Counter
from pathlib import Path

DEFAULT_BOOKS = 'JSONSS/books.json'
DEFAULT_PROD = '/tmp/prod_manual_books.json'
DEFAULT_BACKUP = '/tmp/books.json.bak-prod-dims'

_SPLIT_ISBN_RE = re.compile(r'[,/]')


def isbn_digits(raw):
    """ISBN → только цифры и X (X остаётся, чтобы не ломать ISBN-10)."""
    return ''.join(c for c in str(raw or '').upper() if c.isdigit() or c == 'X')


def isbn10_to_13(digits):
    """ISBN-10 (9 цифр + контрольная) → ISBN-13; для остального None."""
    if len(digits) == 10:
        core = digits[:9]
    elif len(digits) == 9:
        core = digits
    else:
        return None
    if not core.isdigit():
        return None
    body = '978' + core
    total = sum(int(c) * (1 if i % 2 == 0 else 3) for i, c in enumerate(body))
    return body + str((10 - total % 10) % 10)


def isbn_keys(raw):
    """Все ключи ISBN из строки поля: цифры и, если это ISBN-10, его ISBN-13."""
    keys = set()
    for part in _SPLIT_ISBN_RE.split(str(raw or '')):
        digits = isbn_digits(part).replace('X', '')
        if len(digits) in (10, 13):
            keys.add(digits)
            if len(digits) == 10:
                keys.add(isbn10_to_13(digits))
    return keys


def load_json_list(path):
    with open(path, encoding='utf-8') as source:
        rows = json.load(source)
    return rows if isinstance(rows, list) else []


def int_or_none(value):
    if value is None or value == '':
        return None
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return None


def prod_size(row):
    """(length, width, height) из прод-записи: длина, ширина, толщина в мм."""
    length = int_or_none(row.get('length'))
    width = int_or_none(row.get('width'))
    height = int_or_none(row.get('height'))
    return (
        f'{length}' if length else '',
        f'{width}' if width else '',
        f'{height}' if height else '',
    )


def prod_weight(row):
    grams = int_or_none(row.get('weight'))
    return f'{grams}' if grams else None


def index_prod(prod_rows):
    """Индексы прод-записей: по sku и по ISBN (10 и 13 цифр)."""
    by_sku = {}
    by_isbn = {}
    for row in prod_rows:
        sku = str(row.get('sku') or '').strip()
        if sku:
            by_sku.setdefault(sku, []).append(row)
        keys = set(isbn_keys(row.get('isbn')))
        keys.update(isbn_keys(row.get('isbn_2')))
        keys.update(isbn_keys(row.get('isbn_digits')))
        for key in keys:
            by_isbn.setdefault(key, []).append(row)
    return by_sku, by_isbn


def match_book(book, by_sku, by_isbn):
    """Вернуть (список кандидатов, как искали)."""
    sku = str(book.get('sku') or '').strip()
    if sku and sku in by_sku:
        return by_sku[sku], 'sku'
    for key in sorted(isbn_keys(book.get('isbn'))):
        if key in by_isbn:
            return by_isbn[key], 'isbn'
    return [], ''


def build_plan(books, prod_rows, examples=10):
    by_sku, by_isbn = index_prod(prod_rows)
    stats = Counter()
    plan = []          # (индекс записи, новые dimensions, новый weight, как нашли)
    example_rows = []

    for index, book in enumerate(books):
        candidates, how = match_book(book, by_sku, by_isbn)
        if not candidates:
            stats['no_match'] += 1
            continue
        if len(candidates) > 1:
            stats['ambiguous'] += 1
            continue
        stats[f'matched_{how}'] += 1
        row = candidates[0]

        new_length, new_width, new_height = prod_size(row)
        new_weight = prod_weight(row)
        cur_length = str(book.get('length') or '').strip()
        cur_width = str(book.get('width') or '').strip()
        cur_height = str(book.get('height') or '').strip()
        cur_weight = str(book.get('weight') or '').strip()

        fill_length = '' if cur_length else new_length
        fill_width = '' if cur_width else new_width
        fill_height = '' if cur_height else new_height
        fill_weight = '' if cur_weight else (new_weight or '')
        fill_dims = bool(fill_length or fill_width or fill_height)
        has_existing = bool(cur_length or cur_width or cur_height or cur_weight)

        if not fill_dims and not fill_weight:
            stats['nothing_to_fill'] += 1
            if has_existing:
                stats['keep_existing'] += 1
            continue

        if fill_dims and fill_weight:
            stats['fill_both'] += 1
        elif fill_dims:
            stats['fill_dimensions_only'] += 1
        else:
            stats['fill_weight_only'] += 1
        if has_existing:
            stats['partial_existing_kept'] += 1

        plan.append((index, fill_length, fill_width, fill_height, fill_weight, how))
        if len(example_rows) < examples:
            example_rows.append({
                'sku': book.get('sku'),
                'isbn': book.get('isbn'),
                'how': how,
                'now_dimensions': 'X'.join(p for p in (cur_length, cur_width, cur_height) if p),
                'new_dimensions': 'X'.join(
                    p for p in (
                        cur_length or fill_length,
                        cur_width or fill_width,
                        cur_height or fill_height,
                    ) if p
                ),
                'now_weight': cur_weight,
                'new_weight': fill_weight or cur_weight,
                'publisher': book.get('publisher'),
                'title': str(book.get('title') or '')[:60],
            })

    return plan, stats, example_rows


def print_report(plan, stats, examples, prod_count, books_count):
    print(f'Записей в books.json: {books_count}')
    print(f'Записей из прода (source=manual): {prod_count}')
    print()
    print('Сопоставление:')
    print(f'  по sku:                       {stats["matched_sku"]}')
    print(f'  по ISBN:                      {stats["matched_isbn"]}')
    print(f'  неоднозначно (пропущено):     {stats["ambiguous"]}')
    print(f'  не найдено в books.json:      {stats["no_match"]}')
    print()
    print('Что будет заполнено:')
    print(f'  dimensions + weight:          {stats["fill_both"]}')
    print(f'  только dimensions:            {stats["fill_dimensions_only"]}')
    print(f'  только weight:                {stats["fill_weight_only"]}')
    print(f'  заполнять нечего:             {stats["nothing_to_fill"]}')
    print(f'  из них уже было значение:     {stats["keep_existing"]}')
    print(f'  частично заполнено (остаток сохранён): {stats["partial_existing_kept"]}')
    print()
    print(f'Строк к изменению: {len(plan)} '
          f'(dimensions: {stats["fill_both"] + stats["fill_dimensions_only"]}, '
          f'weight: {stats["fill_both"] + stats["fill_weight_only"]})')
    print()
    print(f'Примеры (первые {len(examples)}):')
    for example in examples:
        print(
            f'  sku={example["sku"]} isbn={example["isbn"]} [{example["how"]}] '
            f'dims {example["now_dimensions"] or "-"} → {example["new_dimensions"] or "-"} '
            f'weight {example["now_weight"] or "-"} → {example["new_weight"] or "-"} | '
            f'{example["publisher"]} | {example["title"]}'
        )


def apply_plan(books, plan, books_path, backup_path):
    shutil.copy2(books_path, backup_path)
    for index, length, width, height, weight, _how in plan:
        if length:
            books[index]['length'] = length
        if width:
            books[index]['width'] = width
        if height:
            books[index]['height'] = height
        if weight:
            books[index]['weight'] = weight
    with open(books_path, 'w', encoding='utf-8') as target:
        json.dump(books, target, ensure_ascii=False, indent=2)


def main():
    parser = argparse.ArgumentParser(description='Перенос размеров и веса из прод-БД в books.json')
    parser.add_argument('--books', default=DEFAULT_BOOKS, help='Выгрузка Ozon (JSONSS/books.json)')
    parser.add_argument('--prod', default=DEFAULT_PROD, help='Выгрузка книг source=manual с прода')
    parser.add_argument('--examples', type=int, default=10, help='Сколько примеров показать')
    parser.add_argument('--apply', action='store_true', help='Записать изменения в books.json')
    parser.add_argument('--backup', default=DEFAULT_BACKUP, help='Куда положить бэкап books.json')
    args = parser.parse_args()

    started = time.time()
    books = load_json_list(args.books)
    prod_rows = load_json_list(args.prod)

    plan, stats, examples = build_plan(books, prod_rows, examples=args.examples)
    print_report(plan, stats, examples, len(prod_rows), len(books))
    print(f'\nВремя: {time.time() - started:.1f} с.')

    if args.apply:
        apply_plan(books, plan, args.books, args.backup)
        print(f'Записано в {args.books}; бэкап: {args.backup}')
    else:
        print('books.json не изменялся (dry-run, для записи добавьте --apply).')


if __name__ == '__main__':
    main()
