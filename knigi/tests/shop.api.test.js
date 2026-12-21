/* ============================================================
   Автотесты витрины в режиме API: node --test tests/
   shop.js + подставной window.GORY_KNIG_API: каталог из «сервера»,
   перезапрос при смене фильтра, заказ через /api/orders/ и откат
   на демо-каталог, когда API недоступен.
   ============================================================ */

const { test } = require('node:test');
const assert = require('node:assert');

const { createSandbox, makeElement } = require('./helpers/dom');

const CART_KEY = 'gory-knig:cart:v1';

// Подставной слой API: записывает вызовы и отдаёт заранее заданные ответы
function makeApi(options = {}) {
  const calls = { books: [], filters: 0, orders: [], cacheCleared: 0 };
  const books = options.books || [
    {
      id: '101', title: 'Книга из БД', author: 'Автор', price: 42000, oldPrice: 0,
      category: 'Поэзия', genreCode: 'poetry', year: 1899, condition: 'Отличная', rare: true,
    },
  ];

  return {
    calls,
    clearCache() {
      calls.cacheCleared += 1;
    },
    loadBooks(state, page, pageSize) {
      calls.books.push({ state: Object.assign({}, state), page, pageSize });
      if (options.rejectBooks) return Promise.reject(new Error('нет связи'));
      return Promise.resolve({
        books: books.slice(), count: options.count || books.length,
        page: 1, pages: options.pages || 1,
      });
    },
    loadFilters() {
      calls.filters += 1;
      if (options.rejectFilters) return Promise.reject(new Error('нет связи'));
      return Promise.resolve({
        categories: [
          { value: 'all', label: 'Все книги', count: books.length },
          { value: 'poetry', label: 'Поэзия', count: 1 },
        ],
        conditions: [{ value: 'veriGood', label: 'Очень хорошая', count: 1 }],
      });
    },
    sendOrder(payload) {
      calls.orders.push(payload);
      if (options.rejectOrder) return Promise.reject(new Error('Книга недоступна'));
      return Promise.resolve({ number: 'GK-000042', total: 42000 });
    },
    subscribe(email) {
      return Promise.resolve({ email, created: true });
    },
  };
}

function createApiEnv(api, extraNodes = {}, storage = {}) {
  const nodes = {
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
    '[data-condition-list]': [makeElement()],
    '[data-category-list]': [makeElement({ attrs: { 'data-category-list': 'side' } })],
    '[data-toasts]': [makeElement()],
    ...extraNodes,
  };
  // Как на реальной странице: встроенного каталога нет, книги приходят только
  // из API (фикстура нужна остальным тестам — локальному режиму без API)
  return createSandbox({ nodes, storage, catalog: false, window: { GORY_KNIG_API: api } });
}

// Промисы внутри shop.js разрешаются в микрозадачах — ждём их
function flush() {
  return new Promise((resolve) => setImmediate(resolve));
}

function clickTarget(selector, dataset) {
  const el = makeElement({ dataset });
  el.closest = (sel) => (sel === selector ? el : null);
  return el;
}

function lastToast(env) {
  const stack = env.nodes['[data-toasts]'][0];
  const last = stack.children[stack.children.length - 1];
  return last ? last.innerHTML : '';
}

test('API-режим: каталог и фильтры приходят с сервера', async () => {
  const api = makeApi({ count: 1, pages: 1 });
  const env = createApiEnv(api);

  await flush();

  assert.strictEqual(api.calls.books.length, 1, 'каталог не запрошен');
  assert.strictEqual(api.calls.filters, 1, 'фильтры не запрошены');

  const html = env.nodes['[data-catalog]'][0].innerHTML;
  assert.ok(html.includes('Книга из БД'), 'книга из API не отрисована');
  assert.ok(
    env.nodes['[data-count]'][0].innerHTML.includes('<b>1</b>'),
    'счётчик показывает не серверное количество'
  );
  assert.ok(
    env.nodes['[data-category-list]'][0].innerHTML.includes('data-category="poetry"'),
    'жанры из API не нарисованы'
  );
  assert.ok(
    env.nodes['[data-condition-list]'][0].innerHTML.includes('value="veriGood"'),
    'сохранность из API не нарисована'
  );
});

test('API-режим: пока каталог грузится, в сетке карточки-заглушки без фото', async () => {
  const api = makeApi();
  const pending = [];
  api.loadBooks = function (state, page, pageSize) {
    api.calls.books.push({ state: Object.assign({}, state), page, pageSize });
    return new Promise((resolve) => pending.push(resolve));
  };

  const env = createApiEnv(api);
  const grid = env.nodes['[data-catalog]'][0];
  const counter = env.nodes['[data-count]'][0];

  // Ответа ещё нет: вместо «0 книг · Каталог пополняется» — карточки-заглушки
  assert.ok(grid.innerHTML.includes('book-card--skeleton'), 'нет карточек-заглушек на время загрузки');
  assert.ok(!grid.innerHTML.includes('<img'), 'в заглушках не должно быть фото');
  assert.ok(!grid.innerHTML.includes('Каталог пополняется'), 'пустой каталог показан до ответа сервера');
  assert.strictEqual(grid.getAttribute('aria-busy'), 'true', 'сетка не помечена как загружающаяся');
  assert.ok(counter.innerHTML.includes('Загрузка'), 'счётчик не сообщает о загрузке');
  assert.ok(!counter.innerHTML.includes('<b>0</b>'), 'счётчик показывает 0 книг во время загрузки');

  pending[0]({
    books: [{ id: '101', title: 'Книга из БД', author: 'Автор', price: 42000 }],
    count: 1, page: 1, pages: 1,
  });
  await flush();

  assert.ok(grid.innerHTML.includes('Книга из БД'), 'книги не отрисованы после ответа сервера');
  assert.ok(!grid.innerHTML.includes('book-card--skeleton'), 'заглушки остались после ответа');
  assert.strictEqual(grid.getAttribute('aria-busy'), 'false', 'сетка осталась помеченной как загружающаяся');
  assert.ok(counter.innerHTML.includes('<b>1</b>'), 'счётчик не показал серверное количество');
});

test('API-режим: смена жанра перезапрашивает сервер с новым фильтром', async () => {
  const api = makeApi();
  const env = createApiEnv(api);
  await flush();

  env.click(clickTarget('[data-category]', { category: 'poetry' }));
  await flush();

  assert.strictEqual(api.calls.books.length, 2, 'новый запрос не ушёл');
  assert.strictEqual(api.calls.books[1].state.category, 'poetry');
  assert.strictEqual(api.calls.books[1].page, 1, 'фильтр должен начинать с первой страницы');
});

test('API-режим: заказ уходит на сервер, номер берётся из ответа', async () => {
  const api = makeApi();
  const env = createApiEnv(api, {}, { [CART_KEY]: JSON.stringify(['101']) });
  await flush();

  const field = (value) => ({ value, focus() {} });
  const form = makeElement({ matches: ['[data-checkout-form]'] });
  form.elements = {
    name: field('Иван'),
    phone: field('+7 999 123-45-67'),
    email: field('ivan@example.ru'),
    agree: { checked: true },
    delivery: field('courier'),
  };
  form.querySelectorAll = () => [];
  form.querySelector = () => null;

  env.submit(form);
  await flush();

  assert.strictEqual(api.calls.orders.length, 1, 'заказ не отправлен');
  assert.strictEqual(JSON.stringify(api.calls.orders[0].items), JSON.stringify([{ id: 101, qty: 1 }]));
  assert.strictEqual(api.calls.orders[0].phone, '+7 999 123-45-67');

  // Заказ списал остатки: клиентский кэш сброшен, каталог запрошен заново
  assert.strictEqual(api.calls.cacheCleared, 1, 'кэш каталога не сброшен после заказа');
  assert.strictEqual(api.calls.books.length, 2, 'каталог не перезапрошен после заказа');

  assert.strictEqual(env.storage.get(CART_KEY), JSON.stringify([]), 'корзина не очищена');
  assert.ok(
    env.nodes['[data-cart-body]'][0].innerHTML.includes('GK-000042'),
    'номер заказа с сервера не показан'
  );
});

test('API-режим: ошибка сервера оставляет корзину и показывает причину', async () => {
  const api = makeApi({ rejectOrder: true });
  const env = createApiEnv(api, {}, { [CART_KEY]: JSON.stringify(['101']) });
  await flush();

  const field = (value) => ({ value, focus() {} });
  const form = makeElement({ matches: ['[data-checkout-form]'] });
  form.elements = {
    name: field('Иван'),
    phone: field('+7 999 123-45-67'),
    email: field(''),
    agree: { checked: true },
    delivery: field('post'),
  };
  form.querySelectorAll = () => [];
  form.querySelector = () => null;

  env.submit(form);
  await flush();

  assert.strictEqual(env.storage.get(CART_KEY), JSON.stringify(['101']), 'корзина не должна очищаться');
  assert.ok(lastToast(env).includes('Книга недоступна'), 'причина отказа не показана');
});

test('API недоступен: витрина остаётся пустой, вымышленные лоты не подставляются', async () => {
  const api = makeApi({ rejectBooks: true, rejectFilters: true });
  const env = createApiEnv(api);

  await flush();

  const html = env.nodes['[data-catalog]'][0].innerHTML;
  assert.ok(!html.includes('book-card'), 'в пустой каталог подставлены лоты');
  assert.ok(!html.includes('book-card--skeleton'), 'заглушки залипли после ошибки API');
  assert.ok(html.includes('Каталог пополняется'), 'нет честной заглушки вместо товаров');
  assert.strictEqual(
    env.nodes['[data-catalog]'][0].getAttribute('aria-busy'), 'false',
    'сетка осталась помеченной как загружающаяся после ошибки'
  );
  assert.ok(
    env.nodes['[data-catalog-status]'][0].textContent.includes('недоступен'),
    'нет плашки о недоступности каталога'
  );
});

test('API-режим: смена фильтра поверх загруженных книг не показывает заглушки', async () => {
  const api = makeApi();
  const pending = [];
  api.loadBooks = function (state, page, pageSize) {
    api.calls.books.push({ state: Object.assign({}, state), page, pageSize });
    return new Promise((resolve) => pending.push(resolve));
  };

  const env = createApiEnv(api);
  const grid = env.nodes['[data-catalog]'][0];
  pending[0]({ books: [{ id: '101', title: 'Книга из БД', price: 100 }], count: 1, page: 1, pages: 1 });
  await flush();

  env.click(clickTarget('[data-category]', { category: 'poetry' }));
  await flush();

  // Новый запрос в пути: старые карточки остаются, заглушек нет
  assert.ok(grid.innerHTML.includes('Книга из БД'), 'старые карточки исчезли до ответа сервера');
  assert.ok(!grid.innerHTML.includes('book-card--skeleton'), 'заглушки поверх уже загруженных книг');

  pending[1]({ books: [{ id: '102', title: 'Книга-поэзия', price: 200 }], count: 1, page: 1, pages: 1 });
  await flush();
  assert.ok(grid.innerHTML.includes('Книга-поэзия'), 'ответ на фильтр не отрисован');
});

test('API-режим: «Показать ещё» дописывает книги без заглушек', async () => {
  const api = makeApi({ pages: 2 });
  const pending = [];
  api.loadBooks = function (state, page, pageSize) {
    api.calls.books.push({ state: Object.assign({}, state), page, pageSize });
    return new Promise((resolve) => pending.push(resolve));
  };

  const env = createApiEnv(api);
  const grid = env.nodes['[data-catalog]'][0];
  pending[0]({ books: [{ id: '101', title: 'Первая книга', price: 100 }], count: 2, page: 1, pages: 2 });
  await flush();

  env.click(clickTarget('[data-load-more]', {}));
  await flush();

  assert.strictEqual(api.calls.books.length, 2, 'догрузка не запрошена');
  assert.strictEqual(api.calls.books[1].page, 2, 'догрузка должна идти со второй страницы');
  assert.ok(grid.innerHTML.includes('Первая книга'), 'первая страница пропала во время догрузки');
  assert.ok(!grid.innerHTML.includes('book-card--skeleton'), 'заглушки во время «Показать ещё»');

  pending[1]({ books: [{ id: '102', title: 'Вторая книга', price: 200 }], count: 2, page: 2, pages: 2 });
  await flush();
  assert.ok(grid.innerHTML.includes('Вторая книга'), 'вторая страница не дописана');
});


test('API-режим: перед оформлением заказа каталог обновляется', async () => {
  const api = makeApi();
  const env = createApiEnv(api);
  await flush();
  assert.strictEqual(api.calls.books.length, 1);

  env.click(clickTarget('[data-checkout]', {}));
  await flush();

  assert.strictEqual(api.calls.books.length, 2, 'цены не перезапрошены перед оформлением');
  assert.strictEqual(api.calls.books[1].page, 1, 'обновление должно начинаться с первой страницы');
});

test('API-режим: кэш показан сразу, свежие данные догоняют его', async () => {
  const cachedBook = {
    id: '55', title: 'Книга из кэша', author: 'Автор', price: 1000, oldPrice: 0,
    category: 'Поэзия', genreCode: 'poetry', year: 1900, condition: 'Отличная', rare: false,
  };
  const freshBook = Object.assign({}, cachedBook, { title: 'Книга из сети', price: 2000 });

  const api = makeApi({ books: [cachedBook] });
  let update = null;
  api.loadBooks = function (state, page, pageSize, onUpdate) {
    api.calls.books.push({ state: Object.assign({}, state), page, pageSize });
    update = onUpdate;
    return Promise.resolve({ books: [cachedBook], count: 1, page: 1, pages: 1, cached: true });
  };

  const env = createApiEnv(api);
  await flush();

  assert.ok(
    env.nodes['[data-catalog]'][0].innerHTML.includes('Книга из кэша'),
    'кэш не отрисован до ответа сети'
  );
  assert.strictEqual(typeof update, 'function', 'shop.js не передал onUpdate в loadBooks');

  update({ books: [freshBook], count: 1, page: 1, pages: 1 });
  const html = env.nodes['[data-catalog]'][0].innerHTML;

  assert.ok(html.includes('Книга из сети'), 'свежие данные не заменили кэш');
  assert.ok(!html.includes('Книга из кэша'), 'после обновления осталась старая карточка');
});

test('API-режим: устаревший ответ не затирает свежий каталог', async () => {
  const api = makeApi();
  const pending = [];
  api.loadBooks = function (state, page, pageSize) {
    api.calls.books.push({ state: Object.assign({}, state), page, pageSize });
    return new Promise((resolve) => pending.push(resolve));
  };

  const env = createApiEnv(api);
  await flush();  // первый запрос — из init()
  pending[0]({ books: [{ id: '1', title: 'Стартовый каталог', price: 100 }], count: 1, page: 1, pages: 1 });
  await flush();

  env.click(clickTarget('[data-category]', { category: 'poetry' }));
  await flush();
  env.click(clickTarget('[data-category]', { category: 'classic' }));
  await flush();
  assert.strictEqual(pending.length, 3, 'запросы на смену фильтра не ушли');

  // Новый запрос отвечает первым, старый — следом: старый не должен рисоваться
  pending[2]({ books: [{ id: '3', title: 'Свежий ответ', price: 300 }], count: 1, page: 1, pages: 1 });
  await flush();
  pending[1]({ books: [{ id: '2', title: 'Устаревший ответ', price: 200 }], count: 1, page: 1, pages: 1 });
  await flush();

  const html = env.nodes['[data-catalog]'][0].innerHTML;
  assert.ok(html.includes('Свежий ответ'), 'свежий ответ не отрисован');
  assert.ok(!html.includes('Устаревший ответ'), 'устаревший ответ заменил каталог');
});

