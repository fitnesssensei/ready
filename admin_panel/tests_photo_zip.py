"""Тесты распаковки ZIP-архивов с фото (`admin_panel.photo_zip`).

Архив из админки распаковывается до загрузки в облако: проверяем порядок
картинок, отбрасывание служебного мусора, счётчик не-изображений и защиту
от «zip-бомбы» (число картинок и распакованный размер).
"""

import io
import zipfile
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase

from admin_panel import photo_zip


def make_zip(entries, name='photos.zip'):
    """Собирает zip в памяти: entries — список (имя в архиве, содержимое)."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as archive:
        for entry_name, data in entries:
            archive.writestr(entry_name, data)
    return SimpleUploadedFile(
        name, buffer.getvalue(), content_type='application/zip',
    )


class IsZipTests(SimpleTestCase):
    def test_detects_zip_extension_any_case(self):
        self.assertTrue(photo_zip.is_zip('photos.zip'))
        self.assertTrue(photo_zip.is_zip('PHOTOS.ZIP'))
        self.assertFalse(photo_zip.is_zip('photo.jpg'))
        self.assertFalse(photo_zip.is_zip(''))
        self.assertFalse(photo_zip.is_zip('zip'))


class ExtractZipImagesTests(SimpleTestCase):
    def test_extracts_images_in_natural_order(self):
        archive = make_zip([
            ('image-10.jpeg', b'ten'),
            ('image-2.jpeg', b'two'),
            ('image-1.jpeg', b'one'),
        ])

        files, skipped = photo_zip.extract_images(archive)

        self.assertEqual(
            [f.name for f in files],
            ['image-1.jpeg', 'image-2.jpeg', 'image-10.jpeg'],
        )
        self.assertEqual([f.read() for f in files], [b'one', b'two', b'ten'])
        self.assertEqual(skipped, 0)

    def test_ignores_macos_and_hidden_service_files(self):
        archive = make_zip([
            ('photos/img.jpg', b'img'),
            ('__MACOSX/photos/._img.jpg', b'junk'),
            ('.DS_Store', b'junk'),
            ('photos/.hidden.jpg', b'junk'),
            ('Thumbs.db', b'junk'),
        ])

        files, skipped = photo_zip.extract_images(archive)

        # Служебный мусор не считается «пропущенным» — о нём не предупреждаем.
        self.assertEqual([f.name for f in files], ['img.jpg'])
        self.assertEqual(skipped, 0)

    def test_counts_non_image_files(self):
        archive = make_zip([
            ('photo.jpg', b'img'),
            ('readme.txt', b'text'),
            ('notes.pdf', b'pdf'),
        ])

        files, skipped = photo_zip.extract_images(archive)

        self.assertEqual([f.name for f in files], ['photo.jpg'])
        self.assertEqual(skipped, 2)

    def test_strips_folders_from_names(self):
        archive = make_zip([('dir/sub/photo.PNG', b'img')])

        files, _ = photo_zip.extract_images(archive)

        self.assertEqual([f.name for f in files], ['photo.PNG'])
        self.assertEqual(files[0].read(), b'img')

    def test_broken_zip_raises(self):
        fake = SimpleUploadedFile('bad.zip', b'not a zip at all')

        with self.assertRaises(photo_zip.ZipPhotoError):
            photo_zip.extract_images(fake)

    def test_no_images_raises(self):
        archive = make_zip([('readme.txt', b'text')])

        with self.assertRaises(photo_zip.ZipPhotoError) as ctx:
            photo_zip.extract_images(archive)
        self.assertIn('нет изображений', str(ctx.exception))

    def test_empty_archive_raises(self):
        archive = make_zip([])

        with self.assertRaises(photo_zip.ZipPhotoError) as ctx:
            photo_zip.extract_images(archive)
        self.assertIn('нет изображений', str(ctx.exception))

    def test_empty_image_files_raise(self):
        archive = make_zip([('photo.jpg', b'')])

        with self.assertRaises(photo_zip.ZipPhotoError):
            photo_zip.extract_images(archive)

    def test_too_many_images_raises(self):
        archive = make_zip([
            (f'image-{i}.jpg', b'img') for i in range(3)
        ])

        with patch.object(photo_zip, 'MAX_ZIP_IMAGES', 2):
            with self.assertRaises(photo_zip.ZipPhotoError) as ctx:
                photo_zip.extract_images(archive)
        self.assertIn('больше 2', str(ctx.exception))

    def test_unpacked_size_limit_raises(self):
        archive = make_zip([('photo.jpg', b'x' * 20)])

        with patch.object(photo_zip, 'MAX_ZIP_UNPACKED_BYTES', 10):
            with self.assertRaises(photo_zip.ZipPhotoError) as ctx:
                photo_zip.extract_images(archive)
        self.assertIn('слишком большой', str(ctx.exception))

    def test_reads_file_from_current_position_reset(self):
        # Файл мог быть уже прочитан (валидация формы) — курсор сбрасываем сами.
        archive = make_zip([('photo.jpg', b'img')])
        archive.read()

        files, _ = photo_zip.extract_images(archive)

        self.assertEqual(len(files), 1)
