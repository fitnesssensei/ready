"""Маршруты JSON API витрины (подключаются в shop_admin/urls.py как /api/)."""

from django.urls import path

from . import api

app_name = 'storefront'

urlpatterns = [
    path('books/', api.books, name='books'),
    path('books/<int:pk>/', api.book_detail, name='book'),
    path('categories/', api.categories, name='categories'),
    path('authors/', api.authors, name='authors'),
    path('conditions/', api.conditions, name='conditions'),
    path('orders/', api.create_order, name='orders'),
    # 5Post: публичная конфигурация виджета и запасной список точек
    path('delivery/fivepost/config/', api.fivepost_config, name='fivepost_config'),
    path('delivery/fivepost/points/', api.fivepost_points, name='fivepost_points'),
    path('subscribe/', api.subscribe, name='subscribe'),
]
