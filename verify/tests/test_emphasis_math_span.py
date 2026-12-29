r"""Regression: Markdown emphasis crossing a $...$ math span must be caught.

Real incident: Lee Introduction to Smooth Manifolds, Ch17 §1 Prop 17.2 proof,
line 62:  multiple bare `F^*` on one line pair into <em>, splitting the
$d(F^* \omega) = F^*(d\omega) = 0$ span; KaTeX auto-render then shows the
formula literally. check_katex's isolated-LaTeX render could not see it.
"""
import os
import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve()
for _c in [_HERE, *_HERE.parents]:
    if (_c / 'SKILL.md').exists():
        _ROOT = _c
        break
sys.path.insert(0, str(_ROOT / 'verify' / 'format_verify' / 'script'))

from katex_heuristics import (  # noqa: E402
    find_emphasis_math_errors,
    find_bold_parse_failures,
    find_display_block_emphasis_errors,
)


def _disp_errs(lines):
    return find_display_block_emphasis_errors(lines)


def _errs(text):
    return find_emphasis_math_errors(text.split('\n'))


def _bold_errs(text):
    return find_bold_parse_failures(text.split('\n'))


def test_bare_asterisks_pair_across_math_spans_is_detected():
    line = (r'> 1. **The map descends.** If $\omega$ is closed, then '
            r'$d(F^* \omega) = F^*(d\omega) = 0$, so $F^* \omega$ is closed.')
    errs = _errs(line)
    assert errs and 'emphasis' in errs[0] and 'line 1' in errs[0]


def test_ast_form_is_clean():
    line = (r'> 1. **The map descends.** If $\omega$ is closed, then '
            r'$d(F^{\ast} \omega) = F^{\ast}(d\omega) = 0$, so $F^{\ast} \omega$.')
    assert _errs(line) == []


def test_single_underscore_subscript_is_not_a_false_positive():
    # CommonMark intraword underscore does not open emphasis.
    assert _errs(r'Let $A_j$ be a module and $B_k$ another one.') == []


def test_pairing_underscore_across_spans_is_detected():
    line = (r'Let $\operatorname{Hom}_\Lambda(A, B)$ denote the group; '
            r'note $\operatorname{Hom}_\Lambda(A, B)$ is not a module.')
    assert _errs(line)


def test_no_math_no_error():
    assert _errs('Plain **bold** and _italic_ prose, no math.') == []


def test_escaped_asterisk_is_clean():
    # \* is escaped for Markdown; here written as \ast which KaTeX accepts.
    assert _errs(r'$F^{\ast}\omega$ and $G^{\ast}\eta$') == []


# ---- Pass 1l: bold marker fails to parse (renders literally) ----

def test_bold_close_before_letter_fails_and_is_detected():
    # `)**A` cannot close (preceded by punctuation, followed by alnum)
    line = '**Definition 1.1.1 (Chain Complex)**A chain complex $C_{\\bullet}$ of $R$-modules.'
    errs = _bold_errs(line)
    assert errs and 'bold marker' in errs[0]


def test_bold_close_before_cjk_letter_fails_and_is_detected():
    line = '**引理 20.5.1：**若 $A \\subset W$ 是开集，则存在 $C$。'
    assert _bold_errs(line)


def test_bold_open_after_cjk_letter_before_punct_fails_and_is_detected():
    line = '模 $p$ 的**（二次）非剩余**。'
    assert _bold_errs(line)


def test_bold_with_space_after_opener_fails_and_is_detected():
    line = '**第 10 章：运动规划。** 我们希望寻找无碰撞运动。** 路径规划（path planning）** 是其中一个子问题。'
    assert _bold_errs(line)


def test_fixed_bold_with_spaces_is_clean():
    line = '**该映射可以下降到商。** 若 $\\omega$ 闭，则 $d(F^{\\ast} \\omega)$ 闭。'
    assert _bold_errs(line) == []


def test_partially_escaped_search_term_loses_strong_even_without_literal_double_star():
    broken = r"最重要的例子是 **A\* 搜索（A* search）**（读作 A star）。"
    assert _bold_errs("first\n\n" + broken)[0].startswith("line 3:")
    assert _bold_errs("**Algorithm A* search**")
    assert not _bold_errs(broken.replace("A* search", r"A\* search"))
    assert not _bold_errs(r"**Dual $T^*x_i$ and $F^*y_j$**")
    assert not _bold_errs("**Correct *nested* emphasis**")
    assert not _bold_errs("```md\n" + broken + "\n```")
    assert not _bold_errs("`**A* search**`")
    assert not _bold_errs(r"**Python** 用 \*\* 表示幂运算。")
    assert _bold_errs("参见 **A*、Dijkstra 算法** 的证明。")
    assert _bold_errs("参见 **A*（启发式）算法** 的证明。")
    assert _bold_errs("**命题：**当 $A$ 可逆时，由 (**) 立即得到。")
    assert _bold_errs("**命题：**当 $A$ 可逆时，参见 <span>附录</span>。")


def test_missing_renderer_reports_skipped_bold_check(monkeypatch):
    monkeypatch.setitem(find_bold_parse_failures.__globals__, "_EM_MD", None)
    with pytest.warns(RuntimeWarning, match="markdown-it-py"):
        assert not _bold_errs("**A* search**")


@pytest.mark.parametrize("literal", ["`$$`", "``$$``", r"\$\$", "$x$$y$", "~~~\n$$\n~~~"])
def test_literal_dollars_never_hide_bad_bold(literal):
    from check_katex import check_display_math_closure
    body = literal + "\n\nUse **A* search** to find a path.\n\n" + literal
    failures = _bold_errs(body)
    assert len(failures) == 1 and failures[0].startswith(f"line {literal.count(chr(10)) + 3}:")
    assert not check_display_math_closure(literal.splitlines())
    assert check_display_math_closure((literal + "\n\n> $$\n> x=y").splitlines())
    assert not _bold_errs(literal + "\n\n> $$\n> x**2\n> $$")
    assert not _bold_errs("**`lpm` 程序。** 它可以求解线性规划。")
    assert _bold_errs("Use `$$` in **A* search** and end with `$$`.")


def test_bold_is_checked_in_unit_and_delivery(tmp_path, monkeypatch, capsys):
    import lib.boot as boot
    boot.setup()
    import check_katex
    import check_unit_quality
    monkeypatch.setattr(check_katex, "run_render_check", lambda _: [])
    path = tmp_path / "example.md"
    for term, valid in [("A*", False), (r"A\*", True)]:
        line = f"Use **{term} search** to find a path."
        path.write_text(line, encoding="utf8")
        errors = check_unit_quality.check_body("desc", "", line)[1]
        assert any("bold marker" in e for e in errors) != valid
        assert check_katex.process_file(str(path), False) is valid
        assert ("bold marker" in capsys.readouterr().out) != valid


def test_print_double_star_difficulty_marker_is_not_flagged():
    # Rosen prints **27. as a difficulty marker — faithful, not a defect.
    line = '**27. Find the crossing numbers of each of these nonplanar graphs. a) $K_5$ b) $K_6$.'
    assert _bold_errs(line) == []


def test_case_label_parenthesized_double_star_is_not_flagged():
    line = '(**) the sum over $\\mu \\prec \\lambda$ satisfying $(*)$, with $c(\\lambda) = 1$.'
    assert _bold_errs(line) == []


def test_multiline_bold_pair_is_not_flagged():
    para = '**Theorem.**\nSome statement text spanning\nmore lines with $x$ math.'
    assert _bold_errs(para) == []


# ---- Pass 1m: display-math $$ blocks (paragraph-level emphasis) ----

def test_display_block_braced_star_pair_detected():
    lines = ['$$', r'F^{*} \omega', r'G^{*} \eta', '$$']
    assert len(_disp_errs(lines)) == 1

def test_display_block_single_star_is_clean():
    lines = ['$$', r'F^{*} \omega = d\eta', '$$']
    assert _disp_errs(lines) == []

def test_display_block_ast_conversion_is_clean():
    lines = ['$$', r'F^{\ast} \omega', r'G^{\ast} \eta', '$$']
    assert _disp_errs(lines) == []

def test_display_block_blockquote_form_detected():
    lines = ['> $$', r'> F^{*} \omega', r'> G^{*} \eta', '> $$']
    assert len(_disp_errs(lines)) == 1

def test_display_block_unclosed_is_skipped():
    lines = ['$$', r'F^{*} \omega']
    assert _disp_errs(lines) == []

def test_display_block_single_line_form_is_skipped():
    # inline $$...$$ on one line belongs to Pass 1k
    assert _disp_errs([r'$$F^{*} \omega$$']) == []
