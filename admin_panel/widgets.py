import json
from django import forms
from django.template.loader import render_to_string
from django.utils.safestring import mark_safe

from .constants import MAX_BOOK_PHOTOS
from .storage_s3 import resolve_photo_url


class TagInputWidget(forms.TextInput):
    """
    Виджет для ввода нескольких значений в поле CharField.
    Отображает теги (plip-элементы) с возможностью добавления/удаления.
    Значения хранятся через разделитель "; " (точка с запятой + пробел).

    Поддерживает:
    - Аutocomplete через search_field_view
    - Клавиатурную навигацию (Enter, Backspace, стрелки)
    - Мобильные устройства
    - Удаление тегов по X или Backspace
    """

    class Media:
        css = {
            'all': ('admin_panel/css/tag_input.css',)
        }
        js = ('admin_panel/js/tag_input.js',)

    def __init__(self, attrs=None):
        default_attrs = {
            'class': 'vTagInput',
            'data-delimiter': '; ',
            'placeholder': 'Введите значение и нажмите Enter',
        }
        if attrs:
            default_attrs.update(attrs)
        super().__init__(default_attrs)


class MultipleImageWidget(forms.Widget):
    """
    Виджет для загрузки нескольких фотографий к книге.
    Отвечает ТОЛЬКО за чтение данных из формы.
    Сохранение файлов на диск — исключительно в BookAdmin.save_model().
    """
    template_name = 'admin_panel/multiple_image_widget.html'

    def __init__(self, attrs=None):
        default_attrs = {'class': 'multiple-image-widget'}
        if attrs:
            default_attrs.update(attrs)
        super().__init__(default_attrs)

    def render(self, name, value, attrs=None, renderer=None):
        if value is None:
            value = []
        elif isinstance(value, str):
            try:
                value = json.loads(value)
            except (json.JSONDecodeError, TypeError):
                value = []

        context = {
            'name': name,
            # photo_items — пары «сырой путь + полный URL»: путь хранится в JSONField,
            # а URL может быть и ссылкой на облако, и локальным /media/...
            'photo_items': [
                {'path': photo, 'url': resolve_photo_url(photo)} for photo in value
            ],
            'photos': value,
            'photos_json': json.dumps(value),
            # Лимит берём из constants: шаблон и его JS не дублируют число.
            'max_photos': MAX_BOOK_PHOTOS,
            'widget': self,
        }
        return mark_safe(render_to_string(self.template_name, context))

    def value_from_datadict(self, data, files, name):
        """
        Django's JSONField.to_python() вызывает json.loads() на значении,
        которое возвращает виджет. Поэтому возвращаем JSON-СТРОКУ, не список.
        """
        raw = data.get(f'{name}_existing', '[]')

        # Если уже список — сериализуем обратно в строку
        if isinstance(raw, list):
            return json.dumps(raw)

        # Проверяем что это валидный JSON-список, и возвращаем строку как есть
        try:
            parsed = json.loads(raw)
            if not isinstance(parsed, list):
                return '[]'
            return raw  # возвращаем строку, не parsed список
        except (json.JSONDecodeError, TypeError):
            return '[]'

    def format_value(self, value):
        if value is None:
            return []
        elif isinstance(value, str):
            try:
                return json.loads(value)
            except (json.JSONDecodeError, TypeError):
                return []
        elif isinstance(value, list):
            return value
        return []