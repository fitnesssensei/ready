// ОТКЛЮЧЕНО 2026-12-22: тур по меню (подсказки) убран, тесты закомментированы.
// Чтобы вернуть — раскомментируйте файл и код с пометкой «ОТКЛЮЧЕНО 2026-12-22» в shop.js.
//
// /* ============================================================
//    Автотесты подсказок при первом входе: node --test tests/
//    Подсказки — облачко, привязанное к месту страницы: подсветка обводит
//    элемент, облачко встаёт рядом, стрелка смотрит на элемент.
//    Проверяем assets/js/shop.js: показ только при первом входе, листание
//    шагов с переездом облачка, закрытие («Понятно», «Пропустить»,
//    затемнение, Escape), флаг в localStorage и цели шагов единой версии.
//    DOM заменён минимальным стабом (tests/helpers/dom.js).
//    ============================================================ */
//
// const { test } = require('node:test');
// const assert = require('node:assert');
//
// const { createSandbox, makeElement } = require('./helpers/dom');
//
// const HINTS_KEY = 'gory-knig:hints:v1';
//
// // Прямоугольник цели: столько вернёт getBoundingClientRect в тестах
// function box(top, left, width, height) {
//   return { top, left, width, height, bottom: top + height, right: left + width };
// }
//
// // Элемент страницы, у которого можно измерить положение и ширину
// function target(rectValue) {
//   const el = makeElement();
//   el.getBoundingClientRect = () => rectValue;
//   el.offsetWidth = rectValue.width;
//   return el;
// }
//
// // Окружение с подсказками. Внутренние элементы отдаём через query стаба,
// // цели шагов — через nodes: в реальной странице они лежат в разметке.
// function createHintsEnv(options = {}) {
//   const counter = makeElement();
//   const title = makeElement();
//   const text = makeElement();
//   const dots = makeElement();
//   const next = makeElement();
//   const spot = makeElement();
//   const bubble = makeElement();
//   const arrow = makeElement();
//
//   // Размеры облачка: 300×120, как у карточки подсказки в CSS
//   bubble.offsetWidth = 300;
//   bubble.offsetHeight = 120;
//
//   const hints = makeElement({
//     attrs: { 'aria-hidden': 'true' },
//     query: {
//       '[data-hints-counter]': counter,
//       '[data-hints-title]': title,
//       '[data-hints-text]': text,
//       '[data-hints-dots]': dots,
//       '[data-hints-next]': next,
//       '[data-hints-spot]': spot,
//       '[data-hints-bubble]': bubble,
//       '[data-hints-arrow]': arrow,
//     },
//   });
//
//   const nodes = {
//     '[data-hints]': [hints],
//     '[data-hints-bubble]': [bubble],
//     '[data-catalog]': [makeElement()],
//     '[data-count]': [makeElement()],
//     '[data-cart-count]': [makeElement()],
//     '[data-fav-count]': [makeElement()],
//     '[data-cart-body]': [makeElement()],
//     '[data-cart-foot]': [makeElement()],
//     '[data-fav-body]': [makeElement()],
//     '[data-fav-foot]': [makeElement()],
//     ...(options.nodes || {}),
//   };
//
//   const env = createSandbox({
//     nodes,
//     storage: options.storage || {},
//     // Адрес страницы передаём для проверки параметра ?hints=1
//     innerWidth: options.innerWidth,
//     innerHeight: options.innerHeight,
//     search: options.search,
//   });
//   return { env, hints, counter, title, text, dots, next, spot, bubble, arrow };
// }
//
// // Окружение витрины: панель меню из бургера есть в разметке единой страницы
// function createMobileEnv() {
//   return createHintsEnv({
//     nodes: {
//       '[data-panel="menu"]': [makeElement()],
//       // Кнопка-бургер в шапке — первый шаг экскурсии
//       '[data-open-panel="menu"]': [target(box(70, 330, 46, 46))],
//       '.book-card': [target(box(200, 16, 160, 240))],
//       '[data-search]': [target(box(60, 8, 374, 44))],
//       '[data-filter-button]': [target(box(500, 240, 120, 40))],
//       '.tabbar': [target(box(760, 0, 390, 84))],
//     },
//   });
// }
//
// // Кнопка окна подсказок: обработчик в shop.js ищет ближайший элемент
// // по своему data-атрибуту, остальные селекторы возвращают null
// function hintsButton(selector) {
//   const button = makeElement();
//   button.closest = (sel) => (sel === selector ? button : null);
//   return button;
// }
//
// function clickNext(env, times) {
//   const nextBtn = hintsButton('[data-hints-next]');
//   for (let i = 0; i < times; i += 1) env.click(nextBtn);
// }
//
// test('подсказки: при первом входе облачко выходит из кнопки-бургера', () => {
//   const { env, hints, counter, title, text, dots, next } = createMobileEnv();
//
//   assert.ok(hints.classList.contains('is-open'), 'подсказки не открылись');
//   assert.strictEqual(hints.attrs['aria-hidden'], 'false', 'подсказки скрыты от скринридера');
//   assert.strictEqual(counter.textContent, 'Шаг 1 из 5', 'неверный счётчик шага');
//   assert.strictEqual(title.textContent, 'Меню разделов', 'неверный заголовок шага');
//   assert.ok(text.textContent.includes('бургер'), 'нет текста про кнопку-бургер');
//   assert.strictEqual(next.textContent, 'Дальше', 'подпись кнопки на первом шаге');
//   assert.ok(env.document.body.classList.contains('is-locked'), 'прокрутка не заблокирована');
//
//   // Точки-индикаторы: по одной на шаг, активна первая
//   assert.strictEqual((dots.innerHTML.match(/hints__dot/g) || []).length, 5, 'точек должно быть пять');
//   assert.ok(dots.innerHTML.includes('hints__dot is-active'), 'первая точка не активна');
// });
//
// test('подсказки: подсветка обводит бургер, облачко встаёт под ним', () => {
//   const { spot, bubble, arrow } = createMobileEnv();
//
//   // Бургер 46×46 на (330, 70): рамка на 6px больше
//   assert.match(spot.attrs.style, /display: block/, 'подсветка скрыта');
//   assert.match(spot.attrs.style, /top: 64px/, 'неверная верхняя граница подсветки');
//   assert.match(spot.attrs.style, /left: 324px/, 'неверная левая граница подсветки');
//   assert.match(spot.attrs.style, /width: 58px/, 'неверная ширина подсветки');
//   assert.match(spot.attrs.style, /height: 58px/, 'неверная высота подсветки');
//
//   // Облачко под бургером: низ 116 + зазор 12
//   assert.match(bubble.attrs.style, /top: 128px/, 'облачко встало не под бургером');
//   // По центру бургера: 353 - 150 = 203
//   assert.match(bubble.attrs.style, /left: 203px/, 'облачко не по центру бургера');
//
//   // Стрелка смотрит вверх, на бургер, и стоит под его центром
//   assert.ok(arrow.classList.contains('is-top'), 'стрелка не смотрит на бургер');
//   assert.match(arrow.attrs.style, /left: 150px/, 'стрелка не под центром бургера');
// });
//
// test('подсказки: адрес ?hints=1 показывает их даже после закрытия', () => {
//   // Владельцу нужно перепроверить подсказки: флаг в localStorage обходится
//   // параметром в адресе, иначе второй раз их уже не увидеть
//   const { hints } = createHintsEnv({
//     storage: { [HINTS_KEY]: '1' },
//     search: '?hints=1',
//     nodes: { '[data-panel="menu"]': [makeElement()] },
//   });
//
//   assert.ok(hints.classList.contains('is-open'), 'параметр ?hints=1 не показал подсказки');
//   assert.strictEqual(hints.attrs['aria-hidden'], 'false');
// });
//
// test('подсказки: переход со страницы книги (?book=<id>) облачко не показывает', () => {
//   // Человек пришёл по прямой ссылке на книгу — поверх её карточки облачко
//   // подсказок не нужно (без ?book=<id> они на первом входе открываются)
//   const { hints } = createHintsEnv({ search: '?book=101' });
//
//   assert.ok(!hints.classList.contains('is-open'), 'подсказки открылись поверх карточки книги');
// });
//
// test('подсказки: ?hints=1&book=<id> показывает облачко по-прежнему', () => {
//   // Ручной показ ?hints=1 важнее ссылки на книгу: владельцу нужно проверить
//   const { hints } = createHintsEnv({ search: '?hints=1&book=101' });
//
//   assert.ok(hints.classList.contains('is-open'), 'ручной показ ?hints=1 перестал работать');
// });
//
// test('подсказки: при повторном входе окно не показывается', () => {
//   // Флаг уже стоит — значит подсказки видели в прошлый раз
//   const { env, hints } = createHintsEnv({ storage: { [HINTS_KEY]: '1' } });
//
//   assert.ok(!hints.classList.contains('is-open'), 'окно открылось повторно');
//   assert.strictEqual(hints.attrs['aria-hidden'], 'true', 'окно не скрыто от скринридера');
//   assert.ok(!env.document.body.classList.contains('is-locked'), 'прокрутка заблокирована зря');
// });
//
// test('подсказки: «Дальше» переводит облачко к следующему месту', () => {
//   const { env, counter, title, next, spot } = createMobileEnv();
//
//   clickNext(env, 1);
//   assert.strictEqual(counter.textContent, 'Шаг 2 из 5', 'шаг не переключился');
//   assert.strictEqual(title.textContent, 'Поиск', 'неверный заголовок второго шага');
//   // Подсветка переехала на строку поиска: 60 - 6 = 54
//   assert.match(spot.attrs.style, /top: 54px/, 'подсветка осталась на прежнем месте');
//
//   clickNext(env, 1);
//   assert.strictEqual(title.textContent, 'Фильтры');
//   // Кнопка «Фильтры»: 500 - 6 = 494
//   assert.match(spot.attrs.style, /top: 494px/, 'подсветка не на кнопке фильтров');
//
//   clickNext(env, 1);
//   assert.strictEqual(title.textContent, 'Карточка книги');
//   // Карточка: 200 - 6 = 194
//   assert.match(spot.attrs.style, /top: 194px/, 'подсветка не на карточке книги');
//
//   clickNext(env, 1);
//   assert.strictEqual(counter.textContent, 'Шаг 5 из 5', 'не дошли до последнего шага');
//   assert.strictEqual(title.textContent, 'Избранное и корзина', 'неверный заголовок последнего шага');
//   assert.strictEqual(next.textContent, 'Понятно', 'на последнем шаге кнопка должна звать закрыть окно');
//   // Нижнее меню: 760 - 6 = 754
//   assert.match(spot.attrs.style, /top: 754px/, 'подсветка не переехала к нижнему меню');
// });
//
// test('подсказки: в единой версии пять шагов', () => {
//   // Разметка одна (адаптивная, на основе мобильной): бургер — отдельный шаг
//   const env = createMobileEnv();
//   clickNext(env.env, 4);
//   assert.strictEqual(env.counter.textContent, 'Шаг 5 из 5', 'должно быть пять шагов');
//   assert.strictEqual(env.next.textContent, 'Понятно', 'последний шаг единой версии');
// });
//
// test('подсказки: «Понятно» на последнем шаге закрывает окно и запоминает показ', () => {
//   const { env, hints } = createHintsEnv();
//
//   clickNext(env, 5);
//
//   assert.ok(!hints.classList.contains('is-open'), 'окно не закрылось');
//   assert.strictEqual(hints.attrs['aria-hidden'], 'true');
//   assert.strictEqual(env.storage.get(HINTS_KEY), '1', 'флаг показа не записан');
//   assert.ok(!env.document.body.classList.contains('is-locked'), 'прокрутка осталась заблокированной');
// });
//
// test('подсказки: «Пропустить» закрывает окно и запоминает показ', () => {
//   const { env, hints } = createHintsEnv();
//
//   env.click(hintsButton('[data-hints-skip]'));
//
//   assert.ok(!hints.classList.contains('is-open'), 'окно не закрылось');
//   assert.strictEqual(env.storage.get(HINTS_KEY), '1', 'флаг показа не записан');
// });
//
// test('подсказки: клик по затемнению закрывает окно', () => {
//   const { env, hints } = createHintsEnv();
//
//   env.click(hintsButton('[data-close-hints]'));
//
//   assert.ok(!hints.classList.contains('is-open'), 'окно не закрылось');
//   assert.strictEqual(env.storage.get(HINTS_KEY), '1', 'флаг показа не записан');
// });
//
// test('подсказки: Escape закрывает окно', () => {
//   const { env, hints } = createHintsEnv();
//
//   env.keydown('Escape');
//
//   assert.ok(!hints.classList.contains('is-open'), 'Escape не закрыл окно');
//   assert.strictEqual(hints.attrs['aria-hidden'], 'true');
// });
//
// test('подсказки: у высокой карточки облачко встаёт над ней', () => {
//   // Телефон 390×844, карточка 600px: под ней места нет (844-860-12 < 0),
//   // над ней есть — облачко идёт наверх и стрелка смотрит вниз
//   const { env, spot, bubble, arrow } = createHintsEnv({
//     innerWidth: 390,
//     innerHeight: 844,
//     nodes: {
//       '[data-panel="menu"]': [makeElement()],
//       '.book-card': [target(box(260, 16, 160, 600))],
//     },
//   });
//
//   // Карточка — четвёртый шаг мобильной версии (до неё бургер, поиск, фильтры)
//   clickNext(env, 3);
//
//   // Подсветка на карточке: top 260-6, высота 600+12
//   assert.match(spot.attrs.style, /top: 254px/, 'подсветка не на карточке');
//   assert.match(spot.attrs.style, /height: 612px/, 'неверная высота подсветки');
//   // Над целью: 260 - 12(зазор) - 120(высота облачка) = 128
//   assert.match(bubble.attrs.style, /top: 128px/, 'облачко не встало над карточкой');
//   assert.ok(arrow.classList.contains('is-bottom'), 'стрелка не смотрит вниз, на карточку');
// });
//
// test('подсказки: если места нет ни сверху, ни снизу — облачко прижимается к краю', () => {
//   // Экран 400px, цель 60..360: сверху 48px, снизу 28px — не влезает никуда.
//   // Облачко всё равно должно остаться в кадре, иначе кнопки не нажать.
//   const { env, bubble } = createHintsEnv({
//     innerWidth: 390,
//     innerHeight: 400,
//     nodes: {
//       '[data-panel="menu"]': [makeElement()],
//       '.book-card': [target(box(60, 16, 160, 300))],
//     },
//   });
//
//   // До карточки три шага: бургер, поиск, фильтры
//   clickNext(env, 3);
//
//   // top = 60 - 12 - 120 = -72 → прижат к отступу 12px
//   assert.match(bubble.attrs.style, /top: 12px/, 'облачко уехало за верхний край');
//   // left = центр 96 - 150 = -54 → тоже прижат к 12px
//   assert.match(bubble.attrs.style, /left: 12px/, 'облачко уехало за левый край');
// });
//
// test('подсказки: при закрытии снимается обработчик ресайза', () => {
//   // Обработчик подписывается при открытии окна и пересчитывает посадку,
//   // пока окно открыто. После закрытия он не нужен и не должен висеть.
//   const { env } = createMobileEnv();
//   assert.strictEqual(env.windowListeners('resize').length, 1, 'обработчик ресайза не подписан');
//
//   // Пять шагов: пятое нажатие — «Понятно», окно закрывается
//   clickNext(env, 5);
//   assert.strictEqual(env.windowListeners('resize').length, 0, 'обработчик ресайза остался после закрытия');
// });
//
// test('подсказки: если цели шага нет на странице, стрелка не висит в пустоте', () => {
//   // Первый шаг привязан к кнопке-бургеру, а её в этом окружении нет.
//   // Подсветка и стрелка должны исчезнуть, а не остаться от прошлого шага.
//   const { env, hints, spot, arrow, bubble } = createHintsEnv({
//     innerWidth: 1280,
//     innerHeight: 800,
//     nodes: { '[data-search]': [target(box(60, 700, 200, 44))] },
//   });
//
//   assert.ok(hints.classList.contains('is-open'), 'подсказки не открылись');
//   assert.match(spot.attrs.style, /display: none/, 'подсветка осталась без цели');
//   assert.match(arrow.attrs.style, /display: none/, 'стрелка висит без цели');
//   assert.ok(!arrow.classList.contains('is-top') && !arrow.classList.contains('is-bottom'),
//     'у стрелки остался класс от прошлого шага');
//   assert.match(bubble.attrs.style, /top: 24px/, 'облачко не поднялось наверх');
//
//   // Следующий шаг (поиск) — цель есть: стрелка возвращается
//   clickNext(env, 1);
//   assert.match(arrow.attrs.style, /display: block/, 'стрелка не показана на шаге с целью');
//   assert.doesNotMatch(arrow.attrs.style, /display: none/, 'стрелка осталась скрытой');
// });
//