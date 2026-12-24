/* ============================================================
   Автотесты входа и регистрации: node --test tests/
   Шторка профиля (assets/js/shop.js): вкладки, проверка полей,
   запись в localStorage, приветствие, выход.
   ============================================================ */

const { test } = require('node:test');
const assert = require('node:assert');

const { createSandbox, makeElement } = require('./helpers/dom');

const USER_KEY = 'gory-knig:user:v1';

// Окружение: шторка профиля, её тело, подпись кнопки бара, пункт «Вход»
// в бургер-меню и стек уведомлений.
// api — подставной слой витрины (window.GORY_KNIG_API): с ним после каждого
// ответа каталога вызывается renderAll(), как на боевой странице.
function createProfileEnv(storage = {}, api = null) {
  const nodes = {
    '[data-panel="profile"]': [makeElement()],
    '[data-profile-body]': [makeElement()],
    '[data-profile-label]': [makeElement({ attrs: { 'aria-label': 'Профиль' } })],
    '[data-menu-profile-label]': [makeElement({ textContent: 'Вход' })],
    '[data-overlay]': [makeElement()],
    '[data-cart-count]': [makeElement()],
    '[data-fav-count]': [makeElement()],
    '[data-toasts]': [makeElement()],
  };
  const env = createSandbox({ nodes, storage, window: api ? { GORY_KNIG_API: api } : undefined });
  return {
    env,
    body: nodes['[data-profile-body]'][0],
    label: nodes['[data-profile-label]'][0],
    menuLabel: nodes['[data-menu-profile-label]'][0],
  };
}

// Подставной слой API: нужен только чтобы получить renderAll() после
// «ответа каталога» и фильтров — так же, как в режиме витрины на сервере.
function apiStub() {
  return {
    loadBooks: () => Promise.resolve({ books: [], count: 0, page: 1, pages: 1 }),
    loadFilters: () => Promise.resolve({ categories: [], conditions: [] }),
    sendOrder: () => Promise.resolve({ number: 'GK-1', total: 0 }),
    subscribe: (email) => Promise.resolve({ email, created: true }),
  };
}

// Ответ API приходит в микрозадаче: даём ей выполниться
const tick = () => new Promise((resolve) => setImmediate(resolve));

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

test('бургер-меню: «Вход» становится «Профилем» после входа и возвращается после выхода', () => {
  const { env, menuLabel } = createProfileEnv();

  // Гость видит «Вход»
  assert.strictEqual(menuLabel.textContent, 'Вход', 'гостю в меню показан не «Вход»');
  assert.strictEqual(menuLabel.attrs['aria-label'], 'Вход', 'у «Входа» в меню неверная подпись для скринридера');

  // Вошли — пункт меню стал «Профиль», скринридеру сообщаем почту
  const email = fieldInput('anna@mail.ru');
  const password = fieldInput('secret1');
  env.submit(profileForm('login', { email, password }));
  assert.strictEqual(menuLabel.textContent, 'Профиль', 'после входа пункт меню не стал «Профилем»');
  assert.strictEqual(menuLabel.attrs['aria-label'], 'Профиль: anna@mail.ru',
    'после входа у пункта меню неверная подпись для скринридера');

  // Вышли — снова «Вход»
  env.click(clickTarget('[data-profile-logout]'));
  assert.strictEqual(menuLabel.textContent, 'Вход', 'после выхода пункт меню не вернулся к «Входу»');
  assert.strictEqual(menuLabel.attrs['aria-label'], 'Вход',
    'после выхода подпись для скринридера не вернулась');
});

test('бургер-меню: регистрация тоже меняет «Вход» на «Профиль»', () => {
  const { env, menuLabel } = createProfileEnv();
  const name = fieldInput('Анна');
  const email = fieldInput('anna@mail.ru');
  const password = fieldInput('secret1');
  const agree = fieldInput('', '.check', true);

  env.submit(profileForm('register', { name, email, password, agree }));

  assert.strictEqual(menuLabel.textContent, 'Профиль',
    'после регистрации пункт меню не стал «Профилем»');
  assert.strictEqual(menuLabel.attrs['aria-label'], 'Профиль: Анна',
    'после регистрации скринридер не видит имя');
});

test('бургер-меню: вошедший при загрузке страницы сразу видит «Профиль»', () => {
  const { menuLabel } = createProfileEnv({
    [USER_KEY]: JSON.stringify({ name: 'Анна', email: 'anna@mail.ru', phone: '' }),
  });

  assert.strictEqual(menuLabel.textContent, 'Профиль',
    'для сохранённого входа в бургер-меню остался «Вход»');
  assert.strictEqual(menuLabel.attrs['aria-label'], 'Профиль: Анна',
    'для сохранённого входа неверная подпись для скринридера');
});

test('бургер-меню: подпись обновляется даже без шторки профиля', () => {
  // На странице может не быть шторки, но пункт меню всё равно должен
  // показывать «Профиль» для вошедшего.
  const menuLabel = makeElement({ textContent: 'Вход' });
  createSandbox({
    nodes: {
      '[data-menu-profile-label]': [menuLabel],
      '[data-cart-count]': [makeElement()],
      '[data-fav-count]': [makeElement()],
      '[data-toasts]': [makeElement()],
    },
    storage: {
      [USER_KEY]: JSON.stringify({ name: 'Анна', email: 'anna@mail.ru', phone: '' }),
    },
  });

  assert.strictEqual(menuLabel.textContent, 'Профиль',
    'без шторки профиля пункт меню не обновился');
});

test('бургер-меню: повторная перерисовка не перезаписывает верную подпись', async () => {
  // renderAll() зовётся на каждый ответ каталога и фильтров: уже верная
  // подпись не должна лишний раз трогать DOM.
  const { env, menuLabel } = createProfileEnv({}, apiStub());
  await tick();

  let writes = 0;
  let text = menuLabel.textContent;
  Object.defineProperty(menuLabel, 'textContent', {
    get() { return text; },
    set(value) { writes += 1; text = value; },
  });

  const email = fieldInput('anna@mail.ru');
  const password = fieldInput('secret1');
  env.submit(profileForm('login', { email, password }));
  assert.strictEqual(writes, 1, 'вход должен один раз сменить подпись');

  env.change(makeElement({ matches: ['[data-sort]'], value: 'price-asc' }));
  await tick();

  assert.strictEqual(writes, 1, 'renderAll() перезаписал уже верную подпись');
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

  assert.strictEqual(env.storage.get(USER_KEY), JSON.stringify({ name: '', email: 'reader@example.ru', phone: '' }));
  assert.ok(body.innerHTML.includes('Вы вошли как reader@example.ru'), 'нет приветствия с почтой');
  assert.ok(body.innerHTML.includes('data-profile-logout'), 'нет кнопки «Выйти»');
  assert.strictEqual(label.attrs['aria-label'], 'Профиль: reader@example.ru', 'подпись кнопки бара не обновилась');
  assert.ok(lastToast(env).includes('Вы вошли как'), 'нет уведомления о входе');
});

test('профиль: вошедшему — меню из четырёх пунктов в заданном порядке', () => {
  // Решение человека 2026-12-23: в шторке «Профиль» у вошедшего должны быть
  // ровно четыре пункта: Перейти в каталог, Избранные, Корзина, Выход.
  const { body } = createProfileEnv({
    [USER_KEY]: JSON.stringify({ name: 'Анна', email: 'anna@mail.ru', phone: '' }),
  });

  // Достаём пары «атрибут кнопки → подпись» в том порядке, в каком они в разметке
  const buttons = Array.from(
    body.innerHTML.matchAll(/<button[^>]*?(data-goto-catalog|data-open-panel="favorites"|data-open-panel="cart"|data-profile-logout)[^>]*>([^<]*)<\/button>/g),
    (m) => ({ attr: m[1], label: m[2].trim() })
  );

  assert.deepStrictEqual(buttons, [
    { attr: 'data-goto-catalog', label: 'Перейти в каталог' },
    { attr: 'data-open-panel="favorites"', label: 'Избранные' },
    { attr: 'data-open-panel="cart"', label: 'Корзина' },
    { attr: 'data-profile-logout', label: 'Выход' },
  ], 'меню профиля не из четырёх пунктов в нужном порядке');

  // Гостю форма входа — меню из четырёх пунктов ему не показываем
  const guest = createProfileEnv();
  assert.ok(!guest.body.innerHTML.includes('data-profile-logout'), 'гостю показан «Выход»');
  assert.ok(!guest.body.innerHTML.includes('data-goto-catalog'), 'гостю показан пункт каталога');
});

test('профиль: регистрация запоминает имя и почту', () => {
  const { env, body, label } = createProfileEnv();
  const name = fieldInput('Анна');
  const email = fieldInput('anna@mail.ru');
  const password = fieldInput('secret1');
  const agree = fieldInput('', '.check', true);

  env.submit(profileForm('register', { name, email, password, agree }));

  assert.strictEqual(env.storage.get(USER_KEY), JSON.stringify({ name: 'Анна', email: 'anna@mail.ru', phone: '' }));
  assert.ok(body.innerHTML.includes('Здравствуйте, Анна'), 'нет приветствия по имени');
  assert.strictEqual(label.attrs['aria-label'], 'Профиль: Анна', 'подпись кнопки бара без имени');
  assert.ok(lastToast(env).includes('Аккаунт создан'), 'нет уведомления о регистрации');
});

test('профиль: форма входа спрашивает имя и телефон (необязательные)', () => {
  // Без этих полей у вошедшего в заказ подставлялась бы только почта
  // (решение человека 2026-12-23)
  const { body } = createProfileEnv();
  const html = body.innerHTML;

  assert.ok(html.includes('data-profile-form="login"'), 'форма входа не показана');
  assert.match(html, /<input name="name" type="text" autocomplete="name"[^>]*>/, 'в форме входа нет поля имени');
  assert.match(html, /<input name="phone" type="tel" autocomplete="tel"[^>]*>/, 'в форме входа нет поля телефона');
  // Поля необязательные: у них нет required
  assert.ok(!/<input name="name"[^>]*required/.test(html), 'имя при входе стало обязательным');
  assert.ok(!/<input name="phone"[^>]*required/.test(html), 'телефон при входе стал обязательным');
});

test('профиль: вход сохраняет имя и телефон из формы входа', () => {
  // Вход по почте с заполненными именем и телефоном — они попадут в заказ
  const { env } = createProfileEnv();
  const email = fieldInput('reader@example.ru');
  const password = fieldInput('secret1');
  const name = fieldInput('Анна');
  const phone = fieldInput('+7 900 000-00-00');

  env.submit(profileForm('login', { email, password, name, phone }));

  assert.strictEqual(env.storage.get(USER_KEY),
    JSON.stringify({ name: 'Анна', email: 'reader@example.ru', phone: '+7 900 000-00-00' }),
    'имя и телефон при входе не сохранились');
});

test('профиль: телефон переживает выход и подставляется при новом входе', () => {
  // Сценарий жалобы: вошёл с телефоном → вышел → вошёл без телефона.
  // Телефон должен остаться и подставиться в профиль и заказ (2026-12-23)
  const { env, body } = createProfileEnv({
    [USER_KEY]: JSON.stringify({ name: 'Анна', email: 'anna@mail.ru', phone: '+7 900 000-00-00' }),
  });

  // Выходим из профиля
  env.click(clickTarget('[data-profile-logout]'));
  assert.ok(body.innerHTML.includes('data-profile-form="login"'), 'после выхода нет формы входа');

  // Входим снова, заполнив только почту и пароль
  const email = fieldInput('anna@mail.ru');
  const password = fieldInput('secret1');
  env.submit(profileForm('login', { email, password }));

  assert.strictEqual(env.storage.get(USER_KEY),
    JSON.stringify({ name: 'Анна', email: 'anna@mail.ru', phone: '+7 900 000-00-00' }),
    'телефон не подставился при входе без телефона');
});

test('профиль: контакты, введённые при входе, подставляются в следующий вход', () => {
  // Один раз ввёл имя и телефон при входе — дальше они подставляются сами,
  // даже после выхода из профиля (2026-12-23)
  const { env } = createProfileEnv();

  const email = fieldInput('reader@example.ru');
  const password = fieldInput('secret1');
  const name = fieldInput('Анна');
  const phone = fieldInput('+7 900 000-00-00');
  env.submit(profileForm('login', { email, password, name, phone }));

  // Выходим
  env.click(clickTarget('[data-profile-logout]'));

  // Входим повторно без имени и телефона
  const email2 = fieldInput('reader@example.ru');
  const password2 = fieldInput('secret1');
  env.submit(profileForm('login', { email: email2, password: password2 }));

  assert.strictEqual(env.storage.get(USER_KEY),
    JSON.stringify({ name: 'Анна', email: 'reader@example.ru', phone: '+7 900 000-00-00' }),
    'имя и телефон не подставились при повторном входе');
});

test('профиль: регистрация сохраняет телефон для формы заказа', () => {
  // Телефон из регистрации нужен, чтобы подставлять его в форму оформления
  // заказа (решение человека 2026-12-23)
  const { env } = createProfileEnv();
  const name = fieldInput('Анна');
  const email = fieldInput('anna@mail.ru');
  const phone = fieldInput('+7 900 000-00-00');
  const password = fieldInput('secret1');
  const agree = fieldInput('', '.check', true);

  env.submit(profileForm('register', { name, email, phone, password, agree }));

  assert.strictEqual(env.storage.get(USER_KEY),
    JSON.stringify({ name: 'Анна', email: 'anna@mail.ru', phone: '+7 900 000-00-00' }),
    'телефон не сохранился в профиле');
});

test('профиль: вход с прежней почтой сохраняет телефон', () => {
  // При входе телефон не спрашиваем — берём тот, что был сохранён при регистрации
  const { env } = createProfileEnv({
    [USER_KEY]: JSON.stringify({ name: 'Анна', email: 'anna@mail.ru', phone: '+7 900 000-00-00' }),
  });
  const email = fieldInput('anna@mail.ru');
  const password = fieldInput('secret1');

  env.submit(profileForm('login', { email, password }));

  assert.strictEqual(env.storage.get(USER_KEY),
    JSON.stringify({ name: 'Анна', email: 'anna@mail.ru', phone: '+7 900 000-00-00' }),
    'телефон потерялся при входе');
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
    [USER_KEY]: JSON.stringify({ name: 'Анна', email: 'anna@mail.ru', phone: '' }),
  });
  const email = fieldInput('anna@mail.ru');
  const password = fieldInput('secret1');

  env.submit(profileForm('login', { email, password }));

  assert.strictEqual(env.storage.get(USER_KEY), JSON.stringify({ name: 'Анна', email: 'anna@mail.ru', phone: '' }));
});

test('профиль: выход стирает запись и возвращает форму входа', () => {
  const { env, body, label, menuLabel } = createProfileEnv({
    [USER_KEY]: JSON.stringify({ name: 'Анна', email: 'anna@mail.ru', phone: '' }),
  });

  // Профиль уже открыт: при загрузке страницы видно приветствие
  assert.ok(body.innerHTML.includes('Здравствуйте, Анна'), 'не показано приветствие вошедшему');

  env.click(clickTarget('[data-profile-logout]'));

  assert.strictEqual(env.storage.get(USER_KEY), undefined, 'запись не стёрта');
  assert.ok(body.innerHTML.includes('data-profile-form="login"'), 'форма входа не вернулась');
  assert.strictEqual(label.attrs['aria-label'], 'Профиль', 'подпись кнопки бара не сброшена');
  assert.strictEqual(menuLabel.textContent, 'Вход', 'пункт меню не вернулся к «Входу»');
  assert.ok(lastToast(env).includes('Вы вышли из профиля'), 'нет уведомления о выходе');
});

test('профиль: «Забыли пароль?» подсказывает почту поддержки', () => {
  const { env } = createProfileEnv();

  env.click(clickTarget('[data-profile-forgot]'));

  assert.ok(lastToast(env).includes('books@gory-knig.ru'), 'нет адреса поддержки');
});

test('профиль: без шторки на странице ничего не падает', () => {
  // Если шторки профиля нет в разметке, renderProfile должна тихо выйти,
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

  assert.strictEqual(env.storage.get(USER_KEY), JSON.stringify({ name: '', email: 'reader@example.ru', phone: '' }));
});

test('профиль: ответ каталога не стирает введённое в форму', async () => {
  // Шторку открыли, человек печатает email и пароль — и тут приходит ответ
  // каталога или фильтров. renderAll() зовётся на каждый такой ответ,
  // поэтому шторка перерисовывается только при смене пользователя или вкладки.
  const { env, body } = createProfileEnv({}, apiStub());
  await tick();

  // В стабе innerHTML не разбирается в элементы, поэтому «введённое»
  // помечаем подменой разметки: любая перерисовка её затрёт.
  body.innerHTML = 'пользователь печатает пароль';

  // Смена сортировки в режиме витрины: новый запрос к API → renderAll()
  env.change(makeElement({ matches: ['[data-sort]'], value: 'price-asc' }));
  await tick();

  assert.strictEqual(body.innerHTML, 'пользователь печатает пароль',
    'ответ каталога стёр введённые в форму данные');
});

test('профиль: смена вкладки и вход всё равно перерисовывают шторку', async () => {
  // Обратная сторона предыдущей проверки: подпись состояния меняется —
  // значит разметка обновляется (иначе форма «залипнет» на первой вкладке).
  const { env, body } = createProfileEnv({}, apiStub());
  await tick();

  env.click(clickTarget('[data-profile-tab]', { profileTab: 'register' }));
  assert.ok(body.innerHTML.includes('data-profile-form="register"'), 'вкладка не перерисовалась');

  const name = fieldInput('Анна');
  const email = fieldInput('anna@mail.ru');
  const password = fieldInput('secret1');
  const agree = fieldInput('', '.check', true);
  env.submit(profileForm('register', { name, email, password, agree }));

  assert.ok(body.innerHTML.includes('Здравствуйте, Анна'), 'приветствие не появилось после входа');
  assert.ok(!body.innerHTML.includes('data-profile-form'), 'форма осталась после входа');
});

