"""Тесты раздела рекомендаций (похожие книги) витрины «Горы книг».

Проверяем подбор (storefront/recommendations.py), JSON API
(`/api/books/<pk>/recommendations/` и `/api/books/recommendations/?ids=`).

Запуск:
    venv/bin/python manage.py test storefront.tests_recommendations
"""

from unittest import mock

from django.core.cache import cache
from django.test import TestCase

from admin_panel.models import RecommendationRule
from storefront.api import _book_recommendations_payload
from storefront.recommendations import (
    CART_IDS_MAX,
    active_rule,
    clean_ids,
    recommend_books,
    recommend_for_ids,
)
from storefront.tests import make_book


def ids(books):
    """Список книг → список их id (удобно сравнивать порядок выдачи)."""
    return [book.pk for book in books]


def set_rule(*enabled, price_percent=0):
    """Сохранить правило подбора: включены только перечисленные признаки.

    По умолчанию (без вызова) правило — все 13 признаков включены и цена ±30%
    (дефолты модели). Здесь включаем нужные, чтобы сценарий теста был точным.
    """
    rule = RecommendationRule.get_active()
    for name in RecommendationRule.FEATURE_FIELDS:
        setattr(rule, name, name in enabled)
    rule.price_percent = price_percent
    rule.save()
    return rule


class RecommendAlgorithmTests(TestCase):
    """Подбор: веса признаков, порог, добор, лимит."""

    def setUp(self):
        cache.clear()

    def test_same_author_ranks_above_same_genre(self):
        set_rule('author', 'genre')
        source = make_book(
            title='Источник', author='Иван Бунин', genre='classic',
            publisher='Издательство А', publication_year=1915, price=1000,
            book_type='printed book',
        )
        # Тот же автор (с пробелами и другим регистром — нормализуем и сравним)
        same_author = make_book(
            title='Тот же автор', author='  иван бунин ', genre='detective',
            publisher='Издательство Б', publication_year=2000, price=90000,
            book_type='second',
        )
        same_genre = make_book(
            title='Тот же жанр', author='Другой Автор', genre='classic',
            publisher='Издательство В', publication_year=2010, price=80000,
            book_type='second',
        )
        third = make_book(
            title='Ещё один того же автора', author='Иван Бунин', genre='prose',
            publisher='Издательство Г', publication_year=2012, price=70000,
            book_type='second',
        )

        result = ids(recommend_books(source.pk))

        self.assertEqual(result[0], same_author.pk, 'книга того же автора должна быть первой')
        self.assertLess(result.index(same_author.pk), result.index(same_genre.pk))
        self.assertIn(third.pk, result)

    def test_series_ranks_and_no_match_cut_off(self):
        set_rule('series', 'author', 'genre')
        source = make_book(
            title='Источник', author='Автор Один', genre='classic',
            publisher='Общее издательство', publication_year=1920, price=3000,
            book_type='bookinist', series='Библиотека приключений',
        )
        series_one = make_book(
            title='Серия 1', author='Автор Два', genre='detective',
            publisher='Чужое', publication_year=1990, price=60000,
            book_type='second', series='Библиотека приключений',
        )
        series_two = make_book(
            title='Серия 2', author='Автор Три', genre='history',
            publisher='Другое', publication_year=1995, price=65000,
            book_type='second', series='Библиотека приключений',
        )
        series_three = make_book(
            title='Серия 3', author='Автор Четыре', genre='artbook',
            publisher='Третье', publication_year=1997, price=70000,
            book_type='second', series='Библиотека приключений',
        )
        # Совпадает только издательство, но оно не включено в правиле —
        # эта книга не должна попасть в рекомендации
        publisher_only = make_book(
            title='Только издательство', author='Автор Пять', genre='comic',
            publisher='Общее издательство', publication_year=2015, price=95000,
            book_type='bookinist',
        )

        result = ids(recommend_books(source.pk))

        self.assertEqual(result[:3], [series_one.pk, series_two.pk, series_three.pk])
        self.assertNotIn(publisher_only.pk, result, 'книга без совпадений по правилу не нужна')

    def test_self_hidden_no_price_and_sold_excluded(self):
        """Сама книга, скрытая, без цены и проданная в рекомендации не попадают."""
        source = make_book(
            title='Источник', author='Анна Ахматова', genre='classic',
            publisher='П1', publication_year=1930, price=5000, book_type='second',
        )
        in_stock = make_book(
            title='В наличии', author='Анна Ахматова', genre='classic',
            publisher='П2', publication_year=1960, price=7000, book_type='second',
        )
        sold = make_book(
            title='Продано', author='Анна Ахматова', genre='classic',
            publisher='П3', publication_year=1961, price=8000, stock=0,
        )
        hidden = make_book(
            title='Скрыта', author='Анна Ахматова', genre='classic',
            publisher='П4', publication_year=1962, price=9000, is_published=False,
        )
        no_price = make_book(
            title='Без цены', author='Анна Ахматова', genre='classic',
            publisher='П5', publication_year=1963, price=None,
        )
        third = make_book(
            title='Третья в наличии', author='Анна Ахматова', genre='classic',
            publisher='П6', publication_year=1964, price=10000,
        )

        result = ids(recommend_books(source.pk))

        self.assertNotIn(source.pk, result, 'саму книгу рекомендовать нельзя')
        self.assertNotIn(hidden.pk, result, 'скрытая книга не попадает в рекомендации')
        self.assertNotIn(no_price.pk, result, 'книга без цены не попадает в рекомендации')
        self.assertNotIn(sold.pk, result, 'проданная книга в рекомендации не попадает')
        self.assertIn(in_stock.pk, result)
        self.assertIn(third.pk, result)

    def test_sold_source_book_gets_in_stock_recommendations(self):
        """Проданная книга-источник: её признаки работают, а сама она не в ленте."""
        sold_source = make_book(title='Проданный источник', author='Иван Бунин',
                                genre='classic', price=42000, stock=0)
        similar = make_book(title='Похожая в наличии', author='Иван Бунин',
                            genre='classic', price=43000)
        make_book(title='Ещё похожая', author='Иван Бунин', genre='classic', price=44000)

        result = ids(recommend_books(sold_source.pk))

        self.assertIn(similar.pk, result, 'по проданной книге рекомендации должны быть')
        self.assertNotIn(sold_source.pk, result)

    def test_default_rule_cuts_off_defaults_only_match(self):
        """Правило по умолчанию: только «дефолтные» поля (12 баллов) — мало.

        Порог при всех включённых признаках — 13: книга, у которой совпали
        лишь сохранность, аудитория, возраст, переплёт, язык и бумага, в
        рекомендации не попадает, а совпадение автора — попадает.
        """
        source = make_book(
            title='Источник', author='Автор Один', genre='classic',
            publisher='Издательство А', publication_year=1900, price=1000,
        )
        # Всё разное, кроме значений по умолчанию (их даёт make_book)
        weak_only = make_book(
            title='Только дефолты', author='Автор Два', genre='comic',
            publisher='Издательство Б', publication_year=2000, price=90000,
        )
        strong = [
            make_book(title=f'Сильная {n}', author='Автор Один', genre='history',
                      publisher=f'П{n}', publication_year=2000 + n, price=90000 + n)
            for n in (1, 2, 3)
        ]

        result = ids(recommend_books(source.pk))

        self.assertNotIn(weak_only.pk, result, 'совпадения только по дефолтам мало')
        for book in strong:
            self.assertIn(book.pk, result)

    def test_rule_can_enable_single_feature(self):
        """В правиле можно оставить один признак — подбор идёт только по нему."""
        source = make_book(title='Источник', author='Автор Один', genre='classic',
                           publisher='П1', publication_year=1900, price=1000)
        same_genre = make_book(title='Тот же жанр', author='Автор Два', genre='classic',
                               publisher='П2', publication_year=2001, price=80000)
        same_author = make_book(title='Тот же автор', author='Автор Один', genre='comic',
                                publisher='П3', publication_year=2002, price=85000)

        set_rule('genre')
        only_genre = ids(recommend_books(source.pk, limit=1))
        self.assertEqual(only_genre, [same_genre.pk], 'при одном признаке «направление»')

        set_rule('author')
        only_author = ids(recommend_books(source.pk, limit=1))
        self.assertEqual(only_author, [same_author.pk], 'при одном признаке «автор»')

    def test_rule_new_features_work(self):
        """Новые признаки правила: автор на обложке, переводчик, сохранность."""
        source = make_book(title='Источник', author='Автор Один', genre='classic',
                           author_oblozh='И. Бунин', translator='Переводчик А',
                           condition='excellent', publisher='П1',
                           publication_year=1900, price=1000)
        by_oblozh = make_book(title='По обложке', author='Другой',
                              author_oblozh='И. Бунин', genre='comic',
                              translator='Переводчик Б', condition='good',
                              publisher='П2', publication_year=2001, price=80000)
        by_translator = make_book(title='По переводчику', author='Третий',
                                  author_oblozh='Другой', genre='comic',
                                  translator='Переводчик А', condition='good',
                                  publisher='П3', publication_year=2002, price=81000)
        by_condition = make_book(title='По сохранности', author='Четвёртый',
                                 author_oblozh='Другой', genre='comic',
                                 translator='Переводчик В', condition='excellent',
                                 publisher='П4', publication_year=2003, price=82000)

        set_rule('author_oblozh')
        self.assertEqual(ids(recommend_books(source.pk, limit=1)), [by_oblozh.pk])
        set_rule('translator')
        self.assertEqual(ids(recommend_books(source.pk, limit=1)), [by_translator.pk])
        set_rule('condition')
        self.assertEqual(ids(recommend_books(source.pk, limit=1)), [by_condition.pk])

    def test_every_rule_feature_has_weight(self):
        """У каждого признака правила есть вес (или отдельная логика года/цены)."""
        from storefront.recommendations import WEIGHTS
        covered = set(WEIGHTS) | {'publication_year'}
        self.assertEqual(covered, set(RecommendationRule.FEATURE_FIELDS),
                         'набор признаков правила и весов разошёлся')

    def test_single_weak_feature_works(self):
        """Даже самый слабый признак (тип переплёта, вес 1) работает в одиночку."""
        source = make_book(title='Источник', author='Автор Один', genre='classic',
                           cover_type='leather', publisher='П1',
                           publication_year=1900, price=1000)
        same_cover = make_book(title='Тот же переплёт', author='Автор Два',
                               genre='comic', cover_type='leather',
                               publisher='П2', publication_year=2001, price=80000)
        other_cover = make_book(title='Другой переплёт', author='Автор Три',
                                genre='history', cover_type='soft',
                                publisher='П3', publication_year=2002, price=81000)

        set_rule('cover_type')
        result = ids(recommend_books(source.pk, limit=1))

        self.assertEqual(result, [same_cover.pk])
        self.assertNotIn(other_cover.pk, result)

    def test_hidden_or_no_price_source_gives_no_recommendations(self):
        """Источник вне витрины (скрыт / без цены) рекомендаций не имеет."""
        hidden = make_book(title='Скрытый', author='Иван Бунин', genre='classic',
                           is_published=False, price=1000)
        no_price = make_book(title='Без цены', author='Иван Бунин', genre='classic',
                             price=None)
        make_book(title='Похожая', author='Иван Бунин', genre='classic')

        self.assertEqual(recommend_books(hidden.pk), [])
        self.assertEqual(recommend_books(no_price.pk), [])

    def test_price_percent_step_10(self):
        """Цена в правиле — допуск в %, шаг 10: ±10% строже, чем ±20%."""
        source = make_book(title='Источник', author='Автор Один', genre='classic',
                           publisher='П1', publication_year=1900, price=1000)
        near = make_book(title='Близкая цена', author='Автор Два', genre='comic',
                         publisher='П2', publication_year=2001, price=1080)
        far = make_book(title='Дальше 10%', author='Автор Три', genre='history',
                        publisher='П3', publication_year=2002, price=1150)

        set_rule(price_percent=10)
        in_ten = ids(recommend_books(source.pk, limit=1))
        self.assertEqual(in_ten, [near.pk], 'в ±10% дальняя книга попадать не должна')

        set_rule(price_percent=20)
        in_twenty = ids(recommend_books(source.pk, limit=2))
        self.assertEqual(in_twenty, [near.pk, far.pk], 'в ±20% обе книги похожи')

    def test_fill_by_newest_when_no_matches(self):
        # Ни один включённый признак (серия) не совпадает: работает добор новинками
        set_rule('series')
        source = make_book(
            title='Источник', author='Автор Один', genre='', publisher='П1',
            publication_year=1900, price=1000, book_type='printed book',
        )
        old_book = make_book(
            title='Старая', author='Автор Два', genre='classic', publisher='П2',
            publication_year=2000, price=90000, book_type='second',
        )
        sold_new = make_book(
            title='Новая продана', author='Автор Три', genre='history', publisher='П3',
            publication_year=2001, price=90000, book_type='second', stock=0,
        )
        newest = make_book(
            title='Новая в наличии', author='Автор Четыре', genre='drama', publisher='П4',
            publication_year=2002, price=90000, book_type='second',
        )

        result = ids(recommend_for_ids([source.pk], limit=3))

        self.assertEqual(result, [newest.pk, old_book.pk],
                         'добор: свежие (новые id) выше, проданная в добор не попадает')
        self.assertNotIn(sold_new.pk, result, 'проданная книга в доборе не нужна')

    def test_empty_and_unknown_ids_return_empty(self):
        make_book(title='Одна книга', author='Автор')
        self.assertEqual(recommend_for_ids([]), [])
        self.assertEqual(recommend_for_ids([999999]), [], 'незнакомый id — пусто')
        self.assertEqual(recommend_books(999999), [], 'несуществующая книга — пусто')

    def test_limit_bounds(self):
        source = make_book(title='Источник', author='Иван Бунин', genre='classic',
                           publisher='П1', publication_year=1915, price=1000,
                           book_type='second')
        for n in range(16):
            make_book(title=f'Автор {n}', author='Иван Бунин', genre='classic',
                      publisher=f'П{n + 2}', publication_year=1950 + n,
                      price=2000 + n, book_type='second')

        self.assertEqual(len(recommend_books(source.pk, limit=2)), 2)
        self.assertEqual(len(recommend_books(source.pk, limit=0)), 1, 'лимит 0 → 1')
        self.assertEqual(len(recommend_books(source.pk, limit=999)), 15, 'потолок — 15')
        self.assertEqual(len(recommend_books(source.pk, limit='abc')), 15,
                         'мусор → по умолчанию 15')

    def test_clean_ids_strict_and_sorted_before_truncate(self):
        # Строго цифры ASCII: «+5», «1_2», арабские цифры и «²» — мусор
        self.assertEqual(clean_ids(['+5', '1_2', '١٢', '²', ' 7 ', '007', 8]),
                         [7, 8])
        # Сортировка и обрезка до CART_IDS_MAX — до 20 id не зависят от порядка
        many = list(range(100, 0, -1))
        self.assertEqual(clean_ids(many), list(range(1, CART_IDS_MAX + 1)))

    def test_cart_aggregates_scores_and_excludes_cart_books(self):
        cart_a = make_book(title='Корзина A', author='Автор А', genre='classic',
                           publisher='П1', publication_year=1900, price=1000,
                           book_type='second')
        cart_b = make_book(title='Корзина B', author='Автор Б', genre='classic',
                           publisher='П2', publication_year=1910, price=2000,
                           book_type='second')
        # Совпадает жанром с обеими книгами корзины: 15 + 15 = 30
        both_genres = make_book(title='Общий жанр', author='Автор В', genre='classic',
                                publisher='П3', publication_year=2000, price=90000,
                                book_type='second')
        # Совпадает только автором с первой: 25
        same_author = make_book(title='Тот же автор', author='Автор А', genre='comic',
                                publisher='П4', publication_year=2010, price=95000,
                                book_type='second')
        third = make_book(title='Ещё классика', author='Автор Г', genre='classic',
                          publisher='П5', publication_year=2011, price=96000,
                          book_type='second')

        result = ids(recommend_for_ids([cart_a.pk, cart_b.pk]))

        self.assertNotIn(cart_a.pk, result, 'книга корзины не рекомендуются сама себе')
        self.assertNotIn(cart_b.pk, result)
        self.assertEqual(result[0], both_genres.pk, 'сумма совпадений важнее одного автора')
        self.assertIn(same_author.pk, result)
        self.assertIn(third.pk, result)


class RecommendationsApiTests(TestCase):
    """JSON API рекомендаций: контракт, кэш, ошибки."""

    def setUp(self):
        cache.clear()
        # Правило рекомендаций создаём и греем в кэше заранее: иначе первый
        # же запрос теста добавляет к числу SQL-запросов создание правила
        active_rule()
        self.source = make_book(
            title='Источник', author='Иван Бунин', genre='classic',
            publisher='П1', publication_year=1915, price=42000, book_type='second',
        )
        self.similar = [
            make_book(title=f'Похожая {n}', author='Иван Бунин', genre='classic',
                      publisher=f'П{n + 2}', publication_year=1950 + n,
                      price=43000 + n, book_type='second')
            for n in range(3)
        ]
        self.hidden = make_book(title='Черновик', author='Иван Бунин',
                                is_published=False, price=1000)

    def test_book_recommendations_contract(self):
        response = self.client.get(f'/api/books/{self.source.pk}/recommendations/')

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['book'], self.source.pk)
        self.assertEqual(data['count'], len(data['results']))
        result_ids = [row['id'] for row in data['results']]
        self.assertEqual(result_ids[:3], [book.pk for book in self.similar])
        self.assertNotIn(self.source.pk, result_ids)
        self.assertNotIn(self.hidden.pk, result_ids)
        # Карточка — тот же формат, что results каталога: витрина берёт mapBook()
        card = data['results'][0]
        for field in ('id', 'title', 'author', 'price', 'stock', 'photos', 'cover'):
            self.assertIn(field, card, 'в карточке рекомендации нет поля ' + field)
        self.assertIn('ETag', response)
        self.assertIn('no-cache', response['Cache-Control'])

    def test_book_recommendations_etag_and_304(self):
        url = f'/api/books/{self.source.pk}/recommendations/'
        first = self.client.get(url)
        etag = first['ETag']
        again = self.client.get(url, HTTP_IF_NONE_MATCH=etag)

        self.assertEqual(again.status_code, 304, 'повторный запрос с ETag должен вернуть 304')

    def test_book_recommendations_404_for_hidden_and_missing(self):
        hidden = self.client.get(f'/api/books/{self.hidden.pk}/recommendations/')
        missing = self.client.get('/api/books/999999/recommendations/')

        self.assertEqual(hidden.status_code, 404)
        self.assertEqual(hidden.json()['error'], 'not_found')
        self.assertEqual(missing.status_code, 404)

    def test_book_recommendations_get_only(self):
        response = self.client.post(f'/api/books/{self.source.pk}/recommendations/')
        self.assertEqual(response.status_code, 405)

    def test_limit_param_in_api(self):
        url = f'/api/books/{self.source.pk}/recommendations/'
        self.assertEqual(self.client.get(url + '?limit=1').json()['count'], 1)
        self.assertEqual(self.client.get(url + '?limit=0').json()['count'], 1, 'лимит 0 → 1')
        self.assertEqual(self.client.get(url + '?limit=999').json()['count'], 3,
                         'трёх похожих больше нет — потолок не мешает')
        self.assertEqual(self.client.get(url + '?limit=abc').json()['count'], 3,
                         'мусор → лимит по умолчанию')

    def test_cart_recommendations_contract(self):
        url = f'/api/books/recommendations/?ids={self.source.pk},{self.similar[0].pk}'
        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['ids'], [self.source.pk, self.similar[0].pk])
        result_ids = [row['id'] for row in data['results']]
        self.assertNotIn(self.source.pk, result_ids, 'книги корзины не рекомендуются')
        self.assertNotIn(self.similar[0].pk, result_ids)
        self.assertIn(self.similar[1].pk, result_ids)

    def test_cart_recommendations_bad_ids(self):
        no_ids = self.client.get('/api/books/recommendations/')
        letters = self.client.get('/api/books/recommendations/?ids=abc,0')
        empty = self.client.get('/api/books/recommendations/?ids=,,')

        for response in (no_ids, letters, empty):
            self.assertEqual(response.status_code, 400)
            self.assertEqual(response.json()['error'], 'bad_ids')

    def test_cart_recommendations_ignores_unknown_and_caps_ids(self):
        # Снятая книга и мусор в ids не ломают подбор
        mixed = self.client.get(
            f'/api/books/recommendations/?ids={self.hidden.pk},{self.source.pk},abc'
        )
        self.assertEqual(mixed.status_code, 200)
        self.assertEqual(mixed.json()['ids'], sorted([self.hidden.pk, self.source.pk]))
        self.assertTrue(mixed.json()['results'], 'по видимой книге подбор должен быть')

        many = ','.join(str(n) for n in range(1, 31))
        capped = self.client.get('/api/books/recommendations/?ids=' + many)
        self.assertEqual(capped.status_code, 200)
        self.assertEqual(len(capped.json()['ids']), 20, 'больше 20 id в запрос не берём')

    def test_cart_recommendations_etag_and_304(self):
        url = f'/api/books/recommendations/?ids={self.source.pk}'
        first = self.client.get(url)
        again = self.client.get(url, HTTP_IF_NONE_MATCH=first['ETag'])

        self.assertEqual(again.status_code, 304)

    def test_payload_does_not_do_extra_queries(self):
        # 1) есть ли книга, 2) лёгкие кандидаты для оценки, 3) полные карточки
        # выбранных книг. Больше запросов нет: сериализация без N+1
        with self.assertNumQueries(3):
            payload = _book_recommendations_payload(self.source.pk, 6)
        self.assertEqual(payload['count'], 3)

    def test_cart_ids_dedupe_sort_and_junk(self):
        # Повторы, ведущие нули и отрицательные: id чистятся и сортируются
        url = f'/api/books/recommendations/?ids={self.source.pk},{self.source.pk},-5,007'
        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['ids'], sorted([7, self.source.pk]))

    def test_cart_order_does_not_change_response_and_etag(self):
        a, b = self.source.pk, self.similar[0].pk
        first = self.client.get(f'/api/books/recommendations/?ids={a},{b}')
        second = self.client.get(f'/api/books/recommendations/?ids={b},{a}')

        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json(), second.json(),
                         'порядок id в корзине не должен менять ответ')
        self.assertEqual(first['ETag'], second['ETag'], 'у одного набора id должен быть один ETag')

    def test_cart_unicode_digits_and_long_ids_do_not_500(self):
        # «²» и строка длиннее лимита цифр Python — не повод для 500
        for raw in ('%C2%B2', '9' * 4400):
            response = self.client.get('/api/books/recommendations/?ids=' + raw)
            self.assertEqual(response.status_code, 400, 'мусорные id должны давать 400')
            self.assertEqual(response.json()['error'], 'bad_ids')

    def test_cart_recommendations_get_only(self):
        response = self.client.post('/api/books/recommendations/?ids=1')
        self.assertEqual(response.status_code, 405)

    def test_cart_rate_limited(self):
        url = f'/api/books/recommendations/?ids={self.source.pk}'
        # Первый запрос считается, второй упирается в лимит (потолок = 1)
        with mock.patch('storefront.api.RECS_RATE_LIMIT', 1):
            first = self.client.get(url)
            second = self.client.get(url)

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 429)
        self.assertEqual(second.json()['error'], 'rate_limited')

    def test_book_recommendations_rate_limited(self):
        url = f'/api/books/{self.source.pk}/recommendations/'
        with mock.patch('storefront.api.RECS_RATE_LIMIT', 1):
            first = self.client.get(url)
            second = self.client.get(url)

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 429)
        self.assertEqual(second.json()['error'], 'rate_limited')

    def test_book_page_uses_shared_cache_of_api(self):
        """Страница /book/<id>/ берёт рекомендации из того же кэша, что API."""
        from storefront import api as api_module
        source = self.source
        with mock.patch('storefront.api.recommend_for_ids',
                        wraps=api_module.recommend_for_ids) as spy:
            first = self.client.get(f'/api/books/{source.pk}/recommendations/')
            page = self.client.get(f'/book/{source.pk}/')

        self.assertEqual(first.status_code, 200)
        self.assertEqual(page.status_code, 200)
        self.assertEqual(spy.call_count, 1,
                         'страница книги пересчитала рекомендации мимо кэша API')
