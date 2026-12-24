"""Проверка готовности настроек 5Post перед preprod/продом.

По умолчанию только проверяет `.env`/настройки (сеть не трогает):

    python manage.py fivepost_check

С флагом --network дополнительно проверяет JWT, список складов и выдачу
точек (только чтение, без создания заказов):

    python manage.py fivepost_check --network

Секретный API key, JWT и персональные данные не выводятся.
"""

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from storefront.fivepost import FivePostClient, FivePostError


class Command(BaseCommand):
    help = 'Проверить готовность настроек и доступов 5Post'

    def add_arguments(self, parser):
        parser.add_argument(
            '--network', action='store_true',
            help='Проверить JWT, склады и точки запросами к 5Post (без записи)',
        )

    def _print_row(self, label, ok, hint=''):
        mark = 'OK' if ok else 'НЕ ЗАПОЛНЕНО'
        suffix = f' ({hint})' if hint else ''
        self.stdout.write(f'[{mark}] {label}{suffix}')

    def _load_warehouses(self, client, max_pages=100):
        """Собрать склады постранично (5Post отдаёт по 20 на страницу)."""
        rows = []
        page = 0
        while page < max_pages:
            data = client.get_warehouses(page=page)
            if isinstance(data, list):
                batch = data
                total_pages = 1
            elif isinstance(data, dict):
                batch = data.get('content') or data.get('warehouses') or []
                try:
                    total_pages = max(1, int(data.get('totalPages') or 1))
                except (TypeError, ValueError):
                    total_pages = 1
            else:
                batch = []
                total_pages = 1
            rows.extend(row for row in batch if isinstance(row, dict))
            page += 1
            if page >= total_pages:
                break
            if len(batch) < 20 and not isinstance(data, dict):
                break
        return rows

    def handle(self, *args, **options):
        api_key_set = bool(getattr(settings, 'FIVEPOST_API_KEY', ''))
        warehouse_set = bool(
            getattr(settings, 'FIVEPOST_WAREHOUSE_LOCATION_ID', '')
        )
        widget_set = bool(
            getattr(settings, 'FIVEPOST_WIDGET_API_KEY', '')
            and getattr(settings, 'FIVEPOST_WIDGET_SCRIPT_URL', '')
        )
        email_backend = str(getattr(settings, 'EMAIL_BACKEND', ''))
        smtp = 'smtp' in email_backend.lower()
        email_host_set = bool(getattr(settings, 'EMAIL_HOST', '')) if smtp else True
        api_url = str(getattr(settings, 'FIVEPOST_API_URL', '') or '')

        self._print_row('FIVEPOST_ENABLED', bool(settings.FIVEPOST_ENABLED))
        self._print_row(
            'FIVEPOST_API_URL',
            bool(api_url),
            'preprod' if 'preprod' in api_url else ('prod' if api_url else ''),
        )
        self._print_row('FIVEPOST_API_KEY', api_key_set)
        self._print_row(
            'FIVEPOST_WAREHOUSE_LOCATION_ID', warehouse_set,
        )
        self._print_row(
            'FIVEPOST_WIDGET_API_KEY + FIVEPOST_WIDGET_SCRIPT_URL',
            widget_set, 'необязательно — есть запасной список точек',
        )
        self._print_row(
            'DEFAULT_FROM_EMAIL',
            bool(getattr(settings, 'DEFAULT_FROM_EMAIL', '')),
        )
        self._print_row(
            'EMAIL_HOST (для SMTP)', email_host_set,
            'SMTP' if smtp else 'console/другой backend',
        )

        if not options.get('network'):
            self.stdout.write(
                'Офлайн-проверка завершена. Для сетевой проверки: '
                '--network (после заполнения ключа и склада).'
            )
            return
        if not api_key_set:
            raise CommandError(
                'Нет FIVEPOST_API_KEY — сетевая проверка невозможна.'
            )
        if not api_url:
            raise CommandError('Нет FIVEPOST_API_URL.')
        try:
            client = FivePostClient()
            client.get_token()
            self.stdout.write('[OK] JWT 5Post получен (токен не выводится)')
            rows = self._load_warehouses(client)
            partner_id = str(
                getattr(settings, 'FIVEPOST_WAREHOUSE_LOCATION_ID', '') or ''
            )
            found = any(
                isinstance(row, dict)
                and str(row.get('partnerLocationId') or '') == partner_id
                for row in rows
            )
            self.stdout.write(
                f'[OK] Склады 5Post: получено {len(rows)}, '
                f'нужный partnerLocationId: '
                f'{"найден" if found else "не найден"}'
            )
            page = client.get_pickup_points_page(page_size=1, page_number=0)
            content = page.get('content') if isinstance(page, dict) else page
            self.stdout.write(
                f'[OK] Точки 5Post: запрос выполнен, '
                f'на странице {len(content) if isinstance(content, list) else 0}'
            )
        except FivePostError as exc:
            raise CommandError(f'Сетевая проверка 5Post: {exc}') from exc
