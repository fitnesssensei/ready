/* ============================================================
   ГОРЫ-КНИГ — минификация CSS и JS для сборки dist
   Без внешних зависимостей: только stdlib Node.
   Исходники в assets/ остаются читаемыми, минифицируется только
   то, что встраивается в dist/index.html.
   ============================================================ */

// Удаление CSS-комментариев /* ... */ вне строк (включая /*! ... */:
// лицензии шрифтов лежат отдельными файлами в архиве и в CSS не нужны).
// Комментарий заменяем пробелом, чтобы не склеить соседние токены
// (например, `a/*x*/b` не должен превратиться в `ab`).
function stripCssComments(css) {
  let out = '';
  let quote = '';
  let index = 0;

  while (index < css.length) {
    const ch = css[index];

    if (quote) {
      out += ch;
      // Экранированный символ внутри строки копируем целиком
      if (ch === '\\' && index + 1 < css.length) {
        out += css[index + 1];
        index += 2;
        continue;
      }
      if (ch === quote) quote = '';
      index += 1;
      continue;
    }

    if (ch === '"' || ch === "'") {
      quote = ch;
      out += ch;
      index += 1;
      continue;
    }

    if (ch === '/' && css[index + 1] === '*') {
      index += 2;
      while (index < css.length &&
             !(css[index] === '*' && css[index + 1] === '/')) {
        index += 1;
      }
      if (index < css.length) index += 2;
      if (out && !/\s$/.test(out)) out += ' ';
      continue;
    }

    out += ch;
    index += 1;
  }

  return out;
}

// Схлопывание пробелов, табов и переводов строк вне строк '...' / "...".
// Содержимое строк не меняем: там могут быть значимые пробелы (content: "  ").
function collapseCssWhitespace(css) {
  let out = '';
  let quote = '';

  for (let index = 0; index < css.length; index += 1) {
    const ch = css[index];

    if (quote) {
      out += ch;
      if (ch === '\\' && index + 1 < css.length) {
        out += css[index + 1];
        index += 1;
        continue;
      }
      if (ch === quote) quote = '';
      continue;
    }

    if (ch === '"' || ch === "'") {
      quote = ch;
      out += ch;
      continue;
    }

    // Экранирование вне строк тоже не разрываем
    if (ch === '\\' && index + 1 < css.length) {
      out += ch + css[index + 1];
      index += 1;
      continue;
    }

    if (/\s/.test(ch)) {
      while (index + 1 < css.length && /\s/.test(css[index + 1])) index += 1;
      if (out && !out.endsWith(' ')) out += ' ';
      continue;
    }

    out += ch;
  }

  return out.trim();
}

// Разбиваем CSS на строки-литералы и одиночные символы: так проще
// не трогать содержимое кавычек при чистке пунктуации.
function tokenizeCss(css) {
  const tokens = [];

  for (let index = 0; index < css.length; index += 1) {
    const ch = css[index];

    if (ch === '"' || ch === "'") {
      let value = ch;
      let cursor = index + 1;
      while (cursor < css.length) {
        const next = css[cursor];
        value += next;
        if (next === '\\' && cursor + 1 < css.length) {
          value += css[cursor + 1];
          cursor += 2;
          continue;
        }
        if (next === ch) {
          cursor += 1;
          break;
        }
        cursor += 1;
      }
      tokens.push({ type: 'string', value });
      index = cursor - 1;
      continue;
    }

    tokens.push({ type: 'char', value: ch });
  }

  return tokens;
}

// Тип блока по его прелюдии: @media/@supports/@keyframes содержат правила,
// а обычные правила и @font-face — объявления.
function cssBlockKind(prelude) {
  const head = prelude.trim().toLowerCase();
  return /^@(?:media|supports|container|layer|keyframes|-webkit-keyframes)\b/.test(head)
    ? 'group'
    : 'decl';
}

// Убрать пробел в конце выходного массива токенов
function dropTrailingSpace(out) {
  while (out.length && out[out.length - 1].type === 'char' &&
         out[out.length - 1].value === ' ') {
    out.pop();
  }
}

// Имя функции перед скобкой: нужно, чтобы не сломать пробелы в calc(...)
function lastIdentifier(out) {
  let name = '';
  for (let index = out.length - 1; index >= 0; index -= 1) {
    const token = out[index];
    if (token.type === 'char' && /[A-Za-z0-9_-]/.test(token.value)) {
      name = token.value + name;
    } else {
      break;
    }
  }
  return name.toLowerCase();
}

function isCssPunctuation(token, chars) {
  return Boolean(token) && token.type === 'char' && chars.indexOf(token.value) !== -1;
}

function isCssSpace(token) {
  return Boolean(token) && token.type === 'char' && /\s/.test(token.value);
}

function nextNonSpace(tokens, index) {
  for (let cursor = index + 1; cursor < tokens.length; cursor += 1) {
    if (!isCssSpace(tokens[cursor])) return tokens[cursor];
  }
  return null;
}

function prevNonSpace(tokens, index) {
  for (let cursor = index - 1; cursor >= 0; cursor -= 1) {
    if (!isCssSpace(tokens[cursor])) return tokens[cursor];
  }
  return null;
}

// Чистка пунктуации CSS с учётом контекста:
// - строки не трогаем;
// - пробел слева от `:` в селекторах сохраняем (`.a :hover` ≠ `.a:hover`);
// - пробел после `:` убираем только в объявлениях внутри блока;
// - пробелы вокруг `+` внутри calc(...) сохраняем: там они обязательны.
function cleanCssTokens(tokens) {
  const out = [];
  const blocks = [];
  const parens = [];
  let prelude = '';

  const inCalc = () => parens.indexOf(true) !== -1;
  const inDeclaration = () => blocks.length > 0 && blocks[blocks.length - 1] === 'decl';
  const pushSpace = () => {
    if (!out.length) return;
    const last = out[out.length - 1];
    if (last.type === 'char' && last.value === ' ') return;
    out.push({ type: 'char', value: ' ' });
  };

  for (let index = 0; index < tokens.length; index += 1) {
    const token = tokens[index];

    if (isCssSpace(token)) {
      const prev = prevNonSpace(tokens, index);
      const next = nextNonSpace(tokens, index);
      if (!prev || !next) continue;
      if (isCssPunctuation(prev, '{};,>')) continue;
      if (isCssPunctuation(next, '{};,>')) continue;
      if (isCssPunctuation(prev, '+') && !inCalc()) continue;
      if (isCssPunctuation(next, '+') && !inCalc()) continue;
      if (isCssPunctuation(prev, ':') && inDeclaration()) continue;
      pushSpace();
      continue;
    }

    if (token.type === 'string') {
      out.push(token);
      prelude += token.value;
      continue;
    }

    const ch = token.value;

    if (ch === '{') {
      dropTrailingSpace(out);
      blocks.push(cssBlockKind(prelude));
      out.push(token);
      prelude = '';
      continue;
    }

    if (ch === '}') {
      dropTrailingSpace(out);
      out.push(token);
      blocks.pop();
      prelude = '';
      continue;
    }

    if (ch === ';') {
      dropTrailingSpace(out);
      const next = nextNonSpace(tokens, index);
      // Последняя `;` перед `}` и повторные `;` в блоке не нужны
      if (!isCssPunctuation(next, '};')) out.push(token);
      prelude = '';
      continue;
    }

    if (ch === ',' || ch === '>' || ch === '+') {
      if (ch !== '+' || !inCalc()) dropTrailingSpace(out);
      out.push(token);
      prelude += ch;
      continue;
    }

    if (ch === ':') {
      out.push(token);
      prelude += ch;
      continue;
    }

    if (ch === '(') {
      // calc(...) распознаём по имени функции перед скобкой;
      // -webkit-calc тоже считаем calc, чтобы не сломать пробелы вокруг +
      parens.push(lastIdentifier(out).endsWith('calc'));
      out.push(token);
      prelude += ch;
      continue;
    }

    if (ch === ')') {
      out.push(token);
      parens.pop();
      prelude += ch;
      continue;
    }

    out.push(token);
    prelude += ch;
  }

  dropTrailingSpace(out);
  return out;
}

// Публичная функция CSS-минификатора: комментарии, пробелы, пунктуация.
// Возвращает пустую строку для пустого входа; результат детерминирован.
function minifyCss(css) {
  if (typeof css !== 'string' || !css) return '';
  const withoutComments = stripCssComments(css);
  const collapsed = collapseCssWhitespace(withoutComments);
  if (!collapsed) return '';
  const tokens = cleanCssTokens(tokenizeCss(collapsed));
  return tokens.map((token) => token.value).join('').trim();
}

// Хвостовой //-комментарий в строке кода: ищем // вне строк '...' / "...".
// Экранированные кавычки и символы внутри строк не считаем комментарием.
// Требуем пробел перед //: так регэкспы вроде /[//]/ не примутся за комментарий,
// а реальные хвостовые комментарии в проекте всегда идут через пробел.
function stripTrailingJsComment(line) {
  let quote = '';

  for (let index = 0; index < line.length; index += 1) {
    const ch = line[index];

    if (quote) {
      if (ch === '\\' && index + 1 < line.length) {
        index += 1;
        continue;
      }
      if (ch === quote) quote = '';
      continue;
    }

    if (ch === '"' || ch === "'" || ch === '`') {
      quote = ch;
      continue;
    }

    if (ch === '/' && line[index + 1] === '/' &&
        (index === 0 || /\s/.test(line[index - 1]))) {
      return line.slice(0, index).replace(/[ \t]+$/, '');
    }
  }

  return line;
}

// JS-минификатор нарочно консервативный: без парсера опасно трогать
// строки кода и переводы строк (ASI, regex, строковые литералы).
// Убираем блочные комментарии, занимающие целые строки, строки-комментарии
// `//`, хвостовые `//` вне строк, ведущие отступы и пустые строки.
function minifyJs(js) {
  if (typeof js !== 'string' || !js) return '';

  // В проекте шаблонных строк нет; если появятся — не рискуем построчным
  // минификатором и возвращаем исходник как есть: семантика важнее байтов.
  if (js.includes('`')) return js;

  const lines = js.replace(/\r\n?/g, '\n').split('\n');
  const out = [];
  let inBlockComment = false;

  for (const line of lines) {
    const trimmed = line.trim();

    if (inBlockComment) {
      const end = line.indexOf('*/');
      if (end === -1) continue;
      inBlockComment = false;
      // Если после закрытия комментария на строке остался код — сохраняем его
      // и тоже безопасно снимаем хвостовой //-комментарий
      const rest = stripTrailingJsComment(line.slice(end + 2).trim());
      if (rest) out.push(rest);
      continue;
    }

    if (!trimmed) continue;

    // Строка целиком — однострочный комментарий
    if (trimmed.startsWith('//')) continue;

    // Блочный комментарий в начале строки: если он занимает строку целиком,
    // удаляем её; если многострочный — пропускаем до строки с `*/`.
    if (trimmed.startsWith('/*')) {
      const open = line.indexOf('/*');
      const end = line.indexOf('*/', open + 2);
      if (end === -1) {
        inBlockComment = true;
        continue;
      }
      const rest = stripTrailingJsComment(line.slice(end + 2).trim());
      if (rest) out.push(rest);
      continue;
    }

    // Строку кода не меняем по смыслу: убираем ведущие пробелы/табы
    // и безопасный хвостовой //-комментарий вне строк.
    out.push(stripTrailingJsComment(line).replace(/^[ \t]+/, ''));
  }

  return out.join('\n');
}

module.exports = { minifyCss, minifyJs };
