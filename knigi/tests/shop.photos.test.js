/* ============================================================
   Автотесты фото книг: node --test tests/
   Проверяют, что assets/js/shop.js показывает снимок книги (book.photo)
   в карточке и в модальном окне, а без снимка рисует типографскую обложку.
   DOM заменён минимальным стабом (tests/helpers/dom.js).
   ============================================================ */

const { test } = require('node:test');
const assert = require('node:assert');

const { makeElement, createSandbox } = require('./helpers/dom');

const PHOTO = 'https://storage.yandexcloud.net/magaz-prod-2026/book_photos/id-729901/476be137.jpg';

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

test('карточка с фото: картинка вместо типографской обложки', () => {
  const env = createCatalogEnv([makeBook({ photo: PHOTO })]);
  const html = catalogHtml(env);

  assert.ok(html.includes('class="book-photo"'), 'в карточке нет картинки');
  assert.ok(html.includes('src="' + PHOTO + '"'), 'неверный src картинки');
  assert.ok(html.includes('loading="lazy"'), 'нет ленивой загрузки картинки');
  assert.ok(!html.includes('class="cover'), 'осталась типографская обложка');
});

test('карточка без фото: обложка остаётся, картинки нет', () => {
  const html = catalogHtml(createCatalogEnv([makeBook()]));

  assert.ok(html.includes('class="cover'), 'нет типографской обложки');
  assert.ok(!html.includes('<img'), 'появилась картинка без фото');
});

test('опасная схема в photo не попадает в src: фолбэк на обложку', () => {
  const html = catalogHtml(createCatalogEnv([makeBook({ photo: 'javascript:alert(1)' })]));

  assert.ok(!html.includes('javascript:'), 'опасный src попал в разметку');
  assert.ok(html.includes('class="cover'), 'нет фолбэка на обложку');
});

test('локальный путь /media/... тоже выводится как фото', () => {
  const html = catalogHtml(createCatalogEnv([makeBook({ photo: '/media/book_photos/local.jpg' })]));

  assert.ok(html.includes('src="/media/book_photos/local.jpg"'), 'локальный путь потерялся');
});

test('модальное окно книги: фото с подписью вместо обложки', () => {
  const book = makeBook({ photo: PHOTO });
  const nodes = {
    '[data-modal]': [makeElement({ query: { '.modal__close': makeElement() } })],
    '[data-modal-content]': [makeElement()],
  };
  const env = createCatalogEnv([book], nodes);
  const trigger = makeElement({ dataset: { openBook: book.id } });
  trigger.closest = (sel) => (sel === '[data-open-book]' ? trigger : null);

  env.click(trigger);

  const content = nodes['[data-modal-content]'][0].innerHTML;
  assert.ok(content.includes('class="book-photo"'), 'в окне нет фото');
  assert.ok(content.includes('src="' + PHOTO + '"'), 'в окне неверный src');
  assert.ok(
    content.includes('alt="Обложка книги «' + book.title + '»"'),
    'у фото нет подписи с названием',
  );
});
