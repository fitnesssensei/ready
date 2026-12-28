"""
Тесты витрины «Горы книг»: JSON API каталога, заказы, подписки, страницы.

Проверяем контракт из PLANSmd/planKnigi.md §7 и правила §5 (этапы 2 и 4):
видимость книг, пагинацию и потолок page_size, фильтры, сортировки,
подстановку пустых значений, серверный пересчёт суммы заказа, списание остатка,
антиспам и единый формат ошибок.
"""

import json
import os
import re
import shutil
import tempfile
from pathlib import Path
from unittest import mock
from uuid import uuid4

from django.conf import settings
from django.core.cache import cache
from django.db.models import Q
from django.http import Http404
from django.test import Client, RequestFactory, TestCase, override_settings

from admin_panel import constants
from admin_panel.models import Book, FivePostPoint, Order, Subscription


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

    def test_books_include_published_and_sold_out(self):
        """Проданная книга (stock=0) остаётся в каталоге с остатком 0.

        Витрина рисует у неё плашку «Продано» вместо кнопки «Купить»
        (решение человека 2026-12-23), поэтому из /api/books/ она не пропадает.
        """
        visible = make_book()
        sold_out = make_book(title='Нет в наличии', stock=0)
        make_book(title='Черновик', is_published=False)
        make_book(title='Без цены', price=None)

        response = self.client.get('/api/books/')
        self.assertEqual(response.status_code, 200)

        data = response.json()
        self.assertEqual(data['count'], 2)
        by_id = {row['id']: row for row in data['results']}
        self.assertEqual(by_id[visible.pk]['title'], 'Евгений Онегин')
        self.assertEqual(by_id[visible.pk]['stock'], 1)
        # Проданная книга тоже в выдаче, остаток 0 — по нему фронт и решает
        self.assertEqual(by_id[sold_out.pk]['stock'], 0)
        titles = [row['title'] for row in data['results']]
        self.assertNotIn('Черновик', titles)
        self.assertNotIn('Без цены', titles)

    def test_sold_out_book_is_in_detail_and_references(self):
        """Проданная книга видна в карточке и в справочниках витрины."""
        sold = make_book(
            title='Проданный том', author='Иван Бунин', genre='classic',
            condition='excellent', stock=0,
        )

        detail = self.client.get('/api/books/' + str(sold.pk) + '/')
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()['stock'], 0)

        categories = self.client.get('/api/categories/').json()
        self.assertEqual({row['code']: row['count'] for row in categories}, {'classic': 1})

        authors = self.client.get('/api/authors/').json()
        self.assertEqual([row['code'] for row in authors], ['Иван Бунин'])

        conditions = self.client.get('/api/conditions/').json()
        self.assertEqual({row['code']: row['count'] for row in conditions}, {'excellent': 1})

    def test_title_without_author_suffix(self):
        """Ozon-выгрузка склеивает «Название | Автор»: витрина показывает только название."""
        make_book(title='Анна Каренина | Толстой Лев Николаевич', author='Толстой Лев Николаевич')

        card = self.client.get('/api/books/').json()['results'][0]

        self.assertEqual(card['title'], 'Анна Каренина')
        self.assertEqual(card['author'], 'Толстой Лев Николаевич')

    def test_title_without_ozon_mark(self):
        """Метка «Книга б/у» из выгрузки тоже не попадает в название на витрине."""
        make_book(
            title='Война и мир | Толстой Лев Николаевич | Книга б/у',
            author='Толстой Лев Николаевич',
        )

        card = self.client.get('/api/books/').json()['results'][0]

        self.assertEqual(card['title'], 'Война и мир')

    def test_title_keeps_unknown_pipe_segment(self):
        make_book(title='Сборник | Часть 1', author='Иванов Иван')

        card = self.client.get('/api/books/').json()['results'][0]

        self.assertEqual(card['title'], 'Сборник | Часть 1')

    def test_card_fields_present(self):
        make_book()
        card = self.client.get('/api/books/').json()['results'][0]

        for field in (
            'id', 'sku', 'title', 'author', 'isbn', 'year', 'publisher', 'pages', 'binding',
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

    def test_isbn_goes_to_card_and_junk_is_hidden(self):
        """Карточка товара показывает ISBN; мусор из выгрузки («0») — пусто."""
        book = make_book(isbn='978-5-699-20489-2')
        make_book(title='Без номера', isbn='0')

        cards = {card['title']: card for card in self.client.get('/api/books/').json()['results']}

        self.assertEqual(cards['Евгений Онегин']['isbn'], '978-5-699-20489-2')
        self.assertEqual(cards['Без номера']['isbn'], '')

        detail = self.client.get('/api/books/' + str(book.pk) + '/').json()
        self.assertEqual(detail['isbn'], '978-5-699-20489-2')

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

    def test_long_description_is_full_in_card_and_detail(self):
        """Описание не режется по количеству знаков: каталог, детальная книга и страница книги — целиком."""
        full = ('Очень длинное описание книги. ' * 40).strip()
        book = make_book(description=full)

        card = self.client.get('/api/books/').json()['results'][0]

        self.assertGreater(len(full), 400, 'тестовое описание должно быть длиннее прежнего лимита 400')
        self.assertEqual(card['desc'], full, 'каталог обрезал описание книги')
        self.assertNotIn('desc_truncated', card, 'флаг обрезки больше не нужен')

        detail = self.client.get('/api/books/' + str(book.pk) + '/').json()

        self.assertEqual(detail['desc'], full, 'детальная книга потеряла часть описания')
        self.assertNotIn('desc_truncated', detail, 'флаг обрезки больше не нужен и в детальной книге')

        # Страница книги /book/<pk>/ тоже показывает описание целиком
        page = self.client.get('/book/' + str(book.pk) + '/')
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, full, msg_prefix='страница книги обрезала описание')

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

    def test_default_page_size_is_30(self):
        """Витрина показывает по 30 книг: без page_size API отдаёт 30."""
        data = self.client.get('/api/books/').json()
        self.assertEqual(data['page_size'], 30)

    def test_frontend_page_size_matches_api_default(self):
        """PAGE_LIMIT в shop.js и DEFAULT_PAGE_SIZE в api.js равны дефолту API.

        Значение 30 живёт в трёх местах (shop.js, api.js, настройки Django);
        тест не даёт им разойтись при следующей правке.
        """
        base = Path(settings.BASE_DIR)
        shop_src = (base / 'knigi' / 'assets' / 'js' / 'shop.js').read_text(encoding='utf-8')
        api_src = (base / 'knigi' / 'assets' / 'js' / 'api.js').read_text(encoding='utf-8')
        shop_limit = int(re.search(r'PAGE_LIMIT = (\d+)', shop_src).group(1))
        api_limit = int(re.search(r'DEFAULT_PAGE_SIZE = (\d+)', api_src).group(1))
        default_page_size = self.client.get('/api/books/').json()['page_size']

        self.assertEqual(shop_limit, default_page_size,
                         'PAGE_LIMIT в shop.js разошёлся с размером страницы API')
        self.assertEqual(api_limit, default_page_size,
                         'DEFAULT_PAGE_SIZE в api.js разошёлся с размером страницы API')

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

    def test_filter_by_author_and_authors_list(self):
        make_book(title='Война и мир', author='Лев Толстой')
        make_book(title='Анна Каренина', author='Лев Толстой')
        # Автор с пробелами по краям склеивается с обычным написанием
        make_book(title='Детство', author=' Лев Толстой ')
        make_book(title='Герой нашего времени', author='М. Лермонтов')
        # Заглушки вместо автора в список не попадают, регистр не важен
        for index, author in enumerate(['', '   ', 'Не указан', 'не указан', 'нет автора']):
            make_book(title='Без автора ' + str(index), author=author)

        authors = self.client.get('/api/authors/').json()
        self.assertEqual([row['code'] for row in authors], ['Лев Толстой', 'М. Лермонтов'])
        self.assertEqual(
            authors[0],
            {'code': 'Лев Толстой', 'label': 'Лев Толстой', 'count': 3},
        )
        self.assertEqual(authors[1]['count'], 1)

        # Клик по чипу находит и книгу, где автор записан с пробелами по краям
        by_author = self.client.get('/api/books/', {'author': 'Лев Толстой'}).json()
        self.assertEqual(by_author['count'], 3)
        self.assertEqual(
            {row['author'] for row in by_author['results']},
            {'Лев Толстой', ' Лев Толстой '},
        )

    def test_author_filter_edge_cases(self):
        make_book(title='Поэма', author='А. А. Блок', genre='poetry')
        make_book(title='Роман', author='А. А. Блок', genre='classic')
        make_book(title='Стихи', author='Б. Пастернак', genre='poetry')
        make_book(title='Облако', author='В. Маяковский', genre='poetry')

        # При равном количестве книг авторы идут по алфавиту
        authors = self.client.get('/api/authors/').json()
        self.assertEqual(
            [row['code'] for row in authors],
            ['А. А. Блок', 'Б. Пастернак', 'В. Маяковский'],
        )

        # Пустой и пробельный автор — фильтр не применяется
        self.assertEqual(self.client.get('/api/books/', {'author': '  '}).json()['count'], 4)

        # Несуществующий автор — пустой список, а не ошибка
        missing = self.client.get('/api/books/', {'author': 'Некто'}).json()
        self.assertEqual((missing['count'], missing['results']), (0, []))

        # Автор складывается с пагинацией
        paged = self.client.get('/api/books/', {
            'author': 'А. А. Блок', 'page_size': 1, 'page': 2,
        }).json()
        self.assertEqual((paged['count'], paged['pages'], len(paged['results'])), (2, 2, 1))
        # Сортировка по умолчанию — новые сверху, поэтому на второй странице «Поэма»
        self.assertEqual(paged['results'][0]['title'], 'Поэма')

        # Автор складывается с поиском q
        combined = self.client.get('/api/books/', {'author': 'А. А. Блок', 'q': 'Поэма'}).json()
        self.assertEqual([row['title'] for row in combined['results']], ['Поэма'])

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

    def test_single_page_queries(self):
        for index in range(3):
            make_book(title='Книга ' + str(index))
        with self.assertNumQueries(3):  # отпечаток каталога + COUNT + выборка страницы
            self.client.get('/api/books/')
        # Отпечаток и ответ уже в кэше: в БД не идём вообще.
        with self.assertNumQueries(0):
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



class CatalogIndexTests(TestCase):
    """Частичный индекс витрины (book_visible_idx) должен совпадать с каталогом."""

    def test_index_matches_catalog_filter(self):
        # Миграция 0103: условие индекса = catalog_books() (без фильтра
        # остатка — проданные книги тоже в каталоге), в INCLUDE — updated_at
        # и stock: их читает отпечаток каталога (COUNT + MAX + SUM)
        index = next(item for item in Book._meta.indexes if item.name == 'book_visible_idx')
        self.assertEqual(index.condition, Q(is_published=True, price__gt=0))
        # include Django хранит кортежем (порядок колонок важен для INCLUDE)
        self.assertEqual(tuple(index.include), ('updated_at', 'stock'))


class CatalogCacheTests(TestCase):
    """Слой 2: готовые ответы каталога в django.core.cache + ETag/304.

    Ключ привязан к отпечатку каталога (число видимых книг + max(updated_at)):
    правка книги сразу даёт новый ключ, а массовые update() ждут TTL.
    """

    def setUp(self):
        cache.clear()

    def test_second_request_comes_from_cache(self):
        make_book()
        first = self.client.get('/api/books/').json()

        # Отпечаток каталога тоже в кэше (Book.save()/delete() его сбрасывают),
        # поэтому повторный запрос не идёт в БД вообще: ни за отпечатком, ни за книгами.
        with self.assertNumQueries(0):
            second = self.client.get('/api/books/').json()

        self.assertEqual(first, second)

    def test_book_delete_invalidates_cache(self):
        book = make_book()
        self.assertEqual(self.client.get('/api/books/').json()['count'], 1)

        book.delete()

        self.assertEqual(
            self.client.get('/api/books/').json()['count'],
            0,
            'после удаления книги витрина отдала старый каталог из кэша',
        )

    def test_save_and_delete_reset_fingerprint_key(self):
        """Book.save()/delete() сбрасывают ключ отпечатка в своём воркере.

        LocMemCache у каждого воркера gunicorn свой, поэтому для остальных
        воркеров остаётся предохранитель STOREFRONT_FINGERPRINT_TTL (30 с).
        """
        book = make_book()
        self.client.get('/api/books/')  # прогреваем кэш отпечатка
        self.assertIsNotNone(cache.get(constants.CATALOG_FINGERPRINT_CACHE_KEY))

        book.price = 1500
        book.save()
        self.assertIsNone(
            cache.get(constants.CATALOG_FINGERPRINT_CACHE_KEY),
            'save() не сбросил отпечаток каталога',
        )

        self.client.get('/api/books/')  # снова прогреваем
        book.delete()
        self.assertIsNone(
            cache.get(constants.CATALOG_FINGERPRINT_CACHE_KEY),
            'delete() не сбросил отпечаток каталога',
        )

    def test_bulk_delete_waits_for_ttl_backstop(self):
        """QuerySet.delete() (массовое удаление в админке) идёт мимо Book.delete()."""
        book = make_book()
        self.assertEqual(self.client.get('/api/books/').json()['count'], 1)

        Book.objects.filter(pk=book.pk).delete()

        self.assertEqual(
            self.client.get('/api/books/').json()['count'], 1,
            'отпечаток закэширован — до сброса кэша витрина отдаёт старый каталог',
        )
        cache.clear()  # предохранитель: до него живёт старое значение
        self.assertEqual(self.client.get('/api/books/').json()['count'], 0)

    def test_cache_failure_does_not_break_save(self):
        """Сбой кэша при сбросе отпечатка не должен ронять сохранение книги/заказ."""
        book = make_book()
        with mock.patch('admin_panel.models.cache.delete', side_effect=RuntimeError('cache down')):
            book.price = 1234
            book.save()

        book.refresh_from_db()
        self.assertEqual(book.price, 1234, 'сохранение книги упало вместе с кэшем')

    def test_admin_edit_invalidates_cache(self):
        book = make_book(price=1000)
        self.assertEqual(self.client.get('/api/books/').json()['results'][0]['price'], 1000)

        book.price = 2000
        book.save()

        self.assertEqual(
            self.client.get('/api/books/').json()['results'][0]['price'],
            2000,
            'после правки в админке витрина отдала старую цену',
        )

    def test_order_stock_change_invalidates_cache(self):
        book = make_book(stock=1)
        self.assertEqual(self.client.get('/api/books/').json()['count'], 1)

        self.client.post(
            '/api/orders/',
            data=json.dumps({
                'name': 'Анна', 'phone': '+79000000000',
                'items': [{'id': book.pk, 'qty': 1}],
            }),
            content_type='application/json',
        )

        # Заказ списал остаток до нуля: книга не исчезает из каталога,
        # но кэш обязан отдать свежий stock=0 (плашка «Продано» на витрине)
        after = self.client.get('/api/books/').json()
        self.assertEqual(after['count'], 1, 'проданная книга пропала из каталога')
        self.assertEqual(after['results'][0]['stock'], 0,
                         'книга с нулевым остатком осталась в кэше со старым stock')

    def test_bulk_stock_update_changes_fingerprint(self):
        """queryset.update(stock=0) не двигает updated_at — отпечаток ловит сумма остатков."""
        book = make_book(stock=1)
        self.assertEqual(self.client.get('/api/books/').json()['results'][0]['stock'], 1)

        # Массовое списание остатка мимо Book.save(): COUNT из-за проданных книг
        # не меняется, поэтому отпечаток обязан измениться из-за суммы остатков
        Book.objects.filter(pk=book.pk).update(stock=0)
        # Сам отпечаток кэшируется на 30 с — сбрасываем, как это делает save()
        cache.delete(constants.CATALOG_FINGERPRINT_CACHE_KEY)

        after = self.client.get('/api/books/').json()
        self.assertEqual(after['results'][0]['stock'], 0,
                         'массовое списание остатка не сбросило кэш каталога')

    def test_filters_do_not_share_cache(self):
        make_book(title='Поэма', genre='poetry')
        make_book(title='Роман', genre='classic')

        poetry = self.client.get('/api/books/?category=poetry').json()
        classic = self.client.get('/api/books/?category=classic').json()

        self.assertEqual([row['title'] for row in poetry['results']], ['Поэма'])
        self.assertEqual([row['title'] for row in classic['results']], ['Роман'])

    def test_bulk_update_waits_for_ttl_backstop(self):
        """queryset.update() не двигает auto_now — это описано в докстроке."""
        book = make_book(price=1000)
        self.assertEqual(self.client.get('/api/books/').json()['results'][0]['price'], 1000)

        Book.objects.filter(pk=book.pk).update(price=3000)

        self.assertEqual(self.client.get('/api/books/').json()['results'][0]['price'], 1000,
                         'отпечаток не изменился — кэш обязан отдать старое значение')
        cache.clear()  # TTL — предохранитель: до него живёт старое значение
        self.assertEqual(self.client.get('/api/books/').json()['results'][0]['price'], 3000)

    def test_etag_gives_304(self):
        make_book()
        first = self.client.get('/api/books/')
        etag = first['ETag']
        self.assertTrue(etag, 'у каталога нет ETag')

        repeat = self.client.get('/api/books/', HTTP_IF_NONE_MATCH=etag)

        self.assertEqual(repeat.status_code, 304)
        self.assertEqual(repeat.content, b'', 'у 304 не должно быть тела')

    def test_stock_to_zero_keeps_book_in_catalog(self):
        """Остаток 1 → 0: книга не исчезает из каталога, а отдаётся со stock 0."""
        book = make_book()
        before = self.client.get('/api/books/').json()
        self.assertEqual(before['results'][0]['stock'], 1)

        book.stock = 0
        book.save(update_fields=['stock', 'updated_at'])

        after = self.client.get('/api/books/').json()
        self.assertEqual(after['count'], 1, 'проданная книга пропала из каталога')
        self.assertEqual(after['results'][0]['stock'], 0, 'кэш не увидел новый остаток')

    def test_etag_changes_after_edit(self):
        book = make_book()
        first = self.client.get('/api/books/')
        etag = first['ETag']

        book.price = 777
        book.save()

        changed = self.client.get('/api/books/', HTTP_IF_NONE_MATCH=etag)

        self.assertEqual(changed.status_code, 200, 'книгу изменили, а сервер ответил 304')
        self.assertNotEqual(changed['ETag'], etag)

    def test_book_detail_is_cached_and_conditional(self):
        book = make_book()
        url = '/api/books/' + str(book.pk) + '/'

        first = self.client.get(url)
        self.assertEqual(first.status_code, 200)
        etag = first['ETag']

        # Отпечаток каталога и карточка в кэше — повторный запрос без SQL.
        with self.assertNumQueries(0):
            second = self.client.get(url)
        self.assertEqual(first.json(), second.json())

        self.assertEqual(self.client.get(url, HTTP_IF_NONE_MATCH=etag).status_code, 304)

    def test_missing_book_is_not_cached(self):
        make_book()
        self.assertEqual(self.client.get('/api/books/999999/').status_code, 404)
        self.assertEqual(self.client.get('/api/books/999999/').status_code, 404)

    def test_missing_book_with_star_etag_is_still_404(self):
        """If-None-Match: * значит «если существует», а книги нет — отдаём 404."""
        make_book()
        response = self.client.get('/api/books/999999/', HTTP_IF_NONE_MATCH='*')
        self.assertEqual(response.status_code, 404, 'несуществующая книга отдала 304')

    def test_multiple_and_weak_etags_are_understood(self):
        make_book()
        etag = self.client.get('/api/books/')['ETag']
        self.assertTrue(etag.startswith('W/'), 'ETag должен быть слабым: ответ сжимается')

        listed = self.client.get('/api/books/', HTTP_IF_NONE_MATCH='"чужой-тег", ' + etag)
        self.assertEqual(listed.status_code, 304, 'список ETag не разобран')

        weak = self.client.get('/api/books/', HTTP_IF_NONE_MATCH=etag.replace('W/', ''))
        self.assertEqual(weak.status_code, 304, 'weak-сравнение ETag не работает')

    def test_read_answers_are_revalidated_not_stored_forever(self):
        make_book()
        response = self.client.get('/api/books/')

        control = response['Cache-Control']
        self.assertIn('no-cache', control, 'без no-cache браузер не переспросит сервер')
        self.assertIn('public', control)

    def test_categories_follow_catalog_changes(self):
        make_book(genre='classic')
        self.assertEqual(self.client.get('/api/categories/').json()[0]['count'], 1)

        make_book(title='Вторая', genre='classic')

        self.assertEqual(
            self.client.get('/api/categories/').json()[0]['count'],
            2,
            'справочник жанров залип на старом количестве',
        )

    def test_authors_follow_catalog_changes(self):
        make_book(author='Лев Толстой')
        self.assertEqual(self.client.get('/api/authors/').json()[0]['count'], 1)

        make_book(title='Вторая', author='Лев Толстой')

        self.assertEqual(
            self.client.get('/api/authors/').json()[0]['count'],
            2,
            'список авторов залип на старом количестве',
        )

    def test_authors_are_cached_and_conditional(self):
        make_book(author='Лев Толстой')
        first = self.client.get('/api/authors/')
        self.assertEqual(first.status_code, 200)
        control = first['Cache-Control']
        self.assertIn('no-cache', control, 'без no-cache браузер не переспросит сервер')
        self.assertIn('public', control)
        etag = first['ETag']
        self.assertTrue(etag, 'у списка авторов нет ETag')

        # Отпечаток каталога и ответ уже в кэше: повтор без SQL и с 304
        with self.assertNumQueries(0):
            repeat = self.client.get('/api/authors/', HTTP_IF_NONE_MATCH=etag)
        self.assertEqual(repeat.status_code, 304)
        self.assertEqual(repeat.content, b'', 'у 304 не должно быть тела')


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

    @override_settings(FIVEPOST_ENABLED=False)
    def test_fivepost_delivery_disabled_by_flag(self):
        """Пока FIVEPOST_ENABLED=False, заказ с delivery=fivepost отклоняется."""
        response = self.post_json('/api/orders/', {
            'name': 'Анна',
            'phone': '+7 900 000-00-00',
            'delivery': 'fivepost',
            'fivepost_point_id': '00000000-0000-0000-0000-000000000001',
            'items': [{'id': self.book.pk, 'qty': 1}],
        })
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()['error'], 'delivery_unavailable')
        self.assertFalse(Order.objects.exists(), 'заказ не должен создаваться')
        self.book.refresh_from_db()
        self.assertEqual(self.book.stock, 2, 'остаток не должен списываться')

    @override_settings(FIVEPOST_ENABLED=True)
    def test_fivepost_order_requires_valid_point(self):
        """При включённом 5Post точка обязательна, неизвестная — отклоняется."""
        base = {
            'name': 'Анна', 'phone': '+7 900 000-00-00',
            'delivery': 'fivepost',
            'items': [{'id': self.book.pk, 'qty': 1}],
        }
        missing = self.post_json('/api/orders/', base)
        self.assertEqual(missing.status_code, 400)
        self.assertEqual(missing.json()['error'], 'point_required')

        bad = self.post_json('/api/orders/', {**base, 'fivepost_point_id': 'не-uuid'})
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(bad.json()['error'], 'point_required')

        unknown = self.post_json('/api/orders/', {
            **base, 'fivepost_point_id': str(uuid4()),
        })
        self.assertEqual(unknown.status_code, 400)
        self.assertEqual(unknown.json()['error'], 'point_unavailable')
        self.assertFalse(Order.objects.exists())
        self.book.refresh_from_db()
        self.assertEqual(self.book.stock, 2)

    @override_settings(FIVEPOST_ENABLED=True)
    def test_fivepost_order_saves_point_snapshot(self):
        """Сервер сохраняет в заказ снимок точки из FivePostPoint, а не из JSON."""
        point = FivePostPoint.objects.create(
            point_id=uuid4(),
            mdm_code='OM123456',
            name='Постамат у дома',
            partner_name='5Post',
            point_type='POSTAMAT',
            full_address='Сочи, ул. Ленина, 1',
            city='Сочи',
            is_active=True,
        )
        response = self.post_json('/api/orders/', {
            'name': 'Анна',
            'phone': '+7 900 000-00-00',
            'email': 'anna@example.com',
            'delivery': 'fivepost',
            'fivepost_point_id': str(point.point_id),
            # Эти поля клиент может подделать — сервер их игнорирует
            'fivepost_point_address': 'Поддельный адрес',
            'items': [{'id': self.book.pk, 'qty': 1}],
        })
        self.assertEqual(response.status_code, 201)
        payload = response.json()
        self.assertEqual(payload['delivery']['code'], 'fivepost')
        self.assertEqual(payload['delivery']['point']['id'], str(point.point_id))
        self.assertEqual(payload['delivery']['point']['address'], 'Сочи, ул. Ленина, 1')
        self.assertEqual(payload['track'], payload['number'])
        order = Order.objects.get()
        self.assertEqual(order.delivery, 'fivepost')
        self.assertEqual(order.fivepost_point_id, str(point.point_id))
        self.assertEqual(order.fivepost_point_mdm, 'OM123456')
        self.assertEqual(order.fivepost_point_name, 'Постамат у дома')
        self.assertEqual(order.fivepost_point_address, 'Сочи, ул. Ленина, 1')
        self.assertEqual(order.fivepost_point_city, 'Сочи')
        self.assertEqual(order.fivepost_point_type, 'POSTAMAT')
        self.assertEqual(order.total, 42000)
        self.assertEqual(order.delivery_cost, 0)

    def test_stock_is_decreased(self):
        self.post_json('/api/orders/', {
            'name': 'Анна', 'phone': '+79000000000',
            'items': [{'id': self.book.pk, 'qty': 2}],
        })

        self.book.refresh_from_db()
        self.assertEqual(self.book.stock, 0)
        # Книга с нулевым остатком остаётся в каталоге с stock=0:
        # витрина показывает у неё плашку «Продано» вместо кнопки «Купить»
        rows = {row['id']: row for row in self.client.get('/api/books/').json()['results']}
        self.assertIn(self.book.pk, rows)
        self.assertEqual(rows[self.book.pk]['stock'], 0)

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

    def test_sold_out_book_cannot_be_ordered(self):
        """Проданная книга на витрине есть, но заказ с ней сервер отклоняет."""
        sold = make_book(title='Проданная', stock=0)
        response = self.post_json('/api/orders/', {
            'name': 'Анна', 'phone': '+79000000000', 'items': [{'id': sold.pk, 'qty': 1}],
        })
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()['error'], 'book_unavailable')
        self.assertFalse(Order.objects.exists())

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

        # Одна адаптивная страница витрины
        self.assertEqual(self.client.get('/index.html').status_code, 200)

        # Старые адреса двух версий ведут постоянным редиректом на /
        for legacy in ('/desktop.html', '/mobile.html'):
            response = self.client.get(legacy)
            self.assertEqual(response.status_code, 301, legacy)
            self.assertEqual(response['Location'], '/', legacy)

        robots = self.client.get('/robots.txt')
        self.assertEqual(robots.status_code, 200)
        self.assertIn('Disallow: /admin/', robots.content.decode())

        sitemap = self.client.get('/sitemap.xml')
        self.assertEqual(sitemap.status_code, 200)
        self.assertIn('<urlset', sitemap.content.decode())

    def test_unknown_page_is_404(self):
        self.assertEqual(self.client.get('/unknown.html').status_code, 404)

    def test_yandex_verification_file(self):
        """Подтверждение Яндекс.Вебмастера: корневые файлы доступны по URL."""
        for filename, marker in (
            ('yandex_014a40fa5f742a07.html', 'Verification: 014a40fa5f742a07'),
            ('yandex_ed34f7f71cb99534.html', 'Verification: ed34f7f71cb99534'),
        ):
            response = self.client.get('/' + filename)
            self.assertEqual(response.status_code, 200, filename)
            self.assertIn('text/html', response['Content-Type'], filename)
            self.assertIn(marker, response.content.decode(), filename)

        # Маршруты точные: чужое имя подтверждения и лишний путь — 404.
        for path in (
            '/yandex_0000000000000000.html',
            '/yandex_ed34f7f71cb99534.html/extra',
        ):
            self.assertEqual(self.client.get(path).status_code, 404, path)
        # Файл подтверждения только читаем: POST не принимаем.
        self.assertEqual(
            self.client.post('/yandex_ed34f7f71cb99534.html').status_code,
            405,
        )

    def test_yandex_verification_view_whitelist_and_default(self):
        """Вью отдаёт только файлы из белого списка; вызов без filename — старый файл."""
        from storefront.views import yandex_verification

        factory = RequestFactory()
        # Произвольное имя и попытка выйти из BASE_DIR — 404, файл с диска не читается.
        for bad in ('../../.env', 'yandex_deadbeef.html', 'robots.txt'):
            with self.assertRaises(Http404, msg=bad):
                yandex_verification(factory.get('/' + bad), filename=bad)

        # Обратная совместимость: вызов без filename отдаёт первый файл подтверждения.
        response = yandex_verification(factory.get('/yandex_014a40fa5f742a07.html'))
        self.assertEqual(response.status_code, 200)
        self.assertIn('Verification: 014a40fa5f742a07', response.content.decode())

    def test_pages_return_etag_and_answer_304(self):
        """Слой 1: повторный заход — пустой 304 вместо страницы целиком."""
        for page in ('/index.html',):
            first = self.client.get(page)
            etag = first['ETag']
            self.assertTrue(etag, page + ': нет ETag')
            self.assertTrue(first['Last-Modified'], page + ': нет Last-Modified')

            repeat = self.client.get(page, HTTP_IF_NONE_MATCH=etag)
            self.assertEqual(repeat.status_code, 304, page)
            self.assertEqual(repeat.content, b'', page + ': у 304 есть тело')

            # If-Modified-Since: ресурс не менялся с указанной даты (берём будущее)
            future = self.client.get(page, HTTP_IF_MODIFIED_SINCE='Sat, 01 Jan 2050 00:00:00 GMT')
            self.assertEqual(future.status_code, 304, page + ': If-Modified-Since не сработал')

    def test_changed_page_gets_new_etag(self):
        """Пересборка dist меняет mtime — браузер обязан забрать новую страницу."""
        source = Path(settings.SHOWCASE_DIST_DIR)
        with tempfile.TemporaryDirectory() as tmp:
            dist = Path(tmp)
            shutil.copy(source / 'index.html', dist / 'index.html')

            with override_settings(SHOWCASE_DIST_DIR=str(dist)):
                etag = self.client.get('/index.html')['ETag']
                page = dist / 'index.html'
                os.utime(page, (page.stat().st_atime, page.stat().st_mtime + 5))

                changed = self.client.get('/index.html', HTTP_IF_NONE_MATCH=etag)

            self.assertEqual(changed.status_code, 200)
            self.assertNotEqual(changed['ETag'], etag)

    def test_pages_are_compressed(self):
        response = self.client.get('/index.html', HTTP_ACCEPT_ENCODING='gzip')
        self.assertEqual(response.status_code, 200)
        self.assertIn('gzip', response.get('Content-Encoding', ''), 'страница ушла без сжатия')

    def test_admin_is_not_compressed(self):
        """В админке CSRF-токены: сжимать такие ответы — лишний риск BREACH."""
        response = self.client.get('/admin/login/', HTTP_ACCEPT_ENCODING='gzip')
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.get('Content-Encoding'), 'админка ушла со сжатием')

    def test_pages_cache_control_is_public(self):
        control = self.client.get('/index.html')['Cache-Control']
        self.assertIn('public', control, 'страницы витрины должны быть общими для всех')
        self.assertIn('max-age=', control)

    def test_fonts_served_from_dist_with_year_cache(self):
        """Шрифты витрины: отдельные файлы из knigi/dist/fonts, immutable на год."""
        source = Path(settings.SHOWCASE_DIST_DIR) / 'fonts'
        self.assertTrue(source.is_dir(), 'в knigi/dist нет папки fonts — пересоберите витрину')
        names = sorted(path.name for path in source.glob('*.woff2'))
        self.assertTrue(names, 'в knigi/dist/fonts нет шрифтов — пересоберите витрину')
        name = names[0]
        # Имя в сборке содержит хеш содержимого: inter-cyrillic.3774b678.woff2
        self.assertRegex(name, r'^[a-z0-9-]+\.[0-9a-f]{8}\.woff2$')

        with tempfile.TemporaryDirectory() as tmp:
            dist = Path(tmp)
            (dist / 'fonts').mkdir()
            shutil.copy(source / name, dist / 'fonts' / name)

            with override_settings(SHOWCASE_DIST_DIR=str(dist)):
                response = self.client.get('/fonts/' + name)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response['Content-Type'], 'font/woff2')
                control = response['Cache-Control']
                self.assertIn('public', control)
                self.assertIn('max-age=31536000', control)
                self.assertIn('immutable', control)
                self.assertNotIn('csrftoken', response.cookies, 'шрифтам csrf-cookie не нужен')
                self.assertEqual(
                    b''.join(response.streaming_content),
                    (dist / 'fonts' / name).read_bytes(),
                    'отдались не байты шрифта',
                )

                # ETag → повторный запрос получает пустой 304
                etag = response['ETag']
                again = self.client.get('/fonts/' + name, HTTP_IF_NONE_MATCH=etag)
                self.assertEqual(again.status_code, 304)
                self.assertEqual(again.content, b'')

    def test_fonts_only_get_and_head(self):
        """Шрифт — только чтение: POST/PUT не отдаются (require_safe)."""
        source = Path(settings.SHOWCASE_DIST_DIR) / 'fonts'
        name = sorted(path.name for path in source.glob('*.woff2'))[0]
        self.assertEqual(self.client.post('/fonts/' + name).status_code, 405)
        self.assertEqual(self.client.get('/fonts/' + name).status_code, 200)

    def test_fonts_unknown_and_foreign_names_are_404(self):
        """Чужие имена и не-шрифты не отдаются, даже если файл существует."""
        with tempfile.TemporaryDirectory() as tmp:
            dist = Path(tmp)
            fonts = dist / 'fonts'
            fonts.mkdir()
            # Файлы реально есть в каталоге шрифтов — отдавать их всё равно нельзя
            (fonts / 'secret.txt').write_text('секрет', encoding='utf-8')
            (fonts / 'evil.woff2.bak').write_text('бэкап', encoding='utf-8')
            (fonts / '.hidden.woff2').write_text('скрытый', encoding='utf-8')

            with override_settings(SHOWCASE_DIST_DIR=str(dist)):
                for bad in (
                    'secret.txt', 'evil.woff2.bak', '.hidden.woff2', '..woff2',
                    'inter-cyrillic.css', 'no-such.woff2', 'a.js',
                ):
                    response = self.client.get('/fonts/' + bad)
                    self.assertEqual(response.status_code, 404, bad)

    def test_font_name_whitelist_regex(self):
        """Белый список имён: только простое имя *.woff2, без путей и ведущей точки."""
        from storefront.views import FONT_NAME_RE

        for good in ('inter-cyrillic.3774b678.woff2', 'cormorant-garamond-latin.woff2', 'a1.woff2'):
            self.assertTrue(FONT_NAME_RE.match(good), good)
        for bad in (
            '', '../index.woff2', '..woff2', '/abs.woff2', '.hidden.woff2',
            'a/b.woff2', 'inter.woff2.bak', 'inter-cyrillic.WOFF2',
            'inter-cyrillic.woff2\n',
        ):
            self.assertIsNone(FONT_NAME_RE.match(bad), bad)


CLOUD_BASE = 'https://storage.yandexcloud.net/magaz-prod-2026'
CLOUD_BOOK = CLOUD_BASE + '/book_photos/id-1/'


@override_settings(YC_S3_PUBLIC_BASE_URL=CLOUD_BASE)
class ThumbSerializerTests(TestCase):
    """Поле thumbs: ссылки на превью WebP выровнены по индексу с photos.

    Превью делает команда build_photo_thumbs рядом с оригиналом
    (`book_photos/<книга>/thumbs/<имя>.webp`); чужие домены превью не имеют
    и получают пустую строку — фронт тогда берёт оригинал.
    """

    def setUp(self):
        cache.clear()

    def test_cloud_photos_get_thumb_urls(self):
        make_book(photos=[CLOUD_BOOK + '01.jpg', CLOUD_BOOK + '02.jpg'])

        card = self.client.get('/api/books/').json()['results'][0]

        self.assertEqual(card['thumbs'], [
            CLOUD_BOOK + 'thumbs/01.webp',
            CLOUD_BOOK + 'thumbs/02.webp',
        ])
        # Оригиналы не подменяются — обратная совместимость контракта.
        self.assertEqual(card['photos'][0], CLOUD_BOOK + '01.jpg')

    def test_local_photo_path_gets_media_thumb(self):
        make_book(photos=['book_photos/local.jpg'])

        card = self.client.get('/api/books/').json()['results'][0]

        base = settings.MEDIA_BASE_URL.rstrip('/')
        self.assertEqual(card['thumbs'], [base + '/book_photos/thumbs/local.webp'])

    def test_foreign_domain_has_empty_thumb_and_index_stays_aligned(self):
        make_book(photos=[
            'https://example.com/book_photos/x/01.jpg',
            CLOUD_BOOK + '02.jpg',
        ])

        card = self.client.get('/api/books/').json()['results'][0]

        self.assertEqual(card['thumbs'], ['', CLOUD_BOOK + 'thumbs/02.webp'])

    def test_no_photos_means_empty_thumbs(self):
        make_book()

        card = self.client.get('/api/books/').json()['results'][0]

        self.assertEqual(card['thumbs'], [])
