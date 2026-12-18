# План: импорт books.json в прод-БД `ready` + массовые фото через Yandex Object Storage

Дата: 2026-12-08. Проект: `ready` (`registry/ready.yaml`, `/Users/rustamismagilov/Desktop/ready`).
Источник данных: `/Users/rustamismagilov/Desktop/ready/JSONSS/books.json`
(до переименования ключей был байт-в-байт равен `/Users/rustamismagilov/Desktop/ozon/books.json`,
sha256 `4f0f1711…`; после правки 08.12.2026 — `9377171d…`, копия в `ozon/` осталась со старыми ключами).
Статус: план согласован с человеком, работа не начата.

---

## 1. Цель

1. Создать в Django-админке `ready` **новый раздел `source='ozon'`** и залить туда
   весь каталог из `books.json` — **1902 книги, без дедупликации**.
2. Массово привязать к этим 1902 книгам фотографии (10 424 файла, 5,62 ГБ)
   через **Yandex Object Storage** (код уже написан в ветке `yaFoto`).

## 2. Исходные данные (проверено 2026-12-08)

**Файл `books.json`:** список, 1902 записи × 20 полей (набор ключей одинаков у всех),
5,4 МБ (5,35 MiB; до переименования ключей было 5,54 MiB), в git не попадает (`JSONSS/` в `.gitignore`).

| Поле | Заполнено | Что это / замечание |
|---|---|---|
| `category` | 1902 | НЕ `Book.genre`: русские ярлыки, 598 записей (31 %) не мапятся 1:1 |
| `author` | 1890 | max длина 60 (поле БД — 100) |
| `title` | 1902 | max длина 170 (поле БД — 200) |
| `publisher` | 1881 | max 85 (поле — 100) |
| `binding` | 1874 | ярлык («Мягкая обложка») → код `soft` |
| `pages` | 1889 | только цифры, приводится к `int` |
| `year` | 1900 | только цифры → `publication_year` |
| `length` / `width` / `height` | 867 / 867 / 866 | мм (длина, ширина, толщина); до 08.12.2026 — одна строка `dimensions` (`169X119X20`) |
| `weight` | 880 | граммы, 63…992 → `Decimal` (поле «Вес с упаковкой (г)») |
| `isbn` | 1729 | мусор и двойные ISBN — см. §5 |
| `language` | 1825 | все ярлыки есть в `LANGUAGE_CHOICES` (Старорусский, Венгерский, Румынский, Чешский добавлены 08.12.2026, миграция `0100`) |
| `annotation` | 1879 | = `description` (дубль по решению от 08.12.2026) |
| `price` | 1902 | строки `"489.00"`, диапазон 138…12 765 ₽, нулевых нет |
| `description` | 1879 | пишется в `Book.description` |
| `author_oblozh` | 1890 | «Автор на обложке» (ключ переименован 08.12.2026) |
| `illustrator` | 15 | «Иллюстратор», перенесено из прод-БД (`source='manual'`) 08.12.2026 |
| `translator` | 111 | «Переводчик», оттуда же |
| `paper_type` | 1786 | «Тип бумаги в книге»: ярлык → код (`Газетная` → `newsprint`) |
| `condition` | 1886 | «Сохранность книги»: ярлык → код (`Хорошая` → `good`) |
| `age_restrictions` | 1015 | «Возрастные ограничения»: значения уже совпадают с кодами (`16+`, `12+`, …) |
| `series` | 966 | «Серия»: max 58 (поле — 200) |
| `book_type` | 1901 | «Тип книги»: 1 запись «Антикварная книга» — кода нет |

**Ключи переведены на английский (08.12.2026).** Все 20 ключей записи — ASCII:
`Автор на обложке` → `author_oblozh`, `Тип бумаги в книге` → `paper_type`,
`Сохранность книги` → `condition`, `Возрастные ограничения` → `age_restrictions`,
`Серия` → `series`, `Тип книги` → `book_type`. **Значения остались русскими** —
ярлыки в коды переводит импортёр (§5). Правка идемпотентна, порядок ключей и форматирование
(`indent=2`, `ensure_ascii=False`) сохранены, сверка с бэкапом `/tmp/books_before_en_keys.json`:
расхождений значений 0. Пересборка `build_books_json.py` вернёт старые русские ключи
(`KEY_ORDER` в проекте `ozon`) — при пересборке генератор нужно править отдельно.

**Прод-БД (`shop_admin_db`, PostgreSQL 16):** `admin_panel_book` — **726 235 строк**
(eksmo 577 658 / ast 147 818 / manual 759), 937 МБ; 1902 новые строки = +0,26 %.
**Сервер:** 1 vCPU, 961 МБ RAM, диск 10 ГБ занят на 64 % (~3,5 ГБ свободно), gunicorn + systemd.
На сервере уже была авария: data-миграция `0096` уронила PostgreSQL (`could not write to pg_wal`).

## 3. Решения человека (обязательны к исполнению)

1. **Новый раздел `source='ozon'`**, в него вносим все 1902 книги **без дедупликации**.
2. **Жанры — расширять карту** `CATEGORY_TO_GENRE` под все значения файла.
3. **ISBN не резать**: увеличить `isbn` и добавить **второе поле** под второй ISBN.
4. `book_type = 'Антикварная книга'` → **не** `bookinist`; поле оставляем пустым.
5. Защита от повторного запуска: без `--force` импорт отказывает, если `source='ozon'` уже есть.
6. Фото — через Yandex Object Storage (код уже написан в ветке `yaFoto`, см. §7).
7. **Перед заливкой фото расширить лимит в админке с 10 до 30 фото на книгу** (§7.1).

## 4. Что меняется в схеме (одна миграция `0097`)

| Правка | Детали | Почему |
|---|---|---|
| `admin_panel/constants.py` | `SOURCE_OZON = 'ozon'`, строка `(SOURCE_OZON, 'Импорт Ozon')` в `SOURCE_CHOICES` | выбор источника; БД значения не проверяет, но Django фиксирует choices в миграции |
| `admin_panel/models.py` | `SOURCE_OZON = constants.SOURCE_OZON` в `Book` | обратная совместимость, как у `SOURCE_MANUAL/EKSMO/AST` |
| `admin_panel/models.py` | `isbn`: `max_length=20` → **60** | не режем; максимум в файле — 55 символов (`` `Когда вы будете в Спасском…` ``) |
| `admin_panel/models.py` | `isbn_2 = models.CharField(max_length=60, blank=True, null=True, verbose_name="ISBN (второй)")` | 23 записи содержат два ISBN через запятую |
| `admin_panel/models.py` | proxy `class OzonBook(Book)` (`verbose_name_plural = "Каталог — Ozon"`) | новый раздел; так же сделаны `ManualBook` и `EksmoBook` |
| `admin_panel/admin.py` | `OzonBookAdmin(BaseBookAdmin)`: `get_queryset → filter(source=SOURCE_OZON)`, `_set_source`, `isbn_2` в `list_display`/`fieldsets` | раздел в админке |
| `admin_panel/admin.py` | `BookRedirectAdmin.change_view/delete_view`: ветка `source='ozon'` → `admin:admin_panel_ozonbook_*` | без неё правка книги уводит в «Каталог — админка» |

`isbn_digits` не меняем: максимум цифр в одном ISBN — 14 (< 20).

## 5. Маппинг данных в импортёре

Общее правило: в БД лежат **коды** (`soft`, `good`, `russian`), в файле — **ярлыки**.
Обратные словари строятся из `admin_panel/constants.py` (`{label: code}`), руками не пишутся.

**Точные совпадения (100 % записей):** `binding` → `cover_type`, `condition` → `Book.condition`,
`paper_type` → `Book.paper_type`, `age_restrictions` → `Book.age_restrictions`.

**Язык (`language`, 1825):** 1820 мапятся 1:1; → `other`: `Старорусский` (2), `Венгерский`, `Румынский`, `Чешский`.

**Тип книги (`book_type`, 1901):** `Букинистика` → `bookinist` (1342), `Second-hand книга` → `second` (544),
`Печатная книга` → `printed book` (14), `Антикварная книга` (1) → `''` (по решению 4).

**ISBN (1729):**
- `split(',')`: первая часть → `isbn`, вторая → `isbn_2` (23 записи);
- `'0'` (244), `'-'` (3), пусто (173) — пишем как есть, дедупликации нет;
- 5 не-ISBN значений (`` `Когда вы будете в Спасском…` ``, `Во имя жизни. Зарубежные поэты о мире`,
  `ЛМА 130/БН2-05102017/13`, `Лестница в 45 ступеней`, `МИВ 193/БН2-25112016/40`) — сохраняем текст;
- `isbn_digits` = только цифры первой части.

**Жанр (`category` → `Book.genre`):** 1304 записи уже покрыты существующей картой
(`CATEGORY_TO_GENRE` в `import_books.py`), дополняем 598:

| `category` | Кол-во | → `genre` |
|---|---|---|
| Детективы | 129 | `detective` |
| Эзотерика и спиритизм | 87 | `esoterica_spirituality` |
| Саморазвитие и психология | 62 | `self_development` |
| Любовные романы | 58 | `romance` |
| Художественная литература | 49 | `hudozhka` |
| Энциклопедии и справочники | 41 | `encyclopedia_reference` |
| Красота, здоровье и спорт | 40 | `beauty_health` |
| Ужасы и триллеры | 22 | `horror` |
| Развитие детей | 16 | `early_childhood` |
| Познавательная литература | 16 | `scientific` |
| Изучение иностранных языков | 11 | `foreign_language` |
| Путешествия. Путеводители | 11 | `travel` |
| Пособия для школы | 10 | `school` |
| Абитуриентам, студентам и аспирантам | 8 | `university` |
| Юридическая литература | 6 | `law` |
| Досуг и творчество | 6 | `hobby_creativity` |
| Подростковая литература | 6 | `young_adult` |
| Компьютерные технологии | 5 | `information_technology` |
| Боевики | 2 | `boevic` |
| Фольклор | 1 | `epic_folklore` |
| Детская литература | 2 | `''` |
| «АСТ» (2), Радуга, Правда, Белый город, Бастион, Попурри, Мир, Московский дом книги, Открытки | 11 | `''` — мусор издательств в поле категории |


## 6. Импортёр `import_ozon_books.py` (новый файл в корне проекта)

Образец — `import_ast.py` (единственный legacy-скрипт с `--stdin` и созданием категорий).
Важно: `import_books.py`/`import_ast.py` пишут `price=0`, `stock=0` и `language='Русский'`
(ярлык вместо кода) — эти ошибки **не копировать**.

```
python import_ozon_books.py --dry-run                  # отчёт по маппингу, БД не трогаем
python import_ozon_books.py --limit 5                  # пробная партия
python import_ozon_books.py --file JSONSS/books.json   # боевой прогон
python import_ozon_books.py --force                    # повторный прогон поверх source='ozon'
```

Устройство:
- `argparse`: `--file` (по умолчанию `JSONSS/books.json`), `--dry-run`, `--limit`, `--force`;
- `django.setup()` как в `import_eksmo_books.py`; `transaction.atomic` на весь прогон,
  `Book.objects.bulk_create(..., batch_size=500)` — сервер слабый, WAL не копим;
- guard: `if Book.objects.filter(source=SOURCE_OZON).exists() and not force: CommandError`;
- заполняются: `title`, `author`, `author_oblozh`, `illustrator`, `translator`,
  `publisher`, `series`, `pages`, `publication_year`, `description` (+ `annotation`
  как источник), `price`, `weight`, `length`, `width`, `height`, `isbn`, `isbn_2`,
  `isbn_digits`, `genre`, `cover_type`, `condition`, `paper_type`, `book_type`,
  `age_restrictions`, `language`, `source='ozon'`;
- `stock=1` (дефолт модели), `sku` — см. открытый вопрос в §12, `photos=[]`,
  `created_by=NULL` (импорт, не человек); `category` (FK) не заполняем — оставляем `NULL`;
- ключи JSON после переименования (08.12.2026) почти совпадают с полями модели:
  `author_oblozh`, `paper_type`, `condition`, `age_restrictions`, `series`, `book_type` — один в один;
  переименование нужно только для `category` → `genre`, `binding` → `cover_type`,
  `year` → `publication_year`, `isbn` → `isbn` + `isbn_2`;
- отчёт: принято / пропущено / «не смаппилось: <значение> — N» по каждому полю;
- `--dry-run` ничего не пишет в БД и печатает первые 3 готовые записи для глазной проверки.

## 7. Фото: Yandex Object Storage уже реализован — ветка `yaFoto`

```
3ac89f7  загрузка фото книг в Яндекс Облако (S3)
8e2a9a7  описал интеграцию с Яндекс Object Storage в README
```
`yaFoto == origin/yaFoto` (`8e2a9a7`); в `main` (`cb3df2d`) и `production` (`12239b7`) её **нет**.
README на `main` (строка 739): «Ветка `yaFoto` … в этот релиз не входит и деплоится отдельно».
Подтверждения, что код рабочий: `boto3 1.44.7` в `venv/`, `__pycache__/storage_s3.pyc`,
в `.env` уже есть `PHOTO_S3_ENABLED` и `YC_S3_*` (значения не читаем).

| Файл в ветке | Что даёт |
|---|---|
| `admin_panel/storage_s3.py` (194) | `is_enabled()`, ленивый boto3-клиент (`s3v4`, path-style, таймауты/ретраи), `build_object_key()` → `book_photos/<sku|id-<pk>>/<uuid>.ext`, `build_public_url()`, `resolve_photo_url()`, `upload_book_photo()` (`put_object`, `Cache-Control: immutable`) |
| `management/commands/upload_book_photos.py` (186) | массовый перенос локальных `media/` → бакет: `--dry-run/--limit/--sku/--batch-size`, батчи по `id`, ключ детерминированный (повтор не плодит копии) |
| `admin.py` (+64) | загрузка из админки в облако после `super().save_model()` (нужен `pk` для папки), при ошибке — fallback в `media/` + `messages.warning`, лимит 10 проверяется до загрузки |
| `widgets.py` + `multiple_image_widget.html` | в админке видны и локальные пути, и облачные https |
| `views.py` (+5) | экспорт в Ozon отдаёт `resolve_photo_url()` — публичные ссылки |
| `tests_*` (44 теста) | `tests_storage_s3.py` (28), `tests_photo_upload.py` (7), `tests_upload_book_photos.py` (9), сеть замокана |
| `requirements.txt` | `+boto3==1.44.7` (перед рестартом gunicorn нужен `pip install -r`) |

**Почему это важно для 1902 книг:** все фото — 10 424 файла, **5,62 ГБ** (средний 565 КБ),
только обложки — 1,03 ГБ. Диск прод-сервера: 10 ГБ, занято 64 % → «как есть» не влезает.
Облако снимает вопрос места полностью.
### 7.1. Лимит фото 10 → 30 (обязательно ДО заливки)

Сейчас в коде лимит зашит числом `10` в трёх местах, а в облачной ветке — ещё и в тестах:

| Где | Что сейчас | Что должно стать |
|---|---|---|
| `admin_panel/constants.py` | константы нет | `MAX_BOOK_PHOTOS = 30` — единый источник |
| `admin_panel/admin.py` (main:515) | `obj.photos = (existing_photos + new_photo_paths)[:10]` | `[:MAX_BOOK_PHOTOS]` |
| `admin_panel/admin.py` (ветка `yaFoto`:530, 534) | `free_slots = max(0, 10 - len(existing_photos))`, `[...][:10]` | `MAX_BOOK_PHOTOS` в обоих местах |
| `admin_panel/widgets.py` | в контекст шаблона лимит не передаётся | передавать `max_photos = MAX_BOOK_PHOTOS` |
| `admin_panel/templates/admin_panel/multiple_image_widget.html:18` | «Добавить фотографии (до 10 файлов)» | «до {{ max_photos }} файлов» |
| `admin_panel/tests_photo_upload.py` (ветка `yaFoto`:144–148) | тест лимита на 10 | тест на 30 |
| `README.md` (ветка `yaFoto`, §6 п.6) | «лимит 10 фото проверяется до загрузки» | «лимит 30 фото» |

Почему именно 30:
- в выгрузке Ozon **34 книги имеют больше 10 фото** (11 — 10 книг, 12 — 9, 13 — 4, 14 — 2, 15 — 2,
  16 — 1, 17 — 3, 18 — 1, 19 — 1, 25 — 1); при лимите 10 **потерялось бы 117 файлов**;
- максимум по данным — 25 фото у одной книги, 30 даёт запас и остаётся читаемым в админке;
- **миграция не нужна**: `Book.photos` — `JSONField`, ограничения на длину списка в БД нет,
  лимит существует только в Python-коде админки;
- порядок важен: если залить фото раньше, чем поднять лимит, скрипт запишет полный список в БД,
  но при первом же сохранении книги через админку лишние ссылки обрежутся до 10.

**Связка «книга → фото» найдена на 100 %:**
`~/Desktop/ozon/knig-gora/shops/<магазин>/index.json` содержит `folder`, `sku`, `name`, `photos[{file}]`;
`name` = `title` в `books.json` — **сматчилось 1902 из 1902**, уникальных имён 1900
(2 совпадения разрешаем по `sku`), уникальных Ozon-SKU 1902.
Файлы лежат как `<shop>/<folder>/01.jpg … NN.jpg` (максимум 25 фото у одной книги).

**Выбранный вариант (B): скрипт `attach_ozon_photos.py`**
- читает файлы прямо из `shops/*/<folder>/*.jpg` и вызывает существующий
  `storage_s3.upload_book_photo(open(path,'rb'), book, key=...)`;
- в `Book.photos` попадают сразу https-ссылки, диск сервера не расходуется;
- ключ `book_photos/<sku>/<имя файла>` → повторный запуск перезаписывает те же объекты;
- опции: `--dry-run`, `--mode cover|all` (по умолчанию `cover`), `--limit`, `--shops`;
- `--dry-run` печатает количество файлов и суммарный объём, ничего не заливая;
- `Book.objects.bulk_update(..., ['photos'], batch_size=200)`, батчи по `id`;
- отчёт: привязано книг / фото / не найдено / ошибок загрузки.

Отвергнутый вариант A (штатный `upload_book_photos`): требует сначала положить 5,62 ГБ
в `media/` на сервере — места нет.

**Требования к бакету (README §6 ветки):** анонимное чтение объектов разрешено,
запись только по ключам сервисного аккаунта, листинг закрыт. Проверка:
```bash
curl -s -o /dev/null -w '%{http_code} %{content_type}\n' \
  'https://storage.yandexcloud.net/<bucket>/book_photos/<sku>/01.jpg'   # 200 image/jpeg
curl -s -o /dev/null -w '%{http_code}\n' \
  'https://storage.yandexcloud.net/<bucket>/'                            # 403
```

## 8. Порядок работ (один шаг = один отчёт, следующий только по «продолжай»)

**Шаг 0. Ветка `yaFoto` в `main`.** Merge и деплой делает человек (агент git не трогает).
После merge: `pip install -r requirements.txt`, `python manage.py check`, локальные тесты.

**Шаг 1. Схема.** `constants.py` (`SOURCE_OZON` + строка в `SOURCE_CHOICES`), `models.py`
(`isbn` 60, `isbn_2`, `Book.SOURCE_OZON`, proxy `OzonBook`) → `makemigrations` → `migrate`.
Проверка: `python manage.py check` — «no issues»; `python manage.py makemigrations --check --dry-run` — пус­то.

**Шаг 2. Админка.** `admin.py`: `OzonBookAdmin`, `isbn_2` в `list_display`/`fieldsets`,
ветка `source='ozon'` в `BookRedirectAdmin`.
Проверка: локальный `/admin/` — раздел «Каталог — Ozon» открывается, пустой список не падает.

**Шаг 3. Тесты админки/раздела.** `admin_panel/tests.py`: раздел отдаёт только `source='ozon'`;
redirect для `ozon` ведёт в `ozonbook`; `isbn_2` есть в списке полей.
Проверка: `python manage.py test`.

**Шаг 4. Импортёр + тесты импортёра.** `import_ozon_books.py` (§6) и тесты на фикстуре 5–7
записей: два ISBN через запятую → `isbn`+`isbn_2`; мусорный ISBN `'0'` сохраняется;
две записи с одинаковым ISBN создаются **обе** (дедупа нет); неизвестный язык → `other`;
«Антикварная книга» → `''`; повторный прогон без `--force` → `CommandError`;
`--dry-run` не создаёт строк.

**Шаг 5. Локальный прогон.** `--dry-run` → `--limit 5` → полный прогон →
`python manage.py shell -c "from admin_panel.models import Book; print(Book.objects.filter(source='ozon').count())"` = **1902**.
Спот-чек 3 книг в админке (цена, серия, сохранность, второй ISBN).

**Шаг 6. Лимит фото 10 → 30 (§7.1).** `constants.MAX_BOOK_PHOTOS = 30` + замены в `admin.py`
(2 места после merge `yaFoto`), `widgets.py`, шаблон виджета, тест лимита в `tests_photo_upload.py`.
Проверка: `python manage.py test`; локально загрузить 12 файлов к книге — сохранились все 12.

**Шаг 7. Фото.** `attach_ozon_photos.py` (§7): `--dry-run --mode all` (ожидаем 10 424 файла,
5,62 ГБ) → `--mode cover --limit 5` → полный `--mode cover` (1902 файла, ~1,03 ГБ).
Проверка: `curl` на 3 случайные ссылки → `200 image/jpeg`; в админке фото видны;
экспорт в шаблон Ozon подставляет `https://storage.yandexcloud.net/...`;
у книги из 25 фото в админке и в БД остаются все 25 (лимит 30 не режет).
Тесты скрипта: карта из фикстуры `index.json`, мок `storage_s3.upload_book_photo`,
`--dry-run` не пишет файлов и БД, книга без папки не роняет прогон, повторный запуск идемпотентен.

**Шаг 8. Деплой на прод** (только с явного «да», §10).

**Шаг 9. Память и документация.** `./bin/memory new session --project ready --title "…"`,
поправить `registry/ready.yaml` и `projects/ready/gotchas.md` (§11), раздел в `README.md`
про импорт Ozon и фото в облаке.

## 9. Тесты (правило проекта: без тестов задача не закрывается)

- Фреймворк — `unittest`/`SimpleTestCase`+`TestCase` Django, как в `admin_panel/tests.py` (сейчас 25 тестов);
  отдельные модули по образцу ветки `yaFoto` (`tests_storage_s3.py` и т.п.).
- Детерминированно: без сети (boto3 мокается), без времени и `sleep`; каждый тест готовит свои данные.
- Импортёр тестируется на локальной тестовой БД через `call_command`/прямой вызов функции
  с `--dry-run` и на маленькой фикстуре (не на 1902 записях).
- Обязательный минимум: маппинг ярлыков → коды, split ISBN, guard `--force`, дедупликации нет,
  неизвестные значения не роняют импорт, раздел админки фильтрует по `source`.
- Лимит фото: тест «12 фото к книге сохраняются целиком» и «31-е фото отбрасывается до загрузки»
  (на 10 фото такой тест пропускал бы потерю 117 файлов из выгрузки Ozon).
- Прогон после каждого шага: `python manage.py test` (полный вывод в отчёте).

## 10. Прод: бэкап, выкатка, откат

Перед любыми изменениями (README §15.4):
```bash
ssh semen@v3144166.hosted-by-vdsina.ru && cd /home/semen/ready
git branch --show-current          # ожидаем main, не production
sudo -u postgres pg_dump shop_admin_db > ~/backup_shop_admin_db_$(date +%F_%H%M).sql
cp .env ~/backup_env_$(date +%F_%H%M)
```
Выкатка: `git pull origin main` → `source venv/bin/activate` → `pip install -r requirements.txt`
(появился `boto3`) → `python manage.py check` → `python manage.py migrate --noinput` (0097)
→ `python manage.py collectstatic --noinput` → `sudo systemctl restart gunicorn`.

Импорт: сначала `python manage.py` / скрипт с `--dry-run`, затем боевой прогон.
После: `SELECT COUNT(*) FROM admin_panel_book WHERE source='ozon'` = 1902,
`/admin/` открывается, число остальных книг не изменилось (726 235 + 1902 = 728 137),
в логах gunicorn нет ошибок, `df -h` — диск не ушёл в ноль.

Проверить в прод-`.env`: `PHOTO_S3_ENABLED=True` и заполненные `YC_S3_*` (значения не выводить).

Откат импорта (по явному «да», не автоматически):
`DELETE FROM admin_panel_book WHERE source='ozon';` — 1902 строки, остальные источники не затронуты.
Откат фото — удалить объекты `book_photos/<sku>/` в бакете; ссылки в `Book.photos` чистятся вместе с книгами.

**Риски:** слабый сервер (1 vCPU / 961 МБ, уже был PANIC PostgreSQL на data-миграции `0096`) →
только `bulk_create` пачками, одна транзакция, окно низкой нагрузки; `ALLOWED_HOSTS='*'` — не наша задача.


## 11. Память harness: что устарело и требует правки

`registry/ready.yaml` и `projects/ready/gotchas.md` утверждают: «README описывает
`admin_panel/storage_s3.py` и настройки `PHOTO_S3_*`/`YC_S3_*` — кода и настроек нет».
**Это неверно**: код в ветке `yaFoto` (`3ac89f7`, `8e2a9a7`), ключи в рабочем `.env` есть,
`boto3` стоит в `venv/`. Поправить при шаге 8:
- gotchas: заменить строку на «S3 фото книг реализован в ветке `yaFoto`, в `main` не влит»;
- `branches.other`: добавить `yaFoto`, `yandex` (экспорт Яндекс Маркета), `filters`, `price`, `tnVedCode`;
- `db`: упомянуть, что прод-таблица — 726 235 строк (не 37 111 из старой заметки).

## 12. Открытые вопросы

1. **`sku` заполнять Ozon-артикулами из `index.json`?** (1902 уникальных значения; поле `unique`,
   это же ключ папки в бакете и колонка «артикул фото» в экспорте). Рекомендация: **да**, делать в шаге 4.
2. `Саморазвитие и психология` → `self_development` или `psychology`? (в §5 выбран первый вариант).
3. Режим фото по умолчанию: `--mode cover` (1902 обложки, 1,03 ГБ) или `all` (10 424 файла, 5,62 ГБ,
   в облаке места хватает — вопрос только времени загрузки и смысла).
4. ~~`dimensions` (9 записей) и `weight` (875) — сейчас пишем только `weight`~~ —
   закрыто 08.12.2026: `dimensions` разложено на `length`/`width`/`height` (мм),
   импортёр пишет их вместе с `weight`, а также `illustrator`/`translator`.

## 13. Найдено попутно (не трогаем без разрешения)

- `admin_panel/admin.py:594,602` — `BookRedirectAdmin` ссылается на `admin:admin_panel_eksombook_change`,
  а реальное имя URL — `admin_panel_eksmobook_*` (модель `EksmoBook`, миграция `0029`).
  Правка/удаление книги через `/admin/admin_panel/book/<id>/change/` падает в `NoReverseMatch`.
- `import_books.py:349` пишет `language='Русский'` (ярлык) вместо кода `russian` — исправлено
  миграцией `0096` для старых данных, но в скрипте ошибка осталась.
- `import_books.py`/`import_ast.py` пишут `price=0`, `stock=0` — не копировать в новый импортёр.

## 14. Что уже проверено (факты) и что нет

Проверено запуском/чтением кода 2026-12-08:
- состав и заполненность `books.json` (20 полей, 1902 записи), дубли и мусор ISBN;
- соответствие ярлыков кодам `admin_panel/constants.py` (все поля, кроме языка/типа книги/жанра);
- лимиты `max_length` и длины значений (переполнений нет, кроме `isbn`);
- наличие и содержимое ветки `yaFoto` (14 файлов, 44 теста), `boto3` в `venv`;
- имена переменных в `.env` (без значений) и `index.json` по 5 магазинам (1902/1902 матч);
- объём фото: 10 424 файла, 5,62 ГБ, обложки 1,03 ГБ; состояние диска прода — по README;
- переименование 6 ключей `books.json` в английские (08.12.2026): 1902 записи, 20 ASCII-ключей,
  расхождений значений 0 против `/tmp/books_before_en_keys.json`, повторный прогон байт-в-байт,
  `U+2028/U+2029` — 0/0, размер 5 611 646 байт.

Не проверено (требует доступа/запуска): пересечение ISBN с прод-БД (нужен read-only запрос
на сервере с разрешения), фактические цифры прод-БД на сегодня (726 235 — снимок из README),
работоспособность тестов ветки `yaFoto` на текущем `main` (нужен merge/worktree).

