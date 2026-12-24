/* ============================================================
   Автотесты рекомендаций витрины: node --test tests/
   Карточка книги: лента «Похожие книги» внизу модального окна.
   Корзина: лента «Смотрите также» внизу корзины.
   Сеть подменяется подставным window.GORY_KNIG_API, DOM — стабом
   tests/helpers/dom.js. Пустой ответ и ошибка сети блок не показывают.
   ============================================================ */

const { test } = require('node:test');
const assert = require('node:assert');

const { makeElement, createSandbox } = require('./helpers/dom');

const CART_KEY = 'gory-knig:cart:v1';
const FAVS_KEY = 'gory-knig:favs:v1';

// Книга в формате адаптера assets/js/api.js (mapBook)
function makeBook(overrides = {}) {
  return Object.assign({
    id: '101',
    title: 'Источник',
    author: 'Иван Бунин',
    year: 1915,
    publisher: 'Издательство',
    place: '',
    pages: 200,
    binding: 'Твёрдый переплёт',
    condition: 'Отличная',
    category: 'Классики литературы',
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

// Подставной API: каталог из одной-двух книг и ответы рекомендаций
function makeApi(options = {}) {
  const calls = { recommendations: [], cart: [], single: [] };
  const books = options.books || [makeBook()];
  return {
    calls,
    clearCache() {},
    loadBooks() {
      return Promise.resolve({ books: books.slice(), count: books.length, page: 1, pages: 1 });
    },
    loadFilters() {
      return Promise.resolve({
        categories: [{ value: 'all', label: 'Все книги', count: books.length }],
        conditions: [],
        authors: [],
      });
    },
    loadBook(id) {
      calls.single.push(id);
      return Promise.resolve(options.singleBook || null);
    },
    loadRecommendations(id, limit) {
      calls.recommendations.push({ id, limit });
      if (options.rejectRecommendations) return Promise.reject(new Error('нет связи'));
      return Promise.resolve(options.recommendations || []);
    },
    loadCartRecommendations(ids, limit) {
      calls.cart.push({ ids: ids.slice(), limit });
      if (options.rejectCart) return Promise.reject(new Error('нет связи'));
      return Promise.resolve(options.cartRecommendations || []);
    },
    sendOrder() { return Promise.resolve({ number: 'GK-1', total: 0 }); },
    subscribe() { return Promise.resolve({}); },
  };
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

// Витрина в режиме API: модалка книги + корзина + слот рекомендаций
function createShopEnv(api, options = {}) {
  const slot = options.slot || makeElement({ hidden: true });
  const cartSlot = options.cartSlot || makeElement({ hidden: true });
  const nodes = {
    '[data-modal]': [makeElement({ query: { '.modal__close': makeElement() } })],
    '[data-modal-content]': [makeElement()],
    '[data-recommendations]': [slot],
    '[data-cart-recs]': [cartSlot],
    '[data-catalog]': [makeElement()],
    '[data-count]': [makeElement()],
    '[data-catalog-status]': [makeElement()],
    '[data-catalog-more]': [makeElement()],
    '[data-cart-body]': [makeElement()],
    '[data-cart-foot]': [makeElement()],
    '[data-cart-count]': [makeElement()],
    '[data-fav-count]': [makeElement()],
    '[data-fav-body]': [makeElement()],
    '[data-fav-foot]': [makeElement()],
    '[data-search]': [makeElement()],
    '[data-sort]': [makeElement()],
    '[data-category-list]': [makeElement({ attrs: { 'data-category-list': 'side' } })],
    '[data-condition-list]': [makeElement()],
    '[data-author-list]': [makeElement()],
    '[data-toasts]': [makeElement()],
    ...(options.nodes || {}),
  };
  const env = createSandbox({
    nodes,
    catalog: false,
    storage: options.storage || {},
    window: { GORY_KNIG_API: api },
  });
  env.slot = slot;
  env.cartSlot = cartSlot;
  return env;
}

// Слот рекомендаций «привязан» к открытой книге (как после openModal)
function slotFor(slot, id) {
  slot.setAttribute('data-recommendations', id);
  return slot;
}

test('карточка: рекомендации рисуются лентой внизу окна книги', async () => {
  const recOk = makeBook({ id: '203', title: 'Похожая в наличии', price: 44000 });
  const recSold = makeBook({ id: '204', title: 'Похожая проданная', price: 43000, stock: 0 });
  const api = makeApi({ books: [makeBook()], recommendations: [recOk, recSold] });
  const env = createShopEnv(api);
  await flush();

  slotFor(env.slot, '101');
  env.click(clickTarget('[data-open-book]', { openBook: '101' }));
  await flush();

  assert.deepStrictEqual(api.calls.recommendations, [{ id: '101', limit: 15 }],
    'запрос рекомендаций ушёл с другим id или лимитом');
  assert.strictEqual(env.slot.hidden, false, 'слот рекомендаций остался скрыт');
  const html = env.slot.innerHTML;
  assert.ok(html.includes('<h3 class="recs__title">Похожие книги</h3>'), 'нет заголовка блока');
  assert.ok(html.includes('class="recs__track"'), 'нет ленты карточек');
  assert.ok(html.includes('data-open-book="203"'), 'нет карточки рекомендации');
  assert.ok(html.includes('Похожая в наличии'));
  assert.ok(html.includes('44 000'), 'нет цены рекомендации');
  assert.ok(html.includes('<span class="rec-card__sold">Продано</span>'),
    'у проданной рекомендации нет плашки «Продано»');

  // Слот рекомендаций стоит в самом низу карточки, после подписи о доставке
  const modalHtml = env.nodes['[data-modal-content]'][0].innerHTML;
  assert.ok(modalHtml.includes('class="recs recs--detail"'), 'в карточке нет слота рекомендаций');
  assert.ok(modalHtml.indexOf('book-detail__note') < modalHtml.indexOf('recs--detail'),
    'слот рекомендаций должен быть внизу карточки');
});

test('карточка: пустой ответ — блок рекомендаций остаётся скрытым', async () => {
  const api = makeApi({ books: [makeBook()], recommendations: [] });
  const env = createShopEnv(api);
  await flush();

  slotFor(env.slot, '101');
  env.click(clickTarget('[data-open-book]', { openBook: '101' }));
  await flush();

  assert.strictEqual(api.calls.recommendations.length, 1, 'запрос рекомендаций не ушёл');
  assert.strictEqual(env.slot.hidden, true, 'пустой блок рекомендаций показан');
  assert.strictEqual(env.slot.innerHTML, '');
});

test('карточка: ошибка сети — блок скрыт, витрина работает дальше', async () => {
  const api = makeApi({ books: [makeBook()], rejectRecommendations: true });
  const env = createShopEnv(api);
  await flush();

  slotFor(env.slot, '101');
  env.click(clickTarget('[data-open-book]', { openBook: '101' }));
  await flush();

  assert.strictEqual(env.slot.hidden, true, 'при ошибке сети блок рекомендаций показан');
  const modalHtml = env.nodes['[data-modal-content]'][0].innerHTML;
  assert.ok(modalHtml.includes('Источник'), 'карточка книги не открылась при сбое рекомендаций');
});

test('карточка: повторное открытие книги берёт рекомендации из кэша', async () => {
  const api = makeApi({
    books: [makeBook()],
    recommendations: [makeBook({ id: '203', title: 'Похожая' })],
  });
  const env = createShopEnv(api);
  await flush();

  slotFor(env.slot, '101');
  env.click(clickTarget('[data-open-book]', { openBook: '101' }));
  await flush();
  env.click(clickTarget('[data-open-book]', { openBook: '101' }));
  await flush();

  assert.strictEqual(api.calls.recommendations.length, 1, 'рекомендации запрошены повторно');
  assert.ok(env.slot.innerHTML.includes('Похожая'), 'лента пропала при повторном открытии');
});

test('карточка: клик по рекомендации открывает эту книгу без лишнего запроса', async () => {
  const api = makeApi({
    books: [makeBook()],
    recommendations: [makeBook({ id: '203', title: 'Похожая книга' })],
  });
  const env = createShopEnv(api);
  await flush();

  slotFor(env.slot, '101');
  env.click(clickTarget('[data-open-book]', { openBook: '101' }));
  await flush();

  // Книга из ленты уже в byId — карточка открывается сразу
  env.click(clickTarget('[data-open-book]', { openBook: '203' }));
  await flush();

  const modalHtml = env.nodes['[data-modal-content]'][0].innerHTML;
  assert.ok(modalHtml.includes('Похожая книга'), 'рекомендованная книга не открылась');
  assert.deepStrictEqual(api.calls.single, [], 'лишний запрос книги по id');
});

test('карточка: названия и авторы рекомендаций экранируются', async () => {
  const api = makeApi({
    books: [makeBook()],
    recommendations: [makeBook({
      id: '203',
      title: '<img src=x onerror=alert(1)>',
      author: '<b>Автор</b>',
    })],
  });
  const env = createShopEnv(api);
  await flush();

  slotFor(env.slot, '101');
  env.click(clickTarget('[data-open-book]', { openBook: '101' }));
  await flush();

  const html = env.slot.innerHTML;
  assert.ok(html.includes('&lt;img src=x onerror=alert(1)&gt;'), 'название не экранировано');
  assert.ok(!html.includes('<img src=x'), 'в ленту попал сырой HTML из названия');
  assert.ok(html.includes('&lt;b&gt;Автор&lt;/b&gt;'), 'автор не экранирован');
});

test('карточка: книги нет в каталоге — догружается по id из API', async () => {
  const api = makeApi({
    books: [makeBook()],
    singleBook: makeBook({ id: '777', title: 'Книга по ссылке' }),
  });
  const env = createShopEnv(api);
  await flush();

  slotFor(env.slot, '777');
  env.click(clickTarget('[data-open-book]', { openBook: '777' }));
  await flush();
  await flush();

  assert.strictEqual(api.calls.single.join(','), '777', 'книга не запрошена по id');
  assert.ok(env.nodes['[data-modal-content]'][0].innerHTML.includes('Книга по ссылке'),
    'карточка книги, которой нет в каталоге, не открылась');
});

test('карточка: ответ по прошлой книге не попадает в открытую другую', async () => {
  const pending = {};
  const api = makeApi({
    books: [makeBook(), makeBook({ id: '102', title: 'Вторая книга' })],
  });
  api.loadRecommendations = function (id) {
    return new Promise((resolve) => { pending[id] = resolve; });
  };
  const env = createShopEnv(api);
  await flush();

  slotFor(env.slot, '101');
  env.click(clickTarget('[data-open-book]', { openBook: '101' }));
  await flush();
  // Открыли другую книгу, пока ответ по первой ещё не пришёл
  slotFor(env.slot, '102');
  env.click(clickTarget('[data-open-book]', { openBook: '102' }));
  await flush();

  pending['101']([makeBook({ id: '901', title: 'Чужая рекомендация' })]);
  await flush();
  assert.strictEqual(env.slot.hidden, true, 'ответ по первой книге заполнил чужой слот');

  pending['102']([makeBook({ id: '902', title: 'Своя рекомендация' })]);
  await flush();
  assert.strictEqual(env.slot.hidden, false);
  assert.ok(env.slot.innerHTML.includes('Своя рекомендация'));
  assert.ok(!env.slot.innerHTML.includes('Чужая рекомендация'));
});

test('корзина: внизу лента «Смотрите также» по книгам корзины', async () => {
  const api = makeApi({
    books: [makeBook(), makeBook({ id: '102', title: 'Вторая книга', price: 1000 })],
    cartRecommendations: [makeBook({ id: '303', title: 'Похожая на корзину', price: 45000 })],
  });
  const env = createShopEnv(api, {
    storage: { [CART_KEY]: JSON.stringify(['102', '101']), [FAVS_KEY]: '[]' },
  });
  await flush();
  await flush();

  assert.strictEqual(api.calls.cart.length, 1, 'рекомендации корзины не запрошены');
  assert.strictEqual(api.calls.cart[0].ids.join(','), '101,102',
    'id корзины должны идти по возрастанию — один ключ кэша на набор');
  assert.strictEqual(api.calls.cart[0].limit, 15);
  assert.strictEqual(env.cartSlot.hidden, false, 'слот рекомендаций корзины скрыт');
  const html = env.cartSlot.innerHTML;
  assert.ok(html.includes('<h3 class="recs__title">Смотрите также</h3>'),
    'нет заголовка блока в корзине');
  assert.ok(html.includes('Похожая на корзину'), 'нет карточки рекомендации в корзине');
  assert.ok(env.nodes['[data-cart-body]'][0].innerHTML.includes('class="recs recs--cart"'),
    'лента рекомендаций не добавляется в конец тела корзины');
});

test('корзина: пустая корзина — рекомендации не запрашиваются', async () => {
  const api = makeApi({ books: [makeBook()] });
  const env = createShopEnv(api);
  await flush();
  await flush();

  assert.strictEqual(api.calls.cart.length, 0, 'для пустой корзины ушёл запрос рекомендаций');
  assert.strictEqual(env.cartSlot.hidden, true);
});

test('корзина: ошибка сети — лента скрыта, корзина работает', async () => {
  const api = makeApi({ books: [makeBook()], rejectCart: true });
  const env = createShopEnv(api, {
    storage: { [CART_KEY]: JSON.stringify(['101']), [FAVS_KEY]: '[]' },
  });
  await flush();
  await flush();

  assert.strictEqual(api.calls.cart.length, 1);
  assert.strictEqual(env.cartSlot.hidden, true, 'при ошибке сети лента в корзине показана');
  const foot = env.nodes['[data-cart-foot]'][0].innerHTML;
  assert.ok(foot.includes('Оформить заказ'), 'корзина перестала рисоваться при сбое рекомендаций');
});

test('карточка: обновление каталога сбрасывает кэш рекомендаций', async () => {
  const api = makeApi({
    books: [makeBook()],
    recommendations: [makeBook({ id: '203', title: 'Похожая' })],
  });
  const env = createShopEnv(api);
  await flush();

  slotFor(env.slot, '101');
  env.click(clickTarget('[data-open-book]', { openBook: '101' }));
  await flush();
  assert.strictEqual(api.calls.recommendations.length, 1);

  // Смена фильтра → новый каталог с сервера → кэш лент сбрасывается
  env.click(clickTarget('[data-category]', { category: 'classic' }));
  await flush();
  env.click(clickTarget('[data-open-book]', { openBook: '101' }));
  await flush();

  assert.strictEqual(api.calls.recommendations.length, 2,
    'после обновления каталога рекомендации взяты из старого кэша');
});

test('корзина: ответ для старого набора книг не попадает в новый', async () => {
  const pending = {};
  const api = makeApi({
    books: [makeBook(), makeBook({ id: '102', title: 'Вторая книга', price: 1000 })],
  });
  api.loadCartRecommendations = function (ids) {
    const key = ids.join(',');
    return new Promise((resolve) => { pending[key] = resolve; });
  };
  const env = createShopEnv(api, {
    storage: { [CART_KEY]: JSON.stringify(['101']), [FAVS_KEY]: '[]' },
  });
  await flush();
  await flush();
  assert.ok(pending['101'], 'запрос рекомендаций корзины не ушёл');

  // В корзину добавили вторую книгу, пока ответ по первой ещё в пути
  env.click(clickTarget('[data-add]', { add: '102' }));
  await flush();
  assert.ok(pending['101,102'], 'новый набор id не запросил рекомендации');

  pending['101']([makeBook({ id: '901', title: 'Старая лента' })]);
  await flush();
  assert.ok(!env.cartSlot.innerHTML.includes('Старая лента'),
    'ответ для старого набора заполнил ленту корзины');

  pending['101,102']([makeBook({ id: '902', title: 'Новая лента' })]);
  await flush();
  assert.ok(env.cartSlot.innerHTML.includes('Новая лента'), 'лента для нового набора не пришла');
});
