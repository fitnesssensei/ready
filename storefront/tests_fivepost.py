"""
Тесты этапа 2 интеграции 5Post: клиент API, синхронизация точек, API витрины.

Реальная сеть не используется: `urllib.request.urlopen` подменяется mock-ом.
Тесты детерминированные: без времени, случайности и sleep.
"""

import io
import json
from decimal import Decimal
from unittest import mock
from urllib import error as urlerror
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

from admin_panel.models import Book, FivePostPoint, Order, OrderItem
from storefront.fivepost import (
    FivePostClient, FivePostError, build_order_payload, calc_package,
    normalize_point, sync_points_from_api,
)

API_URL = 'https://api-preprod-omni.x5.ru'
API_KEY = 'test-api-key'
POINT_UUID = '11111111-1111-1111-1111-111111111111'


class FakeResponse:
    """Минимальный ответ urlopen: read/status/headers + контекстный менеджер."""

    def __init__(self, payload=b'', status=200, headers=None):
        if isinstance(payload, (dict, list)):
            payload = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        self._body = payload if isinstance(payload, bytes) else str(payload).encode()
        self.status = status
        self.headers = headers or {'Content-Type': 'application/json'}

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def make_http_error(code, payload):
    """HTTPError с JSON-телом для проверки разбора ошибок 5Post."""
    body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
    return urlerror.HTTPError(API_URL, code, 'error', {}, io.BytesIO(body))


def fake_urlopen(responses, calls):
    """Последовательные ответы urlopen + журнал запросов для проверок."""
    def _open(req, timeout=None):
        calls.append(req)
        item = responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item if isinstance(item, FakeResponse) else FakeResponse(item)
    return _open


def token_response(token='jwt-1'):
    return {'status': 'ok', 'jwt': token}


@override_settings(
    FIVEPOST_API_URL=API_URL,
    FIVEPOST_API_KEY=API_KEY,
    FIVEPOST_WAREHOUSE_LOCATION_ID='WH-SOCHI-1',
    FIVEPOST_VAT=0,
    FIVEPOST_PREPAID=True,
    FIVEPOST_TIMEOUT=5,
    FIVEPOST_RETRIES=0,
)
class FivePostClientTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_token_request_and_order_request(self):
        """JWT получаем формой, затем передаём Bearer; payload метода верный."""
        calls = []
        responses = [
            token_response('jwt-1'),
            {'content': [], 'totalPages': 1},
        ]
        with mock.patch(
            'storefront.fivepost.request.urlopen', fake_urlopen(responses, calls),
        ):
            data = FivePostClient().get_pickup_points_page(page_size=10, page_number=0)

        self.assertEqual(data, {'content': [], 'totalPages': 1})
        token_req, api_req = calls
        token_url = urlparse(token_req.full_url)
        self.assertEqual(token_url.path, '/jwt-generate-claims/rs256/1')
        self.assertEqual(parse_qs(token_url.query)['apikey'], [API_KEY])
        form = parse_qs(token_req.data.decode('utf-8'))
        self.assertEqual(form['subject'], ['OpenAPI'])
        self.assertEqual(form['audience'], ['A122019!'])
        self.assertEqual(
            token_req.get_header('Content-type'), 'application/x-www-form-urlencoded',
        )
        self.assertEqual(api_req.full_url, API_URL + '/api/v1/pickuppoints/query')
        self.assertEqual(api_req.get_header('Authorization'), 'Bearer jwt-1')
        self.assertEqual(json.loads(api_req.data), {'pageSize': 10, 'pageNumber': 0})

    def test_token_is_cached(self):
        """Повторный get_token берёт JWT из кэша и не дёргает 5Post."""
        calls = []
        responses = [token_response('jwt-1')]
        with mock.patch(
            'storefront.fivepost.request.urlopen', fake_urlopen(responses, calls),
        ):
            client = FivePostClient()
            self.assertEqual(client.get_token(), 'jwt-1')
            self.assertEqual(client.get_token(), 'jwt-1')
        self.assertEqual(len(calls), 1, 'токен должен запрашиваться один раз')

    def test_401_refreshes_token_and_retries(self):
        """401 Invalid or Expired token → сброс JWT и один повтор запроса."""
        calls = []
        responses = [
            token_response('jwt-old'),
            make_http_error(401, {
                'success': False, 'errorCode': '401',
                'errorMsg': 'Invalid or Expired token',
            }),
            token_response('jwt-new'),
            {'content': [], 'totalPages': 1},
        ]
        with mock.patch(
            'storefront.fivepost.request.urlopen', fake_urlopen(responses, calls),
        ):
            data = FivePostClient().get_pickup_points_page(page_size=1, page_number=0)
        self.assertEqual(data, {'content': [], 'totalPages': 1})
        self.assertEqual(len(calls), 4)
        self.assertEqual(
            urlparse(calls[0].full_url).path, '/jwt-generate-claims/rs256/1',
        )
        self.assertEqual(calls[3].get_header('Authorization'), 'Bearer jwt-new')

    def test_500_with_error_code_401_refreshes_token(self):
        """5Post может отдать истёкший токен как HTTP 500 + errorCode 401."""
        calls = []
        responses = [
            token_response('jwt-old'),
            make_http_error(500, {
                'success': 'true', 'errorCode': '401',
                'errorMsg': 'Invalid or Expired token',
            }),
            token_response('jwt-new'),
            {'content': [], 'totalPages': 1},
        ]
        with mock.patch(
            'storefront.fivepost.request.urlopen', fake_urlopen(responses, calls),
        ):
            data = FivePostClient().get_pickup_points_page(page_size=1, page_number=0)
        self.assertEqual(data, {'content': [], 'totalPages': 1})
        self.assertEqual(calls[3].get_header('Authorization'), 'Bearer jwt-new')

    def test_custom_api_url_is_used_for_token_and_request(self):
        """FivePostClient(api_url=...) не подменяется настройкой окружения."""
        calls = []
        responses = [token_response('jwt-1'), {'content': [], 'totalPages': 1}]
        other_url = 'https://api-other.example'
        with mock.patch(
            'storefront.fivepost.request.urlopen', fake_urlopen(responses, calls),
        ):
            client = FivePostClient(api_url=other_url, api_key='other-key')
            client.get_pickup_points_page(page_size=5, page_number=0)
        self.assertTrue(calls[0].full_url.startswith(other_url + '/'))
        self.assertTrue(calls[1].full_url.startswith(other_url + '/api/v1/'))

    def test_missing_credentials_raises(self):
        """Без API key клиент падает понятной ошибкой not_configured."""
        client = FivePostClient(api_url=API_URL, api_key='')
        with self.assertRaises(FivePostError) as ctx:
            client.get_token()
        self.assertEqual(ctx.exception.code, 'not_configured')

    def test_http_error_is_parsed(self):
        """Ошибка 5Post превращается в FivePostError с сообщением и кодом."""
        calls = []
        responses = [
            token_response('jwt-1'),
            make_http_error(400, {
                'status': 400, 'error': 'Bad Request',
                'message': [{'name': 'partnerOrders[0]', 'message': 'bad field'}],
            }),
        ]
        with mock.patch(
            'storefront.fivepost.request.urlopen', fake_urlopen(responses, calls),
        ):
            with self.assertRaises(FivePostError) as ctx:
                FivePostClient().get_pickup_points_page()
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertIn('bad field', ctx.exception.message)


@override_settings(
    FIVEPOST_API_URL=API_URL,
    FIVEPOST_API_KEY=API_KEY,
    FIVEPOST_WAREHOUSE_LOCATION_ID='WH-SOCHI-1',
    FIVEPOST_VAT=0,
    FIVEPOST_PREPAID=True,
    FIVEPOST_BRAND_NAME='Горы книг',
    FIVEPOST_UNDELIVERABLE_OPTION='RETURN',
    FIVEPOST_DEFAULT_WEIGHT_G=500,
    FIVEPOST_DEFAULT_LENGTH_MM=200,
    FIVEPOST_DEFAULT_WIDTH_MM=130,
    FIVEPOST_DEFAULT_HEIGHT_MM=30,
    FIVEPOST_TIMEOUT=5,
    FIVEPOST_RETRIES=0,
)
class FivePostOrderTests(TestCase):
    def setUp(self):
        cache.clear()

    def make_order(self):
        """Заказ из двух книг: разные габариты/вес, разные цены."""
        first = Book.objects.create(
            title='Книга 1', sku='SKU-1', price=Decimal('500.00'), stock=5,
            weight=Decimal('300'), length=200, width=130, height=30,
        )
        second = Book.objects.create(
            title='Книга 2', sku='SKU-2', price=Decimal('500.00'), stock=5,
            weight=Decimal('500'), length=250, width=120, height=40,
        )
        order = Order.objects.create(
            number='GK-000123',
            customer_name='Анна Петрова',
            phone='+7 900 000-00-00',
            email='anna@example.com',
            delivery='fivepost',
            total=Decimal('1500.00'),
            fivepost_point_id=POINT_UUID,
        )
        OrderItem.objects.create(
            order=order, book=first, title=first.title, price=first.price, qty=2,
        )
        OrderItem.objects.create(
            order=order, book=second, title=second.title, price=second.price, qty=1,
        )
        return order

    def test_normalize_point(self):
        raw = {
            'id': POINT_UUID, 'mdmCode': 'OM123456', 'name': 'Постамат',
            'partnerName': '5Post', 'type': 'POSTAMAT',
            'fullAddress': 'Сочи, ул. Ленина, 1',
            'address': {
                'city': 'Сочи', 'region': 'Краснодарский край',
                'zipCode': 354000, 'lat': 43.58, 'lng': 39.72,
            },
            'workHours': [{'day': 'MON'}],
            'multiplaceDeliveryAllowed': True,
        }
        point = normalize_point(raw)
        self.assertEqual(point['point_id'], POINT_UUID)
        self.assertEqual(point['mdm_code'], 'OM123456')
        self.assertEqual(point['city'], 'Сочи')
        self.assertEqual(point['zip_code'], '354000')
        self.assertEqual(point['lat'], 43.58)
        self.assertEqual(point['lon'], 39.72)
        self.assertTrue(point['multiplace_delivery_allowed'])
        self.assertIsNone(normalize_point({'id': 'не-uuid'}))
        self.assertIsNone(normalize_point(None))

    def test_iter_pickup_points_pagination(self):
        """pageNumber идёт 0..totalPages-1, точки нормализуются."""
        calls = []
        responses = [
            token_response('jwt-1'),
            {'content': [{
                'id': POINT_UUID, 'name': 'Точка 1',
                'address': {'city': 'Сочи'},
            }], 'totalPages': 2},
            {'content': [{
                'id': str(uuid4()), 'name': 'Точка 2',
                'address': {'city': 'Сочи'},
            }], 'totalPages': 2},
        ]
        with mock.patch(
            'storefront.fivepost.request.urlopen', fake_urlopen(responses, calls),
        ):
            points = list(FivePostClient().iter_pickup_points(page_size=100))
        self.assertEqual([p['name'] for p in points], ['Точка 1', 'Точка 2'])
        pages = [json.loads(req.data) for req in calls[1:]]
        self.assertEqual(pages, [
            {'pageSize': 100, 'pageNumber': 0},
            {'pageSize': 100, 'pageNumber': 1},
        ])

    def test_calc_package_rules(self):
        """Габариты — максимум по книгам, вес — сумма, мг = граммы ×1000."""
        package = calc_package(self.make_order())
        self.assertEqual(package, {
            'length': 250, 'width': 130, 'height': 40, 'weight': 1100000,
        })

    def test_calc_package_defaults_when_book_fields_empty(self):
        order = Order.objects.create(
            customer_name='Анна', phone='+79000000000',
            delivery='fivepost', fivepost_point_id=POINT_UUID,
        )
        book = Book.objects.create(
            title='Без габаритов', price=Decimal('100.00'), stock=1,
            weight=None, length=None, width=None, height=None,
        )
        OrderItem.objects.create(
            order=order, book=book, title=book.title, price=book.price, qty=2,
        )
        self.assertEqual(calc_package(order), {
            'length': 200, 'width': 130, 'height': 30, 'weight': 1000000,
        })

    def test_build_order_payload_prepaid_and_snapshot(self):
        payload = build_order_payload(self.make_order())
        row = payload['partnerOrders'][0]
        self.assertEqual(row['senderOrderId'], 'GK-000123')
        self.assertEqual(row['clientOrderId'], 'GK-000123')
        self.assertEqual(row['clientPhone'], '+79000000000')
        self.assertEqual(row['clientEmail'], 'anna@example.com')
        self.assertEqual(row['senderLocation'], 'WH-SOCHI-1')
        self.assertEqual(row['receiverLocation'], POINT_UUID)
        self.assertEqual(row['undeliverableOption'], 'RETURN')
        self.assertEqual(row['cost']['paymentValue'], 0)
        self.assertEqual(row['cost']['paymentType'], 'PREPAYMENT')
        self.assertEqual(row['cost']['price'], 1500)
        self.assertEqual(row['cost']['priceCurrency'], 'RUB')
        cargo = row['cargoes'][0]
        self.assertEqual(cargo['length'], 250)
        self.assertEqual(cargo['width'], 130)
        self.assertEqual(cargo['height'], 40)
        self.assertEqual(cargo['weight'], 1100000)
        self.assertEqual(cargo['price'], 1500)
        self.assertEqual(cargo['vat'], 0)
        self.assertNotIn('barcodes', cargo, 'при ENABLED штрихкод генерирует 5Post')
        self.assertEqual(len(cargo['productValues']), 2)
        self.assertEqual(cargo['productValues'][0]['value'], 2)
        self.assertEqual(cargo['productValues'][0]['price'], 500)
        self.assertEqual(cargo['productValues'][0]['vat'], 0)
        self.assertEqual(cargo['productValues'][0]['vendorCode'], 'SKU-1')

    @override_settings(FIVEPOST_WAREHOUSE_LOCATION_ID='')
    def test_build_order_payload_requires_warehouse(self):
        with self.assertRaises(FivePostError) as ctx:
            build_order_payload(self.make_order())
        self.assertEqual(ctx.exception.code, 'not_configured')

    @override_settings(
        FIVEPOST_PREPAID=False,
        FIVEPOST_PAYMENT_TYPE='PREPAYMENT',
    )
    def test_build_order_payload_not_prepaid_uses_cashless(self):
        order = self.make_order()
        payload = build_order_payload(order)
        row = payload['partnerOrders'][0]
        self.assertEqual(row['cost']['paymentValue'], 1500)
        self.assertEqual(row['cost']['paymentType'], 'CASHLESS')

    def test_build_order_payload_rejects_bad_phone(self):
        order = self.make_order()
        order.phone = '12345'
        order.save(update_fields=['phone'])
        with self.assertRaises(FivePostError) as ctx:
            build_order_payload(order)
        self.assertEqual(ctx.exception.code, 'bad_phone')

    def test_create_order_success(self):
        calls = []
        responses = [
            token_response('jwt-1'),
            [{
                'created': True,
                'orderId': '22222222-2222-2222-2222-222222222222',
                'senderOrderId': 'GK-000123',
                'cargoes': [{'senderCargoId': 'GK-000123-1', 'barcode': '99970000000001'}],
                'errors': [],
            }],
        ]
        with mock.patch(
            'storefront.fivepost.request.urlopen', fake_urlopen(responses, calls),
        ):
            result = FivePostClient().create_order(self.make_order())
        self.assertTrue(result['created'])
        self.assertEqual(result['order_id'], '22222222-2222-2222-2222-222222222222')
        self.assertEqual(result['barcodes'], ['99970000000001'])
        req = calls[1]
        self.assertEqual(urlparse(req.full_url).path, '/api/v3/orders')
        self.assertEqual(req.get_method(), 'POST')
        self.assertEqual(req.get_header('Authorization'), 'Bearer jwt-1')
        body = json.loads(req.data)
        self.assertEqual(body['partnerOrders'][0]['senderOrderId'], 'GK-000123')
        self.assertEqual(body['partnerOrders'][0]['cost']['paymentValue'], 0)

    def test_create_order_duplicate_is_recovered(self):
        """Конфликт senderOrderId с orderId в ответе — это повтор, не ошибка."""
        calls = []
        responses = [
            token_response('jwt-1'),
            [{
                'created': False,
                'orderId': '33333333-3333-3333-3333-333333333333',
                'senderOrderId': 'GK-000123',
                'errors': [{'code': 20, 'message': 'already exists'}],
            }],
        ]
        with mock.patch(
            'storefront.fivepost.request.urlopen', fake_urlopen(responses, calls),
        ):
            result = FivePostClient().create_order(self.make_order())
        self.assertFalse(result['created'])
        self.assertEqual(result['order_id'], '33333333-3333-3333-3333-333333333333')
        self.assertEqual(result['errors'][0]['code'], 20)

    def test_create_order_duplicate_from_conflicts_info(self):
        """Реальный ответ дубля: orderId лежит в errors[].conflictsInfo[]."""
        calls = []
        responses = [
            token_response('jwt-1'),
            [{
                'created': False,
                'senderOrderId': 'GK-000123',
                'errors': [{
                    'code': 20,
                    'message': 'Order already exists',
                    'conflictsInfo': [{
                        'conflictedField': 'senderOrderId',
                        'conflictedValue': 'GK-000123',
                        'conflictedOrderId': '55555555-5555-5555-5555-555555555555',
                        'conflictedSenderOrderId': 'GK-000123',
                    }],
                }],
            }],
        ]
        with mock.patch(
            'storefront.fivepost.request.urlopen', fake_urlopen(responses, calls),
        ):
            result = FivePostClient().create_order(self.make_order())
        self.assertFalse(result['created'])
        self.assertEqual(
            result['order_id'], '55555555-5555-5555-5555-555555555555',
        )

    def test_create_order_error_without_order_id(self):
        calls = []
        responses = [
            token_response('jwt-1'),
            [{
                'created': False,
                'senderOrderId': 'GK-000123',
                'errors': [{'code': 70, 'message': 'payment sum mismatch'}],
            }],
        ]
        with mock.patch(
            'storefront.fivepost.request.urlopen', fake_urlopen(responses, calls),
        ):
            with self.assertRaises(FivePostError) as ctx:
                FivePostClient().create_order(self.make_order())
        self.assertIn('payment sum mismatch', ctx.exception.message)
        self.assertEqual(ctx.exception.code, '70')

    def test_create_order_validation_error_with_order_id_is_error(self):
        """orderId в ответе при ошибке валидации (не код 20) — не успех."""
        calls = []
        responses = [
            token_response('jwt-1'),
            [{
                'created': False,
                'orderId': '44444444-4444-4444-4444-444444444444',
                'senderOrderId': 'GK-000123',
                'errors': [{'code': 370, 'message': 'params must be not less than 1'}],
            }],
        ]
        with mock.patch(
            'storefront.fivepost.request.urlopen', fake_urlopen(responses, calls),
        ):
            with self.assertRaises(FivePostError) as ctx:
                FivePostClient().create_order(self.make_order())
        self.assertEqual(ctx.exception.code, '370')
        self.assertIn('not less than 1', ctx.exception.message)

    def test_create_order_blocks_duplicate_request_locally(self):
        order = self.make_order()
        order.fivepost_order_id = '22222222-2222-2222-2222-222222222222'
        order.save(update_fields=['fivepost_order_id'])
        with mock.patch(
            'storefront.fivepost.request.urlopen',
            side_effect=AssertionError('сеть не должна вызываться'),
        ):
            with self.assertRaises(FivePostError) as ctx:
                FivePostClient().create_order(order)
        self.assertEqual(ctx.exception.code, 'already_created')

    def test_get_order_status_payload_and_batch_limit(self):
        calls = []
        responses = [
            token_response('jwt-1'),
            [{'orderId': 'uuid-1', 'senderOrderId': 'GK-000123',
              'status': 'IN_PROCESS', 'executionStatus': 'SORTED_IN_WAREHOUSE'}],
        ]
        with mock.patch(
            'storefront.fivepost.request.urlopen', fake_urlopen(responses, calls),
        ):
            rows = FivePostClient().get_order_status(['GK-000123'])
        self.assertEqual(rows[0]['status'], 'IN_PROCESS')
        self.assertEqual(urlparse(calls[1].full_url).path, '/api/v1/getOrderStatus')
        self.assertEqual(json.loads(calls[1].data), [{'senderOrderId': 'GK-000123'}])

        # Больше 100 заказов за раз 5Post не принимает — проверяем до сети
        with mock.patch(
            'storefront.fivepost.request.urlopen',
            side_effect=AssertionError('сеть не должна вызываться'),
        ):
            with self.assertRaises(FivePostError) as ctx:
                FivePostClient().get_order_status([f'GK-{i}' for i in range(101)])
        self.assertEqual(ctx.exception.code, 'too_many_orders')

    def test_cancel_order_uses_sender_order_id(self):
        calls = []
        responses = [token_response('jwt-1'), {'status': 'ok'}]
        with mock.patch(
            'storefront.fivepost.request.urlopen', fake_urlopen(responses, calls),
        ):
            result = FivePostClient().cancel_order('GK 000123')
        self.assertEqual(result, {'status': 'ok'})
        self.assertEqual(calls[1].get_method(), 'DELETE')
        self.assertEqual(
            urlparse(calls[1].full_url).path,
            '/api/v2/cancelOrder/bySenderOrderId/GK%20000123',
        )

    def test_cancel_order_raises_on_error_payload(self):
        """HTTP 200 с errorCode при отмене — это ошибка, а не успех."""
        calls = []
        responses = [
            token_response('jwt-1'),
            {'error': True, 'errorCode': '620', 'errorMsg': 'cannot cancel'},
        ]
        with mock.patch(
            'storefront.fivepost.request.urlopen', fake_urlopen(responses, calls),
        ):
            with self.assertRaises(FivePostError) as ctx:
                FivePostClient().cancel_order('GK-000123')
        self.assertEqual(ctx.exception.code, '620')
        self.assertIn('cannot cancel', ctx.exception.message)

    def test_cancel_order_success_with_zero_error_code(self):
        """errorCode '0'/'' при HTTP 200 — успешная отмена, не ошибка."""
        for payload in (
            {'success': True, 'errorCode': '0', 'errorMsg': 'ok'},
            {'error': False, 'errorCode': ''},
        ):
            cache.clear()
            calls = []
            responses = [token_response('jwt-1'), payload]
            with mock.patch(
                'storefront.fivepost.request.urlopen', fake_urlopen(responses, calls),
            ):
                result = FivePostClient().cancel_order('GK-000123')
            self.assertEqual(result, payload)

    def test_iter_pickup_points_stops_at_max_pages(self):
        """Предохранитель MAX_POINTS_PAGES не даёт бесконечному циклу."""
        with mock.patch('storefront.fivepost.MAX_POINTS_PAGES', 3):
            calls = []
            responses = [
                token_response('jwt-1'),
                {'content': [{'id': str(uuid4()), 'name': 'Т1'}]},
                {'content': [{'id': str(uuid4()), 'name': 'Т2'}]},
                {'content': [{'id': str(uuid4()), 'name': 'Т3'}]},
            ]
            with mock.patch(
                'storefront.fivepost.request.urlopen',
                fake_urlopen(responses, calls),
            ):
                points = list(FivePostClient().iter_pickup_points(page_size=1))
        self.assertEqual(len(points), 3)
        self.assertEqual(len(calls), 4, 'токен + 3 страницы, дальше стоп')

    def test_get_label_returns_raw_pdf(self):
        calls = []
        responses = [
            token_response('jwt-1'),
            FakeResponse(
                payload=b'%PDF-1.7 test',
                headers={'Content-Type': 'application/pdf'},
            ),
        ]
        with mock.patch(
            'storefront.fivepost.request.urlopen', fake_urlopen(responses, calls),
        ):
            body, headers = FivePostClient().get_label(['GK-000123'], fmt='pdf')
        self.assertEqual(body, b'%PDF-1.7 test')
        self.assertEqual(headers['Content-Type'], 'application/pdf')
        req = calls[1]
        parsed = urlparse(req.full_url)
        self.assertEqual(parsed.path, '/api/v1/orderLabels/bySenderOrderId')
        self.assertEqual(parse_qs(parsed.query)['format'], ['PDF'])
        self.assertEqual(json.loads(req.data), {'senderOrderIds': ['GK-000123']})

    def test_get_label_rejects_over_1000_ids(self):
        with mock.patch(
            'storefront.fivepost.request.urlopen',
            side_effect=AssertionError('сеть не должна вызываться'),
        ):
            with self.assertRaises(FivePostError) as ctx:
                FivePostClient().get_label([f'GK-{i}' for i in range(1001)])
        self.assertEqual(ctx.exception.code, 'too_many_orders')

    def test_iter_pickup_points_without_total_pages(self):
        """Без totalPages читаем страницы, пока они полные, и не зацикливаемся."""
        calls = []
        responses = [
            token_response('jwt-1'),
            {'content': [
                {'id': str(uuid4()), 'name': 'Т1'},
                {'id': str(uuid4()), 'name': 'Т2'},
            ]},
            {'content': [{'id': str(uuid4()), 'name': 'Т3'}]},
        ]
        with mock.patch(
            'storefront.fivepost.request.urlopen', fake_urlopen(responses, calls),
        ):
            points = list(FivePostClient().iter_pickup_points(page_size=2))
        self.assertEqual([p['name'] for p in points], ['Т1', 'Т2', 'Т3'])
        self.assertEqual(len(calls), 3)  # токен + 2 страницы
        # Неполная первая страница — вторая не запрашивается
        cache.clear()
        calls2 = []
        responses2 = [
            token_response('jwt-1'),
            {'content': [{'id': str(uuid4()), 'name': 'Только одна'}]},
        ]
        with mock.patch(
            'storefront.fivepost.request.urlopen',
            fake_urlopen(responses2, calls2),
        ):
            points2 = list(FivePostClient().iter_pickup_points(page_size=2))
        self.assertEqual(len(points2), 1)
        self.assertEqual(len(calls2), 2)



class FivePostApiPlatformTests(TestCase):
    def setUp(self):
        cache.clear()

    @override_settings(
        FIVEPOST_ENABLED=False,
        FIVEPOST_API_KEY='secret-api-key',
        FIVEPOST_WIDGET_API_KEY='widget-key',
        FIVEPOST_WIDGET_SCRIPT_URL='https://fivepost.ru/static/widget.js',
    )
    def test_config_disabled_and_points_unavailable(self):
        config = self.client.get('/api/delivery/fivepost/config/')
        self.assertEqual(config.status_code, 200)
        body = config.json()
        self.assertFalse(body['enabled'])
        self.assertEqual(body['widget_api_key'], '')
        self.assertEqual(body['widget_script_url'], '')
        self.assertNotIn('secret-api-key', config.content.decode())

        points = self.client.get('/api/delivery/fivepost/points/')
        self.assertEqual(points.status_code, 404)
        self.assertEqual(points.json()['error'], 'delivery_unavailable')

    @override_settings(
        FIVEPOST_ENABLED=True,
        FIVEPOST_API_KEY='secret-api-key',
        FIVEPOST_WIDGET_API_KEY='widget-key',
        FIVEPOST_WIDGET_SCRIPT_URL='https://fivepost.ru/static/widget.js',
    )
    def test_config_enabled_returns_public_widget_only(self):
        response = self.client.get('/api/delivery/fivepost/config/')
        body = response.json()
        self.assertTrue(body['enabled'])
        self.assertEqual(body['widget_api_key'], 'widget-key')
        self.assertEqual(
            body['widget_script_url'], 'https://fivepost.ru/static/widget.js',
        )
        self.assertEqual(body['points_url'], '/api/delivery/fivepost/points/')
        self.assertNotIn('secret-api-key', response.content.decode())

    @override_settings(FIVEPOST_ENABLED=True)
    def test_points_search_filter_limit_and_inactive(self):
        active_id = uuid4()
        FivePostPoint.objects.create(
            point_id=active_id, name='Постамат Пятёрочка', point_type='POSTAMAT',
            full_address='Сочи, ул. Ленина, 1', city='Сочи',
            work_hours=[{'day': 'MON'}], is_active=True,
        )
        FivePostPoint.objects.create(
            point_id=uuid4(), name='ПВЗ Адлер', point_type='ISSUE_POINT',
            full_address='Сочи, ул. Ленина, 2', city='Сочи', is_active=True,
        )
        FivePostPoint.objects.create(
            point_id=uuid4(), name='Закрытый', full_address='Сочи, ул. Мира, 1',
            city='Сочи', is_active=False,
        )
        FivePostPoint.objects.create(
            point_id=uuid4(), name='Постамат Москва', full_address='Москва, Тверская, 1',
            city='Москва', is_active=True,
        )

        response = self.client.get(
            '/api/delivery/fivepost/points/',
            {'city': 'Сочи', 'q': 'Пятёрочка', 'limit': 1},
        )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body['count'], 1)
        self.assertEqual(len(body['results']), 1)
        point = body['results'][0]
        self.assertEqual(point['id'], str(active_id))
        self.assertEqual(point['type_label'], 'Постамат')
        self.assertEqual(point['work_hours'], [{'day': 'MON'}])
        self.assertNotIn('is_active', point)

        # limit ограничивается сверху и снизу, город/поиск учитываются
        all_sochi = self.client.get(
            '/api/delivery/fivepost/points/', {'city': 'Сочи', 'limit': 999},
        ).json()
        self.assertEqual(all_sochi['count'], 2)
        self.assertEqual(len(all_sochi['results']), 2)
        # Регистр города не важен (icontains)
        lower = self.client.get(
            '/api/delivery/fivepost/points/', {'city': 'сочи'},
        ).json()
        self.assertEqual(lower['count'], 2)

    @override_settings(FIVEPOST_ENABLED=True)
    def test_points_rate_limited(self):
        """61-й запрос точек с одного IP за минуту получает 429."""
        for _ in range(60):
            response = self.client.get('/api/delivery/fivepost/points/')
            self.assertEqual(response.status_code, 200)
        blocked = self.client.get('/api/delivery/fivepost/points/')
        self.assertEqual(blocked.status_code, 429)
        self.assertEqual(blocked.json()['error'], 'rate_limited')


class FakePointsClient:
    """Клиент-заглушка для синхронизации точек без сети."""

    def __init__(self, points):
        self.points = points

    def iter_pickup_points(self, *args, **kwargs):
        return iter(self.points)


class FivePostPointsSyncTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_sync_creates_updates_and_deactivates(self):
        existing_id = uuid4()
        stale_id = uuid4()
        new_id = uuid4()
        FivePostPoint.objects.create(
            point_id=existing_id, name='Старое имя', city='Сочи', is_active=True,
        )
        FivePostPoint.objects.create(
            point_id=stale_id, name='Пропавшая', city='Сочи', is_active=True,
        )
        fake = FakePointsClient([
            {
                'point_id': str(existing_id), 'name': 'Новое имя',
                'city': 'Сочи', 'full_address': 'Сочи, ул. Новая, 1',
                'point_type': 'POSTAMAT', 'lat': 43.5, 'lon': 39.7,
                'work_hours': [{'day': 'MON'}], 'multiplace_delivery_allowed': True,
            },
            {
                'point_id': str(new_id), 'name': 'Новая точка',
                'city': 'Адлер', 'full_address': 'Адлер, ул. Мира, 2',
                'point_type': 'ISSUE_POINT',
            },
        ])
        stats = sync_points_from_api(client=fake)
        self.assertEqual(stats, {
            'fetched': 2, 'created': 1, 'updated': 1, 'deactivated': 1,
        })
        self.assertTrue(FivePostPoint.objects.get(point_id=new_id).is_active)
        updated = FivePostPoint.objects.get(point_id=existing_id)
        self.assertEqual(updated.name, 'Новое имя')
        self.assertEqual(updated.full_address, 'Сочи, ул. Новая, 1')
        self.assertEqual(updated.lat, 43.5)
        self.assertFalse(FivePostPoint.objects.get(point_id=stale_id).is_active)

    def test_sync_dry_run_does_not_write(self):
        old_id = uuid4()
        FivePostPoint.objects.create(point_id=old_id, name='Старая', is_active=True)
        fake = FakePointsClient([{
            'point_id': str(uuid4()), 'name': 'Новая', 'city': 'Сочи',
        }])
        stats = sync_points_from_api(client=fake, dry_run=True)
        self.assertEqual(stats['created'], 1)
        self.assertEqual(stats['deactivated'], 1)
        self.assertEqual(FivePostPoint.objects.count(), 1)
        self.assertTrue(FivePostPoint.objects.get(point_id=old_id).is_active)

    def test_sync_empty_does_not_wipe_directory(self):
        FivePostPoint.objects.create(point_id=uuid4(), name='Точка', is_active=True)
        with self.assertRaises(FivePostError) as ctx:
            sync_points_from_api(client=FakePointsClient([]))
        self.assertEqual(ctx.exception.code, 'empty_points')
        self.assertEqual(FivePostPoint.objects.filter(is_active=True).count(), 1)

    @override_settings(FIVEPOST_POINTS_SYNC_ENABLED=False)
    def test_command_respects_disable_flag(self):
        out = io.StringIO()
        call_command('fivepost_sync_points', stdout=out)
        self.assertIn('выключена', out.getvalue())

    @override_settings(FIVEPOST_POINTS_SYNC_ENABLED=True)
    def test_command_prints_stats_and_handles_error(self):
        stats = {'fetched': 2, 'created': 1, 'updated': 1, 'deactivated': 0}
        with mock.patch(
            'storefront.management.commands.fivepost_sync_points.sync_points_from_api',
            return_value=stats,
        ):
            out = io.StringIO()
            call_command('fivepost_sync_points', stdout=out)
        self.assertIn('создано 1', out.getvalue())
        self.assertIn('обновлено 1', out.getvalue())

        with mock.patch(
            'storefront.management.commands.fivepost_sync_points.sync_points_from_api',
            side_effect=FivePostError('boom', code='empty_points'),
        ):
            with self.assertRaises(CommandError) as ctx:
                call_command('fivepost_sync_points')
        self.assertIn('boom', str(ctx.exception))

