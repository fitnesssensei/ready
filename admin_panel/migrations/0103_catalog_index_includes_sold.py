# Расширение частичного индекса витрины под каталог с проданными книгами.
#
# С 2026-12-23 каталог витрины (catalog_books: is_published=True + price > 0)
# показывает и проданные книги (stock=0) — с плашкой «Продано». Старый индекс
# book_visible_idx (0101) с условием stock > 0 под этот запрос не подходит:
# Postgres не может доказать импликацию предиката и уходит с индекса.
#
# Новое условие — is_published=True, price > 0, в INCLUDE добавлен stock:
#   * каталог /api/books/ (список и COUNT) идёт index-only scan;
#   * отпечаток каталога (COUNT + MAX(updated_at) + SUM(stock)) тоже покрыт;
#   * заказы (visible_books) по этому же индексу добирают stock > 0 —
#     проданных книг из ~834 единицы, лишний фильтр ничего не стоит.
#
# Строим CONCURRENTLY (atomic = False), как 0101: обычный DROP/CREATE INDEX
# держит блокировку записи в admin_panel_book на всё время построения.
# Имя индекса прежнее — book_visible_idx. Если создание оборвалось —
# останется INVALID-индекс (видно в pg_index); тогда:
#   DROP INDEX CONCURRENTLY IF EXISTS book_visible_idx;
# и снова `migrate --noinput`. Откат возвращает условие 0101.
from django.contrib.postgres.operations import AddIndexConcurrently, RemoveIndexConcurrently
from django.db import migrations, models


class Migration(migrations.Migration):

    atomic = False

    dependencies = [
        ('admin_panel', '0102_analyze_book_stats'),
    ]

    operations = [
        RemoveIndexConcurrently(model_name='book', name='book_visible_idx'),
        AddIndexConcurrently(
            model_name='book',
            index=models.Index(
                fields=['id'],
                include=['updated_at', 'stock'],
                name='book_visible_idx',
                condition=models.Q(is_published=True, price__gt=0),
            ),
        ),
    ]
