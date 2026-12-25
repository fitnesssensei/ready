/* ============================================================
   ГОРЫ-КНИГ — логика сборки (используется CLI и автотестами)
   1) склеивает шаблоны src/pages/*.html с partials;
   2) встраивает CSS и JS прямо в HTML;
   3) шрифты кладёт отдельными файлами в dist/fonts (имя с хешем содержимого:
      fonts/<имя>.<хеш>.woff2 — браузер кэширует их навсегда);
   4) пишет dist/index.html и архив dist/gory-knig-site.zip (со шрифтами).
   ============================================================ */

const fs = require('fs');
const path = require('path');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const { minifyCss, minifyJs } = require('./minify');

// Одна адаптивная страница: отдельные desktop.html и mobile.html больше не собираются
const PAGES = ['index.html'];
const ARCHIVE_PAGES = ['index.html'];
const INCLUDE_RE = /^<!-- include: (.+?) -->$/;
const DEFAULT_ROOT = path.join(__dirname, '..', '..');

// Шрифты: исходники — assets/fonts, в сборке — dist/fonts
const FONTS_SRC = 'assets/fonts';
const FONTS_DIST = 'fonts';
const FONT_RE = /\.woff2$/;

// Склейка шаблона страницы с partials (include занимает целую строку)
function expandIncludes(pageFile, srcRoot) {
  const out = [];
  for (const line of fs.readFileSync(pageFile, 'utf8').split('\n')) {
    const match = line.match(INCLUDE_RE);
    if (!match) { out.push(line); continue; }

    const partialPath = path.join(srcRoot, match[1]);
    if (!fs.existsSync(partialPath)) {
      throw new Error('не найден partial: ' + match[1] + ' (' + path.basename(pageFile) + ')');
    }

    const partial = fs.readFileSync(partialPath, 'utf8').split('\n');
    if (partial[partial.length - 1] === '') partial.pop();
    out.push(...partial);
  }
  return out.join('\n');
}

// Файл шрифта -> короткий хеш содержимого: он входит в имя файла в сборке,
// чтобы обновлённый шрифт получил новый URL и не залипал в годовом кэше.
function fontVersion(fontFile) {
  return crypto.createHash('sha1').update(fs.readFileSync(fontFile)).digest('hex').slice(0, 8);
}

// Имя шрифта в сборке: inter-cyrillic.woff2 -> inter-cyrillic.3774b678.woff2.
// Уникальный путь вместо query ?v=: файл и URL неизменяемы, браузер кэширует
// на год, Varnish ключуется по пути, а старый и новый шрифт не смешиваются.
function fontBuiltName(fontFile) {
  const ext = path.extname(fontFile);
  const stem = path.basename(fontFile, ext);
  return stem + '.' + fontVersion(fontFile) + ext;
}

// Ссылка на шрифт из CSS внутри HTML: относительная (fonts/<имя>.<хеш>.woff2),
// поэтому работает и на сайте (/fonts/...), и при открытии dist/index.html
// с диска, и из архива gory-knig/.
function fontPublicUrl(fontFile) {
  return FONTS_DIST + '/' + fontBuiltName(fontFile);
}

// Файл -> data URI (запасной путь для не-шрифтовых локальных url(...))
function fileDataUri(file) {
  return 'data:application/octet-stream;base64,' + fs.readFileSync(file).toString('base64');
}

// CSS: шрифты переводим в ссылки fonts/<имя>.<хеш>.woff2 (файлы кладёт
// copyFonts), остальные локальные url(...) по-прежнему встраиваем в base64.
function inlineCssFile(cssFile) {
  const cssDir = path.dirname(cssFile);
  const css = fs.readFileSync(cssFile, 'utf8');
  const inlined = css.replace(/url\('([^']+)'\)/g, (whole, rel) => {
    if (/^(data:|https?:)/.test(rel)) return whole;
    const target = path.resolve(cssDir, rel);
    if (!fs.existsSync(target)) return whole;
    if (FONT_RE.test(target)) return "url('" + fontPublicUrl(target) + "')";
    return "url('" + fileDataUri(target) + "')";
  });
  // В dist уходит сжатый CSS; исходники в assets/ остаются читаемыми
  return minifyCss(inlined);
}

// Шрифты отдельными файлами: assets/fonts/*.woff2 ->
// <target>/fonts/<имя>.<хеш>.woff2. HTML остаётся со встроенными CSS и JS,
// а шрифты (126 КБ) браузер кэширует отдельно от страницы и не перекачивает
// при её обновлении.
function copyFonts(root, targetDir) {
  const srcDir = path.join(root, FONTS_SRC);
  const outDir = path.join(targetDir, FONTS_DIST);
  fs.mkdirSync(outDir, { recursive: true });
  const copied = [];
  for (const name of fs.readdirSync(srcDir)) {
    if (!FONT_RE.test(name)) continue;
    const built = fontBuiltName(path.join(srcDir, name));
    fs.copyFileSync(path.join(srcDir, name), path.join(outDir, built));
    copied.push(built);
  }
  if (!copied.length) throw new Error('не найдено ни одного шрифта в ' + srcDir);
  return copied;
}

// Встраивание <link rel="stylesheet"> и <script src> в HTML
function inlineAssets(html, root) {
  let result = html.replace(/<link rel="stylesheet" href="([^"]+)">/g, (whole, href) =>
    '<style data-inlined="' + href + '">\n' + inlineCssFile(path.join(root, href)) + '\n</style>');

  result = result.replace(/<script src="([^"]+)"><\/script>/g, (whole, src) =>
    '<script data-inlined="' + src + '">\n' +
      minifyJs(fs.readFileSync(path.join(root, src), 'utf8')) +
      '\n</script>');

  return result;
}

// Страницы и шрифты для архива + лицензии шрифтов
function fillStage({ root, dist, stage }) {
  const bundle = path.join(stage, 'gory-knig');
  fs.mkdirSync(path.join(bundle, 'licenses'), { recursive: true });

  for (const page of ARCHIVE_PAGES) {
    fs.copyFileSync(path.join(dist, page), path.join(bundle, page));
  }

  // Шрифты из dist/fonts — рядом со страницей, чтобы ссылки fonts/... работали
  const distFonts = path.join(dist, FONTS_DIST);
  if (fs.existsSync(distFonts)) {
    fs.mkdirSync(path.join(bundle, FONTS_DIST), { recursive: true });
    for (const name of fs.readdirSync(distFonts)) {
      if (!FONT_RE.test(name)) continue;
      fs.copyFileSync(path.join(distFonts, name), path.join(bundle, FONTS_DIST, name));
    }
  }

  const fontsDir = path.join(root, FONTS_SRC);
  for (const name of fs.readdirSync(fontsDir)) {
    if (!name.startsWith('LICENSE-')) continue;
    fs.copyFileSync(path.join(fontsDir, name), path.join(bundle, 'licenses', name));
  }
  return bundle;
}

// Сборка: root — корень проекта, dist — куда писать результат
function build(options = {}) {
  const root = options.root || DEFAULT_ROOT;
  const dist = options.dist || path.join(root, 'dist');
  const makeArchive = options.makeArchive !== false;
  const quiet = options.quiet === true;
  const stage = path.join(dist, '.stage');

  fs.rmSync(dist, { recursive: true, force: true });
  fs.mkdirSync(dist, { recursive: true });

  const pages = {};
  for (const page of PAGES) {
    const html = inlineAssets(expandIncludes(path.join(root, 'src/pages', page), path.join(root, 'src')), root);
    fs.writeFileSync(path.join(dist, page), html);
    pages[page] = html;
    if (!quiet) console.log('страница: ' + page + ' — ' + Math.round(html.length / 1024) + ' КБ');
  }

  const fonts = copyFonts(root, dist);
  if (!quiet) console.log('шрифты: ' + fonts.length + ' файлов в ' + FONTS_DIST + '/');

  let zipPath = null;
  if (makeArchive) {
    fillStage({ root, dist, stage });
    zipPath = path.join(dist, 'gory-knig-site.zip');
    execFileSync('zip', ['-r', '-X', zipPath, 'gory-knig'], { cwd: stage });
    fs.rmSync(stage, { recursive: true, force: true });
    if (!quiet) console.log('архив: gory-knig-site.zip');
  }

  return { root, dist, pages, fonts, zipPath };
}

module.exports = {
  PAGES, ARCHIVE_PAGES, FONTS_DIST, expandIncludes, inlineAssets, inlineCssFile,
  fontVersion, fontBuiltName, fontPublicUrl, copyFonts, build,
};

