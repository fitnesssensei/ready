"""Тесты группы «Магазин» в индексе админки (`admin_panel.shop_group`).

Проверяем, что «Заказы витрины» и «Подписки» выносятся в отдельную группу,
а остальные модели `admin_panel` остаются на месте. Сеть не используется.
"""

from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase

from admin_panel.shop_group import SHOP_SECTION_TITLE, split_shop_models


def make_model(object_name, name=None):
    """Минимальный элемент `app_list`: админке нужны name и object_name."""
    return {'name': name or object_name, 'object_name': object_name, 'perms': {}}


class SplitShopModelsTests(SimpleTestCase):
    """Юнит-проверка разбора списка — без базы и без HTTP."""

    def test_shop_models_go_to_separate_group(self):
        app_list = [{
            'name': 'Admin panel',
            'app_label': 'admin_panel',
            'app_url': '/admin/admin_panel/',
            'has_module_perms': True,
            'models': [
                make_model('Book', 'Книги'),
                make_model('Order', 'Заказы витрины'),
                make_model('Subscription', 'Подписки'),
                make_model('Category', 'Категории'),
            ],
        }]

        result = split_shop_models(app_list)

        self.assertEqual(result[0]['name'], SHOP_SECTION_TITLE)
        self.assertEqual(
            [m['object_name'] for m in result[0]['models']], ['Order', 'Subscription']
        )
        # Каталог остался в своей группе и не потерял модели.
        self.assertEqual(
            [m['object_name'] for m in result[1]['models']], ['Book', 'Category']
        )

    def test_list_without_shop_models_is_returned_as_is(self):
        app_list = [{
            'name': 'Authentication',
            'app_label': 'auth',
            'app_url': '/admin/auth/',
            'has_module_perms': True,
            'models': [make_model('User', 'пользователи')],
        }]

        self.assertIs(split_shop_models(app_list), app_list)


class AdminIndexShowsShopSectionTests(TestCase):
    """Интеграция: суперпользователь видит «Магазин» на главной админки."""

    def setUp(self):
        User.objects.create_superuser('root', 'root@example.com', 'secret12345')
        self.client.login(username='root', password='secret12345')

    def test_index_page_contains_shop_section(self):
        response = self.client.get('/admin/')

        self.assertEqual(response.status_code, 200)
        html = response.content.decode('utf-8')
        self.assertIn(SHOP_SECTION_TITLE, html)
        self.assertIn('Заказы витрины', html)
        self.assertIn('Подписки', html)
        # Ссылки ведут в прежние админки моделей — маршруты не менялись.
        self.assertIn('/admin/admin_panel/order/', html)
        self.assertIn('/admin/admin_panel/subscription/', html)

    def test_catalog_models_stay_in_admin_panel_group(self):
        response = self.client.get('/admin/')

        html = response.content.decode('utf-8')
        # Модель Book — скрытая редирект-админка (has_module_permission = False),
        # поэтому в индексе её нет по замыслу; каталоги и справочники на месте.
        self.assertIn('Каталог — админка', html)
        self.assertIn('Категории', html)
        self.assertIn('Шаблоны Ozon', html)
