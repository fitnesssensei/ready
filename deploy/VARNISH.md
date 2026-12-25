# Varnish для ready: как перейти

Статус: **применён на проде 2026-12-21** (`main` a07165e): Ubuntu 24.04.4, пакет
`varnish 7.1.1-1.1ubuntu1`, схема nginx :443 → Varnish 127.0.0.1:6081 → nginx
127.0.0.1:8080 → gunicorn; backend `healthy`, проверки шага 7 сошлись, `POST /api/orders/`
идёт pass (400 `name_required` с CSRF, 403 без CSRF). Исходно подготовлено 2026-12-19 по коду
(`storefront/views.py`, `storefront/api.py`, `storefront/middleware.py`,
`shop_admin/settings.py`) и фактам прода из SESSION 2026-12-16.
Обновлено 2026-12-20: канонический домен — `https://goraknig.ru` (с 2026-12-19),
`www.goraknig.ru`, старый `v3144166.hosted-by-vdsina.ru` и заход по IP — 301 на него;
образцы nginx обновлены по `deploy/nginx-ready.conf.example`, проба VCL шлёт `Host: goraknig.ru`.
Обновлено 2026-12-21: юнит Ubuntu 24.04 (varnish 7.1.1) — `Type=simple`, `-F`,
`-j unix,user=vcache`, `-S /etc/varnish/secret`; drop-in сохраняет эти флаги, все
`varnishadm` — через `sudo` и `-S /etc/varnish/secret` (иначе `Authentication required`).

Все действия на сервере — только с явного «да» человека (`docs/rules/deploy.md`).
Правки конфигов на сервере руками не делаем: этот файл и примеры рядом — в git.

## Что уже есть в коде (эти слои остаются)

| Слой | Где | Что делает |
|---|---|---|
| 1. HTTP | `storefront/views.py:31-62`, `middleware.py:15-24` | страница витрины: `ETag` (mtime+размер), `Last-Modified`, 304; gzip только для витрины и `/api/` |
| 2. API | `storefront/api.py:150-230` | готовые ответы `/api/books/`, `/api/books/<pk>/`, `/api/categories/`, `/api/authors/`, `/api/conditions/` в `LocMemCache`; ключ содержит отпечаток каталога (число книг каталога + сумма остатков + `max(updated_at)` — сумма нужна, чтобы массовое `update(stock=0)` меняло ключ); сам отпечаток кэшируется 30 с (`STOREFRONT_FINGERPRINT_TTL`), `Book.save()/delete()` сбрасывают его в своём воркере (остальные воркеры — по TTL 30 с); TTL 300 с (книги и справочники); `ETag` + `no-cache`. Быстроту запросов «в наличии» (заказы, `visible_books()`) даёт частичный индекс `book_visible_idx` (миграция `0101`, `ANALYZE` — `0102`): без него был seq-scan 727 тыс. строк и 3–10 с на холодный ответ; каталог витрины с 2026-12-23 включает и проданные (`stock=0`) |
| 3. Браузер | `knigi/assets/js/api.js:78-147` | `localStorage` `gory-knig:cache:v3:*`, TTL 10 мин, ≤700 КБ |

Varnish встаёт перед Django и кэширует то же, что слой 2, но без запуска Python.
`LocMemCache` в Django остаётся: Varnish — не замена, а прослойка.

## Схема

Varnish не умеет TLS, поэтому «сэндвич»: TLS терминирует фронтовой nginx,
внутренний nginx принимает от Varnish и проксирует в gunicorn.

```
клиент -> nginx :443 (TLS, certbot)          deploy/nginx-ready-varnish.conf.example
       -> Varnish 127.0.0.1:6081             deploy/varnish-ready.vcl
       -> nginx 127.0.0.1:8080               deploy/nginx-ready-backend.conf.example
       -> gunicorn (unix /home/semen/ready/ready.sock)
```

- `/static/` и `/media/` фронтовой nginx отдаёт сам — Varnish их не видит.
- Порты связаны: `-a 127.0.0.1:6081` (VARNISH.md, шаг 5) = `proxy_pass` фронта;
  `backend default { .port = "8080" }` в VCL = `listen 127.0.0.1:8080` внутреннего nginx.
  Эти связки проверяет тест `admin_panel/tests_deploy_config.py`.

## Что кэширует Varnish, а что нет

| Путь | Действие | TTL | Почему |
|---|---|---|---|
| `GET /`, `/index.html` | кэш, если у клиента есть cookie `csrftoken`; иначе pass | 5 мин | страница выставляет `csrftoken` (`@ensure_csrf_cookie`), без cookie `POST /api/orders/` получит 403 |
| `GET /api/books/`, `/api/books/<pk>/`, `/api/categories/`, `/api/authors/`, `/api/conditions/` | кэш | 300 с | = `STOREFRONT_CATALOG_CACHE_TTL` для книг и = `STOREFRONT_CACHE_TTL` для справочников (оба 300 с, решение 2026-12-22); ключ Varnish — URL с query, фильтры кэшируются раздельно |
| `GET /book/<id>/` | кэш | 5 мин | серверная страница книги (`storefront/views.py::book_page`), HTML без JS для поисковиков; `/book/<id>` без косой черты — 301 от Django, не кэшируется; 404 снятой книги не кэшируется |
| `GET /robots.txt`, `/sitemap.xml` | кэш | 5 мин | статические ответы Django |
| `GET /fonts/<имя>.<хеш>.woff2` | кэш | 30 дней | шрифты витрины: хеш содержимого в имени файла, query срезается из ключа (`regsub` в `vcl_recv`), woff2 уже сжат — `do_gzip = false`; новый шрифт — новое имя, ban не нужен |
| `POST /api/orders/`, `/api/subscribe/` | pass | — | меняют остатки, нужен заголовок `X-CSRFToken` и cookie |
| `GET/POST /api/reservations/`, `DELETE /api/reservations/<id>/` | pass | — | брони живут 1 час: статус и снятие должны быть актуальны сразу, без `ban` |
| `/admin/`, `/shop/` | pass | — | сессии, CSRF, формы |
| любые не-GET/HEAD, `Authorization`, `sessionid` | pass | — | приватное и изменяющее |
| `GET` с ответом не 200 | не кэшируется | 0 | 404 снятой книги, 403 CSRF, 5xx |
| `/static/`, `/media/` | мимо Varnish | — | отдаёт фронтовой nginx |
| `GET` с прочим query (`/?utm_source=…`, `/index.html?x=1`) | не кэшируется, отдаёт Django | — | сравнение строгое — только `/` и `/index.html` без query; поведение как до Varnish |

С 2026-12-22 TTL API в Varnish — 300 с, он совпадает с дефолтом Django
`STOREFRONT_CATALOG_CACHE_TTL` (300 с) для книг и со `STOREFRONT_CACHE_TTL` (300 с)
для справочников. Если в `.env` Django-кэш короче, Varnish просто переспросит
Django, а тот отдаст из своего кэша или пересоберёт ответ (после индекса
`book_visible_idx` это миллисекунды).

Почему в VCL у каждой кэшируемой ветки `return (deliver)`: встроенный
`vcl_backend_response` Varnish помечает объект некэшируемым, если видит
`Cache-Control: no-cache|max-age=0` или `Set-Cookie` — а Django отдаёт `/` с
`max-age=0` и `Set-Cookie: csrftoken`, API — с `no-cache`. Без `return (deliver)`
кэш не заработает.

Сжатие: кэшируемые ответы Varnish хранит и отдаёт в gzip (`beresp.do_gzip`), а у Django
gzip для них не просит — `vcl_backend_fetch` снимает `Accept-Encoding` только у
кэшируемых запросов (иначе двойное сжатие). `Accept-Encoding` клиента не трогаем:
по нему Varnish решает, отдать сохранённый gzip или распаковать. Шрифты
(`/fonts/<имя>.<хеш>.woff2`) — исключение: `do_gzip = false`, woff2 уже сжат.
Версия шрифта — в имени файла (хеш содержимого), поэтому обновлённый шрифт
получает новый путь и не смешивается со старым в кэше; query в `vcl_recv`
срезается целиком (`regsub`), чтобы случайный query не плодил объекты на 30 дней.
`ban` для `/fonts/` не нужен.

## Шаги (на сервере, после «да»)

### Шаг 0. Собрать факты (только чтение)

```bash
ssh semen@v3144166.hosted-by-vdsina.ru
cat /etc/os-release; free -m; df -h /; nproc
sudo nginx -T | tee /tmp/nginx-before.txt
ss -ltnp | grep -E ':(80|443|6081|6082|8080)\b'
systemctl status gunicorn --no-pager | head -5
systemctl cat varnish 2>/dev/null | head -40   # что пакет прописал в ExecStart
apt-cache policy varnish
```

Ожидаем: в `nginx -T` один активный `server` на 443 с
`location / → proxy_pass http://unix:/home/semen/ready/ready.sock`, порт 80 → 301;
порты 6081/6082/8080 свободны. Версия varnish из репозитория ОС (Ubuntu 22.04 → 6.0.x,
24.04 → 7.1.1-1.1ubuntu1; `vcl 4.1` поддерживают обе, наш VCL проверен на
`varnish:7.1` в docker). Если `systemctl cat varnish` пока нет —
пакет ещё не ставили, шаг 0 это и фиксирует. Домен сайта сверить с `nginx -T`:
канонический — `goraknig.ru` (с 2026-12-19), `www.goraknig.ru` и старый
`v3144166.hosted-by-vdsina.ru` отдают 301 на него (README §15).

### Шаг 1. Бэкап конфигов

```bash
sudo cp -a /etc/nginx /root/nginx-backup-$(date +%F)
sudo tar czf /root/varnish-backup-$(date +%F).tgz \
  /etc/varnish /etc/default/varnish /lib/systemd/system/varnish.service 2>/dev/null || true
```

Если `/etc/default/varnish` нет (Ubuntu 24.04) — это нормально, `|| true` молча
пропустит; главное — копия `/etc/nginx` и `/etc/varnish` из первой команды.

### Шаг 2. Установка Varnish

```bash
sudo apt-get update && sudo apt-get install -y varnish
varnishd -V
```

Пакет `varnish 7.1.1-1.1ubuntu1` (Ubuntu 24.04) ставит юнит
`/lib/systemd/system/varnish.service`:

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

То есть сервис слушает **6081 на всех интерфейсах** (снаружи закрыт ufw: разрешены
только 22/80/443), держит 256 МБ кэша, работает в foreground (`-F` — при
`Type=simple` без него сервис сразу «завершится») и с секретом CLI
`/etc/varnish/secret` (postinst создаёт пользователей `varnish`, `vcache`,
`varnishlog` и этот файл). После установки сервис, скорее всего, уже поднят с
`default.vcl` — чтобы не держать 256 МБ кэша до шага 5, остановить сразу:

```bash
sudo systemctl stop varnish
```

Всё остальное (адрес 127.0.0.1, наш VCL, `malloc,64m`, сохранение `-F -j -S`)
переопределяет шаг 5. `systemctl status varnish` до него может показать
`failed`/`inactive` — не пугаться и не «чинить» руками.

### Шаг 3. Внутренний nginx на 127.0.0.1:8080

Файл `/etc/nginx/sites-available/ready-backend` — по образцу
`deploy/nginx-ready-backend.conf.example`, симлинк в `sites-enabled`:

```bash
sudo ln -s /etc/nginx/sites-available/ready-backend /etc/nginx/sites-enabled/ready-backend
sudo nginx -t && sudo systemctl reload nginx
curl -s -o /dev/null -D - -H 'Host: goraknig.ru' \
  -H 'X-Forwarded-Proto: https' http://127.0.0.1:8080/api/books/ | head -8
```

Ожидаем 200 и заголовки Django (`ETag`, `Cache-Control: public, no-cache`).
Сайт на :443 ещё не тронут.

### Шаг 4. Положить VCL и проверить синтаксис

```bash
sudo cp /home/semen/ready/deploy/varnish-ready.vcl /etc/varnish/ready.vcl
sudo varnishd -C -f /etc/varnish/ready.vcl > /dev/null && echo "VCL ok"
```

Если `varnishd -C` ругается — смотреть строку из вывода, не запускать сервис.

### Шаг 5. systemd-override для Varnish

`systemctl edit` интерактивен (открывает редактор) — вместо него drop-in файл,
тот же `/etc/systemd/system/varnish.service.d/override.conf`:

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
sudo varnishadm -S /etc/varnish/secret -T 127.0.0.1:6082 backend.list   # ожидаем backend0 ... Healthy
free -m                                              # Varnish ~70-90 МБ RSS
curl -s -o /dev/null -D - -H 'Host: goraknig.ru' \
  -H 'X-Forwarded-Proto: https' http://127.0.0.1:6081/api/books/ | head -10
```

Флаги в `ExecStart` — из юнита пакета и обязательны: `-F` (иначе `Type=simple`
посчитает сервис завершённым), `-j unix,user=vcache` (джейл), `-S /etc/varnish/secret`
(секрет CLI). Секрет нужен и для `varnishadm`: без `-S /etc/varnish/secret` он
отвечает `Authentication required` (проверено в docker `varnish:7.1`); из-за этого
же `systemctl reload varnish` (`varnishreload` без `-S`) не работает — только
`restart`. `-T 127.0.0.1:6082` — управление varnishadm только с localhost;
`-s malloc,64m` — потолок кэша, на сервере всего 961 МБ RAM.

Если `backend.list` показывает `Sick` — `/var/log/nginx/ready-backend.error.log`
и `journalctl -u varnish -n 30`.

### Шаг 6. Переключить фронтовой nginx на Varnish

В `/etc/nginx/sites-enabled/ready` (копия из шага 1) `location /` заменить на:

```nginx
server {
    # ... ssl_certificate, server_name, client_max_body_size — как было ...

    # Служебные методы Varnish снаружи не пропускаем: client.ip для Varnish —
    # всегда 127.0.0.1, поэтому одной проверки в VCL мало
    if ($request_method !~ ^(GET|HEAD|POST)$) {
        return 405;
    }

    location / {
        proxy_pass http://127.0.0.1:6081;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto https;   # TLS тут, дальше Varnish идёт по http
    }
}
```

- `location /static/` и `location /media/` — не трогать (мимо Varnish, как сейчас).
- Блоки домена из `nginx -T` — не трогать: 301 для `www.goraknig.ru`, старого
  `v3144166.hosted-by-vdsina.ru` и захода по IP, сертификаты и `server_name goraknig.ru`.
  Редирект остаётся внутри `location /`, иначе certbot при автопродлении не вставит
  проверку acme-challenge.
- `location = /desktop.html`, `location = /mobile.html` (301 на `/`) и
  `location = /gory-knig-site.zip` (404) — оставить в nginx: до Varnish они не доходят.
- Отдельные `location /api/`, `/admin/`, `/shop/` с `proxy_pass` в сокет — убрать:
  теперь всё это идёт через `location /` → Varnish, он сам делает pass.
- Образец целиком — `deploy/nginx-ready-varnish.conf.example`.
- Ограничение методов `if ($request_method !~ ^(GET|HEAD|POST)$) { return 405; }` есть
  и в сниппете выше, и в образце фронта: без него внешний `curl -X PURGE https://<домен>/`
  доходил бы до Varnish, где `client.ip` всегда `127.0.0.1`. `BAN` в VCL не выведен
  намеренно — сброс кэша только через `varnishadm`.

```bash
sudo nginx -t && sudo systemctl reload nginx
```

### Шаг 7. Проверки после переключения

```bash
H=https://goraknig.ru

# 1. API: первый запрос — MISS/pass, второй — HIT, Age растёт
# (-H 'Accept-Encoding: gzip' нужен, иначе content-encoding в ответе не появится)
curl -s -o /dev/null -D - -H 'Accept-Encoding: gzip' $H/api/books/ | grep -Ei 'HTTP/|age|x-cache|cache-control|etag|content-encoding'
curl -s -o /dev/null -D - $H/api/books/ | grep -Ei 'HTTP/|age|x-cache'
curl -s -o /dev/null -D - "$H/api/books/?page=2" | grep -Ei 'HTTP/|x-cache'

# 2. Страница: без cookie — Django (Set-Cookie: csrftoken), с cookie — HIT
rm -f /tmp/c.txt
curl -s -o /dev/null -D - -c /tmp/c.txt $H/ | grep -Ei 'HTTP/|set-cookie|x-cache|cache-control'
curl -s -o /dev/null -D - -H 'Accept-Encoding: gzip' -b /tmp/c.txt $H/ | grep -Ei 'HTTP/|x-cache|age|content-encoding'
curl -s -o /dev/null -D - -b /tmp/c.txt $H/ | grep -Ei 'HTTP/|x-cache|age'

# 3. Админка не закэширована
curl -s -o /dev/null -D - $H/admin/ | grep -Ei 'HTTP/|location|x-cache'

# 3a. 301 домена на месте (www, старый хост, HTTP) и PURGE снаружи закрыт
curl -s -o /dev/null -w '%{http_code} %{redirect_url}\n' https://www.goraknig.ru/
curl -s -o /dev/null -w '%{http_code} %{redirect_url}\n' https://v3144166.hosted-by-vdsina.ru/
curl -s -o /dev/null -w '%{http_code} %{redirect_url}\n' http://goraknig.ru/
curl -s -o /dev/null -w '%{http_code}\n' -X PURGE $H/api/books/   # ожидаем 405

# 4. Статистика и лог
sudo varnishstat -1 | grep -E 'MAIN.cache_hit|MAIN.cache_miss|MAIN.n_object|SMA.s0.g_bytes'
sudo varnishlog -d -q 'ReqURL ~ "^/api/books/"' | grep -E ' (Begin|Pass|Hit|Miss|ReqURL|BerespStatus) ' | head -40
```

Ручной сценарий в браузере (обязательно — кэш не должен ломать заказ):

1. Приватное окно → `/` → DevTools → Cookies: есть `csrftoken`.
2. Добавить книгу в корзину → оформить заказ → заказ виден в админке
   («Заказы витрины»), остаток книги уменьшился.
3. Подписка на письма → запись в админке.
4. `/admin/` — вход работает, статика админки грузится.
5. Карточка книги и фото на витрине открываются.
6. В `varnishlog` при заказе видно `Pass` на `POST /api/orders/`.

### Шаг 8. Инвалидация (после публикации книг и деплоя витрины)

```bash
# книги опубликованы или правлены в админке — сбросить API
sudo varnishadm -S /etc/varnish/secret -T 127.0.0.1:6082 'ban req.url ~ "^/api/"'

# после деплоя с пересборкой knigi/dist — сбросить страницу
sudo varnishadm -S /etc/varnish/secret -T 127.0.0.1:6082 'ban req.url == "/"'
sudo varnishadm -S /etc/varnish/secret -T 127.0.0.1:6082 'ban req.url == "/index.html"'
sudo varnishadm -S /etc/varnish/secret -T 127.0.0.1:6082 'ban.list'

# шрифты: ban не нужен — при обновлении шрифта меняется имя файла (хеш в имени),
# новый шрифт идёт по новому пути, старый объект просто истекает по TTL

# грубый вариант после крупного деплоя: кэш в памяти, рестарт его чистит
sudo systemctl restart varnish
```

`varnishadm` — через `sudo` и с `-S /etc/varnish/secret` (файл секрета 0600, root).

Без ban максимальное устаревание: API — 5 мин, страница — 5 мин, шрифты — 30 дней
(но у шрифтов версия в имени файла: новый шрифт — новый путь, старый не мешает).

### Шаг 9. Откат (≤ 2 минут)

```bash
# вернуть в /etc/nginx/sites-enabled/ready прежний location / → proxy_pass http://unix:/home/semen/ready/ready.sock;
sudo nginx -t && sudo systemctl reload nginx
sudo systemctl disable --now varnish
sudo unlink /etc/nginx/sites-enabled/ready-backend   # удаление ссылки — только с «да»
sudo nginx -t && sudo systemctl reload nginx
```

БД и данные не затрагиваются: Varnish — только HTTP-прослойка.

## Риски

- **RAM 961 МБ**: Varnish 64 МБ + объекты кэша; после запуска смотреть `free -m` и
  `dmesg -T | grep -i oom` (PostgreSQL на этом сервере уже падал на миграции 0096).
  Тесно — `-s malloc,32m` (и/или `-l 32m`: VSL-лог по умолчанию 80 МБ).
- **Юнит пакета (Ubuntu 24.04, varnish 7.1.1)**: `Type=simple`, `-F`,
  `-j unix,user=vcache`, `-a :6081` (все интерфейсы), `-S /etc/varnish/secret`,
  `malloc,256m`. Drop-in шага 5 сохраняет `-F -j -S`, меняя только адрес, VCL и размер
  кэша: без `-F` сервис при `Type=simple` не живёт, без `-S` в `varnishadm` —
  `Authentication required`; `systemctl reload varnish` не использовать — только
  `restart`. Снаружи 6081 закрыт ufw (разрешены 22/80/443).
- **Ключ кэша = URL с query-строкой**: поиск `?q=...` плодит ключи, `malloc,64m`
  вытесняет по LRU. Если поиск станет заметной долей трафика — добавить в `vcl_recv`
  строку `if (req.url ~ "^/api/books/.*[?&]q=") { return (pass); }` (в VCL её нет,
  чтобы не держать закомментированный код).
- **Свежесть**: после публикации в админке до обновления API — до 5 мин (ban решает;
  автоматического ban из админки нет, только ручной `varnishadm`). Массовые действия
  админки (`publish_selected`/`unpublish_selected` — `queryset.update()`, «Удалить
  выбранные» — `QuerySet.delete()`) идут мимо `Book.save()/delete()` и ждут TTL:
  отпечаток — до 30 с (`STOREFRONT_FINGERPRINT_TTL`), ответ Django — до 300 с,
  Varnish — до 5 мин. После деплоя новой сборки витрины — до 5 мин, если не сделать
  ban страницы.
- **ALLOWED_HOSTS** на проде задан в `.env` (домен + IP + localhost), не `'*'`;
  проба в VCL шлёт `Host: goraknig.ru` (канонический домен) явно. Значения
  `.env` не читать и не выводить.
- **Cloudflare**: DNS `goraknig.ru` с 2026-12-19 на Cloudflare. На 2026-12-20
  проксирование выключено (`cf-ray` в ответах нет): `ban` в Varnish действует
  мгновенно, `X-Real-IP` — настоящий адрес клиента. Если позже включат оранжевую
  тучку: проверить `cf-cache-status` (CF не должен кэшировать `/` и `/api/`),
  помнить, что ban в Varnish не чистит кэш CF, а в логах будет IP Cloudflare.

## Чек-лист деплоя (добавить к обычному порядку)

1. После `systemctl restart gunicorn` — `sudo varnishadm -S /etc/varnish/secret -T 127.0.0.1:6082 'ban req.url ~ "^/api/"'`.
2. Если пересобирался `knigi/dist` — ещё `ban` на `/` и `/index.html`.
3. Смоук: `/api/books/` (HIT на повторе), `/` (HIT с cookie), `/fonts/<имя>.<хеш>.woff2` (HIT, без gzip), `/admin/` (не закэширован).

## Чем проверено локально

```bash
cd ~/Desktop/ready
venv/bin/python FFFFAILSSSS/manage.py test admin_panel.tests_deploy_config
```

Тест сверяет: порты между VCL и конфигами nginx, правила pass, guard `bereq.uncacheable`
(`Set-Cookie` не снимается у pass-запросов — иначе заказ получит 403 CSRF), наличие
`return (deliver)` в каждой кэшируемой ветке, покрытие маршрутов `storefront/urls.py`
по регуляркам, извлечённым из VCL (новый маршрут API без решения «кэш/pass» уронит
тест), синхронность TTL с `STOREFRONT_CATALOG_CACHE_TTL` (300 с), ветку шрифтов
(`/fonts/*.woff2`: TTL 30 дней, без gzip, без cookie, query срезан в `vcl_recv`), домен в пробе и
образцах, ограничение методов во фронтовом nginx. Живой Varnish тест не запускает.

VCL прогнан `varnishd -C` в docker на `varnish:7.1` (версия из Ubuntu 24.04), `7.6` и
`6.0`; там же проверено, что при `-S` в varnishd `varnishadm` без `-S` отвечает
`Authentication required`. Юнит пакета Ubuntu 24.04 сверен по самому `.deb` из
`archive.ubuntu.com`.
