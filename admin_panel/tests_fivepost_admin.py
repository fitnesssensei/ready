"""
Тесты этапа 4 интеграции 5Post: сервис, команда, админка.

Реальная сеть не используется: клиент 5Post подменяется Fake-объектами;
письма — locmem backend Django. Время в тестах задаётся явно.
"""

import io
import zipfile
from datetime import datetime, timedelta, timezone as dt_timezone
from decimal import Decimal
from unittest import mock

from django.contrib.auth.models import Permission, User
from django.core import mail
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.utils import timezone

from admin_panel import constants
from admin_panel.fivepost_service import (
    FivePostError, cancel_shipment, create_shipment,
    fivepost_requires_attention, get_labels_data,
    map_fivepost_status_to_order_status, send_track_email, sync_statuses,
    tracking_url,
)
from admin_panel.models import Order


def make_order(**kwargs):
    """Создать заказ с номером GK-... и заполненными полями 5Post."""
    defaults = {
        'customer_name': 'Анна Петрова',
        'phone': '+79000000000',
        'email': 'anna@example.ru',
        'delivery': 'fivepost',
        'status': 'confirmed',
        'total': Decimal('1000.00'),
        'fivepost_point_id': '11111111-1111-1111-1111-111111111111',
        'fivepost_point_name': 'Постамат у дома',
        'fivepost_point_address': 'Сочи, ул. Ленина, 1',
        'fivepost_point_city': 'Сочи',
        'fivepost_point_type': 'POSTAMAT',
    }
    defaults.update(kwargs)
    order = Order.objects.create(**defaults)
    if not order.number:
        order.assign_number()
    return order


class FakeClient:
    """Mock FivePostClient: записывает вызовы и возвращает заданные ответы."""

    def __init__(self, *, create_result=None, status_rows=None,
                 cancel_result=None, label_result=None, error=None):
        self.create_result = create_result
        self.status_rows = status_rows if status_rows is not None else []
        self.cancel_result = cancel_result
        self.label_result = label_result
        self.error = error
        self.create_calls = []
        self.status_calls = []
        self.cancel_calls = []
        self.label_calls = []

    def create_order(self, order, sender_order_id=None):
        self.create_calls.append((order.pk, sender_order_id))
        if self.error:
            raise self.error
        return self.create_result or {
            'created': True,
            'order_id': '22222222-2222-2222-2222-222222222222',
            'sender_order_id': sender_order_id,
            'barcodes': ['99970000000001'],
        }

    def get_order_status(self, sender_order_ids):
        self.status_calls.append(list(sender_order_ids))
        if self.error:
            raise self.error
        return self.status_rows

    def cancel_order(self, sender_order_id):
        self.cancel_calls.append(sender_order_id)
        if self.error:
            raise self.error
        return self.cancel_result or {'status': 'ok'}

    def get_label(self, sender_order_ids, fmt='PDF'):
        self.label_calls.append((list(sender_order_ids), fmt))
        if self.error:
            raise self.error
        return self.label_result or (b'%PDF-1.7', {'Content-Type': 'application/pdf'})


class FivePostStatusMappingTests(TestCase):
    def test_status_mapping_to_order_status(self):
        self.assertEqual(map_fivepost_status_to_order_status('IN_PROCESS'), 'shipped')
        self.assertEqual(map_fivepost_status_to_order_status('in_process'), 'shipped')
        self.assertEqual(map_fivepost_status_to_order_status('DONE'), 'done')
        self.assertEqual(map_fivepost_status_to_order_status('CANCELLED'), 'cancelled')
        self.assertEqual(map_fivepost_status_to_order_status('INTERRUPTED'), 'cancelled')
        # REJECTED не конечный и не меняет статус заказа автоматически
        for status in ('NEW', 'APPROVED', 'REJECTED', 'UNCLAIMED', 'PROBLEM', ''):
            self.assertIsNone(map_fivepost_status_to_order_status(status))
        self.assertTrue(fivepost_requires_attention('REJECTED'))
        self.assertTrue(fivepost_requires_attention('UNCLAIMED'))
        self.assertTrue(fivepost_requires_attention('PROBLEM'))
        self.assertFalse(fivepost_requires_attention('IN_PROCESS'))

    def test_tracking_url_by_order_number(self):
        order = make_order(number='GK-000123')
        self.assertEqual(
            tracking_url(order), 'https://fivepost.ru/tracking?id=GK-000123',
        )


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class FivePostCreateShipmentTests(TestCase):
    def setUp(self):
        mail.outbox = []

    def test_create_shipment_saves_fields_and_sends_track_email(self):
        order = make_order(number='GK-000123')
        client = FakeClient()
        result = create_shipment(order, client=client)

        self.assertTrue(result['created'])
        self.assertEqual(client.create_calls, [(order.pk, 'GK-000123')])
        order.refresh_from_db()
        self.assertEqual(order.fivepost_sender_order_id, 'GK-000123')
        self.assertEqual(order.fivepost_order_id, '22222222-2222-2222-2222-222222222222')
        self.assertEqual(order.fivepost_barcode, '99970000000001')
        self.assertEqual(order.fivepost_status, 'NEW')
        self.assertEqual(order.fivepost_error, '')

        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        self.assertEqual(message.to, ['anna@example.ru'])
        self.assertIn('GK-000123', message.subject)
        self.assertIn('https://fivepost.ru/tracking?id=GK-000123', message.body)
        self.assertIn('Сочи, ул. Ленина, 1', message.body)

    def test_create_shipment_blocks_repeat_locally(self):
        order = make_order(
            number='GK-000124',
            fivepost_order_id='22222222-2222-2222-2222-222222222222',
        )
        client = FakeClient()
        with self.assertRaises(FivePostError) as ctx:
            create_shipment(order, client=client)
        self.assertEqual(ctx.exception.code, 'already_created')
        self.assertEqual(client.create_calls, [])

    def test_create_shipment_duplicate_recovered_saves_order_id(self):
        order = make_order(number='GK-000125')
        client = FakeClient(create_result={
            'created': False,
            'order_id': '33333333-3333-3333-3333-333333333333',
            'sender_order_id': 'GK-000125',
            'barcodes': [],
        })
        create_shipment(order, client=client)
        order.refresh_from_db()
        self.assertEqual(order.fivepost_order_id, '33333333-3333-3333-3333-333333333333')
        self.assertEqual(order.fivepost_barcode, '')
        self.assertEqual(len(mail.outbox), 1)

    def test_create_shipment_api_error_saved_without_raise_side_effects(self):
        order = make_order(number='GK-000126')
        client = FakeClient(error=FivePostError('bad field', status_code=400))
        with self.assertRaises(FivePostError):
            create_shipment(order, client=client)
        order.refresh_from_db()
        self.assertEqual(order.fivepost_error, 'bad field')
        self.assertEqual(order.fivepost_order_id, '')
        self.assertEqual(mail.outbox, [])

    def test_create_shipment_requires_fivepost_delivery(self):
        order = make_order(number='GK-000127', delivery='courier')
        with self.assertRaises(FivePostError) as ctx:
            create_shipment(order, client=FakeClient())
        self.assertEqual(ctx.exception.code, 'bad_delivery')

    def test_create_shipment_requires_new_or_confirmed_status(self):
        for status_value in ('shipped', 'done', 'cancelled'):
            order = make_order(
                number=f'GK-00013{status_value[0]}', status=status_value,
            )
            client = FakeClient()
            with self.assertRaises(FivePostError) as ctx:
                create_shipment(order, client=client)
            self.assertEqual(ctx.exception.code, 'bad_status')
            self.assertEqual(client.create_calls, [])

    def test_send_track_email_skips_empty_and_survives_smtp_error(self):
        order = make_order(number='GK-000128', email='')
        self.assertFalse(send_track_email(order))
        self.assertEqual(mail.outbox, [])

        order.email = 'anna@example.ru'
        with mock.patch(
            'admin_panel.fivepost_service.send_mail',
            side_effect=RuntimeError('smtp down'),
        ):
            self.assertFalse(send_track_email(order))
        # сбой почты не должен ломать создание отправления
        client = FakeClient()
        order2 = make_order(number='GK-000129')
        with mock.patch(
            'admin_panel.fivepost_service.send_mail',
            side_effect=RuntimeError('smtp down'),
        ):
            create_shipment(order2, client=client)
        order2.refresh_from_db()
        self.assertEqual(order2.fivepost_order_id, '22222222-2222-2222-2222-222222222222')


class FivePostStatusSyncTests(TestCase):
    def test_sync_updates_fields_and_maps_order_status(self):
        now = datetime(2026, 12, 24, 12, 0, tzinfo=dt_timezone.utc)
        in_process = make_order(
            number='GK-000201', fivepost_order_id='uuid-201',
            fivepost_sender_order_id='GK-000201', fivepost_status='NEW',
        )
        done = make_order(
            number='GK-000202', fivepost_order_id='uuid-202',
            fivepost_sender_order_id='GK-000202', fivepost_status='NEW',
            status='shipped',
        )
        cancelled = make_order(
            number='GK-000203', fivepost_order_id='uuid-203',
            fivepost_sender_order_id='GK-000203', fivepost_status='NEW',
        )
        rejected = make_order(
            number='GK-000204', fivepost_order_id='uuid-204',
            fivepost_sender_order_id='GK-000204', fivepost_status='NEW',
        )
        client = FakeClient(status_rows=[
            {
                'status': 'IN_PROCESS', 'orderId': 'uuid-201',
                'senderOrderId': 'GK-000201',
                'executionStatus': 'SORTED_IN_WAREHOUSE',
                'changeDate': '2026-12-24T11:00:00+03:00',
                'mileType': 'LAST_MILE',
            },
            {
                'status': 'DONE', 'orderId': 'uuid-202',
                'senderOrderId': 'GK-000202',
                'executionStatus': 'DELIVERED',
                'changeDate': '2026-12-24T11:30:00+03:00',
            },
            {
                'status': 'CANCELLED', 'senderOrderId': 'GK-000203',
                'changeDate': '2026-12-24T10:00:00+03:00',
            },
            {
                'status': 'REJECTED', 'senderOrderId': 'GK-000204',
                'executionStatus': 'REJECTED',
                'errorDesc': 'Pickup Point is not found',
                'changeDate': '2026-12-24T09:00:00+03:00',
            },
        ])
        stats = sync_statuses(
            [in_process, done, cancelled, rejected], now=now, client=client,
        )
        self.assertEqual(stats['updated'], 4)
        self.assertEqual(stats['errors'], 0)

        in_process.refresh_from_db()
        self.assertEqual(in_process.status, 'shipped')
        self.assertEqual(in_process.fivepost_status, 'IN_PROCESS')
        self.assertEqual(
            in_process.fivepost_execution_status, 'SORTED_IN_WAREHOUSE',
        )
        self.assertEqual(in_process.fivepost_mile_type, 'LAST_MILE')
        # fivepost_status_at — время нашего опроса, чтобы работал лимит 1 раз/час
        self.assertEqual(in_process.fivepost_status_at, now)
        self.assertEqual(in_process.fivepost_error, '')

        done.refresh_from_db()
        self.assertEqual(done.status, 'done')
        self.assertEqual(done.fivepost_status, 'DONE')
        cancelled.refresh_from_db()
        self.assertEqual(cancelled.status, 'cancelled')
        rejected.refresh_from_db()
        # REJECTED не конечный: статус заказа не меняем, причину показываем
        self.assertEqual(rejected.status, 'confirmed')
        self.assertEqual(rejected.fivepost_status, 'REJECTED')
        self.assertEqual(rejected.fivepost_error, 'Pickup Point is not found')

    def test_sync_rate_limit_force_and_skip_rules(self):
        now = datetime(2026, 12, 24, 12, 0, tzinfo=dt_timezone.utc)
        fresh = make_order(
            number='GK-000211', fivepost_order_id='uuid-211',
            fivepost_sender_order_id='GK-000211', fivepost_status='NEW',
            fivepost_status_at=now - timedelta(minutes=30),
        )
        old = make_order(
            number='GK-000212', fivepost_order_id='uuid-212',
            fivepost_sender_order_id='GK-000212', fivepost_status='NEW',
            fivepost_status_at=now - timedelta(hours=2),
        )
        final = make_order(
            number='GK-000213', fivepost_order_id='uuid-213',
            fivepost_sender_order_id='GK-000213', fivepost_status='DONE',
        )
        no_id = make_order(number='GK-000214', fivepost_status='NEW')
        courier = make_order(number='GK-000215', delivery='courier')

        client = FakeClient(status_rows=[{
            'status': 'IN_PROCESS', 'senderOrderId': 'GK-000212',
        }])
        stats = sync_statuses(
            [fresh, old, final, no_id, courier], now=now, client=client,
        )
        self.assertEqual(client.status_calls, [['GK-000212']])
        self.assertEqual(stats['eligible'], 1)
        self.assertEqual(stats['updated'], 1)
        self.assertEqual(stats['skipped'], 4)

        client2 = FakeClient(status_rows=[])
        sync_statuses([fresh], now=now, force=True, client=client2)
        self.assertEqual(client2.status_calls, [['GK-000211']])

        # После успешного опроса повторный запуск в пределах часа пропускает
        client3 = FakeClient(status_rows=[])
        stats3 = sync_statuses([old], now=now, client=client3)
        self.assertEqual(client3.status_calls, [])
        self.assertEqual(stats3['skipped'], 1)

    def test_sync_dry_run_does_not_save(self):
        now = datetime(2026, 12, 24, 12, 0, tzinfo=dt_timezone.utc)
        order = make_order(
            number='GK-000221', fivepost_order_id='uuid-221',
            fivepost_sender_order_id='GK-000221', fivepost_status='NEW',
        )
        client = FakeClient(status_rows=[{
            'status': 'DONE', 'senderOrderId': 'GK-000221',
        }])
        stats = sync_statuses([order], now=now, dry_run=True, client=client)
        self.assertEqual(stats['updated'], 1)
        order.refresh_from_db()
        self.assertEqual(order.fivepost_status, 'NEW')
        self.assertEqual(order.status, 'confirmed')
        self.assertIsNone(order.fivepost_status_at)

    def test_sync_batches_and_matches_by_order_id(self):
        now = datetime(2026, 12, 24, 12, 0, tzinfo=dt_timezone.utc)
        orders = [
            make_order(
                number=f'GK-00023{i}', fivepost_order_id=f'uuid-23{i}',
                fivepost_sender_order_id=f'GK-00023{i}', fivepost_status='NEW',
            ) for i in range(3)
        ]
        rows = [{
            'status': 'IN_PROCESS', 'orderId': f'uuid-23{i}',
            'senderOrderId': f'GK-00023{i}',
        } for i in range(3)]
        client = FakeClient(status_rows=rows)
        with mock.patch('admin_panel.fivepost_service.STATUS_SYNC_BATCH_SIZE', 2):
            stats = sync_statuses(orders, now=now, client=client)
        self.assertEqual([len(call) for call in client.status_calls], [2, 1])
        self.assertEqual(stats['updated'], 3)

    def test_sync_client_error_is_counted_without_crash(self):
        now = datetime(2026, 12, 24, 12, 0, tzinfo=dt_timezone.utc)
        order = make_order(
            number='GK-000241', fivepost_order_id='uuid-241',
            fivepost_sender_order_id='GK-000241', fivepost_status='NEW',
        )
        client = FakeClient(error=FivePostError('5Post недоступен', status_code=500))
        stats = sync_statuses([order], now=now, client=client)
        self.assertEqual(stats['errors'], 1)
        self.assertEqual(stats['error_messages'], ['5Post недоступен'])
        self.assertEqual(stats['updated'], 0)


class FivePostCancelTests(TestCase):
    def test_cancel_shipment_success_sets_cancelled(self):
        order = make_order(
            number='GK-000301', fivepost_order_id='uuid-301',
            fivepost_sender_order_id='GK-000301', fivepost_status='APPROVED',
        )
        client = FakeClient(cancel_result={'status': 'cancelled'})
        result = cancel_shipment(order, client=client)
        self.assertEqual(result, {'status': 'cancelled'})
        self.assertEqual(client.cancel_calls, ['GK-000301'])
        order.refresh_from_db()
        self.assertEqual(order.fivepost_status, 'CANCELLED')
        self.assertEqual(order.status, 'cancelled')
        self.assertIsNotNone(order.fivepost_status_at)
        self.assertEqual(order.fivepost_error, '')

    def test_cancel_forbidden_statuses_do_not_call_api(self):
        for status in ('NEW', 'DONE', 'CANCELLED'):
            order = make_order(
                number=f'GK-00031{status[0]}',
                fivepost_order_id=f'uuid-{status}',
                fivepost_sender_order_id=f'GK-00031{status[0]}',
                fivepost_status=status,
            )
            client = FakeClient()
            with self.assertRaises(FivePostError) as ctx:
                cancel_shipment(order, client=client)
            self.assertEqual(ctx.exception.code, 'cancel_forbidden')
            self.assertEqual(client.cancel_calls, [])

    def test_cancel_api_error_saved_and_no_shipment_raises(self):
        order = make_order(
            number='GK-000321', fivepost_order_id='uuid-321',
            fivepost_sender_order_id='GK-000321', fivepost_status='APPROVED',
        )
        client = FakeClient(error=FivePostError('cancel denied', status_code=400))
        with self.assertRaises(FivePostError):
            cancel_shipment(order, client=client)
        order.refresh_from_db()
        self.assertEqual(order.fivepost_error, 'cancel denied')
        self.assertEqual(order.fivepost_status, 'APPROVED')

        no_shipment = make_order(number='GK-000322', fivepost_status='')
        with self.assertRaises(FivePostError) as ctx:
            cancel_shipment(no_shipment, client=FakeClient())
        self.assertEqual(ctx.exception.code, 'no_shipment')


def make_zip_bytes(entries):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as archive:
        for name, content in entries.items():
            archive.writestr(name, content)
    return buffer.getvalue()


class FivePostLabelsTests(TestCase):
    def make_ready_order(self, number):
        order = make_order(
            number=number, fivepost_order_id=f'uuid-{number}',
            fivepost_sender_order_id=number, fivepost_status='NEW',
        )
        Order.objects.filter(pk=order.pk).update(
            updated_at=timezone.now() - timedelta(seconds=31),
        )
        order.refresh_from_db()
        return order

    def test_label_requires_created_shipment_and_30_seconds(self):
        not_created = make_order(number='GK-000401')
        with self.assertRaises(FivePostError) as ctx:
            get_labels_data([not_created], client=FakeClient())
        self.assertEqual(ctx.exception.code, 'label_not_ready')

        recent = make_order(
            number='GK-000402', fivepost_order_id='uuid-402',
            fivepost_sender_order_id='GK-000402',
        )
        with self.assertRaises(FivePostError) as ctx:
            get_labels_data([recent], client=FakeClient())
        self.assertEqual(ctx.exception.code, 'label_not_ready')

    def test_label_pdf_success(self):
        order = self.make_ready_order('GK-000403')
        client = FakeClient(label_result=(
            b'%PDF-1.7 label', {'Content-Type': 'application/pdf; charset=binary'},
        ))
        body, content_type, filename = get_labels_data([order], client=client)
        self.assertEqual(body, b'%PDF-1.7 label')
        self.assertEqual(content_type, 'application/pdf')
        self.assertEqual(filename, 'fivepost-GK-000403.pdf')
        self.assertEqual(client.label_calls, [(['GK-000403'], 'PDF')])

    def test_label_zip_results_txt_error_raises(self):
        order = self.make_ready_order('GK-000404')
        body = make_zip_bytes({
            'results.txt': 'Ошибка: точка выдачи не найдена',
        })
        client = FakeClient(label_result=(
            body, {'Content-Type': 'application/zip'},
        ))
        with self.assertRaises(FivePostError) as ctx:
            get_labels_data([order], client=client)
        self.assertEqual(ctx.exception.code, 'label_error')
        self.assertIn('Ошибка: точка выдачи не найдена', ctx.exception.message)

    def test_label_zip_with_pdf_and_ok_returns_zip(self):
        order = self.make_ready_order('GK-000405')
        body = make_zip_bytes({
            'label.pdf': b'%PDF-1.7',
            'results.txt': 'OK',
        })
        client = FakeClient(label_result=(
            body, {'Content-Type': 'application/zip'},
        ))
        result_body, content_type, filename = get_labels_data([order], client=client)
        self.assertEqual(result_body, body)
        self.assertEqual(content_type, 'application/zip')
        self.assertEqual(filename, 'fivepost-labels.zip')

    def test_label_json_error_with_http_200_raises(self):
        order = self.make_ready_order('GK-000406')
        client = FakeClient(label_result=(
            b'{"errorCode":"401","errorMsg":"Invalid or Expired token"}',
            {'Content-Type': 'application/json'},
        ))
        with self.assertRaises(FivePostError) as ctx:
            get_labels_data([order], client=client)
        self.assertEqual(ctx.exception.code, '401')
        self.assertIn('Invalid or Expired token', ctx.exception.message)

    def test_label_zip_without_pdf_mentions_no_pdf(self):
        order = self.make_ready_order('GK-000407')
        body = make_zip_bytes({'results.txt': 'OK'})
        client = FakeClient(label_result=(
            body, {'Content-Type': 'application/zip'},
        ))
        with self.assertRaises(FivePostError) as ctx:
            get_labels_data([order], client=client)
        self.assertIn('нет PDF', ctx.exception.message)


class FivePostSyncStatusesCommandTests(TestCase):
    def test_command_filters_orders_and_passes_flags(self):
        final = make_order(
            number='GK-000501', fivepost_order_id='uuid-501',
            fivepost_sender_order_id='GK-000501', fivepost_status='DONE',
        )
        no_id = make_order(number='GK-000502', fivepost_status='NEW')
        courier = make_order(number='GK-000503', delivery='courier')
        eligible = make_order(
            number='GK-000504', fivepost_order_id='uuid-504',
            fivepost_sender_order_id='GK-000504', fivepost_status='NEW',
        )
        captured = {}

        def fake_sync(orders, force=False, dry_run=False):
            captured['orders'] = list(orders)
            captured['force'] = force
            captured['dry_run'] = dry_run
            return {
                'checked': 1, 'eligible': 1, 'updated': 1, 'skipped': 0,
                'errors': 0, 'error_messages': [],
            }

        out = io.StringIO()
        with mock.patch(
            'admin_panel.management.commands.fivepost_sync_statuses.sync_statuses',
            side_effect=fake_sync,
        ):
            call_command(
                'fivepost_sync_statuses', '--force', '--dry-run', stdout=out,
            )
        self.assertEqual([o.pk for o in captured['orders']], [eligible.pk])
        self.assertTrue(captured['force'])
        self.assertTrue(captured['dry_run'])
        self.assertIn('dry-run', out.getvalue())
        self.assertIn('обновлено 1', out.getvalue())
        self.assertNotIn(final.number, out.getvalue())
        self.assertNotIn(courier.number, out.getvalue())
        self.assertNotIn(no_id.number, out.getvalue())

    def test_command_raises_command_error_on_service_error(self):
        with mock.patch(
            'admin_panel.management.commands.fivepost_sync_statuses.sync_statuses',
            side_effect=FivePostError('boom', code='bad_response'),
        ):
            with self.assertRaises(CommandError):
                call_command('fivepost_sync_statuses')


class FivePostAdminTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            'fivepost-admin', 'admin@example.ru', 'pass12345',
        )
        self.staff = User.objects.create_user(
            'fivepost-staff', 'staff@example.ru', 'pass12345', is_staff=True,
        )
        self.client.force_login(self.admin)

    def test_create_action_calls_service(self):
        order = make_order(number='GK-000601')
        with mock.patch(
            'admin_panel.admin.create_shipment',
            return_value={'created': True, 'order_id': 'uuid-601'},
        ) as create:
            response = self.client.post('/admin/admin_panel/order/', {
                'action': 'create_fivepost_shipment',
                '_selected_action': [str(order.pk)],
                'select_across': '0',
                'index': '0',
            })
        self.assertEqual(response.status_code, 302)
        create.assert_called_once()
        self.assertEqual(create.call_args.args[0].pk, order.pk)

    def test_refresh_action_calls_status_sync(self):
        order = make_order(
            number='GK-000602', fivepost_order_id='uuid-602',
            fivepost_sender_order_id='GK-000602',
        )
        stats = {
            'checked': 1, 'eligible': 1, 'updated': 1, 'skipped': 0,
            'errors': 0, 'error_messages': [],
        }
        with mock.patch(
            'admin_panel.admin.sync_statuses', return_value=stats,
        ) as sync:
            response = self.client.post('/admin/admin_panel/order/', {
                'action': 'refresh_fivepost_status',
                '_selected_action': [str(order.pk)],
                'select_across': '0',
                'index': '0',
            })
        self.assertEqual(response.status_code, 302)
        sync.assert_called_once()
        self.assertEqual([o.pk for o in sync.call_args.args[0]], [order.pk])
        self.assertFalse(sync.call_args.kwargs['force'])

    def test_label_action_returns_attachment(self):
        order = make_order(
            number='GK-000603', fivepost_order_id='uuid-603',
            fivepost_sender_order_id='GK-000603',
        )
        with mock.patch(
            'admin_panel.admin.get_labels_data',
            return_value=(b'%PDF-1.7 label', 'application/pdf', 'fivepost-GK-000603.pdf'),
        ):
            response = self.client.post('/admin/admin_panel/order/', {
                'action': 'download_fivepost_labels',
                '_selected_action': [str(order.pk)],
                'select_across': '0',
                'index': '0',
            })
        self.assertEqual(response.status_code, 200)
        self.assertIn('attachment', response['Content-Disposition'])
        self.assertIn('fivepost-GK-000603.pdf', response['Content-Disposition'])
        self.assertEqual(b''.join(response.streaming_content), b'%PDF-1.7 label')

    def test_cancel_action_requires_confirmation(self):
        order = make_order(
            number='GK-000604', fivepost_order_id='uuid-604',
            fivepost_sender_order_id='GK-000604', fivepost_status='APPROVED',
        )
        with mock.patch('admin_panel.admin.cancel_shipment') as cancel:
            first = self.client.post('/admin/admin_panel/order/', {
                'action': 'cancel_fivepost_shipment',
                '_selected_action': [str(order.pk)],
                'select_across': '0',
                'index': '0',
            })
            self.assertEqual(first.status_code, 200)
            self.assertIn('senderOrderId', first.content.decode())
            self.assertIn('штрихкодом', first.content.decode())
            cancel.assert_not_called()

            confirmed = self.client.post('/admin/admin_panel/order/', {
                'action': 'cancel_fivepost_shipment',
                '_selected_action': [str(order.pk)],
                'select_across': '0',
                'index': '0',
                'fivepost_cancel_confirmed': '1',
            })
        self.assertEqual(confirmed.status_code, 302)
        cancel.assert_called_once()
        self.assertEqual(cancel.call_args.args[0].pk, order.pk)

    def test_label_view_permissions_and_download(self):
        order = make_order(
            number='GK-000605', fivepost_order_id='uuid-605',
            fivepost_sender_order_id='GK-000605',
        )
        url = f'/admin/admin_panel/order/fivepost/label/{order.pk}/'
        with mock.patch(
            'admin_panel.admin.get_labels_data',
            return_value=(b'%PDF-1.7', 'application/pdf', 'fivepost-GK-000605.pdf'),
        ):
            response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertIn('attachment', response['Content-Disposition'])
        self.assertEqual(b''.join(response.streaming_content), b'%PDF-1.7')

        # staff без права change_order — 403; аноним — редирект на логин
        self.client.force_login(self.staff)
        with mock.patch('admin_panel.admin.get_labels_data') as labels:
            forbidden = self.client.get(url)
        self.assertEqual(forbidden.status_code, 403)
        labels.assert_not_called()

        self.client.logout()
        anonymous = self.client.get(url)
        self.assertEqual(anonymous.status_code, 302)

    def test_single_order_views_call_services_and_redirect(self):
        order = make_order(number='GK-000606')
        create_url = f'/admin/admin_panel/order/fivepost/create/{order.pk}/'
        with mock.patch('admin_panel.admin.create_shipment') as create:
            response = self.client.post(create_url)
        self.assertEqual(response.status_code, 302)
        create.assert_called_once()
        self.assertEqual(create.call_args.args[0].pk, order.pk)

        refresh_url = f'/admin/admin_panel/order/fivepost/refresh/{order.pk}/'
        stats = {
            'checked': 1, 'eligible': 1, 'updated': 1, 'skipped': 0,
            'errors': 0, 'error_messages': [],
        }
        with mock.patch('admin_panel.admin.sync_statuses', return_value=stats) as sync:
            response = self.client.post(refresh_url)
        self.assertEqual(response.status_code, 302)
        sync.assert_called_once()

        cancel_url = f'/admin/admin_panel/order/fivepost/cancel/{order.pk}/'
        with mock.patch('admin_panel.admin.cancel_shipment') as cancel:
            response = self.client.post(cancel_url)
        self.assertEqual(response.status_code, 302)
        cancel.assert_called_once()

    def test_change_form_shows_fivepost_buttons_and_tracking_link(self):
        order = make_order(number='GK-000607')
        page = self.client.get(f'/admin/admin_panel/order/{order.pk}/change/')
        self.assertEqual(page.status_code, 200)
        html = page.content.decode()
        self.assertIn('Создать отправление 5Post', html)

        order.fivepost_order_id = 'uuid-607'
        order.fivepost_sender_order_id = 'GK-000607'
        order.save(update_fields=['fivepost_order_id', 'fivepost_sender_order_id'])
        page = self.client.get(f'/admin/admin_panel/order/{order.pk}/change/')
        html = page.content.decode()
        self.assertIn('Скачать этикетку 5Post', html)
        self.assertIn('Обновить статус 5Post', html)
        self.assertIn('Отменить отправление 5Post', html)
        self.assertIn('https://fivepost.ru/tracking?id=GK-000607', html)

    def test_tracking_link_helper(self):
        from django.contrib import admin as django_admin
        from admin_panel.admin import OrderAdmin

        model_admin = OrderAdmin(Order, django_admin.site)
        order = make_order(number='GK-000608')
        html = model_admin.fivepost_tracking_link(order)
        self.assertIn('https://fivepost.ru/tracking?id=GK-000608', html)
        courier = make_order(number='GK-000609', delivery='courier')
        self.assertEqual(model_admin.fivepost_tracking_link(courier), '—')

    def test_staff_without_change_permission_has_no_fivepost_actions_or_buttons(self):
        order = make_order(number='GK-000610')
        view_perm = Permission.objects.get(
            codename='view_order', content_type__app_label='admin_panel',
        )
        self.staff.user_permissions.add(view_perm)
        self.client.force_login(self.staff)

        changelist = self.client.get('/admin/admin_panel/order/')
        self.assertEqual(changelist.status_code, 200)
        html = changelist.content.decode()
        self.assertNotIn('Создать отправление 5Post', html)
        self.assertNotIn('Скачать этикетку 5Post', html)

        change = self.client.get(f'/admin/admin_panel/order/{order.pk}/change/')
        self.assertEqual(change.status_code, 200)
        change_html = change.content.decode()
        self.assertNotIn('Создать отправление 5Post', change_html)
        self.assertNotIn('Скачать этикетку 5Post', change_html)

