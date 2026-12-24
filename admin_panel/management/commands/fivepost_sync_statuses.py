"""Management-команда синхронизации статусов 5Post.

Запуск вручную или по cron/systemd timer раз в 60 минут:

    python manage.py fivepost_sync_statuses
    python manage.py fivepost_sync_statuses --dry-run
    python manage.py fivepost_sync_statuses --force

Лимит 5Post: один заказ опрашивается не чаще 1 раза в час; заказы с
fivepost_status_at моложе FIVEPOST_STATUS_SYNC_MINUTES пропускаются,
если не передан --force.
"""

from django.core.management.base import BaseCommand, CommandError

from admin_panel.fivepost_service import FINAL_5POST_STATUSES, sync_statuses
from admin_panel.models import Order
from storefront.fivepost import FivePostError


class Command(BaseCommand):
    help = 'Обновить статусы отправлений 5Post у заказов витрины'

    def add_arguments(self, parser):
        parser.add_argument(
            '--force', action='store_true',
            help='Игнорировать лимит 1 раз в час на заказ',
        )
        parser.add_argument(
            '--dry-run', action='store_true',
            help='Показать, что было бы обновлено, без записи в БД',
        )

    def handle(self, *args, **options):
        orders = (
            Order.objects
            .filter(delivery='fivepost')
            .exclude(fivepost_order_id='')
            .exclude(fivepost_status__in=FINAL_5POST_STATUSES)
            .order_by('pk')
        )
        try:
            stats = sync_statuses(
                orders,
                force=bool(options.get('force')),
                dry_run=bool(options.get('dry_run')),
            )
        except FivePostError as exc:
            raise CommandError(f'Ошибка 5Post: {exc}') from exc
        mode = ' (dry-run, без записи)' if options.get('dry_run') else ''
        for message in stats.get('error_messages') or []:
            self.stderr.write(f'5Post: {message}')
        self.stdout.write(
            f"Статусы 5Post{mode}: проверено {stats['checked']}, "
            f"к обработке {stats['eligible']}, обновлено {stats['updated']}, "
            f"пропущено {stats['skipped']}, ошибок батчей {stats['errors']}"
        )
