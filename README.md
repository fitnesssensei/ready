
# Ready — Django-админка для книжного магазина

# Обязательно смотри /Users/rustamismagilov/Desktop/ready/.clinerules

## 1. Назначение проекта

Проект `ready` — это Django-приложение для администрирования каталога книг интернет-магазина и подготовки данных для Ozon Seller.
Основная область применения — управление букинистическими и обычными книгами: импорт каталогов из JSON, ручное редактирование товаров, загрузка фото, экспорт выбранных книг в Excel и в Excel-шаблон Ozon
Проект не является публичным storefront-сайтом: главная страница перенаправляет в Django Admin, а пользовательский интерфейс `/shop/` содержит только демонстрационные страницы.

---

## 2. Технологический стек

- **Backend:** Python, Django 5.1.4
- **База данных:** PostgreSQL
- **Админка:** Django Admin с кастомными шаблонами и действиями
- **Excel:** `openpyxl`
- **Конфигурация:** `python-decouple`
- **YAML:** `PyYAML` используется в закомментированном YML-экспорте
- **Статика:** встроенные файлы Django Admin в `staticfiles/admin/`
- **Медиафайлы:** `media/`, включая Ozon-шаблоны и загружаемые фото книг
Основные зависимости указаны в `requirements.txt`:

```txt
Django==5.1.4
psycopg2-binary==2.9.10
PyYAML==6.0.2
python-decouple==3.8
openpyxl==3.1.2
```

---

## 3. Структура проекта

```txt
ready/
├── FFFFAILSSSS/                      # скрипты и manage.py, перенесённые из корня
│   ├── manage.py                     # Django CLI: python FFFFAILSSSS/manage.py <команда>
│   ├── import_books.py               # legacy-скрипт импорта книг (source='eksmo')
│   ├── import_ast.py                 # импорт книг издательства АСТ (source='ast')
│   ├── import_eksmo_books.py         # импорт книг Эксмо (source='eksmo')
│   ├── import_ozon_books.py          # импорт книг Ozon (source='ozon') в «Книги из Ozon»
│   ├── attach_ozon_photos.py         # массовая привязка фото из shops/ к книгам Ozon
│   ├── merge_json.py                 # объединение JSON-файлов
│   ├── extract_dims.py               # извлечение размеров из JSON
│   ├── split_dimensions_fields.py    # строка dimensions → length/width/height в books.json
│   ├── fill_dims_from_prod.py        # перенос размеров/веса из продовой БД в books.json
│   ├── fill_people_from_prod.py      # перенос переводчика/иллюстратора в books.json
│   ├── report_book_dims.py           # отчёт покрытия книг размерами/весом
│   ├── fix_modern_all.py             # правка жанра modern (legacy-варианты)
│   ├── fix_modern_books.py           # правка жанра modern (legacy-вариант)
│   ├── fix_modern_fast.py            # правка жанра modern (legacy-вариант)
│   └── tests_book_dims.py            # unittest для report_book_dims.py
├── requirements.txt                  # зависимости
├── .env.example                      # пример переменных окружения
├── READdoki.md                       # старые заметки по деплою/импорту
├── shop_admin/                       # основной Django-проект
│   ├── settings.py                   # настройки Django
│   ├── urls.py                       # маршруты проекта
│   ├── wsgi.py
│   └── asgi.py
├── admin_panel/                      # основное приложение
│   ├── models.py                     # модели каталога
│   ├── admin.py                      # кастомная Django Admin
│   ├── views.py                      # экспорт Excel/Ozon
│   ├── urls.py                       # маршруты /shop/
│   ├── widgets.py                    # виджет загрузки нескольких фото
│   ├── ozon_api.py                   # закомментированный Ozon API-клиент
│   ├── storage_s3.py                 # загрузка фото книг в Яндекс Object Storage (S3)
│   ├── ozon_import.py                # логика импорта Ozon: маппинг books.json → Book
│   ├── management/commands/          # Django-команды импорта/обработки
│   └── templates/admin_panel/        # шаблоны админки и демо-страниц
├── deploy/                           # скрипты оптимизации и замеров прода (см. раздел 19)
│   ├── optimize_A.sh                 # тюнинг сервера: DEBUG=False, PostgreSQL, gunicorn, индекс
│   └── measure_admin.py              # замеры страниц админки «до/после»
├── vBaze/                            # большие JSON-каталоги
└── media/                            # media-файлы и шаблоны Ozon
```

---

> Все `.py`-файлы из корня (`manage.py`, импортёры, отчёты, unittest) перенесены
> в `FFFFAILSSSS/`. Запускать их нужно из корня проекта и указывать путь:
> `python FFFFAILSSSS/manage.py check`, `python FFFFAILSSSS/import_ozon_books.py --dry-run`.
> Скрипты с `django.setup()` сами добавляют корень проекта в `sys.path`, а пути
> к `JSONSS/`, `JSON/`, `vBaze/`, `shops/` внутри скриптов относительные —
> считаются от текущего каталога, поэтому запуск из корня обязателен.

---

## 4. Конфигурация и запуск

### Переменные окружения

Проект читает настройки через `decouple.config`.
Пример `.env` можно создать по образцу `.env.example`:

```env
SECRET_KEY=your-secret-key-here
DEBUG=True
ALLOWED_HOSTS=localhost,127.0.0.1
CSRF_TRUSTED_ORIGINS=
DB_NAME=shop_admin_db
DB_USER=postgres
DB_PASSWORD=your_password_here
DB_HOST=localhost
DB_PORT=5432
MEDIA_BASE_URL=/media/
SHOWCASE_DIST_DIR=knigi/dist
SHOWCASE_MAX_AGE=0
STOREFRONT_PAGE_SIZE=30
STOREFRONT_MAX_PAGE_SIZE=60
STOREFRONT_CACHE_TTL=300
STOREFRONT_ORDER_RATE_LIMIT=5
# Ozon API сейчас отключён
# OZON_SHOP_ID=your_ozon_shop_id_here
# Yandex Object Storage (фото книг); False — фото лежат локально в media/
PHOTO_S3_ENABLED=False
YC_S3_BUCKET=gory-knig
YC_S3_ACCESS_KEY=your_access_key_here
YC_S3_SECRET_KEY=your_secret_key_here
YC_S3_ENDPOINT=https://storage.yandexcloud.net
YC_S3_REGION=ru-central1
```

Полный список с пояснениями — в `.env.example`. На проде дополнительно заданы
`CSRF_TRUSTED_ORIGINS=https://…` и `MEDIA_BASE_URL=https://…/media/`.

## Важные настройки из `shop_admin/settings.py`

- PostgreSQL используется по умолчанию.
- `SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')` — nginx
  терминирует TLS и передаёт схему этим заголовком; без настройки Django
  считает запрос http и ломает CSRF и абсолютные ссылки.
- `ALLOWED_HOSTS` без переменной окружения пускает только `localhost,127.0.0.1`
  (никакого `*`): на проде список доменов задан в `.env`.
- `LANGUAGE_CODE = 'ru-ru'`
- `TIME_ZONE = 'Europe/Moscow'`
- `MEDIA_ROOT = BASE_DIR / 'media'`
- `MEDIA_BASE_URL` — база для локальных фото (по умолчанию `MEDIA_URL`).
- `PHOTO_S3_ENABLED` — включить загрузку фото книг в Яндекс Object Storage (по умолчанию `False`).
- `YC_S3_BUCKET`, `YC_S3_ACCESS_KEY`, `YC_S3_SECRET_KEY`, `YC_S3_ENDPOINT`, `YC_S3_REGION` — доступ к бакету.
- `YC_S3_PUBLIC_BASE_URL` — база публичных ссылок (`https://storage.yandexcloud.net/<bucket>`).
- `YC_S3_TIMEOUT`, `YC_S3_MAX_ATTEMPTS` — таймаут и число повторов запросов к облаку.
- `STATIC_ROOT = BASE_DIR / 'staticfiles'`
- `ALLOWED_HOSTS` по умолчанию разрешает `*`
- Ozon Seller API отключён: `admin_panel/ozon_api.py` и часть management-команд закомментированы.

### Установка зависимостей

```bash
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### Миграции

```bash
python FFFFAILSSSS/manage.py migrate
```

### Запуск локального сервера

```bash
python FFFFAILSSSS/manage.py runserver
```

Главная страница `/` перенаправляет в `/admin/`.

---

## 5. Модели данных

Все основные сущности находятся в `admin_panel/models.py`.

| Модель | Назначение |
|---|---|
| `Category` | категории товаров с Ozon category ID |
| `Book` | книга/товар: ≈60 полей, разделение по `source`, флаг `is_published` («на витрине») |
| `ManualBook`, `EksmoBook`, `OzonBook` | proxy-модели `Book` для трёх разделов админки («Каталог — админка», «База книг», «Книги из Ozon») |
| `OzonTemplate` | Excel-шаблоны Ozon для экспорта |
| `Order` | заказ с витрины «Горы книг»: номер, контакты, сумма, статус |
| `OrderItem` | позиция заказа: снимок названия и цены |
| `BookReservation` | бронь книги из корзины витрины на 1 час: `book` — PK (одна бронь на книгу), `client_token`, `client_ip`, `expires_at`, `created_at`; миграция `0106` |
| `Subscription` | подписка на письма с витрины |

### Category

Категории товаров с Ozon category ID.
Поля:

- `name` — название категории
- `ozon_category_id` — уникальный ID категории Ozon
- `description` — описание
- `created_at` — дата создания

### Book

Основная модель книги/товара. Используется как для ручных книг магазина, так и для импортированных книг Эксмо.
Ключевые поля:

- `source` — источник: `manual` или `eksmo`
- `sku` — артикул, уникальный
- `title` — название
- `author` — автор (поддерживает несколько значений через разделитель `;`)
- `author_oblozh` — автор на обложке
- `genre` — направление
- `publisher` — издательство (поддерживает несколько значений через разделитель `;`)
- `series` — серия
- `publication_year` — год издания
- `language` — язык издания: `russian`, `english`, `french`, `german`
- `condition` — сохранность: `excellent`, `good`, `veriGood`, `satisfactorily`, `bad`
- `cover_type` — тип переплёта: `hard`, `soft`, `softSuper`, `klapan`, `klapanSuper`, `poluKozha`, `hardSuper`, `textile`, `textileSuper`, `block`, `Bumvinyl`, `integral`, `integralSuper`, `leather`, `sheet`, `copper`
- `paper_type` — тип бумаги: `offset`, `art`, `newsprint`, `recycled`, `kremovaya`, `design`, `karton`, `coated`
- `target_audience` — целевая аудитория: `for adults`, `for children`
- `age_restrictions` — возрастные ограничения: `18+`, `16+`, `14+`, `12+`, `10+`, `9+`
- `book_type` — тип книги: `printed book`, `second`, `bookinist`
- `hashtags` — хештеги
- `pages` — количество страниц
- `photos` — JSONField со списком путей к фото
- `description` — описание/аннотация
- `price` — цена
- `old_price` — старая цена
- `vat_rate` — НДС: `0`, `10`, `20`
- `stock` — остаток
- `isbn` — ISBN
- `weight` — вес с упаковкой в граммах
- `length`, `width`, `height` — размеры с упаковкой в мм
- `publication_date`, `created_at`, `updated_at`
- `created_by` — кто создал книгу (ForeignKey на User, заполняется автоматически)

### Константы модели Book (`admin_panel/constants.py`)

Списки `choices` и строковые дефолты модели `Book` вынесены из `admin_panel/models.py` в отдельный модуль `admin_panel/constants.py`, чтобы модель не содержала данных.

Что вынесено:

- списки`choices`:`SOURCE_CHOICES`,`COVER_TYPES`,`VAT_RATES`,`GENRE`,`TARGET_AUDIENCE`,`AGE_RESTRICTIONS`,`IS_ADULT`,`LANGUAGE_CHOICES`,`CONDITION_CHOICES`,`BOOK_TYPE`,`PAPER_TYPES`;
- строковые источники: `SOURCE_MANUAL`, `SOURCE_EKSMO`, `SOURCE_AST`, `SOURCE_OZON`;
- строковые дефолты полей: `DEFAULT_SOURCE`, `DEFAULT_GENRE`, `DEFAULT_COVER_TYPE`, `DEFAULT_BOOK_TYPE`, `DEFAULT_PAPER_TYPE`, `DEFAULT_LANGUAGE`, `DEFAULT_CONDITION`, `DEFAULT_IS_ADULT`, `DEFAULT_AGE_RESTRICTION`, `DEFAULT_VAT_RATE`, `DEFAULT_TNVED_CODE`.

В классе `Book` значения ссылаются на константы модуля. Для обратной совместимости `Book.SOURCE_MANUAL / SOURCE_EKSMO / SOURCE_AST / SOURCE_OZON` сохранены как атрибуты-ссылки — код (`admin.py`, `import_*.py`, management-команды), использующий `Book.SOURCE_*`, работает без изменений.

### Proxy-модели

- `ManualBook(Book)` — ручные книги магазина.
- `EksmoBook(Book)` — каталог Эксмо.
- `OzonBook(Book)` — раздел «Книги из Ozon»: книги с `source='ozon'` из выгрузки Ozon
  (группа «Магазин» в индексе админки, `/admin/admin_panel/ozonbook/`).

### ⚠️ Замечание по `admin.py` (`OzonTemplateAdmin`)

При добавлении админки VK (`VkIntegrationAdmin`) в `admin_panel/admin.py` у `OzonTemplateAdmin` были удалены `readonly_fields = ('uploaded_at',)` и блок `fieldsets` (поля `name, file, description, is_active, year_from, year_to`). Код намеренно **не восстанавливали** — это требует проверки/доработки при следующем изменении VK- или Ozon-интеграции.

## Proxy-модели позволяют разделять книги в админке по источнику, не создавая отдельные таблицы

**Кастомные permissions для ManualBook:**

Для модели `ManualBook` созданы отдельные permissions (не путать со стандартными permissions от `Book`):

| Codename | Название в админке | Назначение |
|---------- --------- -------- ------- -------
| `add_book_manual` | Может добавлять книги в Каталог — админка | Добавление |
| `delete_book_manual` | Может удалять книги из Каталог — админка | Удаление |
| `change_book_manual` | Может редактировать книги в Каталог — админка | Редактирование |
| `view_book_manual` | Может просматривать книги в Каталог — админка | Просмотр |

Это позволяет дать пользователю права **только** на «Каталог — админка», не давая доступа к «База книг». Детальнее см. раздел «Управление правами пользователей».

### OzonTemplate

Модель для загрузки Excel-шаблонов Ozon Seller.
Особенности:

- хранит файл в `media/ozon_templates/`
- может быть активным только один шаблон
- при активации нового шаблона старые автоматически деактивируются

---

## 6. Django Admin

Админка — центральная часть проекта.

### Разделы

Индекс `/admin/` сгруппирован: «Магазин» — витрина, «Admin_Panel» — каталог,
«Пользователи и группы» — auth.

**Магазин:**

- `Заказы витрины` — заказы с витрины «Горы книг»
- `Книги из Ozon` — книги с `source='ozon'` (наполняются `import_ozon_books.py`)
- `Подписки` — подписки на письма с витрины

**Admin_Panel:**

- `Category` — категории
- `OzonTemplate` — шаблоны Ozon
- `Каталог — админка` — ручные книги
- `База книг` — книги Эксмо
- `Book` — скрытый общий список, перенаправляет в proxy-разделы

Группа «Магазин» собирается в `admin_panel/shop_group.py` (обёртка
`AdminSite.get_app_list`): Django группирует разделы по приложению, а заказы,
подписки и книги Ozon живут в `admin_panel` вместе с каталогом.

### Возможности админки

- просмотр, поиск, фильтрация книг
- экспорт выбранных книг в Excel
- экспорт выбранных книг в шаблон Ozon
- загрузка до 30 фото к книге (в облако или локально — см. ниже)
- ручное создание книги из каталога Эксмо
- поиск книг по артикулу, названию или ISBN (по всем каталогам)
- автоматическая подстановка данных книги Эксмо в форму ручной книги
- автоматическое определение категории по году издания (≤2010 → «Букинистическое издание», ≥2011 → «Современные печатные издания»)

### Поиск при добавлении книги

При создании ручной книги в форме появляется блок «Поиск по всем каталогам (админка + Эксмо)».
Логика:

1. Пользователь вводит артикул, название или ISBN.
2. AJAX-запрос обращается в `search-eksmo/`.
3. Поиск идёт по всем каталогам (админка + Эксмо).
4. Для ISBN-запросов нормализуются цифры и дефисы.
5. Найденная книга подставляется в форму. При сохранении создаётся новая запись с `source='manual'`.
6. Книга отображается и в «Каталог — админка», и в «База книг».

### Поиск в выпадающих списках (Select2)

При создании или редактировании книги поля с длинными списками выбора (`жанр`, `тип переплёта`, `тип бумаги`, `целевая аудитория`, `возрастные ограничения`, `язык`, `сохранность`) преобразованы в **Select2** — выпадающий список с поиском по вводу.

Логика:

1. Select2 инициализируется через JavaScript в `admin_panel/templates/admin_panel/change_form.html`
2. Библиотека Select2 уже встроена в Django (`staticfiles/admin/js/vendor/select2/`), дополнительная установка не требуется
3. Поиск появляется при фокусе на поле — можно начать вводить текст, и список отфильтруется

**Как добавить новое поле в список:**

В файле `admin_panel/templates/admin_panel/change_form.html` найти массив `searchableFields` и добавить имя поля (name атрибут из модели):

```javascript
var searchableFields = [
    'genre', 'cover_type', 'paper_type',
    'target_audience', 'age_restrictions',
    'language', 'condition'
];
```

**Для ForeignKey-полей (например, `category`)** используется встроенный механизм Django `autocomplete_fields` в `admin.py` — он также использует Select2, но с серверным AJAX-поиском.

---

### Автоопределение категории по году издания

При сохранении книги в админке (`BaseBookAdmin.save_model`) автоматически определяется категория на основе года издания:

| Год издания | Категория |
|------
| Не указан | Категория не меняется |
| ≤ 2010 | «Букинистическое издание» |
| ≥ 2011 | «Современные печатные издания» |

Категории создаются автоматически через `get_or_create` при первом сохранении.
Работает для обоих разделов: «Каталог — админка» и «База книг».

### Фотографии книг и Яндекс Object Storage (S3)

Фото книги хранятся в `Book.photos` (JSONField, до 30 значений, лимит — `constants.MAX_BOOK_PHOTOS`). В списке могут
лежать **оба** вида значений, код и шаблоны поддерживают их одновременно:

- публичная ссылка `https://storage.yandexcloud.net/<bucket>/book_photos/<папка>/<файл>.jpg` — фото в облаке;
- относительный путь `book_photos/<uuid>.jpg` — локальный файл в `media/` (старые книги и режим без облака).

**Как работает загрузка.** `BaseBookAdmin.save_model`:

1. сохраняет книгу (`super().save_model`) — нужен `pk` для имени папки;
2. если `PHOTO_S3_ENABLED=True` и ключи заданы (`admin_panel/storage_s3.py: is_enabled()`),
   каждый файл уходит в бакет через `put_object` (S3 API, `s3v4`, path-style);
3. ключ объекта: `book_photos/<sku|id-<pk>>/<uuid>.<ext>`; артикул чистится
   (слэши/пробелы/кириллица), при пустом/нечитаемом артикуле — `id-<pk>`;
4. в `Book.photos` попадает публичная ссылка, а не путь;
5. при ошибке облака (`PhotoStorageError`: сеть, 403, квота) файл сохраняется
   локально в `media/book_photos/`, книга сохраняется, администратор видит
   предупреждение. Сохранение книги никогда не падает из-за облака;
6. лимит 30 фото (`constants.MAX_BOOK_PHOTOS`) проверяется **до** загрузки — «лишние» файлы не попадают в бакет.

Таймауты и повторы берутся из `YC_S3_TIMEOUT` / `YC_S3_MAX_ATTEMPTS`
(повторы на 429/5xx делает botocore). Объекты пишутся с
`Cache-Control: public, max-age=31536000, immutable` — имена уникальны.

**Публичные ссылки.** В бакете должно быть открыто только чтение объектов;
листинг и запись закрыты. Проверка:

```bash
# файл открывается без авторизации
curl -s -o /dev/null -w '%{http_code} %{content_type}\n' \
  'https://storage.yandexcloud.net/gory-knig/book_photos/AB-1/01.jpg'   # 200 image/jpeg
# листинг закрыт
curl -s -o /dev/null -w '%{http_code}\n' 'https://storage.yandexcloud.net/gory-knig/'  # 403
```

**Отображение и экспорт.** И виджет `MultipleImageWidget`, и экспорт в шаблон Ozon
(`admin_panel/views.py`) используют `storage_s3.resolve_photo_url()`:
абсолютные ссылки отдаются как есть, относительные дополняются `MEDIA_BASE_URL`.

**Перенос уже существующих фото.** Management-команда `upload_book_photos`
(файл `admin_panel/management/commands/upload_book_photos.py`):

```bash
# посчитать, ничего не меняя
python FFFFAILSSSS/manage.py upload_book_photos --dry-run
# пробная партия из 10 книг
python FFFFAILSSSS/manage.py upload_book_photos --limit 10
# только конкретные артикулы
python FFFFAILSSSS/manage.py upload_book_photos --sku 978-5-04-123456-7
# полный перенос
python FFFFAILSSSS/manage.py upload_book_photos
```

Ключ при переносе детерминированный (`book_photos/<папка>/<имя файла>`), поэтому
повторный запуск перезаписывает те же объекты и не создаёт копий. Уже облачные
ссылки пропускаются, отсутствующие локально файлы считаются в отчёте и остаются
как есть, ошибка по одной книге не останавливает прогон. Требуется
`PHOTO_S3_ENABLED=True` и права на `SELECT`/`UPDATE` таблицы `admin_panel_book`.

**Тесты:** `admin_panel/tests_storage_s3.py` (модуль, ключи, URL, виджет),
`admin_panel/tests_photo_upload.py` (сохранение из админки, fallback, лимит),
`admin_panel/tests_upload_book_photos.py` (команда переноса).
Сеть в тестах не используется — клиент boto3 подменяется моком.

---

## 7. Управление правами пользователей

### Разделение прав на «Каталог — админка» и «База книг»

По умолчанию `ManualBook` — proxy-модель от `Book`, поэтому стандартные permissions (`Can add book`, `Can delete book` и т.д.) дают доступ сразу ко всем книгам. Чтобы разделить права, для `ManualBook` созданы **кастомные permissions** (см. раздел «Proxy-модели»).

**Как создать пользователя с правом только на добавление и удаление книг в «Каталог — админка»:**

1. Создать группу (например, «Менеджер каталога») через **Authentication and Authorization → Groups**
2. В группу добавить только 2 permission:
   - `admin_panel | ManualBook | add_book_manual | Может добавлять книги в Каталог — админка`
   - `admin_panel | ManualBook | delete_book_manual | Может удалять книги из Каталог — админка`
3. Создать пользователя через **Authentication and Authorization → Users**
4. Назначить пользователю эту группу

> ⚠️ **Важно:** Не добавляйте стандартные permissions (`Can add manual book`, `Can delete manual book` и т.д.) — они дают доступ к родительской модели `Book`, то есть и к «База книг» тоже.

### Статистика пользователя на странице редактирования

На странице `/admin/auth/user/<id>/change/` добавлена секция **«Статистика»** с полем **«Добавлено книг (каталог)»**.

Счётчик показывает количество книг с `source='manual'`, добавленных этим пользователем (поле `Book.created_by`).

Техническая реализация:

- `Book.created_by` — ForeignKey на `auth.User`, заполняется автоматически при создании книги через админку
- `CustomUserAdmin` — кастомная админка для `User`, переопределяет `get_fieldsets` и добавляет read-only поле
- Регистрация: стандартный `UserAdmin` отключается через `admin.site.unregister(User)`, затем регистрируется `CustomUserAdmin`

---

## 8. Экспорт

### Экспорт в обычный Excel

Файл: `admin_panel/views.py`, функция `export_books_to_excel`.
Создаёт файл `books_export.xlsx` со столбцами:

- ID
- Артикул
- Название
- Автор
- Автор на обложке
- Жанр
- Издательство
- Серия
- Год издания
- Язык
- Сохранность
- Тип переплёта
- Страницы
- ISBN
- Цена
- Старая цена
- НДС
- Остаток
- Вес, размеры
- Категория
- Источник
- Дата создания

### Экспорт в шаблон Ozon

Файл: `admin_panel/views.py`, функция `export_books_to_ozon_template`.

Логика:

1. Берётся активный `OzonTemplate`.
2. Открывается лист `Шаблон`.
3. Заголовки читаются из строки 2.
4. Данные книг записываются начиная со строки 5.
5. Поля маппятся по русским названиям колонок Ozon (все 78 колонок).

**Маппинг полей:**

| Колонка Ozon | Поле модели Book / источник |
|------
| № | Автонумерация |
| Артикул*| `sku` |
| Название товара | `title` |
| Цена, руб.* | `price` |
| Цена до скидки, руб. | `old_price` |
| НДС, %*| `vat_rate` |
| SKU | `sku` |
| Штрихкод (Серийный номер / EAN) | `isbn` |
| Вес в упаковке, г* | `weight` |
| Ширина упаковки, мм*| `width / 10` |
| Высота упаковки, мм* | `height / 10` |
| Длина упаковки, мм*| `length / 10` |
| Ссылка на главное фото* | `photos[0]` → полный URL |
| Ссылки на дополнительные фото | `photos[1:]` → полные URL через пробел (так требует подсказка в шаблоне Ozon) |
| Артикул фото | `sku` |
| Автор на обложке*| `author_oblozh` (если пусто → `author`) |
| Автор | `author` |
| Тип обложки | `get_cover_type_display()` |
| Тип книги | Из `book_type`: Печатная книга / Б/У / Букинистическое издание |
| Тип* | Из `book_type`: Печатная книга / Second-hand / Букинистическое издание |
| Бренд*| `publisher` (или 'Нет бренда') |
| ТН ВЭД коды ЕАЭС* | `4901990000` (фиксированный код для книг) |
| Направление* | `get_genre_display()` |
| Целевая аудитория литературы | `get_target_audience_display()` |
| #Хештеги | `hashtags` |
| Аннотация | `description` |
| Издательство | `publisher` |
| Серия | `series` |
| Год выпуска | `publication_year` |
| Тип бумаги в книге | `get_paper_type_display()` |
| Язык издания | `get_language_display()` |
| Количество страниц | `pages` |
| Размер упаковки (Длина х Ширина х Высота), см | `length/10 x width/10 x height/10` |
| Размеры, мм | `length x width x height` |
| Вес товара, г | `weight` |
| ISBN | `isbn` |
| Сохранность книги | `get_condition_display()` |
| Возрастные ограничения | `get_age_restrictions_display()` |
| Признак 18+ | `да` если age_restrictions == '18+' |

**Константы в `views.py`:**

- `BOOK_TYPE_OZON_MAPPING` — маппинг `book_type` → колонка "Тип*"
- `BOOK_TYPE_DISPLAY_MAPPING` — маппинг `book_type` → колонка "Тип книги"

Фотографии преобразуются из относительных путей в полные URL через `MEDIA_BASE_URL`.

---

## 9. Ozon-интеграция

В проекте есть два уровня Ozon-интеграции:

### Работает сейчас

- загрузка Excel-шаблонов Ozon через `OzonTemplate`
- экспорт выбранных книг в Excel-шаблон Ozon
- маппинг полей книги на колонки шаблона
- генерация ссылок на фото

### Закомментировано / отключено

- прямой Ozon Seller API-клиент в `admin_panel/ozon_api.py`
- команды:
  - `export_to_ozon`
  - `check_ozon_import`
  - `get_ozon_category_info`
  - `get_ozon_types`
  - `prepare_eksmo_for_ozon`
Причины отключения:
- API-клиент ожидает `OZON_CLIENT_ID` и `OZON_API_KEY`, но в настройках они не подключены.
- В `.env.example` Ozon-интеграция явно помечена как отключённая.

- Файлы и команды оставлены как заготовки.

---

## 10. Импорт и обработка данных

### `import_books.py`

Legacy-скрипт для импорта книг из `JSON/13000_libex.json`.
Парсит:

- название
- автора
- ISBN
- описание/annotation
- издательство
- категорию
- год
- страницы
- переплёт
- серию
- язык
- размеры из `format` / `thickness`
- размеры из текста аннотации
- вес из текста аннотации

Импортирует книги с `source='eksmo'` батчами по 500 записей.

### `import_ozon_books.py`

Импорт выгрузки Ozon (`JSONSS/books.json`) в раздел **«Книги из Ozon»**
(`source='ozon'`, админка: группа «Магазин» → «Книги из Ozon»).
Маппинг ярлыков в коды — `admin_panel/ozon_import.py` (обратные словари строятся
из `constants.py`, карта `category → genre` — там же).

```bash
python FFFFAILSSSS/import_ozon_books.py --dry-run                  # отчёт по маппингу, БД не трогаем
python FFFFAILSSSS/import_ozon_books.py --limit 5                  # пробная партия
python FFFFAILSSSS/import_ozon_books.py --file JSONSS/books.json   # боевой прогон
python FFFFAILSSSS/import_ozon_books.py --force                    # повторный прогон
```

Особенности:

- файл по умолчанию — `JSONSS/books.json` (в git не попадает);
- без `--force` импорт отказывает, если книги с `source='ozon'` уже есть;
- дедупликации нет: две книги с одинаковым ISBN создаются обе;
- два ISBN через запятую → `isbn` и `isbn_2`, `isbn_digits` считается при импорте;
- мусорный ISBN (`'0'`) сохраняется как есть — данные остаются сверяемыми с файлом;
- неизвестный язык → `other`, пустой остаётся пустым; `book_type='Антикварная книга'` → пусто;
- `category` в файле — это жанр (`Book.genre`), FK-категория (`Book.category`) не заполняется;
- `--dry-run` ничего не пишет, печатает отчёт «не смаппилось: <значение> — N»
  и первые три готовые записи.

Решения и порядок работ — `PLANSmd/planOzon.md` §3–§6.

### `attach_ozon_photos.py`

Массовая привязка фото из выгрузки магазинов (`shops/<магазин>/<папка книги>/01.jpg…`)
к книгам раздела «Книги из Ozon»: файлы уходят в Yandex Object Storage, ссылки — в `Book.photos`.
Книга ищется по названию из `info.json` среди `source='ozon'`, поэтому импорт должен быть уже сделан.

```bash
python FFFFAILSSSS/attach_ozon_photos.py --dry-run     # посчитать, ничего не заливая
python FFFFAILSSSS/attach_ozon_photos.py --limit 3     # пробная партия
python FFFFAILSSSS/attach_ozon_photos.py               # все найденные папки
```

Повторный запуск перезаписывает те же объекты (`book_photos/<папка книги>/<имя файла>`),
поэтому копий в бакете не появляется. Одна сломанная папка не роняет прогон — ошибка
попадает в отчёт.

### `import_eksmo_books.py`

Самостоятельный скрипт импорта книг Эксмо (source='eksmo') из JSON.
Запуск:

```bash

python FFFFAILSSSS/import_eksmo_books.py
python FFFFAILSSSS/import_eksmo_books.py --update
python FFFFAILSSSS/import_eksmo_books.py --dry-run
python FFFFAILSSSS/import_eksmo_books.py --file /path/to/file.json

```

По умолчанию ожидает файл:

```txt
parsing/eksmo_books_mt_deduped.json
```

Особенности:

- парсит ISBN с дефисами и без
- парсит размеры из `format` и `thickness`
- обновляет существующие книги по цифрам ISBN при `--update`
- использует `bulk_create` / `bulk_update`
- batch size: 500

### `fill_isbn_digits.py`

Django-команда для заполнения поля `isbn_digits` у книг, у которых есть ISBN, но `isbn_digits` пустой.

Поле `isbn_digits` хранит ISBN только цифрами (без дефисов/пробелов). Используется для быстрого поиска по ISBN и сопоставления книг при импорте/обновлении.

Запуск:

```bash
python FFFFAILSSSS/manage.py fill_isbn_digits
python FFFFAILSSSS/manage.py fill_isbn_digits --dry-run
```

### `extract_dims.py`

Извлекает размеры из `vBaze/exmo_books.json` в компактный JSON.
Выходной формат:

```json

{
  "9785041125417": {"w": 115, "l": 180, "h": 18}
}
```

Запуск:

```bash

python FFFFAILSSSS/extract_dims.py --input vBaze/exmo_books.json --output vBaze/dims_only.json
```

### `apply_dims_from_json.py`

Заполняет размеры книг из компактного JSON-файла.
Запуск:

```bash
python FFFFAILSSSS/manage.py apply_dims_from_json
python FFFFAILSSSS/manage.py apply_dims_from_json --dry-run
python FFFFAILSSSS/manage.py apply_dims_from_json --force
```

Обновляет только пустые поля `width`, `length`, `height`, если не указан `--force`.

### `update_eksmo_dimensions.py`

Обновляет размеры книг Эксмо из `vBaze/exmo_books.json`.
Запуск:

```bash
python FFFFAILSSSS/manage.py update_eksmo_dimensions
python FFFFAILSSSS/manage.py update_eksmo_dimensions --dry-run
python FFFFAILSSSS/manage.py update_eksmo_dimensions --force
```

### `convert_dims_to_mm.py`

Конвертирует старые размеры из сантиметров в миллиметры.
Запуск:

```bash
python FFFFAILSSSS/manage.py convert_dims_to_mm
python FFFFAILSSSS/manage.py convert_dims_to_mm --dry-run
```

### `fill_dims_from_annotation.py`

Пытается извлечь размеры из текста аннотации.
Поддерживаемые паттерны:

- `Размеры: 267x214x21 мм`
- `Размер: 297x226x12 мм`
- `Размеры: 125x200 мм`
Запуск:

```bash
python FFFFAILSSSS/manage.py fill_dims_from_annotation
python FFFFAILSSSS/manage.py fill_dims_from_annotation --source eksmo
python FFFFAILSSSS/manage.py fill_dims_from_annotation --source manual
python FFFFAILSSSS/manage.py fill_dims_from_annotation --all
python FFFFAILSSSS/manage.py fill_dims_from_annotation --dry-run
```

### `merge_json.py`

Объединяет JSON-файлы из папки в один JSON-массив.
Запуск:

```bash
python FFFFAILSSSS/merge_json.py --input JSON --output merged_books.json
python FFFFAILSSSS/merge_json.py -i JSON -o merged_books.json
python FFFFAILSSSS/merge_json.py -i JSON -o merged_books.json --no-recursive
```

---

## 11. Данные и большие файлы

В проекте есть большие JSON-файлы и Excel-файлы:

- `vBaze/exmo_books.json`
- `vBaze/12825_libex.json`
- `Букинистические издания (1942-2010 гг.)_25.05.2026.xlsx`
- `media/ozon_templates/*.xlsx`

Часть больших файлов игнорируется Git через `.gitignore`:

```gitignore
vBaze/12825_libex.json
vBaze/exmo_books.json
*.xlsx
*.xls
media/book_photos/
media/ozon_templates/
```

В старой заметке `доки.md` указано, что в базе данных на сервере было около `37111` книг с размерами, а также упоминалось `12825` книг. Эти цифры относятся к состоянию БД/данных на момент заметки и могут отличаться от текущего состояния.

---

## 12. Маршруты

Основные URL находятся в `shop_admin/urls.py`.

```txt
/                 → витрина «Горы книг» (knigi/dist/index.html, единая страница)
/desktop.html     → старый адрес настольной версии, 301 на /
/mobile.html      → старый адрес мобильной версии, 301 на /
/robots.txt       → robots.txt (админка и API закрыты)
/sitemap.xml      → карта сайта витрины
/admin/           → Django Admin
/shop/            → демо-страницы admin_panel
/shop/products/   → демо-страница товаров
/shop/orders/     → демо-страница заказов
/shop/customers/  → демо-страница клиентов
```

JSON API витрины (приложение `storefront`, без DRF):

```txt
GET  /api/books/          → каталог: page, page_size (≤60), category, q, sort,
                            condition, min_price, max_price, rare
GET  /api/books/<id>/     → одна книга, 404 если снята с витрины
GET  /api/categories/     → жанры с количеством книг (кэш 300 с)
GET  /api/conditions/     → варианты сохранности с количеством книг
GET  /api/reservations/   → активные брони книг (no-store; mine по X-Client-Token)
POST /api/reservations/   → занять книгу на 1 час (X-Client-Token, CSRF)
DELETE /api/reservations/<id>/ → снять свою бронь (идемпотентно)
POST /api/orders/         → заказ: сумма и остатки пересчитываются на сервере
POST /api/subscribe/      → подписка на письма
```

Custom admin routes для ручных книг:

```txt
/admin/admin_panel/manualbook/search-eksmo/
/admin/admin_panel/manualbook/eksmo-template/<book_id>/
```

---

## 13. Шаблоны и frontend

В проекте есть простые шаблоны:

- `base.html` — общий layout с боковым меню
- `dashboard.html` — демо-панель
- `products.html` — демо-страница товаров
- `orders.html` — демо-страница заказов
- `customers.html` — демо-страница клиентов
- `manualbook_change_form.html` — форма с поиском по каталогу Эксмо
- `multiple_image_widget.html` — виджет загрузки нескольких фото
- `change_form.html` — кастомизация формы админки
- `change_list.html` — кастомизация списка админки

### Кастомные виджеты

В `admin_panel/widgets.py` определены:

- **`MultipleImageWidget`** — виджет для загрузки нескольких фотографий к книге. Хранит список путей в JSONField.
- **`TagInputWidget`** — теговый input для множественных значений. Используется для полей `author` и `publisher`.  
  Позволяет вводить несколько значений через Enter, отображает их в виде тегов-плипок с возможностью удаления.  
  Значения хранятся в `CharField` через разделитель `"; "` (точка с запятой + пробел).  
  Поддерживает автодополнение из существующих значений (через `search_field_view`), клавиатурную навигацию и мобильные устройства.  
  CSS: `admin_panel/static/admin_panel/css/tag_input.css`  
  JS: `admin_panel/static/admin_panel/js/tag_input.js`
Демо-страницы `/shop/` не подключены к реальным моделям и показывают статический текст.

---

## 14. Миграции

Миграции находятся в `admin_panel/migrations/`.
История миграций отражает развитие модели книги:

- начальные модели
- разделение авторов/жанров/категорий
- добавление publication year, publisher, cover type, language, pages
- добавление цены, старой цены, остатка, НДС
- добавление размеров, веса, ISBN
- добавление `source`
- добавление `OzonTemplate`
- конвертация размеров в мм
- конвертация веса в граммы
- исправления constraints и verbose names
- добавление paper_type (тип бумаги), target_audience (целевая аудитория), age_restrictions (возрастные ограничения), hashtags
- добавление book_type (тип книги: печатная, second-hand, букинистика)
- расширение cover_type (добавлены: softSuper, klapan, klapanSuper, poluKozha, hardSuper, textile, textileSuper, block, Bumvinyl, integral, integralSuper, leather, sheet, copper)
- расширение condition (добавлены: veriGood, satisfactorily, bad)
- добавление choices для language (russian, english, french, german)
- добавление choices для target_audience и age_restrictions
Текущая актуальная схема описана в `admin_panel/models.py`; именно её следует считать источником правды.

---

## 15. Деплой

В `доки.md` есть пример деплоя на VDS-сервер.

### 15.1. Параметры прода

| Параметр | Значение |
| --- | --- |
| Сервер | `semen@v3144166.hosted-by-vdsina.ru` |
| Сайт (канонический) | `https://goraknig.ru` (DNS на Cloudflare, с 2026-12-19) |
| Другие адреса | `www.goraknig.ru` и старый `v3144166.hosted-by-vdsina.ru` → 301 на `https://goraknig.ru` |
| TLS-сертификат | Let's Encrypt, cert-name `v3144166.hosted-by-vdsina.ru` (SAN: `v3144166.hosted-by-vdsina.ru`, `goraknig.ru`, `www.goraknig.ru`), автопродление — `certbot.timer` |
| Каталог проекта | `/home/semen/ready` |
| Ветка на сервере | `main` (источник правды для прода) |
| Виртуальное окружение | `/home/semen/ready/venv` |
| WSGI-сервер | gunicorn, systemd-юнит `gunicorn` |
| База данных | PostgreSQL, `shop_admin_db` |
| Шаблоны Ozon | `media/ozon_templates/` (в git не попадают, `*.xlsx` в `.gitignore`) |

### 15.2. Подготовка локально

Фича-ветки не деплоятся напрямую: сначала они вливаются в `main`, сервер тянет `main`.

```bash
cd /Users/rustamismagilov/Desktop/ready
git checkout main
git pull origin main
git merge price            # fast-forward, конфликтов не было
git push origin main
git log --oneline -3       # убедиться, что нужные коммиты на месте
```

Не делать `git add .`: в рабочем дереве бывают чужие правки (`READdoki.md`, старые `.xlsx`,
`.txt`), они не должны попадать в релизный коммит. Добавлять файлы точечно.

### 15.3. Состав релиза «маппинг цены Ozon»

- Коммит `cb3df2d` — маппинг колонки «Предельная цена, руб.» для нового шаблона
  `Печатная_книга_28.11.2026_1.xlsx` (`admin_panel/views.py`), тесты
  `admin_panel/tests_ozon_template.py`.
- Миграций **нет** — модели не менялись, `migrate` пройдёт как «No migrations to apply».
- Ветка `yaFoto` (Яндекс Object Storage, `boto3`, `PHOTO_S3_ENABLED`) **влита** в
  ветку `knigi` коммитом `347aed2` и деплоится вместе с ней.

### 15.4. Бэкап на сервере

Делается до любых изменений на сервере, даже если миграций нет.

```bash
ssh semen@v3144166.hosted-by-vdsina.ru
cd /home/semen/ready

git branch --show-current          # ожидаем main
git status --short                 # если грязно — разобраться, reset --hard не делать

# бэкап БД
sudo -u postgres pg_dump shop_admin_db > ~/backup_shop_admin_db_$(date +%F_%H%M).sql
ls -lh ~/backup_shop_admin_db_*.sql | tail -1

# бэкап .env и список активных шаблонов Ozon
cp .env ~/backup_env_$(date +%F_%H%M)
ls -la media/ozon_templates/
```

### 15.5. Обновление кода и рестарт

```bash
cd /home/semen/ready
git pull origin main               # ожидаем cb3df2d
source venv/bin/activate
python FFFFAILSSSS/manage.py check             # System check identified no issues
python FFFFAILSSSS/manage.py migrate --noinput # No migrations to apply
python FFFFAILSSSS/manage.py collectstatic --noinput
sudo systemctl restart gunicorn
```

В ветке `knigi` (после мержа `yaFoto`) `admin_panel/admin.py` импортирует `storage_s3`,
поэтому **до** `git pull`/рестарта нужен `pip install -r requirements.txt`
(в нём появился `boto3==1.44.7`), иначе gunicorn упадёт на импорте.

### 15.6. Загрузить новый шаблон Ozon (обязательно)

Фикс цены работает только вместе с новым шаблоном — файл `Печатная_книга_28.11.2026_1.xlsx`
в git не лежит, его нужно положить на сервер через админку:

1. Открыть `/admin/admin_panel/ozontemplate/`.
2. «Добавить шаблон Ozon» → загрузить `Печатная_книга_28.11.2026_1.xlsx`.
3. Указать `name`, диапазон годов как у прежнего шаблона, `is_active = True`.
4. Старый шаблон сделать неактивным (`is_active = False`), иначе при ≥2 активных шаблонах
   экспорт отдаёт ZIP вместо одного файла.
5. Сохранить — файл окажется в `media/ozon_templates/`.

Альтернатива без браузера: `scp` файла в `/home/semen/ready/media/ozon_templates/` и создать
запись в админке с указанием этого файла.

### 15.7. Проверка после деплоя

```bash
cd /home/semen/ready && source venv/bin/activate

# сервис живой, без Traceback в логах
sudo systemctl status gunicorn --no-pager | head -5
sudo journalctl -u gunicorn -n 30 --no-pager

# в активном шаблоне новая колонка цены распознаётся
python FFFFAILSSSS/manage.py shell -c "
from django.conf import settings
from openpyxl import load_workbook
from admin_panel.models import OzonTemplate
from admin_panel.views import _ozon_headers_and_mapping
t = OzonTemplate.objects.filter(is_active=True).order_by('-uploaded_at').first()
print('активный шаблон:', t.name, '|', t.file.name)
wb = load_workbook(settings.MEDIA_ROOT / t.file.name)
cols, res = _ozon_headers_and_mapping(wb['Шаблон'], '')
print('колонка 4:', cols.get(4), '| маппинг:', 4 in res)
"
```

Ожидаемо: `колонка 4: Предельная цена, руб.* | маппинг: True`. Плюс браузерная проверка:
выбрать 1–2 книги → экспорт в Ozon → в файле заполнены колонки **D «Предельная цена, руб.»**
и **E «Зачёркнутая цена»**.

Тесты (быстрые, БД не поднимают): `python FFFFAILSSSS/manage.py test admin_panel -v 1` → `Ran 30 tests ... OK`.

### 15.8. Откат

```bash
cd /home/semen/ready
git revert --no-edit cb3df2d
git push origin main
source venv/bin/activate && sudo systemctl restart gunicorn
```

`git reset --hard <хеш-предыдущего-коммита>` — только в крайнем случае и только после бэкапа из
15.4 (теряется история сервера). Восстановление БД:
`sudo -u postgres psql -d shop_admin_db < ~/backup_shop_admin_db_<дата>.sql`.

### 15.9. Типовые проблемы

| Симптом | Причина | Действие |
| --- | --- | --- |
| `git pull` падает: «local changes would be overwritten» | кто-то правил файлы на сервере | `git status`, сверить, `git stash` / `git checkout -- <файл>`; `reset --hard` не делать |
| 502, админка не открывается | gunicorn не поднялся | `sudo journalctl -u gunicorn -n 50 --no-pager`, исправить, `restart` |
| Цена в выгрузке пустая | активен старый шаблон или новый не загружен | повторить 15.6, проверить 15.7 |
| В выгрузке у первой книги «Ускоренный сбор отзывов = Да» | строка-пример нового шаблона не перезаписывается (известная проблема, отдельная задача) | пока чистить колонку H в xlsx перед загрузкой в Ozon |
| Статика «поехала» | не выполнен `collectstatic` | `python FFFFAILSSSS/manage.py collectstatic --noinput` + рестарт |
| Фото 404 | нет прав на `media/` | сверить владельца/права с остальными файлами |

### 15.10. Чек-лист релиза

- [ ] Фича-ветка влита в `main` и запушена (`git push origin main`).
- [ ] Бэкап БД и `.env` на сервере сделан.
- [ ] `git pull` → `check` → `migrate` → `collectstatic` → `restart gunicorn`.
- [ ] Новый шаблон Ozon загружен, старый деактивирован.
- [ ] `_ozon_headers_and_mapping` показывает `маппинг: True` для колонки 4.
- [ ] Тестовый экспорт: цена в колонке D заполнена.
- [ ] `journalctl -u gunicorn` без ошибок.

### Проверка количества книг с размерами на сервере

```bash
sudo -u postgres psql -d shop_admin_db -c "SELECT COUNT(*) FROM admin_panel_book WHERE height IS NOT NULL AND length IS NOT NULL AND width IS NOT NULL;"
```

---

## 16. Известные особенности и ограничения

1. **Ozon API отключён.**  
   Работает только экспорт в Excel-шаблон Ozon. Прямая загрузка через API закомментирована.
2. **Демо-страницы `/shop/` не являются магазином.**  
   Они не выводят товары, заказы и клиентов из БД.
3. **`dashboard.html` содержит устаревшую строку про Django 6.0.3.**  
   В `requirements.txt` и проекте используется Django 5.1.4.
4. **`import_books.py` — legacy-скрипт (source='eksmo').**  
   Более актуальный скрипт — `python FFFFAILSSSS/import_eksmo_books.py`.
5. **`import_ast.py` — импорт книг издательства АСТ (source='ast').**  
    Скрипт для импорта книг из JSON-файла издательства АСТ (\`JSON/dnevnikiAST.json\`). Поддерживает:
    - Парсинг размеров из поля format ("145, 207" → width/length)
    - Конвертацию веса из кг в граммы
    - Маппинг возрастных ограничений (0+, 6+ → 9+ и т.д.)
    - Автоматическое создание категорий по строковому названию
    - Пропуск дубликатов по ISBN + source
    - Режим --stdin для передачи JSON через пайп (без копирования на сервер)
    Использование: \`python FFFFAILSSSS/import_ast.py\` или \`cat books.json | python FFFFAILSSSS/import_ast.py --stdin\`.

6. **Размеры хранятся в мм.**  
   Для старых данных есть команда `convert_dims_to_mm`.
7. **Фото книг хранятся как JSONField (`Book.photos`) со списком из ≤10 значений.**  
   Значения могут быть двух видов: абсолютная ссылка на Яндекс Object Storage или
   относительный путь в `media/` (старые книги, режим `PHOTO_S3_ENABLED=False`).
   Загрузка выполняется в `BaseBookAdmin.save_model()`, отображение и экспорт —
   через `storage_s3.resolve_photo_url()`. Подробности — в разделе 6.
8. **Некоторые большие данные игнорируются Git.**  
   Для восстановления полного каталога нужны внешние JSON/Excel-файлы или серверная БД.
9. **В рабочей области уже есть изменения в старых `.md`-файлах.**  
   Этот файл создан отдельно как новая документация проекта.
10. **Автоматическое определение категории.**  
   Категория присваивается по году издания при сохранении книги. Логика в `BaseBookAdmin.save_model()`.
11. **Экспорт в несколько шаблонов Ozon поддерживается.**это работает только в локалке !
   Если активно несколько шаблонов `OzonTemplate` с разными диапазонами `year_from`/`year_to`, функция `export_books_to_ozon_template` распределяет книги по шаблонам согласно году издания. При одном активном шаблоне возвращается `.xlsx`; при двух и более — ZIP-архив (`ozon_templates_export.zip`) со всеми сгенерированными файлами.

11.**Экспорт в несколько шаблонов Ozon поддерживается.**это работает только в локалке !
   Если активно несколько шаблонов `OzonTemplate` с разными диапазонами `year_from`/`year_to`, функция `export_books_to_ozon_template` распределяет книги по шаблонам согласно году издания. При одном активном шаблоне возвращается `.xlsx`; при двух и более — ZIP-архив (`ozon_templates_export.zip`) со всеми сгенерированными файлами.
12. **Множественные авторы и издательства.**  
    Поля `author` и `publisher` в форме добавления/редактирования книги используют кастомный виджет `TagInputWidget`, который позволяет вводить несколько значений.  
    - Для добавления — нажмите Enter (или выберите подсказку)
    - Для удаления — нажмите × на теге или Backspace в пустом поле
    - Для автодополнения — начните печатать (подсказки из существующих значений)
    - Хранение в БД — через разделитель `"; "`, миграции не потребовались
13. **Яндекс Диск не подходит как источник фото для Ozon.**  
    Публичные ссылки `https://yadi.sk/i/...` отдают роботам страницу с капчей
    (`X-Yandex-Captcha: captcha`, финальный `content-type: text/html`), а прямая
    ссылка `downloader.disk.yandex.ru` временная. Поэтому используется
    Яндекс Object Storage (S3): `https://storage.yandexcloud.net/<bucket>/<key>`
    отдаёт сам файл (`image/jpeg`) без авторизации.

---

## 17. Полезные команды

```bash
# Проверка Django
python FFFFAILSSSS/manage.py check
# Применить миграции
python FFFFAILSSSS/manage.py migrate
# Импортировать книги Эксмо (самостоятельный скрипт)
python FFFFAILSSSS/import_eksmo_books.py --dry-run
# Импортировать книги АСТ из JSON
python FFFFAILSSSS/import_ast.py
# Импортировать книги АСТ через пайп (без сохранения JSON на сервере)
cat books.json | python FFFFAILSSSS/import_ast.py --stdin
# Обновить существующие книги Эксмо
python FFFFAILSSSS/import_eksmo_books.py --update
# Извлечь размеры из большого JSON
python FFFFAILSSSS/extract_dims.py --input vBaze/exmo_books.json --output vBaze/dims_only.json
# Заполнить размеры из compact JSON
python FFFFAILSSSS/manage.py apply_dims_from_json --dry-run
# Заполнить размеры из аннотаций
python FFFFAILSSSS/manage.py fill_dims_from_annotation --source eksmo --dry-run
# Конвертировать см в мм
python FFFFAILSSSS/manage.py convert_dims_to_mm --dry-run
# Заполнить isbn_digits для книг с ISBN (если поле пустое)
python FFFFAILSSSS/manage.py fill_isbn_digits
# Перенести локальные фото книг в Яндекс Object Storage (сначала dry-run)
python FFFFAILSSSS/manage.py upload_book_photos --dry-run
python FFFFAILSSSS/manage.py upload_book_photos --limit 10
python FFFFAILSSSS/manage.py upload_book_photos
# Собрать статику
python FFFFAILSSSS/manage.py collectstatic --noinput
# Замеры страниц админки «до/после» (запускать на сервере из корня проекта)
python deploy/measure_admin.py
# Тюнинг сервера: DEBUG=False, PostgreSQL, gunicorn, составной индекс (сначала dry-run)
bash deploy/optimize_A.sh --dry-run

# Витрина «Горы книг»: что показывать в каталоге (флаг is_published)
python FFFFAILSSSS/manage.py publish_books --source ozon --limit 500 --dry-run
python FFFFAILSSSS/manage.py publish_books --source ozon --limit 500
python FFFFAILSSSS/manage.py publish_books --genre classic --unpublish --limit 100
# Демо-каталог для локальной проверки (14 лотов из knigi/tests/fixtures/catalog.js, нужен node)
python FFFFAILSSSS/manage.py seed_demo_books
python FFFFAILSSSS/manage.py seed_demo_books --purge
# Пересобрать статическую витрину (нужен node + системный zip)
cd knigi && node scripts/build-site.js && node --test && cd ..
# Тесты витрины и API
python FFFFAILSSSS/manage.py test storefront
```

---

## 18. Ветки и Git

Репозиторий разделён на ветки по назначению. Рабочая (стабильная) ветка — `main`; ветки-фичи выносятся отдельно, чтобы не смешивать незавершённый код с рабочим.

| Ветка | Содержимое | Статус |

| **`main`** | Рабочая ветка: экспорт в несколько шаблонов Ozon (вкл. ZIP-архив при ≥2 шаблонах), справочники `shablon/*.xml` | ✅ Стабильная, запушена в `origin` |
| **`production`** | Совпадает с `origin/production` (состояние на сервере), без экспериментальных фич | ✅ Стабильная |
| **`feature/avito-xml`** | Экспорт выбранных книг в XML для Avito (`export_books_to_avito_xml`, `admin_panel/avito_catalogs.py`) | ⚠️ WIP — **не работает** (см. раздел 8) |
| **`feature/zip-export`** | Снапшот логики ZIP-экспорта (несколько активных шаблонов Ozon → `.zip`) | ✅ Рабочая, идентична `main` |

Справочные XML для Avito (`shablon/autor.xml`, `shablon/siries.xml`, `shablon/avito.xml`) лежат на `main`/`feature/zip-export`, но **не** на `feature/avito-xml`. При доработке Avito-экспорта подтяните их в ветку фичи:

```bash
git checkout feature/avito-xml
git merge main        # подтянуть shablon/*.xml
```

Публикация веток на GitHub:

```bash
git push -u origin main feature/avito-xml feature/zip-export
```

---

## 19. Оптимизация админки `/admin/admin_panel/eksmobook/`

Диагностика выполнена на живом проде `v3144166.hosted-by-vdsina.ru` (только чтение,
временные скрипты после себя убраны). Все цифры ниже — **замеры на этом сервере**,
а не оценки.

---

### 1. Что сделано в этом патче

#### Вариант B — код (в этом репозитории, нужен деплой)

| Файл | Что изменено |
|---|---|
| `admin_panel/admin.py` | добавлены `PublicationPeriodFilter` и `TopPublisherFilter`; в `BaseBookAdmin.list_filter` убраны прямые `publisher` и `publication_year` |
| `shop_admin/settings.py` | добавлена явная секция `CACHES` (LocMemCache) под кэш фильтра издательств |

#### Вариант A — сервер (скрипт, запускается на сервере)

| Файл | Что делает |
|---|---|
| `deploy/optimize_A.sh` | `DEBUG=False`, тюнинг PostgreSQL, gunicorn sync → gthread, составной индекс, остановка мёртвого деплоя |
| `deploy/measure_admin.py` | замер страниц админки «до/после» |

---

### 2. Как применить

#### Шаг 0. Привести рабочую копию прода в порядок

Сейчас на сервере ветка `main`, HEAD на `15051e7`, и есть **незакоммиченная правка**
`admin_panel/migrations/0096_normalize_language_and_target_audience.py`.

Проверено: её содержимое **побайтово совпадает** с тем, что уже лежит в `main`
(коммит `17e9674`). То есть исправление сделали руками прямо на сервере вместо
деплоя. Его можно безопасно отбросить и просто подтянуть коммиты:

```bash
cd /home/semen/ready
git checkout -- admin_panel/migrations/0096_normalize_language_and_target_audience.py
git pull origin main      # приедет ровно тот же самый фикс 0096 (origin/main = 17e9674)
```

Проверено: `origin/main` указывает на `17e9674` — тот самый фикс. Прод стоит на
`15051e7`, то есть отстаёт на один коммит. Отбрасывать правку безопасно: её
содержимое придёт из репозитория.

Если этого не сделать, `git pull` и `git cherry-pick` будут спотыкаться о грязное
дерево, а `git reset --hard` уничтожит этот фикс.

#### Шаг 1. Код (вариант B)

```bash
# локально
git add admin_panel/admin.py shop_admin/settings.py deploy/
git commit -m "perf: фильтры админки — периоды вместо DISTINCT по 726k строк"
git push origin main

# на сервере
ssh semen@v3144166.hosted-by-vdsina.ru
cd /home/semen/ready
git pull origin main
source venv/bin/activate
python FFFFAILSSSS/manage.py collectstatic --noinput
sudo systemctl restart gunicorn
```

Миграции не нужны — модели не менялись. `python FFFFAILSSSS/manage.py check` проходит без замечаний.

> Учтите: локальная ветка `main` сейчас **на 2 коммита впереди `origin/main`**
> (`6a8c3e4` про tnved_code и `3f3b39b` про READdoki.md). `git push origin main`
> отправит и их — это нормально, просто чтобы не было неожиданностью.
> Альтернатива, если не хотите тащить их в прод сейчас:
> ```bash
> git checkout -b perf/admin-filters
> git add admin_panel/admin.py shop_admin/settings.py deploy/
> git commit -m "perf: фильтры админки — периоды вместо DISTINCT по 726k строк"
> git push origin perf/admin-filters
> ```
> и на сервере `git cherry-pick <хеш>`.

#### Шаг 2. Сервер (вариант A)

```bash
cd /home/semen/ready

# сначала посмотреть план, ничего не меняя
bash deploy/optimize_A.sh --dry-run

# применить; индексы лучше создавать ночью — это несколько минут нагрузки на диск
bash deploy/optimize_A.sh
```

Скрипт идемпотентен, бэкапит `.env` и `gunicorn.service` в
`/home/semen/ready/backups/optimize-A-<timestamp>/`.

#### Шаг 3. Проверка

```bash
cd /home/semen/ready && source venv/bin/activate
python deploy/measure_admin.py
```

---

### 3. Замеры: до и после

Страница прогонялась через Django test client на самом сервере с суперпользователем.

| Метрика | Было | После B (замерено) |
|---|---|---|
| **Список книг** | **15.79 с / 15.5 МБ** | **4.14 с / 248 КБ** |
| Список + поиск `?q=война` | 27.09 с | — (лечится вариантом D) |
| Форма добавления | 0.11 с | 0.11 с |
| Ссылок в сайдбаре | 82 722 | 54 |

Что ушло из 15.79 с:

| Запрос | Было | Стало |
|---|---|---|
| `SELECT DISTINCT publisher` | 4.78 с + 15.4 МБ HTML | **0** |
| `SELECT DISTINCT publication_year` | 4.26 с | **0** |
| `SELECT COUNT(*)` пагинатора | 4.03 с | 3.34 с (это вариант C, ещё не сделан) |
| Отрисовка шаблонов | ~2.5 с (следствие `DEBUG=True`) | лечится вариантом A |

Оставшиеся ~4 с — это ровно тот `COUNT(*)`, который убирает вариант C.

---

### 4. Что нашлось попутно и важно знать

#### 4.1. Фильтр по издательству был не просто медленным, а катастрофическим

Админка сортирует список по `created_at DESC` с `LIMIT 100`. Когда применён фильтр по
издательству, планировщик идёт по индексу `book_created_at_idx` назад и **отбрасывает всё,
что не подходит**:

```
Index Scan Backward using book_created_at_idx
  Filter: publisher = 'Издательство АСТ'
  Rows Removed by Filter: 457067        <-- вот оно
  Execution Time: 56543 ms
```

Книги в таблице **не сгруппированы по издательству**: АСТ импортирован раньше, а последние
сотни тысяч строк — почти целиком Эксмо. Поэтому «свежий» индекс приходится просматривать
почти насквозь.

Замеренные страницы с фильтром издательства **до** составного индекса:

| Значение фильтра | Время страницы |
|---|---|
| `Издательство "Эксмо"` | **100.85 с** |
| `Издательство АСТ` | **74.37 с** |
| `М.: АСТ` | 9.20 с |

Это **не регресс от варианта B**: такой запрос был ровно таким же медленным и до патча —
просто раньше до него было почти невозможно добраться через список из 82 024 значений.
Вариант B делает фильтр доступным, поэтому составной индекс обязателен:

```sql
CREATE INDEX CONCURRENTLY book_publisher_created_idx
    ON admin_panel_book (publisher, created_at DESC);
```

Он превращает это в чтение ровно 100 строк индекса вместо 456 967 отброшенных.
Скрипт `deploy/optimize_A.sh` создаёт его автоматически.

> Проверить фактический эффект можно только после создания индекса — `deploy/measure_admin.py`
> покажет время по строке «Список + фильтр издательства».

#### 4.2. Что НЕ помогает (проверено, в патч не вошло)

| Гипотеза | Результат замера | Вывод |
|---|---|---|
| `max_parallel_workers_per_gather = 0` (1 vCPU) | COUNT(*) **5.52 с** против 4.72 с с параллелью | **хуже**, не трогаем |
| `random_page_cost = 1.1` | план не меняется, 5.29 с | бесполезно, не трогаем |
| `work_mem` 4 → 16 МБ для `DISTINCT publisher` | сорт ушёл в память (7.6 МБ), но время то же | не главное, но оставляем |
| Индексировать `publisher` (одиночный) | индекс уже есть, план всё равно seq scan | дело не в индексе, а в `ORDER BY` + `LIMIT` |
| Создать `(publication_year, created_at DESC)` | периоды и так работают: worst case «до 1950» = 1.1 с, остальные < 5 мс | **не нужен** |

#### 4.3. Дрейф схемы: 7 индексов из `models.py` отсутствуют в БД

Миграции `0077` и `0078` помечены применёнными (24.06.2026), но их индексов в базе нет:

```
book_isbn_idx        book_author_idx      book_series_idx
book_category_idx    book_condition_idx   book_cover_type_idx
book_book_type_idx
```

**`python FFFFAILSSSS/manage.py migrate` это не починит** — Django считает, что они уже созданы. Судя по
всему, таблицу когда-то пересоздавали, а `django_migrations` сохранился.

Хорошая новость: на текущую скорость они не влияют (фильтры по этим полям идут через `choices`
или FK-индекс). Это гигиена схемы, а не производительность. Если захотите восстановить:

```sql
CREATE INDEX CONCURRENTLY IF NOT EXISTS book_isbn_idx       ON admin_panel_book (isbn);
CREATE INDEX CONCURRENTLY IF NOT EXISTS book_author_idx     ON admin_panel_book (author);
CREATE INDEX CONCURRENTLY IF NOT EXISTS book_series_idx     ON admin_panel_book (series);
CREATE INDEX CONCURRENTLY IF NOT EXISTS book_book_type_idx  ON admin_panel_book (book_type);
CREATE INDEX CONCURRENTLY IF NOT EXISTS book_condition_idx  ON admin_panel_book (condition);
CREATE INDEX CONCURRENTLY IF NOT EXISTS book_cover_type_idx ON admin_panel_book (cover_type);
ANALYZE admin_panel_book;
```

`book_category_idx` создавать не нужно — он дублирует автоматический FK-индекс
`admin_panel_book_category_id_f4540259`.

#### 4.4. Кэш `LocMemCache` — на каждый воркер свой

В `settings.py` стоит локальный кэш процессов. У gunicorn 2 воркера, значит агрегат
топ-50 издательств посчитается 2 раза за 6 часов (≈5.2 с каждый раз). Это приемлемо.
С Redis кэш будет общим — код при этом не меняется, только `BACKEND`/`LOCATION`.

#### 4.5. Что уже один раз уронило прод: `Meta.ordering` + `DISTINCT`

Из незакоммиченной правки миграции 0096 (см. шаг 0) видно, что предыдущая её версия делала:

```python
Book.objects.exclude(language='').values_list('language', flat=True).distinct()
```

У `Book` задано `Meta.ordering = ['-created_at']`, поэтому Django подставил `created_at`
в `SELECT DISTINCT`. `created_at` уникален → вернулась почти вся таблица (726 k строк),
PostgreSQL отсортировал её целиком, а Django материализовал сотни тысяч строк в Python.
Итог, судя по комментарию в самой правке: 16+ ГБ чтения, 2 ч 43 мин CPU, диск 100 %,
`PANIC: could not write to pg_wal/xlogtemp` и аварийное завершение PostgreSQL
(crash recovery прошёл, данные уцелели). PostgreSQL на момент диагностики был поднят
примерно за 3 часа до неё, а исправленная 0096 применилась уже после рестарта.

Это ровно тот класс ошибки, от которого страхует `.order_by()` в `TopPublisherFilter`.
Правило для этого проекта простое: **любой `distinct()` или `annotate()` по `Book`
обязан начинаться с `.order_by()`**.

---

### 5. Полный диагноз (исходное состояние)

**Сервер:** 1 vCPU, 961 МБ RAM (+2 ГБ swap, 276 МБ занято), диск 10 ГБ (64 %),
`rotational=1`, PostgreSQL 16, `shared_buffers` 128 МБ, **cache hit 60 %**,
gunicorn 2 sync-воркера, `DEBUG=True`, второй мёртвый gunicorn из `/var/www/ready`.

**Данные:** `admin_panel_book` — **726 235 строк** (eksmo 577 658 / ast 147 818 / manual 759),
**937 МБ**, 12 индексов, **82 024 уникальных издательства**, 219 уникальных годов.

**Причины тормозов по вкладу:**

1. Фильтр `publisher` — `SELECT DISTINCT` по 726 k строк (4.8 с) **плюс** 82 722 ссылки
   в HTML = 15.4 МБ, от которых виснет браузер. → **исправлено в B**
2. `SELECT COUNT(*)` пагинатора — 4 с на каждое открытие. → *остаётся, вариант C*
3. Фильтр `publication_year` — ещё 4 с. → **исправлено в B**
4. Поиск: 13 полей `icontains` → `UPPER(col) LIKE UPPER('%...%')`, полный скан ~9.9 с.
   → *остаётся, вариант D*
5. `DEBUG=True` — нет кэша шаблонов, все 107 запросов пишутся в память. → **исправлено в A**
6. `_search_all_books()` делает `list(qs)` — выгружает все 726 k объектов в память Python
   (4.3–4.6 с на каждый AJAX при вводе). → *остаётся, вариант D*
7. Cache hit 60 % + 128 МБ `shared_buffers` + HDD. → **частично в A**
8. 2 sync-воркера: два медленных запроса блокируют весь сайт. → **исправлено в A**
9. `list_display` из 29 колонок. → *остаётся*
10. `EksmoBookAdmin.get_queryset` отдаёт все 726 k книг, хотя раздел называется «База книг».
    → *остаётся, продуктовое решение*

---

### 6. Что осталось на потом

#### Вариант C. Убрать `SELECT COUNT(*)` — минус последние 4 секунды

```python
# admin_panel/paginator.py
from django.core.paginator import Paginator
from django.db import connection


class ApproxCountPaginator(Paginator):
    """Не считает строки по всей таблице, если фильтров нет."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._count = None

    @property
    def count(self):
        if self._count is None:
            self._count = self._compute_count()
        return self._count

    def _compute_count(self):
        qs = self.object_list
        model = getattr(qs, 'model', None)
        if model is None or qs.query.where:
            return self.object_list.count()
        try:
            with connection.cursor() as cur:
                cur.execute(
                    "SELECT reltuples::bigint FROM pg_class WHERE oid = %s::regclass",
                    [model._meta.db_table],
                )
                return max(cur.fetchone()[0], 0)
        except Exception:
            return self.object_list.count()
```

```python
class BaseBookAdmin(admin.ModelAdmin):
    paginator = ApproxCountPaginator
    list_per_page = 25
```

Число страниц станет приблизительным — для 726 k строк это неважно.

#### Вариант D. Поиск и автодополнение

Ключевой нюанс: Django для `icontains` генерирует **`UPPER(col) LIKE UPPER('%...%')`**, а не
`ILIKE`. Поэтому триграммный индекс нужен **по выражению `UPPER(col)`** — обычный
`gin (col gin_trgm_ops)` не будет использован (проверено через `EXPLAIN`):

```sql
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE INDEX CONCURRENTLY book_title_trgm
    ON admin_panel_book USING gin (UPPER(title) gin_trgm_ops);
-- аналогично author, author_oblozh, publisher, series, isbn_digits
```

Плюс переписать `_search_all_books()`, убрав `list(qs)` (все 492 748 строк с ISBN имеют
заполненный `isbn_digits`, поэтому питоновский перебор не нужен вообще), и сократить
`search_fields` с 13 полей до 5.

#### Вариант E. Инфраструктура

2 vCPU / 4 ГБ RAM / NVMe. Сейчас БД 937 МБ при 1 ГБ RAM и HDD — cache hit 60 %.
Это устраняет первопричину, а не симптомы. Плюс Redis под кэш и `CONN_MAX_AGE = 60`.

---

### 7. Безопасность — отдельно

`DEBUG=True` на проде (закрывается вариантом A) означал, что любая 500-я ошибка отдаёт
наружу трейсбек с настройками, SQL и путями к файлам. В логах nginx при этом видны
активные сканы: `/.git/config`, `/055b92507911e16e307c8525bae08828`,
`/LAPI/V1.0/System/DeviceBasicInfo` (эксплойт IP-камер). Закрыть это стоит в первую очередь.

---

### 8. Удаление фильтров из сайдбара (26.09.2026)

По задаче боковая панель фильтров почищена: остался только «Период издания».

| Фильтр | Тип | Было | Стало |
|---|---|---|---|
| `category` | встроенный Django (`RelatedFieldListFilter`) | в сайдбаре | убран |
| `genre` | встроенный (`ChoicesFieldListFilter`) | в сайдбаре | убран |
| `language` | встроенный | в сайдбаре | убран |
| `book_type` | встроенный | в сайдбаре | убран |
| `TopPublisherFilter` | кастомный | в сайдбаре | убран |
| `PublicationPeriodFilter` | кастомный | в сайдбаре | **оставлен** |

Правка одна на обе страницы: `BaseBookAdmin.list_filter` в `admin_panel/admin.py`.
Наследники — `EksmoBookAdmin` («База книг», `/admin/admin_panel/eksmobook/`),
`ManualBookAdmin` («Каталог — админка», `/admin/admin_panel/manualbook/`)
и `OzonBookAdmin` («Книги из Ozon», `/admin/admin_panel/ozonbook/`).

Классы `PublicationPeriodFilter` и `TopPublisherFilter` **в коде оставлены**:
`TopPublisherFilter` импортирует `deploy/measure_admin.py` (без него падают замеры)
и на него ссылается секция `CACHES` в `shop_admin/settings.py`.

| Файл | Что изменено |
|---|---|
| `admin_panel/admin.py` | в `BaseBookAdmin.list_filter` остался только `PublicationPeriodFilter`; убраны `'category'`, `'genre'`, `'language'`, `'book_type'` и `TopPublisherFilter` |
| `admin_panel/tests.py` | было 3 строки заглушки, добавлены 5 тестов |

Тесты (`SimpleTestCase`, база данных не нужна):

1. в `list_filter` ровно один фильтр — «Период издания»;
2. стандартных фильтров Django в сайдбаре больше нет;
3. `TopPublisherFilter` убран из сайдбара, но класс остался в модуле;
4. у «Базы книг» показывается только «Период издания», у «Каталога — админки» — ещё и «Кем добавлена» (см. подраздел 9);
5. у «Периода издания» статические `lookups` — запросов к БД нет.

Проверка:

```bash
python FFFFAILSSSS/manage.py check                # System check identified no issues (0 silenced).
python FFFFAILSSSS/manage.py test admin_panel -v2 # Ran 25 tests ... OK
```

Тесты не трогают PostgreSQL: `SimpleTestCase` не требует БД, раннер пишет
`Skipping setup of unused database(s): default.`

Чтобы фильтры исчезли на проде, нужен деплой кода и `sudo systemctl restart gunicorn`
(как в шаге 1 выше). Миграции не нужны — модели не менялись.

---

### 9. Фильтр «Кем добавлена» в «Каталог — админка» (26.09.2026)

Добавлен фильтр по автору записи (`Book.created_by`) с выбором сразу нескольких
пользователей.

| Что | Как |
|---|---|
| Заголовок в сайдбаре | «Кем добавлена» |
| Параметр в URL | `created_by`, мультивыбор: `?created_by=1&created_by=7` |
| Значения | только пользователи, добавившие книги в каталог (`source='manual'`), со счётчиками: `admin (5)` |
| Отдельный пункт | «Без автора (N)» — книги, у которых `created_by IS NULL` (импорт/скрипты) |
| Где показывается | только «Каталог — админка» (`ManualBookAdmin`); в «Базе книг» фильтра нет |
| Кэш | ключ `admin:created_by_users`, TTL 6 ч — как у `TopPublisherFilter` |

Почему свой класс `CreatedByFilter`, а не готовый фильтр Django:

- `created_by` заполняется только при создании книги через админку
  (`ManualBookAdmin.save_model`), поэтому список ограничен реальными авторами,
  а не всеми пользователями Django;
- штатный `SimpleListFilter` умеет только одно значение: в `__init__` он делает
  `value[-1]`. Поэтому все значения из query-строки читаются в своём `__init__`
  **до** вызова `super()`;
- Django передаёт фильтру список значений
  (`ChangeList.filter_params = dict(request.GET.lists())`), а ссылки сайдбара строит
  `ChangeList.get_query_string()` с `doseq=True` — поэтому мультивыбор работает
  без правки шаблонов;
- агрегат начинается с `.order_by()` — иначе `created_at` попадёт в `GROUP BY`
  (см. подраздел 4.5 про аварию из-за миграции 0096);
- значения из query-строки нормализуются в `__init__`: остаются только цифровые id
  и `none`, поэтому мусор (`?created_by=abc`) не считается выбранным и не попадает
  в ссылки сайдбара, а повторы (`?created_by=1&created_by=1`) схлопываются;
- подпись «Все» — обычная строка (как остальные подписи фильтров проекта, без gettext).

| Файл | Что изменено |
|---|---|
| `admin_panel/admin.py` | добавлен `CreatedByFilter`; в `ManualBookAdmin.list_filter` он подключён к общим фильтрам страницы |
| `admin_panel/tests.py` | +17 тестов: состав фильтров у двух страниц, `lookups` из кэша, чистая функция подписей `build_lookups`, мультивыбор в SQL (`IN (%s, %s)` с обоими id), «Без автора», нормализация мусора и дублей, ссылки сайдбара (добавление, снятие, сброс), связка с реальным `ChangeList` |

Как пользоваться:

1. открыть `/admin/admin_panel/manualbook/`;
2. клик по пользователю в блоке «Кем добавлена» — в URL появится `?created_by=<id>`;
3. клик по второму пользователю — в URL два параметра `created_by`, показываются книги обоих;
4. повторный клик по выбранному — снимает его; «Все» — сбрасывает фильтр целиком;
5. «Без автора (N)» — книги без автора записи.

Проверка:

```bash
python FFFFAILSSSS/manage.py check                # System check identified no issues (0 silenced).
python FFFFAILSSSS/manage.py test admin_panel -v2 # Ran 25 tests ... OK (БД не поднимается)
```

Ограничения: список авторов кэшируется 6 ч и не сбрасывается при сохранении книги
или смене имени пользователя — подписи и счётчики обновляются в течение этого
времени, а первый запрос после протухания платит за агрегат; счётчики есть прямо
в подписях, поэтому фасеты Django («Показать количество») у фильтра не выводятся —
как и у остальных кастомных фильтров проекта.

---

## 20. Краткое резюме

`ready` — это Django-админка для книжного магазина с упором на импорт каталога Эксмо, ручное управление товарами, загрузку фотографий и экспорт данных для Ozon. Основное рабочее место администратора — Django Admin. Основной источник товаров — модель `Book` с разделением по `source=manual` и `source=eksmo`. Фотографии книг загружаются в Яндекс Object Storage (S3) с публичными ссылками, пригодными для Ozon, и локальным fallback при недоступности облака; для уже существующих фото есть команда `upload_book_photos`. Для Ozon реализован безопасный офлайн-экспорт в Excel-шаблон, а прямой API пока отключён.

---

## 21. Витрина «Горы книг» (приложение `storefront`)

Статическая витрина из проекта `knigi` встроена в `ready` как главная страница.
Исходники и сборка лежат в `knigi/`, Django отдаёт страницы и JSON API.

### Что где

| Что | Где |
|---|---|
| Страницы витрины (сборка) | `knigi/dist/index.html` (CSS/JS внутри) + `knigi/dist/fonts/*.woff2` — шрифты отдельными файлами, на проде `/fonts/<имя>` |
| Исходники витрины | `knigi/src/` (шаблоны, partials), `knigi/assets/` (css, js, шрифты) |
| Сборка | `cd knigi && node scripts/build-site.js` (нужен node + системный `zip`) |
| Тесты витрины | `cd knigi && node --test` |
| Django-приложение | `storefront/` (`api.py`, `views.py`, `urls.py`, `serializers.py`, `tests.py`) |
| Маршруты | `/`, `/api/...` — в `shop_admin/urls.py` (`/desktop.html` и `/mobile.html` — старые адреса, 301 на `/`) |
| Пример конфига nginx | `deploy/nginx-ready.conf.example` |

### Как витрина получает данные

`knigi/assets/js/api.js` забирает каталог из `/api/books/`, жанры и сохранность —
из `/api/categories/` и `/api/conditions/`, заказ отправляет в `/api/orders/`.
Если API недоступен, `shop.js` показывает плашку «Каталог временно недоступен»
и заглушку «Каталог пополняется»; демо-каталога в сборке нет (фикстура
`knigi/tests/fixtures/catalog.js` — только для тестов и `seed_demo_books`).

### Что попадает в каталог

Только книги с `is_published=True`, `stock > 0` и заполненной ценой. По умолчанию
флаг выключен: 726 тыс. служебных лотов на витрину не выводятся. Включается
в админке (действия «Показать на витрине» / «Убрать с витрины») или командой
`python FFFFAILSSSS/manage.py publish_books`.

### Заказы

`POST /api/orders/` принимает корзину `{items: [{id, qty}]}` и контакты.
Сумма считается **по ценам в БД**, а не по присланным из браузера; остаток
уменьшается в `transaction.atomic()`; книга с нулевым остатком уходит из каталога.
Заказ получает номер `GK-000123` и виден в админке в разделе «Заказы витрины».
Есть CSRF-токен, honeypot-поле `website` и лимит 5 заказов с одного IP в минуту
(`LocMemCache`).

### Поля: `knigi` ↔ `Book`

| Витрина | Модель `Book` | Комментарий |
|---|---|---|
| `id` | `id` | в JSON строка — по ней строятся `data-атрибуты` |
| `title`, `author` | `title`, `author` | 1:1 |
| `year` | `publication_year` | `null` → `''` |
| `pages` | `pages` | `null` → `''` |
| `binding` | `cover_type` | код БД → ярлык (`get_cover_type_display`) |
| `condition` | `condition` | то же |
| `category` | `genre` | `genre_label` — ярлык, `genre` — код |
| `tag` | `book_type` | `Букинистика` / `Б/У` / `Печать по требованию` |
| `price`, `oldPrice` | `price`, `old_price` | числа, `null` → `0` |
| `rare` | `book_type` + `publication_year` | букинистика или издание ≤ 1955 |
| `cover` | — | типографическая обложка, цвета считаются от `id` |
| `desc` | `description` | отдаётся целиком, без ограничения по количеству знаков |
| — | `photos[0]` | `photo_url` (префикс `MEDIA_BASE_URL`) |
| — | `photos` | `photos` — все фото книги для карусели витрины (порядок админки) |

Картинки: `photos` — полные снимки (их показывает окно книги), витрина грузит
их лениво: сразу только активный слайд и соседний, остальные — `data-src` при
листании. Поле `thumbs` (превью WebP 480 px) витрина уже понимает, но API его
пока не отдаёт: шаг 2 плана `PLANSmd/planVesVitriny.md` пропущен, карточка
работает на оригиналах; при ошибке превью подменяется оригиналом (`data-full`).

### Витрина: изменения 25 декабря 2026

- **Превью фото в корзине и избранном** (коммит `6814977`): вместо типографской
  обложки выводится миниатюра `previewPhoto`: `thumbs[0]` → `photo` →
  `photos[0]`; при ошибке загрузки миниатюры `onPhotoError` подменяет её
  оригиналом по `data-full`. Если фото нет — обложка-заглушка с названием книги;
  правило, скрывавшее всё её содержимое, убрано.
- **Описание книги отдаётся целиком** (коммит `90a30e4`): прежняя обрезка
  `desc` до 400 знаков в `storefront/serializers.py` удалена — полный текст
  приходит и в каталоге, и в рекомендациях, и в детальной книге, и на
  `/book/<id>/`. В браузерном кэше `api.js` версия поднята до `v3`
  (`gory-knig:cache:v3:*`), лимит записи `CACHE_MAX_CHARS` — 700 КБ,
  `clearCache()` чистит все версии `gory-knig:cache:*`.
- После правок `dist` пересобран (`node scripts/build-site.js`), на проде
  нужны `ban` Varnish для `/`, `/index.html`, `^/api/` и рестарт gunicorn при
  изменении Python-кода; прод выкачен на `90a30e4`.
- **Бронирование книг в корзине на 1 час** (коммит `126a751`): при добавлении
  книги в корзину `shop.js` вызывает `POST /api/reservations/` с анонимным
  токеном браузера (`gory-knig:client:v1`, заголовок `X-Client-Token`), при
  удалении — `DELETE`; бронь живёт ровно 1 час и не продлевается, истёкшая
  убирает книгу из корзины с уведомлением. Модель `BookReservation` (миграция
  `0106`, одна строка на книгу), чужая активная бронь блокирует заказ
  (`409 book_reserved`), своя списывается при оформлении; лоты с `stock > 1`
  не бронируются и не блокируются. Лимиты: 30 активных броней на браузер,
  60 на IP, 60 POST/мин. Другим вместо «Купить» — жёлтая плашка
  «Зарезервирована», владельцу — «Книга зарезервирована за вами на 1 час»
  (20px в окне книги, 16px в корзине/избранном, на всю ширину правого
  контейнера). `/api/reservations/` идёт в Varnish `pass` и отдаётся с
  `Cache-Control: no-store`; истёкшие строки подчищаются в GET статусов;
  в админке бронь можно посмотреть и удалить (`BookReservationAdmin`).
- Прод выкачен на `126a751` 25.12.2026: бэкап
  `~/backup_shop_admin_db_2026-12-25_1624_126a751.sql.gz` (241M, `gzip -t` OK),
  `git pull --ff-only`, `manage.py check`, `migrate --noinput` (0106),
  `collectstatic`, VCL обновлён (`pass ^/api/reservations/`), Varnish и gunicorn
  перезапущены, `ban` для `^/api/`, `/`, `/index.html`. Проверка прода:
  главная 200 с новым CSS/JS, `/api/reservations/` — 200 `no-store`, POST без
  токена — 400 `client_token_required`, `/admin/` 200, ошибок в логах
  gunicorn нет. Тесты: Django 587 OK, Node 300 pass.

### Настройки (`shop_admin/settings.py`)

```python
SHOWCASE_DIST_DIR       # где лежит сборка витрины (по умолчанию knigi/dist)
SHOWCASE_MAX_AGE        # Cache-Control для страниц; 0 — no-cache
STOREFRONT_PAGE_SIZE    # 30 — размер страницы по умолчанию
STOREFRONT_MAX_PAGE_SIZE# 60 — потолок page_size
STOREFRONT_CACHE_TTL    # 300 с — кэш списков жанров и сохранности
STOREFRONT_ORDER_RATE_LIMIT  # 5 заказов с одного IP в минуту
```

### Локальная проверка

```bash
DB_USER=<локальный пользователь> python FFFFAILSSSS/manage.py migrate
DB_USER=<локальный пользователь> python FFFFAILSSSS/manage.py seed_demo_books   # 14 демо-книг
DB_USER=<локальный пользователь> python FFFFAILSSSS/manage.py runserver
# /            — витрина
# /api/books/  — каталог из БД
# /admin/      — заказы витрины, подписки, флаг «На витрине»
```
