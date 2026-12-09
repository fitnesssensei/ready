/* ============================================================
   Автотесты входа и регистрации: node --test tests/
   Шторка профиля (assets/js/shop.js): вкладки, проверка полей,
   запись в localStorage, приветствие, выход.
   ============================================================ */

const { test } = require('node:test');
const assert = require('node:assert');

const { createSandbox, makeElement } = require('./helpers/dom');

const USER_KEY = 'gory-knig:user:v1';

// Окружение: шторка профиля, её тело, подпись кнопки бара и стек уведомлений
function createProfileEnv(storage = {}) {
  const nodes = {
    '[data-panel="profile"]': [makeElement()],
    '[data-profile-body]': [makeElement()],
    '[data-profile-label]': [makeElement({ attrs: { 'aria-label': 'Профиль' } })],
    '[data-overlay]': [makeElement()],
    '[data-cart-count]': [makeElement()],
    '[data-fav-count]': [makeElement()],
    '[data-toasts]': [makeElement()],
  };
  const env = createSandbox({ nodes, storage });
  return {
    env,
    body: nodes['[data-profile-body]'][0],
    label: nodes['[data-profile-label]'][0],
  };
}

// Кнопка с data-атрибутом (вкладка, «Забыли пароль?», «Выйти»)
function clickTarget(selector, dataset) {
  const el = makeElement({ dataset });
  el.closest = (sel) => (sel === selector ? el : null);
  return el;
}

// Поле формы: у самого input есть closest('.field') на обёртку —
// submitProfile помечает неверные поля именно на ней
function fieldInput(value, wrapSelector = '.field', checked = false) {
  const wrapper = makeElement({ classes: [wrapSelector.slice(1)] });
  const input = makeElement({ value, checked });
  input.closest = (sel) => (sel === wrapSelector ? wrapper : null);
  return { input, wrapper };
}

// Форма профиля: mode — 'login' | 'register'.
// elements — как в браузере: имя поля → сам input; querySelectorAll отдаёт
// обёртки .field/.check, на которые submitProfile ставит is-invalid.
function profileForm(mode, values) {
  const form = makeElement({ attrs: { 'data-profile-form': mode }, matches: ['[data-profile-form]'] });
  form.elements = Object.fromEntries(
    Object.entries(values).map(([key, item]) => [key, item.input || item])
  );
  form.querySelectorAll = () =>
    Object.values(values).map((item) => item.wrapper).filter(Boolean);
  return form;
}

// Последнее уведомление в стеке
function lastToast(env) {
  const stack = env.nodes['[data-toasts]'][0];
  const last = stack.children[stack.children.length - 1];
  return last ? last.innerHTML : '';
}

test('профиль: по умолчанию открыта форма входа', () => {
  const { body, label } = createProfileEnv();

  assert.ok(body.innerHTML.includes('data-profile-form="login"'), 'нет формы входа');
  assert.ok(body.innerHTML.includes('Войти'), 'нет кнопки «Войти»');
  assert.ok(body.innerHTML.includes('data-profile-tab="register"'), 'нет вкладки регистрации');
  assert.match(body.innerHTML, /is-active"[^>]*data-profile-tab="login"/, 'вкладка «Вход» не активна');
  assert.strictEqual(label.attrs['aria-label'], 'Профиль', 'подпись кнопки бара испорчена');
});

test('профиль: вкладка «Регистрация» показывает поля аккаунта', () => {
  const { env, body } = createProfileEnv();

  env.click(clickTarget('[data-profile-tab]', { profileTab: 'register' }));

  assert.ok(body.innerHTML.includes('data-profile-form="register"'), 'форма регистрации не показана');
  assert.ok(body.innerHTML.includes('name="name"'), 'нет поля имени');
  assert.ok(body.innerHTML.includes('name="phone"'), 'нет поля телефона');
  assert.ok(body.innerHTML.includes('Создать аккаунт'), 'нет кнопки создания аккаунта');
  assert.ok(body.innerHTML.includes('class="check"'), 'нет согласия на обработку данных');
});

test('профиль: вход с пустыми полями просит проверить данные', () => {
  const { env, body } = createProfileEnv();
  const email = fieldInput('');
  const password = fieldInput('');

  env.submit(profileForm('login', { email, password }));

  assert.ok(email.wrapper.classList.contains('is-invalid'), 'поле email не помечено ошибкой');
  assert.ok(password.wrapper.classList.contains('is-invalid'), 'поле пароля не помечено ошибкой');
  assert.ok(lastToast(env).includes('Проверьте email и пароль'), 'нет подсказки об ошибке');
  assert.strictEqual(env.storage.get(USER_KEY), undefined, 'вход без данных всё равно записался');
  assert.ok(body.innerHTML.includes('data-profile-form="login"'), 'форма пропала после ошибки');
});

test('профиль: пароль короче шести символов не проходит', () => {
  const { env } = createProfileEnv();
  const email = fieldInput('anna@mail.ru');
  const password = fieldInput('12345');

  env.submit(profileForm('login', { email, password }));

  assert.ok(password.wrapper.classList.contains('is-invalid'), 'короткий пароль принят');
  assert.ok(!email.wrapper.classList.contains('is-invalid'), 'верный email помечен ошибкой');
  assert.strictEqual(env.storage.get(USER_KEY), undefined, 'пользователь сохранён с коротким паролем');
});

test('профиль: вход запоминает почту и показывает приветствие', () => {
  const { env, body, label } = createProfileEnv();
  const email = fieldInput('reader@example.ru');
  const password = fieldInput('secret1');

  env.submit(profileForm('login', { email, password }));

  assert.strictEqual(env.storage.get(USER_KEY), JSON.stringify({ name: '', email: 'reader@example.ru' }));
  assert.ok(body.innerHTML.includes('Вы вошли как reader@example.ru'), 'нет приветствия с почтой');
  assert.ok(body.innerHTML.includes('data-profile-logout'), 'нет кнопки «Выйти»');
  assert.strictEqual(label.attrs['aria-label'], 'Профиль: reader@example.ru', 'подпись кнопки бара не обновилась');
  assert.ok(lastToast(env).includes('Вы вошли как'), 'нет уведомления о входе');
});

test('профиль: регистрация запоминает имя и почту', () => {
  const { env, body, label } = createProfileEnv();
  const name = fieldInput('Анна');
  const email = fieldInput('anna@mail.ru');
  const password = fieldInput('secret1');
  const agree = fieldInput('', '.check', true);

  env.submit(profileForm('register', { name, email, password, agree }));

  assert.strictEqual(env.storage.get(USER_KEY), JSON.stringify({ name: 'Анна', email: 'anna@mail.ru' }));
  assert.ok(body.innerHTML.includes('Здравствуйте, Анна'), 'нет приветствия по имени');
  assert.strictEqual(label.attrs['aria-label'], 'Профиль: Анна', 'подпись кнопки бара без имени');
  assert.ok(lastToast(env).includes('Аккаунт создан'), 'нет уведомления о регистрации');
});

test('профиль: регистрация без согласия не создаёт аккаунт', () => {
  const { env } = createProfileEnv();
  const name = fieldInput('Анна');
  const email = fieldInput('anna@mail.ru');
  const password = fieldInput('secret1');
  const agree = fieldInput('', '.check', false);

  env.submit(profileForm('register', { name, email, password, agree }));

  assert.ok(agree.wrapper.classList.contains('is-invalid'), 'согласие не помечено ошибкой');
  assert.strictEqual(env.storage.get(USER_KEY), undefined, 'аккаунт создан без согласия');
  assert.ok(lastToast(env).includes('Проверьте поля регистрации'), 'нет подсказки об ошибке');
});

test('профиль: вход с прежней почтой сохраняет имя', () => {
  const { env } = createProfileEnv({
    [USER_KEY]: JSON.stringify({ name: 'Анна', email: 'anna@mail.ru' }),
  });
  const email = fieldInput('anna@mail.ru');
  const password = fieldInput('secret1');

  env.submit(profileForm('login', { email, password }));

  assert.strictEqual(env.storage.get(USER_KEY), JSON.stringify({ name: 'Анна', email: 'anna@mail.ru' }));
});

test('профиль: выход стирает запись и возвращает форму входа', () => {
  const { env, body, label } = createProfileEnv({
    [USER_KEY]: JSON.stringify({ name: 'Анна', email: 'anna@mail.ru' }),
  });

  // Профиль уже открыт: при загрузке страницы видно приветствие
  assert.ok(body.innerHTML.includes('Здравствуйте, Анна'), 'не показано приветствие вошедшему');

  env.click(clickTarget('[data-profile-logout]'));

  assert.strictEqual(env.storage.get(USER_KEY), undefined, 'запись не стёрта');
  assert.ok(body.innerHTML.includes('data-profile-form="login"'), 'форма входа не вернулась');
  assert.strictEqual(label.attrs['aria-label'], 'Профиль', 'подпись кнопки бара не сброшена');
  assert.ok(lastToast(env).includes('Вы вышли из профиля'), 'нет уведомления о выходе');
});

test('профиль: «Забыли пароль?» подсказывает почту поддержки', () => {
  const { env } = createProfileEnv();

  env.click(clickTarget('[data-profile-forgot]'));

  assert.ok(lastToast(env).includes('books@gory-knig.ru'), 'нет адреса поддержки');
});

test('профиль: без шторки на странице (настольная версия) ничего не падает', () => {
  // На desktop.html панели профиля нет: renderProfile должна тихо выйти,
  // а отправка формы — не уронить обработчик
  const env = createSandbox({
    nodes: {
      '[data-cart-count]': [makeElement()],
      '[data-fav-count]': [makeElement()],
      '[data-toasts]': [makeElement()],
    },
  });
  const email = fieldInput('reader@example.ru');
  const password = fieldInput('secret1');

  env.submit(profileForm('login', { email, password }));

  assert.strictEqual(env.storage.get(USER_KEY), JSON.stringify({ name: '', email: 'reader@example.ru' }));
});
