#!/usr/bin/env python
"""Привязка фото из выгрузки магазинов (`shops/`) к книгам «Книги из Ozon».

Фото заливаются в Yandex Object Storage (`storage_s3`), ссылки пишутся в
`Book.photos`. Книга ищется по `артикул_продавца` из `info.json` (это `Book.sku`),
а если его нет — по названию, среди `source='ozon'`; сначала нужен импорт:
`import_ozon_books.py`.

Запуск:
    python FFFFAILSSSS/attach_ozon_photos.py --dry-run      # что будет залито, без загрузки
    python FFFFAILSSSS/attach_ozon_photos.py --limit 3      # пробная партия
    python FFFFAILSSSS/attach_ozon_photos.py                # все найденные папки
    python FFFFAILSSSS/attach_ozon_photos.py --shops shops  # другая папка выгрузки
"""

import argparse
import os
import sys

import django

# Скрипт лежит в FFFFAILSSSS/, проект — в корне: добавляем корень в sys.path,
# иначе django.setup() не найдёт shop_admin.settings.
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'shop_admin.settings')
django.setup()

from admin_panel.ozon_photos import attach_photos, scan_shops  # noqa: E402

DEFAULT_SHOPS_DIR = 'shops'


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description='Заливка фото из shops/ в облако и в Book.photos книг Ozon.',
    )
    parser.add_argument(
        '--shops', default=DEFAULT_SHOPS_DIR,
        help=f'папка выгрузки магазинов (по умолчанию {DEFAULT_SHOPS_DIR})',
    )
    parser.add_argument(
        '--dry-run', action='store_true',
        help='посчитать, ничего не заливать и не записывать',
    )
    parser.add_argument(
        '--limit', type=int, default=None,
        help='обработать только первые N папок книг',
    )
    return parser.parse_args(argv)


def print_report(stats):
    print(f"Папок к обработке: {stats['entries']}")
    print(f"Книг обработано: {stats['books']}")
    print(f'Фото залито: {stats["photos"]}')
    print(f"Нет книги в базе с source='ozon': {stats['missing_book']}")
    if stats['errors']:
        print(f"Ошибок: {len(stats['errors'])}")
        for error in stats['errors'][:20]:
            print(f'  {error}')


def main(argv=None):
    args = parse_args(argv)
    entries = scan_shops(args.shops)
    if not entries:
        print(f'В {args.shops} не найдено папок книг с info.json и фото', file=sys.stderr)
        return 1

    stats = attach_photos(entries, dry_run=args.dry_run, limit=args.limit)
    print_report(stats)
    return 0


if __name__ == '__main__':
    sys.exit(main())
