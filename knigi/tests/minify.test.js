/* ============================================================
   Автотесты минификатора: node --test tests/
   Проверяют безопасность minifyCss/minifyJs на крайних случаях:
   строки, content, url, псевдоселекторы, calc, регэкспы, ASI.
   ============================================================ */

const { test } = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const path = require('path');

const { minifyCss, minifyJs } = require('../scripts/lib/minify');

const ROOT = path.join(__dirname, '..');
// Списки берём из самих папок: новый ассет автоматически попадёт в проверку
const CSS_FILES = fs.readdirSync(path.join(ROOT, 'assets/css'))
  .filter((name) => name.endsWith('.css')).sort();
const JS_FILES = fs.readdirSync(path.join(ROOT, 'assets/js'))
  .filter((name) => name.endsWith('.js')).sort();

// Читаем реальный исходник: тесты не зависят от сети и внешних данных
function readAsset(rel) {
  return fs.readFileSync(path.join(ROOT, rel), 'utf8');
}

test('minifyCss: пустой вход и комментарии', () => {
  assert.strictEqual(minifyCss(''), '');
  assert.strictEqual(minifyCss('   \n\t  '), '');
  assert.strictEqual(minifyCss('/* только комментарий */'), '');
  assert.strictEqual(minifyCss('/*! лицензия */'), '');
});

test('minifyCss: убирает пробелы, лишние ; и пунктуацию', () => {
  assert.strictEqual(
    minifyCss('/* шапка */\n.a {\n  color: red;\n}\n'),
    '.a{color:red}',
  );
  assert.strictEqual(
    minifyCss('.a > .b, .c + .d { margin: 0 ; ; }'),
    '.a>.b,.c+.d{margin:0}',
  );
});

test('minifyCss: строки content и url не меняются', () => {
  assert.strictEqual(minifyCss('a { content: "›"; }'), 'a{content:"›"}');
  assert.strictEqual(minifyCss('a { content: "  "; }'), 'a{content:"  "}');
  assert.strictEqual(
    minifyCss('a { content: "/* не комментарий */"; }'),
    'a{content:"/* не комментарий */"}',
  );
  assert.strictEqual(
    minifyCss("a { background: url('fonts/inter-cyrillic.3774b678.woff2'); }"),
    "a{background:url('fonts/inter-cyrillic.3774b678.woff2')}",
  );
});

test('minifyCss: пробел слева от : в селекторе сохраняется', () => {
  assert.strictEqual(minifyCss('.a :hover { color: red; }'), '.a :hover{color:red}');
  assert.strictEqual(minifyCss('.a:hover { color: red; }'), '.a:hover{color:red}');
  // В media-прелюдии пробел после : не трогаем: это не объявление
  assert.strictEqual(
    minifyCss('@media (min-width: 640px) { .a { color: red; } }'),
    '@media (min-width: 640px){.a{color:red}}',
  );
});

test('minifyCss: пробелы вокруг + внутри calc сохраняются', () => {
  assert.strictEqual(
    minifyCss('a { width: calc(100% + 8px); padding-bottom: calc(16px + env(safe-area-inset-bottom)); }'),
    'a{width:calc(100% + 8px);padding-bottom:calc(16px + env(safe-area-inset-bottom))}',
  );
  assert.strictEqual(
    minifyCss('a { width: -webkit-calc(100% + 8px); }'),
    'a{width:-webkit-calc(100% + 8px)}',
  );
  assert.strictEqual(
    minifyCss('.a + .b { width: calc(100% - 8px); }'),
    '.a+.b{width:calc(100% - 8px)}',
  );
});

test('minifyCss: @font-face и вложенные @media', () => {
  assert.strictEqual(
    minifyCss("@font-face { font-family: 'Inter'; src: url('fonts/inter.woff2'); }"),
    "@font-face{font-family:'Inter';src:url('fonts/inter.woff2')}",
  );
  assert.strictEqual(
    minifyCss('@media (min-width: 640px) { .a { color: red; } }'),
    '@media (min-width: 640px){.a{color:red}}',
  );
});

test('minifyCss: реальные файлы — детерминизм, комментариев нет, скобки на месте', () => {
  for (const file of CSS_FILES) {
    const source = readAsset('assets/css/' + file);
    const once = minifyCss(source);
    const twice = minifyCss(once);

    assert.strictEqual(twice, once, file + ': повторный прогон изменил результат');
    assert.ok(once.length < source.length, file + ': размер не уменьшился');
    assert.ok(!once.includes('/*'), file + ': остался CSS-комментарий');
    // В исходнике скобки могут быть в комментариях — сравниваем без них
    const sourceWithoutComments = source.replace(/\/\*[\s\S]*?\*\//g, '');
    assert.strictEqual(
      (once.match(/\{/g) || []).length,
      (sourceWithoutComments.match(/\{/g) || []).length,
      file + ': число блоков изменилось',
    );
  }
});

test('minifyJs: пустой вход, строки-комментарии и блочные комментарии', () => {
  assert.strictEqual(minifyJs(''), '');
  assert.strictEqual(minifyJs('  // только комментарий\n'), '');
  assert.strictEqual(
    minifyJs('/* блок */\n  // строка\n\n  var x = 1;\n'),
    'var x = 1;',
  );
  assert.strictEqual(
    minifyJs('/* многострочный\n   комментарий */\nvar x = 1;'),
    'var x = 1;',
  );
});

test('minifyJs: хвостовые //-комментарии убираются только вне строк', () => {
  assert.strictEqual(
    minifyJs('  var x = 1; // пояснение\n'),
    'var x = 1;',
  );
  // // и /* внутри строкового литерала — не комментарии
  assert.strictEqual(
    minifyJs("  var url = 'https://example.com/a'; // хвост\n"),
    "var url = 'https://example.com/a';",
  );
  assert.strictEqual(
    minifyJs("  var s = '/* не комментарий */';\n"),
    "var s = '/* не комментарий */';",
  );
  assert.strictEqual(
    minifyJs("  var s = '// не комментарий'; // хвост\n"),
    "var s = '// не комментарий';",
  );
});

test('minifyJs: regex [//], шаблонные строки и комментарий после блока', () => {
  // // внутри regex-класса — не комментарий
  assert.strictEqual(minifyJs('  var r = /[//]/; // хвост\n'), 'var r = /[//]/;');

  // Многострочный шаблонный литерал не минифицируем: сохраняем как есть
  const template = '  var s = `строка\n    http://example.com // не комментарий\n  `;';
  assert.strictEqual(minifyJs(template), template);

  // Хвостовой комментарий после закрытия блочного комментария тоже снимаем
  assert.strictEqual(minifyJs('/* x */ var a = 1; // y'), 'var a = 1;');
});

test('minifyJs: переводы строк сохраняются (защита от ASI)', () => {
  assert.strictEqual(
    minifyJs("return 'a' +\n  'b';"),
    "return 'a' +\n'b';",
  );
  assert.strictEqual(
    minifyJs("var a = 1\n[1, 2].forEach(function (x) { return x; })\n"),
    'var a = 1\n[1, 2].forEach(function (x) { return x; })',
  );
});

test('minifyJs: regex с \\/\\/ не порезан', () => {
  const sourceLine = String.raw`    return /^(https?:\/\/|\/)[^\s]*$/i.test(src);`;
  assert.strictEqual(minifyJs(sourceLine + '\n'), sourceLine.trim());
});

test('minifyJs: реальные api.js и shop.js остаются валидным JS', () => {
  for (const file of JS_FILES) {
    const source = readAsset('assets/js/' + file);
    const minified = minifyJs(source);

    assert.doesNotThrow(() => new Function(minified), file + ': сломан синтаксис');
    assert.strictEqual(minifyJs(minified), minified, file + ': повторный прогон изменил результат');
    assert.ok(minified.length < source.length, file + ': размер не уменьшился');
    assert.ok(
      !minified.split('\n').some((line) => line.trim().startsWith('//')),
      file + ': осталась строка-комментарий',
    );
  }
});

test('minifyJs: строка с регэкспом в shop.js сохранена целиком', () => {
  const source = readAsset('assets/js/shop.js');
  const sourceLine = source.split('\n').find((line) => line.includes('https?'));
  const minifiedLine = minifyJs(source).split('\n').find((line) => line.includes('https?'));

  assert.ok(sourceLine, 'в shop.js не найдена строка с регэкспом');
  assert.strictEqual(minifiedLine, sourceLine.trim(), 'строка с регэкспом изменилась');
});
