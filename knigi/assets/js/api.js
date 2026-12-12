/* ============================================================
   ГОРЫ-КНИГ — обмен с JSON API проекта ready
   ------------------------------------------------------------
   Витрина остаётся статической: этот файл только забирает данные
   из /api/books/ и отправляет заказы в /api/orders/. Если API
   недоступен (открыли dist/index.html с диска) — shop.js работает
   на демо-каталоге assets/js/data.js, как раньше.

   Контракт сервера: ready/storefront/api.py (см. planKnigi.md §7).
   ============================================================ */

(function () {
  'use strict';

  var BASE = '/api';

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
      headers: {
        Accept: 'application/json',
        'Content-Type': 'application/json',
        'X-CSRFToken': csrfToken()
      },
      body: JSON.stringify(payload)
    });
  }

  // Параметры витрины → query-строка API
  function buildQuery(state, page, pageSize) {
    var parts = [];
    function add(name, value) {
      if (value === '' || value === null || value === undefined) return;
      parts.push(encodeURIComponent(name) + '=' + encodeURIComponent(value));
    }

    add('page', page || 1);
    add('page_size', pageSize || 60);

    if (state.category && state.category !== 'all') add('category', state.category);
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
      popularity: numberOrZero(row.popularity),
      desc: row.desc || '',
      photo: row.photo_url || '',
      photos: Array.isArray(row.photos)
        ? row.photos.filter(function (url) { return typeof url === 'string' && url; })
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
    mapConditions: mapConditions,
    buildQuery: buildQuery,
    csrfToken: csrfToken,

    // Каталог: возвращает книги в формате карточек knigi
    loadBooks: function (state, page, pageSize) {
      var url = BASE + '/books/?' + buildQuery(state, page, pageSize);
      return getJSON(url).then(function (body) {
        return {
          books: (body.results || []).map(mapBook),
          count: numberOrZero(body.count),
          page: numberOrZero(body.page) || 1,
          pages: numberOrZero(body.pages) || 1
        };
      });
    },

    // Жанры и сохранность, которые реально есть на витрине
    loadFilters: function () {
      return Promise.all([
        getJSON(BASE + '/categories/'),
        getJSON(BASE + '/conditions/')
      ]).then(function (responses) {
        return {
          categories: mapCategories(responses[0]),
          conditions: mapConditions(responses[1])
        };
      });
    },

    // Заказ: сервер сам пересчитывает сумму по ценам из БД
    sendOrder: function (payload) {
      return postJSON(BASE + '/orders/', payload);
    },

    subscribe: function (email) {
      return postJSON(BASE + '/subscribe/', { email: email });
    }
  };

  window.GORY_KNIG_API = api;
})();
