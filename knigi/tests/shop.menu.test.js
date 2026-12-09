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

