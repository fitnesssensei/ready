"""Management-команда синхронизации справочника точек выдачи 5Post.

Запуск (1–2 раза в сутки после 06:00 МСК, с учётом лимита 5Post в 3 полные
выгрузки в сутки):

    python manage.py fivepost_sync_points
    python manage.py fivepost_sync_points --dry-run

Команда обновляет локальную таблицу FivePostPoint; витрина и заказ читают
точки из неё и не обращаются к 5Post на каждый запрос покупателя.
"""

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from storefront.fivepost import FivePostError, sync_points_from_api


class Command(BaseCommand):
    help = 'Синхронизировать точки выдачи 5Post в локальный справочник'

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run', action='store_true',
            help='Показать статистику без записи в БД',
        )

    def handle(self, *args, **options):
        # Флаг позволяет выключить синхронизацию без отката кода
        if not getattr(settings, 'FIVEPOST_POINTS_SYNC_ENABLED', True):
            self.stdout.write('Синхронизация точек 5Post выключена настройкой.')
            return
        try:
            stats = sync_points_from_api(dry_run=bool(options.get('dry_run')))
        except FivePostError as exc:
            raise CommandError(f'Ошибка 5Post: {exc}') from exc
        mode = ' (dry-run, без записи)' if options.get('dry_run') else ''
        self.stdout.write(
            f"Точки 5Post{mode}: получено {stats['fetched']}, "
            f"создано {stats['created']}, обновлено {stats['updated']}, "
            f"деактивировано {stats['deactivated']}"
        )
