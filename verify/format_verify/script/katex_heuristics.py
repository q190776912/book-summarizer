import os
import sys
from pathlib import Path

for _c in [Path(__file__).resolve(), *Path(__file__).resolve().parents]:
    if (_c / "SKILL.md").exists():
        _ROOT = str(_c)
        break
else:
    _ROOT = str(Path(__file__).resolve().parents[2])
for _p in (_ROOT, os.path.join(_ROOT, "lib")):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import lib.boot as _boot
_boot.setup()

import os, sys

import re
import html
import warnings
from check_mathjax import display_context, mask_inline_literals

BAD_MACRO_PATTERNS = [
    (r'\\bigl\(\s*\\(sup|inf)\s*\\\{', r'\bigl(\sup\{ / \bigl(\inf\{ — KaTeX 不支持，改用 \sup\{ 或 \bigl(\sup_{…}'),
    (r'\\left\.\\frac', r'\left.\frac{}{}\right|_{} — KaTeX 级联失败，改用 \dfrac{}{}\bigr|_{}'),
]


# Characters that only appear inside commutative diagrams / math rendered as
# ASCII/Unicode art (never in real source code). Used to detect the
# anti-pattern of wrapping formulas/diagrams in ``` code fences.
_FENCE_MATH_SIGNS = ('→', '↓', '←', '↑', '⇒', '↘', '↗', '↔', '⟶', '⟹',
                      '─', '│', '╲', '╳', '┼', '├', '┤', '┐', '└', '┌', '┘')
_FENCE_MATH_TOKENS = ('\\begin', '@>', '@V', '@|', '@AAA', '@<<', '@=',
                      '-->', '<--', '---->', '<----', '-|->', '--|>',
                      '=|>')


# Pass 1c: raw Unicode math arrows / relation glyphs are FORBIDDEN outside
# math mode (writing-rules.md rule #8). They must be written as KaTeX commands:
#   ↪ \hookrightarrow   ↠ \twoheadrightarrow   ↦/↣ \mapsto   → \to
#   ⇒ \implies / \Rightarrow   ⇔ \iff   ≅ \cong
RAW_MATH_ARROWS = ('↪', '↠', '↦', '↣', '→', '⇒', '⇔', '⇐', '⇎', '⇏',
                   '⇉', '↤', '↥', '↮', '↝', '↺', '↻', '⟶', '⟼', '⟻',
                   '⤇', '⤊', '≅')


def _strip_math_and_code(line, in_fence, in_display):
    """Remove $...$ / $$...$$ spans and code from a line so remaining text can
    be scanned for raw Unicode arrows. Returns (stripped_text, in_fence,
    in_display). Lines inside code fences or display math return ''.

    IMPORTANT: inline $...$ spans are stripped BEFORE display-math detection.
    Otherwise two adjacent inline spans such as  $\\mathrm{RP}$$^{24}$  form a
    spurious `$$` substring that corrupts the multi-line display-math parity
    tracker (every following `$$` block gets mis-classified and its content
    wrongly scanned for naked LaTeX commands). Standalone `$$` display
    delimiters (on their own line, possibly blockquote-prefixed) are protected
    from inline stripping so they still toggle the display-math state.
    """
    ls = line.strip()
    if ls.startswith('```'):
        return '', (not in_fence), in_display
    if in_fence:
        return '', in_fence, in_display
    line = mask_inline_literals(line)
    # --- Normalise LaTeX \(...\) / \[...\] math delimiters (valid math mode) ---
    # These ARE math and must not be scanned for "naked commands" / raw arrows.
    # Single-line \[...\] is stripped directly. Remaining standalone \[ / \]
    # (one per line, possibly multiline display math) are rewritten to $$ so the
    # display-math state machine below handles them. Inline \(...\) is stripped
    # directly. Without this, every \command inside \(...\)/\[...\] is falsely
    # flagged as a "naked LaTeX command outside math mode".
    line = re.sub(r'\\\[.*?\\\]', ' ', line)
    line = line.replace('\\[', '$$').replace('\\]', '$$')
    line = re.sub(r'\\\(.*?\\\)', ' ', line)
    # Protect standalone display-math delimiters (strict convention: `$$` alone
    # on the line, optionally `> `-prefixed) from inline-$ stripping, so they
    # keep toggling the display-math state and are not consumed as inline math.
    is_standalone_disp = bool(
        re.match(r'^\s*>\s*\$\$\s*$', line) or re.match(r'^\s*\$\$\s*$', line))
    if is_standalone_disp:
        line = line.replace('$$', '\x00D\x00', 1)
    # Also protect single-line $$...$$ display math from inline-$ stripping
    # Pattern: $$...$$ on the same line (not standalone)
    line = re.sub(r'\$\$[^$]+\$\$', lambda m: '\x00D\x00' + m.group()[2:-2] + '\x00D\x00', line)
    # Strip inline $...$ first so the subsequent display-math
    # detection only sees genuine `$$` delimiters (not adjacent-inline `$$`).
    line = re.sub(r'\$[^$]*\$', ' ', line)
    # Restore protected display delimiters.
    # \x00D\x00 is a 3-char marker: NUL + 'D' + NUL
    line = line.replace('\x00D\x00', '$$')
    # handle $$ display math (possibly multi-line)
    # Use chr(36)+chr(36) to avoid Python escape interpretation of $$
    dd = chr(36) + chr(36)
    n = line.count(dd)
    if in_display:
        if n % 2 == 1:
            in_display = False
            line = line.split(dd, 1)[1] if dd in line else ''
        else:
            return '', in_fence, in_display
    else:
        if n % 2 == 1:
            in_display = True
            line = line.split(dd, 1)[0]
        elif n >= 2:
            line = re.sub(r'\$\$.*?\$\$', ' ', line)
    return line, in_fence, in_display


def find_raw_arrow_errors(lines):
    """Pass 1c: flag raw Unicode math arrows outside math mode."""
    errs = []
    in_fence = False
    in_display = False
    for i, line in enumerate(lines, 1):
        text, in_fence, in_display = _strip_math_and_code(
            line, in_fence, in_display)
        if not text:
            continue
        bad = [ch for ch in RAW_MATH_ARROWS if ch in text]
        if bad:
            errs.append(
                f'line {i}: raw Unicode math arrow(s) {"".join(bad)} outside '
                f'math mode — use KaTeX ($\\hookrightarrow$, $\\to$, '
                f'$\\cong$, ...) per writing-rules.md rule #8')
    return errs


_NAKED_CMD_RE = re.compile(r'\\[A-Za-z]{2,}')


def find_naked_command_errors(lines):
    """Pass 1d: flag LaTeX commands (\\mathrm, \\operatorname, \\mathbb, ...)
    appearing OUTSIDE math mode — they render as literal code, not formulas.
    Fix: wrap the whole math run in $...$."""
    errs = []
    in_fence = False
    in_display = False
    for i, line in enumerate(lines, 1):
        text, in_fence, in_display = _strip_math_and_code(
            line, in_fence, in_display)
        if not text:
            continue
        m = _NAKED_CMD_RE.search(text)
        if m:
            errs.append(
                f'line {i}: naked LaTeX command "{m.group(0)}" outside math '
                f'mode — wrap the formula in $...$ (it will not render '
                f'otherwise)')
    return errs


# Pass 1g: display-fence damage.  Three shapes, all invalid KaTeX and all
# repaired by format_verify Pattern 11 (`fix_katex.fix_display_fence_wrappers`):
#   * escaped fence   `\$\$`  — the block is not in math mode at all;
#   * doubled fence   `$$` repeated on adjacent lines with the same prefix —
#     the empty block shifts the pairing, so every later `\tag` lands "outside";
#   * a `$$` block body wrapped in an inline `$...$` — `$` is never legal
#     inside `$$...$$`.
# These are line-shape facts, so they are detectable WITHOUT rendering; doing
# it here keeps the defect visible in the F-layer report instead of surfacing
# only as a cascade of KaTeX parse errors (the shape that stayed invisible
# until a render was run).
_DF_PFX_RE = re.compile(r'^((?:>[ \t]*)*)(.*)$')


def _df_split(line):
    m = _DF_PFX_RE.match(line.rstrip('\r\n'))
    return (m.group(1), m.group(2)) if m else ('', line.rstrip('\r\n'))


def find_display_fence_damage_errors(lines):
    """Pass 1g: flag escaped / doubled / `$`-wrapped display fences."""
    errs = []
    n = len(lines)
    # 🔴 Fences are strictly alternating open/close, so only ODD occurrences
    # (1st, 3rd, …) OPEN a block.  The previous version re-ran the body scan
    # for EVERY `$$` line, including CLOSING fences: from a closing fence it
    # walked forward to the NEXT block's opening fence and treated all prose
    # in between (e.g. a standalone `$\blacksquare$` ending a proof) as
    # "block body" — reporting it as an inline-`$`-wrapped display block.  On
    # books that end proofs with `$\blacksquare$` (Lee) this fired on every
    # such line (24 false F-layer hits across 22 chapters) even though the md
    # had perfectly paired fences.  Skip closing fences entirely.
    _fence_no = 0
    for i, line in enumerate(lines):
        pfx, core = _df_split(line)
        if core.strip() == '\\$\\$':
            errs.append(
                f'line {i + 1}: display fence escaped as `\\$\\$` — the block '
                f'is not in math mode; restore `$$` (format_verify Pattern 11)')
            continue
        if core.strip() != '$$':
            continue
        _fence_no += 1
        if _fence_no % 2 == 0:
            continue          # closing fence — nothing to scan
        if i + 1 < n:
            p2, c2 = _df_split(lines[i + 1])
            if c2.strip() == '$$' and p2 == pfx:
                errs.append(
                    f'line {i + 1}: doubled display fence (`$$` repeated on the '
                    f'next line with the same prefix) — the empty block shifts '
                    f'fence pairing; collapse to one (format_verify Pattern 11)')
                continue
        j = i + 1
        while j < n and _df_split(lines[j])[1].strip() != '$$':
            j += 1
        for k in range(i + 1, min(j, n)):
            if not lines[k].strip():
                continue
            _pk, ck = _df_split(lines[k])
            s = ck.strip()
            if len(s) > 2 and s.startswith('$') and not s.startswith('$$') \
                    and s.endswith('$') and not s.endswith('$$') \
                    and s.count('$') == 2:
                errs.append(
                    f'line {k + 1}: `$$` block body wrapped in an inline '
                    f'`$...$` span — `$` is not legal inside `$$...$$` (KaTeX: '
                    f'"Can\'t use function \'$\' in math mode"); drop the inner '
                    f'`$` pair (format_verify Pattern 11)')
    return errs


# Pass 1e: a `$` at line start that swallowed a structural prefix, e.g.
#   `$> - \mu_*$ ...`  or  `$> (b) \mathbb Z_n$ ...`  or  `$- \mu:A\to B$ ...`
# This destroys the blockquote `>` marker / list bullet / item numbering
# (they get rendered INSIDE the formula). The prefix must stay outside `$`.
_SWALLOWED_PREFIX_RE = re.compile(
    r'^\$\s*(?:>\s*)?(?:[-*]\s+|\([A-Za-z0-9]\)\s+|\d+[.)]\s+)')


# ============================================================================
# Pass 1f (NEW, 2026-08-04): "character-type" formulas outside math mode
#   (writing-rules.md rule #17). ALL mathematical content MUST be rendered via
#   KaTeX ($...$ / $$...$$); it must NEVER appear as bare characters in the
#   running text. Two sub-cases:
#     (A) Raw Unicode math glyphs (Greek letters, operators, relations, sets,
#         ...). These are never legitimate prose in these summaries and must be
#         rewritten as KaTeX (e.g. σ -> $\sigma$, √ -> $\sqrt{}$, ∑ -> $\sum$).
#     (B) ASCII math written as plain text: probability/expectation operators
#         (Pr{ Pr( E[ Var( Cov( ...), single-letter function calls with a
#         math-like argument (X(t) p_k(n) f(x+y)), and variable+digit tokens
#         (x0 t1 y2) meaning a subscripted variable.
#   NOTE: superscript digits ² ³ are intentionally NOT enforced here (physical
#   units like km² would false-positive); they remain a documentation request.
# ============================================================================

# (A) Unicode math glyphs — high precision: essentially never prose.
BARE_MATH_GLYPHS = (
    # Greek (math variables / constants)
    'α', 'β', 'γ', 'δ', 'ε', 'ζ', 'η', 'θ', 'κ', 'λ', 'μ', 'ν', 'ξ',
    'π', 'ρ', 'σ', 'τ', 'φ', 'χ', 'ψ', 'ω',
    'Γ', 'Δ', 'Θ', 'Λ', 'Ξ', 'Σ', 'Φ', 'Ψ', 'Ω',
    # operators / relations
    '√', '∑', '∞', '≤', '≥', '≠', '≈', '≡', '×', '÷', '±', '∓',
    '∂', '∇', '∏', '∓',
    # set theory / logic / number sets
    '∪', '∩', '∈', '∉', '⊂', '⊆', '∀', '∃', '∅',
    'ℝ', 'ℕ', 'ℤ', 'ℂ',
)

# (B) probability / expectation / variance operators written bare.
# Lookbehind (?<![.\w]) excludes citation contexts like "1.7.E (...)" /
# "Exercise ... E (...)" where E is a label, not the expectation operator.
_PROB_OP_RE = re.compile(r'(?<![.\w])(?:Pr|E|Var|Cov)\s*[\(\[\{]')

# 🔴 …but a paren that opens an English WORD is a bilingual label gloss, not an
# operator argument: CN labels put the ordinal before the gloss — `**推论 E
# (Corollary)**` / `**引理 E (Lemma)**` — so the letter `E` sits right in front
# of `(Corollary)` and the old check demanded it be wrapped in `$…$`. The EN
# original (`**Corollary E**`) has no paren there ⇒ same document, two verdicts
# (Robinson 李代数 ch5/0010 + ch6/0047, 2026-09-28). Same "real English phrase ⇒
# prose" criterion _FUNC_CALL_RE already applies below; a genuine operator
# argument (`E (X ∪ Y)`, `\Pr{...}`) never starts with a ≥4-letter word.
_PROB_OP_GLOSS_RE = re.compile(r'\s*[A-Za-z]{4,}')

# (B) single-letter function call: name is ONE letter, arg is math-like.
# Lookbehind (?<![A-Za-z$0-9.]) excludes citation sub-refs like "1.7.H(c)",
# "2(a)", "Figure 3(b)" — these are label references, not math calls.
# 🔴 The class must also cover **accented LATIN letters**: a romanised name ending
# in one — `Cramér (1946)` (Lehmann ch5/0058, ch6/0022, ch7/0002), `Erdős (who died
# in 1996)` (Rosen ch10/0113) — put the ASCII tail letter right in front of the
# paren, so the old ASCII-only class read "Cramér (1946)" as a bare call `r (1946)`
# and writers corrupted the printed name into "Cramer" to get past the gate. Same
# forcing that `_VAR_DIGIT_RE` already documents for `[Hén76]`.
# 🔴 Deliberately NOT the full Unicode letter class: a corpus-wide scan (77 005 md,
# 2026-10-17) showed CJK/Greek precede a genuinely bare call 200+ times
# (`设f(x)` / `则T(x)` / `πo(X)`) — those ARE defects this check must keep catching.
# Relaxing to all letters would open a hole in every CN book. Latin-only delta:
# 11 matches dropped, 0 lines newly flagged, dropped prev-chars = {é, ő} only.
# Judgement test: verify/tests/test_rule17_latin_name_lookbehind.py
_FUNC_CALL_RE = re.compile(
    u'(?<![A-Za-z\\u00c0-\\u00d6\\u00d8-\\u00f6\\u00f8-\\u024f0-9.$])'
    u'([A-Za-z])\\s*\\(([^)]{0,25})\\)')

# (B) variable + subscript-digit token (x0 t1 y2 ...), standalone math variable.
# 🔴 The look-around classes are Unicode LETTER classes ([^\W\d_$\\] = letters plus
# the literal '$' / backslash we also want to exclude), NOT [A-Za-z]: a printed
# bibliography key like "[Hén76]" (Hénon) has an accented letter right before the
# digit run, and an ASCII-only lookbehind read "én76" as a bare "n7" variable —
# forcing writers to corrupt the citation into "[Hén 76]" to get past the gate
# (Robinson ch1 0085, 2026-09-27). Digits and '_' deliberately stay outside the
# class so "2x0" / "x_0" behave exactly as before.
_VAR_DIGIT_RE = re.compile(r'(?<![^\W\d_$\\])([a-z])\d(?![^\W\d_$])')

# words that legitimately precede a '(' in prose — never a math function call.
_LABEL_WORDS = (
    'Example', 'Section', 'Chapter', 'Theorem', 'Definition', 'Corollary',
    'Remark', 'Note', 'Figure', 'Part', 'Lemma', 'Proposition', 'Scholium',
    'Exercise', 'Hint', 'Appendix', 'Equation', 'See', 'If', 'When', 'Since',
    'Then', 'Proof', 'Random', 'Brown', 'Chapman', 'Kolmogorov', 'Schauder',
    'Haar', 'Bessel', 'Cauchy', 'Borel', 'Cantelli', 'Parseval', 'Optional',
    'Martingale', 'Brownian', 'Scholium',
)

# 🔴 中文侧同口径豁免（Robinson Lie 代数书 ch6/0054 实测）：中文没有空格分词，
# 上面 `pre.split()[-1]` 会把「（参见引理」整段读成一个 token，于是译文的交叉引用
# 「引理 A (10.3)」被报成裸函数调用，而印面原文 "Lemma A (10.3)" 放行 —— 同一结构
# 两语言判定必须一致。故补一条「紧邻前文以中文标签词收尾」的尾部匹配。
_LABEL_WORDS_CJK = (
    '定理与定义', '证明思路', '附录', '附注', '习题', '解答', '说明', '评注',
    '注记', '推论', '命题', '定理', '引理', '定义', '例题', '提示', '参见',
    '插图', '图表', '例', '图', '表', '节', '章', '式', '见', '注',
)
_CJK_LABEL_TAIL_RE = re.compile(
    r'(?:' + '|'.join(sorted(_LABEL_WORDS_CJK, key=len, reverse=True)) + r')'
    r'[（(：:，,、的]?\s*$')

# A bare `f (...)` is a cross-reference, not a math call, when a label word
# sits right in front of it — English words are space-delimited, Chinese is
# matched by tail suffix (see _CJK_LABEL_TAIL_RE above for why).
def _preceded_by_label_word(text, start):
    pre = text[max(0, start - 16):start]
    toks = pre.split()
    if toks and toks[-1].rstrip('(') in _LABEL_WORDS:
        return True
    return bool(_CJK_LABEL_TAIL_RE.search(text[:start]))


def find_bare_math_errors(lines):
    """Pass 1f: flag "character-type" formulas OUTSIDE math mode.

    Math must be rendered with KaTeX, never as bare characters. Detects:
      (A) raw Unicode math glyphs (σ √ ∑ ∞ ≤ ≥ π η Δ μ λ ...),
      (B) ASCII math as plain text (Pr{ X(t) p_k(n) x0 ...).
    Lines inside $...$ / $$...$$ / code fences are already stripped by
    _strip_math_and_code, so anything left is genuinely outside math mode.
    """
    errs = []
    in_fence = False
    in_display = False
    for i, line in enumerate(lines, 1):
        # Skip <img ...> lines entirely: alt-text is a descriptive caption, not
        # rendered markdown, so bare chars there are neither bugs nor renderable.
        if '<img' in line:
            continue
        text, in_fence, in_display = _strip_math_and_code(
            line, in_fence, in_display)
        if not text:
            continue
        # (A) Unicode math glyphs
        bad = [ch for ch in BARE_MATH_GLYPHS if ch in text]
        if bad:
            errs.append(
                f'line {i}: character-type formula — raw Unicode math glyph(s) '
                f'{"".join(bad)} outside math mode — wrap in $...$ / rewrite as '
                f'KaTeX (writing-rules.md rule #17)')
        # (B) probability / expectation / variance operators
        for m in _PROB_OP_RE.finditer(text):
            if _PROB_OP_GLOSS_RE.match(text[m.end():m.end() + 28]):
                continue      # bilingual label gloss `E (Corollary)` — prose
            errs.append(
                f'line {i}: character-type formula — bare operator '
                f'"{m.group(0).strip()}" outside math mode — write as '
                f'$\\Pr{{...}}$, $\\mathbb{{E}}[...]$, $\\operatorname{{Var}}(...)$ '
                f'(rule #17)')
        # (B) single-letter function call with math-like argument
        for m in _FUNC_CALL_RE.finditer(text):
            arg = m.group(2)
            # skip if the argument is a real English phrase (label-like)
            if re.search(r'[a-z]{4,}', arg):
                continue
            # skip if preceded by a label word (e.g. "Example (X(t)...")
            if _preceded_by_label_word(text, m.start()):
                continue
            # argument must look math-like (digit / _ / , | = < > ; ^ ± or 1-2 letters)
            if (re.search(r'[\d_,|=<>;^±]', arg)
                    or re.fullmatch(r'[A-Za-z]{1,2}', arg)):
                errs.append(
                    f'line {i}: character-type formula — bare function call '
                    f'"{m.group(0)}" outside math mode — wrap as ${m.group(0)}$ '
                    f'(rule #17)')
        # (B) variable + digit subscript token
        for m in _VAR_DIGIT_RE.finditer(text):
            errs.append(
                f'line {i}: character-type formula — bare variable '
                f'"{m.group(0)}" (variable+subscript) outside math mode — '
                f'write as ${m.group(0)[0]}_{m.group(0)[1]}$ (rule #17)')
    return errs



def find_swallowed_prefix_errors(lines):
    """Pass 1e: flag `$` that swallowed a blockquote/list/number prefix."""
    errs = []
    in_fence = False
    for i, line in enumerate(lines, 1):
        s = line.strip()
        if s.startswith('```'):
            in_fence = not in_fence
            continue
        if in_fence or s.startswith('$$'):
            continue
        if _SWALLOWED_PREFIX_RE.match(line):
            errs.append(
                f'line {i}: math `$` swallowed a structural prefix '
                f'(`>` / list bullet / item number) — move the prefix back '
                f'outside and open `$` at the math content: {line[:50]!r}')
    return errs


def _fence_looks_like_math(content):
    """True if a ``` ... ``` block's content is actually a formula/diagram
    that should have been written as $$ ... $$ (use \\begin{CD} for diagrams)."""
    if not content.strip():
        return False
    if any(ch in content for ch in _FENCE_MATH_SIGNS):
        return True
    if any(tok in content for tok in _FENCE_MATH_TOKENS):
        return True
    return False

# Pass 1k: Markdown emphasis crossing a $...$ math span.
#
# 🔴 这是渲染断裂，不是 KaTeX 语法问题：GitHub / VSCode / Obsidian 等渲染器
# 先跑 Markdown 的 emphasis 解析，`*` / `_` 在 `$...$` 内部被当成强调定界符，
# 把数学跨度劈成多段 DOM 文本节点，KaTeX auto-render 再也配不成对的 `$`。
# `katex_validate.js` 只把公式抽出来单独渲染（`F^*` 本身合法 KaTeX），
# 永远看不到 Markdown 层，故必须独立检测。
#
# 判据（校准：Lee ISM ch17 §1 命题 17.2 证明精确命中；全库 3898 文件无误报）：
#   渲染该行（无 math 插件）、剥掉标签后，若某个 `$...$` 的内容不再连续出现，
#   则是 emphasis 插进了公式内部。例：`$d(F^* \omega) = F^*(d\omega) = 0$`
#   同一行多个 `F^*` 配对成 `<em>`，公式被劈开。
#   `A_j` 单独出现安全（CommonMark intraword `_` 不成 emphasis），故不误报。
try:
    from markdown_it import MarkdownIt as _EmMarkdownIt
    _EM_MD = _EmMarkdownIt('commonmark')
except ImportError:  # pragma: no cover - graceful degradation
    _EM_MD = None

_EM_PUNCT = set('!"#$%&\'()*+,-./:;<=>?@[\\]^_`{|}~')
_EM_TAG_RE = re.compile(r'<[^>]+>')


def _em_unescape(s):
    """Undo CommonMark backslash-unescaping of ASCII punctuation."""
    out, i = [], 0
    while i < len(s):
        if s[i] == '\\' and i + 1 < len(s) and s[i + 1] in _EM_PUNCT:
            out.append(s[i + 1])
            i += 2
        else:
            out.append(s[i])
            i += 1
    return ''.join(out)


def _em_math_spans(line):
    """Unescaped $...$ / $$...$$ span contents on a line."""
    out = []
    i, n = 0, len(line)
    while i < n:
        if line[i] == '\\':
            i += 2
            continue
        if line[i] == '$':
            dbl = line[i:i + 2] == '$$'
            op = 2 if dbl else 1
            j = i + op
            start = j
            closed = False
            while j < n:
                if line[j] == '\\':
                    j += 2
                    continue
                if line[j] == '$':
                    if dbl and line[j:j + 2] == '$$':
                        closed = True
                        break
                    if not dbl and line[j:j + 2] != '$$':
                        closed = True
                        break
                    if not dbl:
                        j += 2
                        continue
                j += 1
            if closed:
                out.append(line[start:j].strip())
            i = j + (2 if closed and dbl else 1) if closed else j
        else:
            i += 1
    return out


def _em_math_span_offsets(line):
    """(start, end) char offsets covering each $...$ / $$...$$ span incl. delimiters."""
    out = []
    i, n = 0, len(line)
    while i < n:
        if line[i] == '\\':
            i += 2
            continue
        if line[i] == '$':
            dbl = line[i:i + 2] == '$$'
            op = 2 if dbl else 1
            j = i + op
            closed = False
            while j < n:
                if line[j] == '\\':
                    j += 2
                    continue
                if line[j] == '$':
                    if dbl and line[j:j + 2] == '$$':
                        closed = True
                        break
                    if not dbl and line[j:j + 2] != '$$':
                        closed = True
                        break
                    if not dbl:
                        j += 2
                        continue
                j += 1
            if closed:
                out.append((i, j + (2 if dbl else 1)))
            i = j + (2 if closed and dbl else 1) if closed else j
        else:
            i += 1
    return out


def find_emphasis_math_errors(lines):
    """Pass 1k: flag lines where Markdown emphasis splits a math span.

    Returns [] when markdown-it is unavailable (graceful degradation — never
    crashes the verifier). With markdown-it present (both managed python and
    the pdfextract env ship it), this is exact.
    """
    if _EM_MD is None:
        return []
    errs = []
    for i, line in enumerate(lines, 1):
        if '$' not in line or ('*' not in line and '_' not in line):
            continue
        spans = _em_math_spans(line)
        if not spans:
            continue
        # Raw HTML lines (<img ... alt="$...$">) are HTML attributes, never
        # KaTeX math — out of scope. Check the source, since markdown-it turns
        # raw HTML into verbatim text we cannot compare against.
        if re.search(r'<(?:img|figure|table|div|span)\b', line):
            continue
        rendered = _EM_MD.render(line)
        # A line rendered wholly as a code block (<pre><code>) is displayed
        # verbatim — nothing is rendered as math in the first place, so it
        # cannot be an emphasis-vs-math collision.
        if '<pre>' in rendered or '<code>' in rendered:
            continue
        plain = html.unescape(_EM_TAG_RE.sub('', rendered))
        broken = []
        for c in spans:
            if not c:
                continue
            # HTML tags inside a span (<G>, (\le)-><a>, [x](y)-><a>) mean
            # markdown ate it as markup, not as emphasis — out of scope.
            if '<' in c or '>' in c or '](' in c:
                continue
            if _em_unescape(c) not in plain:
                broken.append(c)
        if broken:
            errs.append(
                f'line {i}: Markdown emphasis (`*` / `_`) splits a $...$ math '
                f'span before KaTeX renders (formula shows literally): '
                f'{broken[0][:48]} — use \\ast / braced subscripts in math')
    return errs


# Pass 1l: 粗体标记解析失败（`**` 渲染为字面文本）。
#
# 🔴 同属「Markdown 层断裂、KaTeX 单独渲染不可见」家族：CommonMark 侧翼规则下，
#   闭合 `**` 前是标点、后紧跟字母/CJK 时无法闭合（`)**A`、`：**若`）；
#   开启 `**` 前是 CJK 字母、后紧跟标点时无法开启（`称**（拟）…`）；`** ` 后带空格
#   也无法开启。渲染结果 = 粗体标签整段字面显示。
# 判据：段落级（兼容跨行粗体），数学跨度用「首字符+Mk+尾字符」占位（边界词类
#   与真实渲染一致），排除代码块 / 原始 HTML / `(**)` 案例标号 / `**数字` 难度
#   星标（Rosen 印刷原样）。命中后再逐行单独渲染复核，只报真凶行。
# 修法：闭合侧 `**` 后补空格 / 开启侧 `**` 前补空格 / 去掉开启 `**` 后多余空格；
#   正文内 `A*` 转义为 `A\*`。仅在临时副本上验证渲染结果，不自动改稿。

def _em_mask_math_bp(line):
    """Boundary-preserving math mask: first-char + Mk + last-char."""
    spans = _em_math_span_offsets(line)
    if not spans:
        return line
    out, last, k = [], 0, 0
    for a, b in spans:
        content = line[a:b]
        ph = (content[0] + f'M{k}' + content[-1]) if content else f'\x03M{k}\x03'
        if '*' in ph:
            ph = ph.replace('*', '\x02')
        out.append(line[last:a])
        out.append(ph)
        last = b
        k += 1
    out.append(line[last:])
    return ''.join(out)


def _em_paragraphs(lines):
    para, start = [], None
    for idx, ln in enumerate(lines):
        if ln.strip():
            if not para:
                start = idx
            para.append(ln)
        else:
            if para:
                yield start, para
                para = []
    if para:
        yield start, para


def _em_literal_bold(src):
    r = _EM_MD.render(src)
    # Do not interpret literal examples as broken markup. Inline code on
    # the same line must not suppress a real failure elsewhere in the text.
    visible = re.sub(r'<(?:pre|code)\b[^>]*>.*?</(?:pre|code)>', '', r, flags=re.S)
    if '**' in html.unescape(_EM_TAG_RE.sub('', visible)):
        return True
    # A single unescaped star in a term such as A* can consume one of the
    # closing markers. No literal ** remains. Verify by rendering a copy.
    if '<em>' in visible and '**' in src:
        escaped = re.sub(r'(?<=\w)\*(?![\w*])', r'\\*', src)
        return escaped != src and _EM_MD.render(escaped).count('<strong>') > r.count('<strong>')
    return False


_EM_HTML_RE = re.compile(r'^\s*(?:>\s*)*<(?:figure|table|div)\b', re.I)
_EM_CASE_LABEL_RE = re.compile(r'\(\*\*\)')
# difficulty-marker lines: every `**` is immediately followed by a digit
# (Rosen prints **27. as a difficulty star — faithful, not a bold marker)
_EM_ALL_DIFMARK_RE = re.compile(r'^(?:[^*]|\*\*(?=\d))*\*\*\d[^*]*(?:\*\*\d[^*]*)*$')


def find_bold_parse_failures(lines):
    """Pass 1l: flag literal markers and accidental emphasis in bold terms."""
    if not any('**' in ln for ln in lines):
        return []
    if _EM_MD is None:
        warnings.warn("缺少 markdown-it-py，已跳过 Markdown 粗体渲染检查", RuntimeWarning)
        return []
    # readlines() keeps a trailing '\n' per line; re-joining them for
    # paragraph rendering would insert blank lines between every pair,
    # splitting multi-line bold pairs and producing false failures.
    # Normalize line endings up front.
    lines = [x.rstrip('\r\n') for x in lines]
    disp, _ = display_context(lines)
    errs = []
    for start, para in _em_paragraphs(lines):
        idxs = [start + k for k, _ in enumerate(para)]
        cand = []
        for j, gi in enumerate(idxs):
            if gi in disp:
                continue
            ln = para[j]
            if _EM_HTML_RE.search(ln):
                continue
            # Backticks are punctuation. A space here would make **`code` fail.
            prose = mask_inline_literals(ln, code="`code`")
            ml = _EM_CASE_LABEL_RE.sub('(case)', _em_mask_math_bp(prose))
            # A deliberately escaped literal ** is allowed next to real bold.
            ml = re.sub(r'(?<!\\)(?:\\\*){2,}', '∗∗', ml)
            if '**' not in ml:
                continue
            if _EM_ALL_DIFMARK_RE.match(ml):
                continue        # `**` 只作 `**数字` 难度星标（印刷原样）
            cand.append((gi, ln, ml))
        if not cand:
            continue
        src = '\n'.join(x[2] for x in cand)
        if not _em_literal_bold(src):
            continue
        for gi, ln, ml in cand:
            if _em_literal_bold(ml):    # per-line re-check: culprit only
                errs.append(
                    f'line {gi + 1}: bold marker `**` fails to parse — check '
                    f'marker spacing and escape literal stars in prose (e.g. A\\*)')
    return errs


# Pass 1m: display-math $$ blocks — paragraph-level emphasis check.
#
# The three-line `$$` convention makes every display formula ONE Markdown
# paragraph. Bare `*` inside the block pairs across content lines exactly
# like inline math (e.g. `$$\nF^* \\omega\nG^* \\eta\n$$` -> <em> across the
# two content lines), splitting the formula before KaTeX renders. The
# line-based Pass 1k cannot see this (no $...$ pair on a single line), so
# display blocks are checked here at paragraph level.

_EM_TRAIL_BSLASH_RE = re.compile(r'\\+\s*$')
_EM_STRUCT_RE = re.compile(r'^(?:\s{0,3}(?:[-*+]\s|\d+[.)]\s|#)|\s{0,3}(?:=+|-+)\s*$)')


def _em_strip_bq(line):
    """Strip leading blockquote markers for $$ detection / span extraction."""
    return re.sub(r'^(?:\s*>+\s?)+', '', line)


def _em_dollar_spans(joined):
    """(start, end) offsets of $$...$$ span CONTENTS in a joined block text."""
    spans = []
    k, m = 0, len(joined)
    while k < m:
        if joined[k] == '\\':
            k += 2; continue
        if joined[k] == '$' and joined[k:k + 2] == '$$':
            e = k + 2
            while True:
                e = joined.find('$$', e)
                if e == -1:
                    break
                if joined[e - 1] == '\\':
                    e += 2; continue
                break
            if e == -1:
                break
            spans.append((k + 2, e))
            k = e + 2
        else:
            k += 1
    return spans


def find_display_block_emphasis_errors(lines):
    """Pass 1m: flag multi-line $$ blocks where Markdown emphasis splits the
    formula across content lines. [] when markdown-it unavailable."""
    if _EM_MD is None:
        return []
    # readlines() keeps a trailing '\n' per line; re-joining them for
    # paragraph rendering would insert blank lines between every pair,
    # splitting multi-line bold pairs and producing false failures.
    # Normalize line endings up front.
    lines = [x.rstrip('\r\n') for x in lines]
    errs = []
    i, n = 0, len(lines)
    while i < n:
        if _em_strip_bq(lines[i]).strip() != '$$':
            i += 1; continue
        j = i + 1
        while j < n and _em_strip_bq(lines[j]).strip() != '$$':
            j += 1
        if j >= n:
            i += 1; continue                       # unclosed: Pass 2c reports
        block = [_em_strip_bq(x) for x in lines[i:j + 1]]
        joined = '\n'.join(block)
        # structural markdown syntax (list markers / ATX headings) inside the
        # block restructures the text (eats `- `, numbers, `#`) — a different
        # root cause, not emphasis
        if any(_EM_STRUCT_RE.match(x) for x in block):
            i = j + 1
            continue
        spans = _em_dollar_spans(joined)
        if spans:
            rendered = _EM_MD.render(joined)
            if '<pre>' not in rendered and '<code>' not in rendered:
                plain = html.unescape(_EM_TAG_RE.sub('', rendered))
                # Markdown strips leading indentation of continuation lines,
                # so compare line-normalized (strip each line, drop blanks and
                # the bare $$ fence lines) — emphasis corruption still shows
                # because it deletes/changes non-whitespace characters.
                plain_lines = [x.strip() for x in plain.split('\n')]
                plain_lines = [x for x in plain_lines if x and x != '$$']
                plain_lines = [_EM_TRAIL_BSLASH_RE.sub('', x).strip()
                               for x in plain_lines]
                for a, b in spans:
                    content = joined[a:b].strip()
                    if not content or '<' in content or '>' in content:
                        continue
                    if '](' in content:
                        # `[x](y)` parses as a markdown link (eats `(y)` into
                        # href) — a different root cause, not emphasis
                        continue
                    cont_lines = [x.strip() for x in
                                  _em_unescape(content).split('\n')]
                    cont_lines = [x for x in cont_lines if x and x != '$$']
                    cont_lines = [_EM_TRAIL_BSLASH_RE.sub('', x).strip()
                                  for x in cont_lines]
                    if cont_lines != plain_lines:
                        errs.append(
                            'line %d: display-math $$ block: Markdown emphasis '
                            '(`*`) splits the formula across content lines '
                            '(shows literally): %s' % (i + 1, content[:48]))
        i = j + 1
    return errs
