"""Тесты отчёта покрытия размерами/весом (report_book_dims.py).

Тесты без сети, без БД и без случайности: все фикстуры — синтетические
временные файлы. Проверяется главное обещание скрипта: books.json он
только читает.

Запуск (из корня проекта):
    python FFFFAILSSSS/tests_book_dims.py -v
    python -m unittest FFFFAILSSSS.tests_book_dims -v
"""

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

# Тест лежит рядом со скриптом в FFFFAILSSSS/: добавляем свою папку в sys.path,
# чтобы `python -m unittest FFFFAILSSSS.tests_book_dims` работал из корня.
ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import report_book_dims as report  # noqa: E402

SCRIPT = ROOT / 'report_book_dims.py'


def digest(path):
    """Хеш файла — чтобы убедиться, что скрипт его не переписал."""
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class IsbnTests(unittest.TestCase):
    """Разбор ISBN и пересчёт ISBN-10 → ISBN-13."""

    def test_digits_only(self):
        # Дефисы и пробелы отбрасываются, остаются цифры.
        self.assertEqual(report.isbn_digits('978-5-9524-4811-7'), '9785952448117')
        self.assertEqual(report.isbn_digits(None), '')
        self.assertEqual(report.isbn_digits(''), '')

    def test_isbn10_to_13(self):
        # 5-220-00222-8 → 9785220002225 (контрольный символ пересчитан).
        self.assertEqual(report.isbn10_to_13('5220002228'), '9785220002225')

    def test_isbn10_to_13_rejects_13(self):
        # Для 13-значного номера пересчёт не нужен.
        self.assertIsNone(report.isbn10_to_13('9785220002225'))

    def test_keys_for_isbn10(self):
        # Для ISBN-10 ключей два: сам номер и пересчитанный ISBN-13.
        self.assertEqual(
            report.isbn_keys('5-220-00222-8'),
            ['5220002228', '9785220002225'],
        )

    def test_keys_for_isbn13_and_empty(self):
        self.assertEqual(report.isbn_keys('978-5-9524-4811-7'), ['9785952448117'])
        self.assertEqual(report.isbn_keys(None), [])
        self.assertEqual(report.isbn_keys('б/н'), [])


class ParseTests(unittest.TestCase):
    """Разбор формата, толщины и веса из каталогов."""

    def test_parse_format_ast(self):
        # Каталог АСТ: «ширина, длина» → отдаём (длина, ширина).
        self.assertEqual(report.parse_format('135, 208'), (208, 135))

    def test_parse_format_sexmo(self):
        self.assertEqual(report.parse_format('125x165 мм'), (165, 125))

    def test_parse_format_broken(self):
        self.assertEqual(report.parse_format('abc'), (None, None))
        self.assertEqual(report.parse_format(None), (None, None))
        self.assertEqual(report.parse_format('0, 200'), (None, None))

    def test_parse_thickness(self):
        self.assertEqual(report.parse_thickness_mm('20 мм'), 20)
        self.assertIsNone(report.parse_thickness_mm(''))
        self.assertIsNone(report.parse_thickness_mm('0 мм'))

    def test_parse_weight_kg_to_grams(self):
        # В каталоге АСТ вес в килограммах — переводим в граммы.
        self.assertEqual(report.parse_weight_grams('0.302'), 302)
        self.assertEqual(report.parse_weight_grams('1.5'), 1500)
        # Значения от 10 уже граммы — не умножаем.
        self.assertEqual(report.parse_weight_grams('320'), 320)
        self.assertIsNone(report.parse_weight_grams(None))

    def test_format_dimensions(self):
        self.assertEqual(report.format_dimensions(208, 135, 20), '208X135X20')
        self.assertEqual(report.format_dimensions(208, 135, None), '208X135')
        # Без длины и ширины размер не собирается.
        self.assertEqual(report.format_dimensions(None, 135, 20), '')


class IndexTests(unittest.TestCase):
    """Индексы каталогов по ISBN."""

    def test_ast_index_merges_duplicates(self):
        # Один ISBN в двух записях: формат в одной, вес в другой — берём оба.
        rows = [
            {'isbn': '978-5-17-000000-1', 'format': '135, 208', 'weight': ''},
            {'isbn': '9785170000001', 'format': '', 'weight': '0.302'},
            {'isbn': '', 'format': '100, 200', 'weight': '0.5'},
        ]
        index = report.build_ast_index(rows)
        self.assertEqual(len(index), 1)
        entry = index['9785170000001']
        self.assertEqual((entry['length'], entry['width'], entry['weight']), (208, 135, 302))

    def test_ast_index_skips_rows_without_data(self):
        index = report.build_ast_index([{'isbn': '9785170000002', 'format': '', 'weight': ''}])
        self.assertEqual(index, {})

    def test_sexmo_index_streams_and_filters(self):
        # Файл пишем в том же форматированном виде, что и боевой Sexmo_books.json.
        payload = [
            {'title': 'Книга 1', 'isbn': '978-5-04-112541-7', 'thickness': '18 мм', 'format': '115x180 мм'},
            {'title': 'Книга 2', 'isbn': '978-5-04-999999-9', 'thickness': '20 мм', 'format': '125x165 мм'},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'sexmo.json'
            path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
            index = report.scan_sexmo_index(path, wanted={'9785041125417'})
        # Фильтр wanted отбросил вторую книгу.
        self.assertEqual(list(index.keys()), ['9785041125417'])
        entry = index['9785041125417']
        self.assertEqual((entry['length'], entry['width'], entry['thickness']), (180, 115, 18))


class ProposeTests(unittest.TestCase):
    """Что скрипт предложил бы конкретной книге."""

    def setUp(self):
        self.ast = {'9785170000001': {'length': 208, 'width': 135, 'weight': 302}}
        self.sexmo = {'9785041125417': {'length': 180, 'width': 115, 'thickness': 18}}

    def test_ast_pairs_without_thickness(self):
        book = {'isbn': '978-5-17-000000-1', 'dimensions': None, 'weight': None}
        item = report.propose(book, self.ast, self.sexmo)
        self.assertEqual(item['dimensions'], '208X135')
        self.assertEqual(item['dimensions_source'], 'ast')
        self.assertEqual(item['weight'], '302')

    def test_sexmo_gives_full_triple(self):
        book = {'isbn': '978-5-04-112541-7', 'dimensions': '', 'weight': ''}
        item = report.propose(book, self.ast, self.sexmo)
        self.assertEqual(item['dimensions'], '180X115X18')
        self.assertEqual(item['dimensions_source'], 'sexmo')

    def test_existing_values_are_not_overwritten(self):
        book = {'isbn': '978-5-04-112541-7', 'dimensions': '169X119X20', 'weight': '320'}
        item = report.propose(book, self.ast, self.sexmo)
        self.assertEqual(item['dimensions'], '')
        self.assertEqual(item['weight'], '')

    def test_isbn10_book_found_by_isbn13(self):
        # ISBN-10 из books.json ищется в каталоге по пересчитанному ISBN-13.
        ast = {'9785220002225': {'length': 170, 'width': 120, 'weight': 200}}
        book = {'isbn': '5-220-00222-8', 'dimensions': None, 'weight': None}
        item = report.propose(book, ast, {})
        self.assertEqual(item['dimensions'], '170X120')
        self.assertEqual(item['weight'], '200')

    def test_no_match(self):
        book = {'isbn': '978-5-00000-000-0', 'dimensions': None, 'weight': None}
        item = report.propose(book, self.ast, self.sexmo)
        self.assertFalse(item['matched'])
        self.assertEqual((item['dimensions'], item['weight']), ('', ''))


class ReportTests(unittest.TestCase):
    """Сводные счётчики отчёта."""

    def test_counters(self):
        books = [
            # Ничего не найдётся: книга без ISBN.
            {'isbn': None, 'publisher': 'АСТ', 'dimensions': None, 'weight': None},
            # Найдётся пара размеров и вес из АСТ.
            {'isbn': '978-5-17-000000-1', 'publisher': 'АСТ', 'dimensions': None, 'weight': None},
            # Полная тройка из Эксмо.
            {'isbn': '978-5-04-112541-7', 'publisher': 'Эксмо', 'dimensions': None, 'weight': None},
            # Уже заполнено — не считаем в «получит».
            {'isbn': '978-5-17-000000-1', 'publisher': 'АСТ', 'dimensions': '200X130X20', 'weight': '300'},
        ]
        ast = {'9785170000001': {'length': 208, 'width': 135, 'weight': 302}}
        sexmo = {'9785041125417': {'length': 180, 'width': 115, 'thickness': 18}}
        stats = report.build_report(books, ast, sexmo, examples=5)['stats']

        self.assertEqual(stats['total'], 4)
        self.assertEqual(stats['has_isbn'], 3)
        self.assertEqual(stats['no_isbn'], 1)
        self.assertEqual(stats['already_dimensions'], 1)
        self.assertEqual(stats['already_weight'], 1)
        self.assertEqual(stats['already_nothing'], 3)
        self.assertEqual(stats['get_dimensions_full'], 1)
        self.assertEqual(stats['get_dimensions_pair'], 1)
        # Вес предлагается только книге №2: у первой нет ISBN, у последней вес уже есть.
        self.assertEqual(stats['get_weight'], 1)
        self.assertEqual(stats['get_nothing'], 1)
        self.assertEqual(stats['by_source'], {'ast': 1, 'sexmo': 1})

    def test_examples_limited(self):
        books = [{'isbn': '978-5-17-000000-1', 'publisher': 'АСТ'}] * 3
        ast = {'9785170000001': {'length': 208, 'width': 135, 'weight': 302}}
        report_data = report.build_report(books, ast, {}, examples=2)
        self.assertEqual(len(report_data['examples']), 2)


class CliTests(unittest.TestCase):
    """Скрипт из командной строки: отчёт печатается, books.json не меняется."""

    def test_books_json_untouched(self):
        books = [
            {'sku': '1', 'isbn': '978-5-17-000000-1', 'title': 'Книга', 'publisher': 'АСТ',
             'dimensions': None, 'weight': None},
        ]
        ast = [{'isbn': '9785170000001', 'format': '135, 208', 'weight': '0.302'}]
        sexmo = [{'title': 'Книга', 'isbn': '978-5-04-112541-7', 'thickness': '18 мм', 'format': '115x180 мм'}]
        with tempfile.TemporaryDirectory() as tmp:
            books_path = Path(tmp) / 'books.json'
            ast_path = Path(tmp) / 'ast.json'
            sexmo_path = Path(tmp) / 'sexmo.json'
            books_path.write_text(json.dumps(books, ensure_ascii=False, indent=2), encoding='utf-8')
            ast_path.write_text(json.dumps(ast, ensure_ascii=False), encoding='utf-8')
            sexmo_path.write_text(json.dumps(sexmo, ensure_ascii=False, indent=2), encoding='utf-8')
            before = digest(books_path)

            result = subprocess.run(
                [sys.executable, str(SCRIPT), '--books', str(books_path), '--ast', str(ast_path),
                 '--sexmo', str(sexmo_path), '--examples', '3'],
                capture_output=True, text=True, cwd=str(ROOT), timeout=120,
            )
            after = digest(books_path)

        self.assertEqual(result.returncode, 0, result.stderr)
        # Главное обещание скрипта: файл выгрузки остался байт-в-байт.
        self.assertEqual(before, after)
        self.assertIn('books.json не изменялся', result.stdout)
        self.assertIn('208X135', result.stdout)


if __name__ == '__main__':
    unittest.main()
