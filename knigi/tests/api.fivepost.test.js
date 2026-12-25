/* ============================================================
   API-слой витрины: методы 5Post (конфиг и список точек).
   Сеть подменяется стабом fetch, зависимостей нет.
   ============================================================ */

const { test } = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const API_JS = path.join(__dirname, '..', 'assets', 'js', 'api.js');

function loadApi() {
  const calls = [];
  const sandbox = {
    window: {},
    document: { cookie: '' },
    fetch: (url, config) => {
      calls.push({ url, config });
      return Promise.resolve({
        ok: true, status: 200,
        json: () => Promise.resolve({ ok: true }),
      });
    },
  };
  sandbox.window.window = sandbox.window;
  vm.runInNewContext(fs.readFileSync(API_JS, 'utf8'), sandbox, { filename: 'api.js' });
  return { api: sandbox.window.GORY_KNIG_API, calls };
}

test('api 5Post: методы конфига и точек опубликованы', () => {
  const { api } = loadApi();
  assert.strictEqual(typeof api.loadFivePostConfig, 'function');
  assert.strictEqual(typeof api.loadFivePostPoints, 'function');
});

test('api 5Post: конфиг запрашивается с публичного эндпоинта', async () => {
  const { api, calls } = loadApi();
  await api.loadFivePostConfig();
  assert.strictEqual(calls.length, 1);
  assert.strictEqual(calls[0].url, '/api/delivery/fivepost/config/');
});

test('api 5Post: запрос точек передаёт город, поиск и лимит', async () => {
  const { api, calls } = loadApi();
  await api.loadFivePostPoints({ city: 'Сочи', q: 'Пятёрочка', limit: 10 });
  assert.strictEqual(calls.length, 1);
  const parsed = new URL(calls[0].url, 'https://example.test');
  assert.strictEqual(parsed.pathname, '/api/delivery/fivepost/points/');
  assert.strictEqual(parsed.searchParams.get('city'), 'Сочи');
  assert.strictEqual(parsed.searchParams.get('q'), 'Пятёрочка');
  assert.strictEqual(parsed.searchParams.get('limit'), '10');
});

test('api 5Post: пустой поиск не попадает в query, лимит по умолчанию 50', async () => {
  const { api, calls } = loadApi();
  await api.loadFivePostPoints({ city: 'Сочи', q: '' });
  const parsed = new URL(calls[0].url, 'https://example.test');
  assert.strictEqual(parsed.searchParams.get('city'), 'Сочи');
  assert.ok(!parsed.searchParams.has('q'), 'пустой q ушёл в запрос');
  assert.strictEqual(parsed.searchParams.get('limit'), '50');
});
