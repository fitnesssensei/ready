"""Тесты импортёра Ozon (`admin_panel.ozon_import`) — без сети и без реального файла.

Фикстура — 7 записей, повторяющих крайние случаи books.json: два ISBN через
запятую, мусорный ISBN `'0'`, неизвестный язык, «Антикварная книга», категория
издательства, одинаковые ISBN у двух книг (дедупликации нет).
"""

import json
import os
import tempfile

from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase

from admin_panel import constants
from admin_panel.models import Book
from admin_panel.ozon_import import (
    GENRE_BY_CATEGORY,
    import_rows,
    load_rows,
    map_row,
    split_isbn,
)


def row(**overrides):
    """Запись books.json с типичными значениями; поля переопределяются по вкусу."""
    base = {
        'category': 'Проза',
        'author': 'Лифшиц Галина',
        'title': '10 шагов к 100%-й женственности',
        'publisher': 'Центрполиграф',
        'binding': 'Мягкая обложка',
        'pages': '160',
        'year': '2010',
        'length': None,
        'width': None,
        'height': None,
        'weight': None,
        'isbn': '978-5-9524-4811-7',
        'language': 'Русский',
        'annotation': 'Аннотация',
        'price': '489.00',
        'description': 'Описание',
        'author_oblozh': 'Лифшиц Галина',
        'illustrator': '',
        'translator': '',
        'paper_type': 'Газетная',
        'condition': 'Хорошая',
        'age_restrictions': '16+',
        'series': 'Серия',
        'book_type': 'Букинистика',
    }
    base.update(overrides)
    return base


FIXTURE = [
    row(),
    row(title='Две ISBN', isbn='978-5-699-1, 978-5-699-2'),
    row(title='Мусорный ISBN', isbn='0'),
    row(title='Неизвестный язык', isbn='978-5-111-1', language='Эсперанто'),
    row(title='Антикварная книга', isbn='978-5-222-2', book_type='Антикварная книга'),
    row(title='Издательство вместо категории', isbn='978-5-333-3', category='АСТ'),
    row(title='Дубль ISBN', isbn='978-5-9524-4811-7'),
]


class SplitIsbnTests(SimpleTestCase):
    """ISBN из файла: две части через запятую и мусорные значения."""

    def test_two_isbn_split(self):
        self.assertEqual(
            split_isbn('978-5-9524-4811-7, 978-5-9524-4812-4'),
            ('978-5-9524-4811-7', '978-5-9524-4812-4'),
        )

    def test_single_isbn(self):
        self.assertEqual(split_isbn('978-5-9524-4811-7'), ('978-5-9524-4811-7', None))

    def test_junk_is_kept_as_is(self):
        self.assertEqual(split_isbn('0'), ('0', None))

    def test_empty(self):
        self.assertEqual(split_isbn(None), (None, None))
        self.assertEqual(split_isbn('   '), (None, None))


class MapRowTests(SimpleTestCase):
    """Ярлыки → коды модели, числа и особые решения плана."""

    def test_labels_mapped_to_codes(self):
        kwargs, problems = map_row(row())

        self.assertEqual(kwargs['cover_type'], 'soft')
        self.assertEqual(kwargs['paper_type'], 'newsprint')
        self.assertEqual(kwargs['condition'], 'good')
        self.assertEqual(kwargs['book_type'], 'bookinist')
        self.assertEqual(kwargs['language'], 'russian')
        self.assertEqual(kwargs['genre'], 'prose')
        self.assertEqual(kwargs['source'], constants.SOURCE_OZON)
        self.assertEqual(problems, {})

    def test_ozon_book_is_published_to_storefront(self):
        """Книга из Ozon сразу идёт на витрину: is_published=True в kwargs."""
        kwargs, _ = map_row(row())

        self.assertTrue(kwargs['is_published'])

    def test_numbers_parsed(self):
        kwargs, _ = map_row(row(pages='160', year='2010', price='489.00', weight='320'))

        self.assertEqual(kwargs['pages'], 160)
        self.assertEqual(kwargs['publication_year'], 2010)
        self.assertEqual(str(kwargs['price']), '489.00')
        self.assertEqual(str(kwargs['weight']), '320')

    def test_dimensions_parsed(self):
        kwargs, _ = map_row(row(length='205', width='125', height='5'))

        self.assertEqual(str(kwargs['length']), '205')
        self.assertEqual(str(kwargs['width']), '125')
        self.assertEqual(str(kwargs['height']), '5')

    def test_empty_dimensions_become_none(self):
        kwargs, _ = map_row(row(length='', width=None, height='   '))

        self.assertEqual(
            (kwargs['length'], kwargs['width'], kwargs['height']),
            (None, None, None),
        )

    def test_illustrator_and_translator_mapped(self):
        kwargs, problems = map_row(row(illustrator='Бабкин О.', translator='Богдановский А.'))

        self.assertEqual(kwargs['illustrator'], 'Бабкин О.')
        self.assertEqual(kwargs['translator'], 'Богдановский А.')
        self.assertEqual(problems, {})

    def test_empty_people_become_none(self):
        # Пустая строка в файле — это отсутствие значения, а не пустое имя.
        kwargs, _ = map_row(row(illustrator='', translator='   '))

        self.assertIsNone(kwargs['illustrator'])
        self.assertIsNone(kwargs['translator'])

    def test_two_isbn_go_to_both_fields(self):
        kwargs, _ = map_row(row(isbn='978-5-699-1, 978-5-699-2'))

        self.assertEqual(kwargs['isbn'], '978-5-699-1')
        self.assertEqual(kwargs['isbn_2'], '978-5-699-2')

    def test_isbn_digits_computed(self):
        kwargs, _ = map_row(row(isbn='978-5-9524-4811-7'))

        self.assertEqual(kwargs['isbn_digits'], '9785952448117')

    def test_unknown_language_becomes_other(self):
        kwargs, problems = map_row(row(language='Эсперанто'))

        self.assertEqual(kwargs['language'], 'other')
        self.assertEqual(problems['language'], 'Эсперанто')

    def test_ozon_extra_languages_mapped(self):
        # Четыре ярлыка из books.json добавили в справочник 08.12.2026.
        for label, code in [
            ('Старорусский', 'old_russian'),
            ('Венгерский', 'hungarian'),
            ('Румынский', 'romanian'),
            ('Чешский', 'czech'),
        ]:
            with self.subTest(label=label):
                kwargs, problems = map_row(row(language=label))

                self.assertEqual(kwargs['language'], code)
                self.assertEqual(problems, {})

    def test_empty_language_stays_empty(self):
        kwargs, problems = map_row(row(language=''))

        self.assertEqual(kwargs['language'], '')
        self.assertNotIn('language', problems)

    def test_antique_book_type_is_empty(self):
        kwargs, problems = map_row(row(book_type='Антикварная книга'))

        self.assertEqual(kwargs['book_type'], '')
        self.assertNotIn('book_type', problems)

    def test_publisher_in_category_gives_empty_genre(self):
        kwargs, problems = map_row(row(category='АСТ'))

        # Издательство в поле категории — ожидаемая пустота, в отчёт не идёт.
        self.assertEqual(kwargs['genre'], '')
        self.assertEqual(problems, {})

    def test_unknown_age_restrictions_reported(self):
        kwargs, problems = map_row(row(age_restrictions='21+'))

        self.assertEqual(kwargs['age_restrictions'], '')
        self.assertEqual(problems['age_restrictions'], '21+')

    def test_description_falls_back_to_annotation(self):
        kwargs, _ = map_row(row(description='', annotation='Только аннотация'))

        self.assertEqual(kwargs['description'], 'Только аннотация')

    def test_sku_is_mapped(self):
        kwargs, problems = map_row(row(sku='11196'))

        self.assertEqual(kwargs['sku'], '11196')
        self.assertEqual(problems, {})

    def test_empty_or_missing_sku_becomes_none(self):
        # Поле unique: пустая строка у многих записей стала бы конфликтом в БД.
        self.assertIsNone(map_row(row(sku=''))[0]['sku'])
        self.assertIsNone(map_row(row(sku='   '))[0]['sku'])
        self.assertIsNone(map_row(row())[0]['sku'])

    def test_title_cleaned_from_author(self):
        # В books.json название склеено с автором: «Название | Автор».
        # Автор уже есть в отдельном поле — в названии он лишний.
        kwargs, _ = map_row(row(
            title='Анна Каренина | Толстой Лев Николаевич',
            author='Толстой Лев Николаевич',
        ))

        self.assertEqual(kwargs['title'], 'Анна Каренина')
        self.assertEqual(kwargs['author'], 'Толстой Лев Николаевич')

    def test_title_cleaned_from_author_and_mark(self):
        # У части книг третий сегмент — метка «Книга б/у»: снимаем и её.
        kwargs, _ = map_row(row(
            title='Война и мир | Толстой Лев Николаевич | Книга б/у',
            author='Толстой Лев Николаевич',
        ))

        self.assertEqual(kwargs['title'], 'Война и мир')

    def test_plain_title_is_kept(self):
        kwargs, _ = map_row(row(title='10 шагов к 100%-й женственности'))

        self.assertEqual(kwargs['title'], '10 шагов к 100%-й женственности')

    def test_unknown_pipe_segment_is_kept(self):
        # Сегмент, не совпавший с автором и не метка, — часть названия.
        kwargs, _ = map_row(row(
            title='Сборник | Часть 1 | Другой Автор',
            author='Иванов Иван',
        ))

        self.assertEqual(kwargs['title'], 'Сборник | Часть 1 | Другой Автор')


# Все 25 колонок выгрузки Ozon. Появится новая — упадёт тест ниже, значит,
# колонку надо разобрать в map_row и добавить в фикстуру `row()`.
FILE_COLUMNS = {
    'sku', 'category', 'author', 'title', 'publisher', 'binding', 'pages', 'year',
    'length', 'width', 'height', 'weight', 'isbn', 'language', 'annotation', 'price',
    'description', 'author_oblozh', 'illustrator', 'translator', 'paper_type',
    'condition', 'age_restrictions', 'series', 'book_type',
}


class FileColumnsTests(SimpleTestCase):
    """Ни одна колонка выгрузки не теряется по дороге в модель."""

    def test_fixture_covers_file_columns(self):
        # `sku` в фикстуре нет намеренно: его отсутствие — отдельный случай
        # (поле unique, пустое значение пишем как None).
        self.assertEqual(set(row()) | {'sku'}, FILE_COLUMNS)

    def test_every_file_column_reaches_book_kwargs(self):
        kwargs, problems = map_row(row())

        self.assertEqual(problems, {})
        # Колонки, которые в модели называются иначе.
        renamed = {'category': 'genre', 'year': 'publication_year', 'binding': 'cover_type'}
        # annotation дублирует description и берётся только при пустом description.
        skipped = {'annotation'}
        missing = sorted(
            column for column in FILE_COLUMNS - skipped
            if renamed.get(column, column) not in kwargs
        )
        self.assertEqual(missing, [])

    def test_kwargs_are_book_fields(self):
        kwargs, _ = map_row(row())

        model_fields = {field.name for field in Book._meta.concrete_fields}
        self.assertEqual(sorted(set(kwargs) - model_fields), [])


class ImportRowsTests(TestCase):
    """Запись в БД: dry-run, --limit, повторный прогон, дубли ISBN."""

    def test_full_run_saves_dims_and_people(self):
        import_rows([
            row(
                title='С размерами', length='200', width='125', height='10',
                weight='105', illustrator='Бабкин О.', translator='Богдановский А.',
            ),
            row(title='Без размеров', isbn='978-5-699-3'),
        ])

        book = Book.objects.get(title='С размерами')
        self.assertEqual((book.length, book.width, book.height), (200, 125, 10))
        self.assertEqual(book.weight, 105)
        self.assertEqual(book.illustrator, 'Бабкин О.')
        self.assertEqual(book.translator, 'Богдановский А.')

        empty = Book.objects.get(title='Без размеров')
        self.assertIsNone(empty.length)
        self.assertIsNone(empty.illustrator)
        self.assertIsNone(empty.translator)

    def test_dry_run_creates_nothing(self):
        stats = import_rows(FIXTURE, dry_run=True)

        self.assertEqual(Book.objects.count(), 0)
        self.assertEqual(stats['prepared'], len(FIXTURE))
        self.assertEqual(stats['created'], 0)
        self.assertEqual(len(stats['sample']), 3)
        self.assertTrue(stats['dry_run'])

    def test_limit_takes_first_rows_only(self):
        stats = import_rows(FIXTURE, limit=2)

        self.assertEqual(stats['created'], 2)
        self.assertEqual(Book.objects.filter(source=constants.SOURCE_OZON).count(), 2)
        self.assertEqual(stats['total_in_file'], len(FIXTURE))

    def test_full_run_fills_ozon_source(self):
        stats = import_rows(FIXTURE)

        self.assertEqual(stats['created'], len(FIXTURE))
        self.assertEqual(Book.objects.filter(source=constants.SOURCE_OZON).count(), len(FIXTURE))
        book = Book.objects.get(title='Две ISBN')
        self.assertEqual(book.isbn, '978-5-699-1')
        self.assertEqual(book.isbn_2, '978-5-699-2')
        self.assertEqual(book.stock, 1)
        self.assertIsNone(book.created_by)

    def test_duplicate_isbn_creates_both_books(self):
        import_rows(FIXTURE)

        self.assertEqual(Book.objects.filter(isbn='978-5-9524-4811-7').count(), 2)

    def test_sku_is_saved_to_book(self):
        stats = import_rows([
            row(sku='8008'),
            row(title='Вторая', sku='11196'),
            row(title='Без артикула', sku=''),
        ])

        self.assertEqual(stats['created'], 3)
        self.assertEqual(
            sorted(Book.objects.exclude(sku__isnull=True).values_list('sku', flat=True)),
            ['11196', '8008'],
        )
        self.assertIsNone(Book.objects.get(title='Без артикула').sku)

    def test_second_run_without_force_is_refused(self):
        import_rows(FIXTURE)

        with self.assertRaises(CommandError):
            import_rows(FIXTURE)

        self.assertEqual(Book.objects.count(), len(FIXTURE))

    def test_force_allows_second_run(self):
        import_rows(FIXTURE)
        stats = import_rows(FIXTURE, force=True)

        self.assertEqual(stats['created'], len(FIXTURE))
        self.assertEqual(Book.objects.count(), len(FIXTURE) * 2)

    def test_dry_run_ignores_existing_books(self):
        import_rows(FIXTURE)

        stats = import_rows(FIXTURE, dry_run=True)

        self.assertEqual(stats['existing_before'], len(FIXTURE))
        self.assertEqual(stats['created'], 0)
        self.assertEqual(Book.objects.count(), len(FIXTURE))

    def test_problems_aggregated_by_field(self):
        rows = [row(language='Эсперанто'), row(language='Эсперанто'), row(category='Космос')]

        stats = import_rows(rows, dry_run=True)

        self.assertEqual(stats['problems']['language'], {'Эсперанто': 2})
        self.assertEqual(stats['problems']['category'], {'Космос': 1})


class LoadRowsTests(SimpleTestCase):
    """Чтение выгрузки: список записей и защита от неверного формата."""

    def _write(self, payload):
        handle, path = tempfile.mkstemp(suffix='.json')
        with os.fdopen(handle, 'w', encoding='utf-8') as target:
            json.dump(payload, target, ensure_ascii=False)
        self.addCleanup(os.remove, path)
        return path

    def test_list_is_loaded(self):
        path = self._write(FIXTURE[:2])

        self.assertEqual(len(load_rows(path)), 2)

    def test_dict_payload_is_refused(self):
        path = self._write({'rows': []})

        with self.assertRaises(CommandError):
            load_rows(path)


class GenreMapTests(SimpleTestCase):
    """Карта жанров: все коды — из справочника модели, категории файла покрыты."""

    def test_all_codes_exist_in_constants(self):
        genre_codes = {code for code, _ in constants.GENRE}

        unknown = {code for code in GENRE_BY_CATEGORY.values() if code} - genre_codes

        self.assertEqual(unknown, set())

    def test_file_categories_covered(self):
        """48 значений из books.json — все есть в карте (иначе уйдут в отчёт)."""
        self.assertEqual(len(GENRE_BY_CATEGORY), 48)

        kwargs, problems = map_row(row(category='Проза'))
        self.assertEqual(kwargs['genre'], 'prose')
        self.assertNotIn('category', problems)

