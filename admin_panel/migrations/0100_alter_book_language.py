# Справочник языков пополнен ярлыками из выгрузки Ozon (books.json):
# «Старорусский» (2 записи), «Венгерский», «Румынский», «Чешский» — раньше
# импортёр отправлял их в `other` и в отчёт «не смаппилось».
# Схему таблицы миграция не меняет (choices — только валидация в админке).
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('admin_panel', '0099_book_photos_gin_index'),
    ]

    operations = [
        migrations.AlterField(
            model_name='book',
            name='language',
            field=models.CharField(choices=[('russian', 'Русский'), ('old_russian', 'Старорусский'), ('english', 'Английский'), ('french', 'Французский'), ('german', 'Немецкий'), ('italian', 'Итальянский'), ('spanish', 'Испанский'), ('turkish', 'Турецкий'), ('chinese', 'Китайский'), ('korean', 'Корейский'), ('greek', 'Греческий'), ('portuguese', 'Португальский'), ('arabic', 'Арабский'), ('japanese', 'Японский'), ('vietnamese', 'Вьетнамский'), ('thai', 'Тайский'), ('ukrainian', 'Украинский'), ('polish', 'Польский'), ('czech', 'Чешский'), ('hungarian', 'Венгерский'), ('romanian', 'Румынский'), ('latin', 'Латинский'), ('other', 'Другой')], default='russian', max_length=50, verbose_name='Язык издания'),
        ),
    ]
