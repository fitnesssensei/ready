/* ============================================================
   Автотесты фото книг и карусели: node --test
   Проверяют, что assets/js/shop.js выводит ВСЕ фото книги (book.photos)
   каруселью в карточке каталога и в модальном окне, а без фото —
   типографскую обложку. DOM заменён минимальным стабом (tests/helpers/dom.js).
   ============================================================ */

const { test } = require('node:test');
const assert = require('node:assert');

const { makeElement, createSandbox } = require('./helpers/dom');

// Ключи localStorage корзины и избранного — как в assets/js/shop.js
const CART_KEY = 'gory-knig:cart:v1';
const FAVS_KEY = 'gory-knig:favs:v1';

const CLOUD = 'https://storage.yandexcloud.net/magaz-prod-2026/book_photos/id-729901/';
const PHOTOS = [CLOUD + 'a.jpg', CLOUD + 'b.jpg', CLOUD + 'c.jpg'];
const THUMBS = [CLOUD + 'thumbs/a.webp', CLOUD + 'thumbs/b.webp', CLOUD + 'thumbs/c.webp'];

// Лот в формате адаптера assets/js/api.js (mapBook).
function makeBook(overrides = {}) {
  return Object.assign({
    id: '729901',
    title: '10 шагов к 100%-й женственности',
    author: 'Галина Лифшиц',
    year: 2010,
    publisher: 'Центрполиграф',
    place: 'Москва',
    pages: 320,
    binding: 'Твёрдый переплёт',
    condition: 'Отличное',
    category: 'Классика',
    genreCode: 'prose',
    tag: '',
    price: 48900,
    oldPrice: 0,
    popularity: 0,
    desc: 'Описание книги',
    photo: '',
    photos: [],
    thumbs: [],
    rare: false,
    cover: { bg: '#3B2F55', fg: '#EDE4F7', accent: '#B79BD8', pattern: 'frame', mark: '2010' },
  }, overrides);
}

function createCatalogEnv(books, extraNodes = {}, storage = {}) {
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
  return createSandbox({ nodes, catalogBooks: books, storage });
}

const catalogHtml = (env) => env.nodes['[data-catalog]'][0].innerHTML;
const count = (html, needle) => html.split(needle).length - 1;

// Кусок разметки одного слайда карусели (от его data-carousel-slide до следующего)
function slidePart(html, index) {
  const start = html.indexOf('data-carousel-slide="' + index + '"');
  if (start === -1) return '';
  const next = html.indexOf('data-carousel-slide="', start + 1);
  return html.slice(start, next === -1 ? html.length : next);
}

const hasSrc = (part) => /(^|\s)src="/.test(part);
const escapeRegExp = (text) => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

test('карусель в карточке: все фото, стрелки и точки по числу снимков', () => {
  const html = catalogHtml(createCatalogEnv([makeBook({ photos: PHOTOS })]));

  assert.strictEqual(count(html, 'data-carousel-slide'), 3, 'не все слайды в карусели');
  assert.strictEqual(count(html, 'class="book-photo"'), 3, 'не все снимки отрисованы');
  // Ленивая карусель: сразу грузятся активный снимок и соседний, третий ждёт data-src
  assert.ok(slidePart(html, 0).includes('src="' + PHOTOS[0] + '"'), 'нет первого снимка');
  assert.ok(slidePart(html, 1).includes('src="' + PHOTOS[1] + '"'), 'нет соседнего снимка');
  const third = slidePart(html, 2);
  assert.ok(third.includes('data-src="' + PHOTOS[2] + '"'), 'у третьего слайда нет data-src');
  assert.ok(!hasSrc(third), 'у неактивного слайда не должно быть src');
  assert.strictEqual(count(html, 'data-carousel-dot="'), 3, 'точек должно быть по числу фото');
  assert.ok(html.includes('data-carousel-prev'), 'нет стрелки «назад»');
  assert.ok(html.includes('data-carousel-next'), 'нет стрелки «вперёд»');
  assert.ok(html.includes('data-carousel-count="3"'), 'не указано число снимков');
  assert.ok(!html.includes('class="cover'), 'при фото не должно быть обложки');
});

test('одно фото: слайд один, стрелок и точек нет', () => {
  const html = catalogHtml(createCatalogEnv([makeBook({ photos: [PHOTOS[0]] })]));

  assert.strictEqual(count(html, 'data-carousel-slide'), 1);
  assert.ok(html.includes('class="book-photo"'));
  assert.ok(!html.includes('data-carousel-prev'), 'стрелки не нужны для одного фото');
  assert.ok(!html.includes('data-carousel-dot'), 'точки не нужны для одного фото');
});

test('карточка без фото: обложка остаётся, картинки нет', () => {
  const html = catalogHtml(createCatalogEnv([makeBook()]));

  assert.ok(html.includes('class="cover'), 'нет типографской обложки');
  assert.ok(!html.includes('<img'), 'появилась картинка без фото');
  assert.ok(!html.includes('data-carousel'), 'карусель без фото не нужна');
});

test('опасные схемы отбрасываются: остаётся обложка', () => {
  const html = catalogHtml(createCatalogEnv([
    makeBook({ photos: ['javascript:alert(1)', 'data:image/png;base64,AAAA'], photo: 'javascript:alert(1)' }),
  ]));

  assert.ok(!html.includes('javascript:'), 'опасный src попал в разметку');
  assert.ok(!html.includes('data:image'), 'data:-ссылка попала в разметку');
  assert.ok(html.includes('class="cover'), 'нет фолбэка на обложку');
});

test('локальный путь /media/... тоже выводится как фото', () => {
  const html = catalogHtml(createCatalogEnv([makeBook({ photos: ['/media/book_photos/local.jpg'] })]));

  assert.ok(html.includes('src="/media/book_photos/local.jpg"'), 'локальный путь потерялся');
});

test('одиночное поле photo работает, если списка photos нет', () => {
  const html = catalogHtml(createCatalogEnv([makeBook({ photo: PHOTOS[0], photos: [] })]));

  assert.ok(html.includes('src="' + PHOTOS[0] + '"'), 'фото из photo не попало в карусель');
});

test('модальное окно книги: карусель всех фото с центровкой', () => {
  const book = makeBook({ photos: PHOTOS });
  const nodes = {
    '[data-modal]': [makeElement({ query: { '.modal__close': makeElement() } })],
    '[data-modal-content]': [makeElement()],
  };
  const env = createCatalogEnv([book], nodes);
  const trigger = makeElement({ dataset: { openBook: book.id } });
  trigger.closest = (sel) => (sel === '[data-open-book]' ? trigger : null);

  env.click(trigger);

  const content = nodes['[data-modal-content]'][0].innerHTML;
  assert.strictEqual(count(content, 'class="book-photo"'), 3, 'в окне не все фото');
  assert.ok(content.includes('book-carousel--detail'), 'в окне нет карусели детальной страницы');
  assert.ok(content.includes('data-carousel-count="3"'), 'в окне не указано число снимков');
  assert.ok(
    content.includes('alt="Фото 2 из 3: «' + book.title + '»"'),
    'подпись снимка не по порядку',
  );
});

// Открывает окно книги с переданным лотом и возвращает разметку окна
function modalHtml(book) {
  const nodes = {
    '[data-modal]': [makeElement({ query: { '.modal__close': makeElement() } })],
    '[data-modal-content]': [makeElement()],
  };
  const env = createCatalogEnv([book], nodes);
  const trigger = makeElement({ dataset: { openBook: book.id } });
  trigger.closest = (sel) => (sel === '[data-open-book]' ? trigger : null);
  env.click(trigger);
  return nodes['[data-modal-content]'][0].innerHTML;
}

test('карточка с превью: сначала thumbs, оригинал лежит в data-full', () => {
  const html = catalogHtml(createCatalogEnv([makeBook({ photos: PHOTOS, thumbs: THUMBS })]));

  const first = slidePart(html, 0);
  assert.ok(first.includes('src="' + THUMBS[0] + '"'), 'первый слайд не из превью');
  assert.ok(first.includes('data-full="' + PHOTOS[0] + '"'), 'нет ссылки на оригинал');
  assert.ok(slidePart(html, 1).includes('src="' + THUMBS[1] + '"'), 'соседний слайд не из превью');

  const third = slidePart(html, 2);
  assert.ok(third.includes('data-src="' + THUMBS[2] + '"'), 'третий слайд не ждёт в data-src');
  assert.ok(third.includes('data-full="' + PHOTOS[2] + '"'), 'у третьего слайда нет оригинала');
  assert.ok(!hasSrc(third), 'у неактивного слайда не должно быть src');
  PHOTOS.forEach((src) => {
    assert.ok(
      !new RegExp('(^|\\s)src="' + escapeRegExp(src) + '"').test(html),
      'оригинал не должен грузиться сразу: ' + src,
    );
  });
});

test('без превью (thumbs пусто) карточка берёт оригиналы', () => {
  const html = catalogHtml(createCatalogEnv([makeBook({ photos: PHOTOS })]));

  const first = slidePart(html, 0);
  assert.ok(first.includes('src="' + PHOTOS[0] + '"'), 'первый слайд не из оригинала');
  assert.ok(!first.includes('data-full='), 'data-full не нужен, если превью нет');
});

test('опасные схемы в thumbs отбрасываются — остаётся оригинал', () => {
  const html = catalogHtml(createCatalogEnv([
    makeBook({ photos: PHOTOS, thumbs: ['javascript:alert(1)', 'data:image/png;base64,AAAA', THUMBS[2]] }),
  ]));

  assert.ok(!html.includes('javascript:'), 'опасный src попал в разметку');
  assert.ok(!html.includes('data:image'), 'data:-ссылка попала в разметку');
  assert.ok(slidePart(html, 0).includes('src="' + PHOTOS[0] + '"'), 'без годного превью нужен оригинал');
  assert.ok(slidePart(html, 2).includes('data-src="' + THUMBS[2] + '"'), 'годное превью потерялось');
});

test('окно книги показывает полные фото, а не превью', () => {
  const html = modalHtml(makeBook({ photos: PHOTOS, thumbs: THUMBS }));

  assert.ok(slidePart(html, 0).includes('src="' + PHOTOS[0] + '"'), 'в окне первое фото не оригинал');
  assert.ok(slidePart(html, 1).includes('src="' + PHOTOS[1] + '"'), 'в окне соседнее фото не оригинал');
  const third = slidePart(html, 2);
  assert.ok(third.includes('data-src="' + PHOTOS[2] + '"'), 'в окне третий слайд не ждёт data-src');
  assert.ok(!hasSrc(third), 'в окне у неактивного слайда не должно быть src');
  assert.ok(!html.includes('thumbs/'), 'превью попало в окно книги');
});

// Мини-карусель: track со слайдами и картинками, как её видит shop.js после
// отрисовки разметки. Возвращает элементы для кликов и проверок.
function makeCarouselDom(srcs, eager = 2, dotIndex = 2) {
  const imgs = srcs.map((src, index) => makeElement({
    attrs: index < eager
      ? { class: 'book-photo', src }
      : { class: 'book-photo', 'data-src': src },
  }));
  const slides = imgs.map((img) => makeElement({ query: { 'img.book-photo': img } }));
  const dots = srcs.map((src, i) => makeElement({ dataset: { carouselDot: String(i) } }));
  const track = makeElement();
  track.clientWidth = 300;
  track.scrollLeft = 0;
  track.getAttribute = (name) => (name === 'data-carousel-track' ? '' : null);
  track.scrollTo = function (opts) { this.scrollLeft = opts.left; };
  track.closest = (sel) => (sel === '[data-carousel]' ? carousel : null);
  track.querySelectorAll = (sel) => (sel === '[data-carousel-slide]' ? slides : []);

  const carousel = makeElement({
    dataset: { carouselCount: String(srcs.length) },
    query: { '[data-carousel-track]': track },
  });
  carousel.querySelectorAll = (sel) => (sel === '[data-carousel-dot]' ? dots : []);

  const next = makeElement();
  next.closest = (sel) => (sel === '[data-carousel-next]' ? next
    : (sel === '[data-carousel]' ? carousel : null));

  const dot = makeElement({ dataset: { carouselDot: String(dotIndex) } });
  dot.closest = (sel) => (sel === '[data-carousel-dot]' ? dot
    : (sel === '[data-carousel]' ? carousel : null));

  const sandbox = createCatalogEnv([]);
  return { sandbox, imgs, track, next, dot };
}

test('ленивая карусель: при листании стрелкой появляется src у соседа', () => {
  // Как после отрисовки: активный снимок (0) и соседний (1) уже грузятся
  const { sandbox, imgs, next } = makeCarouselDom(THUMBS, 2);

  assert.strictEqual(imgs[1].getAttribute('src'), THUMBS[1], 'соседний слайд не грузится сразу');
  assert.strictEqual(imgs[2].getAttribute('src'), null, 'до листания у третьего слайда есть src');

  sandbox.click(next);

  assert.strictEqual(imgs[2].getAttribute('src'), THUMBS[2], 'соседний слайд не загрузился');
});

test('ленивая карусель: точка открывает выбранный слайд и соседей', () => {
  const { sandbox, imgs, dot } = makeCarouselDom(THUMBS, 0);

  sandbox.click(dot);

  assert.strictEqual(imgs[0].getAttribute('src'), null, 'дальний слайд не должен грузиться');
  assert.strictEqual(imgs[1].getAttribute('src'), THUMBS[1], 'сосед слева не загрузился');
  assert.strictEqual(imgs[2].getAttribute('src'), THUMBS[2], 'выбранный слайд не загрузился');
});

test('ошибка загрузки превью: подмена на полный оригинал', () => {
  const env = createCatalogEnv([]);
  const img = makeElement({
    attrs: { class: 'book-photo', src: THUMBS[0], 'data-full': PHOTOS[0] },
    classes: ['book-photo'],
  });

  env.error(img);
  assert.strictEqual(img.getAttribute('src'), PHOTOS[0], 'оригинал не подставился');
  assert.strictEqual(img.getAttribute('data-full-failed'), '1', 'нет метки об уже выполненной подмене');

  // Повторная ошибка уже оригинала ничего не ломает
  env.error(img);
  assert.strictEqual(img.getAttribute('src'), PHOTOS[0], 'повторная ошибка сломала src');
});

test('scroll и error слушаются в фазе перехвата: иначе в браузере не сработают', () => {
  const env = createCatalogEnv([]);

  assert.deepStrictEqual(env.captures('scroll'), [true], 'scroll слушается без capture');
  assert.deepStrictEqual(env.captures('error'), [true], 'error слушается без capture');
});

test('ленивая карусель: при скролле ленты грузятся активный слайд и соседи', () => {
  const FOUR = THUMBS.concat([CLOUD + 'thumbs/d.webp']);
  const { sandbox, imgs, track } = makeCarouselDom(FOUR, 2);

  track.scrollLeft = 600;   // свайп на третий снимок (index 2)
  sandbox.scroll(track);

  assert.strictEqual(imgs[0].getAttribute('src'), FOUR[0], 'первый слайд потерялся');
  assert.strictEqual(imgs[2].getAttribute('src'), FOUR[2], 'активный слайд не загрузился');
  assert.strictEqual(imgs[3].getAttribute('src'), FOUR[3], 'сосед справа не загрузился');
});

test('у ленивого слайда alt пустой, подпись возвращается при подгрузке', () => {
  const html = catalogHtml(createCatalogEnv([makeBook({ photos: PHOTOS })]));
  const third = slidePart(html, 2);

  assert.ok(third.includes('alt=""'), 'у ленивого слайда должен быть пустой alt');
  assert.ok(third.includes('data-alt="Фото 3 из 3'), 'подпись не сохранена в data-alt');

  const { sandbox, imgs, track } = makeCarouselDom(THUMBS, 2);
  imgs[2].setAttribute('data-alt', 'Фото 3 из 3: «Книга»');
  track.scrollLeft = 600;
  sandbox.scroll(track);
  assert.strictEqual(imgs[2].getAttribute('alt'), 'Фото 3 из 3: «Книга»', 'alt не вернулся при подгрузке');
});

test('бракованный снимок в photos пропускается вместе со своим превью', () => {
  const html = catalogHtml(createCatalogEnv([
    makeBook({ photos: ['javascript:alert(1)', PHOTOS[1]], thumbs: [THUMBS[0], THUMBS[1]] }),
  ]));

  assert.ok(!html.includes('javascript:'), 'опасный src попал в разметку');
  assert.ok(!html.includes(THUMBS[0]), 'превью выброшенного снимка показано под чужим фото');
  const first = slidePart(html, 0);
  assert.ok(first.includes('src="' + THUMBS[1] + '"'), 'превью годного снимка потерялось');
  assert.ok(first.includes('data-full="' + PHOTOS[1] + '"'), 'оригинал годного снимка потерялся');
});

test('короткий список thumbs: хвост карусели берёт оригиналы', () => {
  const html = catalogHtml(createCatalogEnv([
    makeBook({ photos: PHOTOS, thumbs: [THUMBS[0]] }),
  ]));

  assert.ok(slidePart(html, 0).includes('src="' + THUMBS[0] + '"'), 'первое превью потерялось');
  assert.ok(slidePart(html, 1).includes('src="' + PHOTOS[1] + '"'), 'второй слайд не из оригинала');
  assert.ok(slidePart(html, 2).includes('data-src="' + PHOTOS[2] + '"'), 'третий слайд потерялся');
});

test('ошибка картинки без оригинала или не фото — ничего не меняется', () => {
  const env = createCatalogEnv([]);
  const noFull = makeElement({ attrs: { class: 'book-photo', src: THUMBS[0] }, classes: ['book-photo'] });
  env.error(noFull);
  assert.strictEqual(noFull.getAttribute('src'), THUMBS[0], 'src изменился без data-full');

  const logo = makeElement({ attrs: { class: 'logo', src: 'a.png', 'data-full': 'b.png' }, classes: ['logo'] });
  env.error(logo);
  assert.strictEqual(logo.getAttribute('src'), 'a.png', 'чужая картинка переписана');

  // Класс с похожим именем не считается фото книги
  const similar = makeElement({
    attrs: { class: 'book-photo-wrap', src: 'a.png', 'data-full': 'b.png' },
    classes: ['book-photo-wrap'],
  });
  env.error(similar);
  assert.strictEqual(similar.getAttribute('src'), 'a.png', 'похожий класс переписан');
});

test('ошибка фото без classList: класс читается из атрибута', () => {
  const env = createCatalogEnv([]);
  const img = makeElement({
    attrs: { class: 'book-photo book-photo--big', src: THUMBS[0], 'data-full': PHOTOS[0] },
  });
  delete img.classList;

  env.error(img);
  assert.strictEqual(img.getAttribute('src'), PHOTOS[0], 'фолбэк по атрибуту class не сработал');
});

test('корзина: превью книги — миниатюра фото, оригинал лежит в data-full', () => {
  // В корзине раньше выводилась только типографская обложка (а CSS скрывал
  // её содержимое), поэтому фотография книги не была видна
  const book = makeBook({ photos: PHOTOS, thumbs: THUMBS });
  const env = createCatalogEnv([book], {}, { [CART_KEY]: JSON.stringify([book.id]) });
  const body = env.nodes['[data-cart-body]'][0].innerHTML;

  assert.ok(body.includes('src="' + THUMBS[0] + '"'), 'в корзине не показано превью фото');
  assert.ok(body.includes('class="book-photo"'), 'нет класса для фолбэка onPhotoError');
  assert.ok(body.includes('data-full="' + PHOTOS[0] + '"'), 'нет ссылки на оригинал для фолбэка');
  assert.ok(!body.includes('class="cover'), 'в корзине осталась типографская обложка');
});

test('избранное: превью книги тоже миниатюра фото', () => {
  // Панель избранного использует тот же шаблон, что и корзина
  const book = makeBook({ photos: PHOTOS, thumbs: THUMBS });
  const env = createCatalogEnv([book], {}, { [FAVS_KEY]: JSON.stringify([book.id]) });
  const body = env.nodes['[data-fav-body]'][0].innerHTML;

  assert.ok(body.includes('src="' + THUMBS[0] + '"'), 'в избранном не показано превью фото');
  assert.ok(!body.includes('class="cover'), 'в избранном осталась типографская обложка');
});

test('корзина без фото: остаётся типографская обложка', () => {
  const book = makeBook();
  const env = createCatalogEnv([book], {}, { [CART_KEY]: JSON.stringify([book.id]) });
  const body = env.nodes['[data-cart-body]'][0].innerHTML;

  assert.ok(body.includes('class="cover'), 'нет запасной обложки без фото');
  // В обложке-заглушке должно быть название: CSS больше не скрывает всё содержимое
  assert.ok(body.includes('cover__title'), 'в обложке корзины нет названия книги');
  assert.ok(!body.includes('<img'), 'появилась картинка без фото');
});

test('корзина: опасные ссылки в фото отбрасываются — остаётся обложка', () => {
  const book = makeBook({
    photos: ['javascript:alert(1)'],
    thumbs: ['data:image/png;base64,AAAA'],
    photo: 'javascript:alert(1)',
  });
  const env = createCatalogEnv([book], {}, { [CART_KEY]: JSON.stringify([book.id]) });
  const body = env.nodes['[data-cart-body]'][0].innerHTML;

  assert.ok(!body.includes('javascript:'), 'опасный src попал в корзину');
  assert.ok(!body.includes('data:image'), 'data:-ссылка попала в корзину');
  assert.ok(body.includes('class="cover'), 'нет фолбэка на обложку');
});

test('корзина: без миниатюр превью берётся из поля photo, data-full не нужен', () => {
  // Одиночное поле photo (photo_url из API) — последний кандидат перед обложкой
  const book = makeBook({ photo: PHOTOS[0], photos: [], thumbs: [] });
  const env = createCatalogEnv([book], {}, { [CART_KEY]: JSON.stringify([book.id]) });
  const body = env.nodes['[data-cart-body]'][0].innerHTML;

  assert.ok(body.includes('src="' + PHOTOS[0] + '"'), 'превью из photo не попало в корзину');
  assert.ok(!body.includes('data-full='), 'data-full не нужен для фото без миниатюры');
});

test('корзина: бракованная миниатюра — берётся годный оригинал', () => {
  // cleanPhoto отбрасывает опасную ссылку, но не отменяет следующий кандидат
  const book = makeBook({ photos: [PHOTOS[0]], thumbs: ['javascript:alert(1)'] });
  const env = createCatalogEnv([book], {}, { [CART_KEY]: JSON.stringify([book.id]) });
  const body = env.nodes['[data-cart-body]'][0].innerHTML;

  assert.ok(!body.includes('javascript:'), 'опасная миниатюра попала в корзину');
  assert.ok(body.includes('src="' + PHOTOS[0] + '"'), 'годный оригинал потерялся');
});

test('корзина: ошибка загрузки миниатюры подменяется на оригинал', () => {
  // Проверяем связку разметки корзины с общим обработчиком onPhotoError
  const book = makeBook({ photos: PHOTOS, thumbs: THUMBS });
  const env = createCatalogEnv([book], {}, { [CART_KEY]: JSON.stringify([book.id]) });
  const body = env.nodes['[data-cart-body]'][0].innerHTML;
  assert.ok(body.includes('class="book-photo"') && body.includes('data-full="' + PHOTOS[0] + '"'),
    'в разметке корзины нет данных для фолбэка');

  const img = makeElement({
    attrs: { class: 'book-photo', src: THUMBS[0], 'data-full': PHOTOS[0] },
    classes: ['book-photo'],
  });
  env.error(img);
  assert.strictEqual(img.getAttribute('src'), PHOTOS[0], 'оригинал не подставился');
});

