"""Тесты команды сборки превью `build_photo_thumbs` (шаг 2 плана веса витрины).

Команда ходит в Object Storage только через `admin_panel.storage_s3`,
поэтому в тестах функции этого модуля замоканы — сеть не используется.
База нужна: команда читает `Book.photos`.
"""

from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

from admin_panel.models import Book
from admin_panel.storage_s3 import PhotoStorageError

S3_SETTINGS = dict(
    PHOTO_S3_ENABLED=True,
    YC_S3_BUCKET='gory-knig',
    YC_S3_ACCESS_KEY='test-access-key',
    YC_S3_SECRET_KEY='test-secret-key',
    YC_S3_ENDPOINT='https://storage.yandexcloud.net',
    YC_S3_REGION='ru-central1',
    YC_S3_PUBLIC_BASE_URL='https://storage.yandexcloud.net/gory-knig',
    YC_S3_TIMEOUT=15,
    YC_S3_MAX_ATTEMPTS=3,
)
CLOUD = 'https://storage.yandexcloud.net/gory-knig/book_photos/'
ORIGINAL = CLOUD + 'T-1/01.jpg'
ORIGINAL_2 = CLOUD + 'T-1/02.jpg'
THUMB = CLOUD + 'T-1/thumbs/01.webp'


def make_book(sku='T-1', photos=None):
    """Книга с фото; категорию подставит модель (как в storefront/tests.py)."""
    return Book.objects.create(title='Книга ' + sku, sku=sku, photos=photos or [])


@override_settings(**S3_SETTINGS)
class BuildPhotoThumbsCommandTests(TestCase):
    """Сборка превью: идемпотентность, --force, --dry-run, --limit, --sku, ошибки."""

    def call(self, *args):
        out = StringIO()
        with patch('admin_panel.storage_s3.is_enabled', return_value=True):
            call_command('build_photo_thumbs', *args, stdout=out)
        return out.getvalue()

    def test_thumb_is_built_for_cloud_photo(self):
        make_book(photos=[ORIGINAL])

        with patch('admin_panel.storage_s3.object_exists', return_value=False), \
                patch('admin_panel.storage_s3.download_book_photo',
                      return_value=b'original') as download, \
                patch('admin_panel.storage_s3.upload_book_thumb',
                      return_value=THUMB) as upload:
            out = self.call()

        download.assert_called_once_with('book_photos/T-1/01.jpg')
        upload.assert_called_once_with(ORIGINAL, b'original', width=480)
        self.assertIn('создано: 1', out)

    def test_existing_thumb_is_skipped(self):
        make_book(photos=[ORIGINAL])

        with patch('admin_panel.storage_s3.object_exists', return_value=True), \
                patch('admin_panel.storage_s3.upload_book_thumb') as upload:
            out = self.call()

        upload.assert_not_called()
        self.assertIn('уже есть: 1', out)

    def test_force_rebuilds_existing_thumb(self):
        make_book(photos=[ORIGINAL])

        with patch('admin_panel.storage_s3.object_exists', return_value=True), \
                patch('admin_panel.storage_s3.download_book_photo',
                      return_value=b'original'), \
                patch('admin_panel.storage_s3.upload_book_thumb',
                      return_value=THUMB) as upload:
            self.call('--force')

        upload.assert_called_once()

    def test_local_and_foreign_photos_are_skipped(self):
        make_book(photos=['book_photos/local.jpg',
                          'https://example.com/book_photos/x.jpg'])

        with patch('admin_panel.storage_s3.object_exists') as exists, \
                patch('admin_panel.storage_s3.upload_book_thumb') as upload:
            out = self.call()

        exists.assert_not_called()
        upload.assert_not_called()
        self.assertIn('пропущено: 2', out)

    def test_dry_run_does_not_download_or_upload(self):
        make_book(photos=[ORIGINAL])

        with patch('admin_panel.storage_s3.object_exists', return_value=False), \
                patch('admin_panel.storage_s3.download_book_photo') as download, \
                patch('admin_panel.storage_s3.upload_book_thumb') as upload:
            out = self.call('--dry-run')

        download.assert_not_called()
        upload.assert_not_called()
        self.assertIn('к созданию: 1', out)

    def test_error_on_one_photo_does_not_stop_others(self):
        make_book(photos=[ORIGINAL, ORIGINAL_2])

        with patch('admin_panel.storage_s3.object_exists', return_value=False), \
                patch('admin_panel.storage_s3.download_book_photo',
                      return_value=b'original'), \
                patch('admin_panel.storage_s3.upload_book_thumb',
                      side_effect=[PhotoStorageError('сбой'), THUMB]):
            out = self.call()

        self.assertIn('ошибок: 1', out)
        self.assertIn('создано: 1', out)

    def test_limit_limits_books(self):
        make_book(sku='A', photos=[CLOUD + 'A/01.jpg'])
        make_book(sku='B', photos=[CLOUD + 'B/01.jpg'])

        with patch('admin_panel.storage_s3.object_exists', return_value=True):
            out = self.call('--limit', '1')

        self.assertIn('книг: 1', out)

    def test_sku_filter(self):
        make_book(sku='A', photos=[CLOUD + 'A/01.jpg'])
        make_book(sku='B', photos=[CLOUD + 'B/01.jpg'])

        with patch('admin_panel.storage_s3.object_exists', return_value=True):
            out = self.call('--sku', 'B')

        self.assertIn('книг: 1', out)
        self.assertIn('уже есть: 1', out)

    def test_width_flag_is_passed_to_thumb(self):
        make_book(photos=[ORIGINAL])

        with patch('admin_panel.storage_s3.object_exists', return_value=False), \
                patch('admin_panel.storage_s3.download_book_photo',
                      return_value=b'original'), \
                patch('admin_panel.storage_s3.upload_book_thumb',
                      return_value=THUMB) as upload:
            self.call('--width', '320')

        self.assertEqual(upload.call_args.kwargs['width'], 320)

    def test_workers_one_processes_all_photos(self):
        make_book(photos=[ORIGINAL, ORIGINAL_2])

        with patch('admin_panel.storage_s3.object_exists', return_value=False), \
                patch('admin_panel.storage_s3.download_book_photo',
                      return_value=b'original'), \
                patch('admin_panel.storage_s3.upload_book_thumb',
                      return_value=THUMB) as upload:
            out = self.call('--workers', '1')

        self.assertEqual(upload.call_count, 2)
        self.assertIn('создано: 2', out)

    def test_raises_when_cloud_disabled(self):
        with patch('admin_panel.storage_s3.is_enabled', return_value=False):
            with self.assertRaises(CommandError):
                call_command('build_photo_thumbs', stdout=StringIO())
