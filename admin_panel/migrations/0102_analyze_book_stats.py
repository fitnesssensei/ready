# Обновление статистики планировщика после частичного индекса book_visible_idx.
#
# До этой миграции в pg_stats не было колонки is_published (последний ANALYZE —
# 25.09.2026), и Postgres оценивал фильтр витрины как ~364 тыс. строк вместо
# 834 — выбирал seq-scan по таблице 727 тыс. строк (1 ГБ): /api/books/ отвечал
# 3–10 секунд. ANALYZE пересобирает только статистику, данные не меняет;
# после него планировщик начинает использовать book_visible_idx.
#
# Отдельной миграцией после 0101: если ANALYZE оборвётся, повторный `migrate`
# безопасен (не упирается в уже созданный индекс). Откат не нужен — статистика
# планировщика не является схемой.
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('admin_panel', '0101_book_visible_idx'),
    ]

    operations = [
        migrations.RunSQL(
            sql='ANALYZE admin_panel_book;',
            reverse_sql=migrations.RunSQL.noop,
        ),
    ]
