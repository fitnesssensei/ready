"""Тесты страницы книги `/book/<id>/` и карты сайта с книгами.

Страница книги — серверный HTML для поисковиков и прямых ссылок (Вариант 1):
у книги свой адрес, ссылка «Купить» ведёт на витрину `/?book=<id>`, а sitemap
перечисляет все видимые книги. Проверяем:

* видимая книга отдаёт 200 и полный набор SEO-тегов (title, description,
  canonical, OG, JSON-LD Book/Offer);
* проданная книга (`stock=0`) остаётся на витрине: 200, плашка «Продано»
  вместо кнопки и `SoldOut` в JSON-LD (решение человека 2026-12-23);
* книга не на витрине (скрыта, без цены, несуществующая) — 404,
  как и `/api/books/<id>/`;
* название и описание экранируются и не ломают HTML и JSON-LD;
* в sitemap попадают все книги каталога (и проданные) с `<lastmod>`.

Запуск:
    venv/bin/python FFFFAILSSSS/manage.py test storefront.tests_book_page
"""

import json
from unittest import mock

from django.core.cache import cache
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from storefront.recommendations import active_rule
from storefront.tests import make_book


def json_ld_of(response):
    """Достаёт и разбирает блок application/ld+json из ответа страницы."""
    html = response.content.decode('utf-8')
    marker = '<script type="application/ld+json">'
    start = html.index(marker) + len(marker)
    end = html.index('</script>', start)
    # «<\/» — валидная JSON-запись косой черты, поэтому json.loads идёт как есть
    return json.loads(html[start:end])


class BookPageTests(TestCase):
    """`/book/<id>/`: содержимое страницы, SEO-теги и правила 404."""

    def test_visible_book_page_has_seo_tags(self):
        book = make_book(
            photos=['https://cdn.example.org/onegin.jpg'],
            description='Прижизненное издание с автографом.',
            old_price=50000,
            isbn='9785170123456',
        )

        response = self.client.get(f'/book/{book.pk}/')

        self.assertEqual(response.status_code, 200)
        self.assertIn('text/html', response['Content-Type'])
        html = response.content.decode('utf-8')
        self.assertIn('<title>Евгений Онегин — А. С. Пушкин | Горы книг</title>', html)
        self.assertIn(f'<link rel="canonical" href="http://testserver/book/{book.pk}/">', html)
        self.assertIn('content="Прижизненное издание с автографом."', html)
        self.assertIn('property="og:title"', html)
        self.assertIn(f'property="og:url" content="http://testserver/book/{book.pk}/"', html)
        self.assertIn('property="og:image" content="https://cdn.example.org/onegin.jpg"', html)
        # Цена и старая цена — человекочитаемо, кнопка ведёт на витрину с ?book=
        self.assertIn('42 000 ₽', html)
        self.assertIn('50 000 ₽', html)
        self.assertIn('В наличии: 1 шт.', html)
        self.assertIn(f'href="/?book={book.pk}"', html)
        # Характеристики из карточки
        self.assertIn('Типография Глазунова', html)
        self.assertIn('1899', html)
        self.assertIn('264', html)

        data = json_ld_of(response)
        self.assertEqual(data['@type'], 'Book')
        self.assertEqual(data['name'], 'Евгений Онегин')
        self.assertEqual(data['author']['name'], 'А. С. Пушкин')
        self.assertEqual(data['isbn'], '9785170123456')
        self.assertEqual(data['image'], ['https://cdn.example.org/onegin.jpg'])
        self.assertEqual(data['offers']['price'], '42000')
        self.assertEqual(data['offers']['priceCurrency'], 'RUB')
        self.assertEqual(data['offers']['availability'], 'https://schema.org/InStock')
        # make_book создаёт букинистику (book_type='bookinist') — состояние «б/у»
        self.assertEqual(data['offers']['itemCondition'], 'https://schema.org/UsedCondition')
        self.assertEqual(data['offers']['url'], f'http://testserver/book/{book.pk}/')

    def test_new_printed_book_marked_as_new_condition(self):
        """Новое печатное издание в микроразметке — NewCondition, не «б/у»."""
        book = make_book(book_type='printed book')

        response = self.client.get(f'/book/{book.pk}/')

        data = json_ld_of(response)
        self.assertEqual(data['offers']['itemCondition'], 'https://schema.org/NewCondition')

    def test_price_with_kopecks_is_not_lost(self):
        """1500.50 → «1 500,50 ₽» на странице и «1500.5» в JSON-LD."""
        book = make_book(price='1500.50')

        response = self.client.get(f'/book/{book.pk}/')

        html = response.content.decode('utf-8')
        self.assertIn('1 500,50 ₽', html)
        self.assertEqual(json_ld_of(response)['offers']['price'], '1500.5')

    def test_post_is_not_allowed(self):
        """Страница книги только для чтения: POST → 405 (require_safe)."""
        book = make_book()

        response = self.client.post(f'/book/{book.pk}/')

        self.assertEqual(response.status_code, 405)

    def test_hidden_or_no_price_book_is_404(self):
        hidden = make_book(title='Черновик', is_published=False)
        no_price = make_book(title='Без цены', price=None)

        for pk in (hidden.pk, no_price.pk, 999999):
            response = self.client.get(f'/book/{pk}/')
            self.assertEqual(response.status_code, 404, f'/book/{pk}/ должен отдавать 404')

    def test_sold_out_book_page_shows_sold_badge(self):
        """Проданная книга отдаёт 200: плашка «Продано» вместо кнопки, SoldOut в JSON-LD."""
        book = make_book(title='Проданный том', stock=0)

        response = self.client.get(f'/book/{book.pk}/')

        self.assertEqual(response.status_code, 200)
        html = response.content.decode('utf-8')
        # Вместо кнопки «Купить» и строки наличия — алый «билет» «Продано»
        self.assertIn('<span class="sold-badge">Продано</span>', html)
        self.assertNotIn('Купить в каталоге', html)
        self.assertNotIn('В наличии:', html)
        self.assertNotIn(f'href="/?book={book.pk}"', html)
        # Плашка описана в стилях страницы: алый цвет и вырезы с двух сторон
        self.assertIn('--alarm: #D7263D', html)
        self.assertIn('clip-path: polygon(', html)

        data = json_ld_of(response)
        self.assertEqual(data['offers']['availability'], 'https://schema.org/SoldOut')

    def test_in_stock_book_page_keeps_buy_link(self):
        """Книга в наличии — как раньше: «В наличии» и ссылка «Купить в каталоге»."""
        book = make_book()

        response = self.client.get(f'/book/{book.pk}/')

        html = response.content.decode('utf-8')
        self.assertIn('В наличии: 1 шт.', html)
        self.assertIn('Купить в каталоге', html)
        self.assertNotIn('class="sold-badge"', html)
        self.assertEqual(
            json_ld_of(response)['offers']['availability'],
            'https://schema.org/InStock',
        )

    def test_html_is_escaped_and_json_ld_is_safe(self):
        book = make_book(
            title='<script>alert(1)</script>',
            description='Описание </script><script>boom()</script> конец',
        )

        response = self.client.get(f'/book/{book.pk}/')

        self.assertEqual(response.status_code, 200)
        html = response.content.decode('utf-8')
        # В разметке HTML спецсимволы экранированы
        self.assertIn('&lt;script&gt;alert(1)&lt;/script&gt;', html)
        self.assertNotIn('<script>alert(1)</script>', html)
        # Блок микроразметки не закрывается раньше времени текстом из данных:
        # закрывающих тегов </script> в HTML ровно два — ld+json и счётчик
        # Метрики (внутри JSON он записан как <\/script> и парсеру HTML не
        # виден). Если экранирование сломается — счётчик вырастет
        self.assertEqual(html.count('</script'), 2)
        # А сам JSON при этом хранит исходные строки
        self.assertEqual(json_ld_of(response)['name'], '<script>alert(1)</script>')

    def test_page_without_photo_and_description(self):
        book = make_book(photos=[], description='')

        response = self.client.get(f'/book/{book.pk}/')

        self.assertEqual(response.status_code, 200)
        html = response.content.decode('utf-8')
        self.assertIn('Нет фото', html)
        # Фото книги нет: единственный <img> на странице — пиксель Метрики
        # в noscript, поэтому проверяем именно картинку книги
        self.assertNotIn('<img class="book__photo"', html)
        self.assertNotIn('class="book__thumbs"', html)
        self.assertNotIn('property="og:image"', html)
        self.assertNotIn('<h2>Описание</h2>', html)
        # Пустое описание не оставляет тег пустым: собираем из характеристик
        self.assertIn('Евгений Онегин, А. С. Пушкин', html)

    def test_page_without_trailing_slash_redirects(self):
        """`/book/5` → 301 на `/book/5/`: Varnish кэширует только канонический вид."""
        book = make_book()

        response = self.client.get(f'/book/{book.pk}')

        self.assertEqual(response.status_code, 301)
        self.assertTrue(response['Location'].endswith(f'/book/{book.pk}/'))

    def test_long_description_is_truncated_in_meta(self):
        """В <meta description> — одна строка не длиннее 160 знаков с многоточием."""
        book = make_book(description=('Очень длинное описание книги. ' * 20))

        response = self.client.get(f'/book/{book.pk}/')
        html = response.content.decode('utf-8')
        marker = '<meta name="description" content="'
        start = html.index(marker) + len(marker)
        text = html[start:html.index('"', start)]

        self.assertLessEqual(len(text), 160)
        self.assertTrue(text.endswith('…'), 'длинное описание не обрезано')
        # В самом тексте страницы описание остаётся целиком
        self.assertIn('Очень длинное описание книги.', html)

    def test_book_page_has_metrika_counter(self):
        """На странице книги стоит счётчик Метрики 115340712 — тот же, что на витрине.

        Скрипт — до ``</head>``, noscript-пиксель — после ``<body>``; id один
        на весь сайт, дубль скрипта ломает учёт визитов.
        """
        book = make_book()

        response = self.client.get(f'/book/{book.pk}/')

        self.assertEqual(response.status_code, 200)
        html = response.content.decode('utf-8')
        # Скрипт счётчика подключён в head и инициализирует нужный id
        tag_pos = html.find('metrika/tag.js?id=115340712')
        self.assertNotEqual(tag_pos, -1, 'нет скрипта Метрики')
        self.assertLess(tag_pos, html.find('</head>'), 'скрипт Метрики не в head')
        self.assertIn("ym(115340712, 'init'", html)
        # Пиксель для браузеров без JS — в начале body
        pixel_pos = html.find('mc.yandex.ru/watch/115340712')
        self.assertNotEqual(pixel_pos, -1, 'нет noscript-пикселя Метрики')
        self.assertGreater(pixel_pos, html.find('<body>'), 'пиксель Метрики не в body')
        # Счётчик ровно один
        self.assertEqual(html.count('metrika/tag.js?id=115340712'), 1)


class SitemapBooksTests(TestCase):
    """`/sitemap.xml`: все книги каталога с датой обновления, скрытых нет."""

    def test_sitemap_lists_catalog_books_with_lastmod(self):
        visible = make_book(title='Видимая')
        sold_out = make_book(title='Распродано', stock=0)
        hidden = make_book(title='Черновик', is_published=False)
        no_price = make_book(title='Без цены', price=None)

        response = self.client.get('/sitemap.xml')

        self.assertEqual(response.status_code, 200)
        xml = response.content.decode('utf-8')
        # Главная витрина остаётся в карте
        self.assertIn('<loc>http://testserver/</loc>', xml)
        self.assertIn(f'<loc>http://testserver/book/{visible.pk}/</loc>', xml)
        # Проданная книга со страницей «Продано» тоже в карте
        self.assertIn(f'<loc>http://testserver/book/{sold_out.pk}/</loc>', xml)
        self.assertIn('<lastmod>', xml)
        # Скрытые и без цены — не в карте
        self.assertNotIn(f'/book/{hidden.pk}/', xml)
        self.assertNotIn(f'/book/{no_price.pk}/', xml)

    def test_sitemap_lastmod_is_book_update_date(self):
        book = make_book()
        expected = book.updated_at.date().isoformat()

        response = self.client.get('/sitemap.xml')
        xml = response.content.decode('utf-8')

        marker = f'<loc>http://testserver/book/{book.pk}/</loc>'
        self.assertIn(marker + '<lastmod>' + expected + '</lastmod>', xml)

    def test_sitemap_respects_url_limit(self):
        """Потолок формата sitemap: адресов в карте не больше SITEMAP_MAX_URLS."""
        for index in range(4):
            make_book(title=f'Книга {index}')

        with mock.patch('storefront.views.SITEMAP_MAX_URLS', 3):
            response = self.client.get('/sitemap.xml')

        xml = response.content.decode('utf-8')
        self.assertEqual(xml.count('<url>'), 3)


class BookPageRecommendationsTests(TestCase):
    """Блок «Похожие книги» на странице `/book/<id>/` (SSR, перелинковка)."""

    def setUp(self):
        cache.clear()
        # Правило подбора создаём и греем в кэше заранее: первый запрос иначе
        # добавляет к числу SQL-запросов ещё и создание правила
        active_rule()

    def test_similar_books_block_links_to_book_pages(self):
        source = make_book(title='Источник', author='Иван Бунин', genre='classic',
                           price=42000)
        similar = make_book(title='Похожая книга', author='Иван Бунин', genre='classic',
                            price=43000, photos=['https://cdn.example.org/similar.jpg'])
        make_book(title='Совсем другая', author='Стивен Кинг', genre='horror',
                  price=1000, book_type='second', publication_year=2001)
        make_book(title='Ещё похожая', author='Иван Бунин', genre='classic', price=44000)

        response = self.client.get(f'/book/{source.pk}/')
        html = response.content.decode('utf-8')

        self.assertEqual(response.status_code, 200)
        self.assertIn('<section class="recs">', html)
        self.assertIn('<h2>Похожие книги</h2>', html)
        self.assertIn(f'href="/book/{similar.pk}/"', html)
        self.assertIn('43 000 ₽', html, 'цена в карточке рекомендации')
        self.assertIn('https://cdn.example.org/similar.jpg', html)
        # Саму книгу в похожих не показываем
        self.assertNotIn(f'href="/book/{source.pk}/"', html)

    def test_sold_book_not_in_recommendations(self):
        """Проданная похожая книга в блок не попадает — только книги в наличии."""
        source = make_book(title='Источник', author='Иван Бунин', genre='classic')
        sold = make_book(title='Проданная похожая', author='Иван Бунин', genre='classic',
                         stock=0)
        in_stock = make_book(title='В наличии', author='Иван Бунин', genre='classic')
        make_book(title='В наличии 2', author='Иван Бунин', genre='classic')

        html = self.client.get(f'/book/{source.pk}/').content.decode('utf-8')

        self.assertIn(f'href="/book/{in_stock.pk}/"', html)
        self.assertNotIn(f'href="/book/{sold.pk}/"', html, 'проданная книга в рекомендациях')
        self.assertNotIn('rec-card__sold', html)

    def test_no_section_when_catalog_has_no_similar(self):
        source = make_book(title='Одинокая книга', author='Иван Бунин', genre='classic')

        html = self.client.get(f'/book/{source.pk}/').content.decode('utf-8')

        self.assertIn('<h1 class="book__title">Одинокая книга</h1>', html)
        self.assertNotIn('class="recs"', html, 'пустой блок рекомендаций не выводим')

    def test_book_page_query_count_does_not_grow_with_recommendations(self):
        """Блок «Похожие книги» не добавляет по запросу на каждую карточку.

        Число SQL-запросов страницы не зависит от того, 1 рекомендация или 6:
        кандидаты берутся одним лёгким запросом, карточки — одним общим.
        """
        source = make_book(title='Источник', author='Иван Бунин', genre='classic')
        make_book(title='Одна похожая', author='Иван Бунин', genre='classic')
        with CaptureQueriesContext(connection) as small:
            self.client.get(f'/book/{source.pk}/')

        for index in range(5):
            make_book(title=f'Ещё похожая {index}', author='Иван Бунин', genre='classic')
        cache.clear()  # рекомендации считаются заново, уже по шести карточкам
        active_rule()  # правило в кэше — как после первого запроса
        with CaptureQueriesContext(connection) as big:
            self.client.get(f'/book/{source.pk}/')

        self.assertEqual(len(big), len(small), 'блок рекомендаций добавил лишние запросы')

    def test_recommendation_title_is_escaped(self):
        source = make_book(title='Источник', author='Иван Бунин', genre='classic')
        for index in range(3):
            make_book(title=f'<script>alert({index})</script>', author='Иван Бунин',
                      genre='classic')

        html = self.client.get(f'/book/{source.pk}/').content.decode('utf-8')

        self.assertIn('&lt;script&gt;alert(0)&lt;/script&gt;', html)
        self.assertNotIn('<script>alert(', html, 'название из рекомендаций не экранировано')

