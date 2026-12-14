"""Распаковка ZIP-архивов с фотографиями книги (загрузка из админки).

В поле «фото» можно положить не только картинки, но и `.zip` (например,
пачку фото, скачанную с сайта). Архив распаковывается ДО загрузки в облако:
в бакет и в `media/` уходят обычные картинки, сам архив нигде не сохраняется.

Защита от «zip-бомбы»: ограничены число картинок и суммарный распакованный
размер. Служебный мусор архиваторов (`__MACOSX/`, `.DS_Store`, `Thumbs.db`,
скрытые файлы) пропускается молча, прочие файлы не-изображения считаются
в `skipped` — о них админка предупреждает отдельно.
"""

import re
import zipfile
from mimetypes import guess_type

from django.core.files.uploadedfile import SimpleUploadedFile

from .storage_s3 import ALLOWED_EXTENSIONS

ZIP_EXTENSION = 'zip'

# Больше в книгу всё равно не влезет (MAX_BOOK_PHOTOS = 30); запас нужен,
# чтобы сказать «в архиве слишком много фото», а не распаковывать сотни
# мегабайт впустую.
MAX_ZIP_IMAGES = 100
# Суммарный распакованный размер всех картинок архива.
MAX_ZIP_UNPACKED_BYTES = 200 * 1024 * 1024

# Служебные файлы архиваторов: в skipped не считаются.
_IGNORED_DIRS = ('__MACOSX/',)
_IGNORED_NAMES = {'.DS_Store', 'Thumbs.db', 'desktop.ini'}


class ZipPhotoError(Exception):
    """Архив не удалось принять: битый, слишком большой или без картинок."""


def is_zip(filename):
    """True для имени файла с расширением `.zip` (регистр не важен)."""
    return bool(filename) and '.' in filename and \
        filename.rsplit('.', 1)[-1].lower() == ZIP_EXTENSION


def _natural_key(text):
    """Порядок как у человека: image-2.jpeg раньше image-10.jpeg."""
    return [
        int(part) if part.isdigit() else part.lower()
        for part in re.split(r'(\d+)', text)
    ]


def _extension(name):
    return name.rsplit('.', 1)[-1].lower() if '.' in name else ''


def _is_ignored(info):
    path = info.filename.replace('\\', '/')
    if info.is_dir() or path.startswith(_IGNORED_DIRS) or '/__MACOSX/' in path:
        return True
    base = path.rsplit('/', 1)[-1]
    return base in _IGNORED_NAMES or base.startswith('.')


def extract_images(uploaded_file):
    """Достаёт из zip картинки: `(files, skipped)`.

    `files` — список `SimpleUploadedFile` с именами без путей, в естественном
    порядке имён внутри архива; `skipped` — сколько файлов не-изображений
    было в архиве (скрытые и служебные не считаются).

    Бросает `ZipPhotoError`: файл не читается как zip, картинок нет, картинок
    больше MAX_ZIP_IMAGES или распакованный размер больше MAX_ZIP_UNPACKED_BYTES.
    """
    try:
        uploaded_file.seek(0)
        archive = zipfile.ZipFile(uploaded_file)
    except (zipfile.BadZipFile, OSError, ValueError) as exc:
        raise ZipPhotoError(f'не читается как zip ({exc})') from exc

    with archive:
        images, skipped = [], 0
        for info in sorted(
            archive.infolist(), key=lambda item: _natural_key(item.filename)
        ):
            if _is_ignored(info):
                continue
            if _extension(info.filename) not in ALLOWED_EXTENSIONS:
                skipped += 1
                continue
            images.append(info)

        if not images:
            raise ZipPhotoError(
                'в архиве нет изображений (поддерживаются '
                + ', '.join(sorted(ALLOWED_EXTENSIONS)) + ')'
            )
        if len(images) > MAX_ZIP_IMAGES:
            raise ZipPhotoError(
                f'в архиве {len(images)} изображений — больше {MAX_ZIP_IMAGES} '
                'за один раз не распаковываем, разбейте архив на части'
            )
        declared = sum(info.file_size for info in images)
        if declared > MAX_ZIP_UNPACKED_BYTES:
            limit_mb = MAX_ZIP_UNPACKED_BYTES // (1024 * 1024)
            raise ZipPhotoError(
                f'архив слишком большой после распаковки (больше {limit_mb} МБ)'
            )

        files, read_total = [], 0
        for info in images:
            try:
                data = archive.read(info)
            except (zipfile.BadZipFile, OSError, RuntimeError, NotImplementedError) as exc:
                raise ZipPhotoError(
                    f'не удалось прочитать «{info.filename}»: {exc}'
                ) from exc
            # Размер в заголовке zip может врать — считаем фактически прочитанное.
            read_total += len(data)
            if read_total > MAX_ZIP_UNPACKED_BYTES:
                limit_mb = MAX_ZIP_UNPACKED_BYTES // (1024 * 1024)
                raise ZipPhotoError(
                    f'архив слишком большой после распаковки (больше {limit_mb} МБ)'
                )
            if not data:
                continue
            name = info.filename.replace('\\', '/').rsplit('/', 1)[-1]
            files.append(SimpleUploadedFile(
                name, data, content_type=guess_type(name)[0] or 'application/octet-stream',
            ))

        if not files:
            raise ZipPhotoError('в архиве нет изображений (файлы пустые)')
        return files, skipped
