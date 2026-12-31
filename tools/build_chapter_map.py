#!/usr/bin/env python3
"""build_chapter_map.py — 一步从 OCR 生成正确的 chapter_map.json 页码。

设计动机：
    章节映射的**结构真相**（章列表 + 干净 name/name_en + 附录标记）只能由人从
    目录页校订，OCR 给不出；但**页码**必须由证据（OCR 正文）算出，不该
    让人从 TOC 手抄印刷页号（易错、且是印刷页≠PDF 页的经典坑）。

本工具一次性完成"算页码"：
  1. 读 agent 校订的 chapter_map.json（ch / name / name_en / 可选粗略 start/end
     来自 TOC / appendix 标记）。
  2. scan_headings(page_*.json) → headings + title_lines；scan_openers(...) → 章首
     开页候选。
  3. detect_starts(...) → 每章真实起点（Mode A0 章首开页；Mode A "Chapter N" 页眉
     匹配；Mode B 裸标题回退）。检测引擎（scan_headings / scan_openers /
     detect_starts / _ch_sort_key）已**内联于本文件**，无跨文件依赖。
  4. start = 检测值（未检出则保留 agent 值，仍无则留空标 UNDTECTED）；
     end = 推断值（下一章起点-1；末章保留 agent 值或全书末页）。
  5. 写回 chapter_map.json（保留原 on-disk 形态 A/B 与所有附加字段）+ 生成
     chapter_map.build_report.md。
  6. 任一章 UNDTECTED → exit 1，强制 agent 干预。

🔴 **agent 判断环节**：生成的 chapter_map.build_report.md 就是给人看的。agent 读它、
确认 CORRECTED 值、对 UNDTECTED 章手动补 start/end 后重跑本工具。这就是"生成 +
判断"，不再有独立的校验脚本闸步。

Usage:
    python build_chapter_map.py <extract_dir> [--no-write] [--max-deviation N] [--verbose]
"""
import argparse
import glob
import json
import os
import re
import sys
from difflib import SequenceMatcher
from pathlib import Path

# ── skill bootstrap ─────────────────────────────────────────────────────────
for _c in [Path(__file__).resolve(), *Path(__file__).resolve().parents]:
    if (_c / "SKILL.md").exists():
        _ROOT = str(_c)
        break
else:
    _ROOT = str(Path(__file__).resolve().parents[2])
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from data.chapter_map.chapter_map import load_chapter_records, load_chapter_map_raw  # noqa: E402


# ═══════════════════════════════════════════════════════════════════════════
# 检测引擎（内联，原自 check_chapter_map.py；从 page_*.json 定位每章真实起点）
# ═══════════════════════════════════════════════════════════════════════════
_ROMAN = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100}


def roman_to_int(s: str) -> int:
    total = 0
    prev = 0
    for ch in reversed(s.upper()):
        v = _ROMAN[ch]
        total += -v if v < prev else v
        prev = v
    return total


def parse_number(raw: str):
    """Return int page-label if ``raw`` is arabic or roman; else None."""
    if raw is None:
        return None
    raw = raw.strip()
    if not raw:
        return None
    if raw.isdigit():
        return int(raw)
    if re.fullmatch(r"[IVXLC]+", raw):
        try:
            return roman_to_int(raw)
        except KeyError:
            return None
    return None


def norm_title(s: str) -> str:
    if not s:
        return ""
    s = s.upper()
    return re.sub(r"[^A-Z0-9]", "", s)


def clean_title_for_sim(s: str) -> str:
    """Strip TOC dotted-leaders / trailing page numbers before normalising,
    so 'Metric Spaces . . . . . 16' collapses to 'METRICSPACES'."""
    if not s:
        return ""
    s = re.sub(r"[\.·•]+\s*\d*\s*$", "", s)   # trailing '.... 16'
    s = re.sub(r"\.\s*\.\s*\.", "", s)         # embedded '....' (spaced)
    s = re.sub(r"[\.·•]+", " ", s)             # any stray dots -> space
    return norm_title(s)


def is_toc_line(line: str) -> bool:
    """True for table-of-contents entries ('Chapter 1. Metric Spaces .... 16')."""
    if re.search(r"\.\s*\.\s*\.", line):
        return True
    if re.search(r"[\.·•]{3,}", line):
        return True
    if re.search(r"(chapter|chap)", line, re.I) and re.search(r"\.\s*\d+\s*$", line):
        return True
    return False


def title_similarity(a: str, b: str) -> float:
    """Raw normalised similarity of two cleaned title strings.

    No substring/prefix bonus: degraded OCR frequently embeds a chapter title
    *inside* a sentence (e.g. an Introduction summary "Chapter 9 discusses
    Hochschild and cyclic homology ..."), and a bonus would wrongly score such
    body text as a confident heading match.
    """
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return SequenceMatcher(None, a, b).ratio()


def _looks_like_label(s: str) -> bool:
    """True for tokens that are chapter-number labels rather than title words
    (e.g. OCR 'T'/'L'/'c', roman 'III', arabic '2', or a bare short token)."""
    a = re.sub(r"[^A-Za-z0-9]", "", s)
    if not a:
        return True
    if len(a) <= 2:
        return True
    if a.isdigit():
        return True
    if re.fullmatch(r"[IVXLC]+", a):
        return True
    return False


# ── OCR heading scan ─────────────────────────────────────────────────────────
CHAPTER_RE = re.compile(r"(?i)\b(chapter|chap|ch\.)\b\.?\s*([0-9]+|[IVXLC]+)?")
NUM_LINE_RE = re.compile(r"^\s*\d{1,4}\s*$")


def _line_text(item) -> str:
    if isinstance(item, dict):
        text_val = item.get("text", "")
        if isinstance(text_val, dict):
            return text_val.get("text", "") or ""
        return text_val or ""
    return str(item)


# Words that, when they immediately follow "Chapter N", mark the line as a
# body-text *mention* ("Chapter 9 discusses ...", "Chapter 7 concerns ...")
# rather than a real chapter heading. Articles ("the"/"a"/"an") are deliberately
# excluded so titles like "The Derived Category" are not mistaken for mentions.
BODY_MENTION_VERBS = {
    "discusses", "discuss", "covers", "cover", "concerns", "concern",
    "considers", "consider", "deals", "describes", "describe", "gives",
    "give", "shows", "show", "presents", "present", "see", "recall",
    "suppose", "let", "note", "here", "below", "above", "chapter",
    "section", "we", "you", "i", "he", "she", "they", "it", "our",
    "their", "its", "this", "these", "those", "in", "of", "from", "to",
    "by", "that", "which", "when", "if", "as", "for", "and", "but", "or",
    "such", "both", "each", "all", "some", "any", "no", "not", "can",
    "will", "would", "may", "might", "should", "must", "has", "have",
    "had", "be", "been", "do", "does", "did", "also", "then", "now",
    "first", "next", "later", "following", "using", "used", "via",
    "about", "into", "onto", "over", "under", "between", "is", "are",
    "was", "were", "more", "less", "many", "few", "new", "main", "basic",
    "general", "particular", "similar", "other", "another",
}


def scan_headings(pages_dir: str):
    """Scan all page_*.json and return ``(headings, title_lines)``.

    ``headings`` — "Chapter N" matches (Mode A). Each dict:
        {page, label_raw, label_norm, title_cands, toc, body_mention,
         same_line_title, line_idx, near_top}
      ``title_cands`` is a *list* of progressively-lengthened cleaned title
      prefixes (e.g. ["fundamental", "fundamental theoremsfor", ...]) so the
      matcher can use whichever candidate best matches the known title — needed
      when a title's first OCR line is a short fragment ("FUNDAMENTAL") while the
      full title spans several lines.
      TOC entries (dotted leaders / consecutive "Chapter" lines) are flagged
      via ``toc``; body-text mentions ("Chapter N discusses ...") via
      ``body_mention``. Both are excluded from matching.

    ``title_lines`` — every near-top, non-trivial line (Mode B fallback for
      books whose chapters are headed by the bare title, e.g. "1 Chain
      Complexes", with no "Chapter" keyword). Each dict:
        {page, line_idx, norm, raw, next_raw, page_first}
      ``next_raw`` (line after the candidate) and ``page_first`` (page's first
      line) let the matcher reject running heads (title followed by a page
      number) and TOC pages (first line is "Contents").
    """
    headings = []
    title_lines = []
    files = sorted(glob.glob(os.path.join(glob.escape(pages_dir), "page_*.json")))
    for f in files:
        m = re.search(r"(\d+)", os.path.basename(f))
        if not m:
            continue
        page = int(m.group(1))
        try:
            with open(f, encoding="utf-8-sig") as fh:
                data = json.load(fh)
        except Exception:
            continue
        lines = [_line_text(x) for x in data.get("text", [])]
        for i, line in enumerate(lines):
            cm = CHAPTER_RE.search(line)
            if cm:
                label_raw = cm.group(2)
                label_norm = parse_number(label_raw)
                same = line[cm.end():].strip()
                # Collect up to 3 following lines that continue the title.
                flines = []
                for j in range(i + 1, min(i + 5, len(lines))):
                    t = lines[j].strip()
                    if not t:
                        continue
                    if CHAPTER_RE.search(t):
                        break
                    if _looks_like_label(t):
                        continue
                    flines.append(t)
                    if len(flines) >= 3:
                        break
                # Build cumulative title candidates — progressive *prefixes* of
                # the true title: [same, same+flines[0], same+flines[0..1], ...].
                # detect_starts picks whichever best matches the known title,
                # which recovers chapters whose first OCR line is a short fragment
                # ("FUNDAMENTAL") while the real title spans several lines.
                raw_cands = []
                acc = same if (same and not _looks_like_label(same)) else ""
                if same and not _looks_like_label(same):
                    raw_cands.append(same)
                for f in flines:
                    acc = (acc + " " + f).strip() if acc else f
                    if acc not in raw_cands:
                        raw_cands.append(acc)
                if not raw_cands:
                    # only a bare label present (e.g. "CHAPTER" w/o title)
                    raw_cands = [same] if same else [""]
                title_cands = [clean_title_for_sim(c) for c in raw_cands]
                next_line_is_chapter = False
                for j in range(i + 1, len(lines)):
                    t = lines[j].strip()
                    if t:
                        next_line_is_chapter = bool(CHAPTER_RE.search(t))
                        break
                toc = is_toc_line(line) or (bool(same) and next_line_is_chapter)
                # body mention? same-line remainder led by a verb/article-pronoun
                body_mention = False
                if same:
                    first_tok = re.sub(r"[^A-Za-z]", "", same).lower()
                    body_mention = first_tok in BODY_MENTION_VERBS
                headings.append({
                    "page": page,
                    "label_raw": label_raw,
                    "label_norm": label_norm,
                    "title_cands": title_cands,
                    "toc": toc,
                    "body_mention": body_mention,
                    "same_line_title": bool(same),
                    "line_idx": i,
                    "near_top": i <= 3,
                })
            # Mode B: collect near-top candidate title lines (every page).
            # Limit to a few lines from the top so we still catch real headings
            # that sit *below* a short preamble (e.g. an "APPENDICES" list) — but
            # NOT so deep that we swallow section headings buried in the body.
            if i <= 6:
                s = line.strip()
                if s and not NUM_LINE_RE.match(s) and len(re.sub(r"[^A-Za-z]", "", s)) >= 4:
                    # Progressive concat candidates (same trick as Mode A's
                    # title_cands): real chapter headings are often set in a
                    # large font that splits the title across 2-3 near-top
                    # lines, while the running head repeats it on ONE small
                    # line. Concatenating the following lines (skipping page
                    # numbers / bare labels) lets the split opener match the
                    # full title exactly (1.0) instead of losing to the
                    # running head's slightly-higher single-line score.
                    raws = [s]
                    acc = s
                    for j in range(i + 1, min(i + 4, len(lines))):
                        t = lines[j].strip()
                        if not t or NUM_LINE_RE.match(t) or _looks_like_label(t):
                            continue
                        acc = (acc + " " + t).strip()
                        raws.append(acc)
                    title_lines.append({
                        "page": page,
                        "line_idx": i,
                        "norm": norm_title(s),
                        "norms": [norm_title(r) for r in raws],
                        "raw": s,
                        "next_raw": lines[i + 1].strip() if i + 1 < len(lines) else "",
                        "page_first": lines[0].strip(),
                    })
    return headings, title_lines


# ── OCR 章首开页扫描（Mode A0） ─────────────────────────────────────────────
# 形态证据（Bass《Real Analysis for Graduate Students》实测）：
#   开页 —— line0 独占 "Chapter 5"（章号偶被 OCR 扫成公式而丢失，只剩 "Chapter"），
#           line1 起才是标题；
#   页眉 —— "CHAPTER 5.MEASURABLE FUNCTIONS"（章号与标题同行），出现在该章其余页。
# 二者靠「首行是否独占」区分；开页全书唯一，是最强的起点证据。
OPENER_RE = re.compile(r"(?i)^\s*(chapter|chap\.?)(\s*[.:]?\s*([0-9]+|[IVXLC]+))?\s*[.:]?\s*$")

# 形态证据（Apostol《Introduction to Analytic Number Theory》2026-09-28 实测）：
#   开页 —— 顶部带里**独占一行**的大号章号数字（"7"），标题词在同行带内
#           （数字可能被 OCR 排到第 0/1/2 行，如 p169 "Periodic Arithmetical
#           Functions / 8 / and Gauss Sums"）；
#   页眉 —— "7: Dirichlet's theorem on primes in arithmetic progressions"
#           （章号与标题同行、全小写），从该章**第二页**起重复出现。
# 二者同标题 → Mode B 打平后按页序取先见者，起点被误锚到页眉页，整章开头
# （§7.1/§7.2 与 Theorem 7.1）被切进上一章。故把「独占章号数字」补成 A0 证据。
BARE_NUM_RE = re.compile(r"^\s*([0-9]{1,3})\s*\.?\s*$")


def scan_openers(pages_dir: str):
    """收集「章首开页」候选，返回 ``[{page, label_norm, title_cands}]``。

    两种开页形态：(a) 首行独占 ``Chapter [N]``；(b) 顶部三行内**独占一行**的
    章号数字 + 同带内的标题行（GTM/ Springer 体例，见 OPENER_RE 下方注释）。

    ``title_cands`` 是数字/标签行之余各行的**渐进拼接**（跳过空行与纯页码行），
    使跨行标题（如 ``L^p`` / ``spaces`` 被拆成两行）也能拼出完整标题命中。
    """
    openers = []
    files = sorted(glob.glob(os.path.join(glob.escape(pages_dir), "page_*.json")))
    for fp in files:
        m = re.search(r"(\d+)", os.path.basename(fp))
        if not m:
            continue
        page = int(m.group(1))
        try:
            with open(fp, encoding="utf-8-sig") as fh:
                data = json.load(fh)
        except Exception:
            continue
        lines = [_line_text(x) for x in data.get("text", [])]
        if not lines:
            continue
        head = [l.strip() for l in lines[:4]]
        label_norm = None
        title_src = None
        om = OPENER_RE.match(head[0]) if head else None
        if om:
            label_norm = parse_number(om.group(3))
            title_src = head[1:]
        else:
            # 形态 (b)：顶部三行内独占一行的章号数字。
            bar = next(((i, BARE_NUM_RE.match(t))
                        for i, t in enumerate(head[:3]) if BARE_NUM_RE.match(t)),
                       None)
            if bar is None:
                continue
            label_norm = int(bar[1].group(1))
            title_src = [t for j, t in enumerate(head)
                         if j != bar[0] and t and not NUM_LINE_RE.match(t)]
            # 标题行必须真有内容（≥4 字母），否则表格页/数字页会被误认开页。
            if not any(len(re.sub(r"[^A-Za-z]", "", t)) >= 4 for t in title_src):
                continue
        raw_cands, acc = [], ""
        for t in title_src:
            if not t or NUM_LINE_RE.match(t):
                continue
            acc = (acc + " " + t).strip() if acc else t
            raw_cands.append(acc)
        if not raw_cands:
            continue
        openers.append({
            "page": page,
            "label_norm": label_norm,
            "title_cands": [clean_title_for_sim(c) for c in raw_cands],
        })
    return openers


# ── matching ─────────────────────────────────────────────────────────────────
TITLE_THRESHOLD = 0.75


def _in_window(page, claimed_start, claimed_end, max_dev):
    if claimed_start is None:
        return True
    hi = claimed_end if claimed_end is not None else claimed_start + 60
    return (claimed_start - max_dev) <= page <= (hi + max_dev)


# ── Mode B 命中判据：附录带前缀章头 ──────────────────────────────────────────
# 形态证据（Evans《PDE》2ed 实测 2026-09-30）：书后有一页 "APPENDICES" 把五个附录
# 标题逐行列出（``A. Notation`` / ``B. Inequalities`` / ``C. Calculus`` …），随后同页
# 即印真章头 ``APPENDIX A: NOTATION``（带前缀）。Mode B 只比裸标题：列表行带序标前缀
# （"BINEQUALITIES"）、真章头也带前缀（"APPENDIXANOTATION"），两者都命不中本章，
# 于是附录起点全靠别处的偶然命中 → 起点不递增、end<start → 整本 SUSPECT，只能人工补页码。
# 判据（机械、跨书通用）：附录章比对时**额外**试「剥掉 APPENDIX/附录 + 序标」的形式
# （kind="head"），让真章头成为起点证据；数字章不给该形式（不得靠剥前缀蹭附录章头）。
# 🔴 曾另加「同页 ≥2 章裸标题命中 → 整页作废」的目录/分隔页闸，实测**已删除**：它对
# Evans 毫无贡献（只留 head 判据即得 A706/B714/C719/D728/E738，与人工核验值逐页相同），
# 却会毁掉中文书的真开页——``norm_title`` 抹掉 CJK 后章名只剩零散拉丁词
# （微分遍历论实测：ch5「Pesin集及其结构」→ "PESIN"、ch1→"LYAPUNOV"），正文续行
# 「等式，Pesin等式」「Lyapunov指数通过切映射的…」与它们精确相等，同页即凑出「两章
# 命中」，把 ch4 印在 p86 的真开页整页作废、起点挤到 p87（整章首页被切给上一章）。
# 该书闸在 a-first-course-in-abstract-algebra 上把 4 个 SUSPECT 归零（确有收益），但
# SUSPECT 是 fail-closed 信号（拒绝落账、要人工判断），噪声看得见；而假阳的代价是**静默**
# 把对的页码改成错的——用后者换前者不值。目录页形态已有 `_b_shape_ok` 的 "Contents"
# 首行判据覆盖（Apostol IANT 实测），无需靠「多章同页」这种弱信号猜。
APPENDIX_HEAD_RE = re.compile(
    r"(?i)^\s*(?:appendices|appendix|附录)\s*[.:、]?\s*"
    r"(?:([A-Za-z]{1,2}\b|\d{1,2}\b|[IVXLCD]+\b)\s*[.:、\-]?\s*)?(.*)$")


def _is_appendix_record(c):
    return bool(c.get("appendix")) or c.get("kind") in (2, 3) \
        or not str(c.get("ch")).isdigit()


def appendix_head_norm(raw):
    """附录章头（"APPENDIX C: CALCULUS" / "附录C 记号"）→ 剥前缀后的归一裸标题；
    非该形态或剥完没有实质标题则返回 None。"""
    m = APPENDIX_HEAD_RE.match(raw or "")
    if not m:
        return None
    rest = (m.group(2) or "").strip()
    if len(re.sub(r"[^A-Za-z\u4e00-\u9fff]", "", rest)) < 3:
        return None
    return norm_title(rest) or None   # 中文题名 norm_title 归一为空 → 不适用本形态


def _b_shape_ok(tl):
    """Mode B 候选行的形态闸：近顶部、非目录页、非「1.1 …」小节头。"""
    if tl["line_idx"] > 6:
        return False
    # Skip table-of-contents pages: a title listed on a "Contents" page
    # is a TOC entry, not a chapter start.
    if re.match(r"^(table of )?contents?$", tl.get("page_first") or "", re.I):
        return False
    # avoid matching a section heading like "1.1 Complexes ..."
    if re.match(r"^\d+(\.\d+)*\s", tl.get("raw") or ""):
        return False
    return True


def _b_score(tl, target, is_appendix=False):
    """Mode B 裸标题命中分：形态不合或未过阈（0.9）返回 None，否则返回分数。

    ``is_appendix`` 为真时额外比对「剥掉 APPENDIX/附录 + 序标」的章头形式
    （:func:`appendix_head_norm`），让 ``APPENDIX C: CALCULUS`` 这类真章头成为起点证据。
    """
    if not _b_shape_ok(tl):
        return None
    best = 0.0
    # Best over the single line AND its progressive concat candidates —
    # a large-font opener title split across lines matches the full
    # title only after concatenation (see scan_headings).
    for cn in (tl.get("norms") or [tl.get("norm")]):
        if not cn:
            continue
        sim = title_similarity(cn, target)
        if sim > best:
            best = sim
    if is_appendix:
        head = appendix_head_norm(tl.get("raw") or "")
        if head:
            best = max(best, title_similarity(head, target))
    if best < 0.9:
        return None
    return round(best, 3)


def detect_starts(chapters, headings, title_lines, max_dev=35, openers=None,
                  cn_head_start=None, candidates=None):
    """Return {ch: (pdf_page, confidence)} for confidently detected chapters.

    Mode A0 — **章首开页**（最高置信）：页面首行是独占的 ``Chapter [N]``、其后紧跟
    标题行。开页全书唯一，且章号（若 OCR 得到）必须与本章号一致，因此不会像
    页眉那样被别章的短标题蹭中。命中即定，不再走后续模式。

    Mode A — "Chapter N" 页眉，其捕获标题与本章 ``name_en``/``name`` 相似。TOC
    条目、正文提及（"Chapter N discusses ..."）与窗口外的页均被排除。

    Mode B（回退）— 对 A0/A 都定不了的章，在窗口内找裸标题作为近顶部行。附录章额外
    认「APPENDIX X: 标题」这类带前缀章头（:func:`appendix_head_norm`，Evans《PDE》
    书后 "APPENDICES" 列表页实测：列表行与真章头都带前缀，只比裸标题则五章全无证据）。

    🔴 `candidates`（可选，调用方传入空 dict）会被填成 ``{ch: [(page, score, mode), ...]}``
    ——本章**全部**过阈候选，不只是当选者。章序单调修复（:func:`repair_monotonic_starts`）
    靠它在「目录页命中压过真开页」时改次优候选，而不是把自相矛盾的页码交给下游
    （Apostol IANT 实测：ch1/ch2 双双锚到 p7 目录页，起点非递增 → SUSPECT）。
    """
    detected = {}
    for c in chapters:
        ch = str(c.get("ch"))
        ch_int = int(ch) if ch.isdigit() else None
        target = norm_title(c.get("name_en") or c.get("name") or "")
        claimed_start = c.get("start")
        claimed_end = c.get("end")
        pool = []
        # ---- Mode A0：章首开页（最强证据，命中即定）----
        best_op = None
        for op in (openers or []):
            if (ch_int is not None and op["label_norm"] is not None
                    and op["label_norm"] != ch_int):
                continue
            # 🔴 A0 也须受申报窗口约束：TOC 续页首行恰为 "Chapter N."（如
            # The Rising Sea p5 'Chapter 11.'/'Dimension'）与真开页同形同分，
            # 窗口外开页会凭「先见之明」压过申报的近因，把起点误锚到 TOC 页。
            if not _in_window(op["page"], claimed_start, claimed_end, max_dev):
                continue
            best_o = -1.0
            for cand in op["title_cands"]:
                s = title_similarity(cand, target) if (cand and target) else 0.0
                if cand and target:
                    a, b = cand, target
                    if (b.startswith(a) or a.startswith(b)) and min(len(a), len(b)) >= 0.3 * max(len(a), len(b)):
                        s = max(s, 0.95)
                if s > best_o:
                    best_o = s
            if best_o < TITLE_THRESHOLD:
                continue
            pool.append((op["page"], round(best_o, 3), "A0"))
            if best_op is None or best_o > best_op[1] + 1e-9:
                best_op = (op["page"], best_o)
        if best_op is not None:
            detected[ch] = (best_op[0], round(best_op[1], 3))
            if candidates is not None:
                candidates[ch] = pool
            continue
        # ---- Mode A ----
        best = None
        best_score = -1.0
        for h in headings:
            if h["toc"] or h["body_mention"]:
                continue
            if not _in_window(h["page"], claimed_start, claimed_end, max_dev):
                continue
            # Use the BEST of the cumulative title candidates (shortest prefix ⇒
            # weakest match, longest ⇒ strongest but most contaminated). This
            # recovers chapters whose first OCR line is a short fragment while
            # rejecting headings whose longer candidates are OCR garbage.
            best_tsim = -1.0
            for cand in h["title_cands"]:
                tsim = title_similarity(cand, target) if (cand and target) else 0.0
                # Mode-A prefix/superstring bonus: OCR often splits a title
                # across lines, so the captured title is a *prefix* of the true
                # title. Safe here because the window and body-mention filters
                # already excluded distant/false matches; it only recovers
                # genuinely truncated real headings.
                if cand and target:
                    a, b = cand, target
                    # 🔴 仅当二者是**前缀**关系才给 0.95 保底（OCR 把标题截断，或
                    # 标题被下一行续接）。单纯「互为子串」判定会让别章的短标题蹭中：
                    # 实测 ch3 的 "MEASURES" 是 ch11 "PRODUCT MEASURES" 的子串，
                    # 通用子串判定给 0.95，把 ch11 起点误判到 ch3 的开页。
                    if (b.startswith(a) or a.startswith(b)) and min(len(a), len(b)) >= 0.3 * max(len(a), len(b)):
                        tsim = max(tsim, 0.95)
                if tsim > best_tsim:
                    best_tsim = tsim
            if best_tsim < TITLE_THRESHOLD:
                continue
            # 🔴 用 best_tsim，不是 tsim：tsim 是循环末值（最长、被正文污染的
            # 累积候选），拿它计分会让「章末页眉」（单一干净候选）系统性压过
            # 真正的开页（标题后还跟着几行正文）。
            score = best_tsim
            if h["same_line_title"]:
                score -= 0.1
            if ch_int is not None and h["label_norm"] is not None and h["label_norm"] == ch_int:
                score = min(1.0, score + 0.05)
            if h["near_top"]:
                score += 0.02
            pool.append((h["page"], round(score, 3), "A"))
            if score > best_score:
                best = h
                best_score = score
        chosen = None
        if best is not None:
            chosen = (best["page"], round(best_score, 3))
        # ---- Mode B fallback (bare title) ----
        # 🔴 B 池**总是**参与收集（即便 A 已命中）：目录页被 Mode A 蹭中时，
        # 真开页往往只出现在 B 池里（Apostol IANT p25/p36）。当选仍守 A0>A>B
        # 的优先级，池只供章序修复取次优候选，历史行为逐字节不变。
        if not target:
            # 中文题名经 norm_title 归一后为空 → B 不可能命中；若此处直接
            # continue，Mode C 兜底会被跳过，全书静默 KEPT_MANUAL 保留印刷页
            # 码当 PDF 页用（2026-09-26 解析几何 3ed 实测）。目标为空时 B 必败，
            # 提前走 C 与「A0/A/B 均失败」语义等价。
            if candidates is not None:
                candidates[ch] = list(pool)
            if chosen is None and cn_head_start and ch_int is not None and ch_int in cn_head_start:
                chosen = (cn_head_start[ch_int], 0.6)
            if chosen is not None:
                detected[ch] = chosen
            continue
        pool_b = []
        best_b = None
        best_b_score = -1.0
        for tl in title_lines:
            if not _in_window(tl["page"], claimed_start, claimed_end, max_dev):
                continue
            score = _b_score(tl, target, _is_appendix_record(c))
            if score is None:
                continue
            # Running-head penalty: a title immediately followed by a standalone
            # page number (e.g. "APPENDIX A: NOTATION" / "615") is the repeated
            # page header, not the genuine chapter heading. The real heading is
            # followed by the chapter's own first section / prose.
            if NUM_LINE_RE.match(tl["next_raw"] or ""):
                score -= 0.5
            pool_b.append((tl["page"], round(min(1.0, score), 3), "B"))
            better = False
            if score > best_b_score + 1e-9:
                better = True
            elif abs(score - best_b_score) <= 1e-9 and best_b is not None and tl["page"] < best_b["page"]:
                better = True
            if better:
                best_b = tl
                best_b_score = score
        if chosen is None and best_b is not None:
            chosen = (best_b["page"], round(min(1.0, best_b_score), 3))
        # ---- Mode C：中文页眉「第N章」真值序列（不依赖申报窗口）----
        # 中文教材页码漂移可达数十页（TOC 印刷页号 ≠ PDF 页序），窗口内检测必然
        # 失败并静默保留错值（KEPT_MANUAL）。页眉序列是独立于申报值的真值锚点。
        if chosen is None and cn_head_start and ch_int is not None and ch_int in cn_head_start:
            chosen = (cn_head_start[ch_int], 0.6)
        if candidates is not None:
            candidates[ch] = list(pool) + pool_b
        if chosen is not None:
            detected[ch] = chosen
    return detected


def repair_monotonic_starts(starts, candidates, order):
    """章序单调修复：起点必须随章序严格递增。

    目录页的 ``Chapter N`` 条目与真开页同形（甚至标题完全一致 = 满分），Mode A
    因此可能把某章锚到全书靠前的目录页上，产出自相矛盾的页码（Apostol IANT：
    ch1、ch2 双双检到 p7）。这里按章序走一遍，起点不递增的章改取**本章候选池里
    上一页 > 前章起点的最优候选**（分高优先，同分取更早页 = 与 Mode A/B 同口径）；
    池中无候选能满足则保留原值，交由自检标 SUSPECT 逼 agent 人工介入——
    🔴 绝不为了「看起来单调」而伪造页码。

    返回 ``(starts, repairs)``，``repairs`` 为 ``{ch: (old, new, mode)}`` 供报告审阅。
    """
    repairs = {}
    starts = dict(starts)
    prev = None
    for ch in order:
        s = starts.get(ch)
        if s is None:
            continue
        if prev is not None and s <= prev:
            alts = [(p, sc, md) for (p, sc, md) in (candidates.get(ch) or [])
                    if p > prev]
            if alts:
                best = max(alts, key=lambda t: (t[1], -t[0]))
                repairs[ch] = (s, best[0], best[2])
                s = starts[ch] = best[0]
        prev = s
    return starts, repairs


# ── 中文页眉真值序列（Mode C）─────────────────────────────────────────────
CN_CHAP_RE = re.compile(r"第\s*([0-9]{1,2}|[一二三四五六七八九十]+)\s*章")
CN_NUM = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8,
          "九": 9, "十": 10, "十一": 11, "十二": 12, "十三": 13, "十四": 14,
          "十五": 15, "十六": 16, "十七": 17, "十八": 18, "十九": 19, "二十": 20}


def scan_cn_heads(pages_dir):
    """扫全书页眉「第N章」→ ``{page: 章号}``（每页取命中次数最多的章号）。

    🔴 Mode A0/A/B 都在 agent 申报的 ``start ± max_dev`` 窗口内搜索，中文书
    常见「TOC 印刷页号与 PDF 页序累积漂移」（实测《数学分析教程》3ed 上册
    偏差 12→82 页递增），超出窗口即检测失败、静默 ``KEPT_MANUAL`` 保留错值。
    页眉序列不看申报值，可纠正任意大的偏差，故作为最后的兜底真值。
    """
    out = {}
    for fp in sorted(glob.glob(os.path.join(glob.escape(pages_dir), "page_*.json"))):
        m = re.search(r"page_(\d+)\.json", os.path.basename(fp))
        if not m:
            continue
        try:
            with open(fp, encoding="utf-8") as f:
                j = json.load(f)
        except Exception:
            continue
        cnt = {}
        for x in (j.get("text") or []):
            s = x if isinstance(x, str) else (x.get("text") or "")
            for mm in CN_CHAP_RE.finditer(str(s)):
                # 只认「页眉/标题行」形态：第N章前只允许页码/空格/§ 前缀。
                # 句中交叉引用（"…根据第一章的命题…"）行中命中会以 1 票
                # 挤掉真页眉（奇偶页眉交替时把真连续段拦腰打断，ch2 起点
                # 71→73 实测），一律剔除。
                pre = str(s)[:mm.start()]
                if not re.fullmatch(r"[\d\s§]*", pre):
                    # 🔴 OCR 噪声前缀（茆书 ch3 p148 实测 2026-09-29）：页眉块被
                    # 带出前置竖线 `|第三章 …`，旧判据一票否决 → 该页零票、页眉
                    # 连续段拦腰断裂、章起点错校（147→150，章扉页整段划出章外）。
                    # pre 含任何字母/数字/CJK（str.isalnum 对 CJK 亦真）= 真交叉
                    # 引用散文，照剔；只含标点/符号/空白装饰（| ! · 等）时仍认。
                    if any(ch.isalnum() for ch in pre):
                        continue
                t = mm.group(1)
                n = int(t) if t.isdigit() else CN_NUM.get(t)
                if n:
                    cnt[n] = cnt.get(n, 0) + 1
        if cnt:
            out[int(m.group(1))] = max(cnt.items(), key=lambda kv: kv[1])[0]
    return out


def cn_head_starts(heads, min_run=3):
    """页眉序列 → ``{章号: 起点页}``：取该章号**首个长度 ≥ min_run 的连续段**起点。

    目录页会一次性命中全部章号，但不构成连续段，由此自动排除。
    """
    runs = []
    for p in sorted(heads):
        c = heads[p]
        if runs and runs[-1][0] == c and p - runs[-1][2] <= 2:
            runs[-1][2] = p
            runs[-1][3] += 1
        else:
            runs.append([c, p, p, 1])
    out = {}
    for c, s, e, n in runs:
        if n >= min_run and c not in out:
            out[c] = s
    return out


def _ch_sort_key(k):
    """Natural sort: numbered chapters first (by int), then non-numeric keys
    such as appendices ('A', 'E') in lexical order."""
    if k.isdigit():
        return (0, int(k), "")
    return (1, 0, k)


# ═══════════════════════════════════════════════════════════════════════════
# 生成逻辑（build）
# ═══════════════════════════════════════════════════════════════════════════
def _agent_end(recs, ch):
    for c in recs:
        if str(c.get("ch")) == str(ch):
            return c.get("end")
    return None


def _set_range(rec, s, e):
    """在保留原 on-disk 形态的前提下写回 start/end（兼容 start/end 与
    start_page/end_page 两种字段命名）。"""
    sk = "start_page" if "start_page" in rec else "start"
    ek = "end_page" if "end_page" in rec else "end"
    rec[sk] = s
    rec[ek] = e


def _max_page(pages_dir):
    files = sorted(glob.glob(os.path.join(glob.escape(pages_dir), "page_*.json")))
    if not files:
        return 0
    m = re.search(r"(\d+)", os.path.basename(files[-1]))
    return int(m.group(1)) if m else 0


def build_report(recs, starts, ends, statuses, detected, max_page, repairs=None):
    """生成 agent 判断用的起飞前报告（Markdown 表格）。"""
    repairs = repairs or {}
    lines = []
    lines.append("# chapter_map 生成报告（build_chapter_map）")
    lines.append("")
    lines.append("> agent 判断环节：确认 CORRECTED 值；UNDTECTED 章须手动补 start/end "
                 "后重跑 `build_chapter_map.py`。全章 start/end 非 null 方可进入 "
                 "figure_detection。")
    lines.append("")
    lines.append("| ch | name | in_start | detected | in_end | inferred_end | status |")
    lines.append("|----|------|----------|----------|--------|--------------|--------|")
    n_corrected = n_undetected = n_suspect = 0
    for c in sorted(recs, key=lambda r: _ch_sort_key(str(r.get("ch")))):
        ch = str(c.get("ch"))
        name = c.get("name_en") or c.get("name") or ""
        inp_s = c.get("start")
        inp_e = c.get("end")
        det = detected.get(ch)
        st = statuses.get(ch, "OK")
        if st == "CORRECTED":
            n_corrected += 1
        elif st == "UNDTECTED":
            n_undetected += 1
        elif st == "SUSPECT":
            n_suspect += 1
        lines.append("| %s | %s | %s | %s | %s | %s | %s |" % (
            ch, name,
            "" if inp_s is None else inp_s,
            "" if det is None else det[0],
            "" if inp_e is None else inp_e,
            "" if ends.get(ch) is None else ends.get(ch),
            st,
        ))
    lines.append("")
    n_repaired = len(repairs)
    if n_repaired:
        lines.append("- 章序修复 REPAIRED: %d 章（原命中与「起点随章序递增」矛盾，"
                     "多为目录页的 ``Chapter N`` 条目压过真开页；已在本章候选池内改取"
                     "前一章起点之后的最优候选，**逐章核对新页是否确为该章开页**）："
                     % n_repaired)
        for ch in sorted(repairs, key=_ch_sort_key):
            old, new, mode = repairs[ch]
            lines.append("  - ch%s: %s → %s（模式 %s）" % (ch, old, new, mode))
        lines.append("")
    lines.append("- 全书末页（max page）: %d" % max_page)
    lines.append("- 自动校正 CORRECTED: %d 章" % n_corrected)
    lines.append("- 未检出 UNDTECTED: %d 章（须 agent 手动补）" % n_undetected)
    lines.append("- 自检可疑 SUSPECT: %d 章（起点非单调递增 或 end < start）" % n_suspect)
    lines.append("")
    if n_undetected:
        lines.append("⚠️ 有 %d 章检测器未能从 OCR 定位起点（UNDTECTED），其 start/end "
                     "暂留空或保留 agent 原值。请在 chapter_map.json 中手动补正后重跑本工具。"
                     % n_undetected)
    if n_suspect:
        lines.append("⚠️ 有 %d 章起点自检不通过（SUSPECT）：章序上起点非严格递增，或 "
                     "end < start。多为某章起点被错检到别章/章末页，须人工核对后补正重跑。"
                     % n_suspect)
    if not n_undetected and not n_suspect:
        lines.append("✅ 全章起点已由 OCR 检出，页码已据证据自动填正。")
    return "\n".join(lines)


def scan_evidence(ex, quiet=False):
    """扫全书 OCR 一次 → 检测链要用的证据包（headings/title_lines/openers/中文页眉）。

    单独成函数是为了让跨书回归普查只付一次全量扫描的代价、同一份证据跑新旧两判据
    （见 :func:`compute_ranges`）。
    """
    headings, title_lines = scan_headings(ex)
    openers = scan_openers(ex)
    # 🔴 Mode C 兜底：中文页眉「第N章」真值序列（不受申报窗口 max_dev 限制）。
    # 仅在 Mode A0/A/B 均失败时启用，避免抢掉高置信的英文开页/页眉命中。
    cn_heads = scan_cn_heads(ex)
    cn_start = cn_head_starts(cn_heads) if cn_heads else {}
    if cn_start and not quiet:
        print("[build_chapter_map] 检出中文页眉序列（第N章）：%d 页命中，%d 章定位"
              % (len(cn_heads), len(cn_start)))
    return {"headings": headings, "title_lines": title_lines, "openers": openers,
            "cn_start": cn_start, "max_page": _max_page(ex)}


def compute_ranges(ex, recs, max_dev=35, quiet=False, evidence=None):
    """跑完整检测链 → ``(starts, ends, statuses, detected, repairs, max_page)``。

    main()（写盘）与跨书回归 census（只比对页码）共用同一份判据——🔴 判据不得两处各写
    一遍，否则回归普查验的就不是生产链。``statuses`` 取值见 build_report。
    """
    ev = evidence or scan_evidence(ex, quiet=quiet)
    headings, title_lines = ev["headings"], ev["title_lines"]
    openers, cn_start, max_page = ev["openers"], ev["cn_start"], ev["max_page"]
    cand_pool = {}
    detected = detect_starts(recs, headings, title_lines,
                             max_dev=max_dev, openers=openers,
                             cn_head_start=cn_start, candidates=cand_pool)

    # ── start：检测值优先；未检出则保留 agent 值，仍无则留空 ──
    starts, statuses = {}, {}
    for c in recs:
        ch = str(c.get("ch"))
        inp_s = c.get("start")
        det = detected.get(ch)
        if det is not None:
            starts[ch] = det[0]
            statuses[ch] = "CORRECTED" if (inp_s is not None and inp_s != det[0]) else "OK"
        elif inp_s is not None:
            starts[ch] = inp_s
            statuses[ch] = "KEPT_MANUAL"   # 未检出但 agent 已填，交由人审
        else:
            starts[ch] = None
            statuses[ch] = "UNDTECTED"

    # 🔴 章序单调修复（在推断 end 之前）：目录页条目压过真开页时改用章序约束内的
    # 次优候选，否则一页命中会级联污染前后章区间（报告与退出码仍会拦 SUSPECT）。
    order = sorted([ch for ch in starts if starts[ch] is not None],
                   key=_ch_sort_key)
    starts, repairs = repair_monotonic_starts(starts, cand_pool, order)
    for ch, (old, new, mode) in repairs.items():
        statuses[ch] = "REPAIRED"
        detected[ch] = (new, next(sc for p, sc, m in cand_pool[ch]
                                  if p == new and m == mode))

    # ── end：推断（下一章起点-1；末章保留 agent 值或全书末页）──
    # 🔴 按**章序**（而非起点数值）推断，避免某一章起点检错就级联污染前后章区间
    ends = {}
    for i, ch in enumerate(order):
        nxt = order[i + 1] if i + 1 < len(order) else None
        if nxt is not None:
            ends[ch] = starts[nxt] - 1
        else:
            ends[ch] = _agent_end(recs, ch) if _agent_end(recs, ch) is not None else max_page
    # UNDTECTED（start 为空）章：end 保留 agent 原值（或空）
    for c in recs:
        ch = str(c.get("ch"))
        if starts.get(ch) is None:
            ends[ch] = c.get("end")

    # ── 一致性自检（防「检出即 OK」的假绿）──────────────────────────────────
    # 章序上起点必须严格递增，且 end >= start。违反即标 SUSPECT，报告与退出码
    # 都会拦下，逼 agent 人工介入，而不是让一份自相矛盾的页码悄悄流向下游。
    prev = None
    for ch in order:
        s = starts[ch]
        if prev is not None and s <= prev:
            statuses[ch] = "SUSPECT"
        if ends.get(ch) is not None and ends[ch] < s:
            statuses[ch] = "SUSPECT"
        prev = s
    return starts, ends, statuses, detected, repairs, max_page


def main():
    ap = argparse.ArgumentParser(
        description="一步从 OCR 生成正确的 chapter_map.json 页码 + 起飞前报告")
    ap.add_argument("extract_dir", help="book _extract dir (holds chapter_map.json + page_*.json)")
    ap.add_argument("--no-write", action="store_true",
                    help="只打印报告、不写盘（dry-run 预览）")
    ap.add_argument("--max-deviation", type=int, default=35,
                    help="检测窗口容差（默认 35 页）")
    ap.add_argument("--verbose", action="store_true", help="打印检测器候选池")
    args = ap.parse_args()

    ex = args.extract_dir
    cmap_path = os.path.join(ex, "chapter_map.json")
    if not os.path.exists(cmap_path):
        sys.exit("chapter_map.json not found: %s" % cmap_path)
    recs = load_chapter_records(cmap_path)
    if not recs:
        sys.exit("chapter_map.json has no chapter records")

    starts, ends, statuses, detected, repairs, max_page = compute_ranges(
        ex, recs, max_dev=args.max_deviation)

    # ── 报告 ──
    report = build_report(recs, starts, ends, statuses, detected, max_page,
                          repairs=repairs)
    print(report)

    n_undetected = sum(1 for s in statuses.values() if s == "UNDTECTED")
    n_suspect = sum(1 for s in statuses.values() if s == "SUSPECT")

    if args.no_write:
        print("\n[--no-write] 未写盘；预览如上。")
        sys.exit(1 if (n_undetected or n_suspect) else 0)

    # ── 写回：保留原 on-disk 形态与附加字段，仅改 start/end ──
    raw = load_chapter_map_raw(cmap_path)
    corrected = {str(c.get("ch")): (starts.get(str(c.get("ch"))),
                                    ends.get(str(c.get("ch")))) for c in recs}
    if isinstance(raw, dict) and isinstance(raw.get("chapters"), list):
        for c in raw["chapters"]:
            ch = str(c.get("ch", c.get("num", c.get("chapter"))))
            if ch in corrected:
                _set_range(c, *corrected[ch])
    elif isinstance(raw, dict):
        for k, v in raw.items():
            if isinstance(v, dict) and k in corrected:
                _set_range(v, *corrected[k])
    else:
        sys.exit("chapter_map.json 形态无法识别，未写盘")

    with open(cmap_path, "w", encoding="utf-8") as f:
        json.dump(raw, f, ensure_ascii=False, indent=2)
    report_path = os.path.join(ex, "chapter_map.build_report.md")
    with open(report_path, "w", encoding="utf-8") as f:
        f.write(report)
    print("\nchapter_map.json 已写回（%d 章）；起飞前报告 -> %s"
          % (len(recs), report_path))
    if n_undetected:
        print("⚠️ %d 章 UNDTECTED：请在 chapter_map.json 手工补 start/end 后重跑本工具。"
              % n_undetected)
    if n_suspect:
        print("⚠️ %d 章 SUSPECT：起点自检不通过（非单调递增 / end<start），请人工核对后"
              "补正重跑本工具。" % n_suspect)
    sys.exit(1 if (n_undetected or n_suspect) else 0)


if __name__ == "__main__":
    main()
