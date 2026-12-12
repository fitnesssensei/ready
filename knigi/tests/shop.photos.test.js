/* ============================================================
   Автотесты фото книг и карусели: node --test
   Проверяют, что assets/js/shop.js выводит ВСЕ фото книги (book.photos)
   каруселью в карточке каталога и в модальном окне, а без фото —
   типографскую обложку. DOM заменён минимальным стабом (tests/helpers/dom.js).
   ============================================================ */

const { test } = require('node:test');
const assert = require('node:assert');

const { makeElement, createSandbox } = require('./helpers/dom');

const CLOUD = 'https://storage.yandexcloud.net/magaz-prod-2026/book_photos/id-729901/';
const PHOTOS = [CLOUD + 'a.jpg', CLOUD + 'b.jpg', CLOUD + 'c.jpg'];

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
    rare: false,
    cover: { bg: '#3B2F55', fg: '#EDE4F7', accent: '#B79BD8', pattern: 'frame', mark: '2010' },
  }, overrides);
}

function createCatalogEnv(books, extraNodes = {}) {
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
  return createSandbox({ nodes, catalogBooks: books });
}

const catalogHtml = (env) => env.nodes['[data-catalog]'][0].innerHTML;
const count = (html, needle) => html.split(needle).length - 1;

test('карусель в карточке: все фото, стрелки и точки по числу снимков', () => {
  const html = catalogHtml(createCatalogEnv([makeBook({ photos: PHOTOS })]));

  assert.strictEqual(count(html, 'data-carousel-slide'), 3, 'не все слайды в карусели');
  assert.strictEqual(count(html, 'class="book-photo"'), 3, 'не все снимки отрисованы');
  PHOTOS.forEach((src) => {
    assert.ok(html.includes('src="' + src + '"'), 'нет снимка ' + src);
  });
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

