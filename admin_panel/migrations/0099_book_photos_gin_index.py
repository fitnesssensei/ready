# Индекс для проверки «на фото ещё ссылается какая-то книга» из админки.
# Book.photos — JSONB, запрос `photos @> '["..."]'` без GIN даёт seq-scan
# по всей таблице (~726 тыс. строк на проде).
#
# Строим CONCURRENTLY (atomic = False): обычный CREATE INDEX держит SHARE-лок
# и блокирует запись в admin_panel_book на всё время построения, а админка
# и витрина в это время пишут. CONCURRENTLY не блокирует запись и откатывается
# безопасно (если оборвётся — останется INVALID-индекс, его видно в pg_index
# и можно пересоздать).
#
# Если создание оборвалось, повторный `migrate` упадёт с «relation
# book_photos_gin already exists». Тогда вручную:
#   DROP INDEX CONCURRENTLY IF EXISTS book_photos_gin;
# и снова `migrate --noinput`. CONCURRENTLY ждёт завершения всех открытых
# транзакций, поэтому на время migrate не держим долгих транзакций в админке.
from django.contrib.postgres.indexes import GinIndex
from django.contrib.postgres.operations import AddIndexConcurrently
from django.db import migrations


class Migration(migrations.Migration):

    atomic = False

    dependencies = [
        ('admin_panel', '0098_ozon_book_section'),
    ]

    operations = [
        AddIndexConcurrently(
            model_name='book',
            index=GinIndex(
                fields=['photos'],
                name='book_photos_gin',
                opclasses=['jsonb_path_ops'],
            ),
        ),
    ]
