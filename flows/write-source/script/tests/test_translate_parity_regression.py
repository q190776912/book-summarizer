"""End-to-end parity checks with real manifests and minimal bilingual units."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import check_translate_parity as parity  # noqa: E402


def block(expr):
    return "$$\n" + expr + "\n$$"


EQ = block("x=y")
SQ = block("x=y^2")
EXAMPLE = "> **Example 1.** Take $x$."
DISPLAY = "显示公式在译文里丢失"
INLINE = "行内公式内容"
DANGLING = "行内公式被截断"
SECTION = "节号不一致"
LABEL = "条目编号不一致"


@pytest.mark.parametrize("kind, source, target, reason", [
    ("desc", "Match sample quantities against their population analogues.",
     "将样本量与总体量相等。", "sample quantities"),
    ("desc", "Match sample quantities against their population analogues.",
     "将样本统计量与相应的总体矩配对。", None),
    ("desc", "Compare sample size and population size.", "比较样本量与总体量。", None),
    ("desc", "Match sample quantities to their population analogues. The sample size is fixed.",
     "将样本量与总体量相等。样本容量固定。", "sample quantities"),
    ("desc", "The sample size is fixed. Match sample quantities to their population analogues.",
     "样本容量固定。将样本量与总体量相等。", "sample quantities"),
    ("desc", "The sample size is fixed. Match sample quantities to their population analogues.",
     "样本容量固定，将样本量与总体量相等。", "sample quantities"),
    ("desc", "Match sample quantities to population quantities. Compare sample size and population size.",
     "用样本统计量匹配总体矩。比较样本量与总体量。", None),
    ("exercise", "**Exercise 1.** Apply the following theorem.\n(a) Compute.\n(b) Prove.",
     "**习题 1.** 通过对定理", "未找到习题分项"),
    ("desc", "For any unbiased estimator $T$ of $x$.", "对 $x$ 的任一估计量 $T$。", "无偏条件"),
    ("desc", "For any unbiased estimator $T$ of $x$.", "对 $x$ 的任一无偏估计量 $T$。", None),
    ("desc", r"If $\operatorname{Tot}(A)$ vanishes.", r"若 $\operatorname{Tot}(C)$ 消失。", "算子参数"),
    ("desc", "Let $x=y$.", "设 $x=y^2$。", INLINE),
    ("desc", r"At \$5 it weighs $x_i$.", r"单价 \$5，重量为 $x_j$。", INLINE),
    ("desc", r"After `$50` take $x_i$.", r"在 `$50` 后取 $x_j$。", INLINE),
    ("desc", "Assume $x>0$.", "考虑这种情况。", INLINE),
    ("desc", "Let $x=y$.", "设 $x=$。", DANGLING),
    ("desc", EQ, SQ, DISPLAY),
    ("desc", SQ, EQ, DISPLAY),
    ("desc", EQ + "\n\n" + EQ, EQ, DISPLAY),
    ("desc", block("n!"), block("n"), DISPLAY),
    ("desc", block("x\n> y"), block("x\ny"), DISPLAY),
    ("desc", r"Take $\int_a^b f(x)dx$.", r"取 $\int_a^b f(x)dx$，另有 $\in$。", DANGLING),
    ("desc", EQ, "可得 $x=y$。", None),
    ("desc", block("x=y."), block("x=y,"), None),
    ("desc", block("x>y"), block("x<y"), DISPLAY),
    ("section", "## § Rings and Ring Homomorphisms", "## § 环与环同态", None),
    ("chapter", "# Chapter 1: Groups", "# 第 2 章 群", "标题章号"),
    ("chapter", "# Chapter 1: Groups\n\nAll groups here are finite.", "# 第 1 章 群", "导言缺失"),
    ("chapter", "# Chapter 1: Groups\n\nAll groups here are finite.",
     "# 第 1 章 群\n\n本章只讨论有限群。", None),
    ("section", "## § 2.1 Rings", "## § 2.2 环", SECTION),
    ("item", EXAMPLE, "> **例 1。** 取 $x$。", None),
    ("item", EXAMPLE, "> **例 2.** 取 $x$。", LABEL),
    ("item", "**Lemma 1.2**: Let $x=y$.", "**引理 1.3**：设 $x=y$。", LABEL),
    ("item", "**Example 1.** Text", "**例 1.** 文字", None),
    ("desc", block(r"x=1\text{ if }y=0"), block(r"x=1\text{ 当 }y=0"), None),
])
def test_bilingual_chapter(tmp_path, kind, source, target, reason):
    key = {"chapter": "1", "item": "1.2" if "Lemma" in source else "1",
           "section": "2.1" if "2.1" in source else "", "desc": "D1", "exercise": "1"}[kind]
    name = source.split("§ ")[-1] if kind == "section" else ""
    fname = f"0001_{kind}.md"
    marker = f"<!-- book-summarizer DONE unit: id=0001 type={kind} key={key} name={name} -->"
    for lang, sub, body in (("en", "units", source), ("cn", "units-translate", target)):
        folder = tmp_path / "book_structure" / sub / "ch1"
        folder.mkdir(parents=True)
        (folder / fname).write_text(marker + "\n" + body + "\n", encoding="utf-8")
        record = dict(id="0001", type=kind, key=key, name=name, file=fname)
        if lang == "cn":
            record["src_hash"] = parity._hash_text(source)
        data = {"language": lang, "units": [record]}
        (folder / "manifest.json").write_text(json.dumps(data), encoding="utf-8")

    ok, messages = parity.check_chapter_parity(str(tmp_path), "1")
    assert ok == (reason is None), messages
    if reason:
        assert any(fname in msg and reason in msg for msg in messages), messages


GAMMA = r"$\{\boldsymbol{\gamma}_{i}(\mathbf{x}^{*}(0))\}_{i=1}^{J}$"
ETA = r"$\{\nabla\eta_{i}(\mathbf{x}^{*}(0))\}_{i=1}^{N}$"
BOUND = r"$\|\bar u\|_{L^{2\chi^i}(B_{r_i})}\le C^{\sum i/\chi^i}\|\bar u\|_{L^2(B_1)}$"
LIMIT = r"$\sup_{B_{1/2}}\bar u\le C\|\bar u\|_{L^2(B_1)}$"


@pytest.mark.parametrize("fname, source, correct, fragment, wrong", [
    ("0024_desc_D8.md", r"View $x^{0}$ in $\mathbb{R}^{n - 1}$.",
     r"把 $x^{0}$ 视为 $\mathbb{R}^{n - 1}$ 中的一点。", "n - 1", "n"),
    ("0030_desc.md", f"Calculate {GAMMA} from {ETA}.",
     f"由 {ETA} 利用双正交关系计算 {GAMMA}。", "^{N}", "^{J}"),
    ("0008_desc.md", f"Iteration gives {BOUND}; then {LIMIT}.",
     f"迭代得 {BOUND}，令指标趋于无穷得 {LIMIT}。", r"\|\bar u\|_{L^2", r"\||\bar u\|_{L^2"),
])
def test_real_inline_changes(fname, source, correct, fragment, wrong):
    changed = correct.replace(fragment, wrong, 1)
    issues = parity._math_content_problems(source, changed, fname)
    assert len(issues) == 1
    assert fname in issues[0] and INLINE in issues[0]
    assert fragment in issues[0] and wrong in issues[0]
    assert parity._math_content_problems(source, correct, fname) == []


@pytest.mark.parametrize("source, target", [
    (block(r"n!\tag{3}"), block(r"n.\tag{3}")),
    (block(r"x\:>y"), block("xy")),
    (EQ, "前后分开 $x=$ 与 $y$"),
    (EQ, "正文 x=y。"),
    (EQ, "可得 $x=y^2$。"),
    (EQ + "\n" + EQ, "只有 $x=y$。"),
    ("> > $$\n> > x\n> > > y\n> > $$", block("xy")),
])
def test_incomplete_display_evidence(source, target):
    assert any(DISPLAY in m for m in parity._math_content_problems(source, target, "a.md"))


@pytest.mark.parametrize("source, target", [
    ("> > $$\n> > x\n> > > y\n> > $$", block("x>y")),
    (block(r"n!.\tag{1}"), block(r"n!,\tag{1}")),
    (EQ + "\n" + EQ, EQ + "\n另有 $x=y$。"),
    (r"Take $x\in A$.", r"取 $x\in A$，其中 $\in$ 表示属于。"),
    (r"Use ∈.", r"用 $\in$。"),
    ("Assume $x>0$.", "设 $x$ 为正数。"),
    ("Suppose $x>0$.", "设 x 为正数。"),
    ("Let $x>0$.", "取正数 $x$。"),
    ("Take $x_i$ and $y^n$.", "取 $y^{n}$ 与 $x_{i}$。"),
    (r"Take $C_{\cdot}$.", r"取 $C_{\cdot}$。"),
    (r"Here $x>0$.", "此处 $x$ 在内部为正。"),
    (r"Take $g \in G$ and $p \in M$.", r"取 $g\in G,p\in M$。"),
    (r"Given $Y=y$.", r"给定 $E[X\mid Y=y]$。"),
    (r"Then $r=3$.", r"得到 $r=38-35=3$。"),
    ("Take $x=y$.", "令 $x$ 等于 $y$。"),
    ("Consider $x,y$.", "考虑 $x$ 和 $y$。"),
])
def test_valid_layout_or_rewording(source, target):
    assert not parity._math_content_problems(source, target, "a.md")


@pytest.mark.parametrize("source, target", [
    ("$x_i$", "$x_j$"), ("$x^2$", "$x$"), ("$x>0$", "$x<0$"),
    ("$x>0$", "设 $x$。"), ("$x>0$", "设 $y$ 为正数。"),
    ("$x>0$", "设 $x$ 为负数。"), ("$x=1$", "$x=2$"),
    (r"$a\le b$", r"$a\ge b$"), ("$x=y$ and $z>0$", "设 $x=y$。"),
    ("$x_i$, $x_j$", "$x_i$、$x_i$"),
    (r"Assume $x>0$.", "设 $x$ 为非正数。"),
    (r"Assume $x>0$.", "设 $y$ 大于 0。"),
    ("Let $x>0$.", "设 $x+1>0$。"),
    (r"Take $x_i$.", "取 $x_i^2$。"),
])
def test_inline_delta(source, target):
    assert any(INLINE in m for m in parity._math_content_problems(source, target, "a.md"))


@pytest.mark.parametrize("en, cn, expected", [
    ("Note 12.", "注 12。", ["12"]),
    ("Consequence 2.", "推论 2。", ["2"]),
    ("Exercises 1-4.", "习题 1-4。", ["1-4"]),
    ("Exercise 8.", "习题 8。", ["8"]),
    ("Example 7c.", "例 7c。", ["7c"]),
    ("Example 1.2.3.", "例 1.2.3。", ["1.2.3"]),
    ("Proof of Theorem 23", "定理 23 的证明", []),
    ("Proof (taken from Fulton [29, A.1-3])", "证明", []),
    ("Theorem 2 [29, A.1-3]", "定理 2", ["2"]),
    ("Ex. 1. Text", "习题 1.", ["1"]),
    ("Exercise 2.", "2. 练习 (Exercise)", ["2"]),
    ("Problem Set 3-2", "习题 3-2", ["3-2"]),
    ("Proof of the Rigidity Lemma 10.3.12", "刚性引理 10.3.12 的证明", []),
    ("11.2.7 Proof of Theorem 11.2.1", "证明 11.2.7（定理 11.2.1）", ["11.2.7"]),
    ("Exercise 17.3.F (proof of Theorem 17.3.9)", "练习 17.3.F（定理 17.3.9 的证明）", ["17.3.F"]),
])
def test_label_identity(en, cn, expected):
    assert parity._labels(f"**{en}**") == parity._labels(f"**{cn}**") == expected


@pytest.mark.parametrize("key, heading, expected", [
    ("U2", "§ A Worked Example", []), ("U3", "§ Rings", []),
    ("2-A", "§Appendix: A Review", []), ("U1", "§ A. MOTIVATION", ["A"]),
    ("A", "§ A Rings", ["A"]), ("2-A", "§A", ["A"]),
    ("A.2", "§ A.2 Rings", ["A.2"]), ("1.A", "§1.A", ["1.A"]),
    ("A", "§Appendix A", ["A"]), ("B", "§附录 B", ["B"]),
    ("U1", "§ 2.1 Rings", ["2.1"]),
])
def test_section_identity(key, heading, expected):
    assert parity._section_numbers("## " + heading, key) == expected


@pytest.mark.parametrize("body", ["1. Text", "**1.** Text", "**练习 1.** 文本"])
def test_single_exercise_ordinal(body):
    assert parity._labels(body, exercise_key="1") == ["1"]
    assert parity._labels(body, exercise_key="1") != parity._labels("2. 文本", exercise_key="1")
    assert parity._labels("Text\n1. Step") == []


@pytest.mark.parametrize("source, target", [
    ("Assume $x>0$. Then $x+1>0$.", "于是 $x+1>0$。"),
    ("$x_1$ and $x_2$.", "$x_2$ 和 $x_3$。"),
    ("$x=y$ and $z$.", "段落。\n\n\n$z$ 和 $x=y^2$。"),
    (r"Use $a \in A$.", r"取 $a \notin A$。"),
    (r"Use $\int f$.", r"取 $\int f$，另有 $ \in $。"),
])
def test_neighbor_or_command_does_not_excuse_change(source, target):
    messages = parity._math_content_problems(source, target, "u.md")
    assert any(INLINE in msg or DANGLING in msg for msg in messages)


@pytest.mark.parametrize("source, target", [
    ("$x=y$.", "设 $x$ 等于 $y$。"),
    ("For $a \\in P$.", "$P$ 的每个元素 $a$。"),
    ("Take $i^{th}$.", "取第 $i$ 个。"),
    ("For every $x$ except $x=0$.", r"对于每个 $x\ne 0$。"),
    (r"The norm of $x$." + "\nThen $x$.", r"考虑 $\|x\|$。" + "\n再看 $x$。"),
])
def test_manual_review_does_not_fail_chapter(source, target):
    review = []
    assert parity._math_content_problems(source, target, "u.md", review=review) == []
    assert len(review) == 1 and "u.md" in review[0]


def test_one_inline_cannot_cover_another_display_too():
    issues = parity._math_content_problems("$x=y$.\n" + EQ, "有 $x=y$。", "u.md")
    assert any(DISPLAY in msg for msg in issues)


def test_control_word_boundaries_survive_display_normalization():
    issues = parity._math_content_problems(block(r"x\in t"), block(r"x\int"), "u.md")
    assert any(DISPLAY in msg for msg in issues)


def test_proof_reference_is_separate_from_item_number():
    en, cn = set(), set()
    assert parity._labels("**Lemma 1.**\n**Proof of Theorem 2.3**", proof_refs=en) == ["1"]
    assert parity._labels("**引理 1。**\n**定理 2.4 的证明**", proof_refs=cn) == ["1"]
    assert en == {"2.3"} and cn == {"2.4"}


def test_bare_section_title_does_not_create_a_letter():
    assert parity._section_numbers("## § E 域", "U4") == []
    assert parity._section_numbers("## § R³ 中的外导数", "U7") == []
    assert parity._section_numbers("## § A. 支持\n正文 § 1.2", "U4") == ["A"]


def test_set_reference_is_not_a_bare_exercise_number():
    heading = "**习题（第 5-2 节）.**"
    assert parity._labels(heading) == []
    assert parity._labels(heading, numbered_set=True) == parity._labels("**Problem Set 5-2**")
    assert parity._labels(heading, numbered_set=True) != parity._labels("**Problem Set 5-3**")


@pytest.mark.parametrize("a,b", [
    (r"x=\text{10}", r"x=\text{20}"),
    (r"A=\text{rank}(M)", r"A=\text{det}(M)"),
    (r"T=20\text{ kg}", r"T=20\text{ m}"),
    (r"a=\text{if $x>0$}", r"a=\text{若 $x<0$}"),
])
def test_math_in_text_arguments(a, b):
    assert parity._math_content_problems(block(a), block(b), "unit.md")


def test_extra_display_evidence():
    check = parity._math_content_problems
    src = block("x>0")
    assert check(src, src + "\n" + block("x<0"), "a.md")
    review = []
    assert not check(src, src + "\n" + block("z=2"), "a.md", review=review)
    assert review and "z=2" in review[0]
    review.clear()
    assert not check("$z=2$", block("z=2"), "a.md", review=review)
    assert not review
    assert not check(block(r"\text{1 mod 4 primes}"), block(r"\text{模4余1的素数}"), "a.md")


def test_recurrence_constant_mismatch_is_blocking():
    src = r"The recurrence is $u_{n+1}=u_n+3$."
    assert parity._math_content_problems(src, r"递推式为 $u_{n+1}=u_n+4$。", "r.md")
    assert not parity._math_content_problems(src, r"递推式为 $u_{n+1}=u_{n}+3$。", "r.md")


def test_superscript_bullet_and_dot_are_equivalent():
    # 上标位置的 \bullet 与 \cdot 同为「点记号」，2026-12-27 Etingof ch1 0010 实测
    src = r"A cochain complex $C^{\bullet}$ with $Z^n(C^{\bullet}) = \ker(d^n)$."
    tr = r"余链复形 $C^{\cdot}$，其中 $Z^n(C^{\cdot}) = \ker (d^n)$。"
    assert parity._math_content_problems(src, tr, "u.md") == []


@pytest.mark.parametrize("source, target", [
    (r"C^{\bullet+1}", r"C^{\bullet+2}"),
    (r"C^{\bullet,0}", r"C^{\cdot,1}"),
    (r"C^{\bullet\bullet}", r"C^{\bullet}"),
    (r"C^{\bullet}", r"C^{\bullet+1}"),
    (r"C^{\bullet}s", r"C^\cdots"),
    (r"C^{\cdot}s", r"C^\cdots"),
    (r"C^{\bullet}", r"C^{\cdots}"),
    (r"C_{\bullet}", r"C_{\cdot}"),
])
def test_dot_normalization_does_not_hide_changed_scripts(source, target):
    errors = parity._math_content_problems("$%s$" % source, "$%s$" % target, "u.md")
    assert any(INLINE in err for err in errors), errors


@pytest.mark.parametrize("source, target", [
    (r"C^{\bullet}", r"C^\cdot"),
    (r"C^\bullet", r"C^ \cdot"),
    (r"C^{\bullet}s", r"C^\cdot s"),
    (r"C^{\bullet+1}", r"C^{\cdot+1}"),
    (r"\frac{C^\bullet}{n}", r"\frac{C^{\cdot}}{n}"),
])
def test_dot_notation_matches_both_ways_without_review(source, target):
    for a, b in [(source, target), (target, source)]:
        review = []
        assert not parity._math_content_problems("$%s$" % a, "$%s$" % b, "u.md", review=review)
        assert review == []


def test_multiplication_after_a_superscript_still_requires_operand():
    errors = parity._math_content_problems(r"$C^\bullet x$", r"$C^\bullet \cdot$", "u.md")
    assert any(DANGLING in err for err in errors)
