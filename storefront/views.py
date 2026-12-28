"""
Отдача страниц витрины «Горы книг» и служебных файлов.

Страницы лежат в ``knigi/dist`` (собранные HTML: CSS и JS встроены внутрь).
Шрифты сборка кладёт отдельными файлами в ``knigi/dist/fonts`` с хешем
содержимого в имени (``fonts/<имя>.<хеш>.woff2``): их отдаёт ``showcase_font``
с годовым immutable-кэшем. На проде dist отдаёт Django через Varnish
(``deploy/varnish-ready.vcl``), а этот view нужен и для локальной разработки.

Кэширование (слой 1): ответ получает ``ETag`` (время правки + размер файла)
и ``Last-Modified``, поэтому повторный заход отдаёт пустой 304 вместо страницы
целиком. После пересборки ``dist`` меняется ``mtime`` — ETag другой, браузер
забирает свежую страницу даже при ``SHOWCASE_MAX_AGE > 0``.
"""

import json
import re
from pathlib import Path

from django.conf import settings
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import redirect, render
from django.utils.cache import get_conditional_response, patch_cache_control
from django.utils.http import http_date
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_safe

from .api import catalog_books, recommendations_payload
from .serializers import book_to_dict

# Одна адаптивная страница витрины вместо прежних двух версий
PAGES = ('index.html',)

# Шрифт витрины: только простое имя *.woff2 (без слэшей и ведущей точки),
# иначе view стал бы дыркой для чтения чужих файлов через ../ .
# \Z, а не $: $ в Python-регулярках матчит и перед завершающим \n.
FONT_NAME_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]*\.woff2\Z')
# Год: имя файла содержит хеш содержимого, файл под тем же URL не меняется
FONT_MAX_AGE = 31536000


def _dist_dir():
    return Path(getattr(settings, 'SHOWCASE_DIST_DIR', Path(settings.BASE_DIR) / 'knigi' / 'dist'))


def _fonts_dir():
    return _dist_dir() / 'fonts'


def _file_etag(stat):
    """Слабый ETag: gzip меняет байты, но не содержимое файла."""
    return 'W/"%x-%x"' % (stat.st_mtime_ns, stat.st_size)


@require_safe
def showcase_font(request, name):
    """Отдаёт шрифт витрины из knigi/dist/fonts с годовым immutable-кэшем.

    Ссылка в HTML — ``fonts/<имя>.<хеш>.woff2``: при обновлении шрифта меняется
    имя файла, новый URL получает новый объект, старый живёт в кеше до года.
    Varnish срезает из ключа кэша любой query (``regsub`` в ``vcl_recv``) —
    версия живёт в имени, поэтому ban после обновления шрифта не нужен.
    """
    if not FONT_NAME_RE.match(name or ''):
        raise Http404('Шрифт витрины не найден')
    path = _fonts_dir() / name
    if not path.is_file():
        raise Http404('Шрифт витрины не найден: ' + name)

    stat = path.stat()
    etag = _file_etag(stat)
    response = get_conditional_response(request, etag=etag, last_modified=int(stat.st_mtime))
    if response is None:
        response = FileResponse(path.open('rb'), content_type='font/woff2')
    response['ETag'] = etag
    response['Last-Modified'] = http_date(stat.st_mtime)
    response['Cache-Control'] = 'public, max-age=%d, immutable' % FONT_MAX_AGE
    return response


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
    etag = _file_etag(stat)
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


# Ограничение формата sitemap: не больше 50 000 адресов в одном файле карты
SITEMAP_MAX_URLS = 50000


def sitemap_xml(request):
    """Карта сайта: витрина `/` и по одному адресу на каждую книгу каталога.

    В карту попадают книги каталога (``catalog_books``: на витрине и с ценой).
    Проданная книга (``stock=0``) остаётся в карте: её страница отдаёт 200
    с плашкой «Продано». Сняли книгу с витрины или убрали цену — её адрес
    из карты исчезает сам, руками ничего править не нужно.
    """
    urls = [(request.build_absolute_uri('/'), '')]
    # select_related(None): категория для карты не нужна, лишний join ни к чему.
    # Срез — потолок формата sitemap; главная ссылка занимает один адрес.
    rows = (
        catalog_books().select_related(None).order_by('id')
        .values_list('id', 'updated_at')[:SITEMAP_MAX_URLS - 1]
    )
    for book_id, updated_at in rows:
        # lastmod — только дата: так короче и достаточно для поисковиков
        lastmod = updated_at.date().isoformat() if updated_at else ''
        urls.append((request.build_absolute_uri('/book/%d/' % book_id), lastmod))
    body = ''.join(
        '  <url><loc>' + loc + '</loc>' +
        ('<lastmod>' + lastmod + '</lastmod>' if lastmod else '') +
        '</url>\n'
        for loc, lastmod in urls
    )
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + body +
        '</urlset>\n'
    )
    return HttpResponse(xml, content_type='application/xml; charset=utf-8')


# ── Страница книги /book/<id>/ ───────────────────────────────────────────────


def _price_text(value):
    """Цена для страницы книги: 42000 → «42 000 ₽», 1500.5 → «1 500,50 ₽».

    Копейки не теряем: у книги в БД Decimal(10, 2), и округлять цену на
    странице нельзя — иначе она разойдётся с JSON-LD и с суммой в корзине.
    """
    if not value:
        return ''
    number = float(value)
    if number == int(number):
        return '{:,}'.format(int(number)).replace(',', ' ') + ' ₽'
    return '{:,.2f}'.format(number).replace(',', ' ').replace('.', ',') + ' ₽'


def _page_title(card):
    """Заголовок вкладки и <h1> для поисковика: «Название — Автор | Горы книг»."""
    title = card['title']
    if card['author']:
        title = title + ' — ' + card['author']
    return title + ' | Горы книг'


def _meta_description(card):
    """Описание для <meta name="description">: одна строка не длиннее 160 знаков."""
    text = ' '.join(str(card.get('desc') or '').split())
    if not text:
        # Описания в админке нет — собираем из характеристик, чтобы тег был не пустым
        parts = [card['title']]
        if card['author']:
            parts.append(card['author'])
        if card['condition']:
            parts.append('сохранность: ' + card['condition'])
        if card['price']:
            parts.append('цена ' + _price_text(card['price']))
        text = ', '.join(parts)
    if len(text) > 160:
        text = text[:157].rstrip() + '…'
    return text


def _book_json_ld(card, canonical, photos, item_condition):
    """Микроразметка schema.org Book + Offer: цена, наличие, ISBN, фото.

    ``item_condition`` — ``UsedCondition`` для букинистики и second-hand,
    ``NewCondition`` для новых изданий (см. constants.BOOK_TYPE).

    Возвращает готовый JSON-текст. Символы ``<``, ``>``, ``&`` экранируем
    как ``\\u003c`` и т.д.: JSON остаётся валидным, а название книги с текстом
    ``</script>`` или ``<!--`` не ломает разметку страницы.
    """
    data = {
        '@context': 'https://schema.org',
        '@type': 'Book',
        'name': card['title'],
        'url': canonical,
    }
    if card['author']:
        data['author'] = {'@type': 'Person', 'name': card['author']}
    if card['publisher']:
        data['publisher'] = {'@type': 'Organization', 'name': card['publisher']}
    if card['year']:
        data['datePublished'] = str(card['year'])
    if card['pages']:
        data['numberOfPages'] = card['pages']
    if card['isbn']:
        data['isbn'] = card['isbn']
    if card['genre_label']:
        data['genre'] = card['genre_label']
    if photos:
        data['image'] = photos
    desc = ' '.join(str(card.get('desc') or '').split())
    if desc:
        data['description'] = desc
    if card['price']:
        data['offers'] = {
            '@type': 'Offer',
            'price': str(card['price']),
            'priceCurrency': 'RUB',
            # Проданная книга (stock=0) остаётся на витрине: для поисковика
            # это Offer с availability SoldOut, а не пропавшая страница
            'availability': 'https://schema.org/InStock' if card['stock'] else 'https://schema.org/SoldOut',
            'itemCondition': item_condition,
            'url': canonical,
        }
    text = json.dumps(data, ensure_ascii=False)
    return text.replace('<', '\\u003c').replace('>', '\\u003e').replace('&', '\\u0026')


@require_safe
def book_page(request, pk):
    """Страница книги ``/book/<pk>/`` — обычный HTML, который читает поисковик.

    Своего файла у книги нет: страница собирается из БД на каждый запрос и
    кэшируется Varnish (см. deploy/varnish-ready.vcl). Поэтому «добавил книгу
    в админке → страница сразу есть», а правила видимости те же, что у
    каталога (``catalog_books``): сняли с витрины или нет цены — 404, как и
    у ``/api/books/<pk>/``. Проданная книга (``stock=0``) отдаёт 200 с
    плашкой «Продано» и ``SoldOut`` в JSON-LD.
    """
    book = catalog_books().filter(pk=pk).first()
    if book is None:
        raise Http404('Книга не найдена')
    card = book_to_dict(book, detailed=True)
    canonical = request.build_absolute_uri('/book/%d/' % book.pk)
    # Фото из API могут быть относительными (/media/...) — для og:image и
    # микроразметки нужен полный адрес
    photos = [
        request.build_absolute_uri(url) if url.startswith('/') else url
        for url in card['photos']
    ]
    # Состояние для schema.org: букинистика и second-hand — б/у,
    # новые печатные издания и печать по требованию — новые
    used = book.book_type in ('bookinist', 'second')
    item_condition = 'https://schema.org/UsedCondition' if used else 'https://schema.org/NewCondition'
    # Похожие книги для перелинковки и покупателя: тот же подбор и тот же
    # django-кэш, что у /api/books/<pk>/recommendations/ (см. recommendations_payload).
    # Цену форматируем здесь: в шаблоне тысячи с пробелом не собрать.
    recommendations = []
    for item in (recommendations_payload(book.pk) or {}).get('results', []):
        rec = dict(item)
        rec['price_text'] = _price_text(rec.get('price'))
        recommendations.append(rec)
    context = {
        'card': card,
        'photos': photos,
        'canonical': canonical,
        'page_title': _page_title(card),
        'meta_description': _meta_description(card),
        'price_text': _price_text(card['price']),
        'old_price_text': _price_text(card['old_price']),
        'json_ld': _book_json_ld(card, canonical, photos, item_condition),
        'recommendations': recommendations,
    }
    return render(request, 'storefront/book_page.html', context)


# Файлы подтверждения Яндекс.Вебмастера: лежат в корне проекта (manage.py — в FFFFAILSSSS/).
# nginx с диска отдаёт только /, /index.html, /static/ и /media/, поэтому
# корневые файлы доступны только через этот маршрут (и в схеме с Varnish — pass).
# Список — белый перечень: по произвольному имени файл с диска не отдаём.
# Второй файл добавлен для подтверждения HTTPS-свойства https://goraknig.ru/
# (у старого HTTP-свойства в Вебмастере был другой код).
YANDEX_VERIFICATION_FILES = (
    'yandex_014a40fa5f742a07.html',
    'yandex_ed34f7f71cb99534.html',
)
# Первый файл оставлен значением по умолчанию для прямых вызовов вью без имени
# файла; оба маршрута в urls.py передают filename явно.
YANDEX_VERIFICATION_FILE = YANDEX_VERIFICATION_FILES[0]


@require_safe
def yandex_verification(request, filename=YANDEX_VERIFICATION_FILE):
    """Отдаёт файл подтверждения Яндекс.Вебмастера как есть."""
    if filename not in YANDEX_VERIFICATION_FILES:
        raise Http404('Файл подтверждения не разрешён: ' + filename)
    path = Path(settings.BASE_DIR) / filename
    if not path.is_file():
        raise Http404('Нет файла подтверждения ' + filename)
    return HttpResponse(path.read_bytes(), content_type='text/html; charset=utf-8')
