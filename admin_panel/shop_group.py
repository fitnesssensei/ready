"""Отдельная группа «Магазин» в индексе Django-админки.

Django строит индекс по `app_label`, а заказы и подписки витрины живут в
приложении `admin_panel` — вперемешку с книгами, категориями и шаблонами Ozon.
Чтобы «Заказы витрины» и «Подписки» были видны сразу, они вынимаются из группы
`admin_panel` и складываются в синтетическую группу «Магазин».

Новых моделей, приложений и миграций это не требует: меняется только
представление списка (`AdminSite.get_app_list`).
"""

from django.contrib import admin

# Заголовок синтетической группы в индексе админки.
SHOP_SECTION_TITLE = 'Магазин'

# Модели, которые переезжают в «Магазин» (сравнение по object_name).
# RecommendationRule — правило подбора блока «Похожие книги» (строка
# «Рекомендации» в группе «Магазин», см. admin_panel/models.py).
SHOP_MODEL_NAMES = ('Order', 'Subscription', 'OzonBook', 'RecommendationRule')

# Исходный метод сайта: храним ссылку, чтобы обёртка вызывала именно его.
_original_get_app_list = admin.site.get_app_list


def split_shop_models(app_list):
    """Делит `app_list` на группу «Магазин» и остальные группы.

    Возвращает новый список: первой идёт «Магазин», дальше — прежние группы
    в исходном порядке. Если моделей магазина в списке нет (например, у
    пользователя нет на них прав), список возвращается как есть.
    """
    shop_models = []
    remaining_apps = []

    for app in app_list:
        kept_models = []
        for model in app['models']:
            if model.get('object_name') in SHOP_MODEL_NAMES:
                shop_models.append(model)
            else:
                kept_models.append(model)

        # Группу, из которой забрали все модели, в индексе не оставляем.
        if kept_models:
            app_without_shop = dict(app)
            app_without_shop['models'] = kept_models
            remaining_apps.append(app_without_shop)

    if not shop_models:
        return app_list

    shop_section = {
        'name': SHOP_SECTION_TITLE,
        'app_label': 'storefront_shop',
        'app_url': '',
        'has_module_perms': True,
        'models': shop_models,
    }
    return [shop_section] + remaining_apps


def _shop_app_list(request, app_label=None):
    """Обёртка `AdminSite.get_app_list`: добавляет группу «Магазин»."""
    app_list = _original_get_app_list(request, app_label=app_label)
    # При фильтре по приложению (страница конкретного app) не группируем.
    if app_label:
        return app_list
    return split_shop_models(app_list)


def install():
    """Ставит обёртку один раз; повторный вызов ничего не меняет."""
    if admin.site.get_app_list is _shop_app_list:
        return False
    admin.site.get_app_list = _shop_app_list
    return True
