#!/usr/bin/env node
// katex_validate.js — REAL KaTeX rendering check for book-summarizer markdown.
// Unlike check_katex.py (regex heuristic only), this actually renders every
// display ($$...$$) and inline ($...$) math block with KaTeX and reports any
// parse error at its source line. Catches genuine LaTeX syntax errors
// (unbalanced braces, unsupported commands, bad \\ usage, etc.) that the
// heuristic cannot see.
//
// Usage:  node katex_validate.js <markdown_file>  (use - for stdin)
// Exit 1 if any math block fails to render, else 0.
const katex = require('katex');
const fs = require('fs');

const file = process.argv[2];
if (!file) { console.error('Usage: node katex_validate.js <markdown_file>'); process.exit(2); }

const text = fs.readFileSync(file === '-' ? 0 : file, 'utf8');
const lines = text.split('\n');
const errors = [];

// Markdown-layer unescaping — RESTRICTED to `\_` only. The data pipeline
// escapes markdown-openable underscores as `\_`; a viewer whose Markdown
// emphasis scans across `$...$` spans unescapes them back to `_` before
// KaTeX auto-render, so the validator must do the same to check the real
// subscript semantics. Everything else (`\\[2pt]`, `\left\{`, `\right}`,
// `\$`) is LaTeX semantics that must reach KaTeX VERBATIM — unescaping
// those breaks `\\[2pt]` into `\[` and `\right\}` into `\right}`
// (regression measured: ch_fail 114 → 764).
function mdUnescape(s) {
  // `\_` inside \text{...} groups must stay escaped: bare `_` is invalid in
  // KaTeX text mode (Expected 'EOF', got '_').
  return s.replace(/\\text(?:rm|sf|tt|bf|it|normal|md)?\s*\{[^}]*\}|\\_/g,
    (m) => (m === '\\_' ? '_' : m));
}

function render(formula, display, line) {
  if (!formula.trim()) return;
  try {
    katex.renderToString(mdUnescape(formula), { throwOnError: true, displayMode: display, strict: false });
  } catch (e) {
    const head = formula.length > 60 ? formula.slice(0, 57) + '…' : formula;
    errors.push(`line ${line}: ${display ? '$$ ' : 'inline $ '}[${head}] :: ${e.message.split('\n')[0]}`);
  }
}

function checkInline(str, lineNo) {
  // Same escape and code-span rules as check_mathjax.iter_math_fragments.
  const tokens = /\\.|(?<!`)(`+)(?!`).*?(?<!`)\1(?!`)|\$/g;
  let start = -1;
  let match;
  while ((match = tokens.exec(str)) !== null) {
    if (match[0] !== '$') continue;
    if (start !== -1) {
      render(str.slice(start, match.index), false, lineNo + 1);
      start = -1;
    } else if (str[tokens.lastIndex] === '$') {
      tokens.lastIndex++;
    } else {
      start = tokens.lastIndex;
    }
  }
  if (start !== -1) {
    const head = str.slice(start, start + 60) + (str.length - start > 60 ? '…' : '');
    errors.push(`line ${lineNo + 1}: inline $ : UNPAIRED $ (no closing delimiter) :: [${head}]`);
  }
}

let mode = 'text';
let fence = null;
let buf = [];
let startLine = -1;

for (let idx = 0; idx < lines.length; idx++) {
  const raw = lines[idx];
  const s = raw.replace(/^(?:>\s*)+/, '');     // strip all blockquote levels for boundary detection
  if (mode === 'text') {
    const marker = s.trim().match(/^(`{3,}|~{3,})(.*)$/);
    if (fence) {
      if (marker && marker[1].startsWith(fence) && !marker[2].trim()) fence = null;
      continue;
    }
    if (marker && (marker[1][0] !== '`' || !marker[2].includes('`'))) {
      fence = marker[1];
      continue;
    }
    if (s.trim() === '$$') {
      mode = 'block'; buf = []; startLine = idx + 1;
    } else if (s.trim().startsWith('$$') && s.trim().endsWith('$$') && s.trim().length > 4) {
      render(s.trim().slice(2, -2).trim(), true, idx + 1);
    } else {
      checkInline(raw, idx);
    }
  } else { // block mode
    if (s.trim() === '$$') {
      render(buf.join('\n').trim(), true, startLine);
      mode = 'text'; buf = [];
    } else {
      buf.push(raw.replace(/^(?:>\s*)+/, '')); // strip all blockquote levels from content
    }
  }
}

if (mode === 'block') {
  errors.push('line ' + startLine + ': unclosed display math ($$)');
}
if (errors.length) {
  console.log('KATEX RENDER ERRORS:');
  errors.forEach(e => console.log('  ' + e));
  process.exitCode = 1;
} else {
  console.log('KATEX RENDER OK');
}
