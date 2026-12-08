from django.apps import AppConfig


class StorefrontConfig(AppConfig):
    """Витрина «Горы книг»: JSON API каталога, заказы, подписки, отдача страниц."""

    default_auto_field = 'django.db.models.BigAutoField'
    name = 'storefront'
    verbose_name = 'Витрина «Горы книг»'
