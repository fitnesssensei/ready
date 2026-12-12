"""
Тесты витрины «Горы книг»: JSON API каталога, заказы, подписки, страницы.

Проверяем контракт из planKnigi.md §7 и правила §5 (этапы 2 и 4):
видимость книг, пагинацию и потолок page_size, фильтры, сортировки,
подстановку пустых значений, серверный пересчёт суммы заказа, списание остатка,
антиспам и единый формат ошибок.
"""

import json

from django.conf import settings
from django.core.cache import cache
from django.test import Client, TestCase

from admin_panel import constants
from admin_panel.models import Book, Order, Subscription


def make_book(**overrides):
    defaults = {
        'title': 'Евгений Онегин',
        'author': 'А. С. Пушкин',
        'publisher': 'Типография Глазунова',
        'publication_year': 1899,
        'pages': 264,
        'genre': 'classic',
        'condition': 'excellent',
        'cover_type': 'poluKozha',
        'book_type': 'bookinist',
        'price': 42000,
        'old_price': None,
        'description': 'Прижизненное издание.',
        'stock': 1,
        'is_published': True,
    }
    defaults.update(overrides)
    return Book.objects.create(**defaults)


class CatalogApiTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_books_returns_published_only(self):
        visible = make_book()
        make_book(title='Черновик', is_published=False)
        make_book(title='Без цены', price=None)
        make_book(title='Нет в наличии', stock=0)

        response = self.client.get('/api/books/')
        self.assertEqual(response.status_code, 200)

        data = response.json()
        self.assertEqual(data['count'], 1)
        self.assertEqual(data['results'][0]['id'], visible.pk)
        self.assertEqual(data['results'][0]['title'], 'Евгений Онегин')

    def test_card_fields_present(self):
        make_book()
        card = self.client.get('/api/books/').json()['results'][0]

        for field in (
            'id', 'sku', 'title', 'author', 'year', 'publisher', 'pages', 'binding',
            'condition', 'genre', 'genre_label', 'tag', 'price', 'old_price',
            'popularity', 'desc', 'photo_url', 'stock', 'rare', 'cover',
        ):
            self.assertIn(field, card, 'в карточке нет поля ' + field)

        # коды БД превращаются в ярлыки, цена — число
        self.assertEqual(card['binding'], 'Полукожаный переплет')
        self.assertEqual(card['condition'], 'Отличная')
        self.assertEqual(card['genre_label'], 'Классики литературы')
        self.assertEqual(card['year'], 1899)
        self.assertIsInstance(card['price'], int)
        self.assertEqual(card['tag'], 'Букинистика')

    def test_photos_list_keeps_all_photos(self):
        """Карусель на витрине: API отдаёт все фото книги, а не только первое."""
        cloud = 'https://storage.yandexcloud.net/magaz-prod-2026/book_photos/id-1/'
        make_book(photos=[cloud + 'a.jpg', cloud + 'b.jpg', cloud + 'c.jpg'])

        card = self.client.get('/api/books/').json()['results'][0]

        self.assertEqual(len(card['photos']), 3, 'в карусель попали не все фото')
        self.assertEqual(card['photos'][0], cloud + 'a.jpg')
        self.assertEqual(card['photo_url'], card['photos'][0], 'photo_url — это первое фото')

    def test_photos_empty_when_book_has_none(self):
        make_book()
        card = self.client.get('/api/books/').json()['results'][0]

        self.assertEqual(card['photos'], [])
        self.assertEqual(card['photo_url'], '')

    def test_local_photo_paths_get_media_prefix(self):
        make_book(photos=['book_photos/local.jpg'])

        card = self.client.get('/api/books/').json()['results'][0]

        expected = settings.MEDIA_BASE_URL.rstrip('/') + '/book_photos/local.jpg'
        self.assertEqual(card['photos'], [expected])

    def test_empty_values_are_not_null(self):
        make_book(pages=None, publication_year=None, old_price=None, description='')
        card = self.client.get('/api/books/').json()['results'][0]

        self.assertEqual(card['pages'], '')
        self.assertEqual(card['year'], '')
        self.assertEqual(card['old_price'], 0)
        self.assertEqual(card['desc'], '')

    def test_pagination_second_page_differs(self):
        for index in range(5):
            make_book(title='Книга ' + str(index))

        first = self.client.get('/api/books/?page_size=2&sort=new').json()
        second = self.client.get('/api/books/?page_size=2&page=2&sort=new').json()

        self.assertEqual(first['count'], 5)
        self.assertEqual(first['pages'], 3)
        ids_first = [row['id'] for row in first['results']]
        ids_second = [row['id'] for row in second['results']]
        self.assertEqual(len(ids_first), 2)
        self.assertEqual(len(ids_second), 2)
        self.assertFalse(set(ids_first) & set(ids_second), 'вторая страница повторяет первую')

    def test_page_size_is_capped(self):
        data = self.client.get('/api/books/?page_size=1000').json()
        self.assertEqual(data['page_size'], 60)

    def test_filter_by_genre_and_search(self):
        make_book(title='Евгений Онегин', author='А. С. Пушкин', genre='classic')
        make_book(title='Двенадцать', author='А. А. Блок', genre='poetry')

        by_genre = self.client.get('/api/books/?category=poetry').json()
        self.assertEqual(by_genre['count'], 1)
        self.assertEqual(by_genre['results'][0]['title'], 'Двенадцать')

        by_title = self.client.get('/api/books/?q=онегин').json()
        self.assertEqual(by_title['count'], 1)

        by_author = self.client.get('/api/books/?q=Блок').json()
        self.assertEqual(by_author['count'], 1)

        nothing = self.client.get('/api/books/?q=Толстой').json()
        self.assertEqual(nothing['count'], 0)

    def test_filter_by_condition_price_and_rare(self):
        cheap_old = make_book(title='Старое дешёвое', price=5000, publication_year=1900)
        make_book(title='Новое дорогое', price=90000, publication_year=2020, book_type='printed book')

        cheap = self.client.get('/api/books/?max_price=10000').json()
        self.assertEqual([row['id'] for row in cheap['results']], [cheap_old.pk])

        rare = self.client.get('/api/books/?rare=1').json()
        self.assertEqual([row['id'] for row in rare['results']], [cheap_old.pk])

        by_condition = self.client.get('/api/books/?condition=excellent').json()
        self.assertEqual(by_condition['count'], 2)

        by_condition_missing = self.client.get('/api/books/?condition=bad').json()
        self.assertEqual(by_condition_missing['count'], 0)

    def test_sorting(self):
        cheap = make_book(title='Дешёвая', price=1000, publication_year=1950)
        pricey = make_book(title='Дорогая', price=90000, publication_year=1990)

        asc = self.client.get('/api/books/?sort=price-asc').json()['results']
        desc = self.client.get('/api/books/?sort=price-desc').json()['results']
        by_year = self.client.get('/api/books/?sort=year-asc').json()['results']

        self.assertEqual([row['id'] for row in asc], [cheap.pk, pricey.pk])
        self.assertEqual([row['id'] for row in desc], [pricey.pk, cheap.pk])
        self.assertEqual([row['id'] for row in by_year], [cheap.pk, pricey.pk])

    def test_single_page_costs_two_queries(self):
        for index in range(3):
            make_book(title='Книга ' + str(index))
        with self.assertNumQueries(2):  # COUNT + выборка страницы
            self.client.get('/api/books/')

    def test_book_detail_and_404(self):
        book = make_book()
        self.assertEqual(self.client.get('/api/books/' + str(book.pk) + '/').status_code, 200)

        hidden = make_book(title='Скрытая', is_published=False)
        self.assertEqual(self.client.get('/api/books/' + str(hidden.pk) + '/').status_code, 404)

        missing = self.client.get('/api/books/999999/')
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(missing.json()['error'], 'not_found')

    def test_categories_and_conditions(self):
        make_book(genre='classic', condition='excellent')
        make_book(title='Вторая', genre='poetry', condition='good')
        make_book(title='Третья', genre='poetry', condition='good')

        categories = self.client.get('/api/categories/').json()
        self.assertEqual({row['code']: row['count'] for row in categories}, {'poetry': 2, 'classic': 1})
        self.assertEqual(categories[0]['label'], 'Поэзия')

        conditions = self.client.get('/api/conditions/').json()
        self.assertEqual({row['code']: row['count'] for row in conditions}, {'good': 2, 'excellent': 1})



class OrderApiTests(TestCase):
    def setUp(self):
        cache.clear()
        self.book = make_book(price=42000, stock=2)
        self.second = make_book(title='Двенадцать', price=1000, stock=1)

    def post_json(self, url, payload, client=None):
        return (client or self.client).post(
            url, data=json.dumps(payload), content_type='application/json',
        )

    def test_order_created_with_server_side_total(self):
        response = self.post_json('/api/orders/', {
            'name': 'Анна',
            'phone': '+7 900 000-00-00',
            'email': 'anna@example.com',
            'delivery': 'courier',
            'items': [
                {'id': self.book.pk, 'qty': 1, 'price': 1},  # цену из браузера игнорируем
                {'id': self.second.pk, 'qty': 1},
            ],
        })

        self.assertEqual(response.status_code, 201)
        payload = response.json()
        self.assertEqual(payload['total'], 43000)
        self.assertRegex(payload['number'], r'^GK-\d{6}$')

        order = Order.objects.get()
        self.assertEqual(order.total, 43000)
        self.assertEqual(order.status, constants.ORDER_STATUS_NEW)
        self.assertEqual(order.items.count(), 2)
        self.assertEqual(payload['number'], order.number)

    def test_stock_is_decreased(self):
        self.post_json('/api/orders/', {
            'name': 'Анна', 'phone': '+79000000000',
            'items': [{'id': self.book.pk, 'qty': 2}],
        })

        self.book.refresh_from_db()
        self.assertEqual(self.book.stock, 0)
        # книга с нулевым остатком пропадает из каталога
        ids = [row['id'] for row in self.client.get('/api/books/').json()['results']]
        self.assertNotIn(self.book.pk, ids)

    def test_empty_cart_is_rejected(self):
        response = self.post_json('/api/orders/', {
            'name': 'Анна', 'phone': '+79000000000', 'items': [],
        })
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()['error'], 'empty_cart')

    def test_unknown_book_is_rejected(self):
        response = self.post_json('/api/orders/', {
            'name': 'Анна', 'phone': '+79000000000', 'items': [{'id': 999999, 'qty': 1}],
        })
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()['error'], 'book_unavailable')
        self.assertFalse(Order.objects.exists())

    def test_hidden_book_cannot_be_ordered(self):
        hidden = make_book(title='Скрытая', is_published=False)
        response = self.post_json('/api/orders/', {
            'name': 'Анна', 'phone': '+79000000000', 'items': [{'id': hidden.pk, 'qty': 1}],
        })
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()['error'], 'book_unavailable')

    def test_not_enough_stock_rejected(self):
        response = self.post_json('/api/orders/', {
            'name': 'Анна', 'phone': '+79000000000',
            'items': [{'id': self.book.pk, 'qty': 5}],
        })
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()['error'], 'not_enough_stock')


    def test_validation_and_honeypot(self):
        bad_name = self.post_json('/api/orders/', {
            'name': 'А', 'phone': '+79000000000', 'items': [{'id': self.book.pk}],
        })
        self.assertEqual(bad_name.json()['error'], 'name_required')

        bad_phone = self.post_json('/api/orders/', {
            'name': 'Анна', 'phone': '123', 'items': [{'id': self.book.pk}],
        })
        self.assertEqual(bad_phone.json()['error'], 'phone_required')

        bad_email = self.post_json('/api/orders/', {
            'name': 'Анна', 'phone': '+79000000000', 'email': 'нет-собаки',
            'items': [{'id': self.book.pk}],
        })
        self.assertEqual(bad_email.json()['error'], 'bad_email')

        honeypot = self.post_json('/api/orders/', {
            'name': 'Анна', 'phone': '+79000000000', 'website': 'http://spam',
            'items': [{'id': self.book.pk}],
        })
        self.assertEqual(honeypot.json()['error'], 'spam')
        self.assertFalse(Order.objects.exists())

    def test_rate_limit(self):
        payload = {
            'name': 'Анна', 'phone': '+79000000000',
            'items': [{'id': self.book.pk, 'qty': 1}],
        }
        codes = [self.post_json('/api/orders/', payload).status_code for _ in range(6)]
        self.assertIn(429, codes, 'лимит заказов не сработал')

    def test_csrf_required_for_orders(self):
        strict = Client(enforce_csrf_checks=True)
        response = self.post_json('/api/orders/', {
            'name': 'Анна', 'phone': '+79000000000', 'items': [{'id': self.book.pk}],
        }, client=strict)
        self.assertEqual(response.status_code, 403)

    def test_get_not_allowed(self):
        self.assertEqual(self.client.get('/api/orders/').status_code, 405)


class SubscriptionApiTests(TestCase):
    def setUp(self):
        cache.clear()

    def post_json(self, payload):
        return self.client.post(
            '/api/subscribe/', data=json.dumps(payload), content_type='application/json',
        )

    def test_subscribe_creates_and_does_not_duplicate(self):
        first = self.post_json({'email': 'anna@example.com'})
        self.assertEqual(first.status_code, 201)
        self.assertTrue(first.json()['created'])

        second = self.post_json({'email': 'Anna@Example.com'})
        self.assertEqual(second.status_code, 201)
        self.assertFalse(second.json()['created'])
        self.assertEqual(Subscription.objects.count(), 1)

    def test_subscribe_bad_email(self):
        response = self.post_json({'email': 'нет-собаки'})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()['error'], 'bad_email')


class ShowcasePageTests(TestCase):
    def test_pages_and_service_files(self):
        index = self.client.get('/')
        self.assertEqual(index.status_code, 200)
        self.assertIn('text/html', index['Content-Type'])
        # cookie нужен для POST /api/orders/ с той же страницы
        self.assertIn('csrftoken', index.cookies)

        for page in ('/index.html', '/desktop.html', '/mobile.html'):
            self.assertEqual(self.client.get(page).status_code, 200, page)

        robots = self.client.get('/robots.txt')
        self.assertEqual(robots.status_code, 200)
        self.assertIn('Disallow: /admin/', robots.content.decode())

        sitemap = self.client.get('/sitemap.xml')
        self.assertEqual(sitemap.status_code, 200)
        self.assertIn('<urlset', sitemap.content.decode())

    def test_unknown_page_is_404(self):
        self.assertEqual(self.client.get('/unknown.html').status_code, 404)

