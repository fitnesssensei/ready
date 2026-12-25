/* ============================================================
   Автотесты слоя API для броней книг: node --test tests/
   Проверяют assets/js/api.js: токен браузера X-Client-Token,
   GET/POST /api/reservations/, DELETE /api/reservations/<id>/.
   Сеть подменяется стабом fetch, зависимостей нет.
   ============================================================ */

const { test } = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const API_JS = path.join(__dirname, '..', 'assets', 'js', 'api.js');

// Простое localStorage-хранилище для проверки токена браузера
function makeStore(initial = {}) {
  const map = new Map(Object.entries(initial));
  return {
    getItem: (key) => (map.has(key) ? map.get(key) : null),
    setItem: (key, value) => { map.set(key, String(value)); },
    removeItem: (key) => { map.delete(key); },
    dump: () => Object.fromEntries(map.entries()),
  };
}

// Окружение api.js: window + localStorage + document.cookie + fetch-стаб
function loadApi(options = {}) {
  const calls = [];
  const store = options.store || makeStore();
  const sandbox = {
    window: { localStorage: store },
    document: { cookie: options.cookie || '' },
    fetch: (url, config) => {
      calls.push({ url, config });
      const answer = options.answer ? options.answer(url, config) : { body: {}, status: 200, ok: true };
      return Promise.resolve({
        ok: answer.ok !== false,
        status: answer.status || 200,
        json: () => Promise.resolve(answer.body || {}),
      });
    },
  };
  sandbox.window.window = sandbox.window;
  vm.runInNewContext(fs.readFileSync(API_JS, 'utf8'), sandbox, { filename: 'api.js' });
  return { api: sandbox.window.GORY_KNIG_API, calls, store };
}

test('api броней: методы броней и токена опубликованы', () => {
  const { api } = loadApi();
  ['loadReservations', 'reserveBook', 'releaseBook', 'clientToken'].forEach((name) => {
    assert.strictEqual(typeof api[name], 'function', 'нет метода ' + name);
  });
});

test('api броней: токен браузера создаётся один раз и сохраняется в localStorage', () => {
  const store = makeStore();
  const { api } = loadApi({ store });

  const first = api.clientToken();
  const second = api.clientToken();

  assert.match(first, /^[A-Za-z0-9._-]{8,64}$/, 'токен не проходит проверку сервера');
  assert.strictEqual(first, second, 'повторный вызов должен возвращать тот же токен');
  assert.strictEqual(store.getItem('gory-knig:client:v1'), first, 'токен не сохранён в localStorage');
});

test('api броней: готовый токен из localStorage переиспользуется', () => {
  const store = makeStore({ 'gory-knig:client:v1': 'saved-browser-token' });
  const { api } = loadApi({ store });

  assert.strictEqual(api.clientToken(), 'saved-browser-token');
});

test('api броней: loadReservations запрашивает /api/reservations/ с токеном', async () => {
  const store = makeStore({ 'gory-knig:client:v1': 'browser-token-aaaa' });
  const { api, calls } = loadApi({
    store,
    answer: () => ({
      body: { results: [{ book_id: 5, reserved: true, mine: true, expires_at: '2026-12-25T13:00:00+00:00' }] },
    }),
  });

  const rows = await api.loadReservations();

  assert.strictEqual(calls.length, 1);
  assert.strictEqual(calls[0].url, '/api/reservations/');
  assert.strictEqual(calls[0].config.method || 'GET', 'GET');
  assert.strictEqual(calls[0].config.cache, 'no-store');
  assert.strictEqual(calls[0].config.headers['X-Client-Token'], 'browser-token-aaaa');
  assert.strictEqual(rows.length, 1);
  assert.strictEqual(rows[0].book_id, 5);
  assert.strictEqual(rows[0].mine, true);
});

test('api броней: reserveBook шлёт POST с CSRF и X-Client-Token', async () => {
  const store = makeStore({ 'gory-knig:client:v1': 'browser-token-aaaa' });
  const { api, calls } = loadApi({
    store,
    cookie: 'csrftoken=token123',
    answer: () => ({
      body: { book_id: 42, reserved: true, mine: true, expires_at: '2026-12-25T13:00:00+00:00' },
      status: 201,
    }),
  });

  const result = await api.reserveBook('42');

  assert.strictEqual(calls.length, 1);
  assert.strictEqual(calls[0].url, '/api/reservations/');
  assert.strictEqual(calls[0].config.method, 'POST');
  assert.strictEqual(calls[0].config.headers['X-CSRFToken'], 'token123');
  assert.strictEqual(calls[0].config.headers['X-Client-Token'], 'browser-token-aaaa');
  assert.strictEqual(JSON.parse(calls[0].config.body).book_id, 42);
  assert.strictEqual(result.book_id, 42);
});

test('api броней: reserveBook отклоняет нечисловой id без запроса', async () => {
  const { api, calls } = loadApi();
  await assert.rejects(() => api.reserveBook('abc'));
  assert.strictEqual(calls.length, 0, 'некорректный id не должен уходить на сервер');
});

test('api броней: releaseBook шлёт DELETE с токеном и CSRF', async () => {
  const store = makeStore({ 'gory-knig:client:v1': 'browser-token-aaaa' });
  const { api, calls } = loadApi({
    store,
    cookie: 'csrftoken=token123',
    answer: () => ({ body: { book_id: 42, released: true } }),
  });

  await api.releaseBook(42);

  assert.strictEqual(calls.length, 1);
  assert.strictEqual(calls[0].url, '/api/reservations/42/');
  assert.strictEqual(calls[0].config.method, 'DELETE');
  assert.strictEqual(calls[0].config.headers['X-CSRFToken'], 'token123');
  assert.strictEqual(calls[0].config.headers['X-Client-Token'], 'browser-token-aaaa');
});

test('api броней: releaseBook для нечислового id не шлёт запрос', async () => {
  const { api, calls } = loadApi();
  const result = await api.releaseBook('нет');
  assert.strictEqual(calls.length, 0);
  assert.strictEqual(result.released, false);
});

test('api броней: ошибка 409 book_reserved доходит с кодом и статусом', async () => {
  const { api } = loadApi({
    answer: () => ({ ok: false, status: 409, body: { error: 'book_reserved', detail: 'Книга уже зарезервирована другим покупателем.' } }),
  });

  await assert.rejects(
    () => api.reserveBook(5),
    (error) => {
      assert.strictEqual(error.code, 'book_reserved');
      assert.strictEqual(error.status, 409);
      assert.match(error.message, /зарезервирована/);
      return true;
    }
  );
});

test('api броней: заказ тоже несёт X-Client-Token владельца брони', async () => {
  const store = makeStore({ 'gory-knig:client:v1': 'browser-token-aaaa' });
  const { api, calls } = loadApi({ store, answer: () => ({ body: { number: 'GK-000001', total: 1000 } }) });

  await api.sendOrder({ name: 'Анна', phone: '+79000000000', items: [{ id: 5, qty: 1 }] });

  assert.strictEqual(calls[0].config.headers['X-Client-Token'], 'browser-token-aaaa');
});

test('api броней: обрезанный список броней не применяется молча', async () => {
  const { api } = loadApi({
    answer: () => ({ body: { results: [], truncated: true } }),
  });

  await assert.rejects(
    () => api.loadReservations(),
    /активных броней/,
    'неполный список броней должен отклоняться, а не очищать статусы'
  );
});
