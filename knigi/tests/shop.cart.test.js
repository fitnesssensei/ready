/* ============================================================
   Автотесты корзины и избранного: node --test tests/
   assets/js/shop.js на DOM-стабе: добавление/удаление, бейджи,
   localStorage, оформление заказа, подписка, уведомления.
   ============================================================ */

const { test } = require('node:test');
const assert = require('node:assert');

const { createSandbox, makeElement } = require('./helpers/dom');

const CART_KEY = 'gory-knig:cart:v1';
const FAVS_KEY = 'gory-knig:favs:v1';

// Окружение с корзиной, избранным и стеком уведомлений
function createShopEnv(extraNodes = {}, storage = {}) {
  const nodes = {
    '[data-catalog]': [makeElement()],
    '[data-count]': [makeElement()],
    '[data-cart-count]': [makeElement()],
    '[data-fav-count]': [makeElement()],
    '[data-cart-body]': [makeElement()],
    '[data-cart-foot]': [makeElement()],
    '[data-fav-body]': [makeElement()],
    '[data-fav-foot]': [makeElement()],
    '[data-search]': [makeElement()],
    '[data-sort]': [makeElement()],
    '[data-toasts]': [makeElement()],
    // Панель избранного «открыта» — иначе renderFavorites не перерисовывается
    '[data-panel="favorites"].is-open': [makeElement()],
    ...extraNodes,
  };
  return createSandbox({ nodes, storage });
}

// Элемент, у которого closest() срабатывает на заданные селекторы
function clickTarget(selector, dataset) {
  const el = makeElement({ dataset });
  el.closest = (sel) => (sel === selector ? el : null);
  return el;
}

// Последний текст уведомления в стеке
function lastToast(env) {
  const stack = env.nodes['[data-toasts]'][0];
  const last = stack.children[stack.children.length - 1];
  return last ? last.innerHTML : '';
}

test('корзина: добавление и повторный клик убирает книгу', () => {
  const env = createShopEnv();
  env.click(clickTarget('[data-add]', { add: 'onegin' }));

  assert.strictEqual(env.storage.get(CART_KEY), JSON.stringify(['onegin']));
  assert.strictEqual(env.nodes['[data-cart-count]'][0].textContent, 1);
  assert.strictEqual(env.nodes['[data-cart-count]'][0].dataset.empty, 'false');
  assert.ok(env.nodes['[data-cart-body]'][0].innerHTML.includes('Евгений Онегин'), 'книги нет в корзине');
  assert.ok(env.nodes['[data-cart-foot]'][0].innerHTML.includes('Итого'), 'нет итога');
  assert.ok(lastToast(env).includes('в корзине'), 'нет уведомления о добавлении');

  env.click(clickTarget('[data-add]', { add: 'onegin' }));
  assert.strictEqual(env.storage.get(CART_KEY), JSON.stringify([]));
  assert.strictEqual(env.nodes['[data-cart-count]'][0].textContent, 0);
  assert.strictEqual(env.nodes['[data-cart-count]'][0].dataset.empty, 'true');
  assert.ok(env.nodes['[data-cart-body]'][0].innerHTML.includes('Корзина пуста'));
});

test('корзина: состояние читается из localStorage при загрузке', () => {
  const env = createShopEnv({}, { [CART_KEY]: JSON.stringify(['onegin', 'blok']) });

  assert.strictEqual(env.nodes['[data-cart-count]'][0].textContent, 2);
  const body = env.nodes['[data-cart-body]'][0].innerHTML;
  assert.ok(body.includes('Евгений Онегин') && body.includes('А. А. Блок'), 'книги не восстановлены');
});

test('бейджи: неизвестные id из localStorage не считаются', () => {
  // В хранилище остались книги, которых больше нет в каталоге:
  // бейдж обязан совпадать с тем, что реально перечислено в панелях
  const env = createShopEnv({}, {
    [CART_KEY]: JSON.stringify(['onegin', 'kniga-iz-proshlogo-tirazha']),
    [FAVS_KEY]: JSON.stringify(['net-takoy-knigi']),
  });

  assert.strictEqual(env.nodes['[data-cart-count]'][0].textContent, 1, 'в корзине одна реальная книга');
  assert.strictEqual(env.nodes['[data-cart-count]'][0].dataset.empty, 'false');
  assert.strictEqual(env.nodes['[data-fav-count]'][0].textContent, 0, 'избранное пустое');
  assert.strictEqual(env.nodes['[data-fav-count]'][0].dataset.empty, 'true');
  assert.ok(env.nodes['[data-cart-body]'][0].innerHTML.includes('Евгений Онегин'));
});

test('карточка: aria-label кнопки корзины соответствует состоянию', () => {
  // Книга уже в корзине на момент загрузки страницы
  const env = createShopEnv({}, { [CART_KEY]: JSON.stringify(['onegin']) });
  const html = env.nodes['[data-catalog]'][0].innerHTML;

  assert.ok(
    html.includes('data-add="onegin" aria-label="Убрать из корзины: Евгений Онегин"'),
    'для книги в корзине подпись должна предлагать убрать, а не добавить'
  );
  assert.match(
    html,
    /data-add="ahmatova" aria-label="Добавить в корзину: /,
    'для книги не в корзине подпись должна предлагать добавить'
  );

  // Видимая подпись: «Купить» до покупки и «В корзине» после
  assert.ok(html.includes('<span class="add-btn__text">В корзине</span>'), 'книга в корзине: нет подписи «В корзине»');
  assert.ok(html.includes('<span class="add-btn__text">Купить</span>'), 'книга не в корзине: нет подписи «Купить»');
});

test('избранное: добавление, бейдж и сохранение', () => {
  const env = createShopEnv();
  env.click(clickTarget('[data-fav]', { fav: 'ahmatova' }));

  assert.strictEqual(env.storage.get(FAVS_KEY), JSON.stringify(['ahmatova']));
  assert.strictEqual(env.nodes['[data-fav-count]'][0].textContent, 1);
  assert.ok(env.nodes['[data-fav-body]'][0].innerHTML.includes('Ахматова'), 'книги нет в избранном');
  assert.ok(lastToast(env).includes('в избранном'));
});

test('избранное: «добавить всё в корзину» переносит книги', () => {
  const env = createShopEnv({}, { [FAVS_KEY]: JSON.stringify(['onegin', 'blok']) });
  env.click(clickTarget('[data-add-all]'));

  assert.strictEqual(env.storage.get(CART_KEY), JSON.stringify(['onegin', 'blok']));
  assert.strictEqual(env.nodes['[data-cart-count]'][0].textContent, 2);
  assert.ok(lastToast(env).includes('Добавили 2 книги'));
});

test('заказ: валидация полей и успешное оформление', () => {
  const env = createShopEnv({}, { [CART_KEY]: JSON.stringify(['onegin']) });

  env.click(clickTarget('[data-checkout]'));
  assert.ok(env.nodes['[data-cart-body]'][0].innerHTML.includes('data-checkout-form'), 'нет формы заказа');

  // Поля формы — простые объекты с value и focus()
  const makeForm = (values) => {
    const form = makeElement({ matches: ['[data-checkout-form]'] });
    form.elements = values;
    form.querySelectorAll = () => [];
    return form;
  };
  const field = (value) => ({ value, focus() {} });

  // Пустая форма — заказ не создаётся
  env.submit(makeForm({
    name: field(''), phone: field(''), email: field(''), agree: { checked: false }, delivery: field('courier'),
  }));
  assert.ok(lastToast(env).includes('Проверьте выделенные поля'));
  assert.strictEqual(env.storage.get(CART_KEY), JSON.stringify(['onegin']));

  // Корректные данные — заказ принят, корзина очищена, номер показан
  env.submit(makeForm({
    name: field('Иван'),
    phone: field('+7 999 123-45-67'),
    email: field('ivan@example.ru'),
    agree: { checked: true },
    delivery: field('courier'),
  }));
  assert.strictEqual(env.storage.get(CART_KEY), JSON.stringify([]));
  assert.strictEqual(env.nodes['[data-cart-count]'][0].textContent, 0);
  assert.ok(lastToast(env).includes('Заказ принят'));
  // Math.random в тестах зафиксирован на 0.5 — номер заказа предсказуем
  assert.ok(env.nodes['[data-cart-body]'][0].innerHTML.includes('ГК-5500'), 'номер заказа не показан');
});

test('заказ: вошедшему контакты подставляются из профиля', () => {
  // Автозаполнение формы заказа данными регистрации/входа (решение человека 2026-12-23)
  const USER_KEY = 'gory-knig:user:v1';
  const env = createShopEnv({}, {
    [CART_KEY]: JSON.stringify(['onegin']),
    [USER_KEY]: JSON.stringify({ name: 'Анна', email: 'anna@mail.ru', phone: '+7 900 000-00-00' }),
  });

  env.click(clickTarget('[data-checkout]'));
  const html = env.nodes['[data-cart-body]'][0].innerHTML;

  assert.ok(html.includes('name="name"') && html.includes('value="Анна"'), 'имя не подставлено');
  assert.ok(html.includes('name="phone"') && html.includes('value="+7 900 000-00-00"'), 'телефон не подставлен');
  assert.ok(html.includes('name="email"') && html.includes('value="anna@mail.ru"'), 'email не подставлен');
});

test('заказ: гостю поля пустые', () => {
  // Без входа в профиль подставлять нечего
  const env = createShopEnv({}, { [CART_KEY]: JSON.stringify(['onegin']) });

  env.click(clickTarget('[data-checkout]'));
  const html = env.nodes['[data-cart-body]'][0].innerHTML;

  assert.ok(html.includes('name="name" type="text" autocomplete="name" placeholder="Анна Петрова" value=""'),
    'у гостя в поле имени что-то подставилось');
  assert.ok(html.includes('name="phone" type="tel" autocomplete="tel" placeholder="+7 900 000-00-00" value=""'),
    'у гостя в поле телефона что-то подставилось');
  assert.ok(html.includes('name="email" type="email" autocomplete="email" placeholder="anna@mail.ru" value=""'),
    'у гостя в поле email что-то подставилось');
});

test('заказ: введённый телефон запоминается в профиль вошедшего', () => {
  // У старого профиля может не быть телефона: он появится из формы заказа
  // и в следующий раз подставится сам (решение человека 2026-12-23)
  const USER_KEY = 'gory-knig:user:v1';
  const env = createShopEnv({}, {
    [CART_KEY]: JSON.stringify(['onegin']),
    // Профиль без телефона — как у пользователей, вошедших до обновления
    [USER_KEY]: JSON.stringify({ name: 'Анна', email: 'anna@mail.ru', phone: '' }),
  });

  env.click(clickTarget('[data-checkout]'));
  const form = makeElement({ matches: ['[data-checkout-form]'] });
  const field = (value) => ({ value, focus() {} });
  form.elements = {
    name: field('Анна'),
    phone: field('+7 900 000-00-00'),
    email: field('anna@mail.ru'),
    agree: { checked: true },
    delivery: field('courier'),
  };
  form.querySelectorAll = () => [];
  env.submit(form);

  assert.strictEqual(env.storage.get(USER_KEY),
    JSON.stringify({ name: 'Анна', email: 'anna@mail.ru', phone: '+7 900 000-00-00' }),
    'телефон из заказа не сохранился в профиль');
});

test('заказ: гостю профиль не создаётся', () => {
  // Без входа запоминать контакты некуда — localStorage профиля не трогаем
  const USER_KEY = 'gory-knig:user:v1';
  const env = createShopEnv({}, { [CART_KEY]: JSON.stringify(['onegin']) });

  env.click(clickTarget('[data-checkout]'));
  const form = makeElement({ matches: ['[data-checkout-form]'] });
  const field = (value) => ({ value, focus() {} });
  form.elements = {
    name: field('Иван'),
    phone: field('+7 999 123-45-67'),
    email: field('ivan@example.ru'),
    agree: { checked: true },
    delivery: field('courier'),
  };
  form.querySelectorAll = () => [];
  env.submit(form);

  assert.strictEqual(env.storage.get(USER_KEY), undefined, 'гостю создался профиль из заказа');
});

test('подписка: пустой email и успешная отправка', () => {
  const env = createShopEnv();
  const emailInput = makeElement({ value: '' });
  let resets = 0;
  const form = makeElement({ matches: ['[data-subscribe]'] });
  form.querySelector = () => emailInput;
  form.reset = () => { resets += 1; };

  env.submit(form);
  assert.ok(lastToast(env).includes('Укажите email'));
  assert.strictEqual(resets, 0);

  emailInput.value = 'reader@example.ru';
  env.submit(form);
  assert.ok(lastToast(env).includes('reader@example.ru'), 'нет подтверждения подписки');
  assert.strictEqual(resets, 1);
});

test('уведомления: исчезают по таймеру', () => {
  const env = createShopEnv();
  const stack = env.nodes['[data-toasts]'][0];

  env.click(clickTarget('[data-add]', { add: 'onegin' }));
  assert.strictEqual(stack.children.length, 1);

  env.timers.flush();
  assert.strictEqual(stack.children.length, 0, 'уведомление не исчезло');
});


test('доступность: счётчик в бейдже озвучивается через aria-label', () => {
  // Кнопки бара: у них есть бейдж-число, но aria-label в разметке его перекрывает,
  // поэтому renderBadges() обязана переписать подпись с количеством.
  const cartButton = makeElement({ attrs: { 'aria-label': 'Корзина' } });
  const favButton = makeElement({ attrs: { 'aria-label': 'Избранные' } });
  const env = createShopEnv({
    '[data-open-panel="cart"]': [cartButton],
    '[data-open-panel="favorites"]': [favButton],
  });

  assert.strictEqual(cartButton.attrs['aria-label'], 'Корзина: пусто');
  assert.strictEqual(favButton.attrs['aria-label'], 'Избранные: пусто');

  env.click(clickTarget('[data-add]', { add: 'onegin' }));
  assert.strictEqual(cartButton.attrs['aria-label'], 'Корзина: 1 книга', 'счётчик корзины не озвучен');

  env.click(clickTarget('[data-fav]', { fav: 'blok' }));
  assert.strictEqual(favButton.attrs['aria-label'], 'Избранные: 1 книга', 'счётчик избранного не озвучен');

  // Склонение проверяем на двух книгах: «книги», а не «книг»
  env.click(clickTarget('[data-add]', { add: 'blok' }));
  assert.strictEqual(cartButton.attrs['aria-label'], 'Корзина: 2 книги', 'неверное склонение в подписи');
});

