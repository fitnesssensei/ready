# ============================================================================
# Varnish для проекта ready: кэш витрины «Горы книг» и её JSON API.
#
# Это ОБРАЗЕЦ для сервера, на проде не применялся. Схема (Varnish не умеет
# TLS, поэтому «сэндвич»):
#   клиент -> nginx :443 (TLS, certbot)   — deploy/nginx-ready-varnish.conf.example
#          -> Varnish 127.0.0.1:6081      — этот файл
#          -> nginx 127.0.0.1:8080        — deploy/nginx-ready-backend.conf.example
#          -> gunicorn на unix-сокете /home/semen/ready/ready.sock
#
# Пошаговая установка, проверки и откат — deploy/VARNISH.md.
# Сверено с кодом 2026-12-19: storefront/views.py, storefront/api.py,
# storefront/middleware.py, shop_admin/settings.py.
# ============================================================================

vcl 4.1;

# ── Проба живости бэкенда ────────────────────────────────────────────────────
# Ходит в дешёвый robots.txt (обычный HttpResponse из Django, без БД).
# Host — канонический домен goraknig.ru (с 2026-12-19): он точно есть в
# ALLOWED_HOSTS прода (задан в .env: домен + IP + localhost). Старый
# v3144166.hosted-by-vdsina.ru однажды могут убрать из списка — тогда проба
# получила бы 400, backend стал бы sick и сайт отдавал бы 503.
probe ready_health {
    .request =
        "GET /robots.txt HTTP/1.1"
        "Host: goraknig.ru"
        "Connection: close";
    .expected_response = 200;
    .timeout = 2s;
    .interval = 10s;
    .window = 5;
    .threshold = 3;
}

# ── Бэкенд: внутренний nginx (он уже умеет unix-сокет gunicorn) ──────────────
# Порт сверять с listen в deploy/nginx-ready-backend.conf.example.
backend default {
    .host = "127.0.0.1";
    .port = "8080";
    .connect_timeout = 2s;
    # Через Varnish идут и pass-запросы админки (выгрузка/загрузка Excel, импорт):
    # первый байт и паузы бывают долгими — иначе админка получит 503
    .first_byte_timeout = 60s;
    .between_bytes_timeout = 60s;
    .probe = ready_health;
}

# ── Кто может делать PURGE ───────────────────────────────────────────────────
# Только сам сервер. Наружу 6081 не слушает, а фронтовой nginx режет методы
# кроме GET/HEAD/POST. BAN сюда не выведен: сброс кэша только через varnishadm
# (deploy/VARNISH.md, шаг 8) — без регулярки из пользовательского URL.
acl purgers {
    "127.0.0.1";
    "::1";
}

# ── Что кэшируем, а что нет ──────────────────────────────────────────────────
# Кэшируем:  GET /, /index.html                 — страница витрины (5 мин)
#            GET /book/<id>/                    — страница книги, HTML без JS (5 мин)
#            GET /api/books/, /api/books/<pk>/  — каталог и книга (300 с)
#            GET /api/books/<pk>/recommendations/ — похожие книги карточки (300 с)
#            GET /api/books/recommendations/?ids= — похожие книги корзины (300 с)
#            GET /api/categories/, /api/conditions/ (300 с)
#            GET /robots.txt, /sitemap.xml      — служебные файлы (5 мин)
#            GET /fonts/<имя>.<хеш>.woff2      — шрифты витрины (30 дней)
# Не кэшируем никогда:
#            /admin/, /shop/                    — сессии, CSRF, формы
#            POST /api/orders/, /api/subscribe/ — меняют остатки, нужен CSRF
#            /api/reservations/ (GET/POST/DELETE) — живые брони книг, не кэшируем
#            /api/delivery/                     — 5Post: конфиг виджета и точки
#            любые не-GET/HEAD, запросы с Authorization или sessionid
#            / и /index.html без cookie csrftoken — иначе браузер не получит
#            токен и POST /api/orders/ вернёт 403 CSRF
# /static/ и /media/ до Varnish вообще не доходят: их отдаёт фронтовой nginx.

sub vcl_recv {
    # ── PURGE: только с самого сервера ───────────────────────────────────────
    # Через фронтовой nginx client.ip всегда 127.0.0.1, поэтому дополнительно
    # смотрим X-Real-IP: фронт перезаписывает его адресом настоящего клиента
    if (req.method == "PURGE") {
        if (client.ip !~ purgers || req.http.X-Real-IP != "127.0.0.1") {
            return (synth(405, "Method not allowed"));
        }
        return (purge);
    }

    # ── Никогда не кэшируем ──────────────────────────────────────────────────
    # Админка и демо-страницы магазина (там сессии, CSRF, заказы)
    if (req.url ~ "^/(admin|shop)(/|$)") {
        return (pass);
    }
    # Заказ и подписка: POST, меняют остатки, требуют CSRF-cookie
    if (req.url ~ "^/api/(orders|subscribe)/") {
        return (pass);
    }
    # Брони книг: GET отдаёт живые статусы (истекают через час), POST/DELETE
    # меняют бронь; кэшировать нельзя ни один метод
    if (req.url ~ "^/api/reservations/") {
        return (pass);
    }
    # 5Post: конфиг виджета и запасной список точек — динамические,
    # не кэшируем в Varnish (валидируются и обновляются на стороне Django).
    if (req.url ~ "^/api/delivery/") {
        return (pass);
    }
    # Всё, кроме чтения, — мимо кэша (сюда же любой POST/PUT/DELETE)
    if (req.method != "GET" && req.method != "HEAD") {
        return (pass);
    }
    # Авторизация или сессия Django — мимо кэша
    if (req.http.Authorization || req.http.Cookie ~ "sessionid=") {
        return (pass);
    }
    # Витрина выставляет csrftoken (@ensure_csrf_cookie в storefront/views.py):
    # первый заход без cookie отдаёт Django, иначе POST /api/orders/ получит 403
    if (req.url == "/" || req.url == "/index.html") {
        if (req.http.Cookie !~ "csrftoken=") {
            return (pass);
        }
    }

    # ── Шрифты витрины: query из ключа кэша срезаем целиком ─────────────────
    # Версия шрифта живёт в имени файла (fonts/<имя>.<хеш>.woff2), поэтому
    # уникальный путь и так у каждого содержимого; query ничего не значит, а
    # случайный query плодил бы объекты на 30 дней и вытеснял страницу с API.
    if (req.url ~ "^/fonts/[^/]+\.woff2(\?|$)") {
        set req.url = regsub(req.url, "\?.*$", "");
    }

    # ── Дальше только кэшируемое чтение ──────────────────────────────────────
    # Куки ответам витрины и API не нужны, а с Cookie Varnish не кэширует.
    # Accept-Encoding клиента НЕ трогаем: по нему Varnish решает, отдать
    # сохранённый gzip или распаковать.
    unset req.http.Cookie;
    return (hash);   # явно, чтобы не сработали встроенные правила про Cookie
}

sub vcl_backend_fetch {
    # Сжатие кэшируемых ответов делает сам Varnish (beresp.do_gzip), поэтому
    # у Django gzip не просим — иначе двойное сжатие. Условия те же, что и
    # ветки с do_gzip в vcl_backend_response: остальные запросы (админка,
    # заказы, «/» без cookie, «/?utm_source=…») идут как есть — там сжатие
    # решает Django, а ответ всё равно не кэшируется.
    if (!bereq.uncacheable &&
        (bereq.url == "/" || bereq.url == "/index.html" ||
         bereq.url ~ "^/book/[0-9]+/$" ||
         bereq.url ~ "^/api/(books|categories|authors|conditions)/" ||
         bereq.url ~ "^/(robots\.txt|sitemap\.xml)$")) {
        unset bereq.http.Accept-Encoding;
    }
}

sub vcl_backend_response {
    # pass-запросы (админка, заказы, «/» без cookie csrftoken) не трогаем:
    # им нужны свои Set-Cookie и коды ответа, кэшировать и чистить нечего
    if (bereq.uncacheable) {
        return (deliver);
    }

    # Кэшируем только 200: 404 (снятая с витрины книга), 403 CSRF, 5xx — нет
    if (beresp.status != 200) {
        set beresp.uncacheable = true;
        set beresp.ttl = 0s;
        return (deliver);
    }

    # ── Страница витрины (одна адаптивная, knigi/dist/index.html) ────────────
    if (bereq.url == "/" || bereq.url == "/index.html") {
        set beresp.ttl = 5m;
        set beresp.do_gzip = true;
        # Set-Cookie (csrftoken) и Vary: Cookie снимаем: у кэшируемого клиента
        # cookie уже есть (без неё запрос ушёл бы мимо кэша)
        unset beresp.http.Set-Cookie;
        unset beresp.http.Vary;
        # Браузер переспрашивает по ETag, как и раньше (SHOWCASE_MAX_AGE=0),
        # а Varnish отвечает из кэша, не доходя до gunicorn
        set beresp.http.Cache-Control = "public, max-age=0";
        return (deliver);   # иначе встроенные правила увидят max-age=0
    }

    # ── Страница книги /book/<id>/ ───────────────────────────────────────────
    # Серверный HTML из Django (storefront/views.py::book_page): читается
    # поисковиками без JS. Кэш 5 минут, как у главной; снятая с витрины
    # книга отвечает 404 и не кэшируется (ветка «только 200» выше).
    # Только точный адрес с косой чертой: /book/5 без неё Django отдаёт
    # 301, такие ответы не кэшируются (не 200).
    if (bereq.url ~ "^/book/[0-9]+/$") {
        set beresp.ttl = 5m;
        set beresp.do_gzip = true;
        unset beresp.http.Set-Cookie;
        unset beresp.http.Vary;
        set beresp.http.Cache-Control = "public, max-age=0";
        return (deliver);
    }

    # ── JSON API чтения: TTL = STOREFRONT_CATALOG_CACHE_TTL (300 с) ─────────
    # Ключ Varnish — URL с query-строкой: фильтры и страницы кэшируются
    # раздельно. Инвалидация — ban после публикации или ожидание TTL.
    # 300 с (решение 2026-12-22: API был медленным из-за seq-scan; после
    # частичного индекса book_visible_idx холодный ответ ~0.1 с, но TTL 5 мин
    # убирает лишние походы в Django и совпадает с STOREFRONT_CATALOG_CACHE_TTL).
    if (bereq.url ~ "^/api/(books|categories|authors|conditions)/") {
        set beresp.ttl = 300s;
        set beresp.do_gzip = true;
        unset beresp.http.Set-Cookie;
        unset beresp.http.Vary;
        # Django ставит no-cache — для браузера оставляем (ETag остаётся),
        # а встроенное правило Varnish из-за no-cache пометило бы объект
        # некэшируемым, поэтому return (deliver) обязателен
        set beresp.http.Cache-Control = "public, no-cache";
        return (deliver);
    }

    # ── Служебные файлы витрины ──────────────────────────────────────────────
    if (bereq.url ~ "^/(robots\.txt|sitemap\.xml)$") {
        set beresp.ttl = 5m;
        set beresp.do_gzip = true;
        unset beresp.http.Set-Cookie;
        unset beresp.http.Vary;
        return (deliver);
    }

    # ── Шрифты витрины (knigi/dist/fonts, отдаёт Django-view /fonts/<имя>) ───
    # Шрифт неизменяемый: имя файла содержит хеш содержимого, query срезан в
    # vcl_recv; woff2 уже сжат — do_gzip не включаем.
    if (bereq.url ~ "^/fonts/[^/]+\.woff2$") {
        set beresp.ttl = 30d;
        set beresp.do_gzip = false;
        unset beresp.http.Set-Cookie;
        unset beresp.http.Vary;
        set beresp.http.Cache-Control = "public, max-age=31536000, immutable";
        return (deliver);
    }
}

sub vcl_deliver {
    # Диагностика: HIT/MISS виден в curl -D -. После проверки можно убрать.
    if (obj.hits > 0) {
        set resp.http.X-Cache = "HIT";
    } else {
        set resp.http.X-Cache = "MISS";
    }
}
