"""Тесты привязки фото из `shops/` к книгам Ozon — без сети и без облака.

Облако мокается (`admin_panel.ozon_photos.storage_s3.upload_book_photo`),
файлы выгрузки строятся во временной папке.
"""

import json
import os
import tempfile
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase

from admin_panel import storage_s3
from admin_panel.constants import MAX_BOOK_PHOTOS, SOURCE_OZON
from admin_panel.models import Book
from admin_panel.ozon_photos import attach_photos, scan_shops

BOOK_TITLE = '10 шагов к 100%-й женственности | Лифшиц Галина'


def make_book_folder(root, shop, folder, name, photos=2, with_info=True, seller_sku=None):
    """Собирает папку книги так, как её кладёт парсер магазинов."""
    book_dir = Path(root) / shop / folder
    book_dir.mkdir(parents=True)
    if with_info:
        info = {'name': name, 'sku': '1'}
        # В info.json «sku» — это Ozon SKU (артикул карточки), а Book.sku —
        # это «артикул_продавца»; второе и передаём, когда нужен матч по sku.
        if seller_sku is not None:
            info['артикул_продавца'] = seller_sku
        (book_dir / 'info.json').write_text(
            json.dumps(info, ensure_ascii=False), encoding='utf-8',
        )
    for index in range(1, photos + 1):
        (book_dir / f'{index:02d}.jpg').write_bytes(b'jpeg')
    return book_dir


class ScanShopsTests(SimpleTestCase):
    """Обход выгрузки: сортировка фото и устойчивость к неполным папкам."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = self._tmp.name

    def test_finds_books_with_photos(self):
        make_book_folder(self.root, 'ShopA', 'book-one', BOOK_TITLE, photos=3)
        make_book_folder(self.root, 'ShopA', 'book-two', 'Другая книга', photos=1)

        entries = scan_shops(self.root)

        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0]['name'], BOOK_TITLE)
        self.assertEqual(entries[0]['shop'], 'ShopA')
        self.assertEqual(
            [os.path.basename(path) for path in entries[0]['photos']],
            ['01.jpg', '02.jpg', '03.jpg'],
        )

    def test_seller_sku_read_from_info(self):
        """`артикул_продавца` из info.json попадает в entry['sku'] (= Book.sku)."""
        make_book_folder(self.root, 'ShopA', 'book', BOOK_TITLE, seller_sku='11397')

        entries = scan_shops(self.root)

        self.assertEqual(entries[0]['sku'], '11397')

    def test_seller_sku_empty_when_missing(self):
        """Старые папки без `артикул_продавца` — пустая строка, а не падение."""
        make_book_folder(self.root, 'ShopA', 'book', BOOK_TITLE)

        entries = scan_shops(self.root)

        self.assertEqual(entries[0]['sku'], '')

    def test_folder_without_info_is_skipped(self):
        make_book_folder(self.root, 'ShopA', 'broken', BOOK_TITLE, with_info=False)

        self.assertEqual(scan_shops(self.root), [])

    def test_folder_without_photos_is_skipped(self):
        make_book_folder(self.root, 'ShopA', 'empty', BOOK_TITLE, photos=0)

        self.assertEqual(scan_shops(self.root), [])

    def test_photos_capped_by_admin_limit(self):
        make_book_folder(self.root, 'ShopA', 'many', BOOK_TITLE, photos=MAX_BOOK_PHOTOS + 5)

        entries = scan_shops(self.root)

        self.assertEqual(len(entries[0]['photos']), MAX_BOOK_PHOTOS)

    def test_missing_root_returns_empty(self):
        self.assertEqual(scan_shops(Path(self.root) / 'нет-такой'), [])

    def test_macos_apple_double_files_ignored(self):
        """`._01.jpg` из архива macOS — служебный файл, а не фото (баг на проде 12.12)."""
        book_dir = make_book_folder(self.root, 'ShopA', 'book', BOOK_TITLE, photos=2)
        (book_dir / '._01.jpg').write_bytes(b'\x00\x05\x16\x07junk')
        (book_dir / '._02.jpg').write_bytes(b'\x00\x05\x16\x07junk')

        entries = scan_shops(self.root)

        self.assertEqual(
            [os.path.basename(path) for path in entries[0]['photos']],
            ['01.jpg', '02.jpg'],
        )


class AttachPhotosTests(TestCase):
    """Запись ссылок в `Book.photos` и отчёт по прогону."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = self._tmp.name
        self.book = Book.objects.create(
            title=BOOK_TITLE, source=SOURCE_OZON, price=Decimal('489.00'),
        )

    @staticmethod
    def _fake_upload(source, book, key=None):
        return f'https://storage.example/{key}'

    @patch('admin_panel.ozon_photos.storage_s3.upload_book_photo')
    def test_photos_attached(self, upload):
        upload.side_effect = self._fake_upload
        make_book_folder(self.root, 'ShopA', 'book', BOOK_TITLE, photos=2)

        stats = attach_photos(scan_shops(self.root))

        self.assertEqual(stats['books'], 1)
        self.assertEqual(stats['photos'], 2)
        self.book.refresh_from_db()
        self.assertEqual(len(self.book.photos), 2)
        self.assertTrue(all(url.startswith('https://storage.example/book_photos/')
                            for url in self.book.photos))
        self.assertEqual(upload.call_count, 2)

    @patch('admin_panel.ozon_photos.storage_s3.upload_book_photo')
    def test_dry_run_changes_nothing(self, upload):
        make_book_folder(self.root, 'ShopA', 'book', BOOK_TITLE, photos=2)

        stats = attach_photos(scan_shops(self.root), dry_run=True)

        self.assertEqual(stats['photos'], 2)
        self.assertEqual(upload.call_count, 0)
        self.book.refresh_from_db()
        self.assertEqual(self.book.photos, [])

    @patch('admin_panel.ozon_photos.storage_s3.upload_book_photo')
    def test_book_missing_in_db_is_counted(self, upload):
        upload.side_effect = self._fake_upload
        make_book_folder(self.root, 'ShopA', 'other', 'Книги нет в базе', photos=1)

        stats = attach_photos(scan_shops(self.root))

        self.assertEqual(stats['missing_book'], 1)
        self.assertEqual(stats['books'], 0)
        self.assertEqual(stats['errors'], [])

    @patch('admin_panel.ozon_photos.storage_s3.upload_book_photo')
    def test_upload_error_is_reported_and_book_kept(self, upload):
        make_book_folder(self.root, 'ShopA', 'book', BOOK_TITLE, photos=1)
        upload.side_effect = storage_s3.PhotoStorageError('облако недоступно')

        stats = attach_photos(scan_shops(self.root))

        self.assertEqual(stats['books'], 0)
        self.assertEqual(len(stats['errors']), 1)
        self.assertIn('облако недоступно', stats['errors'][0])
        self.book.refresh_from_db()
        self.assertEqual(self.book.photos, [])

    @patch('admin_panel.ozon_photos.storage_s3.upload_book_photo')
    def test_second_run_is_idempotent(self, upload):
        upload.side_effect = self._fake_upload
        make_book_folder(self.root, 'ShopA', 'book', BOOK_TITLE, photos=2)
        entries = scan_shops(self.root)

        attach_photos(entries)
        attach_photos(entries)

        self.book.refresh_from_db()
        self.assertEqual(len(self.book.photos), 2)
        self.assertEqual(len(set(self.book.photos)), 2)

    @patch('admin_panel.ozon_photos.storage_s3.upload_book_photo')
    def test_limit_takes_first_entries(self, upload):
        upload.side_effect = self._fake_upload
        make_book_folder(self.root, 'ShopA', 'a-one', BOOK_TITLE, photos=1)
        make_book_folder(self.root, 'ShopA', 'b-two', 'Вторая книга', photos=1)

        stats = attach_photos(scan_shops(self.root), limit=1)

        self.assertEqual(stats['entries'], 1)
        self.assertEqual(stats['books'], 1)

    @patch('admin_panel.ozon_photos.storage_s3.upload_book_photo')
    def test_book_found_by_seller_sku(self, upload):
        """Название в выгрузке сырое («| Автор»), а sku точный — матчим по нему."""
        upload.side_effect = self._fake_upload
        book = Book.objects.create(
            title='100 великих монархов', sku='11397',
            source=SOURCE_OZON, price=Decimal('698.00'),
        )
        make_book_folder(
            self.root, 'ShopA', 'monarhi',
            '100 великих монархов | Рыжов Константин Вячеславович',
            photos=2, seller_sku='11397',
        )

        stats = attach_photos(scan_shops(self.root))

        self.assertEqual(stats['books'], 1)
        self.assertEqual(stats['photos'], 2)
        self.assertEqual(stats['missing_book'], 0)
        book.refresh_from_db()
        self.assertEqual(len(book.photos), 2)

    @patch('admin_panel.ozon_photos.storage_s3.upload_book_photo')
    def test_sku_match_wins_over_title_match(self, upload):
        """Если по названию нашлась другая книга, приоритет всё равно у sku."""
        upload.side_effect = self._fake_upload
        by_sku = Book.objects.create(
            title='Чистое название', sku='A1',
            source=SOURCE_OZON, price=Decimal('100.00'),
        )
        by_title = Book.objects.create(
            title='Сырое название | Автор', sku='B1',
            source=SOURCE_OZON, price=Decimal('200.00'),
        )
        make_book_folder(
            self.root, 'ShopA', 'book', 'Сырое название | Автор',
            photos=1, seller_sku='A1',
        )

        stats = attach_photos(scan_shops(self.root))

        self.assertEqual(stats['books'], 1)
        by_sku.refresh_from_db()
        by_title.refresh_from_db()
        self.assertEqual(len(by_sku.photos), 1)
        self.assertEqual(by_title.photos, [])

    @patch('admin_panel.ozon_photos.storage_s3.upload_book_photo')
    def test_title_fallback_when_sku_not_found(self, upload):
        """Папка со sku, которого нет в базе, ещё ищется по названию."""
        upload.side_effect = self._fake_upload
        make_book_folder(
            self.root, 'ShopA', 'book', BOOK_TITLE, photos=1, seller_sku='99999',
        )

        stats = attach_photos(scan_shops(self.root))

        self.assertEqual(stats['books'], 1)
        self.book.refresh_from_db()
        self.assertEqual(len(self.book.photos), 1)

