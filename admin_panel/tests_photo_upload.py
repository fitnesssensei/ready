"""Тесты сохранения фото книги из админки (`BaseBookAdmin.save_model`).

Проверяем сквозной сценарий «админка → фото»:
- при включённом облаке в `Book.photos` попадает публичная https-ссылка;
- папка строится по уже сохранённой книге (pk есть);
- при ошибке облака или выключенном флаге файл сохраняется локально,
  а администратор видит предупреждение;
- без новых файлов в облако не ходим и лишний раз книгу не сохраняем;
- лимит MAX_BOOK_PHOTOS (30) фото соблюдается ДО загрузки (без «мусора» в бакете).

База данных нужна: `Book` при создании обращается к категории по умолчанию,
а админка делает реальные `save()`. Сеть не используется — облако замокано.
"""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import io
import zipfile

from django.contrib.admin.sites import AdminSite
from django.contrib.auth.models import User
from django.contrib.messages.storage.fallback import FallbackStorage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection, transaction
from django.test import RequestFactory, TestCase, override_settings
from django.test.utils import CaptureQueriesContext

from admin_panel.admin import EksmoBookAdmin, ManualBookAdmin
from admin_panel.models import Book, EksmoBook, ManualBook
from admin_panel.constants import MAX_BOOK_PHOTOS
from admin_panel.storage_s3 import PhotoStorageError

CLOUD_URL = 'https://storage.yandexcloud.net/gory-knig/book_photos/T-1/abc.jpg'
OTHER_URL = 'https://storage.yandexcloud.net/gory-knig/book_photos/T-2/def.jpg'

# Тесты бакета: свои настройки, не из .env (там прод-бакет magaz-prod-2026).
# Иначе CLOUD_URL считался бы «чужой» ссылкой и проверка «кто ещё ссылается»
# шла бы по сырой строке, не проверяя ни ключ, ни процент-кодирование.
S3_SETTINGS = dict(
    YC_S3_BUCKET='gory-knig',
    YC_S3_PUBLIC_BASE_URL='https://storage.yandexcloud.net/gory-knig',
)


def make_request(user, files=None):
    """POST-запрос админки с файлами и рабочим хранилищем сообщений.

    Файлы передаём прямо в `data`: RequestFactory сам разложит их в request.FILES.
    """
    request = RequestFactory().post('/admin/admin_panel/manualbook/add/', data=files or {})
    request.user = user
    request.session = {}  # FallbackStorage пишет сюда, если cookie не хватает
    request._messages = FallbackStorage(request)
    return request


def make_files(count=1, name='photo.jpg'):
    """Набор «загруженных» файлов формы (содержимое не важно — облако замокано)."""
    return [SimpleUploadedFile(name, b'\xff\xd8\xff\xe0test', content_type='image/jpeg')
            for _ in range(count)]


def make_zip_files(entries, name='photos.zip'):
    """ZIP-архив в памяти как файл формы: entries — [(имя внутри, байты)]."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as archive:
        for entry_name, data in entries:
            archive.writestr(entry_name, data)
    return [SimpleUploadedFile(name, buffer.getvalue(), content_type='application/zip')]


def make_form(existing_photos=None):
    """Заглушка ModelForm: админке нужно только cleaned_data['photos']."""
    return SimpleNamespace(cleaned_data={'photos': existing_photos or []})


class SaveModelPhotoTests(TestCase):
    """Сохранение книги с фотографиями: облако, локальный fallback, лимит."""

    def setUp(self):
        self.user = User.objects.create_user('tester', password='secret')
        self.admin = ManualBookAdmin(ManualBook, AdminSite())
        self.book = ManualBook(sku='T-1', title='Тестовая книга')

    def test_photo_uploaded_to_cloud_and_saved_as_url(self):
        request = make_request(self.user, {'photos': make_files()})

        with patch('admin_panel.admin.storage_s3.is_enabled', return_value=True), \
                patch('admin_panel.admin.storage_s3.upload_book_photo',
                      return_value=CLOUD_URL) as upload, \
                patch('admin_panel.admin.storage_s3.upload_book_thumb',
                      return_value=CLOUD_URL + '.webp'):
            self.admin.save_model(request, self.book, make_form(), change=False)

        self.book.refresh_from_db()
        self.assertEqual(self.book.photos, [CLOUD_URL])
        upload.assert_called_once()
        # В облако уходит уже сохранённая книга: иначе папка была бы id-new.
        uploaded_book = upload.call_args.args[1]
        self.assertEqual(uploaded_book.pk, self.book.pk)

    def test_existing_photos_are_preserved(self):
        request = make_request(self.user, {'photos': make_files()})
        form = make_form(['book_photos/old.jpg'])

        with patch('admin_panel.admin.storage_s3.is_enabled', return_value=True), \
                patch('admin_panel.admin.storage_s3.upload_book_photo',
                      return_value=CLOUD_URL), \
                patch('admin_panel.admin.storage_s3.upload_book_thumb',
                      return_value=CLOUD_URL + '.webp'):
            self.admin.save_model(request, self.book, form, change=False)

        self.book.refresh_from_db()
        self.assertEqual(self.book.photos, ['book_photos/old.jpg', CLOUD_URL])

    def test_photo_saved_locally_when_cloud_fails(self):
        request = make_request(self.user, {'photos': make_files()})

        with patch('admin_panel.admin.storage_s3.is_enabled', return_value=True), \
                patch('admin_panel.admin.storage_s3.upload_book_photo',
                      side_effect=PhotoStorageError('сеть недоступна')), \
                patch('admin_panel.admin.default_storage') as storage:
            storage.save.return_value = 'book_photos/local.jpg'
            self.admin.save_model(request, self.book, make_form(), change=False)

        self.book.refresh_from_db()
        # Книга сохранена, фото локальное — падения из-за облака быть не должно.
        self.assertEqual(self.book.photos, ['book_photos/local.jpg'])
        self.assertTrue(storage.save.called)
        # Администратор должен увидеть предупреждение, а не молчаливое «всё ок».
        warnings = [m.message for m in request._messages]
        self.assertTrue(any('локально' in str(m) for m in warnings), warnings)

    def test_photo_saved_locally_when_cloud_disabled(self):
        request = make_request(self.user, {'photos': make_files()})

        with patch('admin_panel.admin.storage_s3.is_enabled', return_value=False), \
                patch('admin_panel.admin.storage_s3.upload_book_photo') as upload, \
                patch('admin_panel.admin.default_storage') as storage:
            storage.save.return_value = 'book_photos/local.jpg'
            self.admin.save_model(request, self.book, make_form(), change=False)

        self.book.refresh_from_db()
        upload.assert_not_called()
        self.assertEqual(self.book.photos, ['book_photos/local.jpg'])

    def test_no_files_means_no_cloud_call(self):
        request = make_request(self.user, {})
        form = make_form(['book_photos/old.jpg'])

        with patch('admin_panel.admin.storage_s3.is_enabled', return_value=True), \
                patch('admin_panel.admin.storage_s3.upload_book_photo') as upload:
            self.admin.save_model(request, self.book, form, change=False)

        self.book.refresh_from_db()
        upload.assert_not_called()
        self.assertEqual(self.book.photos, ['book_photos/old.jpg'])

    def test_photo_limit_checks_before_upload(self):
        # На один слот меньше лимита + 2 новых файла → в облако уходит только один.
        existing = [f'book_photos/{i}.jpg' for i in range(MAX_BOOK_PHOTOS - 1)]
        request = make_request(self.user, {'photos': make_files(count=2)})

        with patch('admin_panel.admin.storage_s3.is_enabled', return_value=True), \
                patch('admin_panel.admin.storage_s3.upload_book_photo',
                      side_effect=[CLOUD_URL]) as upload, \
                patch('admin_panel.admin.storage_s3.upload_book_thumb',
                      return_value=CLOUD_URL + '.webp'):
            self.admin.save_model(request, self.book, make_form(existing), change=False)

        self.book.refresh_from_db()
        self.assertEqual(upload.call_count, 1)
        self.assertEqual(len(self.book.photos), MAX_BOOK_PHOTOS)

    def test_photo_limit_truncates_bulk_upload(self):
        # Файлов на один больше лимита: сохраняем ровно MAX_BOOK_PHOTOS, лишний не грузим.
        request = make_request(self.user, {'photos': make_files(count=MAX_BOOK_PHOTOS + 1)})

        with patch('admin_panel.admin.storage_s3.is_enabled', return_value=True), \
                patch('admin_panel.admin.storage_s3.upload_book_photo',
                      return_value=CLOUD_URL) as upload, \
                patch('admin_panel.admin.storage_s3.upload_book_thumb',
                      return_value=CLOUD_URL + '.webp'):
            self.admin.save_model(request, self.book, make_form(), change=False)

        self.book.refresh_from_db()
        self.assertEqual(upload.call_count, MAX_BOOK_PHOTOS)
        self.assertEqual(len(self.book.photos), MAX_BOOK_PHOTOS)

    def test_thumb_is_created_after_cloud_upload(self):
        """После загрузки оригинала в облако сразу делается превью WebP."""
        request = make_request(self.user, {'photos': make_files()})

        with patch('admin_panel.admin.storage_s3.is_enabled', return_value=True), \
                patch('admin_panel.admin.storage_s3.upload_book_photo',
                      return_value=CLOUD_URL), \
                patch('admin_panel.admin.storage_s3.upload_book_thumb',
                      return_value=CLOUD_URL + '.webp') as thumb:
            self.admin.save_model(request, self.book, make_form(), change=False)

        thumb.assert_called_once()
        # Превью строится по уже залитому оригиналу (его ссылка — первый аргумент).
        self.assertEqual(thumb.call_args.args[0], CLOUD_URL)
        self.book.refresh_from_db()
        self.assertEqual(self.book.photos, [CLOUD_URL])

    def test_thumb_failure_keeps_photo_and_warns(self):
        """Ошибка превью не ломает сохранение: оригинал уже в бакете."""
        request = make_request(self.user, {'photos': make_files()})

        with patch('admin_panel.admin.storage_s3.is_enabled', return_value=True), \
                patch('admin_panel.admin.storage_s3.upload_book_photo',
                      return_value=CLOUD_URL), \
                patch('admin_panel.admin.storage_s3.upload_book_thumb',
                      side_effect=PhotoStorageError('не удалось сделать превью')):
            self.admin.save_model(request, self.book, make_form(), change=False)

        self.book.refresh_from_db()
        self.assertEqual(self.book.photos, [CLOUD_URL])
        warnings = [str(m.message) for m in request._messages]
        self.assertTrue(any('превью' in m for m in warnings), warnings)

    def test_no_free_slots_skips_upload(self):
        # У книги уже MAX_BOOK_PHOTOS фото — загружать нечего, в облако не ходим.
        existing = [f'book_photos/{i}.jpg' for i in range(MAX_BOOK_PHOTOS)]
        request = make_request(self.user, {'photos': make_files(count=2)})

        with patch('admin_panel.admin.storage_s3.is_enabled', return_value=True), \
                patch('admin_panel.admin.storage_s3.upload_book_photo') as upload:
            self.admin.save_model(request, self.book, make_form(existing), change=False)

        self.book.refresh_from_db()
        upload.assert_not_called()
        self.assertEqual(self.book.photos, existing)


@override_settings(**S3_SETTINGS)
class RemovedPhotoCleanupTests(TestCase):
    """Фото, снятые в форме или удалённые вместе с книгой, уходят из бакета.

    Проверяем решение администратора (какие ссылки ушли из `Book.photos`) и
    защиту от ложного удаления: файл, на который ещё ссылается другая книга,
    в бакете остаётся; ошибка облака не ломает сохранение; в S3 ходим только
    после коммита транзакции; на весь список — один запрос «кто ещё ссылается».
    """

    def setUp(self):
        self.user = User.objects.create_user('tester', password='secret')
        self.admin = ManualBookAdmin(ManualBook, AdminSite())
        self.book = ManualBook.objects.create(
            sku='T-2', title='Книга с фото', photos=[CLOUD_URL, OTHER_URL],
        )

    def save(self, photos, request=None):
        """Сохранить книгу с новым списком фото; вернуть мок удаления и запрос."""
        request = request or make_request(self.user, {})
        with patch('admin_panel.admin.storage_s3.is_enabled', return_value=True), \
                patch('admin_panel.admin.storage_s3.delete_book_photos',
                      return_value=([], [])) as delete, \
                self.captureOnCommitCallbacks(execute=True):
            self.admin.save_model(request, self.book, make_form(photos), change=True)
        self.book.refresh_from_db()
        return delete, request

    def test_removed_cloud_photo_is_deleted_from_bucket(self):
        delete, _ = self.save([OTHER_URL])  # CLOUD_URL сняли в форме

        delete.assert_called_once_with([CLOUD_URL])
        self.assertEqual(self.book.photos, [OTHER_URL])

    def test_kept_photos_are_not_deleted(self):
        delete, _ = self.save([CLOUD_URL, OTHER_URL])

        delete.assert_not_called()

    def test_removing_all_photos_deletes_every_file_in_one_batch(self):
        delete, _ = self.save([])

        delete.assert_called_once_with([CLOUD_URL, OTHER_URL])
        self.assertEqual(self.book.photos, [])

    def test_photo_referenced_by_other_book_is_kept(self):
        # Копия книги (или перенос с исходными именами) — файл ещё нужен.
        ManualBook.objects.create(sku='T-3', title='Копия', photos=[CLOUD_URL])

        delete, _ = self.save([OTHER_URL])

        delete.assert_not_called()
        self.assertEqual(self.book.photos, [OTHER_URL])

    def test_extra_photos_beyond_limit_are_deleted(self):
        # У старой книги фото больше лимита; в форме лишние убрали — их тоже
        # нужно удалить из облака, иначе останутся сиротами.
        extra = [
            'https://storage.yandexcloud.net/gory-knig/book_photos/T-2/extra-1.jpg',
            'https://storage.yandexcloud.net/gory-knig/book_photos/T-2/extra-2.jpg',
        ]
        self.book.photos = [CLOUD_URL, OTHER_URL, *extra]
        self.book.save(update_fields=['photos'])

        delete, _ = self.save([CLOUD_URL, OTHER_URL])

        delete.assert_called_once_with(extra)
        self.assertEqual(self.book.photos, [CLOUD_URL, OTHER_URL])

    def test_per_operation_limit_skips_rest_with_warning(self):
        request = make_request(self.user, {})
        with patch('admin_panel.admin.MAX_CLOUD_PHOTO_DELETES', 1), \
                patch('admin_panel.admin.storage_s3.is_enabled', return_value=True), \
                patch('admin_panel.admin.storage_s3.delete_book_photos',
                      return_value=([], [])) as delete, \
                self.captureOnCommitCallbacks(execute=True):
            self.admin.save_model(request, self.book, make_form([]), change=True)

        # Удаляем только первый в пределах лимита, про остальные — предупреждение.
        delete.assert_called_once_with([CLOUD_URL])
        warnings = [m.message for m in request._messages]
        self.assertTrue(any('не проверялись' in str(m) for m in warnings), warnings)

    def test_same_object_in_other_percent_encoding_is_kept(self):
        # Другая книга хранит тот же объект декодированной ссылкой — удалять
        # файл нельзя, иначе у неё сломается фото. Сравнение идёт по ключу,
        # а в запрос идут оба вида ссылки.
        encoded = (
            'https://storage.yandexcloud.net/gory-knig/'
            'book_photos/%D0%9A%D0%BD%D0%B8%D0%B3%D0%B0/a.jpg'
        )
        decoded = 'https://storage.yandexcloud.net/gory-knig/book_photos/Книга/a.jpg'
        self.book.photos = [encoded, OTHER_URL]
        self.book.save(update_fields=['photos'])
        ManualBook.objects.create(sku='T-4', title='Другая', photos=[decoded])

        delete, _ = self.save([OTHER_URL])

        delete.assert_not_called()
        self.assertEqual(self.book.photos, [OTHER_URL])

    def test_local_photo_removal_does_not_touch_network(self):
        # Локальный путь облако не обслуживает: в S3 не ходим и молчим.
        self.book.photos = [CLOUD_URL, 'book_photos/local.jpg']
        self.book.save(update_fields=['photos'])
        request = make_request(self.user, {})
        with patch('admin_panel.admin.storage_s3.is_enabled', return_value=True), \
                patch('admin_panel.storage_s3._get_client') as get_client, \
                self.captureOnCommitCallbacks(execute=True):
            self.admin.save_model(request, self.book, make_form([CLOUD_URL]), change=True)

        get_client.assert_not_called()
        self.assertEqual([m.message for m in request._messages], [])

    def test_cloud_error_shows_warning_and_keeps_save(self):
        request = make_request(self.user, {})
        with patch('admin_panel.admin.storage_s3.is_enabled', return_value=True), \
                patch(
                    'admin_panel.admin.storage_s3.delete_book_photos',
                    side_effect=PhotoStorageError('нет сети'),
                ), \
                self.assertLogs('admin_panel.admin', level='ERROR'), \
                self.captureOnCommitCallbacks(execute=True):
            self.admin.save_model(request, self.book, make_form([OTHER_URL]), change=True)

        self.book.refresh_from_db()
        # Книга сохранена с новым списком фото, несмотря на ошибку облака.
        self.assertEqual(self.book.photos, [OTHER_URL])
        warnings = [m.message for m in request._messages]
        self.assertTrue(any('из облака' in str(m) for m in warnings), warnings)

    def test_cloud_delete_waits_for_commit(self):
        # Откат транзакции: фото в БД вернулись, файлы в бакете должны быть целы.
        request = make_request(self.user, {})
        with patch('admin_panel.admin.storage_s3.is_enabled', return_value=True), \
                patch('admin_panel.admin.storage_s3.delete_book_photos') as delete:
            with self.assertRaises(RuntimeError):
                with transaction.atomic():
                    self.admin.save_model(
                        request, self.book, make_form([OTHER_URL]), change=True,
                    )
                    raise RuntimeError('откат')

        delete.assert_not_called()
        self.book.refresh_from_db()
        self.assertEqual(self.book.photos, [CLOUD_URL, OTHER_URL])

    def test_reference_check_is_one_query_for_whole_batch(self):
        # Сколько бы фото ни сняли, «кто ещё ссылается» — один запрос `@>`.
        self.book.photos = [
            f'https://storage.yandexcloud.net/gory-knig/book_photos/T-2/x{i}.jpg'
            for i in range(5)
        ]
        self.book.save(update_fields=['photos'])
        request = make_request(self.user, {})
        # captureOnCommitCallbacks — внутри CaptureQueriesContext: колбэк
        # выполняется при выходе из контекста, запросы должны быть уже захвачены.
        with CaptureQueriesContext(connection) as queries, \
                patch('admin_panel.admin.storage_s3.is_enabled', return_value=True), \
                patch('admin_panel.admin.storage_s3.delete_book_photos',
                      return_value=([], [])) as delete, \
                self.captureOnCommitCallbacks(execute=True):
            self.admin.save_model(request, self.book, make_form([]), change=True)

        reference_queries = [q['sql'] for q in queries if '@>' in q['sql']]
        self.assertEqual(len(reference_queries), 1, reference_queries)
        delete.assert_called_once()
        self.assertEqual(len(delete.call_args.args[0]), 5)

    def test_non_string_photo_values_do_not_break_save(self):
        # Мусор в JSON (не строка) не должен ронять сохранение и уборку.
        self.book.photos = [CLOUD_URL, {'weird': 1}]
        self.book.save(update_fields=['photos'])

        delete, _ = self.save([OTHER_URL])

        delete.assert_called_once_with([CLOUD_URL])

    def test_disabled_cloud_does_not_query_db_or_s3(self):
        # PHOTO_S3_ENABLED=False (локальная разработка): ни запроса `@>`,
        # ни обращения к бакету, ни предупреждений администратору.
        request = make_request(self.user, {})
        with patch('admin_panel.admin.storage_s3.is_enabled', return_value=False), \
                patch('admin_panel.admin.storage_s3.delete_book_photos') as delete, \
                CaptureQueriesContext(connection) as queries, \
                self.captureOnCommitCallbacks(execute=True):
            self.admin.save_model(request, self.book, make_form([]), change=True)

        delete.assert_not_called()
        self.assertFalse([q['sql'] for q in queries if '@>' in q['sql']])
        self.assertEqual([m.message for m in request._messages], [])

    def test_large_removal_is_chunked(self):
        # Большой список режется на пачки: на пачку — свой запрос и своё удаление.
        urls = [
            f'https://storage.yandexcloud.net/gory-knig/book_photos/T-2/c{i}.jpg'
            for i in range(3)
        ]
        self.book.photos = urls
        self.book.save(update_fields=['photos'])
        request = make_request(self.user, {})
        with patch('admin_panel.admin.CLOUD_PHOTO_BATCH', 2), \
                patch('admin_panel.admin.storage_s3.is_enabled', return_value=True), \
                patch('admin_panel.admin.storage_s3.delete_book_photos',
                      return_value=([], [])) as delete, \
                self.captureOnCommitCallbacks(execute=True):
            self.admin.save_model(request, self.book, make_form([]), change=True)

        self.assertEqual(delete.call_count, 2)
        self.assertEqual(delete.call_args_list[0].args[0], urls[:2])
        self.assertEqual(delete.call_args_list[1].args[0], urls[2:])

    def test_new_book_does_not_delete_anything(self):
        # Создание (и копирование через ManualBookAdmin) не должно трогать
        # файлы по ссылкам, которые перечислены в форме.
        new_book = ManualBook(sku='T-9', title='Новая книга')
        request = make_request(self.user, {})
        with patch('admin_panel.admin.storage_s3.is_enabled', return_value=True), \
                patch('admin_panel.admin.storage_s3.delete_book_photos') as delete, \
                self.captureOnCommitCallbacks(execute=True):
            self.admin.save_model(request, new_book, make_form([CLOUD_URL]), change=False)

        delete.assert_not_called()
        new_book.refresh_from_db()
        self.assertEqual(new_book.photos, [CLOUD_URL])

    def test_deleting_book_removes_its_cloud_photos(self):
        request = make_request(self.user, {})
        with patch('admin_panel.admin.storage_s3.is_enabled', return_value=True), \
                patch('admin_panel.admin.storage_s3.delete_book_photos',
                      return_value=([], [])) as delete, \
                self.captureOnCommitCallbacks(execute=True):
            self.admin.delete_model(request, self.book)

        delete.assert_called_once_with([CLOUD_URL, OTHER_URL])
        self.assertFalse(ManualBook.objects.filter(pk=self.book.pk).exists())

    def test_deleting_book_keeps_photo_of_other_book(self):
        ManualBook.objects.create(sku='T-3', title='Копия', photos=[CLOUD_URL])
        request = make_request(self.user, {})

        with patch('admin_panel.admin.storage_s3.is_enabled', return_value=True), \
                patch('admin_panel.admin.storage_s3.delete_book_photos',
                      return_value=([], [])) as delete, \
                self.captureOnCommitCallbacks(execute=True):
            self.admin.delete_model(request, self.book)

        delete.assert_called_once_with([OTHER_URL])

    def test_bulk_delete_removes_cloud_photos(self):
        request = make_request(self.user, {})
        queryset = ManualBook.objects.filter(pk=self.book.pk)
        with patch('admin_panel.admin.storage_s3.is_enabled', return_value=True), \
                patch('admin_panel.admin.storage_s3.delete_book_photos',
                      return_value=([], [])) as delete, \
                self.captureOnCommitCallbacks(execute=True):
            self.admin.delete_queryset(request, queryset)

        delete.assert_called_once_with([CLOUD_URL, OTHER_URL])
        self.assertFalse(ManualBook.objects.filter(pk=self.book.pk).exists())

    def test_bulk_delete_keeps_photo_referenced_by_survivor(self):
        ManualBook.objects.create(sku='T-3', title='Копия', photos=[CLOUD_URL])
        request = make_request(self.user, {})
        queryset = ManualBook.objects.filter(pk=self.book.pk)

        with patch('admin_panel.admin.storage_s3.is_enabled', return_value=True), \
                patch('admin_panel.admin.storage_s3.delete_book_photos',
                      return_value=([], [])) as delete, \
                self.captureOnCommitCallbacks(execute=True):
            self.admin.delete_queryset(request, queryset)

        delete.assert_called_once_with([OTHER_URL])

    def test_bulk_delete_is_chunked(self):
        # Массовое удаление идёт пачками книг: фото уходят в облако по пачке,
        # а не одной кучей в конце.
        extra_urls = [
            f'https://storage.yandexcloud.net/gory-knig/book_photos/T-2/k{i}.jpg'
            for i in range(2)
        ]
        extra_books = [
            ManualBook.objects.create(sku=f'C-{i}', title=f'Книга {i}', photos=[url])
            for i, url in enumerate(extra_urls)
        ]
        pks = [self.book.pk, *[book.pk for book in extra_books]]
        request = make_request(self.user, {})
        queryset = ManualBook.objects.filter(pk__in=pks)

        with patch('admin_panel.admin.DELETE_QUERYSET_CHUNK', 2), \
                patch('admin_panel.admin.storage_s3.is_enabled', return_value=True), \
                patch('admin_panel.admin.storage_s3.delete_book_photos',
                      return_value=([], [])) as delete, \
                self.captureOnCommitCallbacks(execute=True):
            self.admin.delete_queryset(request, queryset)

        self.assertEqual(delete.call_count, 2)
        deleted_urls = {
            url for call in delete.call_args_list for url in call.args[0]
        }
        self.assertEqual(deleted_urls, {CLOUD_URL, OTHER_URL, *extra_urls})
        self.assertFalse(ManualBook.objects.filter(pk__in=pks).exists())

    def test_bulk_delete_works_for_deferred_photos_queryset(self):
        # EksmoBookAdmin.get_queryset() делает defer('photos') — массовое
        # удаление не должно на этом ломаться.
        eksmo_admin = EksmoBookAdmin(EksmoBook, AdminSite())
        self.book.source = Book.SOURCE_EKSMO
        self.book.save(update_fields=['source'])
        request = make_request(self.user, {})
        queryset = eksmo_admin.get_queryset(request).filter(pk=self.book.pk)

        with patch('admin_panel.admin.storage_s3.is_enabled', return_value=True), \
                patch('admin_panel.admin.storage_s3.delete_book_photos',
                      return_value=([], [])) as delete, \
                self.captureOnCommitCallbacks(execute=True):
            eksmo_admin.delete_queryset(request, queryset)

        delete.assert_called_once_with([CLOUD_URL, OTHER_URL])


class PhotoFormatValidationTests(TestCase):
    """Формат файла проверяется до облака и до локального fallback."""

    def setUp(self):
        self.user = User.objects.create_user('tester', password='secret')
        self.admin = ManualBookAdmin(ManualBook, AdminSite())
        self.book = ManualBook(sku='T-5', title='Книга')

    def test_broken_zip_is_rejected_before_cloud_and_local(self):
        # .zip принимается, но битый архив не должен ни в облако, ни в media/.
        request = make_request(self.user, {'photos': make_files(name='archive.zip')})
        with patch('admin_panel.admin.storage_s3.is_enabled', return_value=True), \
                patch('admin_panel.admin.storage_s3.upload_book_photo') as upload, \
                patch('admin_panel.admin.default_storage') as storage:
            self.admin.save_model(request, self.book, make_form(), change=False)

        upload.assert_not_called()
        storage.save.assert_not_called()
        self.book.refresh_from_db()
        self.assertEqual(self.book.photos, [])
        warnings = [str(m.message) for m in request._messages]
        self.assertTrue(any('не распакован' in w for w in warnings), warnings)

    def test_broken_zip_is_rejected_when_cloud_disabled(self):
        # Локальный режим тоже не должен сохранять архив как «фото».
        request = make_request(self.user, {'photos': make_files(name='archive.zip')})
        with patch('admin_panel.admin.storage_s3.is_enabled', return_value=False), \
                patch('admin_panel.admin.default_storage') as storage:
            self.admin.save_model(request, self.book, make_form(), change=False)

        storage.save.assert_not_called()
        self.book.refresh_from_db()
        self.assertEqual(self.book.photos, [])

    def test_valid_file_still_saved_next_to_rejected_one(self):
        files = make_files(name='ok.jpg') + make_files(name='bad.zip')
        request = make_request(self.user, {'photos': files})
        with patch('admin_panel.admin.storage_s3.is_enabled', return_value=True), \
                patch('admin_panel.admin.storage_s3.upload_book_photo',
                      return_value=CLOUD_URL) as upload:
            self.admin.save_model(request, self.book, make_form(), change=False)

        self.assertEqual(upload.call_count, 1)
        self.book.refresh_from_db()
        self.assertEqual(self.book.photos, [CLOUD_URL])

class ZipUploadTests(TestCase):
    """ZIP с фотографиями: распаковка перед облаком, лимит и предупреждения."""

    def setUp(self):
        self.user = User.objects.create_user('tester', password='secret')
        self.admin = ManualBookAdmin(ManualBook, AdminSite())
        self.book = ManualBook(sku='T-6', title='Книга с архивом')

    def test_zip_images_uploaded_to_cloud_as_separate_files(self):
        files = make_zip_files([
            ('image-2.jpeg', b'second'),
            ('image-1.jpeg', b'first'),
        ])
        request = make_request(self.user, {'photos': files})

        with patch('admin_panel.admin.storage_s3.is_enabled', return_value=True), \
                patch('admin_panel.admin.storage_s3.upload_book_photo',
                      side_effect=[CLOUD_URL, OTHER_URL]) as upload:
            self.admin.save_model(request, self.book, make_form(), change=False)

        self.book.refresh_from_db()
        self.assertEqual(self.book.photos, [CLOUD_URL, OTHER_URL])
        # В облако уходили картинки из архива (в естественном порядке имён),
        # а не сам .zip; ссылок на zip в photos нет.
        self.assertEqual(
            [call.args[0].name for call in upload.call_args_list],
            ['image-1.jpeg', 'image-2.jpeg'],
        )
        self.assertFalse(any(str(p).endswith('.zip') for p in self.book.photos))

    def test_zip_respects_free_slots_and_warns(self):
        existing = [f'book_photos/{i}.jpg' for i in range(MAX_BOOK_PHOTOS - 1)]
        files = make_zip_files([
            ('image-1.jpg', b'a'),
            ('image-2.jpg', b'b'),
            ('image-3.jpg', b'c'),
        ])
        request = make_request(self.user, {'photos': files})

        with patch('admin_panel.admin.storage_s3.is_enabled', return_value=True), \
                patch('admin_panel.admin.storage_s3.upload_book_photo',
                      return_value=CLOUD_URL) as upload:
            self.admin.save_model(request, self.book, make_form(existing), change=False)

        self.book.refresh_from_db()
        self.assertEqual(upload.call_count, 1)
        self.assertEqual(len(self.book.photos), MAX_BOOK_PHOTOS)
        warnings = [str(m.message) for m in request._messages]
        self.assertTrue(any('первые 1 из 3' in w for w in warnings), warnings)

    def test_zip_falls_back_to_local_when_cloud_disabled(self):
        files = make_zip_files([('a.jpg', b'a'), ('b.png', b'b')])
        request = make_request(self.user, {'photos': files})

        with patch('admin_panel.admin.storage_s3.is_enabled', return_value=False), \
                patch('admin_panel.admin.storage_s3.upload_book_photo') as upload, \
                patch('admin_panel.admin.default_storage') as storage:
            storage.save.side_effect = ['book_photos/l1.jpg', 'book_photos/l2.png']
            self.admin.save_model(request, self.book, make_form(), change=False)

        upload.assert_not_called()
        self.assertEqual(storage.save.call_count, 2)
        # Локально сохраняются картинки с их расширениями, а не архив.
        saved_paths = [call.args[0] for call in storage.save.call_args_list]
        self.assertTrue(saved_paths[0].endswith('.jpg'))
        self.assertTrue(saved_paths[1].endswith('.png'))
        self.book.refresh_from_db()
        self.assertEqual(self.book.photos, ['book_photos/l1.jpg', 'book_photos/l2.png'])

    def test_zip_with_non_images_warns_and_uploads_images(self):
        files = make_zip_files([('photo.jpg', b'img'), ('readme.txt', b'text')])
        request = make_request(self.user, {'photos': files})

        with patch('admin_panel.admin.storage_s3.is_enabled', return_value=True), \
                patch('admin_panel.admin.storage_s3.upload_book_photo',
                      return_value=CLOUD_URL) as upload:
            self.admin.save_model(request, self.book, make_form(), change=False)

        upload.assert_called_once()
        warnings = [str(m.message) for m in request._messages]
        self.assertTrue(any('не-изображений' in w for w in warnings), warnings)

    def test_zip_without_images_shows_warning_and_uploads_nothing(self):
        files = make_zip_files([('readme.txt', b'text')])
        request = make_request(self.user, {'photos': files})

        with patch('admin_panel.admin.storage_s3.is_enabled', return_value=True), \
                patch('admin_panel.admin.storage_s3.upload_book_photo') as upload, \
                patch('admin_panel.admin.default_storage') as storage:
            self.admin.save_model(request, self.book, make_form(), change=False)

        upload.assert_not_called()
        storage.save.assert_not_called()
        warnings = [str(m.message) for m in request._messages]
        self.assertTrue(
            any('не распакован' in w and 'нет изображений' in w for w in warnings),
            warnings,
        )

    def test_zip_and_plain_photo_are_both_uploaded(self):
        files = make_zip_files([('a.jpg', b'a')]) + make_files(name='plain.jpg')
        request = make_request(self.user, {'photos': files})

        with patch('admin_panel.admin.storage_s3.is_enabled', return_value=True), \
                patch('admin_panel.admin.storage_s3.upload_book_photo',
                      side_effect=[CLOUD_URL, OTHER_URL]) as upload:
            self.admin.save_model(request, self.book, make_form(), change=False)

        self.assertEqual(upload.call_count, 2)
        # Архив разворачивается на своём месте: сначала его фото, потом обычный файл.
        self.assertEqual(
            [call.args[0].name for call in upload.call_args_list],
            ['a.jpg', 'plain.jpg'],
        )
        self.book.refresh_from_db()
        self.assertEqual(self.book.photos, [CLOUD_URL, OTHER_URL])

