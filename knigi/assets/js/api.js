/* ============================================================
   ГОРЫ-КНИГ — обмен с JSON API проекта ready
   ------------------------------------------------------------
   Витрина остаётся статической: этот файл только забирает данные
   из /api/books/ и отправляет заказы в /api/orders/. Если API
   недоступен (открыли dist/index.html с диска) — shop.js работает
   на демо-каталоге assets/js/data.js, как раньше.

   Контракт сервера: ready/storefront/api.py (см. PLANSmd/planKnigi.md §7).
   5Post: /api/delivery/fivepost/config/ и /api/delivery/fivepost/points/.
   ============================================================ */

(function () {
  'use strict';

  var BASE = '/api';

  // Размер страницы каталога по умолчанию: витрина показывает по 30 книг,
  // «Показать ещё» запрашивает следующую страницу (page + 1) тем же размером.
  // Потолок сервера — 60 (STOREFRONT_MAX_PAGE_SIZE).
  var DEFAULT_PAGE_SIZE = 30;

  // Сортировки витрины → значения API
  var SORT_TO_API = {
    popular: 'popular',
    'price-asc': 'price-asc',
    'price-desc': 'price-desc',
    'year-asc': 'year-asc',
    'year-desc': 'year-desc'
  };

  /* ---------- Утилиты ---------- */

  function numberOrZero(value) {
    var number = Number(value);
    return isFinite(number) ? number : 0;
  }

  function csrfToken() {
    var match = document.cookie ? document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/) : null;
    return match ? decodeURIComponent(match[1]) : '';
  }

  /* ---------- Анонимный токен браузера для броней книг ----------
     Серверной авторизации на витрине нет: бронь книги привязана к этому
     идентификатору в localStorage (заголовок X-Client-Token). Он не секрет
     и нужен только чтобы отличить владельца брони от других покупателей. */

  var CLIENT_TOKEN_KEY = 'gory-knig:client:v1';
  var CLIENT_TOKEN_RE = /^[A-Za-z0-9._-]{8,64}$/;
  var cachedClientToken = '';

  function newClientToken() {
    if (window.crypto && typeof window.crypto.randomUUID === 'function') {
      return String(window.crypto.randomUUID());
    }
    // Запасной вариант для старых браузеров: 32 hex-символа
    var out = '';
    while (out.length < 32) out += Math.floor(Math.random() * 16).toString(16);
    return out;
  }

  function clientToken() {
    var store = storage();
    if (store) {
      try {
        var saved = store.getItem(CLIENT_TOKEN_KEY);
        if (saved && CLIENT_TOKEN_RE.test(saved)) return saved;
      } catch (e) {
        /* приватный режим — работаем без сохранения */
      }
    }
    if (cachedClientToken) return cachedClientToken;
    var token = newClientToken();
    cachedClientToken = token;
    if (store) {
      try {
        store.setItem(CLIENT_TOKEN_KEY, token);
      } catch (e) {
        /* не смогли сохранить — токен проживёт до перезагрузки страницы */
      }
    }
    return token;
  }

  // Заголовки с токеном браузера (для броней и заказа)
  function withClientToken(headers) {
    var result = {};
    Object.keys(headers || {}).forEach(function (key) { result[key] = headers[key]; });
    result['X-Client-Token'] = clientToken();
    return result;
  }

  function getJSON(url, options) {
    var config = {
      credentials: 'same-origin',
      headers: { Accept: 'application/json' }
    };
    if (options) {
      Object.keys(options).forEach(function (key) { config[key] = options[key]; });
    }

    return fetch(url, config).then(function (response) {
      return response.json().catch(function () { return {}; }).then(function (body) {
        if (!response.ok) {
          var error = new Error(body.detail || 'HTTP ' + response.status);
          error.code = body.error || 'http_error';
          error.status = response.status;
          throw error;
        }
        return body;
      });
    });
  }

  function postJSON(url, payload) {
    return getJSON(url, {
      method: 'POST',
      headers: withClientToken({
        Accept: 'application/json',
        'Content-Type': 'application/json',
        'X-CSRFToken': csrfToken()
      }),
      body: JSON.stringify(payload)
    });
  }

  /* ---------- Кэш ответов в браузере (слой 3) ----------
     Повторный заход рисует каталог из localStorage, пока свежие данные едут
     по сети (stale-while-revalidate). На списание старая цена не влияет —
     сумму и остатки сервер считает сам (storefront/api.py::create_order), —
     но экран может врать, поэтому shop.js обновляет каталог перед оформлением
     заказа и сбрасывает кэш после него. */

  // v2 (2026-12-23): в карточку добавлен stock — старые записи кэша без него
  // показывали бы проданные книги «в наличии» до истечения TTL
  // v3 (2026-12-25): описания в каталоге больше не обрезаются — в старом кэше
  // лежали укороченные тексты до 400 знаков
  var CACHE_VERSION = 'v3';
  // Общий корень всех версий кэша: clearCache убирает и устаревшие v1/v2
  var CACHE_ROOT = 'gory-knig:cache:';
  var CACHE_PREFIX = CACHE_ROOT + CACHE_VERSION + ':';
  var CACHE_TTL = 10 * 60 * 1000;      // 10 минут: старше — не показываем вовсе
  // localStorage не резиновый (5 МБ), но описания книг теперь приходят целиком:
  // 700 КБ хватает странице каталога с длинными аннотациями
  var CACHE_MAX_CHARS = 700 * 1024;

  function storage() {
    try {
      return window.localStorage || null;
    } catch (e) {
      return null;  // приватный режим: обращение к storage кидает исключение
    }
  }

  function readCache(name) {
    var store = storage();
    if (!store) return null;
    try {
      var raw = store.getItem(CACHE_PREFIX + name);
      if (!raw) return null;
      var entry = JSON.parse(raw);
      if (!entry || typeof entry.ts !== 'number' || !entry.data) return null;
      if (Date.now() - entry.ts > CACHE_TTL) return null;
      return entry.data;
    } catch (e) {
      return null;  // битая запись — грузим заново, витрина не падает
    }
  }

  function writeCache(name, data) {
    var store = storage();
    if (!store) return;
    try {
      var raw = JSON.stringify({ ts: Date.now(), data: data });
      if (raw.length > CACHE_MAX_CHARS) return;
      store.setItem(CACHE_PREFIX + name, raw);
    } catch (e) {
      /* переполнение или запрет записи: работаем без кэша */
    }
  }

  function clearCache() {
    var store = storage();
    if (!store) return;
    try {
      var keys = [];
      var total = typeof store.length === 'number' ? store.length : 0;
      for (var index = 0; index < total; index += 1) {
        var key = store.key(index);
        if (key && key.indexOf(CACHE_ROOT) === 0) keys.push(key);
      }
      keys.forEach(function (key) { store.removeItem(key); });
    } catch (e) {
      /* чистить нечего */
    }
  }

  // Параметры витрины → query-строка API
  function buildQuery(state, page, pageSize) {
    var parts = [];
    function add(name, value) {
      if (value === '' || value === null || value === undefined) return;
      parts.push(encodeURIComponent(name) + '=' + encodeURIComponent(value));
    }

    add('page', page || 1);
    add('page_size', pageSize || DEFAULT_PAGE_SIZE);

    if (state.category && state.category !== 'all') add('category', state.category);
    // Автор из раздела «Авторы» бургер-меню: сервер сравнивает имя без
    // пробелов по краям (Trim), значение приходит из /api/authors/
    if (state.author && state.author !== 'all') add('author', state.author);
    if (state.query) add('q', state.query);
    if (state.sort && SORT_TO_API[state.sort]) add('sort', SORT_TO_API[state.sort]);
    if (state.maxPrice) add('max_price', state.maxPrice);
    if (state.conditions && state.conditions.length) add('condition', state.conditions.join(','));
    if (state.rareOnly) add('rare', 1);

    return parts.join('&');
  }

  /* ---------- Адаптеры: поля API → формат карточки knigi ---------- */

  function mapBook(row) {
    var cover = row.cover || {};
    return {
      id: String(row.id),
      title: row.title || '',
      author: row.author || '',
      isbn: row.isbn ? String(row.isbn).trim() : '',
      year: row.year === '' || row.year === null || row.year === undefined ? '' : row.year,
      publisher: row.publisher || '',
      place: '',
      pages: row.pages === '' || row.pages === null || row.pages === undefined ? '' : row.pages,
      binding: row.binding || '',
      condition: row.condition || '',
      category: row.genre_label || '',
      genreCode: row.genre || '',
      tag: row.tag || '',
      price: numberOrZero(row.price),
      oldPrice: numberOrZero(row.old_price),
      // Остаток: 0 — книга продана, витрина рисует плашку «Продано» вместо
      // кнопки «Купить». Поля нет (старый кэш ответа) — считаем, что в наличии,
      // чтобы не пометить «Продано» весь каталог
      stock: row.stock === undefined || row.stock === null ? 1 : numberOrZero(row.stock),
      popularity: numberOrZero(row.popularity),
      desc: row.desc || '',
      photo: row.photo_url || '',
      // photos и thumbs выровнены по индексу, поэтому мусор не выкидываем,
      // а заменяем пустой строкой (снимок без ссылки пропустит shop.js)
      photos: Array.isArray(row.photos)
        ? row.photos.map(function (url) { return typeof url === 'string' && url ? url : ''; })
        : [],
      thumbs: Array.isArray(row.thumbs)
        ? row.thumbs.map(function (url) { return typeof url === 'string' && url ? url : ''; })
        : [],
      rare: Boolean(row.rare),
      cover: {
        bg: cover.bg || '',
        fg: cover.fg || '',
        accent: cover.accent || '',
        pattern: cover.pattern || '',
        mark: cover.mark || ''
      }
    };
  }

  function mapCategories(list) {
    var items = [{ value: 'all', label: 'Все книги', count: 0 }];
    (list || []).forEach(function (row) {
      items.push({
        value: row.code,
        label: row.label || row.code,
        count: numberOrZero(row.count)
      });
    });
    return items;
  }

  // Авторы: сервер отдаёт всех (на проде ~660), в начало — пункт «Все авторы»
  function mapAuthors(list) {
    var items = [{ value: 'all', label: 'Все авторы', count: 0 }];
    (list || []).forEach(function (row) {
      items.push({
        value: row.code,
        label: row.label || row.code,
        count: numberOrZero(row.count)
      });
    });
    return items;
  }

  function mapConditions(list) {
    return (list || []).map(function (row) {
      return { value: row.code, label: row.label || row.code, count: numberOrZero(row.count) };
    });
  }

  /* ---------- Публичный интерфейс ---------- */

  var api = {
    base: BASE,
    mapBook: mapBook,
    mapCategories: mapCategories,
    mapAuthors: mapAuthors,
    mapConditions: mapConditions,
    buildQuery: buildQuery,
    csrfToken: csrfToken,
    clientToken: clientToken,
    // Принудительно забыть кэш каталога (например, после крупной правки данных)
    clearCache: clearCache,

    // Каталог: возвращает книги в формате карточек knigi.
    // Кэш отдаёт первую страницу мгновенно, свежие данные приходят в onUpdate.
    loadBooks: function (state, page, pageSize, onUpdate) {
      var url = BASE + '/books/?' + buildQuery(state, page, pageSize);
      var name = 'books:' + url;
      // Вторую и следующие страницы не кэшируем: их дописывают к уже видимому
      var useCache = numberOrZero(page || 1) <= 1;

      var network = getJSON(url).then(function (body) {
        var result = {
          books: (body.results || []).map(mapBook),
          count: numberOrZero(body.count),
          page: numberOrZero(body.page) || 1,
          pages: numberOrZero(body.pages) || 1
        };
        if (useCache) writeCache(name, result);
        return result;
      });

      var cached = useCache ? readCache(name) : null;
      if (!cached) return network;

      // Свежие данные догоняют кэш: витрина перерисуется без «мигания»
      network.then(function (fresh) {
        if (typeof onUpdate === 'function') onUpdate(fresh);
      }).catch(function () {
        /* сеть упала — остаёмся на кэше, ошибку не показываем */
      });

      return Promise.resolve({
        books: cached.books,
        count: cached.count,
        page: cached.page,
        pages: cached.pages,
        cached: true
      });
    },

    // Жанры, сохранность и авторы, которые реально есть на витрине
    loadFilters: function (onUpdate) {
      var name = 'filters';

      var network = Promise.all([
        getJSON(BASE + '/categories/'),
        getJSON(BASE + '/conditions/'),
        getJSON(BASE + '/authors/')
      ]).then(function (responses) {
        var result = {
          categories: mapCategories(responses[0]),
          conditions: mapConditions(responses[1]),
          authors: mapAuthors(responses[2])
        };
        writeCache(name, result);
        return result;
      });

      var cached = readCache(name);
      if (!cached) return network;

      network.then(function (fresh) {
        if (typeof onUpdate === 'function') onUpdate(fresh);
      }).catch(function () {
        /* остаёмся на кэше */
      });

      return Promise.resolve({
        categories: cached.categories,
        conditions: cached.conditions,
        // В кэше, записанном до появления раздела «Авторы», поля authors нет
        authors: cached.authors || [],
        cached: true
      });
    },

    // Одна книга по id: нужно для перехода со страницы книги /book/<id>/
    // на витрину /?book=<id> — книги может не быть на первой странице каталога.
    // Сервер отдаёт 404, если книга снята с витрины. Всё, кроме цифр,
    // отбрасываем: чужой текст из адреса в URL запроса не попадает.
    loadBook: function (id) {
      var clean = String(id === null || id === undefined ? '' : id);
      if (!/^[0-9]+$/.test(clean)) return Promise.reject(new Error('некорректный id книги'));
      return getJSON(BASE + '/books/' + clean + '/').then(mapBook);
    },

    // Похожие книги для карточки: /api/books/<id>/recommendations/.
    // Ответ — список карточек того же формата, что в каталоге (mapBook).
    // Нет рекомендаций — пустой массив, блок на витрине просто не показываем.
    loadRecommendations: function (id, limit) {
      var clean = String(id === null || id === undefined ? '' : id);
      if (!/^[0-9]+$/.test(clean)) return Promise.reject(new Error('некорректный id книги'));
      var url = BASE + '/books/' + clean + '/recommendations/';
      if (limit) url += '?limit=' + encodeURIComponent(String(limit));
      return getJSON(url).then(function (body) {
        var rows = body && Array.isArray(body.results) ? body.results : [];
        return rows.map(mapBook);
      });
    },

    // Похожие книги для корзины: /api/books/recommendations/?ids=1,2,3.
    // Корзина живёт в localStorage, поэтому id книг передаём параметром.
    // Пустой список id — сразу пустой ответ, без запроса к серверу.
    loadCartRecommendations: function (ids, limit) {
      var clean = (Array.isArray(ids) ? ids : []).map(function (value) {
        return String(value === null || value === undefined ? '' : value);
      }).filter(function (value) {
        return /^[0-9]+$/.test(value);
      });
      if (!clean.length) return Promise.resolve([]);
      var url = BASE + '/books/recommendations/?ids=' + clean.join(',');
      if (limit) url += '&limit=' + encodeURIComponent(String(limit));
      return getJSON(url).then(function (body) {
        var rows = body && Array.isArray(body.results) ? body.results : [];
        return rows.map(mapBook);
      });
    },

    // 5Post: публичная конфигурация виджета/запасного списка точек.
    // Секретный API key сюда не приходит — только клиентский ключ виджета.
    loadFivePostConfig: function () {
      return getJSON(BASE + '/delivery/fivepost/config/');
    },

    // 5Post: активные точки выдачи из локального справочника сервера.
    // Используется как запасной вариант, если виджет не настроен/не загрузился.
    loadFivePostPoints: function (params) {
      var options = params || {};
      var parts = [];
      function add(name, value) {
        if (value === '' || value === null || value === undefined) return;
        parts.push(encodeURIComponent(name) + '=' + encodeURIComponent(value));
      }
      add('city', options.city);
      add('q', options.q);
      add('limit', options.limit || 50);
      return getJSON(BASE + '/delivery/fivepost/points/?' + parts.join('&'));
    },

    // Заказ: сервер сам пересчитывает сумму по ценам из БД.
    // Токен браузера уходит в X-Client-Token: по нему сервер проверяет,
    // что бронь книги принадлежит этому же покупателю.
    sendOrder: function (payload) {
      return postJSON(BASE + '/orders/', payload);
    },

    // Брони книг из корзин: /api/reservations/ не кэшируется (Varnish pass).
    // GET — все активные брони (mine=true только для этого браузера).
    loadReservations: function () {
      return getJSON(BASE + '/reservations/', {
        cache: 'no-store',
        headers: withClientToken({ Accept: 'application/json' })
      }).then(function (body) {
        // Сервер отдал не все брони (слишком много активных): молча
        // применять неполный список нельзя — иначе витрина сочтёт книги
        // из корзины свободными. Пусть refreshReservations оставит как есть.
        if (body && body.truncated) {
          throw new Error('Слишком много активных броней — список неполный.');
        }
        return body && Array.isArray(body.results) ? body.results : [];
      });
    },

    // Занять книгу на 1 час. Повторный вызов возвращает ту же бронь,
    // срок не продлевается (ровно час с первого добавления)
    reserveBook: function (id) {
      var clean = String(id === null || id === undefined ? '' : id);
      if (!/^[0-9]+$/.test(clean)) return Promise.reject(new Error('некорректный id книги'));
      return postJSON(BASE + '/reservations/', { book_id: Number(clean) });
    },

    // Снять свою бронь при удалении книги из корзины (идемпотентно)
    releaseBook: function (id) {
      var clean = String(id === null || id === undefined ? '' : id);
      if (!/^[0-9]+$/.test(clean)) return Promise.resolve({ book_id: 0, released: false });
      return getJSON(BASE + '/reservations/' + clean + '/', {
        method: 'DELETE',
        headers: withClientToken({
          Accept: 'application/json',
          'X-CSRFToken': csrfToken()
        })
      });
    },

    subscribe: function (email) {
      return postJSON(BASE + '/subscribe/', { email: email });
    }
  };

  window.GORY_KNIG_API = api;
})();
