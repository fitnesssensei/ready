"""
Перенос переводчика и иллюстратора из продовой БД (книги, добавленные вручную)
в JSONSS/books.json.

Данные берутся из выгрузки продовой таблицы admin_panel_book (source='manual'):
    /tmp/prod_manual_people.json — выгрузка с сервера, поля:
        sku, isbn, isbn_2, isbn_digits, title, translator, illustrator

Как обновляется books.json:
    illustrator = «Иллюстратор», translator = «Переводчик» — строки как в БД.
    Ключи ставятся после `author_oblozh` (порядок полей модели Book) и
    добавляются ВСЕМ записям, чтобы набор ключей оставался одинаковым;
    пустое значение — пустая строка. Заполняются ТОЛЬКО пустые значения —
    уже стоящие имена не перетираются.

Сопоставление записей — общее с переносом размеров (fill_dims_from_prod.py):
сначала по sku, потом по ISBN (только цифры, ISBN-10 пересчитывается в
ISBN-13). Неоднозначные совпадения пропускаются и попадают в отчёт.

Использование:
    python3 FFFFAILSSSS/fill_people_from_prod.py                    # только отчёт (dry-run)
    python3 FFFFAILSSSS/fill_people_from_prod.py --examples 20
    python3 FFFFAILSSSS/fill_people_from_prod.py --apply            # записать books.json
"""

import argparse
import json
import shutil
import time
from collections import Counter

from fill_dims_from_prod import index_prod, load_json_list, match_book

DEFAULT_BOOKS = 'JSONSS/books.json'
DEFAULT_PROD = '/tmp/prod_manual_people.json'
DEFAULT_BACKUP = '/tmp/books.json.bak-prod-people'

# Поля, которые переносим, и ключ books.json, после которого они встают.
FIELDS = ('illustrator', 'translator')
ANCHOR_KEY = 'author_oblozh'


def clean_text(raw):
    """Значение из БД → строка без хвостовых пробелов (None → '')."""
    return str(raw or '').strip()


def people_values(row):
    """(illustrator, translator) из прод-записи."""
    return clean_text(row.get('illustrator')), clean_text(row.get('translator'))


def build_plan(books, prod_rows, examples=10):
    by_sku, by_isbn = index_prod(prod_rows)
    stats = Counter()
    plan = []          # (индекс записи, illustrator, translator, как нашли)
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

        new_illustrator, new_translator = people_values(row)
        cur_illustrator = clean_text(book.get('illustrator'))
        cur_translator = clean_text(book.get('translator'))

        fill_illustrator = '' if cur_illustrator else new_illustrator
        fill_translator = '' if cur_translator else new_translator
        has_existing = bool(cur_illustrator or cur_translator)

        if not fill_illustrator and not fill_translator:
            stats['nothing_to_fill'] += 1
            if has_existing:
                stats['keep_existing'] += 1
            continue

        if fill_illustrator and fill_translator:
            stats['fill_both'] += 1
        elif fill_illustrator:
            stats['fill_illustrator_only'] += 1
        else:
            stats['fill_translator_only'] += 1
        if has_existing:
            stats['partial_existing_kept'] += 1

        plan.append((index, fill_illustrator, fill_translator, how))
        if len(example_rows) < examples:
            example_rows.append({
                'sku': book.get('sku'),
                'isbn': book.get('isbn'),
                'how': how,
                'now_illustrator': cur_illustrator,
                'new_illustrator': fill_illustrator or cur_illustrator,
                'now_translator': cur_translator,
                'new_translator': fill_translator or cur_translator,
                'publisher': book.get('publisher'),
                'title': str(book.get('title') or '')[:60],
            })

    return plan, stats, example_rows


def with_people_keys(book):
    """Запись с ключами illustrator/translator после `author_oblozh`.

    Пересобирает словарь всегда: даже если ключи уже есть, они должны стоять
    на своём месте, иначе порядок ключей разъедется между записями.
    """
    converted = {}
    inserted = False
    for key, value in book.items():
        if key in FIELDS:
            continue
        converted[key] = value
        if key == ANCHOR_KEY:
            for field in FIELDS:
                converted[field] = book.get(field, '')
            inserted = True
    if not inserted:
        for field in FIELDS:
            converted[field] = book.get(field, '')
    return converted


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
    print(f'  иллюстратор + переводчик:     {stats["fill_both"]}')
    print(f'  только иллюстратор:           {stats["fill_illustrator_only"]}')
    print(f'  только переводчик:            {stats["fill_translator_only"]}')
    print(f'  заполнять нечего:             {stats["nothing_to_fill"]}')
    print(f'  из них уже было значение:     {stats["keep_existing"]}')
    print(f'  частично заполнено (остаток сохранён): {stats["partial_existing_kept"]}')
    print()
    print(f'Строк к изменению: {len(plan)} '
          f'(иллюстратор: {stats["fill_both"] + stats["fill_illustrator_only"]}, '
          f'переводчик: {stats["fill_both"] + stats["fill_translator_only"]})')
    print()
    print(f'Примеры (первые {len(examples)}):')
    for example in examples:
        print(
            f'  sku={example["sku"]} isbn={example["isbn"]} [{example["how"]}] '
            f'илл «{example["now_illustrator"] or "-"}» → «{example["new_illustrator"] or "-"}» '
            f'пер «{example["now_translator"] or "-"}» → «{example["new_translator"] or "-"}» | '
            f'{example["publisher"]} | {example["title"]}'
        )


def apply_plan(books, plan, books_path, backup_path):
    shutil.copy2(books_path, backup_path)
    for index, illustrator, translator, _how in plan:
        if illustrator:
            books[index]['illustrator'] = illustrator
        if translator:
            books[index]['translator'] = translator
    updated = [with_people_keys(book) for book in books]
    with open(books_path, 'w', encoding='utf-8') as target:
        json.dump(updated, target, ensure_ascii=False, indent=2)


def main():
    parser = argparse.ArgumentParser(
        description='Перенос переводчика и иллюстратора из прод-БД в books.json')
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
