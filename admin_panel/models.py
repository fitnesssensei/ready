from email.policy import default
import logging
from random import choice
from webbrowser import get
from django.core.cache import cache  # сброс отпечатка каталога витрины при правке книги
from django.db import models, transaction
from django.conf import settings  # ← для ссылки на модель User (AUTH_USER_MODEL)
from django.utils import timezone
from django.contrib.postgres.indexes import GinIndex  # GIN для JSONB-поиска (`photos @> ...`)
from . import constants

logger = logging.getLogger(__name__)


def _invalidate_catalog_fingerprint():
    """Сбросить отпечаток каталога витрины в кэше текущего процесса.

    Сбой кэша не должен ронять сохранение книги или заказ (POST /api/orders/
    идёт через Book.save() в транзакции): витрина просто дождётся TTL.
    """
    try:
        cache.delete(constants.CATALOG_FINGERPRINT_CACHE_KEY)
    except Exception:  # noqa: BLE001 — любой сбой кэша = просто проживём до TTL
        logger.warning('кэш отпечатка каталога: ошибка сброса ключа', exc_info=True)


def _drop_catalog_fingerprint():
    """Сброс отпечатка сейчас и ещё раз после коммита, если мы в транзакции.

    Повторный сброс закрывает гонку: параллельный запрос витрины может
    пересчитать и закешировать старый отпечаток между delete и COMMIT.
    Немедленный сброс нужен и тестам: TestCase оборачивает тест в atomic
    и колбэки on_commit не выполняет.
    """
    _invalidate_catalog_fingerprint()
    if transaction.get_connection().in_atomic_block:
        transaction.on_commit(_invalidate_catalog_fingerprint)


class OzonTemplate(models.Model):
    """
    Модель для хранения шаблонов Ozon.

    Шаблоны загружаются вручную через админку и используются для экспорта
    товаров в формате, совместимом с Ozon Seller.

    Особенности:
    - Несколько шаблонов могут быть активными одновременно
    - По году издания книги определяется, в какой шаблон она попадёт
    - Файлы хранятся в media/ozon_templates/
    """

    # Название шаблона для идентификации (например, "Букинистика май 2026")
    name = models.CharField(max_length=200, verbose_name="Название шаблона")

    # Excel файл шаблона, скачанный из Ozon Seller
    file = models.FileField(upload_to='ozon_templates/', verbose_name="Excel файл")

    # Необязательное описание для дополнительной информации
    description = models.TextField(blank=True, verbose_name="Описание")

    # Минимальный год издания (включительно), с которого книги попадают в этот шаблон
    year_from = models.PositiveIntegerField(
        null=True,
        blank=True,
        verbose_name="Год от (включительно)",
        help_text="Если указано — книги с publication_year >= этого значения могут попасть сюда."
    )
    # Максимальный год издания (включительно), до которого книги попадают в этот шаблон
    year_to = models.PositiveIntegerField(
        null=True,
        blank=True,
        verbose_name="Год до (включительно)",
        help_text="Если указано — книги с publication_year <= этого значения могут попасть сюда."
    )

    # Флаг активности
    is_active = models.BooleanField(default=True, verbose_name="Активный")

    # Автоматическая дата загрузки шаблона
    uploaded_at = models.DateTimeField(auto_now_add=True, verbose_name="Дата загрузки")

    class Meta:
        verbose_name = "Шаблон Ozon"
        verbose_name_plural = "Шаблоны Ozon"
        ordering = ['-uploaded_at']  # Сортировка по дате: новые сверху

    def __str__(self):
        """Строковое представление: название + дата"""
        return f"{self.name} ({self.uploaded_at.strftime('%Y-%m-%d')})"


class Category(models.Model):
    name = models.CharField(max_length=200, verbose_name="Название категории")
    ozon_category_id = models.CharField(max_length=50, verbose_name="ID категории Озон", unique=True, blank=True, null=True)
    description = models.TextField(blank=True, verbose_name="Описание")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Дата создания")

    class Meta:
        verbose_name = "Категория"
        verbose_name_plural = "Категории"
        ordering = ['name']

    def __str__(self):
        return f"{self.name} (Ozon ID: {self.ozon_category_id})"

def get_default_category():
    # Возвращаем первую категорию из списка (по алфавиту)
    cat = Category.objects.order_by('name').first()
    return cat.id if cat else None

def normalize_isbn(value):
    """Оставляет от ISBN только цифры (убирает дефисы и прочие символы)."""
    return ''.join(c for c in (value or '') if c.isdigit())

# Метка из выгрузки Ozon, которая попадает в название третьим сегментом
# («Название | Автор | Книга б/у»); на витрине она лишняя.
OZON_TITLE_MARK = 'книга б/у'


def clean_book_title(title, author=''):
    """Название без хвоста «| Автор» и метки «| Книга б/у» (правка 2026-12-16).

    В выгрузке Ozon название приходит склеенным: «Название | Автор», а у части
    книг ещё «| Книга б/у». Автор уже хранится в отдельном поле, поэтому
    в названии он не нужен — на витрине под фото книги показывается только
    название. Снимаем только известные хвосты: сегменты, не совпавшие
    с автором или меткой, остаются частью названия.
    """
    parts = [part.strip() for part in str(title or '').split('|')]
    parts = [part for part in parts if part]
    author_clean = str(author or '').strip()
    while len(parts) > 1:
        last = parts[-1]
        if (author_clean and last == author_clean) or last.lower() == OZON_TITLE_MARK:
            parts.pop()
        else:
            break
    return ' | '.join(parts)

class Book(models.Model):
    # Обратная совместимость: атрибуты Book.SOURCE_* ссылаются на константы
    SOURCE_MANUAL = constants.SOURCE_MANUAL
    SOURCE_EKSMO = constants.SOURCE_EKSMO
    SOURCE_AST = constants.SOURCE_AST
    SOURCE_OZON = constants.SOURCE_OZON

    SOURCE_CHOICES = constants.SOURCE_CHOICES

    COVER_TYPES = constants.COVER_TYPES

    VAT_RATES = constants.VAT_RATES

    GENRE = constants.GENRE
    TARGET_AUDIENCE = constants.TARGET_AUDIENCE

    AGE_RESTRICTIONS = constants.AGE_RESTRICTIONS

    IS_ADULT = constants.IS_ADULT

    LANGUAGE_CHOICES = constants.LANGUAGE_CHOICES

    CONDITION_CHOICES = constants.CONDITION_CHOICES

    BOOK_TYPE = constants.BOOK_TYPE

    # строка "тип бумаги"
    PAPER_TYPES = constants.PAPER_TYPES

    title = models.CharField(max_length=200, verbose_name="Название", default="")
    source = models.CharField(
        max_length=10,
        choices=SOURCE_CHOICES,
        default=constants.DEFAULT_SOURCE,
        verbose_name="Источник",
        db_index=True,
    )
    
    sku = models.CharField(max_length=50, unique=True, blank=True, null=True, verbose_name="Артикул")
    category = models.ForeignKey(
        Category, on_delete=models.SET_NULL, null=True, blank=True,
        verbose_name="Категория",
        default=get_default_category
    )

    author = models.CharField(max_length=100, verbose_name="Автор", default="", blank=True)
    author_oblozh = models.CharField(max_length=100, verbose_name="Автор на обложке", blank=True, null=True)
    illustrator = models.CharField(max_length=100, verbose_name="Иллюстратор", blank=True, null=True)
    translator = models.CharField(max_length=100, verbose_name="Переводчик", blank=True, null=True)
    genre = models.CharField(max_length=100, choices=GENRE, verbose_name="Направление", default=constants.DEFAULT_GENRE, blank=True)
    target_audience = models.CharField(max_length=100, choices=TARGET_AUDIENCE, verbose_name="Целевая аудитория", default=constants.DEFAULT_TARGET_AUDIENCE, blank=True)  # целевая аудитория 
    age_restrictions = models.CharField(max_length=100, choices=AGE_RESTRICTIONS, verbose_name="Возрастные ограничения", default=constants.DEFAULT_AGE_RESTRICTION, blank=True)  # возраст огран  
    is_adult = models.CharField(choices=IS_ADULT, verbose_name="Признак 18+", default=constants.DEFAULT_IS_ADULT, blank=True )
    publisher = models.CharField(max_length=100, verbose_name="Издательство", default="")
    series = models.CharField(max_length=200, verbose_name="Серия", blank=True, null=True)
    publication_year = models.PositiveIntegerField(verbose_name="Год издания", blank=True, null=True)
    language = models.CharField(max_length=50, choices=LANGUAGE_CHOICES, verbose_name="Язык издания", default=constants.DEFAULT_LANGUAGE)  # Язык издания
    condition = models.CharField(
        max_length=20, choices=CONDITION_CHOICES, verbose_name="Сохранность", default=constants.DEFAULT_CONDITION, blank=True  # состояние 
    )
    cover_type = models.CharField(
        max_length=20, choices=COVER_TYPES, verbose_name="Тип переплёта", default=constants.DEFAULT_COVER_TYPE
    )
    # строка "тип книги
    book_type = models.CharField(
        max_length=20, choices=BOOK_TYPE, verbose_name="Тип книги", default=constants.DEFAULT_BOOK_TYPE, blank=True)  # тип книги 

    # строка "тип бумаги"
    paper_type = models.CharField(
    max_length=20, choices=PAPER_TYPES, verbose_name="Тип бумаги", default=constants.DEFAULT_PAPER_TYPE, blank=True   # "тип бумаги"
    )
    # blank=True - для строк ; обе делают поле не обязательным 
    # null=True больше подходит для числовых 
    hashtags = models.CharField(max_length=200, verbose_name="Хештеги", blank=True, null=True)  # хештеги"
    pages = models.PositiveIntegerField(verbose_name="Количество страниц", blank=True, null=True)
    photos = models.JSONField(default=list, verbose_name="Фотографии", blank=True)
    description = models.TextField(blank=True, verbose_name="Описание", default="")
    price = models.DecimalField(max_digits=10, decimal_places=2, verbose_name="Цена", blank=True, null=True)  # цена не обязательно
    old_price = models.DecimalField(
        max_digits=10, decimal_places=2, verbose_name="Старая цена / цена до скидки",
        blank=True, null=True
    )
    # ✅ FIX: default должен быть кодом из choices ('0'), а не отображаемым текстом ('Без НДС')
    vat_rate = models.CharField(max_length=2, choices=VAT_RATES, verbose_name="Ставка НДС", default=constants.DEFAULT_VAT_RATE)
    stock = models.PositiveIntegerField(verbose_name="Остаток на складе", default=1)
    # Флаг «на витрине»: в каталог «Гор книг» (/api/books/) попадают книги
    # с is_published=True и заполненной ценой. Проданные книги (stock=0)
    # тоже остаются в каталоге — витрина рисует у них плашку «Продано»
    # вместо кнопки «Купить». По умолчанию False — 726 тыс. служебных лотов
    # не должны светиться на витрине.
    is_published = models.BooleanField(
        default=False,
        db_index=True,
        verbose_name="На витрине",
        help_text="Показывать книгу в каталоге витрины «Горы книг».",
    )
    isbn = models.CharField(max_length=60, verbose_name="ISBN", blank=True, null=True, )
    isbn_2 = models.CharField(  # второй ISBN: в выгрузке Ozon 23 записи с двумя через запятую
        max_length=60, verbose_name="ISBN (второй)", blank=True, null=True,
    )
    isbn_digits = models.CharField(   # isbn без дефисов
            max_length=20,
            blank=True,
            db_index=True,
            verbose_name="ISBN только цифры",
        )
    tnved_code = models.CharField(
        max_length=200, verbose_name="ТН ВЭД коды ЕАЭС", 
        default=constants.DEFAULT_TNVED_CODE, 
        blank=True, null=True
    )
    weight = models.DecimalField(
        max_digits=8, decimal_places=4, verbose_name="Вес с упаковкой (г)", blank=True, null=True
    )
    length = models.DecimalField(
        max_digits=6, decimal_places=2, verbose_name="Длина с упаковкой (мм)", blank=True, null=True
    )
    width = models.DecimalField(
        max_digits=6, decimal_places=2, verbose_name="Ширина с упаковкой (мм)", blank=True, null=True
    )
    height = models.DecimalField(
        max_digits=6, decimal_places=2, verbose_name="Высота с упаковкой (мм)", blank=True, null=True
    )
    publication_date = models.DateField(blank=True, null=True, verbose_name="Дата публикации")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Дата создания")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Дата обновления")

    # --- Кто добавил книгу (заполняется автоматически при создании через админку) ---
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,  # ссылка на стандартную модель User
        on_delete=models.SET_NULL,  # если пользователя удалят — книга остаётся
        null=True, blank=True,
        editable=False,  # не показываем в форме добавления/редактирования книги
        verbose_name="Кем добавлена"
    )

    def save(self, *args, **kwargs):
        self.isbn_digits = normalize_isbn(self.isbn)
        super().save(*args, **kwargs)
        # Правка книги (админка, заказ со списанием остатка) должна сдвинуть
        # отпечаток каталога витрины. Кэш LocMem свой у каждого воркера
        # gunicorn: воркер, принявший запрос, увидит правку сразу, остальные —
        # не позже STOREFRONT_FINGERPRINT_TTL (30 с). Varnish кэширует API
        # до 5 мин — там инвалидация только через ban/varnishadm.
        _drop_catalog_fingerprint()

    def delete(self, *args, **kwargs):
        result = super().delete(*args, **kwargs)
        # Удаление книги меняет число видимых книг в отпечатке каталога.
        # QuerySet.delete() (массовое «Удалить выбранные» в админке) идёт мимо
        # этого метода — для него предохранитель STOREFRONT_FINGERPRINT_TTL.
        _drop_catalog_fingerprint()
        return result

    class Meta:
        verbose_name = "Книга"
        verbose_name_plural = "Книги"
        ordering = ['-created_at']
        indexes = [
        # Композитные индексы (составные)
        models.Index(fields=['source', 'created_at'], name='book_source_created_idx'),
        models.Index(fields=['source', 'isbn'],       name='book_source_isbn_idx'),
        # Одиночные индексы на часто используемые поля
        models.Index(fields=['created_at'],           name='book_created_at_idx'),
        models.Index(fields=['isbn'],                 name='book_isbn_idx'),
        # Индексы на поля фильтров (для быстрого поиска/фильтрации)
        models.Index(fields=['genre'],                name='book_genre_idx'),
        models.Index(fields=['publisher'],            name='book_publisher_idx'),
        models.Index(fields=['publication_year'],     name='book_pub_year_idx'),
        models.Index(fields=['category'],             name='book_category_idx'),
        models.Index(fields=['book_type'],            name='book_book_type_idx'),
        models.Index(fields=['language'],             name='book_language_idx'),
        models.Index(fields=['author'],               name='book_author_idx'),
        models.Index(fields=['series'],               name='book_series_idx'),
        models.Index(fields=['condition'],            name='book_condition_idx'),
        models.Index(fields=['cover_type'],           name='book_cover_type_idx'),
        # Поиск «кто ещё ссылается на это фото» в админке (Book.photos — JSONB):
        # без индекса `photos @> '["url"]'` идёт seq-scan по всей таблице книг.
        GinIndex(fields=['photos'], name='book_photos_gin', opclasses=['jsonb_path_ops']),
        # Каталог витрины «Горы книг» (catalog_books: is_published + price>0,
        # включая проданные stock=0): таких книг на проде ~834 из 727 тыс.
        # Частичный индекс по ним (id + updated_at, stock в INCLUDE) покрывает
        # COUNT/MAX/SUM отпечатка каталога и выборку страницы каталога;
        # заказы (visible_books) по нему же добирают stock > 0. Без индекса
        # планировщик шёл seq-scan по таблице 1 ГБ: /api/books/ отвечал 3–10 с.
        # Условие расширено миграцией 0103 (раньше было stock > 0): проданные
        # книги теперь остаются в каталоге, и старый предикат не подходил.
        models.Index(
            fields=['id'],
            include=['updated_at', 'stock'],
            name='book_visible_idx',
            condition=models.Q(is_published=True, price__gt=0),
        ),
        ]
        # ... остальной код (constraints закомментированы и т.д.)
        # 🔇 Дедупликация на уровне БД отключена — она выполняется
        # на уровне приложения (в скриптах импорта).
        # constraints = [
        #     models.UniqueConstraint(
        #         fields=['isbn', 'source'],
        #         condition=models.Q(isbn__isnull=False),
        #         name='unique_isbn_per_source',
        #     ),
        # ]

    def __str__(self):
        return self.title


class ManualBook(Book):
    class Meta:
        proxy = True
        verbose_name = "Книга (админка)"
        verbose_name_plural = "Каталог — админка"
        permissions = [
            ("add_book_manual", "Может добавлять книги в Каталог — админка"),
            ("delete_book_manual", "Может удалять книги из Каталог — админка"),
            ("change_book_manual", "Может редактировать книги в Каталог — админка"),
            ("view_book_manual", "Может просматривать книги в Каталог — админка"),
        ]


class EksmoBook(Book):
    class Meta:
        proxy = True
        verbose_name = "Книга"
        verbose_name_plural = "База книг"


class OzonBook(Book):
    """Книги, залитые импортёром Ozon (source='ozon')."""

    class Meta:
        proxy = True
        verbose_name = "Книга из Ozon"
        verbose_name_plural = "Книги из Ozon"


class BookReservation(models.Model):
    """Бронь книги витрины на 1 час при добавлении в корзину.

    Одна активная бронь на книгу: ``book`` — первичный ключ, поэтому вторая
    строка на ту же книгу не появится даже при гонке (IntegrityError, который
    API обрабатывает как «книга уже зарезервирована»). Истёкшие брони не
    удаляются фоновой задачей: их просто перестаёт видеть выборка
    ``expires_at__gt=now``, а при новой брони строка перезаписывается.

    ``client_token`` — анонимный идентификатор браузера из localStorage
    витрины (заголовок ``X-Client-Token``): серверной авторизации на витрине
    нет, по нему отличаем владельца брони от других покупателей.
    """

    book = models.OneToOneField(
        Book, on_delete=models.CASCADE, primary_key=True,
        related_name='reservation', verbose_name="Книга",
    )
    client_token = models.CharField(
        max_length=64, verbose_name="Токен клиента",
        help_text="Анонимный идентификатор браузера покупателя.",
    )
    # IP клиента для ограничения числа активных броней с одного адреса:
    # токен анонимный, его можно менять, а IP — нет
    client_ip = models.CharField(
        max_length=45, blank=True, default='', verbose_name="IP клиента",
        help_text="Адрес покупателя для лимита активных броней.",
    )
    expires_at = models.DateTimeField(
        verbose_name="Действует до", db_index=True,
    )
    created_at = models.DateTimeField(
        verbose_name="Когда создана", auto_now_add=True,
    )

    class Meta:
        verbose_name = "Бронь книги"
        verbose_name_plural = "Брони книг"
        ordering = ['-created_at']

    def __str__(self):
        return 'Бронь книги #' + str(self.book_id)


class Order(models.Model):
    """
    Заказ с витрины «Горы книг» (/api/orders/).

    Сумма считается на сервере по актуальным ценам Book, браузеру не доверяем.
    Номер вида `GK-000123` присваивается после сохранения (по первичному ключу).
    """

    number = models.CharField(
        max_length=20, unique=True, blank=True, null=True,
        verbose_name="Номер заказа",
    )
    customer_name = models.CharField(max_length=200, verbose_name="Имя")
    phone = models.CharField(max_length=40, verbose_name="Телефон")
    email = models.EmailField(blank=True, verbose_name="Email")
    comment = models.TextField(blank=True, verbose_name="Комментарий")
    delivery = models.CharField(
        max_length=20, choices=constants.DELIVERY_CHOICES, default='courier',
        verbose_name="Как получить",
    )
    total = models.DecimalField(max_digits=10, decimal_places=2, default=0, verbose_name="Сумма")
    status = models.CharField(
        max_length=20, choices=constants.ORDER_STATUS,
        default=constants.ORDER_STATUS_NEW, db_index=True, verbose_name="Статус",
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Дата заказа")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Дата обновления")

    # --- 5Post: снимок выбранной точки на момент оформления заказа ---
    # Адрес/название не берём из JSON клиента: сервер ищет точку в
    # FivePostPoint по UUID и сохраняет снимок здесь, чтобы история заказа
    # не зависела от будущих переименований ПВЗ.
    fivepost_point_id = models.CharField(
        max_length=36, blank=True, default='', verbose_name="UUID точки 5Post",
    )
    fivepost_point_mdm = models.CharField(
        max_length=16, blank=True, default='', verbose_name="Код точки 5Post (MDM)",
    )
    fivepost_point_name = models.CharField(
        max_length=200, blank=True, default='', verbose_name="Название точки 5Post",
    )
    fivepost_point_address = models.CharField(
        max_length=400, blank=True, default='', verbose_name="Адрес точки 5Post",
    )
    fivepost_point_city = models.CharField(
        max_length=120, blank=True, default='', verbose_name="Город точки 5Post",
    )
    fivepost_point_type = models.CharField(
        max_length=20, blank=True, default='', choices=constants.FIVEPOST_POINT_TYPES,
        verbose_name="Тип точки 5Post",
    )

    # --- 5Post: отправление и его статус (заполняет менеджер/фоновая команда) ---
    fivepost_sender_order_id = models.CharField(
        max_length=64, blank=True, default='', verbose_name="Номер заказа для 5Post",
    )
    fivepost_order_id = models.CharField(
        max_length=36, blank=True, default='', db_index=True,
        verbose_name="UUID заказа в 5Post",
    )
    fivepost_barcode = models.CharField(
        max_length=64, blank=True, default='', verbose_name="Штрихкод 5Post",
    )
    fivepost_status = models.CharField(
        max_length=20, blank=True, default='', verbose_name="Статус 5Post",
    )
    fivepost_execution_status = models.CharField(
        max_length=40, blank=True, default='', verbose_name="Детальный статус 5Post",
    )
    fivepost_mile_type = models.CharField(
        max_length=20, blank=True, default='', verbose_name="Тип мили 5Post",
    )
    fivepost_status_at = models.DateTimeField(
        null=True, blank=True, verbose_name="Когда обновлён статус 5Post",
    )
    fivepost_error = models.CharField(
        max_length=300, blank=True, default='', verbose_name="Ошибка 5Post",
    )
    # Стоимость доставки храним отдельно: total по-прежнему равен сумме книг
    # (контракт API и старые тесты), итог с доставкой считается при выводе.
    delivery_cost = models.DecimalField(
        max_digits=10, decimal_places=2, default=0, blank=True,
        verbose_name="Стоимость доставки",
    )

    class Meta:
        verbose_name = "Заказ витрины"
        verbose_name_plural = "Заказы витрины"
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['status', 'created_at'], name='order_status_created_idx'),
        ]

    def __str__(self):
        return f"{self.number or '—'} · {self.customer_name} · {self.total} ₽"

    def assign_number(self):
        """Номер по первичному ключу: GK-000123. Сохраняется отдельным UPDATE."""
        number = f'GK-{self.pk:06d}'
        if self.number != number:
            type(self).objects.filter(pk=self.pk).update(number=number)
            self.number = number
        return number

    @property
    def items_count(self):
        return sum(item.qty for item in self.items.all())


class OrderItem(models.Model):
    """Позиция заказа: снимок названия и цены на момент оформления."""

    order = models.ForeignKey(
        Order, on_delete=models.CASCADE, related_name='items', verbose_name="Заказ",
    )
    book = models.ForeignKey(
        Book, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='order_items', verbose_name="Книга",
    )
    title = models.CharField(max_length=250, verbose_name="Название на момент заказа")
    price = models.DecimalField(max_digits=10, decimal_places=2, verbose_name="Цена на момент заказа")
    qty = models.PositiveIntegerField(default=1, verbose_name="Количество")

    class Meta:
        verbose_name = "Позиция заказа"
        verbose_name_plural = "Позиции заказа"

    def __str__(self):
        return f"{self.title} × {self.qty}"

    @property
    def total(self):
        return self.price * self.qty


class FivePostPoint(models.Model):
    """
    Справочник активных точек выдачи 5Post (постаматы, ПВЗ, кассы).

    Заполняется management-командой fivepost_sync_points из
    POST /api/v1/pickuppoints/query (1–2 раза в сутки). Витрина и заказ
    работают с локальной копией: не дёргают 5Post на каждый запрос и могут
    проверить точку по UUID. При синхронизации пропавшие точки помечаются
    is_active=False (история заказов ссылается на снимок в Order).
    """

    point_id = models.UUIDField(
        unique=True, verbose_name="UUID точки 5Post",
    )
    mdm_code = models.CharField(
        max_length=16, blank=True, default='', verbose_name="Код MDM",
    )
    name = models.CharField(
        max_length=200, blank=True, default='', db_index=True, verbose_name="Название точки",
    )
    partner_name = models.CharField(
        max_length=100, blank=True, default='', verbose_name="Партнёр/сеть",
    )
    point_type = models.CharField(
        max_length=20, blank=True, default='', choices=constants.FIVEPOST_POINT_TYPES,
        verbose_name="Тип точки",
    )
    full_address = models.CharField(
        max_length=400, blank=True, default='', verbose_name="Полный адрес",
    )
    city = models.CharField(
        max_length=120, blank=True, default='', db_index=True, verbose_name="Город",
    )
    region = models.CharField(
        max_length=120, blank=True, default='', verbose_name="Регион",
    )
    zip_code = models.CharField(
        max_length=20, blank=True, default='', verbose_name="Индекс",
    )
    lat = models.FloatField(null=True, blank=True, verbose_name="Широта")
    lon = models.FloatField(null=True, blank=True, verbose_name="Долгота")
    work_hours = models.JSONField(
        null=True, blank=True, default=list, verbose_name="График работы",
    )
    multiplace_delivery_allowed = models.BooleanField(
        default=False, verbose_name="Многоместная выдача",
    )
    # Отдельный db_index не нужен: активность входит в композитный индекс
    # fp_point_active_city_idx (is_active, city).
    is_active = models.BooleanField(
        default=True, verbose_name="Активна",
    )
    # Время последней выгрузки из 5Post; можно задать явно в команде/тестах.
    fetched_at = models.DateTimeField(default=timezone.now, verbose_name="Когда обновлена")

    class Meta:
        verbose_name = "Точка выдачи 5Post"
        verbose_name_plural = "Точки выдачи 5Post"
        ordering = ['city', 'name']
        indexes = [
            models.Index(fields=['is_active', 'city'], name='fp_point_active_city_idx'),
        ]

    def __str__(self):
        return f"{self.city}: {self.name or self.full_address} ({self.point_id})"


class Subscription(models.Model):
    """Подписка на письма с витрины («Подписка» в футере)."""

    email = models.EmailField(unique=True, verbose_name="Email")
    is_active = models.BooleanField(default=True, verbose_name="Активна")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Дата подписки")

    class Meta:
        verbose_name = "Подписка"
        verbose_name_plural = "Подписки"
        ordering = ['-created_at']

    def __str__(self):
        return self.email


# ──────────────────────────────────────────────
# Правило подбора рекомендаций (блок «Похожие книги» витрины)
# ──────────────────────────────────────────────

# Шаг допуска цены — 10% (требование человека 2026-12-19): 10, 20 … 100.
# 0 — цена в подборе не участвует («цена не важна»).
RECOMMENDATION_PRICE_STEP = 10
RECOMMENDATION_PRICE_CHOICES = [(0, 'Не учитывать')] + [
    (percent, f'±{percent}%')
    for percent in range(RECOMMENDATION_PRICE_STEP, 101, RECOMMENDATION_PRICE_STEP)
]


def _invalidate_recommendation_rule_cache():
    """Сбросить снимок правила рекомендаций в кэше текущего процесса.

    Сбой кэша не должен ронять сохранение правила: витрина дождётся TTL.
    """
    try:
        cache.delete(constants.RECOMMENDATION_RULE_CACHE_KEY)
    except Exception:  # noqa: BLE001 — любой сбой кэша = просто проживём до TTL
        logger.warning('кэш правила рекомендаций: ошибка сброса ключа', exc_info=True)


def _drop_recommendation_rule_cache():
    """Сброс сейчас и ещё раз после коммита (та же логика, что у отпечатка)."""
    _invalidate_recommendation_rule_cache()
    if transaction.get_connection().in_atomic_block:
        transaction.on_commit(_invalidate_recommendation_rule_cache)


class RecommendationRule(models.Model):
    """Правило подбора «Похожих книг» для карточки и корзины витрины.

    Одна запись на сайт (singleton, pk=1, см. ``get_active()``). Галочка —
    признак участвует в сравнении книг: можно включить один, несколько или
    все, но хотя бы один (проверка в ``clean()``). Цена задаётся допуском в
    процентах с шагом 10: «±30%» — похожими считаются книги с ценой в
    пределах ±30%, «Не учитывать» — цена не участвует. Алгоритм —
    ``storefront/recommendations.py``.
    """

    # Признаки-галочки в порядке формы админки: один список и для модели,
    # и для формы, и для алгоритма
    FEATURE_FIELDS = (
        'author', 'author_oblozh', 'publisher', 'publication_year', 'series',
        'condition', 'genre', 'cover_type', 'paper_type', 'language',
        'translator', 'target_audience', 'age_restrictions',
    )

    author = models.BooleanField('Автор', default=True)
    author_oblozh = models.BooleanField('Автор на обложке', default=True)
    publisher = models.BooleanField('Издательство', default=True)
    publication_year = models.BooleanField('Год издания', default=True)
    series = models.BooleanField('Серия', default=True)
    condition = models.BooleanField('Сохранность', default=True)
    genre = models.BooleanField('Направление', default=True)
    cover_type = models.BooleanField('Тип переплёта', default=True)
    paper_type = models.BooleanField('Тип бумаги', default=True)
    language = models.BooleanField('Язык издания', default=True)
    translator = models.BooleanField('Переводчик', default=True)
    target_audience = models.BooleanField('Целевая аудитория', default=True)
    age_restrictions = models.BooleanField('Возрастные ограничения', default=True)
    price_percent = models.PositiveSmallIntegerField(
        'Цена', default=30, choices=RECOMMENDATION_PRICE_CHOICES,
        help_text='Похожими считаются книги с ценой в пределах ±N%; '
                  '«Не учитывать» — цена в подборе не участвует.',
    )
    updated_at = models.DateTimeField('Когда изменено', auto_now=True)

    class Meta:
        verbose_name = 'Рекомендации'
        verbose_name_plural = 'Рекомендации'
        ordering = ['pk']

    def __str__(self):
        return 'Правило подбора рекомендаций'

    def clean(self):
        """Проверки правила: хоть один признак и шаг цены 10%."""
        from django.core.exceptions import ValidationError
        if not any(getattr(self, name) for name in self.FEATURE_FIELDS) and not self.price_percent:
            raise ValidationError('Выберите хотя бы один признак для подбора рекомендаций.')
        if self.price_percent % RECOMMENDATION_PRICE_STEP or self.price_percent > 100:
            raise ValidationError({
                'price_percent': 'Шаг цены — 10%: 10, 20 … 100 или «Не учитывать».',
            })

    def snapshot(self):
        """Снимок правила для алгоритма подбора: признаки, цена и подпись.

        Подпись входит в ключ кэша ответов рекомендаций: правило поменяли —
        ключ другой, ответы считаются заново (старые истекают по TTL).
        """
        data = {name: bool(getattr(self, name)) for name in self.FEATURE_FIELDS}
        data['price_percent'] = int(self.price_percent or 0)
        flags = ''.join('1' if data[name] else '0' for name in self.FEATURE_FIELDS)
        data['signature'] = 'r1:' + flags + ':' + str(data['price_percent'])
        return data

    @classmethod
    def get_active(cls):
        """Единственная запись правила; при первом обращении создаётся с дефолтами."""
        rule = cls.objects.filter(pk=1).first()
        if rule is None:
            rule, _created = cls.objects.get_or_create(pk=1)
        return rule

    def save(self, *args, **kwargs):
        # Singleton: правило всегда живёт под pk=1, вторая запись не появится
        self.pk = 1
        super().save(*args, **kwargs)
        _drop_recommendation_rule_cache()

    def delete(self, *args, **kwargs):
        result = super().delete(*args, **kwargs)
        _drop_recommendation_rule_cache()
        return result

