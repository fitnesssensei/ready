"""Маршруты JSON API витрины (подключаются в shop_admin/urls.py как /api/)."""

from django.urls import path

from . import api

app_name = 'storefront'

urlpatterns = [
    path('books/', api.books, name='books'),
    # Рекомендации: похожие книги для карточки и для корзины (набор id).
    # Литеральный маршрут корзины — выше books/<int:pk>/, чтобы не зависеть
    # от того, что «recommendations» не число
    path('books/recommendations/', api.cart_recommendations, name='cart_recommendations'),
    path('books/<int:pk>/recommendations/', api.book_recommendations, name='book_recommendations'),
    path('books/<int:pk>/', api.book_detail, name='book'),
    path('categories/', api.categories, name='categories'),
    path('authors/', api.authors, name='authors'),
    path('conditions/', api.conditions, name='conditions'),
    # Брони книг из корзин: GET — активные брони, POST — занять на 1 час,
    # DELETE — снять свою. Не кэшируются (Varnish pass: /api/reservations/)
    path('reservations/', api.reservations, name='reservations'),
    path('reservations/<int:book_id>/', api.release_reservation, name='reservation'),
    path('orders/', api.create_order, name='orders'),
    # 5Post: публичная конфигурация виджета и запасной список точек
    path('delivery/fivepost/config/', api.fivepost_config, name='fivepost_config'),
    path('delivery/fivepost/points/', api.fivepost_points, name='fivepost_points'),
    path('subscribe/', api.subscribe, name='subscribe'),
]
