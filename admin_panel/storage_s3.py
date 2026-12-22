"""Загрузка фотографий книг в Yandex Object Storage (S3-совместимый API).

Модуль отвечает только за транспорт: принимает файл, кладёт объект в бакет
и возвращает публичный https-URL. Такой URL отдаёт сам файл (`image/jpeg`)
без авторизации и капчи, поэтому подходит для Ozon — в отличие от публичных
ссылок Яндекс Диска. Обратная операция — `delete_book_photo()` (один файл) и
`delete_book_photos()` (пачка через `delete_objects`): по публичной ссылке из
`Book.photos` удаляют объект из бакета, локальные пути и чужие URL не трогают.

Особенности реализации:
- клиент boto3 создаётся лениво и один раз на процесс (`lru_cache`);
- таймауты и повторы берутся из настроек `YC_S3_TIMEOUT` / `YC_S3_MAX_ATTEMPTS`,
  чтобы недоступность облака не подвешивала сохранение книги в админке;
- любые ошибки boto3 заворачиваются в `PhotoStorageError` с понятным текстом,
  а решение «сохранить локально / показать предупреждение» принимает вызывающий
  код (BookAdmin), а не этот модуль.
"""

import io
import logging
import mimetypes
import re
import uuid
from functools import lru_cache
from urllib.parse import quote, unquote

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from django.conf import settings

logger = logging.getLogger(__name__)

# Расширения, которые считаем фотографиями книги. Остальные не принимаем:
# лучше явная ошибка, чем объект с неверным Content-Type в бакете.
ALLOWED_EXTENSIONS = {'jpg', 'jpeg', 'png', 'webp', 'gif'}

# Имена объектов уникальны (uuid), поэтому контент можно кешировать «навсегда».
CACHE_CONTROL = 'public, max-age=31536000, immutable'

# Все фото книг лежат под этим префиксом; чужие ключи бакета не удаляем.
PHOTO_KEY_PREFIX = 'book_photos/'

# Превью фото (шаг 2 плана веса витрины): WebP шириной до 480px лежит
# в подпапке `thumbs` рядом с оригиналом. Витрина берёт его из поля `thumbs`
# API; если превью ещё не собрано — грузит оригинал (запасной путь).
THUMB_DIR = 'thumbs'
THUMB_WIDTH = 480
THUMB_QUALITY = 75


class PhotoStorageError(Exception):
    """Ошибка загрузки фото в Object Storage: сеть, права, квота, настройки."""


def is_enabled():
    """Включена ли загрузка в облако и заполнены ли бакет и ключи.

    Отдельная функция нужна и админке (решает, куда сохранять), и тестам.
    Пустые ключи в .env — самая частая причина 403, поэтому проверяем их явно.
    """
    return bool(
        settings.PHOTO_S3_ENABLED
        and settings.YC_S3_BUCKET
        and settings.YC_S3_ACCESS_KEY
        and settings.YC_S3_SECRET_KEY
    )


def _force_connection_close(request, **kwargs):
    """Просит S3 закрыть соединение после ответа (`Connection: close`).

    Яндекс Object Storage закрывает idle keep-alive соединения, а пул urllib3
    потом подвисал на уже закрытом сокете (видно как CLOSE-WAIT) до
    read-timeout — сборка превью залипала на десятки секунд на фото.
    С этим заголовком каждый запрос идёт по свежему соединению: +хендшейк,
    зато нет зависаний (замер: ~5 фото/с без залипаний).
    """
    request.headers['Connection'] = 'close'


@lru_cache(maxsize=1)
def _get_client():
    """S3-клиент Яндекс Облака. Кешируется: создание клиента небесплатно.

    В тестах подменяется через `patch('admin_panel.storage_s3._get_client')`,
    поэтому реальная сеть в тестах не используется.
    """
    client = boto3.client(
        's3',
        endpoint_url=settings.YC_S3_ENDPOINT,
        region_name=settings.YC_S3_REGION,
        aws_access_key_id=settings.YC_S3_ACCESS_KEY,
        aws_secret_access_key=settings.YC_S3_SECRET_KEY,
        config=Config(
            signature_version='s3v4',
            # path-style даёт ссылки вида https://storage.yandexcloud.net/<bucket>/<key>
            # — ровно то, что мы строим в build_public_url().
            s3={'addressing_style': 'path'},
            connect_timeout=settings.YC_S3_TIMEOUT,
            read_timeout=settings.YC_S3_TIMEOUT,
            # Повторы на 429/5xx и сетевых ошибках делает сам botocore.
            retries={'max_attempts': settings.YC_S3_MAX_ATTEMPTS, 'mode': 'standard'},
        ),
    )
    # Каждый запрос — по свежему соединению: keep-alive до S3 у нас залипает.
    client.meta.events.register('before-send.s3.*', _force_connection_close)
    return client


# Всё, что не буквы/цифры/точка/дефис/подчёркивание, превращаем в дефис:
# артикулы бывают с пробелами, кириллицей и слэшами, а слэш создал бы лишний уровень.
_SKU_RE = re.compile(r'[^A-Za-z0-9._-]+')
# Латинские буквы в папке — признак читаемого артикула («AB-12»).
_ASCII_LETTER_RE = re.compile(r'[A-Za-z]')


def _book_folder(book):
    """Папка книги внутри бакета: артикул, иначе `id-<pk>`.

    Папка на книгу нужна, чтобы в бакете можно было глазами найти фото
    конкретной книги, не открывая админку.

    Годится артикул с латинскими буквами («AB-12») и чисто цифровой
    («11560» — такие есть у Ozon): и папка, и имя читаемые. Кириллический
    артикул после чистки превращается в огрызок («Книга 1» → «1»), поэтому
    для него — `id-<pk>`, он всегда осмысленный.
    """
    sku = (getattr(book, 'sku', '') or '').strip()
    folder = _SKU_RE.sub('-', sku).strip('-._')
    readable = _ASCII_LETTER_RE.search(folder) or (folder and sku.isascii())
    if not folder or not readable:
        folder = f'id-{book.pk}' if getattr(book, 'pk', None) else 'id-new'
    return folder[:60]


def build_object_key(book, filename, unique=True):
    """Собирает ключ объекта: `book_photos/<папка книги>/<имя>.<ext>`.

    unique=True (обычная загрузка из админки): имя — uuid, чтобы новое фото
    не перезаписало старое и объект можно было кешировать навсегда.

    unique=False (перенос существующих файлов командой): сохраняем исходное имя
    (только чистим опасные символы), чтобы повторный запуск команды
    перезаписывал тот же объект, а не плодил копии.
    """
    if filename and '/' in filename:
        filename = filename.rsplit('/', 1)[-1]
    ext = filename.rsplit('.', 1)[-1].lower() if '.' in filename else ''
    if ext not in ALLOWED_EXTENSIONS:
        raise PhotoStorageError(f'Неподдерживаемый формат файла: {filename!r}')

    if unique:
        name = f'{uuid.uuid4().hex}.{ext}'
    else:
        # Точка сохраняется: имя вида «01.jpg» остаётся читаемым.
        # Крайние дефисы убираем, чтобы не получать ключи вида «-1.jpg».
        name = re.sub(r'[^A-Za-z0-9._-]+', '-', filename).strip('-._') or f'photo.{ext}'

    return f'book_photos/{_book_folder(book)}/{name}'


def build_public_url(key):
    """Публичная ссылка на объект.

    Кириллицу и не-ASCII в папке кодируем: браузеры её поймут, а Ozon
    получает корректный URL без пробелов.
    """
    base = (settings.YC_S3_PUBLIC_BASE_URL or '').rstrip('/')
    if not base:
        raise PhotoStorageError('Не задан YC_S3_PUBLIC_BASE_URL (или YC_S3_BUCKET)')
    return f'{base}/{quote(key, safe="/")}'


def object_key_from_photo_url(url):
    """Ключ объекта, если ссылка ведёт в наш бакет; иначе None.

    В `Book.photos` лежат и облачные ссылки, и локальные пути (`book_photos/...`),
    и теоретически чужие URL. Удалять в бакете можно только своё, поэтому
    ссылка должна начинаться с публичной базы бакета (`YC_S3_PUBLIC_BASE_URL`).
    Ключ из ссылки раскодируется: `build_public_url()` экранирует кириллицу.
    `?query` и `#fragment` отрезаются (в ключ они не входят), а сегменты `..`
    отбраковываются: такой URL не мог родить `build_public_url()`.
    """
    if not isinstance(url, str):
        return None
    base = (settings.YC_S3_PUBLIC_BASE_URL or '').rstrip('/')
    if not base:
        return None
    prefix = f'{base}/'
    if not url.startswith(prefix):
        return None
    rest = url[len(prefix):].split('#', 1)[0].split('?', 1)[0]
    key = unquote(rest)
    if not key:
        return None
    if '..' in key.split('/'):
        logger.warning('Ссылка на фото содержит «..», в бакете не ищем: %s', url)
        return None
    if not key.startswith(PHOTO_KEY_PREFIX):
        # В бакете лежат только фото книг; ключ из другой «папки» (опечатка,
        # ручная правка JSON) — не повод что-то удалять.
        logger.warning('Ссылка ведёт не в %s, не трогаем: %s', PHOTO_KEY_PREFIX, url)
        return None
    return key


def resolve_photo_url(photo_path, base_url=None):
    """Полная ссылка на фото — для админки, превью и экспорта в Ozon.

    В `Book.photos` теперь могут лежать два вида значений:
    - абсолютные ссылки `https://storage.yandexcloud.net/...` (фото уже в облаке);
    - относительные пути `book_photos/<uuid>.jpg` (старые книги и локальный режим).

    Абсолютные отдаём как есть, относительные дополняем базой media —
    ровно как это делал прежний код (`MEDIA_BASE_URL` + путь).
    """
    if not photo_path:
        return ''
    if photo_path.startswith(('http://', 'https://')):
        return photo_path
    base = settings.MEDIA_BASE_URL if base_url is None else base_url
    return f'{(base or "").rstrip("/")}/{photo_path.lstrip("/")}'


def upload_book_photo(uploaded_file, book, key=None):
    """Загружает фото книги в бакет и возвращает публичный URL.

    `key` можно передать явно — это нужно команде переноса существующих фото,
    которой важно попадать в тот же объект при повторном запуске.

    Ошибки сети, прав и квоты превращаются в `PhotoStorageError`:
    текст исключения попадает в лог и в сообщение админки.
    """
    if not is_enabled():
        raise PhotoStorageError(
            'Загрузка в Object Storage выключена: проверьте PHOTO_S3_ENABLED и ключи в .env'
        )

    key = key or build_object_key(book, uploaded_file.name)
    content_type = mimetypes.guess_type(uploaded_file.name)[0] or 'application/octet-stream'

    try:
        # Файл мог быть прочитан раньше (например, при валидации формы) — сбрасываем курсор.
        uploaded_file.seek(0)
        _get_client().put_object(
            Bucket=settings.YC_S3_BUCKET,
            Key=key,
            Body=uploaded_file.read(),
            ContentType=content_type,
            CacheControl=CACHE_CONTROL,
        )
    except (ClientError, BotoCoreError) as exc:
        logger.exception('Не удалось загрузить фото в Object Storage: %s', key)
        raise PhotoStorageError(f'Ошибка загрузки фото в облако: {exc}') from exc

    url = build_public_url(key)
    logger.debug('Фото загружено в Object Storage: %s', url)
    return url


def thumb_key_for(key):
    """Ключ превью WebP для ключа оригинала.

    Правило: превью лежит в подпапке `thumbs` папки оригинала, имя-основа
    прежнее, расширение всегда `.webp`:
    `book_photos/6427/01.jpg` → `book_photos/6427/thumbs/01.webp`,
    `book_photos/x.jpg` → `book_photos/thumbs/x.webp`.
    Для ключей вне `book_photos/` (наш префикс) возвращает None.
    """
    if not isinstance(key, str) or not key.startswith(PHOTO_KEY_PREFIX):
        return None
    folder, _, name = key.rpartition('/')
    if not name:
        return None
    stem = name.rsplit('.', 1)[0] if '.' in name else name
    if not stem:
        return None
    return f'{folder}/{THUMB_DIR}/{stem}.webp'


def make_thumb(data, width=THUMB_WIDTH, quality=THUMB_QUALITY):
    """Превью WebP из байтов оригинала: ширина не больше `width`, без апскейла.

    EXIF-поворот применяется (иначе фото с телефона лягут на бок), прозрачность
    (PNG/WebP) сводится на белый фон — на витрине карточка непрозрачная.
    Ошибки Pillow превращаются в `PhotoStorageError`: вызывающий код решает,
    предупредить администратора или пропустить фото (команда).
    """
    try:
        from PIL import Image, ImageOps
    except ImportError as exc:  # pragma: no cover - Pillow есть в requirements
        raise PhotoStorageError('Не установлен Pillow: pip install Pillow') from exc

    try:
        image = Image.open(io.BytesIO(data))
        # JPEG сразу декодируем в уменьшенном масштабе (draft): фото с телефона
        # 4000+ px иначе декодируются и сжимаются в 480px по ~0.5 с на снимок.
        # Квадратная цель учитывает EXIF-поворот; для PNG/WebP draft — no-op.
        image.draft('RGB', (width, width))
        image = ImageOps.exif_transpose(image)
        if image.mode in ('RGBA', 'LA', 'P'):
            rgba = image.convert('RGBA')
            background = Image.new('RGB', rgba.size, (255, 255, 255))
            background.paste(rgba, mask=rgba.split()[-1])
            image = background
        elif image.mode != 'RGB':
            image = image.convert('RGB')
        # Апскейл не делаем: маленькое фото не должно расти и размываться.
        if image.width > width:
            height = max(1, round(image.height * width / image.width))
            image = image.resize((width, height), Image.LANCZOS)
        out = io.BytesIO()
        image.save(out, format='WEBP', quality=quality, method=4)
        return out.getvalue()
    except Exception as exc:
        raise PhotoStorageError(f'Не удалось сделать превью: {exc}') from exc


# Коды S3 «объекта нет»: так выглядит отсутствующее превью в head_object.
_NOT_FOUND_CODES = {'404', 'NoSuchKey', 'NotFound'}


def object_exists(key):
    """Есть ли объект в бакете (`head_object`). 404 — это False, остальное — ошибка.

    Нужна команде превью: по наличию `…/thumbs/NN.webp` она пропускает уже
    собранные превью и остаётся идемпотентной при повторном запуске.
    """
    try:
        _get_client().head_object(Bucket=settings.YC_S3_BUCKET, Key=key)
    except ClientError as exc:
        code = str((exc.response or {}).get('Error', {}).get('Code', ''))
        if code in _NOT_FOUND_CODES:
            return False
        logger.exception('Не удалось проверить объект в Object Storage: %s', key)
        raise PhotoStorageError(f'Ошибка проверки объекта в облаке: {exc}') from exc
    except BotoCoreError as exc:
        logger.exception('Не удалось проверить объект в Object Storage: %s', key)
        raise PhotoStorageError(f'Ошибка проверки объекта в облаке: {exc}') from exc
    return True


def download_book_photo(key):
    """Байты оригинала из бакета (`get_object`) — для команды сборки превью."""
    if not is_enabled():
        raise PhotoStorageError(
            'Загрузка в Object Storage выключена: проверьте PHOTO_S3_ENABLED и ключи в .env'
        )
    try:
        response = _get_client().get_object(Bucket=settings.YC_S3_BUCKET, Key=key)
        return response['Body'].read()
    except (ClientError, BotoCoreError) as exc:
        logger.exception('Не удалось скачать фото из Object Storage: %s', key)
        raise PhotoStorageError(f'Ошибка скачивания фото из облака: {exc}') from exc


def upload_book_thumb(photo_url, data, width=THUMB_WIDTH, quality=THUMB_QUALITY):
    """Делает превью WebP из оригинала и кладёт его рядом с оригиналом в бакете.

    `photo_url` — публичная ссылка на уже залитый оригинал: ключ превью
    выводится из неё (`thumb_key_for`), поэтому БД и лишние поля не нужны.
    Возвращает публичную ссылку на превью. Ошибки — `PhotoStorageError`.
    """
    key = object_key_from_photo_url(photo_url)
    if key is None:
        raise PhotoStorageError(f'Ссылка не ведёт в наш бакет: {photo_url!r}')
    if not is_enabled():
        raise PhotoStorageError(
            'Загрузка в Object Storage выключена: проверьте PHOTO_S3_ENABLED и ключи в .env'
        )
    thumb_key = thumb_key_for(key)
    if not thumb_key:
        raise PhotoStorageError(f'Из ключа {key!r} не получается ключ превью')

    body = make_thumb(data, width=width, quality=quality)
    try:
        _get_client().put_object(
            Bucket=settings.YC_S3_BUCKET,
            Key=thumb_key,
            Body=body,
            ContentType='image/webp',
            CacheControl=CACHE_CONTROL,
        )
    except (ClientError, BotoCoreError) as exc:
        logger.exception('Не удалось загрузить превью в Object Storage: %s', thumb_key)
        raise PhotoStorageError(f'Ошибка загрузки превью в облако: {exc}') from exc

    url = build_public_url(thumb_key)
    logger.debug('Превью загружено в Object Storage: %s', url)
    return url


def delete_book_photo(photo_url):
    """Удаляет объект из бакета по публичной ссылке из `Book.photos`.

    Возвращает True, если объект удалён; False — если ссылка не наша
    (локальный путь `book_photos/...` или чужой домен): такие файлы модулю
    не подчиняются, и в облако за ними ходить не нужно.

    Ошибки сети и прав превращаются в `PhotoStorageError` — решение показать
    предупреждение или проглотить принимает вызывающий код (админка), как и
    в `upload_book_photo()`. Отсутствующий объект ошибкой не считается:
    S3 отвечает на повторное удаление успехом.

    Админка удаляет пачкой через `delete_book_photos()`; эта функция — для
    разового удаления одного файла.
    """
    key = object_key_from_photo_url(photo_url)
    if key is None:
        return False
    if not is_enabled():
        raise PhotoStorageError(
            'Удаление из Object Storage выключено: проверьте PHOTO_S3_ENABLED и ключи в .env'
        )

    try:
        _get_client().delete_object(Bucket=settings.YC_S3_BUCKET, Key=key)
    except (ClientError, BotoCoreError) as exc:
        logger.exception('Не удалось удалить фото из Object Storage: %s', key)
        raise PhotoStorageError(f'Ошибка удаления фото из облака: {exc}') from exc

    logger.debug('Фото удалено из Object Storage: %s', key)
    return True


# delete_objects принимает не больше 1000 ключей за один запрос S3.
# Ровно столько же разрешает админка за одну операцию (constants.MAX_CLOUD_PHOTO_DELETES).
MAX_DELETE_OBJECTS = 1000


def delete_book_photos(photo_urls):
    """Удаляет из бакета пачку фото: пачками ключей через `delete_objects`.

    Возвращает `(deleted, failed)` — исходные ссылки, которые S3 подтвердил,
    и те, что удалить не удалось. Локальные пути и чужие URL молча
    пропускаются (как в `delete_book_photo()`): в облако за ними не ходим.

    В отличие от `delete_book_photo()`, ошибка запроса не превращается
    в исключение: ключи пачки попадают в `failed`, подробности — в лог.
    Так массовая уборка после удаления книг не роняет запрос админки.

    `Quiet: False` — просим S3 вернуть `Deleted` по каждому ключу; ключи,
    не попавшие ни в `Deleted`, ни в `Errors`, считаем неудалёнными.
    """
    urls_by_key = {}
    for url in photo_urls:
        key = object_key_from_photo_url(url)
        if key is not None:
            urls_by_key.setdefault(key, url)
    if not urls_by_key:
        return [], []
    if not is_enabled():
        raise PhotoStorageError(
            'Удаление из Object Storage выключено: проверьте PHOTO_S3_ENABLED и ключи в .env'
        )

    client = _get_client()
    keys = list(urls_by_key)
    deleted_keys, failed_keys = set(), set()
    for start in range(0, len(keys), MAX_DELETE_OBJECTS):
        chunk = keys[start:start + MAX_DELETE_OBJECTS]
        try:
            response = client.delete_objects(
                Bucket=settings.YC_S3_BUCKET,
                Delete={'Objects': [{'Key': key} for key in chunk], 'Quiet': False},
            )
        except (ClientError, BotoCoreError):
            logger.exception(
                'Не удалось удалить фото из Object Storage: пачка из %d ключей', len(chunk)
            )
            failed_keys.update(chunk)
            continue
        for item in response.get('Deleted', []):
            if item.get('Key') in urls_by_key:
                deleted_keys.add(item['Key'])
        for error in response.get('Errors', []):
            key = error.get('Key')
            logger.error(
                'Object Storage не удалил фото %s: %s %s',
                key, error.get('Code'), error.get('Message'),
            )
            if key in urls_by_key:
                failed_keys.add(key)

    # Ключ, про который S3 не сказал ничего, считаем неудалённым: лучше
    # показать предупреждение, чем молча оставить сироту в бакете.
    failed_keys.update(key for key in urls_by_key if key not in deleted_keys)
    # Порядок — как во входном списке: по нему удобно сверять тесты и логи.
    deleted = [url for key, url in urls_by_key.items() if key in deleted_keys]
    failed = [url for key, url in urls_by_key.items() if key in failed_keys]
    logger.debug(
        'Фото удалено из Object Storage: %d из %d', len(deleted), len(urls_by_key)
    )
    return deleted, failed
