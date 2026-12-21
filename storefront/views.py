"""
Отдача страниц витрины «Горы книг» и служебных файлов.

Страницы лежат в ``knigi/dist`` (собранные автономные HTML: CSS, JS и шрифты
встроены внутрь). На проде их отдаёт nginx (``deploy/nginx-ready.conf.example``),
а этот view нужен для локальной разработки и как запасной путь.

Кэширование (слой 1): ответ получает ``ETag`` (время правки + размер файла)
и ``Last-Modified``, поэтому повторный заход отдаёт пустой 304 вместо 480 КБ.
После пересборки ``dist`` меняется ``mtime`` — ETag другой, браузер забирает
свежую страницу даже при ``SHOWCASE_MAX_AGE > 0``.
"""

from pathlib import Path

from django.conf import settings
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import redirect
from django.utils.cache import get_conditional_response, patch_cache_control
from django.utils.http import http_date
from django.views.decorators.csrf import ensure_csrf_cookie

# Одна адаптивная страница витрины вместо прежних двух версий
PAGES = ('index.html',)


def _dist_dir():
    return Path(getattr(settings, 'SHOWCASE_DIST_DIR', Path(settings.BASE_DIR) / 'knigi' / 'dist'))


def _page_etag(stat):
    """Слабый ETag: gzip меняет байты, но не содержимое страницы."""
    return 'W/"%x-%x"' % (stat.st_mtime_ns, stat.st_size)


@ensure_csrf_cookie
def showcase(request, page='index.html'):
    """Отдаёт собранную страницу витрины. csrf-cookie нужен для POST /api/orders/."""
    if page not in PAGES:
        raise Http404('Страница витрины не найдена')
    path = _dist_dir() / page
    if not path.is_file():
        raise Http404(
            'Витрина не собрана: нет файла ' + str(path) + '. Запустите `node scripts/build-site.js` в knigi/.'
        )

    stat = path.stat()
    etag = _page_etag(stat)
    # Django сравнивает с If-Modified-Since как с таймстампом (секунды)
    last_modified = int(stat.st_mtime)

    response = get_conditional_response(request, etag=etag, last_modified=last_modified)
    if response is None:
        response = FileResponse(path.open('rb'), content_type='text/html; charset=utf-8')
    response['ETag'] = etag
    response['Last-Modified'] = http_date(stat.st_mtime)

    max_age = getattr(settings, 'SHOWCASE_MAX_AGE', 0)
    # public: страницы витрины одинаковы для всех; 0 — каждый раз переспросить
    # сервер, но при совпадении ETag браузер получает 304 без тела.
    patch_cache_control(response, public=True, max_age=max_age)
    return response


def showcase_legacy(request, page=''):
    """Старые адреса двух версий (desktop.html, mobile.html): 301 на единую витрину."""
    return redirect('/', permanent=True)


def robots_txt(request):
    """robots.txt: закрываем админку и API, карту сайта указываем явно."""
    lines = [
        'User-agent: *',
        'Disallow: /admin/',
        'Disallow: /shop/',
        'Disallow: /api/',
        'Allow: /',
        '',
        'Sitemap: ' + request.build_absolute_uri('/sitemap.xml'),
        '',
    ]
    return HttpResponse('\n'.join(lines), content_type='text/plain; charset=utf-8')


def sitemap_xml(request):
    """Карта сайта: витрина одностраничная (адаптивная), поэтому один адрес."""
    urls = ['/']
    body = ''.join(
        '  <url><loc>' + request.build_absolute_uri(path) + '</loc></url>\n' for path in urls
    )
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + body +
        '</urlset>\n'
    )
    return HttpResponse(xml, content_type='application/xml; charset=utf-8')


# Файл подтверждения Яндекс.Вебмастера: лежит в корне проекта (рядом с manage.py).
# nginx с диска отдаёт только /, /index.html, /static/ и /media/, поэтому
# корневой файл доступен только через этот маршрут (и в схеме с Varnish — pass).
YANDEX_VERIFICATION_FILE = 'yandex_014a40fa5f742a07.html'


def yandex_verification(request):
    """Отдаёт файл подтверждения Яндекс.Вебмастера как есть."""
    path = Path(settings.BASE_DIR) / YANDEX_VERIFICATION_FILE
    if not path.is_file():
        raise Http404('Нет файла подтверждения ' + YANDEX_VERIFICATION_FILE)
    return HttpResponse(path.read_bytes(), content_type='text/html; charset=utf-8')
