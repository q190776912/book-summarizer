"""config/verify_config/verify_config.py — single source of truth for ALL per-book verify configuration.

This module replaces the old `ManagerConfig` (verify/registry.py) +
`BNumberingConfig` (verify/item_numbering_integrity/script/item_numbering_integrity.py) and the scattered inline reads of
`chapter_map.json` / `figure_index.json`.  Every layer reads its configuration
through a `ConfigLoader` instance (constructed ONCE per run), never by
re-reading files or by receiving config field-by-field through a context object.

Config schema (see config/config_schema.md §配置字段说明):

  * `ordinal` is a LIST of `GroupConfig` — each group is a set of entry labels
    (定理/定义/练习/Example/...) that share ONE merged counter.  This replaces
    the old single-integer `ordinal` + `separate_types` (SEP_COMBINED/
    SEP_PER_TYPE) switch: different groups NEVER merge, an unmatched label
    falls into the `uncat` fallback group.  Group fields: `type` (ORDINAL_* code),
    `name` (label categories), `depth` (numeric components), `scope` (1 book /
    2 chapter / 3 section — the counter reset boundary).  Values for `type`:
        1 single | 2 two_level(CN) | 3 three_level(CN, default)
        4 en (EN two-level)
  * `language` (cn/en) is an orthogonal axis, defaulted from `ordinal`.
  * `ignore` is ONE unified list merging the old `known_gaps` + `ignore_keys`
    + `ignore_fig` semantics (the user chose a single suppression set).
  * `manual` is a path to the extraction-override JSON (structured data, kept
    separate from the flat `ignore` set — merging a file path into an ignore
    set would break extraction overrides).
  * `disable` is GONE — every layer always runs; suppression is via `ignore`
    + the warning gate, never by skipping.
"""
import json
import os
import re
import sys
from dataclasses import dataclass, field, replace
from typing import Any, Dict, List, Optional, Set, Union


# --- 分章 verify 配置聚合（verify_config.json 外层 map） -----------------------
# 一些书的正文 / 附录 / 补篇三者编号体例不一致（章位是字母而非数字、标签词不同、
# 小节层级不同、计数器重置边界不同……），把三者的约定挤进同一份扁平
# `verify_config.json` 必然顾此失彼（要么正文假红、要么附录/补篇假绿）。因此把
# 整本书的配置写成一个**外层 map**，由 `kind` 路由到对应子配置：
#
#     <extract_dir>/verify_config.json
#     {
#       "ch":        { ... 正文章配置 ... },   # 数字章（kind=1）
#       "appendix":  { ... 附录章配置 ... },   # 字母章 A/B…（kind=2）
#       "supplement":{ ... 补篇章配置 ... }    # 字母章 S…（kind=3）
#     }
#
# 语义：
#   * 顶层带 ``ordinal`` → 旧**扁平**格式（只有正文）；缺失的 appendix/supplement
#     回退主配置，行为与历史完全一致（零回归）；
#   * 顶层是 map（含 ``"ch"``）→ 按 kind 路由：kind=1→ch、kind=2→appendix、
#     kind=3→supplement；某一类缺省即回退主配置（ch）。
# 生成：由 `config/verify_config/make_config.py` 扫对应页区间产出（须人工核对）。
#
# 🔴 补篇（supplement）与附录（appendix）是两个不同概念——Katok 书的
# Supplement（S.x.y 编号）是补篇而非附录。本模块对二者**分别**路由、分别落键
# （appendix / supplement），绝不再把 supplement 称作 appendix；其文件命名
# （侧车 ignore_supplement{S}.json、分章契约 book_structure/supplement{S}.json）
# 一律走 ``supplement`` 前缀，与 appendix 平行、与 ch 无关。
VERIFY_CONFIG_NAME = 'verify_config.json'
MAP_KEY_CH = 'ch'
MAP_KEY_APPENDIX = 'appendix'
MAP_KEY_SUPPLEMENT = 'supplement'
# 🔴 「与正文同体例」的**已裁决**声明（make_config 扫过该 kind 的页区间、判明
# 其条目编号首段就是数字章号 ⇒ 不需要独立子配置）。缺子配置本身有两种截然不同的
# 含义：① 从没判过（老配置/半成品）→ 静默回退可能是 Lee 2e 式全灭错配，必须警告；
# ② 判过且结论就是"同体例"→ 回退是**正确行为**，再警告就是无法被补救的假警报
# （Serre GTM42 实测：附录按正文体例编号，`--force` 重生成永远消不掉这条警告）。
# 故 make_config 在①/②之间做出结论时把 kind 记在本键里，加载器据此闭嘴。
MAP_KEY_SPECIAL_SAME_STYLE = '_special_same_style'
# 历史遗留：旧书可能仍是扁平 verify_config.json + 独立 appendix_verify_config.json。
# 仅当 verify_config.json 为扁平格式且本名存在时作 appendix 回退读（零回归）；
# 新书一律走 map 内的 "appendix" 键，不再写独立文件。
APPENDIX_CONFIG_NAME = 'appendix_verify_config.json'
SPECIAL_CONFIG_NAME = 'special_verify_config.json'   # 旧中间名，仅作回退
SPECIAL_CONFIG_CANDIDATES = (SPECIAL_CONFIG_NAME, APPENDIX_CONFIG_NAME)
# 附录/补篇章名识别（章名口径；另有 chapter_map 显式 kind 判据）。
APPENDIX_NAME_RE = re.compile(r'(?:^|[^A-Za-z])(?:appendix|appendices)\b|附录',
                              re.IGNORECASE)
SUPPLEMENT_NAME_RE = re.compile(
    r'(?:^|[^A-Za-z])(?:supplement|supplementary)\b|补篇|增补', re.IGNORECASE)


class ConfigError(Exception):
    """Raised when the per-book verify configuration is incomplete/invalid.

    Used by `ConfigLoader.require_complete()` to enforce the mandatory book
    config gate (rule H in SKILL.md). Callers (verify_chapter.py / scan_skeleton.py)
    catch it and exit non-zero with a clear message.
    """


def _integer_code(value):
    """兼容旧配置里的整数字符串，但不把布尔值或小数截成有效编号。"""
    if isinstance(value, bool) or (isinstance(value, float) and not value.is_integer()):
        raise ValueError(f"expected integer code, got {value!r}")
    return int(value)


# --- grouping scope (per GroupConfig) --------------------------------------
# Replaces the old SEP_COMBINED / SEP_PER_TYPE `separate_types` switch.  Each
# GroupConfig now carries its own `scope` (the counter reset boundary), so a
# book can mix e.g. a depth-3 theorem group (chapter scope) with a depth-2
# exercise group (chapter scope) without a global binary toggle.
SCOPE_BOOK, SCOPE_CHAPTER, SCOPE_SECTION = 1, 2, 3

# 🔴 主配置**必须显式声明**的解释性配置字段（no-default 规则，2026-10-01）。
# 这四项直接改变整本书的编号/抽取/语言解释：布尔三件套 strict / chapter_first /
# section_scoped，加 language（旧写法「默认 cn / 由 ordinal 派生」＝静默兜底）。文档
# 旧写法标「默认 True/False/cn」违背「任何配置字段都不要设默认值，须从书中确定，
# 判不交则交 agent」。它们由 `ConfigLoader.require_complete()` 在**主配置**（外层 map
# 的 `ch` / 扁平正文）上强制「必须在场」——缺失即 ConfigError（exit 2），文案指引
# `make_config --force` 或人工依书补定。`make_config` 无条件写出这四项（language 恒写、
# strict/chapter_first/section_scoped 恒写），故对生成书**零影响**，只挡住手写/legacy
# 缺项。appendix/supplement 是「省略=继承主配置」的可选覆盖，**不受此约束**。
# 其余结构开关（sections_global / numeric_local_sections / exercise_shared_numbering /
# chapter_scoped_items / gm_bare_numbered / chapter_local_sections /
# chapter_local_numbering）沿用「缺省即中性 False / 探测器只落 True」的既有约定，
# 其「缺席」表达的是「本书无此特殊结构」这一中性事实、而非伪造的错误解释，故不在
# 强制之列（详见 config_setting.md 规则1）。
REQUIRED_MAIN_FIELDS = ("strict", "chapter_first", "section_scoped", "language")

# --- ordinal style codes (single integer selector) -------------------------
# ONE integer encodes BOTH the numbering depth and the structural style.
# This ABSORBS the old `levels` (depth 1/2/3) and the old `scheme` family
# (single / two_level / three_level / en) into a
# single field.  `language` (cn/en) is an orthogonal axis.
ORDINAL_SINGLE = 1
ORDINAL_TWO_LEVEL = 2      # CN two-level (N.M, section-first); no chapter filter
ORDINAL_THREE_LEVEL = 3    # CN three-level (N.M.K) — default
# 🔴 已弃用码 4(EN 两级)/9(EN3)/10(CN3LAB)/11(Ross) 已于 2026-09-21 彻底退役：
#    不再作为独立编号类型产出或识别，其体例并入就近规范码（4→2、9/10→3、11→1）。
#    ORDINAL_CODES / ORDINAL_DEPTH 均不登记这些码，from_dict 也不再透明映射——
#    存量 verify_config.json 已全部改写为规范码；若配置仍含弃用码，from_dict 的
#    `t not in ORDINAL_CODES` 分支会直接抛 ConfigError（缺码即硬报错）。
ORDINAL_VAKIL = 8          # EN three-level, number-first (N.M.item + N.M.A exercises), e.g. Vakil

ORDINAL_HUM = 12             # EN subsection-keyed BARE/LETTER items (Humphreys《Introduction
                          #   to Lie Algebras and Representation Theory》GTM 9,
                          #   config_setting 规则5 增量扩展). 原书正文条目头只印裸标签
                          #   （"Lemma." / "Theorem (Cartan's Criterion)."）或节内大写字母号
                          #   （"Lemma A" / "Corollary A (Lie's Theorem)"），编号由【所在小节】
                          #   隐式给出——书中交叉引用写作 "Lemma 7.2"（§7.2 的那条引理）/
                          #   "Lemma 10.2B"（§10.2 的引理 B）。契约键因此取「标签 + 所在小节 +
                          #   字母」的唯一化形态并注入 § 记号使其【故意不可被数字解析】：
                          #   "Lemma §10.2B" / "Lemma §7.2"（裸）/ "Example §22.4-1"
                          #   （§22.4 的 Example 1./2.）/"Table §11.4-1"。理由：引用号继承
                          #   小节网格、天然稀疏（§4 有 4.1 与 4.3 的定理但没有 4.2 的定理），
                          #   若可解析 B 层会按连续计数器误报海量假断号；不可解析则与
                          #   Ross/Karlin 字母项同路径优雅跳过（完整性靠抽取器 + 源侧回填 +
                          #   D 层 + 计数审计兜底）。md 标签照原书印刷：**Lemma A** / **Lemma**。
                          #   节为全书全局单序标 §1..§27（section_types=[1,1] +
                          #   sections_global=true），节头原书印裸 "9. Axiomatics" 形态
                          #   （无 § 前缀），由 scan_skeleton 的 SEC_GLOBAL_PLAIN 分支识别。

ORDINAL_APP = 13              # APPENDIX LETTER-CHAPTER three-level (附录体例).
                              #   附录的章位是**字母**而非数字：条目形如
                              #   `Definition A.1.1` / `Examples A.1.3` / `A.1.5` /
                              #   `Theorem A.6.2`（章位 A/B/C… + 节.号 两段数字），
                              #   节标题形如 `A.1 Categories` / `A.6 Adjoint Functors`。
                              #   Weibel《An Introduction to Homological Algebra》
                              #   Appendix A 即此体例——其正文是数字三级
                              #   （`Theorem 10.9.13`，type 3），附录却换成字母章位，
                              #   这正是「附录与正文格式不一致、需要独立 verify_config」
                              #   的典型场景（见 APPENDIX_CONFIG_NAME）。
                              #   附录章位是**单个字母**（A/B/C…），与罗马数字串
                              #   章位（I/II/III…，多字符且只取 IVXLCDM）刻意分开：
                              #   二者正则不可混用，故附录体例独立成码（13/14）。

ORDINAL_APP2 = 14             # APPENDIX LETTER-CHAPTER two-level (附录字母章位两段).
                              #   条目形如 `Theorem B.2` / `Example A.4` / 裸 `B.4`
                              #   （章位 A/B/C… + **一段**数字，无节段），节标题
                              #   `B.1 Sums` 与条目同形、由 D 层/结构层区分。计数器
                              #   跨全附录连续（Example A.4-A.8 不分节重置）、每
                              #   字母章从 1 重开 → scope=2（章级，首分量=字母与
                              #   章键 'A'/'B'… 比对）。Lee《Introduction to Smooth
                              #   Manifolds》2e 附录 A-D 即此体例（两段条目 145 次
                              #   实测命中、三级 0 次）。与 type 13 的关系：**探测
                              #   层严格按段数分流**（两段 → 14、三级 → 13），绝不
                              #   把两段书误判成 13 再靠下游宽容解析兜底；13 的
                              #   键解析分支保留两段宽容仅供历史 config 兼容。
                              #   （A/B/C…，可含 C/D/M 等与罗马字符同形的字母），
                              #   二者正则不可混用，故独立成码。
ORDINAL_ALNUM = 19           # DIGIT+LETTER CHAPTER-POSITION two-level（数字加字母章位两段）.
                              #   章位是「连写数字 + 单个大写字母」（如 `1A` / `2B`），
                              #   条目形如 `Proposition 1A.1` / `Theorem 2B.3` /
                              #   `Lemma 1B.4`（Hatcher《Algebraic Topology》Additional
                              #   Topics 体例：附加专题小节 `1.A Graphs and Free Groups`
                              #   / `1.B …`，其条目编号是「章号+字母.序号」、每字母节从 1
                              #   重排）。与既有码严格不重合：
                              #     * type 2  `1.2`      —— 数字点数字（无字母）;
                              #     * type 14 `A.1`      —— 字母起头、无前导数字;
                              #     * type 3  `1.2.3`    —— 三段数字;
                              #     * type 8  `2.3.A`    —— 数字点数字点字母;
                              #     * 本码    `1A.1`     —— 数字+字母**紧贴**作首分量。
                              #   段数 = 2（章位段 + 条目号段），depth=2。
ORDINAL_CODES = (0, 1, 2, 3, 8, 12, 13, 14, 19)
ORDINAL_NAME = {
    0: 'unnumbered',
    1: 'single', 2: 'two_level', 3: 'three_level',
    8: 'vakil',
    12: 'hum', 13: 'app', 14: 'app2', 19: 'alnum',
}
# Numbering depth (numeric components) per ordinal code.
# 🔴 唯一真源在 `lib.numbering`：此处只做再导出，禁止就地改
# 这个字典——改了会让 config 侧与 lib 侧（attach_content / figure_io）漂移。
from lib.numbering import (ORDINAL_DEPTH, ordinal_depth, resolve_formula_type,  # noqa: F401  (re-exported)
                          is_fig_group)
from data.chapter_map.chapter_map import normalize_kind  # noqa: E402
from data.book_structure.book_structure import (  # noqa: E402
    chapter_label, KIND_CHAPTER, KIND_APPENDIX, KIND_SUPPLEMENT, _resolve_kind,
    prime_chapter_kinds)
# Structural style per ordinal code (None = common depth-driven parsing).
ORDINAL_STRUCTURE = {0: None, 1: None, 2: None, 3: None, 8: None,
                     12: None, 13: None, 14: None, 19: None}
# Default language per ordinal code (common CN families -> cn, EN families -> en).
ORDINAL_LANGUAGE_DEFAULT = {0: 'cn', 1: 'cn', 2: 'cn', 3: 'cn', 8: 'en',
                            12: 'en', 13: 'en', 14: 'en', 19: 'en'}
# Back-compat: legacy STRING ordinal values -> int code (with a warning).
_LEGACY_ORDINAL_STR = {
    'single': 1, 'two_level': 2, 'two-level': 2, 'three_level': 3, 'three-level': 3,
}

# --- 静默回退显性化（进程级去重） -------------------------------------------
# 附录/补篇章缺自己的子配置时 ConfigLoader 会回退正文配置——数字章号口径对
# 字母章号条目（Theorem A.1）等于全灭抽取。这条路径曾经把 Lee 2e 的附录
# 变成"整章一个 description 而所有下游无感"。此处发一次性 stderr 警告。
_SPECIAL_FALLBACK_WARNED: Set[str] = set()


def _warn_missing_special_config(kind_key: str, ch: Any,
                                 declared: bool = False) -> None:
    """Appendix/supplement chapter routed to a sub-config the map does not carry.

    `declared=True` means make_config **scanned that kind's page range** and
    recorded it under ``_special_same_style`` — the appendix/supplement shares
    the body's numbering convention, so falling back to the ``"ch"`` config is
    the adjudicated correct behaviour and stays silent.  An *undeclared* miss
    (pre-2026-09 config, or a kind whose pages were never scanned) keeps the
    warning: that is exactly the Lee 2e silent-total-loss path.
    """
    if declared:
        return
    mark = "%s:%s" % (kind_key, str(ch))
    if mark in _SPECIAL_FALLBACK_WARNED:
        return
    _SPECIAL_FALLBACK_WARNED.add(mark)
    print(
        "[CONFIG] ⚠ 附录/补篇配置缺失：章 %r 按 kind 路由到 %r 子配置，但 "
        "verify_config.json 外层 map 没有该键 —— 已回退正文（\"ch\"）配置。"
        % (ch, kind_key),
        file=sys.stderr)
    print(
        "[CONFIG]   若该章条目编号首段不是数字章号（如 Theorem A.1），回退配置会让"
        "抽取全部落空、整章被塞进单个 description。补救："
        "python config/verify_config/make_config.py <extract_dir>"
        "（**非** --force 的增量升级：map 格式补写 %r 子配置，扁平格式只写 "
        "_special_same_style 声明，既有键原样不动；判明与正文同体例则记入 "
        "_special_same_style，本警告自此消失）。只有确需整份重扫时才用 --force——"
        "它会重写 section_types / sections_global / ordinal 分组等人工账，"
        "转换前务必备份并逐字段比对。"
        % (kind_key,), file=sys.stderr)

# --- section role codes = ORDINAL-DEPTH codes for the nested `## §` hierarchy -
# The code stored in `section_types` is NOT a "chapter/section/subsection"
# role name — it is the NUMBER OF NUMERIC COMPONENTS (ordinal depth) carried by
# that heading level's `## §` token:
#     type 1 -> a 1-component ordinal  `## §N`          (一级序标)
#     type 2 -> a 2-component ordinal  `## §N.M`        (二级序标，两段均数字)
#     type 3 -> a 3-component ordinal  `## §N.M.K`      (三级序标)
#     type 4 -> a 4-component ordinal  `## §N.M.K.L`    (四级序标)
#     type 5 -> LETTER-LABELED subsec  `### §A`         (纯字母标号 A/B/C…；原书印
#            "A. TITLE"，父节靠位置确定，summary 只写 "§A"，不投影父节数字)
#     type 0 -> UNNUMBERED `## § <标题>` (no ordinal at all)
# The names CHAPTER/SECTION/SUBSECTION below are just the TYPICAL meaning these
# depths take in a standard (normally-nested) book — they are NOT enforced
# semantics.  A book may legitimately declare e.g. `section_types: [1, 1, 1]`
# (every heading level uses a bare 1-component ordinal) or `section_types: [0]`
# (the only `## §` level is unnumbered).  The matching numeric component count
# per level is DERIVED via the SECTION_TYPE_DEPTH map — it is NOT a stored field.
SECTION_ROLE_CHAPTER       = 1   # 一级序标 `## §N`      (标准书里通常是章前缀)
SECTION_ROLE_SECTION       = 2   # 二级序标 `## §N.M`    (标准书里通常是节)
SECTION_ROLE_SUBSECTION    = 3   # 三级序标 `## §N.M.K`  (标准书里通常是小节)
SECTION_ROLE_SUBSUBSECTION = 4   # 四级序标 `## §N.M.K.L`
SECTION_ROLE_LETTERSUB    = 5   # 字母标号子节 `### §A`（纯字母标号 A/B/C…，父节位置确定）
# SECTION_ROLE_LETTERSUB: 字母标号子节（如 Karlin & Taylor 原书
#   `A. JOINT DISTRIBUTION FUNCTIONS`，md 中写作 `### §A`，其中 `A` 是字母标号、
#   父节（最近的 `## §N`）靠位置确定，**不**把父节数字投影进标题）。它**不是**
#   `## §N.M` 双数字二级序标（type 2）——第二分量是「字母」而非「数字」，因此
#   永不可能被通用的数字 `_project` / `_split_num` 机制匹配（`int('A')` 会抛错）。
#   字母子节一律由**专用字母感知正则**在 chapter-local D 层分支与 build_structure
#   中识别，绝不走通用数字扫描。此处登记的 depth（1）仅用于 `max_level` 计数
#   （字母子节是「章→数字节→字母子节」的第 3 级），不被数字 `_project` 路径消费。
#   仅 chapter-local 书（Karlin 式，原书印 `A. Title` 子节）声明；其它书不出现。
# SECTION_ROLE_UNNUMBERED: a section-hierarchy LEVEL that carries NO ordinal in
# the original book.  It corresponds to `type 0` / `depth 0` (0 `## §`
# components) and is written as a `0` in the `section_types` array.  A `0`
# appears at WHICHEVER level(s) are unnumbered — it is NOT restricted to the
# in-file `## §` tier.  Silverman is `[0, 0]`: element 0 = the CHAPTER (the
# file `# 第N章`, no `## §` number) and element 1 = its `## § <标题>`
# subsections, BOTH unnumbered.  The `## §` gate matches an unnumbered level by
# POSITION (never fabricating a number).  `section_types` is a PER-LEVEL list
# ordered chapter → deepest; its LENGTH must equal the number of hierarchy
# levels, so a single-level book is `[0]` while a chapter+subsection book is
# `[0, 0]` (two levels — never collapse them into one).
SECTION_ROLE_UNNUMBERED = 0
# SECTION_ROLE_CODES spans 0..5: role 0 = unnumbered, 1..4 = 1/2/3/4-component
# ordinal depths, 5 = letter-labeled subsection (Karlin-style `A. Title` written
# `### §A` in the md).  No real book nests deeper than a 4-component heading
# (`## §5.4.2.1`).  Raise this cap AND extend SECTION_TYPE_DEPTH together if a
# deeper book appears.
SECTION_ROLE_CODES = tuple(range(0, 6))

# --- role code -> nesting depth (number of `## §...` components) -----------
# Each role has a FIXED segmentation => FIXED depth.  Depth is NOT inferred
# from the role *number* (a future non-positional role e.g. code 10 must
# declare its real depth here, not inherit `depth == code`).  Built-in roles
# happen to be positional (role N == depth N); that is a coincidence, not an
# invariant.  ALWAYS resolve depth through this map; never write `depth = role_code`.
SECTION_TYPE_DEPTH = {
    SECTION_ROLE_UNNUMBERED:    0,  # ## § <标题> 无数字（type 0 / depth 0）
    SECTION_ROLE_CHAPTER:       1,  # ## §N
    SECTION_ROLE_SECTION:       2,  # ## §N.M
    SECTION_ROLE_SUBSECTION:    3,  # ## §N.M.K
    SECTION_ROLE_SUBSUBSECTION: 4,  # ## §N.M.K.L
    SECTION_ROLE_LETTERSUB:     1,  # ### §A（纯字母标号；父节由位置确定，不进数字 _project）
}

# Default section-types (role codes) per ordinal code. BACK-COMPAT fallback
# used only when a verify_config.json does not explicitly declare
# `section_types`.  The verified section hierarchy is ORTHOGONAL to the
# item-numbering depth: it describes how many NESTED SECTION levels the book's
# markdown / source actually has (## §N, ## §N.M, ## §N.M.K), NOT how many
# components an item key carries.  For the historic three-level CN families
# (type 3 / 8) the convention is that the book genuinely nests sections
# three deep (chapter / section / subsection 1.1.1), so the default is
# [1, 2, 3] — item keys such as ``1.3-4`` whose deepest component is an ITEM
# counter (NOT a subsection) are the Kreyszig-shaped exception and must declare
# ``"section_types": [1, 2]`` explicitly (i.e. only chapter + section, no
# subsection verification); make_config.py detects this automatically so the
# fallback is only reached by genuine 3-level books.  Depth is DERIVED from each
# role code via SECTION_TYPE_DEPTH and is NEVER a separate config field.
# Two-level families verify chapter + section only ([1, 2]); single-level
# verifies the chapter prefix ([1]).
ORDINAL_SECTION_TYPES = {
    # 0 = UNNUMBERED：条目不带编号。**节的体例是正交的独立轴**——此处保守给
    # `[1]`（只认章级，不校验节），因为「条目无编号」并不蕴含「节无编号」。
    # 若本书节确实是 `## § <标题>` 无数字小节，显式标 `section_types: [1, 0]`
    # （role 0 = SECTION_ROLE_UNNUMBERED），届时走 recognize_sections 清单路径。
    0: [1],
    1: [1], 2: [1, 2], 3: [1, 2, 3],
    8: [1, 2, 3],
    # ORDINAL_APP（13）：附录章的节印 `A.1` / `A.2`（字母章位 + 节号两段）。
    # 通用 D 层路径按「token 首分量 == 章号」投影，而附录章号是字母 'A'、
    # 数字节号首分量是 1/2/…，二者永不相等 ⇒ D 层对附录章自然 vacuous PASS
    #（缺节由 P 层「位置/数量」闸门与结构完整性查漏负责），无假红。
    13: [1, 2],
    # ORDINAL_APP2（14）：两段附录字母章位（Lee ISM）——页区间探测实测
    # section_types=[1]（节印 `B.1` 与条目 `B.N` 同形，节定位由 P 层/结构
    # 完整性查漏负责）。同 13 的 D 层 vacuous PASS 机理：节 token 首分量
    # 是数字、章键是字母 ⇒ D 层放行。
    14: [1],
    # Humphreys GTM 9：章=文件一级、节=全书全局单序标 §1..§27（原书印裸
    # "9. Axiomatics" 无 § 前缀）、小节 N.M 不作契约层级（条目键内嵌小节定位）。
    12: [1, 1],
    # ORDINAL_ALNUM（19）：数字+字母章位两段（Hatcher Additional Topics）。
    # 正文小节仍按 `1.2` 编号两级（section_types [1, 2]）；alnum 只描述条目
    # 编号形态，与节层级正交 → 沿用常规两级默认。
    19: [1, 2],
}

# --- formula sequence-label (Q-LAYER) config ------------------------------
# Source extraction patterns are DERIVED from the `formula` map in
# verify_config.json (`type`/`depth` -> component count), not hand-listed.
# See the `formula:` field doc on the dataclass below for the map shape.


@dataclass
class GroupConfig:
    """One numbering group: a set of entry labels sharing ONE merged counter.

    Replaces the old `separate_types` (SEP_COMBINED/SEP_PER_TYPE) switch.  Items
    whose label matches `name` share a counter; different groups NEVER merge; an
    item whose label matches no group falls into the `uncat` fallback group.
    """
    type: int = ORDINAL_THREE_LEVEL          # ORDINAL_* style code (1..9)
    # 🔴 NOT a config-load default: `BookConfig.from_dict` REQUIRES every
    # non-zero-type ordinal group in verify_config.json to declare an explicit,
    # NON-EMPTY `name` (label set; a generic catch-all must be written as
    # ["uncat"] rather than omitted).  Missing => ConfigError / exit 2 (no-default
    # rule).  This dataclass default only covers internal / programmatic
    # construction (the type-0 absent-ordinal fallback and direct GroupConfig(...)).
    name: List[str] = field(default_factory=lambda: ["uncat"])  # label categories
    # 1=book / 2=chapter / 3=section.
    # 🔴 NOT a config-load default: `BookConfig.from_dict` REQUIRES every
    # non-zero-type ordinal group in verify_config.json to declare `scope`
    # explicitly (missing => ConfigError / exit 2, no-default rule).  This
    # dataclass default only covers internal / programmatic construction
    # (the type-0 absent-ordinal fallback and direct GroupConfig(...) calls),
    # where scope is either unused (type 0) or supplied by trusted code.
    scope: int = SCOPE_CHAPTER

    @property
    def is_uncat(self) -> bool:
        return "uncat" in self.name

    @property
    def depth(self) -> int:
        """Numeric components of an item key (e.g. ``1.1-2`` -> 3).

        DERIVED from `type` via the canonical `ORDINAL_DEPTH` map — `depth`
        is NOT an independent config field.  `type` already encodes BOTH the
        numbering depth AND the structural style, so a separate `depth` field
        only invites the two to drift out of sync.  Treat `depth` as a read-only
        projection of `type`; it is never serialized and is ignored on load."""
        return ordinal_depth(self.type)

    def group_prefix_len(self) -> int:
        """Number of leading numeric components that form the counter's
        reset-prefix (e.g. chapter for scope=chapter).  Mirrors the old
        BookConfig.group_prefix_len() but computed per-group."""
        sp = {SCOPE_BOOK: 0, SCOPE_CHAPTER: 1, SCOPE_SECTION: 2}.get(self.scope, 1)
        return min(sp, max(0, self.depth - 1))


# --- label canonicalization (shared by config + key_parse) ---------------
# Maps a raw label (CN or EN, any case) to a canonical Chinese label so that
# `group_for_label` can match group `name` entries against item labels across
# languages.  This is the SINGLE SOURCE OF TRUTH — key_parse imports it from
# here (lib/ stays import-clean; key_parse depends on lib, never the reverse).
_LABEL_CANON = {
    'Definition': '定义', '定理': '定理', '定义': '定义',
    'Theorem': '定理',
    'Lemma': '引理', '引理': '引理',
    'Corollary': '推论', '推论': '推论',
    'Proposition': '命题', '命题': '命题',
    'Example': '例', '例': '例', '示例': '例',
    'Remark': '评注', '评注': '评注', '注释': '评注', '注': '评注', '注记': '评注',
    'Commentary': '评注',
    'Axiom': '公理', '公理': '公理',
    'Assertion': '断言', '断言': '断言',
    'Conjecture': '猜想', '猜想': '猜想',
    # 结论/Conclusion：郑大钟《线性系统理论》以「结论N.M」作全书主定理族（独立
    # 章内计数器）。此前 _LABEL_CANON 无此项 → _type_of('结论') 落 uncat、且抽取器
    # 词表也不认（见 extract_items 的 config 并入修复）。登记为正式类型 conclusion。
    'Conclusion': '结论', '结论': '结论',
    'Condition': '条件', '条件': '条件',
    'Assumption': '假设', '假设': '假设', '假定': '假设',
    'Algorithm': '算法', '算法': '算法',
    'Property': '性质', '性质': '性质',
    'Construction': '构造', '构造': '构造',
    'Application': 'Application', 'Variation': 'Variation', 'Porism': 'Porism',
    # exercise-family labels canonize to 练习; Example canonizes to 例
    # (例子 ≠ 练习). A book that checks examples uses a group named
    # ["Example"] (canon -> 例); a book that checks exercises uses
    # ["练习","习题"] (canon -> 练习). The two are distinct on purpose.
    'Exercise': '练习', '习题': '练习', '练习题': '练习', '练习题目': '练习',
    # 🔴 常庚哲《数学分析》2026-09-24 实测：节末习题头印作裸 `**练习题13.1**`，
    # 本表只收 `练习/习题` 未收「练习题」→ _canon_label('练习题') 原样返回 →
    # group_for_label 落 uncat →（本书无 uncat 组）回退 ordinal[0]=Example 组，
    # 于是每节一个「练习题 N.M」被误记成 Example 条目号 N，污染例计数器 →
    # B 层跨全书假「缺号」BLOCKING。补「练习题→练习」纯增键，零回归。
    # 🔴 Problem 正名为「问题」，不是练习（Lee 2e 实测 + 用户 2026-09-12 拍板）：
    # 章末 Problems 是发展性结果、会被正文证明引用（如 ch21 引 Problem 20-11），
    # 与节内即时练习（Exercise/练习）是两类东西。key_parse 的条目识别正则
    # 早已 `问题|Problem` 配对收录，本表此前漏配导致 _canon_label('Problem')
    # 原样返回 'Problem'——身份与词表脱节。管线通道（type=exercise）与语义
    # 身份（问题）是两层：通道决定处理规则，标签承载「它是什么」。
    'Problem': '问题', '问题': '问题',
    # CN 直录 + uncat：值为恒等，仅为 LABEL_TO_TYPE 派生表补齐键
    # （canon 行为不变——原本即原样透传）。
    '练习': '练习', 'uncat': 'uncat',
}

# 🔴 `Exercise` 在此收录（原只出现在 APP_LABEL_KINDS 里）：它与 EN 书的练习类
# 条头同名，且不进 COMBINED 会让 md 侧的 type 1/2/3 完全解析不出 `**Exercise N**`
# / `**Exercise N.N**` 条头（真条目被报 truly missing）。复数 `Exercises` 由
# `_canon_label` 的 `-s` 回退自动归一到 `Exercise`。
EN_LABEL_KINDS = ['Definition', 'Theorem', 'Lemma', 'Corollary', 'Proposition',
                  'Example', 'Problem', 'Remark', 'Axiom', 'Assertion', 'Conjecture',
                  'Assumption', 'Condition', 'Algorithm', 'Commentary', 'Application',
                  'Variation', 'Porism', 'Exercise', 'Property', 'Conclusion']
# 🔴 `Property` 补入（Lasota《Chaos, Fractals and Noise》ch8 实测）：本节印面以
# `Property 1.–5.` 立目，md 双侧照印面写成 `**Property 1.**` / `**性质1.**`。
# `_LABEL_CANON` 与 TYPE_TO_LABEL_CN/EN 一直认 Property↔性质（契约侧 type='property'
# 正常出键 `性质1`），唯独本表漏收 → EN 版条头解析不出键，于是同一批印面条目在
# 中文版报 EXTRA-ENTRY（契约无槽位）、登记契约后又在英文版报 TRULY MISSING（md 键
# 看不见），两头都堵死。跨 50 书普查（`Property\s*\d` 全形态）净新增 49 处命中、
# 落在 6 书，逐条核过全是印面 Property 条目或其交叉引用（do Carmo §2-7 Property 1–3、
# Lasota §5.36 Property 1–2、Strogatz 索引理论 property n），无一处是标题/散文误配。


# --- 节点类型 ↔ 规范标签（类型词表单一来源） -------------------------------
# 此前 build_structure / check_structure_completeness / structure_io 各自手抄
# 一份 label↔type 表，漂移已三次实测（Algorithm CN/EN 不一致、公理→uncat、
# 断言→proposition 误并入命题）。现统一在本文件维护，消费方一律导入：
#
#   TYPE_TO_LABEL_CN  type -> 规范中文标签（节点语义身份；值域与 _LABEL_CANON 对齐）
#   TYPE_TO_LABEL_EN  type -> 代表性英文标签（合成 md / EN 书复合键用）
#   LABEL_TO_TYPE     派生表：凡 _LABEL_CANON 正名后落在上述 CN 标签上的标签，
#                     自动获得对应 type——新增标签只改 _LABEL_CANON，type 自动齐全。
# Table/Figure 是图表管线管辖的图表注记，不属内容类型词表（build_structure
# 按需本地扩展）。
TYPE_TO_LABEL_CN = {
    'definition': '定义', 'theorem': '定理', 'lemma': '引理',
    'corollary': '推论', 'proposition': '命题', 'example': '例',
    'remark': '评注', 'exercise': '练习', 'problem': '问题',
    'assertion': '断言', 'conjecture': '猜想', 'assumption': '假设',
    'algorithm': '算法', 'axiom': '公理', 'property': '性质',
    'conclusion': '结论',
    # 条件类编号环境（控制论文献常见 "Condition 5.1"，_LABEL_CANON 已把
    # Condition/条件 正名为「条件」）：不登记进本表会让契约侧 type='condition'
    # 节点经 TYPE_TO_LABEL.get 落到 'uncat'、被 B 层 extracted 排除 → 假 EXTRA。
    'condition': '条件',
    'uncat': 'uncat',
}
TYPE_TO_LABEL_EN = {
    'definition': 'Definition', 'theorem': 'Theorem', 'lemma': 'Lemma',
    'corollary': 'Corollary', 'proposition': 'Proposition', 'example': 'Example',
    'remark': 'Remark', 'exercise': 'Exercise', 'problem': 'Problem',
    'assertion': 'Assertion', 'conjecture': 'Conjecture', 'assumption': 'Assumption',
    'algorithm': 'Algorithm', 'axiom': 'Axiom', 'property': 'Property',
    'conclusion': 'Conclusion',
    'condition': 'Condition',
    'uncat': 'uncat',
}

_CN_TO_TYPE = {cn: t for t, cn in TYPE_TO_LABEL_CN.items()}
LABEL_TO_TYPE = {}
for _lbl, _cn in _LABEL_CANON.items():
    _t = _CN_TO_TYPE.get(_cn)
    if _t is not None:
        LABEL_TO_TYPE.setdefault(_lbl, _t)
# 大小写不敏感视图：OCR 标签大小写随印刷/识别波动（"ASSERTION"/"proposition"），
# 查 type 一律走本表（与 build_structure._LABEL_TO_TYPE_LC 同口径）。
LABEL_TO_TYPE_LC = {k.lower(): v for k, v in LABEL_TO_TYPE.items()}


def _canon_label(lbl):
    """Canonicalize a raw item label (CN/EN, any case) to a stable Chinese label."""
    if not lbl:
        return lbl
    if lbl in _LABEL_CANON:
        return _LABEL_CANON[lbl]
    low = lbl.lower()
    if low in ('cor.', 'def.'):
        low = {'cor.': 'corollary', 'def.': 'definition'}[low]
    if low.endswith('s') and len(low) > 1 and low[:-1] in (k.lower() for k in EN_LABEL_KINDS):
        low = low[:-1]
    for k in EN_LABEL_KINDS:
        if k.lower() == low:
            return _LABEL_CANON.get(k, lbl)
    return lbl


# 🔴 `ordinal_depth` 只此一处（模块顶部 `from lib.numbering import ...` 的
# re-export）。旧版在此又定义了一个同名包装函数，虽行为等价却覆盖了 re-export、
# 违背「唯一真源在 lib.numbering」的约定，且 monkeypatch 时会分叉（ruff F811）。


def _load_ignore_file(path: str) -> List[str]:
    """Read a JSON list/dict of confirmed-noise keys; return a list.

    Mirrors the legacy `verify.script.ignore_files.load_ignore` semantics but is
    self-contained (no dependency on the verify package) so ConfigLoader can
    live in lib/.  Missing/broken file -> [].
    """
    if not path or not os.path.exists(path):
        return []
    try:
        # utf-8-sig: tolerate a UTF-8 BOM (PowerShell-written sidecars carry
        # one; with plain utf-8 json.load raises and the WHOLE file was
        # silently dropped — Ross ignore_fig_ch3.json 实测 2026-10-01).
        with open(path, 'r', encoding='utf-8-sig') as f:
            data = json.load(f)
    except Exception:
        return []
    if isinstance(data, list):
        return [str(x) for x in data]
    if isinstance(data, dict):
        # Accept either {"keys": [...]} or a bare dict of key->reason.
        if 'keys' in data and isinstance(data['keys'], list):
            return [str(x) for x in data['keys']]
        return [str(k) for k in data.keys()]
    return []


@dataclass
class ChapterInfo:
    ch: Union[int, str] = 0
    start: int = 0
    end: int = 0
    name: str = ''
    name_en: str = ''
    name_cn: str = ''
    # 🔴 显式 kind（KIND_CHAPTER/APPENDIX/SUPPLEMENT）。
    # 旧书 chapter_map 无此字段时由 _load_chapter_map 按字母/命名字形回退。
    #
    # 🔴 kind 是**语义**、num 是**印刷序标**，二者不可互推（Shafarevich《Basic
    # Algebraic Geometry 1》实测）：该书的附录印成正文章号「5 Algebraic
    # Appendix」——chapter_map 无 `kind` 字段时，旧实现硬编码 `kind=1`，于是
    # `config_for_chapter(5)` 把**正文**配置（两段号 type 2）喂给附录章，而
    # `appendix` 子配置（字母章位 type 14 = `Proposition A.1`）永不生效 →
    # 附录 items=0，20 条 Proposition/Corollary 整批从契约消失，且契约文件名、
    # `chapter_label` 侧车命名（走 `prime_chapter_kinds` 的**章名**判据）仍
    # 正确叫 appendix5 —— 两条 kind 来源相互矛盾、下游毫无察觉。
    # 现统一走 chapter_map 的 kind SSOT `normalize_kind`（显式 kind > 章名
    # Appendix/附录·Supplement/补篇 > 形态回退），与 `_canon_record` /
    # `prime_chapter_kinds` 同源。显式写了 `kind` 的书行为零变化。
    kind: int = 1

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> 'ChapterInfo':
        raw_ch = d.get('ch', d.get('num', d.get('chapter', 0)) or 0)
        try:
            ch: Union[int, str] = int(raw_ch)
        except (TypeError, ValueError):
            # 字母章号（附录 A/B… / 补篇 S）：保留字符串，与 build_structure 的既有兼容一致
            ch = str(raw_ch).strip() or 0
        name = str(d.get('name', '') or '')
        name_en = str(d.get('name_en', '') or '')
        name_cn = str(d.get('name_cn', '') or '')
        return cls(
            ch=ch,
            start=int(d.get('start', d.get('start_page', d.get('pdf_start', 0)) or 0)),
            end=int(d.get('end', d.get('end_page', d.get('pdf_end', 0)) or 0)),
            name=name,
            name_en=name_en,
            name_cn=name_cn,
            kind=normalize_kind(d.get('kind'), ch, name, name_en, name_cn),
        )


@dataclass
class BookConfig:
    """Per-book verify configuration — the single source of truth.

    Replaces the old `ManagerConfig` + `BNumberingConfig`.  All fields are
    plain data; the only IO happens inside `ConfigLoader`.

    Schema:
      * `ordinal` (List[GroupConfig]) — the ONE grouping selector.  Each group
        encodes a numbering style (`type`), the label categories it covers
        (`name`), the key depth (`depth`) and the counter reset scope (`scope`).
        This replaces the old single integer + `separate_types` switch.  See
        GroupConfig and config/config_schema.md §配置字段说明.
      * `language` (cn/en) is an orthogonal axis, defaulted from `ordinal`.
      * `ignore` is ONE unified list merging the old `known_gaps` +
        `ignore_keys` + `ignore_fig` semantics.
      * `manual` is a path to the extraction-override JSON (kept separate from
        the flat `ignore` set).
      * `disable` is GONE — every layer always runs; suppression is via
        `ignore` + the warning gate.
    """
    ordinal: List[GroupConfig] = field(default_factory=lambda: [GroupConfig()])
    language: str = 'cn'
    strict: bool = True
    # Whether the FIRST numeric component of a two/three-level EN item key is the
    # CHAPTER (True, the ORDINAL_EN / ORDINAL_EN3 default: "Theorem 6.1" = ch6
    # item1) or the SECTION (False, section-scoped books where the chapter is
    # implicit and "Theorem 3.1" = §3 item1).  When False, _extract_items /
    # scan_raw_items do NOT discard items whose first number != chapter, because
    # that first number is a valid section of the current chapter, not a
    # cross-chapter reference.  The B-layer already groups two-level items by
    # their section prefix, so it stays correct either way.
    chapter_first: bool = True
    # Section-scoped EN extraction flag: when True, the extractor ALSO captures
    # NUMBER-FIRST headings ("26.4 Lemma", "24.2 Corollary") and numbered
    # graphics ("Table 1.20", "Figure 3.6") as items — needed only for
    # section-based books whose source prints these (e.g. Fraleigh).  Normal
    # chapter-first EN books keep their exact prior behavior (False).
    section_scoped: bool = False
    # CHAPTER-SCOPED item counters (edited volumes like Springer's "Koopman
    # Operator": "Theorem 2.6" = the 6th theorem of CHAPTER 2, NOT an item of
    # §2.6 — each label counts through the whole chapter).  When True,
    # build_structure derives an item's section ONLY from its page (nearest
    # preceding section heading) and never from its number: number→section
    # binding would misplace items onto number-coincidence sections (e.g.
    # Example 2.6 printed on p71 lands in "§2.6 Conclusion" and breaks B-layer
    # ordering).  Default False — books whose item number's second component
    # IS the section number keep the number-derived placement.
    chapter_scoped_items: bool = False
    # EXERCISE-ONLY chapter-scoped placement (Modern Robotics 体例): 条目仍按号
    # 派生归节（chapter_scoped_items=False），但**习题是章级计数器**——Exercise
    # 2.1–2.N 全属章末「N.M Exercises」编号小节，号首段是章号而非节号。置 True 时
    # build_structure 仅对**习题**走「页码就近归节」（落到 Exercises 节），不污染
    # 条目放置；与 chapter_scoped_items 取 OR（edited volumes 设了后者也自动覆盖
    # 习题）。默认 False —— 其余书零影响。
    exercise_chapter_scoped: bool = False
    # HYBRID numbering (Lynch & Park《Modern Robotics》): THREE-LEVEL sections
    # (section heads print as ``C.S`` e.g. "2.1"…"2.8", so primary_type must be 3
    # so scan_skeleton uses SEC_3 to detect in-chapter sections) + TWO-LEVEL
    # LABELED items (definitions/examples print as label-prefixed two-segment
    # "Definition 2.1" / "Example 2.3", a single chapter-wide counter, NOT
    # "C.S.N" three-segment). When True, despite primary_type==3 (section
    # detection stays three-level), item extraction routes to extract_items_en
    # (label-first two-segment) instead of extract_items_en3 (three-segment),
    # otherwise en3 misses all two-segment labeled items (items=0). Default False
    # —— every other book is completely unaffected.
    two_level_items: bool = False
    # Gelfand-Manin《Methods of Homological Algebra》体例（config_setting 规则5
    # 增量扩展）：条目是「节内共享一条计数器的裸整数头、数字在前」——"3. Theorem"
    # / "5. Definition." / 描述子块 "1. Main Definitions" 同占一条 N.M 序列的槽位，
    # 交叉引用写作 Chapter.Section.N（如 Theorem III.1.3）。节头 "§N. Title" 每章
    # 内重排且 § 常被 OCR 成 $/S/8 或丢失，与节内 descriptive 子块同形，通用
    # scan_skeleton 完全失明（实测整章塌成 1 个 description 节点）。置 True 时
    # build_structure 改走专用抽取器 extract_items_gm（按印刷 TOC 节锚 + 本节内
    # 单调计数器），产出标准三级键 "C.S-N"，下游 B/D/Q/key_parse/backfill 全兼容。
    # 默认 False —— 其余书零影响。
    gm_bare_numbered: bool = False
    # Exercises/Problems SHARE the chapter's single item counter with theorems,
    # lemmas and examples (Lee《Intro to Smooth Manifolds》: Theorem 1.2,
    # Example 1.3 and Exercise 1.6 are consecutive slots of ONE 1..N sequence).
    # The B-layer otherwise forces exercises into a separate numbering window
    # (`:ex:`, added for Katok where exercises renumber per section), which for
    # such a book reports every theorem/example number as a MISSING exercise —
    # hundreds of structural false BLOCKINGs.  When True the exercise window is
    # NOT split off and exercises are checked against the shared item sequence.
    # Default False — books with per-section exercise numbering (Katok) and
    # books with a truly separate Problem counter are unaffected.
    exercise_shared_numbering: bool = False
    # Chapter-LOCAL section numbering (e.g. Karlin: sections are ``§1, §2, §3``
    # that RESET every chapter, NOT global ``§C.S``).  The whole structure /
    # verify tooling assumes globally-prefixed ``§C.S`` section numbers, so a
    # chapter-local ``§N`` header is invisible to both build_structure's
    # scan_skeleton and the D-layer source rescan — producing a vacuous
    # section-continuity PASS.  When True, scan_skeleton accepts a bare
    # single-number heading (``1. Review of…`` / ``2: Two Simple…``) and
    # normalizes it to ``C.N``; the D-layer likewise normalizes md ``§N`` and
    # source ``N.`` to ``C.N`` before comparing.  Default False — only books
    # that genuinely use chapter-local sections opt in; ``§C.S`` books are
    # completely unaffected.
    chapter_local_sections: bool = False
    # 🔴 CHAPTER-LOCAL THREE-TIER OCR route (丘维声《解析几何（第三版）》2026-09-26
    # 实测): 节 `§N` 每章重起（OCR 成 `8N`/`SN`/裸 `N`），小节印 `N.M`（两分量
    # 均章内），习题印 `章.节`。与 `chapter_local_sections` 正交——后者从**已写出
    # 的 md** 取节权威清单，在 write-source 之前的 structure 步必然拿到空 md →
    # sections=0、习题落章级桶、锚点倒退（本模式的立项根因）。When True:
    #   * scan_skeleton 自己检测 §N 节头（复用 SEC_GLOBAL_GLUE 形态但去掉 y 下限
    #     ——节起于新页顶时节头就在页眉带；标题剥粘连页码 +「当前节 +1」单调闩锁 +
    #     不含章名，杀页眉/页码行/公式行误报），并以「A == 当前节」闩锁 + 上限跑
    #     通用两段检测器（`ch=None`：两分量都章内，`= ch` 守卫会拒掉真 `4.2`）；
    #   * 放行「标题内含 `，+汉字`」的真中文节题（通用检测器的 CJK 粘连句读守卫
    #     把 `4.2向量的外积的几何意义，平面的定向` 当散文碎片，整节漏检）；
    #   * 🔴 英文书（language=="en"，Shafarevich《Basic Algebraic Geometry 1》
    #     2026-09-28 实测）另走 EN 通道 `_cln_en_title_ok`：节头印裸 `N Title`
    #     （每章从 1 重起，且常位于新页页眉带——y 下限会整节漏掉），判据 =
    #     Title-Case 名词短语（虚词白名单）+ 禁数字/句点/运算符 + 标题≠章名 +
    #     「首现=1、此后 cur+1」序列闩锁；中文 GLUE 通道的 ≥2 汉字守卫对英文
    #     书恒 False → 不开本通道时全书 sections=0（本增量的立项根因）；
    #   * build_structure 把习题 `A.B` 挂到节 `B`（习题号=章.节，页就近会把
    #     习题6.2 挂到页 230 的小节3.1 而非页 222 的节2）。
    # Default False — every other book is completely unaffected.
    chapter_local_numbering: bool = False
    # BOOK-GLOBAL single-number section numbering (Arnold《数学方法》: sections
    # print ``§12．变分法`` and the number runs GLOBALLY across the book,
    # §1..§52 spanning all chapters — the leading number is NOT the chapter).
    # Orthogonal to `chapter_local_sections` (which resets per chapter); both
    # describe a depth-1 level BELOW the chapter level in `section_types`
    # (e.g. [1, 1] / [1, 1, 5]).  When True:
    #   * the D-layer general path drops its `c[0] == ch` prefix requirement
    #     (a global §12 found on ch3's pages IS ch3's section) and instead
    #     intersects detected tokens with the structure contract's section keys
    #     for that chapter, so OCR noise / cross-chapter references can never
    #     fabricate phantom tail sections ("Ch2 §2." FP class);
    #   * bare-letter sub-block heads ("A. 变分", parent = position under the
    #     nearest preceding §N) become verifiable as role-5 subsections.
    # Default False — standard §C.S books are completely unaffected.
    sections_global: bool = False
    # NUMERIC local subsections inside each global § (Arnold《Ordinary
    # Differential Equations》: inside every `§ N. Title` the book prints a run
    # of BARE single-number subsection heads `1. Title`, `2. Title`, … that
    # RESTART at 1 for each §).  This is the numeric cousin of the bare-letter
    # sub-block (role 5) — a one-component ordinal nesting under the `## §N`
    # level, which the `>=2 dotted components` detector cannot see.  When True:
    #   * scan_skeleton (local_num_sec) detects them with a per-§ +1 continuity
    #     latch (decisive disambiguator vs footnotes / running heads / lists);
    #   * build_structure emits them as REAL level-2 section nodes rendered
    #     `### {local}. {title}` (bare local number, no § glyph, no parent
    #     projection).  Item KEYS / formula §-window scoping are unchanged, so
    #     the validated ncomp==1 Q-layer fix does not regress.
    # Default False — every other book is completely unaffected.
    numeric_local_sections: bool = False
    # LETTER-CODED SECTIONS (Axler《Measure, Integration & Real Analysis》体例,
    # config_setting 规则5 增量扩展): 小节印 `2A Outer Measure on R` / `2B …`
    # （章号 + 单字母后缀、无分隔符），与条目的 `章.号`（`2.1`、`2.2`）体例
    # 完全不同。标准 scan_skeleton 的 SEC 检测只认数字 `N.M` 小节，会**把
    # `2.1` 结果误判成小节**、又**完全漏检 `2A` 字母小节**。置 True 时：
    #   * scan_skeleton 新增 `N+A` 字母小节检测（`^(\d{1,2})([A-Z])\s+…`），
    #     并把数字 `N.M` 小节抑制（结果 `2.1` 不再被当小节，留给条目抽取器）；
    #   * `2A` 字母小节正常建节节点，`2.1`…`2.N` 结果归入其下。
    # 默认 False —— 其余书零影响。
    letter_sections: bool = False
    # BARE-RESULT EXTRACTION (同上 Axler 体例): 结果以 `章.号` 连续编号
    # （2.1、2.2、…、2.59），且**大多无标签词**（"2.17 nontrivial intervals
    # are uncountable" / "2.18 nonadditivity of outer measure"），仅少量带
    # Definition/Example 标签。标准 extract_items_en 只抽带标签词的结果，
    # 会整段漏抽无标签结果。置 True 时 extract_items_en 额外抽取 `N.M Title`
    # 裸号结果（无标签 → type `uncat`），并与带标签结果去重。
    # 默认 False —— 其余书零影响。
    bare_results: bool = False
    # END-OF-CHAPTER exercise-block headings (Ross《A First Course in
    # Probability》体例: "Problems" / "Theoretical Exercises" / "Self-Test
    # Problems and Exercises").  When declared (non-empty), scan_skeleton treats
    # an anchored heading line matching any of these as the START of the
    # chapter-end exercise region: everything from there to the end of the
    # chapter is exercises — SEC/ITEM detection is latched OFF (STICKY: unlike
    # do Carmo per-section blocks, a Ross chapter never returns to prose), and
    # numeric exercise lines ("3.11. Two cards...") are captured as EXER rows.
    # This kills the FP class where exercise lines "C.N <long sentence>" are
    # mistaken for genuine section headers by the universal detector (Ross ch3:
    # 94 pseudo-sections).  Default [] — books without such blocks are untouched.
    exercise_region_headings: List[str] = field(default_factory=list)
    ignore: List[str] = field(default_factory=list)
    manual: Optional[str] = None
    # --- nested section hierarchy (D-layer, orthogonal to grouping) ----------
    # `section_types`: role code per level (e.g. [1, 2, 3] = chapter/section/
    #   subsection).  The depth of each role is FIXED by its segmentation and is
    #   resolved via the SECTION_TYPE_DEPTH map — it is NOT stored as a parallel
    #   `section_depths` field (that would only drift out of sync, and would
    #   wrongly equate `depth == role_code`).  Defaults to []; `from_dict`
    #   populates it from verify_config.json or, when absent, from
    #   ORDINAL_SECTION_TYPES (back-compat).  Read the per-level depths via the
    #   derived `section_depths` property (never assign it).
    section_types: List[int] = field(default_factory=list)

    # --- formula sequence-label audit (Q-LAYER) ----------------------------
    # Opt-in via a SINGLE `formula` map in verify_config.json (mirrors the
    # entry-ordinal `ordinal` groups — NOT flat fields). When `formula` is
    # None the whole Q-LAYER is a pure no-op (neutral `q_*` metadata, no
    # report, never contributes to FAIL), so the 16 legacy layers and already
    # finished books are completely untouched.  Map shape:
    #   {"type": 3, "scope": 2, "ignore": [], "letter_ch": false,
    #    "bare_number": true}
    #   type  : the token SHAPE code.  Digit-led books reuse an ORDINAL_* style
    #           code (1/2/3 = one/two/three components); for those the component
    #           count is DERIVED via the canonical ORDINAL_DEPTH map.  LETTER-
    #           led `(A.3)` and ROMAN-led `(II.5)` books instead use the
    #           FORMULA-ONLY codes 15 (letter two-level) / 16 (roman two-level),
    #           which live in their OWN namespace — deliberately NOT in
    #           ORDINAL_CODES / ORDINAL_DEPTH, so the entry-ordinal groups can
    #           never accept them.  Every consumer resolves the (lead, ncomp)
    #           shape through the SINGLE entry point `resolve_formula_type(type,
    #           letter_ch)` and must never re-derive `letter_ch` / depth locally.
    #           `depth` is never a separate field (it can not desync from type).
    #   scope : 1=book / 2=chapter / 3=section — number reset window; the
    #           cross-chapter guard (first component == current chapter) is
    #           ON iff scope == 2.  🔴 REQUIRED, NO DEFAULT: a formula map that
    #           declares `type` must carry an explicit scope in {1,2,3} or
    #           from_dict raises ConfigError (no silent chapter assumption).
    #           make_config.detect_formula DERIVES it from book evidence (alpha
    #           per-head reset via _series_scope; digit (C.N) leading-component
    #           reset via _two_component_scope) and OMITS it when the book shows
    #           too few distinct leading components to observe a reset, leaving
    #           the agent to settle it from the book.
    #   ignore: list of normalized formula numbers to SKIP in the 1:1
    #           comparison (neither flagged FABRICATED nor MISSING).
    #   letter_ch (default false): letter-chapter-led numbering `(A.3)` /
    #           `（B.12）` (Lee ISM appendices).  Patterns/norm accept a single
    #           leading capital letter; the bare variant is then never used
    #           (indistinguishable from `Fig. A.3` / section headings).
    #           make_config.detect_formula sets this automatically for ranges
    #           where the letter-led form dominates.  Multi-character ROMAN
    #           heads (`(II.5)`) are SUPPORTED via the formula-only `type=16`
    #           (lead='roman'); single-character Roman heads (I/V/X/L/C/D/M) are
    #           indistinguishable from letters and stay letter-led.
    #   bare_number : 🔴 REQUIRED, NO DEFAULT — when the formula map declares
    #           `type` it must ALSO carry an explicit boolean `bare_number`.
    #           When true, the Q layer ADDITIONALLY collects the bare `N.M`
    #           source variant (any numeric token in prose); when false it is
    #           dropped (books full of numbered cross-references, e.g. Lee, or
    #           bracket-only printed numbering, e.g. Apostol -> phantom MISSING).
    #           Enforced at `require_complete` per-segment, NOT `from_dict` —
    #           from_dict stays tolerant so programmatic/test formula maps that
    #           omit it still construct.  `make_config` DERIVES the value from
    #           book evidence via `detect_bare_number` (compares bare vs
    #           bracketed/labeled formula-tag slots across the page text): it
    #           writes an explicit true/false when the evidence is clear, and
    #           LEAVES THE FIELD ABSENT when indeterminate so `require_complete`
    #           blocks and the agent settles it from the book — never a silent
    #           default.  For inert shapes (single-level / alpha-led) where the
    #           bare variant is never emitted it returns a reviewed True.  An
    #           operator's registered value is re-attached first via
    #           `_load_old_formula`.  Absence detection keys on the raw dict
    #           membership, so an explicit `false` passes just like `true`.
    formula: Optional[dict] = None
    # 🔴 Bookkeeping ONLY (carries NO config semantics): the set of top-level
    # keys the source dict actually declared when this BookConfig was built via
    # `from_dict`.  `require_complete` uses it to enforce that the MAIN config
    # explicitly declares `REQUIRED_MAIN_FIELDS` (no-default rule: strict /
    # chapter_first / section_scoped / language) — it must distinguish "field
    # absent" from "field present but equal to the historic default", which the
    # resolved boolean/string values alone cannot express.  `compare=False`/
    # `repr=False` so it never affects equality, hashing or printing, and no
    # value-consumer reads it; a directly-constructed `BookConfig(...)` simply
    # leaves it empty.
    declared_fields: frozenset = field(default_factory=frozenset,
                                       repr=False, compare=False)

    # 🔴 Figure labels/depth now live in `ordinal` (the Figure group's `type`
    # encodes the component count = `depth` = former `figure.components`).  No
    # separate `figure` block.  figure_io derives labels/components from that
    # group; see lib/figure_io.py.  (A book with no figures simply has no
    # Figure group in `ordinal`.)

    # --- grouping helpers (config-side, so every consumer is consistent) ---
    @property
    def primary_group(self) -> 'GroupConfig':
        """First non-uncat, figure-excluded group; falls back to [0].

        🔴 figure-only 组（Fig/Figure/图）是图像管线关注点，**永不**充当正文
        primary：Vakil 体例书正文计数器以 `uncat` 兜底组声明，若不排除 Figure
        组，primary_type 会被劫持成图注体例码，抽取器分派整书错路
        （Rising Sea 实测 items=0）。
        """
        for g in self.ordinal:
            if not g.is_uncat and not is_fig_group(g):
                return g
        return self.ordinal[0]

    @property
    def primary_type(self) -> int:
        return self.primary_group.type

    @property
    def default_depth(self) -> int:
        return max(g.depth for g in self.ordinal)

    def uncat_group(self) -> 'GroupConfig':
        return next((g for g in self.ordinal if g.is_uncat), self.ordinal[0])

    def has_style(self, *codes: int) -> bool:
        return any(g.type in codes for g in self.ordinal)

    def group_for_label(self, label: str) -> 'GroupConfig':
        """Return the group whose `name` matches `label` (CN/EN, any case).

        Uses `_canon_label` so bilingual labels align (定理↔Theorem,
        练习↔Exercise).  Unknown labels fall back to the uncat group."""
        if not label:
            return self.uncat_group()
        canon = _canon_label(label)
        for g in self.ordinal:
            if g.is_uncat:
                continue
            for nm in g.name:
                if _canon_label(nm) == canon:
                    return g
        return self.uncat_group()

    @property
    def structure(self) -> Optional[str]:
        # Driven by the primary group's style code (common books -> None).
        return ORDINAL_STRUCTURE.get(self.primary_type)

    @property
    def family(self) -> str:
        return self.structure or ('en' if self.language == 'en' else 'cn')

    # figure_labels removed: figure prefixes are now derived from the `ordinal`
    # Figure group via lib.figure_io.load_fig_labels (no BookConfig field needed).

    # --- nested section-hierarchy helpers (D-layer) --------------------------
    # NOTE: `max_level` / `section_depth` / `section_role` are ORTHOGONAL to the
    # existing `depth` property. `depth` counts the numeric components of an
    # *item* key (e.g. N.S-N -> depth 3, the ITEM numbering depth). `max_level`
    # counts how many SECTION-hierarchy levels (chapter / section / subsection /
    # sub-subsection) the D-layer verifies. The two are independent axes and must
    # not be conflated.
    @property
    def max_level(self) -> int:
        """Number of verified section-hierarchy levels (>= 1)."""
        return len(self.section_depths)

    def section_depth(self, level: int) -> int:
        """Numeric component count for hierarchy level `level` (1-based).

        Resolved via the SECTION_TYPE_DEPTH map from the role *code* at that
        level.  Depth is NOT inferred from the code number -- an unregistered
        role raises ConfigError so a future non-positional role cannot silently
        inherit `depth == code`.
        """
        code = self.section_types[level - 1]
        if code not in SECTION_TYPE_DEPTH:
            raise ConfigError(
                f"[CONFIG] section_types 含未登记 role {code}；"
                f"请在 SECTION_TYPE_DEPTH 中登记其分段深度。")
        return SECTION_TYPE_DEPTH[code]

    def section_role(self, level: int) -> int:
        """Role code (SECTION_ROLE_*) for hierarchy level `level` (1-based)."""
        return self.section_types[level - 1]

    @property
    def sections_unnumbered(self) -> bool:
        """True iff any declared section level is the UNNUMBERED role (0).

        Drives the P-layer missing-section gate: when True, `## § <title>`
        headings (no number) are matched by POSITION against the structure
        contract, so a book whose original subsections carry no ordinal is
        never forced to fabricate `## §N`. Mirrors the `type 0 / depth 0`
        section convention — see SECTION_ROLE_UNNUMBERED / SECTION_TYPE_DEPTH."""
        return SECTION_ROLE_UNNUMBERED in self.section_types


    @property
    def section_depths(self) -> List[int]:
        """Resolved nesting-depth per level — DERIVED from `section_types`
        via SECTION_TYPE_DEPTH. Depth is NOT stored independently, so it can
        never desync from the authoritative role codes. Consumers that read
        `cfg.section_depths` (D-layer, structure builder, skeleton scanner)
        get a freshly-derived list every time."""
        return [self.section_depth(i + 1) for i in range(len(self.section_types))]

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'BookConfig':
        if not isinstance(data, dict):
            data = {}

        # --- ordinal: MUST be a GroupConfig ARRAY (old int/str/levels REJECTED) ---
        raw = data.get('ordinal')
        if isinstance(raw, int):
            raise ConfigError(
                "[CONFIG] verify_config.json 仍使用旧版整型 ordinal，已废弃。"
                "请重新运行：python config/verify_config/make_config.py --force <book>/_extract"
                " 生成数组形式（见 config/config_schema.md §配置字段说明）。")
        if isinstance(raw, str):
            raise ConfigError(
                "[CONFIG] ordinal 必须是 GroupConfig 数组，字符串格式已废弃。")
        if not isinstance(raw, list) or not raw:
            # No ordinal / empty array -> a single UNNUMBERED uncat group.
            # NOTE: deliberately type 0 (unnumbered), NOT the legacy default
            # type 3 — per the "no default type" rule, an absent ordinal must
            # not be silently upgraded to a fabricated three-level scheme.
            # require_complete() still decides whether to hard-fail.
            groups = [GroupConfig(type=0)]
        else:
            groups = []
            for i, g in enumerate(raw):
                if not isinstance(g, dict):
                    raise ConfigError(f"[CONFIG] ordinal[{i}] 必须是对象（GroupConfig）")
                # 🔴 no-default / must-match：组的 `type`（编号体例归属）必须**显式
                # 声明**，绝不默认成 ORDINAL_THREE_LEVEL(3)——凭空补一个三级方案会把
                # 一本书悄悄按错误的体例解析，属伪造体例（与「absent ordinal ⇒ type 0」
                # 同一原则）。匹配不上就报错，交人工定夺。
                if g.get('type') is None:
                    raise ConfigError(
                        f"[CONFIG] ordinal[{i}] 未声明 `type`（编号体例匹配不成功）。"
                        f"必须显式给出，取值应为 "
                        f"{'/'.join(map(str, sorted(ORDINAL_CODES)))}；本字段**无默认值**"
                        f"（no-default / must-match 规则）。"
                        f' 例：{{"type": 3, "name": ["uncat"], "scope": 2}}')
                try:
                    t = _integer_code(g['type'])
                except (TypeError, ValueError) as exc:
                    raise ConfigError(
                        f"[CONFIG] ordinal[{i}].type={g.get('type')!r} 不是合法整数"
                        f"（编号体例匹配不成功）。") from exc
                if t not in ORDINAL_CODES:
                    raise ConfigError(
                        f"[CONFIG] ordinal[{i}].type={t} 非法（合法码 "
                        f"{'/'.join(map(str, sorted(ORDINAL_CODES)))}）。若这是已弃用的"
                        f"旧码 4/9/10/11，请改写为就近规范码（4→2、9/10→3、11→1）"
                        f"或重跑 make_config.py --force 重新生成。")
                # 🔴 no-default / must-match：组的 `name`（本计数器要匹配的条目标签
                # 集合）与 `type`/`scope` 同则——声明了**真实编号体例**（type != 0）的组
                # 必须**显式**给出**非空**字符串数组，绝不静默补成 `["uncat"]`。省略 name
                # 会被悄悄当成通用兜底桶，等于伪造「本组不匹配任何具名标签」这一体例事实
                # （与 formula.scope / ordinal.type / ordinal.scope 同一 no-default 原则）。
                # 允许显式写通用桶 `["uncat"]`（这是作者的真实决策，非缺省）——但必须写出来。
                # 例外：type 0（UNNUMBERED）组 name 无语义，允许省略，占位 ["uncat"] 即可
                # （与 scope 对 type 0 的豁免对称；ordinal 整体缺省派生的兜底组也走此路）。
                if 'name' in g:
                    nm = g['name']
                    if (not isinstance(nm, list) or not nm
                            or not all(isinstance(x, str) for x in nm)):
                        raise ConfigError(
                            f"[CONFIG] ordinal[{i}].name={nm!r} 必须是**非空**字符串数组"
                            f"（本组要匹配的条目标签集合，如 [\"定理\",\"引理\"]；通用兜底"
                            f"桶须显式写 [\"uncat\"]）。")
                elif t == 0:
                    nm = ["uncat"]  # 无编号组 name 无语义，占位即可
                else:
                    raise ConfigError(
                        f"[CONFIG] ordinal[{i}] 声明了 type={t} 但缺 `name`（条目标签集合）。"
                        f"本字段**无默认值**（no-default 规则）：必须显式给出本书该计数器要"
                        f"匹配的标签列表，或通用兜底桶 [\"uncat\"]，绝不静默补 [\"uncat\"]。"
                        f' 例：{{"type": {t}, "name": ["uncat"], "scope": {SCOPE_CHAPTER}}}')
                # `depth` is a DERIVED projection of `type` (GroupConfig.depth);
                # it is intentionally NOT read from the config, so a stale or
                # overridden `depth` can never desync from the authoritative type.
                # 🔴 no-default / must-match：声明了**真实编号体例**（type != 0）的组
                # 必须显式给出 `scope`（编号重置窗口：1=book/2=chapter/3=section），绝不
                # 默认成 SCOPE_CHAPTER——把一本书的重置窗口悄悄设错会造成跨章/跨节计数串号
                # （与 formula.scope、ordinal.type 同一 no-default 原则）。判不清一律报错，
                # 交人工/agent 依书实际编号体例定夺。
                # 例外：type 0（UNNUMBERED，无编号）组的 scope 无语义（永不参与重置），
                # 允许省略，给一个不会被读到的占位值即可。
                if 'scope' in g:
                    try:
                        sc = _integer_code(g['scope'])
                    except (TypeError, ValueError) as exc:
                        raise ConfigError(
                            f"[CONFIG] ordinal[{i}].scope={g['scope']!r} 不是合法整数"
                            f"（应 1=book/2=chapter/3=section）。") from exc
                    if sc not in (SCOPE_BOOK, SCOPE_CHAPTER, SCOPE_SECTION):
                        raise ConfigError(
                            f"[CONFIG] ordinal[{i}].scope={sc} 非法（应 "
                            f"{SCOPE_BOOK}=book/{SCOPE_CHAPTER}=chapter/"
                            f"{SCOPE_SECTION}=section）。")
                elif t == 0:
                    sc = SCOPE_CHAPTER  # 无编号组 scope 无语义，占位即可（永不参与重置）
                else:
                    raise ConfigError(
                        f"[CONFIG] ordinal[{i}] 声明了 type={t} 但缺 `scope`"
                        f"（编号重置窗口）。本字段**无默认值**（no-default / must-match "
                        f"规则）：必须显式给出 "
                        f"{SCOPE_BOOK}=book/{SCOPE_CHAPTER}=chapter/"
                        f"{SCOPE_SECTION}=section。"
                        f' 例：{{"type": {t}, "name": ["uncat"], "scope": {SCOPE_CHAPTER}}}')
                groups.append(GroupConfig(type=t, name=list(nm), scope=sc))

        rep = groups[0].type

        # --- nested section hierarchy (D-layer, orthogonal) --------------------
        # Backward compatible: when `section_types` is absent, derive it from the
        # primary group's type via ORDINAL_SECTION_TYPES.  `section_depths` is NO
        # LONGER read from config — depth is DERIVED from each `section_types`
        # role code via the SECTION_TYPE_DEPTH map (see BookConfig.section_depths).
        # A stale `section_depths` key in verify_config.json is ignored silently.
        st = data.get('section_types') or ORDINAL_SECTION_TYPES.get(rep, [1])
        st = [int(x) for x in st if int(x) in SECTION_ROLE_CODES] or [1]
        # `section_types` is a PER-LEVEL list, ordered from the CHAPTER level
        # (element 0) down to the deepest `## §` level.  Each element is the
        # number of ordinal components that level carries in the `## §`
        # numbering (1 = `## §N`, 2 = `## §N.M`, 3 = `## §N.M.K`, …) or 0 when
        # that level is UNNUMBERED.  This matches `make_config._detect_section_
        # hierarchy`, which always prepends the chapter prefix (role 1) for a
        # standard book.  Examples: Kreyszig `[1, 2]` = chapter-prefix (1 comp)
        # + section (`## §1.1`, 2 comp); Silverman `[0, 0]` = chapter IS the
        # file (`# 第N章`, no `## §` number) AND its `## § <标题>` subsections
        # are also unnumbered.  The LENGTH of `section_types` must equal the
        # number of section hierarchy levels (chapter INCLUSIVE) — so a
        # chapter + unnumbered-subsection book is `[0, 0]`, NOT `[0]` (which
        # would describe a single level with no subsections).  Coerce
        # defensively so a hand-written config can never start at role 2+;
        # require_complete() also enforces this as a backstop.
        if st[0] not in (0, 1):
            st[0] = 1

        # --- language (orthogonal) ------------------------------------------
        # 🔴 no-default at the LOAD GATE, tolerant here: `from_dict` keeps a
        # best-effort derivation (from the primary ordinal type, final fallback
        # 'cn') so programmatic construction and the absent-file path never
        # crash.  BUT `require_complete` now REQUIRES a real book's MAIN config
        # to explicitly declare `language` (see REQUIRED_MAIN_FIELDS) — a real
        # book may no longer silently default its language; make_config always
        # writes it, and the agent must state it from the book otherwise.
        language = str(data.get('language', ORDINAL_LANGUAGE_DEFAULT.get(rep, 'cn')))

        # --- ignore: merge known_gaps + ignore_keys + ignore_fig into ONE set ---
        ignore: List[str] = list(data.get('ignore', []) or [])
        ignore += list(data.get('known_gaps', []) or [])
        ignore += list(data.get('ignore_keys', []) or [])
        ignore += list(data.get('ignore_fig', []) or [])
        seen = set()
        deduped = []
        for x in ignore:
            if x not in seen:
                seen.add(x)
                deduped.append(x)
        ignore = deduped

        # --- manual path (manual_path legacy alias) ---
        manual = data.get('manual', data.get('manual_path'))

        # --- Q-LAYER formula map: `scope` 无默认值，必须从书中确定 -------------
        # 🔴 no-default 规则：只要 `formula` 块声明了 `type`（即真的选定了一套
        # 公式编号体例、开启了 Q 层），就必须**显式**给出 `scope`（1=book /
        # 2=chapter / 3=section）——它是「编号在哪个窗口重置」的书本体例事实，
        # 只能从书实测得到，绝不能默认成 2。缺 `scope` 或取值非法一律 ConfigError
        # （exit 2），交人工/agent 依书确认；探测判不交（仅见单一首分量、无法
        # 观测重置）时 make_config 会**省略** scope，正是靠这里把书挡在加载期，
        # 逼出「agent 补 scope」这一步（宁缺勿滥，绝不静默兜底造出一个错误守卫）。
        # 例外：只含 `known_book` / `ignore` 而无 `type` 的**登记式**残块（噪声账本
        # 追加，不选体例）保持原样放行，不强制 scope——否则会把既有纯登记 config
        # 误判成缺字段。空 dict 视为「未开启 Q 层」→ None。
        _formula_map = data.get('formula') or None
        if isinstance(_formula_map, dict) and _formula_map.get('type') is not None:
            if 'scope' not in _formula_map:
                raise ConfigError(
                    "[CONFIG] formula 声明了 type=%r 但缺 `scope`（编号重置窗口 "
                    "1=book/2=chapter/3=section）。本字段**无默认值**（no-default 规则），"
                    "必须从书本实际编号体例确定后显式填写；探测判不交时请依书确认。"
                    ' 例：{"type": 2, "scope": 2, "ignore": []}'
                    % (_formula_map.get('type'),))
            try:
                _fs = _integer_code(_formula_map['scope'])
            except (TypeError, ValueError) as exc:
                raise ConfigError(
                    "[CONFIG] formula.scope=%r 不是合法整数（应 1/2/3）。"
                    % (_formula_map['scope'],)) from exc
            if _fs not in (SCOPE_BOOK, SCOPE_CHAPTER, SCOPE_SECTION):
                raise ConfigError(
                    "[CONFIG] formula.scope=%d 非法（应 1=book/2=chapter/3=section）。"
                    % (_fs,))

        return cls(
            ordinal=groups,
            language=language,
            strict=bool(data.get('strict', True)),
            chapter_first=bool(data.get('chapter_first', True)),
            section_scoped=bool(data.get('section_scoped', False)),
            chapter_scoped_items=bool(data.get('chapter_scoped_items', False)),
            exercise_chapter_scoped=bool(data.get('exercise_chapter_scoped', False)),
            two_level_items=bool(data.get('two_level_items', False)),
            gm_bare_numbered=bool(data.get('gm_bare_numbered', False)),
            exercise_shared_numbering=bool(data.get('exercise_shared_numbering', False)),
            chapter_local_sections=bool(data.get('chapter_local_sections', False)),
            chapter_local_numbering=bool(data.get('chapter_local_numbering', False)),
            sections_global=bool(data.get('sections_global', False)),
            numeric_local_sections=bool(data.get('numeric_local_sections', False)),
            letter_sections=bool(data.get('letter_sections', False)),
            bare_results=bool(data.get('bare_results', False)),
            exercise_region_headings=[
                str(h) for h in (data.get('exercise_region_headings') or [])
                if str(h).strip()
            ],
            ignore=ignore,
            manual=manual,
            section_types=st,
            # --- Q-LAYER (formula sequence-label) opt-in: single `formula` map ---
            formula=(dict(_formula_map) if _formula_map else None),
            # 🔴 记账本段实际声明过的顶层键，供 `require_complete` 对主配置强制
            # REQUIRED_MAIN_FIELDS「必须在场」（区分「缺字段」与「字段在场但
            # 恰等于历史默认值」）。非配置语义，compare/repr 均关。
            declared_fields=frozenset(k for k in data if isinstance(k, str)),
            # (figure labels/components now derived from the `ordinal` Figure
            # group via lib.figure_io — no `figure` field on BookConfig.)
        )


def _norm_win(path):
    """Normalize a filesystem path so native Windows Python can stat it.

    Git-bash / MSYS style paths such as ``/d/study/foo`` (leading slash + a
    single drive letter) are NOT understood by ``os.path.exists`` / ``open`` on
    native Windows Python, which expects ``D:/study/foo``.  Convert the prefix
    to a drive letter and return ``os.path.normpath(path)``.  Any other path
    (POSIX absolute, relative, already drive-letter, non-Windows OS) is returned
    unchanged (after normpath).  This is the single choke-point that fixes the
    "未找到 verify_config.json" failure when a user passes a ``/x/...`` path on
    Windows (Bug #21).
    """
    if not path:
        return path
    m = re.match(r'^/([a-zA-Z])/(.*)$', path)
    if m:
        path = f"{m.group(1).upper()}:/{m.group(2)}"
    elif re.match(r'^/([a-zA-Z])$', path):
        # bare drive root, no subpath ("/d")
        path = f"{path[1].upper()}:/"
    return os.path.normpath(path)


class ConfigLoader:
    """Reads ALL per-book configuration from disk ONCE and exposes it.

    Sources (all under <book>/_extract/ unless noted).  Since 2026-09-08 the
    per-book config is an OUTER MAP keyed by chapter kind:

      * verify_config.json — single file, shape
            {"ch": {...}, "appendix": {...}, "supplement": {...}}
        where each value is a `BookConfig`.  `ch` is the main body config
        (kind=1 chapters); `appendix` (kind=2) and `supplement` (kind=3) are
        OPTIONAL overrides for letter-slot chapters whose numbering convention
        differs from the body.  A chapter is served its kind's sub-config; when
        that sub-config is absent the `ch` config is used (zero regression).
      * chapter_map.json — per-chapter page ranges + names (source of `kind`)
      * figure_index.json — figure index (for figure layers)
      * ignore_{ch{N}|appendix{X}|supplement{S}}.json — per-chapter noise (auto)
      * manual_overrides_{ch{N}|appendix{X}|supplement{S}}.json — extraction overrides

    Legacy flat format (top-level `ordinal`, no map) is still accepted: the whole
    file is the `ch` config, and an OPTIONAL standalone `appendix_verify_config.json`
    / `special_verify_config.json` is read as the appendix override (zero regression
    for books generated before this change).  Supplement has no legacy standalone file.

    Config files are read once here so layers never re-read files or receive
    config field-by-field.
    """

    def __init__(self, extract_dir: str, book_dir: str,
                 extra_ignore: Optional[List[str]] = None,
                 manual_override: Optional[str] = None):
        # Bug #21: normalize git-bash style paths (/d/...) to Windows drive
        # letters (D:/...) so os.path.exists / open work on native Windows
        # Python.  Idempotent for already-normal paths.
        self.extract_dir = _norm_win(extract_dir)
        self.book_dir = _norm_win(book_dir)
        self.verify_config_path: Optional[str] = None
        self.verify_config_has_ordinal: bool = False
        # 三类按 kind 路由的配置（ch=正文、appendix=附录、supplement=补篇）。
        self.book: Optional[BookConfig] = None
        self.appendix_book: Optional[BookConfig] = None
        self.supplement_book: Optional[BookConfig] = None
        self.appendix_config_path: Optional[str] = None
        self.supplement_config_path: Optional[str] = None
        self.appendix_has_ordinal: bool = False
        self.supplement_has_ordinal: bool = False
        # make_config 已裁决「与正文同体例」的 kind（'appendix'/'supplement'）。
        # 在这些 kind 上回退正文配置是正确行为，不再发静默回退警告。
        self.special_same_style: Set[str] = set()
        self._load_verify_config()
        # `--manual <overrides.json>`（verify_chapter CLI）覆盖书级人工补漏文件。
        # 只作用于本次进程，不写回 verify_config.json；路径按 Windows 归一，
        # 保证 manual_for_chapter() 的 os.path.exists 看得见 git-bash 风格路径。
        self.runtime_manual = None
        if manual_override and self.book is not None:
            self.book.manual = _norm_win(manual_override)
            try:
                with open(self.book.manual, encoding="utf-8-sig") as f:
                    rows = json.load(f)
                if not isinstance(rows, list):
                    raise ValueError("需要条目数组")
                for row in rows:
                    if not isinstance(row, dict) or not row.get("key"):
                        raise ValueError("每条补漏记录须有 key")
                    if "page" in row:
                        row["page"] = int(row["page"])
                    elif not any(field in row for field in ("ch", "chapter", "num")):
                        raise ValueError("书级补漏记录须有 page 或章号")
                self.runtime_manual = rows
            except (OSError, TypeError, ValueError) as exc:
                raise ConfigError(f"manual overrides 读取/解析失败: {self.book.manual} ({exc})") from exc
        self.chapters = self._load_chapter_map()
        # 🔴 灌注进程级 kind 注册表（chapter_map 的显式 kind）。`chapter_label` /
        # `_resolve_kind` 的命名判据依赖此注册表——不灌注则任何字母章位（含
        # Supplement 的 S）会静默回退为 "appendix"，正是用户明令禁止的
        # 「supplement 被叫成 appendix」错误。ConfigLoader 自行灌注，确保
        # ignore_for_chapter / manual_for_chapter 等侧车命名在任何调用上下文都正确。
        prime_chapter_kinds(self.extract_dir)
        self.figure_index = self._load_figure_index()
        # Optional extra ignore entries supplied via CLI (--ignore / --ignore-figure);
        # merged into every chapter's resolved ignore set.
        self.extra_ignore: Set[str] = set(extra_ignore or [])

    # ---- verify_config.json (outer map: ch / appendix / supplement) ----
    def _gate_extraction_done(self, cfg_path: str) -> None:
        """🔒 上游闸：MM Repair 未完成（缺 `_extraction_done.json`）拒绝加载/消费。

        防「agent 手搓 config 当地基」事故——verify_config.json 只应来自
        make_config.py 在 MM Repair 完成后生成的版本。
        """
        marker = os.path.join(self.extract_dir, '_extraction_done.json')
        if not os.path.exists(marker):
            raise ConfigError(
                f"[CONFIG] BLOCKED: {self.extract_dir} 缺 _extraction_done.json"
                f"（MM Repair 未完成标记）。{os.path.basename(cfg_path)} 不能被加载/消费——"
                f"它只应来自 make_config.py 在 MM Repair 完成后生成的版本。\n"
                f"  先完成 MM Repair（模式 A+B 写回 page_*.json，apply 真完成写出"
                f" _extraction_done.json），或对该书运行\n"
                f"    python tools/flow_runner.py bootstrap <book_dir>\n"
                f"  依据物理证据补写完成标记后再跑 verify。严禁手写/手改配置绕过。"
            )

    @staticmethod
    def _has_ordinal(data: Dict[str, Any]) -> bool:
        return isinstance(data.get('ordinal'), list) and len(data.get('ordinal')) > 0

    def _read_json(self, path: str) -> Dict[str, Any]:
        # 🔴 主配置读取失败必须 fail-closed：旧实现 `except: return {}` 在
        # BOM/坏 JSON 时让整本书退化为默认配置并照常出 PASS 报告（假绿）。
        try:
            with open(path, 'r', encoding='utf-8-sig') as f:
                return json.load(f)
        except Exception as exc:
            raise ConfigError("verify_config.json 读取/解析失败: %s (%r)" % (path, exc)) from exc

    def _load_verify_config(self) -> None:
        """Load the single verify_config.json, supporting BOTH the new outer-map
        format and the legacy flat format.

        Map format (top-level has ``"ch"`` / ``"appendix"`` / ``"supplement"``):
          * ``"ch"``        -> main body config (kind=1)
          * ``"appendix"``  -> appendix override (kind=2), optional
          * ``"supplement"``-> supplement override (kind=3), optional
          Each sub-dict goes through ``BookConfig.from_dict``; the upstream
          ``_extraction_done.json`` gate is checked ONCE for the whole file.
        Flat format (top-level ``"ordinal"``):
          * the whole file is the body config; an OPTIONAL standalone
            ``appendix_verify_config.json`` / ``special_verify_config.json`` is
            read as the appendix override (zero regression for pre-2026-09-08
            books).  Supplement has no legacy standalone file.
        """
        candidates = [os.path.join(self.extract_dir, VERIFY_CONFIG_NAME),
                      os.path.join(self.book_dir, VERIFY_CONFIG_NAME)]
        hit = next((p for p in candidates if os.path.exists(p)), None)
        if hit is None:
            # 无配置文件 = 未声明 ordinal ⇒ 与「文件在但无 ordinal」同语义：
            # 按「no default type」规则给单个 UNNUMBERED uncat 组（type 0），
            # 绝不静默升级成本书并不存在的三级方案（legacy type 3）。
            # 走 from_dict({}) 而非 BookConfig()，以免落到 dataclass 的
            # `[GroupConfig()]`(type 3) 默认值上、与 from_dict 语义分叉。
            self.book = BookConfig.from_dict({})
            return
        self._gate_extraction_done(hit)
        data = self._read_json(hit)
        self.verify_config_path = hit
        if isinstance(data, dict) and 'ordinal' not in data and any(
                k in data for k in (MAP_KEY_CH, MAP_KEY_APPENDIX, MAP_KEY_SUPPLEMENT)):
            # ---- new outer-map format ----
            ch = data.get(MAP_KEY_CH)
            self.book = BookConfig.from_dict(ch if isinstance(ch, dict) else {})
            self.verify_config_has_ordinal = (
                self._has_ordinal(ch) if isinstance(ch, dict) else False)
            ap = data.get(MAP_KEY_APPENDIX)
            if isinstance(ap, dict):
                self.appendix_book = BookConfig.from_dict(ap)
                self.appendix_config_path = hit
                self.appendix_has_ordinal = self._has_ordinal(ap)
            su = data.get(MAP_KEY_SUPPLEMENT)
            if isinstance(su, dict):
                self.supplement_book = BookConfig.from_dict(su)
                self.supplement_config_path = hit
                self.supplement_has_ordinal = self._has_ordinal(su)
            # 已裁决「与正文同体例」的 kind 清单（只有 make_config 扫过该 kind
            # 的页区间并判明非字母章位编号才会写这里）。
            sss = data.get(MAP_KEY_SPECIAL_SAME_STYLE)
            if isinstance(sss, (list, tuple, set)):
                self.special_same_style = {str(k) for k in sss}
        else:
            # ---- legacy flat format ----
            self.book = BookConfig.from_dict(data if isinstance(data, dict) else {})
            self.verify_config_has_ordinal = (
                self._has_ordinal(data) if isinstance(data, dict) else False)
            self._load_legacy_special_config()
            # 🔴 `_special_same_style` 同样适用于扁平配置：`make_config` 的增量
            # 升级（`_upgrade_missing_special_keys`）不辨格式，判明「与正文同体例」
            # 就把 kind 写进任何已存在的 verify_config.json 顶层；消费侧只在 map
            # 分支读取会让生产侧的落账永远无效（警告按 prescribed 补救也消不掉，
            # 与 Serre 裁决「永远消不掉的警告 = 闸门 bug」同源）。数学物理方程
            # 实测：扁平配置 + 顶层声明仍每轮打印 [CONFIG] 警告。
            if isinstance(data, dict):
                sss = data.get(MAP_KEY_SPECIAL_SAME_STYLE)
                if isinstance(sss, (list, tuple, set)):
                    self.special_same_style = {str(k) for k in sss}

    def _load_legacy_special_config(self) -> None:
        """Flat-format fallback: read a standalone appendix_verify_config.json /
        special_verify_config.json as the appendix override (zero regression)."""
        for name in SPECIAL_CONFIG_CANDIDATES:
            candidates = [os.path.join(self.extract_dir, name),
                          os.path.join(self.book_dir, name)]
            hit = next((p for p in candidates if os.path.exists(p)), None)
            if hit is None:
                continue
            d = self._read_json(hit)
            self.appendix_book = BookConfig.from_dict(d if isinstance(d, dict) else {})
            self.appendix_config_path = hit
            self.appendix_has_ordinal = self._has_ordinal(d) if isinstance(d, dict) else False
            return

    def chapter_kind(self, ch) -> int:
        """本章的 kind（``KIND_*``）——与 :meth:`config_for_chapter` 路由判据一致。

        优先取 chapter_map 显式 ``kind``；缺失时回退 ``_resolve_kind``（进程级
        kind 注册表 > 形态回退：数字→章 / 非数字→附录）。
        """
        info = self.chapters.get(ch)
        if info is not None:
            k = getattr(info, 'kind', None)
            if k in (KIND_CHAPTER, KIND_APPENDIX, KIND_SUPPLEMENT):
                return k
        return _resolve_kind(ch, None)

    def is_appendix_chapter(self, ch) -> bool:
        """True iff chapter `ch` is an APPENDIX unit (kind==KIND_APPENDIX)."""
        return self.chapter_kind(ch) == KIND_APPENDIX

    def is_supplement_chapter(self, ch) -> bool:
        """True iff chapter `ch` is a SUPPLEMENT unit (kind==KIND_SUPPLEMENT).

        🔴 Supplement 与 Appendix 是两个不同概念——二者分别路由到 verify_config.json
        的 ``"supplement"`` / ``"appendix"`` 子配置，绝不可混称、绝不可让 Supplement
        回退到 Appendix 配置。
        """
        return self.chapter_kind(ch) == KIND_SUPPLEMENT

    def require_complete(self, allow_absent: bool = True) -> None:
        """Validate per-book verify-config completeness (rule H gate).

        The MAIN config (`verify_config.json`) keeps its historic contract:
          * File absent:
              - allow_absent=True  -> WARNING + keep the "no default type"
                default (a single UNNUMBERED uncat group, type 0 — NOT the
                legacy type 3; see `BookConfig.from_dict`).
              - allow_absent=False -> raise ConfigError.
          * File present but `ordinal` missing/illegal -> raise ConfigError (hard error).

        The APPENDIX config (`appendix_verify_config.json`) is OPTIONAL: absent
        means "the book's appendices share the main text's convention" and the
        main config is used (zero regression).  When PRESENT it is put through
        the EXACT same gates — an appendix config is a config, never a side door.

        `BookConfig.from_dict` already does most sanitising/inference, so this is
        a backstop consistency check mainly guarding hand-written mistakes.
        """
        self._require_one(self.book, self.verify_config_path,
                          self.verify_config_has_ordinal, allow_absent,
                          'verify_config.json', main=True)
        if self.appendix_config_path is not None:
            self._require_one(self.appendix_book, self.appendix_config_path,
                              self.appendix_has_ordinal, True,
                              MAP_KEY_APPENDIX)
        if self.supplement_config_path is not None:
            self._require_one(self.supplement_book, self.supplement_config_path,
                              self.supplement_has_ordinal, True,
                              MAP_KEY_SUPPLEMENT)

    def _require_one(self, cfg: BookConfig, cfg_path: Optional[str],
                     has_ordinal: bool, allow_absent: bool, fname: str,
                     main: bool = False) -> None:
        """Apply the completeness gates to ONE loaded config file.

        Rules (identical for the main and the appendix config):
          * File absent:
              - allow_absent=True  -> WARNING + keep the "no default type"
                default (single UNNUMBERED uncat group, type 0).
              - allow_absent=False -> raise ConfigError.
          * File present but `ordinal` missing/illegal -> raise ConfigError (hard error).
          * `section_types` explicitly given but with an illegal role code (not
            in SECTION_ROLE_CODES) or a non-1 first level (the chapter is always
            role 1) -> raise ConfigError.  Depth is DERIVED from each role code
            via SECTION_TYPE_DEPTH, so there is NO separate depth field to check
            (and a stale `section_depths` key in the JSON is ignored).

        Main-only rule (no-default, 2026-10-01), applies ONLY when `main=True`
        (the body `ch` / flat config — NOT the optional appendix/supplement
        overrides, whose omission means "inherit the body"): file present +
        ordinal declared => every `REQUIRED_MAIN_FIELDS` (strict / chapter_first
        / section_scoped / language) MUST be explicitly declared in the raw
        config (present in `cfg.declared_fields`).  Any missing -> ConfigError
        pointing at `make_config --force` / determining it from the book — these
        fields change how the whole book is parsed, so a silent default is
        forbidden.  `make_config` always emits them, so generated books pass.
        """
        import warnings

        # --- file presence ---
        if cfg_path is None:
            if allow_absent:
                warnings.warn(
                    f"[CONFIG] 未找到 {fname}，沿用默认单个 uncat 组"
                    "（type 0，无默认编号方案——「no default type」规则）。"
                    "新流程要求在源语言全部初稿完成后，用 config/verify_config/make_config.py 生成 "
                    f"<book>/_extract/{fname}（至少含 ordinal）。",
                    stacklevel=2,
                )
                return
            raise ConfigError(
                f"[CONFIG] 未找到 {fname}，且 allow_absent=False。"
                f"请先创建 <book>/_extract/{fname}（至少含 ordinal）。"
            )

        # --- ordinal array present & every group legal (ORDINAL_CODES) ---
        # `from_dict` already rejects the old int/str/levels formats and appends a
        # default uncat group, so `has_ordinal` (== "ordinal is a non-empty list")
        # is the reliable "was it declared" signal.
        if not has_ordinal:
            raise ConfigError(
                f"[CONFIG] {cfg_path} 未声明 ordinal 数组"
                f"（应为 GroupConfig 数组，例如 "
                f'[{{"type": 3, "name": ["uncat"], "scope": 2}}]）。'
                f" 旧版整型 ordinal 已废弃，请运行 "
                f"python config/verify_config/make_config.py --force <book>/_extract 重新生成。"
            )
        for gi, g in enumerate(cfg.ordinal):
            if g.type not in ORDINAL_CODES:
                raise ConfigError(
                    f"[CONFIG] {cfg_path} ordinal[{gi}].type={g.type}"
                    f" 非法（应 {'..'.join(map(str, sorted(ORDINAL_CODES)))}）。")
            if g.scope not in (SCOPE_BOOK, SCOPE_CHAPTER, SCOPE_SECTION):
                raise ConfigError(
                    f"[CONFIG] {cfg_path} ordinal[{gi}].scope={g.scope}"
                    f" 非法（应 1/2/3）。")

        # --- 🔴 formula.bare_number「必须在场」（no-default，2026-10-01）------
        # bare_number 决定 Q 层是否把正文里裸 `N.M` 也当公式号收录，直接改变公式
        # 抽取结果（默认 true 对「公式号一律带括号 / 满是裸号交叉引用」的书会批量
        # 造出幻影 MISSING，Apostol ch10 实测 176 条）。旧「默认 true」＝静默兜底，
        # 一律禁止：凡**声明了 type**（开启 Q 层）的 formula 段，必须显式带布尔
        # `bare_number`。与三布尔 / language 同放 `require_complete` 而**非** from_dict——
        # 因为真实书 config 里此前普遍缺席、探测器又可能判不交（留空），放 from_dict 会
        # 误伤程序化 / 测试构造的 formula map（from_dict 保持宽容）。判据是 cfg.formula
        # 里 key 在不在场（原样存的 raw dict），故显式 `false` 也照样通过。只含
        # ignore / known_book 而无 type 的**登记式** formula 残块不选体例、豁免本门。
        # `make_config.detect_bare_number` 现据书页证据**探测** bare_number（旧登记值优先
        # 回贴）：判得清即写显式 true/false（`--force` 重生成多能自动补），判不交则**留空**——
        # 正是被本门挡下、逼 agent 依书补定；存量未回填的真实书同样在此暴露，提示补定。
        if isinstance(cfg.formula, dict) and cfg.formula.get("type") is not None:
            if "bare_number" not in cfg.formula:
                raise ConfigError(
                    f"[CONFIG] {cfg_path} 的 formula 声明了 "
                    f"type={cfg.formula.get('type')!r} 却缺 `bare_number`（是否收录裸 "
                    f"`N.M` 公式号 true/false）。本字段**无默认值**（no-default 规则）："
                    f"须依书体例显式声明——正文满是带括号编号 / 裸号交叉引用（Lee/Apostol "
                    f"型）的书填 `false`，其余填 `true`。修法：重跑 python "
                    f"config/verify_config/make_config.py --force <book>/_extract（会自动"
                    f'显式写 bare_number），或人工在 formula 补 "bare_number": true/false。')
            if not isinstance(cfg.formula.get("bare_number"), bool):
                raise ConfigError(
                    f"[CONFIG] {cfg_path} formula.bare_number="
                    f"{cfg.formula.get('bare_number')!r} 必须是布尔 true/false。")

        # --- 🔴 主配置必填字段「必须在场」（no-default，2026-10-01）---------
        # strict / chapter_first / section_scoped / language 直接决定整本书如何被
        # 解析，文档旧写法的「默认 True/False/cn」＝静默兜底，一律禁止。仅对**主配置**
        # （main=True，即 `ch` / 扁平正文）强制——appendix/supplement 是「省略=
        # 继承正文」的可选覆盖，不受此约束。`make_config` 无条件写出这四项，故
        # 生成书恒通过；只有手写/legacy 缺项才被挡。用 declared_fields 区分
        # 「缺字段」与「字段在场但恰等于历史默认值」（解析后的值本身无法区分）。
        if main:
            _missing = [k for k in REQUIRED_MAIN_FIELDS
                        if k not in (cfg.declared_fields or frozenset())]
            if _missing:
                raise ConfigError(
                    f"[CONFIG] {cfg_path} 主配置缺**必须显式声明**的字段 "
                    f"{_missing}（{', '.join(REQUIRED_MAIN_FIELDS)} 各决定"
                    f"全书如何被解析：strict=缺号是否严格判失败 / chapter_first=首"
                    f"分量是章还是节 / section_scoped=是否额外抽取「数字在前」标题"
                    f"与编号图表 / language=正文主体语言 cn|en）。这些字段**无默认"
                    f"值**（no-default 规则），须从本书实际体例确定，不得静默兜底。"
                    f"修法：重跑 python config/verify_config/make_config.py --force "
                    f"<book>/_extract（会自动写出这四项），或人工依书在 {fname} "
                    f'主配置补定，例如 {{"language": "cn", "strict": true, '
                    f'"chapter_first": true, "section_scoped": false}}。')
                # --- section_types (only the role codes; depth is derived) ----------
        # `from_dict` already filters codes against SECTION_ROLE_CODES and forces
        # the first to 1, so this is a backstop for hand-written configs.  Depth
        # is NOT a separate field -- it is resolved via SECTION_TYPE_DEPTH from
        # each role code in `section_types`.
        if cfg.section_types:
            for code in cfg.section_types:
                if code not in SECTION_ROLE_CODES:
                    raise ConfigError(
                        f"[CONFIG] {cfg_path} section_types 含非法角色码 "
                        f"{code}（应在 {SECTION_ROLE_CODES}）。"
                    )
            if cfg.section_types[0] not in (0, 1):
                raise ConfigError(
                    f"[CONFIG] {cfg_path} section_types[0] 必须为 0 或 1"
                    f"（0=无序号标书的首层小节，1=章首分量）。"
                )
            # Sanity: every declared role must resolve to a known depth.
            for code in cfg.section_types:
                if code not in SECTION_TYPE_DEPTH:
                    raise ConfigError(
                        f"[CONFIG] {cfg_path} section_types 含未登记角色码 "
                        f"{code}；请在 SECTION_TYPE_DEPTH 中登记其分段深度。")

    # ---- chapter_map.json ----
    def _load_chapter_map(self) -> Dict[int, ChapterInfo]:
        p = os.path.join(self.extract_dir, 'chapter_map.json')
        out: Dict[int, ChapterInfo] = {}
        if not os.path.exists(p):
            return out
        try:
            with open(p, 'r', encoding='utf-8-sig') as f:
                cm = json.load(f)
        except Exception:
            return out
        # Three accepted shapes:
        #   * {"chapters": [ {...}, {...} ]}   Apostol (ch inside each value)
        #   * {"1": {...}, "2": {...}, ...}    Kreyszig / Koopman — chapter
        #                                        number is the DICT KEY; the
        #                                        value has NO 'ch' field.
        #   * [ {...}, {...} ]                 bare list (legacy)
        # NOTE: chapter 0 is legitimate (Fraleigh §0 preliminaries, ...).
        # `ChapterInfo.from_dict` coerces a MISSING chapter key to 0, so a
        # falsy-`ch` guard silently drops genuine ch0 entries; skip only
        # entries that carry no chapter-identifying key at all.
        def _has_ch_key(d):
            return any(k in d for k in ('ch', 'num', 'chapter'))

        if isinstance(cm, dict) and 'chapters' in cm:
            entries = cm['chapters']
            for e in entries:
                if not _has_ch_key(e):
                    continue
                info = ChapterInfo.from_dict(e)
                out[info.ch] = info
        elif isinstance(cm, dict):
            for k, e in cm.items():
                if not isinstance(e, dict):
                    continue
                e = dict(e)
                # Flat dict: the key IS the chapter number; inject it so
                # ChapterInfo.from_dict can pick it up even though the value
                # itself carries no 'ch'/'num'/'chapter' field.
                if 'ch' not in e and 'num' not in e and 'chapter' not in e:
                    e['ch'] = int(k) if str(k).isdigit() else k
                info = ChapterInfo.from_dict(e)
                out[info.ch] = info
        elif isinstance(cm, list):
            for e in cm:
                if not _has_ch_key(e):
                    continue
                info = ChapterInfo.from_dict(e)
                out[info.ch] = info
        return out

    # ---- figure_index.json ----
    def _load_figure_index(self):
        p = os.path.join(self.extract_dir, 'figure_index.json')
        if not os.path.exists(p):
            return None
        try:
            with open(p, 'r', encoding='utf-8-sig') as f:
                return json.load(f)
        except Exception as exc:
            raise ConfigError("figure_index.json 读取/解析失败: %s (%r)" % (p, exc)) from exc

    # ---- accessors ----
    def chapter(self, ch: int) -> Optional[ChapterInfo]:
        return self.chapters.get(ch)

    def ignore_for_chapter(self, ch: int) -> Set[str]:
        """Resolved ignore set for a chapter: book-level ignore + per-chapter
        ignore_ch{N}.json / ignore_appendix{X}.json / ignore_supplement{S}.json
        + ignore_fig_* + CLI extra. 侧车文件名段统一走 ``chapter_label``：数字章
        ``ch{N}``、附录章 ``appendix{X}``、补篇章 ``supplement{S}``（三者命名互斥，
        "ch" 只属于数字章、appendix/supplement 各自独立）。"""
        out: Set[str] = set(self.book.ignore)
        out |= set(_load_ignore_file(os.path.join(
            self.extract_dir, f'ignore_{chapter_label(ch)}.json')))
        out |= set(_load_ignore_file(os.path.join(
            self.extract_dir, f'ignore_fig_{chapter_label(ch)}.json')))
        out |= self.extra_ignore
        return out

    def manual_for_span(self, ch, start=None, end=None):
        """只返回本次命令中属于本章的补漏，显式章号优先于重叠页码。"""
        info = self.chapters.get(ch)
        if info is not None and start is None:
            start, end = info.start, info.end
        selected = []
        for row in self.runtime_manual or ():
            chapter = row.get("ch", row.get("chapter", row.get("num")))
            if chapter is not None:
                if str(chapter) != str(ch):
                    continue
            elif start is not None and end is not None and not int(start) <= row["page"] <= int(end):
                continue
            selected.append(row)
        return selected

    def manual_for_chapter(self, ch: int) -> List[Dict[str, Any]]:
        """Resolved manual overrides for a chapter: book-level manual file +
        per-chapter manual_overrides_ch{N}.json /
        manual_overrides_appendix{X}.json / manual_overrides_supplement{S}.json
        （文件名段 = ``chapter_label``，三者命名互斥）。"""
        out: List[Dict[str, Any]] = []
        if self.runtime_manual is not None:
            out.extend(self.manual_for_span(ch))
        elif self.book.manual and os.path.exists(self.book.manual):
            try:
                with open(self.book.manual, 'r', encoding='utf-8-sig') as f:
                    data = json.load(f)
                if isinstance(data, list):
                    out.extend(data)
            except Exception as exc:
                raise ConfigError("manual overrides 读取/解析失败: %s (%r)"
                                  % (self.book.manual, exc)) from exc
        per = os.path.join(self.extract_dir,
                           f'manual_overrides_{chapter_label(ch)}.json')
        if os.path.exists(per):
            try:
                with open(per, 'r', encoding='utf-8-sig') as f:
                    data = json.load(f)
                if isinstance(data, list):
                    out.extend(data)
            except Exception as exc:
                raise ConfigError("manual overrides 读取/解析失败: %s (%r)"
                                  % (per, exc)) from exc
        return out

    def config_for_chapter(self, ch: int) -> BookConfig:
        """A per-chapter BookConfig with the resolved ignore set applied.

        Used to build each chapter's VerifyContext so the layer sees one
        unified `ignore` (no field-by-field passthrough).

        🔴 kind 路由（与 chapter_map 显式 kind 一致）：
          * kind == KIND_SUPPLEMENT (3) → ``"supplement"`` 子配置（缺省回退 ch）；
          * kind == KIND_APPENDIX   (2) → ``"appendix"``   子配置（缺省回退 ch）；
          * kind == KIND_CHAPTER    (1) → ``"ch"`` 主配置。
        Supplement 与 Appendix 分别落键、分别路由，绝不混称；只有 per-chapter
        ``ignore`` 集合（侧车 ``ignore_supplement{S}.json`` / ``ignore_appendix{A}.json``
        / ``ignore_ch{N}.json``）叠加到所选基底配置之上。无对应子配置的书逐字节不受影响。

        🔴 回退必须**可见**（Lee 2e 实测教训）：verify_config.json 只写了 ``"ch"``
        而书含附录章时，附录章会静默落到数字章号的正文配置上——``Theorem A.1``
        的字母章号条目被 chapter-first 数字比对全部判为跨章引用丢弃，build_structure
        抽出 0 条、整附录塞进单个 description 节点，而所有下游都以为"附录本来就没
        条目"。这里对每一次静默回退发一条 stderr 警告（进程级去重），把错配显性化。
        """
        kind = self.chapter_kind(ch)
        base = self._governing_base_for_kind(kind)
        # 🔴 静默回退必须可见：kind=2/3 章却没有对应子配置 → 落到正文（ch）数字
        # 配置，正是 Lee 2e 全灭错配；除非 make_config 已裁决「与正文同体例」，
        # 否则发一条（进程级去重）stderr 警告，把错配显性化。
        if base is self.book and kind in (KIND_APPENDIX, KIND_SUPPLEMENT):
            _name = "supplement" if kind == KIND_SUPPLEMENT else "appendix"
            _warn_missing_special_config(_name, ch, declared=_name in self.special_same_style)
        return replace(base, ignore=list(self.ignore_for_chapter(ch)))

    def _governing_base_for_kind(self, kind: int) -> 'BookConfig':
        """kind → 管辖基底 BookConfig（**不加** ignore、**不发**回退警告）。

        kind=3→supplement、kind=2→appendix（对应子配置缺省即回退正文 ch）、
        kind=1→ch。作为 `config_for_chapter`（叠加 ignore + 可见回退警告）与
        `alpha_led_special_head_keys`（静默判据）共用的**唯一路由表**，避免两处
        kind→段映射漂移。
        """
        if kind == KIND_SUPPLEMENT and self.supplement_book is not None:
            return self.supplement_book
        if kind == KIND_APPENDIX and self.appendix_book is not None:
            return self.appendix_book
        return self.book

    def alpha_led_special_head_keys(self) -> Set[str]:
        """附录/补篇章里，其**管辖公式段已选用 alpha-led 家族**（字母
        ``letter_ch``/type 15/17 或罗马 type 16/18）的章键（裸 str，如 'A'/'B'）。

        Q 层 letter-led 探针据此把「数字正文章只是交叉回指某条**已按字母/罗马家族
        配置**的附录公式」（Lee ISM ch7 引用 ``(B.3)``——该号由附录 B 段自己机器校验）
        这类**假阳**告警豁免掉。正文章（kind=1）以及回退到数字配置的附录/补篇章
        **绝不纳入**，故真正漏配 letter_ch 的附录仍照常报警（守住 2026-10-08 的
        「附录数字家族配置、(A.36) 印面无人校验时本提示是唯一线索」判据）。
        """
        out: Set[str] = set()
        for k in self.chapters:
            kind = self.chapter_kind(k)
            if kind not in (KIND_APPENDIX, KIND_SUPPLEMENT):
                continue
            f = getattr(self._governing_base_for_kind(kind), 'formula', None)
            if not isinstance(f, dict) or f.get('type') is None:
                continue
            try:
                lead, _ = resolve_formula_type(
                    f.get('type'), letter_ch=bool(f.get('letter_ch')))
            except Exception:
                continue
            if lead in ('letter', 'roman'):
                out.add(str(k))
        return out
