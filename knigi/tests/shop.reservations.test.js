/* ============================================================
   Автотесты броней книг на витрине: node --test tests/
   shop.js + подставной window.GORY_KNIG_API с методами броней:
   жёлтая плашка «Зарезервирована» другим, бронь при добавлении в
   корзину, снятие при удалении, истечение через час, заказ.
   Сеть подменяется подставным API, DOM — стабом tests/helpers/dom.js.
   ============================================================ */

const { test } = require('node:test');
const assert = require('node:assert');

const { createSandbox, makeElement } = require('./helpers/dom');

const CART_KEY = 'gory-knig:cart:v1';
const FAVS_KEY = 'gory-knig:favs:v1';
const RES_KEY = 'gory-knig:reservations:v1';

// Книга в формате адаптера assets/js/api.js (mapBook)
function makeBook(overrides = {}) {
  return Object.assign({
    id: '101',
    title: 'Книга из БД',
    author: 'Автор',
    year: 1899,
    publisher: 'Издательство',
    place: '',
    pages: 200,
    binding: 'Твёрдый переплёт',
    condition: 'Отличная',
    category: 'Поэзия',
    genreCode: 'poetry',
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
    cover: { bg: '#3B2F55', fg: '#EDE4F7', accent: '#B79BD8', pattern: 'frame', mark: '1899' },
  }, overrides);
}

// Будущее время для активной брони: ровно час от текущего момента
function inFuture() {
  return new Date(Date.now() + 60 * 60 * 1000).toISOString();
}

// Подставной API: каталог, фильтры, брони, заказ и рекомендации
function makeApi(options = {}) {
  const books = options.books || [makeBook()];
  const calls = { reserve: [], release: [], reservations: 0, orders: [] };
  const api = {
    clearCache() {},
    loadBooks() {
      return Promise.resolve({ books: books.slice(), count: books.length, page: 1, pages: 1 });
    },
    loadBook() { return Promise.resolve(null); },
    loadFilters() { return Promise.resolve({ categories: [], conditions: [], authors: [] }); },
    loadRecommendations() { return Promise.resolve([]); },
    loadCartRecommendations() { return Promise.resolve([]); },
    loadReservations() {
      calls.reservations += 1;
      const rows = typeof options.rows === 'function' ? options.rows() : (options.rows || []);
      return Promise.resolve(rows);
    },
    reserveBook(id) {
      calls.reserve.push(String(id));
      if (options.rejectReserve) return Promise.reject(options.rejectReserve);
      return Promise.resolve({
        book_id: Number(id), reserved: true, mine: true,
        expires_at: options.expiresAt || inFuture(),
      });
    },
    releaseBook(id) {
      calls.release.push(String(id));
      return Promise.resolve({ book_id: Number(id), released: true });
    },
    sendOrder(payload) {
      calls.orders.push(payload);
      if (options.rejectOrder) return Promise.reject(options.rejectOrder);
      return Promise.resolve({ number: 'GK-000001', total: 42000 });
    },
    subscribe() { return Promise.resolve({}); },
  };
  return { api, calls };
}

// Окружение страницы в API-режиме (как в shop.api.test.js)
function createApiEnv(api, extraNodes = {}, storage = {}) {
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
    ...extraNodes,
  };
  return createSandbox({
    nodes, storage, catalog: false, window: { GORY_KNIG_API: api },
  });
}

// Промисы внутри shop.js разрешаются в микрозадачах — ждём их дважды:
// каталог → запрос броней → применение статусов
function flush() {
  return new Promise((resolve) => setImmediate(resolve));
}

async function settle() {
  await flush();
  await flush();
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

function cardPart(html, id) {
  const marker = 'data-card="' + id + '"';
  const start = html.indexOf(marker);
  if (start === -1) return '';
  return html.slice(start, html.indexOf('</article>', start));
}

test('брони: другому вместо «Купить» — жёлтая плашка «Зарезервирована»', async () => {
  const { api } = makeApi({
    books: [makeBook({ id: '101' }), makeBook({ id: '102', title: 'Свободная' })],
    rows: [{ book_id: 101, reserved: true, mine: false, expires_at: inFuture() }],
  });
  const env = createApiEnv(api);
  await settle();

  const html = env.nodes['[data-catalog]'][0].innerHTML;
  const reserved = cardPart(html, '101');
  assert.ok(reserved.includes('<span class="reserved-badge">Зарезервирована</span>'),
    'нет плашки «Зарезервирована»');
  assert.ok(!reserved.includes('data-add="101"'), 'у зарезервированной книги осталась кнопка «Купить»');
  const free = cardPart(html, '102');
  assert.ok(free.includes('data-add="102"'), 'свободная книга потеряла кнопку «Купить»');
  assert.ok(!free.includes('reserved-badge'), 'плашка встала на свободную книгу');
});

test('брони: владелец видит кнопку, текст брони в корзине и карточке', async () => {
  const future = Date.now() + 60 * 60 * 1000;
  const { api } = makeApi({
    books: [makeBook({ id: '101' })],
    rows: [{ book_id: 101, reserved: true, mine: true, expires_at: new Date(future).toISOString() }],
  });
  const env = createApiEnv(api, {}, {
    [CART_KEY]: JSON.stringify(['101']),
    [RES_KEY]: JSON.stringify({ 101: future }),
  });
  await settle();

  const cart = env.nodes['[data-cart-body]'][0].innerHTML;
  assert.ok(cart.includes('Книга зарезервирована за вами на 1 час'),
    'в корзине нет текста своей брони');
  const catalog = env.nodes['[data-catalog]'][0].innerHTML;
  assert.ok(catalog.includes('data-add="101"'), 'у владельца пропала кнопка книги');
  assert.ok(!catalog.includes('reserved-badge'), 'владелец видит чужую плашку на своей брони');

  env.click(clickTarget('[data-open-book]', { openBook: '101' }));
  const modal = env.nodes['[data-modal-content]'][0].innerHTML;
  assert.ok(modal.includes('Книга зарезервирована за вами на 1 час'),
    'в окне книги нет текста своей брони');
  assert.ok(modal.includes('В корзине'), 'в окне книги нет подписи «В корзине»');
});

test('брони: добавление в корзину бронирует книгу и сохраняет метаданные', async () => {
  const { api, calls } = makeApi({ books: [makeBook({ id: '101' })] });
  const env = createApiEnv(api);
  await settle();

  env.click(clickTarget('[data-add]', { add: '101' }));
  await settle();

  assert.strictEqual(JSON.stringify(calls.reserve), JSON.stringify(['101']), 'POST брони не ушёл');
  assert.strictEqual(env.storage.get(CART_KEY), JSON.stringify(['101']),
    'книга не попала в корзину после брони');
  const meta = JSON.parse(env.storage.get(RES_KEY) || '{}');
  assert.ok(meta['101'] > Date.now(), 'срок брони не сохранился в localStorage');
  assert.ok(lastToast(env).includes('зарезервирована за вами на 1 час'),
    'тост не сообщает о брони');
  assert.ok(env.nodes['[data-cart-body]'][0].innerHTML.includes('Книга зарезервирована за вами на 1 час'),
    'в корзине нет текста брони');
});

test('брони: удаление из корзины снимает бронь на сервере', async () => {
  const future = Date.now() + 60 * 60 * 1000;
  const { api, calls } = makeApi({
    books: [makeBook({ id: '101' })],
    rows: [{ book_id: 101, reserved: true, mine: true, expires_at: new Date(future).toISOString() }],
  });
  const env = createApiEnv(api, {}, {
    [CART_KEY]: JSON.stringify(['101']),
    [RES_KEY]: JSON.stringify({ 101: future }),
  });
  await settle();

  env.click(clickTarget('[data-remove]', { remove: '101' }));
  await settle();

  assert.strictEqual(JSON.stringify(calls.release), JSON.stringify(['101']),
    'DELETE брони не ушёл');
  assert.strictEqual(env.storage.get(CART_KEY), JSON.stringify([]));
  const meta = JSON.parse(env.storage.get(RES_KEY) || '{}');
  assert.ok(!('101' in meta), 'метаданные брони не очищены');
});

test('брони: отказ сервера 409 — книга не в корзине, в каталоге плашка', async () => {
  const conflict = Object.assign(new Error('Книга уже зарезервирована другим покупателем.'), {
    code: 'book_reserved', status: 409,
  });
  const { api, calls } = makeApi({
    books: [makeBook({ id: '101' })],
    rejectReserve: conflict,
  });
  const env = createApiEnv(api);
  await settle();

  env.click(clickTarget('[data-add]', { add: '101' }));
  await settle();

  assert.strictEqual(JSON.stringify(calls.reserve), JSON.stringify(['101']));
  assert.strictEqual(env.storage.get(CART_KEY), undefined, 'книга попала в корзину при отказе');
  assert.ok(lastToast(env).includes('уже зарезервирована другим покупателем'), 'нет тоста об отказе');
  const card = cardPart(env.nodes['[data-catalog]'][0].innerHTML, '101');
  assert.ok(card.includes('<span class="reserved-badge">Зарезервирована</span>'),
    'после отказа книга не помечена плашкой');
});

test('брони: истёкшая бронь убирает книгу из корзины с уведомлением', async () => {
  const expired = Date.now() - 60 * 1000;
  const { api } = makeApi({ books: [makeBook({ id: '101' })], rows: [] });
  const env = createApiEnv(api, {}, {
    [CART_KEY]: JSON.stringify(['101']),
    [RES_KEY]: JSON.stringify({ 101: expired }),
  });
  await settle();

  assert.strictEqual(env.storage.get(CART_KEY), JSON.stringify([]),
    'истёкшая бронь осталась в корзине');
  assert.ok(lastToast(env).includes('истекла'), 'нет уведомления об истечении брони');
  const meta = JSON.parse(env.storage.get(RES_KEY) || '{}');
  assert.ok(!('101' in meta), 'метаданные истёкшей брони не удалены');
});

test('брони: открытая карточка книги обновляется после ответа статусов', async () => {
  let rows = [];
  const { api } = makeApi({ books: [makeBook({ id: '101' })], rows: () => rows });
  const env = createApiEnv(api);
  await settle();

  rows = [{ book_id: 101, reserved: true, mine: false, expires_at: inFuture() }];
  env.click(clickTarget('[data-open-book]', { openBook: '101' }));
  await settle();

  const modal = env.nodes['[data-modal-content]'][0].innerHTML;
  assert.ok(modal.includes('<span class="reserved-badge">Зарезервирована</span>'),
    'в открытой карточке нет плашки брони');
  assert.ok(!modal.includes('data-add="101"'), 'в карточке осталась кнопка «Купить»');
  assert.ok(modal.includes('другой покупатель'), 'нет пояснения про чужую бронь');
});

test('брони: избранное — старый текст про 24 часа убран, бронь помечена', async () => {
  const future = Date.now() + 60 * 60 * 1000;
  const { api } = makeApi({
    books: [makeBook({ id: '101' })],
    rows: [{ book_id: 101, reserved: true, mine: true, expires_at: new Date(future).toISOString() }],
  });
  const env = createApiEnv(api, {
    '[data-panel="favorites"].is-open': [makeElement()],
  }, {
    [FAVS_KEY]: JSON.stringify(['101']),
    [RES_KEY]: JSON.stringify({ 101: future }),
  });
  await settle();

  const foot = env.nodes['[data-fav-foot]'][0].innerHTML;
  assert.ok(!foot.includes('24 часа') && !foot.includes('придержим'),
    'старый текст про 24 часа остался в избранном');
  assert.ok(foot.includes('книга зарезервирована за вами на 1 час'),
    'в избранном нет текста про бронь');
});

test('брони: «Добавить всё» из избранного пропускает чужую бронь', async () => {
  const { api, calls } = makeApi({
    books: [makeBook({ id: '101', title: 'Свободная' }), makeBook({ id: '102', title: 'Занятая' })],
    rows: [{ book_id: 102, reserved: true, mine: false, expires_at: inFuture() }],
  });
  const env = createApiEnv(api, {
    '[data-panel="favorites"].is-open': [makeElement()],
  }, {
    [FAVS_KEY]: JSON.stringify(['101', '102']),
  });
  await settle();

  env.click(clickTarget('[data-add-all]'));
  await settle();

  assert.strictEqual(JSON.stringify(calls.reserve), JSON.stringify(['101']),
    'в бронь попала занятая книга');
  assert.strictEqual(env.storage.get(CART_KEY), JSON.stringify(['101']),
    'в корзине должна быть только свободная книга');
  assert.ok(lastToast(env).includes('Добавили 1 книга'), 'нет тоста о добавлении');
});

test('брони: старая корзина без броней занимается при первой сверке', async () => {
  // Корзина из версии до броней: метаданных нет, брони на сервере нет
  const { api, calls } = makeApi({ books: [makeBook({ id: '101' })], rows: [] });
  const env = createApiEnv(api, {}, { [CART_KEY]: JSON.stringify(['101']) });
  await settle();

  assert.strictEqual(JSON.stringify(calls.reserve), JSON.stringify(['101']),
    'старая корзина не заняла книгу на сервере');
  assert.strictEqual(env.storage.get(CART_KEY), JSON.stringify(['101']));
  const meta = JSON.parse(env.storage.get(RES_KEY) || '{}');
  assert.ok(meta['101'] > Date.now(), 'бронь старой корзины не сохранилась');
});

test('брони: лот из нескольких экземпляров не бронируется, а кладётся в корзину', async () => {
  const { api, calls } = makeApi({ books: [makeBook({ id: '101', stock: 2 })], rows: [] });
  const env = createApiEnv(api);
  await settle();

  env.click(clickTarget('[data-add]', { add: '101' }));
  await settle();

  assert.strictEqual(calls.reserve.length, 0, 'многоэкземплярный лот бронировать не нужно');
  assert.strictEqual(env.storage.get(CART_KEY), JSON.stringify(['101']));
  assert.ok(!env.nodes['[data-cart-body]'][0].innerHTML.includes('зарезервирована за вами'),
    'в корзине появился текст брони для многоэкземплярного лота');
});

test('брони: чужая бронь с истёкшим сроком не показывает плашку', async () => {
  const past = new Date(Date.now() - 60 * 1000).toISOString();
  const { api } = makeApi({
    books: [makeBook({ id: '101' })],
    rows: [{ book_id: 101, reserved: true, mine: false, expires_at: past, expires_in: 0 }],
  });
  const env = createApiEnv(api);
  await settle();

  const card = cardPart(env.nodes['[data-catalog]'][0].innerHTML, '101');
  assert.ok(card.includes('data-add="101"'), 'истёкшая бронь не вернула кнопку «Купить»');
  assert.ok(!card.includes('reserved-badge'), 'плашка осталась после истечения срока');
});

test('брони: успешный заказ снимает локальные брони заказанных книг', async () => {
  const future = Date.now() + 60 * 60 * 1000;
  const { api } = makeApi({
    books: [makeBook({ id: '101' })],
    rows: [{ book_id: 101, reserved: true, mine: true, expires_at: new Date(future).toISOString() }],
  });
  const env = createApiEnv(api, {}, {
    [CART_KEY]: JSON.stringify(['101']),
    [RES_KEY]: JSON.stringify({ 101: future }),
  });
  await settle();
  // Сервер списал бронь при заказе: следующий GET статусов вернёт пусто
  api.loadReservations = () => Promise.resolve([]);

  const form = makeElement({ matches: ['[data-checkout-form]'] });
  const field = (value) => ({ value, focus() {} });
  form.elements = {
    name: field('Анна'), phone: field('+7 900 000-00-00'), email: field(''),
    agree: { checked: true }, delivery: field('courier'),
  };
  form.querySelectorAll = () => [];
  form.querySelector = () => null;
  env.submit(form);
  await settle();

  assert.strictEqual(env.storage.get(CART_KEY), JSON.stringify([]));
  const meta = JSON.parse(env.storage.get(RES_KEY) || '{}');
  assert.ok(!('101' in meta), 'после заказа метаданные брони остались');
});

test('брони: reservation_single_only кладёт книгу в корзину без брони', async () => {
  // В кэше каталога stock=1, а на сервере уже несколько копий
  const singleOnly = Object.assign(new Error('Бронь доступна только для книги в единственном экземпляре.'), {
    code: 'reservation_single_only', status: 400,
  });
  const { api, calls } = makeApi({
    books: [makeBook({ id: '101', stock: 1 })],
    rejectReserve: singleOnly,
  });
  const env = createApiEnv(api);
  await settle();

  env.click(clickTarget('[data-add]', { add: '101' }));
  await settle();

  assert.strictEqual(JSON.stringify(calls.reserve), JSON.stringify(['101']));
  assert.strictEqual(env.storage.get(CART_KEY), JSON.stringify(['101']),
    'книга не попала в корзину после reservation_single_only');
  assert.ok(!lastToast(env).includes('единственном экземпляре'),
    'пользователю показан технический текст ошибки');
  const meta = JSON.parse(env.storage.get(RES_KEY) || '{}');
  assert.ok(!('101' in meta), 'бронь не должна сохраняться для многоэкземплярного лота');
});

test('брони: старая корзина с книгой не с текущей страницы занимается по id', async () => {
  const { api, calls } = makeApi({ books: [makeBook({ id: '101' })], rows: [] });
  const env = createApiEnv(api, {}, { [CART_KEY]: JSON.stringify(['999']) });
  await settle();

  assert.strictEqual(JSON.stringify(calls.reserve), JSON.stringify(['999']),
    'книга вне byId не забронирована при сверке');
  const meta = JSON.parse(env.storage.get(RES_KEY) || '{}');
  assert.ok(meta['999'] > Date.now(), 'метаданные брони вне byId не сохранились');
});

test('брони: повторная сверка не долбит сервер reservation_single_only', async () => {
  const singleOnly = Object.assign(new Error('Бронь доступна только для книги в единственном экземпляре.'), {
    code: 'reservation_single_only', status: 400,
  });
  const { api, calls } = makeApi({
    books: [makeBook({ id: '101' })],
    rows: [],
    rejectReserve: singleOnly,
  });
  const env = createApiEnv(api, {}, { [CART_KEY]: JSON.stringify(['999']) });
  await settle();
  assert.strictEqual(calls.reserve.length, 1, 'первая попытка брони не ушла');

  // Открытие карточки запускает refreshReservations — повторного POST быть не должно
  env.click(clickTarget('[data-open-book]', { openBook: '101' }));
  await settle();

  assert.strictEqual(calls.reserve.length, 1, 'POST брони повторился после отказа');
});

test('брони: при stock>1 чужая бронь не блокирует карточку и корзину', async () => {
  const { api } = makeApi({
    books: [makeBook({ id: '101', stock: 2 })],
    rows: [{ book_id: 101, reserved: true, mine: false, expires_at: inFuture() }],
  });
  const env = createApiEnv(api, {}, { [CART_KEY]: JSON.stringify(['101']) });
  await settle();

  const card = cardPart(env.nodes['[data-catalog]'][0].innerHTML, '101');
  assert.ok(card.includes('data-add="101"'), 'многоэкземплярный лот не должен блокироваться бронью');
  assert.ok(!card.includes('reserved-badge'), 'на многоэкземплярном лоте осталась плашка');
  assert.ok(env.storage.get(CART_KEY) === JSON.stringify(['101']),
    'многоэкземплярный лот убрали из корзины из-за чужой брони');
});

test('брони: 409 при заказе возвращает в корзину и убирает конфликтную книгу', async () => {
  const future = Date.now() + 60 * 60 * 1000;
  let rows = [{ book_id: 101, reserved: true, mine: true, expires_at: new Date(future).toISOString() }];
  const conflict = Object.assign(new Error('Книга зарезервирована другим покупателем.'), {
    code: 'book_reserved', status: 409,
  });
  const { api } = makeApi({
    books: [makeBook({ id: '101' })],
    rows: () => rows,
    rejectOrder: conflict,
  });
  const env = createApiEnv(api, {}, {
    [CART_KEY]: JSON.stringify(['101']),
    [RES_KEY]: JSON.stringify({ 101: future }),
  });
  await settle();

  // Пока заполняли форму, бронь истекла и книгу занял другой браузер
  rows = [{ book_id: 101, reserved: true, mine: false, expires_at: new Date(future).toISOString() }];
  const form = makeElement({ matches: ['[data-checkout-form]'] });
  const field = (value) => ({ value, focus() {} });
  form.elements = {
    name: field('Анна'), phone: field('+7 900 000-00-00'), email: field(''),
    agree: { checked: true }, delivery: field('courier'),
  };
  form.querySelectorAll = () => [];
  form.querySelector = () => null;
  env.submit(form);
  await settle();

  assert.strictEqual(env.storage.get(CART_KEY), JSON.stringify([]),
    'конфликтная книга осталась в корзине');
  assert.ok(env.nodes['[data-cart-body]'][0].innerHTML.includes('Корзина пуста'),
    'витрина осталась на форме заказа после 409');
  assert.ok(lastToast(env).includes('зарезервирована'), 'причина 409 не показана');
});


