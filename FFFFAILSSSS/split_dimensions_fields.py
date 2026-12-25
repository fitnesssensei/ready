"""
Превращает строку `dimensions` в books.json в три поля модели Book:
    length — длина (мм), width — ширина (мм), height — толщина (мм).

Ключи встают на то же место, где была строка `dimensions` (после `year`),
порядок: length, width, height. Пустое значение — пустая строка.

Как разбирается старая строка (перед разбором «х», «x», «×» → «X»):
    «205X125X5»  → длина 205, ширина 125, толщина 5 (порядок как записан);
    «220х170х25» → кириллическая «х» — то же самое;
    «155x28x225» → толщина 28 стоит в середине: длина 225, ширина 155;
    «155x230»    → двух чисел мало: длина 230, ширина 155 (большее — длина).
Меняется только написание, сами числа не правятся.

Использование:
    python3 FFFFAILSSSS/split_dimensions_fields.py            # dry-run, только отчёт
    python3 FFFFAILSSSS/split_dimensions_fields.py --apply    # записать books.json
"""

import argparse
import json
import re
import shutil
import time

DEFAULT_BOOKS = 'JSONSS/books.json'
DEFAULT_BACKUP = '/tmp/books.json.bak-lengthwidthheight'

_SEPARATORS_RE = re.compile(r'[xXхХ×*]')
_DIGITS_ONLY_RE = re.compile(r'^\d+$')


def normalize_separators(raw):
    """«220х170х25» → «220X170X25» (латиница, все разделители — X)."""
    return _SEPARATORS_RE.sub('X', str(raw or '').strip())


def parse_dimensions(raw):
    """Строка размеров → (length, width, height) строками; пусто, если не разобрать."""
    text = normalize_separators(raw)
    if not text:
        return '', '', ''
    parts = [part for part in text.split('X') if part != '']
    if not parts or not all(_DIGITS_ONLY_RE.match(part) for part in parts):
        return '', '', ''
    numbers = [int(part) for part in parts]

    if len(numbers) == 3:
        length, width, thickness = numbers
        # Толщина в середине («155x28x225»): меньше 100 мм и не последним числом.
        smallest = min(numbers)
        if smallest < 100 and numbers.index(smallest) != 2:
            rest = [n for n in numbers if n != smallest]
            length, width, thickness = max(rest), min(rest), smallest
        return str(length), str(width), str(thickness)

    if len(numbers) == 2:
        # Двух чисел мало: большее считаем длиной, меньшее — шириной.
        return str(max(numbers)), str(min(numbers)), ''

    return '', '', ''


def convert_record(record):
    """Запись books.json → запись с length/width/height вместо dimensions."""
    length, width, height = parse_dimensions(record.get('dimensions'))
    converted = {}
    for key, value in record.items():
        if key == 'dimensions':
            converted['length'] = length
            converted['width'] = width
            converted['height'] = height
        else:
            converted[key] = value
    return converted


def build_report(books, examples=20):
    """Сводка: сколько записей с размерами, что получилось из нестандартных строк."""
    stats = {'total': len(books), 'with_dimensions': 0, 'empty': 0,
             'standard': 0, 'legacy': 0, 'unparsed': 0}
    legacy_rows = []
    for record in books:
        raw = str(record.get('dimensions') or '').strip()
        if not raw:
            stats['empty'] += 1
            continue
        stats['with_dimensions'] += 1
        length, width, height = parse_dimensions(raw)
        if not length:
            stats['unparsed'] += 1
        if re.fullmatch(r'\d+X\d+X\d+', raw):
            stats['standard'] += 1
        else:
            stats['legacy'] += 1
            if len(legacy_rows) < examples:
                legacy_rows.append({
                    'sku': record.get('sku'),
                    'before': raw,
                    'after': f'{length}X{width}X{height}',
                })
    return stats, legacy_rows


def print_report(stats, legacy_rows):
    print(f'Записей в books.json: {stats["total"]}')
    print(f'  с размерами: {stats["with_dimensions"]} '
          f'(стандартных {stats["standard"]}, нестандартных {stats["legacy"]})')
    print(f'  без размеров: {stats["empty"]}')
    print(f'  не разобрать: {stats["unparsed"]}')
    if legacy_rows:
        print()
        print(f'Нестандартные строки (первых {len(legacy_rows)}):')
        for row in legacy_rows:
            print(f'  sku={row["sku"]}  «{row["before"]}» → {row["after"]}')


def apply_conversion(books, books_path, backup_path):
    shutil.copy2(books_path, backup_path)
    converted = [convert_record(record) for record in books]
    with open(books_path, 'w', encoding='utf-8') as target:
        json.dump(converted, target, ensure_ascii=False, indent=2)


def main():
    parser = argparse.ArgumentParser(
        description='dimensions → length / width / height (мм) в books.json')
    parser.add_argument('--books', default=DEFAULT_BOOKS, help='Файл выгрузки Ozon')
    parser.add_argument('--examples', type=int, default=20, help='Сколько нестандартных строк показать')
    parser.add_argument('--apply', action='store_true', help='Записать изменения в books.json')
    parser.add_argument('--backup', default=DEFAULT_BACKUP, help='Куда положить бэкап books.json')
    args = parser.parse_args()

    started = time.time()
    with open(args.books, encoding='utf-8') as source:
        books = json.load(source)
    if not isinstance(books, list):
        raise SystemExit(f'{args.books}: ожидался список записей')

    stats, legacy_rows = build_report(books, examples=args.examples)
    print_report(stats, legacy_rows)
    print(f'\nВремя: {time.time() - started:.1f} с.')

    if args.apply:
        apply_conversion(books, args.books, args.backup)
        print(f'Записано в {args.books}; бэкап: {args.backup}')
    else:
        print('books.json не изменялся (dry-run, для записи добавьте --apply).')


if __name__ == '__main__':
    main()
