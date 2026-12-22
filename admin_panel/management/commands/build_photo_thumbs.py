"""Management-команда фоновой сборки превью WebP 480px для фото книг в облаке.

Что делает (шаг 2 плана веса витрины, PLANSmd/planVesVitriny.md):
1. Идёт по книгам с облачными фото в `Book.photos` (ключ выводит из ссылки).
2. Если превью уже есть (`head_object` на `.../thumbs/NN.webp`) — пропускает:
   повторный запуск идемпотентен (S3-имена детерминированы, immutable).
3. Иначе скачивает оригинал (`get_object`), делает WebP шириной `--width`
   (без апскейла, EXIF-поворот) и кладёт рядом с оригиналом:
   `book_photos/<папка>/thumbs/NN.webp`, тот же `Cache-Control: immutable`.
4. Одна ошибка не останавливает прогон: фото уходит в счётчик ошибок.

Локальные пути (`book_photos/...`) и чужие ссылки пропускаются: превью
делается только для объектов нашего бакета (их и отдаёт API).

Запуск (5190 фото ≈ 15–30 мин по сети — фоном):
    nohup python manage.py build_photo_thumbs > thumb.log 2>&1 &
    python manage.py build_photo_thumbs --dry-run
    python manage.py build_photo_thumbs --limit 20
    python manage.py build_photo_thumbs --sku 978-5-04-123456-7 --force
"""

from django.core.management.base import BaseCommand, CommandError

from admin_panel import storage_s3
from admin_panel.models import Book


class Command(BaseCommand):
    help = (
        'Собирает превью WebP 480px для облачных фото книг в Object Storage '
        '(book_photos/<папка>/thumbs/NN.webp)'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Только посчитать: что уже есть и что будет собрано, без скачивания и загрузки',
        )
        parser.add_argument(
            '--limit',
            type=int,
            default=0,
            help='Обработать не более N книг (0 — все)',
        )
        parser.add_argument(
            '--sku',
            action='append',
            default=[],
            help='Обработать только указанные артикулы (можно несколько раз)',
        )
        parser.add_argument(
            '--force',
            action='store_true',
            help='Пересобрать превью, даже если оно уже есть в бакете',
        )
        parser.add_argument(
            '--width',
            type=int,
            default=storage_s3.THUMB_WIDTH,
            help=f'Ширина превью в пикселях (по умолчанию {storage_s3.THUMB_WIDTH})',
        )
        parser.add_argument(
            '--batch-size',
            type=int,
            default=100,
            help='Размер порции чтения из БД и прогресса (по умолчанию 100)',
        )

    def handle(self, *args, **options):
        dry_run = options['dry_run']
        limit = options['limit']
        skus = options['sku']
        force = options['force']
        width = options['width'] or storage_s3.THUMB_WIDTH
        batch_size = options['batch_size'] or 100

        # Без флага и ключей команда молча ничего бы не сделала — лучше явная ошибка.
        if not storage_s3.is_enabled():
            raise CommandError(
                'Загрузка в Object Storage выключена: включите PHOTO_S3_ENABLED '
                'и заполните YC_S3_* в .env'
            )

        queryset = Book.objects.only('id', 'sku', 'photos').exclude(photos__isnull=True)
        if skus:
            queryset = queryset.filter(sku__in=skus)
        queryset = queryset.order_by('id')

        stats = {'books': 0, 'photos': 0, 'created': 0, 'exists': 0,
                 'skipped': 0, 'errors': 0}

        # Постранично по id, без server-side курсора (.iterator()): на некоторых
        # конфигурациях PostgreSQL/pgbouncer именованные курсоры «исчезают»
        # между чанками (psycopg2.errors.InvalidCursorName).
        last_id = 0
        while True:
            batch = list(queryset.filter(id__gt=last_id)[:batch_size])
            if not batch:
                break
            for book in batch:
                last_id = book.id
                if not book.photos:
                    continue
                if limit and stats['books'] >= limit:
                    break
                stats['books'] += 1
                self._process_book(book, stats, dry_run=dry_run, force=force, width=width)
                if stats['books'] % batch_size == 0:
                    self.stdout.write(
                        f'  ... обработано книг: {stats["books"]}, фото: {stats["photos"]}'
                    )
            if limit and stats['books'] >= limit:
                break

        self._report(stats, dry_run)

    def _process_book(self, book, stats, dry_run=False, force=False, width=None):
        """Обрабатывает фото одной книги; ошибка считается, но не роняет прогон."""
        width = width or storage_s3.THUMB_WIDTH
        for photo in book.photos or []:
            if not isinstance(photo, str) or not photo:
                stats['skipped'] += 1
                continue
            key = storage_s3.object_key_from_photo_url(photo)
            if key is None:
                # Локальный путь или чужая ссылка — не наш бакет, превью не для них.
                stats['skipped'] += 1
                continue
            stats['photos'] += 1
            thumb_key = storage_s3.thumb_key_for(key)
            try:
                # Идемпотентность: уже собранное превью второй раз не делаем.
                if not force and storage_s3.object_exists(thumb_key):
                    stats['exists'] += 1
                    continue
            except storage_s3.PhotoStorageError as exc:
                stats['errors'] += 1
                self.stderr.write(f'  ✗ {key}: {exc}')
                continue
            if dry_run:
                stats['created'] += 1
                self.stdout.write(f'  → {key} → {thumb_key}')
                continue
            try:
                data = storage_s3.download_book_photo(key)
                storage_s3.upload_book_thumb(photo, data, width=width)
            except storage_s3.PhotoStorageError as exc:
                stats['errors'] += 1
                self.stderr.write(f'  ✗ {key}: {exc}')
                continue
            stats['created'] += 1

    def _report(self, stats, dry_run):
        """Итоговая сводка: цифры + подсказка, что делать при ошибках."""
        prefix = '📊 [dry-run] ' if dry_run else '✅ '
        created_label = 'к созданию' if dry_run else 'создано'
        self.stdout.write(
            prefix
            + f'книг: {stats["books"]}, '
            + f'фото: {stats["photos"]}, '
            + f'{created_label}: {stats["created"]}, '
            + f'уже есть: {stats["exists"]}, '
            + f'пропущено: {stats["skipped"]}, '
            + f'ошибок: {stats["errors"]}'
        )
        if stats['errors']:
            self.stdout.write(self.style.WARNING(
                'Часть превью не собрана — исправьте ошибки выше и запустите команду ещё раз.'
            ))
        elif dry_run:
            self.stdout.write('Запустите без --dry-run, чтобы собрать превью.')
        else:
            self.stdout.write(self.style.SUCCESS('Готово.'))
