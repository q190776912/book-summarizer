"""struct_labels.py — 共享「结构标签」正则常量（Phase-1 verbatim 抽取）。

本模块位于 verify/script/，是共享 helper，非校验层（register_all 仅扫描
verify/<snake>/script/<snake>.py 形式的层包，故不会被当作层注册），可安全地被各 layer 显式 import 复用。

本模块只搬位置、不改字符：所有 re.compile(...) 的文本与原始文件逐字符一致，
包括 H_STRUCT_BQ_RE 的注释。Phase-2（归一化、补「式」、合并发散正则）不在本次范围。
"""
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


import re

# ── 顶层（top-level）结构标签： ^\*\*label ──────────────────────────────

# h_layer._H_EXT_HEADER 与 j_layer._J_HEADER_RE 逐字符相同 → 共享同一常量。
# 形态：顶层、带「式」、中英标签、无 \b、无负向断言。
TOP_LEVEL_HEADER_RE = re.compile(
    r'^\*\*(?:定义|定理|引理|推论|命题|断言|公理|式'
    r'|Definition|Theorem|Lemma|Corollary|Proposition|Axiom)'
)

# i_layer._I_ITEM_RE_STRUCT 与 i_layer.fix 内局部 _I_STRUCT 相同 → 共享。
# 形态：顶层、缺「式」、中英标签、无 \b。
I_ITEM_STRUCT_RE = re.compile(
    r'^\*\*(?:定义|定理|引理|推论|命题|断言|公理'
    r'|Definition|Theorem|Lemma|Corollary|Proposition|Axiom)'
)

# n_layer 内联（L31 / L72）。形态：顶层、缺「式」、仅中文标签、无 \b。
N_ITEM_RE = re.compile(
    r'^\*\*(?:定义|定理|引理|推论|命题|断言|公理)'
)

# g_layer 内联（L124）。形态：顶层、缺「式」、仅中文标签、带 \b。
# 注意：\b 是真实行为分叉点（CJK 后接数字不构成词边界，故不匹配 `**定义1.1**`），
# 必须原样保留，不可并入其它常量。
G_TOPLEVEL_BREAK_RE = re.compile(
    r'^\*\*(?:定义|定理|引理|推论|命题|断言)\b'
)

# ── 块引用内（ > **label ）结构标签 ─────────────────────────────────────

# Shared: name-prefixed structural label, e.g. `斯捷克洛夫定理 4.11-4`,
# `魏尔斯特拉斯逼近定理 4.11-5`, `Steklov's Theorem 4.11-4`.
# The structural keyword (定理/Theorem/...) is EMBEDDED in the name rather
# than at the start, so the OLD `**定理`-anchored regexes silently missed
# them when they appeared inside a blockquote — producing a false-green PASS.
# A dotted item number (or a heading delimiter) MUST follow the keyword so
# incidental theorem mentions inside proofs (e.g. `> **由 斯捷克洛夫定理 可知**`)
# are NOT mis-flagged.
_STRUCT_NAME = r"[\u4e00-\u9fffA-Za-z·.'-]+"
_STRUCT_KW = (r'(?:定理|定义|引理|推论|命题|断言|公理'
             r'|Theorem|Lemma|Corollary|Proposition|Axiom|Definition)')
_STRUCT_NAME_FORM = (
    _STRUCT_NAME + r'\s*' + _STRUCT_KW +
    r'(?=\s*\d{1,3}(?:[.．\-－]\d{1,3}){1,2}|[（(\[.\:;])'
)

# h_layer.H_STRUCT_BQ（check）。形态：块引用、缺「式」、中英标签、带负向断言。
H_STRUCT_BQ_RE = re.compile(
    r'^\s*>\s+\*\*'
    r'(?:'
    r'(?:定义|定理|引理|推论|命题|断言|公理'
    r'|Definition|Theorem|Lemma|Corollary|Proposition|Axiom)'
    r'|' + _STRUCT_NAME_FORM +
    r')'
    # A label followed by `的证明…` (e.g. `定理3.66的证明思路`,
    # `斯捷克洛夫定理 4.11-4 的证明`) is a *proof sketch*, NOT a structural
    # theorem — it legitimately lives inside a `>` blockquote, so don't flag
    # it as a structural-label-in-blockquote violation. The class spans the
    # item number (digits / `.` / `-` / `．` / `－` / space) so the lookahead
    # can reach `的证明` even when a hyphenated number sits between.
    r'(?![\d.\-－．\s]*的证明)'
)

# h_layer.fix 内局部 H_BQ_FIX。形态：块引用、带「式」、中英标签、带负向断言。
# 与 H_STRUCT_BQ_RE 仅差一个「式」——Phase-1 必须保留为独立常量，不可合并。
H_STRUCT_BQ_FIX_RE = re.compile(
    r'^\s*>\s+\*\*'
    r'(?:'
    r'(?:定义|定理|引理|推论|命题|断言|公理|式'
    r'|Definition|Theorem|Lemma|Corollary|Proposition|Axiom)'
    r'|' + _STRUCT_NAME_FORM +
    r')'
    r'(?![\d.\-－．\s]*的证明)'
)

# h_layer 内联。形态：块引用、带「式」、中英标签、无负向断言（用于 unlabeled
# 检查跳过——结构性标签不应被误判为「未标注块引用」）。
H_INLINE_STRUCT_BQ_RE = re.compile(
    r'^\s*>\s+\*\*'
    r'(?:定义|定理|引理|推论|命题|断言|公理|式'
    r'|' + _STRUCT_NAME_FORM +
    r')'
)

# ── 例 / 证明 等块引用标签（非 定义 家族，但属「加粗标签」，本次一并抽取） ──

# i_layer._I_ITEM_RE_EXAMPLE 与 fix 内局部 _I_EXAMPLE 相同 → 共享。
# 同时识别「编号在前」体例：> **N.M-K 例（…）**（Kreyszig 等书把例印成编号在前）。
I_ITEM_EXAMPLE_RE = re.compile(
    r'^> \*\*(?:例|Example|\d{1,3}(?:[.．-]\d{1,3}){1,2}\s*(?:例|Example))'
)

# i_layer：编号在前体例（Kreyszig 等把编号印在标签前，如
#   **4.2-1 汉恩-巴拿赫定理（…）** / **4.1-5 例（…）** / > **4.1-8 应用（…）**）。
# 同时覆盖「顶层」与「块引用」两种位置（(?\:\s*>\s*)? 使 > 前缀可选）。
# 标签可位于「编号+名称」之后（如「汉恩-巴拿赫定理」末字才是「定理」），故用 .*? 透传中间名称。
# 证明思路/证明等内部块不含下列结构性标签，不会被误判为 item。
I_ITEM_NUMFIRST_RE = re.compile(
    r'^(?:\s*>\s*)?\*\*\d{1,3}(?:[.．\-]\d{1,3}){1,2}\s'
    r'.*?'
    r'(?:定义|定理|引理|推论|命题|断言|公理|应用|例|注|'
    r'Definition|Theorem|Lemma|Corollary|Proposition|Axiom|Example|Application|Remark)'
)

# i_layer：鲁棒条目检测器（覆盖 关键词开头 / 编号在前 / 名称+关键词+尾随编号 三种体例，
# 含多词英文名如 `Polya Convergence Theorem 4.11-3`、`Weierstrass Approximation Theorem 4.11-5`）。
# 用于 check_i_separators 与 fix_i_separators，使分隔线校验不再对名称前缀定理假绿
# （旧 I_ITEM_STRUCT_RE / I_ITEM_NUMFIRST_RE 只认关键词开头与编号在前尾词为结构关键词，
#  漏掉「名称+定理」与「编号在前+非关键词尾词(Requirement)」体例）。
I_ITEM_RE = re.compile(
    r'^\*\*(?:'
    r'(?:定义|定理|引理|推论|命题|断言|公理'
    r'|Definition|Theorem|Lemma|Corollary|Proposition|Axiom)'
    r'|\d{1,3}(?:[.．\-－]\d{1,3}){1,2}\s'
    r'|[\u4e00-\u9fffA-Za-z·.\'\- ]+?\s*'
      r'(?:定理|定义|引理|推论|命题|断言|公理'
      r'|Theorem|Lemma|Corollary|Proposition|Axiom|Definition)'
      r'(?=\s*\d{1,3}(?:[.．\-－]\d{1,3}){1,2})'
    r')'
)

# g_layer._EX_RE。
# 同时识别「编号在前」体例：> **N.M-K 例（…）**。
G_EX_RE = re.compile(
    r'> \*\*(?:例\b(?:\d[\d.]*-[0-9]+|\d+)?\*\*'
    r'|Example\b(?:\s*\d+)?\*\*'
    r'|\d{1,3}(?:[.．-]\d{1,3}){1,2}\s*例)'
)

# g_layer._PF_RE。双语：中文 证明/证明思路/证明梗概/证明概要 + 英文
# Proof / Proof sketch / Proof outline / Proof of <...>。
G_PF_RE = re.compile(
    r'> \*\*(?:证明(?:思路|梗概|概要)?'
    r'|Proof(?:\s+(?:sketch|outline|of\s+[^*\n]+?))?)\b[*.:：]?\*\*'
)

# 🔴 「item 块引用」头的**双语同源**判据（Strogatz 3e 2026-09-27 实测根治）。
# 背景：G 层连续性检测旧用 lib.regexlib.G_HEAD（只认中文 证明|证|例），于是
# 完全相同的结构在**英文源单元**里根本不开块（`> **Example 7.4.1**` 不匹配）、
# 在**中文译单元**里开块并被判「断裂」——同一文档两侧得到不同判定，译者只能
# 用「空 `>` 行」或额外 `---` 规避，两版结构随之分叉（本书 11 处 CN 规避 /
# 18 处 EN 同位裸奔）。本常量把「什么算 item 块头」收敛成语言无关的一份判据，
# 供 G 层连续性与 I 层分隔线检测共用；`G_HEAD` 保持原样供旧消费方使用。
G_ITEM_BQ_HEAD_RE = re.compile(
    # 🔴 可选「N.N.N. 」序标前缀（Rising Sea 3e ch18/0152 等 5 处实测，2026-09-28）：
    #   Vakil 体例条目头自带三级序标（`**18.8.3 Proof of Theorem 18.8.1.**`），旧式
    #   `\*\*\s*(?:Proof\b|…)` 要求关键词紧跟 `**`，EN 侧整头漏判 → 与 CN 侧同构块
    #   （`**18.8.3 定理 18.8.1 的证明。**` 经定中倒装支命中）判定分叉：CN 被 I 层
    #   追 `---`、EN 同位裸奔。前缀剥离只放行 例/Example/证明/Proof/解答/Solution
    #   六个关键词，`**18.2.A Exercise**` 类仍不沾。
    r'^\s*>\s*\*\*\s*(?:\d{1,3}(?:[.．\-]\d{1,3}){1,2}[.．]?\s*)?'
    r'(?:例\b|Example\b|证明(?:思路|梗概|概要)?|Proof\b'
    r'|解答|Solution\b|\d{1,3}(?:[.．\-]\d{1,3}){1,2}\s*例'
    # 🔴 中文定中倒装（Robinson Lie 代数书 ch5/0014 实测）：`**PBW 定理的证明**`
    #   这类标签把关键词放在**末尾**，而英文同位写法 `**Proof of the PBW
    #   Theorem**` 因以 Proof 开头而天然在判据内——只认前缀会让同一结构 CN 侧
    #   被判「bare blank 断裂」、EN 侧放行，两版结构再度分叉。故补一条
    #   「≤24 字符前缀 + 证明/解答收尾」的候选。
    r'|[^*\n]{1,24}?(?:证明|解答))')


# 🔴 「粗体标签头 = 块边界」的**宽判据**——只供 h_mbq「裸空行劈开块引用」一处使用
# （Shafarevich 代数几何 1 附录 2026-09-28 实测根治）。
# 背景：`G_ITEM_BQ_HEAD_RE` 的关键词表只有 例/Example/证明/Proof/解答/Solution 六个，
# 而**同一技能的另一条判据** `_H_MISSING_BQ` 却要求 注/Note/Remark/评注 之类附属块
# **必须**包成 `> **Remark** …`。于是「证明块 → 裸空行 → `> **Remark**`」这一印面
# 合法形态被连续性检测判成「断裂」，写手只能把 Remark 挤进证明块或塞 `---` 规避
# ——即「闸门逼出自撰结构」。本宽判据把「任何以 `**…**` 粗体 run 起头的引用行」
# 认作新块开头：散文续行从不以粗体 run 起头，故保护力度不降，只是不再误报。
# 跨 corpus 标定（D:\study\book 全部最终 md，含 17 本已收官书）：
# **消掉 5 处误报**（Weibel ch6/ch7/ch9、Katok ch9、statistical-inference ch1，
# 全部是 `> **Remark**` / `> **The three basic homomorphisms…**` 型标签块），
# **新增报告 0 处**，其余 612 处判定不变。
G_BQ_BOLD_HEAD_BOUNDARY_RE = re.compile(r'^\s*>\s*\*\*[^*\n]{1,60}?\*\*')


def item_head_inline_body(ln):
    """`>` item 头行**自带**的正文（run-in 形态）；不构成 run-in 头时返回 None。

    判据 = 匹配 `G_ITEM_BQ_HEAD_RE` 后，在该头的粗体标签闭合 `**` **之后**还有非空
    内容。例：`> **Solution.** Sentences 1 and 2 are not propositions …` → 返回
    `Sentences 1 and 2 …`；而 `> **例 3.1.1**`（整行只有标签）→ 返回 None。

    🔴 为什么这条要进 SSOT（Rosen 离散数学 8e + Gardner 抽象代数 全库 27 处 P1 命中
    实测 2026-10-28）：G 层的「半包例子」判据旧把 `body_seen` 定义为「头行**之后**是否
    出现过 `>` 正文行」，于是 run-in 头（正文写在标签同一行）永远算「正文裸奔」，其修法
    = 把后面顶层段落并进同一个 `>` 块。真语料标定（58 本三侧全量）：该判据现存 **10 条
    报告全部是 run-in 头、0 条纯标签头**，且逐条对印面取证（do Carmo 流形导论
    Ch2_5 L35、Ch2_7 L95、Ch3_11 L142、Ch3_14 L451/L528、Ch6_23 L162、do Carmo 曲线
    曲面 Ch5_5 L422 等）均为「run-in 块 → 空行 → 另起散文」的**印面合法形态**——即 10 条
    全是假阳。而按「折进块」去修真语料时，被吞进去的是**人物小传段、`<div>` 图块、表**
    （`<div>` 在 blockquote 内还根本无法渲染，见 format_verify G_TERM 注释），交付随与
    印面分叉。故 run-in 头必须视为**块已完整**：块后散文若要分隔，由 I 层按既有规则追
    `---`（该层用「块内另有正文行」定义完整，不受本次影响）。
    """
    # 🔴 用「该行**最后**一个 `**` 之后」取正文，不用 `G_ITEM_BQ_HEAD_RE`
    # 的 match.end()。后者对中文定中倒装分支（`> **证明**：`）只匹配到
    # 「证明」就结束，rest 里残留 `**：`，`find('**')` 后 tail='：' 被误当
    # 正文 → 纯标签头被判 run-in → 半包 Proof 全库漏检（Weibel CN 41 处、
    # Lee ISM 例8.36 2026-12-16 实测）。
    # 🔴 取「**第一个**粗体标签闭合 `**` 之后」的正文——不能用 rfind：
    # run-in 头行正文里可能还有第二组 `**`（Lee ISM 流形导论 ch14
    # `> **Example.** … an **abelian Lie algebra**.` 实测），rfind 会取到
    # 行尾那个，把非空正文误判为纯标签头。
    m = re.match(r'^\s*>\s*\*\*[^*]+\*\*(.*)$', ln)
    if not m:
        return None
    tail = m.group(1).strip().strip('：:。.').strip()
    if not tail:
        return None
    # 标签括注（如 `（Koszul）`）是标签的一部分，不是正文
    if re.fullmatch(r'[（(][^)）]{1,20}[)）]', tail):
        return None
    return tail


# ── 共享「条目级 --- 分隔线」补齐（I-LAYER 检测逻辑的唯一实现） ────────────
#
# check_i_separators（校验）与 fix_i_separators（自动修）与 merge_units（拼接期
# 归一化）三处必须**逐字一致**，否则「merge 补齐」与「verify 判定」会出现分歧：
# merge 补了 verify 还判缺，或 merge 补到 verify 不要求的位置。故把「哪些行算
# 条目 + 相邻条目对何时缺分隔线」收敛成这一个纯函数，三处共用。
#
# 判定完全照搬 check_i_separators：条目起始行 = I_ITEM_RE（顶层结构标签，含
# 名称前缀定理/编号在前体例）∪ I_ITEM_EXAMPLE_RE（`> **例` 块引用例）。相邻两
# 条目 (i, j) 若 j-i<=100 且开区间 (i, j) 内既无独立 `---` 也无 `#{1,6}` 标题，
# 则在 j **之前**插入一段顶层 `---`（含上下空行）。跨节标题的大间隙（>100）与
# 已被 `---`/标题分隔者不补，确保对已通过的章节是**空操作**（幂等、跨书安全）。
_ITEM_HEADING_RE = re.compile(r'^#{1,6}\s')


def _find_deficient_item_inserts(lines):
    """返回需要在之前插入 `---` 的条目起始行下标集合（纯检测，无副作用）。"""
    item_lines = []
    for i, ln in enumerate(lines):
        if I_ITEM_RE.match(ln) or I_ITEM_EXAMPLE_RE.match(ln):
            item_lines.append(i)
    item_lines = sorted(set(item_lines))
    inserts = set()
    for idx in range(len(item_lines) - 1):
        i = item_lines[idx]
        j = item_lines[idx + 1]
        if j - i > 100:
            continue
        has_sep = False
        section_between = False
        for k in range(i + 1, j):
            t = lines[k].strip()
            if t == '---':
                has_sep = True
                break
            if _ITEM_HEADING_RE.match(lines[k]):
                section_between = True
                break
        if not has_sep and not section_between:
            inserts.add(j)
    return inserts


def insert_item_separators(lines, owners=None):
    """在缺分隔线的相邻条目之间补齐顶层 `---`（上下各一空行，不重复已有空行）。

    owners 非 None 时须与 lines 等长（逐行归属单元，供回填定位）；补入的分隔线/
    空行归属 None。返回 ``(new_lines, new_owners)``（给了 owners）或 ``new_lines``。
    """
    inserts = _find_deficient_item_inserts(lines)
    if not inserts:
        return (lines, owners) if owners is not None else lines
    new_lines = []
    new_owners = [] if owners is not None else None
    for idx, ln in enumerate(lines):
        if idx in inserts:
            if new_lines and new_lines[-1].strip() != '':
                new_lines.append('')
                if new_owners is not None:
                    new_owners.append(None)
            new_lines.append('---')
            new_lines.append('')
            if new_owners is not None:
                new_owners.append(None)
                new_owners.append(None)
        new_lines.append(ln)
        if new_owners is not None:
            new_owners.append(owners[idx])
    if new_owners is not None:
        return new_lines, new_owners
    return new_lines


# ── 共享「`>` item 块 ↔ 顶层散文」分隔线缺口（writing-rules V-F / `i_prose_sep`）──
#
# 行走逻辑的**唯一实现**，三方共用：`format_verify.check_i_prose_separator`（文档级
# 校验）、`merge_units._assemble`（拼接期归一化）、以及经判据本体间接使用它的交付复位
# 守卫（`tools/sync_delivery_from_units.py` 的 F 层第 6 档）。
#
# 2026-11-02 Fraleigh ch25 实测补这一族：`> **Example…**` 块的**尾行**在
# `0006_section_25_2.md`、紧跟的散文在 `0007_desc_D2.md`，而 `_assemble` 的类型状态机
# 对 `desc` 只在 `prev == "item"` 时补线（此处 `prev == "heading"`）⇒ 复位把交付里
# **必需**的 `---` 当噪声删掉，事后整书 verify 报 `F:2`、rc=1。单元层闸也看不见：
# 它按**单文件**跑，块与散文分属两文件。
#
# 🔴 拼接侧**只补单元边界**上的缺口（靠 `owners` 逐行归属判定）：单元**内部**缺的那条
# 线属于单元本身，归单元层闸管——那里跑同一判据、且带「译本结构继承源本」豁免。跨架
# 1415 个章次-侧实测（2026-11-02）：无条件补线会把 Apostol IANT ch4 CN 那处**译本刻意
# 镜像源本**的豁免位补出一条源侧没有的 `---`（SAME→DIFF，正是 2026-09-27/29 两次根治
# 要防的「两版结构分叉」）；边界口径零翻面，且把 ch25 那类 4 行欠账修成逐字节 == 交付。
# 顶层「非散文」块起始：这些块自带边界语义，item 块与其之间不要求 `---`。
NON_PROSE_START_RE = re.compile(
    r'^(?:---+\s*$|#{1,6}\s|\*\*[^*]+\*\*|\$\$|<div|\s*\||>)')


def find_prose_separator_gaps(lines):
    """→ ``[(块头下标, 块尾下标, 散文行下标)]``（纯检测，无副作用）。

    块 = 以 `G_ITEM_BQ_HEAD_RE` 开头、且头行之外还有正文行的 `>` 引用块（半包块归 G 层，
    不在此重复）；块结束后跳过空行，第一个非空行既不是散文豁免形（`---`/标题/顶层
    `**标签**`/`$$`/表格/`<div`/`>`）也不是新的 item 头 ⇒ 该处缺一条顶层 `---`。
    """
    n = len(lines)
    out = []
    i = 0
    while i < n:
        if not G_ITEM_BQ_HEAD_RE.match(lines[i]):
            i += 1
            continue
        j = i + 1
        body = False
        while j < n and lines[j].startswith('>'):
            if lines[j].strip() not in ('>', '> '):
                body = True
            j += 1
        if not body:
            i = j
            continue                      # 半包由 G 层报，不在此重复
        k = j
        while k < n and lines[k].strip() == '':
            k += 1
        if k < n and not NON_PROSE_START_RE.match(lines[k]) \
                and not G_ITEM_BQ_HEAD_RE.match(lines[k]):
            out.append((i, j, k))
        i = j
    return out


def insert_prose_separators(lines, owners):
    """在「块头与散文**分属两个单元**」处补顶层 `---`（上下各一空行，不重复已有空行）。

    `owners` 须与 `lines` 等长（`merge_units._assemble` 的逐行归属）。单元内部的缺口
    **故意不补**——那是单元自己的内容，已由单元层闸按同一判据裁定（译本侧还带源本继承
    豁免），拼接器不得改写已过闸 DONE 的单元正文。补入的分隔线/空行归属 None，返回
    ``(new_lines, new_owners)`` 以保持逐行对齐（回填据此定位源单元）。
    """
    gaps = [g for g in find_prose_separator_gaps(lines)
            if owners[g[0]] != owners[g[2]]]
    if not gaps:
        return lines, owners
    inserts = set(k for (_i, _j, k) in gaps)
    new_lines, new_owners = [], []
    for idx, ln in enumerate(lines):
        if idx in inserts:
            if new_lines and new_lines[-1].strip() != '':
                new_lines.append('')
                new_owners.append(None)
            new_lines.append('---')
            new_lines.append('')
            new_owners.append(None)
            new_owners.append(None)
        new_lines.append(ln)
        new_owners.append(owners[idx])
    return new_lines, new_owners
