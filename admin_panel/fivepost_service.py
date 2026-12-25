"""
Бизнес-логика интеграции 5Post для админки и management-команд.

Содержит:
- маппинг статусов 5Post → статусы заказа;
- письмо покупателю с трек-ссылкой (Django send_mail);
- создание отправления (POST /api/v3/orders), идемпотентность;
- обновление статусов (POST /api/v1/getOrderStatus) с лимитом 1 раз/час;
- отмену отправления (DELETE /api/v2/cancelOrder/...);
- получение этикетки PDF/ZIP с проверкой results.txt;
- сборку данных склада для разового POST /api/v1/warehouse.

Секреты и персональные данные в лог не попадают; сеть — только через
storefront.fivepost.FivePostClient (в тестах подменяется mock-клиентом).
"""

import io
import json
import logging
import re
import zipfile
from datetime import timedelta
from urllib.parse import quote

from django.conf import settings
from django.core.mail import send_mail
from django.utils import timezone

from storefront.fivepost import FivePostClient, FivePostError

logger = logging.getLogger(__name__)

# Статусы 5Post, после которых синхронизация/отмена уже не нужны.
# REJECTED сюда НЕ входит: 5Post может принять/переадресовать заказ позже.
FINAL_5POST_STATUSES = ('DONE', 'CANCELLED', 'INTERRUPTED')
ATTENTION_5POST_STATUSES = ('REJECTED', 'UNCLAIMED', 'PROBLEM')
STATUS_TO_ORDER_STATUS = {
    'IN_PROCESS': 'shipped',
    'DONE': 'done',
    'CANCELLED': 'cancelled',
    'INTERRUPTED': 'cancelled',
}
STATUS_SYNC_BATCH_SIZE = 100
LABEL_DELAY_SECONDS = 30
TRACKING_URL_TEMPLATE = 'https://fivepost.ru/tracking?id={order_number}'

# Обязательные поля склада: имя настройки → поле API POST /api/v1/warehouse
WAREHOUSE_REQUIRED_SETTINGS = (
    ('FIVEPOST_WAREHOUSE_LOCATION_ID', 'partnerLocationId'),
    ('FIVEPOST_WAREHOUSE_NAME', 'name'),
    ('FIVEPOST_WAREHOUSE_COUNTRY_ID', 'countryId'),
    ('FIVEPOST_WAREHOUSE_REGION_CODE', 'regionCode'),
    ('FIVEPOST_WAREHOUSE_FEDERAL_DISTRICT', 'federalDistrict'),
    ('FIVEPOST_WAREHOUSE_REGION', 'region'),
    ('FIVEPOST_WAREHOUSE_INDEX', 'index'),
    ('FIVEPOST_WAREHOUSE_CITY', 'city'),
    ('FIVEPOST_WAREHOUSE_STREET', 'street'),
    ('FIVEPOST_WAREHOUSE_HOUSE_NUMBER', 'houseNumber'),
    ('FIVEPOST_WAREHOUSE_COORDINATES', 'coordinates'),
    ('FIVEPOST_WAREHOUSE_CONTACT_PHONE', 'contactPhoneNumber'),
    ('FIVEPOST_WAREHOUSE_TIMEZONE', 'timeZone'),
)


def build_warehouse_payload():
    """Собрать тело POST /api/v1/warehouse из настроек FIVEPOST_WAREHOUSE_*.

    Ничего не отправляет и не пишет секреты; при пустых обязательных
    настройках перечисляет имена переменных в ошибке.
    """
    missing = []
    payload = {}
    for setting_name, api_name in WAREHOUSE_REQUIRED_SETTINGS:
        value = str(getattr(settings, setting_name, '') or '').strip()
        if not value:
            missing.append(setting_name)
        payload[api_name] = value

    raw_days = str(
        getattr(settings, 'FIVEPOST_WAREHOUSE_OPEN_DAYS', '') or ''
    ).strip()
    days = []
    for chunk in raw_days.replace(';', ',').split(','):
        chunk = chunk.strip()
        if not chunk:
            continue
        try:
            day = int(chunk)
        except ValueError:
            raise FivePostError(
                'FIVEPOST_WAREHOUSE_OPEN_DAYS должен содержать дни 1..7 '
                'через запятую',
                code='not_configured',
            ) from None
        if day < 1 or day > 7:
            raise FivePostError(
                'FIVEPOST_WAREHOUSE_OPEN_DAYS: день должен быть от 1 до 7',
                code='not_configured',
            )
        if day not in days:
            days.append(day)
    if not days:
        missing.append('FIVEPOST_WAREHOUSE_OPEN_DAYS')

    open_from = str(
        getattr(settings, 'FIVEPOST_WAREHOUSE_OPEN_FROM', '') or ''
    ).strip()
    open_till = str(
        getattr(settings, 'FIVEPOST_WAREHOUSE_OPEN_TILL', '') or ''
    ).strip()
    time_re = re.compile(r'^\d{1,2}:\d{2}:\d{2}$')
    coordinates = payload.get('coordinates', '')
    if coordinates and not re.match(
        r'^\s*-?\d+(?:\.\d+)?\s*,\s*-?\d+(?:\.\d+)?\s*$', coordinates,
    ):
        raise FivePostError(
            'FIVEPOST_WAREHOUSE_COORDINATES: нужен формат «широта, долгота», '
            'например 43.585, 39.723',
            code='not_configured',
        )
    for setting_name, value in (
        ('FIVEPOST_WAREHOUSE_OPEN_FROM', open_from),
        ('FIVEPOST_WAREHOUSE_OPEN_TILL', open_till),
    ):
        if not value:
            missing.append(setting_name)
        elif not time_re.match(value):
            raise FivePostError(
                f'{setting_name}: время должно быть в формате ЧЧ:ММ:СС',
                code='not_configured',
            )
    if missing:
        raise FivePostError(
            'Не заполнены настройки склада 5Post: ' + ', '.join(missing),
            code='not_configured',
        )
    payload['workingTime'] = [
        {
            'dayNumber': day,
            'timeFrom': open_from,
            'timeTill': open_till,
        }
        for day in days
    ]
    return payload


def tracking_url(order):
    """Ссылка на отслеживание 5Post по clientOrderId (номер заказа)."""
    number = str(order.number or order.fivepost_sender_order_id or '').strip()
    if not number:
        return ''
    return TRACKING_URL_TEMPLATE.format(order_number=quote(number, safe=''))


def map_fivepost_status_to_order_status(fivepost_status):
    """Статус 5Post → статус заказа; None — не менять автоматически."""
    status = str(fivepost_status or '').strip().upper()
    return STATUS_TO_ORDER_STATUS.get(status)


def fivepost_requires_attention(fivepost_status):
    """REJECTED/UNCLAIMED/PROBLEM требуют внимания менеджера."""
    return str(fivepost_status or '').strip().upper() in ATTENTION_5POST_STATUSES


def send_track_email(order):
    """Отправить покупателю письмо с трек-ссылкой; не роняет заказ при сбое."""
    email = str(order.email or '').strip()
    if not email:
        return False
    link = tracking_url(order)
    lines = [
        f'Здравствуйте, {order.customer_name or "покупатель"}!',
        '',
        f'Ваш заказ {order.number} передан в доставку 5Post.',
    ]
    point = order.fivepost_point_address or order.fivepost_point_name
    if point:
        lines.append(f'Пункт выдачи: {point}.')
    lines.extend([
        '',
        f'Отследить заказ: {link}',
        '',
        'С уважением, «Горы книг»',
    ])
    subject = f'Заказ {order.number}: отслеживание 5Post'
    try:
        send_mail(
            subject,
            '\n'.join(lines),
            getattr(settings, 'DEFAULT_FROM_EMAIL', 'noreply@goraknig.ru'),
            [email],
            fail_silently=False,
        )
        return True
    except Exception:  # noqa: BLE001 — сбой почты не должен ломать отправление
        # Без exc_info: текст SMTP-ошибки может содержать email покупателя
        logger.warning(
            '5Post: не удалось отправить письмо с треком по заказу pk=%s',
            order.pk,
        )
        return False


def create_shipment(order, client=None):
    """Создать отправление 5Post для заказа и сохранить ответ.

    Повторный вызов при уже сохранённом fivepost_order_id запрещён.
    При ошибке API текст ошибки сохраняется в fivepost_error (без секретов).
    При успехе отправляет покупателю письмо с трек-ссылкой.
    """
    if order.delivery != 'fivepost':
        raise FivePostError(
            'Заказ оформлен не через 5Post', code='bad_delivery',
        )
    if order.fivepost_order_id:
        raise FivePostError(
            'Отправление 5Post для заказа уже создано', code='already_created',
        )
    if order.status not in ('new', 'confirmed'):
        raise FivePostError(
            'Отправление 5Post можно создать только для нового или '
            'подтверждённого заказа',
            code='bad_status',
        )
    if not order.number:
        raise FivePostError('У заказа нет номера', code='bad_request')
    sender_id = str(order.fivepost_sender_order_id or order.number)
    client = client or FivePostClient()
    try:
        result = client.create_order(order, sender_order_id=sender_id)
    except FivePostError as exc:
        order.fivepost_error = str(exc)[:300]
        order.save(update_fields=['fivepost_error', 'updated_at'])
        raise
    if not isinstance(result, dict) or not result.get('order_id'):
        raise FivePostError('5Post не вернул orderId', code='bad_response')

    order.fivepost_sender_order_id = str(
        result.get('sender_order_id') or sender_id
    )[:64]
    order.fivepost_order_id = str(result['order_id'])[:36]
    barcodes = result.get('barcodes') or []
    if barcodes:
        order.fivepost_barcode = str(barcodes[0])[:64]
    order.fivepost_status = 'NEW'
    order.fivepost_error = ''
    order.save(update_fields=[
        'fivepost_sender_order_id', 'fivepost_order_id', 'fivepost_barcode',
        'fivepost_status', 'fivepost_error', 'updated_at',
    ])
    # Письмо отправляем после сохранения: даже сбой почты не откатит отправление
    send_track_email(order)
    return result


def _apply_status_row(order, row, now, dry_run=False):
    """Применить одну строку ответа getOrderStatus к заказу."""
    status = str(row.get('status') or '').strip().upper()[:20]
    execution = str(row.get('executionStatus') or '').strip()[:40]
    mile_type = str(row.get('mileType') or '').strip()[:20]
    error_desc = str(row.get('errorDesc') or '').strip()
    if status in ATTENTION_5POST_STATUSES:
        # REJECTED не конечный, но менеджер должен увидеть причину
        error_value = error_desc or (
            f'5Post: статус {status} требует внимания менеджера'
        )
    else:
        error_value = error_desc
    updates = {
        'fivepost_status': status or order.fivepost_status,
        'fivepost_execution_status': execution or order.fivepost_execution_status,
        'fivepost_mile_type': mile_type or order.fivepost_mile_type,
        # Время нашего опроса, а не changeDate 5Post: иначе при неизменном
        # статусе лимит «не чаще 1 раза в час» не работал бы.
        'fivepost_status_at': now,
        'fivepost_error': error_value[:300],
    }
    mapped = map_fivepost_status_to_order_status(status)
    if mapped and order.status != mapped:
        # Не откатываем завершённый/отменённый заказ обратно в «Отправлен»
        if not (order.status in ('done', 'cancelled') and mapped == 'shipped'):
            updates['status'] = mapped
    if dry_run:
        return updates
    for field, value in updates.items():
        setattr(order, field, value)
    order.save(update_fields=[*updates.keys(), 'updated_at'])
    return updates


def sync_statuses(orders, force=False, dry_run=False, now=None, client=None):
    """Обновить статусы 5Post для переданных заказов (батчи ≤100).

    Пропускает заказы не 5Post, без orderId, в конечных статусах и с
    fivepost_status_at моложе FIVEPOST_STATUS_SYNC_MINUTES (если не force).
    Возвращает статистику без персональных данных.
    """
    now = now or timezone.now()
    minutes = int(getattr(settings, 'FIVEPOST_STATUS_SYNC_MINUTES', 60))
    client = client or FivePostClient()
    orders = list(orders)
    stats = {
        'checked': len(orders),
        'eligible': 0,
        'updated': 0,
        'skipped': 0,
        'errors': 0,
        'error_messages': [],
    }
    eligible = []
    for order in orders:
        if order.delivery != 'fivepost' or not order.fivepost_order_id:
            stats['skipped'] += 1
            continue
        if str(order.fivepost_status or '').upper() in FINAL_5POST_STATUSES:
            stats['skipped'] += 1
            continue
        sender_id = str(order.fivepost_sender_order_id or order.number or '')
        if not sender_id:
            stats['skipped'] += 1
            continue
        if not force and order.fivepost_status_at:
            if now - order.fivepost_status_at < timedelta(minutes=minutes):
                stats['skipped'] += 1
                continue
        eligible.append(order)
    stats['eligible'] = len(eligible)
    for start in range(0, len(eligible), STATUS_SYNC_BATCH_SIZE):
        batch = eligible[start:start + STATUS_SYNC_BATCH_SIZE]
        sender_ids = [
            str(order.fivepost_sender_order_id or order.number)
            for order in batch
        ]
        by_sender = dict(zip(sender_ids, batch))
        try:
            rows = client.get_order_status(sender_ids)
        except FivePostError as exc:
            stats['errors'] += 1
            stats['error_messages'].append(str(exc)[:300])
            # Без exc_info и текста ошибки: в них могут быть данные покупателя
            logger.warning(
                '5Post: ошибка получения статусов батча из %s заказов',
                len(batch),
            )
            continue
        if not isinstance(rows, list):
            rows = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            sender = str(row.get('senderOrderId') or '')
            order = by_sender.get(sender)
            if order is None and row.get('orderId'):
                order = next(
                    (item for item in batch
                     if item.fivepost_order_id == str(row.get('orderId'))),
                    None,
                )
            if order is None:
                continue
            _apply_status_row(order, row, now=now, dry_run=dry_run)
            stats['updated'] += 1
    return stats


def cancel_shipment(order, client=None):
    """Отменить отправление 5Post до выдачи.

    В статусах NEW/DONE/CANCELLED 5Post отмену не принимает — показываем
    ошибку до запроса. После отмены нельзя создать новое отправление с тем
    же senderOrderId/штрихкодом (это предупреждение в админке).
    """
    if order.delivery != 'fivepost':
        raise FivePostError('Заказ оформлен не через 5Post', code='bad_delivery')
    sender_id = str(order.fivepost_sender_order_id or order.number or '')
    if not order.fivepost_order_id and not order.fivepost_sender_order_id:
        raise FivePostError('Отправление 5Post ещё не создано', code='no_shipment')
    if not sender_id:
        raise FivePostError('Не указан номер заказа для 5Post', code='bad_request')
    status = str(order.fivepost_status or '').strip().upper()
    if status in ('NEW', 'DONE', 'CANCELLED'):
        raise FivePostError(
            f'5Post не отменит отправление в статусе {status}',
            code='cancel_forbidden',
        )
    client = client or FivePostClient()
    try:
        result = client.cancel_order(sender_id)
    except FivePostError as exc:
        order.fivepost_error = str(exc)[:300]
        order.save(update_fields=['fivepost_error', 'updated_at'])
        raise
    order.fivepost_status = 'CANCELLED'
    order.fivepost_status_at = timezone.now()
    order.fivepost_error = ''
    if order.status != 'done':
        order.status = 'cancelled'
    order.save(update_fields=[
        'fivepost_status', 'fivepost_status_at', 'fivepost_error', 'status',
        'updated_at',
    ])
    return result


def _check_orders_for_labels(orders):
    """Проверить, что отправления созданы и прошло ≥30 с с момента создания."""
    orders = list(orders)
    if not orders:
        raise FivePostError('Не выбраны заказы для этикетки', code='bad_request')
    now = timezone.now()
    for order in orders:
        if order.delivery != 'fivepost' or not order.fivepost_order_id:
            raise FivePostError(
                f'Заказ {order.number}: отправление 5Post не создано',
                code='label_not_ready',
            )
        if order.updated_at and now - order.updated_at < timedelta(
            seconds=LABEL_DELAY_SECONDS
        ):
            raise FivePostError(
                'Этикетка 5Post будет готова не раньше чем через 30 секунд '
                'после создания отправления',
                code='label_not_ready',
            )
    return orders


def _extract_zip_error(data):
    """Если 5Post вернул ZIP с ошибочным results.txt — вернуть текст ошибки."""
    if not data.startswith(b'PK'):
        return ''
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = archive.namelist()
            if 'results.txt' not in names:
                return ''
            text = archive.read('results.txt').decode(
                'utf-8', errors='replace',
            ).strip()
            if not text:
                return ''
            low = text.lower()
            has_pdf = any(name.lower().endswith('.pdf') for name in names)
            markers = (
                'error', 'ошибка', 'ошибк', 'не найден', 'not found',
                'fail', 'invalid', 'отсутств',
            )
            if any(marker in low for marker in markers):
                return text[:300]
            if not has_pdf:
                return f'В архиве 5Post нет PDF с этикеткой: {text}'[:300]
    except (zipfile.BadZipFile, OSError, KeyError):
        return ''
    return ''


def _header_value(headers, name):
    for key, value in (headers or {}).items():
        if str(key).lower() == name.lower():
            return str(value)
    return ''


def get_labels_data(orders, fmt='PDF', client=None):
    """Получить этикетку 5Post: (bytes, content_type, filename).

    Проверяет создание отправления и паузу 30 с; ошибку из results.txt
    внутри ZIP превращает в FivePostError с текстом для менеджера.
    """
    orders = _check_orders_for_labels(orders)
    sender_ids = [
        str(order.fivepost_sender_order_id or order.number)
        for order in orders
    ]
    client = client or FivePostClient()
    data = client.get_label(sender_ids, fmt=fmt)
    if isinstance(data, tuple) and len(data) == 2:
        body, headers = data
    else:
        body, headers = data, {}
    if not isinstance(body, (bytes, bytearray)):
        raise FivePostError(
            '5Post вернул некорректный ответ этикетки', code='bad_response',
        )
    body = bytes(body)
    if not body.startswith(b'%PDF') and not body.startswith(b'PK'):
        # 5Post иногда отдаёт ошибку JSON с HTTP 200 — не отдаём её как PDF
        message = ''
        code = 'label_error'
        try:
            parsed = json.loads(body.decode('utf-8'))
        except (ValueError, UnicodeDecodeError):
            parsed = None
        if isinstance(parsed, dict):
            value = (
                parsed.get('errorMsg') or parsed.get('message')
                or parsed.get('detail') or parsed.get('error')
            )
            if isinstance(value, list):
                value = '; '.join(
                    str(item.get('message') or item) if isinstance(item, dict)
                    else str(item)
                    for item in value
                )
            if value and not isinstance(value, bool):
                message = str(value)
            code = str(parsed.get('errorCode') or code)
        raise FivePostError(
            (message or '5Post вернул ответ этикетки не в формате PDF/ZIP')[:300],
            code=code,
        )
    zip_error = _extract_zip_error(body)
    if zip_error:
        raise FivePostError(zip_error, code='label_error')
    content_type = _header_value(headers, 'Content-Type').split(';')[0].strip().lower()
    is_zip = body.startswith(b'PK') or 'zip' in content_type
    if not content_type:
        content_type = 'application/zip' if is_zip else 'application/pdf'
    if is_zip:
        filename = 'fivepost-labels.zip'
    elif len(orders) == 1:
        filename = f'fivepost-{orders[0].number or orders[0].pk}.pdf'
    else:
        filename = 'fivepost-labels.pdf'
    return body, content_type, filename
