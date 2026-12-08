"""
Отдача страниц витрины «Горы книг» и служебных файлов.

Страницы лежат в ``knigi/dist`` (собранные автономные HTML: CSS, JS и шрифты
встроены внутрь). На проде их отдаёт nginx (``deploy/nginx-ready.conf.example``),
а этот view нужен для локальной разработки и как запасной путь.
"""

from pathlib import Path

from django.conf import settings
from django.http import FileResponse, Http404, HttpResponse
from django.utils.cache import patch_cache_control
from django.views.decorators.csrf import ensure_csrf_cookie

PAGES = ('index.html', 'desktop.html', 'mobile.html')


def _dist_dir():
    return Path(getattr(settings, 'SHOWCASE_DIST_DIR', Path(settings.BASE_DIR) / 'knigi' / 'dist'))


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

    response = FileResponse(path.open('rb'), content_type='text/html; charset=utf-8')
    max_age = getattr(settings, 'SHOWCASE_MAX_AGE', 0)
    patch_cache_control(response, public=max_age > 0, max_age=max_age)
    return response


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
    """Карта сайта: витрина одностраничная, поэтому три адреса."""
    urls = ['/', '/desktop.html', '/mobile.html']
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
