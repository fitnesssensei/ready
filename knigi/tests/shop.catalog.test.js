/* ============================================================
   Автотесты каталога: node --test tests/
   Проверяют assets/js/shop.js на фикстуре tests/fixtures/catalog.js:
   рендер, поиск, жанры, цена, редкости, сортировка, сброс фильтров.
   DOM заменён минимальным стабом (tests/helpers/dom.js).
   ============================================================ */

const { test } = require('node:test');
const assert = require('node:assert');

const { createSandbox, makeElement, loadData } = require('./helpers/dom');

const DATA = loadData();

// Карточки каталога: уникальные id книг в порядке вывода
// (в разметке карточки data-open-book встречается дважды: обложка и заголовок)
function renderedIds(env) {
  const all = Array.from(env.nodes['[data-catalog]'][0].innerHTML.matchAll(/data-open-book="([^"]+)"/g), (m) => m[1]);
  return Array.from(new Set(all));
}

// Каталог + счётчик + бейджи + панели корзины и избранного
function createCatalogEnv(extraNodes = {}, options = {}) {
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
    ...extraNodes,
  };
  return createSandbox({ nodes, ...options });
}

test('карточка: есть автор, название, цена и кнопка «Купить»', () => {
  // Порядок блоков под фото задаётся CSS (см. tests/pages.test.js),
  // здесь проверяем, что нужные блоки и подпись вообще есть в разметке
  const env = createCatalogEnv();
  const html = env.nodes['[data-catalog]'][0].innerHTML;
  const card = html.slice(html.indexOf('<article class="book-card"'), html.indexOf('</article>') + 10);

  ['book-card__author', 'book-card__title', 'class="price"', 'class="add-btn'].forEach((needle) => {
    assert.ok(card.includes(needle), 'в карточке нет блока ' + needle);
  });

  assert.ok(card.includes('>Купить<'), 'у кнопки нет подписи «Купить»');
  assert.ok(!card.includes('В корзину'), 'у кнопки осталась старая подпись «В корзину»');
});

test('карточка: без строки года и сохранности под фото', () => {
  // Год и сохранность остались только в модалке книги и в корзине,
  // из карточки каталога строку убрали — она перегружала низ карточки
  const env = createCatalogEnv();
  const html = env.nodes['[data-catalog]'][0].innerHTML;

  assert.ok(!html.includes('book-card__meta'), 'в карточке осталась строка «год · сохранность»');
  DATA.books.forEach((book) => {
    assert.ok(!html.includes(book.condition), 'в карточке осталась сохранность: ' + book.condition);
  });
});

test('каталог: при загрузке рендерятся все книги и счётчик', () => {
  const env = createCatalogEnv();
  assert.strictEqual(renderedIds(env).length, DATA.books.length);
  assert.ok(env.nodes['[data-count]'][0].innerHTML.includes('<b>' + DATA.books.length + '</b>'));
});

test('пустой каталог: заглушка «Каталог пополняется», а не «Ничего не нашлось»', () => {
  // Витрина без книг — обычное состояние до публикации лотов в админке:
  // подставлять вымышленные товары нельзя, и кнопка «Сбросить фильтры» не нужна
  const env = createCatalogEnv({}, { catalog: false });
  const html = env.nodes['[data-catalog]'][0].innerHTML;

  assert.ok(html.includes('Каталог пополняется'), 'нет заглушки пустого каталога');
  assert.ok(!html.includes('Ничего не нашлось'), 'показан текст «фильтры не дали результата»');
  assert.ok(!html.includes('data-reset-filters'), 'предложен сброс фильтров в пустом каталоге');
  assert.ok(!html.includes('book-card'), 'в пустом каталоге появились карточки');
  assert.ok(env.nodes['[data-count]'][0].innerHTML.includes('<b>0</b>'), 'счётчик не обнулился');
});

test('каталог: поиск по автору фильтрует книги', () => {
  const env = createCatalogEnv();
  const search = env.nodes['[data-search]'][0];
  search.value = 'пушкин';
  env.input(Object.assign(search, { matches: (sel) => sel === '[data-search]' }));
  env.timers.flush();

  const expected = DATA.books.filter((b) => (b.author + ' ' + b.title).toLowerCase().includes('пушкин'));
  assert.ok(expected.length > 0, 'в данных нет книг Пушкина — тест устарел');
  assert.deepStrictEqual(renderedIds(env), expected.map((b) => b.id));
});

test('каталог: первый ввод в поиске шапки прокручивает к каталогу', () => {
  // Секция каталога с отслеживанием вызова scrollIntoView
  const calls = [];
  const catalog = makeElement();
  catalog.scrollIntoView = (options) => calls.push(options);
  const env = createCatalogEnv({}, { byId: { catalog } });

  const search = env.nodes['[data-search]'][0];
  // Ввод первого символа: каталог должен оказаться на экране
  search.value = 'пушкин';
  env.input(Object.assign(search, { matches: (sel) => sel === '[data-search]' }));
  assert.strictEqual(calls.length, 1, 'после первого ввода нужна прокрутка к каталогу');
  assert.strictEqual(calls[0].behavior, 'smooth');
  assert.strictEqual(calls[0].block, 'start');

  // Продолжение ввода в той же сессии не дёргает страницу повторно
  search.value = 'пушки';
  env.input(Object.assign(search, { matches: (sel) => sel === '[data-search]' }));
  assert.strictEqual(calls.length, 1, 'повторные символы не должны прокручивать страницу');

  // Очистка поля начинает новую сессию поиска
  search.value = '';
  env.input(Object.assign(search, { matches: (sel) => sel === '[data-search]' }));
  assert.strictEqual(calls.length, 1, 'очистка поля сама по себе не прокручивает страницу');

  search.value = 'блок';
  env.input(Object.assign(search, { matches: (sel) => sel === '[data-search]' }));
  assert.strictEqual(calls.length, 2, 'новый поиск после очистки снова подводит каталог');
});

test('каталог: выбор жанра оставляет только этот жанр', () => {
  const env = createCatalogEnv();
  const chip = makeElement({ dataset: { category: 'Поэзия' } });
  chip.closest = (sel) => (sel === '[data-category]' ? chip : null);
  env.click(chip);

  const expected = DATA.books.filter((b) => b.category === 'Поэзия');
  assert.deepStrictEqual(renderedIds(env), expected.map((b) => b.id));
  assert.ok(renderedIds(env).length > 0, 'жанр «Поэзия» пуст — тест устарел');
});

test('каталог: ограничение цены отсекает дорогие книги', () => {
  const env = createCatalogEnv();
  env.input(makeElement({ value: '20000', matches: ['[data-max-price]'] }));

  const expected = DATA.books.filter((book) => book.price <= 20000).map((book) => book.id).sort();
  assert.deepStrictEqual(renderedIds(env).sort(), expected);
  assert.ok(expected.length > 0 && expected.length < DATA.books.length, 'фильтр цены ничего не отсекает');
});

test('каталог: чекбокс «только редкости» оставляет редкие издания', () => {
  const env = createCatalogEnv();
  env.change(makeElement({ checked: true, matches: ['[data-rare]'] }));

  const expected = DATA.books
    .filter((book) => book.tag === 'Редкость' || book.tag === 'Антиквариат')
    .map((book) => book.id)
    .sort();
  assert.deepStrictEqual(renderedIds(env).sort(), expected);
  assert.ok(expected.length > 0, 'в данных нет редких книг — тест устарел');
});

test('каталог: сортировка «дешевле» упорядочивает книги по цене', () => {
  const env = createCatalogEnv();
  env.change(makeElement({ value: 'price-asc', matches: ['[data-sort]'] }));

  const expected = DATA.books.slice().sort((a, b) => a.price - b.price).map((book) => book.id);
  assert.deepStrictEqual(renderedIds(env), expected);
});

test('каталог: сортировка «старые» упорядочивает книги по году', () => {
  const env = createCatalogEnv();
  env.change(makeElement({ value: 'year-asc', matches: ['[data-sort]'] }));

  const expected = DATA.books.slice().sort((a, b) => a.year - b.year).map((book) => book.id);
  assert.deepStrictEqual(renderedIds(env), expected);
});

test('каталог: сброс фильтров возвращает все книги', () => {
  const env = createCatalogEnv();
  // сначала сужаем выборку, затем сбрасываем
  const chip = makeElement({ dataset: { category: 'История' } });
  chip.closest = (sel) => (sel === '[data-category]' ? chip : null);
  env.click(chip);
  assert.ok(renderedIds(env).length < DATA.books.length, 'фильтр по жанру не сработал');

  const reset = makeElement();
  reset.closest = (sel) => (sel === '[data-reset-filters]' ? reset : null);
  env.click(reset);

  assert.deepStrictEqual(renderedIds(env).sort(), DATA.books.map((book) => book.id).sort());
});

// Модальное окно: открывается кликом по обложке или названию (data-open-book).
// Тест появился после того, как общее открытие окна вынесли в openModal() —
// им пользуются и карточка книги, и окно про куки.
function createModalEnv(options = {}) {
  const nodes = {
    '[data-modal]': [makeElement({ query: { '.modal__close': makeElement() } })],
    '[data-modal-content]': [makeElement()],
  };
  return { env: createCatalogEnv(nodes, options), nodes };
}

test('карточка книги: клик открывает модальное окно с заголовком и ценой', () => {
  const { env, nodes } = createModalEnv();
  const book = DATA.books[0];
  const trigger = makeElement({ dataset: { openBook: book.id } });
  trigger.closest = (sel) => (sel === '[data-open-book]' ? trigger : null);

  env.click(trigger);

  const modal = nodes['[data-modal]'][0];
  const content = nodes['[data-modal-content]'][0].innerHTML;

  assert.ok(modal.classList.contains('is-open'), 'окно не открылось');
  assert.strictEqual(modal.attrs['aria-hidden'], 'false', 'окно осталось скрытым');
  assert.ok(content.includes('id="modal-title"'), 'нет заголовка окна');
  assert.ok(content.includes(book.title), 'в окне нет названия книги');
  assert.ok(content.includes('Сохранность'), 'в окне нет характеристик книги');
  assert.ok(env.document.body.classList.contains('is-locked'), 'прокрутка не заблокирована');
});

test('карточка книги: прокрутка страницы держится, пока открыта (iOS)', () => {
  // iOS Safari не держит прокрутку при overflow: hidden на body и может
  // сбросить страницу в начало — нижняя шторка «уезжает» вверх. Поэтому при
  // открытии body фиксируется (position: fixed в CSS, top — отрицательная
  // запомненная прокрутка), а после закрытия прокрутка возвращается.
  const { env, nodes } = createModalEnv({ pageYOffset: 1200 });
  const book = DATA.books[0];
  const trigger = makeElement({ dataset: { openBook: book.id } });
  trigger.closest = (sel) => (sel === '[data-open-book]' ? trigger : null);

  env.click(trigger);
  assert.ok(env.document.body.classList.contains('is-locked'), 'прокрутка не заблокирована');
  assert.strictEqual(env.document.body.style.top, '-1200px', 'body не зафиксирован на месте прокрутки');

  const closer = makeElement();
  closer.closest = (sel) => (sel === '[data-close-modal]' ? closer : null);
  env.click(closer);
  assert.ok(!env.document.body.classList.contains('is-locked'), 'прокрутка осталась заблокированной');
  assert.strictEqual(env.document.body.style.top, '', 'у body остался сдвиг top');
  assert.strictEqual(env.window.pageYOffset, 1200, 'прокрутка не вернулась на место');
});

test('карточка книги: ISBN вместо инвентарного номера', () => {
  const { env, nodes } = createModalEnv();
  const book = DATA.books[0];
  const trigger = makeElement({ dataset: { openBook: book.id } });
  trigger.closest = (sel) => (sel === '[data-open-book]' ? trigger : null);

  env.click(trigger);

  const content = nodes['[data-modal-content]'][0].innerHTML;
  assert.ok(content.includes('ISBN'), 'в карточке нет строки ISBN');
  assert.ok(content.includes(book.isbn), 'в карточке нет номера ISBN');
  assert.ok(!content.includes('Инвентарный номер'), 'в карточке остался инвентарный номер');
});

test('карточка книги: без ISBN строка не показывается', () => {
  const { env, nodes } = createModalEnv();
  const book = DATA.books.find((item) => !item.isbn);
  const trigger = makeElement({ dataset: { openBook: book.id } });
  trigger.closest = (sel) => (sel === '[data-open-book]' ? trigger : null);

  env.click(trigger);

  const content = nodes['[data-modal-content]'][0].innerHTML;
  assert.ok(!content.includes('ISBN'), 'строка ISBN без номера');
});

test('карточка книги: неизвестный id не открывает окно и не роняет скрипт', () => {
  const { env, nodes } = createModalEnv();
  const trigger = makeElement({ dataset: { openBook: 'нет-такой-книги' } });
  trigger.closest = (sel) => (sel === '[data-open-book]' ? trigger : null);

  env.click(trigger);

  assert.ok(!nodes['[data-modal]'][0].classList.contains('is-open'), 'окно открылось без книги');
  assert.strictEqual(nodes['[data-modal-content]'][0].innerHTML, '', 'в окно попала пустая карточка');
});

