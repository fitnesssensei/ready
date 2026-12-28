"""
URL configuration for shop_admin project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.0/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static

from storefront import views as storefront_views

urlpatterns = [
    path('admin/', admin.site.urls),
    # ── Витрина «Горы книг» на главной ──────────────────────────────
    # Страницы — готовая сборка knigi/dist (на проде их отдаёт nginx).
    path('', storefront_views.showcase, name='showcase'),
    path('index.html', storefront_views.showcase, {'page': 'index.html'}, name='showcase_index'),
    # Старые адреса двух версий: постоянный редирект на единую адаптивную витрину
    path('desktop.html', storefront_views.showcase_legacy, name='showcase_desktop'),
    path('mobile.html', storefront_views.showcase_legacy, name='showcase_mobile'),
    path('robots.txt', storefront_views.robots_txt, name='robots'),
    path('sitemap.xml', storefront_views.sitemap_xml, name='sitemap'),
    # Страница книги: серверный HTML для поисковиков и прямых ссылок.
    # Ссылка «Купить» ведёт на витрину с открытой карточкой: /?book=<id>
    path('book/<int:pk>/', storefront_views.book_page, name='book_page'),
    # Шрифты витрины: отдельные файлы knigi/dist/fonts, ссылки в HTML — fonts/<имя>?v=<хеш>
    path('fonts/<str:name>', storefront_views.showcase_font, name='showcase_font'),
    # Файлы подтверждения Яндекс.Вебмастера: корневые файлы, nginx их не отдаёт.
    # Старый адрес оставляем без изменений, новый — для HTTPS-свойства сайта.
    path(
        'yandex_014a40fa5f742a07.html',
        storefront_views.yandex_verification,
        {'filename': 'yandex_014a40fa5f742a07.html'},
        name='yandex_verification',
    ),
    path(
        'yandex_ed34f7f71cb99534.html',
        storefront_views.yandex_verification,
        {'filename': 'yandex_ed34f7f71cb99534.html'},
        name='yandex_verification_https',
    ),
    # JSON API витрины: каталог, заказы, подписки.
    path('api/', include('storefront.urls')),
    # ── Админка и демо-страницы магазина ────────────────────────────
    path('shop/', include('admin_panel.urls')),  # Интернет-магазин теперь по /shop/
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
