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
  const calls = { books: [], filters: 0, orders: [], cacheCleared: 0, single: [] };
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
    // Одна книга по id: нужна переходу со страницы книги /book/<id>/ (?book=)
    loadBook(id) {
      calls.single.push(id);
      if (options.rejectSingle) return Promise.reject(new Error('Книга не найдена'));
      return Promise.resolve(options.singleBook || null);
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
        authors: [
          { value: 'all', label: 'Все авторы', count: books.length },
          { value: 'Автор', label: 'Автор', count: 1 },
        ],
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

function createApiEnv(api, extraNodes = {}, storage = {}, search = '') {
  const nodes = {
    // Модальное окно книги: нужно переходам /?book=<id> и кликам по карточке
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
    '[data-condition-list]': [makeElement()],
    '[data-category-list]': [makeElement({ attrs: { 'data-category-list': 'side' } })],
    '[data-author-list]': [makeElement()],
    '[data-toasts]': [makeElement()],
    ...extraNodes,
  };
  // Как на реальной странице: встроенного каталога нет, книги приходят только
  // из API (фикстура нужна остальным тестам — локальному режиму без API)
  return createSandbox({ nodes, storage, catalog: false, search, window: { GORY_KNIG_API: api } });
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

test('API-режим: авторы из фильтров рисуются в меню, клик шлёт author в запрос', async () => {
  const api = makeApi({ pages: 2 });
  const env = createApiEnv(api);
  await flush();

  assert.ok(
    env.nodes['[data-author-list]'][0].innerHTML.includes('data-author="Автор"'),
    'авторы из API не нарисованы'
  );

  env.click(clickTarget('[data-author]', { author: 'Автор' }));
  await flush();

  assert.strictEqual(api.calls.books.length, 2, 'новый запрос не ушёл');
  assert.strictEqual(api.calls.books[1].state.author, 'Автор');
  assert.strictEqual(api.calls.books[1].page, 1, 'фильтр должен начинать с первой страницы');

  // «Показать ещё» не должно терять выбранного автора
  env.click(clickTarget('[data-load-more]'));
  await flush();
  const more = api.calls.books[api.calls.books.length - 1];
  assert.strictEqual(more.page, 2, '«Показать ещё» не запросило вторую страницу');
  assert.strictEqual(more.state.author, 'Автор', '«Показать ещё» потеряло выбранного автора');
});

test('API-режим: поиск в меню не фильтрует каталог и не шлёт запрос', async () => {
  const api = makeApi();
  const env = createApiEnv(api);
  await flush();

  const input = makeElement({
    attrs: { 'data-menu-search': 'categories' },
    matches: ['[data-menu-search]'],
    value: 'поэ',
  });
  env.input(input);
  env.timers.flush();
  await flush();

  assert.strictEqual(api.calls.books.length, 1, 'поиск в меню ушёл в запрос каталога');
});

test('API-режим: сброс фильтров снимает автора и чистит поиск в меню', async () => {
  const api = makeApi();
  const env = createApiEnv(api);
  await flush();

  env.click(clickTarget('[data-author]', { author: 'Автор' }));
  await flush();
  assert.strictEqual(api.calls.books[1].state.author, 'Автор');

  const searchInput = makeElement({
    attrs: { 'data-menu-search': 'authors' },
    matches: ['[data-menu-search]'],
    value: 'тол',
  });
  env.nodes['[data-menu-search]'] = [searchInput];
  env.click(clickTarget('[data-reset-filters]'));
  await flush();

  const last = api.calls.books[api.calls.books.length - 1];
  assert.strictEqual(last.state.author, 'all', 'сброс не снял фильтр по автору');
  assert.strictEqual(searchInput.value, '', 'сброс не очистил поиск в меню');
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
  const more = env.nodes['[data-catalog-more]'][0];
  pending[0]({ books: [{ id: '101', title: 'Первая книга', price: 100 }], count: 2, page: 1, pages: 2 });
  await flush();
  assert.strictEqual(more.hidden, false, 'кнопка «Показать ещё» должна быть видна, пока есть страницы');

  env.click(clickTarget('[data-load-more]', {}));
  await flush();

  assert.strictEqual(api.calls.books.length, 2, 'догрузка не запрошена');
  assert.strictEqual(api.calls.books[0].page, 1, 'первая страница должна идти с page=1');
  assert.strictEqual(api.calls.books[0].pageSize, 30, 'первая страница должна просить 30 книг');
  assert.strictEqual(api.calls.books[1].page, 2, 'догрузка должна идти со второй страницы');
  assert.strictEqual(api.calls.books[1].pageSize, 30, '«Показать ещё» должно добавлять 30 книг');
  assert.ok(grid.innerHTML.includes('Первая книга'), 'первая страница пропала во время догрузки');
  assert.ok(!grid.innerHTML.includes('book-card--skeleton'), 'заглушки во время «Показать ещё»');

  pending[1]({ books: [{ id: '102', title: 'Вторая книга', price: 200 }], count: 2, page: 2, pages: 2 });
  await flush();
  assert.ok(grid.innerHTML.includes('Вторая книга'), 'вторая страница не дописана');
  assert.strictEqual(more.hidden, true, 'кнопка «Показать ещё» осталась на последней странице');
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

/* ---------- Переход со страницы книги /book/<id>/ (?book=<id>) ---------- */

// Карточка в формате витрины для ответа «сервера» одной книги
function singleBook(id, title) {
  return {
    id, title, author: 'Автор', price: 100, oldPrice: 0,
    photos: [], cover: { bg: '', fg: '', accent: '', pattern: '', mark: '' },
  };
}

test('?book=<id>: книга из первой страницы каталога открывается в модалке', async () => {
  const api = makeApi();
  const env = createApiEnv(api, {}, {}, '?book=101');

  await flush();

  assert.strictEqual(api.calls.single.length, 0, 'лишний запрос /api/books/<id>/');
  assert.ok(
    env.nodes['[data-modal]'][0].classList.contains('is-open'),
    'карточка по ссылке не открылась'
  );
  assert.ok(
    env.nodes['[data-modal-content]'][0].innerHTML.includes('Книга из БД'),
    'в модалке не та книга'
  );
});

test('?book=<id>: книги нет на странице каталога — берём её из /api/books/<id>/', async () => {
  const api = makeApi({ singleBook: singleBook('555', 'Книга со страницы /book/') });
  const env = createApiEnv(api, {}, {}, '?book=555');

  await flush();
  await flush();

  assert.deepStrictEqual(api.calls.single, ['555'], 'книга не запрошена по id');
  assert.ok(
    env.nodes['[data-modal]'][0].classList.contains('is-open'),
    'карточка по ссылке не открылась'
  );
  assert.ok(
    env.nodes['[data-modal-content]'][0].innerHTML.includes('Книга со страницы /book/'),
    'в модалке нет загруженной книги'
  );
});

test('?book=<id>: снятая с витрины книга (404) не ломает каталог', async () => {
  const api = makeApi({ rejectSingle: true });
  const env = createApiEnv(api, {}, {}, '?book=999');

  await flush();
  await flush();

  assert.ok(
    !env.nodes['[data-modal]'][0].classList.contains('is-open'),
    'открылась пустая модалка'
  );
  assert.ok(
    env.nodes['[data-catalog]'][0].innerHTML.includes('Книга из БД'),
    'каталог не отрисован после ошибки ссылки'
  );
});

test('без ?book=<id> карточка по ссылке не открывается', async () => {
  const api = makeApi();
  const env = createApiEnv(api);

  await flush();
  await flush();

  assert.strictEqual(api.calls.single.length, 0, 'ушёл запрос книги без ссылки');
  assert.ok(
    !env.nodes['[data-modal]'][0].classList.contains('is-open'),
    'модалка открылась без ?book='
  );
});

test('?book=12abc: мусорный id не открывает карточку и не ходит в сеть', async () => {
  const api = makeApi();
  const env = createApiEnv(api, {}, {}, '?book=12abc');

  await flush();
  await flush();

  assert.strictEqual(api.calls.single.length, 0, 'ушёл запрос с мусорным id');
  assert.ok(
    !env.nodes['[data-modal]'][0].classList.contains('is-open'),
    'модалка открылась по мусорному id'
  );
});

test('?book=<id>: свежая копия книги из каталога важнее загруженной по ссылке', async () => {
  // Пришли по ссылке — книга догружена из /api/books/<id>/. Затем каталог
  // сам принёс эту книгу (смена фильтра): цена должна быть свежей, а не из
  // старого снимка, иначе карточка и корзина покажут устаревшую сумму
  const api = makeApi({ singleBook: singleBook('555', 'Книга со старой ценой') });
  const env = createApiEnv(api, {}, {}, '?book=555');
  await flush();
  await flush();

  const fresh = singleBook('555', 'Книга со свежей ценой');
  fresh.price = 999;
  api.loadBooks = () => Promise.resolve({ books: [fresh], count: 1, page: 1, pages: 1 });
  env.click(clickTarget('[data-category]', { category: 'poetry' }));
  await flush();
  await flush();

  env.click(clickTarget('[data-open-book]', { openBook: '555' }));
  const html = env.nodes['[data-modal-content]'][0].innerHTML;
  assert.ok(html.includes('Книга со свежей ценой'), 'свежая копия книги не показана');
  assert.ok(!html.includes('Книга со старой ценой'), 'устаревший снимок затёр свежие данные');
});

test('?book=<id>: обновление каталога без этой книги не теряет её', async () => {
  // Смена фильтра вернула каталог без книги 555 — снимок из /api/books/<id>/
  // остаётся в byId, карточка по-прежнему открывается
  const api = makeApi({ singleBook: singleBook('555', 'Книга со страницы /book/') });
  const env = createApiEnv(api, {}, {}, '?book=555');
  await flush();
  await flush();

  api.loadBooks = () => Promise.resolve({
    books: [{ id: '777', title: 'Другая книга', price: 200, photos: [], cover: {} }],
    count: 1, page: 1, pages: 1,
  });
  env.click(clickTarget('[data-category]', { category: 'poetry' }));
  await flush();
  await flush();

  env.click(clickTarget('[data-open-book]', { openBook: '555' }));
  assert.ok(
    env.nodes['[data-modal-content]'][0].innerHTML.includes('Книга со страницы /book/'),
    'книга потерялась после обновления каталога'
  );
});

test('?book=<id> без API: карточка открывается из локального каталога', () => {
  // Локальный режим (книги передала страница, api нет): ветка else в init().
  // id числовой — как у книг из БД (у фикстуры id строковые, они не подходят)
  const nodes = {
    '[data-modal]': [makeElement({ query: { '.modal__close': makeElement() } })],
    '[data-modal-content]': [makeElement()],
    '[data-catalog]': [makeElement()],
    '[data-count]': [makeElement()],
  };
  const env = createSandbox({
    nodes,
    search: '?book=101',
    catalog: false,
    catalogBooks: [singleBook('101', 'Книга из локального каталога')],
  });

  assert.ok(
    env.nodes['[data-modal]'][0].classList.contains('is-open'),
    'карточка по ссылке не открылась в локальном режиме'
  );
  assert.ok(
    env.nodes['[data-modal-content]'][0].innerHTML.includes('Книга из локального каталога'),
    'в модалке не та книга'
  );
});

/* ---------- Полное описание в карточке ---------- */

test('карточка: длинное описание показывается целиком без ограничения знаков', async () => {
  // Сервер больше не режет описание до 400 знаков: витрина получает его
  // целиком из каталога и не ходит за детальной книгой
  const full = 'Очень длинное описание книги. '.repeat(40).trim();
  const book = {
    id: '101',
    title: 'Книга с длинным описанием',
    author: 'Автор',
    price: 42000,
    oldPrice: 0,
    category: 'Поэзия',
    genreCode: 'poetry',
    year: 1899,
    condition: 'Отличная',
    desc: full,
  };
  const api = makeApi({ books: [book] });
  const env = createApiEnv(api, {}, {}, '?book=101');
  await flush();
  await flush();

  const html = env.nodes['[data-modal-content]'][0].innerHTML;
  assert.ok(full.length > 400, 'тестовое описание должно быть длиннее прежнего лимита 400');
  assert.ok(html.includes(full), 'описание в карточке обрезано');
  assert.strictEqual(api.calls.single.length, 0, 'лишний запрос детальной книги');
});

