/* ============================================================
   Автотесты плашки согласия на куки: node --test tests/
   Плашка (assets/js/shop.js + src/partials/shared/cookies.html):
   показ при первом входе, «Принять» пишет флаг и прячет её,
   «Подробнее» открывает окно с перечнем ключей localStorage.
   ============================================================ */

const { test } = require('node:test');
const assert = require('node:assert');

const { createSandbox, makeElement } = require('./helpers/dom');

const COOKIES_KEY = 'gory-knig:cookies:v1';

// Окружение: плашка, модальное окно с содержимым, оверлей, счётчики и тосты
function createCookiesEnv(storage = {}) {
  const nodes = {
    '[data-cookies]': [makeElement({ attrs: { 'aria-hidden': 'true' } })],
    '[data-modal]': [makeElement({ query: { '.modal__close': makeElement() } })],
    '[data-modal-content]': [makeElement()],
    '[data-overlay]': [makeElement()],
    '[data-cart-count]': [makeElement()],
    '[data-fav-count]': [makeElement()],
    '[data-toasts]': [makeElement()],
  };
  const env = createSandbox({ nodes, storage });
  return {
    env,
    bar: nodes['[data-cookies]'][0],
    modal: nodes['[data-modal]'][0],
    content: nodes['[data-modal-content]'][0],
  };
}

// Кнопка с data-атрибутом: в плашке это «Принять» и «Подробнее»
function clickTarget(selector) {
  const el = makeElement();
  el.closest = (sel) => (sel === selector ? el : null);
  return el;
}

// Последнее уведомление в стеке
function lastToast(env) {
  const stack = env.nodes['[data-toasts]'][0];
  const last = stack.children[stack.children.length - 1];
  return last ? last.innerHTML : '';
}

test('куки: плашка показана при первом входе', () => {
  const { bar } = createCookiesEnv();

  assert.ok(bar.classList.contains('is-open'), 'плашка не открылась при первом входе');
  assert.strictEqual(bar.attrs['aria-hidden'], 'false', 'плашка осталась скрытой для скринридера');
});

test('куки: после согласия плашка больше не появляется', () => {
  const { bar } = createCookiesEnv({ [COOKIES_KEY]: '1' });

  assert.ok(!bar.classList.contains('is-open'), 'плашка вернулась, хотя согласие уже дано');
  assert.strictEqual(bar.attrs['aria-hidden'], 'true', 'плашка видна скринридеру, хотя скрыта');
});

test('куки: «Принять» запоминает согласие и прячет плашку', () => {
  const { env, bar } = createCookiesEnv();

  env.click(clickTarget('[data-cookies-accept]'));

  assert.strictEqual(env.storage.get(COOKIES_KEY), '1', 'согласие не записано');
  assert.ok(!bar.classList.contains('is-open'), 'плашка осталась на экране');
  assert.strictEqual(bar.attrs['aria-hidden'], 'true', 'плашка не скрыта от скринридера');
  assert.ok(lastToast(env).includes('больше не показываем'), 'нет уведомления о согласии');
});

test('куки: пока плашка открыта, у body есть запас снизу', () => {
  const { env } = createCookiesEnv();

  assert.ok(env.document.body.classList.contains('is-cookies-open'), 'нет класса запаса снизу');
});

test('куки: после согласия класс запаса снимается', () => {
  const { env } = createCookiesEnv();

  env.click(clickTarget('[data-cookies-accept]'));

  assert.ok(!env.document.body.classList.contains('is-cookies-open'), 'класс запаса остался');
});

test('куки: «Принять» уводит фокус из плашки, а не теряет его', () => {
  // Кнопка после согласия уезжает за экран: если фокус остался на ней,
  // Tab начнётся с начала страницы, а фокус окажется в скрытом блоке
  const { env, bar } = createCookiesEnv();
  const logo = makeElement();
  const button = clickTarget('[data-cookies-accept]');

  env.nodes['.logo'] = [logo];
  bar.contains = (child) => child === button;
  env.document.activeElement = button;

  env.click(button);

  assert.ok(logo.focused, 'фокус остался в скрытой плашке');
});

test('куки: в приватном режиме согласие не запоминается — говорим правду', () => {
  // localStorage бросает (приватный режим, переполнение): плашка остаётся,
  // и тост не должен обещать, что она больше не появится
  const { env, bar } = createCookiesEnv();
  env.window.localStorage.setItem = () => { throw new Error('QuotaExceededError'); };

  env.click(clickTarget('[data-cookies-accept]'));

  assert.ok(bar.classList.contains('is-open'), 'плашка исчезла, хотя выбор не запомнен');
  assert.strictEqual(bar.attrs['aria-hidden'], 'false', 'плашка скрыта от скринридера без записи');
  assert.ok(lastToast(env).includes('Не получилось запомнить'), 'тост обещает то, чего не случилось');
});

test('куки: «Подробнее» открывает окно с перечнем ключей', () => {
  const { env, modal, content } = createCookiesEnv();

  env.click(clickTarget('[data-cookies-more]'));

  assert.ok(modal.classList.contains('is-open'), 'окно не открылось');
  assert.strictEqual(modal.attrs['aria-hidden'], 'false', 'окно осталось скрытым');
  assert.ok(content.innerHTML.includes('id="modal-title"'), 'у окна нет заголовка для aria-labelledby');
  assert.ok(content.innerHTML.includes('gory-knig:cart:v1'), 'нет ключа корзины');
  assert.ok(content.innerHTML.includes('gory-knig:cookies:v1'), 'нет ключа согласия');
  assert.ok(content.innerHTML.includes('пароль не хранится'), 'не сказано, что пароль не хранится');
  assert.strictEqual(env.storage.get(COOKIES_KEY), undefined, 'просмотр окна записал согласие');
});

test('куки: Escape закрывает окно про куки', () => {
  const { env, modal } = createCookiesEnv();

  env.click(clickTarget('[data-cookies-more]'));
  // Стаб ищет элементы по точному селектору: открытое окно он узнаёт
  // по '.modal.is-open' — как это делают тесты меню и подсказок
  env.nodes['.modal.is-open'] = [modal];
  env.keydown('Escape');

  assert.ok(!modal.classList.contains('is-open'), 'окно не закрылось по Escape');
  assert.strictEqual(modal.attrs['aria-hidden'], 'true', 'окно осталось видимым для скринридера');
  // Про разблокировку прокрутки здесь не проверяем: стаб отвечает по ключу
  // селектора и продолжает «видеть» открытое окно. Это поведение закрывают
  // тесты меню и подсказок, где селекторы снимаются вручную.
});

test('куки: на странице без плашки (index.html) скрипт не падает', () => {
  // Плашки нет — renderCookies() тихо выходит, а страница продолжает работать
  const env = createSandbox({
    nodes: {
      '[data-cart-count]': [makeElement()],
      '[data-fav-count]': [makeElement()],
      '[data-toasts]': [makeElement()],
    },
  });

  assert.strictEqual(env.document.querySelector('[data-cookies]'), null, 'плашка появилась из ниоткуда');
  assert.strictEqual(env.storage.get(COOKIES_KEY), undefined, 'согласие записалось без плашки');
});
