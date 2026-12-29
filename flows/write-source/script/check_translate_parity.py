"""check_translate_parity.py — 翻译单元「1:1 同构」闸门（write-source 步骤 7 门控之一）

背景（2026-09-03 翻译单元化：翻译并入 write-source，单元粒度 1:1）
------------------------------------------------------------------
翻译下沉到单元粒度后，需要一道**机械的同构闸门**来保证「翻译版没漏东西」——
单元级质量校验（``gate_units`` / ``check_unit_quality``）只管「写得对不对」，
管不了「翻得全不全」。本脚本补上后者：逐项比对源单元目录与翻译单元目录。

检查项（任一为 FAIL 即 exit 1）
----------------------------
1. **单元按 `file` 配对**：以 `file` 为键把源/译两侧的 manifest 记录配上（缺 / 多 = FAIL，
   两侧同名重复 = FAIL），再比对每对的 `id` / `type` / `key` / `name`。🔴 **不按 manifest
   下标 zip**：Kreyszig 泛函分析 ch4 实测两侧文件集合相同、仅 D-注与节标题先后差 26 位，
   zip 会把 26 对无关单元配成「字段不一致」假阳并跳过真正该比的一对。两侧顺序不同本身
   单列一条 FAIL（`merge_units` 按各自 manifest 顺序拼接 → 源/译阅读顺序分叉）。
2. **公式序标一致**：`\\tag{...}` 编号集合逐单元相同（漏公式 / 擅自改号 → FAIL）。
3. **图片一致**：`<img src="...">` 集合逐单元相同（漏图 → FAIL）。
4. **节号一致**：`section` 单元的 `§N.M` 编号集合相同（D 层靠 `§` 认节，错位即 FAIL）。
5. **编号项标签一致**：item 单元的条目编号（`**定理9.2**` / `**Theorem 9.2**` 中的 `9.2`）
   集合相同（漏条目 / 改号 → FAIL）。
6. **源单元漂移**：`manifest.units[].src_hash` ≠ 源单元当前哈希 → 源在派生后被改，
   须先同步翻译单元（单向修复：先修源 → 再同步译），FAIL。🔴 **快照缺失同样
   FAIL**（fail-closed）——manifest 缺 `src_hash` 时漂移检测即失效，等于给
   「源未定稿就翻译」留旁路；补齐须重跑 `init_translate_units`。
7. **未翻译残留（WARN 升 FAIL）**：item / desc 单元译文哈希 == 源文哈希，即整单元未翻译。
   仅对**含散文**的单元判定（`_has_prose` 先剥掉 `$$...$$` 与 `$...$`）——纯公式单元
   （如 `$y \\in \\Re$`）与纯图单元两侧本就应逐字一致，不算漏译。
8. **英文残留（半截翻译，2026-09-24 real-analysis ch21/22 教训）**：第 7 项只抓
   逐字全等——把 `> **证明**：` 译掉、条目标签与证明散文仍整段英文的单元因哈希
   一变即逃逸。本项不看哈希只看语言（复用 `check_unit_quality.english_residues`）：
   译文单元含英文条目/证明粗体标签（`**Theorem 21.10**` / `**Proof**`）或
   无 CJK 且 ≥8 连续英文词的散文行 → FAIL。
9. **显示公式内容**：按完整公式逐个核销，允许整式移入行内。仅归一外层引用、空白、
   间距、公式内翻译文字与句末标点，保留阶乘、比较符与重复次数。
10. **行内公式内容**：检查译文新增的悬空运算符、对应公式中的上下标、关系、范数边界
    和丢失的条件。整式可以调序，译文可补明代词。拆分、合并等不能确定的差异用
    --review-inline 另列复核，不计作已确认错误。可对齐的算子参数、移位整数变动，
    以及译文额外增加的多条显示公式与附近条目重叠时，直接报错。
11. **首行标记 ↔ 本侧 manifest 脱账**（2026-09-28 Etingof 步骤6 教训）：单元首行
    `<!-- book-summarizer DONE unit: id=… type=… key=… name=… -->` 四个字段必须与**该单元在
    自己那侧 `manifest.json` 里的记录**逐字相同。第 1 项只比两侧 manifest 的字段，代理改
    `.md` 首行的 `name=`（补全被拆分截断的标题、顺手多敲字符）两道闸都看不见，而首行正是
    「代理动没动这一行」的唯一证据（Etingof ch1/0063·0064、ch6/0021 实测被改）。跨书探针另在
    real-analysis 查出 2 文件（manifest `type=description` vs 全书 285 处 `desc`）、
    Robinson 动力学 18 文件（含**源侧**首行把 UTF-8 箭头存成 `cat -v` 字面文本、manifest 才是
    正确箭头）。复位工具 `tools/sync_translate_markers.py`——它按**契约**裁决该修哪一侧
    （Robinson `ch3/0051` 的 manifest name 是 `3.6 Substitutions2`，契约与首行都对，
    无脑照 manifest 复位会把对的改成错的）。
12. **译文完整性**：检查参与合并的正文是否空缺、习题是否截断、显著缩短的译文
    是否与相邻正文重复。中文还核对可定位的无偏性、光滑性前提和特定统计术语。

用法
----
    python flows/write-source/script/check_translate_parity.py <extract_dir> [ch ...] [--review-inline]
    # 不传 <ch> 即全部章（中文书源整体跳过，无翻译目录）
输出
----
    通过 exit 0；不通过 exit 1 并打印逐章问题清单。
"""
from collections import Counter, defaultdict
import difflib
import hashlib
import json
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
for _p in (_ROOT, os.path.join(_ROOT, "lib")):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import lib.boot as _boot
_boot.setup()

sys.stdout.reconfigure(encoding="utf-8")

import attach_content as _ac
from data.book_structure.book_structure import (chapter_label, list_chapter_keys,
                                                prime_chapter_kinds, unit_dir_name)
import split_draft_units as _split
import gate_units as _gate
import check_unit_quality as _quality
from check_mathjax import iter_math_fragments
from lib.unit_markers import marker_manifest_mismatch
from lib.translation_integrity import translation_problems
from lib.unit_integrity import chapter_heading_issue
from lib.translation_targets import targets, units_for
from key_parse import COMBINED_LABEL_KINDS

SRC_SUB = "units"
TGT_SUB = "units-translate"

_TAG_RE = re.compile(r"\\tag\{([^}]*)\}")
_IMG_RE = re.compile(r'<img[^>]+src="([^"]+)"')
_SEC_RE = re.compile(
    r"^[ \t>]*(?:#{1,6}[ \t]*)?§[ \t]*(?:(?:Appendix\b|附录)[ \t]*)?"
    r"((?:\d+|[A-Z])(?:\.(?:\d+|[A-Z]))*)(?![a-zA-Z0-9])", re.M)


def _section_numbers(body, key):
    """只读标题。U 序号与空键下，孤立字母可能是冠词或标题中的变量。"""
    unnumbered = not key or re.fullmatch(r"U\d+", str(key))
    numbers = set()
    for m in _SEC_RE.finditer(body):
        if unnumbered and re.search(r"§[ \t]+[A-Z]$", m[0]) and re.match(
                r"[ \t]+\w|[⁰¹²³⁴⁵⁶⁷⁸⁹]", body[m.end():]):
            continue
        numbers.add(m[1])
    return sorted(numbers)


# 条目编号：**定理9.2** / **Theorem 9.2** / **定义 9.2（名称）**
# 🔴 必须「先取粗体标签内部、再在内部找编号」——早期写法直接从 `**` 起惰性扫 40 字符，
# 会从闭合粗体的后半段一路扫到正文里的参考文献编号（源文 `**Remark 9.3**: … Sect.
# 9.4.1.1` 因英文冗长侥幸躲过，中文译文变短即命中）→ 假 FAIL。
# 🔴 内部允许**单个** `*`（`[^*\n]` → `(?:[^*\n]|\*(?!\*))`，2026-10-28 measure-integration
# ch10 实测 3 处假 FAIL）：中文条头按体例带英文原形括注 `**10.11 $T^*$ 是有界线性映射
# (T* is a bounded linear map)**`，括注里的 `T*` / `T*T` 是字面星号，旧字符类一遇 `*`
# 即断，整个标签提不出 → 译侧 `[]` 对源侧 `['10.11']`。`**` 仍然不可跨越（内容段不得
# 含连续两个星号），故只把「旧正则漏识的合法标签」补回来，不会把两个真标签并成一个。
_BOLD_RE = re.compile(r"\*\*((?:[^*\n]|\*(?!\*))+)\*\*")
_NUM_IN_LABEL_RE = re.compile(
    r"(?<![A-Za-z0-9])((?:\d{1,2}[A-Z]|[A-Z]|\d+)(?:\.\d+)+(?:\.[A-Z](?![A-Za-z])|-\d+)?)")
# 只扩展双语比对的词表，不改变源书抽取时的条目分类。
_PARITY_LABELS = [*COMBINED_LABEL_KINDS, "Note", "Consequence", "Exercises", "习题",
                  "Ex.", "Problem Set", "Exercise Set", "Remarks"]
_LABEL_WORD = "(?:" + "|".join(map(re.escape, _PARITY_LABELS)) + ")"
_SINGLE_IN_LABEL = re.compile(
    r"^\s*" + _LABEL_WORD + r"\s*(\d+[a-z]?(?:[-–]\d+[a-z]?)?)(?![A-Za-z\d]|\.\d)", re.I)
_SET_SECTION = re.compile(r"^习题[（(]第\s*(\d+-\d+)\s*节[）)]")
_NUMBER_FIRST = re.compile(r"^\s*(\d+[a-z]?)[.。]\s*" + _LABEL_WORD + r"(?![a-z])", re.I)
_EXERCISE_HEAD = re.compile(r"^[\s>]*(?:\*\*)?(\d+[a-z]?)[.。](?!\d)")
_PROOF_TITLE = re.compile(
    r"\bproof\s+of\b|^\s*(?:proof\b|证明)(?!\s*\d+\.\d)"
    r"|(?:定理|推论|引理|命题)\s*[\d.A-Za-z]+\s*(?:的)?证明", re.I)
_PROOF_NUMBER = re.compile(
    r"(?:theorem|th\.|lemma|proposition|prop\.|corollary|定理|引理|命题|推论)\s*"
    r"((?:[A-Z]\.)?\d+(?:\.\d+)*)", re.I)


# ── 公式内容对账（判据 9/10）────────────────────────────────────────────
_INLINE_RE = re.compile(r"\$[^$\n]*\$")
_DISPLAY_RE = re.compile(r"\$\$[\s\S]*?\$\$")
# 悬空收尾 = 公式被截断（`$f(xy) = $`）。只列**关系/二元运算符**，不含 `*` `/` `-`
# （`$X^*$`、`$n-1$`、`$A/B$` 都是完整式的合法收尾，列进来会假报），也不列
# `\cdots` / `\ldots` / `\dots`——省略号本身就是「以下省略」的**完整**收尾
# （`$1 + b_1 t + b_2 t^2 + \cdots$`、`$s_n\alpha, \ldots$` 实测均被误报过）。
_DANGLING_RE = re.compile(
    r"(?:[=<>]|\\(?:to|rightarrow|leftarrow|mapsto|Longrightarrow|in|notin"
    r"|subseteq|supseteq|times|otimes|oplus|cdot|cup|cap|circ|sim"
    r"|equiv|approx|neq?|leq?|geq?|pm|mp))$")
# 公式**内**的正文（`\\text{and}` / `\\mathrm{Hom}` 里的 `\\text{偶数}`）：翻译把词译成
# 中文是**正确**做法，不是内容差异 → 显示式对账时整段删掉（跨书实测：删体前 real-analysis
# 假报 19 单元，删体后 0）。`\\mathrm` / `\\operatorname` **不**删——它们是算子名，
# 被改动就是被改动。
# 🔴 必须**按花括号配平**取参数体：早先用一条正则 `\{(?:[^{}]|\\[^{}])*\}` 无法穿透嵌套，
# 遇 `\text{… \pmod{4} …}` 会从**第一个** `}` 截断，把残留的 `…}` 当成数学内容比 → 假阳。
# 全库普查（594 个 units-translate 章目录 / 32292 对配对单元，2026-10-21）今天 0 处踩中，
# 属**前瞻加固**（配平版与旧版实测**零差分**：转绿 0 / 新增 0）。
_TEXT_CMD_RE = re.compile(
    r"\\(?:text|textrm|textit|textbf|textsf|texttt|mbox)\s*\{")


def _text_group_end(s, start):
    """从 `\\text{` 左括号**之后**走到配平的右括号之后；不配平返回 None。"""
    depth, j = 1, start
    while j < len(s):
        c = s[j]
        if c == "\\" and j + 1 < len(s):
            j += 2                      # 跳过 \| \{ \} 等转义
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return j + 1
        j += 1
    return None


# 文本框也常用作运算符或数值容器。普通说明允许翻译，保留可识别的数学内容。
_TEXT_MATH = re.compile(
    r"(?:rank|det|dim|ker|coker|tr|Tr|sin|cos|tan|log|ln|exp|max|min|sup|inf|lim|gcd|lcm"
    r"|[+-]?\d+(?:[.,]\d+)*(?:\s*(?:[!%]|[a-zA-Z]+))?"
    r"|kg|mg|cm|mm|km|ms|Hz|kHz|MHz|m|g|s|h|K|N|V|A|W|J|Pa|mol|m/s|km/h)")
_EMBEDDED_MATH = re.compile(r"\$[^$]+\$|\\[a-zA-Z]+(?:\s*\{[^{}]*\})+")


def _strip_text_bodies(s, *, keep_math=False):
    """删掉全部 `\\text{}` 散文体（含内层花括号）；参数不配平则原样保留。"""
    out, i = [], 0
    while True:
        m = _TEXT_CMD_RE.search(s, i)
        if m is None:
            out.append(s[i:])
            break
        out.append(s[i:m.start()])
        end = _text_group_end(s, m.end())
        if end is None:
            out.append(s[m.start():m.end()])
            i = m.end()
        else:
            if keep_math:
                value = s[m.end():end - 1].strip()
                # 散文中的数字可随译语换序（如 1 mod 4 → 模4余1）。
                # 独立数值、算子及嵌套数学表达式才参与逐式核对。
                if _TEXT_MATH.fullmatch(value):
                    out.append(value)
                else:
                    out.extend(_EMBEDDED_MATH.findall(value))
            i = end
    return "".join(out)


# 尾部标点：中文用 `。`、英文用 `.`，且 CN 版常在 `$$…$$` 内保留/删去句点 → 归一掉。
_TAIL_PUNCT_RE = re.compile(r"[.,;:?。，；：！？]+$")
_PUNCT_BEFORE_TAG_RE = re.compile(r"[.,;:?。，；：！？]+(?=\\tag\{)")
# ASCII ! 是阶乘，只有 \! 是间距。\: 后的 > 也是公式的一部分。
_SPACING_RE = re.compile(r"\\(?:q?quad(?![a-zA-Z])|[,;:! ])|~(?![a-zA-Z])")
_QUOTE_RE = re.compile(r"(?:[ \t]*>)+")


def _math_core(expr):
    r"""行内式和显示式共用。保留控制词边界，防止把 \in t 拼成 \int。"""
    s = _SPACING_RE.sub(" ", _strip_text_bodies(expr, keep_math=True))
    s = re.sub(r"\\[a-zA-Z]+\s+(?=[a-zA-Z])|\s+",
               lambda m: m[0].rstrip() + " " if m[0].startswith("\\") else "", s)
    return _PUNCT_BEFORE_TAG_RE.sub("", _TAIL_PUNCT_RE.sub("", s))



def _norm_display_blocks(body):
    return [block for block, _ in _norm_display_pairs(body)]


def _norm_display_pairs(body):
    """根据开头 $$ 所在行确定外层引用深度，额外的 > 是比较符。保留原块供诊断。"""
    out = []
    for m in _DISPLAY_RE.finditer(body):
        prefix = body[body.rfind("\n", 0, m.start()) + 1:m.start()]
        quote = _QUOTE_RE.match(prefix)
        expr = m[0][2:-2]
        if quote:
            # 首行的前缀已在匹配范围外，后续各行最多剥掉同样多层。
            for _ in range(quote[0].count(">")):
                expr = re.sub(r"\n[ \t]*>", "\n", expr)
        out.append(("$$" + _math_core(expr) + "$$", m[0]))
    return out


def _lost_block_text(norm_blk, raw_src, tr_pairs):
    """一条「译文中丢失/被改写」的显示式 → 消息文本：源侧逐字 + 译侧最接近的一条。"""
    shown = " ".join(raw_src.split())[:90]
    best, best_r = None, 0.0
    for tnorm, traw in tr_pairs:
        r = difflib.SequenceMatcher(None, norm_blk, tnorm).ratio()
        if r > best_r:
            best, best_r = traw, r
    if best is not None and best_r >= 0.5:
        shown += " ｜ 译侧最近块: " + " ".join(best.split())[:90]
    return shown


def _flatten_math(body):
    """仅供交付覆盖普查使用。翻译门控按公式边界配对，不能查全文子串。"""
    s = "\n".join(re.sub(r"^\s*>?\s*", "", ln) for ln in body.split("\n"))
    s = _SPACING_RE.sub("", _strip_text_bodies(s))
    return re.sub(r"\$+", "", re.sub(r"\s+", "", s))


# 只有一个控制词的行内式（`$\circ$` / `$\times$` / `$\otimes$`）= 把**符号本身当名词**指代，
# 不是被砍半截的表达式：真截断必然连着剩下的操作数（`$f(xy) = $`、`$a \in$`）。
_OP_ONLY_RE = re.compile(r"^\$\\([A-Za-z]+)\$$")

# 运算符的**印面字形**：OCR 文字层常把 `\cdot` 打成裸 `·`、`\times` 打成 `×`，
# 「源侧数学里有 `\cdot`」这条豁免随之失效（abstract-algebra ch1/0007 实测：印面
# 「Our usual multiplication · is a different operation」进文字层是 U+00B7，全文
# 从未出现 `\cdot`）。故同一运算符还要认它的 Unicode 写法。
# 🔴 只在「整条行内式就一个运算符」时启用，且字形必须在源文里真实出现；凭空造一个
# 源文里连字形都没有的符号仍会被报。字形只列单码位字符，不做多字符拼接比较。
_OP_GLYPHS = {
    "cdot": "·⋅∙", "cdotp": "·", "bullet": "•",
    "times": "×", "rtimes": "⋉", "lefttimes": "⋊",
    "div": "÷", "ast": "∗", "star": "⋆", "circ": "∘",
    "oplus": "⊕", "ominus": "⊖", "oslash": "⊘", "otimes": "⊗",
    "pm": "±", "mp": "∓",
    "le": "≤", "leq": "≤", "ge": "≥", "geq": "≥",
    "ne": "≠", "neq": "≠", "equiv": "≡", "cong": "≅",
    "sim": "∼~", "simeq": "≃", "approx": "≈", "asymp": "≍",
    "propto": "∝", "ll": "≪", "gg": "≫",
    "in": "∈", "notin": "∉", "ni": "∋", "mid": "∣|", "nmid": "∤",
    "subset": "⊂", "subseteq": "⊆", "supset": "⊃", "supseteq": "⊇",
    "sqsubset": "⊏", "sqsubseteq": "⊑",
    "to": "→", "rightarrow": "→", "leftarrow": "←", "leftrightarrow": "↔",
    "mapsto": "↦", "implies": "⇒", "iff": "⇔",
    "perp": "⊥", "parallel": "∥", "smile": "⌣", "frown": "⌢",
    "cup": "∪", "cap": "∩", "setminus": "∖",
    "wedge": "∧", "vee": "∨", "land": "∧", "lor": "∨",
}


def _op_named_in_source(span, src_body):
    r"""「只有一个运算符」的行内式且该运算符在源文里在账 → 视为指代符号，不报。

    实测（abstract-algebra ch1/0017_desc_D8）：源书把复合运算印在散文列举里
    「$+,-,\cdot,$ and ∘」，OCR 文字层把它打坏成 `$^ \circ$` / `$^{\circ}$` → 判据 10 的
    「源文逐字有此式」豁免失效，而译文规范写的 `$\circ$` 被当成半截式（两处）。
    豁免收窄到「符号在源侧数学里在账（命令名或印面字形任一）」，故凭空造一个源文
    既无命令又无字形的符号仍会被报。
    """
    m = _OP_ONLY_RE.match(span)
    if not m:
        return False
    name = m.group(1)
    return name in re.findall(r"\\([A-Za-z]+)|\\.", src_body) or any(
        g in src_body for g in _OP_GLYPHS.get(name, ""))


_ATOM = r"(?:\\[A-Za-z]+|\\.|[^{}\\])"
_SCRIPT_BRACE = re.compile(r"([_^])\{(" + _ATOM + r")\}")
_SCRIPT = re.compile(r"[_^](?:\{(?:[^{}]|\{[^{}]*\})*\}|" + _ATOM + r")")
_RELATION = re.compile(
    r"!=|[<>]=?|[=≤≥≠∈∉]|\\(?:leq?|geq?|neq?|in|notin|subseteq|supseteq|equiv)(?![a-zA-Z])")
_FENCE = re.compile(r"\\(?:\||[lr]?Vert\b)|\|")
_VARIABLE = re.compile(r"(?:[a-zA-Z]|\\[A-Za-z]+)(?:[_^]\w)?")
_SIMPLE_RHS = re.compile(r"-?(?:\d+(?:\.\d+)?|[a-zA-Z]|\\[A-Za-z]+)(?:[+-]\d+)?")
_ORDINAL = re.compile(r"(.+)\^\{(?:\\(?:mathrm|text)\{th\}|th)\}")
_NAMED_CALL = re.compile(r"\\(?:operatorname|mathrm)\{([a-zA-Z]+)\}\(([a-zA-Z])\)")
_SHIFT = re.compile(r"\[([+-]?\d+)\]")
_MAP_ARROW = re.compile(
    r"\\(?:(?:stackrel|overset)\{(?:\\[a-zA-Z]+|[a-zA-Z])\}\{\\(?:long)?rightarrow\}"
    r"|xrightarrow\{(?:\\[a-zA-Z]+|[a-zA-Z])\}|(?:(?:long)?rightarrow|to)(?![a-zA-Z]))\s*")
_SIGN = {">": r"正(?:数|的)?|大于\s*0|positive", "<": r"负(?:数|的)?|小于\s*0|negative",
         "=": r"零|0|zero", r"\ne": r"非零|不为\s*0|nonzero"}


def _unbrace_script(match):
    r"""去掉单原子括号时保留控制词边界，例如 C^{\cdot}s 与 C^\cdot s。"""
    atom = match[2]
    following = match.string[match.end():match.end() + 1]
    if re.fullmatch(r"\\[A-Za-z]+", atom) and re.match(r"[A-Za-z]", following):
        atom += " "
    return match[1] + atom


def _inline_key(core):
    """只在行内对应判断中允许 x_i / x_{i} 等等价写法。"""
    core = re.sub(r"\\ast(?![A-Za-z]) ?", "*", core)
    core = re.sub(r"\\varnothing(?![A-Za-z])", r"\\emptyset", core)
    core = re.sub(r"\\var(Gamma|Delta|Theta|Lambda|Xi|Pi|Sigma|Upsilon|Phi|Psi|Omega)(?![a-zA-Z])", r"\\\1", core)
    core = re.sub(r"\\(le|ge|ne)q(?![A-Za-z])", r"\\\1", core)
    # 上标位置的 \bullet 与 \cdot 是同一个「点记号」（链复形/上同调体例），
    # 源译各自选用不算内容不一致（2026-12-27 Etingof ch1 0010 实测）。
    # 只换命令，保留复合上标和外层分组。括号由单原子规则成对去掉。
    core = re.sub(r"(\^\{?)\\bullet(?![A-Za-z])", r"\1\\cdot", core)
    return _SCRIPT_BRACE.sub(_unbrace_script, core)


def _inline_pairs(body):
    """与公式检查共用定界规则，保留原始表达式和从 0 开始的行号。"""
    return [(_math_core(expr), "$" + expr + "$", ln - 1)
            for ln, block, expr in iter_math_fragments(body) if not block]


def _sign_in_prose(lhs, op, text):
    """关联到同一变量，别让另一变量的「为正」掩盖缺失的条件。"""
    if op not in _SIGN or not re.fullmatch(r"[a-zA-Z]|\\[a-zA-Z]+", lhs):
        return False
    var = r"(?<![a-zA-Z\\])\$?" + re.escape(lhs) + r"\$?(?![a-zA-Z])"
    word = "(?:" + _SIGN[op] + ")"
    return bool(re.search(var + r"\s*(?:在[^$。，\n]{1,8})?(?:是|为|是一个|is )?\s*" + word +
                          "|" + word + r"(?:的)?\s*" + var, text))


def _inline_change(a, b):
    """只判定可定位到同一主体的变动。拆分、合并和复杂改述另列复核。"""
    if a == b:
        return None
    calls = [_NAMED_CALL.fullmatch(x) for x in (a, b)]
    if all(calls) and calls[0][1] == calls[1][1] and calls[0][2] != calls[1][2]:
        return "算子参数"
    # 同一串映射可加箭头标注。仅为了比较移位而折叠标注，不能用来抵消原式。
    if "[" in a and "[" in b:
        def map_shape(expr):
            # 箭头后的控制词分隔空格有时因标注的大括号消失，不能连带合并相邻字母。
            expr = _MAP_ARROW.sub("→", expr).replace(r"\mathrm{", r"\operatorname{")
            return _SHIFT.sub("[]", expr)
        left, right = _SHIFT.findall(a), _SHIFT.findall(b)
        if (len(left) == len(right) == 1
                and left[0].lstrip("+") != right[0].lstrip("+")
                and map_shape(a) == map_shape(b)):
            return "方括号内整数或移位符号"
    if _FENCE.sub("", a) == _FENCE.sub("", b):
        return "范数或绝对值边界"
    if a.rstrip("!") == b.rstrip("!"):
        return "阶乘"
    # 相同指数、同一位置的整数底数发生替换（2^n → 27^n）。
    # 不把 2x^n 之类的系数、下标或数字的尾部当成底数。
    powers = [re.fullmatch(r"([1-9]\d*|0)(\^.+)", expr) for expr in (a, b)]
    if all(powers) and powers[0][2] == powers[1][2]:
        return "幂底数"
    base = _SCRIPT.sub("", a)
    # 控制词与相邻字母粘连也会改变上标，例如 C^\cdot s → C^\cdots。
    if (base and (base == _SCRIPT.sub("", b) or a.replace(" ", "") == b.replace(" ", ""))
            and _SCRIPT.findall(a) != _SCRIPT.findall(b)):
        return "上下标"
    if (_RELATION.findall(a) != _RELATION.findall(b) and
            _RELATION.sub("=", a).replace(" ", "") == _RELATION.sub("=", b).replace(" ", "")):
        return "关系符"
    # 同一等式左右结构均不变，只有右端一个数值变化（如 u_n+3 → u_n+4）。
    if a.count("=") == b.count("=") == 1:
        lhs, rhs = a.split("=")
        other_lhs, other_rhs = b.split("=")
        if lhs and lhs == other_lhs and rhs != other_rhs:
            aa = re.split(r"(\d+(?:\.\d+)?)", rhs)
            bb = re.split(r"(\d+(?:\.\d+)?)", other_rhs)
            if (aa[::2] == bb[::2] and len(aa) == len(bb)
                    and sum(x != y for x, y in zip(aa, bb)) == 1):
                return "关系式右端数值"
    left, right = _RELATION.search(a), _RELATION.search(b)
    if (left and right and left.start() and left[0] == right[0]
            and a[:left.start()] == b[:right.start()]
            and _SIMPLE_RHS.fullmatch(a[left.end():].strip())
            and _SIMPLE_RHS.fullmatch(b[right.end():].strip())):
        return "关系式右端"
    return None


def _missing_condition(key, nearby, target, extra):
    """仅剩变量或整个简单条件消失。若两边拆开出现在译文里，改由人工复核。"""
    rel = _RELATION.search(key)
    if not rel:
        return False
    lhs, rhs = key[:rel.start()], key[rel.end():].strip()
    if not (_VARIABLE.fullmatch(lhs) and _SIMPLE_RHS.fullmatch(rhs)):
        return False
    if any(key == k for k, _, _ in target):
        return False  # 重复提及次数有差异，另列复核
    # $a \in P$ 常译成「$P$ 的元素 $a$」，换行和语序都可能不同。
    operands = {k for k, _, _ in extra}
    if {lhs, rhs} <= operands or (rel[0] == r"\in" and lhs in operands and rhs in nearby):
        return False
    # 同一等式链中的首尾项，或把条件移进更长的公式，仅作复核。
    for k in operands:
        if (rel[0] == "=" and k.startswith(lhs + "=") and k.endswith("=" + rhs)
                or key in re.split(r"[,\[\]]|\\mid\s*", k)
                or key in re.split(r"=", k)):
            return False
    if rel[0] == "=" and rhs in operands and lhs in nearby and "为" in nearby:
        return False
    if rel[0] == r"\in" and re.search(re.escape("$" + rhs + "$") + r"\s*中(?:的)?元素", nearby):
        return False
    if rel[0] in ("<", ">") and re.search(
            (r"小于" if rel[0] == "<" else r"大于") + r"\s*\$?" + re.escape(rhs)
            + r"\$?\s*的[\u4e00-\u9fff]", nearby):
        # 如「小于 z 的素因子」可能以名词代替变量，只能复核。
        return False
    # 只查同一分句中的文字改述。旁句中无关的 0 不能证明 x>0 仍在。
    def operand(m):
        term = _inline_key(_math_core(m[0][1:-1]))
        return term if term in (lhs, rhs) else " "

    prose = _INLINE_RE.sub(operand, nearby)
    for clause in re.split(r"[。\n；;！？]", prose):
        if lhs in clause and (rhs in clause or re.search(
                r"等于|属于|趋于|大于|小于|非零|为零|取值|有限|不超过|至少", clause)):
            return False
    return True


def _contextual_change(reason, raw, translated, sentence, target_line):
    """检查是否有移到公式外的否定、序数或标点。仅进入复核，不能证明二者等价。"""
    expr = re.escape(raw)
    if reason == "关系符":
        ops = [_RELATION.findall(_inline_key(x)) for x in (raw, translated)]
        if any(len(xs) != 1 for xs in ops) or {xs[0] for xs in ops} not in (
                {"=", r"\ne"}, {"<", r"\ge"}, {">", r"\le"}, {r"\in", r"\notin"}):
            return False
        return bool(re.search(r"(?:\bnot have|\bother than|\bexcept)\s+" + expr + "|" +
                              expr + r"\s+for no\b", sentence, re.I))
    if reason == "阶乘":
        return bool(re.search(r"\\,\s*!\s*\$$", raw) and translated + "！" in target_line)
    if reason == "范数或绝对值边界":
        return bool(re.search(r"norm of\s*" + expr, sentence, re.I))
    if reason == "上下标":
        ordinal = _ORDINAL.fullmatch(raw[1:-1].replace(" ", ""))
        return (bool(ordinal and ordinal[1] == translated[1:-1].strip())
                or raw + "'s" in sentence)
    return False


def _inline_deltas(source, target, src_body, tr_body, fname, review):
    """先匹配完整式，允许语序调换。同式多次出现时优先匹配相邻行。"""
    src = [(_inline_key(k), raw, pos) for k, raw, pos in source if k]
    tgt = [(_inline_key(k), raw, pos) for k, raw, pos in target if k]
    # 先保留同一行的完全匹配，避免前面删去的 x 抢走后面另一句的 x。
    anchors = defaultdict(Counter)
    local = Counter((key, pos) for key, _, pos in tgt)
    unmatched = []
    for row in src:
        loc = row[0], row[2]
        if local[loc]:
            local[loc] -= 1
            anchors[row[2]][row[2]] += 1
        else:
            unmatched.append(row)
    if not unmatched:
        return []
    matches = defaultdict(list)
    for row in tgt:
        loc = row[0], row[2]
        if local[loc]:
            matches[row[0]].append(row)
            local[loc] -= 1
    missing = []
    for key, raw, line in unmatched:
        pool = matches[key]
        if pool:
            hit = min(pool, key=lambda row: abs(row[2] - line))
            pool.remove(hit)
            if hit[2] >= 0:
                anchors[line][hit[2]] += 1
        else:
            missing.append((key, raw, line))
    extra = [row for pool in matches.values() for row in pool]
    changes, uncertain = [], []
    lines = tr_body.splitlines()
    src_lines = src_body.splitlines()
    for key, raw, line in missing:
        # 用同一句中已精确配对的公式定位译行，容纳换行、插段和条目换序。
        rows = anchors[line].most_common(2)
        center = rows[0][0] if rows and (len(rows) == 1 or rows[0][1] > rows[1][1]) else line
        nearby = "\n".join(lines[max(center - 1, 0):center + 2])
        # x_i 和 x_j 可合并成 $x_i,x_j$。仅完整的列表项或关系式操作数可作旁证。
        # 不把 $x=y^2$ 的前缀当成 $x=y$。
        if any(key in k.split(",") or key in re.split(r"\\(?:notin|in)(?![a-zA-Z])\s*", k)
               for k, _, pos in extra if abs(pos - center) <= 1):
            uncertain.append(raw)
            continue
        # 仅有一对余项时允许跨行。多对余项要求最近行只有一个同主体候选。
        candidates = []
        for i, (other, _, pos) in enumerate(extra):
            if abs(pos - center) <= 1 or len(missing) == len(extra) == 1:
                reason = _inline_change(key, other)
                if reason:
                    candidates.append((abs(pos - center), i, reason))
        if candidates:
            candidates.sort()
            if len(candidates) == 1 or candidates[0][0] < candidates[1][0]:
                _, i, reason = candidates[0]
                _, text, pos = extra.pop(i)
                if _contextual_change(reason, raw, text, src_lines[line], lines[pos] if pos >= 0 else ""):
                    uncertain.append(f"{raw} → {text}")
                else:
                    changes.append(f"{reason} {raw} → {text}")
                continue
        rel = _RELATION.search(key)
        if rel and key[rel.end():].strip() == "0" and _sign_in_prose(key[:rel.start()], rel[0], nearby):
            continue
        if _missing_condition(key, nearby, tgt, extra):
            changes.append(f"条件缺失 {raw}")
        else:
            uncertain.append(raw)

    if review is not None and uncertain:
        review.append(f"单元 {fname} 行内公式需复核（拆分、改述或缺失）：{'；'.join(uncertain)}")
    if changes:
        return [f"单元 {fname} 行内公式内容不一致：{'；'.join(changes)}"]
    return []


def _math_content_problems(src_body, tr_body, fname, *, review=None, extra_displays=None):
    """判据 9/10。每个完整译式只能抵扣一次。保留原始公式作为诊断证据。"""
    out = []
    src_inline, tr_inline = _inline_pairs(src_body), _inline_pairs(tr_body)
    tr_pairs = _norm_display_pairs(tr_body)
    blocks = Counter(blk for blk, _ in tr_pairs)
    # 优先留给原有行内式。否则一份译文会同时为行内式和显示式作证。
    spare = Counter(k for k, _, _ in tr_inline) - Counter(k for k, _, _ in src_inline)
    moved = Counter()
    lost = []
    src_pairs = _norm_display_pairs(src_body)
    for blk, raw in src_pairs:
        core = blk[2:-2]
        if blocks[blk]:
            blocks[blk] -= 1
        elif core and moved[core] < spare[core]:
            moved[core] += 1
        else:
            lost.append(_lost_block_text(blk, raw, tr_pairs))
    if lost:
        out.append("单元 %s 显示公式在译文里丢失/被改写（须逐字节照抄源）：%s"
                   % (fname, "；".join(lost)))

    # 悬空判据按源式原文取证。删去 \text 或上下标的括号会把完整公式误判为残式。
    attested = {re.sub(r"\s+", "", raw) for _, raw, _ in src_inline}
    dang = [raw for _, raw, _ in tr_inline
            if _DANGLING_RE.search(raw[1:-1].rstrip())
            and not re.search(r"\^\s*\\cdot\s*$", raw[1:-1])
            and re.sub(r"\s+", "", raw) not in attested
            and not _op_named_in_source("$" + raw[1:-1].strip() + "$", src_body)]
    if dang:
        out.append("单元 %s 行内公式被截断（以悬空运算符收尾且源文无此式）：%s"
                   % (fname, "；".join(dang[:4])))

    available = []
    for row in tr_inline:
        if moved[row[0]]:
            moved[row[0]] -= 1
        else:
            available.append(row)
    for blk, raw in tr_pairs:
        if blocks[blk]:
            blocks[blk] -= 1
            available.append((blk[2:-2], raw, -1))
    # 已匹配的源行内式可能移到显示块。只审查核销后仍多出的显示式。
    inline_needed = Counter(_inline_key(k) for k, _, _ in src_inline)
    inline_needed.subtract(_inline_key(k) for k, _, pos in available if pos >= 0)
    source_keys = {_inline_key(k) for k, _, _ in src_inline}
    source_keys.update(_inline_key(k[2:-2]) for k, _ in src_pairs)
    for core, raw, pos in available:
        if pos != -1:
            continue
        key = _inline_key(core)
        if inline_needed[key] > 0:
            inline_needed[key] -= 1
            continue
        # 同一对简单操作数上的互斥关系。其余增补可能源自拆式，保留原式供复核。
        match = _RELATION.search(key)
        if match and key not in source_keys:
            lhs, rhs = key[:match.start()], key[match.end():]
            opposite = {"<": (">", "=", r"\ge", "≥"), ">": ("<", "=", r"\le", "≤"),
                        "=": ("<", ">", r"\ne", "≠"), r"\ne": ("=",), "≠": ("=",),
                        r"\ge": ("<",), r"\le": (">",), "≥": ("<",), "≤": (">",)}
            if (_VARIABLE.fullmatch(lhs) and _SIMPLE_RHS.fullmatch(rhs.strip())
                    and any(lhs + op + rhs in source_keys for op in opposite.get(match[0], ()))):
                out.append(f"单元 {fname} 译文新增与源文矛盾的显示公式：{raw}")
                continue
        if extra_displays is not None and key:
            extra_displays.append(key)
        if review is not None:
            review.append(f"单元 {fname} 译文额外显示公式需复核：{raw}")
    out.extend(_inline_deltas(src_inline, available, src_body, tr_body, fname, review))
    return out


def _borrowed_displays(records, extras):
    """未被本单元源文解释的一组新增公式，又在相邻条目出现。"""
    errors = []
    for i, (unit, _, _) in enumerate(records):
        keys = set(extras.get(unit["file"], ()))
        if not keys:
            continue
        # 标题壳不占邻居名额。允许跨过一条引言。
        for j in range(max(0, i-2), min(len(records), i+3)):
            if j == i:
                continue
            other, _, body = records[j]
            repeated = keys.intersection(_inline_key(k[2:-2]) for k, _ in _norm_display_pairs(body))
            if len(repeated) >= 2 or (len(keys) >= 2 and any(len(k) >= 40 for k in repeated)):
                errors.append(f"单元 {unit['file']} 译文新增多条显示公式，和 {other['file']} "
                              f"重复，疑似跨单元收录：{max(repeated, key=lambda s: (len(s), s))[:90]}")
                break
    return errors


def _labels(body, *, exercise_key=None, numbered_set=False, proof_refs=None):
    """粗体标签内部的条目编号集合（只认标签内，不认正文里的数字编号）。

    🔴 先掩掉全部数学再取粗体段（2026-10-22 real-analysis ch4/0031、ch8/0005 实测）：
    泛函分析里 `$X^{**}$` / `j_{**}` 双对偶记号自带字面 `**`，`_BOLD_RE` 会把它们
    当粗体定界符，两段杂散 `**` 跨数学配对后，会把夹在中间的交叉引用编号（如
    "4.10"）提成伪条目号——且只随源/译**语序不同**而分叉（EN "by Corollary 4.10"
    在句末、CN "由推论 4.10" 在 `j_{**}` 之前 → 译文多抓一个 4.10），造成假 FAIL。
    真正的粗体标签（`**定理 4.15**`）从不落在 `$…$`/`$$…$$` 内部，故掩码数学
    **只消除假阳、不可能藏真缺陷**。掩码口径与 `_has_prose` 逐字一致。
    """
    s = re.sub(r"\$\$[\s\S]*?\$\$", " ", body)
    s = re.sub(r"\$[^$\n]*\$", " ", s)
    out = set()
    # 裸序号只认单级练习单元的首行；绝不能将正文列表的 1. 当成条目号。
    if re.fullmatch(r"\d+[a-z]?", str(exercise_key)):
        head = _EXERCISE_HEAD.match(s)
        if head:
            out.add(head[1])
    for m in _BOLD_RE.finditer(s):
        label = re.sub(r"\[[^\]]*\]", "", m[1])
        n = (_SINGLE_IN_LABEL.match(label) or _NUMBER_FIRST.match(label)
             or _NUM_IN_LABEL_RE.search(label))
        # 译文可为裸 Exercises 补注所属节；源文明确写 Problem Set N 时才核对该节号。
        if not n and numbered_set:
            n = _SET_SECTION.match(label)
        proof = _PROOF_TITLE.search(label)
        # “Proof of Theorem 2.1” 只引用定理；“3.2 Proof of …” 自身仍有编号。
        if proof and proof_refs is not None:
            proof_refs.update(_PROOF_NUMBER.findall(label))
        if n and (not proof or n.start(1) < proof.start()):
            out.add(n[1].replace("–", "-"))
    return sorted(out)


def _has_prose(body):
    """True when the unit carries natural-language text worth translating.

    "未翻译" can only be judged on prose: a pure-formula unit (`$y \\in \\Re$`)
    or a pure-image unit is *correctly* byte-identical in both languages, so
    flagging it is a false positive.  All math ($$...$$ and $...$) is masked
    out first; whatever visible text remains decides.
    """
    s = re.sub(r"\$\$[\s\S]*?\$\$", " ", body)
    s = re.sub(r"\$[^$\n]*\$", " ", s)
    for ln in s.split("\n"):
        t = ln.strip()
        if not t:
            continue
        if "<img" in t or "<div" in t or "</div>" in t or t.startswith("<!--"):
            continue
        return True
    return False


def _hash_text(text):
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def _read_body(path):
    """读单元正文（去掉首行标记）——复用 ``gate_units._read_unit``，不重复实现。"""
    _mark, _uid, _utype, _key, body, _h = _gate._read_unit(path)
    return body or ""


def _collect(body, rx):
    return sorted(set(rx.findall(body)))


# 🔴 字段集合含**契约登记**（tags/images/content/ntype），不只标识四件套
# （2026-10-28 Modern Robotics ch8 实测）：源侧按印面把 `8.99–8.102` 归还给 0038 后，
# 译侧 0037 记录仍挂着这 4 式 → gate 读**该单元自己的** manifest 期望值，报「缺编号公式」，
# 而判据 2 比的是**该单元正文**的 tag 集合（两侧正文本就一致）→ parity 全绿、译侧 gate 红。
# 「契约漂移」只有比记录本身才看得见。全库 33,649 个配对单元普查：这 4 个字段
# 除该 1 处外源/译恒等，故纳入判据不会产生新的假阳。
PAIR_FIELDS = ("id", "type", "key", "name", "tags", "images", "content", "ntype")


def pair_units(su, tu):
    """把源/译两侧的 manifest 单元记录**按 `file` 配对**。返回 (problems, pairs)。

    🔴 判据本体（第 1 项）不住在 `check_chapter_parity` 里而先拆成纯函数，是因为
    「按下标 zip 配对」这个错法只有拿真实清单才能证伪——zip 版在 Kreyszig 泛函分析
    ch4 报出 26 行「字段不一致」全是假阳（该章两侧字段本就全等），而它跳过的正是
    该比的那一对。本函数还负责把三种真缺陷分开报清：**漏译**（源有译无）、**多余/改名**
    （译有源无）、**顺序分叉**（集合相同而次序不同：`merge_units` 各按自己那侧的
    `units` 次序拼接，源/译交付 md 的阅读顺序会不一样）。同名单元重复使配对失去唯一性，
    单独报出且**不再按位置猜测**。
    """
    problems = []
    if len(su) != len(tu):
        problems.append("单元数不一致：源 %d / 译 %d（漏译或多余单元）" % (len(su), len(tu)))
    su_files = [str(u.get("file") or "") for u in su]
    tu_files = [str(u.get("file") or "") for u in tu]

    def _by_file(units, side):
        by_file, dups = {}, []
        for u in units:
            fname = str(u.get("file") or "")
            if fname in by_file:
                dups.append(fname)
            else:
                by_file[fname] = u
        for fname in sorted(set(dups)):
            problems.append("%s侧 manifest 单元文件名重复：%s（同名下无法按文件配对）"
                            % (side, fname))
        return by_file

    src_by, tgt_by = _by_file(su, "源"), _by_file(tu, "译")
    only_src = sorted(set(src_by) - set(tgt_by))
    only_tgt = sorted(set(tgt_by) - set(src_by))
    if only_src:
        problems.append("源侧 %d 个单元无对应译文（漏译）：%s"
                        % (len(only_src), ", ".join(only_src[:8])
                           + (" …" if len(only_src) > 8 else "")))
    if only_tgt:
        problems.append("译侧 %d 个单元在源侧无据（多余 / 改名）：%s"
                        % (len(only_tgt), ", ".join(only_tgt[:8])
                           + (" …" if len(only_tgt) > 8 else "")))

    pairs = []
    for fname in su_files:                        # 按源侧登记顺序逐单元裁决
        a, b = src_by.get(fname), tgt_by.get(fname)
        if a is None or b is None:
            continue                               # 缺对已由上面两条报出
        if (a.get("merge") is False) != (b.get("merge") is False):
            problems.append(f"单元 {fname} 源译 merge 开关不一致，实际入稿范围不同")
        for fld in PAIR_FIELDS:
            if str(a.get(fld) or "") != str(b.get(fld) or ""):
                problems.append("单元 %s %s 不一致：源 %r / 译 %r"
                                % (fname, fld, a.get(fld), b.get(fld)))
                break
        pairs.append((a, b))
    if not (only_src or only_tgt) \
            and len(set(su_files)) == len(su_files) and len(set(tu_files)) == len(tu_files) \
            and su_files != tu_files:
        _nd = sum(1 for x, y in zip(su_files, tu_files) if x != y)
        problems.append("两侧 manifest 的单元**顺序**不同（%d/%d 个位置的文件名不一致）——"
                        "`merge_units` 各按自己那侧的顺序拼接，源/译交付 md 的阅读顺序会分叉；"
                        "须把一侧的 `units` 数组次序改回另一侧（正文不动）"
                        % (_nd, len(su_files)))
    return problems, pairs


def check_chapter_parity(ext, ch_key, *, review=None, target=None):
    """比对单章源单元与翻译单元。返回 (ok, problems)。"""
    prime_chapter_kinds(ext)  # 被当库调用时同样保证补篇/附录目录名正确
    src_dir = os.path.join(ext, _ac.OUT_DIR_NAME, SRC_SUB, unit_dir_name(ch_key))
    smp = Path(src_dir) / "manifest.json"
    if not smp.exists():
        return False, [f"{chapter_label(ch_key)} 源 manifest.json 缺失"]
    src = json.loads(smp.read_text(encoding="utf-8-sig"))
    problems = []
    try:
        required = targets(src.get("language"))
    except ValueError as exc:
        return False, [str(exc)]
    if target is not None:
        if target not in required:
            return False, [f"{chapter_label(ch_key)} 不需要 {target} 译稿"]
        required = (target,)
    for lang in required:
        notes = [] if review is not None else None
        ok, messages = _check_target(ext, ch_key, src_dir, lang, review=notes)
        if notes:
            review.extend(f"[{lang}] {note}" for note in notes)
        if not ok:
            problems.extend([f"[{lang}] {m}" for m in messages])
    return (False, problems) if problems else (True, [f"{chapter_label(ch_key)} 翻译同构通过"])


def _check_target(ext, ch_key, src_dir, lang, *, review=None):
    tgt_dir = os.path.join(ext, _ac.OUT_DIR_NAME, units_for(lang), unit_dir_name(ch_key))
    problems = []
    if not os.path.isdir(tgt_dir):
        return False, [f"{chapter_label(ch_key)} 缺 {units_for(lang)} 目录（先跑 init_translate_units.py 初始化清单）。"]
    smp, tmp = (os.path.join(d, "manifest.json") for d in (src_dir, tgt_dir))
    if not (os.path.exists(smp) and os.path.exists(tmp)):
        return False, ["%s 源/译 manifest.json 缺失。" % chapter_label(ch_key)]
    with open(smp, encoding="utf-8-sig") as f:
        src_m = json.load(f)
    with open(tmp, encoding="utf-8-sig") as f:
        tgt_m = json.load(f)
    if tgt_m.get("language") != lang:
        return False, [f"{tgt_dir} 清单语言与目标语言不符"]
    su, tu = src_m.get("units") or [], tgt_m.get("units") or []

    if not all(isinstance(rows, list) and rows for rows in (su, tu)):
        return False, [f"{chapter_label(ch_key)} 源译清单均须包含非空 units 列表"]

    # 1) 单元配对 + 字段一致（判据本体 = `pair_units`，负向测试见其文档）
    _pair_problems, pairs = pair_units(su, tu)
    problems.extend(_pair_problems)
    translated = []
    extra_displays = defaultdict(list)

    for a, b in pairs:
        sp = os.path.join(src_dir, a["file"])
        tp = os.path.join(tgt_dir, b["file"])
        if not (os.path.exists(sp) and os.path.exists(tp)):
            problems.append("单元 %s 文件缺失（源/译之一不存在）" % a["file"])
            continue
        if _gate._read_unit(tp)[0] != "DONE":
            problems.append(f"{b['file']} 译文尚未完成")
        sb, tb = _read_body(sp), _read_body(tp)
        utype = a.get("type")
        if utype == "chapter" and a.get("merge") is not False and b.get("merge") is not False:
            for label, text in (("源", sb), ("译", tb)):
                if issue := chapter_heading_issue(text, ch_key):
                    problems.append(f"单元 {a['file']} {label}文{issue}")
            def introduction(text):
                tail = text.strip().partition("\n")[2]
                return "\n".join(line for line in tail.splitlines()
                                 if not line.strip().startswith(("#", "---")))
            source_intro, target_intro = introduction(sb), introduction(tb)
            if _has_prose(source_intro) and not _has_prose(target_intro):
                problems.append(f"单元 {a['file']} 译文章标题后的导言缺失")
        if (a.get("merge") is not False and b.get("merge") is not False
                and utype in ("item", "exercise", "desc")):
            translated.append((a, sb, tb))

        # 11) 首行标记 ↔ 本侧 manifest 记录（两侧各判一次；判据理由见 marker_manifest_mismatch）
        for _rec, _p, _side in ((a, sp, "源"), (b, tp, "译")):
            _mm = marker_manifest_mismatch(_p, _rec, _side)
            if _mm:
                problems.append("单元 %s %s（可用 tools/sync_translate_markers.py 复位）"
                                % (a["file"], _mm))

        # 7) 未翻译残留（仅对该翻译的散文：纯公式 / 纯图单元译文与源文一致是正确的）
        if utype in ("item", "desc") and sb.strip() and tb.strip() \
                and _has_prose(sb) \
                and _hash_text(sb.rstrip("\n")) == _hash_text(tb.rstrip("\n")):
            problems.append("单元 %s 译文与源文完全相同（未翻译）" % a["file"])

        # 8) 英文残留（半截翻译：标签/证明散文仍是英文，哈希对账抓不住）
        if lang == "en" and utype in ("item", "desc", "exercise") and tb.strip():
            if _quality.source_language_problems(tb, "en"):
                problems.append(f"单元 {a['file']} 英文译文正文含中文段落")
            if sb.strip() != tb.strip() and _quality.copied_prose(sb, tb):
                problems.append(f"单元 {a['file']} 英文译文照搬源文，仅标点、大小写或格式有变化")
        if lang == "cn" and utype in ("item", "desc", "exercise") and tb.strip():
            for p in _quality.english_residues(tb):
                problems.append("单元 %s 未翻译：%s" % (a["file"], p))

        # 9) / 10) 公式内容对账（纯函数，判据与负向测试见 _math_content_problems）
        problems.extend(_math_content_problems(sb, tb, a["file"], review=review,
                                               extra_displays=extra_displays[a["file"]]))

        # 2) \tag 一致
        st, tt = _collect(sb, _TAG_RE), _collect(tb, _TAG_RE)
        if st != tt:
            miss = [x for x in st if x not in tt]
            extra = [x for x in tt if x not in st]
            problems.append("单元 %s 公式序标不一致：缺 %s / 多 %s"
                            % (a["file"], miss or "-", extra or "-"))
        # 3) 图片一致
        si, ti = _collect(sb, _IMG_RE), _collect(tb, _IMG_RE)
        if si != ti:
            problems.append("单元 %s 图片不一致：源 %s / 译 %s" % (a["file"], si, ti))
        # 4) 节号一致（section 单元）
        if utype == "section":
            ss = _section_numbers(sb, a.get("key"))
            ts = _section_numbers(tb, b.get("key"))
            if ss != ts:
                problems.append("单元 %s 节号不一致：源 %s / 译 %s" % (a["file"], ss, ts))
        # 5) 编号项标签编号一致（item / exercise 单元）
        if utype in ("item", "exercise"):
            exercise_key = a.get("key") if utype == "exercise" else None
            src_refs, tr_refs = set(), set()
            sl = _labels(sb, exercise_key=exercise_key, proof_refs=src_refs)
            tl = _labels(tb, exercise_key=exercise_key, proof_refs=tr_refs,
                         numbered_set=bool(re.search(r"\*\*Problem Set\s+\d", sb, re.I)))
            # 引文移出粗体是排版差异。两边都给出了证明对象时，仍须核对是否改号。
            src_refs.difference_update(sl)
            tr_refs.difference_update(tl)
            if src_refs and tr_refs and src_refs != tr_refs:
                problems.append("单元 %s 证明标题引用编号不一致：源 %s / 译 %s"
                                % (a["file"], sorted(src_refs), sorted(tr_refs)))
            if sl != tl:
                problems.append("单元 %s 条目编号不一致：源 %s / 译 %s" % (a["file"], sl, tl))
        # 6) 源单元漂移（派生后源又被改 → 译文与源已不同步）。
        # 🔴 fail-closed：manifest 缺 src_hash 快照同样判不通过——没有快照漂移
        # 检测即失效，等于给「源未定稿就翻译」留旁路。
        src_now = _hash_text(sb.rstrip("\n"))
        recorded = b.get("src_hash")
        if not recorded:
            problems.append("单元 %s manifest 缺 src_hash 快照（重跑 init_translate_units "
                            "补齐；无快照 = 漂移检测失效 = 旁路）" % a["file"])
        elif recorded != src_now:
            problems.append("单元 %s 源单元已被修改（派生后漂移）——须按单向修复规则"
                            "先定稿源单元，再重新派生/同步翻译单元" % a["file"])

    problems.extend(translation_problems(translated, lang))
    problems.extend(_borrowed_displays(translated, extra_displays))
    if problems:
        return False, problems
    return True, ["%s 翻译同构通过：%d 个单元（tag / 图 / 节号 / 条目号 / 无漂移）"
                  % (chapter_label(ch_key), len(su))]


def main():
    show_review = "--review-inline" in sys.argv[1:]
    argv = [a for a in sys.argv[1:] if a != "--review-inline"]
    if not argv:
        print(__doc__)
        return 2
    ext = argv[0]
    # 🔴 kind 注册表必须先灌注：unit_dir_name / chapter_label 判据来自 chapter_map，
    # 未灌注时字母章一律回退成 appendixX → 补篇（supplementS）会被找成 appendixS，
    # 报「缺 units-translate 目录」假 FAIL，且该章同构校验形同虚设。
    prime_chapter_kinds(ext)
    try:
        chapters = [int(x) for x in argv[1:]]
    except ValueError:
        chapters = argv[1:]
    keys = [k for k in list_chapter_keys(ext)
            if not chapters or k in {str(c) for c in chapters}]
    if not keys:
        print("[check_translate_parity] 无章节可校验。")
        return 2
    all_ok = True
    for k in keys:
        review = [] if show_review else None
        ok, detail = check_chapter_parity(ext, k, review=review)
        for item in review or ():
            print(f"[REVIEW] {chapter_label(k)} {item}")
        if ok:
            print("[PASS] " + detail[0])
        else:
            all_ok = False
            print("[FAIL] %s 翻译同构未通过（%d 处）：" % (chapter_label(k), len(detail)))
            for d in detail[:40]:
                print("  - " + d)
            if len(detail) > 40:
                print("  … 另有 %d 处" % (len(detail) - 40))
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
