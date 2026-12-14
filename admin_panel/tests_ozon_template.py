"""
Тесты маппинга колонок при экспорте книг в шаблон Ozon (.xlsx).

Проверяем колонку цены в разных версиях шаблона Ozon:
- «Предельная цена без акций, ₽» — шаблоны прошлых лет;
- «Цена, руб.*» — промежуточный вариант;
- «Предельная цена, руб.*» — новый шаблон «Печатная книга» от 28.11.2026
  (из-за этого переименования цена перестала попадать в выгрузку).

Тесты на SimpleTestCase: книга Excel собирается openpyxl во временном файле,
база данных не нужна, сеть не используется.
"""

import os
import tempfile
from decimal import Decimal

from django.test import SimpleTestCase
from openpyxl import Workbook, load_workbook

from admin_panel.models import ManualBook
from admin_panel.views import (
    _fill_ozon_sheet,
    _normalize_ozon_header,
    _ozon_headers_and_mapping,
)

# База публичных ссылок, как её передаёт вьюха экспорта
MEDIA_BASE = 'https://photo.example.ru/media/'

# Строка с названиями колонок в шаблонах Ozon (выше — групповые заголовки)
HEADER_ROW = 2

# Данные в шаблонах Ozon начинаются с 5-й строки
FIRST_DATA_ROW = 5


def _make_template(headers, example_row=None):
    """Собирает минимальный шаблон Ozon с листом «Шаблон».

    headers     — заголовки колонок, начиная с 1-й;
    example_row — {номер_колонки: значение} для строки-примера, как в файлах Ozon.

    Возвращает путь к временному .xlsx; удалять его должен вызывающий тест.
    """
    wb = Workbook()
    ws = wb.active
    ws.title = 'Шаблон'
    for col, header in enumerate(headers, start=1):
        ws.cell(row=HEADER_ROW, column=col).value = header
    if example_row:
        for col, value in example_row.items():
            ws.cell(row=FIRST_DATA_ROW, column=col).value = value
    tmp = tempfile.NamedTemporaryFile(suffix='.xlsx', delete=False)
    tmp.close()
    wb.save(tmp.name)
    return tmp.name


def _book(**kwargs):
    """Несохранённая книга: для проверки маппинга обращений к БД не нужно."""
    defaults = {
        'sku': 'q0007',
        # FK задаём через id: у поля category есть default-функция,
        # которая делает запрос к БД, а в SimpleTestCase это запрещено.
        'category_id': 1,
        'title': 'Тестовая книга',
        'price': Decimal('1234.50'),
        'old_price': Decimal('1500.00'),
        'vat_rate': '20',
        'weight': Decimal('300.00'),
        'photos': ['book_photos/q0007/a.jpg'],
    }
    defaults.update(kwargs)
    return ManualBook(**defaults)


class OzonPriceColumnTests(SimpleTestCase):
    """Цена должна попадать в колонку независимо от формулировки заголовка."""

    def _fill(self, headers, book=None, example_row=None):
        """Заполняет шаблон одной книгой и возвращает лист с данными."""
        path = _make_template(headers, example_row)
        # Временный файл удаляем даже если тест упал
        self.addCleanup(os.unlink, path)
        ws = load_workbook(path)['Шаблон']
        columns, resolved = _ozon_headers_and_mapping(ws, MEDIA_BASE)
        _fill_ozon_sheet(ws, [book or _book()], columns, resolved)
        return ws

    def test_new_template_price_header_is_filled(self):
        """Новый шаблон 28.11.2026: «Предельная цена, руб.*» получает цену книги."""
        ws = self._fill(
            ['№', 'Артикул*', 'Название товара', 'Предельная цена, руб.*']
        )
        self.assertEqual(ws.cell(row=FIRST_DATA_ROW, column=4).value, 1234.5)

    def test_old_long_price_header_still_supported(self):
        """Старый заголовок «Предельная цена без акций, ₽» продолжает работать."""
        ws = self._fill(
            ['№', 'Артикул*', 'Название товара', 'Предельная цена без акций, ₽']
        )
        self.assertEqual(ws.cell(row=FIRST_DATA_ROW, column=4).value, 1234.5)

    def test_short_price_header_still_supported(self):
        """Заголовок «Цена, руб.*» из промежуточных шаблонов тоже поддерживается."""
        ws = self._fill(['№', 'Артикул*', 'Название товара', 'Цена, руб.*'])
        self.assertEqual(ws.cell(row=FIRST_DATA_ROW, column=4).value, 1234.5)

    def test_empty_price_gives_empty_cell(self):
        """Без цены ячейка остаётся пустой строкой, а не падает с ошибкой."""
        ws = self._fill(
            ['№', 'Предельная цена, руб.*'],
            book=_book(price=None),
        )
        self.assertEqual(ws.cell(row=FIRST_DATA_ROW, column=2).value, '')

    def test_new_template_headers_normalize_to_expected_keys(self):
        """Нормализация заголовков нового шаблона даёт ключи из field_mapping."""
        expected = {
            'Предельная цена, руб.*': 'предельная цена',
            'Зачёркнутая цена, руб.': 'зачеркнутая цена',
            'НДС, %*': 'ндс %',
            'Вес в упаковке, г*': 'вес в упаковке г',
            'Ссылка на главное фото*': 'ссылка на главное фото',
        }
        for header, norm in expected.items():
            with self.subTest(header=header):
                self.assertEqual(_normalize_ozon_header(header), norm)


class OzonPhotoLinksTests(SimpleTestCase):
    """Ссылки на фото: главное — одна, дополнительные — через пробел.

    Подсказка в шаблоне Ozon (строка 4, колонка «Ссылки на дополнительные
    фото») требует разделять ссылки пробелом или переносом строки; раньше
    экспорт склеивал их через «, », и доп. фото не распознавались.
    """

    HEADERS = ['№', 'Ссылка на главное фото*', 'Ссылки на дополнительные фото']

    def _fill(self, book):
        """Заполняет шаблон одной книгой и возвращает лист с данными."""
        path = _make_template(self.HEADERS)
        self.addCleanup(os.unlink, path)
        ws = load_workbook(path)['Шаблон']
        columns, resolved = _ozon_headers_and_mapping(ws, MEDIA_BASE)
        _fill_ozon_sheet(ws, [book], columns, resolved)
        return ws

    def test_extra_links_are_space_separated(self):
        """Доп. ссылки разделены пробелом, главное фото — одна ссылка."""
        ws = self._fill(_book(photos=[
            'book_photos/q0007/a.jpg',
            'book_photos/q0007/b.jpg',
            'book_photos/q0007/c.jpg',
        ]))
        self.assertEqual(
            ws.cell(row=FIRST_DATA_ROW, column=2).value,
            MEDIA_BASE + 'book_photos/q0007/a.jpg',
        )
        self.assertEqual(
            ws.cell(row=FIRST_DATA_ROW, column=3).value,
            ' '.join(MEDIA_BASE + f'book_photos/q0007/{name}.jpg' for name in ('b', 'c')),
        )
        # Запятой в ячейке быть не должно — иначе Ozon снова не распарсит ссылки.
        self.assertNotIn(',', ws.cell(row=FIRST_DATA_ROW, column=3).value)

    def test_absolute_urls_kept_and_space_separated(self):
        """Абсолютные ссылки (фото в Object Storage) не префиксуются media."""
        cloud = [
            'https://storage.yandexcloud.net/bucket/book_photos/id-729901/aaa.jpg',
            'https://storage.yandexcloud.net/bucket/book_photos/id-729901/bbb.jpg',
        ]
        ws = self._fill(_book(photos=cloud))
        self.assertEqual(ws.cell(row=FIRST_DATA_ROW, column=2).value, cloud[0])
        self.assertEqual(ws.cell(row=FIRST_DATA_ROW, column=3).value, cloud[1])

    def test_single_photo_leaves_extra_column_empty(self):
        """Одно фото — колонка доп. ссылок пустая (а не пустая ссылка)."""
        ws = self._fill(_book(photos=['book_photos/q0007/a.jpg']))
        self.assertEqual(ws.cell(row=FIRST_DATA_ROW, column=3).value, '')

