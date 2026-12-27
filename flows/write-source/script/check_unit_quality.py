r"""check_unit_quality.py — 单元级「写对」质量校验（write-source 步骤 5 门控的一部分）

全部复用 verify 流程已有检测脚本，按 verify F 层校验顺序执行，不重新造轮子：
  F 层（按 verify 顺序）：
    1. 裸 Unicode 箭头：`katex_heuristics.find_raw_arrow_errors`
    2. 裸 LaTeX 命令：`katex_heuristics.find_naked_command_errors`
    3. `$` 吞噬前缀：`katex_heuristics.find_swallowed_prefix_errors`
    4. 裸数学/裸函数调用：`katex_heuristics.find_bare_math_errors`
    5. `$` 奇偶配对：内联计算
    6. `$$` 闭合：`check_katex.check_display_math_closure`
    7. 围栏形态（`_fence_issues`，移植 check_katex.py Pass 1 口径）：单行
       `$$...$$` 块（真实 Markdown 预览器不认，而 katex_validate.js 支持、
       closure 只查 EOF——两道渲染检查都看不见）/ `$$` 附着内容 / blockquote
       内 `> $$` 前缺空 `>` 行 / 顶层 `$$` 前缺空行 / `\tag` 在数学模式外
  P 层：
    7. 证明过长：`verbose_gates.check_verbose_proofs`
  H/G 层：
    8. 结构标签：`struct_labels.TOP_LEVEL_HEADER_RE`
    9. example blockquote：`format_verify.check_example_blockquote_lines`
    9b. 块引用/例/证明/列表结构（`_run_format_verify_unit_checks`，临时 .md
        复用 format_verify 原函数，不复制逻辑）：nested_bq / ex_proof_gaps /
        g_quote_continuity（blockquote内 bare blank line 打断连续性）/
        ex_bq_scope（F 层规则17：例块越界吞后续散文/编号条目/小节标题）/
        h_structural_bq / h_stmt_bq / h_ul_bq / h_mbq / k_proof_list /
        n_bq_empty / m_dm_gt；文档级专属（`---` 分隔线 / 标题上下文类：
        i_sep / j_header / l_sep / heading_* / quote_gaps）不搬——孤立单元
        无 `---`、标题即首行，搬了必误报。
  补充：
    10. OCR 残留模式（verify 不覆盖的 OCR 特有命令 / garbled / 编码损坏）
    11. 内容审阅类残留（「没审阅改好」的典型痕迹，writing-rules 明确须剔除）：
        QED 结尾框「口/□」独立行、OCR 乱码重复片段、单元内私造 `#` 标题行
    12. 单元级公式序标对账（`expected_tags` 提供时）：以内容化契约
        （`chapter_tag_map`）要求该单元携带的 `formula.tag` 为真值，缺失（漏写
        编号公式）与编造（多出编号）均判不通过——Q 层是章级末步，单元粒度提前拦
    13. 单元级图片对账（`expected_images` 提供时）：契约节点 image 块为真值，
        按 basename 比对 `<img src>`；缺图（内容丢失）与多图（编造/错位）均不通过
    14. 空正文闸（`content_blocks` > 0 提供时）：契约节点有内容块而单元正文仅剩
        标头 = 整体清空，不通过（desc/item 的幻影节点 content_blocks == 0 允许空；
        exercise 的 0 块节点由第 16 项直接判不通过）
    15. 假省略声明闸：正文写「consolidated problem set / omitted here / 此处省略 /
        综合习题集」等措辞即不通过——有单元的习题节点必为 consolidated=false，
        该措辞既虚假又掩盖题面缺失；豁免两条：① 命中措辞原样见于该单元契约节点
        书源原文（``source_text``，Tier 1 忠实引用）；② **非** exercise/item 单元
        且声明处局部上下文无「习题/证明/整节」内容指向词（``_OMISSION_ANCHOR_RE``）
        = 「omit」的数学用法而非省略声明。无 source_text 不享豁免 ①
    16. 幻影习题条目闸（契约切片缺陷，`utype == "exercise"`）：标题去序标后起于
        句中 / 契约节点零内容块 / 节点携带**别的小节**的编号公式或插图 = OCR 把
        跨条目续行切成独立条目、或把后续小节正文整段吞进习题节点；不通过，须契约
        + 单元同步修（并回碎片、按书源复原题面），改措辞无效
    17. 行内公式边界粘连闸（`math_glue_problems`）：散文（EN 字母/数字/`)`、CN
        汉字）紧贴 `$...$` 任一侧 = OCR 粘连未清理；标点/引号紧贴豁免
    18. 控制字符闸：正文出现 C0 控制字符（`\t\n\r` 除外）即不通过——写手用
        shell/python 内嵌字符串写正文时 `\alpha`/`\beta` 的 `\a`/`\b` 会被转义吞成
        BEL/BS 并**吃掉字母**；损坏落在数学模式内，F 层散文启发式与 tag 对账都看不见
    19. 顶层散文照抄闸（P 层 `check_verbose_paragraphs`，仅在传入 `ext_dir`+`ch`
        时跑）：与源书 `page_*.json` 8-gram 字面重合 ≥60% 的长散文段 / >1200 字墙式
        段 = Tier 2 未改写。**单元级**跑而非只在步骤 8 合并 md 跑：P 层文件级闸门
        要求「整份 md ≥6 段违规」才 FAIL，一章摊到 6 个节文件后每文件 1–2 段照抄
        恰好隐身（Rosen 8e ch1 实测：18 段落 → 步骤 5 全绿、步骤 7 verify 才 FAIL）
    20. 习题块题号缺号闸（`exercise_run_gap_problems`）：契约登记的习题单元里行首
        题号必须构成连续号段（原书每节习题集恒为 1..N），跳号 = 题面被漏写；区间号
        「**Exercises 2-4.**」按覆盖的每一号计。跨单元的洞由章级闸
        `problem_coverage.chapter_exercise_problems`（gate_units 章级闸 ⑮）接力；
        **写的是不是本题**由 `duplicate_exercise_statement_problems`（章级闸 ⑯）接力
    21. 流水线元话语闸（`_META_EXCUSE_RE`）：正文出现「契约节点 / manifest entry /
        outside this page group / 题面未在本单元重现」等**内部工序说明**即不通过——
        这类句子的功能就是解释内容为什么缺席，等于拿工序理由替换正文（Rosen ch5 §5.4
        习题单元实测：整单元只有 4 行关于契约切片的说明，一题未写，判据 14/15 全绿灯）
    22. 登记习题单元零题面闸：`utype == "exercise"` 且节点 `content_blocks` > 0，而正文
        **认不出任何一条习题条目**（既无集内序号 `1.`/`**Exercise 29.**`，也无带该单元
        契约键的粗体标头 `**20.1.3.**`——两类形态缺一即假阳，Katok 全书只用后者）= 题面
        被占位文字换掉；判据 14 只拦「正文为空」，拦不住「非空但无题面」
    24. 源单元语言闸（`source_language_problems`，仅在传入非中文 `source_language`
        时跑）：EN/DE 等非中文源语言的书，步骤 5 源单元正文**不得出现中文**（中文属
        步骤 6 译文层）——本库原先只有反方向的 `english_residues`，源侧零拦截，
        Shafarevich《Basic AG 1》I 实测 119 个源单元被并行写手写成中文。
        （#23 = `label_key_problems`，由 gate_units 侧调用，故本模块条目跳号对齐全局编号）
    25. 松散 OCR 数学形态闸（`loose_math_problems`）：V-C「严禁照抄 OCR」此前无机械
        判据——`v ^ { \prime }` / `\frac { a } { b }` / `3 . 1 . 1` 原样搬进单元也能
        RESULT OK。只扫数学片段（行内 `$...$` + `$$` 围栏内的整行），散文不看。
    26. 占位符残留闸（`placeholder_problems`）：`@@ARRAY@@` 一类 `@@NAME@@` 标记出现在
        正文即不通过。Rosen 8e ch9/0157 译文把整块 array 换成 `@@ARRAY@@` 交回并进了
        交付 md；parity 判据 9 今天已能抓「显示式被换掉」，但它**只比 `$$` 块**（拿占位
        符换掉表格 / 散文时整条失明），且要等章级重跑才生效——本闸不看语义、只认形态，
        在单元交回当刻即拦。全库 80990 个 md 标定仅 2 文件命中（该单元 + 其交付 md）
        = 0 假阳。
    27. 空展示块闸（`empty_display_problems`）：`$$` 成对而块内无内容 → 不通过（公式
        被整体删空）。`$$` 闭合判据只查成对、tag 对账只管契约要求编号的块，两者都看不见
        无编号空块。🔴 按奇偶顺序 walk 围栏，不用成对正则（成对正则把相邻两块配成空块，
        全库假阳 1701 文件；顺序扫描只剩 Shafarevich ch4 两个修前备份）。
        #26/#27 对**全部**单元类型生效（含 section / chapter 标头单元）。
  🔴 本模块只做静态/启发式检测；**真实 KaTeX 渲染**（`katex_render.run_render_check`，
    katex_validate.js 按章批量跑、错误映射回单元）由 `gate_units.gate_chapter` 承担。
  🔴 调用方（gate_units / flow_runner 证据复核）必须 **fail-closed**：本函数抛异常时
    该单元按「质量未达标」处理，绝不放行。

用法：``check_unit_quality.check_body(utype, name, body) -> (ok, problems)``
译文语言残留：``check_unit_quality.english_residues(body) -> problems``（仅
units-translate 单元调用，由 gate_units 翻译分支与 check_translate_parity 共用）
"""
import os
import re
import sys
from pathlib import Path

for _c in [Path(__file__).resolve(), *Path(__file__).resolve().parents]:
    if (_c / "SKILL.md").exists():
        _ROOT = str(_c)
        break
else:
    _ROOT = str(Path(__file__).resolve().parents[2])
for _p in (_ROOT, os.path.join(_ROOT, "lib"),
           os.path.join(_ROOT, "verify", "format_verify", "script"),
           os.path.join(_ROOT, "verify", "verbose_gates", "script"),
           os.path.join(_ROOT, "verify", "script")):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import lib.boot as _boot
_boot.setup()

# ── 复用 verify 已有检测（全部 import，不重新实现）────────────────────────
from check_katex import check_display_math_closure   # F 层：$$ 闭合
from katex_heuristics import (                        # F 层：裸数学检测
    find_bare_math_errors,
    find_raw_arrow_errors,
    find_naked_command_errors,
    find_swallowed_prefix_errors,
    find_display_fence_damage_errors,
)
from verbose_gates import check_verbose_proofs,        \
    check_verbose_paragraphs        # P 层：证明过长 / 顶层散文照抄
from struct_labels import TOP_LEVEL_HEADER_RE         # H 层：结构标签
from format_verify import check_example_blockquote_lines  # G 层：example blockquote
# 习题题号判据（集标题 / 题号两体 / 号段切分 / 缺号）与 gate_units 的**章级**跨单元
# 号流闸同源——同一判据两处实现必然分叉（本 skill 已多次踩过）。
from lib.problem_coverage import (
    EXER_SET_HEAD_RE, exercise_item_numbers, exercise_item_pairs,
    exercise_run_gaps_typed, printed_ordinal_heads, norm_ordinal)

# ── 复用 format_verify 文档级检查（块引用/例/证明/列表结构），单元级化 ──
# 这些检查在 verify 里以文件为输入；单元门控把单元正文写到临时 .md 后复用原函数，
# **不复制逻辑**（保持单一真相源，避免已踩过的「三份分叉」坑）。文档级专属的
# `---` 分隔线 / 标题上下文类检查（i_sep / j_header / l_sep / heading_* /
# quote_gaps）不搬——孤立单元里无 `---`、标题即首行，搬了会误报。
# 🔴 块引用内 bare blank line（blockquote内无 `>` 前缀的空行）检查已加入——
# 这在单元级别也是正确的，因为单元中也可能有blockquote内的bare blank line
# 打断块引用连续性。
from format_verify import (
    check_nested_blockquotes,          # G: > > ** 嵌套块引用
    check_example_proof_gap,           # G: 例与证明间断裂 / 同行
    check_g_quote_continuity,          # G: blockquote内 bare blank line 打断连续性
    check_example_block_scope,         # F17: 例块越界吞后续散文/条目/标题（规则17）
    check_i_prose_separator,           # I: item 块结束后接顶层散文缺 `---`
    check_h_structural_blockquote,     # H: 结构标签误入 `>` / 孤儿空 `>`
    check_h_statement_in_blockquote,   # H: 陈述内容误包 `>`
    check_unlabeled_blockquotes,       # H: `>` 块无标签
    check_labels_missing_blockquote,   # H: 标签在顶层未包 `>`
    check_proof_after_list,            # K: 列表末项后直接接新块无空行
    check_excessive_bq_empty_lines,    # N: 连续空 `>` 行
    check_displaymath_gt,              # M: `$$` 块内泄 `>`
    # 🔴 译本结构继承豁免的**判据本体**住在 format_verify，与文档级 `FLayer.run` 同一份
    # 实现（族多重集 / 分隔线指纹 / 标记常量）；本模块只补「配对源单元」这一件事。
    inherited_structure_exemptions,    # 源/译结构继承判据 → 可豁免标记集合
    MBQ_ERR_MARK,                      # 必包判据消息标记
    ISEP_ERR_MARK,                     # I 层分隔线判据消息标记
)

# ── 本模块专有：OCR 公式残留（verify 不覆盖）──────────────────────────────
_OCR_FORMULA_PATTERNS = [
    (r"\\ensuremath\s*\{", "OCR 残留 \\ensuremath（应改为直接 KaTeX）"),
    (r"\\pmb\s*\{", "OCR 残留 \\pmb（应改为 \\mathbf 或 \\boldsymbol）"),
    (r"\\boldsymbol\s*\{[^}]*\}\s*[A-Za-z]", "OCR 残留 \\boldsymbol 在数学模式外"),
    (r"[\u00e0-\u00ff]{3,}", "garbled Unicode 片段（OCR 编码错误）"),
    (r"\\sun\b", "OCR 残留 \\sun（应改为具体数学符号）"),
    (r"\\b\s*\{", "OCR 残留 \\b 命令"),
    (r"\\E\s*\{", "OCR 残留 \\E（应改为 \\operatorname{E} 或具体符号）"),
    (r"\ufffd", "replacement character（U+FFFD）残留（编码损坏，须回源修正）"),
]

# ── 本模块专有：内容审阅类残留（「没审阅改好」的典型痕迹）─────────────────
# QED 结尾框独立行（writing-rules「内容清理与保真」明确须剔除；∎ 同属裸 Unicode
# 数学字形，也不该以独立行形式出现）。
_QED_BOX_LINE_RE = re.compile(r"^[口□■◻◼∎]$")
# 单元内出现 ATX 标题行 = 自造层级 / 把标题并进条目（标题是独立 section 单元；
# writing-rules：不得自创层级、不得无中生有）。
_HEADING_LINE_RE = re.compile(r"\s{0,3}#{1,6}\s")
# 🔴 「假省略声明」：把没写的习题谎称「原书把它们收进了综合习题集，此处省略」。
# 拆分期（split_draft_units）对契约 `consolidated=true` 的章末集中习题块**根本不
# 生成单元**——因此凡是存在单元的习题节点一律 consolidated=false（穿插/逐节习题，
# 收录规则要求题面完整在位）。正文里出现下列措辞即等于对读者作虚假声明，且实际
# 掩盖了整节题面缺失（曾在 Katok ch20 一次掩盖 22 道题）。
_OMISSION_CLAIM_RE = re.compile(
    r"consolidated\s+problem\s+set|omitted\s+here|not\s+reproduced\s+here"
    r"|collected\s+as\s+a\s+consolidated"
    # 🔴「代表性/节选」式自我开脱（Rosen 8e ch6 实测：§6.5 习题集印 1–68 题，写手
    # 只写 15 题并补一句 "Representative exercises follow."，B 层随即报 53+43 处缺号。
    # 这类措辞与「此处省略」同罪：把没写的题面藏进「挑了几道」的说法里。）
    r"|representative\s+exercises?|selected\s+exercises?|sample\s+exercises?"
    r"|a\s+selection\s+of\s+(?:the\s+)?exercises?|only\s+some\s+(?:of\s+)?the\s+exercises?"
    r"|exercises?\s+(?:are\s+)?not\s+(?:all\s+)?included|representative\s+problems?"
    r"|此处省略|此处从略|不再收录|未予收录|省略未收"
    r"|代表性习题|部分习题|习题选录|习题从略|略选|选录"
    r"|归入综合习题|综合习题集", re.I)
# 🔴 措辞指向**被省掉的总结内容**（习题 / 证明 / 整节）才算掩盖缺失。习题与编号项
# 单元正文必须完整，一律直接判（不看措辞语境）；desc / section 等散文单元里
# 「omit」常是**数学用法**（Katok ch5 D21：「a second chart … covers the vertically
# downward vectors omitted here」= 第一张图不覆盖竖直向下向量，是正文内容本身），
# 无内容指向即不构成虚假声明，否则门控对忠实转写的散文假阳。
_OMISSION_ANCHOR_RE = re.compile(
    r"exercise|problem|习题|综合题|题面|证明|proof|本节|该节|全节|末节|本章"
    r"|this\s+section|these\s+sections|that\s+section|section\s*[§]?\d"
    r"|all\s+the\s+exercises", re.I)
# 判「内容指向」只看声明处**局部上下文**（±字符），不做全篇搜索：散文单元正文长，
# 全篇搜「proof / 节」几乎必命中，等于没豁免。
_OMISSION_CTX = 160
# 🔴 「流水线元话语」= 写手把**内部工序**写进了读者看的正文，并借它解释为什么内容缺席。
# Rosen 8e ch5 §5.4 习题单元（2026-09-26 实测）正文只有一句
#   「The contract node for the Section 5.4 exercise set covers only the printed page 381 …
#     so their statements are not reproduced in this unit.」
# ——整节题面一条没写，改写成一段关于**契约切片**的说明。它绕过了判据 14（正文非空）
# 与判据 15（措辞不在 ``_OMISSION_CLAIM_RE`` 词表里），一路绿灯到合并后仍是缺内容。
# 判据只认**指向流水线自身**的措辞（契约/manifest/页组/本单元 + 「题面未在本单元重现」），
# 不做泛化搜索：`unit` 一词在物理/经济正文里是普通名词，泛搜必假阳。
_META_EXCUSE_RE = re.compile(
    r"(?:the|this|a|each)\s+(?:contract|manifest)\s+(?:node|entry|record|unit|slice)"
    r"|\bcontract\s+node\b|\bmanifest\s+(?:entry|record)\b"
    r"|outside\s+this\s+page\s+(?:group|range|span)"
    # 🔴 英文侧裸形态（Rosen 8e ch5/0090 实测漏网 2026-09-27：整单元正文只有一句
    #   「This unit's page group carries the closing part of the Section 5.3 exercise set …
    #     those exercises are recorded in … because the contract assigns them to that
    #     exercise node」——旧词表要求 `outside this page group` 全短语，故整段躲过；
    #   中文侧「页组」早在词表里，于是**同一缺陷只在译文层暴露**（源侧 0 命中 = 失明）。
    r"|\bthis\s+unit'?s\b|\bthese\s+units'?s\b"
    r"|\bpage\s+(?:group|range|span)s?\b"
    r"|\bcontract(?:s|ing)?\s+(?:assigns?|assigned|splits?|split|sliced?|groups?|records?|puts?|uses?)\b"
    r"|\bare?\s+recorded\s+in\s+the\s+(?:contract|manifest|exercise|section|unit|chapter)"
    r"|(?:statements?|exercises?|problems?|content)\s+are\s+not\s+"
    r"(?:reproduced|included|present)(?:\s+in\s+this\s+(?:unit|entry|file))?"
    r"|not\s+reproduced\s+in\s+this\s+(?:unit|entry)"
    r"|契约节点|契约的?条目|契约切片|清单记录|页组|页区间"
    r"|(?:题面|习题|内容)[^。\n]{0,12}未在本单元|本单元[^。\n]{0,8}未收录", re.I)

# 🔴 「幻影习题条目」= OCR 把**跨条目续行**切成独立条目。抽取器按「序标 + 句号」
# 认条目，而正文里 `…Theorem | 20.1.3. Let Per(t,ε)…`、`…(Definition | 20.2.5). In
# analogy…` 这类断行同样形如序标，于是后半段被登记成一条「习题」。三种可机械判定
# 的痕迹（曾在 Katok 全书命中 24 处，最严重一例让 ch20 20 道题被谎称省略）：
#   (a) 条目标题起于**句中**（去掉序标残留后以小写字母 / `)` / `,` 开头）；
#   (b) 节点**零内容块**——真习题不可能一块都没有；
#   (c) 节点携带的编号公式 / 插图的**小节号 ≠ 该习题自己的小节号** = 把后续小节
#       正文整段吞进习题节点（Katok ch9 的 9.1.5 吞了 §9.2 全节 684 块 4 图）。
# 判据只到「该单元对应的契约节点有幻影痕迹」为止：修法是把碎片并回上一条目、
# 按书源复原题面（契约 + 单元同步），不是把单元改措辞。
# 两条按**单元正文形态**豁免（Leinster 全书 37 处误伤回归）：
#   ① 标题去残留后以 `a)` / `b.` 等**子题标号**起头 = 原书分小题习题的合法
#      条目（题面本身就是 "(a) Show that…"），不是句中续行；
#   ② content_blocks==0 但题面其实**已落地单元正文**（name 非句中起头时）：
#      契约 name 自带完整题面（信息量 ≥6：CJK 逐字、拉丁词逐词，见 `_statement_weight`，
#      如组标题 "Interactions between adjoint functors and limits"）；或正文**加粗标签**
#      里写出本条目编号
#      （"Exercises 4.3.15 Prove Lemma 4.3.8" 这类短题面，正文 `**4.3.15**`
#      即落地证明；Katok 残渣 "for fows." 句中起头 → 两条均不适用，照旧拦）。
#      两条豁免都要求正文非空（空正文照常 FAIL，防措辞掩盖）。
_LABEL_RESIDUE_RE = re.compile(r"^[\s)\],;.0-9*†\-(/]+")
_FIG_CHAPTER_RE = re.compile(r"(?:ch0*|appendix)(\d+|[A-Za-z])[_/]fig", re.I)
# 图号「章.节.序」形态（≥3 段数字）才携带小节信息，可据图号反推所属小节；
# 「章.序」（2 段，Vakil/Katok/Weibel 章级计数器 Figure 5.2）不含小节信息，绝不反推。
_FIG_NUM_RE = re.compile(r"fig(\d+(?:[.\-]\d+){2,})", re.I)
# 子题标号形态：单个/双/三个字母 + `)` 或 `.`（"(a)" 去残留后剩 "a) …"）
_PART_LABEL_RE = re.compile(r"^[a-z]{1,3}[.)]\s")
# 结构性条目标签关键词：正文 own-key 粗体头含之 = 真·自洽条目（非裸序标残渣）。
_LABEL_KEYWORD_RE = re.compile(
    r"(Exercise|Example|Theorem|Definition|Lemma|Corollary|Proposition|Problem|"
    r"Solution|Remark|Note|Algorithm|Proof|"
    r"习题|练习|例题|例|定理|定义|引理|推论|命题|问题|注|算法|证明|证)")
# 词元（字母词，含中日韩），用于判 name 是否「自带题面」而非两三词残渣
_WORD_TOKEN_RE = re.compile(r"[^\W\d_]+")
_NAME_STATEMENT_MIN_WORDS = 6
# 🔴 CJK 按**字**计，不按「一个连续串 = 一个词元」计（Arnold 中文书 ch7/appendixD
#   实测 2026-09-29）：`问题2 证明实轴上每个 1-微分形式都是某函数的微分` 在旧计法下
#   只有 3 个词元（数字与连字符把汉字串切成三段），远低于阈值 6 → 印面真习题
#   （PDF p.137 逐字可查）被判「契约习题节点不含任何内容块 = OCR 切片残渣」。
#   汉语语素基本单音节，一个汉字即一个语料单位，故汉字逐字计数、拉丁词仍逐词计数。
#   残渣照旧拦：Katok 类 `for fows.` / 「的量」之类仍不足 6。
_CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff\u3040-\u30ff\u31f0-\u31ff]")


def _statement_weight(text):
    """题面信息量：CJK 逐字计数 + 非 CJK 拉丁词逐词计数。"""
    s = str(text or "")
    cjk = len(_CJK_CHAR_RE.findall(s))
    latin = len([t for t in _WORD_TOKEN_RE.findall(s) if not _CJK_CHAR_RE.search(t)])
    return cjk + latin


def _name_carries_statement(name):
    """契约 name 是否自带完整题面（信息量 ≥6 而非切片残渣）。"""
    return _statement_weight(name) >= _NAME_STATEMENT_MIN_WORDS


def node_has_statement(name, content_blocks=0):
    """契约习题节点是否**带可核对的题面**（跨闸共用谓词）。

    两条独立证据任一成立即算：① 节点子树含内容块（text/formula/image）；② 契约
    ``name`` 自带完整题面——中文短题常整行进 name 而不生成 text 子块（Arnold ch7
    ``问题2 证明实轴上每个1-微分形式都是某函数的微分``，PDF p.137 印面可查）。
    🔴 本章级重号闸与幻影习题闸必须用**同一个**谓词：否则一边「name 带题面 = 放行」、
    另一边「content==0 = 碎片必报」，同一节点两种结论，写手无从两全（2026-09-29 实测）。
    """
    try:
        if int(content_blocks or 0) > 0:
            return True
    except (TypeError, ValueError):
        pass
    return _name_carries_statement(name)


def _key_ordinal(key):
    """``4.3-15`` / ``4.3.15`` -> ``4.3.15``；无分段序标（如 ``6_3``）返回 None。"""
    parts = [p for p in re.split(r"[.\-]", str(key or "")) if p != ""]
    return ".".join(parts) if len(parts) >= 2 else None


def _bold_carries_ordinal(body, ordinal):
    """正文任一 ``**加粗**`` 标签含本条目编号 = 题面已落地该单元。"""
    if not ordinal:
        return False
    return any(ordinal in seg for seg in re.findall(r"\*\*([^*]+)\*\*", body))


def _sec_prefix(token):
    """``9.1.5`` -> ``9.1``；不足三段（无小节可判）返回 None。"""
    parts = [p for p in re.split(r"[.\-]", str(token or "")) if p != ""]
    return ".".join(parts[:-1]) if len(parts) >= 3 else None


def phantom_exercise_problems(name, content_blocks, expected_tags, expected_images,
                              key, body=""):
    """习题单元的「幻影条目」判据（见 ``_LABEL_RESIDUE_RE`` 注释）。返回问题列表。

    ``body``：单元正文（供两条形态豁免判定，见注释①②；缺省空 = 不豁免）。
    """
    out = []
    has_body = bool(str(body or "").strip())
    residue = _LABEL_RESIDUE_RE.sub("", str(name or "")).strip()
    # 正文自带与本题 key 一致、且**含结构性关键词**（Exercise/定理/例…）的粗体头 =
    # 完整自洽条目，绝非 OCR 续行碎片——即便契约 name 字段带 OCR 噪声前缀（如星标
    # `⋆`→`*x` 粘在标题前）使其看起来「起于句中」，仍据此豁免误判。豁免条件收紧为
    # 「own-key 粗体头里同时有关键词」：真条目形如 `**Exercise 11.1.K …**`；Katok 残渣
    # 的正文粗体头只是**裸序标** `**20.1.5.**`（无关键词），据以判句中的豁免不成立，照旧拦。
    own_ord = _key_ordinal(key)
    self_keyed = (has_body and bool(own_ord)
                  and any(own_ord in seg and _LABEL_KEYWORD_RE.search(seg)
                          for seg in re.findall(r"\*\*([^*]+)\*\*", str(body))))
    mid_sentence = (residue[:1].islower() and residue[:1].isalpha()
                    and not (has_body and _PART_LABEL_RE.match(residue))
                    and not self_keyed)
    if mid_sentence:
        out.append(
            "契约习题条目「%s…」标题起于句中——OCR 把跨条目续行错切成独立条目"
            "（幻影习题）；须把该碎片并回上一条目、按书源复原本题题面（契约与单元同步）"
            % residue[:24])
    if content_blocks == 0 and not (
            has_body and not mid_sentence
            and (_name_carries_statement(name)
                 or _bold_carries_ordinal(str(body), _key_ordinal(key)))):
        out.append(
            "契约习题节点不含任何内容块（text/formula/image 全空）——真习题不可能"
            "零内容，本单元对应的是 OCR 切片残渣；须在契约层并回上一条目后重拆")
    own = _sec_prefix(key)
    if own:
        cross = [t for t in (expected_tags or []) if _sec_prefix(t) and _sec_prefix(t) != own]
        if cross:
            out.append(
                "习题条目 %s（属 §%s）的契约节点携带后续小节 §%s 的编号公式 %s——"
                "该节点吞并了别的小节的正文，须把这些内容块并回所属小节（契约层）"
                % (key, own, "、§".join(sorted(set(_sec_prefix(t) for t in cross))),
                   "、".join(map(str, cross[:6]))))
        # 插图归属判据（两级）：
        #   ① 跨章：文件名 ``ch{NN}`` 前缀（assign_figures 按章命名 = 权威）≠ 本条目章
        #      → 吞并别章正文；
        #   ② 跨小节：**仅当**图号是「章.节.序」≥3 段（携带小节信息）时，取其前两段的
        #      小节号与本条目小节号比对；「章.序」2 段（Vakil/Katok/Weibel 章级计数器
        #      Figure 5.2）不含小节信息，绝不据第二段反推小节——否则 §5.5 的 Exercise
        #      5.5.G 正常携带的 Figure 5.2 会被误判成「§5.2 的图」。
        img_cross = []
        own_segs = [s for s in re.split(r"[.\-]", str(key)) if s != ""]
        own_ch = own_segs[0].lstrip("0").upper() if own_segs else ""

        def _num_prefix2(segs):
            try:
                return ".".join(str(int(x)) for x in segs[:2])
            except (ValueError, TypeError):
                return ".".join(segs[:2])

        own_sec = _num_prefix2(own_segs) if len(own_segs) >= 2 else None
        for p in (expected_images or []):
            sp = str(p)
            fm = _FIG_CHAPTER_RE.search(sp)
            if fm and fm.group(1).lstrip("0").upper() != own_ch:
                img_cross.append("%s(第%s章)" % (sp.split("/")[-1], fm.group(1)))
                continue
            nm = _FIG_NUM_RE.search(sp)
            if nm and own_sec:
                fsegs = [s for s in re.split(r"[.\-]", nm.group(1)) if s != ""]
                if len(fsegs) >= 3 and _num_prefix2(fsegs) != own_sec:
                    img_cross.append("%s(§%s)" % (sp.split("/")[-1], _num_prefix2(fsegs)))
        if img_cross:
            out.append(
                "习题条目 %s（属第%s章%s）的契约节点携带别的小节 / 别章插图 %s——该节点"
                "吞并了后续正文，须在契约层把图块并回所属小节 / 章"
                % (key, own_ch, ("§" + own_sec if own_sec else ""),
                   "、".join(img_cross[:6])))
    return out


def _prose_text(line_list):
    """剥掉数学模式，只留散文段（OCR 残留模式只对数学模式外文本有意义）。

    按 `$` 配对剥除：
      - 先剥 blockquote 前缀 `>`（否则 `> $$` 围栏识别不到，块内公式被当散文）；
      - `$$` 围栏内的行整行跳过（含围栏行本身）；
      - 其余行按单个 `$` 分段，偶数段（数学外）保留。
    """
    out = []
    in_display = False
    for ln in line_list:
        content = re.sub(r"^\s*>\s?", "", ln)  # 剥一层 blockquote 前缀
        s = content.strip()
        if s == "$$" or (s.startswith("$$") and not s.endswith("$$")):
            in_display = not in_display
            continue
        if s.startswith("$$") and s.endswith("$$") and len(s) > 4:
            continue  # 单行 $$...$$ 整行是数学
        if in_display:
            continue
        parts = content.split("$")
        out.append("".join(parts[0::2]))  # 偶数段 = 数学外
    return "\n".join(out)


def _count_inline_dollars(line_list):
    """计算数学模式外的 `$` 总数，奇数 = 未配对。"""
    in_display = False
    count = 0
    for ln in line_list:
        s = ln.strip()
        if s == "$$" or (s.startswith("$$") and not s.endswith("$$")):
            in_display = not in_display
            continue
        if s.startswith("$$") and s.endswith("$$") and len(s) > 4:
            continue
        if in_display:
            continue
        # 剥掉转义的 \$
        content = re.sub(r"\\\$", "", ln)
        # 按 $ 分段，统计 $ 数量 = 段数 - 1
        count += content.count("$")
    return count


# ── F 层围栏形态（移植 check_katex.py Pass 1 的单元化轻量版）──────────────
# katex_validate.js 的状态机**显式支持单行 `$$...$$` 块**（渲染 OK 不报错），
# check_display_math_closure 只查 EOF 闭合——两者都看不见「一对 $$ 挤在一行」
# 这类形态违规，而真实 Markdown 预览器多数不认单行块（显示原文/渲染失败）。
# 故单元门控必须用与 F 层一致的 heuristic 把形态查住。

def _fence_issues(line_list):
    """`$$` 围栏形态检测（F 层口径）。返回问题列表。

    检测（与 verify F 层 check_katex.py Pass 1 同口径）：
      F7a) single-line display math：`$$...$$` 挤在一行（剥 `>` 后）——须拆行；
      F7b) $$ 附着内容：开围栏 `$$xxx` / 闭围栏 `xxx$$`（同行还有内容）——须拆行；
      F7c) blockquote 内 `> $$` 开围栏的上一非空行不是空 `>` 行（如紧接
           `> **证明**：` 文字）——须插一个空 `>` 行；
      F7d) 顶层开 `$$` 的上一非空行是普通文本（缺空行）；
      F7e) `\tag{` 出现在数学模式外（tag 必须在 `$$` 块内）；
      F7f) blockquote 显示式围栏过度缩进 `>    $$`（须归一为 `> $$`）。
    """
    problems = []
    in_math = False        # 顶层 $$ 块
    in_bq_math = False     # > $$ 块
    prev_raw = None        # 紧邻上一非空行（lstrip 原文；空行清空）
    for raw in line_list:
        is_bq = raw.lstrip().startswith(">")
        # F7f：blockquote 显示式围栏过度缩进（`>    $$`）。章级 F 层
        # （check_katex.py Pass 1h）一直判违规，但此处 `content` 先剥掉
        # `>` + 单个空白再 strip()，`>    $$` 与 `> $$` 变得无法区分 →
        # 单元门控全程放行，88 处（Iwaniec-Kowalski ch4/ch21）直到 merge
        # 后的整章校验才暴露。判据与 Pass 1h 同形：`>` 后 2 个以上空白接 `$$`。
        if is_bq and re.match(r"^\s*>\s{2,}\$\$", raw):
            problems.append(
                "over-indented blockquote display math (`>    $$`) — normalize "
                "to `> $$`（围栏独占一行、`>` 后只留一个空格）")
        content = re.sub(r"^\s*>\s?", "", raw) if is_bq else raw
        s = content.strip().replace("\\$", "")
        if s == "$$":
            if is_bq:
                if in_bq_math:
                    in_bq_math = False
                else:
                    if in_math:  # 跨层错位：> $$ 关掉了顶层块
                        in_math = False
                    # F7c：上一非空行必须是空 `>` 行（`>` / `> `）
                    if prev_raw is not None:
                        prev_is_empty_bq = (
                            prev_raw.startswith(">")
                            and re.sub(r"^\s*>\s?", "", prev_raw).strip() == "")
                        if not prev_is_empty_bq:
                            problems.append(
                                "missing empty > line before > $$（blockquote 内 "
                                "`> $$` 前须插一个空 `>` 行，上一行：%s）"
                                % prev_raw.strip()[:30])
                    in_bq_math = True
            else:
                if in_math:
                    in_math = False
                elif in_bq_math:
                    in_bq_math = False
                else:  # F7d：顶层开围栏前须空行（上一非空行不能是普通文本）
                    if prev_raw is not None and not prev_raw.startswith(">"):
                        problems.append(
                            "missing blank line before opening $$（$$ 前须空行，"
                            "上一行：%s）" % prev_raw.strip()[:30])
                    in_math = True
            prev_raw = None
            continue
        if not in_math and not in_bq_math:
            # F7a / F7b：文本模式下的含 $$ 行（纯围栏行已在上面 continue）
            core = s
            if core.startswith("$$") and not core.endswith("$$") and len(core) > 2:
                problems.append(
                    "opening $$ attached to formula content — split onto its own "
                    "lines（%s）" % core[:40])
            elif core.endswith("$$") and not core.startswith("$$") and len(core) > 2 \
                    and "$$" not in core[:-2]:
                problems.append(
                    "closing $$ attached to formula content — split onto its own "
                    "lines（%s）" % core[:40])
            elif core.count("$$") >= 2:
                problems.append(
                    "single-line display math — split $$ onto separate lines（%s）"
                    % core[:40])
        if s:
            prev_raw = raw.lstrip()
        else:
            prev_raw = None  # 空行（含空 `>` 行）= 与上一非空行不再紧邻
    return problems


# ── 复用 format_verify 的单元级可查检查（块引用/例/证明/列表结构）────────────
# 这些检查在 verify 里以「文件」为输入；单元门控把单元正文写临时 .md 后复用原函数，
# 行号相对于单元正文（临时文件即 body 内容），与单元内行一致。文档级专属
# （`---` 分隔线 / 标题上下文）检查不入此列，避免孤立单元误报。
# 🔴 fail-closed：本函数内不吞掉子检查异常——任一子检查抛错会冒泡到 check_body，
#   由 gate_units 统一按「质量未达标」fail-closed 处理（绝不静默放行）。
_FV_UNIT_CHECKS = (
    check_nested_blockquotes,          # G: > > ** 嵌套
    check_example_proof_gap,           # G: 例与证明间断裂 / 同行（返回 (errors, warns)）
    check_g_quote_continuity,          # G: blockquote内 bare blank line 打断连续性
    check_i_prose_separator,           # I: item 块结束后接顶层散文缺 `---`
    check_h_structural_blockquote,     # H: 结构标签误入 `>` / 孤儿空 `>`
    check_h_statement_in_blockquote,   # H: 陈述内容误包 `>`
    check_unlabeled_blockquotes,       # H: `>` 块无标签
    check_labels_missing_blockquote,   # H: 标签在顶层未包 `>`
    check_proof_after_list,            # K: 列表末项后直接接新块无空行
    check_excessive_bq_empty_lines,    # N: 连续空 `>` 行
    check_displaymath_gt,              # M: `$$` 块内泄 `>`
)


# ── 译单元「顶层标签继承源侧」豁免：判据住在 format_verify（SSOT），本模块只负责配对 ──
# 为什么必须有：英文源顶层 `**Examples.**` / `**Notes.**`（复数集体小标题）经
# `_H_MISSING_BQ` 的 `Example(?![\w\-])` **天然不命中**，留在顶层并过源闸；中文没有复数
# 形态，译者照结构写成顶层 `**例。**` / `**注.**` 却命中必包表 → 同一结构「源过 / 译不过」，
# 闸门只剩两条坏出路（改印面结构 / 自撰替代词）。I 层分隔线同族缺陷（英文关键词后置证明头
# 不开块）。根治口径 = 以源单元为结构真值：族多重集 / 分隔线指纹处数与源单元相等 ⇒ 译者
# 逐位镜像了源侧选择 ⇒ 该条对译文放行；多拆/多包/漏分隔线即失衡 ⇒ 照旧 FAIL。
# 🔴 谓词（`top_label_families` / `bq_label_block_then_prose` / 标记常量）**只在
# `verify/format_verify/script/format_verify.py` 定义一份**，与文档级 verify 的 `FLayer.run`
# 共用；本模块只保留「配对源单元正文」这一件 flows 侧的事（`paired_source_body`）。


_UNIT_MARK_LINE_RE = re.compile(r"^<!-- book-summarizer (?:DRAFT|DONE) unit:[^\n]*?-->\r?\n?")


def paired_source_body(units_dir, unit_file):
    """译单元目录 → 配对**源单元**正文（结构继承真值）；非译目录 / 源缺失 → None。

    🔴 路径推导只此一份：`gate_units.gate_chapter`（权威 CLI）与
    `_flow_contract._units_gate_ok`（落账证据趟）此前各推各的，后者根本没推，
    于是「顶层标签族继承 / 分隔线指纹继承」两条译文豁免在落账趟无法生效 →
    权威 CLI 15 章 exit 0、`flow_runner verify` 却报 ch2/0077 必包 FAIL
    （Apostol《解析数论导引》实测 2026-09-29）。检测趟与修复趟共用谓词的延伸：
    **两条消费趟也必须共用这一份配对读取**。

    `units_dir` = `<ex>/book_structure/units-translate/<章目录>`；源侧同章同文件名。
    正文按各消费趟既有口径剥首行标记（`_read_unit` / shadow 的 mark_re 同形）。
    """
    if not units_dir or not unit_file:
        return None
    _abs = os.path.abspath(units_dir)
    if os.path.basename(os.path.dirname(_abs)) not in ("units-translate", "units-translate-en"):
        return None
    src_path = os.path.join(os.path.dirname(os.path.dirname(_abs)),
                            "units", os.path.basename(_abs), unit_file)
    if not os.path.exists(src_path):
        return None
    try:
        with open(src_path, encoding="utf-8") as f:
            raw = f.read()
    except Exception:
        return None
    m = _UNIT_MARK_LINE_RE.match(raw)
    body = raw[m.end():] if m else raw
    return body.lstrip("\r\n").rstrip("\n")


def _run_format_verify_unit_checks(line_list, src_line_list=None):
    """把单元正文写临时 .md，复用 format_verify 的单元级检查，返回问题字符串列表。

    复用而非复制：与 verify FLayer 同一份逻辑，杜绝「三份分叉」。行号即单元内行号。

    ``src_line_list``：配对**源单元**正文行（`units-translate` 的两条消费趟都经
    `paired_source_body` 取得）。非 None 时启用「结构继承」豁免——判据与文档级
    `FLayer.run` 同一个函数 `inherited_structure_exemptions`，杜绝「两份分叉」。
    """
    import tempfile
    with tempfile.NamedTemporaryFile("w", suffix=".md",
                                     encoding="utf-8", delete=False) as f:
        f.write("\n".join(line_list))
        tmp = f.name
    try:
        problems = []
        for fn in _FV_UNIT_CHECKS:
            res = fn(tmp)              # 任一异常向外冒泡 → fail-closed
            if isinstance(res, tuple):
                msgs = res[0] if res else []
            else:
                msgs = res or []
            for m in msgs:
                problems.append("[F/H-unit] " + m.strip())
        # F 层规则17 `ex_bq_scope`：纯行列表函数（不读文件），与文档级
        # `FLayer.run` 同一实现。单元级同样有效——ITEM（块内独立编号条目头）与
        # SECTION（块内小节标题）不依赖跨单元比较；DUP 在同一单元里同时出现
        # 「块内引用」与「顶层原文」时命中（跨单元的重复仍由合并后 F 层兜底）。
        for m in check_example_block_scope(line_list):
            problems.append("[F/H-unit] " + m.strip())
        if src_line_list is not None:
            _ex = inherited_structure_exemptions(line_list, src_line_list)
            if 'h_mbq' in _ex:
                problems = [p for p in problems if MBQ_ERR_MARK not in p]
            if 'i_prose_sep' in _ex:
                problems = [p for p in problems if ISEP_ERR_MARK not in p]
        return problems
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


# ── 翻译语言残留检测（仅译文单元调用；gate_units units-translate 分支 / parity 共用）──
# 2026-09-24 real-analysis-for-graduate-students ch21/22 教训：parity 旧判据
# 「译文哈希 == 源文哈希」只抓逐字未动；把 `> **证明**：` 译掉、标签与证明散文
# 仍整段英文的**半截翻译**因哈希一变即逃逸。本函数给出不看哈希、只看语言的机械判据。
_CJK_CHAR_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
_EN_ITEM_LABEL_RE = re.compile(
    r"\*\*\s*(Theorem|Proposition|Lemma|Corollary|Definition|Remark|Example|Exercise|"
    r"Problem|Solution|Answer|Proof|Notation|Claim)\b[^*\n]*\*\*")
_EN_PROSE_MIN_RUN = 8     # 连续英文词 ≥8 = 成句散文，不可能是术语/人名豁免情形
_EN_PROSE_MIN_CHARS = 40  # 行短于此按专名/括注处理，不判散文残留
# 源单元语言闸（#24）：连续汉字 ≥ 此数才判「中文正文」。低于 5 的命中在已收官
# EN 书里全是 OCR 单字残迹（□→口、λ→入、≡→三）或双语括注（范式 / 基本概念）。
_SOURCE_CJK_RUN_MIN = 5


def _en_word_run(text):
    r"""最长连续英文词数（数字/符号/非 ASCII 连字符词均打断）。

    🔴 **单字母不算英文词**（statistical-inference appendixA/0006 实测）：Mathematica
    输入行 `In[6]:= Clear[f, g, u, v, x, y, a, b, c]` 在旧口径下得到「Clear + 9 个
    单字母标识符」= 10 连击，误报为「未翻译英文散文」，但这行是**语言中立**的代码，
    与源书逐字节一致、不该译。改成 `len>=2` 后，`f/g/u/v/x/y/a/b/c` 一律打断，
    run=0 → 不再误报。反向：真正的英文残留（Rosen 8e ch3 伪码注释
    `{location is the subscript of the term that equals x}`；ch21/22 事故里
    `First suppose that X and Y are both non-negative and bounded by a positive
    integer M`——此处的 X/Y/M 都写作 `$X$` `$Y$` `$M$`，**在上游 english_residues
    先剥** `\$[^$\n]*\$` → 传入本函数的字符串里根本不含变量字母）都是多字母词
    连击，≥8 命中不变。本改动对 run 计数是**单调不增**：只可能减少误报、不可能
    新增误报，因此放宽单字母不会漏任何真实英文残留。
    """
    best = cur = 0
    for tok in re.split(r"\s+|[,;:.!?()\[\]\"'“”‘’]+", text):
        if not tok:
            continue
        if re.fullmatch(r"[A-Za-z][A-Za-z'-]+", tok):
            cur += 1
            best = max(best, cur)
        else:
            cur = 0
    return best


_CJK_RUN_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]{%d,}"
                         % _SOURCE_CJK_RUN_MIN)


def copied_prose(source, target):
    """Ignore typographic edits to prose, but allow identical formulas and names."""
    def words(text):
        text = re.sub(r"<!--[\s\S]*?-->|<[^>\n]+>|\$\$[\s\S]*?\$\$|\$[^$\n]*\$", " ", text)
        return re.findall(r"[^\W\d_]+", text.casefold())
    tokens = words(source or "")
    return len(tokens) >= 4 and tokens == words(target or "")


def source_language_problems(body, language):
    """源单元语言残留检测 → 问题列表（空 = 干净）。`english_residues` 的**对偶**。

    为什么需要：写作规则「源语言优先」规定步骤 5 的源单元必须用**书籍语言**书写，
    中文只属于步骤 6 的译文层（`units-translate/`）。写手若把源单元写成中文，
    后续译文层要么没内容可译、要么与源单元同文，双语产物随之失真。本库原来只有
    反方向闸门（`english_residues` 拦「中文译单元里残留英文」），源侧零拦截，
    于是并行写手批次各按理解落笔，整批单元语言不一致
    （Shafarevich《Basic AG 1》I 实测：EN 书 119 个源单元正文含中文，57 个整段中文）。

    判据：`language` 为非中文源语言时，正文行（跳过首行标记、HTML 图块行、`#` 标题行）
    出现 **≥ _SOURCE_CJK_RUN_MIN 个连续汉字** = 中文短语/句子 → 报。🔴 为什么不认「任意
    一个 CJK 字符」（8 本已收官 EN 书标定，2026-09-28）：单字命中几乎全是**别的缺陷**
    或**故意的双语括注**——OCR 把 QED 框 □ 读成 `口`、λ 读成 `入`、≡ 读成 `三`、`+` 读成
    `十`（Weibel / Serre / Robinson 各书实测数十处，自有 OCR 残留闸管），而
    `**Definition A.1-2 (Paradigm 范式)**` 是写手为读者加的术语对照，不是中文正文。
    整段中文必然含 ≥5 连续汉字，跑不掉。
    🔴 只对**明确传入非中文语言**的调用生效：调用方拿不到语言（None）= 该闸不跑，
    绝不误伤中文书（CN 书源正文本就中文）。
    """
    if not language or str(language).lower() in ("zh", "cn", "chinese", "中文"):
        return []
    probs = []
    for i, ln in enumerate(body.splitlines(), start=1):
        t = ln.strip()
        # 🔴 `#` 标题行豁免（2026-09-28 全库标定）：本闸拦的是**承载内容的散文**，
        #   标题行由 `merge_units.heading_emptied_by_cjk_clean` 单独管——它拒绝「题名只有
        #   中文」的英文侧标题（clean_cjk 剥完什么都不剩 = 交付里那章没题名）。
        #   🔴 历史：当初豁免放行的 9 个 `# Chapter N: <纯中文题名>`（Evans ch7/8/11/12 +
        #   Arnold-ODE ch1-5）不是双语括注，而是**缺陷**——2026-10-30 已按印面改成英文题名，
        #   改后复普查 EN 侧单元标题行含 CJK 的 = 0（39 份 EN manifest 全扫）。
        #   所以这道豁免是**前瞻放行**（写手日后加「保留英文题名」的对照标题），不是
        #   在替存量假阳背书名；两道口径合起来才完整：括注合法，题名不能只有中文。
        if not t or t.startswith(("<div", "</div", "<img", "<!--", "#")):
            continue
        hit = _CJK_RUN_RE.search(t)
        if hit:
            probs.append("  x L%d: 源单元（书籍语言 %s）正文出现中文短语 %r——"
                         "步骤 5 源单元须用书籍语言书写，中文属步骤 6 译文层："
                         "%s" % (i, language, hit.group(0), t[:60]))
    return probs


def english_residues(body):
    """译文单元语言残留检测 → 问题列表（空 = 干净）。

    规则 1（标签）：粗体标签以英文条目/证明词开头（``**Theorem 21.10**`` /
    ``**Proof**``）= 标签未翻译；中英并写 ``**定理 21.10（Theorem 21.10）**``
    因 bold 首词是中文不触发。
    规则 2（散文）：剥掉公式 / HTML / LaTeX 命令后**不含任何 CJK**、长度
    ≥40 且含 ≥8 连续英文词的行 = 未翻译英文散文。含 CJK 的行（中文句内嵌
    Lebesgue 等专名）、纯公式行、纯图行天然豁免。
    🔴 **```` ``` ```` 代码围栏不豁免**（Rosen 8e ch3 伪码实测，2026-09-26；
    判据测试 `tests/test_translate_parity_language.py::test_pseudocode_*`）：
    伪码的**语句**（procedure / while / if / return / 赋值 / 标识符 / `<=`）可保留原文，
    但大括号注释 `{location is the subscript …}`、参数类型说明 `n, m: positive integers`、
    整行英文指令 `sort talks by finish time and reorder so that …` 属散文，**必须译**。
    派单简报不要写「围栏逐字不动」——那与本闸冲突，会让译者交出半英文单元。
    """
    problems = []
    m = _EN_ITEM_LABEL_RE.search(body)
    if m:
        problems.append("英文条目/证明标签未翻译：%s" % m.group(0)[:50])
    s = re.sub(r"\$\$[\s\S]*?\$\$", " ", body)
    s = re.sub(r"\$[^$\n]*\$", " ", s)
    s = re.sub(r"<!--[\s\S]*?-->", " ", s)
    hits = []
    for ln in s.split("\n"):
        t = ln.strip().lstrip(">").strip()
        if not t or _CJK_CHAR_RE.search(t):
            continue
        # 🔴 带引号的属性值先归一：属性值内可含 `>`（实测 Koopman ch15 译文
        # `<img alt="... for K>Kc ...">`），否则 `<[^>]+>` 在值内截断，alt 尾巴
        # 被当成「未翻译英文散文」误报（判据测试
        # tests/test_translate_parity_language.py::test_img_alt_gt_not_residue）。
        t = re.sub(r'="[^"\n]*"', '=""', t)
        t = re.sub(r"<[^>]+>", " ", t)
        t = re.sub(r"\*\*[^*\n]*\*\*", " ", t)   # bold 标签交由规则 1 判定
        t = re.sub(r"\\[A-Za-z]+\*?", " ", t)
        t = re.sub(r"[{}&\\$_]+", " ", t)
        t = t.strip()
        if len(t) >= _EN_PROSE_MIN_CHARS and _en_word_run(t) >= _EN_PROSE_MIN_RUN:
            hits.append(t[:60])
    if hits:
        problems.append("%d 行未翻译英文散文（例：%r）" % (len(hits), hits[0]))
    return problems


# ── 主入口 ────────────────────────────────────────────────────────────────
def reconcile_images(want, got):
    """(期望图片 basename 集合, 观测集合) → (missing, extra)。

    别名豁免：契约 image 块若为**未标号占位图**（``chNN_unnamed_K.png``），它是
    书源某图的备用裁剪——assign/figure_index 重跑后契约路径可能滞后（图被重新
    命名为标号文件）。故 missing 中的 unnamed 项与 extra 中的标号图一一配对销账，
    配对成功不报缺图/编造（契约是派生物，重建即自愈）；配不上的仍照报。
    """
    missing = sorted(want - got)
    extra = sorted(got - want)
    pool = list(extra)
    kept_missing = []
    for m in missing:
        paired = False
        if "unnamed" in m.lower():
            mtag = m.split("_")[0]  # 章前缀 chNN：只与**同章**标号图配对
            for i, e in enumerate(pool):
                if e.split("_")[0] == mtag:
                    pool.pop(i)
                    paired = True
                    break
        if not paired:
            kept_missing.append(m)
    return kept_missing, pool


_BOLD_LABEL_LINE_RE = re.compile(r"^\*\*([^*\n]+)\*\*")   # 行首条目/习题粗体标签


# ── 第 17 项：行内公式边界粘连（math glue）────────────────────────────────
# Weibel 全书实战（2026-09-24）：单元正文按 OCR 原样留下「散文紧贴 $...$」的
# 粘连（`maps$C_n \to C_{n-1}$are`、`couple$\varepsilon$&`），门控与 verify 都
# 不查，一路流入合并 md。按 `$` 奇偶分段（偶数段=散文）判两侧：EN 散文以字母/
# 数字/`)` 紧贴公式开界或公式闭界紧贴字母/`(`，CN（units-translate）汉字紧贴任一
# 侧，均判粘连。豁免三类：
#   ① 紧贴标点/引号（`$R$-module`、`$X$;`、`“$n$-胞腔”` 的起引号）；
#   ② 序数后缀（`$n$th`、`$(n-1)$st` = 书排 "nth syzygy" 的合法 LaTeX 写法）；
#   ③ 函数式记法（散文词 + 紧跟 `(` 开界的公式：`cone$(f)$`、`Sheaves$(X)$`，
#      Weibel ch1 通篇如此排版）；`$` 奇数行与 `$$` 围栏行不判（另有判据）。
_GLUE_EN_BEFORE = re.compile(r"[A-Za-z0-9\)]$")
_GLUE_EN_AFTER = re.compile(r"[A-Za-z(]")
_GLUE_HAN_BEFORE = re.compile(r"[\u4e00-\u9fff]$")
_GLUE_HAN_AFTER = re.compile(r"[\u4e00-\u9fff]")
_GLUE_ORDINAL = re.compile(r"(?:th|st|nd|rd|Th|St|Nd|Rd)\b")


def math_glue_problems(body, limit=4):
    """行内公式与散文粘连检测 → 问题列表（按行判，行内 `$` 须成对）。"""
    hits = []
    for ln in str(body or "").split("\n"):
        s = ln.strip()
        if not s or "$$" in ln or s.startswith("<!--") or "\\$" in ln:
            continue
        if ln.count("$") % 2:
            continue
        parts = ln.split("$")          # 偶数段=散文，奇数段=数学
        for k in range(0, len(parts) - 1, 2):
            before, math = parts[k], parts[k + 1]
            after = parts[k + 2] if k + 2 < len(parts) else ""
            if math.startswith("("):
                before = ""            # 豁免③ 函数式：coker$(f_n)$
            if _GLUE_ORDINAL.match(after):
                after = ""             # 豁免② 序数：$n$th、$(n-1)$st
            if _GLUE_EN_BEFORE.search(before) or _GLUE_HAN_BEFORE.search(before):
                hits.append((ln, before[-18:] + "|" + math[:14]))
            elif _GLUE_EN_AFTER.match(after) or _GLUE_HAN_AFTER.match(after):
                hits.append((ln, math[-10:] + "|" + after[:18]))
    if not hits:
        return []
    out = ["行内公式与正文粘连（`$...$` 两侧须有空格，标点/引号/序数/函数式紧贴除外）"]
    out += ["  %s" % frag for _, frag in hits[:limit]]
    if len(hits) > limit:
        out.append("  …共 %d 处" % len(hits))
    return ["\n".join(out)]


# 🔴 第 25 项「松散 OCR 数学形态」判据（Lehmann ch7_b03 2026-10-18 现场）：写手把
#     OCR 的 `v ^ { \prime }`、`\delta _ { n }`、`\begin{array} { l l }`、`3 . 6 2 8 8`
#     原样搬进正文，逐单元自检照样 RESULT OK —— writing-rules V-C「严禁照抄 OCR」是
#     **硬要求**，但门控里此前**没有任何机械判据**，只有该书 `_extract/` 里一次性的
#     探针脚本在数，于是「改好」只保证 KaTeX 能渲染，不保证不是照抄。
#     判据只作用于**数学片段**（行内 `$...$` 之间的内容、`$$` 围栏内的整行，去掉
#     `\tag{}`），因为紧凑 LaTeX 在这三处**从不**出现下列形态：
#       · `x _ { n }` / `v ^ { \prime }`   上下标标记与花括号断开
#       · `\frac { a } { b }`              命令与花括号断开（命令表见 _LOOSE_MATH_CMDS）
#       · `3 . 1 . 1` / `1 0 ^ { 6 }`      数字被逐位摊开
#     散文视图完全不看（表格数字列、年份串、`p. 12` 一类不受影响），
#     `\begin{array}{ccc} 1 & 2 & 3` 这种合法矩阵行也不受影响（`&` 不是空白）。
#     跨库校准（2026-10-18，51 库 units 扫描）：本书已封章 ch1 = 0 处；
#     Katok / Vakil / Kreyszig / Evans 等**已交付**书各有残留（属真实 backlog，
#     已在报告里列出，不在本轮回溯改动）。
_LOOSE_MATH_CMDS = (
    "d?t?frac|sqrt|binom|dbinom|sum|int|limits|substack|left|right|begin|end"
    "|bigg?[lr]?|underbrace|overbrace"
    "|bar|hat|tilde|dot|ddot|check|breve|vec|widehat|widetilde"
    "|math(?:cal|bb|bf|rm|it|sf|tt|frak)|operatorname|text"
)
_LOOSE_MATH_SUB = re.compile(r"[_^]\s+\{")
_LOOSE_MATH_CMD = re.compile(r"\\(?:%s)\s+\{" % _LOOSE_MATH_CMDS)
# 定界/可选参数命令的松散形态：`\left (`、`\Bigl \{`、`\sqrt [ n ]`、`\sqrt [ n ] { x }`
# 里命令与开界符之间断开（紧凑写法 `\left(`、`\sqrt[n]{x}` 从不留空格）。
_LOOSE_MATH_DELIM = re.compile(
    r"\\(?:left|right|big[glmr]?|Big[glmr]?|bigg[glmr]?|Bigg[glmr]?)\s+[\(\[\{|]"
    r"|\\sqrt\s+\["
    r"|\]\s+\{")
_LOOSE_MATH_DIGIT = re.compile(r"\d\s+\.\s+\d|\d\s+\d\s+\d")
_LOOSE_MATH_PATTERNS = (_LOOSE_MATH_SUB, _LOOSE_MATH_CMD,
                        _LOOSE_MATH_DELIM, _LOOSE_MATH_DIGIT)
_LOOSE_MATH_TAG = re.compile(r"\\tag\s*\{[^{}]*\}")
# 修法器（`tools/tighten_loose_math.py`）与判据共用这两组分档：**机械可逆**的形态
# （只是「命令/标记与花括号之间多了空白」，删空白即还原，语义零风险）vs **需读懂**的形态
# （数字被逐位摊开 `1 0 6` / `3 . 1 . 1`——可能是 OCR 摊开，也可能真是漏了小数点或
# 少了一位数，删空白会把错数值焊死成另一个错数值），后者一律留给人工重写。
LOOSE_MATH_MECHANICAL = (_LOOSE_MATH_SUB, _LOOSE_MATH_CMD, _LOOSE_MATH_DELIM)
LOOSE_MATH_SEMANTIC = (_LOOSE_MATH_DIGIT,)
# 反转面 = 上面三档各自的匹配**再向左吃掉一段空白**（`X _ { t }` 的正字是 `X_{t}`，
# 只删判据匹配到的 `_ {` 之间那段会留下 `X _{t}`，仍不是紧凑形）。只多删空白、不多删
# 字符，故反转面是判据面的超集：判据改到的地方一定被改，改过的地方判据必然不再报。
_LOOSE_MATH_INV = (
    # 上下标：空白在 `_`/`^` **任一侧**都删（OCR 常写成 `X _ { t }`，也有 `X _{ t }`、
    # `X _{t}` 半修形——只按判据那一侧修会留下 `X _{t}`，仍不是紧凑形）。
    re.compile(r"\s+[_^]\s*\{|\s*[_^]\s+\{"),
    re.compile(r"\\(?:%s)\s+\{" % _LOOSE_MATH_CMDS),
    re.compile(r"\\(?:left|right|big[glmr]?|Big[glmr]?|bigg[glmr]?|Bigg[glmr]?)"
               r"\s+[\(\[\{|]|\\sqrt\s+\[|\]\s+\{"),
)
# 修法器第二档：括号**内侧**空白（`{ x }`→`{x}`、`[ n ]`→`[n]`、`} {`→`}{`）。
# 数学模式里这类空白不产生任何排版效果（与 `_LOOSE_MATH_INV` 同一性质），但判据第 25 项
# **不看**它（紧凑写法里 `x_{n}` 与 `x_{ n }` 都渲染成下标 n，摊开面没有「必须报」的形态），
# 所以它只进修法器、不进判据——判据面若一起放宽，51 库要重跑一遍（须另拍板）。
# 🔴 例外：text 模式参数（`\text{…}` / `\mbox{…}` / `\operatorname{…}` / `\intertext{…}`）
# 里的空格是**内容**（`\text{ a s }` 印面就是「a s」），故当前作用域里只要有任一花括号组
# 属于 text 模式，该组内的空白一概不删。
_LOOSE_MATH_TEXT_ARG = re.compile(
    r"\\(?:text(?:rm|bf|it|sf|tt|md|sc|normal)?|mbox|hbox|operatorname|intertext"
    r"|parbox|textnormal)\s*$", re.I)


def _tighten_edges(frag):
    r"""删括号内侧与 `} {` 接缝的空白 → `(new, n)`；text 模式组内保守不动。

    只做三种删除：开括号（`{` `[` `(`）之后、闭括号（`}` `]` `)`）之前、`} {` 接缝。
    🔴 被删的空白**至少一侧紧邻括号**，所以不会把两个记号焊成一个新记号：
    `\in T`→`\inT`（改解析）与 `1 0 6`→`106`（语义档，数字摊开须人工读印面）两事故故
    都要求删「字母/数字之间」的空白，本函数不看。控制字**前**的空格同样不删——
    `x \right)`、`\sum_{i} \,` 是正常写法，不是 OCR 摊开。
    片段首尾（紧贴 `$` / `$$` 围栏的空白）也不删，免得碰围栏外观。
    🔴 **反斜杠之后的空白更不删**：数学模式里孤立的 `\ ` 是「可打印空格」命令，
    它是**内容**而非摊开——`{ \ }`（array 的空行）删成 `{\}` 就变成 `\}` 字面闭括号，
    花括号照样配平、KaTeX 却在 `\end{array}` 处炸（随机过程 ch7 0024b 实测）。
    """
    out, n, stack = [], 0, []
    i, ln = 0, len(frag)
    while i < ln:
        c = frag[i]
        if c == "{":
            stack.append(bool(_LOOSE_MATH_TEXT_ARG.search(frag, 0, i)))
            out.append(c)
            i += 1
            continue
        if c == "}":
            if stack:
                stack.pop()
            out.append(c)
            i += 1
            continue
        if c.isspace():
            j = i
            while j < ln and frag[j].isspace():
                j += 1
            prev = out[-1] if out else ""
            nxt = frag[j] if j < ln else ""
            hit = (prev in ("{", "[", "(") or (prev == "}" and nxt == "{")
                   or nxt in ("}", "]", ")"))
            if hit and prev != "\\" and not any(stack):
                n += 1
            else:
                out.append(frag[i:j])
            i = j
            continue
        out.append(c)
        i += 1
    return "".join(out), n



def _lead_strip(line):
    """→ (pos, content)：剥去前导空白与 `>` 序列（反复）后的**原行偏移**与剩余内容。

    口径 = `s = line.lstrip(); while s.startswith(">"): s = s[1:].lstrip()`（判据原先
    就是这么写的）——留偏移是为了让修法器能把改动写回**原行**而不碰散文。
    """
    pos = 0
    while pos < len(line):
        n = pos
        while pos < len(line) and line[pos].isspace():
            pos += 1
        while pos < len(line) and line[pos] == ">":
            pos += 1
        if pos == n:
            break
    return pos, line[pos:]


def line_math_spans(line, in_display):
    r"""一行里的数学片段**偏移** → `(spans, next_in_display)`，spans = [(start, end), ...]。

    🔴 判据（`loose_math_problems`）与修法器（`tools/tighten_loose_math.py`）**共用这一份
    遍历**：口径若有两侧，改到的地方和查的地方就会错开（漏改还在账上、或把判据没看的
    散文当公式改了）。三类覆盖与围栏状态机 = ① `$$` 围栏内的整行（不含围栏标记行本身）
    ② 单行 display `$$…$$` 的内部 ③ 行内 `$…$` 之间的内容。返回空 spans = 本行无数学
    可查（含 `<!--` 首行、奇数 `$`、`\$`、围栏标记行）。
    """
    pos, s = _lead_strip(line)
    if in_display:
        body = s.strip()
        if body == "$$":
            return [], False
        if not body:
            return [], True
        st = pos + len(s) - len(s.lstrip())
        return [(st, st + len(body))], True
    if s.strip() == "$$":
        return [], True
    body = s.strip()
    if body.startswith("$$") and body.endswith("$$") and len(body) > 4:
        st = pos + len(s) - len(s.lstrip())
        return [(st + 2, st + len(body) - 2)], False
    if not body or body.startswith("<!--") or "$$" in body:
        return [], False
    if line.count("$") % 2 or "\\$" in line:
        return [], False
    spans, at, parts = [], pos, s.split("$")
    for k, seg in enumerate(parts):
        if k and k % 2 and k < len(parts) - 1:
            spans.append((at, at + len(seg)))
        at += len(seg) + 1
    return spans, False


def math_frag_iter(body):
    """正文 → 逐行产出 `(行号, 片段文本, 原行)`；判据与修法器共用的消费面。"""
    in_display = False
    for i, ln in enumerate(str(body or "").split("\n"), start=1):
        spans, in_display = line_math_spans(ln, in_display)
        for a, b in spans:
            yield i, ln[a:b], ln


def loose_math_frag_spans(text):
    """→ `[(行下标, start, end, 片段)]`（行下标 0-based）：与 `math_frag_iter` 同一趟，
    但给**原行内偏移**，供修法器就地替换（`tools/tighten_loose_math.py`）。"""
    out = []
    in_display = False
    for k, ln in enumerate(str(text or "").split("\n")):
        spans, in_display = line_math_spans(ln, in_display)
        for a, b in spans:
            out.append((k, a, b, ln[a:b]))
    return out


def _tighten_bare(frag):
    out, n = frag, 0
    for pat in _LOOSE_MATH_INV:
        out, k = pat.subn(lambda m: re.sub(r"\s+", "", m.group(0)), out)
        n += k
    out, k = _tighten_edges(out)
    return out, n + k


def tighten_frag(frag):
    r"""机械档反转：把 OCR 摊开的数学**空白**还原成紧凑写法（只删空白，不删字符）。

    两档（都渲染中性）：①「上下标标记 / 命令 / 定界符」与其开括号之间
    （`x _ { n }`→`x_{ n }`、`\left (`→`\left(`、`\sqrt [ n ]`→`\sqrt [n]`）；
    ②括号内侧与 `} {` 接缝（`x_{ n }`→`x_{n}`、`\frac{ a }{ b }`→`\frac{a}{b}`、
    `\sqrt [n]`→`\sqrt[n]`）。合成 `x _ { n }`→`x_{n}`、`\frac { a } { b }`→`\frac{a}{b}`。
    🔴 三件事**不做**：text 模式参数（`\text{ a s }` 一类，组内空格是内容）、
    字母/控制字与后续字母之间的空格（`\in T` 焊成 `\inT` 会改解析）、
    数字摊开档（`3 . 1 . 1` / `1 0 6` 属**语义档**——遇到「真漏了小数点/少一位」的
    误读，删空白就是把错值钉死，须写手读印面重写）。
    `\tag{…}` 内部按段跳过（与判据摘 tag 的口径一致；跨 tag 缝的松散形不在此列，
    出现即由调用方的「机械档残留」报出来交人工，不静默放过）。
    → `(new_frag, n_changed)`
    """
    tags = list(_LOOSE_MATH_TAG.finditer(frag))
    if not tags:
        return _tighten_bare(frag)
    parts, pos, n = [], 0, 0
    for m in tags:
        seg, k = _tighten_bare(frag[pos:m.start()])
        parts.append(seg)
        parts.append(m.group(0))
        n += k
        pos = m.end()
    seg, k = _tighten_bare(frag[pos:])
    parts.append(seg)
    return "".join(parts), n + k


_DIGIT_RUN_CHARS = "0123456789., \t"


def _collapse_digits_bare(frag):
    r"""**第三档（opt-in）**：把逐位摊开的数字面收拢（`0 . 5 7 7`→`0.577`、`1 0 2 4`→`1024`）。

    动手条件（三条同时满足，缺一不碰）：
      ① 该数字面里判据语义档 `_LOOSE_MATH_DIGIT` **确实命中**——`1 0`（两位）判据不报，
         本档同样不碰，两侧口径保持一致；
      ② 删的**只有空白**，且空白两侧都落在数字面（`0-9` `.` `,`）内——数学模式里空白不
         产生排版效果，所以「摊开 → 收拢」**渲染逐字不变**（与机械档同一条性质：
         `0 . 5 7 7 2 1 5` 今天渲染的就是 0.577215）；
      ③ 不在 text 模式组内（`\text{1 9 5 7}` 的空格是内容）、不在 `\tag{}` 内。
    🔴 **逗号后保留一个空格**：`1 0 5 , 1 2 0`→`105, 120` 而不是 `105,120`——收拢本身
    渲染中性，但把两个并列数写成千分位整数是**读法**事故，留这个空格把两种读法分开。
    数字面被 `\`（`\,` `\ ` `\cdot`）截断时只收拢各段内部，接缝的空白不动。
    → `(new, n_changed)`
    """
    out, n, stack = [], 0, []
    i, ln = 0, len(frag)
    while i < ln:
        c = frag[i]
        if c == "{":
            stack.append(bool(_LOOSE_MATH_TEXT_ARG.search(frag, 0, i)))
            out.append(c)
            i += 1
            continue
        if c == "}":
            if stack:
                stack.pop()
            out.append(c)
            i += 1
            continue
        if c.isdigit() and not any(stack):
            j = i
            while j < ln and frag[j] in _DIGIT_RUN_CHARS:
                j += 1
            run, tail = frag[i:j], ""
            k2 = len(run)
            while k2 > 0 and run[k2 - 1] in " \t":
                k2 -= 1
            tail = run[k2:]
            run = run[:k2]
            if not _LOOSE_MATH_DIGIT.search(run):
                out.append(run + tail)
                i = j
                continue
            buf, k, last = [], 0, ""
            while k < len(run):
                ch = run[k]
                if ch in " \t":
                    m = k
                    while m < len(run) and run[m] in " \t":
                        m += 1
                    if last != ",":
                        n += 1
                    else:
                        buf.append(" ")
                    last = " "
                    k = m
                    continue
                buf.append(ch)
                last = ch
                k += 1
            out.append("".join(buf) + tail)
            i = j
            continue
        out.append(c)
        i += 1
    return "".join(out), n


def collapse_digits_frag(frag):
    """数字档按 `\tag{…}` 摘段后收拢（与机械档同一豁免面）。"""
    tags = list(_LOOSE_MATH_TAG.finditer(frag))
    if not tags:
        return _collapse_digits_bare(frag)
    parts, pos, n = [], 0, 0
    for m in tags:
        seg, k = _collapse_digits_bare(frag[pos:m.start()])
        parts.append(seg)
        parts.append(m.group(0))
        n += k
        pos = m.end()
    seg, k = _collapse_digits_bare(frag[pos:])
    parts.append(seg)
    return "".join(parts), n + k


def tighten_math_text(text, collapse_digits=False):
    r"""整篇正文的机械档反转 → `(new_text, n_changed, 机械档残留, 语义档残留)`。

    `collapse_digits=True` 时追加**第三档**数字收拢（`_collapse_digits_bare`，同样只删
    空白、渲染中性），收拢后仍残留的语义档 = 被 `\`/text 组截断的真歧义形，仍须人工。

    只改数学片段内的空白，且**同行替换**（行结构、围栏、`>` 前缀、缩进一概不动）；
    行首单元 marker 与围栏标记行不在遍历面内，天然零风险。残留两档由调用方决定是否
    落盘：机械档残留 = 本函数有 bug；语义档残留 = 该处须人工重写。
    """
    lines = str(text or "").split("\n")
    spans = loose_math_frag_spans("\n".join(lines))
    mech_left = sem_left = changed = 0
    edit_by_line = {}
    for k, a, b, frag in spans:
        new, n = tighten_frag(frag)
        if collapse_digits:
            new, n2 = collapse_digits_frag(new)
            n += n2
        if n:
            edit_by_line.setdefault(k, []).append((a, b, new))
    for k, edits in edit_by_line.items():
        ln = lines[k]
        for a, b, new in sorted(edits, reverse=True):
            ln = ln[:a] + new + ln[b:]
        lines[k] = ln
        changed += len(edits)
    out = "\n".join(lines)
    for _i, frag, _ln in math_frag_iter(out):
        f = _LOOSE_MATH_TAG.sub("", frag)
        if any(p.search(f) for p in LOOSE_MATH_MECHANICAL):
            mech_left += 1
        if any(p.search(f) for p in LOOSE_MATH_SEMANTIC):
            sem_left += 1
    return out, changed, mech_left, sem_left


# 第 26 项：`@@NAME@@` 占位符（`@@ARRAY@@` / `@@IMAGE@@` / `@@TABLE@@` 等）。
_PLACEHOLDER_RE = re.compile(r"@@[A-Za-z_][A-Za-z0-9_]*@@")


def _display_body(line):
    """行首 `>` 标记剥离后的内容；本行若为 `$$` 围栏标记行则返回 None。"""
    s = line.lstrip()
    while s.startswith(">"):
        s = s[1:].lstrip()
    s = s.strip()
    return None if s == "$$" else s


def loose_math_problems(body, limit=5):
    """第 25 项：照抄 OCR 留下的松散数学形态 → 问题列表（按行判，报行号）。

    数学片段两类都看：① 行内 `$...$`；② `$$` 围栏**内**的整行（display 块中间的
    行没有 `$`，只能靠状态机识别——这正是 OCR 松散形态最常堆积的地方）。
    遍历面 = `math_frag_iter`（与 `tools/tighten_loose_math.py` 共用同一份，判据看哪儿
    修法器就改哪儿；`_LOOSE_MATH_TAG` 摘除口径也在这里，两侧一致）。
    """
    hits = []
    for i, frag, _ln in math_frag_iter(body):
        frag = _LOOSE_MATH_TAG.sub("", frag)
        for pat in _LOOSE_MATH_PATTERNS:
            m = pat.search(frag)
            if m:
                a = max(0, m.start() - 12)
                hits.append((i, frag[a:m.end() + 14].strip()))
                break
    if not hits:
        return []
    out = ["照抄 OCR 的松散数学形态（V-C 硬要求：须读懂语义重写成紧凑 LaTeX，"
           "如 `x _ { n }`→`x_{n}`、`\\frac { a } { b }`→`\\frac{a}{b}`、"
           "`\\begin{array} { l l }`→`\\begin{array}{ll}`、`3 . 1 . 1`→`3.1.1`）"]
    out += ["  L%-4d %s" % (no, frag) for no, frag in hits[:limit]]
    if len(hits) > limit:
        out.append("  …共 %d 处" % len(hits))
    return ["\n".join(out)]


def placeholder_problems(body, limit=3):
    """第 26 项：`@@NAME@@` 形式的**占位符**残留在正文里 → 问题列表。

    现场（Rosen《Discrete Mathematics》8e 步骤6，2026-10-20 全库普查）：译者把整块
    `\\begin{array}` 展示式换成 `@@ARRAY@@` 交回，两侧 tag/图/条目号集合对账全等、
    哈希不同 → parity 第 7/9 项双盲，占位符一路进了交付 md（`第9章_9.5_等价关系.md`）。
    本判据不看语义、只认形态：`@@` + 标识符 + `@@` 在数学/散文里都不可能是合法内容。
    全库标定（80990 个 md）：仅 2 文件命中（同一单元 + 它的交付 md），**0 假阳**。
    """
    hits = []
    for i, ln in enumerate(str(body or "").split("\n"), start=1):
        toks = sorted(set(_PLACEHOLDER_RE.findall(ln)))
        if toks:
            hits.append((i, ", ".join(toks), ln.strip()[:60]))
    if not hits:
        return []
    out = ["正文残留占位符（内容未写）：形如 `@@ARRAY@@` 的占位标记必须换成真实内容"
           "（照源单元把公式/表格/图写出来），不得留标记交回"]
    out += ["  L%-4d %s  ← %s" % (no, toks, snippet) for no, toks, snippet in hits[:limit]]
    if len(hits) > limit:
        out.append("  …共 %d 行" % len(hits))
    return ["\n".join(out)]


def empty_display_problems(body, limit=3):
    """第 27 项：空的 `$$…$$` 展示块（围栏成对而块内无内容）→ 问题列表。

    现场（Shafarevich《Basic AG 1》ch4 修前备份实测 152 处）：改写公式时把内容整行
    删掉只留下围栏，渲染成一个空块——`$$` 闭合判据只查 EOF（成对即绿），tag 对账
    只在契约要求编号时才查（无编号的 display 块漏网）。

    🔴 必须**按奇偶顺序 walk 围栏**，不能用 `\\$\\$\\n(.*?)\\n\\$\\$` 成对正则：
    相邻两个真块之间的「闭栏 + 开栏」会被配成一对，`$$ / 空行 / $$` 假报成空块
    （全库实测该写法 1701 文件假阳，顺序扫描只剩 2 个备份文件，0 假阳）。
    """
    hits = []
    in_display = False
    start = 0
    has_content = False
    for i, ln in enumerate(str(body or "").split("\n"), start=1):
        s = _display_body(ln)
        if s is None:                       # 独占一行的 `$$`：开栏/闭栏
            if in_display:
                if not has_content:
                    hits.append((start, i))
                in_display = False
                has_content = False
            else:
                in_display = True
                start = i
            continue
        if in_display:
            if s.strip():
                has_content = True
        elif s.startswith("$$") and s.endswith("$$") and len(s) >= 4 \
                and not s[2:-2].strip():   # 同行空块 `$$  $$`
            hits.append((i, i))
    if not hits:
        return []
    out = ["空的 `$$…$$` 展示块（围栏成对而块内无内容）：公式内容被整体删空，"
           "须回源页按印面补写或删掉多余围栏"]
    out += ["  L%d–%d" % (a, b) for a, b in hits[:limit]]
    if len(hits) > limit:
        out.append("  …共 %d 处" % len(hits))
    return ["\n".join(out)]


def label_key_problems(body, ord_keys, ch_num):
    """第 23 项：单元行首**粗体条目/习题标签**里的三级序标必须是本章契约登记的编号。

    现场（Katok ch2 / ch13 / ch17，2026-09-23）：OCR 把上一节末尾的习题接在下一节
    开头散文前面，``build_structure`` 整段挂成 description 节点——契约里既无该习题
    节点，agent 又把题面照书写进单元，于是单元里凭空出现 ``**2.4.3.**`` /
    ``**Exercise 13.3.3\\***`` / ``**习题 13.3.3**``。这类「标签有、契约无」过去只有
    步骤 8 verify 的 P 层看得见，且 P 层只认裸编号（标签式形态漏检，见
    ``verify/verbose_gates``），故在单元门控提前拦住，判据两侧共用
    ``data.book_structure.chapter_ordinals`` 真值。

    只认**行首**粗体标签（条目头的书写形态），且只认首分量等于本章章号的序标：
    正文中间的 ``**Definition 9.6.1**`` 式跨章粗体引用因此不会被误报。
    """
    from lib.util import sec_ordinals
    out = []
    for ln in str(body or "").replace("\r", "").split("\n"):
        m = _BOLD_LABEL_LINE_RE.match(ln.strip())
        if not m:
            continue
        for ordn in sec_ordinals(m.group(1)):
            if ordn.split(".")[0] != str(ch_num) or ordn in (ord_keys or set()):
                continue
            out.append("单元标签 %r 的编号 %s 在本章契约中无对应条目节点——契约漏抽"
                       "（多为跨节被吞的习题），须在分章契约补建条目并同步拆分单元"
                       % (m.group(1).strip(), ordn))
    return out


def unit_source_map(contract):
    """契约 key → 该节点子树全部 text/formula 块的拼接原文（供「假省略声明」闸
    的忠实引用豁免：命中措辞原样见于书源原文 = Tier 1 忠实保留，非掩盖缺失）。
    内容块 = 无 ``key`` 的 dict（同 attach_content 判据）；结构子节点的块同时记在
    其自身 key 与祖先 key 下（父级散文不误伤）。"""
    import collections
    parts = collections.defaultdict(list)

    def _subtree_blocks(node):
        out = []

        def _w(n):
            for blk in n.get("sub_sec") or []:
                if not isinstance(blk, dict):
                    continue
                if "key" in blk:
                    _w(blk)
                elif "text" in blk:
                    out.append(str(blk.get("text") or ""))
                elif "formula" in blk:
                    out.append(str(blk.get("formula") or ""))
        _w(node)
        return out

    def _walk(node, ancestor_texts):
        key = str(node.get("key"))
        mine = list(ancestor_texts)
        for blk in node.get("sub_sec") or []:
            if not isinstance(blk, dict):
                continue
            if "key" in blk:
                _walk(blk, mine)
                mine.extend(_subtree_blocks(blk))
            elif "text" in blk:
                mine.append(str(blk.get("text") or ""))
            elif "formula" in blk:
                mine.append(str(blk.get("formula") or ""))
        parts[key].extend(mine)

    if isinstance(contract, dict):
        _walk(contract, [])
    return {k: " ".join(v) for k, v in parts.items()}


# 🔴 习题题号判据的**唯一真相源**在 ``lib/problem_coverage.py``（章级跨单元号流闸与
# 本文件的单元级闸必须同一判据，否则「单元绿、合并 md 报缺号」的分叉又会重现）。
# 只认**集级**标题做切段点：`(?!...)` 排除 ``**Exercise 3.**`` 这类「题号行」，
# 否则每题自成一格、每段长度 1，缺号永远看不见（Rosen 8e ch6 实测）。
def exercise_run_gap_problems(utype, body):
    """习题块内部的**题号缺号**（判据 20）。

    原书每节习题集恒为 ``1..N`` 连续编号，所以「一个习题块单元」里行首题号必须是
    **连续号段**；块内跳号 = 有题面被跳过（Rosen 8e ch6 实测：§6.5 印 1–68 题，单元
    只写了 1,3,9,…，合并 md 的 B 层报 53 处缺号，而单元门控此前**完全看不见**——
    整节习题被 OCR 灌进一个 desc 节点，契约无法逐题对账）。

    只在**契约登记的习题单元**（``utype == exercise``）判定：写作规则 V-I 规定「有专门
    小标题的集中习题块一律省略」，desc/item 单元里顺带抄到的题面**不是**欠账，对它们报
    缺号等于逼写手恢复 V-I 认可的省略内容（Rosen 8e ch10 实测假阳）。**按习题集标题切段**
    （一个单元合法含两个集，两段号段互不相干），段内再按号回退切段；长度 < 3 的短段不判
    （两三条枚举不构成「集」）。同节习题拆成多个单元、各覆盖连续一段 = 合法（只看段内，
    不要求从 1 起）。跨单元的洞由章级闸 ``chapter_exercise_problems`` 负责。
    🔴 题内小问裸号（``1. 2. 3.``）与整集题标签（``**Exercise 3.4 (…)**``）是两套
    计数，**分轨各判各的连续**（``exercise_runs_typed``）——合流会让标签号替裸号补位、
    把「本题只列到 2」报成缺号（Underactuated ch3/0055 实测假阳，写手被逼把习题标题
    降级成普通文本 = 闸门逼代理篡改体例）。
    """
    if utype != "exercise":
        return []
    heads = [m.start() for m in EXER_SET_HEAD_RE.finditer(body)]
    cuts = [0] + sorted({h for h in heads if h > 0}) + [len(body)]
    problems = []
    seen = set()
    for a, b in zip(cuts, cuts[1:]):
        for lo, hi, gaps in exercise_run_gaps_typed(
                exercise_item_pairs(body[a:b])):
            if (lo, hi) in seen:
                continue
            seen.add((lo, hi))
            problems.append(
                "习题块题号缺号 %d 处（号段 %d..%d，缺 %s）——原书该节习题集是"
                "连续编号，块内跳号即题面被漏写；须按 page_*.json 把缺的各题题面补全"
                "（禁止改写措辞搪塞，也禁止把已有各题删短来「凑连续」）" % (
                    len(gaps), lo, hi,
                    ", ".join(str(g) for g in gaps[:12])
                    + ("…" if len(gaps) > 12 else "")))
    return problems


def check_body(utype, name, body, expected_tags=None, allow_extra=None,
               expected_images=None, content_blocks=None, source_text=None,
               key=None, ext_dir=None, ch=None, source_language=None,
               translation=False, src_body=None, node_type=None):
    """对单个单元正文做「写对」质量校验。返回 (ok, problems)。

    按 verify F 层校验顺序执行全部检测，报告所有错误（不只第一个）。
    ``expected_tags``：契约要求该单元携带的公式编号集合（裸编号字符串列表，
    来自内容化契约 formula.tag）——提供时做**单元级 tag 对账**：缺失（漏写
    编号公式）与多出（编造编号）均判不通过；None = 跳过（调用方无契约上下文）。
    ``expected_images``：契约要求该单元嵌入的图片路径列表（节点 image 块，
    来自 manifest 的 ``images``）——提供时做**单元级图片对账**：缺失（agent
    清噪时把图删掉 = 内容丢失）与多出（编造 / 错位到别的单元）均判不通过；
    None = 跳过。按 basename 比对，容忍相对路径前缀差异。
    ``content_blocks``：契约节点子树内容块数（manifest 的 ``content``）——
    >0 而单元正文为空（只剩标头）= 整体清空，判不通过；0 = 幻影节点允许空；
    None = 跳过。
    ``allow_extra``：可豁免「编造编号」判定的**真实书源编号**集合（裸编号字符串，
    通常来自 ``verify_config.json`` 的 ``formula.known_book``）。契约抽取器只认
    **独立成块**的右缘编号，若某编号在源页与公式**同行内联粘连**（如 ``…dx.(5.15)``）
    则会被契约漏挂 → 单元按 verify（独立源扫描）补写的 ``\\tag`` 会被误判「编造」。
    登记进 known_book 的编号即视为真实、不再判编造（缺失判定不受影响）。
    ``source_text``：该单元所属契约节点的内容块原文（OCR 源文，调用方从分章
    契约拼接）。仅用于「假省略声明」闸的**忠实引用豁免**：命中措辞若本就出现
    在书源原文里（Tier 1 逐句保留的原书措辞，如 Leinster 6.3.11 "a little
    cardinal arithmetic, omitted here"），不算掩盖缺失；None / 未命中 → 照常
    判 FAIL（fail-closed：无契约上下文时不放行）。
    ``key``：该单元的契约条目键（如 ``9.1.5``）。仅用于「幻影习题条目」闸判定
    编号公式 / 插图是否属于**别的小节**；None = 该子判据跳过（句中起始与零内容块
    两项不依赖 key，仍生效）。
    ``ext_dir`` / ``ch``：提取目录 + 章键。提供时启用**P 层顶层散文照抄闸**
    （``check_verbose_paragraphs``，与该层在合并 md 上同一实现、同一阈值：纯散文段
    > ``VERBOSE_PARA_CHARS`` 且与原书 8-gram 字面重合 ≥ ``VERBOSE_OVERLAP_MIN``，
    或 > ``VERBOSE_PARA_HARD_CHARS`` 墙式硬顶）。缺上下文（None）= 该闸退化为只拦
    硬顶长度，与 verify 侧同语义（不误伤）。
    ``source_language``：本书**源语言**（manifest 的 `language`，如 `en`）。非中文时
    启用**源单元语言闸**（见 #24 / `source_language_problems`）：源单元正文不得出现
    中文；None / 中文 = 不跑（CN 书源正文本就是中文）。
    ``translation``：本单元是否为**步骤 6 中文译单元**（`units-translate/`）。True 时
    跳过 P1 证明分条闸（译本逐行镜像已过该闸的源单元，拆条＝结构性分叉），
    与 ``ext_dir=None`` 关掉照抄闸同一取向。
    """
    lines = str(body or "").splitlines(keepends=True)
    while lines and lines[0].startswith("<!--"):
        lines.pop(0)
    body_clean = "".join(lines)

    if utype not in ("item", "desc", "exercise"):
        # 标头类单元（section / chapter）正文本就极少，但两条**纯形态**签名对它同样
        # 成立（占位符、空展示块都可能出现在节末散文里），故照常扫；其余判据不跑。
        _p = placeholder_problems(body_clean) + empty_display_problems(body_clean)
        return (len(_p) == 0, _p)

    all_problems = []
    line_list = body_clean.splitlines()

    # ── F 层：按 verify 校验顺序 ──────────────────────────────────────

    # exercise 单元的 $...$ 分隔符序列因 OCR 交错常有破损，
    # _strip_math_and_code 无法正确判断内外，跳过依赖它的 F 层检查
    if utype != "exercise":
        # F1) 裸 Unicode 箭头（→ ⇒ ↔ 等在 $...$ 外）
        errs = find_raw_arrow_errors(line_list)
        if errs:
            all_problems.extend(e.strip() for e in errs)

        # F2) 裸 LaTeX 命令（\mathbf \delta 等在 $...$ 外）
        errs = find_naked_command_errors(line_list)
        if errs:
            all_problems.extend(e.strip() for e in errs)

        # F3) $ 吞噬结构性前缀（blockquote/list 标记被吃进公式）
        errs = find_swallowed_prefix_errors(line_list)
        if errs:
            all_problems.extend(e.strip() for e in errs)

        # F4) 裸数学 / 裸函数调用（希腊字母 α β ε、函数 F(X) D(A) 等在 $...$ 外）
        errs = find_bare_math_errors(line_list)
        if errs:
            all_problems.extend(e.strip() for e in errs)

        # F5) $ 奇偶配对（奇数 = 未闭合，破坏后续所有公式）
        dollar_count = _count_inline_dollars(line_list)
        if dollar_count % 2 != 0:
            all_problems.append(f"inline $ 数量为奇数（{dollar_count}）——存在未配对的 $，破坏后续所有公式")

        # F6) $$ 闭合（display math 未关闭）
        errs = check_display_math_closure(line_list)
        if errs:
            all_problems.extend(errs)

    # F7) 围栏形态（单行 $$ 块 / $$ 附着内容 / 缺空行或缺空 > 行）
    # —— 对 exercise 单元同样执行：这些是纯行形态检测，不依赖 $ 内外判断
    errs = _fence_issues(line_list)
    if errs:
        all_problems.extend(errs)

    # F7e) \tag 在数学模式外：对全单元散文视图查（_prose_text 按跨行状态跳过
    # $$ 块内行，单行逐条看会漏块上下文误报）
    joined = _prose_text(line_list)  # 散文视图——F7e 与 OCR 残留检测共用
    if re.search(r"\\tag\s*\{", joined):
        all_problems.append(
            "\\tag 出现在 $$ 块外（编号必须随公式写在 $$ 块内，不得散落正文）")

    # F8) 展示围栏损伤（转义 `\$\$` / 围栏重复 / `$$` 块内 body 被 `$...$` 包裹）
    # —— 纯行形态检测，对 exercise 单元同样执行；三类都非法 KaTeX，
    # 且都由 verify format_verify Pattern 11 机械修复
    errs = find_display_fence_damage_errors(line_list)
    if errs:
        all_problems.extend(e.strip() for e in errs)

    # ── P 层 ──────────────────────────────────────────────────────────

    # P1) 证明过长（>700 字符无步骤枚举）
    # 🔴 `translation=True`（步骤 6 中文译单元）跳过本闸：译本必须逐行镜像已过
    # 同一闸的冻结源单元，源侧的散文式证明若在译侧被拆成 `1. 2. 3.` 就是结构性
    # 分叉。同 P 层照抄闸（ext_dir=None）的取向；判据见 verbose_gates.is_translated_md。
    errs = [] if translation else check_verbose_proofs(line_list)
    if errs:
        all_problems.extend(e.strip() for e in errs)

    # ── H/G 层 ────────────────────────────────────────────────────────

    # H1) 结构标签 + G1) example blockquote
    if utype == "item":
        # 🔴 `uncat` 兜底族豁免（与 B/M 层 `extracted_raw`、`_flow_contract`
        # 合并证据闸同源判据）：契约节点类型没被配置分组表认领 = 原书**没有**
        # 编号条头可写。此闸若照逼，唯一过闸方式就是造一个原书不存在的粗体条头
        # —— 实测微分遍历论 ch4 `**4.5-5 回顾注 4.5.5 的记号**：`（印面 p117 是
        # 「…对于这个 δ>0，回顾注 4.5.5 的记号 r_n(x,δ,f)=…」句中散文）与 ch6
        # `**6.5-4**：证明引理6.5.4的一般情形…`（印面 p184 是 §6.7 习题 5，题面
        # 已在习题单元逐字在位）两处，契约内部键随假头落进交付物。
        # 豁免只免「必须有粗体标签」；内容在位仍由覆盖闸⑩ + 空正文闸 + 图片对账
        # 保证，真·编号项（theorem/definition/…）照旧强制。
        if node_type != "uncat":
            has_bold = bool(TOP_LEVEL_HEADER_RE.search(body_clean)) or bool(re.search(r"\*\*", body_clean))
            if not has_bold:
                all_problems.append("编号项单元缺粗体标签（**name** 或 **定义/定理/…**）")
        if re.match(r"^例", (name or "")) or re.match(r"^Example", (name or ""), re.I):
            errs = check_example_blockquote_lines(line_list)
            if errs:
                all_problems.extend(e.strip() for e in errs)

    # ── 补充：OCR 残留模式 ────────────────────────────────────────────
    # 只对数学模式外的散文段匹配（joined 已由 _prose_text 剥除 $...$ / $$ 块），
    # 否则 `\boldsymbol{\Gamma} f` 这类合法显示公式被误报。
    for pat, msg in _OCR_FORMULA_PATTERNS:
        if re.search(pat, joined):
            all_problems.append(msg)

    # ── 补充：内容审阅类残留（writing-rules「内容清理与保真」的机械落实）──
    # 11a) QED 结尾框「口/□」独立行（数学模式外逐行查，先剥 `>` 前缀再判围栏）
    in_display = False
    for ln in line_list:
        content = re.sub(r"^\s*>\s?", "", ln)
        s = content.strip()
        if s == "$$" or (s.startswith("$$") and not s.endswith("$$")):
            in_display = not in_display
            continue
        if s.startswith("$$") and s.endswith("$$") and len(s) > 4:
            continue
        if in_display:
            continue
        if _QED_BOX_LINE_RE.match(s):
            all_problems.append(
                "QED 结尾框「%s」残留（OCR 噪声，证明结尾须剔除）" % s)
            break

    # 11b) OCR 乱码重复片段（同一 ≥12 字符片段同行连续重复 = OCR 抽风复制）
    # 注意：必须在**原始行**（math 未剥除）上查。若先剥 $...$ 再查，合法并列句式
    # （如 "For n=2 … is a solution; note … / For n≥3 … is a solution; note …"）会坍缩成
    # 相同散文残桩被误报为重复。原始行里两段夹着不同数学，不会形成连续 12+ 字符重复，
    # 故改用 line_list（保留 math），既保留对真实 OCR 抽风复制的捕获，又避免误报。
    # 🔴 **数学感知强化（2026-09-09）**：PDE 文本里大量「合法数学重复」会被
    #   `(.{12,}?)\1+` 误伤，例如乘积空间 `\Omega\times\mathbb R\times\mathbb R^n`、
    #   不等式链 `w(x_0)\leq … \leq w(x_0)\leq …`、双侧估计
    #   `\varphi(x_0)…\leq \varphi(x)\leq \varphi(x_0)…`。这些重复单元都含 LaTeX
    #   命令（反斜杠）。故：**重复单元含 `\` 一律视为合法数学重复跳过**；仅对非数学
    #   的普通文本/乱码重复报警。本数据集全树 11b 命中仅 6 处，全部是此类合法数学，
    #   该强化后 6 处均放行，真实（无反斜杠的）OCR 乱码仍会被捕获。
    # 🔴 **标题豁免（2026-09-24）**：行首 `**…**` 粗体 run-in 标签是契约照搬的
    #   印刷标题，Vakil 等书常见「并列同义词」标题（如 "General fibers, generic
    #   fibers, generically finite morphisms"）会形成合法的连续重复，非 OCR 抽风。
    #   故扫描前先剥离开头的粗体标签，仅对标签之后的正文散文查重（同行正文里的
    #   真·重复仍能捕获）。
    for pl in line_list:
        pl_scan = re.sub(r"^\s*(?:>\s*)?\*\*.*?\*\*", "", pl)
        m_dup = re.search(r"(.{12,}?)\1+", pl_scan)
        if not m_dup:
            continue
        unit = m_dup.group(1)
        # 重复单元含 LaTeX 命令（反斜杠）→ 数学符号的合法重复，跳过
        if "\\" in unit:
            continue
        # 重复单元含数学定界符（()|{}^_[]<>=）→ 合法公式片段（如
        # |P(0)|+|DP(0)|+|D^2P(0)|、Ω×ℝ×ℝⁿ、不等式链），非 OCR 抽风，跳过
        if any(c in unit for c in "()|{}^_[]<>"):
            continue
        # 🔴 LaTeX 对齐栏重复（矩阵 / array 行里的「0 & 0 & 0 &」）= 合法数学排版，
        #   非 OCR 抽风（Robinson 李代数 ch3 E6/E7/E8 Cartan 矩阵实测误报：一个
        #   8×8 矩阵行天然连续重复 12+ 字符的「0 & 」）。判据保守：单元除 & 外只含
        #   数字 / 空白 / 正负号 / 定界逗号才放行，掺进字母仍照常报警。
        if "&" in unit and not re.sub(r"[\d&\s\-+.,]", "", unit):
            continue
        all_problems.append(
            "疑似 OCR 乱码重复片段：「%s…」连续重复（须清理）"
            % unit[:20])
        break

    # 11c) 单元内私造标题行（标题应为独立 section 单元）
    if utype in ("item", "desc", "exercise"):
        for ln in line_list:
            if _HEADING_LINE_RE.match(ln):
                all_problems.append(
                    "单元内出现标题行（%r）——标题应为独立 section 单元，"
                    "不得并入条目（防自造层级）" % ln.strip()[:30])
                break

    # ── F/H 层：块引用 / 例 / 证明 / 列表结构（复用 format_verify，单元级左移）──
    # verify F 层原只在合并后的整章 md 才查这些 intra-unit 结构；现前移到单元门控，
    # 让「重修单元」时即暴露，而非漏到合并后才被 verify 抓（合并脚本不负责重排正文）。
    # 文档级专属（`---`/标题上下文）检查不在此列，孤立单元查会误报。
    errs = _run_format_verify_unit_checks(
        line_list,
        src_line_list=(src_body.split('\n') if src_body else None))
    if errs:
        all_problems.extend(errs)

    # 12) 单元级公式序标对账（契约 tag 为唯一真值；Q 层是章级末步，单元门控
    #     必须提前拦「漏写编号公式」与「编造编号」）
    if expected_tags is not None:
        want = list(expected_tags)
        allow = set(str(x) for x in (allow_extra or []))
        got = re.findall(r"\\tag\{([^}]*)\}", body_clean)
        missing = [t for t in want if t not in got]
        extra = [t for t in got if t not in want and t not in allow]
        if missing:
            all_problems.append(
                "缺编号公式 \\tag{%s}（契约要求该单元携带；漏写 = 书源编号公式"
                "缺失）" % "}{".join(missing[:6])
                + (" 等共 %d 个" % len(missing) if len(missing) > 6 else ""))
        if extra:
            all_problems.append(
                "编造编号 \\tag{%s}（契约中不存在；书无此编号严禁编造）"
                % "}{".join(extra[:6])
                + (" 等共 %d 个" % len(extra) if len(extra) > 6 else ""))

    # 13) 单元级图片对账（契约节点 image 块为真值；按 basename 比对）——
    #     曾发生：步骤 5 agent 把带 OCR 噪声 alt 的图块连同习题正文一起删光，
    #     tag 有对账、图片没有 → 一路绿灯流入拼接。缺 = 内容丢失，多 = 编造/错位。
    if expected_images is not None:
        def _bn(p):
            return str(p).replace("\\", "/").rstrip("/").split("/")[-1]
        want = set(_bn(p) for p in expected_images if p)
        got = set(_bn(m) for m in
                  re.findall(r'<img[^>]+src="([^"]+)"', body_clean))
        missing, extra_imgs = reconcile_images(want, got)
        if missing:
            all_problems.append(
                "缺契约图片 %s（契约要求本单元嵌入；漏图 = 内容丢失，"
                "须按 V-E 规则以 <img> 块补回）" % "、".join(missing[:6])
                + (" 等共 %d 张" % len(missing) if len(missing) > 6 else ""))
        if extra_imgs:
            all_problems.append(
                "嵌入了契约本单元之外的图片 %s（文件名须来自契约 image 块；"
                "放错单元 = 按契约归属移到正确单元）" % "、".join(extra_imgs[:6]))

    # 14) 空正文闸：契约节点有内容块而单元正文为空 = 整体清空（习题/条目单元
    #     必须完整收录规则的死命令兜底；幻影节点 content_blocks==0 不受影响）
    if content_blocks and not body_clean.strip():
        all_problems.append(
            "单元正文为空但契约节点含 %d 个内容块（text/formula/image）——"
            "编号项/习题单元须完整收录，禁止清空正文" % content_blocks)

    # 15) 假省略声明闸（见 ``_OMISSION_CLAIM_RE`` 注释）：单元正文谎称习题被省略 /
    #     归入综合习题集 = 题面缺失被措辞掩盖，一律不通过。
    #     豁免两条：① 命中措辞原样出现在该单元契约节点的书源原文里 = Tier 1
    #        忠实保留的原书措辞（如 Leinster "cardinal arithmetic, omitted here"），
    #        不是 agent 掩盖缺失；无 source_text 上下文则不豁免（fail-closed）。
    #        ② 散文单元（desc/section/proof…）且该句不含内容指向词
    #        （``_OMISSION_ANCHOR_RE``）= 「omit」的数学用法而非省略声明；
    #        exercise / item 单元**不适用**此豁免（正文按规则必完整）。
    m_om = _OMISSION_CLAIM_RE.search(body_clean)
    if m_om:
        _norm = lambda s: " ".join(str(s).split()).casefold()
        _phrase = _norm(m_om.group(0))
        _src = _norm(source_text or "")
        _ctx = body_clean[max(0, m_om.start() - _OMISSION_CTX):
                          m_om.end() + _OMISSION_CTX]
        _prose = utype not in ("exercise", "item")
        if _phrase not in _src and not (
                _prose and not _OMISSION_ANCHOR_RE.search(_ctx)):
            all_problems.append(
                "正文出现假省略声明「%s」——能生成单元的习题节点契约里必为 "
                "consolidated=false（章末集中块不生成单元），题面须按契约 text/formula "
                "块完整复原，禁止用「省略」措辞掩盖缺失" % m_om.group(0))

    # 16) 幻影习题条目闸（契约切片缺陷，见 ``_LABEL_RESIDUE_RE`` 注释）：单元本身
    #     措辞再干净也不放行——题面/正文归属错在契约层，须契约 + 单元同步修。
    if utype == "exercise":
        all_problems.extend(phantom_exercise_problems(
            name, content_blocks, expected_tags, expected_images, key,
            body=body_clean))

    # 17) 行内公式边界粘连（Weibel ch8 2026-09-24：OCR 原样「maps$C_n\to C_{n-1}$are」
    #     式粘连逃过全部既有检测流入合并 md；纯行形态判据，exercise 单元同样执行）
    all_problems.extend(math_glue_problems(body_clean))

    # 18) 控制字符闸（Kreyszig ch9 9.1-2 2026-09-26：写手代理经 shell/python 内嵌
    #     字符串写正文时，`$\\alpha$`/`$\\beta$` 里的 `\a`/`\b` 被转义吞成 BEL(0x07)
    #     /BS(0x08)，单元里留下 `($lpha$)` 这种**丢字**内容。它在数学模式内，F1-F6
    #     启发式（只看散文视图）与契约 tag 对账都看不见，只有真实 KaTeX 渲染报
    #     「Unexpected character」，报错信息还把控制字符本身吞进转义提示里，难定位。
    #     C0 控制字符（除 \t\n\r）在单元正文里**绝无合法用途**，故一律拦。）
    ctrl = sorted({ord(c) for c in body_clean if ord(c) < 32 and c not in "\t\n\r"})
    if ctrl:
        all_problems.append(
            "正文含控制字符 %s——通常是 `\\alpha`/`\\beta` 等反斜杠命令被写成转义序列"
            "（\\a→U+0007、\\b→U+0008）后**丢了字母**，须回契约/书页原文重写该处 KaTeX"
            % " ".join("U+%04X" % c for c in ctrl))

    # 18b) 公式内字面 TAB（2026-12-27 全库实测 4 处：`\tau`/`\to`/`\theta` 的
    #     反斜杠被误当转义序列吞成 U+0009，KaTeX 静默把 `<TAB>au` 渲染为 "au"，
    #     F 层与闸 18 全绿却仍损坏交付）。正文 TAB 仍按 18) 豁免，只判公式内部。
    from check_mathjax import scan_control_chars as _math_ctrl_scan
    # 只判 U+0009：其余 C0 控制字符已由 18) 独占，避免双报。
    _math_ctrl = [row for row in _math_ctrl_scan(body_clean) if '\t' in row[1]]
    if _math_ctrl:
        all_problems.append(
            "公式内含控制字符字面 TAB（U+0009）——`\\tau`/`\\to`/`\\theta` 等命令的反斜杠被误转义，"
            "KaTeX 静默渲染为普通文本，须写回字面反斜杠命令")

    # 19) P 层「顶层散文照抄」闸（单元级）：Tier 2 内容不得整段搬自原书。
    #     此前该判据**只在步骤 7/8 的合并 md 上跑**，单元门控看不见 → 写手代理
    #     「标 DONE + 门控全绿」后仍被 verify 整章打回（Rosen 8e 首跑源版 verify：
    #     13 章共 222 段照抄/墙式散文）。复用 verify 同一实现（含 `>`/`**标签**`/
    #     含公式段/表格/代码围栏豁免），**只改调用位置**，不复制逻辑。
    if ext_dir is not None and ch is not None:
        # 🔴 `desc` 单元 = Tier 2 散文本体，两条「Tier 1 忠实陈述」豁免（`**标签**`
        #     区域、含公式段）对它不适用；否则段首加粗体小标题或一个 `$x$` 就能让
        #     整段照抄隐身（Rosen 8e 附录 C 单元 0002 实测：8 个粗体标签段重合率
        #     0.88–1.00 全绿通过）。item/exercise 保持豁免，习题集与定理陈述不受影响。
        strict = utype == "desc"
        errs = check_verbose_paragraphs(line_list, ext_dir, ch,
                                        label_exempt=not strict,
                                        math_exempt=not strict)
        if errs:
            all_problems.extend(
                "照抄/墙式散文（Tier 2 须改写表述，保留全部变量/公式/概念，不得删内容）："
                + e.strip() for e in errs)

    # 20) 习题块题号缺号闸：见 ``exercise_run_gap_problems``（判据与豁免同函数文档）
    all_problems.extend(exercise_run_gap_problems(utype, body_clean))

    # 21) 流水线元话语闸（见 ``_META_EXCUSE_RE`` 注释）：正文里出现「契约节点怎么怎么、
    #     所以题面没写进本单元」这类**内部工序说明 = 内容缺席的借口**，一律不通过。
    #     读者看的笔记里不该出现流水线词汇，出现即同时意味着有内容被工序理由换掉了。
    m_meta = _META_EXCUSE_RE.search(body_clean)
    if m_meta:
        _norm_m = lambda s: " ".join(str(s).split()).casefold()
        if _norm_m(m_meta.group(0)) not in _norm_m(source_text or ""):
            all_problems.append(
                "正文出现流水线元话语「%s」——内部工序（契约切片/页区间/本单元）不是内容的"
                "替代品：须按 page_*.json 把该节点欠的正文/题面照书源写全，删掉这段说明"
                % m_meta.group(0))

    # 22) 登记习题单元零题面闸：契约在账的习题节点（manifest ``type == exercise``）带
    #     内容块，而正文里**认不出一条习题条目** = 题面被占位文字换掉。判据 14 只拦
    #     「正文为空」，拦不住「非空但无题面」（Rosen ch5 §5.4 即为一例：4 行元话语
    #     冒充一整个习题集单元）。
    #     🔴 「条目形态」三类都算在位（Katok 8e 全书用前者，只认集内序号会让该类书
    #        整章被打回——已由 verify/tests 的 test_clean_exercise_not_flagged 守住）：
    #       · 集内序号 ``1. `` / ``**Exercise 29.**``（``exercise_item_numbers`` 非空）；
    #       · 粗体条目标头里带该单元的契约键序标 ``**20.1.3.**``（``key`` 真值）；
    #       · 🔴 粗体头里的**点分印刷序标**归一后等于契约键（``**\*Exercise 1.2.4.**``
    #         ↔ 契约键 ``1.2-4``；Robinson 全书习题按印刷写 `\*Exercise N.S.i.`，
    #         旧两判据同时失明：`\*` 打断标签正则、`-`≠`.` 打断键匹配 → 4 个单元
    #         被误报「无题面」，2026-09-27 根治入 ``printed_ordinal_heads``）。
    if utype == "exercise" and content_blocks and \
            not exercise_item_numbers(body_clean) and \
            not (key and re.search(
                r"(?m)^\s{0,3}(?:>\s*)?\*\*[^\n]*?" + re.escape(str(key).strip())
                + r"[^\n]*?\*\*", body_clean)) and \
            not (key and norm_ordinal(key) in printed_ordinal_heads(body_clean)):
        all_problems.append(
            "契约登记的习题单元正文认不出任何一条习题条目（既无集内序号，也无带契约键 "
            "%r 的粗体条目标头），而节点有 %d 个内容块——习题节点按 V-I 须完整收录题面"
            "（章末集中块不生成单元），须回印刷页逐题补写，禁止用说明性文字占位"
            % (key, content_blocks))

    # 24) 源单元语言闸（`source_language_problems`，`english_residues` 的对偶）：
    #     非中文源语言的书（EN/DE/FR…）步骤 5 单元必须用书籍语言写，中文只属于
    #     步骤 6 译文层。Shafarevich《Basic AG 1》I 实测 119 个源单元正文写成中文
    #     （并行写手批次各自理解「压缩散文」所致），而本库此前只有反方向闸门，
    #     源侧零拦截 → 双语产物从源头失真。language=None / 中文 → 不跑。
    if translation and source_language == "en" and copied_prose(src_body, body_clean):
        all_problems.append("英文译文照搬源文，仅标点、大小写或格式有变化")
    for p in source_language_problems(body_clean, source_language):
        all_problems.append(p)

    # 25) 松散 OCR 数学形态闸（见 `_LOOSE_MATH_SUB` 上方注释）：V-C「严禁照抄 OCR」
    #     此前无机械判据，写手原样搬 `v ^ { \prime }` / `\frac { a } { b }` /
    #     `3 . 1 . 1` 也能 RESULT OK。只扫数学片段，散文不看。
    all_problems.extend(loose_math_problems(body_clean))

    # 26) 占位符残留闸（`placeholder_problems`）：`@@ARRAY@@` 之类标记冒充内容。
    #     Rosen 8e ch9/0157 译文实测把整块 array 换成 `@@ARRAY@@` 交回并进了交付 md，
    #     parity 的集合对账（tag/图/条目号）与哈希判据对它双盲——只有形态判据能拦。
    all_problems.extend(placeholder_problems(body_clean))

    # 27) 空展示块闸（`empty_display_problems`）：`$$` 成对而块内空。
    #     Shafarevich ch4 修前备份实测 152 处；`$$` 闭合只查成对、tag 对账只管有编号的块。
    all_problems.extend(empty_display_problems(body_clean))

    return (len(all_problems) == 0, all_problems)
