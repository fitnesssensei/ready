/* ============================================================
   Автотесты сборки: node --test tests/
   Проверяют cli-модуль scripts/lib/build.js: склейку partials,
   встраивание CSS/JS, вынос шрифтов отдельными файлами
   (хеш содержимого в имени: fonts/<имя>.<хеш>.woff2),
   состав dist и архива, детерминизм.
   ============================================================ */

const { test } = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const os = require('os');
const path = require('path');

const {
  build, inlineAssets, expandIncludes, PAGES, fontVersion, fontBuiltName, fontPublicUrl,
} = require('../scripts/lib/build');

const ROOT = path.join(__dirname, '..');
const EXTERNAL_ASSETS = /(?:href|src)="assets\//;
const FONT_FILES = [
  'cormorant-garamond-cyrillic.woff2',
  'cormorant-garamond-latin.woff2',
  'inter-cyrillic.woff2',
  'inter-latin.woff2',
];

// Отдельная временная папка на каждый тест — тесты не мешают друг другу
function makeTmpDir(prefix) {
  return fs.mkdtempSync(path.join(os.tmpdir(), prefix));
}

test('build: собирает одну страницу и архив, убирает временную папку', (t) => {
  const dist = makeTmpDir('knigi-build-');
  t.after(() => fs.rmSync(dist, { recursive: true, force: true }));

  const result = build({ root: ROOT, dist, quiet: true });

  assert.deepStrictEqual(Object.keys(result.pages).sort(), PAGES.slice().sort());
  for (const page of PAGES) {
    assert.ok(fs.existsSync(path.join(dist, page)), 'не собрана страница ' + page);
  }
  assert.ok(fs.existsSync(result.zipPath), 'не собран архив');
  assert.ok(!fs.existsSync(path.join(dist, '.stage')), 'временная папка .stage осталась');
});

test('build: шрифты отдельными файлами dist/fonts, в HTML ссылки fonts/...?v=хеш', (t) => {
  const dist = makeTmpDir('knigi-autonomy-');
  t.after(() => fs.rmSync(dist, { recursive: true, force: true }));
  const result = build({ root: ROOT, dist, makeArchive: false, quiet: true });

  for (const page of PAGES) {
    const html = fs.readFileSync(path.join(dist, page), 'utf8');
    assert.ok(!EXTERNAL_ASSETS.test(html), page + ': остались внешние ссылки на assets/');
    assert.ok(!html.includes('<!-- include:'), page + ': остались нераскрытые include');
    assert.ok(html.includes('<style data-inlined="assets/css/fonts.css">'), page + ': нет стилей шрифтов');
    assert.ok(!html.includes('data:font/woff2;base64,'), page + ': шрифты всё ещё встроены в base64');
    assert.ok(!html.includes("url('../fonts/"), page + ': остались относительные url шрифтов');

    // Ровно 4 ссылки, в имени каждой — хеш содержимого (неизменяемый URL)
    const refs = html.match(/url\('fonts\/[^']+'\)/g) || [];
    assert.strictEqual(refs.length, FONT_FILES.length, page + ': по одной ссылке на каждый шрифт');
    refs.forEach((ref) => assert.match(
      ref,
      /^url\('fonts\/[a-z0-9-]+\.[0-9a-f]{8}\.woff2'\)$/,
      page + ': ссылка на шрифт без хеша в имени: ' + ref,
    ));
  }

  // Файлы шрифтов лежат рядом со страницей (имя с хешем) и совпадают байт в байт
  const expectedBuilt = FONT_FILES.map((name) => fontBuiltName(path.join(ROOT, 'assets/fonts', name)));
  for (const name of FONT_FILES) {
    const builtName = fontBuiltName(path.join(ROOT, 'assets/fonts', name));
    const built = path.join(dist, 'fonts', builtName);
    assert.ok(fs.existsSync(built), 'нет файла dist/fonts/' + builtName);
    assert.ok(
      fs.readFileSync(built).equals(fs.readFileSync(path.join(ROOT, 'assets/fonts', name))),
      'dist/fonts/' + builtName + ' отличается от assets/fonts/' + name,
    );
  }
  assert.deepStrictEqual(result.fonts.slice().sort(), expectedBuilt.slice().sort());
});

test('build: повторная сборка даёт те же HTML (детерминизм)', (t) => {
  const first = makeTmpDir('knigi-det-1-');
  const second = makeTmpDir('knigi-det-2-');
  t.after(() => {
    fs.rmSync(first, { recursive: true, force: true });
    fs.rmSync(second, { recursive: true, force: true });
  });

  build({ root: ROOT, dist: first, makeArchive: false, quiet: true });
  build({ root: ROOT, dist: second, makeArchive: false, quiet: true });

  for (const page of PAGES) {
    const a = fs.readFileSync(path.join(first, page), 'utf8');
    const b = fs.readFileSync(path.join(second, page), 'utf8');
    assert.strictEqual(a, b, page + ': сборка не воспроизводима');
  }
});

test('build: в архиве одна страница, шрифты рядом и лицензии шрифтов', (t) => {
  const dist = makeTmpDir('knigi-zip-');
  t.after(() => fs.rmSync(dist, { recursive: true, force: true }));
  const { zipPath } = build({ root: ROOT, dist, quiet: true });

  // Читаем оглавление zip как текст: имена файлов лежат в заголовках без сжатия
  const listing = fs.readFileSync(zipPath).toString('latin1');
  for (const entry of [
    'gory-knig/index.html',
    'gory-knig/licenses/LICENSE-Inter.txt',
    'gory-knig/licenses/LICENSE-Cormorant-Garamond.txt',
    ...FONT_FILES.map((name) => 'gory-knig/fonts/' + fontBuiltName(path.join(ROOT, 'assets/fonts', name))),
  ]) {
    assert.ok(listing.includes(entry), 'в архиве нет ' + entry);
  }
  // Старые отдельные версии в архив больше не попадают
  assert.ok(!listing.includes('gory-knig/desktop.html'), 'в архиве лишний desktop.html');
  assert.ok(!listing.includes('gory-knig/mobile.html'), 'в архиве лишний mobile.html');
});

test('inlineAssets: встраивает CSS и JS, шрифты — ссылками fonts/имя.хеш.woff2', () => {
  const css = inlineAssets('<link rel="stylesheet" href="assets/css/fonts.css">', ROOT);
  assert.ok(css.startsWith('<style data-inlined="assets/css/fonts.css">'));
  assert.ok(!css.includes('data:font/woff2;base64,'), 'шрифты не должны встраиваться в HTML');
  assert.match(css, /url\('fonts\/inter-cyrillic\.[0-9a-f]{8}\.woff2'\)/, 'нет ссылки на шрифт с хешем');
  assert.ok(!css.includes("url('../fonts/"), 'остались относительные url');

  const js = inlineAssets('<script src="assets/js/api.js"></script>', ROOT);
  assert.ok(js.startsWith('<script data-inlined="assets/js/api.js">'), 'скрипт не встроен');
  assert.ok(js.includes('GORY_KNIG_API'), 'содержимое скрипта потерялось');
});

test('fontPublicUrl: хеш 8 hex в имени файла и меняется вместе с содержимым', (t) => {
  const dir = makeTmpDir('knigi-font-');
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));

  const font = path.join(dir, 'a.woff2');
  fs.writeFileSync(font, 'font-content-1');
  const before = fontVersion(font);
  assert.match(before, /^[0-9a-f]{8}$/);
  assert.strictEqual(fontBuiltName(font), 'a.' + before + '.woff2');
  assert.strictEqual(fontPublicUrl(font), 'fonts/a.' + before + '.woff2');

  fs.writeFileSync(font, 'font-content-2');
  assert.notStrictEqual(fontVersion(font), before, 'хеш не зависит от содержимого');
  assert.notStrictEqual(fontPublicUrl(font), 'fonts/a.' + before + '.woff2');
});

test('expandIncludes: падает с понятной ошибкой на отсутствующий partial', (t) => {
  const dir = makeTmpDir('knigi-missing-');
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));

  const page = path.join(dir, 'page.html');
  fs.writeFileSync(page, '<!-- include: partials/nope.html -->\n');

  assert.throws(() => expandIncludes(page, dir), /не найден partial: partials\/nope\.html/);
});

test('build: встроенные CSS и JS минифицированы, страница стала меньше', (t) => {
  const dist = makeTmpDir('knigi-minify-');
  t.after(() => fs.rmSync(dist, { recursive: true, force: true }));

  const html = build({ root: ROOT, dist, makeArchive: false, quiet: true }).pages['index.html'];

  const styles = html.match(/<style data-inlined="[^"]+">[\s\S]*?<\/style>/g) || [];
  assert.ok(styles.length > 0, 'в сборке нет встроенных стилей');
  for (const style of styles) {
    assert.ok(!style.includes('/*'), 'во встроенном <style> остался комментарий');
  }

  const scripts = html.match(/<script data-inlined="[^"]+">[\s\S]*?<\/script>/g) || [];
  assert.ok(scripts.length > 0, 'в сборке нет встроенных скриптов');
  for (const script of scripts) {
    const openEnd = script.indexOf('>');
    const closeStart = script.lastIndexOf('</script>');
    const code = script.slice(openEnd + 1, closeStart);
    assert.ok(
      !code.split('\n').some((line) => line.trim().startsWith('//')),
      'во встроенном <script> осталась строка //-комментария',
    );
  }

  const allScripts = scripts.join('\n');
  assert.ok(allScripts.includes('GORY_KNIG_API'), 'пропал GORY_KNIG_API');
  assert.ok(allScripts.includes('function init() {'), 'пропала функция init в shop.js');
  // Замер «до» из PLANSmd/JavaScriptCSSmin.md: 223 216 Б; после минификации
  // ожидаем заметно меньше (сейчас ~129 КБ), порог — 75% базы.
  const PHASE0_INDEX_LENGTH = 223216;
  assert.ok(
    html.length < PHASE0_INDEX_LENGTH * 0.75,
    'страница неожиданно большая: ' + html.length + ' символов',
  );
});

