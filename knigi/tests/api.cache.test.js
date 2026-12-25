/* ============================================================
   Автотесты клиентского кэша (слой 3): node --test
   Проверяют assets/js/api.js: каталог и фильтры берутся из
   localStorage, пока свежие данные едут по сети (stale-while-revalidate),
   просроченный и битый кэш игнорируется, без storage витрина работает.
   Зависимостей нет: fetch и localStorage подменяются.
   ============================================================ */

const { test } = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const API_JS = path.join(__dirname, '..', 'assets', 'js', 'api.js');
const PREFIX = 'gory-knig:cache:v3:';

// Простое хранилище с тем же набором методов, что у localStorage
function createStorage(initial = {}) {
  const map = new Map(Object.entries(initial));
  return {
    map,
    getItem: (key) => (map.has(key) ? map.get(key) : null),
    setItem: (key, value) => { map.set(key, String(value)); },
    removeItem: (key) => { map.delete(key); },
    get length() { return map.size; },
    key: (index) => Array.from(map.keys())[index] || null,
  };
}

// Окружение api.js: window.localStorage + подменённый fetch
function loadApi(options = {}) {
  const calls = [];
  const storage = options.storage || createStorage();
  const sandbox = {
    window: { localStorage: storage },
    document: { cookie: '' },
    console: { log() {}, warn() {}, error() {} },
    fetch: (url, config) => {
      calls.push({ url, config });
      if (options.reject) return Promise.reject(new Error('нет связи'));
      const answer = options.answer ? options.answer(url, config) : { body: {} };
      return Promise.resolve({
        ok: answer.ok !== false,
        status: answer.status || 200,
        json: () => Promise.resolve(answer.body || {}),
      });
    },
  };
  sandbox.window.window = sandbox.window;
  vm.runInNewContext(fs.readFileSync(API_JS, 'utf8'), sandbox, { filename: 'api.js' });
  return { api: sandbox.window.GORY_KNIG_API, calls, storage };
}

const STATE = { category: 'all', conditions: [], rareOnly: false, maxPrice: 150000, sort: 'popular', query: '' };

// Ответ «сервера» с одной книгой; price передаём, чтобы отличать свежие данные
function catalogAnswer(price) {
  return {
    body: { count: 1, page: 1, pages: 1, results: [{ id: 5, title: 'Книга', price: price || 100 }] },
  };
}

// Микрозадачи (промисы) — ждём, пока отработает фоновое обновление
function flush() {
  return new Promise((resolve) => setImmediate(resolve));
}

function booksKeys(storage) {
  return Array.from(storage.map.keys()).filter((key) => key.indexOf(PREFIX + 'books:') === 0);
}

test('кэш: первый вызов идёт в сеть и записывает ответ', async () => {
  const { api, calls, storage } = loadApi({ answer: () => catalogAnswer(100) });

  const result = await api.loadBooks(STATE, 1, 60);

  assert.strictEqual(calls.length, 1);
  assert.ok(!result.cached, 'первый ответ помечен как кэш');
  assert.strictEqual(booksKeys(storage).length, 1, 'ответ не попал в localStorage');
});

test('кэш: повторный вызов отдаёт данные из кэша', async () => {
  const { api, storage } = loadApi({ answer: () => catalogAnswer(100) });
  await api.loadBooks(STATE, 1, 60);

  const again = await api.loadBooks(STATE, 1, 60);

  assert.strictEqual(again.cached, true, 'второй ответ пришёл не из кэша');
  assert.strictEqual(again.books.length, 1);
  assert.strictEqual(again.count, 1);
  assert.strictEqual(booksKeys(storage).length, 1);
});

test('кэш: свежие данные догоняют через onUpdate и обновляют кэш', async () => {
  let price = 100;
  const { api, storage } = loadApi({ answer: () => catalogAnswer(price) });
  await api.loadBooks(STATE, 1, 60);

  price = 250;
  const updates = [];
  await api.loadBooks(STATE, 1, 60, (fresh) => updates.push(fresh.books[0].price));
  await flush();

  assert.deepStrictEqual(updates, [250], 'onUpdate не получил свежие данные');
  const raw = storage.getItem(booksKeys(storage)[0]);
  assert.match(raw, /"price":250/, 'кэш не перезаписался свежим ответом');
});

test('кэш: просроченная запись игнорируется', async () => {
  const { api, storage } = loadApi({ answer: () => catalogAnswer(100) });
  await api.loadBooks(STATE, 1, 60);

  const key = booksKeys(storage)[0];
  const entry = JSON.parse(storage.getItem(key));
  entry.ts -= 11 * 60 * 1000;  // старше TTL в 10 минут
  storage.setItem(key, JSON.stringify(entry));

  const result = await api.loadBooks(STATE, 1, 60);

  assert.ok(!result.cached, 'просроченный кэш всё ещё используется');
});


test('кэш: при ошибке сети отдаём кэш и не падаем', async () => {
  const storage = createStorage();
  const online = loadApi({ storage, answer: () => catalogAnswer(100) });
  await online.api.loadBooks(STATE, 1, 60);

  const offline = loadApi({ storage, reject: true });
  const result = await offline.api.loadBooks(STATE, 1, 60);
  await flush();

  assert.strictEqual(result.cached, true);
  assert.strictEqual(result.books.length, 1, 'без сети пропал каталог из кэша');
});

test('кэш: битая запись игнорируется', async () => {
  const { api, storage } = loadApi({ answer: () => catalogAnswer(100) });
  await api.loadBooks(STATE, 1, 60);

  storage.setItem(booksKeys(storage)[0], '{это не json');

  const result = await api.loadBooks(STATE, 1, 60);

  assert.ok(!result.cached, 'битый кэш принят за данные');
  assert.strictEqual(result.books[0].title, 'Книга');
});

test('кэш: без localStorage витрина работает', async () => {
  const broken = {
    getItem: () => { throw new Error('запрещено'); },
    setItem: () => { throw new Error('запрещено'); },
    removeItem: () => { throw new Error('запрещено'); },
  };
  const { api } = loadApi({ storage: broken, answer: () => catalogAnswer(100) });

  const result = await api.loadBooks(STATE, 1, 60);

  assert.strictEqual(result.books.length, 1);
});

test('кэш: разные фильтры живут в разных ключах', async () => {
  const { api, storage } = loadApi({ answer: () => catalogAnswer(100) });

  await api.loadBooks(STATE, 1, 60);
  await api.loadBooks(Object.assign({}, STATE, { category: 'poetry' }), 1, 60);

  assert.strictEqual(booksKeys(storage).length, 2, 'фильтры перетёрли друг друга');
});

test('кэш: вторая страница не кэшируется', async () => {
  const { api, storage } = loadApi({
    answer: () => ({ body: { count: 120, page: 2, pages: 2, results: [{ id: 9, title: 'Книга', price: 100 }] } }),
  });

  await api.loadBooks(STATE, 2, 60);

  assert.strictEqual(booksKeys(storage).length, 0, 'хвостовая страница раздувает localStorage');
});

test('кэш: фильтры кэшируются и обновляются', async () => {
  const { api, calls } = loadApi({
    answer: (url) => {
      if (url.indexOf('categories') !== -1) return { body: [{ code: 'poetry', label: 'Поэзия', count: 3 }] };
      if (url.indexOf('authors') !== -1) return { body: [{ code: 'Лев Толстой', label: 'Лев Толстой', count: 2 }] };
      return { body: [{ code: 'good', label: 'Хорошая', count: 2 }] };
    },
  });

  const first = await api.loadFilters();
  assert.strictEqual(first.categories[1].value, 'poetry');
  assert.strictEqual(first.authors[1].value, 'Лев Толстой');
  assert.strictEqual(calls.length, 3, 'первый вызов должен сходить за тремя списками');

  const cached = await api.loadFilters();
  assert.strictEqual(cached.cached, true, 'фильтры не взялись из кэша');
  assert.strictEqual(cached.conditions[0].value, 'good');
  assert.strictEqual(cached.authors[1].value, 'Лев Толстой', 'авторы не сохранились в кэше фильтров');
});

test('кэш: старый кэш фильтров без авторов не ломает loadFilters', async () => {
  const storage = createStorage();
  // Запись кэша, сделанная до появления раздела «Авторы»: поля authors нет
  storage.setItem(PREFIX + 'filters', JSON.stringify({
    ts: Date.now(),
    data: {
      categories: [{ value: 'all', label: 'Все книги', count: 0 }],
      conditions: [],
    },
  }));
  const { api } = loadApi({
    storage,
    answer: (url) => {
      if (url.indexOf('categories') !== -1) return { body: [] };
      if (url.indexOf('authors') !== -1) return { body: [{ code: 'Лев Толстой', label: 'Лев Толстой', count: 1 }] };
      return { body: [] };
    },
  });

  let updated = null;
  const cached = await api.loadFilters((filters) => { updated = filters; });
  assert.strictEqual(cached.cached, true, 'старый кэш не отдан');
  // Массив пришёл из другого контекста vm — сравниваем длину, а не deepStrictEqual
  assert.strictEqual(cached.authors.length, 0, 'у старого кэша авторов быть не должно');

  // Свежий ответ приходит вторым вызовом и заполняет авторов
  await new Promise((resolve) => setImmediate(resolve));
  assert.ok(updated && updated.authors[1].value === 'Лев Толстой', 'свежие авторы не пришли вторым вызовом');
});

test('кэш: длинные описания влезают в лимит, слишком большой ответ не пишется', async () => {
  // Описания книг приходят целиком (без обрезки до 400 знаков), поэтому лимит
  // записи в localStorage поднят; совсем огромный ответ по-прежнему не пишем
  const longDesc = 'Очень длинное описание книги. '.repeat(12000);  // ~360 КБ
  const fits = loadApi({
    answer: () => ({ body: { count: 1, page: 1, pages: 1, results: [{ id: 5, title: 'Книга', price: 100, desc: longDesc }] } }),
  });
  await fits.api.loadBooks(STATE, 1, 30);
  assert.strictEqual(booksKeys(fits.storage).length, 1,
    'длинное описание в пределах лимита не попало в localStorage');

  const hugeDesc = 'Очень длинное описание книги. '.repeat(30000);  // ~900 КБ
  const huge = loadApi({
    answer: () => ({ body: { count: 1, page: 1, pages: 1, results: [{ id: 5, title: 'Книга', price: 100, desc: hugeDesc }] } }),
  });
  await huge.api.loadBooks(STATE, 1, 30);
  assert.strictEqual(booksKeys(huge.storage).length, 0,
    'ответ больше лимита записан в localStorage');
});

test('кэш: clearCache чистит только свои ключи', async () => {
  const storage = createStorage();
  storage.setItem('gory-knig:cart:v1', '{"items":[]}');
  // Ключ старой версии кэша: после подъёма CACHE_VERSION он тоже мусор
  storage.setItem('gory-knig:cache:v2:books:/api/books/', '{"ts":1,"data":{}}');
  const { api } = loadApi({ storage, answer: () => catalogAnswer(100) });
  await api.loadBooks(STATE, 1, 60);
  assert.strictEqual(booksKeys(storage).length, 1);

  api.clearCache();

  assert.strictEqual(booksKeys(storage).length, 0, 'кэш каталога не очистился');
  assert.strictEqual(storage.getItem('gory-knig:cache:v2:books:/api/books/'), null,
    'старая версия кэша не очистилась');
  assert.ok(storage.getItem('gory-knig:cart:v1'), 'clearCache снёс корзину');
});
