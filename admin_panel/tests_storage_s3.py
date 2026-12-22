"""Тесты загрузки фото книг в Yandex Object Storage (`admin_panel.storage_s3`).

Тесты на SimpleTestCase: база данных не нужна, сеть не используется —
клиент boto3 подменяется мок-объектом, поэтому тесты быстрые и детерминированные.

Проверяем контракт модуля:
- когда загрузка считается включённой;
- как строится ключ объекта и папка книги;
- как строится публичная ссылка (в т.ч. экранирование кириллицы);
- какие параметры уходят в `put_object`;
- что ошибки boto3 превращаются в `PhotoStorageError`;
- что удаление по ссылке трогает только наш бакет (локальные пути и чужие URL — нет).
"""

import io
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from botocore.exceptions import ClientError
from django.test import SimpleTestCase, override_settings

from admin_panel.constants import MAX_BOOK_PHOTOS
from admin_panel.storage_s3 import (
    CACHE_CONTROL,
    MAX_DELETE_OBJECTS,
    PhotoStorageError,
    build_object_key,
    build_public_url,
    delete_book_photo,
    delete_book_photos,
    download_book_photo,
    is_enabled,
    make_thumb,
    object_exists,
    object_key_from_photo_url,
    resolve_photo_url,
    thumb_key_for,
    upload_book_photo,
    upload_book_thumb,
    _force_connection_close,
    _get_client,
)
from admin_panel.widgets import MultipleImageWidget

try:  # Pillow — необязателен для тестов, которые его не трогают
    from PIL import Image
except ImportError:  # pragma: no cover
    Image = None

# Настройки «как в бою»: бакет gory-knig, ключи заданы.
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

JPEG_BYTES = b'\xff\xd8\xff\xe0test-jpeg-bytes'


def make_book(pk, sku):
    """Заглушка книги: storage_s3 читает только `pk` и `sku`.

    Реальная модель Book в `__init__` вызывает `default=get_default_category`,
    то есть делает SQL-запрос. Тестам этого модуля БД не нужна, поэтому
    используем простой объект с двумя атрибутами.
    """
    return SimpleNamespace(pk=pk, sku=sku)


class FakeUploadedFile:
    """Минимальная замена UploadedFile: нужны только name, seek и read.

    Не используем SimpleUploadedFile, чтобы не тянуть лишние зависимости формы:
    модуль storage_s3 работает с любым файловым объектом.
    """

    def __init__(self, name, content=JPEG_BYTES):
        self.name = name
        self._content = content

    def seek(self, position):
        """Заглушка seek — фиксируем переданную позицию в атрибуте."""
        self.seek_called_with = position

    def read(self):
        return self._content


class IsEnabledTests(SimpleTestCase):
    """Флаг включения: нужны и PHOTO_S3_ENABLED, и бакет, и оба ключа."""

    @override_settings(**S3_SETTINGS)
    def test_enabled_with_all_settings(self):
        self.assertTrue(is_enabled())

    @override_settings(**{**S3_SETTINGS, 'PHOTO_S3_ENABLED': False})
    def test_disabled_by_flag(self):
        self.assertFalse(is_enabled())

    @override_settings(**{**S3_SETTINGS, 'YC_S3_SECRET_KEY': ''})
    def test_disabled_without_secret_key(self):
        # Пустой ключ — самая частая причина 403, поэтому проверяем отдельно.
        self.assertFalse(is_enabled())

    @override_settings(**{**S3_SETTINGS, 'YC_S3_BUCKET': ''})
    def test_disabled_without_bucket(self):
        self.assertFalse(is_enabled())


class ObjectKeyTests(SimpleTestCase):
    """Ключ объекта: book_photos/<папка книги>/<uuid>.<ext>."""

    def test_key_uses_sku_folder(self):
        book = make_book(7, 'AB-12')
        key = build_object_key(book, 'photo.jpg')
        self.assertTrue(key.startswith('book_photos/AB-12/'), key)
        self.assertTrue(key.endswith('.jpg'))

    def test_key_falls_back_to_pk_when_sku_empty(self):
        book = make_book(42, '')
        self.assertTrue(build_object_key(book, 'a.png').startswith('book_photos/id-42/'))

    def test_key_falls_back_to_pk_for_cyrillic_sku(self):
        # Кириллический артикул после чистки пустой → используем id-<pk>.
        book = make_book(5, 'Книга 1')
        self.assertTrue(build_object_key(book, 'a.png').startswith('book_photos/id-5/'))

    def test_key_uses_numeric_sku_as_folder(self):
        # Числовой артикул Ozon («11560») — читаемая папка, а не id-<pk>.
        book = make_book(729922, '11560')
        self.assertTrue(build_object_key(book, 'a.jpg').startswith('book_photos/11560/'))

    def test_key_falls_back_to_pk_for_mixed_cyrillic_numeric_sku(self):
        # «11560 кг» после чистки дало бы «11560», но это уже не сам артикул.
        book = make_book(7, '11560 кг')
        self.assertTrue(build_object_key(book, 'a.jpg').startswith('book_photos/id-7/'))

    def test_key_sanitizes_slashes_in_sku(self):
        # Слэш в артикуле создал бы лишний уровень папок.
        book = make_book(1, 'AB/12 7')
        self.assertTrue(build_object_key(book, 'a.jpg').startswith('book_photos/AB-12-7/'))

    def test_key_normalizes_extension_case(self):
        book = make_book(1, 'AB-1')
        self.assertTrue(build_object_key(book, 'PHOTO.JPG').endswith('.jpg'))

    def test_unsupported_extension_raises(self):
        book = make_book(1, 'AB-1')
        with self.assertRaises(PhotoStorageError):
            build_object_key(book, 'scan.bmp')

    def test_key_is_unique_for_same_book(self):
        book = make_book(1, 'AB-1')
        self.assertNotEqual(build_object_key(book, 'a.jpg'), build_object_key(book, 'a.jpg'))

    def test_non_unique_key_keeps_filename_for_migration(self):
        # Перенос существующих фото должен быть идемпотентным: имя сохраняем.
        book = make_book(1, 'AB-1')
        self.assertEqual(
            build_object_key(book, 'book_photos/01.jpg', unique=False),
            'book_photos/AB-1/01.jpg',
        )

    def test_non_unique_key_is_stable_between_calls(self):
        book = make_book(1, 'AB-1')
        self.assertEqual(
            build_object_key(book, 'book_photos/01.jpg', unique=False),
            build_object_key(book, 'book_photos/01.jpg', unique=False),
        )

    def test_non_unique_key_sanitizes_spaces(self):
        book = make_book(1, 'AB-1')
        # Кириллица и пробелы вырезаются, но имя файла остаётся узнаваемым.
        self.assertEqual(
            build_object_key(book, 'book_photos/фото 1.jpg', unique=False),
            'book_photos/AB-1/1.jpg',
        )


class PublicUrlTests(SimpleTestCase):
    """Публичная ссылка для Ozon."""

    @override_settings(**S3_SETTINGS)
    def test_url_is_built_from_base_and_key(self):
        url = build_public_url('book_photos/AB-12/abc.jpg')
        self.assertEqual(
            url, 'https://storage.yandexcloud.net/gory-knig/book_photos/AB-12/abc.jpg'
        )

    @override_settings(**S3_SETTINGS)
    def test_url_quotes_non_ascii(self):
        url = build_public_url('book_photos/книга/abc.jpg')
        self.assertIn('%D0%BA%D0%BD%D0%B8%D0%B3%D0%B0', url)
        self.assertNotIn(' ', url)

    @override_settings(**{**S3_SETTINGS, 'YC_S3_PUBLIC_BASE_URL': ''})
    def test_url_requires_base(self):
        with self.assertRaises(PhotoStorageError):
            build_public_url('book_photos/AB/abc.jpg')


class UploadBookPhotoTests(SimpleTestCase):
    """Загрузка: параметры put_object, возвращаемый URL и обработка ошибок."""

    def setUp(self):
        self.book = make_book(7, 'AB-12')
        self.file = FakeUploadedFile('photo.jpg')

    @override_settings(**S3_SETTINGS)
    @patch('admin_panel.storage_s3._get_client')
    def test_upload_sends_expected_put_object(self, get_client):
        client = MagicMock()
        get_client.return_value = client

        url = upload_book_photo(self.file, self.book)

        client.put_object.assert_called_once()
        kwargs = client.put_object.call_args.kwargs
        self.assertEqual(kwargs['Bucket'], 'gory-knig')
        self.assertTrue(kwargs['Key'].startswith('book_photos/AB-12/'))
        self.assertEqual(kwargs['ContentType'], 'image/jpeg')
        self.assertEqual(kwargs['CacheControl'], CACHE_CONTROL)
        self.assertEqual(kwargs['Body'], JPEG_BYTES)
        self.assertEqual(self.file.seek_called_with, 0)  # курсор файла сброшен

        # Возвращается именно публичная ссылка, а не ключ и не signed URL.
        public_prefix = 'https://storage.yandexcloud.net/gory-knig/book_photos/AB-12/'
        self.assertTrue(url.startswith(public_prefix), url)
        self.assertTrue(url.endswith('.jpg'))

    @override_settings(**{**S3_SETTINGS, 'PHOTO_S3_ENABLED': False})
    @patch('admin_panel.storage_s3._get_client')
    def test_upload_raises_when_disabled(self, get_client):
        with self.assertRaises(PhotoStorageError):
            upload_book_photo(self.file, self.book)
        get_client.assert_not_called()  # без флага в сеть не ходим

    @override_settings(**S3_SETTINGS)
    @patch('admin_panel.storage_s3._get_client')
    def test_upload_wraps_client_error(self, get_client):
        client = MagicMock()
        client.put_object.side_effect = ClientError(
            {'Error': {'Code': 'AccessDenied', 'Message': 'Access Denied'}}, 'PutObject'
        )
        get_client.return_value = client

        # Ошибка должна попасть в лог модуля — этого ждёт поддержка при 403.
        with self.assertLogs('admin_panel.storage_s3', level='ERROR'):
            with self.assertRaises(PhotoStorageError):
                upload_book_photo(self.file, self.book)

    @override_settings(**S3_SETTINGS)
    @patch('admin_panel.storage_s3._get_client')
    def test_upload_rejects_unsupported_format_before_request(self, get_client):
        # Неподдерживаемый формат отсекаем до сети: лишний запрос и мусор в бакете не нужны.
        with self.assertRaises(PhotoStorageError):
            upload_book_photo(FakeUploadedFile('scan.bmp'), self.book)
        get_client.assert_not_called()

class ResolvePhotoUrlTests(SimpleTestCase):
    """Полный URL фото: облачные ссылки не трогаем, локальные пути дополняем."""

    @override_settings(MEDIA_BASE_URL='/media/')
    def test_absolute_url_passes_through(self):
        url = 'https://storage.yandexcloud.net/gory-knig/book_photos/AB/a.jpg'
        self.assertEqual(resolve_photo_url(url), url)

    @override_settings(MEDIA_BASE_URL='/media/')
    def test_relative_path_gets_media_prefix(self):
        self.assertEqual(
            resolve_photo_url('book_photos/a.jpg'), '/media/book_photos/a.jpg'
        )

    @override_settings(MEDIA_BASE_URL='/media/')
    def test_custom_base_url(self):
        # views.py передаёт свою базу (может быть абсолютной), поэтому проверяем приоритет.
        self.assertEqual(
            resolve_photo_url('book_photos/a.jpg', 'https://example.com/media'),
            'https://example.com/media/book_photos/a.jpg',
        )

    def test_empty_path_returns_empty_string(self):
        self.assertEqual(resolve_photo_url(''), '')


class WidgetPhotoUrlTests(SimpleTestCase):
    """Виджет фото: превью должно работать и для облачных ссылок, и для локальных."""

    @override_settings(MEDIA_BASE_URL='/media/')
    def test_relative_photo_uses_media_prefix(self):
        html = MultipleImageWidget().render('photos', ['book_photos/a.jpg'])
        self.assertIn('src="/media/book_photos/a.jpg"', html)
        # В data-path остаётся исходный путь — он уходит обратно в JSONField.
        self.assertIn('data-path="book_photos/a.jpg"', html)

    @override_settings(MEDIA_BASE_URL='/media/')
    def test_absolute_photo_is_not_prefixed(self):
        url = 'https://storage.yandexcloud.net/gory-knig/book_photos/AB/a.jpg'
        html = MultipleImageWidget().render('photos', [url])
        self.assertIn(f'src="{url}"', html)
        self.assertNotIn('/media/https://', html)

    def test_empty_list_renders_placeholder(self):
        html = MultipleImageWidget().render('photos', [])
        self.assertIn('Нет загруженных фотографий', html)

    def test_widget_renders_photo_limit_from_constants(self):
        # Лимит приходит из constants.MAX_BOOK_PHOTOS, а не хардкодится в шаблоне:
        # иначе текст и JS разъедутся с реальным ограничением в админке.
        html = MultipleImageWidget().render('photos', [])
        self.assertIn('до %d файлов' % MAX_BOOK_PHOTOS, html)
        self.assertIn('var MAX_PHOTOS = %d;' % MAX_BOOK_PHOTOS, html)


class ObjectKeyFromPhotoUrlTests(SimpleTestCase):
    """Ссылка из `Book.photos` → ключ объекта; чужое и локальное — не наше."""

    @override_settings(**S3_SETTINGS)
    def test_our_url_returns_key(self):
        url = 'https://storage.yandexcloud.net/gory-knig/book_photos/AB-12/abc.jpg'
        self.assertEqual(object_key_from_photo_url(url), 'book_photos/AB-12/abc.jpg')

    @override_settings(**S3_SETTINGS)
    def test_percent_encoded_key_is_decoded(self):
        # build_public_url() экранирует кириллицу — ключ для S3 нужен исходный.
        url = (
            'https://storage.yandexcloud.net/gory-knig/'
            'book_photos/%D0%9A%D0%BD%D0%B8%D0%B3%D0%B0/01.jpg'
        )
        self.assertEqual(object_key_from_photo_url(url), 'book_photos/Книга/01.jpg')

    @override_settings(**S3_SETTINGS)
    def test_local_relative_path_is_not_cloud(self):
        self.assertIsNone(object_key_from_photo_url('book_photos/old.jpg'))

    @override_settings(**S3_SETTINGS)
    def test_foreign_url_is_not_ours(self):
        self.assertIsNone(
            object_key_from_photo_url('https://example.com/book_photos/a.jpg')
        )
        # Другой бакет того же хранилища — тоже не наш.
        self.assertIsNone(
            object_key_from_photo_url(
                'https://storage.yandexcloud.net/other-bucket/book_photos/a.jpg'
            )
        )

    @override_settings(**S3_SETTINGS)
    def test_empty_values(self):
        self.assertIsNone(object_key_from_photo_url(''))
        self.assertIsNone(object_key_from_photo_url(None))

    @override_settings(**{**S3_SETTINGS, 'YC_S3_PUBLIC_BASE_URL': ''})
    def test_without_public_base_nothing_is_ours(self):
        self.assertIsNone(
            object_key_from_photo_url(
                'https://storage.yandexcloud.net/gory-knig/book_photos/a.jpg'
            )
        )

    @override_settings(**S3_SETTINGS)
    def test_sibling_bucket_with_common_prefix_is_not_ours(self):
        # База «.../gory-knig» не должна совпадать с «.../gory-knig2».
        self.assertIsNone(
            object_key_from_photo_url(
                'https://storage.yandexcloud.net/gory-knig2/book_photos/a.jpg'
            )
        )

    @override_settings(**S3_SETTINGS)
    def test_query_and_fragment_are_not_part_of_key(self):
        self.assertEqual(
            object_key_from_photo_url(
                'https://storage.yandexcloud.net/gory-knig/book_photos/AB/a.jpg?v=2#top'
            ),
            'book_photos/AB/a.jpg',
        )

    @override_settings(**S3_SETTINGS)
    def test_dot_dot_segment_is_rejected(self):
        # Такой ключ не мог родить build_public_url() — не даём выйти за префикс.
        self.assertIsNone(
            object_key_from_photo_url(
                'https://storage.yandexcloud.net/gory-knig/book_photos/AB/../secret.jpg'
            )
        )

    @override_settings(**S3_SETTINGS)
    def test_key_outside_book_photos_is_not_ours(self):
        # В бакете лежит только book_photos/ — прочие ключи не удаляем.
        self.assertIsNone(
            object_key_from_photo_url(
                'https://storage.yandexcloud.net/gory-knig/other/file.jpg'
            )
        )

    @override_settings(**S3_SETTINGS)
    def test_http_scheme_is_not_ours(self):
        # База — https; http-ссылка ведёт не туда, куда мы грузим.
        self.assertIsNone(
            object_key_from_photo_url(
                'http://storage.yandexcloud.net/gory-knig/book_photos/a.jpg'
            )
        )


class DeleteBookPhotoTests(SimpleTestCase):
    """Удаление объекта: только наш бакет, ошибки — в PhotoStorageError."""

    URL = 'https://storage.yandexcloud.net/gory-knig/book_photos/AB-12/abc.jpg'

    @override_settings(**S3_SETTINGS)
    @patch('admin_panel.storage_s3._get_client')
    def test_deletes_object_from_our_bucket(self, get_client):
        client = MagicMock()
        get_client.return_value = client

        self.assertTrue(delete_book_photo(self.URL))

        client.delete_object.assert_called_once_with(
            Bucket='gory-knig', Key='book_photos/AB-12/abc.jpg'
        )

    @override_settings(**S3_SETTINGS)
    @patch('admin_panel.storage_s3._get_client')
    def test_local_path_is_skipped(self, get_client):
        # Локальный путь к бакету отношения не имеет — в сеть не ходим.
        self.assertFalse(delete_book_photo('book_photos/old.jpg'))
        get_client.assert_not_called()

    @override_settings(**{**S3_SETTINGS, 'PHOTO_S3_ENABLED': False})
    @patch('admin_panel.storage_s3._get_client')
    def test_raises_when_disabled(self, get_client):
        with self.assertRaises(PhotoStorageError):
            delete_book_photo(self.URL)
        get_client.assert_not_called()

    @override_settings(**S3_SETTINGS)
    @patch('admin_panel.storage_s3._get_client')
    def test_wraps_client_error(self, get_client):
        client = MagicMock()
        client.delete_object.side_effect = ClientError(
            {'Error': {'Code': 'AccessDenied', 'Message': 'Access Denied'}}, 'DeleteObject'
        )
        get_client.return_value = client

        with self.assertLogs('admin_panel.storage_s3', level='ERROR'):
            with self.assertRaises(PhotoStorageError):
                delete_book_photo(self.URL)


class DeleteBookPhotosTests(SimpleTestCase):
    """Пачка фото: один-два вызова delete_objects, ошибки — в failed, не в raise."""

    URL_A = 'https://storage.yandexcloud.net/gory-knig/book_photos/AB-12/a.jpg'
    URL_B = 'https://storage.yandexcloud.net/gory-knig/book_photos/AB-12/b.jpg'

    @override_settings(**S3_SETTINGS)
    @patch('admin_panel.storage_s3._get_client')
    def test_deletes_batch_in_one_call(self, get_client):
        client = MagicMock()
        client.delete_objects.return_value = {
            'Deleted': [
                {'Key': 'book_photos/AB-12/a.jpg'},
                {'Key': 'book_photos/AB-12/b.jpg'},
            ],
            'Errors': [],
        }
        get_client.return_value = client

        deleted, failed = delete_book_photos([self.URL_A, self.URL_B])

        self.assertEqual(deleted, [self.URL_A, self.URL_B])
        self.assertEqual(failed, [])
        client.delete_objects.assert_called_once_with(
            Bucket='gory-knig',
            Delete={
                'Objects': [
                    {'Key': 'book_photos/AB-12/a.jpg'},
                    {'Key': 'book_photos/AB-12/b.jpg'},
                ],
                'Quiet': False,
            },
        )

    @override_settings(**S3_SETTINGS)
    @patch('admin_panel.storage_s3._get_client')
    def test_non_cloud_urls_do_not_touch_network(self, get_client):
        deleted, failed = delete_book_photos(
            ['book_photos/local.jpg', 'https://example.com/book_photos/a.jpg']
        )

        self.assertEqual((deleted, failed), ([], []))
        get_client.assert_not_called()

    @override_settings(**S3_SETTINGS)
    @patch('admin_panel.storage_s3._get_client')
    def test_errors_are_reported_as_failed(self, get_client):
        client = MagicMock()
        client.delete_objects.return_value = {
            'Deleted': [{'Key': 'book_photos/AB-12/a.jpg'}],
            'Errors': [
                {'Key': 'book_photos/AB-12/b.jpg', 'Code': 'AccessDenied', 'Message': 'нет прав'},
            ],
        }
        get_client.return_value = client

        with self.assertLogs('admin_panel.storage_s3', level='ERROR'):
            deleted, failed = delete_book_photos([self.URL_A, self.URL_B])

        self.assertEqual(deleted, [self.URL_A])
        self.assertEqual(failed, [self.URL_B])

    @override_settings(**S3_SETTINGS)
    @patch('admin_panel.storage_s3._get_client')
    def test_request_error_marks_whole_batch_failed(self, get_client):
        client = MagicMock()
        client.delete_objects.side_effect = ClientError(
            {'Error': {'Code': 'AccessDenied', 'Message': 'Access Denied'}}, 'DeleteObjects'
        )
        get_client.return_value = client

        with self.assertLogs('admin_panel.storage_s3', level='ERROR'):
            deleted, failed = delete_book_photos([self.URL_A, self.URL_B])

        self.assertEqual(deleted, [])
        self.assertEqual(failed, [self.URL_A, self.URL_B])

    @override_settings(**S3_SETTINGS)
    @patch('admin_panel.storage_s3._get_client')
    def test_keys_missing_from_response_count_as_failed(self, get_client):
        # S3 ответил без Deleted и без Errors — молча оставлять сироту нельзя.
        client = MagicMock()
        client.delete_objects.return_value = {'Deleted': [], 'Errors': []}
        get_client.return_value = client

        deleted, failed = delete_book_photos([self.URL_A])

        self.assertEqual(deleted, [])
        self.assertEqual(failed, [self.URL_A])

    @override_settings(**S3_SETTINGS)
    @patch('admin_panel.storage_s3._get_client')
    def test_large_batch_is_split_by_s3_limit(self, get_client):
        count = MAX_DELETE_OBJECTS + 1
        urls = [
            f'https://storage.yandexcloud.net/gory-knig/book_photos/AB-12/{i}.jpg'
            for i in range(count)
        ]
        client = MagicMock()
        client.delete_objects.side_effect = lambda **kwargs: {
            'Deleted': [{'Key': item['Key']} for item in kwargs['Delete']['Objects']],
            'Errors': [],
        }
        get_client.return_value = client

        deleted, failed = delete_book_photos(urls)

        self.assertEqual(client.delete_objects.call_count, 2)
        self.assertEqual(len(deleted), count)
        self.assertEqual(failed, [])

    @override_settings(**{**S3_SETTINGS, 'PHOTO_S3_ENABLED': False})
    @patch('admin_panel.storage_s3._get_client')
    def test_raises_when_disabled(self, get_client):
        with self.assertRaises(PhotoStorageError):
            delete_book_photos([self.URL_A])
        get_client.assert_not_called()


class ThumbKeyTests(SimpleTestCase):
    """Ключ превью: подпапка thumbs рядом с оригиналом, расширение .webp."""

    def test_cloud_key_gets_thumbs_subfolder(self):
        self.assertEqual(
            thumb_key_for('book_photos/6427/01.jpg'),
            'book_photos/6427/thumbs/01.webp',
        )

    def test_top_level_local_key_gets_thumbs_subfolder(self):
        self.assertEqual(
            thumb_key_for('book_photos/abc.jpg'),
            'book_photos/thumbs/abc.webp',
        )

    def test_extension_is_replaced_even_for_png(self):
        self.assertEqual(
            thumb_key_for('book_photos/id-7/02.PNG'),
            'book_photos/id-7/thumbs/02.webp',
        )

    def test_foreign_or_empty_key_returns_none(self):
        for key in ('', None, 'other/01.jpg', 'book_photos/', 'book_photos/x/'):
            self.assertIsNone(thumb_key_for(key), key)


def make_image(width, height, mode='RGB'):
    """Картинка в памяти: RGB — JPEG (как фото с телефона), иначе PNG."""
    buffer = io.BytesIO()
    color = (120, 90, 160) if mode == 'RGB' else (120, 90, 160, 128)
    Image.new(mode, (width, height), color).save(
        buffer, format='JPEG' if mode == 'RGB' else 'PNG'
    )
    return buffer.getvalue()


@unittest.skipUnless(Image is not None, 'нужен Pillow')
class MakeThumbTests(SimpleTestCase):
    """Превью: WebP шириной не больше 480, без апскейла, альфа сводится на белый."""

    def _open(self, data):
        return Image.open(io.BytesIO(data))

    def test_wide_image_is_scaled_to_480(self):
        image = self._open(make_thumb(make_image(1600, 1200)))
        self.assertEqual(image.format, 'WEBP')
        self.assertEqual(image.size, (480, 360))

    def test_narrow_image_is_not_upscaled(self):
        image = self._open(make_thumb(make_image(300, 400)))
        self.assertEqual(image.size, (300, 400))

    def test_alpha_png_becomes_rgb_webp(self):
        image = self._open(make_thumb(make_image(900, 900, mode='RGBA'), width=480))
        self.assertEqual(image.mode, 'RGB')
        self.assertEqual(image.size, (480, 480))

    def test_exif_rotation_is_applied_with_draft(self):
        # Кадр 1200×1600 с EXIF orientation=6 показывается повёрнутым на 90°:
        # превью должно быть горизонтальным 480×360 (draft не ломает поворот).
        image = Image.new('RGB', (1200, 1600), (200, 100, 50))
        exif = image.getexif()
        exif[274] = 6
        buffer = io.BytesIO()
        image.save(buffer, format='JPEG', exif=exif)

        result = Image.open(io.BytesIO(make_thumb(buffer.getvalue())))

        self.assertEqual(result.size, (480, 360))

    def test_invalid_image_raises_storage_error(self):
        with self.assertRaises(PhotoStorageError):
            make_thumb(b'not an image')


class UploadBookThumbTests(SimpleTestCase):
    """Превью кладётся рядом с оригиналом: WebP, тот же Cache-Control."""

    URL = 'https://storage.yandexcloud.net/gory-knig/book_photos/AB-12/abc.jpg'

    @override_settings(**S3_SETTINGS)
    @patch('admin_panel.storage_s3.make_thumb', return_value=b'webp-bytes')
    @patch('admin_panel.storage_s3._get_client')
    def test_thumb_is_put_next_to_original(self, get_client, make_thumb):
        client = MagicMock()
        get_client.return_value = client

        url = upload_book_thumb(self.URL, b'original-bytes')

        kwargs = client.put_object.call_args.kwargs
        self.assertEqual(kwargs['Bucket'], 'gory-knig')
        self.assertEqual(kwargs['Key'], 'book_photos/AB-12/thumbs/abc.webp')
        self.assertEqual(kwargs['Body'], b'webp-bytes')
        self.assertEqual(kwargs['ContentType'], 'image/webp')
        self.assertEqual(kwargs['CacheControl'], CACHE_CONTROL)
        self.assertEqual(make_thumb.call_args.args[0], b'original-bytes')
        self.assertEqual(
            url, 'https://storage.yandexcloud.net/gory-knig/book_photos/AB-12/thumbs/abc.webp'
        )

    @override_settings(**S3_SETTINGS)
    @patch('admin_panel.storage_s3._get_client')
    def test_foreign_url_is_rejected_before_network(self, get_client):
        with self.assertRaises(PhotoStorageError):
            upload_book_thumb('https://example.com/book_photos/a.jpg', b'x')
        get_client.assert_not_called()

    @override_settings(**{**S3_SETTINGS, 'PHOTO_S3_ENABLED': False})
    @patch('admin_panel.storage_s3._get_client')
    def test_disabled_raises(self, get_client):
        with self.assertRaises(PhotoStorageError):
            upload_book_thumb(self.URL, b'x')
        get_client.assert_not_called()

    @override_settings(**S3_SETTINGS)
    @patch('admin_panel.storage_s3.make_thumb', return_value=b'webp-bytes')
    @patch('admin_panel.storage_s3._get_client')
    def test_put_error_is_wrapped(self, get_client, make_thumb):
        client = MagicMock()
        client.put_object.side_effect = ClientError(
            {'Error': {'Code': 'AccessDenied', 'Message': 'x'}}, 'PutObject'
        )
        get_client.return_value = client
        with self.assertRaises(PhotoStorageError):
            upload_book_thumb(self.URL, b'x')


class ObjectExistsTests(SimpleTestCase):
    """Проверка «превью уже есть»: 404 — это False, остальное — ошибка."""

    @override_settings(**S3_SETTINGS)
    @patch('admin_panel.storage_s3._get_client')
    def test_existing_object_returns_true(self, get_client):
        get_client.return_value = MagicMock()
        self.assertTrue(object_exists('book_photos/AB-12/thumbs/abc.webp'))

    @override_settings(**S3_SETTINGS)
    @patch('admin_panel.storage_s3._get_client')
    def test_missing_object_returns_false(self, get_client):
        client = MagicMock()
        client.head_object.side_effect = ClientError(
            {'Error': {'Code': '404', 'Message': 'Not Found'}}, 'HeadObject'
        )
        get_client.return_value = client
        self.assertFalse(object_exists('book_photos/AB-12/thumbs/abc.webp'))

    @override_settings(**S3_SETTINGS)
    @patch('admin_panel.storage_s3._get_client')
    def test_other_error_is_wrapped(self, get_client):
        client = MagicMock()
        client.head_object.side_effect = ClientError(
            {'Error': {'Code': 'AccessDenied', 'Message': 'x'}}, 'HeadObject'
        )
        get_client.return_value = client
        with self.assertRaises(PhotoStorageError):
            object_exists('book_photos/AB-12/thumbs/abc.webp')


class DownloadBookPhotoTests(SimpleTestCase):
    """Скачивание оригинала из бакета — для команды превью."""

    @override_settings(**S3_SETTINGS)
    @patch('admin_panel.storage_s3._get_client')
    def test_returns_object_bytes(self, get_client):
        client = MagicMock()
        client.get_object.return_value = {'Body': io.BytesIO(JPEG_BYTES)}
        get_client.return_value = client

        self.assertEqual(download_book_photo('book_photos/AB-12/abc.jpg'), JPEG_BYTES)
        self.assertEqual(client.get_object.call_args.kwargs['Key'], 'book_photos/AB-12/abc.jpg')

    @override_settings(**S3_SETTINGS)
    @patch('admin_panel.storage_s3._get_client')
    def test_error_is_wrapped(self, get_client):
        client = MagicMock()
        client.get_object.side_effect = ClientError(
            {'Error': {'Code': 'NoSuchKey', 'Message': 'x'}}, 'GetObject'
        )
        get_client.return_value = client
        with self.assertRaises(PhotoStorageError):
            download_book_photo('book_photos/AB-12/abc.jpg')


class ClientConnectionCloseTests(SimpleTestCase):
    """Клиент S3 просит закрывать соединение: иначе пул виснет на CLOSE-WAIT."""

    def test_force_connection_close_sets_header(self):
        request = SimpleNamespace(headers={})

        _force_connection_close(request)

        self.assertEqual(request.headers['Connection'], 'close')

    @override_settings(**S3_SETTINGS)
    @patch('admin_panel.storage_s3.boto3.client')
    def test_get_client_registers_close_hook(self, boto_client):
        _get_client.cache_clear()
        try:
            client = _get_client()
        finally:
            # Кеш не должен пережить тест: другие тесты ждут чистый клиент.
            _get_client.cache_clear()

        args, _ = client.meta.events.register.call_args
        self.assertEqual(args[0], 'before-send.s3.*')
        self.assertIs(args[1], _force_connection_close)
