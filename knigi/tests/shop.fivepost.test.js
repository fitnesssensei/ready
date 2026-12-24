/* ============================================================
   5Post на витрине: пункт доставки, виджет/запасной список точек,
   валидация, payload заказа и экран «Спасибо».
   Сеть подменяется подставным GORY_KNIG_API (как в shop.api.test.js).
   ============================================================ */

const { test } = require('node:test');
const assert = require('node:assert');

const { createSandbox, makeElement } = require('./helpers/dom');

const CART_KEY = 'gory-knig:cart:v1';
const POINT_1 = {
  id: 'point-1', name: 'Постамат Пятёрочка',
  full_address: 'Сочи, ул. Ленина, 1', city: 'Сочи',
  type: 'POSTAMAT', type_label: 'Постамат',
  work_hours: [{ day: 'MON', opensAt: '08:00:00', closesAt: '22:00:00' }],
};
const POINT_2 = {
  id: 'point-2', name: 'ПВЗ Адлер',
  full_address: 'Сочи, ул. Мира, 2', city: 'Сочи',
  type: 'ISSUE_POINT', type_label: 'Пункт выдачи',
};

function flush(rounds = 6) {
  let chain = Promise.resolve();
  for (let i = 0; i < rounds; i += 1) {
    chain = chain.then(() => new Promise((resolve) => setImmediate(resolve)));
  }
  return chain;
}

function makeApi(options = {}) {
  const calls = { config: 0, points: [], orders: [], books: [], filters: 0, cacheCleared: 0 };
  const book = {
    id: '101', title: 'Книга из БД', author: 'Автор', year: 2020,
    condition: 'Хорошая', price: 42000, stock: 1,
    cover: { bg: '', fg: '', accent: '', pattern: '', mark: '' },
    photos: [], thumbs: [], rare: false,
  };
  return {
    calls,
    loadBooks(state, page, pageSize) {
      calls.books.push({ state: Object.assign({}, state), page, pageSize });
      return Promise.resolve({ books: [book], count: 1, page: 1, pages: 1 });
    },
    loadBook() { return Promise.resolve(null); },
    loadFilters() {
      calls.filters += 1;
      return Promise.resolve({
        categories: [{ value: 'all', label: 'Все книги', count: 1 }],
        conditions: [{ value: 'good', label: 'Хорошая', count: 1 }],
        authors: [{ value: 'all', label: 'Все авторы', count: 1 }],
      });
    },
    loadFivePostConfig() {
      calls.config += 1;
      if (options.rejectConfig) return Promise.reject(new Error('config unavailable'));
      return Promise.resolve(options.config || {
        enabled: true, widget_api_key: '', widget_script_url: '',
        points_url: '/api/delivery/fivepost/points/',
      });
    },
    loadFivePostPoints(params) {
      calls.points.push(Object.assign({}, params));
      if (options.rejectPoints) return Promise.reject(new Error('HTTP 500'));
      if (options.pointsHandler) return options.pointsHandler(params);
      return Promise.resolve({
        count: (options.points || [POINT_1, POINT_2]).length,
        results: options.points || [POINT_1, POINT_2],
      });
    },
    sendOrder(payload) {
      calls.orders.push(payload);
      if (options.rejectOrder) return Promise.reject(new Error('Книга недоступна'));
      return Promise.resolve(options.orderResponse || { number: 'GK-000042', total: 42000 });
    },
    subscribe(email) { return Promise.resolve({ email, created: true }); },
    clearCache() { calls.cacheCleared += 1; },
  };
}

function createFivepostEnv(api, options = {}) {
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
    '[data-category-list]': [makeElement()],
    '[data-author-list]': [makeElement()],
    '[data-toasts]': [makeElement()],
    '[data-fivepost]': [makeElement()],
    '[data-fivepost-points]': [makeElement()],
    '[data-fivepost-widget]': [makeElement()],
    '[data-fivepost-list]': [makeElement()],
    '[data-fivepost-error]': [makeElement()],
    'input[name="fivepost_point_id"]': [makeElement()],
    ...(options.nodes || {}),
  };
  return createSandbox({
    nodes,
    storage: options.storage || { [CART_KEY]: JSON.stringify(['101']) },
    catalog: false,
    window: Object.assign({ GORY_KNIG_API: api }, options.window || {}),
    byId: options.byId || {},
    singles: options.singles || {},
  });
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

function makeCheckoutForm(values = {}) {
  const field = (value) => ({ value, focus() {} });
  const form = makeElement({ matches: ['[data-checkout-form]'] });
  form.elements = {
    name: field('Иван'),
    phone: field('+7 999 123-45-67'),
    email: field('ivan@example.ru'),
    agree: { checked: true },
    delivery: field('courier'),
    ...values,
  };
  form.querySelectorAll = () => [];
  form.querySelector = () => null;
  return form;
}
test('5Post: при выключенном флаге пункта и блока нет', async () => {
  const api = makeApi({
    config: { enabled: false, widget_api_key: '', widget_script_url: '' },
  });
  const env = createFivepostEnv(api);
  await flush();

  env.click(clickTarget('[data-checkout]'));
  const html = env.nodes['[data-cart-body]'][0].innerHTML;
  assert.ok(html.includes('name="delivery"'), 'нет выбора способа доставки');
  assert.ok(!html.includes('value="fivepost"'), 'пункт 5Post показан при выключенном флаге');
  assert.ok(!html.includes('data-fivepost'), 'блок 5Post показан при выключенном флаге');
  assert.strictEqual(api.calls.points.length, 0, 'точки не должны запрашиваться');
});

test('5Post: при включённом флаге показывается пункт и запасной список', async () => {
  const api = makeApi();
  const env = createFivepostEnv(api);
  await flush();

  env.click(clickTarget('[data-checkout]'));
  const html = env.nodes['[data-cart-body]'][0].innerHTML;
  assert.ok(html.includes('value="fivepost"'), 'нет пункта 5Post в доставке');
  assert.ok(html.includes('5Post: постамат или ПВЗ'), 'нет понятной подписи пункта');
  assert.ok(html.includes('data-fivepost'), 'нет блока выбора точки');
  assert.ok(html.includes('data-fivepost hidden'), 'блок 5Post должен быть скрыт до выбора');

  // Выбрали 5Post — блок показан, точки загружены с городом по умолчанию
  env.change(makeElement({ matches: ['[data-delivery]'], value: 'fivepost' }));
  await flush();
  assert.strictEqual(env.nodes['[data-fivepost]'][0].hidden, false, 'блок не показан');
  assert.strictEqual(api.calls.points.length, 1, 'точки не запрошены');
  assert.strictEqual(api.calls.points[0].city, 'Сочи');
  assert.strictEqual(api.calls.points[0].q, '');
  const pointsHtml = env.nodes['[data-fivepost-points]'][0].innerHTML;
  assert.ok(pointsHtml.includes('Постамат Пятёрочка'), 'нет названия точки');
  assert.ok(pointsHtml.includes('Сочи, ул. Ленина, 1'), 'нет адреса точки');
  assert.ok(pointsHtml.includes('data-fivepost-point'), 'нет radio выбора точки');
  assert.ok(pointsHtml.includes('Постамат'), 'нет типа точки');
});

test('5Post: без выбранной точки заказ не отправляется', async () => {
  const api = makeApi();
  const env = createFivepostEnv(api);
  await flush();
  env.click(clickTarget('[data-checkout]'));
  env.change(makeElement({ matches: ['[data-delivery]'], value: 'fivepost' }));
  await flush();

  const field = (value) => ({ value, focus() {} });
  env.submit(makeCheckoutForm({
    delivery: field('fivepost'),
    fivepost_point_id: field(''),
  }));
  await flush();

  assert.ok(lastToast(env).includes('Выберите пункт выдачи 5Post'), 'нет подсказки о точке');
  assert.strictEqual(api.calls.orders.length, 0, 'заказ без точки ушёл на сервер');
  assert.strictEqual(env.storage.get(CART_KEY), JSON.stringify(['101']));
  const block = env.nodes['[data-fivepost]'][0];
  assert.ok(block.classList.contains('is-invalid'), 'блок не подсвечен как ошибочный');
  assert.strictEqual(block.getAttribute('aria-invalid'), 'true', 'нет aria-invalid');
  assert.strictEqual(block.focused, true, 'фокус не переведён на блок точки');
  assert.ok(
    env.nodes['[data-fivepost-error]'][0].textContent.includes('Выберите пункт выдачи 5Post'),
    'текст ошибки не попал в aria-describedby'
  );
});

test('5Post: выбранная точка уходит в payload, экран «Спасибо» показывает адрес и трек', async () => {
  const api = makeApi({
    orderResponse: {
      number: 'GK-000042', total: 42000,
      delivery: {
        code: 'fivepost',
        point: {
          id: 'point-1', name: 'Постамат Пятёрочка',
          address: 'Сочи, ул. Мира, 1', city: 'Сочи', type: 'POSTAMAT',
        },
      },
      track: 'TRK-1',
    },
  });
  const env = createFivepostEnv(api);
  await flush();
  env.click(clickTarget('[data-checkout]'));
  env.change(makeElement({ matches: ['[data-delivery]'], value: 'fivepost' }));
  await flush();

  env.change(makeElement({ matches: ['[data-fivepost-point]'], value: 'point-1' }));
  const hidden = env.nodes['input[name="fivepost_point_id"]'][0];
  assert.strictEqual(hidden.value, 'point-1', 'id точки не попал в скрытое поле');

  const field = (value) => ({ value, focus() {} });
  env.submit(makeCheckoutForm({
    delivery: field('fivepost'),
    fivepost_point_id: field(hidden.value),
  }));
  await flush();

  assert.strictEqual(api.calls.orders.length, 1, 'заказ не отправлен');
  const payload = api.calls.orders[0];
  assert.strictEqual(payload.delivery, 'fivepost');
  assert.strictEqual(payload.fivepost_point_id, 'point-1');
  const done = env.nodes['[data-cart-body]'][0].innerHTML;
  assert.ok(done.includes('Доставка: 5Post'), 'нет строки доставки 5Post');
  assert.ok(done.includes('Сочи, ул. Мира, 1'), 'нет адреса пункта на экране «Спасибо»');
  assert.ok(
    done.includes('https://fivepost.ru/tracking?id=TRK-1'),
    'нет ссылки на отслеживание 5Post'
  );
});

test('5Post: виджет карты сохраняет выбранную точку и передаёт её id', async () => {
  let widgetOptions = null;
  function FakeMap(options) {
    widgetOptions = options;
    this.destroyed = false;
    this.destroy = () => { this.destroyed = true; };
  }
  const api = makeApi({
    config: {
      enabled: true, widget_api_key: 'widget-key',
      widget_script_url: 'https://fivepost.ru/static/widget.js',
    },
  });
  const info = makeElement();
  const env = createFivepostEnv(api, {
    window: { fivepost: { PickupPointsMap: FakeMap } },
    nodes: { '#fivepost-map': [makeElement()] },
    byId: { 'fivepost-point-info': info },
  });
  await flush();
  env.click(clickTarget('[data-checkout]'));
  env.change(makeElement({ matches: ['[data-delivery]'], value: 'fivepost' }));
  await flush();

  assert.ok(widgetOptions, 'виджет карты не создан');
  assert.strictEqual(widgetOptions.apikey, 'widget-key');
  assert.strictEqual(widgetOptions.target, '#fivepost-map');

  widgetOptions.onSelectPoint({
    id: 'point-1', name: 'Постамат Пятёрочка',
    fullAddress: 'Сочи, ул. Мира, 1', address: { city: 'Сочи' },
  });
  assert.strictEqual(
    env.nodes['input[name="fivepost_point_id"]'][0].value, 'point-1',
    'виджет не записал id точки в скрытое поле'
  );
  assert.ok(info.innerHTML.includes('Постамат Пятёрочка'), 'нет названия в панели точки');
  assert.ok(info.innerHTML.includes('Сочи, ул. Мира, 1'), 'нет адреса в панели точки');

  const field = (value) => ({ value, focus() {} });
  env.submit(makeCheckoutForm({
    delivery: field('fivepost'),
    fivepost_point_id: field(env.nodes['input[name="fivepost_point_id"]'][0].value),
  }));
  await flush();
  assert.strictEqual(api.calls.orders.length, 1, 'заказ не отправлен');
  assert.strictEqual(api.calls.orders[0].fivepost_point_id, 'point-1');
});

test('5Post: ошибка загрузки скрипта виджета включает запасной список', async () => {
  const api = makeApi({
    config: {
      enabled: true, widget_api_key: 'widget-key',
      widget_script_url: 'https://fivepost.ru/static/widget.js',
    },
  });
  const env = createFivepostEnv(api);
  await flush();
  env.click(clickTarget('[data-checkout]'));
  env.change(makeElement({ matches: ['[data-delivery]'], value: 'fivepost' }));
  await flush();

  const script = env.document.body.children.find((node) => node.src);
  assert.ok(script, 'скрипт виджета не добавлен в DOM');
  script.onerror();
  await flush();

  assert.strictEqual(env.nodes['[data-fivepost-widget]'][0].hidden, true,
    'виджет не скрыт после ошибки');
  assert.strictEqual(env.nodes['[data-fivepost-list]'][0].hidden, false,
    'запасной список не показан после ошибки виджета');
  assert.strictEqual(api.calls.points.length, 1, 'запасной список не запросил точки');
  assert.ok(
    env.nodes['[data-fivepost-points]'][0].innerHTML.includes('Постамат Пятёрочка'),
    'точки не отрисованы в запасном списке'
  );
});


test('5Post: смена города и поиска идёт с debounce, старый ответ не перетирает новый', async () => {
  const pending = [];
  const api = makeApi({
    pointsHandler: (params) => new Promise((resolve, reject) => {
      pending.push({ params, resolve, reject });
    }),
  });
  const env = createFivepostEnv(api);
  await flush();
  env.click(clickTarget('[data-checkout]'));
  env.change(makeElement({ matches: ['[data-delivery]'], value: 'fivepost' }));
  await flush();
  assert.strictEqual(pending.length, 1, 'первый запрос точек не ушёл');

  env.input(makeElement({ matches: ['[data-fivepost-city]'], value: 'Москва' }));
  // До истечения debounce запроса нет
  assert.strictEqual(pending.length, 1, 'запрос ушёл без задержки');
  env.timers.flush();
  await flush();
  assert.strictEqual(pending.length, 2, 'запрос по новому городу не ушёл');
  assert.strictEqual(pending[1].params.city, 'Москва');

  // Второй (свежий) ответ пришёл раньше первого (устаревшего)
  pending[1].resolve({ count: 1, results: [POINT_2] });
  await flush();
  pending[0].resolve({ count: 1, results: [POINT_1] });
  await flush();

  const html = env.nodes['[data-fivepost-points]'][0].innerHTML;
  assert.ok(html.includes('ПВЗ Адлер'), 'свежий ответ не отрисован');
  assert.ok(!html.includes('Постамат Пятёрочка'), 'устаревший ответ перетёр свежий');
});

test('5Post: ошибка списка точек показывается с кнопкой повтора', async () => {
  const api = makeApi({ rejectPoints: true });
  const env = createFivepostEnv(api);
  await flush();
  env.click(clickTarget('[data-checkout]'));
  env.change(makeElement({ matches: ['[data-delivery]'], value: 'fivepost' }));
  await flush();

  const html = env.nodes['[data-fivepost-points]'][0].innerHTML;
  assert.ok(html.includes('Не удалось загрузить пункты 5Post'), 'нет сообщения об ошибке');
  assert.ok(html.includes('data-fivepost-retry'), 'нет кнопки «Повторить»');
  assert.strictEqual(env.nodes['[data-fivepost-points]'][0].innerHTML.includes('Постамат'), false);
});

test('5Post: старые способы доставки (курьер) работают без точки', async () => {
  const api = makeApi();
  const env = createFivepostEnv(api);
  await flush();
  env.click(clickTarget('[data-checkout]'));
  const field = (value) => ({ value, focus() {} });
  env.submit(makeCheckoutForm({ delivery: field('courier') }));
  await flush();

  assert.strictEqual(api.calls.orders.length, 1, 'заказ курьером не отправлен');
  assert.strictEqual(api.calls.orders[0].delivery, 'courier');
  assert.ok(!('fivepost_point_id' in api.calls.orders[0]),
    'курьерский заказ не должен содержать fivepost_point_id');
});

test('5Post: ошибка /config/ скрывает пункт доставки', async () => {
  const api = makeApi({ rejectConfig: true });
  const env = createFivepostEnv(api);
  await flush();
  env.click(clickTarget('[data-checkout]'));
  const html = env.nodes['[data-cart-body]'][0].innerHTML;
  assert.ok(!html.includes('value="fivepost"'), 'пункт 5Post показан при ошибке конфига');
  assert.ok(api.calls.config >= 1);
});

test('5Post: без URL/ключа виджета сразу используется запасной список', async () => {
  const api = makeApi();
  const env = createFivepostEnv(api);
  await flush();
  env.click(clickTarget('[data-checkout]'));
  env.change(makeElement({ matches: ['[data-delivery]'], value: 'fivepost' }));
  await flush();

  assert.strictEqual(env.document.body.children.length, 0,
    'скрипт виджета не должен подключаться без URL/ключа');
  const html = env.nodes['[data-cart-body]'][0].innerHTML;
  assert.ok(html.includes('data-fivepost-widget hidden'),
    'блок виджета должен быть скрыт без URL/ключа');
  assert.ok(!html.includes('data-fivepost-list hidden'),
    'запасной список должен быть виден без URL/ключа');
  assert.strictEqual(api.calls.points.length, 1, 'запасной список не загрузил точки');
});

test('5Post: офлайн-демо без API не показывает пункт 5Post', () => {
  const env = createSandbox({
    nodes: {
      '[data-catalog]': [makeElement()],
      '[data-count]': [makeElement()],
      '[data-cart-count]': [makeElement()],
      '[data-fav-count]': [makeElement()],
      '[data-cart-body]': [makeElement()],
      '[data-cart-foot]': [makeElement()],
      '[data-fav-body]': [makeElement()],
      '[data-fav-foot]': [makeElement()],
      '[data-toasts]': [makeElement()],
    },
    storage: { [CART_KEY]: JSON.stringify(['onegin']) },
  });
  env.click(clickTarget('[data-checkout]'));
  const html = env.nodes['[data-cart-body]'][0].innerHTML;
  assert.ok(!html.includes('value="fivepost"'), 'офлайн-демо показывает 5Post');
  assert.ok(html.includes('data-checkout-form'), 'форма заказа сломана в демо-режиме');
});

test('5Post: без трека ссылка не рисуется, fivepost_track поддерживается', async () => {
  const api = makeApi({ orderResponse: { number: 'GK-1', total: 42000 } });
  const env = createFivepostEnv(api);
  await flush();
  env.click(clickTarget('[data-checkout]'));
  env.change(makeElement({ matches: ['[data-delivery]'], value: 'fivepost' }));
  await flush();
  env.change(makeElement({ matches: ['[data-fivepost-point]'], value: 'point-1' }));
  const field = (value) => ({ value, focus() {} });
  env.submit(makeCheckoutForm({
    delivery: field('fivepost'),
    fivepost_point_id: field('point-1'),
  }));
  await flush();
  let done = env.nodes['[data-cart-body]'][0].innerHTML;
  assert.ok(done.includes('Доставка: 5Post'));
  assert.ok(!done.includes('fivepost.ru/tracking'), 'ссылка трека без трека');

  const env2 = createFivepostEnv(makeApi({
    orderResponse: { number: 'GK-2', total: 42000, fivepost_track: 'FP-2' },
  }));
  await flush();
  env2.click(clickTarget('[data-checkout]'));
  env2.change(makeElement({ matches: ['[data-delivery]'], value: 'fivepost' }));
  await flush();
  env2.change(makeElement({ matches: ['[data-fivepost-point]'], value: 'point-1' }));
  env2.submit(makeCheckoutForm({
    delivery: field('fivepost'),
    fivepost_point_id: field('point-1'),
  }));
  await flush();
  done = env2.nodes['[data-cart-body]'][0].innerHTML;
  assert.ok(done.includes('https://fivepost.ru/tracking?id=FP-2'),
    'fivepost_track не превратился в ссылку');
});

test('5Post: виджет пересоздаётся, если узел карты заменили после перерисовки', async () => {
  const instances = [];
  function FakeMap() {
    this.destroyed = false;
    this.destroy = () => { this.destroyed = true; };
    instances.push(this);
  }
  const api = makeApi({
    config: {
      enabled: true, widget_api_key: 'widget-key',
      widget_script_url: 'https://fivepost.ru/static/widget.js',
    },
  });
  const env = createFivepostEnv(api, {
    window: { fivepost: { PickupPointsMap: FakeMap } },
    nodes: { '#fivepost-map': [makeElement()] },
  });
  await flush();
  env.click(clickTarget('[data-checkout]'));
  env.change(makeElement({ matches: ['[data-delivery]'], value: 'fivepost' }));
  await flush();
  assert.strictEqual(instances.length, 1, 'первый виджет не создан');

  // Форма перерисовалась — в DOM новый узел карты
  env.nodes['#fivepost-map'] = [makeElement()];
  env.change(makeElement({ matches: ['[data-delivery]'], value: 'fivepost' }));
  await flush();

  assert.strictEqual(instances.length, 2, 'виджет не пересоздан на новом узле');
  assert.strictEqual(instances[0].destroyed, true, 'старый виджет не уничтожен');
});

test('5Post: поздний ответ /config/ сохраняет введённые контакты и доставку', async () => {
  let resolveConfig;
  const api = makeApi();
  api.loadFivePostConfig = () => new Promise((resolve) => { resolveConfig = resolve; });
  const env = createFivepostEnv(api);
  env.click(clickTarget('[data-checkout]'));

  const oldForm = makeElement({ matches: ['[data-checkout-form]'] });
  oldForm.elements = {
    name: { value: 'Анна' },
    phone: { value: '+7 900 000-00-00' },
    email: { value: 'anna@mail.ru' },
    agree: { checked: true },
    delivery: { value: 'post' },
  };
  // После renderCart в реальном DOM форма новая и пустая: стаб должен
  // вернуть новый узел, иначе тест не поймает потерю контактов
  const newForm = makeElement({ matches: ['[data-checkout-form]'] });
  newForm.elements = {
    name: { value: '' },
    phone: { value: '' },
    email: { value: '' },
    agree: { checked: false },
    delivery: { value: 'courier' },
  };
  const originalQuerySelector = env.document.querySelector;
  let formCalls = 0;
  env.document.querySelector = (selector) => {
    if (selector === '[data-checkout-form]') {
      formCalls += 1;
      return formCalls === 1 ? oldForm : newForm;
    }
    return originalQuerySelector(selector);
  };

  resolveConfig({ enabled: true, widget_api_key: '', widget_script_url: '' });
  await flush();

  assert.strictEqual(newForm.elements.name.value, 'Анна', 'имя стёрто');
  assert.strictEqual(newForm.elements.phone.value, '+7 900 000-00-00', 'телефон стёрт');
  assert.strictEqual(newForm.elements.email.value, 'anna@mail.ru', 'email стёрт');
  assert.strictEqual(newForm.elements.agree.checked, true, 'согласие сброшено');
  assert.strictEqual(newForm.elements.delivery.value, 'post', 'выбранная доставка сброшена');
  assert.ok(
    env.nodes['[data-cart-body]'][0].innerHTML.includes('value="fivepost"'),
    'после ответа конфига пункт 5Post не добавился'
  );
});

test('5Post: ответ старого запроса не рисуется в окне debounce', async () => {
  const pending = [];
  const api = makeApi({
    pointsHandler: (params) => new Promise((resolve, reject) => {
      pending.push({ params, resolve, reject });
    }),
  });
  const env = createFivepostEnv(api);
  await flush();
  env.click(clickTarget('[data-checkout]'));
  env.change(makeElement({ matches: ['[data-delivery]'], value: 'fivepost' }));
  await flush();
  assert.strictEqual(pending.length, 1);

  env.input(makeElement({ matches: ['[data-fivepost-city]'], value: 'Москва' }));
  // Ответ на старый запрос пришёл, пока новый ещё ждёт debounce
  pending[0].resolve({ count: 1, results: [POINT_1] });
  await flush();
  const during = env.nodes['[data-fivepost-points]'][0].innerHTML;
  assert.ok(!during.includes('Постамат Пятёрочка'),
    'ответ старого запроса отрисован в окне debounce');

  env.timers.flush();
  await flush();
  assert.strictEqual(pending.length, 2, 'новый запрос после debounce не ушёл');
  pending[1].resolve({ count: 1, results: [POINT_2] });
  await flush();
  const finalHtml = env.nodes['[data-fivepost-points]'][0].innerHTML;
  assert.ok(finalHtml.includes('ПВЗ Адлер'), 'свежий ответ не отрисован');
  assert.ok(!finalHtml.includes('Постамат Пятёрочка'), 'старый ответ остался в списке');
});

