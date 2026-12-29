"""test_translate_parity_math_content.py — 判据 9/10「译文公式内容对账」回归。

Etingof《Introduction to representation theory》步骤6 实测（2026-09-28）：
ch1/0014 的源单元完整印着
`$f(xy) = f(x)f(y)$ for all $x, y \\in A$, and $f(1) = 1$`，翻译代理却凭「读到的」
内容写成半截 `**定义 1.8**：… 使得 $f(xy) = $`——整条定义丢了一半。
既有 parity 判据（`\\tag` / 图片 / 条目编号 / 节号）**全是集合对账**，公式**内容**
不在账上，未翻译哈希判据又因译文哈希一变即逃逸，`english_residues` 只认英文 →
一路全绿到 merge。根治 = `_math_content_problems`（显示式多重集 + 行内式悬空收尾）。

本测试锁三件事：
1. **真实事故样本必须被抓**（截断的行内式、丢失/改写的显示式）；
2. **不得误报正常译文差异**：中文把代词显化成行内公式（译文多出 `$P$`）、
   `$$` 块被包进 `>` 或换行位置不同（版式差异）都必须放行；
3. 完整照抄 / 纯公式 / 纯图单元干净通过。
"""
import os
import sys
from pathlib import Path

for _c in [Path(__file__).resolve(), *Path(__file__).resolve().parents]:
    if (_c / "SKILL.md").exists():
        _ROOT = str(_c)
        break
else:
    _ROOT = str(Path(__file__).resolve().parents[3])
for _p in (_ROOT, os.path.join(_ROOT, "lib"),
           os.path.join(_ROOT, "flows", "write-source", "script")):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import lib.boot as _boot
_boot.setup()

from check_translate_parity import (
    _borrowed_displays, _math_content_problems, _norm_display_blocks, _strip_text_bodies)
from lib.translation_integrity import translation_problems

SRC_0014 = (
    "**Definition 1.8**: A homomorphism of algebras $f : A \\to B$ is a linear map "
    "such that $f(xy) = f(x)f(y)$ for all $x, y \\in A$, and $f(1) = 1$.\n"
)


def _hits(src, tr):
    return _math_content_problems(src, tr, "0014_item_x.md")


def test_changed_argument_and_signed_shift_even_with_labelled_maps():
    assert _hits(r"$\operatorname{Ker}(f)$", r"$\mathrm{Ker}(g)$")
    assert not _hits(r"$\operatorname{Ker}(f)$", r"$\mathrm{Ker}(f)$")
    for arrow in (r"\to ", r"\rightarrow "):
        for gap in ("", " "):
            assert _hits("$X" + arrow + "Y[1]$", r"$X\xrightarrow{f}" + gap + "Y[-1]$")
            assert not _hits("$X" + arrow + "Y[1]$", r"$X\xrightarrow{f}" + gap + "Y[1]$")
    assert _hits(r"If $\operatorname{Tot}(A)$ vanishes.", r"若 $\operatorname{ T o t }(C)$ 消失。")
    a = r"$\ker(f)[1]\to\operatorname{cone}(f)\to\operatorname{coker}(f)$"
    b = (r"$\ker(f)[- 1]\stackrel{\partial}{\longrightarrow}\mathrm{cone}(f)"
         r"\stackrel{\beta}{\longrightarrow}\mathrm{coker}(f)$")
    assert any("移位" in e for e in _hits(a, b))
    assert not _hits(a, b.replace("- 1", "1"))
    assert not _hits("$A[+1]$", "$A[1]$")
    assert not _hits(r"$\operatorname{Tot}(A)$ and $\operatorname{Tot}(B)$",
                     r"$\operatorname{Tot}(B)$ 与 $\operatorname{Tot}(A)$")


def test_adjacent_extra_displays_need_more_than_a_single_restated_formula():
    extra = []
    x = "$$\na=b\n$$\n\n$$\nc=d\n$$"
    assert not _math_content_problems("Test", x, "a", extra_displays=extra)
    pair = [({"file": "a"}, "Test", x), ({"file": "b"}, x, x)]
    assert _borrowed_displays(pair, {"a": extra})
    assert not _borrowed_displays(pair, {"a": extra[:1]})
    assert not _borrowed_displays(pair, {"a": []})


def test_conditions_are_checked_in_statements_and_in_the_correct_language():
    def check(src, tr, lang="cn"):
        return translation_problems([({"file": "a", "type": "item"}, src, tr)], lang)
    src = "**Theorem 2.1** If $R$ is smooth over $k$, the map is an isomorphism."
    assert check(src, "**定理** 设 $R$ 为 $k$ 代数。\n> **证明**：使用光滑性。")
    assert not check(src, "若 $R$ 在 $k$ 上光滑，则该映射是同构。")
    assert not check(src, src, "en")
    assert check("For any unbiased estimator $T$ of $x$", "对 $x$ 的任一估计量 $T$")
    assert not check("For any unbiased estimator $T$", "对任一无偏估计量 $T$")
    assert check("The uniformity of the UMVU result.", "UMVU 结论的相合性。")
    assert not check("The consistency of this UMVU estimator.", "UMVU 估计量的相合性。")


def test_exercise_truncated_but_merged_subparts_allowed():
    ex = {"file": "a", "type": "exercise"}
    src = "Apply the theorem.\n(a) Show one part.\n(b) Show another.\n(c) Finish."
    def check(tr):
        return translation_problems([(ex, src, tr)], "cn")
    assert check("请通过对定理")
    assert check("证明。")
    assert not check("（a）甲（b）乙（c）丙")
    assert not check("（1）甲（2）乙（3）丙")
    assert not check("(a)甲 (b)乙 (c)丙")


def test_short_translation_must_also_duplicate_its_neighbor():
    intro = "本节给出非自治系统的两种定义，以及斜积流形式和过程形式所对应的方法。"
    units = [({"file": "1", "type": "desc"}, "Introduction. " * 55, intro),
             ({"file": "2", "type": "desc"}, "Other text.", intro.replace("过程", "过程 (process)"))]
    assert translation_problems(units, "cn")
    assert not translation_problems(units[:1], "cn")


def test_inline_power_base_change():
    assert any("幂底数" in p for p in _hits("of $2^n$ strings", "共 $27^n$ 个串"))
    assert not _hits("of $27^{n}$ strings", "共 $27^n$ 个串")


# ── 负向：真实事故样本必须被抓 ────────────────────────────────────────────

def test_truncated_inline_math_flagged():
    tr = "**定义 1.8**：代数同态 $f : A \\to B$ 是一个线性映射，使得 $f(xy) = $\n"
    probs = _hits(SRC_0014, tr)
    assert any("行内公式被截断" in p for p in probs), probs


def test_missing_inline_operands_flagged():
    # 行内式没有悬空收尾（`$f(xy)$` 是完整式），但整段条件被删 → 靠显示式判据抓不到，
    # 这里用带显示式的源验证「内容丢失」分支本身生效
    src = "**Proposition 1.1**: Let $V$ be finite.\n\n$$\n\\dim V = \\sum_i n_i \\dim V_i.\n$$\n"
    tr = "**命题 1.1**：设 $V$ 有限。\n\n$$\n\\dim V = \\sum_i n_i.\n$$\n"
    probs = _hits(src, tr)
    assert any("显示公式在译文里丢失" in p for p in probs), probs


def test_dropped_display_block_flagged():
    src = ("**Example 1.2**: We have\n\n$$\n\\operatorname{Hom}_A(V_1, V_2) \\ne 0.\n$$\n"
           "More generally\n\n$$\n\\chi_{V \\oplus W} = \\chi_V + \\chi_W.\n$$\n")
    tr = "**例 1.2**：我们有\n\n$$\n\\operatorname{Hom}_A(V_1, V_2) \\ne 0.\n$$\n更一般地。\n"
    probs = _hits(src, tr)
    assert any("显示公式在译文里丢失" in p for p in probs), probs
    assert any("chi_V" in p for p in probs), probs


def test_dangling_relation_variants_flagged():
    for tr in ("设 $\\phi \\to$\n", "于是 $a \\in$\n", "即 $U \\subseteq$\n", "且 $x =$\n"):
        assert _hits("", tr), tr


# ── 正向：正常译文差异不得误报 ────────────────────────────────────────────

def test_clean_copy_passes():
    tr = ("**定义 1.8**：一个代数同态 $f : A \\to B$ 是一个线性映射，"
          "使得对所有 $x, y \\in A$ 都有 $f(xy) = f(x)f(y)$，并且 $f(1) = 1$。\n")
    assert _hits(SRC_0014, tr) == []


def test_extra_inline_math_not_flagged():
    """中文把代词显化为行内公式（译文多出 `$P$` / `$n$ 阶`）属正常，不报。"""
    src = "**Proposition 2.2**: It is clear that this holds.\n\n$$\n\\phi_i \\circ \\phi_j = \\delta_{ij} \\phi_i.\n$$\n"
    tr = "**命题 2.2**：$P$ 显然满足该性质。\n\n$$\n\\phi_i \\circ \\phi_j = \\delta_{ij} \\phi_i.\n$$\n"
    assert _hits(src, tr) == []


def test_blockquote_wrapping_and_linebreaks_exempt():
    """`$$` 包进 `>`（CN 版必包标签表所致）与换行位置差异 = 版式差异，不报。"""
    src = "**Example 6.11**：\n\n$$\n\\operatorname{Ext}^{1}(Z, X) = \\mathrm{Hom}(X, Z)/G.\n$$\n"
    tr = ("**例 6.11**\n\n> **评注 6.12**\n>\n> $$\n> \\operatorname{Ext}^{1}(Z, X)\n>\n"
          "> = \\mathrm{Hom}(X, Z)/G.\n> $$\n")
    assert _norm_display_blocks(src) == _norm_display_blocks(tr)
    assert _hits(src, tr) == []


def test_pure_math_and_image_units_pass():
    assert _hits("$$\n\\int f\\,d\\mu = \\lim_{n\\to\\infty} \\int s_n\\,d\\mu.\n$$\n",
                 "$$\n\\int f\\,d\\mu = \\lim_{n\\to\\infty} \\int s_n\\,d\\mu.\n$$\n") == []
    img = '<img src="ch5_fig1.png" width="60%">\n'
    assert _hits(img, img) == []


def test_legit_complete_inline_forms_not_flagged():
    """`$X^*$` / `$A/B$` / `$n-1$` 都是完整式的合法收尾——判据只列关系/二元运算符。"""
    tr = "记 $X^*$ 为对偶，$G/H$ 为商，$n-1$ 为余数，$V^{\\otimes 2}$ 为张量平方。\n"
    assert _hits("", tr) == []


def test_ellipsis_ending_not_flagged():
    r"""省略号收尾本身即「以下省略」的完整式（本书实测两处误报：
    `$b(t) = 1 + b_1 t + b_2 t^2 + \cdots$`、`$s_n \alpha, \ldots$`）。"""
    tr = ("写 $b(t) = 1 + b_1 t + b_2 t^2 + \\cdots$，则序列 $s_n \\alpha, s_{n-1} s_n \\alpha, "
          "\\ldots$ 生成之。\n")
    assert _hits("", tr) == []


def test_source_attested_dangling_form_exempt():
    """源书本就用悬空式指代一个概念 → 译文照抄不是截断（本书实测两处：
    ch6/0027 函子 `$V \\otimes$`、ch2/0033 「包含关系 `$\\subseteq$`」）。"""
    src = "the functor $V \\otimes$ has a right adjoint, and the inclusion $\\subseteq$ is clear.\n"
    tr = "函子 $V \\otimes$ 有右伴随，且包含关系 $\\subseteq$ 是显然的。\n"
    assert _hits(src, tr) == []


def test_attestation_does_not_mask_real_truncation():
    """豁免只在「源文有此式」时生效：源文写全式、译文砍半截仍须被抓。"""
    src = "$f(xy) = f(x)f(y)$ for all $x, y \\in A$.\n"
    tr = "使得 $f(xy) = $ 对所有。\n"
    probs = _hits(src, tr)
    assert any("行内公式被截断" in p for p in probs), probs


# ── 正向：跨书实测的三类**表述/排版**差异（real-analysis 等已收官书不得翻案）────
# 判据 9 逐字严格版在 real-analysis（已收官）假报 19 个单元、Robinson 动力学 1、
# do Carmo 曲线曲面 2 —— 全是下面三类，故归一时删 `\text{}` 体、剥尾部标点，
# 并允许「整块搬进行内」兜底。

def test_translated_text_body_inside_formula_exempt():
    r"""公式内 `\text{and}` → `\text{和}` 是**正确**译法，不是内容差异。"""
    src = "$$\nx\\vee y=\\max(x,y)\\qquad\\text{and}\\qquadx\\wedge y=\\min(x,y).\n$$\n"
    tr = "$$\nx\\vee y=\\max(x,y)\\qquad\\text{和}\\qquadx\\wedge y=\\min(x,y)。\n$$\n"
    assert _hits(src, tr) == []


def test_translated_case_condition_exempt():
    src = ("$$\na_{n}=\\begin{cases}1,&n\\text{even};\\\\ 0,&n\\text{odd}.\\end{cases}\n$$\n")
    tr = ("$$\na_{n}=\\begin{cases}1,&n\\text{偶数};\\\\ 0,&n\\text{奇数}.\\end{cases}\n$$\n")
    assert _hits(src, tr) == []


def test_operatorname_not_exempt():
    r"""`\mathrm` / `\operatorname` 是算子名，被改动仍须报（区别于 `\text{}` 散文）。"""
    src = "$$\n\\operatorname{Hom}_A(V_1, V_2) \\ne 0.\n$$\n"
    tr = "$$\n\\operatorname{Hom}_B(V_1, V_2) \\ne 0.\n$$\n"
    probs = _hits(src, tr)
    assert any("显示公式在译文里丢失" in p for p in probs), probs


def test_trailing_punctuation_exempt():
    """中英句末标点习惯差异（`.` vs `。`、`$$…0.` vs `$$…0`）不报。"""
    src = "$$\n\\lim_{j\\to\\infty}r_{j}=0.\n$$\n\n$$\nM<\\infty.\n$$\n"
    tr = "$$\n\\lim_{j\\to\\infty}r_{j}=0\n$$\n\n$$\nM<\\infty,\n$$\n"
    assert _hits(src, tr) == []


def test_display_relocated_inline_exempt():
    """EN 版独立成块、CN 版把同一条式子并进展望句子里写成行内式 = 排版搬迁，内容一字
    未丢 → 放行（real-analysis ch5/0009 等 7 单元实测）。"""
    src = ("**Proposition 5.5**: Suppose $f$ is real-valued.\n\n"
           "$$\n\\{x : f(x) \\geq a\\} = \\bigcap_{n=1}^{\\infty} \\{x : f(x) > a - 1/n\\}\n$$\n")
    tr = ("**命题 5.5**：假设 $f$ 是实值函数。\n\n"
          "> 2. 如果 $f$ 是可测的，那么 $\\{x : f(x) \\geq a\\} = "
          "\\bigcap_{n=1}^{\\infty} \\{x : f(x) > a - 1/n\\}$ 表明 (1) 成立则 (4) 成立。\n")
    assert _hits(src, tr) == []


def test_relocation_fallback_does_not_mask_truncation():
    """兜底只认**完整**内核作为子串：搬进行内同时被砍半截仍须被抓。"""
    src = ("$$\n\\{x : f(x) \\geq a\\} = \\bigcap_{n=1}^{\\infty} \\{x : f(x) > a - 1/n\\}\n$$\n")
    tr = "于是 $\\{x : f(x) \\geq a\\}$ 成立。\n"
    probs = _hits(src, tr)
    assert any("显示公式在译文里丢失" in p for p in probs), probs


# ── 根治轮（2026-10-20 随机过程 ch5/0031 等 6 处实测）：`\tag` 前的句末标点 ──────

def test_trailing_punct_before_tag_exempt():
    r"""**编号显示式**的句末标点坐在 `\tag{}` **之前**，块尾锚定的 `_TAIL_PUNCT_RE` 剥不到
    → 上面那条「句末标点习惯差异放行」的设计对全部编号式失效。本书实测 6 处（`.` vs `,`
    四处、丢标点两处）全这一形，被当成「译文改写公式」报 FAIL。"""
    src = "$$\n\\lim_{n\\to\\infty}\\max_{1 \\le i \\le k_n} F_{ni}(t) = 0 .\n\\tag{9.1}\n$$\n"
    for tail in (" ,", ""):                      # 逗号形 与 丢标点形
        tr = ("$$\n\\lim_{n\\to\\infty}\\max_{1 \\le i \\le k_n} F_{ni}(t) = 0%s\n"
              "\\tag{9.1}\n$$\n" % tail)
        assert _hits(src, tr) == [], tail


def test_tag_punct_exempt_does_not_mask_content_change():
    """豁免只认标点：`\tag` 式里改一个下标仍须被抓。"""
    src = "$$\nR(v) = E[X_n X_{n+v}].\n\\tag{5.7}\n$$\n"
    tr = "$$\nR(v) = E[X_n X_{n+v+1}],\n\\tag{5.7}\n$$\n"
    probs = _hits(src, tr)
    assert any("显示公式在译文里丢失" in p for p in probs), probs


def test_fail_message_shows_verbatim_source_spacing():
    r"""FAIL 消息必须给**磁盘真形**：归一串删掉所有空白，`1 \le i \le k_n` 会被印成
    `1\lei\lek_n`——看着像 OCR 粘连没修，实际单元里早已是修好的形态（本轮据此误判分诊
    方向一轮）。闸门的消息不能自己造假证据。"""
    src = "$$\n\\lim_{n\\to\\infty}\\max_{1 \\le i \\le k_n} F_{ni}(t) = 0 .\n\\tag{9.1}\n$$\n"
    tr = "$$\n\\lim_{n\\to\\infty}\\max_{1 \\le j \\le k_n} F_{ni}(t) = 0 .\n\\tag{9.1}\n$$\n"
    probs = _hits(src, tr)
    msg = "；".join(probs)
    assert probs, probs
    assert "1 \\le i \\le k_n" in msg, msg
    assert "\\lei\\lek_n" not in msg, msg
    assert "译侧最近块" in msg, msg


# ── 根治轮 #26（2026-10-21 全库普查 594 章目录 / 32292 对配对单元）────────────
# 普查把判据 9/10 的剩余红收窄到 3 对，逐对分诊后落三处改版：① 归一化删间距命令
# （译文为中文句读多加的 `\quad` 属散文胶合）；② `\text{}` 参数体改**按花括号配平**
# 摘取（旧正则遇 `\text{… \pmod{4} …}` 从第一个 `}` 截断，把残留当数学比）；③ 判据 10
# 的单运算符指代豁免认印面 **Unicode 字形**（OCR 文字层常把 `\cdot` 打成裸 `·`）。
# 改版前后各跑一遍普查：**新增红 0**（两条归一化对两侧同删，构造上单调安全）。

def test_spacing_commands_added_by_translator_exempt():
    r"""译文为中文句读补的 `\quad` / `\qquad` / `~` 是**散文胶合**，不是公式内容。"""
    src = "$$\nx + yi \\text{ is normalized if } x > 0.\n$$\n"
    tr = "$$\nx + yi \\text{是规范化的}\\quad\\text{若}\\quad x>0。\n$$\n"
    assert _hits(src, tr) == []


def test_spacing_exempt_does_not_mask_content_change():
    """间距豁免只吞间距：同式里换一个操作数仍须被抓。"""
    src = "$$\nx + yi \\text{ is normalized if } x > 0.\n$$\n"
    tr = "$$\nx + yi \\text{是规范化的}\\quad\\text{若}\\quad y>0。\n$$\n"
    probs = _hits(src, tr)
    assert any("显示公式在译文里丢失" in p for p in probs), probs


def test_text_body_stripped_by_brace_balance():
    r"""`\\text{}` 体里有嵌套花括号（`\\pmod{4}`）时，旧正则从**第一个** `}` 截断，
    残留 `4} …` 被当数学内容比 → 假阳。配平摘取须把整段（含嵌套）一次删净。"""
    assert _strip_text_bodies(r"\text{a \pmod{4} b} x") == " x"
    assert _strip_text_bodies(r"\text{未闭合 } y") == " y"
    assert _strip_text_bodies(r"\text{ escapes: \| \{ \} ok}z") == "z"
    assert _strip_text_bodies(r"x \mathrm{Hom}_A y") == r"x \mathrm{Hom}_A y"


def test_permuted_math_token_order_still_flagged():
    r"""**没有**把判据 9 放宽成「顺序不敏感」：把中文关系从句前置使数学 token 次序
    改变（`d\ N\ d\equiv1` → `d\equiv1\ N`），实测样本（数论 ch34/0013 定理 5 的
    `$D_1$/$D_3$`）只能改中文的 `\text{}` 分段来对次序，不能改判据——顺序不敏感会
    一并放过 `$0<a<b$` ↔ `$a<0<b$` 这类真重排。"""
    src = ("$$\nD_1 = (\\text{the number of positive integers } d \\text{ dividing } N "
           "\\text{ that satisfy } d \\equiv 1 \\pmod{4}),\n$$\n")
    bad = ("$$\nD_1 = (\\text{满足 } d \\equiv 1 \\pmod{4} \\text{ 的整除 } N "
           "\\text{ 的正整数的个数}),\n$$\n")
    assert any("显示公式在译文里丢失" in p for p in _hits(src, bad)), _hits(src, bad)
    good = ("$$\nD_1 = (\\text{正整数 } d \\text{ 整除 } N \\text{ 且满足 } "
            "d \\equiv 1 \\pmod{4} \\text{ 的个数}),\n$$\n")
    assert _hits(src, good) == []


def test_operator_named_by_printed_unicode_glyph_exempt():
    r"""只含一个运算符的行内式 = 拿符号当名词指代。源文侧该符号可能**只以印面字形**出现
    （OCR 文字层把 `\cdot` 打成裸 `·`，全文无 `\cdot`）→ 豁免须认字形。
    实测：abstract-algebra ch1/0007（印面「Our usual multiplication · is a different
    operation」）。"""
    src = "Our usual multiplication \u00b7 is a different operation on $\\mathbb{R}$.\n"
    tr = "通常的乘法 $\\cdot$ 则是 $\\mathbb{R}$ 上的另一个运算。\n"
    assert _hits(src, tr) == []
    # 命令名在账同样豁免（`\times` 形）
    assert _hits("we write $\\times$ for it\n", "记作 $\\times$。\n") == []


def test_glyph_attestation_does_not_invent_a_symbol():
    """豁免只在「源文里这个符号（命令或字形）真的在账」时生效：
    ① 源文两种写法都没有 → 仍报（abstract-algebra ch1/0015 实测：OCR 整丢印面的 `·`，
       属**源单元内容丢失**，正解是把 `$\\cdot$` 补回源单元，不是把判据关掉）；
    ② 运算符后面还挂着操作数（`$a \\cdot$`）不是「指代符号」，照旧按截断处理。"""
    src = "Determine whether $H$ is closed under (a) addition and (b) multiplication.\n"
    tr = "判断 $H$ 是否在加法、乘法下封闭，其中乘法写作 $\\cdot$。\n"
    assert any("行内公式被截断" in p for p in _hits(src, tr)), _hits(src, tr)
    tr2 = "于是 $a \\cdot$ 成立。\n"
    assert any("行内公式被截断" in p for p in _hits(src, tr2)), _hits(src, tr2)


