"""
Клиент API 5Post (FivePost) для витрины «Горы книг».

Документация: `API_5post.docx` в корне проекта (v7.39 от 23.12.2026).
Реализованы только нужные методы:
- получение JWT (POST /jwt-generate-claims/rs256/1?apikey=...);
- точки выдачи (POST /api/v1/pickuppoints/query);
- склады (POST /api/v1/warehouse, GET /api/v1/getWarehouseAll);
- создание заказа (POST /api/v3/orders);
- статусы (POST /api/v1/getOrderStatus);
- отмена (DELETE /api/v2/cancelOrder/bySenderOrderId/...);
- этикетка (POST /api/v1/orderLabels/bySenderOrderId?format=PDF|ZIP).

Секреты (FIVEPOST_API_KEY, JWT) никогда не пишем в лог и не отдаём наружу.
В тестах сеть подменяется mock-ом `urllib.request.urlopen`.
"""

import json
import logging
import threading
from decimal import Decimal, ROUND_HALF_UP
from urllib import error as urlerror
from urllib import parse, request
from uuid import UUID

from django.conf import settings
from django.core.cache import cache
from django.db import transaction

from admin_panel.models import FivePostPoint

logger = logging.getLogger(__name__)

# JWT живёт час, но новый токен разрешено брать не чаще раза в 50 минут
TOKEN_CACHE_TTL = 50 * 60
TOKEN_CACHE_KEY = 'fivepost:jwt:{url}'
MAX_STATUS_BATCH = 100
MAX_LABEL_BATCH = 1000
MAX_POINTS_PAGE = 1000
# Предохранитель от бесконечного цикла, если 5Post не отдаёт totalPages
MAX_POINTS_PAGES = 200
MAX_PAYLOAD_LOG = 500

# Защита от одновременного запроса токена из нескольких потоков
_token_lock = threading.Lock()


class FivePostError(Exception):
    """Ошибка клиента 5Post: код HTTP/5Post и безопасное сообщение."""

    def __init__(self, message, status_code=None, code=None, payload=None):
        super().__init__(message)
        self.message = str(message)
        self.status_code = status_code
        self.code = str(code) if code is not None else ''
        self.payload = payload


def _as_decimal(value, default='0'):
    """Безопасно привести значение из БД/настроек к Decimal."""
    try:
        return Decimal(str(value))
    except Exception:  # noqa: BLE001 — мусор в поле не должен ронять заказ
        return Decimal(str(default))


def _money(value):
    """Decimal → число с двумя знаками для JSON 5Post."""
    return float(_as_decimal(value).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))


def _normalize_phone(raw_phone):
    """Телефон к формату +7XXXXXXXXXX; '' если номер не похож на российский."""
    digits = ''.join(ch for ch in str(raw_phone or '') if ch.isdigit())
    if len(digits) == 11 and digits.startswith('8'):
        digits = '7' + digits[1:]
    elif len(digits) == 10:
        digits = '7' + digits
    if len(digits) == 11 and digits.startswith('7'):
        return '+' + digits
    return ''


def _error_message(data):
    """Достать человекочитаемое сообщение из ответа ошибки 5Post."""
    if not isinstance(data, dict):
        return str(data or 'Ошибка API 5Post')[:MAX_PAYLOAD_LOG]
    for key in ('errorMsg', 'message', 'detail', 'error'):
        value = data.get(key)
        if not value or isinstance(value, bool):
            continue
        if isinstance(value, list):
            parts = []
            for item in value:
                if isinstance(item, dict):
                    parts.append(str(item.get('message') or item.get('msg') or item))
                else:
                    parts.append(str(item))
            return '; '.join(parts)[:MAX_PAYLOAD_LOG]
        if isinstance(value, dict):
            return str(value.get('faultstring') or value)[:MAX_PAYLOAD_LOG]
        return str(value)[:MAX_PAYLOAD_LOG]
    return str(data)[:MAX_PAYLOAD_LOG]


class FivePostClient:
    """HTTP-клиент 5Post с кэшем JWT и разбором ошибок."""

    def __init__(self, api_url=None, api_key=None, timeout=None, retries=None):
        self.api_url = str(
            api_url if api_url is not None else getattr(settings, 'FIVEPOST_API_URL', '')
        ).rstrip('/')
        self.api_key = str(
            api_key if api_key is not None else getattr(settings, 'FIVEPOST_API_KEY', '')
        )
        self.timeout = int(
            timeout if timeout is not None else getattr(settings, 'FIVEPOST_TIMEOUT', 10)
        )
        self.retries = int(
            retries if retries is not None else getattr(settings, 'FIVEPOST_RETRIES', 1)
        )

    def _token_cache_key(self):
        return TOKEN_CACHE_KEY.format(url=self.api_url)

    def _invalidate_token(self):
        cache.delete(self._token_cache_key())

    def get_token(self, force=False):
        """Получить JWT (кэш 50 минут; не чаще 1 запроса в 50 минут)."""
        key = self._token_cache_key()
        if not force:
            cached = cache.get(key)
            if cached:
                return cached
        with _token_lock:
            if not force:
                cached = cache.get(key)
                if cached:
                    return cached
            if not self.api_url or not self.api_key:
                raise FivePostError(
                    'Не настроены FIVEPOST_API_URL или FIVEPOST_API_KEY',
                    code='not_configured',
                )
            url = (
                f'{self.api_url}/jwt-generate-claims/rs256/1'
                f'?apikey={parse.quote(self.api_key, safe="")}'
            )
            form = parse.urlencode({
                'subject': getattr(settings, 'FIVEPOST_JWT_SUBJECT', 'OpenAPI'),
                'audience': getattr(settings, 'FIVEPOST_JWT_AUDIENCE', 'A122019!'),
            }).encode('utf-8')
            req = request.Request(
                url,
                data=form,
                headers={'Content-Type': 'application/x-www-form-urlencoded'},
                method='POST',
            )
            data = self._send(req)
            token = (data or {}).get('jwt') if isinstance(data, dict) else ''
            if not token:
                raise FivePostError('5Post не вернул JWT', payload=data)
            cache.set(key, token, TOKEN_CACHE_TTL)
            return token

    def _send(self, req, raw=False):
        """Выполнить HTTP-запрос; вернуть JSON/сырые байты или FivePostError."""
        last_error = None
        attempts = 1 + max(0, self.retries)
        for attempt in range(attempts):
            try:
                with request.urlopen(req, timeout=self.timeout) as resp:
                    body = resp.read()
                    headers = dict(resp.headers.items()) if resp.headers else {}
                    if raw:
                        return body, headers
                    if not body:
                        return {}
                    return json.loads(body.decode('utf-8'))
            except urlerror.HTTPError as exc:
                raw_body = b''
                try:
                    raw_body = exc.read()
                except Exception:  # noqa: BLE001 — тело ошибки не обязательно
                    pass
                text = raw_body.decode('utf-8', errors='replace') if raw_body else ''
                try:
                    parsed = json.loads(text) if text else {}
                except ValueError:
                    parsed = {'detail': text[:MAX_PAYLOAD_LOG]}
                message = _error_message(parsed) or f'HTTP {exc.code}'
                raise FivePostError(
                    message,
                    status_code=exc.code,
                    code=(
                        parsed.get('errorCode') or parsed.get('error')
                        if isinstance(parsed, dict) else ''
                    ),
                    payload=parsed,
                ) from exc
            except (urlerror.URLError, TimeoutError, OSError) as exc:
                last_error = exc
                if attempt + 1 < attempts:
                    continue
                # Не выводим str(exc): в URL запроса токена есть apikey
                raise FivePostError(
                    f'Нет связи с 5Post ({type(exc).__name__})',
                    code='network_error',
                ) from exc
        raise FivePostError(
            'Нет связи с 5Post' + (f' ({type(last_error).__name__})' if last_error else ''),
            code='network_error',
        )

    def _api_request(self, method, path, payload=None, query=None, raw=False,
                     retry_401=True):
        """Запрос к API 5Post с Bearer-токеном и повтором после 401."""
        if not self.api_url:
            raise FivePostError(
                'Не настроен FIVEPOST_API_URL', code='not_configured',
            )
        url = self.api_url + path
        if query:
            url += '?' + parse.urlencode({k: v for k, v in query.items() if v is not None})
        headers = {'Accept': 'application/json', 'Accept-Language': 'ru'}
        body = None
        if payload is not None:
            body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
            headers['Content-Type'] = 'application/json'
        token = self.get_token()
        headers['Authorization'] = f'Bearer {token}'
        req = request.Request(url, data=body, headers=headers, method=method)
        try:
            return self._send(req, raw=raw)
        except FivePostError as exc:
            # 5Post иногда отдаёт истёкший токен как HTTP 500 + errorCode 401
            token_expired = exc.status_code == 401 or exc.code == '401'
            if token_expired and retry_401:
                self._invalidate_token()
                return self._api_request(
                    method, path, payload=payload, query=query, raw=raw,
                    retry_401=False,
                )
            raise

    def get_pickup_points_page(self, page_size=MAX_POINTS_PAGE, page_number=0):
        """Одна страница точек выдачи (POST /api/v1/pickuppoints/query)."""
        size = max(1, min(int(page_size), MAX_POINTS_PAGE))
        number = max(0, int(page_number))
        return self._api_request(
            'POST', '/api/v1/pickuppoints/query',
            payload={'pageSize': size, 'pageNumber': number},
        )

    def iter_pickup_points(self, page_size=MAX_POINTS_PAGE, max_pages=None):
        """Все активные точки выдачи постранично (pageSize ≤ 1000)."""
        page_number = 0
        total_pages = 1
        while page_number < total_pages and page_number < MAX_POINTS_PAGES:
            data = self.get_pickup_points_page(page_size, page_number)
            if isinstance(data, list):
                content = data
                total_pages = 1
            elif isinstance(data, dict):
                content = data.get('content') or []
                if 'totalPages' in data and data.get('totalPages') is not None:
                    try:
                        total_pages = max(1, int(data.get('totalPages')))
                    except (TypeError, ValueError):
                        total_pages = 1
                else:
                    # totalPages не пришёл: если страница полная — пробуем
                    # следующую, иначе это последняя страница
                    total_pages = (
                        page_number + 2
                        if len(content) >= max(1, min(int(page_size), MAX_POINTS_PAGE))
                        else page_number + 1
                    )
            else:
                content = []
            for raw in content:
                point = normalize_point(raw)
                if point:
                    yield point
            page_number += 1
            if max_pages is not None and page_number >= max_pages:
                break
            if not content:
                break

    def get_warehouses(self, page=0):
        """Все склады партнёра (GET /api/v1/getWarehouseAll?page=...)."""
        return self._api_request('GET', '/api/v1/getWarehouseAll', query={'page': page})

    def create_warehouse(self, warehouses):
        """Создать склад(ы) партнёра (POST /api/v1/warehouse)."""
        payload = warehouses if isinstance(warehouses, list) else [warehouses]
        return self._api_request('POST', '/api/v1/warehouse', payload=payload)


    def create_order(self, order, sender_order_id=None):
        """Создать отправление в 5Post (POST /api/v3/orders)."""
        if order.fivepost_order_id:
            raise FivePostError(
                'Отправление 5Post для заказа уже создано', code='already_created',
            )
        payload = build_order_payload(order, sender_order_id=sender_order_id)
        data = self._api_request('POST', '/api/v3/orders', payload=payload)
        sender_id = payload['partnerOrders'][0]['senderOrderId']
        return parse_order_response(data, sender_id)

    def get_order_status(self, sender_order_ids):
        """Получить статусы (POST /api/v1/getOrderStatus), батч ≤100."""
        ids = [str(x).strip() for x in (sender_order_ids or []) if str(x).strip()]
        if not ids:
            return []
        if len(ids) > MAX_STATUS_BATCH:
            raise FivePostError(
                f'5Post принимает не более {MAX_STATUS_BATCH} заказов за запрос',
                code='too_many_orders',
            )
        payload = [{'senderOrderId': sid} for sid in ids]
        data = self._api_request('POST', '/api/v1/getOrderStatus', payload=payload)
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            for key in ('content', 'orders', 'results'):
                if isinstance(data.get(key), list):
                    return data[key]
            return [data] if data else []
        return []

    def cancel_order(self, sender_order_id):
        """Отменить заказ до выдачи (DELETE /api/v2/cancelOrder/bySenderOrderId)."""
        if not sender_order_id:
            raise FivePostError('Не указан номер заказа 5Post', code='bad_request')
        path = (
            '/api/v2/cancelOrder/bySenderOrderId/'
            + parse.quote(str(sender_order_id), safe='')
        )
        data = self._api_request('DELETE', path)
        # 5Post может вернуть HTTP 200 с {"error": true, "errorCode": ...};
        # errorCode "0"/"" — не ошибка
        error_code = str(data.get('errorCode') or '') if isinstance(data, dict) else ''
        if isinstance(data, dict) and (
            data.get('error') is True or error_code not in ('', '0')
        ):
            raise FivePostError(
                _error_message(data) or '5Post отклонил отмену заказа',
                code=error_code,
                payload=data,
            )
        return data

    def get_label(self, sender_order_ids, fmt='PDF'):
        """Получить этикетку (POST /api/v1/orderLabels/bySenderOrderId)."""
        ids = [str(x).strip() for x in (sender_order_ids or []) if str(x).strip()]
        if not ids:
            raise FivePostError('Не указаны заказы для этикетки', code='bad_request')
        if len(ids) > MAX_LABEL_BATCH:
            raise FivePostError(
                f'5Post принимает не более {MAX_LABEL_BATCH} заказов за запрос',
                code='too_many_orders',
            )
        return self._api_request(
            'POST', '/api/v1/orderLabels/bySenderOrderId',
            payload={'senderOrderIds': ids},
            query={'format': (fmt or 'PDF').upper()},
            raw=True,
        )


def normalize_point(raw):
    """Сырой объект точки из 5Post → плоский словарь для FivePostPoint."""
    if not isinstance(raw, dict):
        return None
    raw_id = str(raw.get('id') or '').strip()
    if not raw_id:
        return None
    try:
        UUID(raw_id)
    except (ValueError, AttributeError, TypeError):
        logger.warning('5Post: точка с некорректным UUID пропущена')
        return None
    address = raw.get('address') if isinstance(raw.get('address'), dict) else {}
    # Координаты в разных версиях/виджете назывались lat/lng или lat/lon
    lat = address.get('lat', raw.get('lat'))
    lon = address.get('lon', address.get('lng', raw.get('lng')))
    return {
        'point_id': raw_id,
        'mdm_code': str(raw.get('mdmCode') or raw.get('mdm_code') or '')[:16],
        'name': str(raw.get('name') or '')[:200],
        'partner_name': str(raw.get('partnerName') or raw.get('partner_name') or '')[:100],
        'point_type': str(raw.get('type') or raw.get('pointType') or '')[:20],
        'full_address': str(
            raw.get('fullAddress') or raw.get('full_address') or ''
        )[:400],
        'city': str(address.get('city') or raw.get('city') or '')[:120],
        'region': str(address.get('region') or raw.get('region') or '')[:120],
        'zip_code': str(address.get('zipCode') or address.get('zip_code') or '')[:20],
        'lat': _float_or_none(lat),
        'lon': _float_or_none(lon),
        'work_hours': raw.get('workHours') or raw.get('work_hours') or [],
        'multiplace_delivery_allowed': bool(
            raw.get('multiplaceDeliveryAllowed', raw.get('multiplace_delivery_allowed'))
        ),
    }


def _float_or_none(value):
    try:
        return float(value) if value not in (None, '') else None
    except (TypeError, ValueError):
        return None



def calc_package(order):
    """Габариты/вес заказа по правилам человека от 24.12.2026.

    - длина, ширина, высота — максимум по заказанным книгам;
    - вес — сумма весов всех экземпляров;
    - единицы API: размеры в мм, вес в мг (в Book.weight — граммы ×1000);
    - если поле у книги пустое — берём дефолт из настроек.
    """
    items = list(order.items.select_related('book').all())
    max_length = Decimal('0')
    max_width = Decimal('0')
    max_height = Decimal('0')
    total_weight_g = Decimal('0')
    default_weight = _as_decimal(
        getattr(settings, 'FIVEPOST_DEFAULT_WEIGHT_G', 500), '500',
    )
    for item in items:
        book = item.book
        qty = max(1, int(item.qty or 1))
        if book is not None:
            if book.length and book.length > 0:
                max_length = max(max_length, _as_decimal(book.length))
            if book.width and book.width > 0:
                max_width = max(max_width, _as_decimal(book.width))
            if book.height and book.height > 0:
                max_height = max(max_height, _as_decimal(book.height))
            weight_g = (
                _as_decimal(book.weight)
                if book.weight and book.weight > 0 else default_weight
            )
        else:
            weight_g = default_weight
        total_weight_g += weight_g * qty
    if max_length <= 0:
        max_length = _as_decimal(
            getattr(settings, 'FIVEPOST_DEFAULT_LENGTH_MM', 200), '200',
        )
    if max_width <= 0:
        max_width = _as_decimal(
            getattr(settings, 'FIVEPOST_DEFAULT_WIDTH_MM', 130), '130',
        )
    if max_height <= 0:
        max_height = _as_decimal(
            getattr(settings, 'FIVEPOST_DEFAULT_HEIGHT_MM', 30), '30',
        )
    weight_mg = int(
        (total_weight_g * Decimal('1000')).quantize(
            Decimal('1'), rounding=ROUND_HALF_UP,
        )
    )
    # 5Post требует каждое измерение > 1 (мм/мг)
    return {
        'length': max(2, int(round(max_length))),
        'width': max(2, int(round(max_width))),
        'height': max(2, int(round(max_height))),
        'weight': max(2, weight_mg),
    }


def build_order_payload(order, sender_order_id=None):
    """Собрать тело POST /api/v3/orders для одного заказа (одно грузоместо)."""
    items = list(order.items.select_related('book').order_by('pk'))
    if not items:
        raise FivePostError('В заказе нет позиций для 5Post', code='empty_order')
    sender_location = str(
        getattr(settings, 'FIVEPOST_WAREHOUSE_LOCATION_ID', '') or ''
    ).strip()
    if not sender_location:
        raise FivePostError(
            'Не настроен FIVEPOST_WAREHOUSE_LOCATION_ID (склад 5Post)',
            code='not_configured',
        )
    if not order.fivepost_point_id:
        raise FivePostError('В заказе не выбрана точка 5Post', code='point_required')
    sender_id = str(sender_order_id or order.fivepost_sender_order_id or order.number)
    if not sender_id:
        raise FivePostError('У заказа нет номера для 5Post', code='bad_request')
    vat = int(getattr(settings, 'FIVEPOST_VAT', 0))
    product_values = []
    total = Decimal('0')
    for item in items:
        qty = max(1, int(item.qty or 1))
        unit_price = _as_decimal(item.price)
        total += unit_price * qty
        product = {
            'name': str(item.title or 'Книга')[:200],
            'value': qty,
            'price': _money(unit_price),
            'currency': 'RUB',
            'vat': vat,
        }
        if item.book is not None and item.book.sku:
            product['vendorCode'] = str(item.book.sku)[:100]
        product_values.append(product)
    package = calc_package(order)
    delivery_cost = _as_decimal(order.delivery_cost, '0')
    prepaid = bool(getattr(settings, 'FIVEPOST_PREPAID', True))
    payment_type = 'PREPAYMENT' if prepaid else str(
        getattr(settings, 'FIVEPOST_PAYMENT_TYPE', 'CASHLESS')
    )
    # PREPAYMENT при paymentValue > 0 5Post отклонит — подстраховка на случай
    # переключения FIVEPOST_PREPAID без смены FIVEPOST_PAYMENT_TYPE
    if not prepaid and payment_type == 'PREPAYMENT':
        payment_type = 'CASHLESS'
    payment_value = Decimal('0') if prepaid else total + delivery_cost
    client_phone = _normalize_phone(order.phone)
    if not client_phone:
        raise FivePostError(
            'Некорректный телефон покупателя для 5Post', code='bad_phone',
        )
    order_data = {
        'senderOrderId': sender_id,
        'clientOrderId': str(order.number or sender_id),
        'brandName': str(getattr(settings, 'FIVEPOST_BRAND_NAME', 'Горы книг')),
        'clientName': str(order.customer_name or ''),
        'clientPhone': client_phone,
        'senderLocation': sender_location,
        'receiverLocation': str(order.fivepost_point_id),
        'undeliverableOption': str(
            getattr(settings, 'FIVEPOST_UNDELIVERABLE_OPTION', 'RETURN')
        ),
        'cost': {
            'paymentValue': _money(payment_value),
            'paymentCurrency': 'RUB',
            'paymentType': payment_type,
            'price': _money(total),
            'priceCurrency': 'RUB',
            'deliveryCost': _money(delivery_cost),
            'deliveryCostCurrency': 'RUB',
        },
        'cargoes': [{
            'senderCargoId': f'{sender_id}-1',
            'height': package['height'],
            'length': package['length'],
            'width': package['width'],
            'weight': package['weight'],
            'price': _money(total),
            'currency': 'RUB',
            'vat': vat,
            'productValues': product_values,
        }],
    }
    if order.email:
        order_data['clientEmail'] = str(order.email)
    return {'partnerOrders': [order_data]}


def parse_order_response(data, sender_order_id):
    """Разобрать ответ POST /api/v3/orders.

    Возвращает dict: created, order_id, sender_order_id, barcodes, errors, raw.
    Дубликат senderOrderId (created=false + orderId в ответе) считаем успехом:
    это повтор после потерянного ответа, orderId берём из ответа 5Post.
    """
    rows = []
    if isinstance(data, list):
        rows = data
    elif isinstance(data, dict):
        rows = data.get('content') if isinstance(data.get('content'), list) else [data]
    row = next(
        (r for r in rows if isinstance(r, dict)
         and str(r.get('senderOrderId') or '') == str(sender_order_id)),
        rows[0] if rows and isinstance(rows[0], dict) else {},
    )
    errors = row.get('errors') or []
    duplicate_order_id = _duplicate_order_id(errors)
    order_id = str(row.get('orderId') or duplicate_order_id or '').strip()
    created = bool(row.get('created'))
    # Повтор после потерянного ответа: 5Post возвращает created=false и
    # ошибку кода 20 «senderOrderId уже существует»; orderId может лежать
    # как на верхнем уровне, так и в errors[].conflictsInfo[].
    # Только этот случай считаем успехом; остальные ошибки (даже если в
    # ответе есть orderId) — реальный отказ создания.
    duplicate = created or bool(duplicate_order_id) or _is_duplicate_sender_order(errors)
    if not order_id or not duplicate:
        messages = []
        code = ''
        for err in errors:
            if isinstance(err, dict):
                messages.append(str(
                    err.get('message') or err.get('text') or err.get('errorMsg') or err
                ))
                if not code:
                    code = err.get('code') or ''
            else:
                messages.append(str(err))
        raise FivePostError(
            '; '.join(messages)[:MAX_PAYLOAD_LOG]
            or '5Post не вернул orderId',
            code=code,
            payload=row,
        )
    barcodes = []
    for cargo in row.get('cargoes') or []:
        if isinstance(cargo, dict) and cargo.get('barcode'):
            barcodes.append(str(cargo['barcode']))
    return {
        'created': created,
        'order_id': order_id,
        'sender_order_id': str(row.get('senderOrderId') or sender_order_id),
        'barcodes': barcodes,
        'errors': errors,
        'raw': row,
    }


def _is_duplicate_sender_order(errors):
    """Ответ 5Post про уже существующий senderOrderId (код 20/конфликт)."""
    for err in errors or []:
        if not isinstance(err, dict):
            continue
        code = str(err.get('code') or '')
        conflicts = [
            item for item in (err.get('conflictsInfo') or [])
            if isinstance(item, dict)
        ]
        if conflicts:
            # Если есть conflictsInfo — смотрим именно на поле senderOrderId
            for conflict in conflicts:
                field = str(
                    conflict.get('conflictedField')
                    or conflict.get('conflicedField')
                    or ''
                )
                if field == 'senderOrderId':
                    return True
            continue
        if code == '20':
            return True
    return False


def _duplicate_order_id(errors):
    """Достать orderId существующего заказа из conflictsInfo (код 20)."""
    for err in errors or []:
        if not isinstance(err, dict):
            continue
        code = str(err.get('code') or '')
        conflicts = [
            item for item in (err.get('conflictsInfo') or [])
            if isinstance(item, dict)
        ]
        if conflicts:
            for conflict in conflicts:
                field = str(
                    conflict.get('conflictedField')
                    or conflict.get('conflicedField')
                    or ''
                )
                if field == 'senderOrderId':
                    order_id = (
                        conflict.get('conflictedOrderId')
                        or conflict.get('existedOrderId')
                    )
                    if order_id:
                        return str(order_id)
            continue
        if code == '20':
            order_id = (
                err.get('orderId') or err.get('conflictedOrderId')
                or err.get('existedOrderId')
            )
            if order_id:
                return str(order_id)
    return ''


# Поля FivePostPoint, которые обновляет синхронизация справочника
_POINT_UPDATE_FIELDS = (
    'mdm_code', 'name', 'partner_name', 'point_type', 'full_address', 'city',
    'region', 'zip_code', 'lat', 'lon', 'work_hours',
    'multiplace_delivery_allowed', 'is_active', 'fetched_at',
)


def sync_points_from_api(client=None, dry_run=False):
    """Загрузить точки выдачи 5Post и обновить FivePostPoint.

    Возвращает статистику {'fetched', 'created', 'updated', 'deactivated'}.
    При пустом ответе 5Post ничего не удаляет (защита от сбоя).
    """
    from django.utils import timezone

    client = client or FivePostClient()
    raw_points = list(client.iter_pickup_points())
    if not raw_points:
        raise FivePostError(
            '5Post вернул пустой список точек выдачи', code='empty_points',
        )
    now = timezone.now()
    existing = {
        str(point.point_id): point
        for point in FivePostPoint.objects.all()
    }
    seen = set()
    to_create = []
    to_update = []
    for raw in raw_points:
        if not isinstance(raw, dict):
            continue
        raw_id = str(raw.get('point_id') or '')
        if not raw_id:
            continue
        try:
            point_uuid = UUID(raw_id)
        except (ValueError, AttributeError, TypeError):
            continue
        key = str(point_uuid)
        if key in seen:
            continue
        seen.add(key)
        values = {
            'mdm_code': str(raw.get('mdm_code') or '')[:16],
            'name': str(raw.get('name') or '')[:200],
            'partner_name': str(raw.get('partner_name') or '')[:100],
            'point_type': str(raw.get('point_type') or '')[:20],
            'full_address': str(raw.get('full_address') or '')[:400],
            'city': str(raw.get('city') or '')[:120],
            'region': str(raw.get('region') or '')[:120],
            'zip_code': str(raw.get('zip_code') or '')[:20],
            'lat': raw.get('lat'),
            'lon': raw.get('lon'),
            'work_hours': raw.get('work_hours') or [],
            'multiplace_delivery_allowed': bool(raw.get('multiplace_delivery_allowed')),
            'is_active': True,
            'fetched_at': now,
        }
        if key in existing:
            point = existing[key]
            for field, value in values.items():
                setattr(point, field, value)
            to_update.append(point)
        else:
            to_create.append(FivePostPoint(point_id=point_uuid, **values))
    active_missing = {
        key for key, point in existing.items()
        if key not in seen and point.is_active
    }
    stats = {
        'fetched': len(seen),
        'created': len(to_create),
        'updated': len(to_update),
        'deactivated': len(active_missing),
    }
    if dry_run:
        return stats
    with transaction.atomic():
        if to_create:
            FivePostPoint.objects.bulk_create(to_create, batch_size=500)
        if to_update:
            FivePostPoint.objects.bulk_update(
                to_update, _POINT_UPDATE_FIELDS, batch_size=500,
            )
        if active_missing:
            FivePostPoint.objects.filter(
                point_id__in=[UUID(key) for key in active_missing],
            ).update(is_active=False)
    return stats


