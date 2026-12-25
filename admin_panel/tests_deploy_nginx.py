"""Тесты образца nginx для деплоя ready: `deploy/nginx-ready.conf.example`.

Файл в `deploy/` — образец, который человек применяет на сервере руками.
Ошибку в нём не видит ни линтер, ни Django, поэтому здесь сверяются
инварианты домена (с 2026-12-19 канонический домен — goraknig.ru):

* основной HTTPS-блок обслуживает только goraknig.ru;
* www.goraknig.ru, старый v3144166.hosted-by-vdsina.ru и заход по IP
  отдают 301 на https://goraknig.ru (иначе поисковики видят дубли сайта);
* редирект старого хоста лежит внутри `location /`, а не на уровне server:
  иначе certbot при автопродлении не вставит свой location проверки
  /.well-known/acme-challenge/ и renew упадёт;
* сертификат один на три имени, cert-name остался от старого адреса.

Тесты статические: сеть, БД и nginx не нужны. Запуск:
    venv/bin/python FFFFAILSSSS/manage.py test admin_panel.tests_deploy_nginx
"""

from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

DIRECT_NGINX = Path(settings.BASE_DIR) / 'deploy' / 'nginx-ready.conf.example'


def brace_block(text, marker):
    """Блок `{ ... }` после marker с учётом вложенных скобок (types { ... })."""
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


class DirectNginxSampleTests(SimpleTestCase):
    """`deploy/nginx-ready.conf.example`: канонический домен и 301 старых адресов."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if not DIRECT_NGINX.is_file():
            raise AssertionError(f'нет файла {DIRECT_NGINX}')
        cls.conf = DIRECT_NGINX.read_text(encoding='utf-8')

    def test_canonical_domain(self):
        """Канонический домен — goraknig.ru (с 2026-12-19), заглушек example.com нет."""
        # Основной блок — только канонический домен; www и старый адрес отдельными блоками
        self.assertIn('server_name goraknig.ru;', self.conf)
        self.assertIn('server_name www.goraknig.ru;', self.conf)
        self.assertIn('server_name v3144166.hosted-by-vdsina.ru;', self.conf)
        # Сертификат один на три имени: cert-name остался от старого адреса
        self.assertIn(
            '/etc/letsencrypt/live/v3144166.hosted-by-vdsina.ru/fullchain.pem', self.conf
        )
        self.assertNotIn('example.com', self.conf)

    def test_fonts_location_has_year_cache(self):
        """Шрифты витрины в варианте без Varnish: отдельный location с годовым кэшем."""
        self.assertIn('location /fonts/ {', self.conf)
        start = self.conf.index('location /fonts/ {')
        block = brace_block(self.conf, 'location /fonts/')
        self.assertIn('add_header Cache-Control "public, max-age=31536000, immutable";', block)
        self.assertIn('types { font/woff2 woff2; }', block)
        self.assertNotIn('expires 1y;', block, 'expires дал бы второй заголовок Cache-Control')
        # Блок шрифтов — в HTTPS-сервере канонического домена, а не в редиректе
        https_at = self.conf.index('listen 443 ssl;')
        main_at = self.conf.index('server_name goraknig.ru;', https_at)
        www_at = self.conf.index('server_name www.goraknig.ru;', main_at)
        self.assertLess(https_at, start)
        self.assertGreater(start, main_at)
        self.assertLess(start, www_at)

    def test_redirects_www_old_host_and_ip(self):
        """www, старый технический адрес и заход по IP — 301 на https://goraknig.ru."""
        # 5 редиректов: ловушка по IP, HTTP для goraknig/www, HTTP старого хоста,
        # HTTPS www и HTTPS старого хоста.
        self.assertGreaterEqual(
            self.conf.count('return 301 https://goraknig.ru$request_uri;'), 4
        )
        # Редирект лежит внутри location /, а не на уровне server: иначе certbot
        # при автопродлении не вставит свой location проверки acme-challenge.
        redirect_in_location = (
            'location / {\n'
            '        return 301 https://goraknig.ru$request_uri;\n'
            '    }'
        )
        self.assertIn(redirect_in_location, self.conf)
