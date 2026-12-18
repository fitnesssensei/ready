"""Привязка фото из выгрузки магазинов (`shops/`) к книгам «Книги из Ozon».

Структура выгрузки, которую готовит парсер магазинов:

    shops/<магазин>/<папка книги>/01.jpg, 02.jpg, ..., info.json

Книга ищется по `артикул_продавца` из `info.json` — это `Book.sku` (то же
значение, что в `books.json`), поэтому матч точный: 1902/1902 в выгрузке.
По `name` ищем только запасным вариантом: там название сырое («Название |
Автор»), а в `Book.title` оно уже почищено `clean_book_title` и совпадает
лишь у части книг (75 из 832 на проверке 18.12.2026).
Чужие источники скрипт не трогает: ищет только `source='ozon'`.

CLI — `attach_ozon_photos.py` в корне проекта, тесты — `tests_attach_ozon_photos.py`.
"""

import json
import os
from pathlib import Path

from . import storage_s3
from .constants import MAX_BOOK_PHOTOS, SOURCE_OZON
from .models import Book

PHOTO_EXTENSIONS = ('.jpg', '.jpeg', '.png')


def scan_shops(root='shops'):
    """Все папки книг с фото: список {name, sku, shop, folder, photos}.

    Битая или неполная папка (нет `info.json`, нет картинок) просто пропускается:
    выгрузка собирается обходом сайта, и одна сломанная книга не должна ронять
    прогон по остальным.
    """
    entries = []
    root = Path(root)
    if not root.is_dir():
        return entries

    for shop_dir in sorted(path for path in root.iterdir() if path.is_dir()):
        for folder in sorted(path for path in shop_dir.iterdir() if path.is_dir()):
            info_path = folder / 'info.json'
            if not info_path.is_file():
                continue
            try:
                info = json.loads(info_path.read_text(encoding='utf-8'))
            except (OSError, json.JSONDecodeError):
                continue
            name = (info.get('name') or '').strip()
            photos = sorted(
                str(path) for path in folder.iterdir()
                if path.is_file()
                and path.suffix.lower() in PHOTO_EXTENSIONS
                # Скрытые файлы — служебные (macOS кладёт рядом «._01.jpg»):
                # это не картинки, в облако их отправлять нельзя.
                and not path.name.startswith('.')
            )
            if not name or not photos:
                continue
            entries.append({
                'name': name,
                # Артикул продавца из выгрузки = Book.sku; пустая строка, если
                # поля в info.json нет (старые папки) — тогда ищем по названию.
                'sku': str(info.get('артикул_продавца') or '').strip(),
                'shop': shop_dir.name,
                'folder': str(folder),
                # Лимит админки: больше фото у книги всё равно не сохранится.
                'photos': photos[:MAX_BOOK_PHOTOS],
            })
    return entries


def _find_book(entry):
    """Книга Ozon для папки выгрузки: по `sku`, иначе по названию.

    `sku` надёжнее: в `info.json` название сырое («Название | Автор»), а в БД
    оно уже почищено `clean_book_title`. Название осталось запасным вариантом
    для папок без `артикул_продавца`.
    """
    sku = entry.get('sku')
    if sku:
        book = Book.objects.filter(source=SOURCE_OZON, sku=sku).first()
        if book is not None:
            return book
    return Book.objects.filter(source=SOURCE_OZON, title=entry['name']).first()


def attach_photos(entries, dry_run=False, limit=None):
    """Заливает фото в облако и записывает ссылки в `Book.photos`.

    Файлы кладутся под ключ `book_photos/<папка книги>/<исходное имя>`: повторный
    прогон перезаписывает те же объекты и не плодит копии. Отчёт — словарь со
    счётчиками и списком ошибок (одна книга не роняет остальные).
    """
    selected = entries[:limit] if limit else entries
    stats = {
        'entries': len(selected),
        'books': 0,
        'photos': 0,
        'missing_book': 0,
        'errors': [],
    }

    for entry in selected:
        book = _find_book(entry)
        if book is None:
            stats['missing_book'] += 1
            continue

        if dry_run:
            stats['books'] += 1
            stats['photos'] += len(entry['photos'])
            continue

        urls = []
        for path in entry['photos']:
            try:
                with open(path, 'rb') as source:
                    key = storage_s3.build_object_key(
                        book, os.path.basename(path), unique=False,
                    )
                    urls.append(storage_s3.upload_book_photo(source, book, key=key))
            except (OSError, storage_s3.PhotoStorageError) as error:
                stats['errors'].append(f"{entry['name']}: {error}")

        if urls:
            book.photos = urls
            book.save(update_fields=['photos', 'updated_at'])
            stats['books'] += 1
            stats['photos'] += len(urls)

    return stats
