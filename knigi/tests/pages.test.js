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

test('витрина: поиск в шапке, панели поиска нет', () => {
  const html = pageHtml('index.html');
  assert.ok(html.includes('<div class="shell header__search">'), 'нет строки поиска в шапке');
  assert.ok(html.includes('class="search-field"'), 'нет поля поиска');
  assert.ok(html.includes('data-search'), 'у поля поиска нет data-search');
  assert.ok(!html.includes('data-panel="search"'), 'осталась панель поиска');
  assert.ok(!html.includes('data-open-panel="search"'), 'осталась иконка поиска');
});

test('витрина: бургер-меню с разделами и жанрами, сортировка в фильтрах', () => {
  const html = pageHtml('index.html');
  assert.ok(html.includes('data-open-panel="menu"'), 'нет кнопки меню');
  assert.ok(html.includes('aria-controls="mobile-menu"'), 'бургер не связан с панелью меню');
  assert.ok(html.includes('id="mobile-menu"'), 'у панели меню нет id');
  assert.match(html, /data-open-panel="menu"[\s\S]{0,120}aria-expanded="false"/, 'у бургера нет стартового aria-expanded="false"');
  assert.ok(html.includes('data-panel="menu"'), 'нет панели меню');
  assert.ok(html.includes('data-menu-categories'), 'нет кнопки «Рубрики»');
  assert.ok(html.includes('aria-controls="menu-categories"'), 'нет связи кнопки и списка');
  assert.ok(html.includes('id="menu-categories"'), 'нет списка жанров');
  // «Авторы» — такой же аккордеон, как «Рубрики», со своим списком и поиском
  assert.ok(html.includes('data-menu-authors'), 'нет кнопки «Авторы»');
  assert.ok(html.includes('aria-controls="menu-authors"'), 'нет связи кнопки «Авторы» и списка');
  assert.ok(html.includes('id="menu-authors"'), 'нет списка авторов');

  // Пункты меню: пять заглушек и «Рубрики» с жанрами
  const menuStart = html.indexOf('id="mobile-menu"');
  const menu = html.slice(menuStart, html.indexOf('</aside>', menuStart));
  ['Новинки', 'Рубрики', 'Авторы', 'Уценённые книги', 'Скупка', 'Вход'].forEach((label) => {
    assert.ok(menu.includes(label), 'в меню нет пункта «' + label + '»');
  });
  // «Вход» — не заглушка: открывает ту же шторку, что «Профиль» в нижнем меню
  assert.ok(menu.includes('data-open-panel="profile"'), '«Вход» в меню не открывает шторку профиля');
  // Для вошедшего shop.js меняет подпись этой кнопки на «Профиль»
  assert.ok(
    menu.includes('data-menu-profile-label'),
    'у пункта «Вход» в бургер-меню нет метки для смены на «Профиль»'
  );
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
  // Авторов тоже рисует shop.js — в разметке только контейнер списка
  assert.ok(
    menu.includes('data-author-list="chips"'),
    'в «Авторах» нет контейнера для списка авторов'
  );
  assert.strictEqual(
    (menu.match(/data-author="[^"]*"/g) || []).length,
    0,
    'авторы не должны быть захардкожены — их рисует shop.js'
  );
  // Поиск внутри обоих разделов меню
  assert.ok(menu.includes('data-menu-search="categories"'), 'нет поиска по рубрикам');
  assert.ok(menu.includes('data-menu-search="authors"'), 'нет поиска по авторам');

  assert.ok(!html.includes('toolbar__sort'), 'сортировка всё ещё в тулбаре');

  // Жанры (data-category) должны быть только внутри панели меню
  const catalogPart = html.slice(html.indexOf('<section class="catalog'), html.indexOf('</section>', html.indexOf('<section class="catalog')));
  assert.ok(!catalogPart.includes('data-category'), 'в каталоге остались кнопки жанров');

  // Сортировка — внутри панели фильтров
  const filterStart = html.indexOf('data-panel="filter"');
  const filterEnd = html.indexOf('</aside>', filterStart);
  assert.ok(html.slice(filterStart, filterEnd).includes('data-sort'), 'data-sort не в панели фильтров');
});

test('единая версия: общие панели присутствуют по одному разу', () => {
  const html = pageHtml('index.html');
  assert.strictEqual(html.split('data-panel="cart"').length - 1, 1, 'корзина');
  assert.strictEqual(html.split('data-panel="favorites"').length - 1, 1, 'избранное');
  assert.strictEqual(html.split('data-modal role="dialog"').length - 1, 1, 'модальное окно');
  assert.strictEqual(html.split('class="overlay"').length - 1, 1, 'оверлей');
  assert.strictEqual(html.split('class="toast-stack"').length - 1, 1, 'тосты');
});

test('одна версия: остались только index.html и мобильная раскладка', () => {
  const index = pageHtml('index.html');
  // Внутренние ссылки ведут на единую страницу, а не на удалённые версии
  assert.ok(index.includes('href="index.html"'), 'нет ссылок на index.html');
  assert.ok(!index.includes('href="desktop.html"'), 'осталась ссылка на desktop.html');
  assert.ok(!index.includes('href="mobile.html"'), 'осталась ссылка на mobile.html');

  // Файлы отдельных версий удалены — собирать и поддерживать больше нечего
  assert.ok(!fs.existsSync(path.join(SRC, 'pages', 'desktop.html')), 'остался шаблон desktop.html');
  assert.ok(!fs.existsSync(path.join(SRC, 'pages', 'mobile.html')), 'остался шаблон mobile.html');
  assert.ok(!fs.existsSync(path.join(SRC, 'partials', 'desktop')), 'осталась папка partials/desktop');
  assert.ok(!fs.existsSync(path.join(ROOT, 'assets/css/desktop.css')), 'остался desktop.css');
});

test('якоря: у секций есть scroll-margin-top под закреплённую шапку', () => {
  // Без отступа переход по #catalog/#about/#subscribe/#contacts
  // прячет заголовок под sticky-шапкой (высота шапки — две строки, ~118 px)
  const base = fs.readFileSync(path.join(ROOT, 'assets/css/base.css'), 'utf8');
  const mobile = fs.readFileSync(path.join(ROOT, 'assets/css/mobile.css'), 'utf8');

  const rule = (css) => {
    const match = css.match(/section\[id\],\s*footer\[id\]\s*\{\s*scroll-margin-top:\s*(\d+)px;\s*\}/);
    return match ? Number(match[1]) : null;
  };

  assert.ok(rule(base) !== null, 'base.css: нет базового scroll-margin-top');
  assert.ok(rule(mobile) >= 118, 'mobile.css: отступ меньше высоты шапки');
});

test('подвал: реквизиты ИП слева в подвале, ссылки «О магазине» в подвале нет', () => {
  // Реквизиты продавца — в подвале слева, видны всегда; кнопку «О магазине»
  // из подвала убрали (решение человека 2026-12-23)
  const index = pageHtml('index.html');
  const footer = (index.match(/<footer[\s\S]*?<\/footer>/) || [''])[0];
  assert.ok(footer, 'в собранной странице нет подвала');
  assert.ok(!footer.includes('О магазине'), 'в подвале осталась ссылка «О магазине»');
  assert.ok(!footer.includes('#about'), 'в подвале остался якорь #about');
  assert.ok(footer.includes('<a href="#catalog">Каталог</a>'), 'в подвале пропала ссылка «Каталог»');
  assert.ok(footer.includes('<a href="#subscribe">Подписка</a>'), 'в подвале пропала ссылка «Подписка»');
  assert.ok(footer.includes('Ряхов Семён Геннадьевич'), 'в подвале нет ФИО ИП');
  assert.ok(footer.includes('2318 4708 3030'), 'в подвале нет ИНН');
  assert.ok(footer.includes('325237500354620'), 'в подвале нет ОГРНИП');
  // Разметка реквизитов — список «подпись → значение»
  assert.match(footer, /<dl class="footer__requisites"/, 'реквизиты не оформлены списком .footer__requisites');
  // Порядок: строки «Сочи, Дагомыс» → реквизиты → копирайт
  const note = footer.indexOf('Дагомыс');
  const dlStart = footer.indexOf('<dl class="footer__requisites"');
  const copy = footer.indexOf('© 2012 ГОРА-КНИГ');
  assert.ok(note > -1 && dlStart > note && copy > dlStart, 'реквизиты стоят не между «Сочи, Дагомыс» и копирайтом');
  assert.ok(footer.includes('© 2012 ГОРА-КНИГ'), 'в подвале нет подписи «© 2012 ГОРА-КНИГ»');
  assert.ok(!footer.includes('демонстрационный проект'), 'в подвале осталась подпись «демонстрационный проект»');
  assert.ok(!footer.includes('data-year'), 'в подвале осталась автоподстановка года');
  // В секции «О магазине» реквизитов быть не должно — только в подвале
  const about = (index.match(/<section[^>]*id="about"[\s\S]*?<\/section>/) || [''])[0];
  assert.ok(about && !about.includes('ОГРНИП'), 'реквизиты остались в секции «О магазине»');

  // Стили реквизитов лежат в mobile.css рядом с подвалом; на десктопе — на всю ширину
  const mobile = fs.readFileSync(path.join(ROOT, 'assets/css/mobile.css'), 'utf8');
  assert.match(mobile, /\.footer__requisites\s*\{[^}]*display:\s*grid/, 'нет стилей .footer__requisites');
  assert.match(mobile, /\.footer__requisites\s*\{\s*grid-column:\s*1\s*\/\s*-1;\s*\}/,
    'реквизиты на десктопе не на всю ширину подвала');
});

test('витрина: нижнее меню оживлено', () => {
  const mobile = pageHtml('index.html');

  // Бар целиком — отдельная навигация с подписью для скринридера
  assert.match(mobile, /<nav class="tabbar" aria-label="[^"]+">/, 'нет нижнего меню');

  // «Главная» — переход на главную страницу index.html, как у логотипа.
  // aria-current сообщает скринридеру, что пункт ведёт на текущую страницу.
  assert.ok(mobile.includes('<a class="tabbar__item" href="index.html" aria-current="page">'), '«Главная» должна вести на index.html и быть помечена aria-current');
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
});

test('витрина: шторка входа и регистрации подключена', () => {
  const mobile = pageHtml('index.html');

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

test('витрина: в шапке остался только крупный бургер', () => {
  const html = pageHtml('index.html');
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

test('витрина: нет мёртвого CSS после переезда кнопок в нижнее меню', () => {
  const css = fs.readFileSync(path.join(ROOT, 'assets/css/mobile.css'), 'utf8');
  const html = pageHtml('index.html');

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

test('каталог: карточки вертикальные на всех экранах, сетка 2 → 3 колонки', () => {
  const css = fs.readFileSync(path.join(ROOT, 'assets/css/mobile.css'), 'utf8');

  // Базовая сетка (телефон) — ровно две колонки
  const baseGrid = (css.match(/\.grid\s*\{[^}]*\}/) || [''])[0];
  assert.ok(baseGrid, 'нет правила .grid');
  assert.match(baseGrid, /grid-template-columns:\s*repeat\(2,\s*minmax\(0,\s*1fr\)\)/, 'сетка каталога не в две колонки');
  assert.ok(!/\.grid\s*\{[^}]*repeat\(1,/.test(css), 'сетка схлопывается в одну колонку');

  // Карточка вертикальная: обложка сверху, текст под ней
  const baseCard = (css.match(/\.book-card\s*\{[^}]*\}/) || [''])[0];
  assert.ok(baseCard, 'нет правила .book-card');
  assert.match(baseCard, /flex-direction:\s*column/, 'карточка не вертикальная');
  assert.ok(!baseCard.includes('96px'), 'в базовой карточке осталась обложка 96px');

  // От 640px карточка остаётся вертикальной: горизонтальной раскладки
  // (обложка слева 96px) в медиазапросах быть не должно
  const wide = css.slice(css.indexOf('@media (min-width: 640px)'));
  assert.ok(wide, 'нет медиазапроса для широких экранов');
  assert.ok(!css.includes('grid-template-columns: 96px'), 'вернулась горизонтальная карточка с обложкой слева');
  assert.ok(!/\.book-card\s*\{[^}]*grid-template-columns/.test(wide), 'на широком экране карточка снова горизонтальная');
  // Сетка сама набирает колонки под ширину экрана, карточка не разрастается
  assert.match(
    wide,
    /\.grid\s*\{[^}]*repeat\(auto-fill,\s*minmax\(170px,\s*1fr\)\)/,
    'на широком экране сетка не подстраивает число колонок'
  );

  // От 960px обложка ограничена высотой экрана — в кадр влезают две карточки
  const desktop = css.slice(css.indexOf('@media (min-width: 960px)'));
  assert.match(
    desktop,
    /\.book-card \.cover,\s*\.book-card \.book-photo\s*\{[^}]*height:\s*2\dvh/,
    'на широком экране обложка не ограничена высотой экрана'
  );
  // Заглушка на время загрузки держит ту же высоту обложки, что и фото
  assert.match(
    desktop,
    /\.book-card--skeleton \.skeleton--cover\s*\{[^}]*height:\s*2\dvh/,
    'заглушка на широком экране не держит высоту обложки'
  );
});

test('плашка «Продано»: алый цвет и вырезы с двух сторон', () => {
  const base = fs.readFileSync(path.join(ROOT, 'assets/css/base.css'), 'utf8');
  const mobile = fs.readFileSync(path.join(ROOT, 'assets/css/mobile.css'), 'utf8');

  // Алый цвет задан переменной --alarm и используется фоном плашки
  assert.match(base, /--alarm:\s*#D7263D/, 'нет алого цвета --alarm');
  const badge = (base.match(/\.sold-badge\s*\{[^}]*\}/) || [''])[0];
  assert.ok(badge, 'в base.css нет правила .sold-badge');
  assert.match(badge, /background:\s*var\(--alarm\)/, 'плашка «Продано» не алого цвета');
  // Форма «билета»: clip-path с вырезами-«ласточкиным хвостом» с двух сторон.
  // Размер выреза не фиксируем (может поменяться), важна форма: точка с
  // отступом от края ровно на середине высоты слева и справа
  assert.match(badge, /clip-path:\s*polygon\(/, 'у плашки нет формы с вырезами');
  assert.match(badge, /calc\(100%\s*-\s*\d+(?:\.\d+)?px\)\s*50%/, 'нет выреза посередине правого края');
  assert.match(badge, /[\s,(]\d+(?:\.\d+)?px\s+50%/, 'нет выреза посередине левого края');
  assert.ok(badge.includes('text-transform: uppercase'), 'надпись «Продано» не капсом');
  // В мобильной карточке плашка занимает место кнопки «Купить» — во всю ширину
  const mobileBadge = (mobile.match(/\.sold-badge\s*\{[^}]*\}/) || [''])[0];
  assert.match(mobileBadge, /order:\s*4/, 'плашка не встала на место кнопки (order 4)');
  assert.match(mobileBadge, /width:\s*100%/, 'плашка не на всю ширину карточки');
  assert.match(mobileBadge, /margin-top:\s*auto/, 'плашка не прижата к низу карточки');
});

test('кнопка-сердечко на карточке книги: 44×44 на десктопе и телефоне', () => {
  const base = fs.readFileSync(path.join(ROOT, 'assets/css/base.css'), 'utf8');
  const mobile = fs.readFileSync(path.join(ROOT, 'assets/css/mobile.css'), 'utf8');

  // Кнопка-сердечко на обложке — удобная цель для пальца 44×44 (решение 2026-12-23)
  const size = (css, selector) => {
    const rule = (css.match(new RegExp('\\.' + selector + '\\s*\\{[^}]*\\}')) || [''])[0];
    const w = (rule.match(/width:\s*(\d+)px/) || [])[1];
    const h = (rule.match(/height:\s*(\d+)px/) || [])[1];
    return [Number(w) || null, Number(h) || null];
  };
  assert.deepStrictEqual(size(base, 'book-card__fav'), [44, 44], 'кнопка-сердечко в base.css не 44×44');
  assert.deepStrictEqual(size(mobile, 'book-card__fav'), [44, 44], 'кнопка-сердечко в mobile.css не 44×44');

  // Иконка внутри — 20×20, чтобы сердечко не упиралось в края круга
  const svgSize = (css) => {
    const rule = (css.match(/\.book-card__fav svg\s*\{[^}]*\}/) || [''])[0];
    return [Number((rule.match(/width:\s*(\d+)px/) || [])[1]) || null, Number((rule.match(/height:\s*(\d+)px/) || [])[1]) || null];
  };
  assert.deepStrictEqual(svgSize(base), [20, 20], 'иконка сердечка в base.css не 20×20');
  assert.deepStrictEqual(svgSize(mobile), [20, 20], 'иконка сердечка в mobile.css не 20×20');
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

  // На широком экране карточка остаётся вертикальной, поэтому порядок тот же:
  // низ карточки не собирают обратно в строку, order не сбрасывают,
  // кнопка остаётся на всю ширину карточки
  const wide = css.slice(css.indexOf('@media (min-width: 640px)'));
  assert.ok(!/\.book-card__foot\s*\{[^}]*display:\s*flex/.test(wide), 'на широком экране низ карточки собрали в строку');
  assert.ok(!/\.book-card__title\s*\{[^}]*order:/.test(wide), 'на широком экране название переставили');
  assert.ok(!/\.book-card__author\s*\{[^}]*order:/.test(wide), 'на широком экране автора переставили');
  assert.ok(!/\.add-btn\s*\{[^}]*width:\s*auto/.test(wide), 'на широком экране кнопка перестала быть на всю ширину');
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

test('карточка: название крупнее автора, строки года нет', () => {
  const css = fs.readFileSync(path.join(ROOT, 'assets/css/mobile.css'), 'utf8');
  const base = fs.readFileSync(path.join(ROOT, 'assets/css/base.css'), 'utf8');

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

  // Настольная версия: цена и название крупнее прежних
  atLeast(base, '\\.price', { value: 1.3, unit: 'rem' });
  atLeast(base, '\\.book-card__title', { value: 1.25, unit: 'rem' });

  // Название крупнее автора (правка 2026-12-16). Карточка одна на все ширины,
  // поэтому размеры из mobile.css действуют и на широком экране
  const titleBigger = (source, where) => {
    const title = size(source, '\\\.book-card__title');
    const author = size(source, '\\\.book-card__author');
    assert.ok(title && author, where + ': нет font-size у названия или автора');
    assert.strictEqual(title.unit, author.unit, where + ': разные единицы размера шрифта');
    assert.ok(
      title.value > author.value,
      where + ': название (' + title.value + title.unit + ') не крупнее автора (' + author.value + author.unit + ')'
    );
  };
  titleBigger(css, 'витрина (все ширины)');
  titleBigger(base, 'base.css');

  // Цена выделена цветом акцента, а не обычным цветом текста
  const priceRule = (base.match(/\.price\s*\{[^}]*\}/) || [''])[0];
  assert.match(priceRule, /color:\s*var\(--violet\)/, 'цена не выделена цветом');

  // Строка «год · сохранность» удалена из карточки — правил в CSS быть не должно
  assert.ok(!css.includes('.book-card__meta'), 'в mobile.css осталось мёртвое правило .book-card__meta');
  assert.ok(!base.includes('.book-card__meta'), 'в base.css осталось мёртвое правило .book-card__meta');
});

test('витрина: каждая кнопка панели связана с существующей панелью', () => {
  // Ловит расхождение разметки: кнопка с data-open-panel="X" без [data-panel="X"]
  // в браузере «молчит», хотя обработчик в shop.js исправен
  const html = pageHtml('index.html');
  const openers = new Set(Array.from(html.matchAll(/data-open-panel="([^"]+)"/g), (m) => m[1]));
  const panels = new Set(Array.from(html.matchAll(/data-panel="([^"]+)"/g), (m) => m[1]));
  const orphans = [...openers].filter((name) => !panels.has(name));
  assert.deepStrictEqual(orphans, [], 'кнопки без панелей: ' + orphans.join(', '));
});

/* ОТКЛЮЧЕНО 2026-12-22: тесты тура по меню (подсказок) — фича закомментирована.
   Чтобы вернуть тур, раскомментируйте блок ниже и код в shop.js/base.css/mobile.css.
test('витрина: облачко подсказок подключено и полно', () => {
  // Подсказки (shared/hints.html): затемнение, подсветка,
  // облачко со стрелкой и кнопками. Тексты шагов и адреса целей — в shop.js.
  const html = pageHtml('index.html');

  assert.ok(html.includes('data-hints'), 'нет подсказок');
  assert.ok(html.includes('data-hints-scrim') || html.includes('data-close-hints'), 'нет затемнения подсказок');
  assert.ok(html.includes('data-hints-spot'), 'нет подсветки элемента');
  assert.ok(html.includes('data-hints-bubble'), 'нет облачка');
  assert.ok(html.includes('data-hints-arrow'), 'нет стрелки облачка');
  assert.ok(html.includes('role="dialog"'), 'облачко без role="dialog"');
  assert.ok(html.includes('aria-labelledby="hints-title"'), 'заголовок облачка не связан');
  assert.ok(html.includes('id="hints-title"'), 'нет заголовка подсказок');
  assert.ok(html.includes('data-hints-counter'), 'нет счётчика шага');
  assert.ok(html.includes('data-hints-text'), 'нет текста шага');
  assert.ok(html.includes('data-hints-dots'), 'нет точек-индикаторов');
  assert.ok(html.includes('data-hints-next'), 'нет кнопки «Дальше»');
  assert.ok(html.includes('data-hints-skip'), 'нет кнопки «Пропустить»');
});

test('витрина: окно подсказок лежит поверх панелей, но ниже тостов', () => {
  // Слои: оверлей 60 → шторки 70 → нижний бар 75 → меню 76 → модалка 80 →
  // подсказки 85 → тосты 90. Если подсказки уйдут под шторку, их не увидят.
  const base = fs.readFileSync(path.join(ROOT, 'assets/css/base.css'), 'utf8');
  const rule = (base.match(/\.hints\s*\{[^}]*\}/) || [''])[0];
  const zIndex = Number((rule.match(/z-index:\s*(\d+)/) || [])[1]);

  assert.ok(zIndex > 80, 'подсказки должны быть выше модалки (80), сейчас ' + zIndex);
  assert.ok(zIndex < 90, 'подсказки не должны перекрывать тосты (90), сейчас ' + zIndex);
  assert.match(rule, /position:\s*fixed/, 'окно подсказок не фиксировано на экране');
});

test('витрина: подсказки — облачко с подсветкой, без окна по центру', () => {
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
*/

test('витрина: тур по меню (подсказки) отключён', () => {
  // ОТКЛЮЧЕНО 2026-12-22: разметка облачка закомментирована в
  // src/partials/shared/hints.html, стили — в base.css и mobile.css.
  // В активной разметке и активных стилях подсказок быть не должно.
  const html = pageHtml('index.html').replace(/<!--[\s\S]*?-->/g, '');
  assert.ok(!html.includes('data-hints'), 'в странице осталась активная разметка подсказок');

  const base = fs.readFileSync(path.join(ROOT, 'assets/css/base.css'), 'utf8')
    .replace(/\/\*[\s\S]*?\*\//g, '');
  assert.ok(!base.includes('.hints'), 'в base.css остались активные стили подсказок');

  const css = fs.readFileSync(path.join(ROOT, 'assets/css/mobile.css'), 'utf8')
    .replace(/\/\*[\s\S]*?\*\//g, '');
  assert.ok(!css.includes('.hints'), 'в mobile.css остались активные стили подсказок');
});

test('витрина: плашка про куки одна на страницу и полноценна', () => {
  // Плашка (shared/cookies.html) одна на страницу: вторая копия молча
  // спорила бы с первой за нижние пиксели экрана.
  const html = pageHtml('index.html');

  // Все проверки — по тегу плашки: aria-hidden="true" в собранной странице
  // есть и у шторок, и у иконок, поэтому поиск по подстроке прошёл бы
  // и со сломанной плашкой
  const bar = (html.match(/<div class="cookies"[^>]*>/) || [''])[0];
  assert.ok(bar, 'плашка про куки не найдена');
  assert.strictEqual((html.match(/<div class="cookies"/g) || []).length, 1, 'плашка должна быть одна');
  assert.match(bar, /data-cookies/, 'у плашки нет data-cookies');
  assert.match(bar, /role="region"/, 'плашка без role="region"');
  assert.match(bar, /aria-label="Файлы cookie"/, 'у плашки нет подписи для скринридера');
  assert.match(bar, /aria-hidden="true"/, 'плашка не скрыта до показа');
  assert.ok(html.includes('data-cookies-accept'), 'нет кнопки «Принять»');
  assert.ok(html.includes('data-cookies-more'), 'нет кнопки «Подробнее»');
  assert.ok(html.includes('Куки и память браузера'), 'нет заголовка плашки');
});

test('витрина: заголовки по порядку — h1 первым, каталог с h2, карточки h3', () => {
  // Правило заголовков: основной контент начинается с h1, подразделы — h2,
  // вложенные — h3. Раньше hero начинался с абзаца eyebrow, а каталог был
  // без h2 и карточки-заголовки h3 висели без родителя.
  const html = pageHtml('index.html');
  const main = html.slice(html.indexOf('<main>'), html.indexOf('</main>'));

  // В самом начале main — h1, а не абзац
  assert.match(
    main,
    /^<main>\s*<section class="hero shell">\s*(?:<!--[\s\S]*?-->\s*)*<h1\b/,
    'основной контент должен начинаться с h1'
  );

  // h1 стоит в разметке раньше eyebrow, а визуально eyebrow возвращает order
  const hero = main.slice(0, main.indexOf('</section>'));
  assert.ok(hero.indexOf('<h1') < hero.indexOf('class="eyebrow"'), 'eyebrow оказался перед h1');

  // У каталога есть h2 (только для скринридеров) и связь секции с ним;
  // атрибуты проверяем по отдельности — их порядок в теге не важен
  const catalogTag = (main.match(/<section[^>]*class="catalog[^>]*>/) || [''])[0];
  assert.ok(catalogTag, 'не найдена секция каталога');
  assert.ok(catalogTag.includes('id="catalog"'), 'у секции каталога нет id="catalog"');
  assert.ok(
    catalogTag.includes('aria-labelledby="catalog-title"'),
    'секция каталога не связана с заголовком aria-labelledby'
  );
  const catalog = main.slice(main.indexOf(catalogTag));
  assert.match(
    catalog,
    /<h2 class="sr-only" id="catalog-title">Каталог книг<\/h2>\s*<div class="toolbar">/,
    'у раздела каталога нет h2 перед тулбаром'
  );

  // Карточки каталога по-прежнему h3 — под h2 каталога
  const shop = fs.readFileSync(path.join(ROOT, 'assets/js/shop.js'), 'utf8');
  assert.match(shop, /<h3 class="book-card__title">/, 'названия карточек должны быть h3');

  // Стили: невидимый заголовок и визуальный порядок eyebrow над h1
  const base = fs.readFileSync(path.join(ROOT, 'assets/css/base.css'), 'utf8');
  assert.match(base, /\.sr-only\s*\{[^}]*clip-path:\s*inset\(50%\)/, 'в base.css нет класса .sr-only');
  const css = fs.readFileSync(path.join(ROOT, 'assets/css/mobile.css'), 'utf8');
  // order работает только в сетке/флексе: hero обязан оставаться grid
  assert.match(css, /\.hero\s*\{[^}]*display:\s*grid/, 'hero перестал быть сеткой — order не сработает');
  assert.match(css, /\.hero \.eyebrow\s*\{\s*order:\s*-1/, 'eyebrow не поднят над h1 в сетке hero');
});

test('витрина: модальное окно связано с заголовком, крестик подписан честно', () => {
  // Окно одно на карточку книги и на плашку про куки: заголовок приходит
  // из JS (id="modal-title"), поэтому в разметке проверяем связь и подпись
  const html = pageHtml('index.html');

  assert.match(html, /data-modal[^>]*aria-labelledby="modal-title"/, 'окно не связано с заголовком');
  assert.ok(html.includes('aria-label="Закрыть окно"'), 'крестик окна подписан как карточка книги');
  assert.ok(!html.includes('aria-labelledby="book-detail-title"'), 'осталась старая связь заголовка');
});

test('витрина: плашка про куки ниже оверлея, на телефоне — над нижним меню', () => {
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

  const html = pageHtml('index.html');
  assert.ok(html.includes('assets/js/api.js'), 'нет подключения api.js');

  assert.ok(
    !fs.existsSync(path.join(ROOT, 'assets/js/data.js')),
    'в assets/js остался демо-каталог data.js — он попадёт в сборку'
  );
  assert.ok(
    fs.existsSync(path.join(ROOT, 'tests/fixtures/catalog.js')),
    'пропала фикстура каталога tests/fixtures/catalog.js'
  );
});


test('первый экран: надзаголовок «С 2012 года в Сочи»', () => {
  // Место магазина в надзаголовке hero: Сочи вместо Дагомыса (решение человека 2026-12-23)
  const index = pageHtml('index.html');
  const hero = index.slice(index.indexOf('<section class="hero shell">'));
  const eyebrow = (hero.match(/<p class="eyebrow">([^<]*)<\/p>/) || [])[1] || '';
  assert.strictEqual(eyebrow.trim(), 'С 2012 года в Сочи', 'надзаголовок hero не «С 2012 года в Сочи»');
  assert.ok(!eyebrow.includes('Дагомыс'), 'в надзаголовке hero остался Дагомыс');
  // В подвале адрес «Сочи, Дагомыс» при этом не тронут
  const footer = (index.match(/<footer[\s\S]*?<\/footer>/) || [''])[0];
  assert.ok(footer.includes('Сочи, Дагомыс'), 'в подвале пропала строка адреса «Сочи, Дагомыс»');
});

test('первый экран: hero без вымышленных книг и без мёртвых правил', () => {
  // Раньше справа от текста стояли три декоративные обложки с названиями
  // вымышленных лотов — на пустой витрине они выглядели как товары
  const hero = fs.readFileSync(path.join(SRC, 'partials', 'mobile', 'hero.html'), 'utf8');

  assert.ok(!hero.includes('hero__covers'), 'в hero вернулись декоративные обложки');
  assert.ok(!hero.includes('cover__title'), 'в hero остались подписи книг');
  ['Онегин', 'Мёртвые души', 'Тихий Дон'].forEach((title) => {
    assert.ok(!hero.includes(title), 'в hero осталась книга: ' + title);
  });

  // Стили под эти обложки больше не нужны
  for (const file of ['mobile.css', 'base.css']) {
    const css = fs.readFileSync(path.join(ROOT, 'assets/css', file), 'utf8');
    assert.ok(!css.includes('hero__covers'), file + ': осталось мёртвое правило .hero__covers');
  }

  // Карточки каталога по-прежнему рисуют обложку типографикой
  const shop = fs.readFileSync(path.join(ROOT, 'assets/js/shop.js'), 'utf8');
  assert.ok(shop.includes('cover__title'), 'пропала типографская обложка в карточке');
});


test('карусель фото: листаем свайпом и точками, стрелки скрыты', () => {
  // Решение человека 2026-12-12: в мобильной раскладке листаем свайпом и точками;
  // единая версия оставляет это поведение на всех ширинах экрана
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

test('модалка на телефоне: крестик не накрывает фото', () => {
  // На телефоне фото в карточке — на всю ширину панели, а крестик абсолютный:
  // сверху панели оставлена полоса под него. С планшета (640px) фото слева,
  // крестик справа — там полоса не нужна, отступ снова обычный.
  const css = fs.readFileSync(path.join(ROOT, 'assets/css/mobile.css'), 'utf8');
  const base = fs.readFileSync(path.join(ROOT, 'assets/css/base.css'), 'utf8');
  const phone = css.slice(0, css.indexOf('@media (min-width: 640px)'));
  const panel = (phone.match(/\.modal__panel\s*\{[^}]*\}/) || [''])[0];
  const close = (phone.match(/\.modal__close\s*\{[^}]*\}/) || [''])[0];
  const icon = (base.match(/\.icon-btn\s*\{[^}]*\}/) || [''])[0];
  const paddingTop = Number((panel.match(/padding:\s*([\d.]+)px/) || [])[1]);
  const closeTop = Number((close.match(/top:\s*([\d.]+)px/) || [])[1]);
  const iconHeight = Number((icon.match(/height:\s*([\d.]+)px/) || [])[1]);
  assert.ok(
    paddingTop > closeTop + iconHeight,
    'крестик налезает на фото: padding-top ' + paddingTop + ' при кнопке до ' + (closeTop + iconHeight) + 'px'
  );

  const tablet = css.slice(css.indexOf('@media (min-width: 640px)'));
  assert.match(
    tablet,
    /\.modal__panel\s*\{[^}]*padding-top:\s*24px/,
    'с планшета у панели остался лишний отступ сверху'
  );
});

test('модалка на телефоне: крестик закреплён поверх прокрутки', () => {
  // Карточка книги выше экрана, поэтому её содержимое прокручивается.
  // Раньше прокручивалась вся панель (overflow-y: auto в base.css) вместе
  // с крестиком: он уезжал вверх вместе с фото, и закрыть карточку было
  // нечем. Теперь панель не прокручивается сама (flex + overflow: hidden),
  // прокручивается только [data-modal-content], а крестик лежит абсолютным
  // поверх него (z-index) с непрозрачной подложкой и увеличен до 44px —
  // удобная цель для пальца.
  const css = fs.readFileSync(path.join(ROOT, 'assets/css/mobile.css'), 'utf8');
  const base = fs.readFileSync(path.join(ROOT, 'assets/css/base.css'), 'utf8');
  const phone = css.slice(0, css.indexOf('@media (min-width: 640px)'));
  const panel = (base.match(/\.modal__panel\s*\{[^}]*\}/) || [''])[0];
  const content = (base.match(/\.modal__panel\s*>\s*\[data-modal-content\]\s*\{[^}]*\}/) || [''])[0];
  const close = (phone.match(/\.modal__close\s*\{[^}]*\}/) || [''])[0];
  assert.match(panel, /overflow:\s*hidden/, 'панель всё ещё прокручивается вместе с крестиком');
  assert.match(content, /overflow-y:\s*auto/, 'содержимое карточки не прокручивается');
  assert.match(close, /z-index:\s*\d+/, 'у крестика нет z-index — содержимое окажется поверх');
  assert.match(close, /background:\s*var\(--paper\)/, 'у крестика нет подложки — сливается с фото');
  assert.match(close, /width:\s*44px/, 'крестик на телефоне меньше 44px');
  assert.match(close, /height:\s*44px/, 'крестик на телефоне меньше 44px');
});

test('модалка на телефоне: высота по видимой области (dvh), а не по большому вьюпорту', () => {
  // На телефоне 100vh/92vh считаются вместе с полосами браузера (адресной
  // строкой), и нижняя шторка «уезжала» вверх и под панели браузера. dvh —
  // динамическая видимая высота; vh остаётся строкой выше как запасной
  // вариант для старых браузеров.
  const css = fs.readFileSync(path.join(ROOT, 'assets/css/mobile.css'), 'utf8');
  const phone = css.slice(0, css.indexOf('@media (min-width: 640px)'));
  const tablet = css.slice(css.indexOf('@media (min-width: 640px)'), css.indexOf('@media (min-width: 960px)'));
  const wide = css.slice(css.indexOf('@media (min-width: 960px)'));
  const modal = (phone.match(/\.modal\s*\{[^}]*\}/) || [''])[0];
  const panel = (phone.match(/\.modal__panel\s*\{[^}]*\}/) || [''])[0];
  const media = (phone.match(/\.book-detail__media\s*\{[^}]*\}/) || [''])[0];
  assert.match(modal, /height:\s*100vh/, 'нет запасного height: 100vh');
  assert.match(modal, /height:\s*100dvh/, 'модалка не ограничена видимой высотой (dvh)');
  assert.match(panel, /max-height:\s*92dvh/, 'панель выше видимой области');
  assert.match(media, /height:\s*62dvh/, 'фото в карточке считается от большого вьюпорта');
  assert.match(tablet, /\.book-detail__media\s*\{[^}]*height:\s*52dvh/, 'на планшете фото осталось на vh');
  assert.match(wide, /\.modal__panel\s*\{[^}]*max-height:\s*min\(88dvh,\s*780px\)/, 'на широком экране панель осталась на vh');
  assert.match(wide, /\.book-detail__media\s*\{[^}]*height:\s*56dvh/, 'на широком экране фото осталось на vh');
});

test('адаптивность: от 960px одна и та же страница перестраивается сама', () => {
  const css = fs.readFileSync(path.join(ROOT, 'assets/css/mobile.css'), 'utf8');
  const wide = css.slice(css.indexOf('@media (min-width: 960px)'));
  assert.ok(wide, 'нет медиазапроса для широких экранов (960px)');

  // Каталог: компактные вертикальные карточки — обложка по высоте экрана,
  // чтобы в кадр помещались две карточки; название по-прежнему крупнее автора
  assert.match(
    wide,
    /\.book-card \.cover,\s*\.book-card \.book-photo\s*\{[^}]*height:\s*2\dvh/,
    'на широком экране обложка не ограничена высотой экрана'
  );
  const compactTitle = (wide.match(/\.book-card__title\s*\{[^}]*\}/) || [''])[0];
  const compactAuthor = (wide.match(/\.book-card__author\s*\{[^}]*\}/) || [''])[0];
  const fontValue = (rule) => Number((rule.match(/font-size:\s*([\d.]+)rem/) || [])[1]);
  assert.ok(
    fontValue(compactTitle) > fontValue(compactAuthor),
    'на широком экране название должно остаться крупнее автора'
  );

  // Панели — колонка справа фиксированной ширины, а не полноэкранная шторка
  assert.match(
    wide,
    /\.drawer,\s*\.drawer--menu,[\s\S]*?\.drawer\[data-panel="profile"\]\s*\{[^}]*width:\s*min\(480px,\s*100%\)/,
    'панели остались на весь экран'
  );

  // Нижнее меню — компактная полоса по центру
  assert.match(wide, /\.tabbar\s*\{[^}]*left:\s*50%/, 'нижнее меню не отцентрировано');
  assert.match(wide, /\.tabbar\s*\{[^}]*width:\s*min\(640px,\s*100%\)/, 'нижнее меню растянуто на весь экран');

  // Модалка снова по центру экрана, а не нижняя шторка
  assert.match(wide, /\.modal\s*\{[^}]*align-items:\s*center/, 'модальное окно осталось прижатым к низу');
});

test('счётчик Метрики: id 115340712 в head и noscript после <body>', () => {
  const html = pageHtml('index.html');
  const headEnd = html.indexOf('</head>');
  assert.ok(headEnd !== -1, 'нет </head>');

  // Скрипт счётчика и init — до </head>, чтобы Метрика стартовала сразу
  const tagPos = html.indexOf('metrika/tag.js?id=115340712');
  assert.ok(tagPos !== -1, 'нет скрипта Метрики');
  assert.ok(tagPos < headEnd, 'скрипт Метрики не в head');
  assert.match(html, /ym\(115340712, 'init'/, 'нет init счётчика');

  // Пиксель noscript — в начале body, для браузеров без JS
  const bodyStart = html.indexOf('<body>');
  const pixelPos = html.indexOf('mc.yandex.ru/watch/115340712');
  assert.ok(pixelPos !== -1, 'нет noscript-пикселя Метрики');
  assert.ok(pixelPos > bodyStart, 'noscript-пиксель не в body');

  // Счётчик ровно один: дубль скрипта ломает учёт визитов
  assert.strictEqual(
    html.split('metrika/tag.js?id=115340712').length - 1, 1,
    'счётчик Метрики продублирован'
  );
});

