# 5Post (FivePost) в ready: доставка в постамат/ПВЗ

Статус на 2026-12-24: этапы 1–4 реализованы локально и закоммичены в ветку
`5post` (`c16273b`, `a3aa0c8`, `a97cf81`, `8715a78`); подготовка preprod
(настройки склада, команды проверки/создания склада, шаблон `.env`) — в
работе/коммите этапа 5. Реальный E2E на preprod и выкат на прод **не
выполнялись**: нет API key, склада и согласованной тестовой точки 5Post.
Прод и `.env` не трогались; секреты в документацию и git не попадают.

## Поток заказа

```
Витрина (knigi)
  ├─ GET  /api/delivery/fivepost/config/   → enabled + публичный ключ/URL виджета
  ├─ GET  /api/delivery/fivepost/points/   → запасной список точек из БД
  ├─ выбирает «5Post: постамат или ПВЗ» + точку
  └─ POST /api/orders/ {delivery: "fivepost", fivepost_point_id}
        ├─ сервер проверяет точку в FivePostPoint (не доверяет адресу клиента)
        ├─ сохраняет Order + снимок точки, списывает остатки
        └─ 201 {number, total, delivery: {point}, track: number}
Менеджер в /admin/
  ├─ ставит статус confirmed
  ├─ действие/кнопка «Создать отправление 5Post» → POST /api/v3/orders
  ├─ «Скачать этикетку 5Post» → POST /api/v1/orderLabels/bySenderOrderId
  ├─ «Обновить статус 5Post» → POST /api/v1/getOrderStatus
  └─ «Отменить отправление 5Post» → DELETE /api/v2/cancelOrder/bySenderOrderId
Справочник точек: manage.py fivepost_sync_points → POST /api/v1/pickuppoints/query
Статусы: manage.py fivepost_sync_statuses (батчи ≤100, не чаще 1 раза/час на заказ)
```

## Что уже реализовано

### Этап 1. Схема данных, способ доставки, настройки
- `admin_panel/constants.py`: `DELIVERY_CHOICES` содержит
  `('fivepost', '5Post: постамат или ПВЗ')`.
- `admin_panel/models.py`: поля `Order.fivepost_*` (снимок точки, `orderId`,
  `senderOrderId`, штрихкод, статус, детальный статус, миля, время опроса,
  ошибка, `delivery_cost`); модель `FivePostPoint` (UUID точки, MDM, адрес,
  координаты, часы работы, активность, `fetched_at`).
- Миграция `0104_order_delivery_cost_order_fivepost_barcode_and_more.py`.
- `shop_admin/settings.py`: `FIVEPOST_*`, `EMAIL_*`; по умолчанию
  `FIVEPOST_ENABLED=False`, предоплата `PREPAYMENT`/`paymentValue=0`, НДС 0.

### Этап 2. Клиент 5Post и справочник точек
- `storefront/fivepost.py`: JWT (`POST /jwt-generate-claims/rs256/1`),
  кэш 50 минут, обновление при HTTP 401 и HTTP 500 + `errorCode=401`;
  `POST /api/v1/pickuppoints/query` (пагинация, ≤1000 на страницу),
  `POST /api/v3/orders` (предоплата, одно грузоместо, размеры мм,
  вес мг = граммы ×1000, НДС 0, без штрихкода — его генерирует 5Post),
  `POST /api/v1/getOrderStatus` (батч ≤100),
  `DELETE /api/v2/cancelOrder/bySenderOrderId/{id}`,
  `POST /api/v1/orderLabels/bySenderOrderId` (PDF/ZIP, ≤1000 id),
  склады `POST /api/v1/warehouse`, `GET /api/v1/getWarehouseAll`.
  Конфликт `senderOrderId` (код 20) считается успехом: `orderId` берётся из
  `errors[].conflictsInfo[]`.
- `manage.py fivepost_sync_points`: upsert точек, деактивация пропавших,
  `--dry-run`, защита от пустого ответа.
- API: `GET /api/delivery/fivepost/config/` (без секретного API key),
  `GET /api/delivery/fivepost/points/?city=&q=&limit=50` (404 при выключенном
  флаге, rate limit 60/мин), `POST /api/orders/` возвращает снимок точки и
  `track = order.number`.
- `deploy/varnish-ready.vcl`: `^/api/delivery/` — pass (не кэшируется).

### Этап 3. Витрина `knigi`
- `assets/js/api.js`: `loadFivePostConfig()`, `loadFivePostPoints()`.
- `assets/js/shop.js`: пункт «5Post: постамат или ПВЗ» только при
  `enabled=true`; виджет `fivepost.PickupPointsMap`
  (`FIVEPOST_WIDGET_API_KEY` + `FIVEPOST_WIDGET_SCRIPT_URL`) или запасной
  список точек (город по умолчанию Сочи, поиск, debounce 300 мс, отмена
  устаревших ответов, состояния загрузка/пусто/ошибка/повтор); без точки
  заказ не отправляется (toast + `aria-describedby`/`aria-invalid` + фокус);
  в payload уходит только `fivepost_point_id`; экран «Спасибо» показывает
  адрес пункта и трек-ссылку `https://fivepost.ru/tracking?id=<номер>`;
  старые способы доставки и офлайн-демо не сломаны.
- `assets/css/mobile.css`: адаптивные стили `.fivepost*`, карты, radio-карточек.
- Тесты: `knigi/tests/shop.fivepost.test.js`, `api.fivepost.test.js`;
  `node --test` — 222 pass; `dist` пересобран.

### Этап 4. Админка, статусы, этикетка, отмена
- `admin_panel/fivepost_service.py`:
  - `create_shipment`: только `new`/`confirmed`, идемпотентность по
    `fivepost_order_id`, сохранение полей, ошибка в `fivepost_error`,
    письмо с треком (`send_mail`, `EMAIL_*`, в DEBUG console, тесты locmem;
    сбой почты не ломает отправление);
  - `sync_statuses`: батчи ≤100, лимит 1 раз/час по `fivepost_status_at`
    (время нашего опроса, не `changeDate`), `--force`, `--dry-run`;
    маппинг `IN_PROCESS→shipped`, `DONE→done`, `CANCELLED/INTERRUPTED→cancelled`;
    `REJECTED` не конечный, `UNCLAIMED/PROBLEM` — предупреждение менеджеру;
  - `cancel_shipment`: запрет для `NEW`/`DONE`/`CANCELLED`, обновление
    статусов; после отмены повторное создание с тем же `senderOrderId`
    заблокировано (предупреждение в UI);
  - `get_labels_data`: проверка создания и паузы ≥30 с, PDF/ZIP, разбор
    JSON-ошибок с HTTP 200, ошибки из `results.txt`, ZIP без PDF.
- `admin_panel/admin.py` (`OrderAdmin`): блок 5Post, колонки статуса/штрихкода/
  «Требует внимания», фильтр по статусу 5Post, ссылка tracking, действия
  «Создать отправление 5Post», «Обновить статус 5Post», «Скачать этикетку
  5Post», «Отменить отправление 5Post» (с подтверждением); кнопки в карточке
  заказа; права staff + `admin_panel.change_order`, без права действия и
  кнопки скрыты, view/скачивание — 403.
- Шаблоны: `admin_panel/order_change_form.html`,
  `admin_panel/fivepost_cancel_confirm.html`.
- Команда `manage.py fivepost_sync_statuses` (`--force`, `--dry-run`).
- `storefront/api.py`: в ответ 5Post-заказа добавлен `track = order.number`.
- Тесты: `admin_panel/tests_fivepost_admin.py`; полный прогон Django —
  502 теста OK, `makemigrations --check` — No changes.

### Этап 5 (подготовка preprod)
- `shop_admin/settings.py`: `FIVEPOST_WAREHOUSE_*` (данные склада).
- `admin_panel/fivepost_service.py`: `build_warehouse_payload()` по
  `POST /api/v1/warehouse` (валидация обязательных полей, координат, времени,
  дней работы).
- `manage.py fivepost_create_warehouse` (`--dry-run` — без сети): создаёт
  склад из `.env`, выводит UUID склада 5Post для связки с РЦ.
- `manage.py fivepost_check` (`--network` — JWT, склады с пагинацией, точки;
  только чтение, секреты не печатает).
- `deploy/5post-preprod.env.example` — шаблон значений для `.env`.
- `admin_panel/tests_fivepost_prep.py` — 16 тестов без сети.

## Настройки (`.env`, без секретов в git)
Обязательные для preprod:
```env
FIVEPOST_ENABLED=False
FIVEPOST_API_URL=https://api-preprod-omni.x5.ru
FIVEPOST_API_KEY=<preprod-ключ>
FIVEPOST_WAREHOUSE_LOCATION_ID=<partnerLocationId склада>
FIVEPOST_WAREHOUSE_NAME=<название склада>
FIVEPOST_WAREHOUSE_COUNTRY_ID=RU
FIVEPOST_WAREHOUSE_REGION_CODE=<код региона, Сочи — 23>
FIVEPOST_WAREHOUSE_FEDERAL_DISTRICT=<округ>
FIVEPOST_WAREHOUSE_REGION=<регион>
FIVEPOST_WAREHOUSE_INDEX=<индекс>
FIVEPOST_WAREHOUSE_CITY=<город>
FIVEPOST_WAREHOUSE_STREET=<улица>
FIVEPOST_WAREHOUSE_HOUSE_NUMBER=<дом>
FIVEPOST_WAREHOUSE_COORDINATES=<широта>, <долгота>
FIVEPOST_WAREHOUSE_CONTACT_PHONE=+7...
FIVEPOST_WAREHOUSE_TIMEZONE=+03:00
FIVEPOST_WAREHOUSE_OPEN_DAYS=1,2,3,4,5,6,7
FIVEPOST_WAREHOUSE_OPEN_FROM=09:00:00
FIVEPOST_WAREHOUSE_OPEN_TILL=18:00:00
```
Оплата/упаковка (уже согласовано): `FIVEPOST_PREPAID=True`,
`FIVEPOST_PAYMENT_TYPE=PREPAYMENT`, `FIVEPOST_VAT=0`,
`FIVEPOST_BRAND_NAME=Горы книг`, `FIVEPOST_UNDELIVERABLE_OPTION=RETURN`,
дефолты `FIVEPOST_DEFAULT_*`.
Необязательно: `FIVEPOST_WIDGET_API_KEY`, `FIVEPOST_WIDGET_SCRIPT_URL`
(без них работает запасной список точек); `EMAIL_BACKEND`/`EMAIL_*` для писем.

## Запуск preprod (после вставки значений в `.env`)
```bash
cd /Users/rustamismagilov/Desktop/ready

DB_USER=$(whoami) venv/bin/python manage.py fivepost_check
DB_USER=$(whoami) venv/bin/python manage.py fivepost_create_warehouse --dry-run
DB_USER=$(whoami) venv/bin/python manage.py fivepost_create_warehouse
DB_USER=$(whoami) venv/bin/python manage.py fivepost_sync_points
DB_USER=$(whoami) venv/bin/python manage.py fivepost_check --network
```
После успеха: `FIVEPOST_ENABLED=True` в `.env` (после проверки склада/точек),
сообщить менеджеру 5Post UUID склада для связки с РЦ; `FIVEPOST_WAREHOUSE_LOCATION_ID`
оставить как есть. Затем локальный сквозной сценарий: витрина → заказ 5Post →
админка → создать отправление → этикетка → обновить статус → tracking.

## Проверки и ограничения
```bash
DB_USER=$(whoami) venv/bin/python manage.py test --noinput   # 502 OK
cd knigi && node --test                                     # 222 pass
node scripts/build-site.js                                  # пересборка dist
```
- 5Post лимиты: точки — не более 3 полных выгрузок в сутки; статус — не чаще
  1 раза в час на заказ; этикетка — только после создания через `/api/v3/orders`
  и через ≥30 с; `REJECTED` не считать конечным.
- Секреты: API key/JWT только в `.env`/памяти процесса, не логируются и не
  отдаются в JS/шаблоны; `fivepost_check` печатает только `[OK]/[НЕ ЗАПОЛНЕНО]`.
- Откат: `FIVEPOST_ENABLED=False` + restart gunicorn (пункт скрывается, старые
  способы работают); миграция 0104 аддитивная. Прод-выкат — только с явного
  «да» и после `pg_dump`.
- Не сделано (следующие шаги): реальный E2E на preprod с ключом/складом/тестовой
  точкой; callback `ORDER_STATUS` (после MVP); пересоздание после отмены с
  суффиксом `-R2`; выкат на прод по плану `PLANSmd/5post.md` (этап 6).
