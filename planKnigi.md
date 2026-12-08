# План: интеграция витрины «Горы книг» (knigi) в проект `ready`

Дата: 2026-12-08. Проект-хозяин: `ready` (`registry/ready.yaml`, `/Users/rustamismagilov/Desktop/ready`).
Интегрируемый проект: `knigi` (`registry/knigi.yaml`), копия исходников — `ready/knigi/`
(ветка `main`, HEAD `37e7d7d`, 56 файлов, 2,2 МБ, `node --test` — 57/57).
Опора на существующие документы: `knigi/knigi.md` §14 «Публикация (план)», §15 «Интеграция с Django-админкой».
Статус: **этапы 0–4 реализованы, этап 5 частично** (2026-12-08, ветка `knigi`).
Код: `storefront/` (API), `knigi/assets/js/api.js` (клиент), `admin_panel` (заказы,
флаг `is_published`), миграция `0097_knigi_storefront`. Прод не тронут:
миграции и деплой — по решению человека. Решения по открытым вопросам — в §12.

---

## 1. Цель

1. Витрина «Горы книг» открывается **с того же домена**, что и админка `ready`, по адресу `/`.
   Сейчас `/` — редирект на `/admin/`; админка остаётся на `/admin/`, демо-страницы — на `/shop/`.
2. Каталог витрины берётся **из БД `ready`**, а не из демо-массива `assets/js/data.js` (14 вымышленных лотов).
3. Корзина и оформление заказа доходят **до сервера** (заказ сохраняется в БД и виден в админке),
   а не теряются в `localStorage` браузера.
4. Ни один этап не ломает админку: `/admin/`, `/shop/`, экспорт Ozon, импорт книг, фото — как раньше.

**Не цель:** переписывать `knigi` на Django-шаблоны, тянуть `package.json`/npm-зависимости,
ставить Node на прод, менять дизайн и вёрстку витрины.

---

## 2. Что есть сейчас (факты, проверено 2026-12-08)

### 2.1. `ready`

| Параметр | Значение |
|---|---|
| Стек | Django 5.1.4, `psycopg2-binary`, `python-decouple`, `openpyxl`, `PyYAML` — 5 пакетов в `requirements.txt` |
| Приложение | `admin_panel`: `Book` (≈60 полей), `Category`, `OzonTemplate`, proxy `ManualBook`/`EksmoBook`; конфиг — проект `shop_admin` |
| Маршруты | `/` → редирект `/admin/`; `/admin/`; `/shop/` + `products/`, `orders/`, `customers/` (шаблоны без данных, `views.py:64-71`) |
| БД | PostgreSQL 16, `shop_admin_db`, `admin_panel_book` = **726 235 строк** (eksmo 577 658 / ast 147 818 / manual 759) |
| Источники | `constants.py`: `SOURCE_MANUAL`, `SOURCE_AST`, `SOURCE_EKSMO`; `SOURCE_OZON` появится в `planOzon.md` (шаг 1) |
| API | **нет**: DRF не установлен, ни одного JSON-эндпоинта |
| Статика/медиа | `STATIC_ROOT=staticfiles/`, `MEDIA_ROOT=media/`, `MEDIA_BASE_URL` из `.env`; `collectstatic` есть в чек-листе деплоя |
| Кэш | `LocMemCache`, TTL 300 с — **свой у каждого воркера** gunicorn |
| Прод | `semen@v3144166.hosted-by-vdsina.ru`, `/home/semen/ready`, gunicorn + systemd-юнит `gunicorn`, ветка `main` |
| Сервер | 1 vCPU, 961 МБ RAM, диск 10 ГБ занят на 64 % (~3,5 ГБ свободно) |
| nginx | **конфига в репозитории нет** — чем отдаются `/static/` и `/media/` на проде, не зафиксировано |
| Осторожно | `ALLOWED_HOSTS` по умолчанию `'*'` (`settings.py:12`) — на проде должен быть явный список |

### 2.2. `knigi`

| Параметр | Значение |
|---|---|
| Тип | статический сайт; Node без зависимостей (`package.json` нет, только stdlib) |
| Исходники | `src/pages/*.html` (3), `src/partials/` (22 файла), `assets/{css,js,fonts}` |
| Сборка | `node scripts/build-site.js` → `scripts/lib/build.js`: склейка partials по `<!-- include: -->`, инлайн CSS/JS/шрифтов (base64), упаковка `zip` |
| Результат | `dist/index.html` 358 КБ (выбор версии), `desktop.html` 429 КБ, `mobile.html` 438 КБ, `gory-knig-site.zip` 487 КБ; папки `assets` в `dist/` нет |
| Данные | `assets/js/data.js` (271 строка): `GORY_KNIG_BOOKS` — **14 демо-книг**, 7 категорий, 3 состояния; обложки — типографика на CSS, изображений нет |
| Логика | `assets/js/shop.js` (1 053 строки): каталог, поиск, фильтры, сортировки, избранное, корзина, «оформление заказа» |
| Хранение | `localStorage`: `gory-knig:cart:v1`, `gory-knig:favs:v1` (ошибки глушатся) |
| Заказ | отправки на сервер нет — только toast-уведомление |
| Тесты | `node --test` — 57 (build 6, pages 20, shop.catalog 11, shop.cart 10, shop.menu 8, index 2); сборке нужен системный `zip` |
| Готовность | `review.md`: 11 из 16 замечаний кодревью открыты; контакты и цены — демонстрационные |

**Вывод по паре проектов:** витрина уже готова как интерфейс, не хватает трёх вещей — источника данных,
серверной точки приёма заказа и места, откуда это отдаётся. Ровно это и разложено по этапам ниже.

---

## 3. Варианты интеграции и выбор

| # | Вариант | Что делаем | Плюсы | Минусы |
|---|---|---|---|---|
| A | **Гибрид: nginx отдаёт `dist/`, Django отдаёт JSON** (рекомендуется) | статика витрины файлами; каталог и заказы — Django-эндпоинты на том же домене | нет CORS; статику отдаёт nginx (1 vCPU не грузим); витрина не зависит от Python; 57 тестов `knigi` остаются в силе | нужен доступ к конфигу nginx на сервере и его фиксация в `deploy/` |
| B | Всё через Django: `TemplateView`/`FileResponse` на страницы `dist/` | админка и витрина в одном WSGI-приложении | один процесс, ничего не настраивать вне репозитория | 430 КБ HTML через gunicorn на 1 vCPU и 961 МБ RAM — лишняя нагрузка; кэш только `LocMem` |
| C | Полный перенос витрины в Django-шаблоны (`{% for book in books %}`) | SSR, SEO «из коробки» | нет дубля данных, шаблоны в админ-проекте | переписывание 22 partials и 1 053 строк JS; 57 тестов `knigi` умирают; дизайн ломается |
| D | Раздельно: витрина на Netlify/Vercel, API на поддомене | две площадки | прод не грузим | CORS, `django-cors-headers`, две точки деплоя, cookies/CSRF сложнее |

**Выбор: вариант A.** Обоснование: сервер слабый (1 vCPU / 961 МБ), страницы витрины тяжёлые
(инлайн CSS/JS/шрифты ≈ 0,4 МБ каждая) — их должен отдавать nginx, а не Python. Домен один →
POST-заказы идут с того же Origin, CORS и `django-cors-headers` не нужны. `knigi` остаётся
отдельным Node-проектом внутри `ready`, его 57 тестов продолжают работать.

---

## 4. Итоговая картина после всех этапов

```
https://<домен>/
├── /                 → nginx: knigi/dist/index.html   (выбор версии: desktop / mobile)
├── /desktop.html     → nginx: knigi/dist/desktop.html
├── /mobile.html      → nginx: knigi/dist/mobile.html
├── /api/books/       → Django: каталог из БД (JSON, пагинация, фильтры)
├── /api/books/<id>/  → Django: карточка
├── /api/categories/  → Django: жанры и количество книг
├── /api/orders/      → Django: POST, создание заказа
├── /api/subscribe/   → Django: POST, подписка
├── /admin/           → Django Admin (как сейчас)
├── /shop/            → демо-страницы admin_panel (как сейчас)
├── /media/           → обложки книг (media/book_photos)
└── /static/          → статика Django (админка)
```

Разделение ответственности:

| Слой | Кто отвечает | Файлы |
|---|---|---|
| Вёрстка, стили, поведение каталога | `knigi` (Node) | `ready/knigi/src/`, `ready/knigi/assets/` |
| Сборка статики | `knigi` (Node, локально) | `ready/knigi/scripts/build-site.js` → `ready/knigi/dist/` |
| Данные, заказы, права | `ready` (Django) | `ready/storefront/` (новое приложение) |
| Раздача статики и медиа | nginx на сервере | `ready/deploy/nginx-ready.conf` (появится) |

---

## 5. Этапы

Порядок обязателен: каждый следующий опирается на предыдущий, каждый заканчивается проверкой
и может быть откатан отдельно. Оценка объёма: S — до полудня, M — 1–2 дня, L — 3+ дня.

### Этап 0. Подготовка репозитория (S)

1. `ready/knigi/` уже скопирована (без `.git`, 56 файлов) — зафиксировать её в git как есть.
2. Разобраться с игнорами, иначе артефакт сборки не попадёт в коммит:
   - `ready/.gitignore` содержит `dist/` (правило действует на любой уровень вложенности);
   - `ready/knigi/.gitignore` тоже содержит `dist/` — вложенный файл работает, одного
     исключения в корне мало;
   - предлагаемое решение: в `ready/.gitignore` добавить `!knigi/dist/` и `!knigi/dist/**`,
     а в `ready/knigi/.gitignore` убрать строку `dist/` (с комментарием, почему).
3. Проверить воспроизводимость сборки в копии:

   ```bash
   cd ready/knigi
   node scripts/build-site.js      # требует системный zip
   node --test                    # ожидаем 57 тестов, 0 fail
   git status --short             # dist/ не должен «дрожать» после пересборки
   ```
4. Решить судьбу `dist/`: **коммитить артефакт** (1,6 МБ) или собирать на сервере.
   Рекомендация — коммитить: Node на проде не подтверждён, а сборка на 1 vCPU при каждом деплое не нужна.

**Проверка этапа:** `node --test` — 57/57; `git status` показывает только осознанно добавленные файлы.

### Этап 1. Витрина открывается по `/` (S)

1. Снять редирект: в `shop_admin/urls.py:25` `RedirectView(url='/admin/')` заменить на раздачу витрины
   (вариант B) **или** оставить Django-маршрут и отдать `/` nginx'у (вариант A).
2. Конфиг nginx зафиксировать в репозитории `deploy/nginx-ready.conf`:

   ```nginx
   root /home/semen/ready/knigi/dist;
   location = /             { try_files /index.html =404; }
   location = /desktop.html { try_files /desktop.html =404; }
   location = /mobile.html  { try_files /mobile.html =404; }
   location /static/ { alias /home/semen/ready/staticfiles/; }
   location /media/  { alias /home/semen/ready/media/; }
   location /admin/  { proxy_pass http://127.0.0.1:8000; }
   location /shop/   { proxy_pass http://127.0.0.1:8000; }
   location /api/    { proxy_pass http://127.0.0.1:8000; }
   ```

   Финальный вид согласовать с тем, что реально настроено на сервере (открытый вопрос 8).
3. Заголовки кэша для страниц витрины: `Cache-Control: public, max-age=300`
   (на время активной разработки — `no-cache`), для `/static/` и `/media/` — длинный кэш.
4. Проверки: `curl -I https://<домен>/` → 200 и `text/html`; `/desktop.html`, `/mobile.html` — 200;
   `/admin/` — 302 на логин; `/shop/` — 200.

**Риск этапа:** на проде окажутся **демонстрационные** лоты с выдуманными ценами и контактами
(`hello@gory-knig.example`). Решение: либо этап 1 выкатывать только на тестовый хост/локально,
либо до этапа 3 держать на витрине явную плашку «демонстрационные данные».

### Этап 2. API каталога (M)

1. Новое Django-приложение `storefront` (рядом с `admin_panel`): `api.py`, `urls.py`, `tests.py`,
   `apps.py`; подключить в `INSTALLED_APPS` и в `shop_admin/urls.py` как
   `path('api/', include('storefront.urls'))`.
2. Эндпоинты и контракт — §7. Только чтение, `GET`, без DRF: `JsonResponse`, `only()`,
   `select_related('category')`, пагинация.
3. Кто попадает в выдачу: по умолчанию только книги с `source='ozon'` (появятся после `planOzon.md`, шаг 4)
   и `stock > 0`; см. открытый вопрос 2 — возможно, понадобится поле-флаг «на витрине».
4. Тесты `storefront/tests.py`:
   - 200 и валидный JSON на `/api/books/`;
   - пагинация: `page=2` не повторяет первую;
   - фильтр по жанру и поиск по `title`/`author`;
   - сортировка `price` / `price_desc` / `new`;
   - `null` в `price`/`pages`/`year` не утекает в JSON как `null`, а приводится к `''`/`0`;
   - книга с `stock=0` в каталог не попадает;
   - `page_size=1000` урезается до 60.

**Проверка этапа:** `python manage.py test storefront` зелёный; `curl /api/books/` локально < 300 мс;
на страницу — **один** SQL-запрос (проверить через `connection.queries`).

### Этап 3. Витрина переключается на API (M/L)

1. Новый файл `ready/knigi/assets/js/api.js`: `fetch('/api/books/?...')`, сборка query-строки из `state`
   (`category`, `query`, `sort`, `maxPrice`, `conditions`), состояния «загрузка / пусто / ошибка».
2. `data.js` остаётся фолбэком: если API недоступен — витрина показывает демо-каталог и плашку
   «каталог временно недоступен», а не белый экран.
3. Карточка товара: типографическая обложка (`cover`) остаётся фолбэком; при наличии `photo_url`
   показывается фотография из `/media/book_photos/...` с `object-fit: cover`.
4. Тесты `knigi`: сейчас `tests/shop.catalog.test.js` работает на `data.js` — добавить проверки `api.js`
   через мок `fetch` (встроенные средства Node, без новых зависимостей).
5. Пересобрать `dist/`, прогнать `node --test` — 57+ тестов.

**Проверка этапа:** локальный сервер (`ready/knigi/SERVER.md`) показывает реальные книги из БД `ready`;
поиск/фильтры/сортировки работают; при остановленном Django витрина не падает.

### Этап 4. Заказы и подписки (L)

1. Модели в `admin_panel` (там уже `Book` и `Category`): `Order` (`number`, `customer_name`, `phone`,
   `email`, `comment`, `total`, `status`, `created_at`), `OrderItem` (`order` FK, `book` FK, `title`,
   `price`, `qty`), `Subscription` (`email`, `created_at`). Миграция — следующая свободная после `0096`
   (номер `0097` займёт схема импорта Ozon из `planOzon.md`, значит здесь будет `0098`).
2. `POST /api/orders/`: принимает корзину из `localStorage`, **пересчитывает сумму на сервере**
   по `Book.price` (цене из браузера не доверяем), проверяет `stock`, пишет в `transaction.atomic`,
   отвечает `{number, total}`.
3. `POST /api/subscribe/`: e-mail, защита от повторов (`get_or_create`).
4. CSRF: витрина и API на одном домене → cookie-схема Django работает; `api.js` отправляет
   `X-CSRFToken`, токен берётся из cookie (`ensure_csrf_cookie` на `/`).
5. Антиспам: honeypot-поле + ограничение частоты по IP через `LocMemCache` (TTL 60 с).
6. Админка: `Order`/`OrderItem`/`Subscription` в `admin.py` — `list_display`, суммы `readonly`,
   фильтр по статусу; доступ только персоналу.
7. Тесты: заказ создаётся, сумма считается по БД, `stock` уменьшается, пустая корзина → 400,
   неизвестный `book_id` → 400, спам упирается в лимит.

**Проверка этапа:** оформленный на витрине заказ виден в `/admin/admin_panel/order/` с верной суммой.

### Этап 5. SEO, эксплуатация, мелочи (S/M)

1. `robots.txt`, `sitemap.xml`, `404.html`, `favicon`/`apple-touch-icon`, OG-теги, `canonical`
   (чек-лист уже есть в `knigi.md` §14).
2. Заменить демо-контакты, убрать пометку «демонстрационный проект».
3. Решить судьбу двух версий (`index.html` → выбор): ручной выбор или авторедирект по ширине/UA.
4. `ALLOWED_HOSTS` — явный список доменов в `.env` прода; `CSRF_TRUSTED_ORIGINS` — с `https://`.
5. Мониторинг: `journalctl -u gunicorn`, лог nginx, `systemctl status gunicorn` — в чек-лист деплоя.

---

## 6. Сопоставление полей: `knigi` ↔ `Book`

| Поле `knigi` (`data.js`) | Поле `Book` | Как отдаём в API | Примечание |
|---|---|---|---|
| `id` (`'onegin'`) | нет | `id` — число, `sku` — артикул | открытый вопрос 3: нужен ли слаг |
| `title` | `title` | `title` | 1:1 |
| `author` | `author` | `author` | 1:1 |
| `year` | `publication_year` | `year` | `null` → `''` |
| `publisher` | `publisher` | `publisher` | 1:1 |
| `place` | нет | не отдаём или `''` | города издания в модели нет |
| `pages` | `pages` | `pages` | `null` → `''` |
| `binding` (ярлык «Полукожаный переплёт») | `cover_type` (код `poluKozha`) | `binding` = `get_cover_type_display()` | код в БД → ярлык в JSON |
| `condition` («Отличное») | `condition` (код `veriGood`) | `condition` = `get_condition_display()` | то же |
| `category` («Классика») | `genre` (код) и `category` (FK) | `genre` + `genre_label` | открытый вопрос 4 |
| `tag` («Редкость», «Антиквариат») | нет | `tag` = `''` пока | либо производное от `book_type`+`price`, либо новое поле |
| `price` | `price` (`Decimal`) | `price` — целое | в JS — число, не строка |
| `oldPrice` | `old_price` | `old_price` | `null` → `0` |
| `popularity` | нет | `popularity` = `0` | «по популярности» = сортировка `-created_at`/`-id` |
| `desc` | `description` | `desc` | 1:1 |
| `cover{bg,fg,accent,pattern,mark}` | нет | не отдаём | типографика строится на клиенте как фолбэк |
| — | `photos[0]` | `photo_url` | `/media/book_photos/...` |
| — | `stock` | `stock` | `0` → «нет в наличии», в каталог не попадает |

---

## 7. Контракт API (этап 2)

```
GET /api/books/?page=1&page_size=24&category=<code>&q=<текст>
                &sort=popular|price|price_desc|new&min_price=<int>&max_price=<int>
                &condition=<code>
→ 200 {
    "count": 1902, "page": 1, "pages": 80, "page_size": 24,
    "results": [ { "id", "sku", "title", "author", "year", "publisher", "pages",
                   "binding", "condition", "genre", "genre_label", "tag",
                   "price", "old_price", "popularity", "desc", "photo_url", "stock" } ]
  }

GET /api/books/<id>/  → 200 один объект (те же поля + `description` целиком), 404 если нет
GET /api/categories/  → 200 [{"code": "...", "label": "...", "count": 129}]
POST /api/orders/     → 201 {"number": "GK-000123", "total": 42000}
POST /api/subscribe/  → 201 {"email": "...", "created": true}
```

Правила:

- публично только `GET`; `POST` — с CSRF-токеном и honeypot;
- `page_size` по умолчанию 24, максимум **60** (сервер слабый, база 726 тыс. строк);
- сортировка `popular` на первом шаге = `-id` (поля `popularity` в модели нет);
- кэш `LocMemCache` 300 с только для `/api/categories/` и первой страницы каталога;
- никаких `SELECT *`: `only()` со списком полей из таблицы §6 + `select_related('category')`;
- ошибки единым форматом `{"error": "<код>", "detail": "<текст>"}`, без трейсбеков.

---

## 8. Хранение сборки и git-механика

| Что | Решение | Почему |
|---|---|---|
| Исходники `knigi` | папка `ready/knigi/` без `.git`, в git как обычные файлы | одна точка правды, `node --test` работает на месте |
| `dist/` | коммитим артефакт (4 файла, 1,6 МБ) | Node на проде не подтверждён; сборка при деплое на 1 vCPU не нужна |
| `.gitignore` | `!knigi/dist/` + `!knigi/dist/**` в корне, строку `dist/` из `knigi/.gitignore` убрать | иначе git не увидит артефакт (вложенное правило `dist/`) |
| Альтернатива «submodule» | не берём | сервер тянет `main` одной командой; submodule потребует `--recurse-submodules` в деплое |
| Правки в `knigi` | только через `ready/knigi` после переноса; копия в `~/Desktop/knigi` — источник/история | два каталога не должны разъезжаться: договориться, какой главный |

**Порядок работы после интеграции:** правим `ready/knigi/src|assets` → `node scripts/build-site.js` →
`node --test` → коммит (`src` + `dist` одним коммитом) → деплой.

---

## 9. Тесты и проверки

| Уровень | Что проверяем | Команда |
|---|---|---|
| Node (`knigi`) | сборка, partials, каталог, корзина, меню — 57 тестов, плюс новые на `api.js` | `cd ready/knigi && node --test` |
| Django (`storefront`) | контракт API, пагинация, фильтры, лимит `page_size`, формат ошибок | `python manage.py test storefront` |
| Django (заказы) | сумма по БД, `stock`, CSRF, honeypot, лимит частоты | `python manage.py test admin_panel` |
| Django (регресс) | админка и старые тесты не сломаны | `python manage.py test` |
| Смоук на проде | `/` 200, `/desktop.html` 200, `/api/books/` 200, `/admin/` 302 | `curl -sI` по списку |
| Данные | `count` в API = числу книг на витрине; в каталоге нет `stock=0` | сравнить с `manage.py shell -c` |

---

## 10. Риски и как их снимаем

| Риск | Причина | Мера |
|---|---|---|
| Сервер не тянет витрину | 1 vCPU, 961 МБ RAM, gunicorn уже обслуживает админку | статику отдаёт nginx; API — `only()` + пагинация + кэш; `page_size` ≤ 60 |
| Диск переполнен | 10 ГБ занято на 64 % (~3,5 ГБ) | `dist/` +1,6 МБ, фото уже в Облаке; перед деплоем `df -h`, чистить логи и старые бэкапы |
| Демо-цены на проде | 14 вымышленных лотов | плашка «демо» или выкат этапа 1 только на тестовый хост |
| Два источника правды | `~/Desktop/knigi` и `ready/knigi` | договориться о главном каталоге, второй — архив |
| Падение миграции (было на `0096`) | слабый WAL | `pg_dump` до деплоя (обязательно), миграции — не в час пик, батчи по 500 |
| Заказ с ценой из браузера | доверие клиенту | сумма считается на сервере по `Book.price` |
| Публичный API выкачивают | 726 тыс. строк в базе | `page_size` ≤ 60, лимит частоты, кэш, опционально закрыть `/api/` для чужих Referer |
| Админка и витрина на одном домене | общий Origin | `/admin/` под логином и `is_staff`, отдельные права, `ALLOWED_HOSTS` явным списком |
| Сломанные ссылки после снятия редиректа `/` → `/admin/` | закладки | оставить `/admin/` и добавить редирект с `/admin` (без слэша) |

---

## 11. Деплой и откат по этапам

Каждый этап деплоится отдельно, с бэкапом и явным «да» человека (правило `docs/rules/deploy.md`).

```bash
# 0. бэкап (обязательно, даже если миграций нет)
ssh semen@v3144166.hosted-by-vdsina.ru
cd /home/semen/ready
sudo -u postgres pg_dump shop_admin_db > ~/backup_shop_admin_db_$(date +%F_%H%M).sql
cp .env ~/backup_env_$(date +%F_%H%M)
df -h /                      # свободное место до правок
```

| Этап | Что на сервере | Нужен рестарт gunicorn | Новые пакеты |
|---|---|---|---|
| 0 | `git pull` (появляется `knigi/`, `dist/`) | нет | нет |
| 1 | правка конфига nginx в `deploy/`, `nginx -t`, `systemctl reload nginx` | нет | нет |
| 2 | `git pull`, `manage.py check`, `test`, `systemctl restart gunicorn` | да | нет |
| 3 | `git pull` (обновлённые `dist/`), перезагрузка страниц | нет | нет |
| 4 | `git pull`, `pip install -r requirements.txt` (если появятся), `migrate`, `restart` | да | только если добавим |
| 5 | `git pull`, `nginx -t`, `reload`, правки `.env` (`ALLOWED_HOSTS`) | да (после `.env`) | нет |

**Откат каждого этапа:**

- этап 1: вернуть `location = / { return 301 /admin/; }` и `systemctl reload nginx`;
- этап 2–4: `git revert <коммит>` (или `git checkout <предыдущий тег>`), `migrate` назад только если
  миграция откатываемая — иначе восстановление из `pg_dump` (миграции заказываем откатываемыми);
- этап 3: вернуть предыдущий `dist/` (лежит в git) — витрина сразу на демо-данных;
- общий откат: `systemctl stop gunicorn` не нужен; админка продолжает жить на `/admin/`.

**Порядок в день деплоя:** бэкап → `git pull` → `check` → `migrate` → `collectstatic` → `restart` →
смоук `curl` → просмотр `journalctl -u gunicorn -n 50`.

---

## 12. Открытые вопросы (решает человек)

1. **Домен и адреса.** Витрина на `/` того же домена — или поддомен (`shop.<домен>`), а `/` оставить
   редиректом в админку? От этого зависит конфиг nginx и cookie/CSRF.
2. **Что показывать в каталоге.** Только `source='ozon'` (1902 книги после импорта), все 726 235,
   или нужен флаг `is_published` в `Book` («на витрине»)? Рекомендация: флаг, иначе витрина
   показывает служебные лоты.
3. **Идентификатор книги в URL.** `id` (число, уже есть), `sku` (уникален, заполняется из Ozon)
   или слаг (поля нет, потребуется новое + миграция + заполнение для 1902 книг).
4. **Жанры и категории.** Отдавать `genre` (код + ярлык) или `Category` (FK, иерархия)?
   Сейчас `knigi` фильтрует по 7 плоским категориям.
5. **`dist/` в git.** Коммитить артефакт или собирать на сервере (тогда нужен Node на проде)?
6. **Где живёт API.** Новое приложение `storefront` или файл `admin_panel/api.py`?
   Рекомендация: `storefront` — витрина и админка не смешиваются.
7. **Две версии витрины.** Оставить ручной выбор (`index.html`) или автоматически определять
   мобильную по UA/ширине?
8. **Статика на проде.** Чем сейчас отдаются `/static/` и `/media/` (nginx? что-то ещё) —
   нужно посмотреть на сервере (`nginx -T`, `ss -ltnp`) и зафиксировать конфиг в `deploy/`.
9. **Телефон/почта/оплата.** Какие реальные контакты ставим вместо демо и нужен ли приём оплаты
   на этом этапе (или заказ = заявка менеджеру).

### Решения, принятые при реализации (2026-12-08)

| № | Вопрос | Решение | Где видно |
|---|---|---|---|
| 1 | Домен | Витрина на `/` того же домена; админка `/admin/`, демо-страницы `/shop/` | `shop_admin/urls.py` |
| 2 | Что показывать | Флаг `Book.is_published` (по умолчанию `False`) + `stock > 0` + `price > 0` | `storefront/api.py: visible_books()` |
| 3 | Идентификатор | Числовой `id`; в JSON — строка, чтобы работали `data-атрибуты` | `knigi/assets/js/api.js: mapBook()` |
| 4 | Жанры | `genre`: в API код + ярлык, на витрине разделы рисуются из `/api/categories/` | `storefront/api.py: categories()` |
| 5 | `dist/` | Коммитим артефакт; `dist/` убран из `knigi/.gitignore`, добавлены исключения в корневой | `.gitignore` |
| 6 | Где API | Отдельное приложение `storefront` | `storefront/` |
| 7 | Две версии | Оставлен ручной выбор (`index.html`), авторедиректа нет | `knigi/src/pages/index.html` |
| 8 | Статика на проде | Конфиг зафиксирован образцом `deploy/nginx-ready.conf.example`; реальный сервер не проверялся | `deploy/nginx-ready.conf.example` |
| 9 | Контакты и оплата | Заказ = заявка менеджеру, оплаты нет; демо-контакты в футере **не менялись** — нужны реальные от владельца | `knigi/src/partials/*/footer.html` |

**Что осталось человеку:** реальные контакты и текст «о магазине»; решение по публикации
книг на проде (`publish_books`), деплой (бэкап → `migrate` → `collectstatic` → `restart`),
сверка `deploy/nginx-ready.conf.example` с реальным nginx, импорт Ozon из `planOzon.md`.

---

## 13. Что проверено и что нет

**Проверено запуском и чтением кода 2026-12-08:**

- `ready`: `requirements.txt` (5 пакетов), `settings.py` (маршруты, `MEDIA`, `LocMemCache`, `ALLOWED_HOSTS='*'`),
  `shop_admin/urls.py` (редирект `/` → `/admin/`), `admin_panel/views.py` (демо-страницы без данных),
  поля `Book`, `constants.SOURCE_*` (`SOURCE_OZON` ещё нет), `dist/` в `.gitignore`, отсутствие `nginx`-конфига;
- `knigi`: 56 файлов, 2,2 МБ, `node --test` — **57 / 57 pass**, `data.js` — 14 книг и 7 категорий
  (проверено исполнением файла в Node), `dist` — три страницы 358/429/438 КБ + zip 487 КБ,
  сборка требует системный `zip`, `knigi.md` — 21 раздел, HEAD `37e7d7d`;
- сервер: 1 vCPU, 961 МБ RAM, диск 10 ГБ занят на 64 % (~3,5 ГБ) — из README/`servers/vds-ready.md`;
- `ready/knigi/` — копия совпадает с `~/Desktop/knigi` байт-в-байт (`diff -r`, без `.git`).

**Не проверено (нужен доступ или решение):**

- чем отдаётся статика и медиа на проде (конфига nginx в репозитории нет);
- есть ли Node на сервере (влияет на решение по `dist/`);
- реальные цифры БД на сегодня (726 235 — снимок из README), пересечение с источником Ozon;
- как поведёт себя gunicorn при публичном API на 1 vCPU — нужен замер после этапа 2;
- 11 открытых замечаний `review.md` в `knigi` — какие из них блокируют публикацию.

---

## 14. Сводка: минимальный путь до первой пользы

1. Этап 0 + этап 1 (S): витрина открывается по `/` со статикой, админка не тронута — **видно результат**.
2. Этап 2 (M): каталог из БД через `/api/books/` — **реальные книги**.
3. Этап 3 (M/L): витрина читает API — **реальные данные вместо демо**.
4. Этап 4 (L): заказы в БД и в админке — **можно принимать заказы**.
5. Этап 5 (S/M): SEO, контакты, мониторинг — **можно показывать людям**.

Всё, что выходит за эти рамки (оплата, доставка, личные кабинеты), — отдельные планы после этапа 4.
