# HTTP/2 на проде: план реализации

Дата: 2026-12-24 · проект: `ready` · статус: план, на прод не применялось.

## Цель

Включить **HTTP/2** на фронтовом nginx (TLS-терминация, `:443`) прод-схемы
`nginx :443 → Varnish 127.0.0.1:6081 → nginx 127.0.0.1:8080 → gunicorn`.
Сейчас всё колечко работает по HTTP/1.1 — это проверено снаружи 2026-12-24.

Что даст:
- один TLS-коннект на браузер, запросы мультиплексируются: витрина шлёт
  параллельно `/api/books/`, `/api/categories/`, `/api/conditions/`, превью
  WebP `thumbs/`, шрифты и статику — меньше TLS-handshake и HOL-блокировки
  на клиентском плече (важно для мобильных);
- статику и медиа отдаёт сам фронтовой nginx — они тоже поедут по h2;
- ничего в приложении не меняется: VCL, Varnish, gunicorn, Django, БД,
  миграции, сертификаты, домен — не трогаем.

Чего НЕ даст:
- внутренние плечи остаются как были: nginx не умеет HTTP/2 в `proxy_pass`
  (в upstream только 1.0/1.1), поэтому к Varnish идёт HTTP/1.1
  (`proxy_http_version 1.1`), а к gunicorn — HTTP/1.0 (во внутреннем образце
  `proxy_http_version` не задан, это дефолт nginx). Выигрыш только на плече
  «браузер → nginx», это и есть смысл.

## Факты прода (проверено)

| Что | Факт | Откуда |
|---|---|---|
| Протокол снаружи | HTTP/1.1 | `curl --http2 -w '%{http_version}'` → `1.1`; `openssl s_client -alpn h2` → `No ALPN negotiated` |
| Конфиг фронта | `listen 443 ssl;` без `http2`, три 443-блока: `goraknig.ru`, `www.goraknig.ru`, `v3144166.hosted-by-vdsina.ru` | `deploy/nginx-ready-varnish.conf.example` |
| Прокси в Varnish | `proxy_http_version 1.1` | `deploy/nginx-ready-varnish.conf.example:121` |
| TLS | Let's Encrypt один на три имени, `include /etc/letsencrypt/options-ssl-nginx.conf` | там же |
| DNS | Cloudflare в режиме DNS-only, проксирование выключено с 2026-12-20 (TLS отвечает сертификатом LE) | `deploy/VARNISH.md:363-367`; AGENTS `memory/2026/12/2026-12-19-session-podklyuchenie-domena-goraknig-ru-cloudfl.md` |
| nginx на сервере | ожидается 1.24 (Ubuntu 24.04), **перед правкой подтвердить `nginx -v` и наличие модуля `http_v2`** | фаза 0 |

## Синтаксис: зависит от версии nginx

| Версия | Как включить | Примечание |
|---|---|---|
| 1.24 (Ubuntu 24.04, ожидаем) | `listen 443 ssl http2;` и `listen [::]:443 ssl http2;` в каждом 443-блоке | директивы `http2 on;` в 1.24 ещё нет (с 1.25.1) |
| 1.25.1+ | `http2 on;` в `server`, `listen` оставить `ssl` без флага | флаг `listen ... http2` с 1.25.1 устарел (deprecated) |

Флаг ставить во **всех** server-блоках, слушающих `443` (включая `listen [::]:443`):
- в форме 1.24 (`listen ... http2`) разные флаги на одном сокете дают
  `protocol options redefined for 0.0.0.0:443` и h2 достаётся не всем именам;
- в форме 1.25.1+ (`http2 on;`) ошибки нет, но если забыть блок, у его имён
  не будет ALPN h2.

## Ограничения и «не делаем»

- `proxy_http_version 1.1` в `location /` (nginx → Varnish) не меняем — nginx
  не умеет h2 вверх.
- `deploy/nginx-ready-backend.conf.example` (внутренний nginx :8080 → gunicorn)
  не трогаем: только loopback, h2 там не нужен; `proxy_http_version` там не
  добавляем — остаётся дефолтный HTTP/1.0, как и было.
- VCL, Varnish, gunicorn, systemd-юниты, `client_max_body_size 12m`, gzip — как есть.
- README не правим (правило: без отдельной просьбы не трогать).
- Конфиг `/etc/nginx` в git не хранится: на сервере применяем минимальный diff,
  источник правды для будущих применений — `deploy/nginx-ready-varnish.conf.example`.

## Фазы

Правила на весь план (как в VARNISHplan.md): **каждый шаг на сервере — только
после явного «да» человека**; `.env` не читать и не выводить; на сервере руками
не править ничего, кроме самого `/etc/nginx` (и то минимальным diff’ом с бэкапом);
БД и данные не затрагиваются. После каждой фазы — отчёт и коммит (человек сам).

### Фаза 0. Предусловия на сервере (только чтение, ничего не меняет)

```bash
nginx -v                                        # версия → выбрать синтаксис из таблицы
nginx -V 2>&1 | grep -o 'with-http_v2_module'   # модуль h2 собран (пусто = нельзя)
sudo nginx -T | grep -nE 'listen .*443|http2'   # три 443-блока, флага http2 нет
sudo nginx -T | grep -nE 'server_name|listen'   # фронт-файл: sites-enabled/ready
sudo nginx -T | grep -nE 'ssl_protocols|ssl_ciphers'  # h2 требует TLS 1.2+ и AEAD
git -C /home/semen/ready status --short         # дерево сервера чистое
sudo ss -tunlp | grep ':443'                    # только nginx, ничего лишнего
```

Снаружи (локально): `curl -sS -o /dev/null -w '%{http_version}\n' https://goraknig.ru/`
должен вернуть `1.1` — это точка «до».

### Фаза 1. Правки в git (локально)

Ветку брать от `main`: текущая ветка `5post` грязная (`.clinerules`,
`knigi/assets/css/mobile.css`, `knigi/assets/js/api.js`, `knigi/assets/js/shop.js`,
`knigi/dist/*`, новые `knigi/tests/*fivepost*`) — в неё не лезем.

1. `deploy/nginx-ready-varnish.conf.example`:
   - в трёх блоках с `listen 443 ssl;` / `listen [::]:443 ssl;` добавить `http2`
     (для nginx 1.25.1+ — вместо этого `http2 on;` в `server`, см. таблицу);
   - в шапке файла — строка-комментарий: «HTTP/2 включён на клиентском плече;
     к Varnish — HTTP/1.1, к gunicorn — HTTP/1.0, как и было: nginx не умеет
     h2 в upstream»;
   - 80-е блоки не трогаем (h2 только по TLS/ALPN).
2. `deploy/nginx-ready.conf.example` (прямой вариант без Varnish, на проде не
   работает с 2026-12-21, но лежит в репозитории и покрыт тестами) — то же
   изменение, чтобы образцы не разъехались.
3. `deploy/nginx-ready-backend.conf.example` — **без изменений**.
4. `deploy/VARNISH.md` — не переписываем; при желании одна строка в шаге про
   фронтовой nginx (решить отдельно, чтобы не раздувать diff).

### Фаза 2. Тесты образцов (обязательно)

Обновить существующие — **только если выбран синтаксис 1.24 `listen 443 ssl http2;`**
(при `http2 on;` строка `listen 443 ssl;` остаётся и эти тесты не падают):
- `admin_panel/tests_deploy_config.py`:
  - `NginxSamplesTests.test_front_nginx_keeps_tls` — `assertIn('listen 443 ssl;', ...)`
    заменить на проверку с `http2`;
  - `FrontNginxDomainTests.test_proxy_to_varnish_only_in_canonical_https_block` —
    то же для блока `goraknig.ru`.
- `admin_panel/tests_deploy_nginx.py`:
  - `test_fonts_location_has_year_cache` — `self.conf.index('listen 443 ssl;')`
    бросит `ValueError`; поправить строку-маркер.

Добавить новые (статические, без сети и nginx):
- в **обоих** образцах (`nginx-ready-varnish.conf.example` и
  `nginx-ready.conf.example`) все шесть `listen ... 443` (IPv4+IPv6 в трёх
  блоках) содержат `http2` (или в каждом 443-блоке есть `http2 on;`);
- ни один `listen 80` не содержит `http2`;
- внутренний nginx (`:8080`) без `http2` и без `proxy_http_version` (1.0 как было);
- `proxy_http_version 1.1` в `location /` остался `1.1` (защита от «включили h2
  вверх», чего nginx не умеет);
- мутация как тест на копии текста: убрать `http2` из одного 443-блока →
  проверка «все шесть содержат http2» должна падать (иначе тест ничего не ловит).

Проверка:
```bash
venv/bin/python manage.py test admin_panel.tests_deploy_nginx admin_panel.tests_deploy_config
venv/bin/python manage.py test   # весь набор: 430 тестов (проверено --collect), зелёный
```

### Фаза 3. Ревью и коммит локально

- кодревью сабагентом (правило `.clinerules`) правок `deploy/*.example` и тестов;
- коммит: **«деплой: фронтовой nginx отдаёт витрину по HTTP/2»** (человек сам);
- push делает человек; до `git pull` на сервере прод не трогаем.

### Фаза 4. Применение на сервере (только с явного «да»)

```bash
# 1. Бэкап действующего nginx и снимок конфига
sudo cp -a /etc/nginx /root/nginx-backup-$(date +%F)
sudo nginx -T > /root/nginx-T-before-http2.txt

# 2. Сверить действующий конфиг с обновлённым образцом (только listen-строки)
sudo nginx -T | grep -nE 'server_name|listen'
# править: /etc/nginx/sites-enabled/ready (фронт, см. deploy/VARNISH.md шаг 6),
# три блока 443 (goraknig.ru, www, v3144166) — добавить http2, больше ничего

# 3. Проверка синтаксиса ДО перезагрузки (reload, не restart)
sudo nginx -t
sudo systemctl reload nginx
sudo systemctl is-active nginx varnish
```

- `reload` (graceful), не `restart`: активные соединения не рвутся.
- Varnish не перезапускаем, кэш не сбрасываем — h2 его не касается.
- Если `nginx -t` не ok — ничего не применять, откатить бэкапом (фаза 6).

### Фаза 5. Проверки после деплоя

```bash
# Протокол: должно быть 2 (у curl 8.7.1 с nghttp2)
curl -sS --http2 -o /dev/null -w '%{http_version} %{http_code}\n' https://goraknig.ru/
curl -sS --http2 -o /dev/null -w '%{http_version} %{http_code}\n' https://goraknig.ru/api/books/
curl -sS --http2 -o /dev/null -w '%{http_version} %{http_code}\n' https://goraknig.ru/admin/
# ALPN на TLS-рукопожатии
openssl s_client -alpn h2 -connect goraknig.ru:443 -servername goraknig.ru </dev/null 2>/dev/null | grep -i ALPN
# Фолбэк старых клиентов: 1.1 200; TLS 1.2 с h2 тоже работает
curl -sS --http1.1 -o /dev/null -w '%{http_version} %{http_code}\n' https://goraknig.ru/
curl -sS --tls-max 1.2 --http2 -o /dev/null -w '%{http_version} %{http_code}\n' https://goraknig.ru/
# Varnish жив и кэширует как раньше (HIT/возраст)
curl -sS -D - -o /dev/null https://goraknig.ru/api/books/ | grep -Ei 'HTTP/|x-cache|age|cache-control'
# Редиректы и 404 архива не сломались
curl -sS -o /dev/null -w '%{http_code} %{redirect_url}\n' https://www.goraknig.ru/
curl -sS -o /dev/null -w '%{http_code}\n' https://goraknig.ru/gory-knig-site.zip
# Автопродление сертификатов (acme-challenge не задет)
sudo certbot renew --dry-run --no-random-sleep-on-renew
```

Дополнительно руками:
- статика/медиа: `/static/...`, `/media/...` — 200, в DevTools у них Protocol h2;
- `/api/orders/` без CSRF — 403 (заказы в БД не создаём — не проверяем POST’ом);
- загрузка фото книги в админке (лимит `client_max_body_size 12m`) — не проверять
  на проде без нужды, достаточно теста образца;
- DevTools → Network: Protocol = `h2`, статусы 200/304 как раньше.

### Фаза 6. Откат

```bash
# сервер: вернуть бэкап и перечитать конфиг
sudo cp -a /root/nginx-backup-<дата>/. /etc/nginx/
sudo nginx -t && sudo systemctl reload nginx
curl -sS -o /dev/null -w '%{http_version} %{http_code}\n' https://goraknig.ru/  # снова 1.1 200
# git (человек сам): зафиксировать откат, чтобы образец не разошёлся с продом
git revert <коммит HTTP/2> && git push
```

## Риски и как их снимаем

| Риск | Что делаем |
|---|---|
| `protocol options redefined for 0.0.0.0:443` (только форма 1.24 `listen ... http2`): флаг не во всех 443-блоках | флаг во всех трёх блоках (IPv4+IPv6); тест «все шесть listen 443 с http2» |
| Забыли блок при `http2 on;` (1.25.1+) — у его имён не будет ALPN h2 | тот же тест на все 443-блоки |
| Модуль `http_v2` не собран в дистрибутивном nginx | фаза 0: `nginx -V 2>&1 \| grep -o with-http_v2_module`; пусто — стоп, план не выполняем |
| TLS-профиль не подходит h2 (нужен TLS 1.2+ и AEAD-шифры) | фаза 0: `nginx -T \| grep -E 'ssl_protocols\|ssl_ciphers'`; после деплоя `curl --tls-max 1.2 --http2` → `2` |
| Версия nginx 1.25.1+ / 1.24 — разный синтаксис | фаза 0: `nginx -v`, выбор строки из таблицы |
| h2 «вверх» не поддерживается nginx | `proxy_http_version 1.1` не трогаем + тест на это |
| Потеря пакетов бьёт по всем запросам одного h2-соединения | на VDS 961 МБ и текущем трафике некритично; откат — фаза 6 |
| Лимитер заказов по IP (`X-Forwarded-For`) | не меняется: клиентский IP по-прежнему из XFF, Varnish видит 127.0.0.1 |
| Certbot/acme-challenge | `location = /.well-known/...` не трогаем, `renew --dry-run` после деплоя |
| Правки на сервере разойдутся с git | минимальный diff в `/etc/nginx`, образец в git — источник правды, бэкап в `/root/nginx-backup-<дата>` |

## HTTP/3 — отложено, отдельным планом

- На Ubuntu 24.04 штатный nginx 1.24 **не умеет QUIC**: `listen 443 quic reuseport`
  и модуль `--with-http_v3_module` появились в mainline 1.25.0 (в stable-ветке —
  с 1.26.0).
- Включение h3 = обновление системного nginx из внешнего репозитория (nginx.org)
  или сборка → изменение системных пакетов, только с явного «да» и отдельным
  планом: другой набор модулей, заголовок `Alt-Svc: h3=":443"; ma=86400`,
  UDP/443 у провайдера и в ufw, отдельные проверки.
- Если однажды включат прокси Cloudflare (оранжевое облако) — браузеру h2/h3
  будет отдавать Cloudflare, но локальный h2 на nginx всё равно останется
  полезен: Cloudflare умеет ходить к origin по HTTP/2 (ALPN h2), если origin
  его анонсирует. Сейчас DNS-only, поэтому h2 — только на нашем nginx.

## Итог по шагам

1. Фаза 0 — предусловия (чтение) → отчёт.
2. Фаза 1 — правка двух образцов `deploy/*.example` → отчёт + коммит.
3. Фаза 2 — тесты (обновить 3, добавить ≥4) + прогон → отчёт + коммит.
4. Фаза 3 — кодревью сабагентом, замечания исправить.
5. Фаза 4 — применение на сервере только с явного «да».
6. Фаза 5 — проверки снаружи, показать вывод `curl`/`openssl`.
7. Фаза 6 — откат, если что-то не так.
8. HTTP/3 — не сейчас.

## Вопросы человеку до старта

1. Ветка для правок: новая ветка от `main` или ждём завершения `5post`?
2. Трогать ли `deploy/nginx-ready.conf.example` (прямой вариант, на проде не
   используется с 2026-12-21) — или только вариант с Varnish?
3. Добавлять ли строку про HTTP/2 в `deploy/VARNISH.md`?
4. Нужно ли после выкатки зафиксировать запись SESSION в память AGENTS
   (`./bin/memory new session --project ready --title "HTTP/2 на проде"`)?
