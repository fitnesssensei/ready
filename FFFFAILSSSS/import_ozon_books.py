#!/usr/bin/env python
"""Импорт книг из выгрузки Ozon в раздел «Книги из Ozon» (source='ozon').

Запуск (см. PLANSmd/planOzon.md §6):
    python FFFFAILSSSS/import_ozon_books.py --dry-run                 # отчёт по маппингу, БД не трогаем
    python FFFFAILSSSS/import_ozon_books.py --limit 5                 # пробная партия
    python FFFFAILSSSS/import_ozon_books.py --file JSONSS/books.json   # боевой прогон
    python FFFFAILSSSS/import_ozon_books.py --force                    # повторный прогон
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

from django.core.management.base import CommandError  # noqa: E402

from admin_panel.ozon_import import (  # noqa: E402
    DEFAULT_SOURCE_FILE,
    import_rows,
    load_rows,
)


def parse_args(argv=None):
    """Аргументы командной строки (§6): файл, поведение и защита от повтора."""
    parser = argparse.ArgumentParser(
        description='Импорт книг Ozon из JSON в раздел «Книги из Ozon».',
    )
    parser.add_argument(
        '--file', default=DEFAULT_SOURCE_FILE,
        help=f'путь к выгрузке (по умолчанию {DEFAULT_SOURCE_FILE})',
    )
    parser.add_argument(
        '--dry-run', action='store_true',
        help='только отчёт по маппингу, в базу не пишем',
    )
    parser.add_argument(
        '--limit', type=int, default=None,
        help='взять только первые N записей',
    )
    parser.add_argument(
        '--force', action='store_true',
        help="разрешить повторный прогон поверх книг с source='ozon'",
    )
    return parser.parse_args(argv)


def print_report(stats):
    """Печатает отчёт прогона: счётчики, несмапленные значения, первые записи."""
    print(f"Записей в файле: {stats['total_in_file']}")
    print(f'Взято к обработке: {stats["selected"]}')
    print(f'Подготовлено: {stats["prepared"]}')
    print(f"Уже было в базе (source='ozon'): {stats['existing_before']}")
    print('Создано: ' + ('— (--dry-run)' if stats['dry_run'] else str(stats['created'])))

    if stats['problems']:
        print('\nНе смаппилось:')
        for field, values in sorted(stats['problems'].items()):
            for value, count in sorted(values.items(), key=lambda item: -item[1]):
                print(f'  {field}: {value!r} — {count}')
    else:
        print('\nВсе значения смаппились.')

    if stats['sample']:
        print('\nПервые записи для глазной проверки:')
        for record in stats['sample']:
            print(f'  {record}')


def main(argv=None):
    args = parse_args(argv)
    try:
        rows = load_rows(args.file)
        stats = import_rows(
            rows, dry_run=args.dry_run, limit=args.limit, force=args.force,
        )
    except FileNotFoundError:
        print(f'Файл не найден: {args.file}', file=sys.stderr)
        return 1
    except CommandError as error:
        print(f'Ошибка: {error}', file=sys.stderr)
        return 2

    print_report(stats)
    return 0


if __name__ == '__main__':
    sys.exit(main())
