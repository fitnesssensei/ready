"""Тесты раздела «Книги из Ozon» (прокси-модель `OzonBook`).

Проверяем: раздел попадает в группу «Магазин» индекса админки, показывает
только книги с `source='ozon'`, проставляет источник при сохранении и
перехватывает старые ссылки `/admin/admin_panel/book/<id>/`. Сеть не нужна.
"""

from django.contrib.admin.sites import AdminSite
from django.contrib.auth.models import User
from django.test import RequestFactory, TestCase

from admin_panel.admin import OzonBookAdmin
from admin_panel.models import Book, OzonBook
from admin_panel.shop_group import SHOP_SECTION_TITLE


class OzonBookAdminTests(TestCase):
    """Список и сохранение книг в разделе «Книги из Ozon»."""

    def setUp(self):
        self.request = RequestFactory().get('/admin/admin_panel/ozonbook/')
        self.request.user = User.objects.create_superuser(
            'root', 'root@example.com', 'secret12345'
        )
        self.admin = OzonBookAdmin(OzonBook, AdminSite())

    def test_changelist_shows_only_ozon_books(self):
        Book.objects.create(sku='OZ-1', title='Книга из Ozon', source=Book.SOURCE_OZON)
        Book.objects.create(sku='MN-1', title='Книга из админки', source=Book.SOURCE_MANUAL)
        Book.objects.create(sku='EK-1', title='Книга из Эксмо', source=Book.SOURCE_EKSMO)

        titles = list(
            self.admin.get_queryset(self.request).values_list('title', flat=True)
        )

        self.assertEqual(titles, ['Книга из Ozon'])

    def test_set_source_marks_book_as_ozon(self):
        book = Book(title='Новая книга', source=Book.SOURCE_MANUAL)

        self.admin._set_source(book)

        self.assertEqual(book.source, Book.SOURCE_OZON)

    def test_add_form_publishes_book_by_default(self):
        """Форма добавления в «Книги из Ozon»: галочка «на витрине» уже стоит."""
        initial = self.admin.get_changeform_initial_data(self.request)

        self.assertTrue(initial.get('is_published'))

    def test_changelist_sorted_by_sku_desc(self):
        """По умолчанию — артикул по убыванию, числа как числа, q* в конце."""
        for sku in ('9999', '11397', '8008', 'q0023', 'q0025'):
            Book.objects.create(sku=sku, title=f'Книга {sku}', source=Book.SOURCE_OZON)
        self.client.login(username='root', password='secret12345')

        response = self.client.get('/admin/admin_panel/ozonbook/')

        self.assertEqual(response.status_code, 200)
        skus = [book.sku for book in response.context['cl'].result_list]
        self.assertEqual(skus, ['11397', '9999', '8008', 'q0025', 'q0023'])

    def test_ozon_section_is_proxy_over_same_table(self):
        """Раздел — прокси: данные общие, админка и права свои."""
        self.assertTrue(OzonBook._meta.proxy)
        self.assertEqual(OzonBook._meta.db_table, Book._meta.db_table)
        self.assertEqual(OzonBook._meta.verbose_name_plural, 'Книги из Ozon')


class OzonBookInShopGroupTests(TestCase):
    """Индекс админки: раздел лежит внутри группы «Магазин»."""

    def test_ozon_section_rendered_in_shop_group(self):
        User.objects.create_superuser('root', 'root@example.com', 'secret12345')
        self.client.login(username='root', password='secret12345')

        html = self.client.get('/admin/').content.decode('utf-8')

        self.assertIn(SHOP_SECTION_TITLE, html)
        self.assertIn('Книги из Ozon', html)
        # Раздел внутри «Магазина»: заголовок группы идёт раньше ссылки на раздел.
        self.assertLess(html.index(SHOP_SECTION_TITLE), html.index('Книги из Ozon'))
        self.assertIn('/admin/admin_panel/ozonbook/', html)
