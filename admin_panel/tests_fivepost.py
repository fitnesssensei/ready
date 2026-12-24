"""
Тесты интеграции 5Post: этап 1 — схема данных, способ доставки, настройки.

Без сети и без реального API: проверяем модель, справочник точек, выбор
способа «5Post»; приём заказа и валидация точки проверяются в
storefront.tests.OrderApiTests.
"""

from decimal import Decimal
from uuid import uuid4

from django.conf import settings
from django.db import IntegrityError, transaction
from django.test import TestCase

from admin_panel import constants
from admin_panel.models import FivePostPoint, Order


class FivePostSchemaTests(TestCase):
    """Схема БД и константы для 5Post."""

    def test_delivery_choices_have_fivepost(self):
        # Способ должен быть в едином списке (его использует и модель, и API)
        choices = dict(constants.DELIVERY_CHOICES)
        self.assertIn('fivepost', choices)
        self.assertEqual(choices['fivepost'], '5Post: постамат или ПВЗ')
        # Старые способы не потерялись
        self.assertIn('courier', choices)
        self.assertIn('post', choices)
        self.assertIn('pickup', choices)

    def test_point_type_labels(self):
        labels = constants.FIVEPOST_POINT_TYPE_LABELS
        self.assertEqual(labels['POSTAMAT'], 'Постамат')
        self.assertEqual(labels['ISSUE_POINT'], 'Пункт выдачи')
        self.assertEqual(labels['TOBACCO'], 'Касса магазина')

    def test_order_fivepost_fields_store_point_snapshot(self):
        """В заказе сохраняются снимок точки и поля отправления."""
        point_uuid = str(uuid4())
        order = Order.objects.create(
            customer_name='Анна',
            phone='+79000000000',
            delivery='fivepost',
            total=Decimal('1000.00'),
            fivepost_point_id=point_uuid,
            fivepost_point_mdm='OM123456',
            fivepost_point_name='Постамат у дома',
            fivepost_point_address='Сочи, ул. Ленина, 1',
            fivepost_point_city='Сочи',
            fivepost_point_type='POSTAMAT',
            fivepost_sender_order_id='GK-000001',
            fivepost_order_id='11111111-1111-1111-1111-111111111111',
            fivepost_barcode='99970000000001',
            fivepost_status='NEW',
            fivepost_execution_status='CREATED',
            fivepost_mile_type='LAST_MILE',
            delivery_cost=Decimal('0.00'),
        )
        order.refresh_from_db()
        self.assertEqual(order.delivery, 'fivepost')
        self.assertEqual(order.fivepost_point_id, point_uuid)
        self.assertEqual(order.fivepost_point_address, 'Сочи, ул. Ленина, 1')
        self.assertEqual(order.fivepost_point_mdm, 'OM123456')
        self.assertEqual(order.fivepost_barcode, '99970000000001')
        self.assertEqual(order.fivepost_order_id, '11111111-1111-1111-1111-111111111111')
        self.assertEqual(order.fivepost_status_at, None)

    def test_fivepost_point_model_and_active_filter(self):
        """Справочник точек хранит UUID, адрес и фильтруется по активности/городу."""
        active_id = uuid4()
        inactive_id = uuid4()
        FivePostPoint.objects.create(
            point_id=active_id,
            mdm_code='OM000001',
            name='Постамат в Пятёрочке',
            partner_name='5Post',
            point_type='POSTAMAT',
            full_address='Сочи, ул. Ленина, 1',
            city='Сочи',
            region='Краснодарский край',
            zip_code='354000',
            lat=43.5855,
            lon=39.7231,
            work_hours=[{'day': 'MON', 'opensAt': '08:00:00', 'closesAt': '22:00:00'}],
            multiplace_delivery_allowed=False,
            is_active=True,
        )
        FivePostPoint.objects.create(
            point_id=inactive_id,
            name='Закрытый ПВЗ',
            city='Сочи',
            point_type='ISSUE_POINT',
            is_active=False,
        )
        active = list(FivePostPoint.objects.filter(is_active=True, city='Сочи'))
        self.assertEqual([p.point_id for p in active], [active_id])
        point = active[0]
        self.assertEqual(point.zip_code, '354000')
        self.assertEqual(point.point_type, 'POSTAMAT')

    def test_settings_exist_and_have_safe_types(self):
        """Настройки 5Post и почты читаются из окружения с безопасными дефолтами."""
        for name in (
            'FIVEPOST_ENABLED', 'FIVEPOST_API_URL', 'FIVEPOST_API_KEY',
            'FIVEPOST_WAREHOUSE_LOCATION_ID', 'FIVEPOST_VAT', 'FIVEPOST_PREPAID',
            'FIVEPOST_POINTS_SYNC_ENABLED', 'FIVEPOST_TIMEOUT',
            'FIVEPOST_WIDGET_API_KEY', 'FIVEPOST_WIDGET_SCRIPT_URL',
            'EMAIL_BACKEND', 'EMAIL_TIMEOUT', 'DEFAULT_FROM_EMAIL',
        ):
            self.assertTrue(hasattr(settings, name), f'нет настройки {name}')
        self.assertIsInstance(settings.FIVEPOST_ENABLED, bool)
        self.assertIsInstance(settings.FIVEPOST_VAT, int)
        self.assertIsInstance(settings.FIVEPOST_PREPAID, bool)
        self.assertIsInstance(settings.FIVEPOST_POINTS_SYNC_ENABLED, bool)
        self.assertIsInstance(settings.EMAIL_TIMEOUT, int)

    def test_fivepost_defaults_do_not_share_mutable_work_hours(self):
        """work_hours по умолчанию — отдельный список у каждого объекта."""
        first = FivePostPoint(point_id=uuid4())
        second = FivePostPoint(point_id=uuid4())
        self.assertEqual(first.work_hours, [])
        first.work_hours.append({'day': 'MON'})
        self.assertEqual(second.work_hours, [])

    def test_fivepost_point_id_is_unique(self):
        """UUID точки уникален: дубль из выгрузки не создаст вторую запись."""
        point_id = uuid4()
        FivePostPoint.objects.create(point_id=point_id, name='Точка 1')
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                FivePostPoint.objects.create(point_id=point_id, name='Точка 2')

    def test_order_defaults_for_new_fields(self):
        """Старые/новые заказы получают пустые поля 5Post и нулевую доставку."""
        order = Order.objects.create(
            customer_name='Анна', phone='+79000000000', delivery='courier',
        )
        self.assertEqual(order.fivepost_point_id, '')
        self.assertEqual(order.fivepost_order_id, '')
        self.assertEqual(order.fivepost_barcode, '')
        self.assertEqual(order.fivepost_status, '')
        self.assertIsNone(order.fivepost_status_at)
        self.assertEqual(order.delivery_cost, Decimal('0'))

    def test_fivepost_point_str_and_ordering(self):
        """Сортировка справочника и читаемое имя точки."""
        FivePostPoint.objects.create(
            point_id=uuid4(), city='Сочи', name='Б', full_address='Адрес Б',
        )
        FivePostPoint.objects.create(
            point_id=uuid4(), city='Адлер', name='А', full_address='Адрес А',
        )
        first = FivePostPoint.objects.first()
        self.assertEqual(first.city, 'Адлер')
        self.assertIn(first.city, str(first))
        self.assertIn(first.name, str(first))
