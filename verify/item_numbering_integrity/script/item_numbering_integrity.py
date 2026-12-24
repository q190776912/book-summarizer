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
import page_json
from lib.page_dir import resolve_page_dir

# 本层的语义 / 阈值 / --fix 范围 / 字节契约键 的权威说明见 verify/item_numbering_integrity/item_numbering_integrity.md（SSOT）；本文件仅含实现，勿在此复述叙事。
"""
item_numbering_integrity.py — B-LAYER (order 3): 缺号检测（忠于原文）。

权威检测落在 agent 写出的 .md 上，按 `ctx.config.ordinal` 决定的编号编排类型
（由 ConfigLoader 从 verify_config.json 读入，挂在 ctx.config，不依赖任何编排层透传）正确分组后，
对组内序号做首项/连续性检查。

md 内部的缺号默认是「硬 BLOCKING」（严格模式，不允许遗漏）：任何序号不连续
都会要求核对。很多书定理/引理类条目本就稀疏（如某章只有 `Lemma 2.5`），这些
经核对确认是书本身编号、非遗漏的，应在配置文件 `ignore` 中登记，以免误报。
配置 `strict: false` 才降级为非阻塞警示。硬阻塞也来自提取侧契约（若已接线）。
语义 / 分组 / 契约键等详见 verify/item_numbering_integrity/item_numbering_integrity.md（SSOT）。
"""
import json
import os
import re
import functools
from collections import defaultdict
from dataclasses import dataclass, field

from verify.script.base import VerifyLayer, LayerResult
from key_parse import sortkey, _canon_label, COMBINED_LABEL_KINDS
from lib.regexlib import SEP_TIGHT, SEP_SPLIT_RE
from verify_config import (ORDINAL_THREE_LEVEL, ORDINAL_APP, ORDINAL_APP2,
                           _LABEL_CANON)

# 与 audit_ignore.py 的 _EVIDENCE_TOKENS 对齐：ignore 理由含下列任一证据标记时，
# 视为 agent 已核对源书、确为共享计数器 / 作者稀疏编号（非真实缺项）。
_EVIDENCE_TOKENS = ("VERIFIED-SPARSE", "已核实跳号", "源书真实跳号", "sparse numbering")


def _load_evidenced_ignore(ext):
    """返回已附 VERIFIED-SPARSE 证据的 ignore 键集合（含 _norm_sep 形态），
    供 B 层 IGNORE-SUSPECT 与 audit_ignore.py 的 ACCEPTED 判定保持一致——
    已核实的稀疏跳号不再重复告警（未附证据的 ignore 仍照常告警，护栏不弱化）。
    """
    ev = set()
    if not ext or not os.path.isdir(ext):
        return ev
    for name in os.listdir(ext):
        if ((name.startswith("ignore_ch") or name.startswith("ignore_appendix"))
                and name.endswith(".json")):
            fp = os.path.join(ext, name)
            try:
                data = json.load(open(fp, encoding="utf-8"))
            except Exception:
                continue
            if isinstance(data, dict):
                for k, v in data.items():
                    reason = v if isinstance(v, str) else ""
                    if any(tok in reason for tok in _EVIDENCE_TOKENS):
                        ev.add(k)
                        ev.add(_norm_sep(k))
    vc = os.path.join(ext, "verify_config.json")
    if os.path.exists(vc):
        try:
            cfg = json.load(open(vc, encoding="utf-8"))
        except Exception:
            cfg = {}
        for field in ("ignore", "known_gaps", "ignore_keys"):
            for k in cfg.get(field, []) or []:
                if isinstance(k, dict):
                    for kk, vv in k.items():
                        if any(tok in str(vv) for tok in _EVIDENCE_TOKENS):
                            ev.add(kk)
                            ev.add(_norm_sep(kk))
    return ev


# Tail-check tolerance: source max minus md max beyond this is treated as a
# likely OCR phantom / alien-numbering and collapses to ONE summary warning
# instead of a per-number flood (same tolerance as the D-layer tail gap rule).
_TAIL_GAP_CAP = 5

# A bold **...** span. We parse the inner text to decide if it is a real item
# header (vs a citation like "**见 4.11-5**").
# 注意：inner 允许出现 '*'（如 $X^*$ 内的星号），否则带数学的标题会被整段拆断、
# 其编号解析不到 -> 误报「首项缺失」。约束改为「不跨行」([^\n])，仍由下一个 '**' 收尾。
_SPAN_RE = re.compile(r'\*\*([^\n]*?)\*\*')
_CITE_RE = re.compile(r'^[（(]*(见|由|根据|参考|参见|据|依照|按|Cf\.|cf\.)')
# 🔴 引用式 m3 守卫（集合论第三卷 ch3 实测）：m3 用 re.search 在 span 任意位置找
# 「类型词+编号」，会把块引用里的交叉参照「（2）由引理3.89 过渡．」误判成条目
# 引理3.89 的又一次出现 → 假「疑似幽灵重复节点」。m3 本意是「类型词前带命名/归因」
# （如「黎斯 (Riesz) 引理2.5-4」），其 label 前若是**引用动词直接贴着 label**
# （「由引理」「见定理」），则是引用而非条头。判据：label 之前的前缀，剥掉尾部
# 括号/空白后若以引用动词结尾 → 视为引用，拒绝复活。带归因括号的真条头（「黎斯
# (Riesz) 引理2.5-4」）前缀以 `) ` 收尾，不中此判据，照常保留。⚠️ 旧注释曾称
# 「（由 Banach）引理3.1」会「照常保留」，实测改前改后都是 None（由 m3 前段的
# 括号深度守卫处理），与本判据无关；已按实测更正，勿再据旧注释推断行为。
_CITE_VERB_TAIL_RE = re.compile(
    r'(?:见|由|根据|参考|参见|据|依照|按|利用|结合|借助|运用|使用|依据|基于|'
    r'通过|援引|参看|遵照|援用|Cf\.|cf\.)\s*[）)〕]?\s*$')
# 🔴 结构性兜底（2026-11-13 二轮审计）：光靠动词白名单永远追不完表外动词。
# 块引用里的交叉参照形态是「（N）+ 1~4 个汉字动词 + 紧贴 label」；真条头的
# 归因括号是「（Riesz）」「（由 Banach）」，括号里不是纯数字，故不中此判据。
_QUOTE_ITEM_TAIL_RE = re.compile(
    r'[（(]\s*\d+\s*[）)]\s*[\u4e00-\u9fff]{1,4}\s*$')

# 「(continued)」/「（续）」续部标记（2026-10-24 elements-of-large-sample-theory
# ch4/ch6 实测）：印面把被后续条目隔断的**同一条目**块续排时，续块条头沿用原编号
# （"Example 6.1.2 (continued)" / "例 6.1.2（续）"）——它不是该编号的又一次独立
# 出现，而是同一条目的延续。按普通条目计入，会在「把续部搬到印面正确位置」（Q 层
# ORDER_MISMATCH 的修法）之后必报「疑似幽灵重复节点」WARN：续部落到更大编号之后
# → last_pos 序倒挂 → 去重（保留首次）后单调 → 同标签同子块命中。凡条头文本含该
# 标记的出现记 continuation，幽灵重复的同号二现不计它（证明词开头的续部早已被
# _PROOF_RE 排除，与此正交互补；"Exercises (Sec. X), continued." 无编号，
# _parse_entry 直接返回 None，到不了这里）。
# 🔴 2026-10-27 同书 ch7 实测补充**收尾标记**：一条三块式长例会把首块之后的第二、
# 第三块分别冠以「（续）」与「（完）」/「(continued)」与「(concluded)」（本书
# §7.4 例 7.4.4："二项分布" / "二项分布（续）" / "二项分布（完）"）。「（完）」
# 同样是沿用原编号的延续块而非独立条目，漏收它会使 例7.4.4 的非续出现变成两次
# ⇒ 报假「同号二现 [4]」。故一并纳入 token 集（与 续/continued 同一口径）。
_CONT_MARK_RE = re.compile(
    r'[（(]\s*(?:continued|cont\.?|concluded|finished|续|完|完结|终)\s*[)）]',
    re.IGNORECASE)


def _is_continuation_head(inner, after=None):
    """条头文本是否为「(continued)/（续）」续部（沿用原编号的续块，非独立出现）。

    续部标记可写在**加粗内部**（"**例 6.1.2（续）**"，本书 ch4/ch6 实测）或**加粗
    之后的描述性题名**里（"**例 7.1.1** Poisson（续）。"，本书 ch7 §7.1 实测）——
    后者同样是原条目的延续、而非该编号的又一次独立出现。旧实现只扫加粗内部，会把
    后者漏判成普通条目：续部的大号/小号下沉因而趟开 `_split_restarting_windows`
    的重置切窗（主窗 [1,2,3,4] + 续窗 [1,4]），而 2、3 其实在主窗里真实存在，于是
    报硬 BLOCKING「缺号 2/3」。故此处连同加粗后的题名一并识别。
    `after` 取加粗后**同一行**的剩余文本，且只看到首个句子为止（遇句读截断），
    避免把行内正文里的无关括号误判成续部。
    """
    if _CONT_MARK_RE.search(inner or ""):
        return True
    if after:
        _tail = re.split(r'[。.!?！？\n]', after, maxsplit=1)[0]
        return bool(_CONT_MARK_RE.search(_tail))
    return False


def _is_block_start(txt, pos):
    """Return True iff a `**…**` span at `pos` is a *block-level* heading.

    Real item headings sit at the start of a content line (after optional
    leading whitespace) or inside a blockquote (a single `>` marker at the line
    start).  They are NEVER inline bolds embedded in prose, nor bullet-list
    items introduced by a list marker (`-` / `*` / `+`).  Treating inline or
    list-marker bolds as headings manufactures false entries — e.g. a
    LaTeX superscript `V^{**}` straddling a sentence, or a bullet term
    `- **1 型文法**` (a "type-1 grammar" concept, not the item `13.1.1`) — which
    then collide with genuine numbered items and trigger a spurious
    「疑似幽灵重复节点」 WARN.  Require block-level placement to keep only true
    heading spans."""
    # Walk back to the start of the CURRENT line (the last '\n' before pos), then
    # check that everything between the line start and the '**' is whitespace
    # (or a single '>' blockquote marker plus whitespace).
    line_start = txt.rfind('\n', 0, pos)
    line_start = 0 if line_start == -1 else line_start + 1
    segment = txt[line_start:pos]
    stripped = segment.strip()
    if stripped == '' or stripped == '>':
        return True
    return False


# 证明标题（"X.Y-Z 的证明" / "X.Y-Z Proof."）是证明小节，不是被定义的条目，
# 不得计入条目序列（既会污染缺号 present 集合，也会在顺序校验里制造伪回归）。
_PROOF_RE = re.compile(r'^(证明|的证明|proof|beweis|demonstration|dem\b)', re.IGNORECASE)
# 证明标题条目的**尾部**证明词（「N.M.K 定理 N.M.J 的证明。」/ '… Proof.'）：
# 专名/引用号在前、证明词收尾 → 该条目本身是印刷的证明项（Vakil 共享计数器
# 把「X 的证明」列为条目），不得按引用丢弃。
_PROOF_TAIL_RE = re.compile(r'(?:的证明|之证明|证明|proof)\s*[。.．]?\s*$', re.IGNORECASE)

# EXTRA-MENTION 收窄：下列「题集」类标签在正文 / 交叉引用中出现时，必为对
# consolidated 习题块的合法引用（练习 / 习题 / Problem / 问题 / Question 在 skill 设计里
# 从不作为契约条目登记，load_contract 对 exercise/problem 直接 return），非漏登记条目
# → 从提及桶剔除，避免误报。个别非题集的外部引用（如 Euclid 命题）由 per-book
# verify_config.json 的 mention_ignore 显式豁免。
_EXM_DROP_RE = re.compile(
    r'(练习|习题|Exercise|exercise|Problem|problem|问题|Question|question)\s*[\d.]+')

# 🔴 无标签习题序列的契约真值路由（2026-10-02 Katok 根治）。
#   印面把某些书的节后习题**不冠任何标签词**直接排成裸号条头：Katok《Modern
#   Theory》每节后段就是 `2.9.1.` / `2.9.2.` / `2.9.3.`（fitz 目视 + 契约
#   `book_structure/ch2.json` 里 §2.9 的三个 `type: "exercise"` 节点为证），
#   而该书条目计数器**跨类型共享且按节重启**（Definition 2.9.1 → Theorem 2.9.2
#   → … → Proposition 2.9.5，单一 ordinal 组、`separate_types` 未开）。
#   于是 md 里 `**Definition 2.9.1**` 与 `**2.9.1.**` 是**两条不同的印刷序列**，
#   却被现有的「按条头标签词路由 ex 窗」判据看成同一窗（裸号头没有标签词可读）
#   → 阅读顺序窗出现 同号二现 [1,2,3]，全书 81 条「疑似幽灵重复节点」WARN。
#   后果不是难看：该 WARN 正是 B 层用来区分「重复节点伪影」与「真条目错位
#   (BLOCKING 顺序错乱)」的那一支，把真序列碰撞说成伪影 = 错位信号被稀释。
#   修法 = 让**契约类型**（标签无关的真值）参与路由，但只作**候选**：条头无标签词而
#   该键在契约里登记为 exercise / problem 者，还要过一道「同号二现」碰撞判据
#   （`_resolve_bare_ex_candidates`）才真开窗。Weibel 类书每节只有一条 1..N 共享
#   计数器，裸号头 `**10.2.3（疏解…）**` 本身就是序列成员，抢先开窗会把主窗挖成
#   假缺号（跨书普查 2026-10-02：Weibel ch1–10 BLOCKING 0→79）。
#   `exercise_node_windows` 已按设计排除 `consolidated` 成堆块（writing-rules 规定
#   集中习题块不进总结，md 里本就没有）。
#   两道既有守卫照旧生效：`is_uncat` 合并计数器（Vakil）与
#   `exercise_shared_numbering`（Lee / Etingof）下**不得**另开窗，否则主窗假缺号。
def _norm_ex_key_form(raw):
    """契约习题节点键 → md 键形：最后一段之前用短横（`2.9.1` → `2.9-1`）。

    非纯数字尾段（`问题1` / `Example A`）原样返回，绝不凭空造号。
    """
    s = str(raw or '').strip()
    parts = [p for p in SEP_SPLIT_RE.split(s) if p]
    if len(parts) >= 2 and parts[-1].isdigit():
        return '.'.join(parts[:-1]) + '-' + parts[-1]
    return s


def _ex_canon_key(k):
    """题集键的**两侧同一**归一（A 层 EXTRA 覆盖集专用，suppress-only）。

    md 条头键与契约侧 `_norm_ex_key_form` 的键形分隔符不同族：契约 `问题7-19`
    （短横）↔ md 条头 `问题7.19`（点式），`_norm_path_labelfree` 只折三段/
    字母章位形态，两段题集键两侧对不上 → 契约已登记的章末问题仍被报
    EXTRA-ENTRY（Iwaniec–Kowalski ch7 实测 2026-10-04）。剥标签前缀 +
    分隔符统一成 `.`：`问题7.19` / `问题7-19` / `Problem 7-19` → `7.19`。
    """
    s = re.sub(r'^\D+', '', str(k or '').strip())
    return s.replace('．', '.').replace('-', '.')


# 🔴 uncat 两段键「数字同号」同实体判据（2026-10-19 Axler《Measure, Integration
# & Real Analysis》ch2/ch4–ch12 实测：44 键 × 中英 89 行 EXTRA-ENTRY 全为该型
# 假信号）。结构探测对「标签词被 OCR 粘连/缺失」的两段真实条目落
# `key = 'uncat' + 号`（structure_io.read_structure_items 两段分支
# `TYPE_TO_LABEL.get(n.type,'uncat') + _number`），而 md 条头照印面带标签
# （CN `**例10.101（…）**`、EN `**5.11 Example …**` → `例5.11`、
# `**2.39 condition …**` → `条件2.39`）。`_norm_path` 只折三段键 → 两侧归一后
# 'uncat5.11' vs '例5.11' 永不相交，契约**已登记**的条目被逐条报成「契约漏登记
# 印面条目」（2026-10-08 老修复只覆盖三段裸键，正是此因）。label='uncat' =
# 类型未知，本就无类型可对账（P 层闸门⑩ 对 uncat 跳过），故两侧统一剥
# `uncat`/条目标签后按**数字同号**判同一实体。suppress-only：只进 `_covered`
# （EXTRA 抑制），绝不进 `extracted`（uncat 本就不在书真相集 → truly_missing /
# 序标闸 / 编号单调零影响）；契约无同号 uncat 节点的真孤儿条头照旧上报
# （守护测试 `test_b_layer_entry_domain_eqref_guard`：`定义4.2.9` 仍须报出）。
_UNCAT_LABEL_ALT = '(?:uncat|%s)' % '|'.join(
    dict.fromkeys(sorted((str(w) for w in COMBINED_LABEL_KINDS), key=len,
                         reverse=True)))


def _digit_entity(k):
    """剥 `uncat`/条目标签后的点分数字同号实体（`uncat5.11`/`例5.11`/`5.11` → `5.11`）。

    锚定全匹配：只有「可选标签词 + 点分纯数字」形态返回号串；三级键（
    `_norm_path_labelfree` 已折 `1.1-1`）、字母章位（`A.2-1`）、习题短横
    （`7-19`，走 `_ex_canon_key`）等一律返回 None，不进本判据，各归各的通道。
    标签词表复用单一真源 `COMBINED_LABEL_KINDS`（含 EN 词，防未归一形态漏配）。
    """
    m = re.fullmatch(_UNCAT_LABEL_ALT + r'?(\d+(?:\.\d+)+)', str(k or '').strip())
    return m.group(1) if m else None


def _inline_only_entry_keys(md_lines, keys):
    """句中加粗键集合：`keys` 里在 md 中**没有任何一行**以含它的粗体头起头者。

    `上式即给出下述 **命题19.5**：…` 的句中强调被 ENTRY_RE 当成独立条头 →
    直落 extra_entry「契约漏登记」最强信号桶（Iwaniec–Kowalski ch19 实测
    2026-10-04）。条目级桶的定义本就是「**独立**加粗条头」——只存在于句中
    的键属行内强调。真条头（`**命题19.5**` 独占行首）必然贡献一处行首命中，
    不受影响；分隔符两变体（`2.9-1` ↔ `2.9.1`）同认，裸号条头书零回归。
    模块级纯函数：eqref 隔离测试需与本判据一同关闭才能复原旧桶。
    """
    out = []
    if not md_lines or not keys:
        return out
    head_rx = re.compile(r'^\s*>?\s*\*\*')
    for k in keys:
        num = re.sub(r'^\D+', '', k)
        if not num:
            continue
        variants = (num, num.replace('-', '.'), num.replace('.', '-'))
        hit = False
        for ln in md_lines:
            if not head_rx.match(ln):
                continue
            parts = ln.split('**', 2)
            if len(parts) < 2:
                continue
            if any(v in parts[1][:24] for v in variants):
                hit = True
                break
        if not hit:
            out.append(k)
    return out


def _contract_exercise_keys(ext_dir, ch):
    """本章契约里登记为 exercise / problem 的节点键（md 键形集合）。

    契约缺失 / 读不出 → 返回空集（不路由，行为逐字节回到改前）。
    🔴 路径按**磁盘物理证据**解析（`resolve_chapter_json_path`）而非只信
    `chapter_json_path`：后者的章型前缀取自进程级注册表，可被同进程另一本书污染，
    于是 `ch3.json` 被算成 `appendix3.json` → 契约「读不到」→ 本判据静默失明
    （实测教训见该函数 docstring）。
    """
    if not ext_dir or ch is None:
        return set()
    try:
        from data.book_structure.book_structure import (
            exercise_node_windows, norm_chapter_key, resolve_chapter_json_path)
        fp = resolve_chapter_json_path(ext_dir, norm_chapter_key(ch))
        if not os.path.isfile(fp):
            return set()
        with open(fp, encoding='utf-8') as f:
            root = json.load(f)
        return {_norm_ex_key_form(k)
                for k, _ps, _pe, _nc, _nm in exercise_node_windows(root)}
    except Exception:
        return set()


def _exercise_window_routing(label, prefix_str, key, contract_ex_keys, *,
                             combined, shared, stays_main, demoted_word=False):
    r"""该条头要不要并入**独立习题窗**（gk 中段插 `ex`）。

    返回 ``(routed, bare_candidate)`` 两条腿，身份来源不同、处置时机也不同：
      ① ``routed``：条头自带习题标签词（``_EXERCISE_LABELS``）——身份自证，
         调用处**立即**开窗（原行为）；
      ② ``bare_candidate``：条头**无标签词**（裸号 `**2.9.1.**`）但该键在**契约**里
         登记为 exercise / problem（``contract_ex_keys``，Katok 体例，见
         `_contract_exercise_keys` 注记）——2026-10-02 新增。裸号头**不在此处**开窗：
         它没有自证的标签，必须再过一道「同号二现」碰撞判据
         （`_resolve_bare_ex_candidates`），否则会把共享计数器书的裸号头从主窗挖走
         造成假缺号（Weibel 实测，见该函数注记）。
    放行方向只改「同一个号属于哪条印刷序列」的归属，不改任何计数判据。

    守卫缺一不可（各拦一次实测假缺号）：
      · ``combined``（Vakil uncat 合并计数器）：练习本身就是主序列成员；
      · ``shared``（Lee / Etingof ``exercise_shared_numbering``）下**裸号头**不得
        另开窗——它没有标签词可自证身份，挪走就是把主序列的号凭空抹掉；带习题标签词
        的共享头由调用方折算进 ``stays_main``（同源判据，两条路径都留在主窗）；
      · ``stays_main``：共享计数器下与条目同形（点号多段）的 Problem；
      · ``prefix_str`` 为空：gk 是 `gi:file` 形态，另开窗会被 body 解析读成
        prefix='file'，故裸文件窗一律不动；
      · ``demoted_word``：条头里**本就写着**习题词、只是被行首难度标记 `\*` 挡住了
        标签解析（Intro-to-Dyn-Systems ch3 实测 `**\\*习题 3.2.2.**`，label 落
        'uncat'）。该头的归属由既有的两步法（`_resolve_demoted_entries` 按习题词
        所在组回补真习题窗）裁决；裸号腿若抢先，就会把它并进**内容组**的 ex 窗
        （`0:ex:3.2`），真习题窗 `1:ex:3.2` 反而被挖出假「缺号 2」。
    """
    _lab = (label or '').strip().lower().rstrip('*')
    routed = bool(_lab in _EXERCISE_LABELS and not combined and not stays_main)
    bare = bool(prefix_str and _lab in ('', 'uncat')
                and not demoted_word
                and not combined and not shared and not stays_main
                and key in (contract_ex_keys or set()))
    return routed, bare


def _resolve_bare_ex_candidates(entries, pending):
    r"""裸号习题头的**碰撞判据**：仅当同一条主窗里**另有具名条头占着同一个键**时，
    才把它并入 ex 窗；否则留在原地。

    跨书普查 2026-10-02（623 单元 old/new 对拍，脚本 = chaos 书
    `_extract/_census_b_ab_routing.py`）实测两侧形态：
      · Katok：印面并存**两条**序列（`**Definition 2.9.1**` 与 `**2.9.1.**` 同窗
        同号二现）→ 必须搬走，否则「疑似幽灵重复节点」把真错位信号稀释成伪影；
      · Weibel：每节**只有一条** 1..N 共享计数器，裸号头 `**10.2.3（疏解…）**`
        本身就是该序列的成员（契约把它登记成 exercise 也不改变这一点），搬走就把
        主窗挖成假「缺号」——普查里 Weibel ch1–10 一次 BLOCKING 0→79。
    碰撞 = 同 `(gk, key)` 由**非候选**条目的具名头登记过。
    """
    if not pending:
        return entries
    idxs = {i for i, _gk, _key in pending}
    claims = {(gk, key) for i, (gk, _n, key, *_r) in enumerate(entries)
              if i not in idxs}
    for i, gk, key in pending:
        if (gk, key) not in claims:
            continue
        _gh, _gb = gk.split(':', 1)      # 候选必有节前缀（见路由函数 prefix_str 守卫）
        entries[i] = (f"{_gh}:ex:{_gb}",) + tuple(entries[i][1:])
    return entries

# The inter-component separator is now SEP_TIGHT, defined ONCE in lib.regexlib
# and reused everywhere so every book's punctuation variant normalizes the same
# way.  Different books use '.' or '-' (or fullwidth variants) interchangeably
# (e.g. '4.11-5' vs '4.11.5' vs '4·11-5'); the wildcard is built-in, so the
# per-book config need NOT specify separators.
# Numeric "path" length is DRIVEN BY cfg.levels — NOT a hardcoded {0,2}.
# A 2-level book matches exactly '4.1' / '4-1'; a 3-level book exactly
# '4.11-5'.  Building the regex per `levels` keeps the parse honest to the
# per-book config instead of silently over-matching (a 2-level book could
# otherwise grab a spurious 3rd component) or under-matching.
#   lv=1 -> \d+                 (whole-file / per-chapter sequential)
#   lv=2 -> \d+(?:SEP_TIGHT\d+)      (chapter.section)
#   lv=3 -> \d+(?:SEP_TIGHT\d+){2}   (chapter.section-item)
@functools.lru_cache(maxsize=16)
def _numpath_regexes(levels):
    """Return (exact, cap, label_first, num_first) compiled patterns for a
    numbering of `levels` numeric components.  Cached per `levels` so the
    per-span parse does not recompile."""
    lv = max(1, int(levels))
    rep = '{' + str(lv - 1) + '}'               # {0}/{1}/{2} for 1/2/3 levels
    numpath = r'[A-Za-z]?\d+(?:' + SEP_TIGHT + r'\d+)' + rep
    exact = re.compile(r'^' + numpath + r'$')
    cap = re.compile(r'(' + numpath + r')')
    # re.IGNORECASE: English books (e.g. Apostol) print headings in UPPERCASE
    # (LEMMA 11.1. / THEOREM 8.16.) or OCR-mangled mixed case (THEoREM /
    # CoROLLARY). Without it the label-first match fails -> the B-layer parses
    # ZERO bold entries for the EN .md and silently reports no gaps (false
    # pass). Chinese labels are case-insensitive anyway, so this is safe for
    # every book. Mirrors ENTRY_RE_EN_C in lib/key_parse.py (same fix applied there).
    label_first = re.compile(r'^(?:' + _ENTRY_LABELS + r')\s*' + cap.pattern,
                             re.IGNORECASE)
    num_first = re.compile(r'^' + cap.pattern + r'\s+(.*)$')
    return exact, cap, label_first, num_first

# Structural entry labels (Chinese + English).  These open a numbered item.
# NOTE: extended forms (例子/例题/注记/评注) MUST precede their short stem
# (例/注) so the regex matches the longest label first.  Otherwise a header
# like "7.6-2 例子（…）" matches only "例" and the trailing Han char ("子")
# is then treated as prose by _after_label_boundary and the entry is dropped
# (this silently broke combined 定义/定理/例 counters).  See _parse_entry.
_ENTRY_LABELS = (
    r'系|定理|定义|引理|推论|命题|例子|例题|例|注记|评注|注|公理|问题|练习题|练习|习题|引例|附注'
    # 🔴 Iwaniec-Kowalski 2026-09-28 实测：`猜想`/`Conjecture`（及断言/假设/条件）
    # 是 _LABEL_CANON 已正名的标准条目类型，但不在本词表 → 合成 md 条头
    # `**猜想7.32**` 只剩裸号 `7.32` 走 num-first、tail 空 → 被丢弃 →
    # 共享计数器窗假「缺号 32」（BLOCKING、整章卡结构闸门）。
    r'|猜想|断言|假设|假定|条件'
    r'|算法|性质|构造|应用|变式|警告|记号|术语|要求'
    # 🔴 Plurals MUST precede their singular ('Remarks|Remark'): the alternation
    # is first-match, so with the singular first a header '8. Remarks' matched
    # 'Remark' and left 's' behind — which _after_label_boundary reads as a
    # word boundary violation, so the real entry was dropped and the B-layer
    # manufactured 缺号 for it (Gelfand–Manin ch1-ch5, EN md only).
    r'|Theorems|Theorem|Definitions|Definition|Lemmas|Lemma|Corollaries|Corollary'
    r'|Propositions|Proposition|Examples|Example|Remarks|Remark'
    # 🔴 Kreyszig「4.11-2 Requirement / **要求 4.11-2。**」：以「要求」命名的条目。
    # 缺该词时 CN 条头 label-first 无词可配 → 整条不被计数 → 假「§4.11 缺号 2」
    # （EN 版因编号在前走 num-first 兜底而侥幸通过，两版判定不一致即是证据）。
    r'|Requirements|Requirement'
    r'|Exercises|Exercise|Problems|Problem|Notes|Note|Axioms|Axiom|Warnings|Warning'
    r'|Constructions|Construction|Notations|Notation|Terminology'
    r'|Applications|Application|Variations|Variation|Porisms|Porism'
    # 🔴 同 CN 侧「猜想」缺失的同源 bug（Iwaniec-Kowalski 实测）：EN 词表无
    # Conjecture/Assertion/Assumption/Condition 时 `**Conjecture 7.32**` 解析失败
    # → 假缺号。Plurals 同样须排在单数前。
    r'|Conjectures|Conjecture|Assertions|Assertion|Assumptions|Assumption'
    r'|Conditions|Condition'
    r'|Calculations|Calculation'
    # 🔴 Weibel ch10 印面勘验（2026-10-29，_extract 页带 p294.log 实测）：该书把
    # 部分条目印成**纯描述性条头**，号前没有类型词——「Exegesis 10.2.3」(印面 p376)
    # 「Prototype 10.3.5 (Localizations of rings)」(p381)「Exact Functors 10.5.2」(p392)。
    # 缺这三词时条头解析不出编号 → 共享计数器窗假「缺号 3 / 5 / 2」（BLOCKING）。
    # 此前交付同时写了「**10.2.3 (Exegesis)**」编号在前的一式两份，num-first 兜底
    # 掩盖了词表缺口；按印面去重（只留 label-first 形）后暴露。
    # 全架普查（51 本交付 md，正则 `\*\*(词)\s*\d`）命中 6 处=本书这 6 个条头本身，
    # 故本次放宽对其它书逐字节惰性。CN 侧同形词一并登记。
    r'|Exegesis|Prototype|Exact Functors'
    r'|疏解|原型|正合函子'
)
# 🔴 Weibel「Calculation 6.2.1」这类以计算命名的条目：缺该类型词时条头解析
# 不出编号 → 假「缺号」（实测 ch6 §6.2 报缺 1）。
# Labels that open the independent exercise window (see bucket routing below).
_EXERCISE_LABELS = ('exercise', 'exercse', 'problems', 'problem', '习题', '练习', '问题')
# Label-first:  LABEL  NUMPATH   (e.g. "定理 4.1", "Definition 2.1")

# Normalize a CN entry label to its EN canonical so that `known_gaps` entries
# written in English also suppress the CN (or any-language) counterpart.
_LABEL_NORM = {
    '定理': 'Theorem', '定义': 'Definition', '引理': 'Lemma', '推论': 'Corollary',
    '命题': 'Proposition', '例子': 'Example', '例题': 'Example', '例': 'Example',
    '注记': 'Remark', '评注': 'Remark', '注': 'Remark', '公理': 'Axiom',
    '问题': 'Problem', '练习': 'Exercise', '习题': 'Exercise', '引例': 'Example',
    '附注': 'Remark', '算法': 'Algorithm', '性质': 'Property',
    '应用': 'Application', '变式': 'Variation', 'Application': 'Application',
    '系': 'Porism', '警告': 'Warning', '记号': 'Notation', '术语': 'Terminology',
    '要求': 'Requirement', 'Requirement': 'Requirement',
    '猜想': 'Conjecture', '断言': 'Assertion', '假设': 'Assumption',
    '假定': 'Assumption', '条件': 'Condition',
    # Weibel ch10 描述性条头（见 _ENTRY_LABELS 注记）：CN 形与 EN 形同一条目。
    '疏解': 'Exegesis', '原型': 'Prototype', '正合函子': 'Exact Functors',
    'Variation': 'Variation', 'Porism': 'Porism',
}


def _norm_label(label):
    return _LABEL_NORM.get(label, label)


# Normalize the inter-component separator inside a gap token's numeric part so
# that `known_gaps` written with '.' ("Theorem 12.3") match emit tokens built
# with '-' ("Theorem 12-3") — the B-layer emits the dash form (C.S-N / C-N),
# while users naturally write the dot form.  Only separators BETWEEN two digits
# are touched.
_SEP_BETWEEN_DIGITS = re.compile(r'(?<=\d)' + SEP_TIGHT + r'(?=\d)')
def _norm_sep(s):
    return _SEP_BETWEEN_DIGITS.sub('.', s)

# label-first / number-first regexes are now built per `levels` inside
# _numpath_regexes() (the path length must track cfg.levels, see above), so
# there are no module-level _RE_LABEL_FIRST / _RE_NUM_FIRST anymore.


def _split_numpath(s, levels):
    """Parse a bare key like '4.1' / '4.1-2' / '5' into a list of int
    components, or None if it is not a valid `levels`-level numeric path.
    `levels` drives the required component count (see _numpath_regexes)."""
    s = s.strip()
    exact, _cap, _lf, _nf = _numpath_regexes(levels)
    if exact.match(s):
        return _comps_of(s)
    return None


def _comps_of(numpath):
    """Integer components of a captured numpath, or None when it is not all
    digits.

    🔴 `_numpath_regexes` deliberately allows a leading letter (appendix-style
    "A3"), so a captured path can be alphanumeric — e.g. Gelfand–Manin ch2
    `**2.5-2 2. Axiom A1**`, where the "label + numpath" fallback captures
    "A1" out of the axiom's own NAME.  Every consumer of a parsed entry wants
    ints, so a non-numeric component must mean "this span is not an item path"
    rather than raising ValueError and killing the whole verify run.
    """
    parts = SEP_SPLIT_RE.split(numpath.strip())
    if not all(p.isdigit() for p in parts):
        return None
    return [int(p) for p in parts]


def _is_header_boundary(tail, lang=None):
    """After the numeric path, the bold span must terminate the *header*
    (colon / paren / period / end-of-span) — not run into prose such as
    '的证明' or ' and', which would indicate a *reference* rather than a
    defined entry."""
    s = tail.lstrip()
    if not s:
        return True
    c = s[0]
    if c in ':.。():（）)，,；;*':
        # 🔴 FIX ⑧（Vakil ch25 实测幽灵窗）：'.'/'。' 之后紧跟数字 = **更深层
        # 编号被浅级 cap 截断**的残段（2 级回退把「定理 25.2.2 的证明」啃成
        # [25,2]），不是条头终止符。真正的结尾句号后不会直接再跟数字。
        if c in '.。．' and s[1:2].isdigit():
            return False
        return True
    if c in '-–—·/~〜' and s[1:2].isdigit():
        # 分隔符型 SEP_TIGHT 成员（dash 系）后接数字同理 = 截断残段
        return False
    if c.isascii() and c.isalpha():  # latin letter -> descriptive title or prose
        # 🔴 必须限定 ASCII：汉字等 CJK 字符 `.isalpha()` 亦为真，旧版裸
        # `if c.isalpha():` 会抢在下方 `if '一' <= c <= '鿿':` 汉字分支之前把
        # 所有汉字续词判 False 丢弃 → CN 条头**编号后紧跟中文描述标题**（如
        # `> **例 1.3 二项分布…。**`）永不被计数 → 假「缺号」BLOCKING。与本函数
        # 的姊妹 `_is_reference_tail`（其拉丁分支即 `c.isascii() and c.isalpha()`）
        # 对齐：拉丁分支只管 ASCII，汉字交给汉字分支。
        # 描述性命名的条目会把标题**直接续在编号后**，且**标题首字母可以是拉丁字母**
        # ——EN（Lehmann & Casella：`**Example 1.3 Approximate variance of a binomial
        # UMVU estimator.**`）与 CN（点集拓扑讲义《第五版》ch2 实测 2026-10-23：
        # `> **例2.1.2 n 维欧氏空间**：…`、`> **例2.1.3 Hilbert 空间 H**：…`、
        # `> **例2.4.4 Cantor 集…**：…`）都常见。中文教材的**例题描述标题常以拉丁
        # 字母开头**（n 维、Hilbert、Cantor、Banach、$l^p$ 空间…），旧版把 CN 侧任何
        # 拉丁续词一律判成散文而丢条目 → 制造假「缺号」BLOCKING 与假 TAIL 缺尾号。
        # 🔴 放宽与 EN 同源、**不再局限于 lang=='en'**：能走到这里的拉丁首字母，其与
        # 编号之间的紧贴字母序标形态（如「25.2.A」字母习题位、字母后缀）已在上游
        # line 725 的 `re.match(r'[SEP]?[A-Za-z]', inner[m.end():])` 整体让位排除；
        # 此处只剩「编号 + 空格 + 拉丁词」= **真条目标题**，仅当它以显式交叉参照词
        # （see/cf/viz/ibid）开头时才按引用排除。CN 侧所属格引用（`…的证明`）以汉字
        # 开头、走下方汉字分支，不受本放宽影响。
        return not _is_citation_starter(s)
    if '一' <= c <= '鿿':
        # A Han-char continuation after the number is normally a DESCRIPTIVE
        # TITLE of the entry (e.g. '定理1 设 λ 为…', '例8 求 √115：'), which IS a
        # real numbered entry header.  Only explicit possessive / citation openers
        # mark a cross-reference ('定理 4.1 的证明', '由定理…') and must stay
        # rejected.  This mirrors the _is_reference_tail philosophy: a Han-start
        # descriptive title is a REAL entry, not a reference — rejecting it
        # silently drops legitimate entries and manufactures false 缺号 (BLOCKING).
        # 🔴 的/之 必须**强制**（Lehmann–Casella《TPE》CN ch2 实测 2026-10-20）：
        # 旧版把 `(?:的|之)?` 设为可选，于是以内容动词开头的**中文描述性标题**——如
        # `> **例2.1 估计正态方差的多元式（Estimating …）**` 的 `估计…`——被误当成
        # 「定理 4.1 的应用」这类所属格引用而丢弃 → 真实 Example 2.1 从节窗消失 →
        # 假「缺号 1」BLOCKING，而 EN 孪生 `Example 2.1 Estimating…` 却正常计数。
        # 所属格引用在中文里**必带 的/之**（`…的证明`、`…的应用`）；光杆内容词开头 =
        # 条目标题 = 真实条目。故要求 的/之 在场才拒，与 EN 侧（拉丁续词按标题计数）对齐。
        if re.match(r'^(?:的|之)(?:证明|应用|推论|推广|逆|特例|注|说明|扩展|上界|下界|估计|逼近|表示|等价|形式)', s):
            return False
        if s[:1] in _CN_CITATION_STARTERS or (len(s) >= 2 and s[:2] in _CN_CITATION_STARTERS):
            return False
        return True
    return True


# After a matched label in a NUMBER-FIRST header ("4.3-1 定理 …"), the text that
# follows the label must terminate the *header* (paren/colon/end), not run into
# another numberpath ("定理 4.1 …" = cross-reference) or Han/latin prose
# ("定理 的应用" = reference).  See _is_header_boundary for the label-first case.
def _after_label_boundary(after):
    s = after.lstrip()
    if not s:
        return True
    c = s[0]
    if c in ':.。():（）)，,；;*':
        return True
    if c.isdigit() or c.isalpha():      # another numberpath or latin prose
        return False
    if '一' <= c <= '鿿':                 # Han char -> prose/reference
        return False
    return True


# A number-first header with NO standard label word (e.g. "4.11-2 必要条件")
# is a descriptive title, not a reference, ONLY if its tail does not start with
# a citation/function word or latin prose.  Otherwise it is prose/reference and
# must NOT be counted as an entry (avoids false gaps AND false entries).
_PARTICLES = set('的 和 与 及 以 由 见 据 按 因 若 当 但 且 或 等 也 仍 可 不 在 '
                '对 从 把 被 让 设 则 故 即 如 其 该 此 这 那 中 上 下 后 前 内 '
                '外 之 而 并 将 已 为 使 给 向 到 自 经 比 较 证 推 应'.split())


# A printed enumerator that precedes an item's own type word inside a bold
# header: '8. Remarks', 'b) Define …'.  Only after such a prefix (or at the very
# head of the tail) is a matched type word the HEADER's label, as opposed to a
# word quoted inside a cross-reference sentence.
_ENUM_HEAD_RE = re.compile(r'^\s*(?:\d+|[ivxlcdm]+|[a-zA-Z])[.)、]\s*$')


def _han_glued_word(raw_after):
    """True when the text glued (no space) straight onto a matched type word
    continues it as a Han WORD rather than describing it: '系' in 系数系统, '注记' in
    注记与例子.  Such a match is a stem inside a compound, not the item's label."""
    return bool(raw_after) and '一' <= raw_after[0] <= '鿿'


def _label_heads_tail(tail, start):
    """True when the type word found at `tail[start:]` is the header's own label
    (it opens the tail or only the printed enumerator stands before it)."""
    return start == 0 or bool(_ENUM_HEAD_RE.match(tail[:start]))


def _is_citation_starter(s):
    """True if `s` opens with an explicit cross-reference marker.  Lets the EN
    relaxation below still drop genuine references like 'see Theorem 4.1' /
    'cf. Example 2' while counting descriptive titles that start with a content
    word ('Space', 'Banach', 'A space', 'The open mapping theorem')."""
    head = re.match(r'[A-Za-z]+', s)
    if not head:
        return False
    return head.group(0).lower() in ('see', 'cf', 'viz', 'ibid')


# Explicit cross-reference starters for CJK (Han-start) tails.  A descriptive
# item title may start with ANY other Han char — including negation '不' ("不完备的
# 赋范空间" = Incomplete normed spaces) or '由' ("由...定义的度量") — so only these
# unambiguous citation words mark a reference; everything else is a REAL entry.
_CN_CITATION_STARTERS = ('见', '据', '按', '参', '依', 'cf')


def _is_reference_tail(tail, lang=None):
    s = tail.lstrip()
    if not s:
        return True
    c = s[0]
    # Latin letters ONLY — CJK chars are .isalpha() too, but a descriptive title
    # that starts with a Han char (e.g. "必要条件", "收敛性") is a REAL entry,
    # not a reference.  It must fall through to the particle check below, and if
    # it is not a known connective it is counted as 'uncat'.  Treating every
    # Han-starting tail as a reference silently drops legitimate entries and
    # manufactures false "缺号".
    if c.isascii() and c.isalpha():     # English prose / latin citation
        # EN books carry descriptive item titles in English (Latin-start), e.g.
        # "2.2-3 Space l^p".  These are REAL entries, not references — only drop
        # them when the tail opens with an explicit citation marker.  CN books
        # keep the legacy behaviour (any Latin-start tail = reference) because
        # their descriptive titles start with Han chars, so a Latin-start in a
        # CN md is almost always a citation / English-term reference.
        if lang == 'en':
            return _is_citation_starter(s)
        return True
    if '一' <= c <= '鿿':
        # Only an EXPLICIT cross-reference marker marks a reference.  A
        # descriptive title may start with any other Han char — including
        # negation '不' ("不完备的赋范空间") or '由' ("由...定义的度量") — so
        # anything that is not a citation word is a REAL entry (uncat), never a
        # silently-dropped reference.  This mirrors the EN branch above.
        if lang != 'en' and c in _CN_CITATION_STARTERS:
            return True
        return False
    return False


# 裸号条头尾部的「难度星号」残留：印面 `3.1.6*` 写成 md 后是 `**3.1.6\***.`，
# 而 _SPAN_RE 的非贪婪闭合会把 `\*` 的星号吞进闭合 `**`，传进 _parse_entry 的
# inner 只剩 `3.1.6\`。判据 = 尾部**只**由空白 / 反斜杠 / 星号组成（即纯难度标记
# 残段），剥掉后才允许参与裸号匹配——其余形态字节不变。
_BARE_STAR_TAIL_RE = re.compile(r'[\\\*\s]+$')


def _bare_head_core(inner):
    """裸号条头的可比内核：剥掉句末点号与尾部的转义难度星号。

    先剥 ``.．。``（既有行为，Vakil 无标题条目 ``3.2.1.`` 靠它），再剥纯星号
    尾巴（Katok 打星习题），最后再剥一次点号——三种尾巴以任何
    顺序混现都能归一。整个字符串本身就是星号/空白时返回空串（裸 ``**\\***``
    不成条目）。
    """
    s = inner.rstrip().rstrip('.．。').strip()
    t = _BARE_STAR_TAIL_RE.search(s)
    if t and t.start() > 0:
        s = s[:t.start()].rstrip().rstrip('.．。').rstrip().strip()
    return s


def _parse_entry(inner, levels, lang=None):
    """Return (comps, label) for a real numbered entry header, else None.

    comps is the list of exactly `levels` integer components (the numbering
    level is driven by cfg.levels, NOT a hardcoded cap).  Handles both
    label-first ('定理 4.1') and number-first ('8.1-6 例') forms, and rejects
    citation spans and references (see _is_header_boundary)."""
    inner = inner.strip()
    if _CITE_RE.match(inner):
        return None
    # 🔴 证明标题守卫（2026-09-09，Han–Lin 实测）：**Proof of Theorem 3.8**
    # 以 "Proof" 开头、不含数字前缀，re_label_first 不中——但下方 m3 回退
    # （label 任意位置搜索）会命中的 "Theorem 3.8"，把该证明标题当成条目 3.8
    # 的**又一次出现**。本书证明排在 Remark 3.12 之后（源书 p63 原版顺序），
    # 于是去重后 8 落到 12 后面 → 假性「顺序错乱」BLOCKING。凡以证明词开头
    # 的 span 都是证明标题而非条目，任何语言一律在此直接拒绝。
    if _PROOF_RE.match(inner):
        # 🔴 例外（Vakil CN 实测，FIX ⑤）：译文中「**证明 11.2.7（定理 11.2.1：…）。**」
        # 是共享计数器里的**真实条目**（印刷的 X 的证明 = 条目 11.2.7），只把证明词
        # 挪到了条头开头。判据 = 证明词（+可选 of/的 连接词）之后**紧跟完整 levels
        # 段自身编号**；「证明 定理 3.8」「Proof of Theorem 3.8」（类型词挡在号前）
        # 与裸「证明。」块头仍一律排除。
        _rest = inner[_PROOF_RE.match(inner).end():].lstrip(' 　')
        # 🔴 FIX ⑤b（Vakil ch20「证明（Hodge 指标定理 20.2.11），步骤 20.2.12。」/
        # EN「Proof (of the Hodge Index Theorem 20.2.11), step 20.2.12.」实测）：
        # 印刷书把多步证明的各步列为共享计数器条目——证明词先跟一个**括号引用**
        # （被证明的定理），再用「步骤 N / step N」给出本条自身号。依次跳过可选
        # 前置介词、括号引用、逗号+「步骤/step」连接词后才匹配自身号；无自身号
        # （裸「证明（定理 X）。」）仍按证明块排除。
        _rest = re.sub(r'^(?:of|的|pour|de)\s+', '', _rest, count=1,
                       flags=re.IGNORECASE)
        _rest = re.sub(r'^[（(][^）)]*[)）]\s*', '', _rest, count=1)
        _rest = re.sub(r'^[，,]?\s*(?:步骤|step\.?)?\s*', '', _rest, count=1,
                       flags=re.IGNORECASE)
        _own_m = re.match(
            (r'^(\d+(?:' + SEP_TIGHT + r'\d+){%d})(?!' + SEP_TIGHT + r'\d)(?!\d)')
            % max(0, int(levels) - 1), _rest)
        if _own_m:
            comps = _comps_of(_own_m.group(1))
            if comps is not None and len(comps) == int(levels):
                return comps, 'uncat'
        return None
    _exact, _cap, re_label_first, re_num_first = _numpath_regexes(levels)
    # Three-level books: a bare numpath with NO trailing text and NO label
    # (e.g. "**1.5-4**") is a real item header whose type is implied — count it
    # as 'uncat'.  This is REQUIRED for combined-numbering uncat counters
    # (Kreyszig §1.5's bare keys) to be visible to the B-layer; otherwise the
    # layer silently drops them and manufactures a false "缺号" (it would see
    # §1.5 = [1,2,3,5,6,7,8,9] and report 缺号 4).  Two-level books keep bare
    # numbers non-entries, because a bare "C.S" is ambiguous (section vs item);
    # the guard `levels == 3` scopes this fallback to three-level books only.
    # Vakil prints UNTITLED items as a bare number header ('**3.2.1.** The set
    # …' → bold span is just '3.2.1.'): the printed trailing period must not
    # defeat the bare-numpath check, or the item vanishes and the B layer
    # reports a false 缺号 for it.
    _bare = _bare_head_core(inner)
    if levels == 3 and _exact.match(_bare):
        comps = _comps_of(_bare)
        if comps is None:
            return None
        return comps, 'uncat'
    m = re_label_first.match(inner)
    if m:
        numpath = m.group(1)
        # 🔴 FIX ⑧b（Vakil 字母习题实测）：「练习 25.2.A」在 lv=2 回退轮被截成
        # [25,2] 灌进「章」级习题窗（节号冒充条目号，制造假「ex:25 缺号 1」）。
        # numpath 之后紧跟 SEP+字母 = 字母序标习题位，本层解析必须整体让位。
        if re.match(r'[' + SEP_TIGHT[1:-1] + r']?[A-Za-z]', inner[m.end():]):
            return None
        if not _is_header_boundary(inner[m.end():], lang):
            return None
        comps = _comps_of(numpath)
        if comps is None:
            return None
        # MUST use re.IGNORECASE here too: line 68's re_label_first matches
        # UPPERCASE EN headings (LEMMA 11.1. / THEOREM 8.16.) via IGNORECASE,
        # so this label re-extract must agree or it returns None and crashes.
        label = re.match(r'^(?:' + _ENTRY_LABELS + r')', inner, re.IGNORECASE).group(0)
        return comps, label
    m = re_num_first.match(inner)
    if m:
        numpath = m.group(1)
        tail = m.group(2).strip()
        # 证明标题「X.Y-Z 的证明 / Proof.」→ 非定义条头，直接排除。
        # 例外（Vakil 实测）：印刷书把证明本身列为共享计数器条目
        # 「**3.6.19 Proof of the Hilbert Basis Theorem 3.6.17.**」——条头自带
        # 编号且证明标题引用**另一个**编号，这就是真实条目（uncat）；
        # 引用号等于自身号或无引用号（裸「证明」块头）仍按证明块排除。
        if _PROOF_RE.match(tail):
            own = _comps_of(numpath)
            mref = _cap.search(tail)
            if own is not None and mref and _comps_of(mref.group(1)) != own:
                return own, 'uncat'
            # 🔴 FIX ②b（Vakil「12.4.3 Proof of Bertini's Theorem, continued」实测）：
            # 证明词开头但引用的是**有名字、无编号**的定理 → 这是被列进共享计数器
            # 的证明步骤条目（uncat）。仅当去证明词/介词后仍留有**不含数字**的描述
            # 才算条目；「Proof of Theorem 3.8」（浅号引用）与裸「证明」块仍排除。
            if own is not None and not mref:
                _res = tail[_PROOF_RE.match(tail).end():]
                _res = re.sub(r'^(?:of|的|pour|de)\s+', '', _res.strip(),
                              count=1, flags=re.IGNORECASE)
                if _res and len(_res) > 1 and not re.search(r'\d', _res):
                    return own, 'uncat'
            return None
        # 类型词可能在专名之后（「2.5-4 黎斯引理」「5.1-2 巴拿赫不动点定理」）；
        # 在余串里搜索首个类型词当 label，边界检查放到类型词之后。
        lm = re.search(r'(?:' + _ENTRY_LABELS + r')', tail)
        if lm:
            _w = lm.group(0)
            if lm.start() > 0 and _w.strip().lower() in _EXERCISE_LABELS:
                # 🔴 专名内嵌习题词（「6.6.2 扩张问题 (Extension Problem)」）：
                # 不是习题环境标记，降级候选 '~Word'，由窗算术两步法最终裁决。
                comps = _comps_of(numpath)
                if comps is None:
                    return None
                return comps, '~' + _w
            if _after_label_boundary(tail[lm.end():]):
                comps = _comps_of(numpath)
                if comps is None:
                    return None
                return comps, _w
            _after = tail[lm.end():].lstrip()
            # A further number path after the type word ('定理 4.1 的应用') is a
            # cross-reference — the old verdict, unchanged.  BUT this only holds
            # when the type word HEADS the tail: Vakil prints descriptive titles
            # carrying parenthetical cross-refs ('1.2.18 Topological example
            # (cf. Example 1.2.13; ...)') — there the match sits inside a cited
            # span and the header is still a real (uncat) entry; dropping it
            # manufactured a false 缺号 for every such item.
            if not _after or _after[0].isdigit():
                if _label_heads_tail(tail, lm.start()):
                    # 🔴 FIX ⑨（Vakil「9.1.5 定理 9.1.1 证明背后的想法」/「10.2.3 推论 1。」
                    # /「23.3.3 练习 23.3.C 的提示」实测）：类型词居余串开头、其后紧跟编号
                    # ——旧判据一律按交叉引用丢弃，但印刷书常以「被引用条目」为题命名自己
                    # 的条目（证明梗概 / 提示 / 后续 / 应用），这类条头自带完整段自身号，是
                    # 真实 uncat 条目。判据：类型词后的编号若构成**完整 levels 段引用**
                    # （数字满 levels 段，或 levels-1 段数字 + 字母习题位）且 ≠ 自身号 → 条目；
                    # 引用号 == 自身号 → 回指证明块（None）。**浅号**（段数不足）只有在其后
                    # 无任何描述文字时（裸「推论 1」题名）才算条目，否则维持「定理 4.1 的应用」
                    # 式交叉引用 → None。负向锁死见 test_b_layer_descriptive_header。
                    own = _comps_of(numpath)
                    if own is None:
                        return None
                    refm = re.match(
                        r'\d+(?:' + SEP_TIGHT + r'\d+)*(?:' + SEP_TIGHT + r'[A-Za-z])?',
                        _after)
                    if refm:
                        tok = refm.group(0)
                        num_tok = re.match(
                            r'\d+(?:' + SEP_TIGHT + r'\d+)*', tok).group(0)
                        cited = _comps_of(num_tok)
                        nc = len(cited) if cited else 0
                        has_letter = bool(re.search(SEP_TIGHT + r'[A-Za-z]$', tok))
                        is_full = ((nc == int(levels))
                                   or (has_letter and nc == int(levels) - 1))
                        if is_full:
                            if cited == own:
                                return None
                            return own, 'uncat'
                        rest2 = _after[refm.end():].strip().strip(
                            '。.．，,；;）)（( *')
                        if not rest2:
                            return own, 'uncat'
                        return None
            if _label_heads_tail(tail, lm.start()) and not _han_glued_word(tail[lm.end():]):
                # The type word opens the title and runs straight on into its own
                # name: '4. Examples of Categories from Chapter I' (EN), or
                # '3. 注记 与例子'-style spacing.  Real header, real label.
                comps = _comps_of(numpath)
                if comps is None:
                    return None
                return comps, _w
            # 🔴 The type word is only QUOTED inside a descriptive title — either
            # mid-title ('2. About Notations', '9. More Examples of Functors') or
            # as the stem of a compound ('7. 系数系统 …', '9. 注记与例子', where '系'
            # would otherwise be read as 系/Porism).  It is still the item's own
            # header: fall through to the label-free descriptive branch below,
            # which re-applies _is_reference_tail (so citations stay dropped).
            # Dropping it instead manufactured 缺号 for every such item (Gelfand–
            # Manin ch1 §1.4: 7/9/10 present in the md, absent from the window).
        # 无标准类型词：描述性标题（「4.11-2 必要条件」）→ 归 uncat，
        # combined 下并入节序列一起计连续性（仍是真实条目，不应漏计）。
        if tail and not _is_reference_tail(tail, lang):
            comps = _comps_of(numpath)
            if comps is None:
                return None
            return comps, 'uncat'
        return None
    # Fallback: number-first with a header-boundary open paren directly after
    # the numpath and no explicit label word (e.g. "2.6-1（线性算子）").
    # Require the paren content not to be a citation so references like
    # "2.6-1（见定理）" are still rejected.
    paren_re = re.compile(r'^' + _cap.pattern + r'\s*[（(]')
    m2 = paren_re.match(inner)
    if m2:
        numpath = m2.group(1)
        tail = inner[m2.end():].strip()
        if tail and not _is_reference_tail(tail, lang):
            comps = _comps_of(numpath)
            if comps is None:
                return None
            return comps, 'uncat'
    # Fallback: label preceded by a name/attribution (e.g.
    # "黎斯 (Riesz) 引理2.5-4（Riesz's lemma）").  Search for LABEL numpath
    # anywhere in the span; the header-boundary check after numpath rejects
    # prose references that happen to contain a label-number pair.
    # 🔴 FIX ⑦（Vakil lv 回退误捡实测）：span 以**比 levels 更深**的自身编号开头
    # （如 2 级回退时面对「18.3.2 定理 18.1.3 的证明」）——该 label+numpath 只可能
    # 是条头内引用的交叉参照，归因搜索回退（m3）不得把它复活成条目。
    if re.match(r'^\d+(?:' + SEP_TIGHT + r'\d+){%d,}' % max(1, int(levels)), inner):
        return None
    m3 = re.search(r'(?:' + _ENTRY_LABELS + r')\s*' + _cap.pattern, inner)
    if m3:
        # 🔴 The label+numpath must not sit INSIDE a parenthetical opened in the
        # span: Vakil prints exercise headers like 'Exercise 9.5.H (promised in
        # Remark 3.6.13)' — 'Remark 3.6.13' is a quoted cross-ref, and counting
        # it manufactured phantom 3.6 items in ch9's window (假「缺号 4..12」+
        # 「顺序错乱」).  Attribution parens before the label ('黎斯 (Riesz) 引理
        # 2.5-4') are balanced, so this keeps the documented m3 purpose intact.
        _depth = 0
        for _ch in inner[:m3.start()]:
            if _ch in '(（':
                _depth += 1
            elif _ch in ')）':
                _depth -= 1
        if _depth > 0:
            return None
        # 🔴 引用式 m3 守卫：label 之前的前缀若以引用动词收尾（动词直接贴着 label，
        # 如「（2）由引理」「（注）见定理」），这是交叉参照而非条头，拒绝复活。
        # 真正带归因括号的条头（「（由 Banach）引理」）前缀以 `）` 收尾，不中此判据。
        _m3_prefix = inner[:m3.start()]
        if (_CITE_VERB_TAIL_RE.search(_m3_prefix)
                or _QUOTE_ITEM_TAIL_RE.search(_m3_prefix)):
            return None
        numpath = m3.group(1)
        if _is_header_boundary(inner[m3.end():], lang):
            comps = _comps_of(numpath)
            if comps is None:
                return None
            label = re.match(r'^(?:' + _ENTRY_LABELS + r')', inner[m3.start():], re.IGNORECASE).group(0)
            # 🔴 专名内嵌的 exercise/Problem 词不是习题环境标记（Weibel 条目
            # 「Extension Problem 6.6.2」被误路由进习题窗 → 条目窗假「缺号 2」）。
            # 仅当类型词在条头开头（re_label_first 路径）才直接开习题窗；
            # 非开头时降级为候选 '~Word'，由窗算术两步法裁决归属窗。
            if m3.start() > 0 and label.strip().lower() in _EXERCISE_LABELS:
                label = '~' + label
            return comps, label
    return None


def _norm_entry_label(label):
    """归一条头类型词。专名内嵌习题词被 _parse_entry 降级为 '~Word' 形态，
    此处统一还原为内容标签 'uncat' 并回传原习题词，供两步法窗算术裁决。"""
    if label and label.startswith('~'):
        return 'uncat', label[1:]
    return label, None


# 🔴 带撇条目号（Serre《Linear Representations of Finite Groups》2026-09-29 实测
# ch18 p.152：Theorem 42 之后印 **Theorem 35'**，ch11 甚至排到 Theorem 23'''）：
# 撇号项是原书对**已陈述定理的重述/加强**，按定义不占主计数器席位，所以它合法地
# 出现在更大编号之后。`_parse_entry` 会把撇号剥掉 → 35' 解析成 35 落进同一阅读
# 序列 [42, 42, 35, 43] → 假「顺序错乱」BLOCKING（本书 ch10/11/18 共 8 处）。
# 判据 = 条头**自身编号**之后紧跟撇号（' ’ ′ ` ´，可裹在 $…$ 里）且撇号不接单词
# （`Definition 7 'the norm'` 这种引号式标题不是撇号项）。这类条目**不进阅读顺序
# 窗**（section_order），但照常计入 groups/present_md，故它所重述的号与自身都不
# 会被误报缺号——只豁免「顺序」这一项，不豁免「存在」这一项。
_OWN_NUM_RUN_RE = re.compile(r'\d+(?:' + SEP_TIGHT + r'\d+)*')
_PRIME_GLYPHS = "'’′`´"
_PRIME_AFTER_NUM_RE = re.compile(
    r'^\s?\$?[' + _PRIME_GLYPHS + r']{1,3}(?![A-Za-z0-9\u4e00-\u9fff])')


def _own_number_primed(inner):
    """条头自身编号后是否紧跟撇号（'Theorem 35'' / '35' 定理'）。

    只取 `inner` 里**第一个**编号段——条头总是以「类型词+自身号」或「自身号+…」
    开头，其后的编号才可能是交叉引用（'Theorem 5 (cf. 3'' )' 的自身号是 5）。
    """
    m = _OWN_NUM_RUN_RE.search(inner or '')
    if not m:
        return False
    return bool(_PRIME_AFTER_NUM_RE.match(inner[m.end():]))


def _resolve_demoted_entries(entries, demoted):
    """两步法窗算术：专名内嵌习题词的条头（'~Exercise'/'~Problem'/ '~问题'）先
    按内容窗登记（entries 里 label 即 '~Word'）；随后，仅当其目标习题窗已存在
    且窗内恰缺该号时，才把该条改路由回习题窗。

    Weibel 实测双向案例：ch6「Extension Problem 6.6.2」是内容条目（习题窗 6.6
    的 2 号已有真习题头 → 不回补，留在内容窗）；ch10「Topology Exercise 10.9.2」
    是真习题（习题窗 10.9 缺 2 号且 10.9.2 内容另有其头 → 回补）。"""
    ex_present = {}
    for _e in entries:
        gk, num = _e[0], _e[1]
        if 'ex' in gk.split(':'):
            ex_present.setdefault(gk, set()).add(num)
    for idx, gi, prefix_str, item_num in demoted:
        ex_gk = f"{gi}:ex:{prefix_str}"
        have = ex_present.get(ex_gk)
        if have is not None and item_num not in have:
            entries[idx] = (ex_gk,) + tuple(entries[idx][1:])
            have.add(item_num)
    return entries


def _merge_orphan_ex_windows(entries):
    """窗算术第二步：把「其实属于条目计数器」的 problem 窗并回主窗。

    label 强制路由（`problem`/`exercise` 一律进 `:ex:` 窗）对这一类书是错的：
    书中 Problem 与 Theorem/Lemma **共用同一条章内计数器**——Iwaniec–Kowalski
    ch7 印 Theorem 7.18 → **Problem 7.19** → Theorem 7.20（序标同形、同序、
    7.1..7.35 一条序列；Etingof ch1 同形态，只是那本书恰好开了
    `exercise_shared_numbering` 才没暴露）。后果是**双向**假 BLOCKING：主窗把
    19/25/29 报成「缺号」，`:ex:` 窗把 1..18、20..28 报成「缺号」，ch7 一次 29 条。

    判据（机械可验，只在「并回去正好把主窗补平」时触发，宁漏不误并）：
      ① 独立习题计数器一定从 1 起号 → 窗内最小号 > 1 才可疑；
      ② 窗内每个号都必须是主窗在 [min,max] 区间里的**洞**；
      ③ 并入后主窗在该区间连续无洞。
    Katok / Lee / Weibel 的按节重排窗 min=1 或 body 非数字前缀，天然不触发。
    """
    main_nums = {}
    ex_nums = {}
    for _e in entries:
        gk, num = _e[0], _e[1]
        if 'ex' in gk.split(':'):
            ex_nums.setdefault(gk, set()).add(num)
        else:
            main_nums.setdefault(gk, set()).add(num)
    for ex_gk in sorted(ex_nums):
        parts = ex_gk.split(':')
        if len(parts) != 3:
            continue                      # 只处理 "{gi}:ex:{数字前缀}" 窗
        gi, _ex, body = parts
        if not re.fullmatch(r'\d+(?:\.\d+)*', body):
            continue                      # file / file:label 窗不参与
        main_gk = f"{gi}:{body}"
        M = main_nums.get(main_gk)
        nums = ex_nums[ex_gk]
        if not M or min(nums) <= 1:
            continue
        E = {n for n in nums if n not in M}
        if not E:
            continue
        lo, hi = min(M), max(M)
        holes = set(range(lo, hi + 1)) - M
        if not E <= holes or (set(range(lo, hi + 1)) - (M | E)):
            continue                      # 并不平主窗 → 维持原路由
        for i, _e in enumerate(entries):
            if _e[0] == ex_gk and _e[1] in E:
                entries[i] = (main_gk,) + tuple(_e[1:])
        M |= E
    return entries


def _split_restarting_windows(entries):
    """Counter-reset windows may legitimately restart *within* a window when the
    author renumbers a group from 1 (ODE《常微分方程》：§4 含三组习题 1..11 / 1..2 /
    1..8；§14 的例1 在该节内重排两次；跨节 Corollary 也各自从 1 重排)。若不拆分，同窗
    同号二现 → 误报「疑似幽灵重复节点」。

    判据（机械可验、零回归到 BLOCKING）：沿文档顺序扫描某窗编号序列，遇**下降**时仅当
    满足「真·计数器重置」形态才切窗：
      · 被重排号 ≤ 当前段的最小值（即从该组最小号重新计，典型的重排/并行计数器）；
      · 且下降处条头的 label 与段首一致（同类型项重排——`sub` 不用：本流水线把
        `## §N` 节头也计入 sub，节间本来就是合法重置边界，用 sub 反而拦住切窗）。
      `restarted_low` 已足以区分真·重排与真·错位（错位时重排号必 > 段min），无需 sub。
    切窗后段挂 `<gk>#<k>` 子窗，各段独立查缺/查序。
      · 真·重排（如 [1,2,3,1,2,3]）：1 ≤ 段min ⇒ 切，两段各单调 ⇒ 无 ghost 无缺号；
      · 真·错位（如 [1,2,3,5,4] 或 [1,2,3,2,4]）：重排号不 ≤ 段min ⇒ 不切，维持原
        BLOCKING 顺序错乱，绝不掩盖真错误；
      · 跨 § 连续计数（如 ch2 习题 1..3 接 4..8）：序列不降 ⇒ 不切，整窗 [1..8] 无缺号。
    仅作用于「出现下降」的窗；连续窗零改动 ⇒ 其他书（含 scope≠3 的带号书）无回归。
    """
    order = defaultdict(list)   # gk -> [(doc_index, num, label), ...] 文档顺序
    for i, _e in enumerate(entries):
        order[_e[0]].append((i, _e[1], _e[3]))
    for gk, lst in order.items():
        runs, cur = [], [lst[0]]
        cur_min = lst[0][1]
        for pos, (idx, num, lab) in enumerate(lst[1:], start=1):
            restarted_low = (num <= cur_min)               # 重排号 ≤ 段内最小 ⇒ 真重置
            same_identity = (lab == cur[0][2])             # 同类型项重排
            if num < cur[-1][1] and restarted_low and same_identity:
                # 🔴 2026-10-08 真·重排**第二闸门**（判据收窄，修「切窗吞掉真错位」回归）：
                #    `restarted_low` 以「当前段最小值」为锚，仅当窗口恰从该组最小号起步时
                #    才是有效锚点。主序列不从最小号起步时它会失真——实测 [41,42,35,43]：
                #    窗起步 41 ⇒ cur_min=41，35 ≤ 41 被判成「重排」⇒ 切成 [41,42] 与
                #    [35,43] 两段，各自单调 ⇒ 下方 `顺序错乱` BLOCKING 分支永不启用，
                #    真错位被静默吞掉（由 verify/tests/test_item_numbering_primed_entry.py
                #    ::test_real_misplacement_still_blocks 抓出）。
                #    真·重排的第二条硬特征：**下沉之后的号不再爬回下沉点之上**。并行/重启
                #    计数器在新段从低锚重新往上数，绝不会越过下沉前已见的最大值（ODE《常微分
                #    方程》§4 三组习题 1..11 / 1..2 / 1..8；Arnold §14.B 例1..4 与 §14.D
                #    例1..2 均如此）。反之若后续有号 > 下沉前已见最大值 ⇒ 这根计数器从未
                #    重启，只是把某条 item 印错了位置 ⇒ **拒绝切窗**，维持单一窗口交
                #    BLOCKING 顺序错乱处理（与本函数「绝不掩盖真错误」的既定契约一致）。
                _prev_max = max(n for _i, n, _l in lst[:pos])
                if any(n > _prev_max for _i, n, _l in lst[pos:]):
                    cur.append((idx, num, lab))
                    if num < cur_min:
                        cur_min = num
                    continue
                runs.append(cur)
                cur = [(idx, num, lab)]
                cur_min = num
            else:
                cur.append((idx, num, lab))
                if num < cur_min:
                    cur_min = num
        runs.append(cur)
        if len(runs) <= 1:
            continue                                  # 单调 ⇒ 不切
        for k, run in enumerate(runs):
            if k == 0:
                continue                              # 首段保留原 gk
            for idx, _n, _l in run:
                _e = entries[idx]
                entries[idx] = (f"{_e[0]}#{k}",) + tuple(_e[1:])
    return entries


def _source_item_comps_label(it, cfg):
    """Map an extraction item (ctx.items, the source contract) to
    (comps, label, group) using the SAME wildcard separator and the item's
    OWN group depth (from cfg.group_for_label) — so source + md groups align
    1:1 for the tail check regardless of which group the item belongs to.

    `levels` is replaced by `cfg` so each item is parsed at its group's depth
    (a two-level 练习 item is parsed at depth 2, a three-level 定理 at depth 3).
    * EN / two-level normalized keys carry the label inline ('定理1.1' /
      'Definition 1.1') -> label-first parse.
    * three-level keys are bare numpaths ('4.1-5') with the category in the
      separate `label` field -> use it['label'].
    * keys whose chapter slot is not an integer only（如字母章位 'A.1-1'）cannot
      be split by the integer-only _SEP -> return None (tail check gracefully
      skips those).
    """
    if not isinstance(it, dict):
        return None
    key = (it.get('key') or '').strip()
    if not key:
        return None
    lab = it.get('label')
    g = cfg.group_for_label(lab) if lab and lab != 'uncat' else cfg.uncat_group()
    _exact, _cap, re_label_first, _nf = _numpath_regexes(g.depth)
    m = re_label_first.match(key)
    if m:
        comps = _comps_of(m.group(1))
        if comps is not None:
            label = re.match(r'^(?:' + _ENTRY_LABELS + r')', key).group(0)
            return comps, label, g
    comps = _split_numpath(key, g.depth)
    if comps is not None and lab and lab != 'uncat':
        return comps, lab, g
    return None


def _md_tail_blocking(ctx, cfg, groups):
    """B-LAYER 尾部校验（阻断）.

    对每个 md 编号组，取 .md 内最大号 `last`；再在提取契约（源, ctx.items）中
    按同一分组方案（levels/scope/separate_types）找该组最大号 `smax`。若
    `smax > last` 且中间号源有而 md 无 -> 疑似尾部漏项，报 blocking。

    agent 核实后确认该节确实到此为止，可在 ignore_ch{N}.json 中登记
    ``"TAIL:{gk}"``（如 ``"TAIL:0:1.7"``）标记尾部已检查通过，suppress 该组
    所有尾部阻断。

    OCR 幻影可能抬高 smax，故差距过大(>_TAIL_GAP_CAP)时只给一条汇总提示而非
    逐号轰炸；已知稀疏号(known_gaps)/已忽略键(ignore_keys)跳过。
    """
    items = ctx.items
    if not items:
        return []
    known = ctx.ignore
    ignore = ctx.ignore

    # source max per (group_index, prefix_tuple) — keyed by GROUP, not label,
    # so a merged (combined) counter aligns correctly regardless of item label.
    src_max = {}
    for it in items:
        cl = _source_item_comps_label(it, cfg)
        if not cl:
            continue
        comps, label, g = cl
        if not comps:
            continue
        gpl = g.group_prefix_len()
        gpl_e = min(gpl, len(comps) - 1)
        prefix = tuple(comps[:gpl_e])
        num = comps[gpl_e] if gpl_e < len(comps) else 0
        if num <= 0:
            continue
        gi = cfg.ordinal.index(g)
        key = (gi, prefix)
        if num > src_max.get(key, 0):
            src_max[key] = num

    # 🔴 ODE《常微分方程》根治（2026-10-06）：`_split_restarting_windows` 把「节内/
    # 跨节多重排」的计数器窗沿重置点切成 `<gk>#<k>` 子窗，使缺号/顺序/幽灵各查各的
    # 单调子窗（零误报）。但 TAIL 比对的是「.md 最大号 vs 源契约最大号」：子窗局部最大
    # （如 Corollary#3 的 6）远小于契约全局最大（11）→ 误报 TAIL。故此处把 `#<k>` 子窗
    # 还原回基窗再取全局最大，恢复切窗前行为；真实尾部漏项（全局最大 < 源最大）仍照常报。
    def _base_gk(gk):
        if '#' in gk:
            head, _, tail = gk.rpartition('#')
            if tail.isdigit():
                return head
        return gk

    agg_max = {}
    for gk, pairs in groups.items():
        b = _base_gk(gk)
        m = max(n for n, _ in pairs)
        if m > agg_max.get(b, 0):
            agg_max[b] = m

    blocking = []
    for gk, pairs in sorted(groups.items()):
        # 🔴 练习/问题独立窗（ex:）不做 TAIL 比对：源侧 ctx.items 的分组尚未按
        # ex 窗拆分（源侧练习与条目同 (gi,prefix) 混窗，smax 被条目号抬高——
        # Katok §1.1 实测 源最大 6 vs md 3）。ex 窗仅做顺序/缺号校验，TAIL 交由
        # 人工或后续源侧分组适配。
        if ':ex:' in gk:
            continue
        # 🔴 还原基窗（剥离 _split_restarting_windows 注入的 `#<k>`），TAIL 比对以基窗
        # 全局最大为准（见上方 agg_max 注释），子窗号只用于展示无意义。
        base = _base_gk(gk)
        # `gk` is "{gi}:<body>" where <body> is the numeric prefix string,
        # "file" (uncat), or "file:<label>".
        body = base.split(':', 1)[1] if ':' in base else base
        if body == 'file':
            prefix_str, label = '', 'uncat'
        elif body.startswith('file:'):
            prefix_str, label = '', body[len('file:'):]
        elif body.startswith('ex:'):
            # 🔴 练习/问题独立编号窗（见 entries 构建处 Katok 注记）
            prefix_str, label = body[len('ex:'):], 'exercise'
        else:
            prefix_str, label = body, 'uncat'
        last = agg_max[base]
        try:
            prefix = tuple(int(x) for x in prefix_str.split('.')) if prefix_str else ()
        except ValueError:
            # Non-numeric section anchor (e.g. unnumbered `## § Appendix: ...`
            # heading used as a scope-3 window id): no numeric source-side
            # counterpart exists, so tail comparison is meaningless — skip.
            continue
        gi = int(base.split(':', 1)[0]) if ':' in base else 0
        smax = src_max.get((gi, prefix), 0)
        if smax <= last:
            continue
        # TAIL:{gk} in ignore -> agent verified section ends here, suppress all
        if f"TAIL:{base}" in ignore or f"TAIL:{base}" in known:
            continue
        gap = smax - last
        if gap > _TAIL_GAP_CAP:
            blocking.append(
                f"  WARN (BLOCKING): TAIL {base}: 源最大 {smax} 远大于 md 最大 {last}（差距 {gap}）"
                f"— 疑似 OCR 幻影或异源编号，请核实该组是否即止；"
                f"确认无误请登记 \"TAIL:{base}\" 到 ignore_ch{{N}}.json / ignore_appendix{{X}}.json")
            continue
        for n in range(last + 1, smax + 1):
            full = (prefix_str + '-' if prefix_str else '') + str(n)
            token = f"{label} {full}" if label and label != 'uncat' else full
            token_norm = f"{_norm_label(label)} {full}" if label and label != 'uncat' else full
            if (token in known or token_norm in known
                    or f"{base}:{n}" in known or f"{base}:{n}" in ignore):
                continue
            blocking.append(
                f"  WARN (BLOCKING): TAIL {base} 缺尾部号 {n}（md 最大 {last}，源最大 {smax} — "
                f"请核实章/节是否即止；确认无误请登记 \"TAIL:{base}\" 到 ignore_ch{{N}}.json / ignore_appendix{{X}}.json）")
    return blocking


def _ignored_num(gk, prefix_str, n, label_candidates, known, ignore):
    """True if item number `n` in group `gk` is a confirmed ignore / known_gap
    entry (same token logic as the gap-emit check, so a single --ignore entry
    suppresses both 缺号 and 顺序错乱 for a confirmed book-order anomaly)."""
    full = (prefix_str + '-' if prefix_str else '') + str(n)
    for lab in label_candidates:
        token = f"{lab} {full}" if lab and lab != 'uncat' else full
        token_norm = f"{_norm_label(lab)} {full}" if lab and lab != 'uncat' else full
        if (_norm_sep(token) in known or _norm_sep(token_norm) in known
                or _norm_sep(f"{gk}:{n}") in known
                or f"{gk}:{n}" in ignore
                or _norm_sep(full) in known or full in ignore):
            return True
    return False


# ------------------------------------------------------------------ grouping
# Grouping is driven by the BookConfig.ordinal GroupConfig array (see
# config.GroupConfig).  Each entry's label is mapped to its group via
# cfg.group_for_label(); the group index namespaces the counter key so
# different groups NEVER merge.  The old `separate_types` (SEP_COMBINED /
# SEP_PER_TYPE) switch is gone.





def _section_anchors(txt):
    """扫描 md 的 `##..#### §` 标题，返回 (offsets, anchors) 平行列表。

    Section anchors for prefix-less entries: single-level books (ordinal
    type 1, e.g. do Carmo "Example 4") print NO numeric prefix on items and
    reset their counters PER SECTION (scope==3).  A whole-file window would
    fabricate false 缺号/顺序错乱 (§2-2 Example 6 followed by §2-3 Example 1
    looks like a restart).  When the md carries `## §` headings, use the
    current section as the true window prefix for prefix-less entries of
    scope-3 groups; entries carrying a numeric prefix and non-section-scoped
    groups are untouched (zero regression).  The anchor id is the first token
    after § (numbered "2-2" / appendix-style "2-A" / descriptive word for
    unnumbered sections) so every distinct `## §` heading resets the window.
    🔴 锚点层级感知：裸字母子块标题 `### §A` **继承父节窗口**（不另开一窗）。
    印刷体例里节内计数器横跨 A./B./C. 子块连续编号（Arnold《经典力学的数学方法》
    §32 的 问题1..15 分布在五个字母块中），旧逻辑把 "32.D" 当独立窗口就把连续序列
    切开、假报「缺号 1..3」（字母材料化后 ch7 一次 65 条 blocking，2026-09-29 实测）。
    旧逻辑想防的「不同节下同名字母块并窗」（§24.B 的定理3、4 与 §25.B 的定理1 混成
    seq=[3,4,1]）由父节锚天然区分（"24" vs "25"）。父节未知时仍退化为裸字母锚。
    数字型深层子标题（谷超豪 "### §2"）与节内子小节头（Rosen "### §1.1.3"）行为不变。
    """
    _sec_pos = []   # sorted heading start offsets
    _sec_str = []   # parallel section ids
    _cur_num = None  # 最近一个两级（数字）节的 token，供字母子块拼路径
    for _m in re.finditer(r'^(#{2,4})[ \t]*§[ \t]*([^\n]*)$', txt, re.M):
        _toks = (_m.group(2) or '').strip().split()
        if not _toks:
            continue
        _tok = _toks[0].strip(':.，,；;')[:24]
        if _cur_num and _tok.startswith(_cur_num + '.'):
            # 🔴 标题包含性（Rosen《Discrete Mathematics》8e 实测 2026-09-25）：
            # token "1.1.3" 以当前节号 "1.1" 为前缀 → 这是**节内印刷子小节头**
            # （type1/scope3 书计数器在 §1.1 级重置、不在 1.1.x 级重起），
            # 例10..13 挂在 "## §1.1.3" 下若另开窗口会假报「缺号 1..9」（ch1
            # 实测 141 条 blocking 全由此出）。不注册锚点，父节窗口继续有效。
            # Gu 超豪式「### §2」（token 不以父节号开头）不受影响——它是真重启边界。
            continue
        if _cur_num and re.match(r'^[A-Z]$', _tok):
            # 🔴 字母子块不是计数器窗口边界（Arnold《经典力学的数学方法》ch7 实测
            # 2026-09-29）：印刷体例里 §32 的 问题1..15 横跨 A./B./C./D./E. 五个字母
            # 子块连续编号，把 "32.D" 当独立窗口就切成 4..8 / 9..15 两段，各段都被判
            # 「缺号 1..3」——字母材料化后一章一次假报 65 条 blocking。
            # 旧的「24.A / 25.B」分窗只为了防**跨节**并窗（裸字母 "B" 把 §24.B 与
            # §25.B 混成 seq=[3,4,1]），继承父节锚同样达到该目的（窗 = "24" vs "25"），
            # 且不再切开节内连续计数器。父节未知时（_cur_num 为空）维持旧行为。
            continue
        if len(_m.group(1)) == 2:
            # 🔴 无父节的字母块同样**不是**窗口边界（Arnold《经典力学的数学方法》
            # 附录B 实测 2026-09-29）：附录把字母块升到 `## §A`，而全篇只有**一条**
            # 定理计数器（定理1..6 印在块 D、7..10 在块 F、11..12 在 H、13 在 J、
            # 14..15 在 K），逐字母开窗就把连续序列切开 → 假「1:F 缺号 1..6」
            # （BLOCKING，整章卡死）。不注册锚点 = 整篇共用一个窗（`gi:file`），
            # 与上面「字母子块继承父节」同源；真按字母重启计数的书其条头自带
            # 前缀（`Theorem A.1`）走 prefix_str 分支，本判据碰不到。
            if _cur_num is None and re.match(r'^[A-Z]$', _tok):
                continue
            # 两级节（或任何非单大写字母 token 的标题）：锚 = 自身 token
            _anchor = _tok
            if re.match(r'^\d', _tok):
                _cur_num = _tok
        elif not re.match(r'^[A-Z]$', _tok):
            # 深层（###/####）非单字母 token。数字 token 是「节内计数器重起」
            # 分窗标记（write-source 在印刷小节头/计数器重起处输出 "### §2"；
            # 谷超豪《数学物理方程》ch6 §4 实测：一节内两套 性质1–4 计数器）：
            # 锚 = 父节 + 子 token（"4-2"），避免跨节同号子块并窗成假乱序。
            if re.match(r'^\d', _tok) and _cur_num:
                _anchor = f"{_cur_num}-{_tok}"
                # 父节游标不变：后续同级 ### 锚继续挂在同一 ## § 下
            else:
                _anchor = _tok
        else:
            # 单大写字母子块且**父节未知**（全书无 `## §<数字>` 头）：退化为裸字母锚，
            # 维持旧注册行为（有父节时上面的分支已把它并回父节窗口）。
            _anchor = _tok
        _sec_pos.append(_m.start())
        _sec_str.append(_anchor)
    return _sec_pos, _sec_str


def _subblock_anchors(txt):
    """(offsets, tokens) for EVERY `^##..#### §` heading, letter sub-blocks included.

    与 `_section_anchors` 的分工：那边是**计数器窗口**边界，字母子块必须继承父节
    （Arnold §32 的 问题1..15 横跨 A./B./C./D./E. 连续编号，切开就假报缺号）；
    本表只服务一件判据——区分「同号二现」究竟是**印面重启/并行计数器交错**还是
    真幻影（正文引用被误建成条目节点）。判据要看得见 `### §C` 这一层，所以这里
    一律注册，不做任何继承/包含性豁免。取不到任何标题时返回空表 → 判据退化为
    「全部同子块」，即维持旧行为（fail-closed，宁误报不漏报）。
    """
    pos, tok = [], []
    for m in re.finditer(r'^(#{2,4})[ \t]*§[ \t]*([^\n]*)$', txt, re.M):
        toks = (m.group(2) or '').strip().split()
        if not toks:
            continue
        pos.append(m.start())
        tok.append(toks[0].strip(':.，,；;')[:24])
    return pos, tok


def _md_gap_blocking(ctx):
    """Return (BLOCKING, WARNING, present_md_keys) for item-number gaps found
    in the written .md, grouped by the per-book numbering convention carried on
    `ctx.config` (built once by the ConfigLoader from
    <book>/_extract/verify_config.json — no ad-hoc file IO here).  The
    separator is a built-in wildcard; numbering level is variable (1/2/3).

    Default is STRICT (no omissions allowed): any discontinuity in a numbering
    group hard-blocks until verified.  Books that legitimately number items
    sparsely (e.g. a chapter with only 'Lemma 2.5') should record the confirmed
    sparse tokens in config `known_gaps` so they are suppressed instead of
    false-FAILing.  `strict: false` downgrades gaps to advisory warnings."""
    cfg = ctx.config
    known = ctx.ignore
    evidenced_ignore = getattr(ctx, 'evidenced_ignore', set())
    if not ctx.md_file:
        return [], [], set(), []
    try:
        with open(ctx.md_file, encoding='utf-8-sig') as stream:
            txt = stream.read()
    except Exception as exc:
        # B 层 ORDERING 是 BLOCKING 判据；读不到 md 绝不能返回全空账本（= PASS）。
        raise RuntimeError("B 层 _md_gap_blocking 读取 md 失败: %s (%r)"
                           % (ctx.md_file, exc)) from exc

    # Grouping is now driven by the BookConfig.ordinal GroupConfig array.  For
    # each entry we parse its (comps, label) at the MOST SPECIFIC depth that
    # matches (descending over the distinct group depths), then map the label
    # to its group and use THAT group's prefix length.  Parsing at the highest
    # depth first means a three-level "4.1-5" is captured fully even when a
    # two-level 练习 group also declares depth 2.
    #
    # Section anchors for prefix-less entries — see `_section_anchors` above
    # for the full semantics (scope-3 windows / Arnold letter blocks / Rosen
    # containment rule).
    _sec_pos, _sec_str = _section_anchors(txt)

    def _cur_sec(pos):
        import bisect as _bisect
        i = _bisect.bisect_right(_sec_pos, pos) - 1
        return _sec_str[i] if i >= 0 else None

    _sub_pos, _sub_str = _subblock_anchors(txt)

    def _cur_sub(pos):
        import bisect as _bisect
        i = _bisect.bisect_right(_sub_pos, pos) - 1
        return _sub_str[i] if i >= 0 else None

    _depth_candidates = sorted({g.depth for g in cfg.ordinal}, reverse=True)
    entries = []  # (group_key, item_num, unique_key, label, prefix_str, primed, sub_block, cont)
    _demoted = []  # 习题窗两步法候选：(entries 下标, gi, prefix_str, item_num)
    _bare_pending = []  # 裸号习题头候选：(entries 下标, 主窗 gk, key)
    # 🔴 契约习题键（无标签条头的路由真值，判据见 `_contract_exercise_keys`）
    _ex_keys = _contract_exercise_keys(ctx.ext_dir, ctx.ch)
    for span in _SPAN_RE.finditer(txt):
        # 🔴 仅把「块级」加粗（`**…**` 位于行首或块引用 `>` 内）当作条头；
        # 行内加粗（如 LaTeX 上标 `V^{**}` 跨句、或 `- **1 型文法**` 列表项里的
        # 术语）不是条头，误当成条头会与真条目撞号、假报「疑似幽灵重复节点」。
        if not _is_block_start(txt, span.start()):
            continue
        inner = span.group(1).strip()
        parsed = None
        for lv in _depth_candidates:
            parsed = _parse_entry(inner, lv, ctx.language)
            if parsed:
                break
        if not parsed:
            continue
        comps, label = parsed
        if not comps:
            continue
        label, _demoted_word = _norm_entry_label(label)
        g = cfg.group_for_label(label)
        gi = cfg.ordinal.index(g)
        gpl = g.group_prefix_len()
        # Per-entry cap so a mismatched `levels` can never index out of range.
        gpl_e = min(gpl, len(comps) - 1)
        prefix = tuple(comps[:gpl_e])
        item_num = comps[gpl_e] if gpl_e < len(comps) else 0
        prefix_str = '.'.join(str(c) for c in prefix)
        if prefix_str:
            gk = f"{gi}:{prefix_str}"
        elif g.scope == 3:
            # Section-scoped counters: window by the current `## §` heading
            # (see anchors above); before the first heading keep file window.
            sec_str = _cur_sec(span.start()) if _sec_pos else None
            if sec_str:
                prefix_str = sec_str
                gk = f"{gi}:{prefix_str}"
            elif label and label != 'uncat':
                gk = f"{gi}:file:{label}"
            else:
                gk = f"{gi}:file"
        elif label and label != 'uncat':
            gk = f"{gi}:file:{label}"
        else:
            gk = f"{gi}:file"
        # present_md key uses the dash form ("C.S-N") so the extraction-side
        # OCR-suppression filter (which builds "sec-num") can match it.
        key = f"{prefix_str}-{item_num}" if prefix_str else str(item_num)
        # 🔴 Katok 2026-09-13：练习/问题环境在书中独立于条目计数器按节重排
        # （Exercise 1.1.1 = §1.1 第 1 题，与 Definition 1.1.1 同形不同序），
        # 而 many books 的 config 把 Exercise 与条目词映射进同一 ordinal 组
        # （实测 gi 同为 0）——练习重排的 1 混进条目序列被误判「顺序错乱」
        # （Katok 23 章 md 层 65 处假 BLOCKING）。练习/问题强制独立编号窗：
        # gk 中段插 'ex'（body 解析处识别；组 id 数值不变，cfg.ordinal[gi]
        # 回读不受影响），练习缺号/顺序校验在独立窗内进行。
        _lab = (label or '').strip().lower().rstrip('*')
        # exercise_shared_numbering（Lee 体例）：练习与定理/例共用章内同一条
        # 1..N 序列，此处不得为 exercise 另开窗，否则定理号全被报成「练习缺号」。
        # Problem 无论何种模式都独立开窗——它用 N-M 编号（Lee 章末 Problems
        # 印作 "1-1."），与条目的 N.M 不同形，并入会与 Theorem 1.1 撞号。
        # 🔴 '练习' 是 CN 译版对 Exercise 的常用标签（Weibel 2026-09 实战：漏它
        # 则 CN 侧 练习X.Y.n 落进条目窗造成「同号二现」WARN 一片）。
        _shared = bool(getattr(cfg, 'exercise_shared_numbering', False))
        # 🔴 Vakil（type8 uncat 合并计数器）实测：全书只有一条 C.S.X 共享序列，
        # 练习/问题/习题条头（「20.1.7 练习」「12.1.3 问题」）本身就是该序列的
        # 成员，绝不能另开 ex 窗——否则主窗报假「缺号」。判据 = 该 label 解析到
        # 的组就是 uncat 合并组（g.is_uncat）。真·独立习题计数器（Weibel/Lee 的
        # 具名 Exercise 组，is_uncat False）不受影响，仍照常开窗。
        _combined = bool(getattr(g, 'is_uncat', False))
        # 🔴 共享计数器的书里 **Problem 也可能是同一条序列的成员**（Etingof《群表示论》
        # 2026-09-27 实测）：该书章内只有一条 1..N 计数器，习题印作 "Problem 1.20"
        # （紧接 Definition 1.19 续号、与条目同形）。只按 label 把 Problem 塞进
        # `:ex:` 窗会造成双向假缺号——主窗把练习号当缺号、练习窗把条目号当缺号
        # （ch1 一次 58 条假 BLOCKING）。判据取**序标形态**：点号多段（1.20）=
        # 与条目同形 → 留在主窗；Lee 式 "Problem 1-1"（短横、章末独立题号）
        # 仍照常开窗，不与 Theorem 1.1 撞号。
        _stays_main = _shared and (
            _lab in ('exercise', 'exercse', '习题', '练习')
            or (_lab in ('problem', 'problems', '问题')
                and re.search(r'\d+\.\d+', inner) is not None))
        _routed_ex, _bare_ex = _exercise_window_routing(
            _lab, prefix_str, key, _ex_keys,
            combined=_combined, shared=_shared, stays_main=_stays_main,
            demoted_word=bool(_demoted_word))
        if _bare_ex:
            # 裸号习题头：先按主窗登记，窗算术之后再按「同号二现」碰撞决定去留
            _bare_pending.append((len(entries), gk, key))
        elif _routed_ex:
            if ':' in gk:
                _gh, _gb = gk.split(':', 1)
                gk = f"{_gh}:ex:{_gb}"
            else:
                gk = f"{gk}:ex"
        if _demoted_word and prefix_str and not _routed_ex:
            # 习题词内嵌于专名（'~Word'）：暂存候选，窗算术两步法稍后裁决。
            _dw_norm = _norm_label(_demoted_word)
            _dgi = cfg.ordinal.index(cfg.group_for_label(_dw_norm))
            _demoted.append((len(entries), _dgi, prefix_str, item_num))
        # 🔴 续部标记可能落在**加粗之内**（ch4/ch6 形）或**加粗之后的描述性题名**
        #    里（ch7 §7.1 形："**例 7.1.1** Poisson（续）。"）。把加粗后的同一行
        #    余下文本一并交给 _is_continuation_head，两种写法都能命中。
        _nl = txt.find('\n', span.end())
        _after = txt[span.end():_nl] if _nl != -1 else txt[span.end():]
        entries.append((gk, item_num, key, label, prefix_str,
                        _own_number_primed(inner), _cur_sub(span.start()),
                        _is_continuation_head(inner, _after)))

    _resolve_bare_ex_candidates(entries, _bare_pending)
    _resolve_demoted_entries(entries, _demoted)
    _merge_orphan_ex_windows(entries)
    _split_restarting_windows(entries)

    groups = defaultdict(list)
    # 🔴 顺序错乱检测必须按 (prefix, type) 分组，不能仅按 prefix_str 混排所有类型。
    # 许多书（如 Koopman Ch1）每个条目环境在章内独立编号（Definition 1.1 /
    # Proposition 1.1 / Example 1.1 / Remark 1.1 同为 ".1"），类型重置导致 "1"
    # 出现在更大编号之后——这是合法重置，非错位。仅按 prefix_str 混排会把这种
    # 合法重置误判为 BLOCKING 顺序错乱。gk 已编码类型(group index)，与「缺号」
    # 检查保持一致地按 gk 分组即可正确按类型隔离顺序校验。
    section_order = defaultdict(list)   # gk -> [item_num,...] 阅读顺序（按类型隔离，用于顺序错乱检测）
    # 与 section_order **同序平行**的出现明细 (num, label, sub_block)，专供
    # 「幽灵重复」判据把同号二现归到「同标签 + 同子块」——见下方 WARN 分支。
    section_order_meta = defaultdict(list)
    present_md = set()
    # 🔴 续部位次（(continued)/（续））不占编号序列的第二个席位（本书 ch7 §7.1
    #    实测）：它是同一条目的延续，却带着原编号。它被计入序列时，与原条目之间的
    #    字号下沉会趟开 `_split_restarting_windows` 的重置切窗（主窗 [1,2,3,4] +
    #    续窗 [1,4]），续窗只有 {1,4} ⇒ 2、3 被报成硬 BLOCKING「缺号」，而它们
    #    其实在主窗里真实存在。故：该号已由**非续位**占据时，续位不再计入任何编号
    #    序列（缺号窗 groups / 顺序窗 section_order）——与既有的「幽灵重复」判据
    #    （只数 `if not _c` 的非续出现）同一口径。
    #    🔴 反向锁：某号**只**以续位出现（原条目缺失）时照常计入，绝不以此隐藏
    #    真缺项。
    _owned = defaultdict(set)   # 基窗 gk -> 已被非续位占据的号集合
    for _gk, _n, _k, _l, _p, _pr, _s, _c in entries:
        if not _c:
            _owned[_gk.split('#', 1)[0]].add(_n)
    for gk, num, key, label, prefix_str, primed, sub, cont in entries:
        # present_md 记录「该号在 .md 中确有出现」，续位也算出现 ⇒ 无条件登记。
        present_md.add(key)
        if cont and num in _owned[gk.split('#', 1)[0]]:
            continue          # 续位：该号已由原条目占据，不再单列
        # Group by `gk` ONLY.  `gk` already encodes the separation decision:
        # per-type mode embeds the label ("C.S:LABEL"), combined mode does not
        # ("C.S").  Re-adding `label` here would split a combined section into
        # per-type sub-sequences -> false "缺号" (the original bug).
        groups[gk].append((num, key))
        # 阅读顺序记录（无论 per-type/combined，同一节前缀 §C.S 的编号按出现先后入列，
        # 用于跨类型顺序错乱检测：例如 2.6-8 这种 Example 掉到 2.6-11 这种 Lemma 之后）。
        # 🔴 撇号重述项（Theorem 35'）不占主计数器席位，不入阅读顺序窗，否则
        # 「35 出现在 42 之后」的合法印面会被误判 BLOCKING 错位（见上 _PRIME 注释）。
        if not primed:
            section_order[gk].append(num)
            section_order_meta[gk].append((num, label, sub, cont))

    # --- route-A: .md 自身引用的 Table/Figure 编号，序列查缺时跳过 -------------
    # Fraleigh 把表/图编入连续章节序号，但 .md 把它们写成正文（如 "Table 1.20
    # defines..."）或加粗条头（**Figure 39.2**），并非定理/例类加粗条目。合并
    # 序列查缺会把表/图号误判为缺失条目。此处直接扫描 .md 文本，凡显式出现
    # "Table/Figure CH.N"（含复数/大小写）的编号，emit 时跳过——它们不是真实缺项。
    # 不依赖（可能不完整的）结构契约，纯从 .md 自身引用判定，书确实编号的
    # 定理/例等不受影响。
    md_uncat = set()
    # 匹配 "Table/Figure CH.N" 及其列表形式（"Tables 32.7 and 32.8" /
    # "Figures 3.9, 3.10" 等），整段内提取所有 CH.N 编号一并排除。
    # 缩写 "Fig." / "Fig" / "Figs." 一并纳入（Fraleigh 正文用 "Fig. 47.4"）。
    for m in re.finditer(
            r'(?i)(?:tables?|figs?\.?|figures?)\s*\d+\.\d+'
            r'(?:(?:\s*(?:,|and|&|，)\s*)\d+\.\d+)*', txt):
        for nm in re.finditer(r'(\d+)\.(\d+)', m.group(0)):
            try:
                md_uncat.add(((int(nm.group(1)),), int(nm.group(2))))
            except ValueError:
                pass

    ignore = ctx.ignore
    # Normalize known_gaps separators (dot <-> dash) so user-written dot form
    # matches the dash-form emit tokens.
    known = {_norm_sep(x) for x in ctx.ignore}
    blocking, warnings = [], []

    for gk, pairs in sorted(groups.items()):
        # `gk` is "{gi}:<body>" where <body> is the numeric prefix string,
        # "file" (prefix-less, uncat label), or "file:<label>" (prefix-less,
        # labelled).  The group index `gi` namespaces counters so different
        # groups never merge.
        body = gk.split(':', 1)[1] if ':' in gk else gk
        if body == 'file':
            prefix_str, label = '', 'uncat'
        elif body.startswith('file:'):
            prefix_str, label = '', body[len('file:'):]
        elif body.startswith('ex:'):
            # 🔴 练习/问题独立编号窗（见 entries 构建处 Katok 注记）
            prefix_str, label = body[len('ex:'):], 'exercise'
        else:
            prefix_str, label = body, 'uncat'
        # Recover the human-readable label(s) carried by this group so the emit
        # token matches `ignore` / `known_gaps` entries written as e.g.
        # "Theorem 12.3".  v2 groups by `gi:prefix` (the group index `gi`
        # encodes the label via group_for_label), so the label is NOT part of
        # the grouping key and must be re-derived here.  Without this, per-type
        # groups emit a bare "12-3" token that never matches a "Theorem 12.3"
        # ignore entry -> confirmed-sparse numbers false-BLOCK (regression vs
        # the old label-bearing token from separate_types:1 mode).
        label_candidates = [label]
        try:
            gi = int(gk.split(':', 1)[0])
            g = cfg.ordinal[gi]
            if not g.is_uncat:
                label_candidates = list(g.name)
        except (ValueError, IndexError):
            pass
        nums = sorted(n for n, _ in pairs)
        present = {n for n, _ in pairs}
        first, last = nums[0], nums[-1]
        size = len(nums)

        def emit(n):
            # route-A: .md 自身以 "Table/Figure CH.N" 引用的编号（Fraleigh 编入
            # 连续序号但写成正文/加粗条头）不是缺失条目，直接跳过，不报缺号。
            if prefix_str:
                try:
                    pref_tuple = tuple(int(x) for x in prefix_str.split('.'))
                except ValueError:
                    pref_tuple = None
            else:
                pref_tuple = ()
            if pref_tuple is not None and (pref_tuple, n) in md_uncat:
                return
            # Human-readable token used for known_gaps / ignore matching, e.g.
            # "Theorem 12.3".  Both the raw token (original label language) and
            # the EN-normalized token are accepted, so a known_gaps entry
            # written in English also suppresses its Chinese counterpart.  For
            # per-type groups the label is re-derived from the group index
            # (label_candidates) so an ignore entry "Theorem 12.3" matches the
            # emitted token even though the grouping key only carries `gi`.
            full = (prefix_str + '-' if prefix_str else '') + str(n)
            matched = False
            matched_token = None
            for lab in label_candidates:
                token = f"{lab} {full}" if lab and lab != 'uncat' else full
                token_norm = f"{_norm_label(lab)} {full}" if lab and lab != 'uncat' else full
                for cand in (token, token_norm, f"{gk}:{n}", full):
                    if _norm_sep(cand) in known or cand in ignore:
                        matched = True
                        matched_token = cand
                        break
                if matched:
                    break
            if matched:
                # 审核护栏：ignore 只应抑制「.md 中真实存在」的条头，不得掩盖
                # 「源侧序列洞」（被忽略的编号在 .md 中本就不存在）。
                # 但若该 ignore 已附 VERIFIED-SPARSE 证据（agent 已核对源书，确认是
                # 共享计数器 / 作者稀疏编号，非真实缺项），则与 audit_ignore.py 的
                # ACCEPTED 判定保持一致 → 不再重复告警；未附证据者仍照常告警，护栏不弱化。
                if n not in present:
                    if (evidenced_ignore
                            and (matched_token in evidenced_ignore
                                 or _norm_sep(matched_token) in evidenced_ignore)):
                        return
                    warnings.append(
                        f"  [IGNORE-SUSPECT] {gk} 缺号 {n}（序列 {first}..{last}）："
                        f"ignore 条目掩盖了一个源侧序列洞（{full} 在 .md 中并不存在），"
                        f"疑似隐藏真实缺项。请核对源书：若确为稀疏编号请在 ignore 注明举证；"
                        f"若 .md 本应含 {full} 请用 manual_overrides 补回，勿用 ignore 隐藏。")
                return
            msg = (f"{gk} 缺号 {n}（序列 {first}..{last} 不连续 — "
                   f"严格模式：请核对源书确认是稀疏编号(登记 ignore)还是确有遗漏(应补写)）")
            if cfg.strict:
                blocking.append("  WARN (BLOCKING): " + msg)
            else:
                warnings.append(msg)

        # 中间缺号（序列内部的洞）：最可疑，总是提示
        for n in range(first + 1, last):
            if n not in present:
                emit(n)
        # 首项缺失（first>1）：仅当序列较长(>=3)时提示，避免单发条目的噪声
        if first > 1 and size >= 3:
            for n in range(1, first):
                if n not in present:
                    emit(n)

    # --- 顺序校验 (ORDERING, 始终 BLOCKING) ---
    # 同「节前缀(prefix_str)」内，阅读顺序中的编号必须单调不减；若某编号出现在
    # 更大编号之后（如 §2.6 阅读顺序 …7,9,10,11,8），即为「编号错位」（8 号掉到
    # 后面），属确定性错误：只依赖 markdown 自身编号序列，与契约 page_start 无关
    # （即使契约被习题/交叉引用污染也会命中，因为只比对 .md 自身的编号顺序）。
    # 此类"靠后的号跑到前面之后"必须硬阻断、不得 PASS（用户明确要求：不能要）。
    # 去重：同编号只保留最后一次"真实定义"出现，排除章首目录/TOC 与证明标题
    # "X.Y-Z 的证明"（已被 _parse_entry 过滤）造成的伪回归。
    for gk_key, seq in sorted(section_order.items()):
        if len(seq) < 2:
            continue
        # gk = "{gi}:{prefix_str}"（类型已编码在 gi 中）；还原展示用的前缀。
        _parts = gk_key.split(':', 1)
        pref = _parts[1] if len(_parts) > 1 else gk_key
        if pref == 'file' or pref.startswith('file:') or pref == '':
            pref = '<章级>'
        # 还原本组的标签候选（与 缺号 emit 同口径），供 ignore 令牌匹配
        # 「Theorem 1.23 / 定理 1.23 / 1.23」等写法。
        label_candidates = ['uncat']
        try:
            gi = int(gk_key.split(':', 1)[0])
            g = cfg.ordinal[gi]
            if not g.is_uncat:
                label_candidates = list(g.name)
        except (ValueError, IndexError):
            pass
        # 🔴 对照契约已知非单调编号：若某编号属已登记 ignore/known_gaps（即已
        # 经 agent 核实确为源书真实印刷顺序，而非我方错位），从本组序列剔除后再
        # 做单调校验——只抑制"确认的书异"，真实错位（未被 ignore 的号）仍照常
        # 报 BLOCKING。这与 缺号 emit 共用同一 _ignored_num 令牌逻辑，保证单条
        # ignore 同时压制 缺号 与 顺序错乱 两类告警。
        seq_f = [n for n in seq
                 if not _ignored_num(gk_key, pref, n, label_candidates, known, ignore)]
        # 与 seq_f 同过滤口径的出现明细（判据只依赖号 n，故两表逐项对齐）。
        meta_f = [(n, lab, sub, cont) for (n, lab, sub, cont) in section_order_meta.get(gk_key, [])
                  if not _ignored_num(gk_key, pref, n, label_candidates, known, ignore)]
        last_pos = {}
        for i, num in enumerate(seq_f):
            last_pos[num] = i
        ordered = [num for num, _ in sorted(last_pos.items(), key=lambda kv: kv[1])]
        # 🔴 Katok 2026-09-13：幽灵重复节点（正文引用被 build_structure 误当条目
        # 头建出同号重节点，如 §1.1 的第二个 定义1.1.1「Thus any such map…」）
        # 使序列出现同号二现。按「保留首次」去重后若单调，则为重复节点伪影而非
        # 真实错位 → 降级为非阻断 WARN（重复编号仍列出供清理）；真实错位
        # （去重后仍非单调）照旧 BLOCKING。
        first_pos = {}
        for i, num in enumerate(seq_f):
            first_pos.setdefault(num, i)
        ordered_first = [num for num, _ in sorted(first_pos.items(), key=lambda kv: kv[1])]
        monotone_first = all(ordered_first[i] >= ordered_first[i - 1]
                             for i in range(1, len(ordered_first)))
        for i in range(1, len(ordered)):
            if ordered[i] < ordered[i - 1]:
                if monotone_first:
                    # 🔴 2026-10-03 判据收窄（跨语料普查 `tools/census_ghost_rows.py`
                    # 实测 49 行 / 8 书，绝大多数不是幻影）：同号二现有两类**印面
                    # 合法的多计数器交错**——
                    #   A. 节内字母子块重启：Arnold §14.B 的 例1..4 与 §14.D 的 例1..2、
                    #      §8.D 与 §8.E 的 问题1..；ODE《常微分方程》ch1 每节 问题N 重启；
                    #   B. 合并窗内跨类型各自起号：Katok §9.2 的 Example 9.2.1 与
                    #      Proposition 9.2.1、Weibel §6.5 的 Definition 6.5.1 与
                    #      Exercises 6.5.1。
                    # 旧判据把整窗的同号一律说成「正文引用误建为条目节点」，既假又
                    # 稀释真信号。现只报**同标签 + 同子块**的同号二现（= 真幻影形态，
                    # Katok §1.1 的第二个 定义1.1.1 正是此形），跨标签/跨子块一律放行。
                    # 🔴 只收窄 WARN 分支：BLOCKING 分支与顺序判据一字未动，真错位
                    # （如 2.6-8 排在 2.6-11 之后，去重后仍非单调）照旧硬阻断。
                    # 子块锚取不到（md 无 `§` 标题）时所有出现落同一锚 → 旧行为不变。
                    _by_key = defaultdict(list)
                    for n, lab, sub, cont in meta_f:
                        _by_key[(lab, sub)].append((n, cont))
                    # 🔴 续块（(continued)/（续））是同一条目的延续而非独立出现：
                    # 只有同一 (标签, 子块) 桶内**非续**出现 ≥2 次才是真幻影形态
                    # （Katok §1.1 的第二个 定义1.1.1）。合法续部到更大编号之后
                    # 不再误报（elements-of-large-sample-theory ch4/ch6 实测）。
                    dups = set()
                    for _vals in _by_key.values():
                        _real = [n for n, _c in _vals if not _c]
                        dups.update(n for n in set(_real) if _real.count(n) > 1)
                    dups = sorted(dups)
                    if dups:
                        warnings.append(
                            f"  WARN (non-blocking): 疑似幽灵重复节点 @{pref} [gk={gk_key}]: "
                            f"同号二现 {dups}（同标签同子块，保留首次去重后单调）——正文引用"
                            f"被误建为条目节点，请核对源书并清理契约中的重复节点。")
                else:
                    blocking.append(
                        f"  WARN (BLOCKING): 顺序错乱 @{pref} [gk={gk_key} seq={seq_f}]: 编号 {ordered[i]} "
                        f"出现在更大编号 {ordered[i-1]} 之后（去重后阅读顺序 {ordered}）→ "
                        f"疑似条目错位（如 2.6-8 被排到 2.6-11 之后）。请核源书真实顺序，"
                        f"将 {pref}-{ordered[i]} 移到正确位置。")
                break  # 每节只报一次，避免洪水

    # 尾部校验：.md 最大号 vs 提取契约（源）同组最大号（非阻断）
    if os.environ.get('BKS_DEBUG'):
        for gk_key, seq in sorted(section_order.items()):
            print(f"  [DEBUG] order {gk_key}: {seq}", file=sys.stderr)
    # 尾部校验已在 run() 层通过 _md_tail_blocking 统一处理，此处不再重复调用
    tail_warnings = []

    return blocking, warnings, present_md, tail_warnings, groups


# ---------------------------------------------------------------------------
# 提取侧查漏：整类首项缺失 (Q) + over-mark 守卫。
# EXTRACT 侧只供给数据（items/entry_keys/all_keys/label_warns），查漏逻辑统一由 B 层处理；
# 复用 B 现有 `blocking` / `warnings` 键，不加新契约键。
# ---------------------------------------------------------------------------
CAT_WORDS = ['定义', '定理', '引理', '推论', '命题']
EN_TO_CN = {'Definition': '定义', 'Theorem': '定理', 'Lemma': '引理',
            'Corollary': '推论', 'Proposition': '命题'}
# OCR 字母↔数字容错（章号首位）：扫描 raw page JSON 时把 A→4, B→8, O→0 …
OCR_DIGIT = {'O': 0, 'o': 0, 'Q': 0, 'D': 0, '0': 0,
             'I': 1, 'l': 1, 'i': 1, '1': 1,
             'Z': 2, 'z': 2, '2': 2,
             'A': 4, 'a': 4, '4': 4,
             'S': 5, 's': 5, '5': 5,
             'G': 6, '6': 6,
             'T': 7, 't': 7, '7': 7,
             'B': 8, 'b': 8, '8': 8,
             'g': 9, '9': 9}


def _norm_ch(s):
    if s.isdigit():
        return int(s)
    return OCR_DIGIT.get(s)


# raw-text OCR-tolerant heading patterns (block-anchored with ^):
_CH = r'([0-9A-Za-z])'
_BOOK_LABEL_RES = [
    re.compile(r'^\s*(定义|定理|引理|推论|命题)\s*' + _CH + SEP_TIGHT + r'(\d+)' + SEP_TIGHT + r'(\d+)\b'),          # 定义4.7-1
    # EN: third component REQUIRED + `(?![0-9])` tail (not `\b`).  Leinster
    # 2014 measured: OCR glues the trailing word onto the number
    # ("Definition 1.2.1Let", "Definition 1.3.17A functor"); the old optional
    # third group + `\b` backtracked to a TWO-component match and recorded a
    # phantom item number 0, which _merged_category_first_missing then
    # reported as a fake "first item 0 missing" BLOCKING.  Requiring the third
    # component and replacing `\b` with a digit negative-lookahead keeps glued
    # letter forms intact and drops bare two-number mentions ("Definition 4.7")
    # instead of registering them as number-0 items.  Heuristic only (Q-into-B
    # category-first gate); strictly fewer false positives, zero regression.
    re.compile(r'^\s*(Definition|Theorem|Lemma|Corollary|Proposition)\s*' + _CH + SEP_TIGHT + r'(\d+)' + SEP_TIGHT + r'(\d+)(?![0-9])', re.IGNORECASE),  # Definition 4.7.N (glue-tolerant)
    re.compile(r'^\s*' + _CH + SEP_TIGHT + r'(\d+)' + SEP_TIGHT + r'(\d+)\s*(定义|定理|引理|推论|命题)'),            # 4.7-1 定义
]


def _scan_book_category_items(ch, start, end, ext_dir):
    """Scan raw page JSON text blocks for category-heading items, OCR-tolerant on
    the chapter's first char (A→4 etc). Returns {(sec, cat): sorted[num,]}.
    Block-anchored (^) so cross-references like '由定义 4.7-1' are excluded."""
    by = defaultdict(list)
    _pdir = resolve_page_dir(ext_dir, ch)
    for p in range(start, end + 1):
        fp = os.path.join(_pdir, f'page_{p:03d}.json')
        if not os.path.exists(fp):
            continue
        try:
            d = page_json.PageJson.load(fp).data
        except Exception:
            continue
        for blk in d.get('text', []):
            t = blk.get('text', '').strip()
            if not t:
                continue
            for ri, rgx in enumerate(_BOOK_LABEL_RES):
                m = rgx.match(t)
                if not m:
                    continue
                if ri == 0:                      # 定义4.7-1
                    cat = m.group(1); chc = m.group(2)
                    sec = int(m.group(3)); num = int(m.group(4))
                elif ri == 1:                    # Definition 4.7[-N]
                    cat = EN_TO_CN.get(m.group(1).title(), '定义')
                    chc = m.group(2); sec = int(m.group(3))
                    num = int(m.group(4)) if m.group(4) is not None else 0
                else:                            # 4.7-1 定义
                    chc = m.group(1); sec = int(m.group(2)); num = int(m.group(3))
                    tail = t[m.end():m.end() + 8]
                    tm = re.search(r'(定义|定理|引理|推论|命题)', tail)
                    if not tm:
                        break
                    cat = tm.group(1)
                cc = _norm_ch(chc)
                if cc is None or cc != ch:
                    break
                by[(sec, cat)].append(num)
                break
    return {k: sorted(set(v)) for k, v in by.items()}


# 🔴 EXTRA-MENTION 的「领域归属」收窄（2026-10-02 Lasota-Mackey / Strogatz 根治）：
#   提及桶此前把 md 里一切「契约无、正文有」的编号都当成待核对提及，而**公式标签**
#   `\tag{1.2.11}`、**图/表号** `图 1.1.2` / `ch01_fig1.1.2.png`、以及印刷公式回指形态
#   `(1.2.8)` 与条目号在 `keys_in_md` 层长得一模一样（三段号 1.2.11 既可能是公式号
#   也可能是定理号），实测 chaos 634 个提及键里 627 个（99%）、Strogatz 全部 525 个
#   都属于**别的层已负责**的领域 → 真正「契约漏登记条目」的信号被上千行良性噪声淹没。
#   判据：一个提及键**只有在其全部出现位置**都属于下列领域时才从报告桶剔除——
#     tag       : 位于 `\tag{...}` 内部（Q 层 formula_tag 的辖域）；
#     figref    : 紧跟 图/表/Figure/Fig./Plate/Table/`…_fig` 文件名（图像域——writing-rules
#                 规定图只在正文引用、从不作条目登记，`extracted` 也按 label=='uncat' 剔它们）；
#     eqref     : 被括号包住 `(1.2.8)` / `（1.2.8）`（印刷公式回指形态；字母后缀分图/分部
#                 号 `(8.4.3a)` 同认）；**开括号前是条目词**（`Definition (5.6.5)` /
#                 `定理（5.6.5）`）时不算，那正是条目引用形态。
#     exref     : 紧跟 习题/练习/问题/作业 / Exercise(s)/Problem(s)/Question(s)（题集域，
#                 与 `_EXM_DROP_RE` 同源——题集内容在本管线从不作契约条目登记）；
#     formulref : 紧跟 方程/公式/等式 / equation/formula（公式域，与 `_LABEL_BEFORE_PAREN_RE`
#                 删 `Equation` 同一条理由：编号公式归 Q 层 formula_tag，不作条目）；
#     bibref    : 紧跟 文献[n]/参考答案/References/Bibliography（书目域：引文里的号是
#                 **外书**条目号，本书契约无从在账）；
#     chref     : 条目词引导，且首分量既≠本章号、又≠该处章标题锚点的章号（跨章回指——
#                 该条目属别章契约辖域，本层只对「本章契约 ↔ 本章 md」负责）；
#     title     : 号直接落在 `### §2.3.3 应用` 的小节标题行上，**且该号在本章契约里登记为
#                 section 节点**（小节序标域；条目标头从不用 `§` 起头，而契约作证让
#                 「条目被错写成标题」这种形态照常报出，见 `_contract_section_keys`）。
#                 🔴 **散文行的同形回指同归此域**（`See Miscellanea 7.5.5` / `in §2.2.4`，
#                 2026-10-04 51 书对拍补）：号必须**在契约小节名册里**且**号前不得是条目词**
#                 （`Definition 4.9.1` 同形撞车仍 real）；标题行一律不走这一支（`_HEAD_LINE_RE`）。
#     xref      : 号被 `§` 锚点**限定**——不可扫描的「标签+单号」键（`如 §1.3 的例 3 所证`）
#                 或散文里 `§` 紧贴号前（`我们会在 §11.3.11 中…`，跨章小节号无法用本章契约
#                 作证，故只认锚点字面）。同受 `_HEAD_LINE_RE` 边界约束。
#   🔴 **列表续列继承同域**：`Exercises 2.8.7 and 2.8.8` 的第二项之前只有连接词，标签在
#   上一项前面。辖域判据因此只看**本行前缀**，并先剥去连续的「上一项 + 连接词」
#   （`_strip_conj_run`，最多三跳；连接词前**必须有数字**才剥，散文里裸一个「和/，」不动）
#   → 上一项的域即本项的域，不引入新语义。
#   🔴 **同章跨节回指不属于任何豁免域**（chref 的第二支守卫）：实测 chaos 印面自身的
#   `(Definition 5.6.5)` 指向一个原书并不存在的条目、交付逐字照抄——这类残留必须留在
#   报告桶里走取证通道（`mention_ignore` + 印面确证），禁止用放宽判据静音。
#   任何一处出现在其他上下文（裸号散文提及、条目头、带标签引用）→ 照旧报；md 里根本
#   扫不到该号（跨语言/跨文件带进来的键）→ 不判。
#   🔴 只影响 `extra` / `extra_mention` 两个**非阻断**报告桶；`all_keys` 原样不动，
#   故 truly_missing、整类首项缺失等阻断判据逐字节不变。
_TAG_SPAN_RE = re.compile(r'\\tag\s*\{[^{}]*\}')
_FIGREF_TAIL_RE = re.compile(
    # 🔴 复数形态 `Figures 6.4.1 and 6.4.4` / `Tables …` / `Plates …`（2026-10-04
    # nonlinear ch6/ch9 实测：v1 只认单数，于是英文侧一整族图号引用被判 real，
    # 与 CN 侧 `图 6.4.1 至 6.4.4` 不对称——同 chaos v1 的 `Equation` 双语不对称）。
    r'(?<![a-z])(?:Figures?|Figs\.?|Fig\.?|Plates?|Tables?|Tab\.?)\s*[:：.．]?\s*$'
    r'|(?:图|圖|图例|插图|表)\s*[:：.．]?\s*$',
    re.IGNORECASE)
_FIGFILE_TAIL_RE = re.compile(r'(?:fig|figure|img)[-_/]*$', re.IGNORECASE)
_LABEL_BEFORE_PAREN_RE = re.compile(
    # 🔴 `Equation` / `Eq.` 曾在「条目词 → real」表里，于是 EN 的
    # `Equation (4.2.6) follows directly from (4.2.5)` 被判成条目引用而**永不豁免**
    # （同句 CN 侧 `由 (4.2.6)` 判 eqref → 双语不对称，2026-10-02 chaos ch4/ch12 实测）。
    # 公式词不属于条目域：全链（`TYPE_TO_LABEL_CN` / `extract_items` / 契约 `type`）
    # 从不把 equation 登记为条目类型，编号公式一律是 `formula` 块 + `\tag{}`，
    # 对账归 Q 层 formula_tag；`Figure/Table` 同理早已被 `_FIGREF_TAIL_RE` 归图像域。
    r'(?:定义|定理|引理|推论|例|例題|例题|性质|注|评注|练习|习题|命题|算法|证明|观察|问题|'
    r'Definition|Theorem|Lemma|Corollary|Example|Exercise|Proposition|Remark|'
    r'Note|Problem|Algorithm)\s*$',
    re.IGNORECASE)
_OPEN_PAREN_RE = re.compile(r'[(（]\s*$')
_CLOSE_PAREN_RE = re.compile(r'^\s*[)）]')
# 字母后缀形态的公式回指 `(8.2.6a)` / `（5.1.5c）`（2026-10-04 nonlinear ch8 实测：
# 印面把同一图的三个分图写成 Figure 8.4.3a/c/d，公式同理带 a/b/c 后缀；旧闭合判据
# 只认 `)`，于是 `8.4-3` 的那一处出现被判 real，全键永不豁免）。只放宽**闭合侧**，
# 「开括号前是条目词 → real」的否决分支照旧先判。
_CLOSE_PAREN_SUF_RE = re.compile(r'^\s*[A-Za-z]?\s*[)）]')
_NUM_SEP = r'[.\-·．–—]'
# 🔴 题集域（2026-10-04 动力系统书架根治）：`Exercises 2.8.7 and 2.8.8` 里的
# `2.8.8` 是**裸号键**（键里没有「习题」二字），故 `_EXM_DROP_RE`（按键形剥）看不见它，
# 而提及桶的辖域判据此前只认图/公式，于是每一处「列表第二项」都被报成待核对提及。
# 判据与 `_EXM_DROP_RE` 同源：题集内容在本管线里从不作契约条目（load_contract 对
# exercise/problem 直接 return），其编号在正文出现必为合法引用。🔴 **不含** `例`/
# `Example`——例题在多数书里是**真条目**，只能由 chref/条头否决通道处置。
_EXREF_TAIL_RE = re.compile(
    r'(?<![a-z])(?:Exercises?|Exs?\.?|Ex\.?|Problems?|Questions?)\s*[:：.．]?\s*$'
    r'|(?:习题|練習|练习|難題|难题|問題|问题|作業|作业|思考題|思考题)'
    r'\s*[:：.．]?\s*$',
    re.IGNORECASE)
# 公式词域：与 `_LABEL_BEFORE_PAREN_RE` 的删词同一条理由（全链从不把 equation 登记为
# 条目类型，编号公式归 Q 层 formula_tag）。拦 `参见方程 7.6.10` / `cf. equation 7.6.10`
# 一类**括号外**的公式回指（chaos ch7/ch6 实测，含图注 `alt="… equation 6.2.13 …"`）。
_FORMULREF_TAIL_RE = re.compile(
    r'(?<![a-z])(?:Equations?|Eqn\.?|Eq\.?|Formulas?|Formulae)\s*[:：.．]?\s*$'
    r'|(?:方程|公式|等式|關係式|关系式)\s*[:：.．]?\s*$',
    re.IGNORECASE)
_BIBREF_TAIL_RE = re.compile(
    r'(?:文献|參考文獻|参考文献|参考答案|答案|解答)\s*[(（\[［【]?\s*\d{0,4}\s*[)）\]］]?\s*$'
    r'|(?<![a-z])(?:Bibliography|References?)\s*[:：]?\s*(?:\[\d+\])?\s*$',
    re.IGNORECASE)
# 跨章回指的**标签词**表（比 `_LABEL_BEFORE_PAREN_RE` 宽：含 `例子` 与英文复数形态）。
_CHREF_LABEL_TAIL_RE = re.compile(
    r'(?:定义|定理|引理|推论|例|例子|例題|例题|性质|注|注记|注記|评注|評註|练习|习题|命题|算法|'
    r'观察|问题|断言|猜想|公理|系|定義|'\
    r'Definitions?|Theorems?|Lemmas?|Lemma|Corollaries|Corollary|Examples?|Exercises?|'
    r'Propositions?|Remarks?|Notes?|Problems?|Algorithms?|Assertions?|Conjectures?|'
    r'Axioms?|Remarks?)\s*$',
    re.IGNORECASE)
# 列表/连接词回指的**前一跳**：`Exercises 2.8.7 and <本号>` / `图 6.4.1 至 <本号>` /
# `Exercises 1.1.1, 1.1.2 and <本号>`——号本身不带标签词，标签在**上一项**之前，
# 故剥掉「上一项 + 连接词」让标签词重新落到辖域判据的尾部上（最多三跳）。
# 🔴 强制要求连接词前有数字：无数字的 `和 `/`，` 剥了会把散文里的任意连接词当成续列。
_CONJ_RUN_RE = re.compile(
    r'\d[\d.\-·．]*[A-Za-z]?\s*(?:and|or|&|to|through|,|，|;|；|、|至|到|和|与|及|或)\s*$')
# 小节标题域：号直接落在 `### §2.3.3 应用` 的标题行上（`§` 必须出现——条目标头从不
# 用 `§` 起头，故这一支不可能洗掉真条目；带标签词的标题 `#### 定理 5.6.5` 不匹配，
# 照旧交给 chref/real 判定）。
_TITLE_HEAD_RE = re.compile(r'^#{1,6}\s*(?:第\s*\d+\s*章\s*)?[§]\s*$')
# **标题行**（`#` 起）——两支新增豁免（`§` 紧贴号前 / 名册内散文小节回指）的共同边界：
# 标题行上的号只能由 `_TITLE_HEAD_RE` + 契约名册那一支处置，否则 v2 的「契约名册外的
# 号形标题可疑、照旧报」不变式会被洗掉。
_HEAD_LINE_RE = re.compile(r'^#{1,6}\s')
# 行首粗体条头（`**` 起、到本号之间没有再出现 `*`）——判据见 `_mention_occurrence_domain`。
_BOLD_HEAD_PREFIX_RE = re.compile(r'^(?:>\s*)*\*\*[^*\n]*$')
# 粗体跨度的**开口**（`>` 引用标记 + `**`）：剥掉它才能看「本号之前有没有别的数字」。
_BOLD_HEAD_OPEN_RE = re.compile(r'^(?:>\s*)*\*\*')
_CH_HEAD_RE = re.compile(r'^#{1,6}\s*(?:第\s*(\d+)\s*章|Chapter\s*(\d+))', re.IGNORECASE | re.M)
# **小节锚定语**（`xref` 支）：号之前紧跟着一个 `§`/`Sect.`/`第 … 节` 锚点
# （`如 §1.3 的例 3 所证` / `一文 §9 的注 7 中` / `### §D 例 4：保守系`）。
# 判据语义：该号被**另一个小节的锚点限定**，是结构性交叉引用而非「本章正文提到一个
# 条目而本章契约无记录」。只服务**不可按号扫描**的标签键（`例3`/`评注7` 这类
# 「标签 + 单段号」形态，`_mention_num_regex` 返回 None），故不可能洗掉三段号条目。
_XREF_ANCHOR_TAIL_RE = re.compile(
    r'(?:§|Sect(?:ion)?\.?\s*|第)\s*[0-9A-Za-z][0-9A-Za-z.\-·．]*\s*'
    r'(?:节|小节|章)?\s*(?:的|之中|里|中)?\s*$')
# **紧贴号前**的小节锚点（2026-10-04 51 书普查补）：`我们会在 §11.3.11 中把这一点说精确`
# ——锚点与号之间没有别的字符，故 `_XREF_ANCHOR_TAIL_RE`（要求锚点后带号）在这一形态上
# 落空，那一处被当成散文条目提及。判据语义同 `xref`：作者自己用 `§` 宣告「这是小节/段落号」。
_SEC_ADJACENT_ANCHOR_RE = re.compile(
    r'(?:(?:§|Art\.?|Sect(?:ion)?\.?)\s*)$', re.IGNORECASE)
_MENTION_DOMAIN_EXPLAINED = frozenset(
    ('tag', 'figref', 'eqref', 'exref', 'formulref', 'bibref', 'chref', 'title',
     'xref'))


def _tag_num_set(txt):
    r"""本文件里所有 `\tag{…}` 的号（分隔符归一）= **公式域在册真值**。

    用途见 `_mention_occurrence_domain` 的「带标签括号回指 + 号在 tag 名册」一支：
    印面把一个编号公式写成 `$$…\tag{4.2.7}$$`，回指一律是 `由 (4.2.7)` /
    `第二个性质 (4.2.7)` 这种「(号)」形态；条目回指在印面则是「标签词 + 空格 + 裸号」
    （`Definition 5.6.5` / `定理 3.2.1`），括号不贴着号。两种形态的**形状**在原文里
    本来就不会混，此前混的是「括号前恰好有一个条目词」——`性质 (4.2.7)`、
    `证明 (7.3.5) 中的分岔…` 里的「性质/证明」是**散文词**，不是条目标签。
    """
    out = set()
    for m in _TAG_SPAN_RE.finditer(txt or ''):
        mm = re.search(r'\\tag\s*\{([^{}]*)\}', m.group(0))
        if not mm:
            continue
        t = re.sub(r'[.\-·．–—]', '-', mm.group(1)).strip()
        if t:
            out.add(t)
    return out


# 键 = 「标签词 + 号」的拆分。标签段**不得含数字或点**（`Proposition A.1.2` 一类
# 字母章位键的 `A.` 属于号而非标签，本判据不碰，行为回到出厂的 noscan）。
_KEY_SPLIT_RE = re.compile(r'^(?P<label>[^\d.]*?)(?P<num>\d[\d.\-·．–—]*)$')
# `_LABEL_CANON` 的规范值 → 该类型的全部拼写（CN + EN）；用作标签锚定的交替分支。
_LABEL_VARIANTS_CACHE = {}


def _label_variants(canon):
    if canon not in _LABEL_VARIANTS_CACHE:
        spellings = {canon}
        for raw, c in _LABEL_CANON.items():
            if c == canon:
                spellings.add(raw)
        _LABEL_VARIANTS_CACHE[canon] = sorted(
            (re.escape(s) for s in spellings if s.strip()), key=len, reverse=True)
    return _LABEL_VARIANTS_CACHE[canon]


def _mention_num_regex(key):
    r"""提及键 → 匹配「该号本身」的正则（分量间分隔符走全书统一通配）。

    无数字主体、或号只有**一段**（`性质1` / `断言1` / `例3`——单号键的号在 md 里
    与页码/列表号/年份无从区分）→ 返回 None = 不判，照旧报。
    🔴 **标签引导键一律锚定标签**（2026-10-04 动力系统书架根治）。两件事同时修：
    ① 改前 `定理1.6` / `引理20.3` 这类键因 `parts` 含非数字分量而返回 None，于是
    **永远**进不了豁免判据（`noscan` 族实测 39 行：文兰 27 / 微分遍历论 6 / Koopman 1），
    其中 `参见文献[20] 定理3.4`（bibref）、`由定理 1.6`（跨章 chref）本属别的辖域；
    ② 只剥标签、按**裸号**匹配会把同号异类的条目读成同一实体（Koopman 本书按类型
    分计数器，`**定理20.3**` / `**定义20.3**` / `图 20.3` / `## §20.3` 全是别家实体，
    裸号匹配让 `引理20.3` 的辖域清单失真）。锚定写法：标签（`_LABEL_CANON` 的该类型
    全部拼写，大小写不敏感）+ 号，号仍走同一套深度守卫；**号的位置**取 `num` 组
    （`_num_span`），标签留在号的左侧 → `left` 前缀照旧供 chref / bibref / eqref
    各支识别引导词，域判据逐字节不改。
    🔴 **三段标签键沿用出厂的折号裸号匹配**（`_norm_path` 已把 `定义1.1.1` 折成
    `1.1-1`）：本行的锚定只作用于出厂根本扫不到的「标签 + 两段及以上」键，
    故跨书普查的 GAINED 不变式方向上不可能倒退（扫不到的键改前一律照报）。
    尾侧守卫（2026-10-04 同批）：`(?![\d.])` 会把**句末句号**读成「更深一层号」，
    于是 `见习题 12.2.9 和 12.2.10。` / `Exercise 5.1.10.` 里的号扫不到 → `absent`
    → 该键全族无法豁免（实测 nonlinear 4 行）。改成「后邻数字」或「后邻 分隔符+数字」
    才拦，即只拦真正的更深一层号（`1.2.3.4` / `10.1-10.5` 截断），放行句末 `。`/`.`。
    """
    k = key or ''
    folded = _norm_path(k)
    label = ''
    num_src = k
    if folded != k:                      # 三段标签键：出厂口径（裸号，不锚标签）
        num_src = folded
    else:
        mm = _KEY_SPLIT_RE.match(k)
        if not mm:
            return None
        label, num_src = mm.group('label'), mm.group('num')
    parts = re.split(r'[.\-·．–—]', num_src)
    if len(parts) < 2 or not all(p.isdigit() for p in parts):
        return None
    body = _NUM_SEP.join(re.escape(p) for p in parts)
    tail = r'(?!\d)(?!' + _NUM_SEP + r'\s*\d)'
    if label.strip():
        alts = _label_variants(_canon_label(label.strip()))
        if not alts:
            return None
        return re.compile(r'(?:' + '|'.join(alts) + r')[sS]?\s*(?P<num>' + body + r')' + tail,
                          re.IGNORECASE)
    return re.compile(r'(?<![\d.])(?P<num>' + body + r')' + tail)


def _num_span(m):
    """出现位置中**号本身**的 (start, end)——标签锚定时排除标签字符。"""
    try:
        return m.span('num')
    except (IndexError, ValueError):
        return m.span()


def _key_num_body(key):
    """键的数字主体（`引理20.3` → `20.3`；无数字主体 → None）。诊断/文案用。"""
    mm = _KEY_SPLIT_RE.match(key or '')
    return mm.group('num') if mm else None


def _key_label_body(key):
    """键的 (标签词, 数字主体)；无法拆分 → (None, None)。"""
    mm = _KEY_SPLIT_RE.match(key or '')
    if not mm:
        return None, None
    return mm.group('label').strip(), mm.group('num')


#: 条目词表（`_canon_label` 归一后）：用于识别「纯字母序标条头」。
_ENTRY_LABEL_CANON = frozenset(_canon_label(x) for x in COMBINED_LABEL_KINDS)
_LETTER_HEAD_KEY_RE = re.compile(r'^(.*?)\s*([A-Z])$')


def _letter_head_label(key):
    """纯字母序标条头（`定理 A` / `性质 D` / `Example B`）的规范标签；非此形 → None。

    🔴 只认「条目词 + 空格 + **单个大写字母**」且无任何数字。数字号形
    （`定理7.1` / `定义 A.1`）一律不在此列——它们能被计数器对账，不能借
    「未宣告类型」豁免。`_canon_label` 把 EN/CN 标签统一到中文正名后再比对。
    """
    mm = _LETTER_HEAD_KEY_RE.match(str(key or '').strip())
    if not mm:
        return None
    lab = _canon_label(mm.group(1).strip())
    return lab if lab in _ENTRY_LABEL_CANON else None


def _contract_type_vocab(config):
    """本书 config **宣告的条目计数器词表**（`_canon_label` 归一后的标签集）。

    🔴 含 `uncat` 兜底组 → 返回 None = 词表不闭合（任何标签都可能落进兜底计数器），
    「类型未宣告」的推断不成立，`untyped` 一支整体关闭。
    读不出 ordinal 组同样返回 None（fail-closed：宁可照报，不静音）。
    """
    try:
        groups = list(getattr(config, 'ordinal', None) or [])
        vocab = set()
        for g in groups:
            names = list(getattr(g, 'name', None) or [])
            if 'uncat' in names:
                return None
            for n in names:
                vocab.add(_canon_label(n))
        return vocab or None
    except Exception:
        return None


def _untyped_single_mention(key, type_vocab):
    """**标签 + 单段号**的提及键，且该条目类型未被本书计数器词表宣告。

    为什么可以豁免（2026-10-04 动力系统书架根治，文兰 `断言1` / Arnold `命题4`）：
    提及桶的语义是「正文提到一个条目而本章契约无记录」。一个标签若在本**书**的
    config 里根本没有宣告计数器组（且无 `uncat` 兜底），分章契约就**不可能**为它开出
    槽位（`group_for_label` → uncat → 无 uncat 组即不建键），于是「契约漏登记」这一
    救济在本层没有落点；而单段号（`断言 1` / `例 3`）在 md 里与列表号/页码无从区分，
    各支辖域判据（tag/figref/eqref/…）也一概不适用。真救济 = 给该书**补宣告**该类型
    的计数器组（补了词表本支即自动关闭，键照常报出）。
    🔴 多段号键（`定理1.6`）不走本支——它们有辖域判据可用，且标签锚定后信号准确。
    """
    if not type_vocab:
        return False
    label, num = _key_label_body(key)
    if not label or not num:
        return False
    if re.search(r'[.\-·．–—]', num):
        return False                      # 多段号：交给辖域判据
    return _canon_label(label) not in type_vocab


def _unscannable_mention_regex(key):
    """给**不可按号扫描**的标签键造「标签 + 原文号（含字母后缀）」的字面正则。

    `_mention_num_regex` 对 `例3` / `定义5.6.5a` 这类号返回 None（单段号与页码/列表号
    无从区分、字母后缀非纯数字），于是各支辖域判据一概看不见它们。本函数只为
    `xref` 一支补上「先找到这一串标签+号，再判它的上下文」的能力：号按**字面**匹配
    （保留键里的原始分隔符），并暴露 `num` 组以复用 `_mention_occurrence_domain`。
    """
    label, num = _key_label_body(key)
    if not label or not num:
        return None
    alts = _label_variants(_canon_label(label))
    if not alts:
        return None
    try:
        return re.compile(r'(?:' + '|'.join(alts) + r')[sS]?\s*(?P<num>'
                          + re.escape(num) + r')', re.IGNORECASE)
    except re.error:
        return None


def _unscannable_mention_domains(txt, key, tag_spans, sec_keys=None, tag_nums=None):
    """不可扫描标签键在 md 里的逐出现域（`mention_domains_of` 的姊妹支）。

    🔴 三支否决照旧优先：粗体条头 / 契约在册小节标题 / 条目词贴括号 → `real`。
    本支只在这些否决都不成立、且号被 `§`/`Sect.`/`第 … 节` 锚点限定时给 `xref`。
    🔴 **不给 chref 支喂章号**：单段号键（`例3`）的号是**计数器值**不是章号，喂进去
    会把「本章自己的例 3」读成跨章回指 → 假豁免。跨章一支对不可扫描键整体关闭。
    """
    rx = _unscannable_mention_regex(key)
    if rx is None:
        return ['absent']          # 连「标签+原文号」的字面串都构造不出（字母后缀键）
    out = []
    for m in rx.finditer(txt or ''):
        d = _mention_occurrence_domain(txt, m, tag_spans, None, [], sec_keys,
                                       tag_nums)
        if d == 'real':
            line_start = (txt or '').rfind('\n', 0, m.start()) + 1
            if _XREF_ANCHOR_TAIL_RE.search((txt or '')[line_start:m.start()]):
                d = 'xref'
        out.append(d)
    return sorted(set(out)) or ['absent']


def _xref_anchored_only(txt, key, tag_spans, sec_keys, tag_nums):
    """该标签键在 md 里的**每一处**出现都是交叉引用域 → 可豁免。"""
    doms = _unscannable_mention_domains(txt, key, tag_spans, sec_keys, tag_nums)
    return bool(doms) and set(doms) <= _MENTION_DOMAIN_EXPLAINED


def _strip_conj_run(left):
    """剥掉行首方向连续的「上一项 + 连接词」（最多三跳），返回新的 left。"""
    cur = left
    for _ in range(3):
        m = _CONJ_RUN_RE.search(cur)
        if not m:
            break
        cur = cur[:m.start()]
    return cur


def _heading_anchors(txt):
    """章标题锚点 [(位置, 章号)]——跨章判据用它核对「这段正文当前属于第几章」。"""
    out = []
    for m in _CH_HEAD_RE.finditer(txt):
        n = m.group(1) or m.group(2)
        if n:
            out.append((m.start(), int(n)))
    return out


def _anchor_chapter(anchors, pos, default):
    cur = default
    for a_pos, n in anchors:
        if a_pos <= pos:
            cur = n
        else:
            break
    return cur


def b_mention_ignore_path(ext_dir, ch):
    """印面确证豁免侧车路径：`<extract>/ignore_b_mention_{chapter_label}.json`。

    与 `subitem_continuity.o_tail_ignore_path` 同一纪律：SSOT 标签优先，缺失时按
    磁盘物理证据回退其余章型同名文件（进程级 kind 注册表未灌注时只信 SSOT 会让
    已登记的豁免静默失效）。
    """
    cands = []
    try:
        from data.book_structure.book_structure import (
            chapter_label, chapter_ordinal, norm_chapter_key)
        # 🔴 `chapter_label` 吃的是 **chapter_map 的原始键**（`M` / `7` / `appendix`），
        # 而 CLI 侧用户传的是文件名形态（`appendixM`）。直接喂 `appendixM` 会得到
        # `appendix` + 回声序标 = `appendixappendixM`（实测 2026-10-04 Arnold 附录M），
        # 于是侧车名对不上、已登记的豁免静默失效。先剥已知前缀归回原始键。
        raw = str(ch).strip()
        for pre in ('appendix', 'supplement'):
            if raw.lower().startswith(pre) and len(raw) > len(pre):
                raw = raw[len(pre):]
                break
        else:
            if re.match(r'(?i)^ch(?=[\dA-Za-z])', raw) and len(raw) > 2:
                raw = raw[2:]
        key = norm_chapter_key(raw)
        primary = chapter_label(key)
        ordv = chapter_ordinal(key)
        cands = [primary] + [f"{p}{ordv}" for p in ('ch', 'appendix', 'supplement')
                             if f"{p}{ordv}" != primary]
    except Exception:
        cands = ['ch%s' % ch]
    for lbl in cands:
        fp = os.path.join(ext_dir, f"ignore_b_mention_{lbl}.json")
        if os.path.exists(fp):
            return fp
    return os.path.join(ext_dir, f"ignore_b_mention_{cands[0]}.json")


def load_b_mention_exemptions(ext_dir, ch):
    """该章**印面确证**豁免表 -> {键: 理由}。

    缺文件 / 坏 JSON / 不是字典 -> 空表（判据照常报，fail-open 到告警侧）。
    🔴 **理由为空的登记一律不生效**：豁免必须携带印面取证，否则等于把报告通道
    静默关掉（与 `audit_ignore` 的「无证据标记即 SUSPECT」、`attest_o_tail` 同源纪律）。
    """
    if not ext_dir or ch is None:
        return {}
    fp = b_mention_ignore_path(ext_dir, ch)
    if not os.path.exists(fp):
        return {}
    try:
        with open(fp, encoding='utf-8-sig') as f:
            data = json.load(f)
    except Exception:
        return {}
    if not isinstance(data, dict):
        return {}
    out = {}
    for k, v in data.items():
        k = str(k).strip()
        reason = v if isinstance(v, str) else ''
        if k and str(reason).strip():
            out[k] = str(reason).strip()
    return out


def _attested_extra_keys(extras, table):
    """按**键形**（原样 + `_norm_path` 折号形）配对已登记豁免，返回命中的报告键。"""
    if not table:
        return set()
    by_norm = {}
    for k in table:
        by_norm.setdefault(_norm_path(k), k)
        by_norm[k] = k
    hit = set()
    for k in extras:
        kk = str(k)
        if kk in table or _norm_path(kk) in by_norm:
            hit.add(k)
    return hit


def _contract_section_keys(ext_dir, ch):
    """本章契约里 `type == 'section'` 的节点键（归一分隔符，title 域的在册真值）。

    契约缺失 / 读不出 → 空集 = title 支不判（小节标题豁免必须有契约小节作证，
    「条目被错写成 `### §5.6.5` 标题」这类形态照旧报）。
    """
    if not ext_dir or ch is None:
        return set()
    try:
        from data.book_structure.book_structure import (
            norm_chapter_key, resolve_chapter_json_path)
        fp = resolve_chapter_json_path(ext_dir, norm_chapter_key(ch))
        if not os.path.isfile(fp):
            return set()
        with open(fp, encoding='utf-8') as f:
            root = json.load(f)
        out = set()

        def _walk(node):
            if not isinstance(node, dict):
                return
            if node.get('type') == 'section' and node.get('key') is not None:
                out.add(re.sub(r'[.\-·．–—]', '-', str(node['key'])))
            for c in node.get('sub_sec') or []:
                _walk(c)
        _walk(root)
        return out
    except Exception:
        return set()


def _mention_occurrence_domain(txt, m, tag_spans, ch=None, anchors=None,
                               sec_keys=None, tag_nums=None):
    # 🔴 号的 (start, end) 一律走 `_num_span`：标签锚定的匹配把引导词也吞进 match，
    # 而各支判据要的「号」只是数字段（`left` 因此仍以标签词结尾 → chref/bibref 照判）。
    s, e = _num_span(m)
    if any(ts <= s and e <= te for ts, te in tag_spans):
        return 'tag'
    line_start = txt.rfind('\n', 0, s) + 1
    head = txt[line_start:s]
    # 小节标题域须**契约作证**：`### §2.3.3` 里的号必须是本章契约在册的 section 键，
    # 否则「条目被错写成标题」的形态会被本支洗掉（无 sec_keys = 不判这一支）。
    if sec_keys is not None and _TITLE_HEAD_RE.match(head):
        _canon = re.sub(r'[.\-·．–—]', '-', txt[s:e])
        if _canon in sec_keys:
            return 'title'
    # 🔴 **粗体条头否决**（2026-10-04 chref 支上线时补）：`**定理 6.1.2**` 写在第 5 章
    # 的 md 里 = 条目内容**放错了章**（该条本属第 6 章契约），是真缺陷而不是回指。
    # 判据只看形状：行首（可带 `>` 引用标记）的 `**` 之后到本号之间再无 `*`，即本号
    # 落在一个**起始于行首的粗体跨度内**——那正是 `ENTRY_RE` 认条头的形状。第一版校准
    # 过的假跨度形态（`> **证明**：1. 由 (4.2.6) … $f^{*}$`）行首粗体已在 `证明**` 处
    # 闭合，`[^*\n]*$` 吃不下中间的 `*`，故不受本支影响，照旧走 eqref 豁免。
    # 🔴 **本号必须是该粗体跨度的序标本身**（2026-10-04 51 书普查补）：`**17.4.9
    # Revisiting Example 9.3.3.**` 的跨度序标是 `17.4.9`，`9.3.3` 只是标题正文里的
    # 跨章条目回指——旧判据按「落在行首粗体内」一并否决，造出真阳不存在的假阳。
    # 故再加一条：`**` 与本号之间不得出现**别的数字**（有则本号非跨度序标）。
    if _BOLD_HEAD_PREFIX_RE.match(head) and not re.search(
            r'\d', _BOLD_HEAD_OPEN_RE.sub('', head, count=1)):
        return 'real'
    # 辖域判据一律只看**本行**前缀（跨行会把上一段的标签词错接给本号），并先剥
    # 「上一项 + 连接词」使列表续列继承同域。
    left = _strip_conj_run(head)[-60:]
    if _FIGREF_TAIL_RE.search(left) or _FIGFILE_TAIL_RE.search(left):
        return 'figref'
    if _EXREF_TAIL_RE.search(left):
        return 'exref'
    if _FORMULREF_TAIL_RE.search(left):
        return 'formulref'
    if _BIBREF_TAIL_RE.search(_CHREF_LABEL_TAIL_RE.sub('', left.rstrip(), count=1)):
        return 'bibref'
    # 🔴 **小节锚点紧贴号前**（Vakil ch4 实测 `我们会在 §11.3.11 中把这一点说精确` /
    # `We will make this precise in §11.3.11.`）：作者用 `§` 亲自宣告该号是**小节/段落号**，不是条目。
    # 🔴 **只判散文行**（`_HEAD_LINE_RE`）：`### §N.M.K` 标题行归上面 `title` 支——在这里放行会把
    # v2 的硬不变式「契约名册外的号形标题可疑、照旧报」整支洗掉（v2 测试逐条钉住）。
    # 跨章小节号无法用「本章」契约作证（本层只载入本章），故散文侧只认锚点字面；
    # 条目标头从不写成 `§定理 4.9.1`，故本支不可能洗掉真条目；无 `§` 的裸号仍照判 real。
    if _SEC_ADJACENT_ANCHOR_RE.search(left.rstrip()) and not _HEAD_LINE_RE.match(head):
        return 'xref'
    prev = txt[max(0, s - 8):s]
    pm = _OPEN_PAREN_RE.search(prev)
    if pm and (_CLOSE_PAREN_RE.match(txt[e:e + 8])
               or _CLOSE_PAREN_SUF_RE.match(txt[e:e + 8])):
        open_idx = s - len(prev) + pm.start()
        before = txt[max(0, open_idx - 24):open_idx]
        if _LABEL_BEFORE_PAREN_RE.search(before):
            # 🔴 **tag 名册推翻条目词否决**（2026-10-04 动力系统书架根治）：号贴着括号
            # `(4.2.7)` 且该号在本文件 `\tag{}` 名册里 = 印面的**编号公式回指**；括号前的
            # 「性质/证明/注」是散文词（`第二个性质 (4.2.7)`、`证明 (7.3.5) 中的分岔…`），
            # 不是条目标签。条目回指的印面形态是「标签 + 裸号」（`Definition 5.6.5`），
            # 号不贴括号 → 本支不触及，chaos 那条原书自己的误指照旧留在报告桶走举证通道。
            # 号不在 tag 名册（`Definition (5.6.5a)` / 字母后缀分步号）→ 否决照常生效。
            if tag_nums and (re.sub(r'[.\-·．–—]', '-', txt[s:e]) in tag_nums):
                return 'eqref'
            return 'real'          # `Definition (5.6.5)`：条目引用形态
        return 'eqref'
    # 🔴 跨章回指域（2026-10-04 动力系统书架根治，文兰/微分遍历论/孙文祥 105 键）：
    # `定理 5.1.2` 出现在**第 6 章**的 md 里时，该号所属条目根本不在本章契约的辖域内
    # ——本层对「本章契约 vs 本章 md」负责，跨章号既不是本章的漏登记条目，也不该占用
    # 提及桶。守卫三支缺一不可：① 必须是**条目词引导**的引用（裸号散文提及仍照报，
    # 那是「正文提到一个条目而契约无记录」的原始信号）；② `lead != 本章`；③ `lead !=
    # 该出现位置所在章标题的章号`（合并/按节拆分文件里正文可能跨章，两支都拦才放行）。
    # 🔴 **同章跨节回指一律不豁免**（chaos `定义 5.6.5` 实测：印面自身那条回指指向一个
    # 不存在的 Definition 5.6.5，交付逐字照抄——这正是本层要留下的信号，走取证通道
    # 登记 `mention_ignore`，不许靠放宽判据静音）。
    if ch is not None and str(ch).isdigit() and left.rstrip():
        if _CHREF_LABEL_TAIL_RE.search(left.rstrip()):
            pm2 = re.match(r'(\d+)', txt[s:s + 12])
            if pm2:
                lead = int(pm2.group(1))
                cur = _anchor_chapter(anchors or [], s, int(ch))
                if lead != int(ch) and lead != cur:
                    return 'chref'
    # 🔴 **散文里的小节回指**（2026-10-04 51 书普查补，Evans / statistical-inference
    # 实测）：`8. Prove Theorem 15 in §2.2.4.` / `See Miscellanea 7.5.5.` /
    # `Referring to Miscellanea 4.9.1.` 的号是**契约在册的 section 键**（`_TITLE_HEAD_RE`
    # 一支只认 `### §N.M` 的标题行形态，散文里的同一号于是全被判 real）。守卫两支：
    # ① 归一后的号必须**在契约小节键名册里**（无 sec_keys = 不判这一支）；② 本号之前
    # 不得是条目标签词（`Definition 4.9.1` 这类同形撞车的条目回指仍照判 real/chref）。
    # 🔴 同形撞车否决照旧：`Definition 4.9.1` 的号前是条目标签词 → 不进本支。
    # 🔴 同样**只判散文行**：无 `§` 的 `## 5.6.5 一个标题` 属「条目被错写成标题」形态，
    # 由 `_TITLE_HEAD_RE` 一支的契约名册规则处置（v2 测试钉住），本支不得越权。
    if (sec_keys is not None and not _HEAD_LINE_RE.match(head)
            and not _CHREF_LABEL_TAIL_RE.search(left.rstrip())
            and re.sub(r'[.\-·．–—]', '-', txt[s:e]) in sec_keys):
        return 'title'
    return 'real'


def domain_suppressed_mentions(md_text, keys, ch=None, sec_keys=None,
                               type_vocab=None):
    """返回可归入公式/图像/题集/文献/跨章/标题/未宣告类型/§ 锚定领域的提及键。

    判据见 `_TAG_SPAN_RE` 上方注释。`ch`（本章章号）只服务跨章回指一支，`sec_keys`
    （本章契约在册的小节键）只服务小节标题一支，`type_vocab`（本书 config 宣告的
    计数器标签词表）只服务 `untyped` 一支；三者缺省即不判相应支，行为回到改前。
    **不可按号扫描**的「标签 + 单段号」键走 `untyped`（词表未宣告）或 `xref`
    （每一处出现都被 § 锚点限定）两支，判据见 `_unscannable_mention_domains`。
    """
    txt = md_text or ''
    tag_spans = [(m.start(), m.end()) for m in _TAG_SPAN_RE.finditer(txt)]
    tag_nums = _tag_num_set(txt)
    anchors = _heading_anchors(txt) if (ch is not None and str(ch).isdigit()) else []
    out = set()
    for k in keys:
        rx = _mention_num_regex(k)
        if rx is None:
            if _untyped_single_mention(k, type_vocab):
                out.add(k)
            elif _xref_anchored_only(txt, k, tag_spans, sec_keys, tag_nums):
                out.add(k)
            continue
        ms = list(rx.finditer(txt))
        if not ms:
            continue
        doms = set()
        for m in ms:
            doms.add(_mention_occurrence_domain(
                txt, m, tag_spans, ch, anchors, sec_keys, tag_nums))
        if doms and doms <= _MENTION_DOMAIN_EXPLAINED:
            out.add(k)
    return out


def mention_domains_of(md_text, key, ch=None, sec_keys=None, type_vocab=None):
    """单个提及键在 md 里的**全部**出现域（留痕/普查用：豁免必须可追溯到判据）。"""
    txt = md_text or ''
    rx = _mention_num_regex(key)
    tag_spans = [(m.start(), m.end()) for m in _TAG_SPAN_RE.finditer(txt)]
    tag_nums = _tag_num_set(txt)
    if rx is None:
        if _untyped_single_mention(key, type_vocab):
            return ['untyped']
        return _unscannable_mention_domains(txt, key, tag_spans, sec_keys, tag_nums)
    anchors = _heading_anchors(txt) if (ch is not None and str(ch).isdigit()) else []
    doms = [_mention_occurrence_domain(txt, m, tag_spans, ch, anchors, sec_keys,
                                       tag_nums)
            for m in rx.finditer(txt)]
    return sorted(set(doms)) or ['absent']


def _norm_path(k):
    """Label-tolerant key for three-level presence matching.

    A three-level labeled head (``定义1.1.1`` / ``Theorem 1.1.1`` / ``性质6.2.1``)
    and the contract's bare dash key (``1.1-1``) denote the SAME entitity.  Strip
    the leading label and normalize separators to bare dash ``N.S-N`` so the md's
    labeled head is recognized as present against the contract's bare key.

    Bare keys (``3.1-2``) and any other form pass through unchanged.  This is what
    keeps CN/EN three-level books from reporting every labeled md head as spurious
    EXTRA-ENTRY (and keeps a contract type/label mismatch, e.g. registered as
    ``性质`` but printed ``定义``, from surfacing as false truly-missing).
    """
    m = re.match(r'^([^\d]+)(\d+)\.(\d+)\.(\d+)$', k)
    if m:
        return f"{m.group(2)}.{m.group(3)}-{m.group(4)}"
    return k


# 字母章位键（附录 `A.2-1` / `定理A.1-13` / `Proposition A.1.2`）：标签词后面必须
# 紧跟「单个拉丁字母 + 分隔符」，否则 `Fig1.2-3` / `Corollary5.1-2` 一类无从折叠。
_LETTER_SLOT_RE = re.compile(r'^(.*?)([A-Za-z])[.．](\d+)[.\-](\d+)$')


def _norm_path_labelfree(k):
    """A 部分（书真相 ↔ md 在账比较）专用的标签无关归一。

    先走 `_norm_path`（纯数字三段号已有行为，逐字节不变），再对**字母章位**键做
    同一条口径的剥标签：`定义A.2-1` / `A.2-1` / `Proposition A.1.2` 一律折成
    `A.2-1`。缺这一折，附录章的 md 条头与契约键只要标签词不同（Katok 附录印面
    `Definition A.2.1` 而契约登记 `定义A.2-1`，md 裸号头 `**A.2.1**` 亦然）就双双
    落不进 `_ext_norm`，于是每条附录条目都被报成 `extra_entry`（Katok 附录 A 实测
    13 键 × cn/en = 26 行）。

    单调性 = 本函数是**函数**（两侧同折），`k1 == k2 ⇒ f(k1) == f(k2)`：原本匹配
    的照旧匹配，只会多匹配，绝不会新造 `truly_missing` 或新的 EXTRA。代价与
    `_norm_path` 完全同源：同一 `A.2-1` 路径下「定义 vs 定理」的**类型分歧**不再
    由本层暴露（类型对账在闸门⑩ / P 层）。
    """
    s = _norm_path(k)
    # 🔴 折叠键内空白（OCR/排版在「标签词 ↔ 编号」之间插入的空格，如 md `定理 35`
    # 与契约 `定理35`）。这类空格是纯排版噪声、非真键形差异；不折则同一条目在
    # 两条方向同时报错（Serre ch16 `定理 35` 误报 EXTRA-ENTRY，ch18 `定理 35'`
    # 带撇重述亦误报）。折叠是函数且两侧同折：原本匹配的照旧匹配，只会多匹配，
    # 不会新造 truly_missing / EXTRA（与 `_norm_path` 同源单调性）。
    s = re.sub(r'\s+', '', s)
    m = _LETTER_SLOT_RE.match(s)
    if m:
        return f"{m.group(2)}.{m.group(3)}-{m.group(4)}"
    return s


def _split_extra(all_keys, entry_keys, extracted):
    """把「md 有、契约无」的键分成**条目级**与**提及级**两桶。

    条目级 = md 里以独立加粗条头出现（`entry_keys`）→ 契约很可能漏登记一个印面
    条目；提及级 = 只出现在正文/交叉引用里 → 通常是正确过滤的引用。
    返回 ``(union, entry_bucket, mention_bucket)``；union 保持旧 `extra` 口径，
    两桶是其不切分信息的重述（``entry ∪ mention == union``），pass/fail 语义不变。
    """
    ex = set(all_keys) - set(extracted)
    ent = ex & set(entry_keys)
    return (sorted(ex, key=sortkey), sorted(ent, key=sortkey),
            sorted(ex - ent, key=sortkey))


def _merged_category_first_missing(ctx, all_keys, blocking):
    """Q 逻辑并入 B：整类首项缺失检测。仅 three_level 方案启用（ordinal=3）。"""
    if ctx.config.primary_type != ORDINAL_THREE_LEVEL:
        return
    ch = ctx.ch
    # 🔴 章末**集中习题节**（verify_config `exercise_region_headings`，判据单一真源
    #   `lib/exercise_region`）整节按 V-I 省略，产出侧 `build_structure` 3a-2 也不把块头
    #   之后的条目写进合同 → 本层不得按「该节书中含定理 N 条而总结无」索要（Lehmann
    #   《Elements of Large-Sample Theory》ch1 §1.7 / ch6 §6.6 实测：习题区内印有一条
    #   `Theorem 1.7-1`，报成 BLOCKING 就是闸逼写手写规定要省略的内容）。
    #   未声明的书 `section_numbers` 返回空集 → 零回归。
    from lib import exercise_region as _exreg
    _ex_secs = _exreg.section_numbers(ctx.ext_dir, ch, ctx.start, ctx.end, ctx.config)
    book_cat = _scan_book_category_items(ch, ctx.start, ctx.end, ctx.ext_dir)
    if not book_cat:
        return
    # md 中各节已出现的编号（任何重要概念类别都算，避免同号异类误报）。
    # 注意：three-level 方案的 .md 键是数字型（如 3.3-2），不含类别前缀，
    # 故此处用数字型正则解析，不能套用带类别前缀的 _BOOK_LABEL_RES。
    md_by_sec = defaultdict(set)
    for k in all_keys:
        m = re.match(r'^(\d+)\.(\d+)-(\d+)$', k)
        if m and int(m.group(1)) == ch:
            md_by_sec[int(m.group(2))].add(int(m.group(3)))
    for (sec, cat), nums in book_cat.items():
        if sec in _ex_secs:
            continue
        bmin = nums[0]
        if bmin in md_by_sec.get(sec, set()):
            continue                        # 该编号在总结中已出现（任何类别）→ 非首项缺失
        blocking.append(
            f"  ! §{ch}.{sec} 书中含「{cat}」{len(nums)} 条（首项 {cat}{ch}.{sec}-{bmin}），"
            f"但总结未含任何「{cat}」条目（编号 {bmin} 在总结中不存在）→ 疑似缺失首项 {cat}{ch}.{sec}-{bmin}")


def _merged_ocr_overmark_guard(ctx, items, warnings):
    """over-mark 守卫：.md 中带（OCR无法识别）的条目，若其编号已被 book 抽取识别
    → 误标警告（书中其实有该条目，不应标 OCR无法识别）。"""
    try:
        with open(ctx.md_file, encoding='utf-8') as stream:
            mdtext = stream.read()
    except Exception:
        return
    mark_re = re.compile(r'\*\*([^*]*?(\d+)' + SEP_TIGHT + r'(\d+)' + SEP_TIGHT + r'(\d+)[^*]*?)\*\*')
    md_mark = set()
    for m in mark_re.finditer(mdtext):
        if 'OCR无法识别' in m.group(0) or 'OCR无法识别' in m.group(1):
            md_mark.add(f"{int(m.group(2))}.{int(m.group(3))}-{int(m.group(4))}")
    if not md_mark:
        return
    book_num = set()
    for it in items:
        # agent_recovered (manual override) entries are NOT genuinely OCR-recognized;
        # an (OCR无法识别) marker on them is legitimate, so don't误-flag.
        if it.get('agent_recovered'):
            continue
        mm = re.search(r'(\d+)\.(\d+)-(\d+)', it['key'])
        if mm:
            book_num.add(f"{mm.group(1)}.{mm.group(2)}-{mm.group(3)}")
    for k in sorted(md_mark):
        if k in book_num and k not in ctx.ignore:
            warnings.append(
                f"  ? {k} 标注（OCR无法识别）但书中 OCR 已识别该条目 → 可能误标，请复核")


class ItemNumberingIntegrityLayer(VerifyLayer):
    code = 'B'
    name = 'item-numbering-integrity'
    order = 3
    auto_fixable = False

    def run(self, ctx):
        items = ctx.items or []
        entry_keys = ctx.entry_keys or set()
        all_keys = ctx.all_keys or set()
        ignore_keys = ctx.ignore
        ctx.evidenced_ignore = _load_evidenced_ignore(ctx.ext_dir)

        # --- A-LAYER 完整性（原独立 A 层，现并入 B）：truly_missing / mentioned_only / extra ---
        # 数据来自 EXTRACT 供给的 ctx.items（书真相集）/ all_keys / entry_keys；
        # B 是查漏的唯一权威，EXTRACT 只供水、不做事。
        # Figures/Tables (uncat) are referenced in prose only per writing-rules,
        # not as labeled `**...**` entries, so they must not count as
        # truly-missing items. (Definition/Theorem/Example/etc. are kept.)
        extracted_raw = {it['key'] for it in items if it.get('label') != 'uncat'}
        # 🔴 uncat 条目覆盖集（2026-10-08 根治 methods / Rising Sea 非阻塞
        # EXTRA-ENTRY）：结构探测对「无类别词的真实编号条目」（Gelfand–Manin /
        # Vakil 体例，如 "1.1-1 Main Definitions"、"1.2-3 Nerve of Covering"）
        # 落 `type='uncat'`。这些节点是书中**确有的**编号条目、在 md 中以加粗条头
        # 出现，契约已登记，应视为「已覆盖」而非「契约漏登记」——否则其 md 条头被
        # 误报 EXTRA-ENTRY。仅扩展覆盖集 `_ext_norm`（用于 EXTRA 抑制），**不**进
        # `extracted`（truly_missing 书真相集），以保留上方「图/表(uncat) 仅在正文
        # 引用、不算缺项」的语义。本批 7 书契约普查均无 figure/table 型节点，故无回归。
        _uncat_keys = {it['key'] for it in items if it.get('label') == 'uncat'}
        ignored_hit = sorted(extracted_raw & ignore_keys, key=sortkey)   # stage1：噪声键
        extracted = extracted_raw - ignore_keys                          # 剔噪书集
        # Label-tolerant presence matching for three-level items: a contract bare
        # key ('1.1-1') and the md's labeled head ('定义1.1.1') are the same
        # entity.  Normalize both sides so md labeled heads don't show up as
        # spurious EXTRA-ENTRY and contract type/label mismatches don't surface as
        # false truly-missing.  Genuinely-absent entries (their normalized path is
        # found nowhere in the md) are still reported as truly-missing.
        _ext_norm = {_norm_path_labelfree(k) for k in extracted}
        _ext_norm |= {_norm_path_labelfree(k) for k in _uncat_keys}
        # 🔴 契约里的习题/问题节点键同样算「已在账」（2026-10-02 Katok 264 行
        # EXTRA-ENTRY 根治）。`load_contract` 对 exercise/problem 直接 return，于是
        # `ctx.items` **永不含**习题节点，而 md 照印面写的习题条头（`**练习 0.2.1**` /
        # `**Exercise 0.2.1**`，Katok 每节后段成排）不可能被 `_covered` 折掉 → 每一行
        # 都被报成「契约漏登记印面条目」的真信号（Katok 264 行、
        # Introduction-to-Dynamical-Systems 383 行；上一条 Apostol 例1 的判读文案因此
        # 被假信号淹没）。真值仍只有一份：`book_structure/ch{N}.json` 里
        # type=exercise/problem 的节点（`_contract_exercise_keys`，与裸号开窗判据同源，
        # 键形已按 md 侧 `_norm_ex_key_form` 归一）。
        # 🔴 **只进 `_ext_norm`（EXTRA 覆盖集），绝不进 `extracted`**：后者是
        # `truly_missing` 的书真相集，consolidated 成堆习题块按 writing-rules 不进总结，
        # 塞进去就是拿放宽判据造假的「整条漏写」。习题**内容**是否在账由闸门⑩ /
        # `check_structure_completeness` 负责，本行只声明「该键契约已登记，不是孤儿条头」。
        _ext_norm |= _contract_exercise_keys(ctx.ext_dir, ctx.ch)
        # 🔴 题集键**分隔符同口径**归一（2026-10-04 Iwaniec–Kowalski ch7 实测）：
        # 契约侧 `_norm_ex_key_form` 产 `问题7-19`（短横），md 条头键是 `问题7.19`
        # （点式），`_norm_path_labelfree` 只折三段/字母章位形态 → 两段题集键两侧
        # 永远对不上，契约已登记的章末问题仍被报 EXTRA-ENTRY。剥离标签 +
        # 分隔符统一成 `.` 后两侧同折。suppress-only：只进覆盖集，绝不进 `extracted`。
        _ex_canon = {_ex_canon_key(k)
                     for k in _contract_exercise_keys(ctx.ext_dir, ctx.ch)}
        # 🔴 uncat 两段键数字同号覆盖（判据与注释见 `_digit_entity`，2026-10-19
        # Axler 44 键 89 行 EXTRA-ENTRY 根治）。suppress-only：并入 `_covered`
        # 只压 EXTRA 桶，不碰 `extracted`/`truly_missing`/`mentioned_only`。
        _uncat_nums = {n for n in (_digit_entity(k) for k in _uncat_keys) if n}
        _all_norm = {_norm_path_labelfree(k) for k in all_keys}
        truly_missing = sorted(k for k in extracted
                               if _norm_path_labelfree(k) not in _all_norm)
        mentioned_only = sorted((extracted & all_keys) - entry_keys, key=sortkey)
        # EXTRA: suppress md keys whose normalized path matches a contract key
        # (merely a label-variant of a registered item); keep only genuine orphans.
        _covered = {k for k in all_keys
                    if _norm_path_labelfree(k) in _ext_norm
                    or _ex_canon_key(k) in _ex_canon
                    or _digit_entity(k) in _uncat_nums}
        all_keys_eff = set(all_keys) - _covered
        # 🔴 EXTRA 分桶（判据见 `_split_extra`）。混在一行时报告文案
        # "usually correctly-filtered cross-refs" 会把**契约漏登记的真条目**说成
        # 良性噪声：Apostol ch9 §9.6 印面确有 `EXAMPLE 1`（fitz 300dpi 目视，物理页
        # 199），md 也照印面写了条头，只因 OCR 把条头粘进句子
        # （`ExAMPLE1Determinewhether219…`）而契约无节点 → 该 EXTRA 被一路判成
        # 「交叉引用，无需处置」。
        # 跨书普查（51 书全部章，脚本 = Apostol 书 _extract/_census_entry_extra.py）：
        # 条目级 EXTRA 分布在 ≥6 书、数十章，且多数是**体例**而非漏登记
        # （statistical-inference 契约用两段键而 md 条头三段号；Lie 代数 ch1 无号
        # 条头 `**例**`/`**定义**`）→ 一律阻断会打爆已收官书，故**只改可读性、
        # 不改 pass/fail 语义**（`extra` 仍是并集，老消费者逐字节不变）。
        extra, extra_entry, extra_mention = _split_extra(all_keys_eff, entry_keys, extracted)
        # 🔴 EXTRA-MENTION 收窄：练习/习题/Problem/问题/Question 等「题集」类提及
        # 在采用 consolidated 习题块的书里从不作为契约条目登记（load_contract 对
        # exercise/problem 直接 return），故它们在正文/交叉引用中出现必为合法引用，
        # 非漏登记条目 → 从提及桶剔除，避免误报。个别外部引用（如 Euclid 命题）由
        # 本书 verify_config.json 的 mention_ignore 显式豁免。
        _drop = {k for k in extra_mention if _EXM_DROP_RE.search(k)}
        _vc_path = os.path.join(ctx.ext_dir, "verify_config.json")
        if os.path.exists(_vc_path):
            try:
                _vcd = json.load(open(_vc_path, encoding="utf-8"))
                _drop |= set(_vcd.get("mention_ignore", []) or [])
            except Exception:
                pass
        if _drop:
            extra_mention = [k for k in extra_mention if k not in _drop]
            extra = [k for k in extra if k not in _drop]
        # 🔴 领域归属收窄（判据见 `domain_suppressed_mentions` 上方注释）：
        # 公式标签 / 图表号 / 括号公式回指形态的提及键不再占用提及桶。
        # 🔴 同一判据并进**条目桶**（2026-10-02 chaos ch4/ch8/ch12 根治）：
        # `ENTRY_RE` 的粗体跨度以 `\*+` 收尾，于是会在**行内数学的星号上闭合**
        # （`$f^{*}$` / `$\mu_*$` / `^{*}` 的单个 `*`），把 `> **证明**：1. 由 (4.2.6)
        # 与定理 4.2.1 可知 $f^{*}$…` 里的**公式回指**登记成条目键 → 直落 `extra_entry`
        # =「契约漏登记印面条目」最强信号桶（实测该键在 md 里根本没有粗体条头）。
        # 豁免口径与提及侧同函数且更硬：某键在 md 里的**每一处**出现都属
        # tag/figref/eqref 才剔除——真条头（`**定义 4.2.6**`）必然自己贡献一处
        # `real` 出现，故本行不可能洗掉真漏登记。只动非阻断的 EXTRA 三桶，
        # 被剔除的键照旧进 `extra_mention_domain` 清单打印，不静默消失。
        # （2026-10-04 顺序约定：本块必须先于下方三支**桶内收窄**——句中加粗
        # 降级若先跑，会把 eqref 键从 extra_entry 抽走，dom_sup 就看不见它、
        # 无法从 `extra` 剔除并留痕，隔离测试也随之失效。）
        _dom_sup = set()
        if extra_mention or extra_entry:
            try:
                _md_txt = '\n'.join(ctx.read_md_lines())
            except Exception:
                _md_txt = ''
            _dom_sup = domain_suppressed_mentions(
                _md_txt, set(extra_mention) | set(extra_entry), ctx.ch,
                _contract_section_keys(ctx.ext_dir, ctx.ch),
                _contract_type_vocab(ctx.config))
            if _dom_sup:
                extra_mention = [k for k in extra_mention if k not in _dom_sup]
                extra_entry = [k for k in extra_entry if k not in _dom_sup]
                extra = [k for k in extra if k not in _dom_sup]
        # 🔴 题集**条头**桶豁免（2026-10-04 Iwaniec–Kowalski 实测：16 章节末
        # `**练习1**`…成排 ×中英 158 行）：节末习题在本管线里是**所在条目/小节
        # 单元的体内内容**（无独立单元；契约登记反而触发闸⑩索要单元记录），
        # 文案里的「register it (contract node / manual_overrides)」救济在数据侧
        # 无落点（ctx.items 只读契约，overrides 不再进 A 层）。与提及侧
        # `_EXM_DROP_RE` 同一判据把题集条头从 extra_entry 桶剔除；`extra` 并集
        # **不动**（老消费者逐字节不变），只是不再打印 EXTRA-ENTRY 块。习题内容
        # 是否漏写仍由闸⑩ / check_structure_completeness 负责。
        _drop_entry = {k for k in extra_entry if _EXM_DROP_RE.search(k)}
        if _drop_entry:
            extra_entry = [k for k in extra_entry if k not in _drop_entry]
        # 🔴 **句中加粗**降级（2026-10-04 Iwaniec–Kowalski ch19 实测）：
        # `上式即给出下述 **命题19.5**：对任意…` 的句中强调被 ENTRY_RE 当成
        # 独立条头 → 直落 extra_entry「契约漏登记」最强信号桶。条目级桶的定义
        # 本就是「**独立**加粗条头」——键在 md 里**没有任何一行**以含它的粗体
        # 头起头时，它只存在于句中，属行内强调而非条目。真条头（`**命题19.5**`
        # 独占行首）必然贡献一处行首命中，不受影响；分隔符两变体（`2.9-1` ↔
        # `2.9.1`）同认，裸号条头书零回归。suppress-only：只出 extra_entry 桶，
        # `extra` 并集不动。
        if extra_entry:
            try:
                _md_lines = ctx.read_md_lines()
            except Exception:
                _md_lines = []
            _inline_only = _inline_only_entry_keys(_md_lines, extra_entry)
            if _inline_only:
                extra_entry = [k for k in extra_entry if k not in _inline_only]
        # 🔴 **字母序标条头**在数字体例书不可机器对账（2026-10-04 Iwaniec–Kowalski
        # ch5 实测：章内附录 Definition A.1，契约数字家族无此键；契约登记反而触发
        # 闸⑩索要单元记录）。与 Q 层 LETTER-LED 探针同一哲学：该部分序标降级不判，
        # 绝不逼写手改稿。真字母体例书（primary_type=ORDINAL_APP/APP2）的此类键
        # 已由 `_norm_path_labelfree` 的字母折并与契约对上、到不了这里——判据必须
        # 按体例门控（Katok 附录折顺测试：关折后字母键必须照旧报 EXTRA-ENTRY）。
        _drop_letter = set()
        if getattr(ctx.config, 'primary_type', None) not in (ORDINAL_APP, ORDINAL_APP2):
            _drop_letter = {k for k in extra_entry
                            if re.match(r'^[^\d]*[A-Za-z][.．]\d', k)}
        # 🔴 字母序标头的**解析兄弟键**（2026-10-04 Iwaniec–Kowalski ch5 实测）：
        # `**Definition A.1.**` / `**定义A.1**` 一条头被三族正则各拆键
        # （'Definition A.1' / 'Definition A' / '定义1'…），且各键未必都落进
        # extra_entry（规范键常在别层已消）。字母序标键被上一支豁免；同头的
        # 兄弟键（标签同、号是单字母短横或数字残迹）在数字体例书同为解析伪影
        # → 一并豁免。触发源有二：extra_entry 里的字母序标键，以及 md 行首的
        # 字母序标条头本身（规范键不在 extra_entry 时仍要掩护兄弟）。标签归一
        # = 剥**尾部**「空白+可选字母+可选点+数字」（'Definition A' /
        # 'Definition A.1' / '定义1' / '定义 A.1' → 'Definition' / '定义'）——
        # EN 标签本身含字母，不能按「首个字母前」切。字母体例书（APP/APP2）
        # 两源皆有真键 → 整支跳过；纯数字体例且 md 无字母序标条头的书两源皆
        # 空 → 零影响。
        def _led_label(k):
            # 键侧：剥尾部序标（可选空白+可选字母+可选点+可选数字，全可选）——
            # '定义 A' / '定义A.1' / '定义1' / 'Definition A' → '定义' /
            # 'Definition'；再 _canon_label 译标签（EN 书的键在解析时已 canon 成
            # 中文，这里对未译形态兜底）。⚠️ 只用于**键**：md 头的 group(1) 是
            # 纯标签（序标已被正则吃掉），直接 canon，不能再剥（会把
            # 'Definition' 剥成 'Definitio'）。
            s = re.sub(r'\s*[A-Za-z]?[.．]?\d*$', '', str(k or '').strip())
            return _canon_label(s) if s else ''
        _led_labels = {_led_label(k) for k in _drop_letter}
        if extra_entry and not _led_labels and getattr(
                ctx.config, 'primary_type', None) not in (ORDINAL_APP, ORDINAL_APP2):
            try:
                _md_lines_led = ctx.read_md_lines()
            except Exception:
                _md_lines_led = []
            _led_head = re.compile(r'^\s*>?\s*\*\*([^\d]*?)[A-Za-z][.．]\d')
            for _ln in _md_lines_led:
                _hm = _led_head.match(_ln)
                if _hm:
                    _led_labels.add(_canon_label(_hm.group(1).strip()))
        if _led_labels:
            extra_entry = [k for k in extra_entry
                           if _led_label(k) not in _led_labels]

        # 🔴 **纯字母条头 · 未宣告类型**（2026-10-20 Rice《Mathematical Statistics
        # and Data Analysis》ch1–14 实测，每章成排 `定理 A` / `性质 D` / `例 I`）：
        # 本书 config 的 `_provenance` 明载条目全为字母序标（THEOREM A / PROPERTY
        # A–D，逐章重起），抽取器按体例**散文继承**（extract_items_en 注释：字母
        # 条目不建序号计数器），契约因此不开槽；B 层的「契约漏登记 → register it」
        # 救济在数据侧没有落点（登记反而触发闸⑩索要单元记录），与 `_untyped_single
        # _mention` 同一哲学：**本书未宣告该条目类型**时，纯字母键无从对账，降级不判。
        # 🔴 三道口径缺一不可：
        #   * 只吃**纯字母**条头（`_letter_head_label` 要求无数字）：数字号形即使
        #     类型未宣告也照报（那是真漏登记的形态，如 `例题7.2.5`）；
        #   * 按**标签逐键**门控：config 宣告了 `定理` 计数器（Shafarevich 式
        #     字母定理契约）时 `定理 A` 照常报出——字母体例书的真契约漏项不静音；
        #   * `_contract_type_vocab` 返回 None（有 uncat 兜底 / 读不出组）→ 整支
        #     关闭（fail-closed，宁可照报）。
        # suppress-only：只出 extra_entry 桶，`extra` 并集不动。
        _type_vocab = _contract_type_vocab(ctx.config)
        if _type_vocab and extra_entry:
            _prose_letter = set()
            for _k in extra_entry:
                _lab = _letter_head_label(_k)
                if _lab and _lab not in _type_vocab:
                    _prose_letter.add(_k)
            if _prose_letter:
                extra_entry = [k for k in extra_entry
                               if k not in _prose_letter]

        # 🔴 **印面确证豁免**（2026-10-04 动力系统书架收尾：Koopman ch20 `引理 20.3`
        # 印面笔误、chaos ch5 `Definition 5.6.5` 原书误指、Arnold 附录M 英译者脚注里
        # 的「本文定理 3.1」= 另一篇论文的号）：这一族的**形状**与「本章正文提到一个
        # 条目而契约无记录」完全相同——同章、带条目词、号不在任何名册里。判据侧没有
        # 可机械收窄的余地（放宽任何一支都会洗掉真漏登记，Apostol ch9 例1 的教训），
        # 故走**取证通道**：回源 PDF 逐页核对确为印面形态后，用
        # `verify/item_numbering_integrity/script/attest_b_mention.py` 登记「键 -> 印面
        # 页码取证」；空理由/无签名一律不生效。豁免键照旧逐条打印（EXTRA-MENTION ·
        # 印面确证），不静默消失；`extra` 并集与阻断桶一概不动。
        _att_tbl = load_b_mention_exemptions(ctx.ext_dir, ctx.ch)
        _att_hit = _attested_extra_keys(set(extra_mention) | set(extra_entry),
                                        _att_tbl)
        extra_attested = []
        if _att_hit:
            for k in _att_hit:
                kk = str(k)
                extra_attested.append(
                    (kk, _att_tbl.get(kk)
                     or _att_tbl.get(_norm_path(kk), '')))
            extra_mention = [k for k in extra_mention if k not in _att_hit]
            extra_entry = [k for k in extra_entry if k not in _att_hit]
            extra = [k for k in extra if k not in _att_hit]

        # --- P2：提取侧查漏（Q 类整项缺失 + over-mark 守卫，归 B 层统一处理）---
        blocking = []
        warnings = []
        _merged_category_first_missing(ctx, all_keys, blocking)
        _merged_ocr_overmark_guard(ctx, items, warnings)

        # --- B 层原有逻辑：ignored_hit 第二段 suppression + md 侧查漏 + OCR 误报过滤 ---
        # Suppress extraction-side blocking entries whose referenced item keys
        # are ALL registered as confirmed noise; fold those keys into ignored_hit.
        if ignore_keys and blocking:
            kept = []
            for msg in blocking:
                sec_m = re.search(r'(\d+\.\d+)', msg)
                nums = re.findall(r'-(\d+)', msg)
                if sec_m and nums:
                    sec = sec_m.group(1)
                    bkeys = {f"{sec}-{n}" for n in nums}
                    if bkeys <= ignore_keys:
                        ignored_hit = sorted(set(ignored_hit) | bkeys, key=sortkey)
                        continue
                kept.append(msg)
            blocking = kept

        # Authoritative missing-number detection on the written .md.
        md_blocking, md_warnings, present_md, _md_tail_unused, groups = _md_gap_blocking(ctx)

        # Tail warnings are now BLOCKING: agent must verify each section's tail
        # and register "TAIL:{gk}" in ignore if the section truly ends there.
        md_tail = _md_tail_blocking(ctx, ctx.config, groups)

        # 提取侧误报过滤：OCR 漏检但 .md 已正确写出的条目不应 hard-block。
        # 仅当被报缺的键在 .md 中也确实缺失时，才保留为 blocking（此时 MD 与
        # 提取契约双重确认 -> 真漏项，agent 应补）。
        if blocking and present_md:
            kept = []
            for msg in blocking:
                sec = None
                nums_str = None
                mm = re.search(r'(\d+\.\d+)\s+missing items\s+([-\d,\s]+)', msg)
                if mm:
                    sec = mm.group(1)
                    nums_str = mm.group(2)
                else:
                    # Extraction-side head-gap report: "0:2.1 starts at -3, items
                    # -2 still missing after auto-recovery". If the reported
                    # missing numbers are actually present in the written .md,
                    # this is an OCR miss, not a real gap.
                    sm = re.search(r'(\d+\.\d+)\s+starts at -(\d+).*?items\s+([-\d,\s]+)\s+still missing', msg)
                    if sm:
                        sec = sm.group(1)
                        nums_str = sm.group(3)
                if sec and nums_str:
                    # 消息中每个号已带前导 '-'（"missing items -4" 或
                    # "items -2 still missing"），直接拼接即可。
                    bkeys = {f"{sec}{n.strip()}" for n in nums_str.split(',') if n.strip()}
                    if bkeys and bkeys <= present_md:
                        ignored_hit = sorted(set(ignored_hit) | bkeys, key=sortkey)
                        continue
                kept.append(msg)
            blocking = kept

        blocking = blocking + md_blocking + md_tail

        ctx.ignored_hit = ignored_hit
        ctx.extraction_blocking = blocking

        return LayerResult(code=self.code, metadata={
            'blocking': blocking,
            'warnings': warnings,
            'b_gap_warnings': md_warnings,
            'b_tail_warnings': [],  # tail items already in blocking above
            'ignored_hit': ignored_hit,
            'truly_missing': truly_missing,
            'mentioned_only': mentioned_only,
            'extra': extra,
            'extra_entry': extra_entry,
            'extra_mention': extra_mention,
            'extra_mention_domain': sorted(_dom_sup, key=sortkey),
            'extra_attested': [k for k, _r in sorted(extra_attested,
                                                     key=lambda x: sortkey(x[0]))],
            'extra_attested_reasons': {k: r for k, r in extra_attested},
        })
