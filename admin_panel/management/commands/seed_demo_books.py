"""
Демо-каталог для локальной проверки витрины (не для прода).

Берёт 14 демонстрационных лотов из тестовой фикстуры
``knigi/tests/fixtures/catalog.js`` (через node, он нужен только на машине
разработчика) и создаёт их в БД как обычные книги с ``is_published=True``
и служебным артикулом ``DEMO-<id>``.

На саму витрину эти лоты не попадают: страницы не подключают фикстуру,
каталог приходит из ``/api/books/``. Команда нужна, чтобы локальная база
не была пустой до импорта Ozon (PLANSmd/planOzon.md).

    python FFFFAILSSSS/manage.py seed_demo_books --dry-run
    python FFFFAILSSSS/manage.py seed_demo_books
    python FFFFAILSSSS/manage.py seed_demo_books --purge   # удалить демо-лоты
"""

import json
import subprocess
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from admin_panel.models import Book

# Категории демо-каталога → коды жанров constants.GENRE
CATEGORY_TO_GENRE = {
    'Классика': 'classic',
    'Поэзия': 'poetry',
    'История': 'history',
    'Искусство': 'art_culture',
    'Детские': 'early_childhood',
    'Иностранная': 'prose',
}

# Сохранность демо-каталога → коды constants.CONDITION_CHOICES
CONDITION_TO_CODE = {
    'Идеальное': 'excellent',
    'Отличное': 'veriGood',
    'Хорошее': 'good',
}

DEMO_SKU_PREFIX = 'DEMO-'


class Command(BaseCommand):
    help = 'Импортирует 14 демо-книг из knigi/tests/fixtures/catalog.js (только для локальной проверки)'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help='Только показать, что будет создано.')
        parser.add_argument('--purge', action='store_true', help='Удалить демо-книги (sku начинается с DEMO-).')

    def handle(self, *args, **options):
        if options['purge']:
            deleted, _ = Book.objects.filter(sku__startswith=DEMO_SKU_PREFIX).delete()
            self.stdout.write(self.style.SUCCESS(f'Удалено демо-записей: {deleted}'))
            return

        books = self._read_demo_books()
        if options['dry_run']:
            self.stdout.write(f'dry-run: демо-книг в файле — {len(books)}')
            return

        created_count = 0
        with transaction.atomic():
            for item in books:
                sku = DEMO_SKU_PREFIX + str(item['id'])
                defaults = {
                    'title': item['title'],
                    'author': item.get('author', ''),
                    'publisher': item.get('publisher', ''),
                    'publication_year': item.get('year') or None,
                    'pages': item.get('pages') or None,
                    'genre': CATEGORY_TO_GENRE.get(item.get('category'), 'prose'),
                    'condition': CONDITION_TO_CODE.get(item.get('condition'), 'good'),
                    'cover_type': 'hard',
                    'book_type': 'bookinist',
                    'price': item.get('price') or 0,
                    'old_price': item.get('oldPrice') or None,
                    'description': item.get('desc', ''),
                    'stock': 1,
                    'is_published': True,
                    'source': Book.SOURCE_MANUAL,
                }
                _, created = Book.objects.update_or_create(sku=sku, defaults=defaults)
                created_count += int(created)

        total = Book.objects.filter(sku__startswith=DEMO_SKU_PREFIX).count()
        self.stdout.write(self.style.SUCCESS(
            f'Демо-книг создано: {created_count}, всего в базе: {total}'
        ))

    def _data_js_path(self):
        root = Path(getattr(settings, 'BASE_DIR', Path.cwd()))
        path = root / 'knigi' / 'tests' / 'fixtures' / 'catalog.js'
        if not path.is_file():
            raise CommandError(f'Не найден демо-каталог: {path}')
        return path

    def _read_demo_books(self):
        """Фикстура — обычный JS с присваиванием в window; читаем через node."""
        path = self._data_js_path()
        script = (
            'global.window = {};'
            f'require({str(path)!r});'
            'process.stdout.write(JSON.stringify(window.GORY_KNIG_BOOKS || []));'
        )
        try:
            completed = subprocess.run(
                ['node', '-e', script],
                capture_output=True, text=True, timeout=30, check=True,
            )
        except FileNotFoundError as exc:
            raise CommandError('Для демо-каталога нужен node (только локально).') from exc
        except subprocess.CalledProcessError as exc:
            raise CommandError('node не смог прочитать catalog.js: ' + (exc.stderr or '').strip()) from exc

        try:
            books = json.loads(completed.stdout or '[]')
        except json.JSONDecodeError as exc:
            raise CommandError('Не удалось разобрать JSON из catalog.js') from exc
        if not isinstance(books, list) or not books:
            raise CommandError('В catalog.js нет GORY_KNIG_BOOKS')
        return books
