"""Shared numbering regexes and label maps for book-summarizer.

Centralizes constants that were duplicated across extractors/verifiers — most
notably the Hilton & Stammbach two-level "section.item" scheme, which was
copied verbatim in both ``extract_items_hom.py`` and ``verify_hom.py``.
Importing from here keeps the two scripts in sync (one source of truth).
"""

import functools
import os, sys
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), os.pardir)))

import re

# --- H&S two-level "section.item" scheme (NO chapter digit) ---
# Chapters are ROMAN (I..IX) and are not part of item numbers; items are
# numbered per section: "Theorem 2.1", "Proposition 3.1", "Definition 1.1" ...
HOM_ITEM_RE = re.compile(
    r'(定义|定理|引理|推论|命题|Definition|Theorem|Lemma|Corollary|Proposition)'
    r'\s*[（(]?\s*(\d{1,2})\.(\d{1,3})[）)]?')
HOM_EX_RE = re.compile(r'(例|Example)\s*\(?(\d{1,2})(?:\.(\d{1,3}))?\)?')

# citation words that mark a cross-reference rather than a definition
HOM_CITE_RE = re.compile(r'(见|由|根据|参考|参见|据|cf\.|see|by|from|in)\s*$', re.I)

HOM_LABEL_MAP = {'定义': '定义', '定理': '定理', '引理': '引理', '推论': '推论',
                 '命题': '命题', 'Definition': '定义', 'Theorem': '定理',
                 'Lemma': '引理', 'Corollary': '推论', 'Proposition': '命题'}

HOM_MD_ENTRY_RE = re.compile(r'\*\*(定义|定理|引理|推论|命题)\s*(\d{1,2})\.(\d{1,3})')

# ---------------------------------------------------------------------------
# Canonical ordinal-depth map（唯一真源）
# ---------------------------------------------------------------------------
# Numbering depth (= number of numeric components) per ordinal style code.
# 🔴 这是 `ORDINAL_DEPTH` 的**唯一定义处**——`config/verify_config/verify_config.py`
# 与 `lib/figure_io.py` 一律从这里导入，禁止再各抄一份（抄副本必然漂移）。
ORDINAL_DEPTH = {0: 0, 1: 1, 2: 2, 3: 3, 8: 3, 12: 1,
                 # 0 = UNNUMBERED：条目**不带任何编号**（无数字分量 ⇒ 段数 0）。
                 # 它是「未声明 ordinal」的内部兜底组，也可由用户显式声明
                 # （`{"type": 0, ...}` 表示本书条目无编号）。🔴 必须登记 0，否则
                 # `ORDINAL_DEPTH.get(0, 3)` 会给无编号组安上 depth=3 的幻影默认。
                 # 🔴 已弃用码 4(EN 两级)/9(EN3)/10(CN3LAB)/11(Ross) 已彻底退役，
                 #    不再登记于此（其体例并入就近规范码 2/3/3/1）。存量
                 #    verify_config.json 已全部改写为规范码，加载期无透明映射；
                 #    直读 raw config 的消费方拿到未登记码即由 ordinal_depth 硬报错。
                 # 13 = ORDINAL_APP：附录字母章号三级体例 `Label A.1.1`（章位是
                 # 字母 A/B/C…，后跟 节.号 两个数字段），段数同样是 3。
                 13: 3,
                 # 14 = ORDINAL_APP2：附录字母章号两段体例 `Label B.N`（Lee ISM
                 # 附录实测：条目/练习均无节段），章位字母 + 1 个数字段。
                 14: 2,
                 # 19 = ORDINAL_ALNUM：数字+字母章位两段体例 `Label 1A.1`
                 # （Hatcher《Algebraic Topology》Additional Topics：章号+字母
                 # 连写作首分量 `1A`，后跟 `.` + 条目号；与 13/14 一样首分量是
                 # 字母族但此处为「数字+字母」）。段数同样是 2。
                 19: 2}


class OrdinalDepthError(KeyError):
    """An ordinal `type` code has no registered depth in `ORDINAL_DEPTH`.

    This is a registration/config bug — never a signal to fall back to a
    phantom depth (e.g. 3). Callers must surface it, not swallow it.
    """


def ordinal_depth(ocode):
    """Return the numeric component count (depth) for ordinal style `ocode`.

    🔴 NO DEFAULT. `ocode` MUST be a registered key of `ORDINAL_DEPTH`; an
    unregistered code is a registration/config bug and raises `OrdinalDepthError`
    immediately instead of silently mapping to a phantom depth (e.g. 3).

    `ocode is None` is NOT a default — it is the explicit "no ordinal group"
    signal and returns `None`, so callers that legitimately handle unconfigured
    books can keep doing so. They decide what (if anything) to do; this function
    never substitutes a depth for a missing code.
    """
    if ocode is None:
        return None
    try:
        return ORDINAL_DEPTH[ocode]
    except KeyError as exc:
        raise OrdinalDepthError(
            f"ordinal type {ocode!r} 未登记 depth：须在 ORDINAL_DEPTH 注册 "
            f"（合法码 {sorted(ORDINAL_DEPTH)!r}）") from exc


# ---------------------------------------------------------------------------
# 已弃用 ordinal 码 4(EN 两级)/9(EN3)/10(CN3LAB)/11(Ross) 已于 2026-09-21
# 彻底退役：其体例并入就近规范码（4→2、9/10→3、11→1），ORDINAL_DEPTH 不再登记。
# 历史上带这些码的存量 verify_config.json 已全部改写为规范码，故加载期不再有任何
# 透明映射：消费方直读 raw config 若拿到未登记码，一律由 ordinal_depth 抛
# OrdinalDepthError（缺码即硬报错，不做静默兜底）。DEPRECATED_ORDINAL_REMAP 与
# resolve_ordinal_code 已随之删除。
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Figure-label 判据（fig/Figure/图）——唯一真源
# ---------------------------------------------------------------------------
# `ordinal` 里的 Figure 组是**图像管线**关注点（其计数器编的是图注、不是正文
# 条目）。`BookConfig.primary_group` 必须跳过 figure-only 组：否则 Vakil 体例书
# （正文共享计数器声明为 `uncat` 兜底组 + 独立 Figure 组）里 Figure 组会劫持
# `primary_type`，抽取器分派 / skeleton mode 全部错路（Rising Sea 实测：ch1
# 76 条目被静默丢弃、items=0）。消费方：lib/figure_io、
# config/verify_config/{verify_config, make_config}——**禁止再各抄副本**。
_FIG_LABEL_KW = ("fig", "figure")


def is_fig_label_name(name):
    """True iff `name` is a figure-label keyword (Fig / Figure / 图)."""
    s = str(name)
    if "图" in s:
        return True
    return re.sub(r"[^a-z]", "", s.lower()) in _FIG_LABEL_KW


def is_fig_group(group):
    """True iff an ordinal group (dict 或 GroupConfig) 的全部 name 都是图注标签。"""
    if isinstance(group, dict):
        names = group.get("name") or []
    else:
        names = getattr(group, "name", None) or []
    names = list(names)
    return bool(names) and all(is_fig_label_name(n) for n in names)


# ---------------------------------------------------------------------------
# 练习条头形态判定（number-first 字母练习书，如 Vakil《The Rising Sea》）——SSOT
# ---------------------------------------------------------------------------
# 字母体例书（EXER 头 "C.S.A. EASY EXERCISE. ..."）里，OCR 会把字母练习号的
# 字形读成数字（O→0、I→1，Rising Sea 全书实测 58 处），产生 "C.S.0." / "C.S.1."
# 假数字头。真数字条目头（"10.1.1. Motivation."）与跨引用行
# （"24.5.11. Exercise 24.5.M can be improved:"）不带练习头形态，必须区分开：
#   * 练习头形态 = [可选修饰词] + EXERCISE(S) 关键词 + 边界（. : ( / 或行尾，
#     可再带括号修饰语，如 "EXERCISE (CF. EXERCISE 3.5.B)."）；
#   * 跨引用 = 关键词后紧跟编号引用（"Exercise 24.5.M"）或散文。
# 消费方：scan_skeleton（数字头→字母 EXER 恢复 + 无关键词幻影头压制）、
# extract_items_vakil（跳过字形乱码练习头、装饰性 Exercise 引用不得染指
# label→type）。**禁止在脚本里各抄副本**。
_EXERCISE_WORD_RE = re.compile(r'\bEXERCISES?\b', re.I)
# 🔴 题头词形（Rising Sea 全书 1466 条印刷条头 + OCR 漂移形态逐条枚举）：
# 旧正则允许任意前导散文（`[A-Za-z][A-Za-z ]{0,44}` + re.I），条目头
# "0.0.1. The importance of exercises. This book…" 的「…of exercises.」被
# 当成习题头 → 真条目被乱码恢复改写成幻影习题。判据（印刷真身=首字母
# 大写修饰词 + EXERCISE(S) + 边界；OCR 叠加大小写漂移）：
#   * 修饰语：`[A-Z][A-Za-z]*[ ]` 重复（A SMALL / LESS IMPORTANT / EAsy…）,
#     行首允许难度星标装饰（⋆/★/*/+/×）；
#   * 关键词枚举：EXERCISE(S) 全大写族 + 实测小写漂移族（ExERCISE /
#     ExERCIsE / EXERcISE / EXERCISe / EXERCIS 截断）；**裸小写
#     exercise(s)（散文）必拒**；"Exercise" 首字母大写形仅当后不接
#     空格+数字（排除跨引用 "Exercise 24.5.M"）；
#   * 边界：`[.:!/“"(]` 或行尾（印刷实测：'.' 623 / ' (X' 括注 / ':' /
#     '/DEFINITION' / ' FOR|AND|TO' 短语形）；括注体大小写不限。
# 整条**不得**加 re.I（会让修饰语类 [A-Z] 同时吞小写，收紧形同虚设）。
_EXERCISE_DECOR = r'(?:[\s⋆★*\u2605\u2606+x\u00d7])*'
# 全形（后随字符不限，短语形 "EXERCISE FOR THOSE…" 靠边界组裁决）与
# 截断形（EXERCIS / EXERCI，OCR 行尾截断实测）分开：截断形必须
# `(?![A-Za-z])`（否则把完整单词的尾巴当修饰）。
_EXERCISE_KEYWORD = (
    r'(?:EXERCISES?|ExERCISES?|ExERCIsE|EXERcISE|EXERCISe|E[Xx]ERCIS[Ee]'
    r'|Exercise(?!\s\d)'
    r'|(?:EXERCIS|EXERCI)(?![A-Za-z]))')
_EXERCISE_MOD = r'(?:(?:[A-Z][A-Za-z]*|\([A-Za-z0-9 ,.;:\-\u2019]{0,60}\))[ ])'
_EXERCISE_HEAD_RE = re.compile(
    r'^' + _EXERCISE_DECOR + _EXERCISE_MOD + r'*' + _EXERCISE_KEYWORD +
    r'(?:\[[^\]]{0,80}\]|\([^\)]{0,80}\)?)?'
    r'(?:\s*[.:!/“"(]|,|\s*[–—-]|\s(?:[A-Z][^ ]*[ ])*[A-Z]+(?![A-Za-z])|\s*$)')


def has_exercise_word(text):
    """True iff `text` contains the EXERCISE keyword anywhere (case-insensitive)."""
    return bool(_EXERCISE_WORD_RE.search(text or ''))


def is_exercise_head_text(text):
    """True iff `text` (编号头之后的同行动) starts like an exercise HEAD:
    optional modifier words + EXERCISE(S) + boundary punctuation.
    False for prose cross-references like "Exercise 24.5.M can be improved:"."""
    return bool(_EXERCISE_HEAD_RE.match((text or '').strip()))


# ---------------------------------------------------------------------------
# Formula sequence labels（公式序标）——形态按书配置派生，禁止硬编码一种
# ---------------------------------------------------------------------------
# 🔴 各书公式编号形态差异极大（2026-08-29 全语料实测），绝不可以用一条
# `(C.N)` 正则打天下。段数（ncomp）由 `verify_config.json` 的 `formula.type`
# 经 `ORDINAL_DEPTH` 派生；括号 / 分隔符 / 字母后缀按实测形态全量覆盖：
#
#   (1) / （1）        ncomp 1  节级重置：Kreyszig、Evans SDE、PDE、黎曼几何、
#                               经典力学、Analytic Number Theory…
#   (2.17)             ncomp 2  章.号：Koopman、Leinster、微分遍历论、实变函数…
#   (11.1-1)           ncomp 3  章.节-号：Chaos/Fractals/Noise、高等代数、
#                               概率论与数理统计…（分隔符是 `-` 不是 `.`）
#   2,3 / 1-2          分隔符还有 `,` 与 `-`（Ross、遍历论实测）
#   (8.11a)            字母后缀子式（Evans SDE、PDE、Ross 实测）——🔴 **只在多段
#                      体例（ncomp>=2）接受**：单段书里的 `(2s)` 是公式碎片，见
#                      `formula_num_core` 的注释（Apostol / 数学分析实测）。
#   裸排 2.17          大量书右缘编号**不带括号**（bare 形态，占实测近一半）
#   (A.3) / （A.3）    字母章位编号（Lee ISM 附录 B.1-B.15/C.1-C.21/D.1-D.21
#                      实测）：首段单个大写字母、后续段纯数字——`letter=True`
#                      分支支持（2026-09-14）。仅接受**带括号**形态：裸排 `A.3`
#                      与 `Fig. A.3` / 小节标题 `C.1` 无法区分，宁缺勿滥。
#                      罗马数字前缀（`I.5` / `II.5`）现由**专用 formula-only 类型**
#                      （`FORMULA_TYPE_ROMAN_TWO`）支持（带括号 + `Eq.` 形态，同样
#                      不收裸排）；仅**多字母词前缀**（`App.2` / `Ap.3`）仍暂不支持，
#                      由 Q 层 `_LETTER_LED_RE` 探测兜 WARN（两处注释互为锚点）。
#   (A.2.1) / (S.3.4)  字母**三段**（字母.节.号，Katok 附录A/补篇S 实测 2026-10-03：
#                      印面 `(A.2.1)`…`(A.4.1)`、`(S.2.1)`…`(S.4.2)`，每节从 1 重启）
#                      ——`FORMULA_TYPE_LETTER_THREE`(17)；罗马同形 = 18。
_FORMULA_SEP = r'[.\-·,]'                 # 编号分隔符：点 / 连字符 / 间隔号 / 逗号
_FORMULA_SUFFIX = r'(?:[a-zA-Z])?'        # 子式字母后缀：`8.11a`
# 罗马数字首段字母集（`[IVXLCDM]`）；首段是**一至五个**这些字母。
_FORMULA_ROMAN_HEAD = r'[IVXLCDM]{1,5}'

# ---------------------------------------------------------------------------
# FORMULA-only type codes（公式编号专用体例码）—— 与 ITEM 侧 ordinal 码彻底隔离
# ---------------------------------------------------------------------------
# 🔴 这三个 lead（digit / letter / roman）是公式序标 token 的**首段家族**。数字家族
# 沿用 ITEM 的 `type`（1/2/3，段数由 `ORDINAL_DEPTH` 派生，与条目码同一数值）；**字母
# / 罗马家族用全新的 formula-only 码**（15 / 16），刻意**不进** `ORDINAL_CODES` 也
# **不进** `ORDINAL_DEPTH`——ITEM 侧 `verify_config` 的 ordinal 组校验（`t not in
# ORDINAL_CODES` 即抛 ConfigError）因此**天然拒绝**这两个码，条目的类型投票
# （OrdinalStyle.detect_style / classify 只遍历 _REGISTRY）也**永远看不到**它们。
# 于是「新增一个公式体例」不会污染条目体例判定，两套 type 空间互不知晓——这正是
# 用户要求的「不同 type 之间的判断逻辑不要耦合」。
#
# 首段家族的**互斥判据**（`formula_num_core` 保证，见其注释）：digit 首段必为 `\d`、
# letter 首段恰为**单个** `[A-Z]`、roman 首段为 `[IVXLCDM]{1,5}`；roman 多字母头
# （`II`）不被 letter 核命中（letter 核要求单字母后紧跟分隔符），非罗马字母头（`A`）
# 不被 roman 核命中（`A∉IVXLCDM`）。唯一残留歧义是**单字母罗马头**（`I.`/`V.`/`X.`…
# 既是字母又是罗马数字）——由**整本书配置一个 lead** + `make_config` 保守择族消解
# （只有出现**多字母罗马证据**且**无非罗马字母头**时才选 roman，否则保持 letter 旧行为）。
FORMULA_LEAD_DIGIT = 'digit'
FORMULA_LEAD_LETTER = 'letter'
FORMULA_LEAD_ROMAN = 'roman'

FORMULA_TYPE_LETTER_TWO = 15   # 二级字母：`(A.3)` —— 单个大写字母 + 1 个数字段
FORMULA_TYPE_ROMAN_TWO = 16    # 二级罗马：`(I.5)` / `(II.5)` —— 罗马数字 + 1 个数字段
FORMULA_TYPE_LETTER_THREE = 17   # 三级字母：`(A.2.1)` —— 字母 + 2 个数字段（Katok 附录A/补篇S）
FORMULA_TYPE_ROMAN_THREE = 18    # 三级罗马：`(II.1.3)` —— 罗马头 + 2 个数字段

# code -> (lead, ncomp)。ncomp = token **总段数**（含首段），与 legacy `letter=True`
# 分支的 ncomp 口径一致（`A.3` 记 2 段：1 字母 + 1 数字）。
FORMULA_TYPE_SHAPE = {
    FORMULA_TYPE_LETTER_TWO: (FORMULA_LEAD_LETTER, 2),
    FORMULA_TYPE_ROMAN_TWO: (FORMULA_LEAD_ROMAN, 2),
    FORMULA_TYPE_LETTER_THREE: (FORMULA_LEAD_LETTER, 3),
    FORMULA_TYPE_ROMAN_THREE: (FORMULA_LEAD_ROMAN, 3),
}

# formula 专用码集合（供 verify_config 的 formula 块校验放行；注意它们**不在**
# ORDINAL_CODES 里，所以条目组会拒绝——这就是解耦的落点）。
FORMULA_ONLY_CODES = frozenset(FORMULA_TYPE_SHAPE)


def resolve_formula_type(code, letter_ch=False):
    r"""把 `formula` 配置解析成 **(lead, ncomp)**——公式 token 形态的唯一入口。

    三个消费面（`make_config.detect_formula` / `verify/formula_tag` /
    `attach_content`→`check_content_completeness`/`tag_attestation`）一律经本函数取
    形态，**禁止**各自再判 `letter_ch` 或反查 `ORDINAL_DEPTH`，否则口径漂移会互相判
    「漏挂 / 编造」。

      * `code ∈ FORMULA_TYPE_SHAPE`（新 formula-only 码 15/16）→ 直接给 (lead, ncomp)。
      * 其余（含 ``None``、数字码 1/2/3、legacy 字母书 `type=2 + letter_ch=true`）→
        lead 由 `letter_ch` 决定（True⇒letter，False⇒digit），ncomp 走 `ORDINAL_DEPTH`
        （`ordinal_depth(code)`，``None``⇒``None``），与改造前**逐字节等价**（回归安全）。
    """
    shape = FORMULA_TYPE_SHAPE.get(code)
    if shape is not None:
        return shape
    lead = FORMULA_LEAD_LETTER if letter_ch else FORMULA_LEAD_DIGIT
    return lead, ordinal_depth(code)


def formula_num_core(ncomp=None, letter=False, lead=None):
    r"""公式编号 token 的正则源（**不含括号**、**不锚定**、**无捕获组**）。

    `ncomp` = 段数（由 `formula.type` 经 `ORDINAL_DEPTH` 派生）；``None`` = 段数
    不限（书未配置 `formula` 块时的兜底，如集合论/表示论等无编号公式的书）。

    `letter=True`：字母章位编号（`(A.3)`）——首段是**单个大写字母**，其余段纯
    数字。`ncomp=2` → ``[A-Z][SEP]\d+``；``None`` → 至少一个数字段。纯单字母
    ``[A-Z]``（无数字段）不构成公式序标，故数字段数下限为 1。
    """
    if lead is None:
        # Back-compat: legacy callers pass only `letter=True`. `letter` is now a
        # projection of the more general `lead`; digit books (letter=False) are
        # unaffected (lead→'digit'), so every existing call yields the same core.
        lead = FORMULA_LEAD_LETTER if letter else FORMULA_LEAD_DIGIT

    if lead in (FORMULA_LEAD_LETTER, FORMULA_LEAD_ROMAN):
        # Alpha-led: first segment is a letter head, remaining segments digits.
        #   letter head = exactly ONE `[A-Z]`;
        #   roman  head = `[IVXLCDM]{1,5}`（`I` / `II` / `IV` / `IX` / `XII`…）。
        # n_min=1：`(A)` / `(I)`（无数字段）不构成公式序标，数字段数下限为 1。
        # 🔴 段数独立（家族互斥）：letter 核要求单字母后**紧跟分隔符**，故罗马多字母
        # 头 `II.5` 不被 letter 核命中；roman 核的 `[IVXLCDM]` 拒非罗马字母（`A`），
        # 故 `A.3` 不被 roman 核命中。二者只在**单字母罗马头**（`I.`/`V.`/`X.`…）重叠，
        # 由整书配置一个 lead + detect_formula 保守择族消解（见 FORMULA_TYPE_SHAPE 注释）。
        head = (r'[A-Z]' if lead == FORMULA_LEAD_LETTER else _FORMULA_ROMAN_HEAD)
        n_min = 1
        if ncomp is None:
            return r'%s(?:%s\d+){%d,}%s' % (head, _FORMULA_SEP, n_min, _FORMULA_SUFFIX)
        try:
            n = max(0, int(ncomp) - 1)
        except (TypeError, ValueError):
            n = 0
        return r'%s(?:%s\d+){%d}%s' % (head, _FORMULA_SEP, max(n, n_min), _FORMULA_SUFFIX)
    if ncomp is None:
        return r'\d+(?:%s\d+)*%s' % (_FORMULA_SEP, _FORMULA_SUFFIX)
    try:
        n = max(0, int(ncomp) - 1)
    except (TypeError, ValueError):
        n = 0
    # 🔴 **单段编号（ncomp<=1）不收字母后缀**：子式后缀编号（`(8.11a)`）在实测语料
    # 里**只出现在多段体例**（Evans SDE/PDE、Koopman、Ross、A First Course in
    # Numerical Methods、Chaos/Fractals/Noise——均 ncomp>=2）。单段书里孤立的
    # `(2s)`/`(6s)`/`(9x)` 一律是**公式碎片被截成独立块**：Apostol《Introduction to
    # Analytic Number Theory》ch11 p243/p253/p259 的 `(2s)`/`(6s)` 与 ζ(2s) 同行
    # （同类行 `k(n) _ (s)(2s)x(3s)`、`1-p-2s`），《数学分析》type=1 的
    # `['0x','1D','2M','3w','4m','9x']` 亦如此。契约 tag 是 `gate_units` 的对账真值，
    # 收下它们等于逼写手凭空造 `\tag{2s}`（漏写 FAIL / 多出判编造），故宁缺勿滥。
    suffix = _FORMULA_SUFFIX if n >= 1 else ''
    return r'\d+(?:%s\d+){%d}%s' % (_FORMULA_SEP, n, suffix)


_TAG_SHAPE_RE = re.compile(r'^[1-9]\d{0,2}(?:[.\-·](?:[1-9]\d{0,2}|0))+[a-zA-Z]?$')


def formula_tag_shape_ok(num):
    r"""**未配置** `formula` 的书（`ncomp is None`）里，候选编号形态是否可信。

    `formula_num_core` 的 ``ncomp is None`` 分支段数不限（集合论 / 表示论等**没有
    编号公式**的书走的兜底正则），配合 `formula_tag_re` 的两端锚定，会把散文里
    恰成一块的括号内容一并收成「独立编号」，并把该文本块从正文流**删掉**、把
    编号写进契约 `tag`——而契约 tag 是 `gate_units` / `_flow_contract` 的**对账
    真值**，于是写手被逼凭空造 `\tag{}`（漏写 FAIL、多出判编造）。实测三本未配
    置的书全是假阳性：Rosen 离散数学 8e 16 章 7 例（位串 `(01)`/`(11)`、坐标
    `(2, 0)`（`_FORMULA_SEP` 含逗号）、小数 `(0.1)`/`(0.99999)`、母函数对照表行号
    `(7)`、`(10)`）；Vakil rising-sea 26 例（`\rightarrow 0` 的尾 `0`、`= 3` 的
    尾 `3`）；methods-of-homological-algebra 页码 `(121)`/`(259)` 与粘连 `(0j)`/
    `(9x)`。**宁可漏挂**（少一个 tag，单元只是不带编号），**不可误挂**。

    可信形态（同时满足，`^[1-9]\d{0,2}(?:[.\-·](?:[1-9]\d{0,2}|0))+[a-zA-Z]?$`）：
      * **≥2 段**：单级整数 `(7)` 与列表号 / 脚注号 / 页码无形态区别——真有单级
        编号的书必须在 `verify_config.json` 声明 `formula`（`make_config` 探测）。
      * **首段非 0**：杀小数 `0.1` / `0.025` / `0.99999` 与前导零位串 `(01)`。
      * 分隔符只认 `.` `-` `·`，**不认逗号**：逗号是有序对 / 坐标列表 `(x, y)`。
      * 每段 ≤3 位、无前导零，**但允许中段 0**：Vakil 的 `1.5.0.1` / `13.1.0.1`
        （`.0.` = 定义/例子第 0 项即其展示式）是真编号，必须放过。
      * 可带单个字母后缀（`8.11a` 子式编号）。

    只对**未配置**的书调用；`letter=True`（字母章位 `(A.3)`）时不适用，由调用方
    自行跳过。
    """
    return bool(_TAG_SHAPE_RE.match(str(num or '').strip()))


_TAG_NOISE_RE = re.compile(r'^(?:0+|0\d+)$')
_SECTION_LONG_RE = re.compile(r'^\d{3,}$')


def formula_tag_noise(num, section_scoped=False):
    r"""OCR 噪声「编号」判定：全零 / 前导零形态（以及**节内重置**书里的三位以上
    纯数字）不是任何书的公式序标，一律不认。

    没有任何书给公式印 ``(0)`` / ``(00)`` / ``(07)`` / ``(002)``。这些串来自
    「不等式尾部的 $\infty$ / $\theta$ 被读成 0」——实测 Kreyszig 8.5-2：
    ``c = sup ‖x̃‖/‖y‖ < ∞`` 的 ``< 00`` 被收成独立编号块，注册成 tag ``00``，
    而契约 tag 是 `gate_units` 的**对账真值**，反过来逼写手在单元里凭空写出
    ``\tag{00}``（合并稿里就多出一个不存在的公式编号 (00)）。同类噪声：``0`` /
    ``07``（Kreyszig 全书 16 处，含 1.4-2、6.4-2、7.4-3、8.4-1、11.3-1）。

    ``section_scoped=True``（config `formula.scope == 3`，编号**节内重置**）时另拒
    「纯数字且 ≥3 位」：节内计数器到不了一百，这类串是表格单元 / 页码 / 小数被截断
    的碎片（实测 Kreyszig 4.11-5：数值积分题的数表单元 ``0.931 476`` 与 ``0.144``
    收成 tag ``931`` / ``144``，逼写手给 $\int_0^1 e^{-t^2}\,dt$ 挂 ``\tag{931}``）。
    全书 / 跨章编号（scope 1/2）**不用**此条——那种体例下三位号可能是真的。

    与 `formula_tag_shape_ok` 的分工：后者只管**未配置** `formula` 的书（段数、
    小数、坐标形态），本判据管**所有**书（含已配置的书，它们绕过形态闸）。
    多段编号里的中段 0（``1.5.0.1``）不受影响——本判据只认整串「首字符为 0」。
    """
    s = str(num or '').strip()
    if _TAG_NOISE_RE.match(s):
        return True
    return bool(section_scoped and _SECTION_LONG_RE.match(s))


def _eff_lead(letter=False, lead=None):
    """Effective leading-segment family: `lead` wins when given, else the legacy
    `letter` boolean maps to 'letter' / 'digit'. Keeps every caller that still
    passes only `letter=` byte-identical."""
    if lead is not None:
        return lead
    return FORMULA_LEAD_LETTER if letter else FORMULA_LEAD_DIGIT


@functools.lru_cache(maxsize=None)
def formula_tag_re(ncomp=None, bare=True, letter=False, lead=None):
    """匹配「**整块**恰为一个公式编号」的锚定正则。

    `bare=True` 时额外接受**无括号裸排**编号（右缘编号不带括号的书占实测近
    一半，不可或缺）。需要严格判据时（如噪声过滤的页码豁免）用 `bare=False`。

    `lead`（`digit` / `letter` / `roman`）指定首段家族；`letter=True` 是
    `lead='letter'` 的兼容别名。任何 alpha-led（letter / roman）形态 `bare`
    强制无效——裸排 `A.3` / `II.5` 与 `Fig. A.3` / 小节标题 / 散文罗马计数无法
    区分（宁缺勿滥，见头部注释）。
    """
    return re.compile(r'^(?:%s)$'
                      % '|'.join(_formula_tag_variants(ncomp, bare, letter, lead)))


def _formula_tag_variants(ncomp=None, bare=True, letter=False, lead=None):
    """公式编号的**形态变体**列表（唯一构造处，`formula_tag_re` / 末尾编号正则共用）。

    🔴 两处必须共用同一份变体：各抄一份必然漂移（裸排 / 字母 / 罗马章位的开关逻辑
    已踩过一次）。裸排只对 **digit** 家族开放；letter / roman 一律只带括号。
    """
    core = formula_num_core(ncomp, letter=letter, lead=lead)
    variants = [r'[（(]\s*%s\s*[）)]' % core]        # (2.17) / （A.3）/ （II.5）
    if bare and _eff_lead(letter, lead) == FORMULA_LEAD_DIGIT:
        variants.append(core)                        # 裸排 2.17（仅数字家族）
    return variants


def formula_tag_tail_re(ncomp=None, bare=True, letter=False, lead=None):
    """**只锚定结尾**的编号正则（供 :func:`formula_trailing_tag`）。

    :func:`formula_tag_re` 两端锚定（整块恰为编号），在「公式文本 + 末尾编号」
    这种长文本块里 `finditer` 必然匹配不到，故末尾编号需要本变体。`lead` 同
    :func:`formula_tag_re`（digit / letter / roman）。
    """
    return re.compile(r'(?:%s)$'
                      % '|'.join(_formula_tag_variants(ncomp, bare, letter, lead)))


PAGE_MARGIN_BAND = (0.12, 0.90)

# 🔴 页码候选的「装饰」= 文本**两端**的空白与非字母数字符号，**不含括号/方括号**
# （`(7)` 永远是编号不是页码）。**内部**的分隔点必须保留：`2.4` 的 `.` 是编号结构，
# 一并剥掉就把真公式编号当页码杀掉（2026-09-28 跨书普查实测：数值分析 ch2 的
# 2.4/2.5、Iwaniec ch15 的 15.10..15.12、随机过程 ch2/ch5 共 12 个契约在账编号被
# 「去全部标点」版本归一成纯数字后消失 → 闸门对这些编号失明 = 假 PASS）。
_FOLIO_EDGE_RE = re.compile(
    r"^[\s·•‧・‥…。，,、.:：;；\-–—_*+=~]+"
    r"|[\s·•‧・‥…。，,、.:：;；\-–—_*+=~]+$")


def folio_norm(s):
    """页码候选的**归一化**：剥掉文本两端的装饰符号与空白，内部结构原样保留。

    印刷页码带装饰点，OCR 同一本书内会读成多种形态（阿诺尔德附录O 实测：`·373·` /
    `: 377 .` / `380·` / 干净的 `386`）。剥掉两端装饰后它们才是同一个键，页码跟踪律
    的样本数才不会被装饰点打散；而 `2.4` / `(7)` 这类内部或括号承载编号结构的形态
    剥完仍不是纯数字，绝不会被误当页码。
    """
    return _FOLIO_EDGE_RE.sub("", (s or ""))


def page_number_furniture(blocks, page_height, band=PAGE_MARGIN_BAND,
                          min_pages=3, max_digits=4):
    """识别**页码家具**块，返回 ``(page, folio_norm(文本))`` 键集合。

    页码有确定的算术指纹：印刷页码 = 物理页序 − 恒定偏移（前封/前言页导致偏移非 0），
    且该偏移在章内多页复现。据此识别，与「页码印在页眉还是页脚」「页高多少」无关——
    单纯依赖 y 带会漏：Strogatz 3e 奇数页页码印在页眉 y≈页高 6.3%，正落在旧判据
    （0.06/0.94 极端带）之外，13 章 ~380 个页码整批漏进公式序标真值集与正文散文尾。

    参数
      blocks     可迭代 ``(page, y, bottom, text)``；``text`` 由本函数用
                 ``folio_norm`` 归一化（传原样 OCR 文本即可，传入已归一化的文本亦幂等）。
      page_height 该章页区间内的最大 bottom（与 ``_filter_noise`` 同口径）。
      band       页边距带（顶 < band[0]*h、底 > band[1]*h）；带外数字视为正文。
      min_pages  同偏移需覆盖的最少页数（样本太少不足以断定是页码序列）。
      max_digits 页码位数上限。

    🔴 只判**纯数字**块：带括号的 ``(7)`` 永远是编号不是页码，含字母的 ``2e`` 属
    OCR 碎片，两者都由调用方按各自语义处理。
    """
    if page_height <= 0:
        return set()
    top, bot = band
    cand = []
    for page, y, bottom, norm in blocks:
        n = folio_norm(norm)
        # 🔴 只认 **ASCII** 数字：str.isdigit() 也把 `²`/`³` 之类的上标字符判为数字
        # （Strogatz ch5 实测 OCR 碎片 `²4` → int() 直接 ValueError 崩掉闸门）。
        if not (n.isascii() and n.isdigit()) or len(n) > max_digits:
            continue
        if not (y < top * page_height or bottom > bot * page_height):
            continue
        cand.append((page, n, y, bottom))
    offsets = {}
    for page, n, _y, _b in cand:
        try:
            off = page - int(n)
        except ValueError:
            continue
        offsets.setdefault(off, set()).add(page)
    good = {off for off, ps in offsets.items() if len(ps) >= min_pages}
    return {(page, n) for page, n, _y, _b in cand
            if (page - int(n)) in good}


@functools.lru_cache(maxsize=None)
def formula_paren_tag_re(ncomp=None, letter=False, lead=None):
    """只认**带括号**的公式编号（半角 / 全角）。

    用于「页码过滤豁免」一类需要零误判的场合：页码永远不会被写成 `(99)`，
    但裸排的 `99` 与页码无法区分，故裸排不享受豁免。`lead` 同
    :func:`formula_tag_re`（digit / letter / roman）。
    """
    return formula_tag_re(ncomp, bare=False, letter=letter, lead=lead)


def formula_tag_number(text, ncomp=None, letter=False, bare=True, lead=None):
    """整块恰为公式编号时返回**裸编号**（去括号 / 去空白），否则返回 ``None``。

    `bare=False`：只认带括号形态（`verify_config.json` 的
    `formula.bare_number: false` 书——如 Lee——散文里裸排 `1-11` Problem 标签
    不可当编号）。任何 alpha-led 形态（`letter=True` 或 `lead='roman'`）
    `bare` 强制无效（见 `formula_tag_re`）。
    统一返回裸编号，让契约 `tag`、草稿 `\\tag{}` 与 Q 层 `norm()` 三处口径一致。
    """
    m = formula_tag_re(ncomp, bare=bare, letter=letter, lead=lead).match(
        (text or '').strip())
    if not m:
        return None
    s = m.group(0).strip()
    if len(s) > 1 and s[0] in '（(' and s[-1] in '）)':
        return s[1:-1].strip()
    return s


def formula_trailing_tag(text, ncomp=None, letter=False, bare=True, lead=None):
    """文本**末尾**粘着公式编号时返回 ``(裸编号, 匹配原文)``，否则 ``None``。

    成因：OCR 有时把「公式文本 + 右缘编号」读成**一个**文本块（Koopman 实测
    ``'(y(t)-h(x(t)))…dt.  (3.35)'``、``'…, p_0 := p(0,x)， (8.9)'``），而
    :func:`formula_tag_number` 要求整块恰为一个编号，这类永远匹配不上 →
    编号挂不上 tag、掉进散文。本函数只认**紧贴结尾**的编号，且其前一个字符须
    为空白或标点（防 ``abc(3.5)`` 这类粘连）。

    🔴 调用方**仍须**用几何护栏确认它确实是某条 display 公式的行尾编号——
    散文行末尾同样可能以交叉引用 ``(6.20),`` 结尾（见 ``attach_content``：
    要求与 display 公式实质垂直重叠，实测真例 91–100%、反例 ov<0）。
    """
    s = (text or '').strip()
    if not s:
        return None
    m = formula_tag_tail_re(ncomp, bare=bare, letter=letter, lead=lead).search(s)
    if m is None:
        return None
    # 前一字符须为空白或标点（防 `abc(3.5)` 这类与词粘连）。含 OCR 常见替身：
    # 右单引号 ’ / 右双引号 ” / 直角引号 ’（实测 Koopman 15.57 写作 `…z2’(15.57)`）。
    if m.start() > 0 and not re.match(r"[\s,，.。;；:：)\]】、’”'\"）]", s[m.start() - 1]):
        return None
    # 🔴 尾号紧挨**另一个完整数字形标签** = 公式内容自身的括号因子，不是印刷编号
    # （Silverman《数论之美》ch15 实测 2026-10-03：σ(800000) 展示式分母
    # `(2-1)(5-1)` 被 OCR 读成独立文本块，尾 `(5-1)` 的前一字符恰是 `)`，旧白名单
    # 放行 → 幻影 tag `5-1` 进契约对账真值，反逼写手凭空 `\tag{5-1}`）。真
    # 「公式文本+尾号」块里，尾号之前是公式正文（字母/运算符/标点），不会**紧贴**
    # 另一个完整编号标签；公式以嵌套括号收尾的真例（`…(x))(3.5)`）前缀 `(x)` 非
    # 数字形标签，不受影响。宁可漏挂，不可误挂。
    if m.start() > 0 and s[m.start() - 1] in '）)':
        pre = s[:m.start()].rstrip()
        if formula_tag_tail_re(ncomp, bare=bare, letter=letter,
                               lead=lead).search(pre):
            return None
    raw = m.group(0).strip()
    if len(raw) > 1 and raw[0] in '（(' and raw[-1] in '）)':
        return raw[1:-1].strip(), raw
    return raw, raw
