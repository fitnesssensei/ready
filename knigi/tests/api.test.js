/* ============================================================
   Автотесты слоя API: node --test tests/
   Проверяют assets/js/api.js: сборку query-строки, адаптер полей,
   ошибки сервера и отправку заказа с CSRF-токеном.
   Сеть подменяется стабом fetch, зависимостей нет.
   ============================================================ */

const { test } = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const API_JS = path.join(__dirname, '..', 'assets', 'js', 'api.js');

// Окружение api.js: window + document.cookie + подменённый fetch
function loadApi(options = {}) {
  const calls = [];
  const sandbox = {
    window: {},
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
  return { api: sandbox.window.GORY_KNIG_API, calls };
}

const STATE = { category: 'all', conditions: [], rareOnly: false, maxPrice: 150000, sort: 'popular', query: '' };

test('api: объект GORY_KNIG_API публикует нужные методы', () => {
  const { api } = loadApi();
  ['loadBooks', 'loadBook', 'loadFilters', 'sendOrder', 'subscribe'].forEach((name) => {
    assert.strictEqual(typeof api[name], 'function', 'нет метода ' + name);
  });
});

test('api: query-строка собирается из состояния фильтров', () => {
  const { api } = loadApi();
  const query = api.buildQuery(
    { category: 'poetry', query: 'блок', sort: 'price-asc', maxPrice: 50000, conditions: ['good', 'excellent'], rareOnly: true },
    2,
    60
  );
  const params = new URLSearchParams(query);

  assert.strictEqual(params.get('page'), '2');
  assert.strictEqual(params.get('page_size'), '60');
  assert.strictEqual(params.get('category'), 'poetry');
  assert.strictEqual(params.get('q'), 'блок');
  assert.strictEqual(params.get('sort'), 'price-asc');
  assert.strictEqual(params.get('max_price'), '50000');
  assert.strictEqual(params.get('condition'), 'good,excellent');
  assert.strictEqual(params.get('rare'), '1');
});

test('api: размер страницы по умолчанию — 30 книг', () => {
  const { api } = loadApi();
  const params = new URLSearchParams(api.buildQuery(STATE, 1));

  assert.strictEqual(params.get('page_size'), '30', 'витрина должна просить по 30 книг');
});

test('api: категория «all» и пустой поиск в запрос не попадают', () => {
  const { api } = loadApi();
  const params = new URLSearchParams(api.buildQuery(STATE, 1, 24));

  assert.ok(!params.has('category'), 'категория all ушла в запрос');
  assert.ok(!params.has('q'), 'пустой поиск ушёл в запрос');
  assert.ok(!params.has('rare'), 'rareOnly=false ушёл в запрос');
});

test('api: карточка книги приводится к формату витрины', () => {
  const { api } = loadApi();
  const book = api.mapBook({
    id: 42,
    sku: 'GK-42',
    title: 'Евгений Онегин',
    author: 'А. С. Пушкин',
    year: 1899,
    publisher: 'Глазунов',
    pages: 264,
    binding: 'Полукожаный переплет',
    condition: 'Отличная',
    genre: 'classic',
    genre_label: 'Классики литературы',
    tag: 'Букинистика',
    price: 42000,
    old_price: 0,
    desc: 'Описание',
    photo_url: '',
    stock: 1,
    rare: true,
    cover: { bg: '#111111', fg: '#eeeeee', accent: '#cccccc', pattern: 'sun', mark: '1899' },
  });

  assert.strictEqual(book.id, '42', 'id должен быть строкой — по нему строятся data-атрибуты');
  assert.strictEqual(book.category, 'Классики литературы', 'категория берётся из genre_label');
  assert.strictEqual(book.genreCode, 'classic');
  assert.strictEqual(book.year, 1899);
  assert.strictEqual(book.price, 42000);
  assert.strictEqual(book.oldPrice, 0);
  assert.strictEqual(book.rare, true);
  assert.strictEqual(book.cover.pattern, 'sun');
  assert.strictEqual(book.stock, 1, 'остаток должен доходить до витрины');
});

test('api: stock 0 доходит до витрины, отсутствие поля — не «продано»', () => {
  // По stock === 0 витрина рисует плашку «Продано» вместо кнопки «Купить»
  const { api } = loadApi();

  assert.strictEqual(api.mapBook({ id: 1, stock: 0 }).stock, 0, 'проданная книга: stock должен быть 0');
  assert.strictEqual(api.mapBook({ id: 1, stock: '0' }).stock, 0, 'stock строкой тоже 0');
  assert.strictEqual(api.mapBook({ id: 1 }).stock, 1, 'без поля stock книга считается в наличии');
  assert.strictEqual(api.mapBook({ id: 1, stock: null }).stock, 1, 'null — не «продано»');
});

test('api: mapBook пробрасывает превью thumbs и отбрасывает мусор', () => {
  const { api } = loadApi();
  const book = api.mapBook({
    id: 9,
    photos: ['/media/book_photos/9/01.jpg'],
    thumbs: ['/media/book_photos/9/thumbs/01.webp', '', 42],
  });

  // Индексы thumbs совпадают с photos: мусор заменяется пустой строкой, не сдвигает
  assert.strictEqual(
    JSON.stringify(book.thumbs),
    JSON.stringify(['/media/book_photos/9/thumbs/01.webp', '', '']),
    'мусор в thumbs должен вычищаться без сдвига индексов'
  );
  const empty = api.mapBook({ id: 10 });
  assert.strictEqual(JSON.stringify(empty.thumbs), '[]', 'без поля thumbs должен быть пустой список');
});

test('api: пустые значения не превращаются в null', () => {
  const { api } = loadApi();
  const book = api.mapBook({ id: 7, title: 'Книга', pages: '', year: '', old_price: null, price: '1200' });

  assert.strictEqual(book.pages, '');
  assert.strictEqual(book.year, '');
  assert.strictEqual(book.oldPrice, 0);
  assert.strictEqual(book.price, 1200, 'цена из строки должна стать числом');
  // объекты созданы в песочнице vm — сравниваем через JSON, а не по прототипу
  assert.strictEqual(
    JSON.stringify(book.cover),
    JSON.stringify({ bg: '', fg: '', accent: '', pattern: '', mark: '' }),
    'обложка по умолчанию пустая'
  );
});

test('api: loadBooks обращается к /api/books/ и разворачивает ответ', async () => {
  const { api, calls } = loadApi({
    answer: () => ({
      body: {
        count: 12,
        page: 1,
        pages: 1,
        results: [{ id: 5, title: 'Книга', price: 100 }],
      },
    }),
  });

  const result = await api.loadBooks({ ...STATE, category: 'poetry' }, 1, 60);

  assert.strictEqual(calls.length, 1);
  assert.ok(calls[0].url.startsWith('/api/books/?'), 'неверный адрес: ' + calls[0].url);
  assert.strictEqual(calls[0].config.credentials, 'same-origin');
  assert.strictEqual(result.count, 12);
  assert.strictEqual(result.books[0].id, '5');
  assert.strictEqual(result.books[0].title, 'Книга');
});

test('api: ошибка сервера отклоняет промис с кодом', async () => {
  const { api } = loadApi({
    answer: () => ({ ok: false, status: 400, body: { error: 'bad_json', detail: 'Ожидается JSON-объект.' } }),
  });

  await assert.rejects(
    () => api.loadBooks(STATE, 1, 60),
    (error) => {
      assert.strictEqual(error.code, 'bad_json');
      assert.strictEqual(error.status, 400);
      assert.match(error.message, /JSON/);
      return true;
    }
  );
});

test('api: заказ уходит POST-ом с CSRF-токеном из cookie', async () => {
  const { api, calls } = loadApi({
    cookie: 'sessionid=abc; csrftoken=token123',
    answer: () => ({ body: { number: 'GK-000123', total: 42000 } }),
  });

  const result = await api.sendOrder({ name: 'Анна', phone: '+79000000000', items: [{ id: 5, qty: 1 }] });

  assert.strictEqual(calls[0].config.method, 'POST');
  assert.strictEqual(calls[0].url, '/api/orders/');
  assert.strictEqual(calls[0].config.headers['X-CSRFToken'], 'token123');
  assert.strictEqual(JSON.parse(calls[0].config.body).items[0].id, 5);
  assert.strictEqual(result.number, 'GK-000123');
});

test('api: без cookie CSRF-заголовок пустой, но запрос не падает', async () => {
  const { api, calls } = loadApi({ answer: () => ({ body: { email: 'a@b.c', created: true } }) });
  await api.subscribe('a@b.c');

  assert.strictEqual(calls[0].url, '/api/subscribe/');
  assert.strictEqual(calls[0].config.headers['X-CSRFToken'], '');
});

test('api: loadFilters склеивает жанры, сохранность, авторов и пункты «Все …»', async () => {
  const { api, calls } = loadApi({
    answer: (url) => {
      if (url.indexOf('categories') !== -1) return { body: [{ code: 'poetry', label: 'Поэзия', count: 3 }] };
      if (url.indexOf('authors') !== -1) return { body: [{ code: 'Лев Толстой', label: 'Лев Толстой', count: 2 }] };
      return { body: [{ code: 'good', label: 'Хорошая', count: 2 }] };
    },
  });

  const filters = await api.loadFilters();

  assert.strictEqual(calls.length, 3, 'должно уйти три запроса справочников');
  assert.strictEqual(JSON.stringify(filters.categories[0]), JSON.stringify({ value: 'all', label: 'Все книги', count: 0 }));
  assert.strictEqual(JSON.stringify(filters.categories[1]), JSON.stringify({ value: 'poetry', label: 'Поэзия', count: 3 }));
  assert.strictEqual(JSON.stringify(filters.conditions[0]), JSON.stringify({ value: 'good', label: 'Хорошая', count: 2 }));
  assert.strictEqual(JSON.stringify(filters.authors[0]), JSON.stringify({ value: 'all', label: 'Все авторы', count: 0 }));
  assert.strictEqual(JSON.stringify(filters.authors[1]), JSON.stringify({ value: 'Лев Толстой', label: 'Лев Толстой', count: 2 }));
});

test('api: фильтр автора уходит в query-строку, «all» — нет', () => {
  const { api } = loadApi();

  const params = new URLSearchParams(api.buildQuery({ ...STATE, author: 'Лев Толстой' }, 1));
  assert.strictEqual(params.get('author'), 'Лев Толстой');

  const all = new URLSearchParams(api.buildQuery({ ...STATE, author: 'all' }, 1));
  assert.ok(!all.has('author'), 'автор all ушёл в запрос');
});

test('api: loadBook забирает одну книгу по id и приводит к карточке витрины', async () => {
  const { api, calls } = loadApi({
    answer: () => ({ body: { id: 555, title: 'Книга со страницы', author: 'Автор', price: 100, photos: [] } }),
  });

  const book = await api.loadBook('555');

  assert.strictEqual(calls.length, 1);
  assert.strictEqual(calls[0].url, '/api/books/555/');
  assert.strictEqual(book.id, '555');
  assert.strictEqual(book.title, 'Книга со страницы');
  assert.strictEqual(book.price, 100);
});

test('api: loadBook с мусорным id отклоняется без запроса к сети', async () => {
  const { api, calls } = loadApi();

  await assert.rejects(() => api.loadBook('12abc'), 'мусорный id не отклонён');
  await assert.rejects(() => api.loadBook(''), 'пустой id не отклонён');
  assert.strictEqual(calls.length, 0, 'ушёл запрос с мусорным id');
});

test('api: loadBook отдаёт ошибку 404 (книга снята с витрины)', async () => {
  const { api } = loadApi({
    answer: () => ({ ok: false, status: 404, body: { error: 'not_found', detail: 'Книга не найдена' } }),
  });

  await assert.rejects(() => api.loadBook('999'), /Книга не найдена/);
});

test('api: loadRecommendations запрашивает похожие книги и приводит их к карточкам', async () => {
  const { api, calls } = loadApi({
    answer: () => ({
      body: { book: 555, count: 2, results: [
        { id: 701, title: 'Похожая', author: 'Автор', price: 200, stock: 1 },
        { id: 702, title: 'Проданная', author: 'Автор', price: 300, stock: 0 },
      ] },
    }),
  });

  const list = await api.loadRecommendations('555', 6);

  assert.strictEqual(calls.length, 1);
  assert.strictEqual(calls[0].url, '/api/books/555/recommendations/?limit=6');
  assert.strictEqual(list.length, 2);
  assert.strictEqual(list[0].id, '701', 'id карточки должен быть строкой');
  assert.strictEqual(list[0].title, 'Похожая');
  assert.strictEqual(list[1].stock, 0, 'проданная рекомендация должна дойти со stock 0');
});

test('api: loadRecommendations без limit не шлёт параметр и терпит пустой ответ', async () => {
  const { api, calls } = loadApi({ answer: () => ({ body: {} }) });

  const list = await api.loadRecommendations(555);

  assert.strictEqual(calls[0].url, '/api/books/555/recommendations/');
  assert.strictEqual(Array.isArray(list) && list.length, 0, 'пустой ответ должен дать пустой список');
});

test('api: loadRecommendations с мусорным id отклоняется без запроса', async () => {
  const { api, calls } = loadApi();

  await assert.rejects(() => api.loadRecommendations('12abc'), 'мусорный id не отклонён');
  assert.strictEqual(calls.length, 0, 'ушёл запрос с мусорным id');
});

test('api: loadCartRecommendations передаёт id книг корзины и чистит мусор', async () => {
  const { api, calls } = loadApi({
    answer: () => ({ body: { results: [{ id: 303, title: 'Для корзины', price: 500 }] } }),
  });

  const list = await api.loadCartRecommendations(['12', 'abc', null, 34], 6);

  assert.strictEqual(calls.length, 1);
  assert.strictEqual(calls[0].url, '/api/books/recommendations/?ids=12,34&limit=6');
  assert.strictEqual(list[0].id, '303');
});

test('api: loadCartRecommendations без валидных id не ходит в сеть', async () => {
  const { api, calls } = loadApi();

  const empty = await api.loadCartRecommendations([]);
  const junk = await api.loadCartRecommendations(['abc']);
  assert.strictEqual(Array.isArray(empty) && empty.length, 0, 'пустой список id дал не пустой ответ');
  assert.strictEqual(Array.isArray(junk) && junk.length, 0, 'мусорные id дали не пустой ответ');
  assert.strictEqual(calls.length, 0, 'ушёл запрос без валидных id');
});

