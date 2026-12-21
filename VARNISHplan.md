# Varnish: полный план выкатки в прод

Дата: 2026-12-20 · обновлено 2026-12-21 · проект: `ready`.
**Выкачено на прод 2026-12-21**: `Varnish` влит в `main` (`a07165e`, он же на сервере);
фазы A–C выполнены, трафик идёт `nginx :443 → Varnish 127.0.0.1:6081 → nginx
127.0.0.1:8080 → gunicorn`. Осталась фаза D: наблюдение и `ban` в чек-листе деплоя.

Итог выкатки (2026-12-21, сервер): `varnish 7.1.1-1.1ubuntu1`, drop-in `-j unix,user=vcache
-F -S /etc/varnish/secret -a 127.0.0.1:6081 -T 127.0.0.1:6082 -f /etc/varnish/ready.vcl
-s malloc,64m`; `backend.list` — `healthy` 5/5, Varnish RSS ~90 МБ, available 361 МБ,
OOM нет; C2 сошёлся (`/api/books/` HIT+gzip, `/` с cookie HIT, `/admin/` pass 302,
robots HIT, 301 домена, PURGE снаружи 405); `POST /api/orders/` — pass (400 `name_required`
с CSRF, 403 без CSRF, БД не менялась); `certbot renew --dry-run` — успешно, конфиг nginx
не изменился; `varnishstat` после смоука: 24 сессии, 10 HIT / 7 MISS.
Ручной заказ в браузере (C3) — за человеком. Бэкапы: `/root/nginx-backup-2026-12-21`,
`/root/nginx-ready.before-varnish`.

Что уже лежит в ветке `Varnish`:

| Файл | Что это |
|---|---|
| `deploy/varnish-ready.vcl` | VCL 4.1: что кэшируем, что pass, PURGE, проба |
| `deploy/nginx-ready-varnish.conf.example` | фронтовой nginx :80/:443 (TLS) → Varnish 127.0.0.1:6081 |
| `deploy/nginx-ready-backend.conf.example` | внутренний nginx 127.0.0.1:8080 → unix-сокет gunicorn |
| `deploy/VARNISH.md` | пошаговая инструкция (шаги 0–9), её этот план уточняет |
| `admin_panel/tests_deploy_config.py` | 27 статических тестов на инварианты VCL, конфигов и домена (вместе с `tests_deploy_nginx.py` — 29) |

Правила на весь план: **каждый шаг на сервере — только после явного «да» человека**;
`.env` на сервере не читать и не выводить; файлы на сервере руками не править
(источник правды — git); БД и данные не затрагиваются — Varnish только HTTP-прослойка.

## Схема после выкатки

```
клиент -> Cloudflare (DNS с 2026-12-19) -> nginx :80/:443 (TLS, certbot)
       -> Varnish 127.0.0.1:6081
       -> nginx 127.0.0.1:8080
       -> gunicorn (unix /home/semen/ready/ready.sock)
```

- `/static/` и `/media/` фронтовой nginx отдаёт сам, Varnish их не видит.
- Varnish не слушает внешние порты; `varnishadm` — только `127.0.0.1:6082`.
- Прод-факты: `semen@v3144166.hosted-by-vdsina.ru`, каталог `/home/semen/ready`,
  ветка на сервере `main`, RAM 961 МБ, канонический домен `https://goraknig.ru`
  (README §15.1, AGENTS `servers/vds-ready.md`).

## Как настраивается Varnish (сводка)

Всё лежит в репозитории (ветка `Varnish`), на сервере применяется командами из фаз B–C
ниже. Три конфига-образца, один VCL и drop-in для systemd.

### Схема: «сэндвич», потому что Varnish не умеет TLS

```
клиент -> nginx :443 (TLS, certbot)      deploy/nginx-ready-varnish.conf.example
       -> Varnish 127.0.0.1:6081         deploy/varnish-ready.vcl
       -> nginx 127.0.0.1:8080           deploy/nginx-ready-backend.conf.example
       -> gunicorn (unix /home/semen/ready/ready.sock)
```

- `/static/` и `/media/` отдаёт фронтовой nginx сам — до Varnish не доходят.
- Наружу Varnish не слушает; управление только с localhost (`-T 127.0.0.1:6082`).

### Факты сервера (проверено 2026-12-21, только чтение)

- Ubuntu 24.04.4 LTS (noble), ядро 6.8, 1 vCPU, RAM 961 МБ (available ~424 МБ),
  swap 2 ГБ (136 МБ занято), диск 69 %; nginx 1.24.0.
- `apt-cache policy varnish` → кандидат `7.1.1-1.1ubuntu1` (noble/universe),
  не установлен.
- Порты 6081/6082/8080 свободны (заняты 22, 80, 443, 5432, 53).
- ufw активен: default deny incoming, разрешены только 22, 80, 443.
- Наш VCL проверен `varnishd -C` в docker на `varnish:7.1` (ровно версия прода),
  а также 7.6 и 6.0 — `vcl 4.1` поддерживается.

### Демон: systemd drop-in (флаги юнита Ubuntu 24.04)

Юнит из пакета `varnish 7.1.1-1.1ubuntu1` (`/lib/systemd/system/varnish.service`):

```ini
[Service]
Type=simple
ExecStart=/usr/sbin/varnishd \
  -j unix,user=vcache -F \
  -a :6081 -T localhost:6082 \
  -f /etc/varnish/default.vcl \
  -S /etc/varnish/secret \
  -s malloc,256m
```

То есть пакет уже слушает **6081 на всех интерфейсах** (снаружи закрыт ufw), держит
256 МБ кэша, работает в foreground (`-F`; `Type=simple` без него сервис умрёт:
varnishd форкнется, systemd увидит выход main-процесса), в джейле `user=vcache`
и с секретом CLI `/etc/varnish/secret` (postinst создаёт пользователей `varnish`,
`vcache`, `varnishlog` и файл секрета). Поэтому drop-in B6 сохраняет эти флаги
и меняет только адрес/порт, VCL и размер кэша:

```ini
[Service]
ExecStart=
# 127.0.0.1:6081 — где слушать (порт сверяется с proxy_pass фронта)
# 127.0.0.1:6082 — varnishadm только с localhost
# /etc/varnish/ready.vcl — наш VCL
# malloc,64m — потолок кэша; при тесной RAM — 32m (и/или -l 32m: VSL по умолчанию 80 МБ)
ExecStart=/usr/sbin/varnishd \
  -j unix,user=vcache \
  -F \
  -S /etc/varnish/secret \
  -a 127.0.0.1:6081 \
  -T 127.0.0.1:6082 \
  -f /etc/varnish/ready.vcl \
  -s malloc,64m
```

В systemd комментарии — только отдельными строками, не в конце строк с `\`.
Перед запуском — `sudo varnishd -C -f /etc/varnish/ready.vcl`; после —
`sudo varnishadm -S /etc/varnish/secret -T 127.0.0.1:6082 backend.list`
(ждём `Healthy`), `free -m`. **С `-S` в ExecStart `varnishadm` без
`-S /etc/varnish/secret` отвечает `Authentication required`** (проверено в docker
`varnish:7.1`), поэтому все команды `varnishadm` ниже — через `sudo` и с этим
секретом; `systemctl reload varnish` (`varnishreload` без `-S`) не использовать —
только `restart`.

### VCL (`deploy/varnish-ready.vcl`, VCL 4.1)

**Backend и проба**

- `backend default { 127.0.0.1:8080 }`, `connect_timeout 2s`, `first_byte_timeout`
  и `between_bytes_timeout` по 60s (через Varnish идут и тяжёлые выгрузки/импорты
  админки — иначе 503).
- Проба `probe ready_health`: `GET /robots.txt`, `Host: goraknig.ru` (канонический
  домен — точно есть в `ALLOWED_HOSTS`), ожидает 200, timeout 2s, interval 10s,
  window 5, threshold 3.

**PURGE**

- `acl purgers { 127.0.0.1; ::1; }` + проверка `req.http.X-Real-IP == "127.0.0.1"`
  (через фронт `client.ip` всегда 127.0.0.1, поэтому одной ACL мало), иначе 405.
  `BAN` в VCL намеренно не выведен — сброс кэша только через `varnishadm`.

**`vcl_recv` — что идёт мимо кэша (`pass`)**

- `/admin/`, `/shop/` — сессии, CSRF, формы;
- `/api/orders/`, `/api/subscribe/` — POST, меняют остатки;
- любые не-GET/HEAD; запросы с `Authorization` или `Cookie: sessionid=`;
- `/` и `/index.html` **без cookie `csrftoken`** — иначе браузер не получит токен
  и `POST /api/orders/` вернёт 403.
- Дальше только кэшируемое чтение: `unset req.http.Cookie; return (hash)` — явный
  `hash`, чтобы встроенные правила про Cookie не сработали. `Accept-Encoding`
  клиента не трогаем.

**`vcl_backend_fetch`**

- Для кэшируемых веток снимаем `Accept-Encoding` у запроса к Django — сжимает сам
  Varnish (`beresp.do_gzip`), двойного gzip нет; для pass-веток сжатие решает Django.

**`vcl_backend_response`**

- Первым делом `if (bereq.uncacheable) return (deliver)` — pass-ответы не трогаем
  (у них свои `Set-Cookie`, коды ответа).
- Кэшируем **только 200**; 404/403/5xx → `beresp.uncacheable = true; ttl 0s`.
- Ветки с TTL:

| URL | TTL | Особенности |
|---|---|---|
| `/`, `/index.html` | 5 мин | `do_gzip`, снять `Set-Cookie` и `Vary`, `Cache-Control: public, max-age=0` (браузер переспрашивает по ETag) |
| `/api/books/`, `/api/books/<pk>/`, `/api/categories/`, `/api/conditions/` | 120 с (= `STOREFRONT_CATALOG_CACHE_TTL`) | `do_gzip`, снять `Set-Cookie`/`Vary`, `Cache-Control: public, no-cache` |
| `/robots.txt`, `/sitemap.xml` | 5 мин | `do_gzip` |

- В каждой ветке обязателен `return (deliver)`: встроенные правила Varnish пометили бы
  ответ с `no-cache`/`max-age=0`/`Set-Cookie` некэшируемым.
- `vcl_deliver` добавляет диагностический `X-Cache: HIT|MISS` (после проверок можно убрать).

### Фронтовой nginx (`deploy/nginx-ready-varnish.conf.example`)

- Блоки :80/:443 для `goraknig.ru`, `www`, старого хоста и IP — 301 на
  `https://goraknig.ru`; редирект внутри `location /` (чтобы certbot вставлял
  acme-challenge).
- `if ($request_method !~ ^(GET|HEAD|POST)$) { return 405; }` — без этого внешний
  `curl -X PURGE` дошёл бы до Varnish, где `client.ip` всегда 127.0.0.1.
- `location /` → `proxy_pass http://127.0.0.1:6081` + `proxy_http_version 1.1`,
  `Host $host`, `X-Real-IP $remote_addr`, `X-Forwarded-For $proxy_add_x_forwarded_for`,
  `X-Forwarded-Proto https` (TLS тут, дальше по http).
- Отдельных `location /api/`, `/admin/`, `/shop/` и `location = /` «с диска» больше нет —
  всё идёт через Varnish, он сам решает pass/кэш. `/static/`, `/media/`,
  `desktop.html`/`mobile.html` (301) и `gory-knig-site.zip` (404) остаются в nginx.

### Внутренний nginx (`deploy/nginx-ready-backend.conf.example`)

`listen 127.0.0.1:8080`, `location / → proxy_pass http://unix:/home/semen/ready/ready.sock`,
при этом `X-Real-IP`/`X-Forwarded-For`/`X-Forwarded-Proto` **пробрасываются как есть**
(`$http_x_real_ip` и т.д.) — Django через `SECURE_PROXY_SSL_HEADER` видит https,
а лимит заказов — настоящий IP клиента.

### Инвалидация и эксплуатация

```bash
# после публикации/правки книг
sudo varnishadm -S /etc/varnish/secret -T 127.0.0.1:6082 'ban req.url ~ "^/api/"'
# после деплоя с пересборкой knigi/dist
sudo varnishadm -S /etc/varnish/secret -T 127.0.0.1:6082 'ban req.url == "/"'
sudo varnishadm -S /etc/varnish/secret -T 127.0.0.1:6082 'ban req.url == "/index.html"'
# грубый сброс (кэш в памяти)
sudo systemctl restart varnish
```

`varnishadm` — только с `sudo` и `-S /etc/varnish/secret` (секрет из юнита пакета;
без него — `Authentication required`).

Без ban максимальное устаревание: API — 120 с, страница — 5 мин. Отдельно помнить
про `LocMemCache` Django (120/300 с): он сбрасывается `systemctl restart gunicorn`.
Диагностика: `curl -D -` (`X-Cache`, `Age`), `varnishstat -1`, `varnishlog`,
`varnishadm ... ban.list`.

### Что остаётся в коде Django (не удалять)

- Слой 1 (HTTP): `ETag`/`Last-Modified`/304, `Cache-Control`, `@ensure_csrf_cookie`
  в `storefront/views.py` — на них опирается VCL (pass без `csrftoken`, `return (deliver)`
  после TTL, ETag для 304 браузеру) и немедленный откат без правок кода.
- Слой 2: `LocMemCache` готовых JSON-ответов в `storefront/api.py` (TTL 120/300 с) —
  отвечает на промахах Varnish и на всех pass-запросах без SQL; для справочников
  TTL Django (300) больше TTL Varnish (120) — безопасно.
- Слой 3: `localStorage` в `knigi/assets/js/api.js` — клиентский, к Varnish отношения
  не имеет.

### Как проверяется

- `admin_panel/tests_deploy_config.py` (27 тестов) — статические инварианты: порты
  VCL ↔ конфиги nginx, правила pass, guard `bereq.uncacheable`, `return (deliver)`
  в ветках, покрытие маршрутов `storefront/urls.py`, TTL = 120 с, домен в пробе,
  фильтр методов, образцы под `goraknig.ru`; `tests_deploy_nginx.py` (2 теста) —
  синтаксис/инварианты образцов nginx.
- `varnishd -C -f` локально в docker (`varnish:7.1` — версия прода, `7.6`, `6.0`) —
  VCL валиден; `nginx -t` для обоих образцов nginx (с самоподписанным сертификатом в `/tmp`).

### Порядок выкатки (кратко)

Фаза A (выполнена в ветке `Varnish`) → фаза B на сервере (бэкап → `apt install varnish`
→ бэкенд-nginx :8080 → VCL → drop-in и старт на :6081; трафик ещё не затронут)
→ фаза C (переключить фронт `location /` на :6081, смоук и ручной сценарий заказа)
→ фаза D (наблюдение и чек-лист каждого деплоя с `ban`). Откат ≤ 2 минут: вернуть
прежний `location /` на сокет, `systemctl disable --now varnish`, опционально убрать
симлинк `ready-backend`. БД и данные не затрагиваются.

## Что изменилось после подготовки образцов (фаза A уже выполнена)

`main` ушёл вперёд на коммит `530cce9` «домен: образец nginx на goraknig.ru, 301
старого хоста, README §15 и тесты». Сначала образцы ветки `Varnish` были написаны
на старый хост `v3144166.hosted-by-vdsina.ru`, без 301 для `www.goraknig.ru`,
старого хоста и захода по IP, без `location = /.well-known/acme-challenge`
внутри `location /` (нужно для автопродления certbot).

Сейчас это **уже исправлено в ветке `Varnish`** (2026-12-20): `main` влит (`09d6f9d`),
образцы, VCL и тесты переписаны под канонический домен `goraknig.ru` (`7c1a326`),
план положен в git (`c5a3f96`). Правка с файлом подтверждения Яндекс.Вебмастера
(`6485dab`) в ветке откачена (`68e298c`) и живёт в `main` (`ede517c`) — к Varnish
отношения не имеет. Описание фазы A ниже оставлено как история и чек-лист сверки;
повторять его не нужно, на сервере работа начинается сразу с фазы B.

---

# Фаза A. Локально: догнать main и переписать образцы под goraknig.ru (выполнена 2026-12-20)

Сервер не трогаем. Результат фазы: `main` содержит рабочие образцы Varnish под
канонический домен, оба набора тестов зелёные.

### A1. Влить `main` в ветку `Varnish`

```bash
cd /Users/rustamismagilov/Desktop/ready
git checkout Varnish
git pull origin Varnish
git merge main
```

Ожидается конфликт в `deploy/nginx-ready.conf.example` (main переписал его под домен).
Разрешение: брать версию из `main` как есть (`git checkout --theirs -- deploy/nginx-ready.conf.example`
или ручная правка по образцу main).

### A2. Правки в ветке `Varnish`

- `deploy/nginx-ready-varnish.conf.example` — переписать по `deploy/nginx-ready.conf.example`
  из main, меняя только проксирование:
  - блок 80 `default_server` по IP `178.20.41.120` → `return 301 https://goraknig.ru$request_uri;`
  - блок 80 `goraknig.ru www.goraknig.ru` → `location / { return 301 https://goraknig.ru$request_uri; }`
    (редирект внутри `location`, чтобы certbot мог вставить свой `acme-challenge`);
  - блок 80 `v3144166.hosted-by-vdsina.ru` → 301 на `https://goraknig.ru$request_uri`;
  - блок 443 `goraknig.ru` — основной: сертификат cert-name `v3144166.hosted-by-vdsina.ru`
    (SAN уже включает `goraknig.ru`, `www.goraknig.ru`), `client_max_body_size 12m`,
    фильтр методов `if ($request_method !~ ^(GET|HEAD|POST)$) { return 405; }`,
    `/static/` и `/media/` — перенести из действующего конфига как есть;
    `location /` → `proxy_pass http://127.0.0.1:6081` с заголовками `Host $host`,
    `X-Real-IP $remote_addr`, `X-Forwarded-For $proxy_add_x_forwarded_for`,
    `X-Forwarded-Proto https`; отдельных `location` под `/api/`, `/admin/`, `/shop/` нет;
  - блок 443 `v3144166.hosted-by-vdsina.ru` → 301 на `https://goraknig.ru$request_uri`
    (внутри `location /`, не на уровне `server`).
- `deploy/varnish-ready.vcl` — в `probe ready_health` поставить `Host: goraknig.ru`
  (прежний vdsina-хост может однажды пропасть из `ALLOWED_HOSTS` → проба получит 400 →
  backend `sick` → 503 на весь сайт).
- `deploy/VARNISH.md` — заменить `H=https://v3144166.hosted-by-vdsina.ru` на
  `H=https://goraknig.ru`, обновить сниппет шага 6 (та же схема блоков, что в A2),
  в «Риски» добавить пункт про Cloudflare (см. приложение).
- `admin_panel/tests_deploy_config.py` — домен `goraknig.ru` вместо vdsina; добавить
  проверки: `return 301 https://goraknig.ru` для `www`/старого/IP; `proxy_pass
  http://127.0.0.1:6081` ровно в 443-блоке канонического домена; фильтр методов рядом
  с ним; `location /` внутри location-редиректов для acme; probe Host = `goraknig.ru`.

### A3. Прогон тестов (обязательное условие перехода к фазе B)

```bash
cd /Users/rustamismagilov/Desktop/ready
venv/bin/python manage.py test admin_panel.tests_deploy_config admin_panel.tests_deploy_nginx
venv/bin/python manage.py check
```

Ожидаем: оба набора `OK`, `check` без замечаний. Красный тест — стоп, дальше не идти.

### A4. Коммит, merge в main, push

```bash
git add deploy/varnish-ready.vcl deploy/nginx-ready-varnish.conf.example \
        deploy/nginx-ready-backend.conf.example deploy/VARNISH.md \
        deploy/nginx-ready.conf.example admin_panel/tests_deploy_config.py
git commit -m "deploy: образцы Varnish под домен goraknig.ru, тесты"
git checkout main && git pull origin main && git merge Varnish && git push origin main
```

`git add .` не использовать (в рабочем дереве бывают чужие файлы, README §15.2).
После merge — обычный деплой `main` на сервер (`git pull`, `systemctl restart gunicorn`):
Varnish ещё не включён, поведение сайта не меняется.

---

# Фаза B. Сервер: подготовка, трафик сайта не трогаем

Время: ~20–30 минут. Всё делается в одном окне SSH; второе окно держать с заранее
набранными командами отката (см. раздел «Откат»). Любой шаг — после «да».

### B1. Факты (только чтение)

```bash
ssh semen@v3144166.hosted-by-vdsina.ru
cat /etc/os-release; free -m; df -h /; nproc
sudo nginx -T | tee /tmp/nginx-before.txt
ss -ltnp | grep -E ':(80|443|6081|6082|8080)\b'
systemctl status gunicorn --no-pager | head -5
systemctl cat varnish 2>/dev/null | head -40
apt-cache policy varnish
curl -sI https://goraknig.ru | grep -Ei 'cf-ray|server:' | head -3
```

Ожидаем: порты 6081/6082/8080 свободны; в `nginx -T` активный `server` на 443 с
`server_name goraknig.ru` и `location / → proxy_pass http://unix:/home/semen/ready/ready.sock`;
порт 80 → 301; есть блоки 301 для `www`, старого хоста и IP. Домен и пути в
`nginx -T` сверить с образцами из фазы A; если расходятся — править образцы в git,
а не конфиг на сервере. `cf-ray` в ответе = Cloudflare проксирует трафик (см. приложение).

### B2. Бэкап конфигов

```bash
sudo cp -a /etc/nginx /root/nginx-backup-$(date +%F)
sudo tar czf /root/varnish-backup-$(date +%F).tgz \
  /etc/varnish /etc/default/varnish /lib/systemd/system/varnish.service 2>/dev/null || true
ls -la /root/nginx-backup-* /root/varnish-backup-*
```

### B3. Установка Varnish

```bash
sudo apt-get update && sudo apt-get install -y varnish
varnishd -V
```

Пакет `varnish 7.1.1-1.1ubuntu1` (Ubuntu 24.04) ставит юнит с `-j unix,user=vcache -F`,
`-a :6081` (все интерфейсы), `-T localhost:6082`, `-f /etc/varnish/default.vcl`,
`-S /etc/varnish/secret`, `-s malloc,256m` и, скорее всего, сразу поднимет сервис
на :6081 с дефолтным VCL и 256 МБ кэша (снаружи :6081 закрыт ufw: разрешены только
22/80/443). Чтобы не держать лишние 256 МБ до B6 — сразу остановить:

```bash
sudo systemctl stop varnish
```

Сайт на этом шаге не затронут; `failed` в `systemctl status` до B6 — не «чинить» руками.

### B4. Внутренний nginx на 127.0.0.1:8080

```bash
sudo cp /home/semen/ready/deploy/nginx-ready-backend.conf.example \
        /etc/nginx/sites-available/ready-backend
sudo ln -s /etc/nginx/sites-available/ready-backend /etc/nginx/sites-enabled/ready-backend
sudo nginx -t && sudo systemctl reload nginx
curl -s -o /dev/null -D - -H 'Host: goraknig.ru' -H 'X-Forwarded-Proto: https' \
  http://127.0.0.1:8080/api/books/ | head -8
```

Ожидаем 200 и заголовки Django (`ETag`, `Cache-Control: public, no-cache`).
Трафик на :443 по-прежнему идёт старым путём (nginx → сокет).

### B5. VCL и проверка синтаксиса

```bash
sudo cp /home/semen/ready/deploy/varnish-ready.vcl /etc/varnish/ready.vcl
sudo varnishd -C -f /etc/varnish/ready.vcl > /dev/null && echo "VCL ok"
```

Если `varnishd -C` ругается — читать строку из вывода, сервис не запускать,
исправить VCL в git (фаза A), повторить.

### B6. systemd drop-in, запуск Varnish на 127.0.0.1:6081

```bash
sudo install -d /etc/systemd/system/varnish.service.d
sudo tee /etc/systemd/system/varnish.service.d/override.conf > /dev/null <<'EOF'
[Service]
ExecStart=
ExecStart=/usr/sbin/varnishd \
  -j unix,user=vcache \
  -F \
  -S /etc/varnish/secret \
  -a 127.0.0.1:6081 \
  -T 127.0.0.1:6082 \
  -f /etc/varnish/ready.vcl \
  -s malloc,64m
EOF
sudo systemctl daemon-reload && sudo systemctl restart varnish
sudo systemctl status varnish --no-pager | head -5
sudo varnishadm -S /etc/varnish/secret -T 127.0.0.1:6082 backend.list   # ожидаем Healthy
free -m                                                  # Varnish ~70–90 МБ RSS
curl -s -o /dev/null -D - -H 'Host: goraknig.ru' -H 'X-Forwarded-Proto: https' \
  http://127.0.0.1:6081/api/books/ | head -12
```

Ожидаем: `Healthy`, RSS в пределах ~100 МБ, 200 от Varnish; повторный `curl` даёт
`X-Cache: HIT`. Если `Sick` — `/var/log/nginx/ready-backend.error.log` и
`journalctl -u varnish -n 30`. `malloc,64m` — потолок кэша при RAM 961 МБ;
при тесноте (см. D) уменьшить до `32m` (и/или `-l 32m`: VSL-лог по умолчанию 80 МБ)
правкой drop-in в git-плане/конфиге и restart.

Флаги в drop-in не косметика: `-F` нужен, потому что юнит пакета — `Type=simple`
(без `-F` varnishd уйдёт в фон, systemd посчитает сервис завершённым); `-j
unix,user=vcache` — джейл из юнита пакета; `-S /etc/varnish/secret` — секрет CLI,
без него `varnishadm` (в т.ч. с `-T 127.0.0.1:6082`) отвечает `Authentication
required`. Поэтому в описании ожидаем именно `sudo varnishadm -S /etc/varnish/secret
-T 127.0.0.1:6082 ...`.

**Точка возврата:** до шага C1 внешний трафик Varnish не видит — откат = остановить
varnish и (опционально) убрать `sites-enabled/ready-backend`.

---

# Фаза C. Переключение фронта на Varnish (единственное изменение поведения сайта)

Время: ~5 минут. Выбирать час низкого трафика.

### C1. Фронтовой nginx

В `/etc/nginx/sites-enabled/ready` (это симлинк — править `/etc/nginx/sites-available/ready`)
по образцу из фазы A:

- `location /` → `proxy_pass http://127.0.0.1:6081` (плюс `proxy_http_version 1.1`,
  `Host $host`, `X-Real-IP $remote_addr`, `X-Forwarded-For $proxy_add_x_forwarded_for`,
  `X-Forwarded-Proto https`);
- добавить `if ($request_method !~ ^(GET|HEAD|POST)$) { return 405; }` — иначе внешний
  `curl -X PURGE https://goraknig.ru/` дошёл бы до Varnish (там `client.ip` всегда
  127.0.0.1; полагаться на одну проверку в VCL нельзя);
- убрать отдельные `location /api/`, `/admin/`, `/shop/` с `proxy_pass` в сокет —
  всё это идёт через `location /` → Varnish, он сам делает pass;
- `location /static/`, `location /media/`, 301-блоки, сертификаты, `client_max_body_size`,
  блоки `www` и старого хоста — **не трогать** (переносить из `/tmp/nginx-before.txt` как есть).

```bash
sudo cp /etc/nginx/sites-available/ready /root/nginx-ready.before-varnish   # ещё раз, перед правкой
sudo nginx -t && sudo systemctl reload nginx
```

`nginx -t` упал — правка не применена, откат не нужен, исправить синтаксис и повторить.

### C2. Проверки curl после переключения (обязательно все)

```bash
H=https://goraknig.ru

# 1. API: первый запрос после ban/переключения — MISS, второй — HIT, Age растёт
curl -s -o /dev/null -D - -H 'Accept-Encoding: gzip' $H/api/books/ | grep -Ei 'HTTP/|age|x-cache|cache-control|etag|content-encoding'
curl -s -o /dev/null -D - $H/api/books/ | grep -Ei 'HTTP/|age|x-cache'
curl -s -o /dev/null -D - "$H/api/books/?page=2" | grep -Ei 'HTTP/|x-cache'

# 2. Страница: без cookie — Django (Set-Cookie: csrftoken), с cookie — HIT
rm -f /tmp/c.txt
curl -s -o /dev/null -D - -c /tmp/c.txt $H/ | grep -Ei 'HTTP/|set-cookie|x-cache|cache-control'
curl -s -o /dev/null -D - -H 'Accept-Encoding: gzip' -b /tmp/c.txt $H/ | grep -Ei 'HTTP/|x-cache|age|content-encoding'
curl -s -o /dev/null -D - -b /tmp/c.txt $H/ | grep -Ei 'HTTP/|x-cache|age'

# 3. Админка не закэширована (должен быть 200/302 от Django, без X-Cache: HIT)
curl -s -o /dev/null -D - $H/admin/ | grep -Ei 'HTTP/|location|x-cache'

# 4. Служебные файлы и статика
curl -s -o /dev/null -D - $H/robots.txt | grep -Ei 'HTTP/|x-cache'
curl -s -o /dev/null -D - $H/static/admin/css/base.css | grep -Ei 'HTTP/|cache-control'

# 5. Редиректы домена (канонический, www, старый хост, IP)
curl -s -o /dev/null -w '%{http_code} %{redirect_url}\n' http://goraknig.ru/
curl -s -o /dev/null -w '%{http_code} %{redirect_url}\n' https://www.goraknig.ru/
curl -s -o /dev/null -w '%{http_code} %{redirect_url}\n' https://v3144166.hosted-by-vdsina.ru/

# 6. PURGE снаружи не проходит
curl -s -o /dev/null -w '%{http_code}\n' -X PURGE $H/api/books/   # ожидаем 405

# 7. Статистика и лог
sudo varnishstat -1 | grep -E 'MAIN.cache_hit|MAIN.cache_miss|MAIN.n_object|SMA.s0.g_bytes'
sudo varnishlog -d -q 'ReqURL ~ "^/api/books/"' | grep -E ' (Begin|Pass|Hit|Miss|ReqURL|BerespStatus) ' | head -40
```

### C3. Ручной сценарий в браузере (без него выкатка не считается принятой)

1. Приватное окно → `https://goraknig.ru/` → DevTools → Cookies: есть `csrftoken`.
2. Добавить книгу в корзину → оформить заказ → заказ виден в админке
   («Заказы витрины»), остаток книги уменьшился.
3. Подписка на письма → запись в админке.
4. `/admin/` — вход работает, статика админки грузится, форма правки книги открывается.
5. Карточка книги и фото на витрине открываются; поиск и фильтры не залипают.
6. В `varnishlog` при заказе видно `Pass` на `POST /api/orders/`.

### C4. Точка невозврата и решение

Если C2 или C3 не сходится — **немедленно откат** (раздел ниже), не дожидаясь
выяснения причин. Если всё сошлось — зафиксировать в SESSION: дальше только эксплуатация.

---

# Фаза D. После выкатки: эксплуатация

### D1. Инвалидация кэша

```bash
# книги опубликованы или правлены в админке — сбросить API
sudo varnishadm -S /etc/varnish/secret -T 127.0.0.1:6082 'ban req.url ~ "^/api/"'

# после деплоя с пересборкой knigi/dist — сбросить страницу
sudo varnishadm -S /etc/varnish/secret -T 127.0.0.1:6082 'ban req.url == "/"'
sudo varnishadm -S /etc/varnish/secret -T 127.0.0.1:6082 'ban req.url == "/index.html"'
sudo varnishadm -S /etc/varnish/secret -T 127.0.0.1:6082 'ban.list'

# грубый вариант после крупного деплоя: кэш в памяти, рестарт его чистит
sudo systemctl restart varnish
```

Без ban максимальное устаревание: API — 120 с, страница — 5 мин.
**Второй слой не забывать:** `LocMemCache` Django живёт 120/300 с независимо
(сбрасывается `systemctl restart gunicorn`).

### D2. Чек-лист каждого следующего деплоя

1. `git pull` + `systemctl restart gunicorn`.
2. `ban req.url ~ "^/api/"`.
3. Пересобирался `knigi/dist` — ещё `ban` на `/` и `/index.html`.
4. Смоук: `/api/books/` (HIT на повторе), `/` (HIT с cookie), `/admin/` (не закэширован).

### D3. Наблюдение первые дни

```bash
free -m && dmesg -T | grep -i oom | tail -5     # RAM: 961 МБ всего, свободного > 80 МБ
sudo varnishstat -1 | grep -E 'MAIN.cache_hit|MAIN.cache_miss|MAIN.sess_conn|SMA.s0.g_bytes'
sudo journalctl -u varnish -n 50 --no-pager
```

- Hit rate (cache_hit / cache_miss) близко к нулю — VCL не работает как задумано.
- `SMA.s0.g_bytes` у потолка 64 МБ = кэш вытесняет по LRU, не поломка; при тесной
  RAM — `malloc,32m` в drop-in и рестарт.
- `dmesg` с oom — уменьшить `malloc` до 32m и рестарт; смотреть `free -m`.

---

# Откат (≤ 2 минут)

```bash
# 1. Вернуть прежний конфиг nginx (бэкап C1 или B2)
sudo cp /root/nginx-ready.before-varnish /etc/nginx/sites-available/ready
#   бэкап C1 не делали — взять из /root/nginx-backup-<дата>/sites-available/ready (шаг B2)
sudo nginx -t && sudo systemctl reload nginx

# 2. Выключить Varnish (сайт уже работает напрямую nginx -> gunicorn)
sudo systemctl disable --now varnish

# 3. Опционально убрать внутренний nginx (только с «да»)
sudo unlink /etc/nginx/sites-enabled/ready-backend
sudo nginx -t && sudo systemctl reload nginx
```

БД и данные не затрагиваются. После отката смоук: `curl -sI https://goraknig.ru/`
(200), `/api/books/` (200), `/admin/` (200/302), заказ в браузере.

---

# Критерии приёмки и триггеры отката

**Выкатка принята**, если одновременно: C2 все проверки сходятся; C3 пройден;
`backend.list` — Healthy; `free -m` — свободно > 80 МБ; `/admin/` не закэширован;
`POST /api/orders/` проходит ручной сценарий.

**Откатываемся немедленно**, если: массовые 5xx/502/503 на сайте или в логах gunicorn;
заказ/подписка не проходят или ломаются остатки; `/admin/` отдаёт кэш или 403;
Varnish `Sick`/падает; OOM killer в `dmesg`; доля ошибок выросла после переключения.

---

# Риски и меры

| Риск | Мера |
|---|---|
| Ветка Varnish отстала от main (домен goraknig.ru) | Фаза A обязательна до сервера; тесты обоих наборов зелёные |
| VCL ни разу не запускался (`varnishd -C` не выполнялся) | B5 до старта сервиса; трафик не переключать до `VCL ok` |
| Пакет varnish 7.1.1 (Ubuntu 24.04): `-a :6081` на все интерфейсы, `malloc,256m`, юнит `Type=simple` с `-F -j unix,user=vcache -S /etc/varnish/secret` | B3 `systemctl stop` сразу после install; B6 drop-in сохраняет `-j unix,user=vcache -F -S /etc/varnish/secret`, меняет адрес на 127.0.0.1:6081 и `malloc,64m`; снаружи 6081 закрыт ufw (allow 22/80/443) |
| Drop-in без `-F` / `-j` / `-S` | сервис не живёт (`Type=simple`), `varnishadm` без `-S /etc/varnish/secret` — `Authentication required`; проверено в docker `varnish:7.1`, тест гида это стережёт |
| RAM 961 МБ, OOM | `malloc,64m` (при тесноте 32m), контроль `free -m`/`dmesg` (D3) |
| CSRF/заказ: `/` без cookie → 403 на `POST /api/orders/` | guard `bereq.uncacheable` в VCL + тесты + C3 п.2 и п.6 |
| Устаревание: API 120 с, страница 5 мин, knigi/dist | D1/D2: ban после публикации/деплоя; помнить про LocMemCache |
| Прод-конфиг nginx отличается от образца | B1 `nginx -T` → `/tmp/nginx-before.txt`; переносить блоки из него |
| certbot автопродление (acme-challenge) | 301 внутри location; после C1 — `certbot renew --dry-run` (по «да») |
| Cloudflare кэширует HTML/API или режет запросы | Приложение: `cf-cache-status`, Cache-Control; лимиты CF на большие POST |
| Ключ кэша = URL с query (?q=, utm) | 64 МБ LRU справляется; при заметном поиске — `pass` для `[?&]q=` (отдельно) |
| Падение Varnish = 503 на всём сайте | Откат ≤ 2 мин; второе окно SSH с командами отката; бэкапы B2/C1 |

---

# Что не входит в эту выкатку

- Изменение TTL и правил кэша (5 мин / 120 с) — только после наблюдения hit rate.
- Ban/PURGE из админки Django — только через `varnishadm` (BAN в VCL намеренно не выведен).
- `pass` для поисковых query `?q=` — отдельное решение после замеров.
- Удаление `LocMemCache` Django, перенос статики на CDN, второй узел Varnish.

---

# Приложение: Cloudflare — что проверить до C1 и после

```bash
# проксируется ли трафик (cf-ray в ответе = да) и не кэширует ли CF витрину
curl -sI https://goraknig.ru/ | grep -Ei 'cf-ray|cf-cache-status|server|cache-control'
curl -sI https://goraknig.ru/api/books/ | grep -Ei 'cf-ray|cf-cache-status|cache-control'
```

- Если `cf-cache-status: HIT` на `/` или API — CF кэширует вопреки `max-age=0`/`no-cache`:
  смотреть Cache Rules в CF; до исправления ban в Varnish не даёт мгновенной свежести
  (устаревание до TTL CF).
- CF → origin: лимиты CF на тело запроса (100 МБ) и таймаут 100 с; админские выгрузки
  идут через это — при 524 смотреть размер и длительность запроса.
- `X-Real-IP` = адрес CF: в логах nginx/`varnishlog` будет IP CF, не клиента.
  На PURGE-защиту не влияет: снаружи `X-Real-IP` никогда не `127.0.0.1`.
- Оранжевая тучка выключена — раздел неактуален, `curl -sI` это покажет (нет `cf-ray`).

