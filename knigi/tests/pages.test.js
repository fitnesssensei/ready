/* ============================================================
   Автотесты разметки: node --test tests/
   Проверяют partials (все ли на месте, нет ли лишних) и собранные
   страницы: уникальность id, обязательные блоки, отсутствие
   удалённых элементов (панель поиска, сортировка в тулбаре).
   ============================================================ */

const { test } = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const path = require('path');

const { expandIncludes, PAGES } = require('../scripts/lib/build');

const ROOT = path.join(__dirname, '..');
const SRC = path.join(ROOT, 'src');
const PARTIALS = path.join(SRC, 'partials');
const INCLUDE_RE = /^<!-- include: (.+?) -->$/gm;

// Собранный HTML страницы (без инлайна ассетов)
function pageHtml(name) {
  return expandIncludes(path.join(SRC, 'pages', name), SRC);
}

// Все файлы partials в проекте
function listPartials(dir = PARTIALS) {
  const out = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) out.push(...listPartials(full));
    else out.push(full);
  }
  return out;
}

function ids(html) {
  return Array.from(html.matchAll(/\sid="([^"]+)"/g), (m) => m[1]);
}

test('partials: все include существуют и не пустые', () => {
  for (const page of PAGES) {
    const template = fs.readFileSync(path.join(SRC, 'pages', page), 'utf8');
    const includes = Array.from(template.matchAll(INCLUDE_RE), (m) => m[1]);
    if (page !== 'index.html') {
      assert.ok(includes.length > 0, page + ': нет ни одного include');
    }

    for (const rel of includes) {
      const partial = path.join(SRC, rel);
      assert.ok(fs.existsSync(partial), page + ': нет файла ' + rel);
      assert.ok(fs.readFileSync(partial, 'utf8').trim().length > 0, rel + ': пустой partial');
    }
  }
});

test('partials: нет неиспользуемых файлов', () => {
  const used = new Set();
  for (const page of PAGES) {
    const template = fs.readFileSync(path.join(SRC, 'pages', page), 'utf8');
    for (const m of template.matchAll(INCLUDE_RE)) used.add(path.join(SRC, m[1]));
  }
  const orphans = listPartials().filter((file) => !used.has(file));
  assert.deepStrictEqual(orphans, [], 'не подключены к страницам: ' + orphans.join(', '));
});

test('страницы: include раскрыты, id уникальны', () => {
  for (const page of PAGES) {
    const html = pageHtml(page);
    assert.ok(!html.includes('<!-- include:'), page + ': остались include');
    const all = ids(html);
    const dupes = all.filter((id, i) => all.indexOf(id) !== i);
    assert.deepStrictEqual(Array.from(new Set(dupes)), [], page + ': повторяются id');
  }
});

test('мобильная: поиск в шапке, панели поиска нет', () => {
  const html = pageHtml('mobile.html');
  assert.ok(html.includes('<div class="shell header__search">'), 'нет строки поиска в шапке');
  assert.ok(html.includes('class="search-field"'), 'нет поля поиска');
  assert.ok(html.includes('data-search'), 'у поля поиска нет data-search');
  assert.ok(!html.includes('data-panel="search"'), 'осталась панель поиска');
  assert.ok(!html.includes('data-open-panel="search"'), 'осталась иконка поиска');
});

test('мобильная: бургер-меню с разделами и жанрами, сортировка в фильтрах', () => {
  const html = pageHtml('mobile.html');
  assert.ok(html.includes('data-open-panel="menu"'), 'нет кнопки меню');
  assert.ok(html.includes('aria-controls="mobile-menu"'), 'бургер не связан с панелью меню');
  assert.ok(html.includes('id="mobile-menu"'), 'у панели меню нет id');
  assert.match(html, /data-open-panel="menu"[\s\S]{0,120}aria-expanded="false"/, 'у бургера нет стартового aria-expanded="false"');
  assert.ok(html.includes('data-panel="menu"'), 'нет панели меню');
  assert.ok(html.includes('data-menu-categories'), 'нет кнопки «Рубрики»');
  assert.ok(html.includes('aria-controls="menu-categories"'), 'нет связи кнопки и списка');
  assert.ok(html.includes('id="menu-categories"'), 'нет списка жанров');

  // Пункты меню: пять заглушек и «Рубрики» с жанрами
  const menuStart = html.indexOf('id="mobile-menu"');
  const menu = html.slice(menuStart, html.indexOf('</aside>', menuStart));
  ['Новинки', 'Рубрики', 'Авторы', 'Уценённые книги', 'Скупка', 'Вход'].forEach((label) => {
    assert.ok(menu.includes(label), 'в меню нет пункта «' + label + '»');
  });
  // «Вход» — не заглушка: открывает ту же шторку, что «Профиль» в нижнем меню
  assert.ok(menu.includes('data-open-panel="profile"'), '«Вход» в меню не открывает шторку профиля');
  assert.ok(!menu.includes('Бэстселлеры'), 'остался старый пункт «Бэстселлеры»');
  assert.ok(!menu.includes('Новые книги'), 'остался старый пункт «Новые книги»');
  assert.ok(!menu.includes('href='), 'пункты меню пока пустые — ссылок быть не должно');
  // Жанры больше не вшиты в разметку: список рисует shop.js из /api/categories/
  assert.ok(
    menu.includes('data-category-list="chips"'),
    'в «Рубриках» нет контейнера для списка жанров'
  );
  assert.strictEqual(
    (menu.match(/data-category="[^"]*"/g) || []).length,
    0,
    'жанры не должны быть захардкожены — их рисует shop.js'
  );

  assert.ok(!html.includes('toolbar__sort'), 'сортировка всё ещё в тулбаре');

  // Жанры (data-category) должны быть только внутри панели меню
  const catalogPart = html.slice(html.indexOf('<section class="catalog'), html.indexOf('</section>', html.indexOf('<section class="catalog')));
  assert.ok(!catalogPart.includes('data-category'), 'в каталоге остались кнопки жанров');

  // Сортировка — внутри панели фильтров
  const filterStart = html.indexOf('data-panel="filter"');
  const filterEnd = html.indexOf('</aside>', filterStart);
  assert.ok(html.slice(filterStart, filterEnd).includes('data-sort'), 'data-sort не в панели фильтров');
});

test('настольная: сайдбар с разделами, сортировка в тулбаре, поиск в шапке', () => {
  const html = pageHtml('desktop.html');
  assert.ok(html.includes('class="catalog__side"'), 'нет сайдбара фильтров');
  assert.ok(html.includes('class="side-list"'), 'нет списка разделов');
  assert.ok(html.includes('class="toolbar__sort"'), 'нет сортировки в тулбаре');
  assert.ok(html.includes('class="search-line"'), 'нет поиска в шапке');
  assert.ok(html.includes('data-open-panel="menu"') === false, 'в настольной не должно быть бургер-меню');
});

test('обе версии: общие панели присутствуют по одному разу', () => {
  for (const page of ['desktop.html', 'mobile.html']) {
    const html = pageHtml(page);
    assert.strictEqual(html.split('data-panel="cart"').length - 1, 1, page + ': корзина');
    assert.strictEqual(html.split('data-panel="favorites"').length - 1, 1, page + ': избранное');
    assert.strictEqual(html.split('data-modal role="dialog"').length - 1, 1, page + ': модальное окно');
    assert.strictEqual(html.split('class="overlay"').length - 1, 1, page + ': оверлей');
    assert.strictEqual(html.split('class="toast-stack"').length - 1, 1, page + ': тосты');
  }
});

test('ссылки между версиями не потерялись', () => {
  const index = pageHtml('index.html');
  assert.ok(index.includes('href="desktop.html"'), 'index: нет ссылки на desktop');
  assert.ok(index.includes('href="mobile.html"'), 'index: нет ссылки на mobile');

  assert.ok(pageHtml('desktop.html').includes('href="mobile.html"'), 'desktop: нет ссылки на mobile');
  assert.ok(pageHtml('mobile.html').includes('href="desktop.html"'), 'mobile: нет ссылки на desktop');
});

test('якоря: у секций есть scroll-margin-top под закреплённую шапку', () => {
  // Без отступа переход по #catalog/#about/#subscribe/#contacts
  // прячет заголовок под sticky-шапкой (74 px на десктопе, ~118 px на мобиле)
  const base = fs.readFileSync(path.join(ROOT, 'assets/css/base.css'), 'utf8');
  const desktop = fs.readFileSync(path.join(ROOT, 'assets/css/desktop.css'), 'utf8');
  const mobile = fs.readFileSync(path.join(ROOT, 'assets/css/mobile.css'), 'utf8');

  const rule = (css) => {
    const match = css.match(/section\[id\],\s*footer\[id\]\s*\{\s*scroll-margin-top:\s*(\d+)px;\s*\}/);
    return match ? Number(match[1]) : null;
  };

  assert.ok(rule(base) !== null, 'base.css: нет базового scroll-margin-top');
  assert.ok(rule(desktop) >= 74, 'desktop.css: отступ меньше высоты шапки');
  assert.ok(rule(mobile) >= 118, 'mobile.css: отступ меньше высоты шапки');
});

test('мобильная: нижнее меню оживлено, в настольной его нет', () => {
  const mobile = pageHtml('mobile.html');
  const desktop = pageHtml('desktop.html');

  // Бар целиком — отдельная навигация с подписью для скринридера
  assert.match(mobile, /<nav class="tabbar" aria-label="[^"]+">/, 'нет нижнего меню в мобильной версии');

  // «Главная» — переход на главную страницу мобильной версии, как у логотипа.
  // aria-current сообщает скринридеру, что пункт ведёт на текущую страницу.
  assert.ok(mobile.includes('<a class="tabbar__item" href="mobile.html" aria-current="page">'), '«Главная» должна вести на mobile.html и быть помечена aria-current');
  assert.ok(!mobile.includes('href="#top"'), 'у «Главной» остался якорь #top вместо перехода на главную');
  assert.ok(!mobile.includes('<body id="top">'), 'id="top" больше не нужен — якорь не используется');

  // Избранные и корзина открывают уже существующие панели
  assert.ok(mobile.includes('data-open-panel="favorites"'), '«Избранные» не открывают панель');
  assert.ok(mobile.includes('data-open-panel="cart"'), '«Корзина» не открывает панель');

  // Счётчики в баре обновляет renderBadges(): те же data-атрибуты, что были в шапке
  assert.ok(mobile.includes('data-fav-count'), 'в баре нет счётчика избранного');
  assert.ok(mobile.includes('data-cart-count'), 'в баре нет счётчика корзины');

  // Подписи идут в порядке: Главная, Избранные, Корзина, Профиль
  const labels = Array.from(mobile.matchAll(/class="tabbar__label">([^<]+)</g), (m) => m[1]);
  assert.deepStrictEqual(labels, ['Главная', 'Избранные', 'Корзина', 'Профиль'], 'подписи кнопок не совпадают');

  // Действия в баре: избранное, корзина и профиль — других кнопок с панелями нет.
  // Порядок важен: «Главная» — ссылка, дальше три шторки в порядке подписей.
  const barStart = mobile.indexOf('<nav class="tabbar"');
  const bar = mobile.slice(barStart, mobile.indexOf('</nav>', barStart));
  const actions = Array.from(bar.matchAll(/data-open-panel="([^"]+)"/g), (m) => m[1]);
  assert.deepStrictEqual(actions, ['favorites', 'cart', 'profile'], 'неверный набор действий в баре');
  // Подпись «Профиля» обновляет renderProfile(): после входа туда попадает имя
  assert.ok(bar.includes('data-profile-label'), 'у «Профиля» нет подписи для скринридера');

  // В настольной версии нижнего меню быть не должно
  assert.ok(!desktop.includes('class="tabbar"'), 'нижнее меню попало в настольную версию');
});

test('мобильная: шторка входа и регистрации подключена, в настольной её нет', () => {
  const mobile = pageHtml('mobile.html');
  const desktop = pageHtml('desktop.html');

  // Панель одна на страницу: openPanel берёт первую, вторая «молчала» бы
  assert.strictEqual(mobile.split('data-panel="profile"').length - 1, 1, 'шторка профиля должна быть одна');
  assert.ok(mobile.includes('data-profile-body'), 'у шторки нет тела для формы');
  assert.ok(mobile.includes('aria-label="Вход и регистрация"'), 'у шторки нет подписи для скринридера');
  assert.ok(mobile.includes('data-close-panel'), 'из шторки нельзя выйти кнопкой закрытия');

  // Обе точки входа ведут в одну шторку: кнопка бара и пункт меню
  assert.strictEqual(
    (mobile.match(/data-open-panel="profile"/g) || []).length,
    2,
    'вход в профиль должен быть из нижнего меню и из меню разделов'
  );

  // На настольной версии кнопки входа нет — и шторка не нужна
  assert.ok(!desktop.includes('data-panel="profile"'), 'шторка профиля попала в настольную версию');
  assert.ok(!desktop.includes('data-open-panel="profile"'), 'в настольной появился вход в профиль');
});

test('мобильная: нижнее меню не перекрывает контент и тосты', () => {
  const css = fs.readFileSync(path.join(ROOT, 'assets/css/mobile.css'), 'utf8');

  // Бар закреплён внизу и учитывает вырез экрана (iPhone)
  assert.match(css, /\.tabbar\s*\{[^}]*position:\s*fixed/, 'tabbar: нет position: fixed');
  assert.match(css, /\.tabbar\s*\{[^}]*bottom:\s*0/, 'tabbar: не прижат к низу');
  assert.match(css, /\.tabbar\s*\{[^}]*env\(safe-area-inset-bottom\)/, 'tabbar: нет отступа под safe-area');

  // Счётчик на кнопке: абсолютное позиционирование и скрытие нуля
  assert.match(css, /\.tabbar__badge\s*\{[^}]*position:\s*absolute/, 'tabbar__badge: нет absolute');
  assert.match(css, /\.tabbar__badge\[data-empty="true"\]\s*\{\s*display:\s*none/, 'tabbar__badge: нулевой счётчик не скрыт');

  // Контент внизу страницы не должен уходить под бар
  assert.match(css, /body\s*\{[^}]*padding-bottom:\s*calc\([^)]*safe-area-inset-bottom/, 'body: нет отступа под нижнее меню');

  // Тосты поднимаются над баром, иначе их не видно
  assert.match(css, /\.toast-stack\s*\{\s*bottom:\s*calc\(\d+px \+ env\(safe-area-inset-bottom\)\)/, 'toast-stack: тосты спрячутся под меню');
});

test('мобильная: в шапке остался только крупный бургер', () => {
  const html = pageHtml('mobile.html');
  const header = html.slice(html.indexOf('<header class="header"'), html.indexOf('</header>'));

  // Кнопки избранного и корзины переехали в нижнее меню
  assert.ok(!header.includes('data-open-panel="favorites"'), 'в шапке осталась кнопка избранного');
  assert.ok(!header.includes('data-open-panel="cart"'), 'в шапке осталась кнопка корзины');

  // Бургер на месте, с отдельным классом и связью с панелью
  assert.match(header, /class="tool tool--burger"[^>]*data-open-panel="menu"/, 'нет крупного бургера');
  assert.ok(header.includes('aria-controls="mobile-menu"'), 'бургер не связан с панелью меню');
  assert.ok(header.includes('aria-expanded="false"'), 'у бургера нет стартового aria-expanded');

  // Размер задаётся классами в mobile.css, а не инлайн-стилями
  const css = fs.readFileSync(path.join(ROOT, 'assets/css/mobile.css'), 'utf8');
  assert.match(css, /\.tool--burger\s*\{[^}]*width:\s*4\dpx/, 'кнопка бургера не увеличена');
  assert.match(css, /\.tool--burger\s*\{[^}]*height:\s*4\dpx/, 'высота бургера не увеличена');
  assert.match(css, /\.tool--burger svg\s*\{\s*width:\s*2\dpx/, 'иконка бургера не увеличена');
});

test('мобильная: корзина и избранное на весь экран, нижний бар поверх них', () => {
  const css = fs.readFileSync(path.join(ROOT, 'assets/css/mobile.css'), 'utf8');
  const base = fs.readFileSync(path.join(ROOT, 'assets/css/base.css'), 'utf8');

  // Шторки корзины и избранного занимают экран целиком, без скруглений снизу
  assert.match(css, /\.drawer\[data-panel="cart"\],\s*\.drawer\[data-panel="favorites"\]\s*\{[^}]*height:\s*100%/, 'шторки не растянуты на весь экран');
  assert.match(css, /\.drawer\[data-panel="cart"\],\s*\.drawer\[data-panel="favorites"\]\s*\{[^}]*max-height:\s*none/, 'ограничение 90vh не снято');
  assert.match(css, /\.drawer\[data-panel="cart"\],\s*\.drawer\[data-panel="favorites"\]\s*\{[^}]*border-radius:\s*0/, 'у полноэкранной шторки остались скругления');

  // Бар выше шторок (70) и оверлея (60): его видно и им можно пользоваться
  const tabbarZ = Number((css.match(/\.tabbar\s*\{[^}]*z-index:\s*(\d+)/) || [])[1]);
  const drawerZ = Number((base.match(/\.drawer\s*\{[^}]*z-index:\s*(\d+)/) || [])[1]);
  assert.ok(tabbarZ > drawerZ, 'бар должен быть выше шторок: ' + tabbarZ + ' vs ' + drawerZ);

  // Кнопки внизу шторки не прячутся под бар
  assert.match(
    css,
    /\.drawer\[data-panel="cart"\] \.drawer__foot,\s*\.drawer\[data-panel="favorites"\] \.drawer__foot\s*\{[^}]*calc\(6\dpx \+ env\(safe-area-inset-bottom\)\)/,
    'кнопки шторки спрячутся под нижним баром'
  );
});

test('мобильная: нет мёртвого CSS после переезда кнопок в нижнее меню', () => {
  const css = fs.readFileSync(path.join(ROOT, 'assets/css/mobile.css'), 'utf8');
  const html = pageHtml('mobile.html');

  // В мобильной разметке бейджей шапки больше нет — правило .tool__badge не работает
  assert.strictEqual(html.split('class="tool__badge"').length - 1, 0, 'в мобильной разметке остался tool__badge');
  assert.ok(!css.includes('.tool__badge'), 'в mobile.css осталось мёртвое правило .tool__badge');
});

test('мобильная: safe-area не дублируется, фокус в баре не обрезается', () => {
  const css = fs.readFileSync(path.join(ROOT, 'assets/css/mobile.css'), 'utf8');

  // Запас под бар уже даёт body: подвал не добавляет safe-area второй раз
  const footer = (css.match(/\.footer\s*\{[^}]*\}/) || [''])[0];
  assert.ok(footer, 'нет правила .footer');
  assert.ok(!footer.includes('safe-area-inset-bottom'), '.footer: safe-area учтён второй раз');

  // Иначе кольцо фокуса уходит за нижнюю границу экрана и обрезается
  assert.match(css, /\.tabbar__item:focus-visible\s*\{\s*outline-offset:\s*-?\d+px/, 'фокус-кольцо в баре может обрезаться');
});

test('мобильная: каталог по две книги в строку', () => {
  const css = fs.readFileSync(path.join(ROOT, 'assets/css/mobile.css'), 'utf8');

  // Базовая сетка (телефон) — ровно две колонки
  const baseGrid = (css.match(/\.grid\s*\{[^}]*\}/) || [''])[0];
  assert.ok(baseGrid, 'нет правила .grid');
  assert.match(baseGrid, /grid-template-columns:\s*repeat\(2,\s*minmax\(0,\s*1fr\)\)/, 'сетка каталога не в две колонки');
  assert.ok(!/\.grid\s*\{[^}]*repeat\(1,/.test(css), 'сетка схлопывается в одну колонку');

  // Карточка на телефоне вертикальная: обложка сверху, текст под ней
  const baseCard = (css.match(/\.book-card\s*\{[^}]*\}/) || [''])[0];
  assert.ok(baseCard, 'нет правила .book-card');
  assert.match(baseCard, /flex-direction:\s*column/, 'карточка не вертикальная');
  assert.ok(!baseCard.includes('96px'), 'в базовой карточке осталась обложка 96px');

  // От 640px карточка снова горизонтальная (обложка слева), сетка та же — две колонки
  const wide = css.slice(css.indexOf('@media (min-width: 640px)'));
  assert.ok(wide, 'нет медиазапроса для широких экранов');
  const wideCard = (wide.match(/\.book-card\s*\{[^}]*\}/) || [''])[0];
  assert.match(wideCard, /grid-template-columns:\s*96px minmax\(0,\s*1fr\)/, 'на широком экране карточка не горизонтальная');
  assert.match(wide, /\.grid\s*\{[^}]*gap:/, 'на широком экране потеряна сетка');
});

test('мобильная: под фото цена, название, автор, затем кнопка «Купить»', () => {
  const css = fs.readFileSync(path.join(ROOT, 'assets/css/mobile.css'), 'utf8');

  // Цену поднимаем над названием: низ карточки «распакован», порядок задаёт order
  const baseFoot = (css.match(/\.book-card__foot\s*\{[^}]*\}/) || [''])[0];
  assert.match(baseFoot, /display:\s*contents/, 'цена останется под названием: нужен display: contents');

  const orderOf = (selector) => {
    const rule = (css.match(new RegExp('\\.' + selector + '\\s*\\{[^}]*\\}')) || [''])[0];
    const match = rule.match(/order:\s*(\d+)/);
    return match ? Number(match[1]) : null;
  };
  assert.deepStrictEqual(
    [
      orderOf('book-card__price-box'),
      orderOf('book-card__title'),
      orderOf('book-card__author'),
      orderOf('add-btn'),
    ],
    [1, 2, 3, 4],
    'порядок под фото должен быть: цена → название → автор → кнопка'
  );

  // Кнопка — последняя, на всю ширину карточки
  const baseBtn = (css.match(/\.add-btn\s*\{[^}]*\}/) || [''])[0];
  assert.match(baseBtn, /width:\s*100%/, 'кнопка «Купить» не на всю ширину');
  assert.match(baseBtn, /margin-top:\s*auto/, 'кнопка не прижата к низу карточки');

  // От 640px карточка горизонтальная — прежний порядок и цена с кнопкой в строке
  const wide = css.slice(css.indexOf('@media (min-width: 640px)'));
  const wideFoot = (wide.match(/\.book-card__foot\s*\{[^}]*\}/) || [''])[0];
  assert.match(wideFoot, /display:\s*flex/, 'на широком экране низ карточки не собран обратно');
  assert.match(wideFoot, /flex-direction:\s*row/, 'на широком экране цена и кнопка должны идти в строку');
  const wideTitle = (wide.match(/\.book-card__title\s*\{[^}]*\}/) || [''])[0];
  assert.match(wideTitle, /order:\s*0/, 'на широком экране порядок блоков не сброшен');
  const wideBtn = (wide.match(/\.add-btn\s*\{[^}]*\}/) || [''])[0];
  assert.match(wideBtn, /order:\s*0/, 'на широком экране кнопка осталась последней по order');
  assert.match(wideBtn, /width:\s*auto/, 'на широком экране кнопка не должна растягиваться');
});

test('мобильная: меню из бургера открывается на весь экран', () => {
  const css = fs.readFileSync(path.join(ROOT, 'assets/css/mobile.css'), 'utf8');

  // Панель меню должна занимать всю площадь экрана, а не узкую колонку справа
  const menu = (css.match(/\.drawer--menu\s*\{[^}]*\}/) || [''])[0];
  assert.ok(menu, 'нет правила .drawer--menu');
  assert.match(menu, /width:\s*100%/, 'меню осталось узкой колонкой');
  assert.match(menu, /height:\s*100%/, 'меню не растянуто по высоте');
  assert.match(menu, /max-height:\s*none/, 'осталось ограничение высоты шторки');
  assert.match(menu, /left:\s*0/, 'панель не прижата к левому краю');
  assert.match(menu, /right:\s*0/, 'панель не прижата к правому краю');
  assert.match(menu, /border-radius:\s*0/, 'у полноэкранного меню остались скругления');
  assert.ok(!/width:\s*min\(\s*\d+px/.test(menu), 'меню всё ещё ужато до min(300px, 84vw)');

  // Нижний бар (z-index 75) не должен просвечивать поверх пунктов меню
  const menuZ = Number((menu.match(/z-index:\s*(\d+)/) || [])[1]);
  const tabbarZ = Number((css.match(/\.tabbar\s*\{[^}]*z-index:\s*(\d+)/) || [])[1]);
  assert.ok(menuZ > tabbarZ, 'меню должно быть выше нижнего бара: ' + menuZ + ' vs ' + tabbarZ);

  // Последние пункты и «Вход» не должны прятаться под вырезом экрана
  assert.match(
    css,
    /\.drawer--menu \.drawer__body\s*\{[^}]*env\(safe-area-inset-bottom\)/,
    'низ полноэкранного меню не учитывает safe-area'
  );
});

test('карточка: цена, название и автор крупнее, строки года нет', () => {
  const css = fs.readFileSync(path.join(ROOT, 'assets/css/mobile.css'), 'utf8');
  const base = fs.readFileSync(path.join(ROOT, 'assets/css/base.css'), 'utf8');
  const wide = css.slice(css.indexOf('@media (min-width: 640px)'));

  // Достаёт font-size из первого правила с нужным селектором
  const size = (source, selector) => {
    const rule = (source.match(new RegExp(selector + '\\s*\\{[^}]*\\}')) || [''])[0];
    const match = rule.match(/font-size:\s*([\d.]+)(rem|px)/);
    return match ? { value: Number(match[1]), unit: match[2] } : null;
  };

  // Проверяет, что шрифт не мельче ожидаемого и в тех же единицах
  const atLeast = (source, selector, want) => {
    const got = size(source, selector);
    assert.ok(got, selector + ': нет font-size');
    assert.strictEqual(got.unit, want.unit, selector + ': ожидались ' + want.unit);
    assert.ok(
      got.value >= want.value,
      selector + ': ' + got.value + got.unit + ' меньше ' + want.value + want.unit
    );
  };

  // Телефон: цена, название и автор читаются без прищура
  atLeast(css, '\\.price', { value: 1.25, unit: 'rem' });
  atLeast(css, '\\.book-card__title', { value: 1.1, unit: 'rem' });

  // От 640px карточка не должна снова мельчать
  atLeast(wide, '\\.price', { value: 1.1, unit: 'rem' });
  atLeast(wide, '\\.book-card__title', { value: 1.15, unit: 'rem' });

  // Настольная версия: цена и название крупнее прежних
  atLeast(base, '\\.price', { value: 1.3, unit: 'rem' });
  atLeast(base, '\\.book-card__title', { value: 1.25, unit: 'rem' });

  // Автор идёт тем же размером, что и название — во всех трёх наборах правил
  const sameSize = (source, one, two) => {
    assert.deepStrictEqual(
      size(source, one),
      size(source, two),
      one + ' и ' + two + ': размеры шрифта расходятся'
    );
  };
  sameSize(css, '\\.book-card__author', '\\.book-card__title');
  sameSize(wide, '\\.book-card__author', '\\.book-card__title');
  sameSize(base, '\\.book-card__author', '\\.book-card__title');

  // Цена выделена цветом акцента, а не обычным цветом текста
  const priceRule = (base.match(/\.price\s*\{[^}]*\}/) || [''])[0];
  assert.match(priceRule, /color:\s*var\(--violet\)/, 'цена не выделена цветом');

  // Строка «год · сохранность» удалена из карточки — правил в CSS быть не должно
  assert.ok(!css.includes('.book-card__meta'), 'в mobile.css осталось мёртвое правило .book-card__meta');
  assert.ok(!base.includes('.book-card__meta'), 'в base.css осталось мёртвое правило .book-card__meta');
});

test('обе версии: каждая кнопка панели связана с существующей панелью', () => {
  // Ловит расхождение разметки: кнопка с data-open-panel="X" без [data-panel="X"]
  // в браузере «молчит», хотя обработчик в shop.js исправен
  for (const page of ['desktop.html', 'mobile.html']) {
    const html = pageHtml(page);
    const openers = new Set(Array.from(html.matchAll(/data-open-panel="([^"]+)"/g), (m) => m[1]));
    const panels = new Set(Array.from(html.matchAll(/data-panel="([^"]+)"/g), (m) => m[1]));
    const orphans = [...openers].filter((name) => !panels.has(name));
    assert.deepStrictEqual(orphans, [], page + ': кнопки без панелей: ' + orphans.join(', '));
  }
});

test('обе версии: облачко подсказок подключено и полно', () => {
  // Подсказки одни на обе версии (shared/hints.html): затемнение, подсветка,
  // облачко со стрелкой и кнопками. Тексты шагов и адреса целей — в shop.js.
  for (const page of ['desktop.html', 'mobile.html']) {
    const html = pageHtml(page);

    assert.ok(html.includes('data-hints'), page + ': нет подсказок');
    assert.ok(html.includes('data-hints-scrim') || html.includes('data-close-hints'), page + ': нет затемнения подсказок');
    assert.ok(html.includes('data-hints-spot'), page + ': нет подсветки элемента');
    assert.ok(html.includes('data-hints-bubble'), page + ': нет облачка');
    assert.ok(html.includes('data-hints-arrow'), page + ': нет стрелки облачка');
    assert.ok(html.includes('role="dialog"'), page + ': облачко без role="dialog"');
    assert.ok(html.includes('aria-labelledby="hints-title"'), page + ': заголовок облачка не связан');
    assert.ok(html.includes('id="hints-title"'), page + ': нет заголовка подсказок');
    assert.ok(html.includes('data-hints-counter'), page + ': нет счётчика шага');
    assert.ok(html.includes('data-hints-text'), page + ': нет текста шага');
    assert.ok(html.includes('data-hints-dots'), page + ': нет точек-индикаторов');
    assert.ok(html.includes('data-hints-next'), page + ': нет кнопки «Дальше»');
    assert.ok(html.includes('data-hints-skip'), page + ': нет кнопки «Пропустить»');
  }
});

test('обе версии: окно подсказок лежит поверх панелей, но ниже тостов', () => {
  // Слои: оверлей 60 → шторки 70 → нижний бар 75 → меню 76 → модалка 80 →
  // подсказки 85 → тосты 90. Если подсказки уйдут под шторку, их не увидят.
  const base = fs.readFileSync(path.join(ROOT, 'assets/css/base.css'), 'utf8');
  const rule = (base.match(/\.hints\s*\{[^}]*\}/) || [''])[0];
  const zIndex = Number((rule.match(/z-index:\s*(\d+)/) || [])[1]);

  assert.ok(zIndex > 80, 'подсказки должны быть выше модалки (80), сейчас ' + zIndex);
  assert.ok(zIndex < 90, 'подсказки не должны перекрывать тосты (90), сейчас ' + zIndex);
  assert.match(rule, /position:\s*fixed/, 'окно подсказок не фиксировано на экране');
});

test('обе версии: подсказки — облачко с подсветкой, без окна по центру', () => {
  // Подсказка привязана к месту: затемнение с «вырезом» (spot) и облачко
  // со стрелкой. Окна по центру экрана (hints__panel) быть не должно.
  const base = fs.readFileSync(path.join(ROOT, 'assets/css/base.css'), 'utf8');

  const spot = (base.match(/\.hints__spot\s*\{[^}]*\}/) || [''])[0];
  assert.match(spot, /box-shadow:\s*0 0 0 9999px/, 'затемнение не вырезает элемент');
  assert.match(spot, /outline:\s*2px solid var\(--violet\)/, 'элемент не обведён рамкой');

  const bubble = (base.match(/\.hints__bubble\s*\{[^}]*\}/) || [''])[0];
  assert.match(bubble, /position:\s*absolute/, 'облачко не позиционируется у элемента');
  assert.match(bubble, /width:\s*min\(320px/, 'у облачка нет ограничения ширины');

  assert.match(base, /\.hints__arrow\s*\{[^}]*rotate\(45deg\)/, 'у облачка нет стрелки');
  assert.ok(!base.includes('.hints__panel'), 'в base.css осталось окно по центру .hints__panel');
});

test('мобильная: в облачке подсказок крупные кнопки', () => {
  // На телефоне кнопки облачка — не меньше 44px, иначе в них трудно попасть
  const css = fs.readFileSync(path.join(ROOT, 'assets/css/mobile.css'), 'utf8');

  assert.match(css, /\.hints__actions \.btn \{[^}]*min-height:\s*44px/, 'кнопки облачка мелкие для пальца');
  assert.match(css, /\.hints__bubble \{[^}]*padding/, 'на телефоне не заданы отступы облачка');
});

test('обе версии: плашка про куки одна на страницу и полноценна', () => {
  // Плашка общая (shared/cookies.html) и нужна на обеих версиях: человек
  // попадает на витрину с любого устройства. Вторая копия молча спорила бы
  // с первой за нижние пиксели экрана.
  for (const page of ['desktop.html', 'mobile.html']) {
    const html = pageHtml(page);

    // Все проверки — по тегу плашки: aria-hidden="true" в собранной странице
    // есть и у шторок, и у иконок, поэтому поиск по подстроке прошёл бы
    // и со сломанной плашкой
    const bar = (html.match(/<div class="cookies"[^>]*>/) || [''])[0];
    assert.ok(bar, page + ': плашка про куки не найдена');
    assert.strictEqual((html.match(/<div class="cookies"/g) || []).length, 1, page + ': плашка должна быть одна');
    assert.match(bar, /data-cookies/, page + ': у плашки нет data-cookies');
    assert.match(bar, /role="region"/, page + ': плашка без role="region"');
    assert.match(bar, /aria-label="Файлы cookie"/, page + ': у плашки нет подписи для скринридера');
    assert.match(bar, /aria-hidden="true"/, page + ': плашка не скрыта до показа');
    assert.ok(html.includes('data-cookies-accept'), page + ': нет кнопки «Принять»');
    assert.ok(html.includes('data-cookies-more'), page + ': нет кнопки «Подробнее»');
    assert.ok(html.includes('Куки и память браузера'), page + ': нет заголовка плашки');
  }
});

test('обе версии: модальное окно связано с заголовком, крестик подписан честно', () => {
  // Окно одно на карточку книги и на плашку про куки: заголовок приходит
  // из JS (id="modal-title"), поэтому в разметке проверяем связь и подпись
  for (const page of ['desktop.html', 'mobile.html']) {
    const html = pageHtml(page);

    assert.match(html, /data-modal[^>]*aria-labelledby="modal-title"/, page + ': окно не связано с заголовком');
    assert.ok(html.includes('aria-label="Закрыть окно"'), page + ': крестик окна подписан как карточка книги');
    assert.ok(!html.includes('aria-labelledby="book-detail-title"'), page + ': осталась старая связь заголовка');
  }
});

test('обе версии: плашка про куки ниже оверлея, на телефоне — над нижним меню', () => {
  // Слои: плашка 58 → оверлей 60 → шторки 70 → бар 75. Открытая корзина
  // должна накрывать плашку, а не спорить с ней за нижние пиксели экрана.
  const base = fs.readFileSync(path.join(ROOT, 'assets/css/base.css'), 'utf8');
  const mobile = fs.readFileSync(path.join(ROOT, 'assets/css/mobile.css'), 'utf8');

  const rule = (base.match(/\.cookies\s*\{[^}]*\}/) || [''])[0];
  assert.match(rule, /position:\s*fixed/, 'плашка не закреплена на экране');
  const cookiesZ = Number((rule.match(/z-index:\s*(\d+)/) || [])[1]);
  const overlayZ = Number((base.match(/\.overlay\s*\{[^}]*z-index:\s*(\d+)/) || [])[1]);
  assert.ok(cookiesZ > 0 && cookiesZ < overlayZ, 'плашка должна быть ниже оверлея: ' + cookiesZ + ' vs ' + overlayZ);
  assert.match(base, /\.cookies\.is-open\s*\{[^}]*visibility:\s*visible/, 'плашка не показывается классом is-open');

  // На телефоне плашка встаёт над нижним меню, кнопки — в палец
  const mobileRule = (mobile.match(/\.cookies\s*\{[^}]*\}/) || [''])[0];
  assert.match(mobileRule, /bottom:\s*calc\(\d+px \+ env\(safe-area-inset-bottom\)\)/, 'плашка накрыла нижнее меню');
  assert.match(mobile, /\.cookies__actions \.btn \{[^}]*min-height:\s*44px/, 'кнопки плашки мелкие для пальца');
});


test('каталог: страницы берут данные из API, демо-каталога в сборке нет', () => {
  // Витрина не должна показывать вымышленные лоты: данные каталога приходят
  // из /api/books/, а фикстура живёт только в tests/ и в сборку не попадает
  for (const page of PAGES) {
    const html = pageHtml(page);
    assert.ok(!html.includes('assets/js/data.js'), page + ': подключён демо-каталог data.js');
  }

  for (const page of ['desktop.html', 'mobile.html']) {
    const html = pageHtml(page);
    assert.ok(html.includes('assets/js/api.js'), page + ': нет подключения api.js');
  }

  assert.ok(
    !fs.existsSync(path.join(ROOT, 'assets/js/data.js')),
    'в assets/js остался демо-каталог data.js — он попадёт в сборку'
  );
  assert.ok(
    fs.existsSync(path.join(ROOT, 'tests/fixtures/catalog.js')),
    'пропала фикстура каталога tests/fixtures/catalog.js'
  );
});


test('первый экран: настольный hero без вымышленных книг и без мёртвых правил', () => {
  // Раньше справа от текста стояли три декоративные обложки с названиями
  // вымышленных лотов — на пустой витрине они выглядели как товары
  const hero = fs.readFileSync(path.join(SRC, 'partials', 'desktop', 'hero.html'), 'utf8');

  assert.ok(!hero.includes('hero__covers'), 'в hero вернулись декоративные обложки');
  assert.ok(!hero.includes('cover__title'), 'в hero остались подписи книг');
  ['Онегин', 'Мёртвые души', 'Тихий Дон'].forEach((title) => {
    assert.ok(!hero.includes(title), 'в hero осталась книга: ' + title);
  });

  // Стили под эти обложки больше не нужны ни одной версии
  for (const file of ['desktop.css', 'mobile.css', 'base.css']) {
    const css = fs.readFileSync(path.join(ROOT, 'assets/css', file), 'utf8');
    assert.ok(!css.includes('hero__covers'), file + ': осталось мёртвое правило .hero__covers');
  }

  // Карточки каталога по-прежнему рисуют обложку типографикой
  const shop = fs.readFileSync(path.join(ROOT, 'assets/js/shop.js'), 'utf8');
  assert.ok(shop.includes('cover__title'), 'пропала типографская обложка в карточке');
});


test('карусель фото: на телефоне без стрелок, на настольном — со стрелками', () => {
  // Решение человека 2026-12-12: в мобильной версии листаем свайпом и точками,
  // стрелки ‹ › оставляем только на настольной версии
  const mobile = fs.readFileSync(path.join(ROOT, 'assets/css/mobile.css'), 'utf8');
  const base = fs.readFileSync(path.join(ROOT, 'assets/css/base.css'), 'utf8');
  const shop = fs.readFileSync(path.join(ROOT, 'assets/js/shop.js'), 'utf8');

  assert.match(
    mobile,
    /\.book-carousel__nav\s*\{[^}]*display:\s*none/,
    'mobile.css: стрелки карусели не скрыты'
  );
  assert.ok(
    !/\.book-carousel__nav\s*\{[^}]*display:\s*none/.test(base),
    'base.css: стрелки скрыты для всех версий — сломался настольный вид'
  );
  // Разметка стрелок остаётся в шаблоне: их рисует общая карусель
  assert.ok(shop.includes('data-carousel-prev'), 'из шаблона пропала стрелка «назад»');
  assert.ok(shop.includes('data-carousel-dot'), 'из шаблона пропали точки карусели');
});

