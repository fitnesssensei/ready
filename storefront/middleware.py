"""
Сжатие ответов витрины и её API.

Штатный ``GZipMiddleware`` включён на весь проект, включая админку. Там в HTML
попадают CSRF-токены и данные заказов, а сжатие ответа, часть которого знает
или может подставить атакующий, — классическая предпосылка BREACH. Витрина и
каталог — публичные ответы без секретов, их сжимать безопасно.

Страница витрины весит ~178 КБ и уходит клиенту ~44 КБ (шрифты — отдельными
файлами, см. views.showcase_font), JSON каталога — ~35 КБ.
"""

from django.middleware.gzip import GZipMiddleware


class StorefrontGZipMiddleware(GZipMiddleware):
    """gzip только для страниц витрины и /api/."""

    PAGES = ('/', '/index.html')

    def process_response(self, request, response):
        path = request.path
        if path not in self.PAGES and not path.startswith('/api/'):
            return response
        return super().process_response(request, response)
