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
    venv/bin/python manage.py test admin_panel.tests_deploy_nginx
"""

from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

DIRECT_NGINX = Path(settings.BASE_DIR) / 'deploy' / 'nginx-ready.conf.example'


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
