# -*- coding: utf-8 -*-
r"""tests for check_mathjax：MathJax/Obsidian/Typora 不兼容写法检测。

钉住行为：
  * \tag 在 aligned/gathered/split/array 等内容环境内 → 报（MathJax 禁止）
  * \tag 在 $$ 顶层（不在任何环境内）→ 不报（合法）
  * blockquote（> $$ / > \begin{aligned}）前缀不影响判定
  * 环境闭合后（\end{aligned} 之后的 \tag）→ 不报
  * 非数学正文里的 \tag 文本 → 不报（只扫 $$ 块内）
  * KaTeX 容忍而 MathJax 禁止 → 本检测与 check_katex 互补，不重复其职责
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))), 'verify', 'format_verify', 'script'))
from check_mathjax import format_control_chars, main, scan_text, scan_control_chars  # noqa: E402


def test_tag_inside_aligned_flagged():
    text = r"""
$$
\begin{aligned}
a &= b \\
c &= d
\tag{21.6}
\end{aligned}
$$
"""
    p = scan_text(text)
    assert len(p) == 1, p
    assert p[0][1] == 'aligned'


def test_tag_after_aligned_ok():
    text = r"""
$$
\begin{aligned}
a &= b \\
c &= d
\end{aligned}
\tag{21.6}
$$
"""
    assert scan_text(text) == []


def test_tag_top_level_ok():
    text = "$$\n\\frac{1}{2}=\\frac{2}{4}. \\tag{3.1}\n$$"
    assert scan_text(text) == []


def test_blockquote_prefix_handled():
    text = r"""
> $$
> \begin{aligned}
> a &= b \tag{5.1}
> \end{aligned}
> $$
"""
    p = scan_text(text)
    assert len(p) == 1 and p[0][1] == 'aligned', p


def test_gathered_and_split_flagged():
    for env in ('gathered', 'split', 'cases', 'array', 'pmatrix'):
        text = "$$\\begin{%s}\na\n\\tag{1}\n\\end{%s}$$" % (env, env)
        p = scan_text(text)
        assert len(p) == 1 and p[0][1] == env, (env, p)


def test_prose_tag_ignored():
    # \tag 出现在非 $$ 块的普通文本里不算
    assert scan_text("正文里写 \tag{1} 只是文字，不是公式。\n") == []


def test_two_display_blocks():
    text = r"""
$$
\begin{aligned}
a \tag{1}
\end{aligned}
$$
正常段落。
$$
b \tag{2}
$$
"""
    p = scan_text(text)
    assert len(p) == 1 and p[0][1] == 'aligned', p


def test_literal_tab_inside_inline_math_flagged():
    # 2026-12-27 实测：\tau 的反斜杠被误转义为 TAB，KaTeX 把 "$<TAB>au$" 当普通文本渲染
    line = '此外，若 $x \\in \\partial U$ 则 $\tau \\equiv 0$，从而'
    p = scan_control_chars(line)
    assert len(p) == 1 and p[0][0] == 1, p


def test_literal_tab_inside_display_math_flagged():
    text = '$$\nL \\colon \\mathcal{A} \to \\mathcal{B}\n$$'
    p = scan_control_chars(text)
    assert len(p) == 1 and p[0][0] == 2, p


def test_literal_tab_outside_math_ok():
    # 正文缩进/表格制表符不判
    assert scan_control_chars('列一\t列二，正文 $x \\to y$。') == []


def test_proper_backslash_commands_ok():
    assert scan_control_chars(r'若 $x \in \partial U$ 则 $\tau \equiv 0$，且 $\theta \wedge \tau = 0$。') == []


def test_display_keeps_control_chars_at_line_edges_and_in_quotes():
    for prefix in ('', '> ', '> > '):
        for expr in ('\tau', 'x\t', '\t', '\theta > 0', '\rho(x)'):
            text = '\r\n'.join(prefix + part for part in ('$$', expr, '$$'))
            assert scan_control_chars(text) == [(2, expr)]
    assert not scan_control_chars('\t$$\r\n\\tau\r\n\t$$\r\n')


def test_math_controls_survive_line_splitting_and_file_reads(tmp_path, capsys):
    for code in (0, 9, 11, 12, 13, 28, 29, 30, 31):
        text = '\ufeff$$\r\nx=' + chr(code) + 'ho(y)\r\n$$\r\n'
        path = tmp_path / 'test.md'
        path.write_bytes(text.encode('utf-8'))
        assert main([str(path)]) == 1
        output = capsys.readouterr().out
        assert 'test.md:2 ' in output and 'U+%04X' % code in output
    path.write_bytes(b'$$\r\nx=\\rho(y)\r\n$$\r\n')
    assert main([str(path)]) == 0


def test_only_paired_unescaped_dollars_delimit_math():
    assert scan_control_chars('Cost \\$5, with $\tau>0$.') == [(1, '\tau>0')]
    assert scan_control_chars('Cost \\$5\tper item, with $x=1$.') == []
    assert scan_control_chars('Cost $5\tper item.') == []
    assert scan_control_chars('Text $x\\$y\tz$') == [(1, 'x\\$y\tz')]
    assert scan_control_chars('Text \\\\$\tau$') == [(1, '\tau')]


def test_code_and_single_line_display_do_not_leak_state():
    text = ('``$x\ty$`` and `$` plus $x=1$\n'
            '> ```text\n> $$\n> $x\ty$\n> ```\n'
            '~~~\n$x\ty$\n~~~\n'
            '$$x=1$$\nColumn A\tColumn B\n'
            '$x$$\tau$\n$$\nx\ty\n$$\n'
            '$$x\tz$$\nA\tB\n`$y` then $\theta$')
    assert scan_control_chars(text) == [(11, '\tau'), (13, 'x\ty'), (15, 'x\tz'), (17, '\theta')]


def test_diagnostics_only_name_controls_in_math():
    hits = scan_control_chars('A\tB and $x\x07lpha$ and $\x08eta$.')
    assert hits == [(1, 'x\x07lpha'), (1, '\x08eta')]
    detail = '\n'.join(format_control_chars('demo.md', hits))
    assert 'U+0009' not in detail and 'U+0007' in detail and 'U+0008' in detail


def test_environment_and_tag_order_in_one_line_and_code_fences():
    block = r"$$\begin{aligned}x=y\tag{1}\end{aligned}$$"
    hits = scan_text("```tex\n" + block + "\n```\n" + block)
    assert len(hits) == 1 and hits[0][:2] == (4, 'aligned')
    assert not scan_text(r"$$\begin{aligned}x=y\end{aligned}\tag{1}$$")


def test_environment_tag_variants_and_comments():
    for tag in (r"\tag {1}", r"\tag*{1}", r"\tag*  {1}"):
        block = r"$$\begin {aligned}x=y" + tag + r"\end {aligned}$$"
        assert scan_text(block)[0][:2] == (1, "aligned")
    assert not scan_text(r"$$\begin{aligned}x\\tag{a}\end{aligned}$$")
    assert not scan_text("$$\n" + r"\begin{aligned} x=1\% % \tag{1}" + "\n" + r"\end{aligned}$$")


def test_cli_and_verify_share_lost_command_diagnostics(tmp_path, capsys):
    from verify.format_verify.script.format_verify import check_katex
    path = tmp_path / "chapter.md"
    path.write_text(r"$x+infty$", encoding="utf8")
    assert main([str(path)]) == 1
    line = capsys.readouterr().out.splitlines()[0]
    assert "infty" in line and line in check_katex(str(path))[1]
    path.write_text("$$\n" + r"x=1\% % infty" + "\n$$\n", encoding="utf8")
    assert main([str(path)]) == 0


def test_empty_directory_is_not_a_successful_math_check(tmp_path, monkeypatch):
    import pytest
    import check_katex
    for path in (tmp_path, tmp_path / "absent"):
        args = ["--dir", str(path)]
        assert main(args) == 2
        monkeypatch.setattr(sys, "argv", ["check_katex", *args])
        with pytest.raises(SystemExit) as result:
            check_katex.main()
        assert result.value.code == 2


def test_format_verification_skips_code_but_checks_real_math(tmp_path):
    from verify.format_verify.script.format_verify import check_katex
    path = tmp_path / 'mixed.md'
    for prefix in ("The literal `$50` and ", "```sh\nprintf '$5'\n```\n\nTake ",
                   r"At \$5 take ", r"Use ``the `$50` price`` and "):
        path.write_bytes((prefix + r"$\tau>0$.").replace('\n', '\r\n').encode())
        assert check_katex(str(path)) == (False, [])
    path.write_bytes(b'With `$50` and $x_i.\r\n')
    assert check_katex(str(path))[0]
