#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""check_mathjax.py — 检测 MathJax/Obsidian/Typora 不兼容的公式写法，以及公式内字面控制字符。

背景（2026-11-21）：skill 的公式校验链只跑 KaTeX（`check_katex.py` →
`katex_validate.js` → `require('katex')`），而 KaTeX **容忍** `\tag{}` 出现在
`aligned`/`gathered`/`split`/`array`/... 等**内容环境内部**；但 MathJax（Obsidian
与 Typora 默认引擎）明确禁止，直接报 `\tag not allowed in aligned environment`，
公式渲染成红色错误。于是出现「check_katex 绿 / 用户端红」的覆盖盲区。

本检测是**纯行形态扫描**（不依赖 node / KaTeX / MathJax 运行时），判定规则：

  1. 在一个 `$$...$$` display 块内维护环境栈（`\begin{X}` 入栈 / `\end{X}` 出栈）；
     `\tag{...}` 出现时若栈顶属于「内容环境」（aligned / gathered / split /
     cases / array / matrix 族 / smallmatrix / subarray / eqnarray / CD ...）——
     即 MathJax 禁止的位置——即报一条问题。栈顶为 display 顶层环境（equation /
     align / gather / multline 等）时不报（MathJax 允许）。
  2. 公式内部出现字面控制字符（尤其 U+0009 TAB）即报阻断。成因：LaTeX 命令的
     反斜杠被误当转义字符，如 `\tau` → `<TAB>au`、`\to` → `<TAB>o`、
     `\theta` → `<TAB>heta`；KaTeX 把残下来的 `au`/`o`/`heta` 当普通文本渲染，
     不报错，故 `verify --all` 全绿仍可能漏拦交付级渲染损坏（2026-12-27 实测
     Etingof 附录A L415 与 Evans SDE ch6 L476/L616 共 4 处）。

🔴 与 check_katex 的分工：check_katex 负责 KaTeX 真实渲染（非法命令 / 括号不匹配 /
定界符等），本脚本专门补 MathJax 与 KaTeX 的**行为差异**（tag 位置）以及
KaTeX 对字面控制字符的**静默容忍**，二者互补。
format_verify 的 check_katex() 会调用本脚本并把结果并入 katex_errors，
因此 `verify --all` 自动覆盖；也可独立运行：

    python verify/format_verify/script/check_mathjax.py <file.md> [<file2.md> ...]
    python verify/format_verify/script/check_mathjax.py --dir <book_dir>

退出码 0 = 无问题，1 = 发现问题，2 = 用法/读取错误。
"""
import os
import re
import sys

# MathJax: \tag only allowed at display top level; forbidden inside these envs.
BAD_ENVS = frozenset({
    'aligned', 'alignedat', 'gathered', 'split', 'cases',
    'array', 'matrix', 'pmatrix', 'bmatrix', 'vmatrix', 'Vmatrix',
    'smallmatrix', 'subarray', 'eqnarray', 'eqnarray*', 'CD',
})
_ENV_OR_TAG = re.compile(r'\\\\|\\(begin|end)\s*\{\s*([^\s{}]+)\s*\}|\\tag\*?\s*\{')
_ESCAPE_OR_COMMENT = re.compile(r'\\.|%')
_CTRL = re.compile(r'[\x00-\x09\x0b-\x1f]')
_QUOTE = re.compile(r'^(?: *> ?)+')
_FENCE = re.compile(r'[ \t]*(`{3,}|~{3,})')
# 先消费转义对与成对的行内代码。\\$ 中的 $ 仍是定界符，\$ 中的不是。
_TOKEN = re.compile(r'\\.|(?<!`)(`+)(?!`).*?(?<!`)\1(?!`)|\$')


def mask_inline_literals(line, *, code=" "):
    """在散文检查分隔公式前，先屏蔽代码和转义的美元符号。"""
    if '`' not in line and '\\$' not in line:
        return line
    return _TOKEN.sub(lambda m: code if m[1] else ' ' if m[0] == '\\$' else m[0], line)


def iter_math_fragments(text, *, include_unpaired=False):
    """产出 (行号, 显示块序号或 0, 公式原文)。仅定界符计数时以 -1 标记未闭合行内式。"""
    for ln, block, expr in _math_events(text, include_unpaired=include_unpaired):
        if expr is not None:
            yield ln, block, expr


def _math_events(text, *, include_unpaired=False, boundaries=False):
    """When requested, also emit None at display delimiters and fenced code lines."""
    fence = None
    block = 0
    display = False
    for ln, raw in enumerate(text.lstrip('\ufeff').replace('\r\n', '\n').split('\n'), 1):
        line = _QUOTE.sub('', raw)
        if not display:
            match = _FENCE.match(line)
            if fence:
                if match and match[1].startswith(fence) and not line[match.end():].strip():
                    fence = None
                if boundaries:
                    yield ln, 0, None
                continue
            if match and (match[1][0] != '`' or '`' not in line[match.end():]):
                fence = match[1]
                if boundaries:
                    yield ln, 0, None
                continue
        # 定界行的缩进在公式外。其余行保留行首和行末控制字符。
        if line.strip(' \t') == '$$':
            if not display:
                block += 1
            display = not display
            if boundaries:
                yield ln, block, None
            continue

        start = 0 if display else None
        pos = 0
        while (token := _TOKEN.search(line, pos)):
            pos = token.end()
            if token[0] != '$':
                continue
            # $x$$y$ 中间先闭合行内式，剩下的 $ 再开启下一式。
            if not display and start is not None:
                yield ln, 0, line[start:token.start()]
                start = None
            elif line.startswith('$', pos):
                pos += 1
                if display:
                    yield ln, block, line[start:token.start()]
                    start = None
                else:
                    block += 1
                    start = pos
                display = not display
                if boundaries:
                    yield ln, block, None
            elif not display:
                start = pos
        if display:
            yield ln, block, line[start:]
        elif include_unpaired and start is not None:
            yield ln, -1, line[start:]


_TEX_WORDS = re.compile(
    r'(?<![A-Za-z\\])(?:infty|leqslant|geqslant|cdots|ldots|varphi|varepsilon|'
    r'epsilon|rightarrow|Rightarrow|dprime|subseteq|cdot|leq|geq|neq|quad|'
    r'(?:begin|end|frac|mathbf|mathbb|mathrm|sqrt)(?=\s*\{)|'
    r'(?:lim|sum|int)(?=\s*_)|left(?=\s*[(|{])|right(?=\s*[)|}]))(?![A-Za-z])')
_TEX_LITERAL = re.compile(r'\\(?:text\w*|operatorname\*?|mathrm|mbox|verb)\s*\{(?:[^{}]|\{[^{}]*\})*\}')


def _before_comment(expr):
    """Only an unescaped percent sign starts a TeX comment."""
    if "%" in expr:
        for token in _ESCAPE_OR_COMMENT.finditer(expr):
            if token[0] == "%":
                return expr[:token.start()]
    return expr


def lost_command_problems(text):
    """KaTeX accepts stripped command names as products of ordinary letters."""
    if not _TEX_WORDS.search(text):
        return
    reported = set()
    for ln, _, expr in iter_math_fragments(text):
        if ln in reported:
            continue
        code = _TEX_LITERAL.sub(" ", _before_comment(expr))
        words = _TEX_WORDS.findall(code)
        if not words:
            continue
        # A lone English word or variable name is weak evidence. Require a
        # TeX-specific construction, a cluster or an unmistakable symbol.
        if (len(words) >= 2 or words[0] in {
                "begin", "end", "frac", "mathbf", "mathbb", "mathrm", "sqrt",
                "infty", "leqslant", "geqslant", "cdots", "ldots", "varphi",
                "varepsilon", "rightarrow", "Rightarrow", "dprime", "subseteq"}
                or re.search(r'!\s*(?:leq|geq|neq|cdot)\s*!|(?<!\\)epsilon\s*[}_^]', code)):
            reported.add(ln)
            yield ln, "公式疑似丢失命令反斜杠（%s），请对照原页核对变量和运算符" % "、".join(words[:5])


def display_context(lines):
    """Return zero-based code/display rows and the unclosed display's opening row."""
    hidden = set()
    opening = None
    text = "\n".join(s.rstrip("\r\n") for s in lines)
    for ln, block, expr in _math_events(text, boundaries=True):
        if expr is None:
            if block == 0:
                hidden.add(ln - 1)
            elif opening is None:
                opening = ln - 1
            else:
                if opening != ln - 1:
                    hidden.update(range(opening, ln))
                opening = None
    if opening is not None:
        hidden.update(range(opening, len(lines)))
    return hidden, opening


def count_inline_dollars(text):
    """计算非代码、非展示块里的未转义美元符号，保留未配对标记。"""
    return sum(2 if block == 0 else 1
               for _, block, _ in iter_math_fragments(text, include_unpaired=True)
               if block <= 0)


def scan_text(text):
    r"""返回 [(行号1基, 环境名, 源码片段)]，按出现顺序检查环境与 \tag。"""
    problems = []
    stack = []
    active = None
    for ln, block, code in iter_math_fragments(text):
        if not block:
            continue
        if block != active:
            stack.clear()
            active = block
        for m in _ENV_OR_TAG.finditer(_before_comment(code)):
            if m[0] == r"\\":
                continue
            kind, env = m.groups()
            if kind == 'begin':
                stack.append(env)
            elif kind == 'end':
                if stack and stack[-1] == env:
                    stack.pop()
            elif stack and stack[-1] in BAD_ENVS:
                problems.append((ln, stack[-1], code[:80]))
    return problems


def scan_control_chars(text):
    """只返回命中控制字符的公式片段，不把同一行正文中的 TAB 计入诊断。"""
    if not _CTRL.search(text):
        return []
    return [(ln, code) for ln, _, code in iter_math_fragments(text) if _CTRL.search(code)]


def read_source(path):
    # 默认文本模式会在扫描之前把 \rho 误转义产生的孤立 CR 变成 LF。
    with open(path, 'r', encoding='utf-8-sig', errors='replace', newline='') as fh:
        return fh.read()


def scan_file(path):
    return scan_text(read_source(path))


def format_problems(path, problems):
    out = []
    for ln, env, code in problems:
        out.append('[mathjax] %s:%d \\tag 不允许在 %s 环境内（MathJax/Obsidian/Typora '
                   '报 "tag not allowed in %s environment"）；移到 \\end{%s} 之后: %s'
                   % (path, ln, env, env, env, code))
    return out


def format_control_chars(path, problems):
    out = []
    for ln, code in problems:
        codes = ' '.join('U+%04X' % ord(c) for c in dict.fromkeys(_CTRL.findall(code)))
        excerpt = _CTRL.sub(lambda m: '<U+%04X>' % ord(m[0]), code[:100])
        out.append('[math-ctrl] %s:%d 公式内含字面控制字符 %s，'
                   '请核对 \\tau、\\rho 等命令的反斜杠是否被误转义。%s' % (path, ln, codes, excerpt))
    return out


def source_problems(path, text):
    """独立命令和整章 F 层共用同一份诊断。"""
    return ([f"{path} L{ln} {reason}" for ln, reason in lost_command_problems(text)]
            + format_problems(path, scan_text(text))
            + format_control_chars(path, scan_control_chars(text)))


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("--help", "-h"):
        print(__doc__)
        return 0 if argv else 2
    files = []
    if argv[0] == '--dir':
        if len(argv) != 2:
            print('ERROR: --dir requires a directory path')
            return 2
        directory = argv[1]
        for root, _dirs, fnames in os.walk(directory):
            for fn in sorted(fnames):
                if fn.endswith('.md'):
                    files.append(os.path.join(root, fn))
    else:
        files = [p for p in argv if p != '--fix']
    if not files:
        print('[mathjax] 没有可校验的 Markdown 文件：%s' % ' '.join(argv))
        return 2
    total = 0
    for p in files:
        try:
            problems = source_problems(p, read_source(p))
        except OSError as exc:
            print('[mathjax] 读取失败 %s: %r' % (p, exc))
            return 2
        for line in problems:
            print(line)
        total += len(problems)
    if total:
        print('[mathjax] 共 %d 处公式兼容、命令或控制字符问题' % total)
    return 1 if total else 0


if __name__ == '__main__':
    sys.exit(main())
