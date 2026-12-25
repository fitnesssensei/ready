"""
Публикация книг на витрине «Горы книг» (флаг ``Book.is_published``).

В каталог витрины (/api/books/) попадают книги с ``is_published=True`` и
заполненной ценой; команда дополнительно берёт только ``stock > 0`` (проданные
книги на витрине возможны, но публиковать заведомо проданное не нужно).
Все 726 тыс. строк базы на витрину не нужны, поэтому публикация — отдельное
осознанное действие.

Примеры:

    python FFFFAILSSSS/manage.py publish_books --source ozon --limit 500
    python FFFFAILSSSS/manage.py publish_books --genre classic --limit 100 --dry-run
    python FFFFAILSSSS/manage.py publish_books --source ast --unpublish --limit 50
"""

from django.core.management.base import BaseCommand, CommandError
from django.db.models import QuerySet

from admin_panel import constants
from admin_panel.models import Book


class Command(BaseCommand):
    help = 'Ставит или снимает флаг is_published — какие книги видны на витрине'

    def add_arguments(self, parser):
        parser.add_argument(
            '--source', default='',
            help='Источник книг: manual / eksmo / ast. По умолчанию — все.',
        )
        parser.add_argument('--genre', default='', help='Код жанра, например classic.')
        parser.add_argument(
            '--limit', type=int, default=0,
            help='Взять не больше N самых новых книг (0 — без ограничения).',
        )
        parser.add_argument(
            '--unpublish', action='store_true',
            help='Наоборот, снять книги с витрины.',
        )
        parser.add_argument('--dry-run', action='store_true', help='Только показать, что изменится.')

    def handle(self, *args, **options):
        sources = {row[0] for row in constants.SOURCE_CHOICES}
        genres = {row[0] for row in constants.GENRE}

        source = (options['source'] or '').strip()
        if source and source not in sources:
            raise CommandError('Неизвестный источник: ' + source + '. Допустимо: ' + ', '.join(sorted(sources)))

        genre = (options['genre'] or '').strip()
        if genre and genre not in genres:
            raise CommandError('Неизвестный жанр: ' + genre + '. Список — в admin_panel/constants.py')

        queryset: QuerySet = Book.objects.filter(price__gt=0, stock__gt=0)
        if source:
            queryset = queryset.filter(source=source)
        if genre:
            queryset = queryset.filter(genre=genre)

        limit = options['limit']
        if limit > 0:
            ids = list(queryset.order_by('-id').values_list('id', flat=True)[:limit])
            queryset = Book.objects.filter(pk__in=ids)

        publish = not options['unpublish']
        count = queryset.count()

        if options['dry_run']:
            self.stdout.write(
                'dry-run: книг под изменение — {} (is_published={})'.format(count, publish)
            )
            return

        updated = queryset.update(is_published=publish)
        self.stdout.write(self.style.SUCCESS(
            'Книг обновлено: {} (is_published={})'.format(updated, publish)
        ))
