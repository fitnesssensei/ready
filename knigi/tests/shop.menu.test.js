/* ============================================================
   Автотесты меню и панелей: node --test tests/
   Мобильное меню (аккордеон «Рубрики»), открытие/закрытие панелей,
   Escape, блокировка прокрутки — всё из assets/js/shop.js.
   ============================================================ */

const { test } = require('node:test');
const assert = require('node:assert');

const { createSandbox, makeElement } = require('./helpers/dom');

// Окружение с мобильной панелью меню, списком жанров и оверлеем
function createMenuEnv() {
  const panel = makeElement();
  const overlay = makeElement();
  const categoryList = makeElement();
  const env = createSandbox({
    nodes: {
      '[data-panel="menu"]': [panel],
      '[data-overlay]': [overlay],
      '[data-cart-count]': [makeElement()],
      '[data-fav-count]': [makeElement()],
    },
    byId: { 'menu-categories': categoryList },
  });
  return { env, panel, overlay, categoryList };
}

test('меню: кнопка «Рубрики» раскрывает и сворачивает список жанров', () => {
  const { env, categoryList } = createMenuEnv();
  const button = makeElement({ attrs: { 'aria-controls': 'menu-categories' } });
  button.closest = (sel) => (sel === '[data-menu-categories]' ? button : null);

  env.click(button);
  assert.ok(categoryList.classList.contains('is-open'), 'список не раскрылся');
  assert.strictEqual(button.attrs['aria-expanded'], 'true');

  env.click(button);
  assert.ok(!categoryList.classList.contains('is-open'), 'список не свернулся');
  assert.strictEqual(button.attrs['aria-expanded'], 'false');
});

test('меню: бургер открывает панель, оверлей и блокирует прокрутку', () => {
  const { env, panel, overlay } = createMenuEnv();
  const burger = makeElement({ dataset: { openPanel: 'menu' } });
  burger.closest = (sel) => (sel === '[data-open-panel]' ? burger : null);

  env.click(burger);
  assert.ok(panel.classList.contains('is-open'), 'панель не открылась');
  assert.strictEqual(panel.attrs['aria-hidden'], 'false');
  assert.ok(overlay.classList.contains('is-open'), 'оверлей не показан');
  assert.ok(env.document.body.classList.contains('is-locked'), 'прокрутка не заблокирована');
});

test('меню: Escape закрывает панель', () => {
  const { env, panel, overlay } = createMenuEnv();
  const burger = makeElement({ dataset: { openPanel: 'menu' } });
  burger.closest = (sel) => (sel === '[data-open-panel]' ? burger : null);
  env.click(burger);

  // Для закрытия нужен селектор открытой панели — отдаём тот же элемент
  env.nodes['[data-panel].is-open'] = [panel];
  env.keydown('Escape');

  assert.ok(!panel.classList.contains('is-open'), 'панель не закрылась');
  assert.strictEqual(panel.attrs['aria-hidden'], 'true');
  assert.ok(!overlay.classList.contains('is-open'), 'оверлей остался');
});

test('меню: бургер сообщает состояние через aria-expanded', () => {
  const { env, panel } = createMenuEnv();
  const burger = makeElement({
    dataset: { openPanel: 'menu' },
    attrs: { 'aria-expanded': 'false', 'aria-controls': 'mobile-menu' },
  });
  burger.closest = (sel) => (sel === '[data-open-panel]' ? burger : null);
  env.nodes['[data-open-panel]'] = [burger];

  env.click(burger);
  assert.strictEqual(burger.attrs['aria-expanded'], 'true', 'после открытия aria-expanded должен быть true');

  // Для закрытия нужен селектор открытой панели
  env.nodes['[data-panel].is-open'] = [panel];
  env.keydown('Escape');
  assert.strictEqual(burger.attrs['aria-expanded'], 'false', 'после закрытия aria-expanded должен быть false');
});

test('меню: выбор жанра внутри панели закрывает её', () => {
  const { env, panel } = createMenuEnv();
  env.nodes['[data-panel].is-open'] = [panel];

  const chip = makeElement({ dataset: { category: 'Поэзия' } });
  chip.closest = (sel) => {
    if (sel === '[data-category]') return chip;
    if (sel === '[data-panel]') return panel;
    return null;
  };
  env.click(chip);

  assert.ok(!panel.classList.contains('is-open'), 'панель не закрылась после выбора жанра');
});

test('меню: кнопка «Авторы» раскрывает и сворачивает список авторов', () => {
  const authorsList = makeElement();
  const env = createSandbox({
    nodes: {
      '[data-cart-count]': [makeElement()],
      '[data-fav-count]': [makeElement()],
    },
    byId: { 'menu-authors': authorsList },
  });
  const button = makeElement({ attrs: { 'aria-controls': 'menu-authors' } });
  button.closest = (sel) => (sel === '[data-menu-authors]' ? button : null);

  env.click(button);
  assert.ok(authorsList.classList.contains('is-open'), 'список авторов не раскрылся');
  assert.strictEqual(button.attrs['aria-expanded'], 'true');

  env.click(button);
  assert.ok(!authorsList.classList.contains('is-open'), 'список авторов не свернулся');
  assert.strictEqual(button.attrs['aria-expanded'], 'false');
});

test('меню: выбор автора внутри панели закрывает её', () => {
  const { env, panel } = createMenuEnv();
  env.nodes['[data-panel].is-open'] = [panel];

  const chip = makeElement({ dataset: { author: 'Лев Толстой' } });
  chip.closest = (sel) => {
    if (sel === '[data-author]') return chip;
    if (sel === '[data-panel]') return panel;
    return null;
  };
  env.click(chip);

  assert.ok(!panel.classList.contains('is-open'), 'панель не закрылась после выбора автора');
});

// Список авторов для меню: «Все авторы» + total штук по убыванию количества
// плюс редкий автор, который в топ-30 не попадает
function authorsFixture(total = 40) {
  const list = [{ value: 'all', label: 'Все авторы', count: 0 }];
  for (let index = 1; index <= total; index += 1) {
    list.push({ value: 'Автор ' + index, label: 'Автор ' + index, count: total - index + 1 });
  }
  list.push({ value: 'Лев Толстой', label: 'Лев Толстой', count: 1 });
  return list;
}

test('меню авторы: без поиска «Все авторы» и топ-30, поиск идёт по всему списку', () => {
  const authorList = makeElement();
  const env = createSandbox({
    nodes: {
      '[data-author-list]': [authorList],
      '[data-cart-count]': [makeElement()],
      '[data-fav-count]': [makeElement()],
    },
    window: { GORY_KNIG_AUTHORS: authorsFixture() },
    catalog: false,
  });

  const chips = (html) => (html.match(/data-author="/g) || []).length;
  assert.ok(authorList.innerHTML.includes('data-author="all"'), 'нет чипа «Все авторы»');
  assert.strictEqual(chips(authorList.innerHTML), 31, 'должно быть 30 авторов топа плюс «Все авторы»');
  assert.ok(!authorList.innerHTML.includes('Лев Толстой'), 'автор вне топа попал в список без поиска');

  const input = makeElement({
    attrs: { 'data-menu-search': 'authors' },
    matches: ['[data-menu-search]'],
    value: 'толстой',
  });
  env.input(input);
  env.timers.flush();

  assert.ok(authorList.innerHTML.includes('data-author="Лев Толстой"'), 'поиск не нашёл автора вне топа');
  assert.strictEqual(chips(authorList.innerHTML), 2, 'в результате поиска лишние авторы');

  // Поиск без совпадений показывает подсказку, а не пустой блок
  const empty = makeElement({
    attrs: { 'data-menu-search': 'authors' },
    matches: ['[data-menu-search]'],
    value: 'неттакого',
  });
  env.input(empty);
  env.timers.flush();
  assert.ok(authorList.innerHTML.includes('Ничего не найдено'), 'нет подсказки о пустом поиске');
  assert.ok(!authorList.innerHTML.includes('data-author="all"'), '«Все авторы» остались при пустом поиске');
});

test('меню рубрики: поиск сужает жанры, «Все книги» остаётся', () => {
  const categoryList = makeElement({ attrs: { 'data-category-list': 'chips' } });
  const env = createSandbox({
    nodes: {
      '[data-category-list]': [categoryList],
      '[data-cart-count]': [makeElement()],
      '[data-fav-count]': [makeElement()],
    },
    // catalog: false — фикстура каталога перезаписала бы свои жанры поверх наших
    catalog: false,
    window: {
      GORY_KNIG_CATEGORIES: [
        { value: 'all', label: 'Все книги', count: 0 },
        { value: 'poetry', label: 'Поэзия', count: 3 },
        { value: 'prose', label: 'Проза', count: 5 },
      ],
    },
  });

  const input = makeElement({
    attrs: { 'data-menu-search': 'categories' },
    matches: ['[data-menu-search]'],
    value: 'поэ',
  });
  env.input(input);
  env.timers.flush();

  assert.ok(categoryList.innerHTML.includes('data-category="poetry"'), 'жанр по запросу не найден');
  assert.ok(!categoryList.innerHTML.includes('data-category="prose"'), 'посторонний жанр остался');
  assert.ok(categoryList.innerHTML.includes('data-category="all"'), 'пункт «Все книги» пропал');

  // Поиск без совпадений показывает подсказку
  const empty = makeElement({
    attrs: { 'data-menu-search': 'categories' },
    matches: ['[data-menu-search]'],
    value: 'неттакого',
  });
  env.input(empty);
  env.timers.flush();
  assert.ok(categoryList.innerHTML.includes('Ничего не найдено'), 'нет подсказки о пустом поиске');
});

test('меню авторы: имя автора экранируется в разметке чипа', () => {
  const authorList = makeElement();
  createSandbox({
    nodes: {
      '[data-author-list]': [authorList],
      '[data-cart-count]': [makeElement()],
      '[data-fav-count]': [makeElement()],
    },
    catalog: false,
    window: {
      GORY_KNIG_AUTHORS: [
        { value: 'all', label: 'Все авторы', count: 0 },
        { value: 'Автор "Кавычки" <b>&', label: 'Автор "Кавычки" <b>&', count: 1 },
      ],
    },
  });

  assert.ok(
    authorList.innerHTML.includes('data-author="Автор &quot;Кавычки&quot; &lt;b&gt;&amp;"'),
    'имя автора не экранировано в data-author'
  );
  assert.ok(!authorList.innerHTML.includes('<b>'), 'тег из имени автора попал в разметку');
});

test('меню: после поиска выбранный чип остаётся подсвеченным', () => {
  const categoryList = makeElement({ attrs: { 'data-category-list': 'chips' } });
  const activeChip = makeElement({ dataset: { category: 'poetry' } });
  activeChip.closest = (sel) => (sel === '[data-category]' ? activeChip : null);
  const env = createSandbox({
    nodes: {
      '[data-category-list]': [categoryList],
      '[data-category]': [activeChip],
      '[data-cart-count]': [makeElement()],
      '[data-fav-count]': [makeElement()],
    },
    catalog: false,
    window: {
      GORY_KNIG_CATEGORIES: [
        { value: 'all', label: 'Все книги', count: 0 },
        { value: 'poetry', label: 'Поэзия', count: 3 },
      ],
    },
  });

  env.click(activeChip);
  // Сбрасываем подсветку, как её сбросила бы перерисовка innerHTML,
  // и проверяем, что поиск в меню её возвращает
  delete activeChip.attrs['aria-pressed'];
  activeChip.classList.remove('is-active');

  const input = makeElement({
    attrs: { 'data-menu-search': 'categories' },
    matches: ['[data-menu-search]'],
    value: 'поэ',
  });
  env.input(input);
  env.timers.flush();

  assert.strictEqual(activeChip.attrs['aria-pressed'], 'true', 'выбранный жанр потерял aria-pressed');
  assert.ok(activeChip.classList.contains('is-active'), 'выбранный жанр потерял подсветку');
});

test('локальный режим: клик по автору фильтрует каталог без запроса к API', () => {
  const catalog = makeElement();
  const env = createSandbox({
    nodes: {
      '[data-catalog]': [catalog],
      '[data-cart-count]': [makeElement()],
      '[data-fav-count]': [makeElement()],
    },
    catalog: false,
    catalogBooks: [
      { id: '1', title: 'Война и мир', author: ' Лев Толстой ', price: 100, category: 'Проза', condition: 'Отличная', year: 1873, popularity: 2 },
      { id: '2', title: 'Герой нашего времени', author: 'М. Лермонтов', price: 200, category: 'Проза', condition: 'Отличная', year: 1840, popularity: 1 },
    ],
  });

  const chip = makeElement({ dataset: { author: 'Лев Толстой' } });
  chip.closest = (sel) => (sel === '[data-author]' ? chip : null);
  env.click(chip);

  assert.ok(catalog.innerHTML.includes('Война и мир'), 'книга автора не осталась в каталоге');
  assert.ok(!catalog.innerHTML.includes('Герой нашего времени'), 'книга другого автора не отфильтрована');
});

// Окружение с панелями избранного и корзины: их открывают кнопки нижнего меню
function createTabbarEnv() {
  const favorites = makeElement();
  const cart = makeElement();
  const overlay = makeElement();
  const env = createSandbox({
    nodes: {
      '[data-panel="favorites"]': [favorites],
      '[data-panel="cart"]': [cart],
      '[data-overlay]': [overlay],
      '[data-cart-count]': [makeElement()],
      '[data-fav-count]': [makeElement()],
      '[data-cart-body]': [makeElement()],
      '[data-cart-foot]': [makeElement()],
      '[data-fav-body]': [makeElement()],
      '[data-fav-foot]': [makeElement()],
    },
  });
  return { env, favorites, cart, overlay };
}

// Кнопка нижнего меню: обработчик ищет ближайший [data-open-panel]
function tabButton(panel) {
  const button = makeElement({ dataset: { openPanel: panel } });
  button.closest = (sel) => (sel === '[data-open-panel]' ? button : null);
  return button;
}

test('нижнее меню: «Избранные» открывает панель избранного', () => {
  const { env, favorites, overlay } = createTabbarEnv();

  env.click(tabButton('favorites'));

  assert.ok(favorites.classList.contains('is-open'), 'панель избранного не открылась');
  assert.strictEqual(favorites.attrs['aria-hidden'], 'false', 'панель осталась скрытой для скринридера');
  assert.ok(overlay.classList.contains('is-open'), 'оверлей не показан');
  assert.ok(env.document.body.classList.contains('is-locked'), 'прокрутка не заблокирована');
});

test('нижнее меню: «Корзина» открывает панель корзины', () => {
  const { env, cart, overlay } = createTabbarEnv();

  env.click(tabButton('cart'));

  assert.ok(cart.classList.contains('is-open'), 'панель корзины не открылась');
  assert.strictEqual(cart.attrs['aria-hidden'], 'false', 'панель осталась скрытой для скринридера');
  assert.ok(overlay.classList.contains('is-open'), 'оверлей не показан');
});

test('нижнее меню: «Профиль» открывает шторку входа и регистрации', () => {
  const profile = makeElement();
  const overlay = makeElement();
  const body = makeElement();
  const env = createSandbox({
    nodes: {
      '[data-panel="profile"]': [profile],
      '[data-overlay]': [overlay],
      '[data-profile-body]': [body],
      '[data-profile-label]': [makeElement({ attrs: { 'aria-label': 'Профиль' } })],
      '[data-cart-count]': [makeElement()],
      '[data-fav-count]': [makeElement()],
      '[data-toasts]': [makeElement()],
    },
  });

  env.click(tabButton('profile'));

  assert.ok(profile.classList.contains('is-open'), 'шторка входа не открылась');
  assert.strictEqual(profile.attrs['aria-hidden'], 'false', 'шторка осталась скрытой для скринридера');
  assert.ok(overlay.classList.contains('is-open'), 'оверлей не показан');
  assert.ok(env.document.body.classList.contains('is-locked'), 'прокрутка не заблокирована');
  // Содержимое собирает renderProfile(): по умолчанию открыта вкладка «Вход»
  assert.ok(body.innerHTML.includes('data-profile-form="login"'), 'в шторке нет формы входа');
  assert.ok(body.innerHTML.includes('data-profile-tab="register"'), 'нет переключателя на регистрацию');
});

