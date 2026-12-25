"""Тесты образцов конфигурации деплоя ready: Varnish + nginx (`deploy/`).

Файлы в `deploy/` — образцы, которые человек применяет на сервере руками.
Ошибку в них не видит ни линтер, ни Django, поэтому здесь сверяются
инварианты, без которых Varnish либо не закэширует, либо сломает заказ:

* порты связаны между собой (фронт -> Varnish -> внутренний nginx -> сокет);
* правила pass закрывают админку, заказы/подписки и всё, кроме GET/HEAD;
* каждая ветка VCL с `set beresp.ttl` заканчивается `return (deliver)`: иначе
  встроенные правила Varnish увидят `no-cache` / `max-age=0` / `Set-Cookie`
  от Django и пометят объект некэшируемым;
* каждый маршрут `storefront/urls.py` классифицирован в VCL как «кэш» или «pass»;
* TTL кэша API в VCL совпадает с дефолтом `STOREFRONT_CATALOG_CACHE_TTL`.

Тесты статические: сеть, БД и сам Varnish не нужны. Запуск:
    venv/bin/python manage.py test admin_panel.tests_deploy_config
"""

import re
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

DEPLOY_DIR = Path(settings.BASE_DIR) / 'deploy'
VCL_FILE = DEPLOY_DIR / 'varnish-ready.vcl'
FRONT_NGINX = DEPLOY_DIR / 'nginx-ready-varnish.conf.example'
BACKEND_NGINX = DEPLOY_DIR / 'nginx-ready-backend.conf.example'
DIRECT_NGINX = DEPLOY_DIR / 'nginx-ready.conf.example'
GUIDE = DEPLOY_DIR / 'VARNISH.md'

# Порты и сокет, которые обязаны совпадать во всех четырёх файлах.
VARNISH_FRONT_PORT = 6081   # -a 127.0.0.1:6081 и proxy_pass фронтового nginx
VARNISH_ADMIN_PORT = 6082   # -T 127.0.0.1:6082 — varnishadm только с localhost
BACKEND_PORT = 8080         # listen внутреннего nginx и backend default в VCL
GUNICORN_SOCKET = 'unix:/home/semen/ready/ready.sock'


def read(path):
    """Текст образца; понятная ошибка, если файл пропал."""
    if not path.is_file():
        raise AssertionError(f'нет файла {path}')
    return path.read_text(encoding='utf-8')


def without_comments(text):
    """Текст без комментариев: проверяем код, а не упоминания в шапке."""
    return '\n'.join(line.split('#', 1)[0] for line in text.splitlines())


def brace_block(text, marker):
    """Блок `{ ... }` сразу после marker с учётом вложенных скобок."""
    start = text.index(marker) + len(marker)
    open_at = text.index('{', start)
    depth = 0
    for index in range(open_at, len(text)):
        if text[index] == '{':
            depth += 1
        elif text[index] == '}':
            depth -= 1
            if depth == 0:
                return text[open_at:index + 1]
    raise AssertionError(f'не закрыта скобка после {marker!r}')


def if_blocks(text):
    """Все блоки `if (...) { ... }` внутри text (по порядку)."""
    blocks = []
    position = 0
    while True:
        try:
            start = text.index('if (', position)
        except ValueError:
            return blocks
        marker = text[start:text.index('{', start)]
        blocks.append(brace_block(text, marker))
        position = start + len(marker)


def server_block(text, marker):
    """Блок `server { ... }` конфига nginx, содержащий marker."""
    at = text.index(marker)
    start = text.rindex('server {', 0, at)
    return brace_block(text[start:], 'server')


class VarnishVclTests(SimpleTestCase):
    """`deploy/varnish-ready.vcl`: версия, правила pass/hash, кэш и TTL."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.vcl = without_comments(read(VCL_FILE))

    def test_version_and_braces(self):
        self.assertIn('vcl 4.1;', self.vcl)
        # Незакрытая скобка = VCL не соберётся на сервере, ловим до деплоя.
        self.assertEqual(self.vcl.count('{'), self.vcl.count('}'))

    def test_backend_points_to_inner_nginx(self):
        backend = brace_block(self.vcl, 'backend default')
        self.assertIn('.host = "127.0.0.1";', backend)
        self.assertIn(f'.port = "{BACKEND_PORT}";', backend)

    def test_probe_declared_before_backend_and_has_host(self):
        probe = brace_block(read(VCL_FILE), 'probe ready_health')
        self.assertIn('GET /robots.txt HTTP/1.1', probe)
        # Канонический домен: он точно есть в ALLOWED_HOSTS прода
        self.assertIn('"Host: goraknig.ru"', probe)
        self.assertIn('.expected_response = 200;', probe)
        self.assertIn('.probe = ready_health;', brace_block(self.vcl, 'backend default'))
        # VCL не соберётся, если проба объявлена после использования.
        vcl = read(VCL_FILE)
        self.assertLess(vcl.index('probe ready_health'), vcl.index('backend default'))

    def test_recv_passes_private_and_mutating_requests(self):
        recv = brace_block(self.vcl, 'sub vcl_recv')
        markers = (
            'if (req.url ~ "^/(admin|shop)(/|$)")',
            'if (req.url ~ "^/api/(orders|subscribe)/")',
            'if (req.method != "GET" && req.method != "HEAD")',
            'if (req.http.Authorization || req.http.Cookie ~ "sessionid=")',
            'if (req.http.Cookie !~ "csrftoken=")',
        )
        for marker in markers:
            self.assertIn(marker, recv, f'в vcl_recv нет правила: {marker}')
            self.assertIn('return (pass);', brace_block(recv, marker), marker)

    def test_recv_hash_strips_cookies_but_keeps_accept_encoding(self):
        recv = brace_block(self.vcl, 'sub vcl_recv')
        self.assertIn('unset req.http.Cookie;', recv)
        # Accept-Encoding клиента не трогаем: по нему Varnish решает, отдать gzip
        self.assertNotIn('unset req.http.Accept-Encoding;', recv)
        self.assertIn('return (hash);', recv)
        # return (hash) должен идти после снятия кук, а не до.
        self.assertGreater(recv.index('return (hash);'), recv.index('unset req.http.Cookie;'))

    def test_backend_fetch_asks_no_gzip_only_for_do_gzip_branches(self):
        """Сжимает Varnish (do_gzip); у Django gzip не просим только в этих ветках."""
        fetch = brace_block(self.vcl, 'sub vcl_backend_fetch')
        # Условие занимает несколько строк, поэтому маркер без закрывающей скобки;
        # brace_block возвращает только тело `{ ... }`, а условия лежат в заголовке if.
        marker = 'if (!bereq.uncacheable'
        body = brace_block(fetch, marker)
        start = fetch.index(marker)
        statement = fetch[start:fetch.index(body) + len(body)]
        self.assertIn('unset bereq.http.Accept-Encoding;', body)
        # Ровно один unset, и он внутри if: безусловный отнял бы сжатие у pass
        self.assertEqual(fetch.count('unset bereq.http.Accept-Encoding;'), 1)
        back = brace_block(self.vcl, 'sub vcl_backend_response')
        for branch_marker in (
            'if (bereq.url == "/" || bereq.url == "/index.html")',
            'if (bereq.url ~ "^/book/[0-9]+/$")',
            'if (bereq.url ~ "^/api/(books|categories|authors|conditions)/")',
            'if (bereq.url ~ "^/(robots\\.txt|sitemap\\.xml)$")',
        ):
            # Каждая ветка с do_gzip должна иметь своё условие и в заголовке if
            branch = brace_block(back, branch_marker)
            self.assertIn('set beresp.do_gzip = true;', branch, branch_marker)
            condition = branch_marker[len('if ('):-1]
            self.assertIn(condition, statement, f'в условии vcl_backend_fetch нет: {condition}')

    def test_purge_only_from_localhost(self):
        recv = brace_block(self.vcl, 'sub vcl_recv')
        self.assertIn('acl purgers', self.vcl)
        purge = brace_block(recv, 'if (req.method == "PURGE")')
        # client.ip через фронтовой nginx всегда 127.0.0.1, поэтому нужен и X-Real-IP
        self.assertIn('client.ip !~ purgers', purge)
        self.assertIn('req.http.X-Real-IP != "127.0.0.1"', purge)
        self.assertIn('return (synth(405, "Method not allowed"));', purge)
        self.assertIn('return (purge);', purge)
        # BAN наружу не выведен: сброс кэша только через varnishadm
        self.assertNotIn('req.method == "BAN"', recv)

    def test_backend_response_caches_only_200(self):
        back = brace_block(self.vcl, 'sub vcl_backend_response')
        non_200 = brace_block(back, 'if (beresp.status != 200)')
        self.assertIn('set beresp.uncacheable = true;', non_200)
        self.assertIn('set beresp.ttl = 0s;', non_200)

    def test_pass_responses_are_not_stripped(self):
        """Set-Cookie снимаем только у кэшируемого: pass без cookie дал бы 403 CSRF."""
        back = brace_block(self.vcl, 'sub vcl_backend_response')
        guard = brace_block(back, 'if (bereq.uncacheable)')
        self.assertIn('return (deliver);', guard)
        # guard обязан идти раньше ветки страницы, иначе csrftoken не дойдёт
        self.assertLess(
            back.index('if (bereq.uncacheable)'),
            back.index('if (bereq.url == "/" || bereq.url == "/index.html")'),
        )

    def test_every_ttl_branch_ends_with_return_deliver(self):
        """Иначе встроенный vcl_backend_response отменит кэш из-за no-cache."""
        back = brace_block(self.vcl, 'sub vcl_backend_response')
        checked = 0
        for block in if_blocks(back):
            if 'set beresp.ttl' not in block:
                continue
            checked += 1
            inner = block[block.index('{') + 1:block.rindex('}')]
            code = [line.strip() for line in inner.splitlines()
                    if line.strip() and not line.strip().startswith('#')]
            self.assertTrue(code[-1].startswith('return (deliver);'), block)
        # В VCL шесть ветвей с ttl: не 200, страница, страница книги, API,
        # служебные файлы, шрифты.
        self.assertGreaterEqual(checked, 6)

    def test_book_page_branch_cached_with_gzip(self):
        """Страницы книг `/book/<id>/`: кэш 5 минут, gzip, без cookie и Vary."""
        back = brace_block(self.vcl, 'sub vcl_backend_response')
        branch = brace_block(back, 'if (bereq.url ~ "^/book/[0-9]+/$")')
        self.assertIn('set beresp.ttl = 5m;', branch)
        self.assertIn('set beresp.do_gzip = true;', branch)
        self.assertIn('unset beresp.http.Set-Cookie;', branch)
        self.assertIn('unset beresp.http.Vary;', branch)
        self.assertIn('public, max-age=0', branch)
        # В vcl_recv страницы книг не отправляем в pass — они кэшируются
        recv = brace_block(self.vcl, 'sub vcl_recv')
        self.assertNotIn('/book/', recv)

    def test_page_branch_strips_cookie_and_vary(self):
        back = brace_block(self.vcl, 'sub vcl_backend_response')
        page = brace_block(back, 'if (bereq.url == "/" || bereq.url == "/index.html")')
        self.assertIn('set beresp.do_gzip = true;', page)
        self.assertIn('unset beresp.http.Set-Cookie;', page)
        self.assertIn('unset beresp.http.Vary;', page)

    def test_fonts_branch_is_cached_long_without_gzip(self):
        """Шрифты витрины: долгий кэш, без gzip (woff2 уже сжат), без cookie."""
        back = brace_block(self.vcl, 'sub vcl_backend_response')
        fonts = brace_block(back, 'if (bereq.url ~ "^/fonts/[^/]+\\.woff2$")')
        self.assertIn('set beresp.ttl = 30d;', fonts)
        self.assertIn('set beresp.do_gzip = false;', fonts)
        self.assertNotIn('set beresp.do_gzip = true;', fonts)
        self.assertIn('unset beresp.http.Set-Cookie;', fonts)
        self.assertIn('unset beresp.http.Vary;', fonts)
        self.assertIn('public, max-age=31536000, immutable', fonts)
        # В vcl_recv шрифты не pass: query срезается из ключа кэша (версия —
        # в имени файла), иначе случайный query плодил бы объекты на 30 дней.
        recv = brace_block(self.vcl, 'sub vcl_recv')
        normalize = brace_block(recv, 'if (req.url ~ "^/fonts/[^/]+\\.woff2(\\?|$)")')
        self.assertIn('set req.url = regsub(req.url, "\\?.*$", "");', normalize)
        self.assertNotIn('return (pass);', normalize, 'шрифты не должны уходить мимо кэша')
        # Срез query должен идти до return (hash), иначе ключ возьмёт старый URL
        self.assertLess(recv.index(normalize), recv.index('return (hash);'))

    def test_api_branch_ttl_matches_django_default(self):
        back = brace_block(self.vcl, 'sub vcl_backend_response')
        api = brace_block(back, 'if (bereq.url ~ "^/api/(books|categories|authors|conditions)/")')
        self.assertIn('set beresp.do_gzip = true;', api)
        self.assertIn('unset beresp.http.Set-Cookie;', api)
        self.assertIn('unset beresp.http.Vary;', api)
        vcl_ttl = int(re.search(r'set beresp\.ttl = (\d+)s;', api).group(1))
        # Имя настройки — в комментарии VCL, чтобы правку было с чем сверять.
        self.assertIn('STOREFRONT_CATALOG_CACHE_TTL', read(VCL_FILE))
        settings_source = (Path(settings.BASE_DIR) / 'shop_admin' / 'settings.py').read_text(
            encoding='utf-8'
        )
        match = re.search(r"STOREFRONT_CATALOG_CACHE_TTL', default=(\d+)", settings_source)
        self.assertIsNotNone(match, 'в settings.py не найден дефолт STOREFRONT_CATALOG_CACHE_TTL')
        self.assertEqual(
            vcl_ttl, int(match.group(1)),
            'TTL API в VCL разошёлся с дефолтом STOREFRONT_CATALOG_CACHE_TTL',
        )

    def test_every_storefront_route_is_classified(self):
        """Новый маршрут API без решения «кэш или pass» уронит этот тест."""
        from storefront import urls as storefront_urls

        recv = brace_block(self.vcl, 'sub vcl_recv')
        back = brace_block(self.vcl, 'sub vcl_backend_response')
        # Регулярки берём из самого VCL, а не переписываем руками.
        cached = re.findall(r'if \(bereq\.url ~ "(\^/api/[^"]+)"\)', back)
        passed = re.findall(r'if \(req\.url ~ "(\^/api/[^"]+)"\)', recv)
        self.assertTrue(cached, 'в VCL нет ни одного кэшируемого маршрута API')
        self.assertTrue(passed, 'в VCL нет ни одного pass-маршрута API')

        routes = [str(pattern.pattern) for pattern in storefront_urls.urlpatterns]
        self.assertTrue(routes, 'не удалось прочитать маршруты storefront')
        for route in routes:
            url = '/api/' + route.replace('<int:pk>', '1')
            must_pass = route.startswith(('orders/', 'subscribe/'))
            pattern = re.compile('|'.join(passed if must_pass else cached))
            self.assertTrue(
                pattern.search(url),
                f'{url} не классифицирован в deploy/varnish-ready.vcl как pass/cache',
            )

    def test_deliver_marks_hit_and_miss(self):
        deliver = brace_block(self.vcl, 'sub vcl_deliver')
        self.assertIn('obj.hits > 0', deliver)
        self.assertIn('X-Cache', deliver)


class NginxSamplesTests(SimpleTestCase):
    """`deploy/nginx-ready-*.conf.example`: порты, сокет, TLS, разделение путей."""

    def test_backend_nginx_is_loopback_only(self):
        conf = without_comments(read(BACKEND_NGINX))
        self.assertIn(f'listen 127.0.0.1:{BACKEND_PORT};', conf)
        self.assertIn(f'proxy_pass http://{GUNICORN_SOCKET};', conf)
        # Проксируется в ту же схему gunicorn, что на проде.
        self.assertIn('proxy_set_header Host $host;', conf)
        self.assertIn('proxy_set_header X-Forwarded-Proto $http_x_forwarded_proto;', conf)
        self.assertIn('client_max_body_size 12m;', conf)
        # Внутренний блок не терминирует TLS и не слушает наружу.
        self.assertNotIn('listen 443', conf)
        self.assertNotIn('0.0.0.0', conf)
        self.assertNotIn('ssl_certificate', conf)

    def test_front_nginx_proxies_everything_to_varnish(self):
        conf = without_comments(read(FRONT_NGINX))
        self.assertIn(f'proxy_pass http://127.0.0.1:{VARNISH_FRONT_PORT};', conf)
        self.assertIn('proxy_set_header X-Forwarded-Proto https;', conf)
        # Статику и медиа отдаёт сам nginx — мимо Varnish.
        self.assertIn('location /static/', conf)
        self.assertIn('location /media/', conf)
        self.assertIn('alias /home/semen/ready/staticfiles/;', conf)
        self.assertIn('alias /home/semen/ready/media/;', conf)
        # Ни сокета gunicorn, ни отдельных проксирований — всё решает VCL.
        self.assertNotIn('proxy_pass http://unix:', conf)
        for path in ('/api/', '/admin/', '/shop/'):
            self.assertNotIn(f'location {path}', conf)
        # Служебные методы Varnish снаружи не пропускаем (client.ip у Varnish — 127.0.0.1)
        methods = brace_block(conf, 'if ($request_method !~ ^(GET|HEAD|POST)$)')
        self.assertIn('return 405;', methods)
        # Фильтр стоит на уровне server и до location — покрывает все пути
        self.assertLess(conf.index('if ($request_method'), conf.index('location /static/'))
        # Канонический домен — как в фактах прода (README §15, DOMAIN с 2026-12-19)
        self.assertIn('server_name goraknig.ru;', conf)

    def test_front_nginx_keeps_tls(self):
        conf = without_comments(read(FRONT_NGINX))
        self.assertIn('listen 443 ssl http2;', conf)
        self.assertIn('return 301 https://goraknig.ru$request_uri;', conf)
        self.assertIn('ssl_certificate /etc/letsencrypt/live/', conf)

    def test_direct_sample_points_to_varnish_variant(self):
        direct = read(DIRECT_NGINX)
        self.assertIn('varnish-ready.vcl', direct)
        self.assertIn('VARNISH.md', direct)

    def test_direct_sample_proxies_book_page_to_django(self):
        """Прямой образец без Varnish: /book/<id>/ уходит в Django, а не в 404."""
        conf = without_comments(read(DIRECT_NGINX))
        block = brace_block(conf, 'location /book/')
        self.assertIn(f'proxy_pass http://{GUNICORN_SOCKET};', block)
        self.assertIn('proxy_set_header Host $host;', block)


class NginxHttp2Tests(SimpleTestCase):
    """HTTP/2 только на клиентском TLS-плече; внутренние плечи не меняются."""

    def _https_listens(self, conf):
        """Все строки `listen` с портом 443 (IPv4 и IPv6) из конфига без комментариев."""
        return [
            line.strip() for line in conf.splitlines()
            if line.strip().startswith('listen ') and '443' in line
        ]

    def _assert_all_https_listens_http2(self, conf):
        """Каждый TLS-listen должен включать http2; иначе часть имён останется без h2."""
        lines = self._https_listens(conf)
        self.assertEqual(
            len(lines), 6,
            f'ожидали 6 TLS-listen (IPv4+IPv6 в трёх блоках), получили: {lines}',
        )
        for line in lines:
            self.assertIn('http2', line)

    def test_both_samples_have_http2_on_every_https_listen(self):
        """Оба образца nginx включают HTTP/2 во всех 443-блоках, а не в одном."""
        for path in (FRONT_NGINX, DIRECT_NGINX):
            self._assert_all_https_listens_http2(without_comments(read(path)))

    def test_mutation_without_http2_is_caught(self):
        """Мутация: убрали http2 из одного listen → проверка обязана упасть."""
        conf = without_comments(read(FRONT_NGINX))
        lines = conf.splitlines()
        index = next(
            i for i, line in enumerate(lines)
            if line.strip().startswith('listen ') and '443' in line
        )
        lines[index] = lines[index].replace(' http2', '')
        with self.assertRaises(AssertionError):
            self._assert_all_https_listens_http2('\n'.join(lines))

    def test_http_port_80_has_no_http2(self):
        """HTTP/2 не включаем на порту 80: h2 работает только по TLS/ALPN."""
        for path in (FRONT_NGINX, DIRECT_NGINX):
            conf = without_comments(read(path))
            # Именно listen на 80 (IPv4 или IPv6), а не любые не-443 listen.
            port_80 = [
                line.strip() for line in conf.splitlines()
                if re.match(r'^listen\s+(?:\[::\]:)?80(?:\s|;)', line.strip())
            ]
            self.assertGreaterEqual(
                len(port_80), 3,
                f'{path.name}: не найдены listen-строки порта 80',
            )
            for line in port_80:
                self.assertNotIn('http2', line)

    def test_inner_nginx_has_no_http2_and_no_proxy_http_version(self):
        """Внутренний nginx :8080 остаётся HTTP/1.0 к gunicorn: h2 вверх не нужен."""
        conf = without_comments(read(BACKEND_NGINX))
        self.assertNotIn('http2', conf)
        self.assertNotIn('proxy_http_version', conf)


class FrontNginxDomainTests(SimpleTestCase):
    """`deploy/nginx-ready-varnish.conf.example`: домен как в main-образце (goraknig.ru)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.conf = without_comments(read(FRONT_NGINX))

    def test_canonical_domain_and_cert(self):
        self.assertIn('server_name goraknig.ru;', self.conf)
        self.assertIn('server_name www.goraknig.ru;', self.conf)
        self.assertIn('server_name v3144166.hosted-by-vdsina.ru;', self.conf)
        # Один сертификат на три имени, cert-name от старого адреса
        self.assertIn(
            '/etc/letsencrypt/live/v3144166.hosted-by-vdsina.ru/fullchain.pem', self.conf
        )
        self.assertIn(
            '/etc/letsencrypt/live/v3144166.hosted-by-vdsina.ru/privkey.pem', self.conf
        )
        self.assertNotIn('example.com', self.conf)

    def test_redirects_www_old_host_and_ip(self):
        """www, старый хост и заход по IP — 301 на https://goraknig.ru."""
        self.assertGreaterEqual(
            self.conf.count('return 301 https://goraknig.ru$request_uri;'), 4
        )
        # Ловушка default-сервера для обращений по IP
        self.assertIn('server_name 178.20.41.120 _;', self.conf)
        # Редирект домена внутри location — иначе certbot не вставит acme-challenge
        self.assertIn(
            'location / {\n'
            '        return 301 https://goraknig.ru$request_uri;\n'
            '    }',
            self.conf,
        )

    def test_proxy_to_varnish_only_in_canonical_https_block(self):
        block = server_block(self.conf, 'server_name goraknig.ru;')
        self.assertIn('listen 443 ssl http2;', block)
        self.assertIn('proxy_pass http://127.0.0.1:6081;', block)
        # nginx не умеет h2 в upstream: к Varnish остаётся HTTP/1.1
        self.assertIn('proxy_http_version 1.1;', block)
        # Фильтр методов — на уровне server, до location
        self.assertIn('if ($request_method !~ ^(GET|HEAD|POST)$)', block)
        self.assertLess(block.index('if ($request_method'), block.index('location /static/'))
        # В редиректных блоках (www, старый хост, HTTP) проксирования нет
        self.assertEqual(self.conf.count('proxy_pass '), 1)

    def test_old_short_urls_still_handled_by_nginx(self):
        """Редиректы старых версий и запрет архива остаются в nginx, а не в VCL."""
        block = server_block(self.conf, 'server_name goraknig.ru;')
        self.assertIn('location = /desktop.html', block)
        self.assertIn('location = /mobile.html', block)
        self.assertIn('location = /gory-knig-site.zip', block)
        self.assertIn('return 301 /;', block)
        self.assertIn('return 404;', block)


class GuideConsistencyTests(SimpleTestCase):
    """`deploy/VARNISH.md`: порты как в конфигах, есть откат и инвалидация."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.guide = read(GUIDE)

    def test_guide_ports_match_configs(self):
        # Запуск Varnish: -a 127.0.0.1:6081 -T 127.0.0.1:6082
        self.assertIn(f'-a 127.0.0.1:{VARNISH_FRONT_PORT}', self.guide)
        self.assertIn(f'-T 127.0.0.1:{VARNISH_ADMIN_PORT}', self.guide)
        # Связка портов внутреннего nginx и backend default в VCL.
        self.assertIn(f'.port = "{BACKEND_PORT}"', self.guide)
        self.assertIn(f'listen 127.0.0.1:{BACKEND_PORT}', self.guide)
        self.assertIn(f'proxy_pass http://127.0.0.1:{VARNISH_FRONT_PORT};', self.guide)
        # Потолок кэша должен помещаться в 961 МБ RAM сервера.
        self.assertIn('-s malloc,64m', self.guide)

    def test_guide_nginx_snippet_has_method_filter(self):
        """Проверяем именно сниппет шага 6, а не упоминание строки в прозе."""
        start = self.guide.index('### Шаг 6')
        fence = self.guide.index('```nginx', start) + len('```nginx')
        snippet = self.guide[fence:self.guide.index('```', fence)]
        self.assertIn('if ($request_method !~ ^(GET|HEAD|POST)$)', snippet)
        self.assertIn('return 405;', snippet)
        self.assertIn('proxy_pass http://127.0.0.1:6081;', snippet)

    def test_guide_has_invalidation_and_rollback(self):
        self.assertIn('varnishadm', self.guide)
        self.assertIn('ban req.url', self.guide)
        self.assertIn('Откат', self.guide)
        # Откат возвращает прежний proxy_pass в сокет gunicorn.
        self.assertIn(f'proxy_pass http://{GUNICORN_SOCKET};', self.guide)
        self.assertIn('systemctl disable --now varnish', self.guide)

    def test_guide_dropin_keeps_ubuntu_unit_flags(self):
        """Ubuntu 24.04 (varnish 7.1.1): юнит с -F/-j/-S, секрет нужен и varnishadm."""
        # без -F сервис при Type=simple не живёт; -j и -S — из юнита пакета
        start = self.guide.index('### Шаг 5')
        fence = self.guide.index('```bash', start) + len('```bash')
        snippet = self.guide[fence:self.guide.index('```', fence)]
        args = [ln.strip().rstrip('\\').strip() for ln in snippet.splitlines()]
        for flag in ('-F', '-j unix,user=vcache', '-S /etc/varnish/secret'):
            self.assertIn(flag, args)
        self.assertIn(f'-a 127.0.0.1:{VARNISH_FRONT_PORT}', args)
        # varnishadm без секрета отвечает Authentication required (проверено на 7.1)
        self.assertIn('varnishadm -S /etc/varnish/secret', self.guide)
        self.assertNotIn('varnishadm -T', self.guide)

    def test_domain_spelling_is_consistent(self):
        """Канонический домен — goraknig.ru; старый vdsina только в 301/сертификатах/ssh."""
        # ssh-адрес сервера остался техническим (README §15.1)
        self.assertIn('semen@v3144166.hosted-by-vdsina.ru', self.guide)
        # В проверках после переключения — канонический домен
        self.assertIn('H=https://goraknig.ru', self.guide)
        # Проба VCL ходит по каноническому домену
        self.assertIn('"Host: goraknig.ru"', read(VCL_FILE))
        for text in (self.guide, read(VCL_FILE), read(FRONT_NGINX)):
            self.assertNotIn('hosted-vdsina.ru', text)
        # Старый хост остаётся в путях сертификата и 301
        self.assertIn('v3144166.hosted-by-vdsina.ru', read(FRONT_NGINX))

    def test_samples_have_no_secrets(self):
        for path in (VCL_FILE, FRONT_NGINX, BACKEND_NGINX, GUIDE):
            text = read(path)
            for forbidden in ('SECRET_KEY', 'YC_S3_SECRET_KEY', 'DB_PASSWORD', 'backup_env'):
                self.assertNotIn(forbidden, text, f'{path.name}: похоже на секрет')
