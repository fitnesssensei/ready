# Частичный индекс под витрину «Горы книг».
#
# visible_books() (storefront/api.py) всегда фильтрует книги ровно по
# is_published=True, stock > 0, price > 0 — на проде это ~834 строки из
# 727 тыс. Индекс по (id) с INCLUDE (updated_at) покрывает:
#   * COUNT + MAX(updated_at) — отпечаток каталога (index-only scan);
#   * выборку 24 книг для страницы каталога (сортировки идут по 834 строкам).
# Без него планировщик (в pg_stats не было колонки is_published, оценка
# ~364 тыс. строк вместо 834) шёл seq-scan по таблице 1 ГБ: /api/books/
# отвечал 3–10 секунд при каждом промахе кэша Varnish.
#
# Строим CONCURRENTLY (atomic = False), как book_photos_gin (0099): обычный
# CREATE INDEX держит SHARE-лок и блокирует запись в admin_panel_book на всё
# время построения. Если создание оборвалось — останется INVALID-индекс
# (видно в pg_index); тогда:
#   DROP INDEX CONCURRENTLY IF EXISTS book_visible_idx;
# и снова `migrate --noinput`.
#
# ANALYZE вынесен в отдельную миграцию 0102: если он оборвётся, повторный
# migrate не упрётся в «relation book_visible_idx already exists».
# После выката полезен `VACUUM (ANALYZE) admin_panel_book;` (вне транзакции):
# он заполняет visibility map, чтобы COUNT/MAX шли index-only scan без heap.
from django.contrib.postgres.operations import AddIndexConcurrently
from django.db import migrations, models


class Migration(migrations.Migration):

    atomic = False

    dependencies = [
        ('admin_panel', '0100_alter_book_language'),
    ]

    operations = [
        AddIndexConcurrently(
            model_name='book',
            index=models.Index(
                fields=['id'],
                include=['updated_at'],
                name='book_visible_idx',
                condition=models.Q(is_published=True, stock__gt=0, price__gt=0),
            ),
        ),
    ]
