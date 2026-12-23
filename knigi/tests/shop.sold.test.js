/* ============================================================
   Автотесты проданных книг: node --test tests/
   Проданная книга (stock=0) не исчезает с витрины: в карточке,
   модалке и избранном вместо кнопки «Купить» — плашка «Продано»
   (.sold-badge), а в корзину её добавить нельзя.
   DOM заменён минимальным стабом (tests/helpers/dom.js).
   ============================================================ */

const { test } = require('node:test');
const assert = require('node:assert');

const { makeElement, createSandbox } = require('./helpers/dom');

const CART_KEY = 'gory-knig:cart:v1';
const FAVS_KEY = 'gory-knig:favs:v1';

// Лот в формате адаптера assets/js/api.js (mapBook)
function makeBook(overrides = {}) {
  return Object.assign({
    id: 'sold-1',
    title: 'Проданный том',
    author: 'Иван Бунин',
    year: 1915,
    publisher: 'Издательство',
    place: '',
    pages: 200,
    binding: 'Твёрдый переплёт',
    condition: 'Отличное',
    category: 'Классика',
    genreCode: 'classic',
    tag: '',
    price: 42000,
    oldPrice: 0,
    popularity: 0,
    desc: 'Описание',
    photo: '',
    photos: [],
    thumbs: [],
    stock: 1,
    rare: false,
    cover: { bg: '#3B2F55', fg: '#EDE4F7', accent: '#B79BD8', pattern: 'frame', mark: '1915' },
  }, overrides);
}

// Витрина с заданным каталогом и (необязательным) localStorage
function createCatalogEnv(books, extraNodes = {}, storage = {}) {
  const nodes = {
    '[data-catalog]': [makeElement()],
    '[data-count]': [makeElement()],
    '[data-cart-count]': [makeElement()],
    '[data-fav-count]': [makeElement()],
    '[data-cart-body]': [makeElement()],
    '[data-cart-foot]': [makeElement()],
    '[data-fav-body]': [makeElement()],
    '[data-fav-foot]': [makeElement()],
    '[data-search]': [makeElement()],
    '[data-sort]': [makeElement()],
    '[data-toasts]': [makeElement()],
    ...extraNodes,
  };
  return createSandbox({ nodes, catalogBooks: books, storage });
}

// Элемент, у которого closest() срабатывает на заданный селектор
function clickTarget(selector, dataset) {
  const el = makeElement({ dataset });
  el.closest = (sel) => (sel === selector ? el : null);
  return el;
}

// Последний текст уведомления в стеке
function lastToast(env) {
  const stack = env.nodes['[data-toasts]'][0];
  const last = stack.children[stack.children.length - 1];
  return last ? last.innerHTML : '';
}

// Кусок разметки карточки каталога по id книги
function cardPart(html, id) {
  const marker = 'data-card="' + id + '"';
  const start = html.indexOf(marker);
  if (start === -1) return '';
  return html.slice(start, html.indexOf('</article>', start));
}

test('каталог: у проданной книги плашка «Продано» вместо кнопки «Купить»', () => {
  const env = createCatalogEnv([
    makeBook({ id: 'sold-1', stock: 0 }),
    makeBook({ id: 'ok-1', title: 'В наличии', stock: 1 }),
  ]);
  const html = env.nodes['[data-catalog]'][0].innerHTML;

  const sold = cardPart(html, 'sold-1');
  assert.ok(sold.includes('<span class="sold-badge">Продано</span>'), 'нет плашки «Продано»');
  assert.ok(!sold.includes('data-add="sold-1"'), 'у проданной книги осталась кнопка «Купить»');
  assert.ok(!sold.includes('class="add-btn'), 'у проданной книги осталась кнопка add-btn');
  // Проданная книга остаётся в каталоге: карточка есть, цена на месте
  assert.ok(sold.includes('Проданный том'), 'карточка проданной книги пропала из каталога');
  assert.ok(sold.includes('class="price"'), 'у проданной книги нет цены');

  const ok = cardPart(html, 'ok-1');
  assert.ok(ok.includes('data-add="ok-1"'), 'у книги в наличии пропала кнопка «Купить»');
  assert.ok(!ok.includes('sold-badge'), 'плашка «Продано» встала на книгу в наличии');
});

test('модалка: у проданной книги плашка «Продано» и подпись про продажу', () => {
  const env = createCatalogEnv(
    [makeBook({ id: 'sold-1', stock: 0 })],
    {
      '[data-modal]': [makeElement({ query: { '.modal__close': makeElement() } })],
      '[data-modal-content]': [makeElement()],
    }
  );

  env.click(clickTarget('[data-open-book]', { openBook: 'sold-1' }));
  const html = env.nodes['[data-modal-content]'][0].innerHTML;

  assert.ok(html.includes('<span class="sold-badge">Продано</span>'), 'в модалке нет плашки «Продано»');
  assert.ok(!html.includes('data-add="sold-1"'), 'в модалке осталась кнопка «Купить»');
  assert.ok(html.includes('Экземпляр уже продан'), 'нет пояснения, что экземпляр продан');
  // Кнопка «В избранное» остаётся: проданную книгу можно сохранить
  assert.ok(html.includes('data-fav="sold-1"'), 'в модалке пропала кнопка избранного');
});

test('корзина: проданную книгу добавить нельзя', () => {
  const env = createCatalogEnv([makeBook({ id: 'sold-1', stock: 0 })]);

  env.click(clickTarget('[data-add]', { add: 'sold-1' }));

  assert.strictEqual(env.storage.get(CART_KEY), undefined, 'проданная книга попала в localStorage');
  assert.strictEqual(env.nodes['[data-cart-count]'][0].textContent, 0);
  assert.ok(lastToast(env).includes('продана'), 'нет уведомления, что книга продана');
});

test('корзина: проданная книга из localStorage не считается и не показывается', () => {
  const env = createCatalogEnv(
    [makeBook({ id: 'sold-1', stock: 0 }), makeBook({ id: 'ok-1', title: 'В наличии', price: 1000, stock: 1 })],
    {},
    { [CART_KEY]: JSON.stringify(['sold-1', 'ok-1']) }
  );

  assert.strictEqual(env.nodes['[data-cart-count]'][0].textContent, 1, 'проданная книга в счётчике корзины');
  const body = env.nodes['[data-cart-body]'][0].innerHTML;
  assert.ok(body.includes('В наличии'), 'доступная книга пропала из корзины');
  assert.ok(!body.includes('Проданный том'), 'проданная книга показана в корзине');
  // В итоге одна доступная книга за 1 000 ₽; с проданной было бы 43 000 ₽
  const foot = env.nodes['[data-cart-foot]'][0].innerHTML;
  assert.ok(foot.includes('Книги (1)'), 'в итоге должна быть одна доступная книга');
  assert.ok(foot.includes('1 000'), 'сумма считается без проданной книги');
  assert.ok(!foot.includes('43 000'), 'в сумму попала проданная книга');
});

test('избранное: проданная книга с плашкой, «добавить всё» её пропускает', () => {
  const env = createCatalogEnv(
    [makeBook({ id: 'sold-1', stock: 0 }), makeBook({ id: 'ok-1', title: 'В наличии', stock: 1 })],
    { '[data-panel="favorites"].is-open': [makeElement()] },
    { [FAVS_KEY]: JSON.stringify(['sold-1', 'ok-1']) }
  );

  const body = env.nodes['[data-fav-body]'][0].innerHTML;
  assert.ok(body.includes('<span class="sold-badge">Продано</span>'), 'в избранном нет плашки «Продано»');
  assert.ok(!body.includes('data-add="sold-1"'), 'у проданной книги в избранном осталась кнопка «Купить»');

  env.click(clickTarget('[data-add-all]'));
  assert.strictEqual(env.storage.get(CART_KEY), JSON.stringify(['ok-1']), 'проданная книга попала в корзину');
});

test('избранное: если все книги проданы — кнопка неактивна с пояснением', () => {
  const env = createCatalogEnv(
    [makeBook({ id: 'sold-1', stock: 0 })],
    { '[data-panel="favorites"].is-open': [makeElement()] },
    { [FAVS_KEY]: JSON.stringify(['sold-1']) }
  );

  const foot = env.nodes['[data-fav-foot]'][0].innerHTML;
  assert.ok(foot.includes('data-add-all disabled'), 'кнопка «Добавить всё» активна при одних проданных');
  assert.ok(foot.includes('Проданные книги недоступны'), 'нет пояснения, почему нельзя добавить');
});

test('корзина: проданную, оставшуюся в state.cart, можно убрать', () => {
  const env = createCatalogEnv(
    [makeBook({ id: 'sold-1', stock: 0 }), makeBook({ id: 'ok-1', title: 'В наличии', stock: 1 })],
    {},
    { [CART_KEY]: JSON.stringify(['sold-1', 'ok-1']) }
  );

  env.click(clickTarget('[data-remove]', { remove: 'sold-1' }));

  assert.strictEqual(env.storage.get(CART_KEY), JSON.stringify(['ok-1']),
    'проданная книга не убралась из state.cart');
});

// Форма заказа: поля — простые объекты с value и focus()
function checkoutForm() {
  const field = (value) => ({ value, focus() {} });
  const form = makeElement({ matches: ['[data-checkout-form]'] });
  form.elements = {
    name: field('Иван'),
    phone: field('+7 999 123-45-67'),
    email: field(''),
    agree: { checked: true },
    delivery: field('courier'),
  };
  form.querySelectorAll = () => [];
  form.querySelector = () => null;
  return form;
}

test('заказ: если все книги корзины проданы, заказ не оформляется', () => {
  const env = createCatalogEnv(
    [makeBook({ id: 'sold-1', stock: 0 })],
    {},
    { [CART_KEY]: JSON.stringify(['sold-1']) }
  );

  env.submit(checkoutForm());

  assert.strictEqual(env.storage.get(CART_KEY), JSON.stringify(['sold-1']), 'корзина не должна очищаться');
  assert.ok(lastToast(env).includes('проданы'), 'нет понятного уведомления о проданных книгах');
});

// Промисы внутри shop.js разрешаются в микрозадачах — ждём их
function flush() {
  return new Promise((resolve) => setImmediate(resolve));
}

// API-режим: книги приходят только из подставного GORY_KNIG_API
function createApiEnv(books, storage = {}) {
  const calls = { orders: [], books: 0 };
  const api = {
    clearCache() {},
    loadBooks() {
      calls.books += 1;
      return Promise.resolve({ books: books.slice(), count: books.length, page: 1, pages: 1 });
    },
    loadBook() { return Promise.resolve(null); },
    loadFilters() { return Promise.resolve({ categories: [], conditions: [], authors: [] }); },
    sendOrder(payload) {
      calls.orders.push(payload);
      return Promise.resolve({ number: 'GK-000001', total: 1000 });
    },
  };
  const nodes = {
    '[data-modal]': [makeElement({ query: { '.modal__close': makeElement() } })],
    '[data-modal-content]': [makeElement()],
    '[data-catalog]': [makeElement()],
    '[data-count]': [makeElement()],
    '[data-catalog-status]': [makeElement()],
    '[data-catalog-more]': [makeElement()],
    '[data-cart-count]': [makeElement()],
    '[data-fav-count]': [makeElement()],
    '[data-cart-body]': [makeElement()],
    '[data-cart-foot]': [makeElement()],
    '[data-fav-body]': [makeElement()],
    '[data-fav-foot]': [makeElement()],
    '[data-search]': [makeElement()],
    '[data-sort]': [makeElement()],
    '[data-toasts]': [makeElement()],
  };
  const env = createSandbox({ nodes, storage, catalog: false, window: { GORY_KNIG_API: api } });
  return { env, calls };
}

test('API-режим: проданная уходит из localStorage, в заказ идут только доступные книги', async () => {
  const books = [
    makeBook({ id: '101', title: 'Проданная', stock: 0 }),
    makeBook({ id: '102', title: 'В наличии', price: 1000, stock: 1 }),
  ];
  const { env, calls } = createApiEnv(books, { [CART_KEY]: JSON.stringify(['101', '102']) });
  await flush();

  // Свежий каталог показал, что 101 продана: она вычищена из state.cart
  assert.strictEqual(env.storage.get(CART_KEY), JSON.stringify(['102']),
    'проданная книга осталась в localStorage');

  env.submit(checkoutForm());
  await flush();

  assert.strictEqual(calls.orders.length, 1, 'заказ не отправлен');
  assert.strictEqual(
    JSON.stringify(calls.orders[0].items),
    JSON.stringify([{ id: 102, qty: 1 }]),
    'в заказ попала проданная книга'
  );
});
