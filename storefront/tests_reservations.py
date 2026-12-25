"""
Тесты броней книг из корзин (1 час): POST/GET/DELETE /api/reservations/
и запрет чужого заказа, пока книга забронирована.

Токен браузера передаётся заголовком X-Client-Token (анонимный id из
localStorage витрины): по нему сервер отличает владельца брони от других.
"""

import json
from datetime import timedelta
from unittest import mock

from django.core.cache import cache
from django.db import IntegrityError
from django.test import Client, TestCase
from django.utils import timezone

from admin_panel.models import BookReservation, Order
from storefront.tests import make_book

TOKEN_A = 'browser-token-aaaa'
TOKEN_B = 'browser-token-bbbb'


class ReservationApiTests(TestCase):
    def setUp(self):
        cache.clear()
        self.book = make_book(stock=1)
        self.other = make_book(title='Двенадцать', stock=1)

    # ── Вспомогательные запросы с токеном браузера ───────────────────────

    def _headers(self, token):
        headers = {}
        if token is not None:
            headers['HTTP_X_CLIENT_TOKEN'] = token
        return headers

    def post_json(self, url, payload, token=None, client=None):
        return (client or self.client).post(
            url, data=json.dumps(payload), content_type='application/json',
            **self._headers(token),
        )

    def get_json(self, url, token=None):
        return self.client.get(url, **self._headers(token))

    def delete(self, url, token=None, client=None):
        return (client or self.client).delete(url, **self._headers(token))

    def reserve(self, book, token=TOKEN_A):
        return self.post_json('/api/reservations/', {'book_id': book.pk}, token)

    # ── Создание, срок, истечение ─────────────────────────────────────────

    def test_reserve_creates_reservation_for_one_hour(self):
        """POST бронирует книгу на 1 час и помечает владельца mine=true."""
        before = timezone.now()
        response = self.reserve(self.book)

        self.assertEqual(response.status_code, 201)
        payload = response.json()
        self.assertEqual(payload['book_id'], self.book.pk)
        self.assertTrue(payload['reserved'])
        self.assertTrue(payload['mine'])
        self.assertIn('expires_at', payload)
        self.assertGreater(payload['expires_in'], 3500)
        self.assertLessEqual(payload['expires_in'], 3600)
        self.assertEqual(response['Cache-Control'], 'no-store')

        reservation = BookReservation.objects.get(book_id=self.book.pk)
        self.assertEqual(reservation.client_token, TOKEN_A)
        delta = reservation.expires_at - before
        self.assertGreaterEqual(delta.total_seconds(), 3590)
        self.assertLessEqual(delta.total_seconds(), 3610)

    def test_reserve_requires_valid_client_token(self):
        """Без токена или с коротким токеном бронь не создаётся."""
        missing = self.post_json('/api/reservations/', {'book_id': self.book.pk})
        self.assertEqual(missing.status_code, 400)
        self.assertEqual(missing.json()['error'], 'client_token_required')

        short = self.reserve(self.book, token='abc')
        self.assertEqual(short.status_code, 400)
        self.assertEqual(short.json()['error'], 'client_token_required')
        self.assertFalse(BookReservation.objects.exists())

    def test_reserve_rejects_bad_or_unavailable_book(self):
        """Некорректный id, проданная и снятая с витрины книга отклоняются."""
        bad = self.post_json('/api/reservations/', {'book_id': 'нет'}, TOKEN_A)
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(bad.json()['error'], 'bad_book')

        sold = make_book(title='Продано', stock=0)
        sold_response = self.reserve(sold)
        self.assertEqual(sold_response.status_code, 400)
        self.assertEqual(sold_response.json()['error'], 'book_unavailable')

        hidden = make_book(title='Скрыто', is_published=False)
        hidden_response = self.reserve(hidden)
        self.assertEqual(hidden_response.status_code, 400)
        self.assertEqual(hidden_response.json()['error'], 'book_unavailable')
        self.assertFalse(BookReservation.objects.exists())

    def test_second_browser_cannot_take_active_reservation(self):
        """Пока бронь активна, другой браузер получает 409 и бронь не меняется."""
        self.reserve(self.book)
        first = BookReservation.objects.get(book_id=self.book.pk)

        response = self.reserve(self.book, TOKEN_B)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()['error'], 'book_reserved')

        first.refresh_from_db()
        self.assertEqual(first.client_token, TOKEN_A)

    def test_same_browser_keeps_reservation_without_extension(self):
        """Повторный POST владельца возвращает ту же бронь и срок не продлевает.

        Иначе бронь можно было бы держать бесконечно, повторяя запрос.
        """
        self.reserve(self.book)
        row = BookReservation.objects.get(book_id=self.book.pk)
        row.expires_at = timezone.now() + timedelta(minutes=5)
        row.save(update_fields=['expires_at'])
        before = row.expires_at

        response = self.reserve(self.book)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()['mine'])

        row.refresh_from_db()
        self.assertEqual(row.expires_at, before)
        self.assertLess(row.expires_at, timezone.now() + timedelta(minutes=6))
        self.assertEqual(BookReservation.objects.filter(book_id=self.book.pk).count(), 1)

    def test_multi_copy_book_is_not_reserved(self):
        """Лот в нескольких экземплярах не бронируется: остальных копий хватает."""
        multi = make_book(title='Два экземпляра', stock=2)
        response = self.reserve(multi)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()['error'], 'reservation_single_only')
        self.assertFalse(BookReservation.objects.filter(book_id=multi.pk).exists())

    def test_active_reservations_limited_per_browser(self):
        """Один браузер не может занять больше лимита книг одновременно."""
        with mock.patch('storefront.api.RESERVATION_MAX_PER_TOKEN', 1):
            first = self.reserve(self.book)
            self.assertEqual(first.status_code, 201)
            second = self.reserve(self.other)
            self.assertEqual(second.status_code, 409)
            self.assertEqual(second.json()['error'], 'too_many_reservations')
        self.assertFalse(BookReservation.objects.filter(book_id=self.other.pk).exists())

    def test_active_reservations_limited_per_ip(self):
        """Смена анонимного токена не обходит лимит активных броней с IP."""
        with mock.patch('storefront.api.RESERVATION_MAX_PER_IP', 1):
            first = self.reserve(self.book, TOKEN_A)
            self.assertEqual(first.status_code, 201)
            # Другой браузер (другой токен), но тот же IP — получает отказ
            second = self.reserve(self.other, TOKEN_B)
            self.assertEqual(second.status_code, 409)
            self.assertEqual(second.json()['error'], 'too_many_reservations')
        row = BookReservation.objects.get(book_id=self.book.pk)
        self.assertEqual(row.client_ip, '127.0.0.1')
        self.assertFalse(BookReservation.objects.filter(book_id=self.other.pk).exists())

    def test_reservation_rate_limit_and_no_store_error(self):
        """Частые POST броней ограничиваются, ошибка тоже без кэша."""
        with mock.patch('storefront.api.RESERVATION_RATE_LIMIT', 1):
            first = self.reserve(self.book)
            self.assertEqual(first.status_code, 201)
            second = self.reserve(self.other)
            self.assertEqual(second.status_code, 429)
            self.assertEqual(second.json()['error'], 'rate_limited')
            self.assertEqual(second['Cache-Control'], 'no-store')

    def test_integrity_error_on_create_returns_book_reserved(self):
        """Гонка на уровне БД (IntegrityError) отдаётся как 409 book_reserved."""
        with mock.patch(
            'storefront.api.BookReservation.objects.create',
            side_effect=IntegrityError('duplicate key'),
        ):
            response = self.reserve(self.book)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()['error'], 'book_reserved')
        self.assertEqual(response['Cache-Control'], 'no-store')

    def test_expired_reservation_is_invisible_and_taken_by_another(self):
        """Истёкшая бронь не видна в статусах и достаётся другому браузеру."""
        BookReservation.objects.create(
            book=self.book, client_token=TOKEN_A,
            expires_at=timezone.now() - timedelta(minutes=1),
        )
        status = self.get_json('/api/reservations/', TOKEN_A)
        self.assertEqual(status.status_code, 200)
        self.assertEqual(status.json()['results'], [])
        self.assertFalse(
            BookReservation.objects.filter(book_id=self.book.pk).exists(),
            'GET статусов должен подчищать истёкшую бронь',
        )

        response = self.reserve(self.book, TOKEN_B)
        self.assertEqual(response.status_code, 201)
        row = BookReservation.objects.get(book_id=self.book.pk)
        self.assertEqual(row.client_token, TOKEN_B)
        self.assertGreater(row.expires_at, timezone.now() + timedelta(minutes=55))

    # ── Статусы и снятие брони ────────────────────────────────────────────

    def test_status_marks_mine_only_for_owner_and_hides_expired(self):
        """GET отдаёт активные брони: mine=true только владельцу."""
        self.reserve(self.book)
        BookReservation.objects.create(
            book=self.other, client_token=TOKEN_B,
            expires_at=timezone.now() - timedelta(minutes=1),
        )

        own = self.get_json('/api/reservations/', TOKEN_A)
        self.assertEqual(own['Cache-Control'], 'no-store')
        rows = own.json()['results']
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['book_id'], self.book.pk)
        self.assertTrue(rows[0]['mine'])

        stranger = self.get_json('/api/reservations/', TOKEN_B).json()['results']
        self.assertEqual(len(stranger), 1)
        self.assertFalse(stranger[0]['mine'])

        anonymous = self.get_json('/api/reservations/').json()['results']
        self.assertEqual(len(anonymous), 1)
        self.assertFalse(anonymous[0]['mine'])

    def test_release_removes_only_own_reservation_and_is_idempotent(self):
        """DELETE снимает свою бронь; чужая остаётся, повторный DELETE — 200."""
        self.reserve(self.book)
        url = '/api/reservations/' + str(self.book.pk) + '/'

        foreign = self.delete(url, TOKEN_B)
        self.assertEqual(foreign.status_code, 200)
        self.assertFalse(foreign.json()['released'], 'чужая бронь не должна считаться снятой')
        self.assertTrue(BookReservation.objects.filter(book_id=self.book.pk).exists())

        own = self.delete(url, TOKEN_A)
        self.assertEqual(own.status_code, 200)
        self.assertTrue(own.json()['released'])
        self.assertFalse(BookReservation.objects.filter(book_id=self.book.pk).exists())

        again = self.delete(url, TOKEN_A)
        self.assertEqual(again.status_code, 200)
        self.assertFalse(again.json()['released'])

    def test_release_requires_token_and_delete_method(self):
        self.reserve(self.book)
        url = '/api/reservations/' + str(self.book.pk) + '/'

        no_token = self.delete(url)
        self.assertEqual(no_token.status_code, 400)
        self.assertEqual(no_token.json()['error'], 'client_token_required')

        wrong_method = self.get_json(url, TOKEN_A)
        self.assertEqual(wrong_method.status_code, 405)

    def test_csrf_required_for_reserve_and_release(self):
        """POST брони и DELETE требуют CSRF, как и заказ."""
        strict = Client(enforce_csrf_checks=True)
        reserved = self.post_json(
            '/api/reservations/', {'book_id': self.book.pk}, TOKEN_A, client=strict,
        )
        self.assertEqual(reserved.status_code, 403)

        released = self.delete(
            '/api/reservations/' + str(self.book.pk) + '/', TOKEN_A, client=strict,
        )
        self.assertEqual(released.status_code, 403)

    def test_catalog_stock_is_not_changed_by_reservation(self):
        """Бронь не списывает остаток: stock остаётся прежним до заказа."""
        self.reserve(self.book)
        self.book.refresh_from_db()
        self.assertEqual(self.book.stock, 1)
        row = self.get_json('/api/books/').json()['results'][0]
        self.assertEqual(row['stock'], 1)

    # ── Заказ: чужая бронь блокирует, своя списывается ───────────────────

    def order_payload(self, book):
        return {
            'name': 'Анна',
            'phone': '+7 900 000-00-00',
            'email': 'anna@example.com',
            'delivery': 'courier',
            'items': [{'id': book.pk, 'qty': 1}],
        }

    def test_other_browser_cannot_order_reserved_book(self):
        """Пока бронь активна, другой браузер получает 409 и заказ не создаётся."""
        self.reserve(self.book)

        response = self.post_json(
            '/api/orders/', self.order_payload(self.book), TOKEN_B,
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()['error'], 'book_reserved')
        self.assertFalse(Order.objects.exists())
        self.book.refresh_from_db()
        self.assertEqual(self.book.stock, 1)
        self.assertTrue(BookReservation.objects.filter(book_id=self.book.pk).exists())

    def test_order_without_token_cannot_buy_reserved_book(self):
        """Старый клиент без X-Client-Token чужую бронь тоже не обходит."""
        self.reserve(self.book)

        response = self.post_json('/api/orders/', self.order_payload(self.book))
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()['error'], 'book_reserved')
        self.assertFalse(Order.objects.exists())

    def test_owner_can_order_and_reservation_is_consumed(self):
        """Владелец брони заказывает книгу; бронь и остаток списываются."""
        self.reserve(self.book)

        response = self.post_json(
            '/api/orders/', self.order_payload(self.book), TOKEN_A,
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(Order.objects.count(), 1)
        self.book.refresh_from_db()
        self.assertEqual(self.book.stock, 0)
        self.assertFalse(BookReservation.objects.exists())

    def test_expired_reservation_does_not_block_order(self):
        """Истёкшую бронь другой браузер не видит — заказ проходит."""
        BookReservation.objects.create(
            book=self.book, client_token=TOKEN_A,
            expires_at=timezone.now() - timedelta(minutes=1),
        )

        response = self.post_json(
            '/api/orders/', self.order_payload(self.book), TOKEN_B,
        )
        self.assertEqual(response.status_code, 201)
        self.book.refresh_from_db()
        self.assertEqual(self.book.stock, 0)
        self.assertFalse(BookReservation.objects.exists())

    def test_reservation_does_not_block_order_of_multi_copy_book(self):
        """Если у книги несколько экземпляров, бронь не мешает другим купить."""
        multi = make_book(title='Два экземпляра', stock=2)
        BookReservation.objects.create(
            book=multi, client_token=TOKEN_A,
            expires_at=timezone.now() + timedelta(hours=1),
        )

        response = self.post_json(
            '/api/orders/', self.order_payload(multi), TOKEN_B,
        )
        self.assertEqual(response.status_code, 201)
        multi.refresh_from_db()
        self.assertEqual(multi.stock, 1)
        self.assertFalse(BookReservation.objects.filter(book_id=multi.pk).exists())

