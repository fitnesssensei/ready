"""
Тесты подготовки 5Post к preprod: настройки склада и команды
fivepost_create_warehouse / fivepost_check (без реальной сети).
"""

import io
import json
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

from admin_panel.fivepost_service import (
    FivePostError, build_warehouse_payload,
)

WAREHOUSE_SETTINGS = {
    'FIVEPOST_WAREHOUSE_LOCATION_ID': 'GoryKnigi-Sochi-1',
    'FIVEPOST_WAREHOUSE_NAME': 'Склад «Горы книг»',
    'FIVEPOST_WAREHOUSE_COUNTRY_ID': 'RU',
    'FIVEPOST_WAREHOUSE_REGION_CODE': '23',
    'FIVEPOST_WAREHOUSE_FEDERAL_DISTRICT': 'Южный федеральный округ',
    'FIVEPOST_WAREHOUSE_REGION': 'Краснодарский край',
    'FIVEPOST_WAREHOUSE_INDEX': '354000',
    'FIVEPOST_WAREHOUSE_CITY': 'Сочи',
    'FIVEPOST_WAREHOUSE_STREET': 'ул. Ленина',
    'FIVEPOST_WAREHOUSE_HOUSE_NUMBER': '1',
    'FIVEPOST_WAREHOUSE_COORDINATES': '43.585, 39.723',
    'FIVEPOST_WAREHOUSE_CONTACT_PHONE': '+79000000000',
    'FIVEPOST_WAREHOUSE_TIMEZONE': '+03:00',
    'FIVEPOST_WAREHOUSE_OPEN_DAYS': '1,2,3',
    'FIVEPOST_WAREHOUSE_OPEN_FROM': '09:00:00',
    'FIVEPOST_WAREHOUSE_OPEN_TILL': '18:00:00',
}


@override_settings(**WAREHOUSE_SETTINGS)
class FivePostWarehousePayloadTests(TestCase):
    def test_build_warehouse_payload(self):
        payload = build_warehouse_payload()
        self.assertEqual(payload['partnerLocationId'], 'GoryKnigi-Sochi-1')
        self.assertEqual(payload['name'], 'Склад «Горы книг»')
        self.assertEqual(payload['countryId'], 'RU')
        self.assertEqual(payload['regionCode'], '23')
        self.assertEqual(payload['federalDistrict'], 'Южный федеральный округ')
        self.assertEqual(payload['index'], '354000')
        self.assertEqual(payload['coordinates'], '43.585, 39.723')
        self.assertEqual(payload['timeZone'], '+03:00')
        self.assertEqual(payload['workingTime'], [
            {'dayNumber': 1, 'timeFrom': '09:00:00', 'timeTill': '18:00:00'},
            {'dayNumber': 2, 'timeFrom': '09:00:00', 'timeTill': '18:00:00'},
            {'dayNumber': 3, 'timeFrom': '09:00:00', 'timeTill': '18:00:00'},
        ])

    @override_settings(
        FIVEPOST_WAREHOUSE_NAME='',
        FIVEPOST_WAREHOUSE_INDEX='',
        FIVEPOST_WAREHOUSE_OPEN_DAYS='',
    )
    def test_build_warehouse_payload_lists_missing_settings(self):
        with self.assertRaises(FivePostError) as ctx:
            build_warehouse_payload()
        self.assertEqual(ctx.exception.code, 'not_configured')
        for name in (
            'FIVEPOST_WAREHOUSE_NAME', 'FIVEPOST_WAREHOUSE_INDEX',
            'FIVEPOST_WAREHOUSE_OPEN_DAYS',
        ):
            self.assertIn(name, ctx.exception.message)

    @override_settings(FIVEPOST_WAREHOUSE_OPEN_DAYS='1,8')
    def test_build_warehouse_payload_rejects_bad_days(self):
        with self.assertRaises(FivePostError) as ctx:
            build_warehouse_payload()
        self.assertEqual(ctx.exception.code, 'not_configured')

    @override_settings(FIVEPOST_WAREHOUSE_OPEN_FROM='9:00')
    def test_build_warehouse_payload_rejects_bad_time(self):
        with self.assertRaises(FivePostError) as ctx:
            build_warehouse_payload()
        self.assertIn('ЧЧ:ММ:СС', ctx.exception.message)

    @override_settings(FIVEPOST_WAREHOUSE_COORDINATES='43.585;39.723')
    def test_build_warehouse_payload_rejects_bad_coordinates(self):
        with self.assertRaises(FivePostError) as ctx:
            build_warehouse_payload()
        self.assertIn('широта, долгота', ctx.exception.message)


@override_settings(**WAREHOUSE_SETTINGS)
class FivePostCreateWarehouseCommandTests(TestCase):
    def test_dry_run_prints_json_without_network(self):
        out = io.StringIO()
        with mock.patch(
            'admin_panel.management.commands.fivepost_create_warehouse.FivePostClient',
            side_effect=AssertionError('сеть не должна вызываться'),
        ):
            call_command('fivepost_create_warehouse', '--dry-run', stdout=out)
        payload = json.loads(out.getvalue())
        self.assertEqual(payload['partnerLocationId'], 'GoryKnigi-Sochi-1')
        self.assertEqual(len(payload['workingTime']), 3)
        self.assertNotIn('FIVEPOST_API_KEY', out.getvalue())

    @override_settings(FIVEPOST_WAREHOUSE_NAME='')
    def test_missing_settings_raises_with_variable_names(self):
        with self.assertRaises(CommandError) as ctx:
            call_command('fivepost_create_warehouse', '--dry-run', stdout=io.StringIO())
        self.assertIn('FIVEPOST_WAREHOUSE_NAME', str(ctx.exception))

    def test_create_warehouse_success(self):
        client = mock.Mock()
        client.create_warehouse.return_value = [{
            'id': '57ff194a-b7b6-8ed4-9951-ddec0c2cee60',
            'status': 'OK', 'description': '',
        }]
        out = io.StringIO()
        with mock.patch(
            'admin_panel.management.commands.fivepost_create_warehouse.FivePostClient',
            return_value=client,
        ):
            call_command('fivepost_create_warehouse', stdout=out)
        client.create_warehouse.assert_called_once()
        self.assertEqual(
            client.create_warehouse.call_args.args[0]['partnerLocationId'],
            'GoryKnigi-Sochi-1',
        )
        text = out.getvalue()
        self.assertIn('57ff194a-b7b6-8ed4-9951-ddec0c2cee60', text)
        self.assertIn('GoryKnigi-Sochi-1', text)
        self.assertIn('менеджеру', text)

    def test_create_warehouse_failed_status_raises(self):
        client = mock.Mock()
        client.create_warehouse.return_value = [{
            'id': 'old-id', 'status': 'FAILED',
            'description': 'Склад с таким идентификатором уже существует',
        }]
        with mock.patch(
            'admin_panel.management.commands.fivepost_create_warehouse.FivePostClient',
            return_value=client,
        ):
            with self.assertRaises(CommandError) as ctx:
                call_command('fivepost_create_warehouse')
        self.assertIn('уже существует', str(ctx.exception))

    def test_create_warehouse_api_error_raises(self):
        client = mock.Mock()
        client.create_warehouse.side_effect = FivePostError(
            'bad warehouse', status_code=500,
        )
        with mock.patch(
            'admin_panel.management.commands.fivepost_create_warehouse.FivePostClient',
            return_value=client,
        ):
            with self.assertRaises(CommandError) as ctx:
                call_command('fivepost_create_warehouse')
        self.assertIn('bad warehouse', str(ctx.exception))


class FivePostCheckCommandTests(TestCase):
    @override_settings(
        FIVEPOST_ENABLED=True,
        FIVEPOST_API_URL='https://api-preprod-omni.x5.ru',
        FIVEPOST_API_KEY='super-secret-api-key',
        FIVEPOST_WAREHOUSE_LOCATION_ID='GoryKnigi-Sochi-1',
        FIVEPOST_WIDGET_API_KEY='widget-key',
        FIVEPOST_WIDGET_SCRIPT_URL='https://fivepost.ru/widget.js',
        DEFAULT_FROM_EMAIL='noreply@goraknig.ru',
        EMAIL_BACKEND='django.core.mail.backends.console.EmailBackend',
    )
    def test_check_offline_does_not_print_secrets(self):
        out = io.StringIO()
        call_command('fivepost_check', stdout=out)
        text = out.getvalue()
        self.assertIn('[OK] FIVEPOST_ENABLED', text)
        self.assertIn('[OK] FIVEPOST_API_KEY', text)
        self.assertIn('[OK] FIVEPOST_WAREHOUSE_LOCATION_ID', text)
        self.assertIn('preprod', text)
        self.assertNotIn('super-secret-api-key', text)

    @override_settings(
        FIVEPOST_ENABLED=False,
        FIVEPOST_API_KEY='', FIVEPOST_WAREHOUSE_LOCATION_ID='',
        FIVEPOST_WIDGET_API_KEY='', FIVEPOST_WIDGET_SCRIPT_URL='',
    )
    def test_check_offline_reports_missing(self):
        out = io.StringIO()
        call_command('fivepost_check', stdout=out)
        text = out.getvalue()
        self.assertIn('[НЕ ЗАПОЛНЕНО] FIVEPOST_ENABLED', text)
        self.assertIn('[НЕ ЗАПОЛНЕНО] FIVEPOST_API_KEY', text)
        self.assertIn('[НЕ ЗАПОЛНЕНО] FIVEPOST_WAREHOUSE_LOCATION_ID', text)

    @override_settings(
        FIVEPOST_ENABLED=True,
        FIVEPOST_API_URL='https://api-preprod-omni.x5.ru',
        FIVEPOST_API_KEY='super-secret-api-key',
        FIVEPOST_WAREHOUSE_LOCATION_ID='GoryKnigi-Sochi-1',
    )
    def test_check_network_success_hides_token(self):
        client = mock.Mock()
        client.get_token.return_value = 'jwt-secret-token'
        client.get_warehouses.return_value = {
            'content': [
                {'partnerLocationId': 'GoryKnigi-Sochi-1'},
                {'partnerLocationId': 'other'},
            ],
            'totalPages': 1,
        }
        client.get_pickup_points_page.return_value = {
            'content': [{'id': 'point-1'}], 'totalPages': 1,
        }
        out = io.StringIO()
        with mock.patch(
            'admin_panel.management.commands.fivepost_check.FivePostClient',
            return_value=client,
        ):
            call_command('fivepost_check', '--network', stdout=out)
        text = out.getvalue()
        self.assertIn('JWT 5Post получен', text)
        self.assertIn('получено 2', text)
        self.assertIn('найден', text)
        self.assertIn('Точки 5Post', text)
        self.assertNotIn('jwt-secret-token', text)
        self.assertNotIn('super-secret-api-key', text)
        client.get_pickup_points_page.assert_called_once_with(
            page_size=1, page_number=0,
        )
        client.get_warehouses.assert_called_once_with(page=0)

    @override_settings(
        FIVEPOST_ENABLED=True,
        FIVEPOST_API_URL='https://api-preprod-omni.x5.ru',
        FIVEPOST_API_KEY='super-secret-api-key',
        FIVEPOST_WAREHOUSE_LOCATION_ID='GoryKnigi-Sochi-1',
    )
    def test_check_network_warehouses_pagination(self):
        client = mock.Mock()
        client.get_token.return_value = 'jwt-secret-token'
        client.get_warehouses.side_effect = [
            {
                'content': [{'partnerLocationId': f'other-{i}'} for i in range(20)],
                'totalPages': 2,
            },
            {
                'content': [{'partnerLocationId': 'GoryKnigi-Sochi-1'}],
                'totalPages': 2,
            },
        ]
        client.get_pickup_points_page.return_value = {'content': [], 'totalPages': 1}
        out = io.StringIO()
        with mock.patch(
            'admin_panel.management.commands.fivepost_check.FivePostClient',
            return_value=client,
        ):
            call_command('fivepost_check', '--network', stdout=out)
        text = out.getvalue()
        self.assertIn('получено 21', text)
        self.assertIn('найден', text)
        self.assertEqual(client.get_warehouses.call_count, 2)

    @override_settings(FIVEPOST_API_KEY='')
    def test_check_network_without_api_key_raises(self):
        with self.assertRaises(CommandError):
            call_command('fivepost_check', '--network', stdout=io.StringIO())

    @override_settings(
        FIVEPOST_API_KEY='super-secret-api-key',
        FIVEPOST_API_URL='https://api-preprod-omni.x5.ru',
    )
    def test_check_network_api_error_raises(self):
        client = mock.Mock()
        client.get_token.side_effect = FivePostError('401 token', code='401')
        with mock.patch(
            'admin_panel.management.commands.fivepost_check.FivePostClient',
            return_value=client,
        ):
            with self.assertRaises(CommandError) as ctx:
                call_command('fivepost_check', '--network', stdout=io.StringIO())
        self.assertIn('401 token', str(ctx.exception))
