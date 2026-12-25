/* ============================================================
   ГОРЫ-КНИГ — логика магазина
   Общая для десктопной и мобильной версий:
   каталог, поиск, фильтры, избранное, корзина, оформление заказа
   ============================================================ */

(function () {
  'use strict';

  // Каталог приходит только из Django (/api/books/): встроенного демо-каталога
  // в сборке нет — пустая витрина честнее вымышленных лотов. Массивы ниже может
  // заполнить страница: так тесты и seed_demo_books подают свои данные.
  var books = window.GORY_KNIG_BOOKS || [];
  var categories = window.GORY_KNIG_CATEGORIES || [];
  // Авторы для раздела «Авторы» бургер-меню: приходят из /api/authors/ через
  // loadFilters. В локальном режиме (без API) список пуст — авторы только с сервера
  var authors = window.GORY_KNIG_AUTHORS || [];
  var conditions = window.GORY_KNIG_CONDITIONS || [];
  var api = window.GORY_KNIG_API || null;
  var PAGE_LIMIT = 30;  // по 30 книг на страницу: «Показать ещё» добавляет ещё 30 (потолок API — 60)
  // В разделе «Авторы» без поиска показываем 30 самых «плодовитых» авторов:
  // весь список (на проде ~660 имён) в шторку не влезет, его ищет строка поиска
  var AUTHORS_TOP = 30;
  var catalogMeta = { count: 0, page: 1, pages: 1 };
  // Сколько карточек-заглушек рисуем, пока каталог грузится: на медленном
  // интернете витрина не должна выглядеть пустой («0 книг»)
  var SKELETON_CARDS = 6;
  // Идёт запрос /api/books/: сетка показывает заглушки вместо пустого каталога
  var catalogLoading = false;
  // Номер последнего запроса каталога: ответ на устаревший фильтр не рисуем
  var catalogRequestId = 0;
  // 'api' — каталог из БД, 'local' — данные передала страница, 'offline' — API не ответил
  var dataSource = books.length ? 'local' : (api ? 'api' : 'offline');
  var PRICE_MIN = 5000;
  var PRICE_MAX = 150000;
  var STORAGE = {
    cart: 'gory-knig:cart:v1',
    favs: 'gory-knig:favs:v1',
    // ОТКЛЮЧЕНО 2026-12-22: тур по меню (подсказки) убран
    // hints: 'gory-knig:hints:v1',
    // Кто вошёл в профиль: имя и email. Пароль не храним никогда
    user: 'gory-knig:user:v1',
    // Запомненные имя и телефон по почте: переживают выход из профиля,
    // чтобы при следующем входе контакты подставлялись (2026-12-23)
    contacts: 'gory-knig:contacts:v1',
    // Наши брони книг: { id: expiresAt (мс) } — нужно, чтобы отличить
    // истёкшую бронь от старой корзины и убрать книгу с уведомлением
    reservations: 'gory-knig:reservations:v1',
    // Флаг «плашку про куки уже закрыли»: показываем её один раз
    cookies: 'gory-knig:cookies:v1'
  };

  // Метаданные своих броней из localStorage (включая истёкшие — по ним
  // понимаем, что бронь именно истекла, а не пропала из-за сбоя)
  var localReservationMeta = readLocalReservationMeta();
  // Срок брони — 1 час; дублирует ttl сервера только как запасной вариант,
  // если в ответе API нет expires_in
  var RESERVATION_TTL_MS = 60 * 60 * 1000;

  var byId = {};
  books.forEach(function (book) { byId[book.id] = book; });
  // Книга, открытая по прямой ссылке со страницы /book/<id>/ (параметр ?book=):
  // её может не быть на загруженной странице каталога, поэтому держим отдельно
  var deepBook = null;
  // ?book=<id> обрабатываем один раз — после первого ответа каталога
  var deepLinkDone = false;

  // Текст поиска внутри разделов меню: 'categories' — рубрики, 'authors' — авторы.
  // Хранится отдельно от state.query: поиск в меню каталог не фильтрует
  var menuQueries = { categories: '', authors: '' };

  var state = {
    category: 'all',
    // Автор из раздела «Авторы» меню: 'all' — без фильтра
    author: 'all',
    conditions: [],
    rareOnly: false,
    maxPrice: PRICE_MAX,
    sort: 'popular',
    query: '',
    cart: readJSON(STORAGE.cart, []),
    favs: readJSON(STORAGE.favs, []),
    // Активные брони: id книги -> { mine: bool, expiresAt: мс }.
    // mine=true — бронь этого браузера; false — книгу занял другой.
    reservations: localReservationsFromMeta(),
    checkout: false,
    // Профиль: кто вошёл (null — никто) и открытая вкладка формы
    user: readUser(),
    profileTab: 'login',
    lastFocus: null,
    // Прокрутка страницы в момент блокировки: на iOS Safari body нельзя
    // просто перекрыть overflow — страница сбрасывается в начало,
    // поэтому фиксируем её на месте (top: -lockScrollY) и возвращаемся.
    lockScrollY: 0,
    // ОТКЛЮЧЕНО 2026-12-22: тур по меню (подсказки) убран
    // hints: { index: 0, steps: [], lastFocus: null },
    order: null,
    // 5Post: настройки виджета/запасного списка, выбранная точка и состояние
    // загрузки. Живёт в state, чтобы переживать перерисовку корзины.
    fivepost: {
      enabled: false,
      configLoaded: false,
      configLoading: false,
      widgetUrl: '',
      widgetKey: '',
      widget: null,
      mapNode: null,
      widgetLoading: false,
      widgetTimer: null,
      view: 'list',          // 'widget' — карта 5Post, 'list' — запасной список
      city: 'Сочи',
      query: '',
      points: [],
      loaded: false,
      loading: false,
      error: '',
      requestId: 0,
      timer: null,
      selectedId: '',
      selectedPoint: null
    }
  };

  /* ---------- Утилиты ---------- */

  // Замена каталога целиком: книги приходят либо из data.js, либо из /api/books/
  function setBooks(list) {
    books = list || [];
    byId = {};
    books.forEach(function (book) { byId[book.id] = book; });
    // Книгу, открытую по ссылке ?book=<id>, возвращаем в byId: иначе после
    // догрузки свежих данных карточка и корзина потеряли бы её.
    // Если каталог сам принёс эту книгу — свежая копия важнее загруженной
    // по ссылке (цена и остаток не должны устареть), снимок больше не нужен.
    if (deepBook) {
      if (byId[deepBook.id]) deepBook = null;
      else byId[deepBook.id] = deepBook;
    }
  }

  function readJSON(key, fallback) {
    try {
      var raw = window.localStorage.getItem(key);
      var value = raw ? JSON.parse(raw) : null;
      return Array.isArray(value) ? value : fallback;
    } catch (error) {
      return fallback;
    }
  }

  function saveJSON(key, value) {
    try {
      window.localStorage.setItem(key, JSON.stringify(value));
    } catch (error) {
      /* приватный режим — просто не сохраняем */
    }
  }

  /* ---------- Брони книг (1 час) ---------- */

  // Читает метаданные своих броней из localStorage: { id: expiresAt мс }.
  // Испорченная запись не должна ронять витрину — просто пустой объект.
  function readLocalReservationMeta() {
    var result = {};
    try {
      var raw = window.localStorage.getItem(STORAGE.reservations);
      var value = raw ? JSON.parse(raw) : null;
      if (!value || typeof value !== 'object' || Array.isArray(value)) return result;
      Object.keys(value).forEach(function (id) {
        var expires = Number(value[id]);
        if (id && isFinite(expires)) result[String(id)] = expires;
      });
    } catch (error) {
      return {};
    }
    return result;
  }

  function saveLocalReservationMeta() {
    try {
      window.localStorage.setItem(STORAGE.reservations, JSON.stringify(localReservationMeta));
    } catch (error) {
      /* приватный режим — бронь проживёт до перезагрузки */
    }
  }

  // Активные локальные брони для начального state (истёкшие не показываем,
  // но оставляем в localReservationMeta, чтобы потом убрать книгу из корзины)
  function localReservationsFromMeta() {
    var result = {};
    var now = Date.now();
    Object.keys(localReservationMeta).forEach(function (id) {
      var expires = Number(localReservationMeta[id]);
      if (isFinite(expires) && expires > now) {
        result[id] = { mine: true, expiresAt: expires };
      }
    });
    return result;
  }

  // Запомнить свою бронь (после успешного POST) — и в state, и в localStorage
  function rememberLocalReservation(id, expiresAt) {
    var cleanId = String(id);
    var ms = Number(expiresAt);
    if (!isFinite(ms) || ms <= 0) ms = Date.now() + RESERVATION_TTL_MS;
    localReservationMeta[cleanId] = ms;
    saveLocalReservationMeta();
    state.reservations[cleanId] = { mine: true, expiresAt: ms };
  }

  // Забыть свою бронь (сняли книгу, истекла, заказ выкуплен)
  function forgetLocalReservation(id) {
    var cleanId = String(id);
    delete localReservationMeta[cleanId];
    saveLocalReservationMeta();
    delete state.reservations[cleanId];
  }

  // Бронь книги: истёкшая по времени считается отсутствующей (и своя, и чужая)
  function reservationOf(id) {
    var entry = state.reservations[String(id)];
    if (!entry) return null;
    if (entry.expiresAt && entry.expiresAt <= Date.now()) return null;
    return entry;
  }

  function isReservedByOther(book) {
    if (!book) return false;
    // Лот в нескольких экземплярах бронь не блокирует: остальных копий хватает
    if (Number(book.stock) > 1) return false;
    var entry = reservationOf(book.id);
    return Boolean(entry && !entry.mine);
  }

  function isReservedByMe(book) {
    if (!book) return false;
    // Если остаток вырос до нескольких копий, бронь больше не нужна
    if (Number(book.stock) > 1) return false;
    var entry = reservationOf(book.id);
    return Boolean(entry && entry.mine);
  }

  // API броней есть только в реальном API-режиме (в тестах-заглушках и
  // локальной фикстуре его нет — тогда корзина работает как раньше)
  function reservationApiEnabled() {
    return Boolean(api && dataSource === 'api' &&
      typeof api.loadReservations === 'function' &&
      typeof api.reserveBook === 'function');
  }

  function removeCartItemLocal(id) {
    var index = state.cart.indexOf(id);
    if (index === -1) return false;
    state.cart.splice(index, 1);
    saveJSON(STORAGE.cart, state.cart);
    if (!state.cart.length) {
      state.checkout = false;
      state.order = null;
    }
    return true;
  }

  // Номер последнего запроса статусов броней: ответ на старый запрос не
  // должен перетирать свежий (аналогично catalogRequestId)
  var reservationsRequestId = 0;
  // Брони в пути: id -> true, пока POST не ответил (защита от двойного клика)
  var reservationPending = {};
  // Позиции, которые уже пробовали занять при сверке и получили отказ
  // (многоэкземплярный лот, сеть/лимит): повторно не долбим сервер на каждый
  // focus/возврат вкладки, иначе ловим 429 и мусорим в логах
  var reservationSkip = {};
  // Открытая сейчас карточка книги (для перерисовки после статусов броней)
  var currentBookId = '';

  // Сигнатура статусов для сравнения «изменилось ли что-то»: без абсолютного
  // срока, иначе каждый GET сдвигал бы expiresAt на доли секунды и вызывал
  // полную перерисовку витрины на каждый focus/возврат вкладки
  function reservationSignature() {
    return Object.keys(state.reservations).sort().map(function (id) {
      var entry = state.reservations[id];
      return id + ':' + (entry.mine ? '1' : '0');
    }).join('|');
  }

  // Запросить у сервера активные брони. Вызывается после загрузки каталога,
  // открытия корзины/избранного/карточки и при возврате на вкладку.
  function refreshReservations() {
    if (!reservationApiEnabled() || typeof api.loadReservations !== 'function') return;
    var requestId = ++reservationsRequestId;
    api.loadReservations().then(function (rows) {
      if (requestId !== reservationsRequestId) return;
      applyReservations(rows || []);
    }).catch(function () {
      /* сеть недоступна — остаёмся на локальных данных, бронь истечёт сама */
    });
  }

  // Применить статусы броней с сервера и согласовать с корзиной:
  // чужие и истёкшие брони убираем из корзины с уведомлением, старые
  // позиции без брони (корзина до появления броней) занимаем один раз.
  function applyReservations(rows) {
    var before = reservationSignature();
    var cartBefore = state.cart.join(',');
    var now = Date.now();
    var map = {};

    (Array.isArray(rows) ? rows : []).forEach(function (row) {
      if (!row || row.book_id === null || row.book_id === undefined) return;
      var id = String(row.book_id);
      // expires_in (секунды по часам сервера) главнее expires_at: часы
      // браузера могут отставать или убегать
      var seconds = Number(row.expires_in);
      var parsed = Date.parse(row.expires_at || '');
      var ms;
      // 0 — «истекла сейчас», не подменяем сроком из часов браузера
      if (isFinite(seconds) && seconds >= 0) ms = now + seconds * 1000;
      else if (isFinite(parsed) && parsed > 0) ms = parsed;
      else ms = now + RESERVATION_TTL_MS;
      map[id] = { mine: Boolean(row.mine), expiresAt: ms };
      if (row.mine) localReservationMeta[id] = ms;
    });

    // Свои активные брони, которые сервер ещё не подтвердил (только что
    // отправленный POST), не теряем — они моложе ответа GET
    Object.keys(localReservationMeta).forEach(function (id) {
      var expires = Number(localReservationMeta[id]);
      if (!map[id] && expires > now && state.cart.indexOf(id) !== -1) {
        map[id] = { mine: true, expiresAt: expires };
      }
    });

    state.reservations = map;
    reconcileCartReservations();

    // Метаданные вне корзины и уже не активные брони больше не нужны
    Object.keys(localReservationMeta).forEach(function (id) {
      if (!map[id] && state.cart.indexOf(id) === -1) delete localReservationMeta[id];
    });
    saveLocalReservationMeta();

    var changed = before !== reservationSignature() || cartBefore !== state.cart.join(',');
    if (changed) updateReservationViews();
  }

  // Сверка корзины с бронями. Возвращает true, если что-то убрали.
  function reconcileCartReservations() {
    var expiredTitles = [];
    var otherTitles = [];
    var adoptIds = [];

    state.cart.slice().forEach(function (id) {
      // Книги может не быть в byId (корзина со страницы 2+ или из-под фильтра):
      // статусы и сроки броней всё равно надо сверять по id
      var book = byId[id];
      var title = book ? book.title : '';
      var status = state.reservations[id];
      // Многоэкземплярный лот не бронируется и чужие брони его не блокируют
      var multiCopy = Boolean(book) && Number(book.stock) > 1;

      if (status && status.mine) return;
      if (multiCopy) return;

      if (status && !status.mine) {
        // Книгу занял другой браузер (наша бронь истекла) — из корзины убираем
        removeCartItemLocal(id);
        delete localReservationMeta[id];
        otherTitles.push(title);
        return;
      }

      if (Object.prototype.hasOwnProperty.call(localReservationMeta, id)) {
        // Бронь была нашей, но сервер её уже не отдаёт — истекла
        removeCartItemLocal(id);
        delete localReservationMeta[id];
        expiredTitles.push(title);
        return;
      }

      // Старая корзина до появления броней: попробуем занять книгу сейчас.
      // У неизвестной книги (нет в byId) бронируем по числовому id, но
      // только один раз за сессию (см. reservationSkip).
      if (reservationApiEnabled() && /^[0-9]+$/.test(String(id)) &&
          !reservationSkip[String(id)]) {
        adoptIds.push(id);
      }
    });

    if (expiredTitles.length) {
      var expiredNames = expiredTitles.filter(Boolean);
      toast(expiredNames.length
        ? 'Бронь на «' + expiredNames.join('», «') + '» истекла — книга снова в продаже'
        : 'Бронь истекла — книга снова в продаже');
    }
    if (otherTitles.length) {
      var otherNames = otherTitles.filter(Boolean);
      toast(otherNames.length
        ? 'Книга «' + otherNames.join('», «') + '» уже зарезервирована другим покупателем'
        : 'Книга из корзины уже зарезервирована другим покупателем');
    }
    adoptIds.forEach(function (id) {
      reserveAndAddToCart(id, { adopt: true, silent: true });
    });
    return Boolean(expiredTitles.length || otherTitles.length);
  }

  // Забронировать книгу и положить её в корзину (только API-режим:
  // локальный режим добавляет книгу в корзину сам, в toggleCart/addAllFavorites).
  function reserveAndAddToCart(id, options) {
    var opts = options || {};
    var book = byId[id];
    // Для старой корзины книга может быть не загружена на страницу, но id
    // числовой — бронь по нему всё равно оформим (title для тостов запасной)
    var title = book ? book.title : 'Книга';
    if (!book && !opts.adopt) return Promise.resolve(false);

    // Лот в нескольких экземплярах не бронируем: остальных копий хватает
    // другим покупателям, бронь и плашка «Зарезервирована» тут не нужны
    if (book && Number(book.stock) > 1) {
      if (state.cart.indexOf(id) === -1) {
        state.cart.push(id);
        saveJSON(STORAGE.cart, state.cart);
      }
      if (!opts.adopt && !opts.silent) {
        toast('«' + title + '» — в корзине');
        syncBookButtons(id);
        renderBadges();
        renderCart();
        if (document.querySelector('[data-panel="favorites"].is-open')) renderFavorites();
      }
      return Promise.resolve(true);
    }

    var current = reservationOf(id);
    if (current && !current.mine) {
      if (!opts.adopt && !opts.silent) {
        toast('Книга «' + title + '» уже зарезервирована другим покупателем');
      }
      removeCartItemLocal(id);
      forgetLocalReservation(id);
      updateReservationViews();
      return Promise.resolve(false);
    }
    if (reservationPending[id]) return Promise.resolve(false);
    reservationPending[id] = true;

    return api.reserveBook(id).then(function (result) {
      delete reservationPending[id];
      if (state.cart.indexOf(id) === -1) {
        state.cart.push(id);
        saveJSON(STORAGE.cart, state.cart);
      }
      // Срок считаем от expires_in сервера (если пришёл), иначе по дате
      var expiresIn = result ? Number(result.expires_in) : NaN;
      var parsed = result && result.expires_at ? Date.parse(result.expires_at) : NaN;
      var expiresMs;
      if (isFinite(expiresIn) && expiresIn >= 0) expiresMs = Date.now() + expiresIn * 1000;
      else if (isFinite(parsed) && parsed > 0) expiresMs = parsed;
      else expiresMs = Date.now() + RESERVATION_TTL_MS;
      rememberLocalReservation(id, expiresMs);
      if (!opts.adopt && !opts.silent) {
        toast('«' + title + '» — в корзине. Книга зарезервирована за вами на 1 час');
      }
      updateReservationViews();
      return true;
    }).catch(function (error) {
      delete reservationPending[id];
      var code = error && error.code;
      if (code === 'book_reserved') {
        // Пока шёл запрос, книгу занял другой браузер
        removeCartItemLocal(id);
        forgetLocalReservation(id);
        // Срок чужой брони неизвестен — не дольше часа, чтобы плашка
        // не залипла навсегда, если сеть потом пропадёт
        state.reservations[String(id)] = {
          mine: false,
          expiresAt: Date.now() + RESERVATION_TTL_MS
        };
        if (!opts.adopt && !opts.silent) {
          toast('Книга «' + title + '» уже зарезервирована другим покупателем');
        }
        updateReservationViews();
        return false;
      }
      if (code === 'reservation_single_only') {
        // В кэше каталога был stock=1, а на сервере уже несколько копий:
        // бронь не нужна, просто кладём книгу в корзину и больше не просим
        reservationSkip[String(id)] = true;
        if (book) book.stock = 2;
        if (state.cart.indexOf(id) === -1) {
          state.cart.push(id);
          saveJSON(STORAGE.cart, state.cart);
        }
        if (!opts.adopt && !opts.silent) {
          toast('«' + title + '» — в корзине');
        }
        updateReservationViews();
        return true;
      }
      if (code === 'book_unavailable') {
        // Проданную или снятую с витрины книгу в корзину не кладём
        removeCartItemLocal(id);
        forgetLocalReservation(id);
        if (!opts.adopt && !opts.silent) {
          toast((error && error.message) || 'Книга недоступна для бронирования.');
        }
        updateReservationViews();
        return false;
      }
      // Сеть/лимит: при сверке старой корзины не повторяем POST на каждый
      // focus — одна попытка за сессию, иначе копим 429
      if (opts.adopt) reservationSkip[String(id)] = true;
      if (!opts.adopt && !opts.silent) {
        toast((error && error.message) || 'Не удалось зарезервировать книгу. Попробуйте ещё раз.');
      }
      return false;
    });
  }

  // Обновить всё, что зависит от броней: карточки, корзину, избранное и
  // открытую карточку книги. Форму заказа не перерисовываем, чтобы не
  // потерять введённые данные при фоновом обновлении статусов.
  function updateReservationViews() {
    renderBadges();
    renderCatalog();
    renderFavorites();
    if (!state.checkout) renderCart();
    rerenderOpenBook();
  }

  // Перерисовать открытую карточку книги после смены статуса брони
  function rerenderOpenBook() {
    if (!currentBookId) return;
    var modal = document.querySelector('[data-modal]');
    var content = document.querySelector('[data-modal-content]');
    if (!modal || !content || !modal.classList.contains('is-open')) return;
    var book = byId[currentBookId];
    if (!book) return;
    content.innerHTML = bookDetailMarkup(book);
    loadBookRecommendations(book.id);
  }

  // Профиль хранится объектом, а не массивом, поэтому readJSON тут не подходит.
  // Читаем аккуратно: испорченная запись должна вернуть «никто не вошёл»,
  // а не уронить весь скрипт на старте.
  function readUser() {
    try {
      var raw = window.localStorage.getItem(STORAGE.user);
      var value = raw ? JSON.parse(raw) : null;
      if (!value || typeof value !== 'object' || !value.email) return null;
      // phone добавлен для автоподстановки в форму заказа (2026-12-23);
      // старые записи без телефона читаются как пустая строка
      return {
        name: String(value.name || ''),
        email: String(value.email),
        phone: String(value.phone || '')
      };
    } catch (error) {
      return null;
    }
  }

  // Контакты, запомненные по почте: { 'anna@mail.ru': { name, phone } }.
  // Хранятся отдельно от профиля, чтобы выход из профиля не стирал телефон
  // и имя — один раз ввёл, дальше подставляются всегда (2026-12-23).
  function readContacts() {
    try {
      var raw = window.localStorage.getItem(STORAGE.contacts);
      var value = raw ? JSON.parse(raw) : null;
      return value && typeof value === 'object' ? value : {};
    } catch (error) {
      return {};
    }
  }

  // Сохранённые контакты для почты (пустые строки, если ничего нет)
  function savedContact(email) {
    var item = readContacts()[String(email || '').trim().toLowerCase()];
    if (!item || typeof item !== 'object') return { name: '', phone: '' };
    return { name: String(item.name || ''), phone: String(item.phone || '') };
  }

  // Запоминает имя и телефон для почты; пустые значения не затирают прежние
  function rememberContact(email, name, phone) {
    var key = String(email || '').trim().toLowerCase();
    if (!key) return;
    var all = readContacts();
    var prev = all[key] && typeof all[key] === 'object' ? all[key] : {};
    all[key] = {
      name: String(name || prev.name || ''),
      phone: String(phone || prev.phone || '')
    };
    try {
      window.localStorage.setItem(STORAGE.contacts, JSON.stringify(all));
    } catch (error) {
      /* приватный режим — просто не сохраняем */
    }
  }

  function saveUser(user) {
    try {
      if (user) {
        window.localStorage.setItem(STORAGE.user, JSON.stringify(user));
      } else if (typeof window.localStorage.removeItem === 'function') {
        window.localStorage.removeItem(STORAGE.user);
      }
    } catch (error) {
      /* приватный режим — просто не сохраняем */
    }
  }

  // Флаг «уже показали»: в localStorage лежит строка '1', отсутствие ключа
  // означает «ещё не видел». Отдельно от readJSON: там ждём массив.
  function readFlag(key) {
    try {
      return window.localStorage.getItem(key) === '1';
    } catch (error) {
      return false;
    }
  }

  // Возвращает true, если флаг удалось записать: в приватном режиме запоминать
  // негде, и вызывающий должен честно сказать об этом (плашка вернётся).
  function writeFlag(key) {
    try {
      window.localStorage.setItem(key, '1');
      return true;
    } catch (error) {
      return false;  // приватный режим — просто не запоминаем
    }
  }

  function esc(value) {
    return String(value == null ? '' : value)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  // Подпись кнопки добавления в корзину: до покупки — «Купить», после — «В корзине»
  function buyLabel(added) {
    return added ? 'В корзине' : 'Купить';
  }

  // Проданная книга: остаток 0 (сервер отдаёт поле stock). Если поля нет
  // (фикстура или старый кэш ответа) — считаем, что книга в наличии,
  // иначе «Продано» встало бы на весь каталог
  function isSold(book) {
    return Boolean(book) && book.stock !== undefined && book.stock !== null &&
      Number(book.stock) <= 0;
  }

  // Плашка «Продано» вместо кнопки «Купить»: алый «билет» с вырезами
  // («ласточкин хвост») с двух сторон — форма и цвет заданы в CSS (.sold-badge)
  function soldMarkup() {
    return '<span class="sold-badge">Продано</span>';
  }

  // Жёлтая плашка «Зарезервирована» вместо кнопки «Купить»: книгу на час
  // занял другой покупатель (бронь из его корзины)
  function reservedMarkup() {
    return '<span class="reserved-badge">Зарезервирована</span>';
  }

  // Кнопка действия с книгой: в каталоге и избранном — маленькая .add-btn,
  // в окне книги — крупная .btn.btn--primary с подписью [data-add-label].
  // Проданная книга в любом месте получает плашку «Продано», а занятая
  // чужим браузером — жёлтую плашку «Зарезервирована».
  // Разметка, классы, aria-label и data-add остаются байт в байт прежними.
  function bookActionsMarkup(book, added, options) {
    if (isSold(book)) return soldMarkup();
    if (isReservedByOther(book)) return reservedMarkup();

    var opts = options || {};
    var className = opts.className || 'add-btn';
    var labelAttr = opts.labelAttr || '';
    // По умолчанию подпись — .add-btn__text; в окне книги (есть labelAttr)
    // отдельный класс не нужен, там подпись ищется по [data-add-label].
    var labelClass = opts.labelClass === undefined
      ? (labelAttr ? '' : 'add-btn__text')
      : opts.labelClass;
    var labelOpen = '<span' + labelAttr +
      (labelClass ? ' class="' + labelClass + '"' : '') + '>';

    return '<button class="' + className + (added ? ' is-added' : '') + '" type="button" ' +
        'data-add="' + esc(book.id) + '" aria-label="' +
        (added ? 'Убрать из корзины: ' : 'Добавить в корзину: ') + esc(book.title) + '">' +
        icons.bag + labelOpen + buyLabel(added) + '</span></button>';
  }

  function money(value) {
    return Number(value).toLocaleString('ru-RU').replace(/\u00A0/g, ' ') + ' ₽';
  }

  function plural(count, one, few, many) {
    var mod10 = count % 10;
    var mod100 = count % 100;
    if (mod10 === 1 && mod100 !== 11) return one;
    if (mod10 >= 2 && mod10 <= 4 && (mod100 < 10 || mod100 >= 20)) return few;
    return many;
  }

  function booksWord(count) {
    return plural(count, 'книга', 'книги', 'книг');
  }

  function isRare(book) {
    // API считает редкость на сервере (book_type + год издания)
    if (book.rare) return true;
    return book.tag === 'Редкость' || book.tag === 'Антиквариат';
  }

  /* ---------- Иконки ---------- */

  var icons = {
    heart: '<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M12 20.5s-7.6-4.7-7.6-9.5A4.2 4.2 0 0 1 12 8.1a4.2 4.2 0 0 1 7.6 2.9c0 4.8-7.6 9.5-7.6 9.5Z" stroke-linejoin="round"/></svg>',
    bag: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true" focusable="false"><path d="M6 8h12l1 12H5L6 8Z" stroke-linejoin="round"/><path d="M9 8V6.6a3 3 0 0 1 6 0V8"/></svg>',
    search: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true" focusable="false"><circle cx="11" cy="11" r="6"/><path d="m16 16 4 4" stroke-linecap="round"/></svg>',
    close: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true" focusable="false"><path d="m6 6 12 12M18 6 6 18" stroke-linecap="round"/></svg>',
    check: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true" focusable="false"><path d="m5 12.5 4.5 4.5L19 7" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    arrow: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true" focusable="false"><path d="M4 12h15M13 6l6 6-6 6" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    filters: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true" focusable="false"><path d="M4 7h9M17 7h3M4 17h3M11 17h9" stroke-linecap="round"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/></svg>',
    book: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true" focusable="false"><path d="M4 5.6A2.6 2.6 0 0 1 6.6 3H19v15H6.6A2.6 2.6 0 0 0 4 20.6V5.6Z" stroke-linejoin="round"/><path d="M19 18v3H6.6" stroke-linecap="round"/></svg>'
  };

  /* ---------- Проверка состояния ---------- */

  function inCart(id) {
    return state.cart.indexOf(id) !== -1;
  }

  function isFav(id) {
    return state.favs.indexOf(id) !== -1;
  }

  /* ---------- Фильтрация и сортировка ---------- */

  function matchesQuery(book, query) {
    if (!query) return true;
    var haystack = [book.title, book.author, book.publisher, book.category, book.year, book.tag]
      .join(' ')
      .toLowerCase();
    return haystack.indexOf(query) !== -1;
  }

  function filteredBooks() {
    // Данные из БД уже отфильтрованы и отсортированы сервером (/api/books/)
    if (dataSource === 'api') return books.slice();

    var query = state.query.trim().toLowerCase();
    var list = books.filter(function (book) {
      if (state.category !== 'all' && book.category !== state.category) return false;
      // Имя сравниваем без пробелов по краям: сервер тоже режет их (Trim)
      if (state.author !== 'all' && String(book.author || '').trim() !== state.author) return false;
      if (state.conditions.length && state.conditions.indexOf(book.condition) === -1) return false;
      if (state.rareOnly && !isRare(book)) return false;
      if (book.price > state.maxPrice) return false;
      return matchesQuery(book, query);
    });

    switch (state.sort) {
      case 'price-asc':
        list.sort(function (a, b) { return a.price - b.price; });
        break;
      case 'price-desc':
        list.sort(function (a, b) { return b.price - a.price; });
        break;
      case 'year-asc':
        list.sort(function (a, b) { return a.year - b.year; });
        break;
      case 'year-desc':
        list.sort(function (a, b) { return b.year - a.year; });
        break;
      default:
        list.sort(function (a, b) { return b.popularity - a.popularity; });
    }
    return list;
  }

  function filtersActive() {
    return state.conditions.length > 0 || state.rareOnly || state.maxPrice !== PRICE_MAX;
  }

  /* ---------- Списки фильтров (из API или из демо-данных) ---------- */

  function categoryCount(value) {
    for (var index = 0; index < categories.length; index += 1) {
      if (String(categories[index].value) === String(value) && typeof categories[index].count === 'number') {
        return categories[index].count;
      }
    }
    return null;
  }

  function categoryMarkup(item, style) {
    var label = esc(item.label);
    var count = dataSource === 'api' && typeof item.count === 'number' ? item.count : null;
    var counter = count === null ? '' : ' <span data-category-count="' + esc(item.value) + '">' + count + '</span>';

    if (style === 'chips') {
      return '<button class="chip" type="button" data-category="' + esc(item.value) + '">' + label + '</button>';
    }
    return '<li><button type="button" data-category="' + esc(item.value) + '">' + label + counter + '</button></li>';
  }

  // Поиск внутри раздела меню: чип остаётся, если подпись содержит запрос
  function menuMatches(label, query) {
    if (!query) return true;
    return String(label).toLowerCase().indexOf(query) !== -1;
  }

  // Подсветка выбранных чипов (жанр и автор). Вызывается и после поиска
  // в меню: перерисовка innerHTML сбрасывает is-active и aria-pressed
  function syncChipStates() {
    document.querySelectorAll('[data-category]').forEach(function (button) {
      var active = button.dataset.category === state.category;
      button.classList.toggle('is-active', active);
      button.setAttribute('aria-pressed', String(active));
    });
    document.querySelectorAll('[data-author]').forEach(function (button) {
      var active = button.dataset.author === state.author;
      button.classList.toggle('is-active', active);
      button.setAttribute('aria-pressed', String(active));
    });
  }

  // Разделы рисуются из данных: в режиме API это реальные жанры из БД.
  // Поиск в разделе «Рубрики» сужает список жанров по названию
  function renderCategoryLists() {
    var query = menuQueries.categories;
    document.querySelectorAll('[data-category-list]').forEach(function (node) {
      var style = node.getAttribute('data-category-list') || 'side';
      var list = categories.filter(function (item) {
        // Пункт «Все книги» (сброс фильтра) остаётся всегда
        return item.value === 'all' || menuMatches(item.label, query);
      });
      // Поиск не нашёл ни одного жанра — прячем и «Все книги»,
      // вместо чипов показываем подсказку
      var hasMatches = list.some(function (item) { return item.value !== 'all'; });
      if (query && !hasMatches) {
        node.innerHTML = '<span class="menu-empty">Ничего не найдено</span>';
        return;
      }
      node.innerHTML = list.map(function (item) {
        return categoryMarkup(item, style);
      }).join('');
    });
    syncChipStates();
  }

  // Чип автора в меню: data-author хранит имя как есть, его и шлём в API
  function authorMarkup(item) {
    return '<button class="chip" type="button" data-author="' + esc(item.value) + '">' +
      esc(item.label) + '</button>';
  }

  // Авторы рисуются из /api/authors/: без поиска — топ-30 (сервер уже
  // отсортировал по количеству книг), с поиском — все совпадения из списка
  function renderAuthorLists() {
    var query = menuQueries.authors;
    document.querySelectorAll('[data-author-list]').forEach(function (node) {
      // Список авторов ещё не пришёл (первый рендер до ответа API или кэш
      // без авторов): раздел пустой, а не «Ничего не найдено»
      if (!authors.length) { node.innerHTML = ''; return; }
      var rest = authors.filter(function (item) {
        return item.value !== 'all' && menuMatches(item.label, query);
      });
      if (!query) rest = rest.slice(0, AUTHORS_TOP);
      // «Все авторы» — первым чипом; если поиск ничего не нашёл,
      // его тоже прячем и показываем подсказку
      var all = query && !rest.length
        ? []
        : authors.filter(function (item) { return item.value === 'all'; });
      var list = all.concat(rest);
      node.innerHTML = list.length
        ? list.map(authorMarkup).join('')
        : '<span class="menu-empty">Ничего не найдено</span>';
    });
    syncChipStates();
  }

  // Сохранность: в демо-данных это строки, из API — объекты {value, label}
  function renderConditionLists() {
    document.querySelectorAll('[data-condition-list]').forEach(function (node) {
      node.innerHTML = conditions.map(function (item) {
        var value = typeof item === 'string' ? item : item.value;
        var label = typeof item === 'string' ? item : item.label;
        return '<label class="check"><input type="checkbox" value="' + esc(value) + '" data-condition>' +
          esc(label) + '</label>';
      }).join('');
    });
  }

  /* ---------- Состояние каталога и загрузка из API ---------- */

  function showCatalogNotice(text) {
    document.querySelectorAll('[data-catalog-status]').forEach(function (node) {
      node.textContent = text || '';
      node.hidden = !text;
    });
  }

  function renderCatalogStatus(shown) {
    if (dataSource === 'offline') {
      // Каталог не ответил: витрина остаётся пустой — вымышленных лотов в сборке нет
      showCatalogNotice('Каталог временно недоступен — загляните позже.');
    } else if (dataSource === 'api' && catalogMeta.count > shown) {
      showCatalogNotice('Показано ' + shown + ' из ' + catalogMeta.count + ' — уточните фильтры или нажмите «Показать ещё».');
    } else {
      showCatalogNotice('');
    }

    document.querySelectorAll('[data-catalog-more]').forEach(function (node) {
      node.hidden = !(dataSource === 'api' && catalogMeta.page < catalogMeta.pages);
    });
  }

  function requestCatalog(mode) {
    if (!api) return;

    var nextPage = mode === 'more' ? catalogMeta.page + 1 : 1;
    var requestId = ++catalogRequestId;
    catalogLoading = true;
    // Сразу рисуем состояние загрузки: до ответа сети в сетке заглушки без фото.
    // Если книги уже на экране (смена фильтра, «Показать ещё»), сетку не
    // перерисовываем — старые карточки остаются до ответа, без мигания.
    if (mode !== 'more' && !books.length) renderCatalog();

    function apply(result) {
      catalogLoading = false;
      dataSource = 'api';
      catalogMeta = { count: result.count, page: result.page, pages: result.pages };
      setBooks(mode === 'more' ? books.concat(result.books) : result.books);
      // Пришёл свежий каталог (после заказа, смены фильтров) — рекомендации
      // могли устареть по ценам и остаткам, кэш лент сбрасываем
      resetRecsCaches();
      // Свежий каталог мог показать, что книги из корзины распродали —
      // вычищаем их из localStorage до отрисовки счётчиков и корзины
      pruneSoldFromCart();
      renderAll();
      // Статусы броней не входят в кэш каталога: запрашиваем отдельно,
      // чтобы чужие брони рисовались жёлтой плашкой сразу после загрузки
      refreshReservations();
      // Прямая ссылка ?book=<id> со страницы книги: карточку открываем после
      // первого ответа каталога — до него byId ещё пуст
      if (!deepLinkDone) {
        deepLinkDone = true;
        openDeepLinkedBook();
      }
    }

    api.loadBooks(state, nextPage, PAGE_LIMIT, function (fresh) {
      // Кэш показали сразу, свежие данные догнали — перерисовываем без «мигания»
      if (requestId === catalogRequestId) apply(fresh);
    }).then(function (result) {
      if (requestId !== catalogRequestId) return;  // фильтры успели смениться
      apply(result);
    }).catch(function () {
      if (requestId !== catalogRequestId) return;
      catalogLoading = false;
      if (dataSource === 'api' && books.length) {
        // Не смогли догрузить следующую страницу — оставляем то, что уже видно
        showCatalogNotice('Не удалось загрузить ещё книги. Проверьте связь и попробуйте снова.');
        return;
      }
      // API не ответил: витрина остаётся пустой, подставлять вымышленные лоты нельзя
      dataSource = 'offline';
      catalogMeta = { count: 0, page: 1, pages: 1 };
      setBooks([]);
      renderAll();
    });
  }

  // Любое изменение фильтров: в режиме API — новый запрос, иначе — локальная перерисовка
  function refreshCatalog() {
    if (api && dataSource === 'api') {
      requestCatalog('reset');
      return;
    }
    renderCatalog();
  }

  /* ---------- Отрисовка каталога ---------- */

  // Пустая сетка: либо книг ещё нет (каталог не наполнен), либо фильтры ничего не нашли
  function emptyCatalogMarkup() {
    if (!books.length) {
      return '<div class="empty" style="grid-column:1/-1">' +
          '<p class="empty__title">Каталог пополняется</p>' +
          '<p class="small">Книги появятся здесь, как только их опубликуют.</p>' +
        '</div>';
    }
    return '<div class="empty" style="grid-column:1/-1">' +
        '<p class="empty__title">Ничего не нашлось</p>' +
        '<p class="small">Попробуйте изменить запрос или сбросить фильтры — в каталоге ' +
          books.length + ' ' + booksWord(books.length) + '.</p>' +
        '<button class="btn btn--ghost btn--sm" type="button" data-reset-filters>Сбросить фильтры</button>' +
      '</div>';
  }

  // Карточка-заглушка на время загрузки каталога: те же классы и порядок
  // блоков, что у настоящей карточки (цена → название → автор → кнопка
  // задаются order в mobile.css), но без фото и текста — серые плашки.
  // Скринридеру не читается (aria-hidden): о загрузке сообщает счётчик.
  function skeletonCardMarkup() {
    return '<article class="book-card book-card--skeleton" aria-hidden="true">' +
        '<div class="book-card__media"><span class="skeleton skeleton--cover"></span></div>' +
        '<div class="book-card__body">' +
          '<p class="book-card__author"><span class="skeleton skeleton--line skeleton--author"></span></p>' +
          '<h3 class="book-card__title">' +
            '<span class="skeleton skeleton--line skeleton--title"></span>' +
            '<span class="skeleton skeleton--line skeleton--title skeleton--title-short"></span>' +
          '</h3>' +
          '<div class="book-card__foot">' +
            '<p class="book-card__price-box"><span class="skeleton skeleton--line skeleton--price"></span></p>' +
            '<span class="skeleton skeleton--btn"></span>' +
          '</div>' +
        '</div>' +
      '</article>';
  }

  function skeletonMarkup() {
    var html = '';
    for (var index = 0; index < SKELETON_CARDS; index += 1) html += skeletonCardMarkup();
    return html;
  }

  function renderCatalog() {
    var grid = document.querySelector('[data-catalog]');
    if (!grid) return;
    var list = filteredBooks();
    // Заглушки — только пока каталог грузится и показать ещё нечего
    var loading = catalogLoading && !list.length;

    grid.innerHTML = list.length
      ? list.map(cardMarkup).join('')
      : (loading ? skeletonMarkup() : emptyCatalogMarkup());
    grid.setAttribute('aria-busy', String(loading));

    document.querySelectorAll('[data-count]').forEach(function (node) {
      var html;
      if (loading) {
        html = 'Загрузка каталога…';
      } else {
        var total = dataSource === 'api' ? catalogMeta.count : list.length;
        html = '<b>' + total + '</b> ' + booksWord(total);
      }
      // У счётчика role="status": не переписываем его без изменений, иначе
      // скринридер заново объявляет число на действиях с корзиной и профилем
      if (node.innerHTML !== html) node.innerHTML = html;
    });

    // Подсветка выбранных жанра и автора — общая функция (см. syncChipStates)
    syncChipStates();

    document.querySelectorAll('[data-category-count]').forEach(function (node) {
      var value = node.dataset.categoryCount;
      // В режиме API количество приходит с сервера (по всей витрине, а не по странице)
      var fromServer = dataSource === 'api' ? categoryCount(value) : null;
      if (fromServer !== null) {
        node.textContent = fromServer;
        return;
      }
      node.textContent = value === 'all'
        ? books.length
        : books.filter(function (book) {
            return dataSource === 'api' ? book.genreCode === value : book.category === value;
          }).length;
    });

    document.querySelectorAll('[data-filter-dot]').forEach(function (node) {
      node.hidden = !filtersActive();
    });

    document.querySelectorAll('[data-filter-button]').forEach(function (node) {
      node.classList.toggle('is-active', filtersActive());
    });

    document.querySelectorAll('[data-condition]').forEach(function (input) {
      input.checked = state.conditions.indexOf(input.value) !== -1;
    });

    document.querySelectorAll('[data-rare]').forEach(function (input) {
      input.checked = state.rareOnly;
    });

    document.querySelectorAll('[data-max-price]').forEach(function (input) {
      var value = String(state.maxPrice);
      if (input.value !== value) input.value = value;
    });

    document.querySelectorAll('[data-price-label]').forEach(function (node) {
      node.textContent = money(state.maxPrice);
    });

    document.querySelectorAll('[data-sort]').forEach(function (select) {
      select.value = state.sort;
    });

    document.querySelectorAll('[data-search]').forEach(function (input) {
      if (input.value !== state.query) input.value = state.query;
    });

    renderCatalogStatus(list.length);
  }

  // Полная перерисовка: списки фильтров, каталог, корзина, избранное, профиль
  function renderAll() {
    renderCategoryLists();
    renderAuthorLists();
    renderConditionLists();
    renderBadges();
    renderCatalog();
    renderCart();
    renderFavorites();
    renderProfile();
    renderCookies();
  }


  function coverMarkup(book) {
    var cover = book.cover || {};
    return '' +
      '<div class="cover cover--' + esc(cover.pattern || 'frame') + '" ' +
        'style="--cover-bg:' + esc(cover.bg || '#3B2F55') + ';' +
        '--cover-fg:' + esc(cover.fg || '#EDE4F7') + ';' +
        '--cover-accent:' + esc(cover.accent || '#B79BD8') + '">' +
        '<span class="cover__rule"></span>' +
        '<span class="cover__author">' + esc(book.author) + '</span>' +
        '<span class="cover__title">' + esc(book.title) + '</span>' +
        '<span class="cover__mark">' + esc(cover.mark || book.year) + '</span>' +
      '</div>';
  }

  // Фото книги приходят с сервера как book.photos (все) и book.photo (первое).
  // Принимаем только http(s) и локальные пути: javascript:/data: в src нельзя.
  function cleanPhoto(url) {
    var src = url ? String(url) : '';
    return /^(https?:\/\/|\/)[^\s]*$/i.test(src) ? src : '';
  }

  // Первое пригодное фото для маленького превью (рекомендации, корзина,
  // избранное): миниатюра, затем одиночное поле photo, затем первый оригинал.
  // Кандидаты перебираем по очереди: бракованная ссылка (javascript:, data:)
  // не должна отменять следующие — cleanPhoto вернёт '' и пойдём дальше.
  function previewPhoto(book) {
    if (!book) return '';
    var candidates = [
      book.thumbs && book.thumbs[0],
      book.photo,
      book.photos && book.photos[0]
    ];
    for (var index = 0; index < candidates.length; index += 1) {
      var src = cleanPhoto(candidates[index]);
      if (src) return src;
    }
    return '';
  }

  // Слайды карусели: оригинал (full) и превью (preview, только в карточке).
  // photos и thumbs выровнены по индексу; бракованная ссылка photos пропускается
  // вместе со своим превью, чтобы не показать под ней чужую картинку.
  // Нет превью (шаг 2 ещё не догнал книгу) — preview равен оригиналу.
  function carouselPhotos(book, useThumbs) {
    var source = book && Array.isArray(book.photos) ? book.photos : [];
    var thumbs = useThumbs && book && Array.isArray(book.thumbs) ? book.thumbs : [];
    var list = [];
    source.forEach(function (url, index) {
      var full = cleanPhoto(url);
      if (!full) return;
      list.push({ full: full, preview: cleanPhoto(thumbs[index]) || full });
    });
    if (!list.length) {
      var single = cleanPhoto(book && book.photo);
      if (single) list.push({ full: single, preview: single });
    }
    return list;
  }

  // Карусель фото: свайп/скролл с прилипанием к каждому снимку, стрелки и точки.
  // Нет фото — остаётся типографская обложка.
  function carouselMarkup(book, options) {
    var detail = Boolean(options && options.detail);
    // Карточка каталога показывает превью (thumbs), окно книги — полные фото.
    var photos = carouselPhotos(book, !detail);
    if (!photos.length) return coverMarkup(book);

    var multi = photos.length > 1;
    var slides = photos.map(function (photo, index) {
      var full = photo.full;
      var preview = photo.preview;
      // Сразу грузим только активный снимок и соседний: у остальных нет src,
      // ссылка ждёт в data-src до листания (см. carouselReveal).
      var eager = index <= 1;
      var alt = 'Фото ' + (index + 1) + ' из ' + photos.length + ': «' + book.title + '»';
      var img = '<img class="book-photo" ' +
        (eager ? 'src="' + esc(preview) + '"' : 'data-src="' + esc(preview) + '"') +
        (preview !== full ? ' data-full="' + esc(full) + '"' : '') +
        // У ленивого слайда alt пустой (не мигает текстом на 3G),
        // подпись ждёт в data-alt и вернётся при подгрузке
        (eager
          ? ' alt="' + esc(alt) + '"'
          : ' data-alt="' + esc(alt) + '" alt=""') +
        ' loading="lazy" decoding="async">';
      // В каталоге снимок открывает карточку книги — поэтому слайд делаем кнопкой.
      return '<div class="book-carousel__slide" data-carousel-slide="' + index + '">' +
        (detail
          ? img
          : '<button class="book-carousel__slide-btn" type="button" data-open-book="' +
              esc(book.id) + '" aria-label="Подробнее о книге «' + esc(book.title) + '»">' +
              img + '</button>') +
      '</div>';
    }).join('');

    var controls = multi
      ? '<button class="book-carousel__nav book-carousel__nav--prev" type="button" ' +
          'data-carousel-prev aria-label="Предыдущее фото">‹</button>' +
        '<button class="book-carousel__nav book-carousel__nav--next" type="button" ' +
          'data-carousel-next aria-label="Следующее фото">›</button>' +
        '<div class="book-carousel__dots" data-carousel-dots>' +
          photos.map(function (src, index) {
            return '<button class="book-carousel__dot' + (index === 0 ? ' is-active' : '') + '" ' +
              'type="button" data-carousel-dot="' + index + '" ' +
              'aria-label="Фото ' + (index + 1) + '"></button>';
          }).join('') +
        '</div>'
      : '';

    return '<div class="book-carousel' + (detail ? ' book-carousel--detail' : '') + '" ' +
        'data-carousel data-carousel-count="' + photos.length + '">' +
        '<div class="book-carousel__track" data-carousel-track>' + slides + '</div>' +
        controls +
      '</div>';
  }

  /* ---------- Карусель: стрелки, точки, синхронизация ---------- */

  function carouselParts(node) {
    var carousel = node && node.closest ? node.closest('[data-carousel]') : null;
    if (!carousel) return null;
    return { carousel: carousel, track: carousel.querySelector('[data-carousel-track]') };
  }

  function carouselIndex(track) {
    if (!track || !track.clientWidth) return 0;
    return Math.round(track.scrollLeft / track.clientWidth);
  }

  function markCarouselDot(track, index) {
    var carousel = track && track.closest ? track.closest('[data-carousel]') : null;
    if (!carousel || typeof carousel.querySelectorAll !== 'function') return;
    carousel.querySelectorAll('[data-carousel-dot]').forEach(function (dot) {
      dot.classList.toggle('is-active', Number(dot.dataset.carouselDot) === index);
    });
  }

  function carouselScrollTo(track, index) {
    if (!track) return;
    var step = track.clientWidth || 0;
    if (!step) return;
    if (typeof track.scrollTo === 'function') {
      track.scrollTo({ left: index * step, behavior: 'smooth' });
    } else {
      track.scrollLeft = index * step;
    }
  }

  // Ленивая карусель: у неактивных слайдов нет src, только data-src.
  // Открываем активный снимок и соседей (index ± 1), остальные ждут листания.
  function carouselSlides(track) {
    if (!track || typeof track.querySelectorAll !== 'function') return [];
    return Array.prototype.slice.call(track.querySelectorAll('[data-carousel-slide]'));
  }

  function revealSlide(slide) {
    var img = slide && typeof slide.querySelector === 'function'
      ? slide.querySelector('img.book-photo')
      : null;
    if (!img || typeof img.getAttribute !== 'function') return;
    if (img.getAttribute('src')) return;
    var lazy = img.getAttribute('data-src');
    if (!lazy) return;
    var alt = img.getAttribute('data-alt');
    if (alt) img.setAttribute('alt', alt);
    img.setAttribute('src', lazy);
  }

  function carouselReveal(track, index) {
    var slides = carouselSlides(track);
    if (!slides.length) return;
    var current = Number(index) || 0;
    for (var offset = -1; offset <= 1; offset += 1) {
      var slide = slides[current + offset];
      if (slide) revealSlide(slide);
    }
  }

  // Стрелка: шаг на один снимок, не выходя за границы карусели.
  function carouselStep(button, delta) {
    var parts = carouselParts(button);
    if (!parts || !parts.track) return;
    var count = Number(parts.carousel.dataset.carouselCount) || 0;
    var next = carouselIndex(parts.track) + delta;
    if (next < 0) next = 0;
    if (count && next > count - 1) next = count - 1;
    carouselScrollTo(parts.track, next);
    markCarouselDot(parts.track, next);
    carouselReveal(parts.track, next);
  }

  // Точка: сразу к нужному снимку.
  function carouselGoTo(dot) {
    var parts = carouselParts(dot);
    if (!parts || !parts.track) return;
    var index = Number(dot.dataset.carouselDot) || 0;
    carouselScrollTo(parts.track, index);
    markCarouselDot(parts.track, index);
    carouselReveal(parts.track, index);
  }

  // Свайп/скролл: активная точка следует за видимым снимком.
  function bindCarouselScroll() {
    document.addEventListener('scroll', function (event) {
      var track = event && event.target;
      if (track && track.getAttribute && track.getAttribute('data-carousel-track') !== null) {
        var index = carouselIndex(track);
        markCarouselDot(track, index);
        carouselReveal(track, index);
      }
    }, true);
  }

  // Превью не загрузилось (команда build_photo_thumbs ещё не догнала книгу) —
  // показываем полный оригинал из data-full. Ошибка картинки не всплывает,
  // поэтому слушаем документ в фазе перехвата.
  function onPhotoError(event) {
    var img = event && event.target;
    if (!img || typeof img.getAttribute !== 'function') return;
    var isPhoto = img.classList && typeof img.classList.contains === 'function'
      ? img.classList.contains('book-photo')
      : (img.getAttribute('class') || '').split(/\s+/).indexOf('book-photo') !== -1;
    if (!isPhoto) return;
    if (img.getAttribute('data-full-failed') === '1') return;
    var full = img.getAttribute('data-full');
    if (!full) return;
    img.setAttribute('data-full-failed', '1');
    img.setAttribute('src', full);
  }

  function bindPhotoFallback() {
    document.addEventListener('error', onPhotoError, true);
  }

  function cardMarkup(book) {
    var fav = isFav(book.id);
    var added = inCart(book.id);
    return '' +
      '<article class="book-card" data-card="' + esc(book.id) + '">' +
        '<div class="book-card__media">' +
          carouselMarkup(book) +
          (book.tag ? '<span class="book-card__tag">' + esc(book.tag) + '</span>' : '') +
          '<button class="book-card__fav" type="button" data-fav="' + esc(book.id) + '" ' +
            'aria-pressed="' + fav + '" aria-label="' +
            (fav ? 'Убрать из избранного: ' : 'В избранное: ') + esc(book.title) + '">' +
            icons.heart + '</button>' +
        '</div>' +
        '<div class="book-card__body">' +
          '<p class="book-card__author">' + esc(book.author) + '</p>' +
          '<h3 class="book-card__title">' +
            '<button type="button" data-open-book="' + esc(book.id) + '">' + esc(book.title) + '</button>' +
          '</h3>' +
          '<div class="book-card__foot">' +
            '<p class="book-card__price-box">' +
              '<span class="price">' + money(book.price) + '</span>' +
              (book.oldPrice ? '<span class="price--old">' + money(book.oldPrice) + '</span>' : '') +
            '</p>' +
            bookActionsMarkup(book, added) +
          '</div>' +
        '</div>' +
      '</article>';
  }
  /* ---------- Корзина и избранное ---------- */

  function cartList() {
    // Проданные книги в корзину не попадают: если книгу распродали, пока она
    // лежала в корзине (или она осталась в localStorage), она выпадает из
    // корзины, счётчика и заказа — сервер такой заказ всё равно отклонит
    // (book_unavailable)
    return state.cart
      .map(function (id) { return byId[id]; })
      .filter(function (book) { return Boolean(book) && !isSold(book); });
  }

  // Проданные книги выкидываем и из самого state.cart (с записью в
  // localStorage): счётчик, панель и заказ их и так игнорируют, но в памяти
  // они висели бы и молча всплыли в корзине, если книгу снова вернут в наличие
  function pruneSoldFromCart() {
    var kept = state.cart.filter(function (id) { return !isSold(byId[id]); });
    if (kept.length === state.cart.length) return;
    var removed = state.cart.filter(function (id) { return kept.indexOf(id) === -1; });
    state.cart = kept;
    saveJSON(STORAGE.cart, state.cart);
    // Проданная книга не может быть забронирована: чистим и метаданные
    removed.forEach(function (id) {
      delete localReservationMeta[String(id)];
      delete state.reservations[String(id)];
    });
    saveLocalReservationMeta();
    if (!state.cart.length) {
      state.checkout = false;
      state.order = null;
    }
  }

  function favoritesList() {
    return state.favs.map(function (id) { return byId[id]; }).filter(Boolean);
  }

  function cartTotal() {
    return cartList().reduce(function (sum, book) { return sum + book.price; }, 0);
  }

  function renderBadges() {
    // Считаем только реально существующие книги: в localStorage могли остаться
    // id, которых больше нет в каталоге. Иначе бейдж показывал бы больше
    // позиций, чем перечислено в панели корзины/избранного.
    var cartCount = cartList().length;
    var favsCount = favoritesList().length;
    document.querySelectorAll('[data-cart-count]').forEach(function (node) {
      node.textContent = cartCount;
      node.dataset.empty = String(cartCount === 0);
    });
    document.querySelectorAll('[data-fav-count]').forEach(function (node) {
      node.textContent = favsCount;
      node.dataset.empty = String(favsCount === 0);
    });

    // Число в бейдже скринридер не прочитает: aria-label кнопки перекрывает
    // всё её содержимое. Поэтому подпись собираем заново — с количеством
    // и правильным склонением (книга / книги / книг).
    var cartLabel = 'Корзина: ' + (cartCount ? cartCount + ' ' + booksWord(cartCount) : 'пусто');
    var favsLabel = 'Избранные: ' + (favsCount ? favsCount + ' ' + booksWord(favsCount) : 'пусто');
    document.querySelectorAll('[data-open-panel="cart"]').forEach(function (node) {
      node.setAttribute('aria-label', cartLabel);
    });
    document.querySelectorAll('[data-open-panel="favorites"]').forEach(function (node) {
      node.setAttribute('aria-label', favsLabel);
    });
  }

  function emptyMarkup(title, text) {
    return '<div class="empty">' +
        '<p class="empty__title">' + title + '</p>' +
        '<p class="small">' + text + '</p>' +
        '<button class="btn btn--ghost btn--sm" type="button" data-goto-catalog>Перейти в каталог</button>' +
      '</div>';
  }

  // Превью книги в корзине и избранном: миниатюра фото, а если фото нет —
  // типографская обложка. Класс book-photo даёт те же пропорции и рамку,
  // что в каталоге, а data-full — фолбэк на оригинал при ошибке загрузки
  // (подмену делает общий обработчик onPhotoError).
  function cartItemCoverMarkup(book) {
    var photo = previewPhoto(book);
    if (!photo) return coverMarkup(book);
    // data-full — только для случая «превью = первая миниатюра первого снимка»:
    // поле photo (photo_url) может относиться к другой фотографии, и подмена
    // на photos[0] показала бы чужой снимок
    var thumb = cleanPhoto(book.thumbs && book.thumbs[0]);
    var first = cleanPhoto(book.photos && book.photos[0]);
    var fallback = thumb && thumb === photo && first && first !== photo
      ? ' data-full="' + esc(first) + '"' : '';
    return '<img class="book-photo" src="' + esc(photo) + '"' +
        fallback + ' alt="" loading="lazy" decoding="async">';
  }

  function cartItemMarkup(book) {
    return '<article class="cart-item">' +
        '<div class="cart-item__cover">' + cartItemCoverMarkup(book) + '</div>' +
        '<div>' +
          '<p class="cart-item__author">' + esc(book.author) + '</p>' +
          '<p class="cart-item__title">' + esc(book.title) + '</p>' +
          '<p class="cart-item__meta">' + esc(book.year) + ' · ' + esc(book.condition) + ' · 1 экз.</p>' +
          (isReservedByMe(book)
            ? '<p class="cart-item__reserved">Книга зарезервирована за вами на 1 час</p>'
            : '') +
          '<div class="cart-item__row">' +
            '<button class="cart-item__remove" type="button" data-remove="' + esc(book.id) + '">Убрать</button>' +
            '<button class="cart-item__remove" type="button" data-open-book="' + esc(book.id) + '">Подробнее</button>' +
          '</div>' +
        '</div>' +
        '<p class="cart-item__price">' + money(book.price) + '</p>' +
      '</article>';
  }

  function favItemMarkup(book) {
    var added = inCart(book.id);
    return '<article class="cart-item">' +
        '<div class="cart-item__cover">' + cartItemCoverMarkup(book) + '</div>' +
        '<div>' +
          '<p class="cart-item__author">' + esc(book.author) + '</p>' +
          '<p class="cart-item__title">' + esc(book.title) + '</p>' +
          '<p class="cart-item__meta">' + esc(book.year) + ' · ' + esc(book.condition) + '</p>' +
          (isReservedByMe(book)
            ? '<p class="cart-item__reserved">Книга зарезервирована за вами на 1 час</p>'
            : '') +
          '<div class="cart-item__row">' +
            '<button class="cart-item__remove" type="button" data-remove-fav="' + esc(book.id) + '">Убрать</button>' +
            bookActionsMarkup(book, added) +
          '</div>' +
        '</div>' +
        '<p class="cart-item__price">' + money(book.price) + '</p>' +
      '</article>';
  }



  // Часы работы точки 5Post: краткая строка для карточки в запасном списке
  function fivepostHoursText(point) {
    var hours = point && point.work_hours;
    if (!hours) return '';
    if (typeof hours === 'string') return hours;
    if (!Array.isArray(hours)) return '';
    var parts = [];
    hours.forEach(function (item) {
      if (!item) return;
      if (typeof item === 'string') { parts.push(item); return; }
      var day = item.day || '';
      var open = String(item.opensAt || item.open || '');
      var close = String(item.closesAt || item.close || '');
      var time = open && close
        ? open.slice(0, 5) + '–' + close.slice(0, 5)
        : (open || close);
      parts.push([day, time].filter(Boolean).join(' '));
    });
    parts = parts.filter(Boolean);
    if (!parts.length) return '';
    return parts.length > 2 ? parts.slice(0, 2).join(', ') + '…' : parts.join(', ');
  }

  // HTML списка точек 5Post: загрузка / ошибка / пусто / радио-карточки
  function fivepostPointsMarkup() {
    var fp = state.fivepost;
    if (fp.loading) {
      return '<p class="fivepost__status" role="status">Загружаем пункты 5Post…</p>';
    }
    if (fp.error) {
      return '<p class="fivepost__status fivepost__status--error" role="alert">' +
        esc(fp.error) +
        ' <button class="link-btn" type="button" data-fivepost-retry>Повторить</button></p>';
    }
    if (!fp.points.length) {
      return '<p class="fivepost__status">' + (fp.loaded
        ? 'В этом городе пунктов 5Post не найдено. Измените город или запрос.'
        : 'Укажите город и найдите удобный пункт выдачи 5Post.') + '</p>';
    }
    return fp.points.map(function (point) {
      var id = String(point.id || '');
      var checked = fp.selectedId && String(fp.selectedId) === id ? ' checked' : '';
      var meta = [
        point.type_label || point.type || point.point_type || '',
        fivepostHoursText(point)
      ].filter(Boolean).join(' · ');
      return '<label class="fivepost-point">' +
        '<input type="radio" name="fivepost_point" value="' + esc(id) +
          '" data-fivepost-point' + checked + '>' +
        '<span class="fivepost-point__body">' +
          '<span class="fivepost-point__name">' +
            esc(point.name || 'Пункт выдачи 5Post') + '</span>' +
          '<span class="fivepost-point__address">' +
            esc(point.full_address || point.address || '') + '</span>' +
          (meta ? '<span class="fivepost-point__meta">' + esc(meta) + '</span>' : '') +
        '</span></label>';
    }).join('');
  }

  // Точка из callback виджета 5Post → единый формат витрины
  function fivepostPointFromWidget(point) {
    if (!point) return null;
    var rawAddress = point.address;
    var addressText = point.fullAddress || point.resultAddress ||
      (typeof rawAddress === 'string' ? rawAddress : '');
    var city = rawAddress && typeof rawAddress === 'object'
      ? (rawAddress.city || '')
      : (point.city || '');
    return {
      id: String(point.id || ''),
      name: point.name || point.label || '',
      address: addressText || '',
      city: city,
      type: point.type || ''
    };
  }

  // Показать выбранную в виджете точку в панели под картой
  function renderFivePostWidgetInfo(point) {
    var info = document.getElementById('fivepost-point-info') ||
      document.querySelector('[data-fivepost-point-info]');
    if (!info) return;
    var mapped = fivepostPointFromWidget(point);
    if (!mapped || !mapped.id) {
      info.textContent = 'Точка не выбрана';
      return;
    }
    info.innerHTML = '<strong>' + esc(mapped.name) + '</strong><br>' +
      esc(mapped.address) + (mapped.city ? ' · ' + esc(mapped.city) : '');
  }

  // Записать id точки в скрытое поле формы (и в state выбранную точку)
  function setFivePostPointValue(value) {
    var text = String(value || '');
    state.fivepost.selectedId = text;
    document.querySelectorAll('input[name="fivepost_point_id"]').forEach(function (input) {
      input.value = text;
    });
    var form = document.querySelector('[data-checkout-form]');
    if (form && form.elements && form.elements.fivepost_point_id) {
      form.elements.fivepost_point_id.value = text;
    }
  }

  // Сбросить выбранную точку 5Post (сменить город/поиск или вернуться к списку)
  function clearFivePostSelection() {
    state.fivepost.selectedPoint = null;
    setFivePostPointValue('');
    renderFivePostWidgetInfo(null);
  }

  // Блок выбора точки 5Post: карта виджета + запасной список из справочника.
  // Блок скрыт, пока способ доставки не «5Post»; при выключенном флаге сервера
  // не рисуется вовсе. Поля города/поиска и radio доступны с клавиатуры.
  function fivepostMarkup() {
    var fp = state.fivepost;
    if (!fp.enabled) return '';
    var isWidget = fp.view === 'widget';
    return '<fieldset class="fivepost" data-fivepost hidden tabindex="-1" ' +
        'aria-describedby="fivepost-hint fivepost-error">' +
      '<legend class="fivepost__legend">Пункт выдачи 5Post</legend>' +
      '<p class="checkout__note" id="fivepost-hint">Выберите постамат или ' +
        'пункт выдачи 5Post. Сроки и стоимость доставки подтвердит менеджер.</p>' +
      '<div class="fivepost__widget" data-fivepost-widget' +
        (isWidget ? '' : ' hidden') + '>' +
        '<div id="fivepost-map" class="fivepost__map" data-fivepost-map ' +
          'role="region" aria-label="Карта пунктов выдачи 5Post"></div>' +
        '<div id="fivepost-point-info" class="fivepost__point-info" ' +
          'data-fivepost-point-info>Точка не выбрана</div>' +
        '<button class="link-btn" type="button" data-fivepost-fallback>' +
          'Выбрать из списка</button>' +
      '</div>' +
      '<div class="fivepost__list" data-fivepost-list' +
        (isWidget ? ' hidden' : '') + '>' +
        '<div class="fivepost__filters">' +
          '<label class="field"><span>Город</span>' +
            '<input type="text" name="fivepost_city" data-fivepost-city value="' +
              esc(fp.city) + '" autocomplete="address-level2" ' +
              'placeholder="Сочи"></label>' +
          '<label class="field"><span>Поиск пункта</span>' +
            '<input type="search" name="fivepost_query" data-fivepost-query value="' +
              esc(fp.query) + '" placeholder="Улица, название или район"></label>' +
        '</div>' +
        '<div class="fivepost__points" data-fivepost-points role="radiogroup" ' +
          'aria-label="Пункты выдачи 5Post">' + fivepostPointsMarkup() + '</div>' +
      '</div>' +
      '<p class="fivepost__error" id="fivepost-error" data-fivepost-error ' +
        'role="alert"></p>' +
      '<input type="hidden" name="fivepost_point_id" value="' +
        esc(fp.selectedId) + '">' +
    '</fieldset>';
  }

  // Перерисовать список точек и текст ошибки в уже открытой форме заказа
  function renderFivePostPoints() {
    document.querySelectorAll('[data-fivepost-points]').forEach(function (node) {
      node.innerHTML = fivepostPointsMarkup();
    });
  }

  // Подключить скрипт виджета 5Post (URL и ключ приходят из /config/)
  function loadFivePostScript(url, onload, onerror) {
    var script = document.createElement('script');
    script.src = url;
    script.async = true;
    script.setAttribute('data-fivepost-widget', '1');
    script.onload = onload;
    script.onerror = onerror;
    var holder = document.head || document.body;
    if (!holder || typeof holder.appendChild !== 'function') {
      onerror();
      return null;
    }
    holder.appendChild(script);
    return script;
  }

  // Создать карту виджета 5Post; при ошибке — запасной список точек
  function createFivePostMap() {
    var fp = state.fivepost;
    var mapNode = document.querySelector('#fivepost-map');
    // Форма могла перерисоваться: старый виджет держит отсоединённый узел —
    // уничтожаем его и создаём карту заново в актуальном DOM
    if (fp.widget && fp.mapNode !== mapNode) {
      if (typeof fp.widget.destroy === 'function') {
        try { fp.widget.destroy(); } catch (error) { /* уже не нужен */ }
      }
      fp.widget = null;
      fp.mapNode = null;
    }
    if (fp.widget) return;
    if (!mapNode || !window.fivepost ||
        typeof window.fivepost.PickupPointsMap !== 'function') {
      switchFivePostToList();
      return;
    }
    try {
      fp.mapNode = mapNode;
      fp.widget = new window.fivepost.PickupPointsMap({
        apikey: fp.widgetKey,
        target: '#fivepost-map',
        onSelectPoint: function (point) {
          var mapped = fivepostPointFromWidget(point);
          fp.selectedPoint = mapped;
          setFivePostPointValue(mapped ? mapped.id : '');
          renderFivePostWidgetInfo(point);
          clearFivePostFormError();
        },
        onCancel: function () { clearFivePostSelection(); },
        onInit: function () { /* карта готова */ }
      });
    } catch (error) {
      fp.widget = null;
      fp.mapNode = null;
      switchFivePostToList();
    }
  }

  // Виджет не загрузился/не настроен — показываем список точек без
  // перерисовки формы, чтобы не потерять уже введённые контакты
  function switchFivePostToList() {
    var fp = state.fivepost;
    if (fp.widget && typeof fp.widget.destroy === 'function') {
      try { fp.widget.destroy(); } catch (error) { /* карта уже мертва */ }
    }
    if (fp.widgetTimer) {
      window.clearTimeout(fp.widgetTimer);
      fp.widgetTimer = null;
    }
    fp.widget = null;
    fp.mapNode = null;
    fp.widgetLoading = false;
    fp.view = 'list';
    document.querySelectorAll('[data-fivepost-widget]').forEach(function (node) {
      node.hidden = true;
    });
    document.querySelectorAll('[data-fivepost-list]').forEach(function (node) {
      node.hidden = false;
    });
    renderFivePostPoints();
    ensureFivePostPoints();
  }

  // Инициализация выбранного режима: виджет 5Post или запасной список
  function initFivePostWidget() {
    var fp = state.fivepost;
    if (fp.view !== 'widget') { ensureFivePostPoints(); return; }
    if (!fp.widgetUrl || !fp.widgetKey) { switchFivePostToList(); return; }
    var mapNode = document.querySelector('#fivepost-map');
    if (fp.widget && fp.mapNode === mapNode && mapNode) return;
    if (window.fivepost && typeof window.fivepost.PickupPointsMap === 'function') {
      createFivePostMap();
      return;
    }
    if (fp.widgetLoading) return;
    fp.widgetLoading = true;
    fp.widgetTimer = window.setTimeout(function () {
      fp.widgetTimer = null;
      if (!fp.widget) switchFivePostToList();
    }, 8000);
    var done = function () {
      if (fp.widgetTimer) window.clearTimeout(fp.widgetTimer);
      fp.widgetTimer = null;
      fp.widgetLoading = false;
      if (window.fivepost && typeof window.fivepost.PickupPointsMap === 'function') {
        createFivePostMap();
      } else {
        switchFivePostToList();
      }
    };
    var fail = function () {
      if (fp.widgetTimer) window.clearTimeout(fp.widgetTimer);
      fp.widgetTimer = null;
      fp.widgetLoading = false;
      switchFivePostToList();
    };
    loadFivePostScript(fp.widgetUrl, done, fail);
  }

  // Загрузить точки 5Post с сервера; устаревшие ответы отбрасываются
  function loadFivePostPoints() {
    var fp = state.fivepost;
    if (!fp.enabled) return;
    if (!api || typeof api.loadFivePostPoints !== 'function') {
      fp.loading = false;
      fp.loaded = true;
      fp.error = 'Не удалось загрузить пункты 5Post.';
      renderFivePostPoints();
      return;
    }
    fp.requestId += 1;
    var requestId = fp.requestId;
    fp.loading = true;
    fp.error = '';
    renderFivePostPoints();
    api.loadFivePostPoints({ city: fp.city, q: fp.query, limit: 50 })
      .then(function (result) {
        if (requestId !== fp.requestId) return;  // ответ на старый фильтр
        fp.loading = false;
        fp.loaded = true;
        fp.points = (result && result.results) || [];
        // Выбранная точка исчезла из новой выдачи — сбрасываем выбор
        if (fp.selectedId && !fp.points.some(function (point) {
          return String(point.id) === String(fp.selectedId);
        })) {
          clearFivePostSelection();
        }
        renderFivePostPoints();
      })
      .catch(function (error) {
        if (requestId !== fp.requestId) return;
        fp.loading = false;
        fp.loaded = true;
        fp.points = [];
        fp.error = 'Не удалось загрузить пункты 5Post' +
          (error && error.message ? ': ' + error.message : '.');
        renderFivePostPoints();
      });
  }

  // Debounce для полей города/поиска: не дёргаем API на каждый символ.
  // requestId растёт сразу — ответ на старый запрос не примется даже в окне
  // ожидания нового запроса.
  function scheduleFivePostPointsLoad() {
    var fp = state.fivepost;
    fp.requestId += 1;
    window.clearTimeout(fp.timer);
    fp.timer = window.setTimeout(loadFivePostPoints, 300);
  }

  function ensureFivePostPoints() {
    var fp = state.fivepost;
    if (!fp.enabled || fp.loading) return;
    if (!fp.loaded) loadFivePostPoints();
  }

  function initFivePostForCheckout() {
    if (!state.fivepost.enabled) return;
    if (state.fivepost.view === 'widget') {
      initFivePostWidget();
    } else {
      renderFivePostPoints();
      ensureFivePostPoints();
    }
  }

  // Однократная загрузка публичного конфига 5Post при старте в API-режиме.
  // Если сервер недоступен/эндпоинта нет — пункт 5Post просто не показываем.
  function loadFivePostConfig() {
    var fp = state.fivepost;
    if (!api || dataSource !== 'api' ||
        typeof api.loadFivePostConfig !== 'function') {
      fp.configLoaded = true;
      fp.enabled = false;
      return;
    }
    if (fp.configLoading || fp.configLoaded) return;
    fp.configLoading = true;
    api.loadFivePostConfig().then(function (config) {
      fp.configLoading = false;
      fp.configLoaded = true;
      fp.enabled = Boolean(config && config.enabled);
      fp.widgetUrl = (config && config.widget_script_url) || '';
      fp.widgetKey = (config && config.widget_api_key) || '';
      fp.view = (fp.widgetUrl && fp.widgetKey) ? 'widget' : 'list';
      // Форма уже могла быть открыта до ответа конфига — перерисовываем,
      // чтобы добавить пункт «5Post» в список доставки. Введённые контакты
      // сохраняем: пользователь мог успеть начать заполнять форму.
      if (state.checkout && !state.order) {
        var oldForm = document.querySelector('[data-checkout-form]');
        var saved = null;
        if (oldForm && oldForm.elements) {
          saved = {
            name: oldForm.elements.name ? oldForm.elements.name.value : '',
            phone: oldForm.elements.phone ? oldForm.elements.phone.value : '',
            email: oldForm.elements.email ? oldForm.elements.email.value : '',
            agree: oldForm.elements.agree ? oldForm.elements.agree.checked : false,
            delivery: oldForm.elements.delivery ? oldForm.elements.delivery.value : 'courier'
          };
        }
        // Форма перерисуется — старый виджет держал бы отсоединённый узел
        if (state.fivepost.widget) {
          if (typeof state.fivepost.widget.destroy === 'function') {
            try { state.fivepost.widget.destroy(); } catch (error) { /* уже не нужен */ }
          }
          state.fivepost.widget = null;
          state.fivepost.mapNode = null;
        }
        renderCart();
        if (saved) {
          var newForm = document.querySelector('[data-checkout-form]');
          if (newForm && newForm.elements) {
            if (newForm.elements.name) newForm.elements.name.value = saved.name;
            if (newForm.elements.phone) newForm.elements.phone.value = saved.phone;
            if (newForm.elements.email) newForm.elements.email.value = saved.email;
            if (newForm.elements.agree) newForm.elements.agree.checked = saved.agree;
            if (newForm.elements.delivery) {
              newForm.elements.delivery.value = saved.delivery;
              if (saved.delivery === 'fivepost') {
                onDeliveryChange(newForm.elements.delivery);
              }
            }
          }
        }
        var select = document.querySelector('[data-delivery]');
        if (!saved && select && select.value === 'fivepost') initFivePostForCheckout();
      }
    }).catch(function () {
      fp.configLoading = false;
      fp.configLoaded = true;
      fp.enabled = false;
    });
  }

  // Очистить текст ошибки валидации блока 5Post (при выборе точки/способа)
  function clearFivePostFormError() {
    document.querySelectorAll('[data-fivepost-error]').forEach(function (node) {
      node.textContent = '';
    });
    var block = document.querySelector('[data-fivepost]');
    if (block) {
      block.classList.remove('is-invalid');
      block.setAttribute('aria-invalid', 'false');
    }
  }

  // Переключение способа доставки: показываем/прячем блок 5Post
  function onDeliveryChange(select) {
    var value = select && select.value;
    var block = document.querySelector('[data-fivepost]');
    if (block) block.hidden = value !== 'fivepost';
    clearFivePostFormError();
    if (value === 'fivepost') {
      if (!state.fivepost.enabled) {
        toast('Доставка 5Post пока недоступна');
        return;
      }
      initFivePostForCheckout();
    }
  }

  function checkoutMarkup() {
    // Вошедшему подставляем контакты из профиля (регистрация/вход):
    // имя, телефон и email (решение человека 2026-12-23)
    var user = state.user || {};
    return '<form class="checkout" data-checkout-form novalidate>' +
        '<p class="checkout__note">Проверьте контактные данные — менеджер свяжется в течение рабочего дня, ' +
          'чтобы подтвердить сохранность и удобное время доставки.</p>' +
        '<label class="field"><span>Имя и фамилия</span>' +
          '<input name="name" type="text" autocomplete="name" placeholder="Анна Петрова" value="' +
            esc(user.name || '') + '" required></label>' +
        '<label class="field"><span>Телефон</span>' +
          '<input name="phone" type="tel" autocomplete="tel" placeholder="+7 900 000-00-00" value="' +
            esc(user.phone || '') + '" required></label>' +
        '<label class="field"><span>Email</span>' +
          '<input name="email" type="email" autocomplete="email" placeholder="anna@mail.ru" value="' +
            esc(user.email || '') + '"></label>' +
        '<label class="field"><span>Как получить</span>' +
          '<select name="delivery" data-delivery>' +
            '<option value="courier">Курьер по Сочи</option>' +
            '<option value="post">Почта России</option>' +
            '<option value="pickup">Самовывоз: Сочи, Дагомыс</option>' +
            (state.fivepost.enabled
              ? '<option value="fivepost">5Post: постамат или ПВЗ</option>'
              : '') +
          '</select></label>' +
        fivepostMarkup() +
        '<label class="check"><input type="checkbox" name="agree" required>' +
          'Согласен с условиями обработки персональных данных</label>' +
        '<div class="sum sum--total"><span>К оплате</span><b>' + money(cartTotal()) + '</b></div>' +
        '<button class="btn btn--primary btn--block" type="submit">Подтвердить заказ</button>' +
        '<button class="btn btn--ghost btn--block" type="button" data-checkout-back>Вернуться в корзину</button>' +
      '</form>';
  }

  function orderDoneMarkup() {
    var order = state.order || {};
    var fivepost = '';
    if (order.delivery === 'fivepost') {
      var point = order.fivepost_point || {};
      var address = point.address || point.full_address || point.name || '';
      fivepost = '<p class="order-done__delivery">Доставка: 5Post' +
        (address ? ', пункт: ' + esc(address) : '') + '</p>';
      if (order.track) {
        fivepost += '<p class="small"><a class="order-done__track" target="_blank" ' +
          'rel="noopener" href="https://fivepost.ru/tracking?id=' +
          encodeURIComponent(order.track) + '">Отследить заказ 5Post</a></p>';
      }
    }
    return '<div class="order-done">' +
        '<div class="order-done__mark">' + icons.check + '</div>' +
        '<p class="order-done__num">Заказ ' + esc(order.number || '') + '</p>' +
        '<h3>Спасибо, заказ принят</h3>' +
        fivepost +
        '<p>Мы проверим сохранность экземпляров, упакуем в крафт и защитный бокс и позвоним по номеру ' +
          esc(order.phone || '') + ' в течение рабочего дня.</p>' +
        (order.email ? '<p class="small">Подтверждение отправили на ' + esc(order.email) + '.</p>' : '') +
        '<button class="btn btn--ghost btn--sm" type="button" data-goto-catalog>Вернуться в каталог</button>' +
      '</div>';
  }

  function renderCart() {
    var body = document.querySelector('[data-cart-body]');
    var foot = document.querySelector('[data-cart-foot]');
    if (!body || !foot) return;
    var items = cartList();

    if (state.checkout) {
      body.innerHTML = state.order ? orderDoneMarkup() : checkoutMarkup();
      foot.hidden = true;
      body.scrollTop = 0;
      return;
    }

    foot.hidden = false;

    if (!items.length) {
      body.innerHTML = emptyMarkup('Корзина пуста',
        'Загляните в каталог — у каждой книги есть история, а у некоторых ещё и экслибрис.');
      foot.innerHTML = '<p class="checkout__note">Доставка: курьер по Сочи, ' +
        'Почта России, 5Post (постамат/ПВЗ) или самовывоз. ' +
        'Каждый экземпляр упаковываем вручную.</p>';
      return;
    }

    body.innerHTML = items.map(cartItemMarkup).join('') +
      // Рекомендации внизу корзины: слот наполняет renderCartRecommendations()
      '<section class="recs recs--cart" data-cart-recs hidden></section>';
    renderCartRecommendations();
    foot.innerHTML = '' +
      '<div class="sum"><span>Книги (' + items.length + ')</span><span>' + money(cartTotal()) + '</span></div>' +
      '<div class="sum"><span>Доставка</span><span>По тарифу</span></div>' +
      '<div class="sum sum--total"><span>Итого</span><b>' + money(cartTotal()) + '</b></div>' +
      '<div class="cart-foot__action"><button class="btn btn--primary btn--block" type="button" ' +
        'data-checkout>Оформить заказ</button></div>' +
      '<p class="checkout__note cart-foot__note">Оплата после подтверждения сохранности. ' +
        'Отменить заказ можно в течение суток.</p>';
  }

  function renderFavorites() {
    var body = document.querySelector('[data-fav-body]');
    var foot = document.querySelector('[data-fav-foot]');
    if (!body || !foot) return;
    var items = favoritesList();

    if (!items.length) {
      body.innerHTML = emptyMarkup('Пока пусто',
        'Нажмите на сердце у книги — сохраним её здесь, даже если вы закроете страницу.');
      foot.innerHTML = '<p class="checkout__note">Избранное хранится в этом браузере. ' +
        'Мы не отправляем письма без вашего согласия.</p>';
      return;
    }

    body.innerHTML = items.map(favItemMarkup).join('');
    // Проданные и занятые чужим браузером книги в корзину не переносим:
    // доступны только те, что не в корзине и ещё есть в наличии.
    var availableBooks = items.filter(function (book) {
      return !inCart(book.id) && !isSold(book) && !isReservedByOther(book);
    });
    var available = availableBooks.length;
    var hasSold = items.some(isSold);
    var hasReserved = items.some(isReservedByOther);
    var hasMine = items.some(isReservedByMe);
    foot.innerHTML = '' +
      '<div class="cart-foot__action"><button class="btn btn--primary btn--block" type="button" ' +
        'data-add-all' + (available ? '' : ' disabled') + '>' +
        (available ? 'Добавить всё в корзину'
          : (hasSold ? 'Проданные книги недоступны'
            : (hasReserved ? 'Зарезервированные книги недоступны' : 'Всё уже в корзине'))) + '</button></div>' +
      '<p class="checkout__note cart-foot__note">Каждый экземпляр существует в единственном числе' +
        (hasMine ? ' — книга зарезервирована за вами на 1 час.' : '.') + '</p>';
  }

  /* ---------- Вход и регистрация ---------- */

  // Вкладки одна на обе формы: «Вход» — почта и пароль, «Регистрация» — ещё
  // имя, телефон и согласие. Открытая вкладка живёт в state.profileTab.
  function profileTabsMarkup() {
    var login = state.profileTab !== 'register';
    return '<div class="profile__tabs" role="tablist" aria-label="Вход или регистрация">' +
        '<button class="profile__tab' + (login ? ' is-active' : '') + '" type="button" role="tab" ' +
          'aria-selected="' + login + '" data-profile-tab="login">Вход</button>' +
        '<button class="profile__tab' + (login ? '' : ' is-active') + '" type="button" role="tab" ' +
          'aria-selected="' + !login + '" data-profile-tab="register">Регистрация</button>' +
      '</div>';
  }

  function profileLoginMarkup() {
    // Имя и телефон при входе необязательны, но нужны, чтобы подставлять их
    // в форму заказа (решение человека 2026-12-23): без них у вошедшего
    // в заказе заполнялась бы только почта
    return '<form class="profile" data-profile-form="login" novalidate>' +
        '<label class="field"><span>Email</span>' +
          '<input name="email" type="email" autocomplete="email" placeholder="anna@mail.ru" required></label>' +
        '<label class="field"><span>Пароль</span>' +
          '<input name="password" type="password" autocomplete="current-password" ' +
            'placeholder="Не меньше 6 символов" required></label>' +
        '<label class="field"><span>Как вас зовут</span>' +
          '<input name="name" type="text" autocomplete="name" placeholder="Анна"></label>' +
        '<label class="field"><span>Телефон</span>' +
          '<input name="phone" type="tel" autocomplete="tel" placeholder="+7 900 000-00-00"></label>' +
        '<button class="btn btn--primary btn--block" type="submit">Войти</button>' +
        '<button class="link-btn" type="button" data-profile-forgot>Забыли пароль?</button>' +
        '<p class="profile__note">Сайт демонстрационный: пароль никуда не отправляется и не сохраняется. ' +
          'Избранное и корзина остаются в этом браузере. Имя и телефон подставим в форму заказа.</p>' +
      '</form>';
  }

  function profileRegisterMarkup() {
    return '<form class="profile" data-profile-form="register" novalidate>' +
        '<label class="field"><span>Как вас зовут</span>' +
          '<input name="name" type="text" autocomplete="name" placeholder="Анна" required></label>' +
        '<label class="field"><span>Email</span>' +
          '<input name="email" type="email" autocomplete="email" placeholder="anna@mail.ru" required></label>' +
        '<label class="field"><span>Телефон</span>' +
          '<input name="phone" type="tel" autocomplete="tel" placeholder="+7 900 000-00-00"></label>' +
        '<label class="field"><span>Пароль</span>' +
          '<input name="password" type="password" autocomplete="new-password" ' +
            'placeholder="Не меньше 6 символов" required></label>' +
        '<label class="check"><input type="checkbox" name="agree" required>' +
          'Согласен с условиями обработки персональных данных</label>' +
        '<button class="btn btn--primary btn--block" type="submit">Создать аккаунт</button>' +
        '<p class="profile__note">Аккаунт нужен, чтобы избранное и заказы были при вас. ' +
          'Пароль не сохраняем: на демонстрационном сайте вход без проверки.</p>' +
      '</form>';
  }

  function profileFormMarkup() {
    return profileTabsMarkup() +
      (state.profileTab === 'register' ? profileRegisterMarkup() : profileLoginMarkup());
  }

  // Меню вошедшего пользователя: четыре пункта в порядке, заданном человеком
  // (2026-12-23): каталог, избранные, корзина, выход. Кнопки переиспользуют те
  // же обработчики, что и остальной сайт: data-goto-catalog закрывает шторки и
  // скроллит к каталогу, data-open-panel="favorites"/"cart" открывают свои
  // панели (openPanel сам закрывает профиль), data-profile-logout стирает
  // запись и возвращает форму входа.
  function profileWelcomeMarkup(user) {
    var hello = user.name ? 'Здравствуйте, ' + esc(user.name) : 'Здравствуйте';
    return '<div class="profile-done">' +
        '<div class="profile-done__mark">' + icons.check + '</div>' +
        '<p class="profile-done__hello">' + hello + '</p>' +
        '<p class="small">Вы вошли как ' + esc(user.email) + '. Избранное и корзина хранятся ' +
          'в этом браузере и никуда не отправляются.</p>' +
        // 1. Каталог
        '<button class="btn btn--primary btn--block" type="button" data-goto-catalog>Перейти в каталог</button>' +
        // 2. Избранные — открывает шторку избранного вместо профиля
        '<button class="btn btn--ghost btn--block" type="button" data-open-panel="favorites">Избранные</button>' +
        // 3. Корзина — открывает шторку корзины вместо профиля
        '<button class="btn btn--ghost btn--block" type="button" data-open-panel="cart">Корзина</button>' +
        // 4. Выход — стирает запись пользователя и возвращает форму входа
        '<button class="btn btn--ghost btn--block" type="button" data-profile-logout>Выход</button>' +
      '</div>';
  }

  // Подпись того, что уже нарисовано в шторке. Перерисовываем, только когда
  // сменился пользователь или вкладка: renderAll() зовётся на каждый ответ
  // каталога и фильтров, и без этой проверки введённые email и пароль
  // стирались бы прямо во время набора.
  var profileRendered = null;

  function renderProfile() {
    // Пункт «Вход» в бургер-меню: для вошедшего это уже «Профиль».
    // Меняем подпись до проверки шторки — кнопка должна обновиться, даже
    // если на странице нет самой шторки профиля.
    var menuText = state.user ? 'Профиль' : 'Вход';
    // Скринридеру для вошедшего сообщаем имя/почту, как у кнопки нижнего меню
    var menuLabel = state.user
      ? 'Профиль: ' + (state.user.name || state.user.email)
      : 'Вход';
    document.querySelectorAll('[data-menu-profile-label]').forEach(function (node) {
      // Не трогаем DOM, если подпись уже правильная: renderAll() зовётся
      // на каждый ответ каталога и фильтров.
      if (node.textContent !== menuText) node.textContent = menuText;
      if (node.getAttribute('aria-label') !== menuLabel) {
        node.setAttribute('aria-label', menuLabel);
      }
    });

    var body = document.querySelector('[data-profile-body]');
    if (!body) return;

    var signature = (state.user
      ? 'user:' + state.user.email + '|' + state.user.name
      : 'guest') + '|' + state.profileTab;

    if (signature !== profileRendered) {
      profileRendered = signature;
      body.innerHTML = state.user ? profileWelcomeMarkup(state.user) : profileFormMarkup();
      body.scrollTop = 0;
    }

    // Подпись кнопки нижнего меню: скринридер скажет, кто вошёл.
    var label = state.user
      ? 'Профиль: ' + (state.user.name || state.user.email)
      : 'Профиль';
    document.querySelectorAll('[data-profile-label]').forEach(function (node) {
      node.setAttribute('aria-label', label);
    });
  }

  // Проверка полей — те же правила, что в форме заказа: обёртка .field
  // получает класс is-invalid, фокус уходит в первое неверное поле.
  function submitProfile(form) {
    var mode = form.getAttribute('data-profile-form') === 'register' ? 'register' : 'login';
    var fields = form.elements || {};
    var name = fields.name;
    var email = fields.email;
    var password = fields.password;
    var agree = fields.agree;
    var invalid = [];

    if (form.querySelectorAll) {
      form.querySelectorAll('.field, .check').forEach(function (field) {
        field.classList.remove('is-invalid');
      });
    }

    if (mode === 'register' && (!name || name.value.trim().length < 2)) invalid.push(name);
    if (!email || !/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(email.value.trim())) invalid.push(email);
    if (!password || password.value.length < 6) invalid.push(password);
    if (mode === 'register' && agree && !agree.checked) invalid.push(agree);

    invalid.forEach(function (input) {
      if (!input || !input.closest) return;
      var field = input.closest('.field') || input.closest('.check');
      if (field) field.classList.add('is-invalid');
    });

    if (invalid.length) {
      if (invalid[0] && invalid[0].focus) invalid[0].focus();
      toast(mode === 'register' ? 'Проверьте поля регистрации' : 'Проверьте email и пароль');
      return;
    }

    // Сервера нет, поэтому «вход» — это запись имени и почты в браузере.
    // При регистрации имя спрашиваем, при входе берём из прежней записи,
    // если почта совпала. Пароль не сохраняем нигде.
    var previous = readUser();
    var sameEmail = previous && previous.email === email.value.trim();
    // Имя и телефон сохраняем в обоих режимах: при регистрации — из формы,
    // при входе — из необязательных полей формы входа, а если их оставили
    // пустыми и почта совпала — из прежней записи (2026-12-23)
    var nameValue = name && name.value ? name.value.trim() : '';
    var phoneField = fields.phone;
    var phoneValue = phoneField && phoneField.value ? phoneField.value.trim() : '';
    // Если в форме имя/телефон не заполнены — берём из прежней записи
    // (та же почта) или из запомненных контактов по почте (2026-12-23)
    var contact = savedContact(email.value.trim());
    state.user = {
      name: nameValue || (sameEmail ? previous.name : '') || contact.name,
      email: email.value.trim(),
      phone: phoneValue || (sameEmail ? (previous.phone || '') : '') || contact.phone
    };
    // Запоминаем контакты по почте отдельно от профиля — выход их не сотрёт
    rememberContact(state.user.email, state.user.name, state.user.phone);

    saveUser(state.user);
    renderProfile();
    toast(mode === 'register'
      ? 'Аккаунт создан — ' + state.user.email
      : 'Вы вошли как ' + state.user.email);
  }

  function logoutProfile() {
    // Перед выходом сохраняем контакты по почте: при следующем входе
    // имя и телефон подставятся без повторного ввода (2026-12-23)
    if (state.user) rememberContact(state.user.email, state.user.name, state.user.phone);
    state.user = null;
    state.profileTab = 'login';
    saveUser(null);
    renderProfile();
    toast('Вы вышли из профиля');
  }

  /* ---------- Плашка про куки ---------- */

  // Плашка живёт на обеих версиях страниц (shared/cookies.html).
  // Показываем её, пока в localStorage нет флага согласия: закрыл — не мешаем.
  function cookiesNode() {
    return document.querySelector('[data-cookies]');
  }

  function renderCookies() {
    var node = cookiesNode();
    if (!node) return;
    var accepted = readFlag(STORAGE.cookies);
    node.classList.toggle('is-open', !accepted);
    node.setAttribute('aria-hidden', String(accepted));

    // Запас снизу для страницы: плашка висит поверх подвала, поэтому тело
    // получает класс, а высоту плашки (она зависит от переноса текста) меряем
    // по факту и отдаём в CSS переменной --cookies-h.
    if (document.body && document.body.classList) {
      document.body.classList.toggle('is-cookies-open', !accepted);
    }
    if (!accepted && document.body && document.body.style && document.body.style.setProperty) {
      document.body.style.setProperty('--cookies-h', node.offsetHeight + 'px');
    }
  }

  function acceptCookies() {
    var node = cookiesNode();
    // Фокус мог стоять на кнопке плашки: она сейчас уедет за экран,
    // и без переноса фокуса Tab начнётся с начала страницы
    var focusInside = Boolean(node && document.activeElement &&
      typeof node.contains === 'function' && node.contains(document.activeElement));

    if (!writeFlag(STORAGE.cookies)) {
      // Приватный режим: запомнить выбор негде — говорим правду, плашка остаётся
      toast('Не получилось запомнить выбор — плашка появится снова');
      return;
    }

    if (focusInside) {
      var logo = document.querySelector('.logo');
      if (logo && typeof logo.focus === 'function') {
        try { logo.focus({ preventScroll: true }); } catch (error) { logo.focus(); }
      }
    }

    renderCookies();
  }

  // «Подробнее» — окно с перечнем того, что сайт держит в браузере.
  // Рекламных и аналитических куки у витрины нет, поэтому список короткий
  // и совпадает с ключами STORAGE: врать про «партнёров» не нужно.
  // Про сервер сказано отдельно: каталог и заказы идут в /api/, но куки
  // и localStorage к этому отношения не имеют.
  function cookiesInfoMarkup() {
    return '<h2 class="book-detail__title" id="modal-title">Куки и память браузера</h2>' +
        '<p class="book-detail__desc">Сайт не ставит рекламных и аналитических куки. Всё, что ' +
          'нужно для работы витрины, лежит в localStorage этого браузера. На сервер уходят ' +
          'оформленный заказ (имя, телефон и состав корзины) и бронь книги в корзине ' +
          '(номер книги и анонимный идентификатор этого браузера).</p>' +
        '<dl class="specs">' +
          specMarkup('Корзина', 'gory-knig:cart:v1') +
          specMarkup('Избранное', 'gory-knig:favs:v1') +
          // Брони книг на 1 час и анонимный ключ браузера для них
          specMarkup('Брони', 'gory-knig:reservations:v1 — до какого времени книги заняты') +
          specMarkup('Токен браузера', 'gory-knig:client:v1 — анонимный номер для брони') +
          specMarkup('Вход', 'gory-knig:user:v1 — имя и почта, пароль не хранится') +
          // ОТКЛЮЧЕНО 2026-12-22: ключ gory-knig:hints:v1 больше не используется
          // specMarkup('Подсказки', 'gory-knig:hints:v1 — что окно уже показали') +
          specMarkup('Согласие', 'gory-knig:cookies:v1 — что плашку закрыли') +
        '</dl>' +
        '<p class="book-detail__note">' + icons.check +
          'Очистка данных сайта в браузере стирает всё перечисленное: корзина, избранное ' +
          'и вход начнутся заново.</p>';
  }

  function openCookiesInfo() {
    openModal(cookiesInfoMarkup());
  }

  /* ---------- Подробности о книге ---------- */

  function specMarkup(term, value) {
    return '<div><dt>' + esc(term) + '</dt><dd>' + esc(value) + '</dd></div>';
  }

  function bookDetailMarkup(book) {
    var fav = isFav(book.id);
    var added = inCart(book.id);
    var sold = isSold(book);
    var reservedMine = isReservedByMe(book);
    var reservedOther = isReservedByOther(book);
    return '<div class="book-detail">' +
        '<div class="book-detail__media">' + carouselMarkup(book, { detail: true }) + '</div>' +
        '<div class="book-detail__info">' +
          '<div class="book-detail__eyebrow">' +
            (book.tag ? '<span class="pill pill--accent">' + esc(book.tag) + '</span>' : '') +
            '<span class="pill">' + esc(book.category) + '</span>' +
          '</div>' +
          '<h2 class="book-detail__title" id="modal-title">' + esc(book.title) + '</h2>' +
          '<p class="book-detail__author">' + esc(book.author) + '</p>' +
          '<p class="book-detail__desc">' + esc(book.desc) + '</p>' +
          '<dl class="specs">' +
            specMarkup('Год издания', book.year) +
            specMarkup('Издательство', book.publisher + (book.place ? ', ' + book.place : '')) +
            specMarkup('Переплёт', book.binding) +
            specMarkup('Страниц', book.pages) +
            specMarkup('Сохранность', book.condition) +
            (book.isbn ? specMarkup('ISBN', book.isbn) : '') +
          '</dl>' +
          '<div class="book-detail__buy">' +
            '<p class="book-detail__price">' + money(book.price) +
              (book.oldPrice ? ' <span class="price--old">' + money(book.oldPrice) + '</span>' : '') +
            '</p>' +
            bookActionsMarkup(book, added, {
              className: 'btn btn--primary',
              labelAttr: ' data-add-label'
            }) +
            '<button class="fav-btn" type="button" data-fav="' + esc(book.id) + '" ' +
              'aria-pressed="' + fav + '">' + icons.heart +
              '<span data-fav-label>' + (fav ? 'В избранном' : 'В избранное') + '</span></button>' +
          '</div>' +
          (reservedMine
            ? '<p class="book-detail__reserved">Книга зарезервирована за вами на 1 час</p>'
            : '') +
          '<p class="book-detail__note">' + icons.check +
            (sold
              ? 'Экземпляр уже продан — он был единственным.'
              : (reservedOther
                ? 'Книгу зарезервировал другой покупатель — она освободится через час.'
                : 'Единственный экземпляр. Упаковка, доставка и страховка — за наш счёт.')) + '</p>' +
        '</div>' +
        // Рекомендации внизу карточки: пустой слот, наполняет loadBookRecommendations()
        '<section class="recs recs--detail" data-recommendations="' + esc(book.id) + '" hidden></section>' +
      '</div>';
  }

  /* ---------- Рекомендации: карусель похожих книг ---------- */

  // Сколько карточек просим у сервера: максимум рекомендаций — 15
  // (решение человека 2026-12-19; потолок сервера тоже 15)
  var RECS_LIMIT = 15;
  // Кэш рекомендаций карточки в памяти: id книги -> массив книг. Повторное
  // открытие той же книги не дёргает сеть; сбрасывается при обновлении
  // каталога (resetRecsCaches) и перезагрузкой страницы.
  var recsCache = {};
  // Кэш рекомендаций корзины: строка id («12,34») -> массив книг
  var cartRecsCache = {};
  // Запросы «в полёте»: пока ответ не пришёл, второй такой же не отправляем
  var recsPending = {};
  var cartRecsPending = {};
  // Книга, которую openBook() догружает по id (id -> true, пока идёт запрос)
  var bookPending = {};
  // Поколение кэша рекомендаций: растёт при сбросе. Ответ, пришедший после
  // сброса (запрос ушёл до обновления каталога), в кэш уже не пишем.
  var recsGeneration = 0;

  // Сброс кэшей рекомендаций: пришёл свежий каталог (после заказа, смены
  // фильтров) — старые цены и остатки из лент могли устареть
  function resetRecsCaches() {
    recsGeneration += 1;
    recsCache = {};
    cartRecsCache = {};
  }

  // Заголовки блоков: в карточке — «Похожие книги», в корзине — «Смотрите также»
  var RECS_TITLE_BOOK = 'Похожие книги';
  var RECS_TITLE_CART = 'Смотрите также';

  // Одна карточка рекомендации: мини-обложка, название, автор, цена/плашка.
  // Клик по карточке открывает книгу (data-open-book — общий обработчик).
  // Обложка без фото рисуется спанами (а не coverMarkup): внутри <button>
  // допустимы только строчные элементы, <div> там был бы невалидным HTML.
  function recCardMarkup(book) {
    var sold = isSold(book);
    var reservedOther = isReservedByOther(book);
    var photo = previewPhoto(book);
    var cover = book.cover || {};
    var coverHtml = '<span class="cover cover--' + esc(cover.pattern || 'frame') + '" ' +
        'style="--cover-bg:' + esc(cover.bg || '#3B2F55') + ';' +
        '--cover-fg:' + esc(cover.fg || '#EDE4F7') + ';' +
        '--cover-accent:' + esc(cover.accent || '#B79BD8') + '">' +
        '<span class="cover__rule"></span>' +
        '<span class="cover__title">' + esc(book.title) + '</span>' +
      '</span>';
    return '<li class="rec-card">' +
        '<button class="rec-card__open" type="button" data-open-book="' + esc(book.id) + '" ' +
          'aria-label="Открыть книгу «' + esc(book.title) + '»">' +
          '<span class="rec-card__media">' +
            (photo
              ? '<img class="rec-card__img" src="' + esc(photo) + '" alt="" loading="lazy" decoding="async">'
              : coverHtml) +
          '</span>' +
          '<span class="rec-card__title">' + esc(book.title) + '</span>' +
          '<span class="rec-card__author">' + esc(book.author) + '</span>' +
        '</button>' +
        '<div class="rec-card__foot">' +
          (sold
            // Проданная книга остаётся в ленте, но с плашкой вместо цены
            ? '<span class="rec-card__sold">Продано</span>'
            : (reservedOther
              ? '<span class="rec-card__reserved">Зарезервирована</span>'
              : '<span class="rec-card__price">' + money(book.price) + '</span>')) +
        '</div>' +
      '</li>';
  }

  // Горизонтальная лента карточек-рекомендаций
  function recsTrackMarkup(books) {
    return '<ul class="recs__track">' + books.map(recCardMarkup).join('') + '</ul>';
  }

  // Слот рекомендаций по id книги: в модалке открыта именно эта книга?
  // openModal() каждый раз переписывает содержимое, поэтому проверяем атрибут.
  function findRecsSlot(id) {
    var slot = document.querySelector('[data-recommendations]');
    if (!slot) return null;
    if (slot.getAttribute('data-recommendations') !== String(id)) return null;
    return slot;
  }

  // Наполняет слот лентой рекомендаций. Пустой список — слот остаётся скрытым.
  // Книгу из ленты кладём в byId, только если её там ещё нет: свежая карточка
  // каталога (цена, остаток) важнее копии из рекомендаций.
  function fillRecsSlot(slot, books, title) {
    if (!slot) return;
    var list = (books || []).filter(function (book) { return book && book.id; });
    if (!list.length) return;
    list.forEach(function (book) {
      if (!byId[book.id]) byId[book.id] = book;
    });
    slot.innerHTML = '<h3 class="recs__title">' + esc(title) + '</h3>' + recsTrackMarkup(list);
    slot.hidden = false;
  }

  // Рекомендации для открытой карточки книги: сеть один раз на книгу
  function loadBookRecommendations(id) {
    var slot = findRecsSlot(id);
    if (!slot) return;
    if (Object.prototype.hasOwnProperty.call(recsCache, id)) {
      fillRecsSlot(slot, recsCache[id], RECS_TITLE_BOOK);
      return;
    }
    if (!api || typeof api.loadRecommendations !== 'function') return;
    // Пока запрос в полёте (двойной клик, повторное открытие) — второй не шлём
    if (recsPending[id]) return;
    recsPending[id] = true;
    var generation = recsGeneration;
    api.loadRecommendations(id, RECS_LIMIT).then(function (list) {
      delete recsPending[id];
      // Пока грузили, каталог обновили (сброс кэша) — ответ уже неактуален
      if (generation !== recsGeneration) return;
      recsCache[id] = list || [];
      // Пока грузили, могли открыть другую книгу — наполняем только свой слот
      var current = findRecsSlot(id);
      if (current) fillRecsSlot(current, recsCache[id], RECS_TITLE_BOOK);
    }).catch(function () {
      delete recsPending[id];
      // Сеть недоступна или 404 — блок рекомендаций просто не показываем
    });
  }

  // Ключ кэша рекомендаций корзины: id книг по возрастанию через запятую.
  // Корзина хранит id строками — сортируем, чтобы «12,34» и «34,12» были одним ключом.
  function cartRecsKey() {
    return cartList().map(function (book) { return String(book.id); }).sort().join(',');
  }

  // Рекомендации внизу корзины: подбор по всем книгам корзины (сумма схожести).
  // Слот живёт внутри тела корзины и перерисовывается вместе с ним, поэтому
  // список книг кэшируем в памяти по набору id — повторной сети не будет.
  function renderCartRecommendations() {
    var slot = document.querySelector('[data-cart-recs]');
    if (!slot) return;
    var key = cartRecsKey();
    if (!key) {
      slot.innerHTML = '';
      slot.hidden = true;
      return;
    }
    if (Object.prototype.hasOwnProperty.call(cartRecsCache, key)) {
      fillRecsSlot(slot, cartRecsCache[key], RECS_TITLE_CART);
      return;
    }
    if (!api || typeof api.loadCartRecommendations !== 'function') return;
    // Пока запрос за этот набор id в полёте — второй не отправляем
    if (cartRecsPending[key]) return;
    cartRecsPending[key] = true;
    var generation = recsGeneration;
    api.loadCartRecommendations(key.split(','), RECS_LIMIT).then(function (list) {
      delete cartRecsPending[key];
      // Каталог обновили, пока грузили (сброс кэша) — ответ уже неактуален
      if (generation !== recsGeneration) return;
      cartRecsCache[key] = list || [];
      // Корзина могла измениться, пока грузили: наполняем, только если набор тот же
      if (cartRecsKey() !== key) return;
      var current = document.querySelector('[data-cart-recs]');
      if (current) fillRecsSlot(current, cartRecsCache[key], RECS_TITLE_CART);
    }).catch(function () {
      delete cartRecsPending[key];
      /* сеть недоступна — блок в корзине просто не показываем */
    });
  }

  /* ---------- Синхронизация кнопок ---------- */

  function syncBookButtons(id) {
    var book = byId[id];
    if (!book) return;
    var added = inCart(id);
    var fav = isFav(id);

    document.querySelectorAll('[data-add="' + id + '"]').forEach(function (btn) {
      btn.classList.toggle('is-added', added);
      btn.setAttribute('aria-label', (added ? 'Убрать из корзины: ' : 'Добавить в корзину: ') + book.title);
      var shortLabel = btn.querySelector('.add-btn__text');
      if (shortLabel) shortLabel.textContent = buyLabel(added);
      var label = btn.querySelector('[data-add-label]');
      if (label) label.textContent = buyLabel(added);
    });

    document.querySelectorAll('[data-fav="' + id + '"]').forEach(function (btn) {
      btn.setAttribute('aria-pressed', String(fav));
      btn.setAttribute('aria-label', (fav ? 'Убрать из избранного: ' : 'В избранное: ') + book.title);
      var label = btn.querySelector('[data-fav-label]');
      if (label) label.textContent = fav ? 'В избранном' : 'В избранное';
    });
  }

  /* ---------- Уведомления ---------- */

  function toast(message) {
    var stack = document.querySelector('[data-toasts]');
    if (!stack) return;
    var node = document.createElement('div');
    node.className = 'toast';
    node.setAttribute('role', 'status');
    node.innerHTML = icons.check + '<span>' + esc(message) + '</span>';
    stack.appendChild(node);
    window.setTimeout(function () {
      node.classList.add('is-out');
      window.setTimeout(function () {
        if (node.parentNode) node.parentNode.removeChild(node);
      }, 320);
    }, 2600);
  }

  /* ОТКЛЮЧЕНО 2026-12-22: тур по меню (подсказки при первом входе) убран по просьбе человека.
     Разметка закомментирована в src/partials/shared/hints.html, стили — в base.css/mobile.css.
     Чтобы вернуть тур, снимите комментарий до строки «КОНЕЦ ОТКЛЮЧЕНО» ниже.

  ---------- Подсказки при первом входе ----------

  // Зазор между подсветкой и облачком и минимальный отступ от края экрана
  var HINTS_GAP = 12;
  var HINTS_MARGIN = 12;

  // Шаги подсказок. Каждый шаг привязан к элементу страницы: подсветка
  // обводит его, облачко выходит из него стрелкой. Версия одна — адаптивная
  // (на основе мобильной): фильтры в панели из кнопки «Фильтры», избранное
  // и корзина — в нижнем меню.
  function hintsSteps() {
    return [
      {
        target: '[data-open-panel="menu"]',
        title: 'Меню разделов',
        text: 'Кнопка-бургер открывает меню на весь экран: рубрики, авторы, уценённые книги и вход.'
      },
      {
        target: '[data-search]',
        title: 'Поиск',
        text: 'Ищем по автору, названию и году: каталог фильтруется сразу, как только вы начали печатать.'
      },
      {
        target: '[data-filter-button]',
        title: 'Фильтры',
        text: 'Сохранность, цена, редкости и сортировка — в этой кнопке.'
      },
      {
        target: '.book-card',
        title: 'Карточка книги',
        text: 'Нажмите на обложку — откроются год издания, сохранность и описание. Сердечко отложит книгу в избранное.'
      },
      {
        target: '.tabbar',
        title: 'Избранное и корзина',
        text: '«Купить» кладёт книгу в корзину. Счётчики в нижнем меню показывают, сколько уже отложено.'
      }
    ];
  }

  function hintsNode() {
    return document.querySelector('[data-hints]');
  }

  // Открыто ли окно подсказок (нужно блокировке прокрутки и Escape)
  function hintsOpen() {
    var node = hintsNode();
    return Boolean(node && node.classList.contains('is-open'));
  }

  // Заполняет окно текущим шагом: счётчик, заголовок, текст, точки, подпись кнопки
  function renderHints() {
    var node = hintsNode();
    var steps = state.hints.steps;
    if (!node || !steps.length) return;

    var index = state.hints.index;
    var step = steps[index];
    var last = index === steps.length - 1;

    var counter = node.querySelector('[data-hints-counter]');
    if (counter) counter.textContent = 'Шаг ' + (index + 1) + ' из ' + steps.length;

    var title = node.querySelector('[data-hints-title]');
    if (title) title.textContent = step.title;

    var text = node.querySelector('[data-hints-text]');
    if (text) text.textContent = step.text;

    // Точки-индикаторы: по одной на шаг, активная — текущая
    var dots = node.querySelector('[data-hints-dots]');
    if (dots) {
      dots.innerHTML = steps.map(function (item, i) {
        return '<span class="hints__dot' + (i === index ? ' is-active' : '') + '"></span>';
      }).join('');
    }

    // На последнем шаге кнопка просит просто закрыть окно
    var next = node.querySelector('[data-hints-next]');
    if (next) next.textContent = last ? 'Понятно' : 'Дальше';

    // Подсветка и облачко встают вокруг элемента, к которому привязан шаг
    placeHints(step);
  }

  // Прокручивает страницу к цели шага, чтобы подсветка не осталась за экраном.
  // В base.css включён плавный скролл, а для замера нужен мгновенный — просим явно.
  function scrollHintsTarget(target) {
    if (!target || typeof target.getBoundingClientRect !== 'function') return;
    if (typeof window.scrollTo !== 'function') return;

    var docEl = document.documentElement || {};
    var rect = target.getBoundingClientRect();
    var viewportH = window.innerHeight || docEl.clientHeight || 0;

    // Цель уже видна целиком — страницу не дёргаем
    if (!viewportH || (rect.top >= 0 && rect.bottom <= viewportH)) return;

    var offset = window.pageYOffset || docEl.scrollTop || 0;
    var top = offset + rect.top - (viewportH - rect.height) / 2;
    if (top < 0) top = 0;

    try {
      window.scrollTo({ top: top, behavior: 'instant' });
    } catch (error) {
      window.scrollTo(0, top);
    }
  }

  // Ставит подсветку на элемент шага, облачко — рядом с ним, стрелку — на цель.
  // Если элемента нет или окружение не умеет измерять (тестовый DOM),
  // облачко просто показывается сверху по центру.
  function placeHints(step) {
    var node = hintsNode();
    if (!node || !step) return;

    var spot = node.querySelector('[data-hints-spot]');
    var bubble = node.querySelector('[data-hints-bubble]');
    var arrow = node.querySelector('[data-hints-arrow]');
    var target = document.querySelector(step.target);

    if (!target || typeof target.getBoundingClientRect !== 'function') {
      // Цели нет на странице (например, каталог пуст и карточек ещё нет):
      // убираем и подсветку, и стрелку — иначе они останутся от прошлого
      // шага и будут указывать в пустоту
      if (spot) spot.setAttribute('style', 'display: none');
      if (arrow) {
        arrow.setAttribute('style', 'display: none');
        arrow.classList.remove('is-top', 'is-bottom');
      }
      if (bubble) bubble.setAttribute('style', 'top: 24px; left: 50%; transform: translateX(-50%)');
      return;
    }

    scrollHintsTarget(target);

    var rect = target.getBoundingClientRect();
    // Рамка чуть больше элемента, чтобы подсветка не липла к содержимому
    var pad = 6;
    if (spot) {
      spot.setAttribute('style', 'display: block' +
        '; top: ' + Math.round(rect.top - pad) + 'px' +
        '; left: ' + Math.round(rect.left - pad) + 'px' +
        '; width: ' + Math.round(rect.width + pad * 2) + 'px' +
        '; height: ' + Math.round(rect.height + pad * 2) + 'px');
    }

    if (!bubble) return;

    var docEl = document.documentElement || {};
    var viewportW = window.innerWidth || docEl.clientWidth || 0;
    var viewportH = window.innerHeight || docEl.clientHeight || 0;
    var bubbleW = bubble.offsetWidth || 0;
    var bubbleH = bubble.offsetHeight || 0;

    // Сколько места есть под целью и над ней
    var spaceBelow = viewportH ? viewportH - rect.bottom - HINTS_GAP : 0;
    var spaceAbove = viewportH ? rect.top - HINTS_GAP : 0;

    // Ставим туда, где облачко влезает; если не влезает никуда — туда, где места больше
    var placeBelow = !viewportH || spaceBelow >= bubbleH || spaceBelow >= spaceAbove;
    var bubbleTop = placeBelow ? rect.bottom + HINTS_GAP : rect.top - HINTS_GAP - bubbleH;

    // По горизонтали — по центру цели, но не выезжая за края экрана
    var center = rect.left + rect.width / 2;
    var bubbleLeft = center - bubbleW / 2;
    if (bubbleLeft < HINTS_MARGIN) bubbleLeft = HINTS_MARGIN;
    if (viewportW && bubbleLeft + bubbleW > viewportW - HINTS_MARGIN) {
      bubbleLeft = viewportW - HINTS_MARGIN - bubbleW;
    }

    // Высокая цель (карточка книги, колонка фильтров): облачко прижимаем
    // к краю экрана, иначе кнопки «Дальше»/«Пропустить» окажутся за кадром
    if (viewportH && bubbleH) {
      var maxTop = viewportH - bubbleH - HINTS_MARGIN;
      if (bubbleTop > maxTop) bubbleTop = maxTop;
      if (bubbleTop < HINTS_MARGIN) bubbleTop = HINTS_MARGIN;
    }

    bubble.setAttribute('style', 'top: ' + Math.round(bubbleTop) + 'px' +
      '; left: ' + Math.round(bubbleLeft) + 'px');

    // Стрелка смотрит на цель: сверху или снизу от облачка — смотря где она.
    // При наезде облачка на цель ориентируемся по центрам.
    if (arrow) {
      var arrowLeft = center - bubbleLeft;
      var min = 22;
      var max = (bubbleW || 0) - 22;
      if (arrowLeft < min) arrowLeft = min;
      if (max > min && arrowLeft > max) arrowLeft = max;

      var arrowAtTop = (rect.top + rect.height / 2) < (bubbleTop + bubbleH / 2);

      arrow.setAttribute('style', 'display: block; left: ' + Math.round(arrowLeft) + 'px');
      arrow.classList.toggle('is-top', arrowAtTop);
      arrow.classList.toggle('is-bottom', !arrowAtTop);
    }
  }

  // Пересчёт положения при повороте телефона и изменении размеров окна
  function onHintsReflow() {
    if (!hintsOpen()) return;
    placeHints(state.hints.steps[state.hints.index]);
  }

  function openHints() {
    var node = hintsNode();
    if (!node) return;

    // На всякий случай закрываем панели и модалку: подсказки — поверх всего
    closePanels(true);
    state.hints.steps = hintsSteps();
    state.hints.index = 0;
    state.hints.lastFocus = document.activeElement === document.body
      ? null
      : document.activeElement;

    // Сначала показываем контейнер, потом считаем место: у скрытого
    // (display: none) облачка offsetWidth/offsetHeight равны нулю,
    // и посадить его рядом с целью было бы не по чему
    node.classList.add('is-open');
    node.setAttribute('aria-hidden', 'false');
    lockBody();

    renderHints();

    // Поворот телефона и ресайз окна — облачко переезжает вместе с целью
    window.addEventListener('resize', onHintsReflow);

    var next = node.querySelector('[data-hints-next]');
    if (next) {
      try { next.focus({ preventScroll: true }); } catch (error) { next.focus(); }
    }
  }

  // «Дальше»: следующий шаг, а на последнем — закрытие окна
  function nextHint() {
    if (state.hints.index >= state.hints.steps.length - 1) {
      closeHints();
      return;
    }
    state.hints.index += 1;
    renderHints();
  }

  // Закрывает окно и запоминает показ: второй раз подсказки не появятся
  function closeHints() {
    var node = hintsNode();
    if (!node || !node.classList.contains('is-open')) return;

    node.classList.remove('is-open');
    node.setAttribute('aria-hidden', 'true');
    writeFlag(STORAGE.hints);

    state.hints.steps = [];
    state.hints.index = 0;
    window.removeEventListener('resize', onHintsReflow);
    unlockBody();

    var last = state.hints.lastFocus;
    state.hints.lastFocus = null;
    if (last && document.contains(last)) {
      try { last.focus({ preventScroll: true }); } catch (error) { last.focus(); }
    }
  }

  КОНЕЦ ОТКЛЮЧЕНО */
  /* ---------- Панели, модальное окно, блокировка прокрутки ---------- */

  function lockBody() {
    // Повторная блокировка (например, из шторки открыли карточку) не должна
    // затирать запомненную прокрутку — иначе страница «уедет» в начало.
    if (document.body.classList.contains('is-locked')) return;
    state.lockScrollY = window.pageYOffset || 0;
    document.body.classList.add('is-locked');
    // На сенсорных body фиксируется (см. base.css), и top держит страницу
    // на том же месте, что и до открытия карточки.
    if (document.body.style) document.body.style.top = (-state.lockScrollY) + 'px';
  }

  function unlockBody() {
    // ОТКЛЮЧЕНО 2026-12-22: окно подсказок больше не держит прокрутку
    if (document.querySelector('[data-panel].is-open') ||
        document.querySelector('.modal.is-open')) return;
    if (!document.body.classList.contains('is-locked')) return;
    document.body.classList.remove('is-locked');
    if (document.body.style) document.body.style.top = '';
    var y = state.lockScrollY || 0;
    state.lockScrollY = 0;
    if (y && typeof window.scrollTo === 'function') window.scrollTo(0, y);
  }

  function restoreFocus() {
    if (state.lastFocus && document.contains(state.lastFocus)) {
      try {
        state.lastFocus.focus({ preventScroll: true });
      } catch (error) {
        state.lastFocus.focus();
      }
    }
    state.lastFocus = null;
  }

  // Обновляет aria-expanded у кнопок панелей (сейчас это бургер меню):
  // атрибут есть только у раскрывающих элементов, диалогам корзины/избранного он не нужен
  function syncPanelOpeners() {
    document.querySelectorAll('[data-open-panel]').forEach(function (button) {
      if (button.getAttribute('aria-expanded') === null) return;
      var panel = document.querySelector('[data-panel="' + button.dataset.openPanel + '"]');
      var open = Boolean(panel && panel.classList.contains('is-open'));
      button.setAttribute('aria-expanded', String(open));
    });
  }

  function openPanel(name) {
    var panel = document.querySelector('[data-panel="' + name + '"]');
    if (!panel) return;
    closePanels(true);
    state.lastFocus = document.activeElement;

    if (name === 'cart') {
      state.checkout = false;
      state.order = null;
      renderCart();
    }
    if (name === 'favorites') renderFavorites();
    // Открыли корзину или избранное — уточняем брони у сервера
    refreshReservations();

    panel.classList.add('is-open');
    panel.setAttribute('aria-hidden', 'false');
    var overlay = document.querySelector('[data-overlay]');
    if (overlay) overlay.classList.add('is-open');
    lockBody();
    syncPanelOpeners();

    var target = panel.querySelector('.drawer__close') || panel.querySelector('input, button');
    if (target) {
      window.setTimeout(function () {
        try { target.focus({ preventScroll: true }); } catch (error) { target.focus(); }
      }, 160);
    }
  }

  function closePanels(silent) {
    document.querySelectorAll('[data-panel].is-open').forEach(function (panel) {
      panel.classList.remove('is-open');
      panel.setAttribute('aria-hidden', 'true');
    });
    var overlay = document.querySelector('[data-overlay]');
    if (overlay) overlay.classList.remove('is-open');
    unlockBody();
    syncPanelOpeners();
    if (!silent) restoreFocus();
  }

  // Раскрывает и скрывает раздел меню по кнопке-аккордеону:
  // «Рубрики» (список жанров) и «Авторы» (список авторов) работают одинаково
  function toggleMenuGroup(button) {
    var list = document.getElementById(button.getAttribute('aria-controls'));
    if (!list) return;
    var open = list.classList.toggle('is-open');
    button.setAttribute('aria-expanded', String(open));
  }

  // Общее открытие модалки: карточка книги и окно про куки пользуются одним
  // окном разметки (shared/modal.html). Если модалки на странице нет — молчим.
  function openModal(markup) {
    var modal = document.querySelector('[data-modal]');
    var content = document.querySelector('[data-modal-content]');
    if (!modal || !content) return;

    closePanels(true);
    state.lastFocus = document.activeElement;
    // Любое окно могло заменить карточку книги (например, окно про куки)
    currentBookId = '';
    content.innerHTML = markup;
    modal.classList.add('is-open');
    modal.setAttribute('aria-hidden', 'false');
    lockBody();

    var closeBtn = modal.querySelector('.modal__close');
    if (closeBtn) {
      window.setTimeout(function () {
        try { closeBtn.focus({ preventScroll: true }); } catch (error) { closeBtn.focus(); }
      }, 140);
    }
  }

  function openBook(id) {
    var book = byId[id];
    if (!book) {
      // Книги нет в загруженном каталоге (например, из ленты рекомендаций
      // другой страницы корзины) — берём её у API, как в openDeepLinkedBook().
      // Пока запрос в полёте, повторный клик второй такой же не шлёт.
      if (api && typeof api.loadBook === 'function' && !bookPending[id]) {
        bookPending[id] = true;
        api.loadBook(id).then(function (loaded) {
          delete bookPending[id];
          if (!loaded || !loaded.id) return;
          byId[loaded.id] = loaded;
          openBook(loaded.id);
        }).catch(function () {
          delete bookPending[id];
          /* книги нет на витрине или сеть недоступна — молча остаёмся на месте */
        });
      }
      return;
    }
    openModal(bookDetailMarkup(book));
    // Запоминаем открытую карточку: статусы броней могут прийти позже,
    // и тогда её нужно перерисовать с плашкой или текстом брони
    currentBookId = book.id;
    // Рекомендации внизу карточки грузим после показа: карточка не ждёт сеть
    loadBookRecommendations(book.id);
    // Свежий статус брони именно этой книги (например, после возврата на вкладку)
    refreshReservations();
  }

  function closeBookModal() {
    var modal = document.querySelector('[data-modal]');
    if (!modal || !modal.classList.contains('is-open')) return;
    modal.classList.remove('is-open');
    modal.setAttribute('aria-hidden', 'true');
    currentBookId = '';
    unlockBody();
    restoreFocus();
  }

  function trapFocus(container, event) {
    var nodes = Array.prototype.filter.call(
      container.querySelectorAll(
        'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea, [tabindex]:not([tabindex="-1"])'
      ),
      function (node) { return node.offsetParent !== null; }
    );
    if (!nodes.length) return;
    var first = nodes[0];
    var last = nodes[nodes.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  }

  /* ---------- Действия ---------- */

  function toggleCart(id) {
    var book = byId[id];
    if (!book) return;
    // Проданную книгу в корзину не добавляем (убрать из корзины — можно)
    if (isSold(book) && state.cart.indexOf(id) === -1) {
      toast('«' + book.title + '» продана — в корзину не добавить');
      return;
    }
    // Занятую другим браузером книгу добавить нельзя: покажем плашку и тост
    if (isReservedByOther(book)) {
      toast('Книга «' + book.title + '» уже зарезервирована другим покупателем');
      updateReservationViews();
      return;
    }
    var index = state.cart.indexOf(id);

    if (index === -1) {
      // В API-режиме сначала бронь на сервере: без неё книгу может купить
      // другой. В локальном режиме (фикстура/старая заглушка API) — как раньше.
      if (reservationApiEnabled()) {
        reserveAndAddToCart(id, {});
        return;
      }
      state.cart.push(id);
      toast('«' + book.title + '» — в корзине');
    } else {
      state.cart.splice(index, 1);
      toast('«' + book.title + '» убрали из корзины');
      if (!state.cart.length) {
        state.checkout = false;
        state.order = null;
      }
      // Снятие с корзины освобождает бронь сразу (если сеть упала —
      // сервер снимет её по истечении часа)
      if (reservationApiEnabled() && typeof api.releaseBook === 'function') {
        try {
          api.releaseBook(id).catch(function () { /* бронь истечёт сама */ });
        } catch (error) {
          /* синхронная ошибка сети не должна ломать корзину */
        }
      }
      if (Object.prototype.hasOwnProperty.call(localReservationMeta, String(id))) {
        forgetLocalReservation(id);
      } else {
        delete state.reservations[String(id)];
      }
    }

    saveJSON(STORAGE.cart, state.cart);
    syncBookButtons(id);
    renderBadges();
    renderCart();
    if (document.querySelector('[data-panel="favorites"].is-open')) renderFavorites();
  }

  function toggleFav(id) {
    var book = byId[id];
    if (!book) return;
    var index = state.favs.indexOf(id);

    if (index === -1) {
      state.favs.push(id);
      toast('«' + book.title + '» — в избранном');
    } else {
      state.favs.splice(index, 1);
      toast('«' + book.title + '» убрали из избранного');
    }

    saveJSON(STORAGE.favs, state.favs);
    syncBookButtons(id);
    renderBadges();
    if (document.querySelector('[data-panel="favorites"].is-open')) renderFavorites();
  }

  function addAllFavorites() {
    // Доступные для переноса: не в корзине, в наличии и не заняты другим
    var availableIds = state.favs.filter(function (id) {
      var book = byId[id];
      return book && state.cart.indexOf(id) === -1 && !isSold(book) &&
        !isReservedByOther(book);
    });

    if (!availableIds.length) {
      // Уточняем причину: проданные и зарезервированные не переносим
      var hasSold = state.favs.some(function (id) { return byId[id] && isSold(byId[id]); });
      var hasReserved = state.favs.some(function (id) {
        return byId[id] && isReservedByOther(byId[id]);
      });
      toast(hasSold ? 'Проданные книги в корзину не добавить'
        : (hasReserved ? 'Зарезервированные книги в корзину не добавить'
          : 'Все книги из избранного уже в корзине'));
      return;
    }

    // API-режим: каждая книга занимается на сервере (успешные попадают в корзину)
    if (reservationApiEnabled()) {
      Promise.all(availableIds.map(function (id) {
        return reserveAndAddToCart(id, { silent: true });
      })).then(function (results) {
        var added = results.filter(Boolean).length;
        if (added) {
          // Перерисовываем всё: часть книг могла лечь в корзину без брони
          // (многоэкземплярные лоты), а часть — с бронью
          renderBadges();
          renderCart();
          renderCatalog();
          renderFavorites();
          toast('Добавили ' + added + ' ' + booksWord(added) + ' в корзину');
        }
      });
      return;
    }

    var added = 0;
    availableIds.forEach(function (id) {
      state.cart.push(id);
      added += 1;
    });
    saveJSON(STORAGE.cart, state.cart);
    renderCart();
    renderBadges();
    renderCatalog();
    renderFavorites();
    toast('Добавили ' + added + ' ' + booksWord(added) + ' в корзину');
  }

  // Сброс текста поиска внутри разделов меню («Рубрики», «Авторы»)
  function clearMenuSearches() {
    menuQueries.categories = '';
    menuQueries.authors = '';
    document.querySelectorAll('[data-menu-search]').forEach(function (input) {
      input.value = '';
    });
  }

  function resetFilters() {
    state.category = 'all';
    state.author = 'all';
    state.conditions = [];
    state.rareOnly = false;
    state.maxPrice = PRICE_MAX;
    state.query = '';
    // Заодно чистим поиск в меню: иначе чипы там остаются отфильтрованными
    clearMenuSearches();
    renderCategoryLists();
    renderAuthorLists();
    refreshCatalog();
  }

  function submitCheckout(form) {
    var name = form.elements.name;
    var phone = form.elements.phone;
    var email = form.elements.email;
    var agree = form.elements.agree;
    var invalid = [];
    var digits = phone.value.replace(/\D/g, '');

    form.querySelectorAll('.field').forEach(function (field) {
      field.classList.remove('is-invalid');
    });

    if (name.value.trim().length < 2) invalid.push(name);
    if (digits.length < 10) invalid.push(phone);
    if (email.value && !/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(email.value.trim())) invalid.push(email);
    if (!agree.checked) invalid.push(agree);

    invalid.forEach(function (input) {
      var field = input.closest ? input.closest('.field') : null;
      if (field) field.classList.add('is-invalid');
    });

    if (invalid.length) {
      invalid[0].focus();
      toast('Проверьте выделенные поля');
      return;
    }

    // 5Post: без выбранной точки заказ не отправляем (сервер тоже проверит)
    var deliveryValue = form.elements.delivery ? form.elements.delivery.value : 'courier';
    if (deliveryValue === 'fivepost') {
      if (!state.fivepost.enabled) {
        toast('Доставка 5Post пока недоступна');
        return;
      }
      var pointField = form.elements.fivepost_point_id;
      var pointValue = pointField && pointField.value
        ? String(pointField.value).trim()
        : '';
      if (!pointValue) {
        var fivepostBlock = document.querySelector('[data-fivepost]');
        if (fivepostBlock) {
          fivepostBlock.classList.add('is-invalid');
          fivepostBlock.setAttribute('aria-invalid', 'true');
          if (typeof fivepostBlock.focus === 'function') fivepostBlock.focus();
        }
        document.querySelectorAll('[data-fivepost-error]').forEach(function (node) {
          node.textContent = 'Выберите пункт выдачи 5Post';
        });
        toast('Выберите пункт выдачи 5Post');
        return;
      }
    }

    // Пока форма была открыта, книги могли распродать: корзина опустела —
    // честно говорим об этом, иначе заказ ушёл бы пустым и сервер ответил
    // бы непонятным empty_cart
    if (!cartList().length) {
      state.checkout = false;
      state.order = null;
      renderCart();
      toast('Книги из корзины уже проданы — выберите другие');
      return;
    }

    // Вошедшему запоминаем контакты из формы заказа: у старых профилей может
    // не быть телефона, тогда он появится здесь и в следующий раз подставится
    // сам (решение человека 2026-12-23)
    rememberCheckoutContacts(name.value.trim(), phone.value.trim(), email.value.trim());

    // Заказ на сервер: сумма пересчитывается по ценам в БД (/api/orders/)
    if (api && dataSource === 'api' && canOrderOnServer()) {
      sendOrderToServer(form);
      return;
    }

    var total = cartTotal();
    state.order = {
      number: 'ГК-' + String(Math.floor(1000 + Math.random() * 9000)),
      name: name.value.trim(),
      phone: phone.value.trim(),
      email: email.value.trim(),
      delivery: deliveryValue,
      fivepost_point: deliveryValue === 'fivepost' ? state.fivepost.selectedPoint : null,
      track: '',
      total: total,
      // Считаем только доступные книги: проданные в корзине не участвуют
      count: cartList().length
    };
    var orderedIds = state.cart.slice();
    state.cart = [];
    state.checkout = true;
    saveJSON(STORAGE.cart, state.cart);
    // Заказ в локальном режиме: свои брони этих книг больше не нужны
    orderedIds.forEach(function (id) {
      if (Object.prototype.hasOwnProperty.call(localReservationMeta, String(id))) {
        forgetLocalReservation(id);
      }
    });

    renderAll();
    toast('Заказ принят — ' + money(total));
  }

  // Запоминает в профиле вошедшего контакты из формы заказа (имя, телефон,
  // email). Гостю ничего не пишем — профиля у него нет. Пустые значения
  // не затирают уже сохранённые (2026-12-23).
  function rememberCheckoutContacts(nameValue, phoneValue, emailValue) {
    if (!state.user) return;
    var next = {
      name: nameValue || state.user.name || '',
      email: emailValue || state.user.email || '',
      phone: phoneValue || state.user.phone || ''
    };
    if (next.name === state.user.name &&
        next.email === state.user.email &&
        next.phone === state.user.phone) return;
    state.user = next;
    saveUser(state.user);
    rememberContact(next.email, next.name, next.phone);
    renderProfile();
  }

  // Все книги корзины пришли из БД (числовые id) — можно отправлять на сервер
  function canOrderOnServer() {
    // Берём cartList(), а не state.cart: проданные книги в заказ не попадают.
    // Пустая корзина — не повод отправлять заказ (сервер ответит empty_cart)
    var items = cartList();
    return items.length > 0 && items.every(function (book) {
      return String(Number(book.id)) === String(book.id) && Number(book.id) > 0;
    });
  }

  function sendOrderToServer(form) {
    var button = form.querySelector('button[type="submit"]');
    var delivery = form.elements.delivery.value;
    var payload = {
      name: form.elements.name.value.trim(),
      phone: form.elements.phone.value.trim(),
      email: form.elements.email.value.trim(),
      delivery: delivery,
      comment: '',
      // Только доступные книги: проданные (stock=0) сервер отклонит
      items: cartList().map(function (book) { return { id: Number(book.id), qty: 1 }; })
    };
    if (delivery === 'fivepost') {
      payload.fivepost_point_id = String(
        form.elements.fivepost_point_id ? form.elements.fivepost_point_id.value : ''
      ).trim();
    }

    if (button) button.disabled = true;
    toast('Отправляем заказ…');

    api.sendOrder(payload).then(function (result) {
      var fivepostPoint = null;
      if (delivery === 'fivepost') {
        fivepostPoint = state.fivepost.selectedPoint;
        // Сервер возвращает снимок точки из БД — он главнее локального
        if (result && result.delivery && result.delivery.point) {
          var point = result.delivery.point;
          fivepostPoint = {
            id: point.id || '',
            name: point.name || '',
            address: point.address || point.full_address || '',
            city: point.city || '',
            type: point.type || ''
          };
        }
      }
      state.order = {
        number: result.number,
        name: payload.name,
        phone: payload.phone,
        email: payload.email,
        delivery: payload.delivery,
        fivepost_point: fivepostPoint,
        track: (result && (result.track || result.fivepost_track)) || '',
        total: Number(result.total) || 0,
        count: payload.items.length
      };
      state.cart = [];
      state.checkout = true;
      saveJSON(STORAGE.cart, state.cart);
      // Сервер уже списал брони заказанных книг — чистим и локальные метаданные
      payload.items.forEach(function (item) {
        forgetLocalReservation(String(item.id));
      });
      // Заказ списал остатки: кэш каталога устарел, показываем свежие данные
      if (api && api.clearCache) api.clearCache();
      renderAll();
      if (api && dataSource === 'api') requestCatalog('reset');
      toast('Заказ ' + result.number + ' принят — ' + money(result.total));
    }).catch(function (error) {
      if (button) button.disabled = false;
      // Бронь истекла или книгу занял другой, пока заполняли форму:
      // возвращаемся в корзину и обновляем статусы — витрина уберёт
      // конфликтную книгу, иначе повторная отправка снова получит 409
      if (error && error.code === 'book_reserved') {
        state.checkout = false;
        state.order = null;
        renderAll();
        refreshReservations();
        requestCatalog('reset');
      }
      toast((error && error.message) || 'Не удалось отправить заказ. Попробуйте ещё раз.');
    });
  }

  /* ---------- События ---------- */

  function onClick(event) {
    var target = event.target;
    if (!target || !target.closest) return;
    var action;

    action = target.closest('[data-add]');
    if (action) { toggleCart(action.dataset.add); return; }

    action = target.closest('[data-fav]');
    if (action) { toggleFav(action.dataset.fav); return; }

    // Карусель фото: стрелки и точки не должны открывать карточку книги.
    action = target.closest('[data-carousel-prev]');
    if (action) { carouselStep(action, -1); return; }

    action = target.closest('[data-carousel-next]');
    if (action) { carouselStep(action, 1); return; }

    action = target.closest('[data-carousel-dot]');
    if (action) { carouselGoTo(action); return; }

    action = target.closest('[data-open-book]');
    if (action) { openBook(action.dataset.openBook); return; }

    action = target.closest('[data-remove]');
    if (action) { toggleCart(action.dataset.remove); return; }

    action = target.closest('[data-remove-fav]');
    if (action) { toggleFav(action.dataset.removeFav); return; }

    action = target.closest('[data-open-panel]');
    if (action) { openPanel(action.dataset.openPanel); return; }

    action = target.closest('[data-close-panel]');
    if (action) { closePanels(); return; }

    // Вход и регистрация: переключение вкладок, «Забыли пароль?» и выход
    action = target.closest('[data-profile-tab]');
    if (action) {
      state.profileTab = action.dataset.profileTab === 'register' ? 'register' : 'login';
      renderProfile();
      return;
    }

    if (target.closest('[data-profile-forgot]')) {
      toast('Напишите на books@gory-knig.ru — поможем войти');
      return;
    }

    if (target.closest('[data-profile-logout]')) { logoutProfile(); return; }

    // Плашка про куки: «Принять» запоминает согласие, «Подробнее» открывает
    // окно с перечнем того, что сайт держит в браузере
    if (target.closest('[data-cookies-accept]')) { acceptCookies(); return; }

    if (target.closest('[data-cookies-more]')) { openCookiesInfo(); return; }

    action = target.closest('[data-close-modal]');
    if (action) { closeBookModal(); return; }

    /* ОТКЛЮЧЕНО 2026-12-22: кнопки тура по меню (подсказок) отключены
    action = target.closest('[data-hints-next]');
    if (action) { nextHint(); return; }

    if (target.closest('[data-hints-skip]') || target.closest('[data-close-hints]')) {
      closeHints();
      return;
    }
    */

    // Аккордеоны меню: «Рубрики» и «Авторы» раскрываются одинаково
    action = target.closest('[data-menu-categories]') || target.closest('[data-menu-authors]');
    if (action) { toggleMenuGroup(action); return; }

    action = target.closest('[data-category]');
    if (action) {
      state.category = action.dataset.category;
      refreshCatalog();
      // Жанр выбран внутри меню — закрываем панель, чтобы был виден отфильтрованный каталог
      if (action.closest('[data-panel]')) closePanels();
      return;
    }

    action = target.closest('[data-author]');
    if (action) {
      // Повторный клик по тому же автору не гоняет каталог заново
      if (state.author !== action.dataset.author) {
        state.author = action.dataset.author;
        refreshCatalog();
      }
      // Автор выбран внутри меню — закрываем панель, чтобы был виден отфильтрованный каталог
      if (action.closest('[data-panel]')) closePanels();
      return;
    }

    if (target.closest('[data-load-more]')) { requestCatalog('more'); return; }

    if (target.closest('[data-reset-filters]')) { resetFilters(); return; }

    if (target.closest('[data-apply-filters]')) {
      closePanels();
      toast('Фильтры применены — ' + filtersBooksWord());
      return;
    }

    if (target.closest('[data-fivepost-retry]')) {
      loadFivePostPoints();
      return;
    }

    if (target.closest('[data-fivepost-fallback]')) {
      clearFivePostSelection();
      switchFivePostToList();
      return;
    }

    if (target.closest('[data-checkout]')) {
      state.checkout = true;
      state.order = null;
      clearFivePostSelection();
      if (!state.fivepost.configLoaded) loadFivePostConfig();
      renderCart();
      // Цены и остатки могли устареть в кэше: перед вводом данных тянем свежий
      // каталог. Ответ обычно 304, так что это дешёво.
      if (api && dataSource === 'api') requestCatalog('reset');
      return;
    }

    if (target.closest('[data-checkout-back]')) {
      if (state.fivepost.widgetTimer) {
        window.clearTimeout(state.fivepost.widgetTimer);
        state.fivepost.widgetTimer = null;
      }
      window.clearTimeout(state.fivepost.timer);
      state.fivepost.timer = null;
      state.fivepost.widgetLoading = false;
      state.checkout = false;
      state.order = null;
      renderCart();
      return;
    }

    if (target.closest('[data-add-all]')) { addAllFavorites(); return; }

    if (target.closest('[data-goto-catalog]')) {
      closeBookModal();
      closePanels();
      scrollToCatalog();
    }
  }

  function filtersBooksWord() {
    var count = filteredBooks().length;
    return count + ' ' + booksWord(count);
  }

  function scrollToCatalog() {
    var catalog = document.getElementById('catalog');
    // Метода может не быть (тестовый DOM-стаб) — тогда просто ничего не делаем
    if (!catalog || typeof catalog.scrollIntoView !== 'function') return;
    try {
      catalog.scrollIntoView({ behavior: 'smooth', block: 'start' });
    } catch (error) {
      catalog.scrollIntoView();
    }
  }

  var searchTimer = null;
  // Флаг «сессии ввода»: к каталогу прокручиваем один раз, а не на каждый символ
  var searchScrolled = false;

  function applySearch(value, source) {
    state.query = String(value == null ? '' : value);

    if (!state.query) {
      // Поле очищено — следующая попытка поиска снова подведёт каталог к экрану
      searchScrolled = false;
    } else if (!searchScrolled) {
      // Первый символ в поиске шапки: прокручиваем к каталогу, иначе результат
      // фильтрации остаётся за пределами экрана. Шапка закреплена, поэтому
      // поле поиска не уезжает и ввод можно продолжать.
      searchScrolled = true;
      scrollToCatalog();
    }

    document.querySelectorAll('[data-search]').forEach(function (input) {
      if (input !== source && input.value !== state.query) input.value = state.query;
    });
    window.clearTimeout(searchTimer);
    searchTimer = window.setTimeout(refreshCatalog, 140);
  }

  // Таймер задержки поиска внутри разделов меню (см. onInput)
  var menuSearchTimer = null;

  function onInput(event) {
    var input = event.target;
    if (!input.matches) return;

    if (input.matches('[data-search]')) {
      applySearch(input.value, input);
      return;
    }

    if (input.matches('[data-menu-search]')) {
      // Поиск внутри раздела меню: сужает чипы, каталог при этом не трогаем.
      // Задержка как у поиска в шапке: список авторов (на проде ~660 имён)
      // не перерисовывается на каждый символ
      var section = input.getAttribute('data-menu-search');
      menuQueries[section] = String(input.value || '').trim().toLowerCase();
      window.clearTimeout(menuSearchTimer);
      menuSearchTimer = window.setTimeout(function () {
        if (section === 'categories') renderCategoryLists();
        if (section === 'authors') renderAuthorLists();
      }, 120);
      return;
    }

    if (input.matches('[data-max-price]')) {
      state.maxPrice = Number(input.value);
      document.querySelectorAll('[data-price-label]').forEach(function (node) {
        node.textContent = money(state.maxPrice);
      });
      refreshCatalog();
      return;
    }

    if (input.matches('[data-fivepost-city]')) {
      state.fivepost.city = String(input.value || '');
      clearFivePostSelection();
      scheduleFivePostPointsLoad();
      return;
    }

    if (input.matches('[data-fivepost-query]')) {
      state.fivepost.query = String(input.value || '');
      clearFivePostSelection();
      scheduleFivePostPointsLoad();
    }
  }

  function onChange(event) {
    var input = event.target;
    if (!input.matches) return;

    if (input.matches('[data-delivery]')) {
      onDeliveryChange(input);
      return;
    }

    if (input.matches('[data-fivepost-point]')) {
      var pointId = String(input.value || '');
      var selected = null;
      state.fivepost.points.forEach(function (point) {
        if (String(point.id) === pointId) selected = point;
      });
      state.fivepost.selectedId = pointId;
      state.fivepost.selectedPoint = selected ? {
        id: pointId,
        name: selected.name || '',
        address: selected.full_address || selected.address || '',
        city: selected.city || '',
        type: selected.type || selected.point_type || ''
      } : { id: pointId, name: '', address: '', city: '', type: '' };
      setFivePostPointValue(pointId);
      clearFivePostFormError();
      return;
    }

    if (input.matches('[data-condition]')) {
      var index = state.conditions.indexOf(input.value);
      if (input.checked && index === -1) state.conditions.push(input.value);
      if (!input.checked && index !== -1) state.conditions.splice(index, 1);
      refreshCatalog();
      return;
    }

    if (input.matches('[data-rare]')) {
      state.rareOnly = input.checked;
      refreshCatalog();
      return;
    }

    if (input.matches('[data-sort]')) {
      state.sort = input.value;
      refreshCatalog();
      return;
    }

    if (input.matches('[data-max-price]')) {
      state.maxPrice = Number(input.value);
      refreshCatalog();
    }
  }

  function onSubmit(event) {
    var form = event.target;
    if (!form.matches) return;

    if (form.matches('[data-subscribe]')) {
      event.preventDefault();
      var email = form.querySelector('input[type="email"]');
      if (!email || !email.value.trim()) {
        toast('Укажите email — и мы напишем первыми');
        return;
      }
      var address = email.value.trim();
      if (api) {
        api.subscribe(address).then(function () {
          toast('Заявка принята. Ответим на ' + address);
          form.reset();
        }).catch(function (error) {
          toast((error && error.message) || 'Не удалось отправить. Попробуйте позже.');
        });
        return;
      }
      toast('Заявка принята. Ответим на ' + address);
      form.reset();
      return;
    }

    if (form.matches('[data-profile-form]')) {
      event.preventDefault();
      submitProfile(form);
      return;
    }

    if (!form.matches('[data-checkout-form]')) return;
    event.preventDefault();
    submitCheckout(form);
  }

  function onKeydown(event) {
    if (event.key === 'Escape') {
      // ОТКЛЮЧЕНО 2026-12-22: подсказки отключены, закрываем модалку и панели
      // if (hintsOpen()) { closeHints(); return; }
      if (document.querySelector('.modal.is-open')) { closeBookModal(); return; }
      if (document.querySelector('[data-panel].is-open')) { closePanels(); return; }
    }

    if (event.key !== 'Tab') return;

    /* ОТКЛЮЧЕНО 2026-12-22: фокус в облачке подсказок отключён
    if (hintsOpen()) {
      var bubble = document.querySelector('[data-hints-bubble]');
      if (bubble) trapFocus(bubble, event);
      return;
    }
    */

    var modal = document.querySelector('.modal.is-open');
    if (modal) { trapFocus(modal, event); return; }

    var panel = document.querySelector('[data-panel].is-open');
    if (panel) trapFocus(panel, event);
  }

  /* ---------- Инициализация ---------- */

  function initReveal() {
    var nodes = document.querySelectorAll('[data-reveal]');
    if (!nodes.length) return;

    if (!('IntersectionObserver' in window)) {
      nodes.forEach(function (node) { node.classList.add('is-visible'); });
      return;
    }

    var observer = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (!entry.isIntersecting) return;
        entry.target.classList.add('is-visible');
        observer.unobserve(entry.target);
      });
    }, { threshold: 0.1, rootMargin: '0px 0px -60px 0px' });

    nodes.forEach(function (node) { observer.observe(node); });
  }

  function initHeader() {
    var header = document.querySelector('[data-header]');
    if (!header) return;
    var update = function () {
      header.classList.toggle('is-stuck', window.scrollY > 8);
    };
    window.addEventListener('scroll', update, { passive: true });
    update();
  }

  /* ОТКЛЮЧЕНО 2026-12-22: запуск тура по меню (подсказок) отключён
  // Первый вход на сайт: показываем подсказки один раз.
  // Флаг в localStorage ставится при закрытии окна — повторно не покажем.
  // Для проверки флаг можно обойти: index.html?hints=1
  function initHints() {
    var node = hintsNode();
    if (!node) return;
    // Переход со страницы книги (?book=<id>): человек пришёл за конкретной
    // книгой — облачко подсказок поверх её карточки не показываем.
    // Принудительный показ ?hints=1 по-прежнему работает.
    if (deepBookId() && !hintsForced()) return;
    if (!hintsForced() && readFlag(STORAGE.hints)) return;
    openHints();
  }

  // Принудительный показ подсказок для проверки: параметр ?hints=1 в адресе
  function hintsForced() {
    var location = window.location || {};
    var search = location.search || '';
    return /(^|[?&])hints=1(&|$)/.test(search);
  }
  */

  /* ---------- Переход со страницы книги /book/<id>/ (?book=<id>) ---------- */

  // id книги из адреса: /?book=729958. Всё, кроме цифр, не принимаем —
  // чужой текст из адреса не должен ломать витрину
  function deepBookId() {
    var search = (window.location && window.location.search) || '';
    var match = /(?:^|[?&])book=([0-9]+)(?:&|$)/.exec(search);
    return match ? match[1] : '';
  }

  // Открывает карточку книги, пришедшей по прямой ссылке. Книги может не быть
  // на загруженной странице каталога — тогда берём её из /api/books/<id>/.
  // Снятая с витрины книга (404) или упавшая сеть — молча остаёмся в каталоге
  function openDeepLinkedBook() {
    var id = deepBookId();
    if (!id) return;
    if (byId[id]) { openBook(id); return; }
    if (!api || typeof api.loadBook !== 'function') return;
    api.loadBook(id).then(function (book) {
      if (!book) return;
      deepBook = book;
      byId[book.id] = book;
      openBook(book.id);
    }).catch(function () {
      /* книги нет на витрине или сеть недоступна — каталог открыт как обычно */
    });
  }

  function init() {
    renderAll();
    initReveal();
    initHeader();
    // initHints(); // ОТКЛЮЧЕНО 2026-12-22: тур по меню отключён

    document.addEventListener('click', onClick);
    document.addEventListener('input', onInput);
    document.addEventListener('change', onChange);
    document.addEventListener('submit', onSubmit);
    document.addEventListener('keydown', onKeydown);
    bindCarouselScroll();
    bindPhotoFallback();

    // Возврат на вкладку или фокус окна — уточняем брони (могли истечь
    // или книгу занял другой браузер, пока страница была в фоне)
    if (typeof window.addEventListener === 'function') {
      window.addEventListener('focus', function () { refreshReservations(); });
    }
    if (document.addEventListener) {
      document.addEventListener('visibilitychange', function () {
        if (!document.hidden) refreshReservations();
      });
    }

    document.querySelectorAll('[data-year]').forEach(function (node) {
      node.textContent = new Date().getFullYear();
    });

    // Каталог из БД: страница стартует пустой, данные приходят из API.
    // Фильтры (жанры, сохранность) — тоже из API.
    if (api) {
      // Публичный конфиг 5Post: если флаг на сервере включён, в форме заказа
      // появится пункт «5Post»; ошибка запроса просто скрывает его
      loadFivePostConfig();
      // Кэш отдаёт фильтры сразу, свежие приходят вторым вызовом
      function applyFilters(filters) {
        if (filters.categories && filters.categories.length) categories = filters.categories;
        if (filters.conditions && filters.conditions.length) conditions = filters.conditions;
        if (filters.authors && filters.authors.length) authors = filters.authors;
        renderAll();
      }
      api.loadFilters(applyFilters).then(applyFilters).catch(function () {
        /* фильтры не пришли: остаются только разделы, переданные страницей */
      });
      requestCatalog('reset');
    } else {
      // Локальный режим (без API): книги уже разложены в byId — открываем сразу
      openDeepLinkedBook();
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();

