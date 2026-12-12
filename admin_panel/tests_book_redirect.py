"""Тесты старых ссылок `/admin/admin_panel/book/<id>/` (`BookRedirectAdmin`).

Скрытая модель Book перенаправляет правку и удаление в тот каталог, которому
принадлежит книга: «Каталог — админка», «База книг» или «Книги из Ozon».
Регрессия: `redirect(url, args=[...])` падал с NoReverseMatch — аргумент уходил
в reverse как kwargs, а не позиционный параметр URL.
"""

from django.contrib.admin.sites import AdminSite
from django.contrib.auth.models import User
from django.test import RequestFactory, TestCase
from django.urls import reverse

from admin_panel.admin import BookRedirectAdmin
from admin_panel.models import Book


class BookRedirectTests(TestCase):
    """Перенаправление правки/удаления по источнику книги."""

    def setUp(self):
        self.request = RequestFactory().get('/admin/admin_panel/book/1/change/')
        self.request.user = User.objects.create_superuser(
            'root', 'root@example.com', 'secret12345'
        )
        self.admin = BookRedirectAdmin(Book, AdminSite())

    def _book(self, sku, source):
        return Book.objects.create(sku=sku, title=f'Книга {sku}', source=source)

    def test_change_redirects_by_source(self):
        cases = (
            (Book.SOURCE_OZON, 'admin:admin_panel_ozonbook_change'),
            (Book.SOURCE_EKSMO, 'admin:admin_panel_eksmobook_change'),
            (Book.SOURCE_MANUAL, 'admin:admin_panel_manualbook_change'),
        )
        for index, (source, url_name) in enumerate(cases):
            book = self._book(f'SRC-{index}', source)

            response = self.admin.change_view(self.request, str(book.pk))

            self.assertEqual(response.status_code, 302, source)
            self.assertEqual(
                response['Location'], reverse(url_name, args=[book.pk]), source
            )

    def test_delete_redirects_by_source(self):
        cases = (
            (Book.SOURCE_OZON, 'admin:admin_panel_ozonbook_delete'),
            (Book.SOURCE_EKSMO, 'admin:admin_panel_eksmobook_delete'),
            (Book.SOURCE_MANUAL, 'admin:admin_panel_manualbook_delete'),
        )
        for index, (source, url_name) in enumerate(cases):
            book = self._book(f'DEL-{index}', source)

            response = self.admin.delete_view(self.request, str(book.pk))

            self.assertEqual(response.status_code, 302, source)
            self.assertEqual(
                response['Location'], reverse(url_name, args=[book.pk]), source
            )

    def test_missing_book_goes_to_manual_list(self):
        response = self.admin.change_view(self.request, '999999')

        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            response['Location'], reverse('admin:admin_panel_manualbook_changelist')
        )
