"""Разовая команда создания склада партнёра в 5Post.

Значения берутся из настроек FIVEPOST_WAREHOUSE_* (`.env`):

    python manage.py fivepost_create_warehouse --dry-run
    python manage.py fivepost_create_warehouse

Секретный API key не выводится. После успеха partnerLocationId остаётся
в FIVEPOST_WAREHOUSE_LOCATION_ID; UUID склада 5Post нужно сообщить
менеджеру 5Post для создания связки с РЦ.
"""

import json

from django.core.management.base import BaseCommand, CommandError

from admin_panel.fivepost_service import build_warehouse_payload
from storefront.fivepost import FivePostClient, FivePostError


class Command(BaseCommand):
    help = 'Создать склад партнёра в 5Post по настройкам FIVEPOST_WAREHOUSE_*'

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run', action='store_true',
            help='Показать JSON склада без отправки в 5Post',
        )

    def handle(self, *args, **options):
        try:
            payload = build_warehouse_payload()
        except FivePostError as exc:
            raise CommandError(str(exc)) from exc
        if options.get('dry_run'):
            self.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2))
            return
        try:
            result = FivePostClient().create_warehouse(payload)
        except FivePostError as exc:
            raise CommandError(f'Ошибка 5Post: {exc}') from exc
        rows = result if isinstance(result, list) else [result]
        rows = [row for row in rows if isinstance(row, dict)]
        if not rows:
            raise CommandError('5Post не вернул результат создания склада')
        for row in rows:
            status = str(row.get('status') or '')
            if status.upper() != 'OK':
                description = str(
                    row.get('description') or status or 'неизвестная ошибка'
                )
                raise CommandError(f'5Post не создал склад: {description}')
            self.stdout.write(
                f"Склад 5Post создан: id={row.get('id', '')}, "
                f"partnerLocationId={payload['partnerLocationId']}"
            )
        self.stdout.write(
            'UUID склада 5Post сообщите менеджеру 5Post для связки с РЦ; '
            'FIVEPOST_WAREHOUSE_LOCATION_ID в .env оставьте как есть.'
        )
