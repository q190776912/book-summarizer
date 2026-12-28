"""
report.py — print_result + summary formatting for verify_one results.

This module formats and prints the verification result dict produced by
verify_one. It lazily imports the private helpers `_lookup_item_detail` and
`_load_page_context` from verify.script.verify_chapter (only at call time) so that
there is NO circular import at module-load time.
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

import os, sys

from lib import verify_detail as _vd


# P 层聚合阈值（与 verify/verbose_gates/script/verbose_gates.py 中的 VERBOSE_PARA_GATE / VERBOSE_PROOF_GATE 一致）
from verbose_gates import VERBOSE_PARA_GATE, VERBOSE_PROOF_GATE

def print_result(r):
    """Print verification result for one chapter.

    D-LAYER prints FIRST: an entire missing section is the most fundamental
    defect and must be seen before item-level (A/B/C) noise.

    If r['items'] is available, TRULY MISSING items are printed with their
    label, page, and text snippet for immediate triage.
    """
    # Lazy import to avoid a circular import at module load time
    # (verify_chapter imports print_result from this module).
    from verify.script.verify_chapter import _lookup_item_detail, _load_page_context

    problems = 0
    ch = r['ch']; md = r['md']
    # 非阻断明细的机器可读旁路（判据见 lib/verify_detail.py）：先落盘，
    # 于是下面任何「从略」都能点名到全量清单，日志短而审计不缺。
    _det = _vd.dump(r)
    _det_abs = (os.path.normpath(os.path.join(r.get('extract_dir', ''), _det))
                if _det else None)

    # D-LAYER FIRST: section continuity + tail-section-missing (independent of extract_items)
    d = r['d_layer']
    if d.get('continuity_sections'):
        problems += 1
        print(f"D-LAYER CONTINUITY GAP ({len(d['continuity_sections'])}): the .md section sequence "
              f"has a HOLE — source has these sections (header + labeled item) but the .md jumps "
              f"over them (md has a smaller AND a larger §, yet this one is absent) — MUST be added:")
        for s in d['continuity_sections']:
            print(f"  ! Ch{ch} §{ch}.{s}")
    if d.get('missing_sections'):
        problems += 1
        print(f"D-LAYER MISSING TAIL SECTION ({len(d['missing_sections'])}): book has these sections "
              f"(header + labeled item in raw JSON) beyond the .md's last written § — MUST be added:")
        for s in d['missing_sections']:
            print(f"  ! Ch{ch} §{ch}.{s}")

    # Per-level breakdown — only when the generalized nested check emitted a
    # `levels` map. This is SUPPLEMENTARY detail: the
    # FAIL gate above is driven entirely by the merged continuity/missing lists,
    # so we do NOT re-increment `problems` here (that would double-count). Renders
    # Level 1 (章) / Level 2 (节) / Level 3 (小节) / Level 4 (子小节) blocks.
    levels = d.get('levels')
    if levels:
        for L in sorted(levels.keys()):
            blk = levels[L] or {}
            cont = blk.get('continuity') or []
            miss = blk.get('missing') or []
            if cont:
                print(f"D-LAYER LEVEL {L} CONTINUITY GAP ({len(cont)}): section sequence has a HOLE "
                      f"at hierarchy level {L} — MUST be added:")
                for s in cont:
                    print(f"  ! Ch{ch} §{ch}.{s}")
            if miss:
                print(f"D-LAYER LEVEL {L} MISSING TAIL SECTION ({len(miss)}): beyond last written "
                      f"section at hierarchy level {L} — MUST be added:")
                for s in miss:
                    print(f"  ! Ch{ch} §{ch}.{s}")

    if r.get('ignored_hit'):
        print(f"\nIGNORED ({len(r['ignored_hit'])}): confirmed-noise keys suppressed via --ignore "
              f"(excluded from B-layer completeness comparison; C/D unaffected):")
        for k in r['ignored_hit']:
            print(f"  · {k}")

    if r['label_warns']:
        print("\nLabel consistency warnings (non-blocking, check --manual if needed):")
        for w in r['label_warns']:
            print(w)

    if r['truly_missing']:
        problems += 1
        print(f"\nTRULY MISSING ({len(r['truly_missing'])}): extracted items absent from the .md — MUST be added as entries:")
        for k in r['truly_missing']:
            items = r.get('items')
            if items:
                detail = _lookup_item_detail(k, items)
                if detail:
                    snippet = detail['text'][:100]
                    print(f"  - {k}  {detail['label']} p{detail['page']}: {snippet}")
                    # Show page context if available
                    ctx = _load_page_context(r.get('extract_dir', ''), r['ch'], k, items)
                    if ctx and ctx not in snippet:
                        print(f"    page context: {ctx}")
                else:
                    print(f"  - {k}")
            else:
                print(f"  - {k}")
    if r['mentioned_only']:
        print(f"\nMENTIONED-ONLY ({len(r['mentioned_only'])}): in .md as prose/cross-ref, not as own entry (review):")
        for k in r['mentioned_only']:
            print(f"  ~ {k}")
    if r['extra'] or r.get('extra_mention_domain') or r.get('extra_attested'):
        # 条目级 / 提及级分桶（判据与文案见 item_numbering_integrity.py 的
        # `extra_entry` / `extra_mention` 注释）：旧报告把两类混在一行且文案写着
        # "usually correctly-filtered cross-refs"，于是「契约漏登记的真条目」被
        # 当成良性交叉引用放过（Apostol IANT ch9 例1 实测）。
        _ee = r.get('extra_entry')
        _em = r.get('extra_mention')
        if _ee is None and _em is None:      # 老结果字典：沿用单行口径
            _ee, _em = [], r['extra']
        if _ee:
            print(f"\nEXTRA-ENTRY ({len(_ee)}): .md carries a standalone bold entry head "
                  f"but the contract registers no such item — check the print: real printed "
                  f"entry → register it (contract node / manual_overrides_ch{{N}}.json); "
                  f"unnumbered house-style head or a different key form in the contract → no action:")
            for k in _ee:
                print(f"  + {k}")
        if _em:
            print(f"\nEXTRA-MENTION ({len(_em)}): keys in .md prose/cross-refs only, not "
                  f"detected by extractor (usually correctly-filtered cross-refs):")
            for k in _em:
                print(f"  ~ {k}")
        _emd = r.get('extra_mention_domain')
        if _emd:
            print(f"\nEXTRA-MENTION · 领域归属豁免 ({len(_emd)}, 非阻断、不计数): 这些编号在 .md 里"
                  f"**每一处**出现都属别的层/别的章已负责的领域——公式标签 `\\tag{{}}`、图表号、"
                  f"括号公式回指（含 `(8.4.3a)` 字母后缀）、题集引用 `Exercises 2.8.7 and 2.8.8`、"
                  f"公式词回指 `方程 7.6.10`、书目标记 `文献[21] Theorem 3.3.3`、跨章条目回指"
                  f"（首分量既非本章号亦非该处章标题的章号）、契约在册小节（标题行 `### §2.3.3`，"
                  f"或散文回指 `See Miscellanea 4.9.1`——号在契约小节名册里且号前非条目词）、"
                  f"散文里 `§` 紧贴号前的小节回指（`我们会在 §11.3.11 中…`）、"
                  f"本书 config **未宣告该条目类型**的「标签+单号」键（`untyped`：契约无从开槽，"
                  f"救济 = 给该书补宣告该计数器组），或不可按号扫描的「标签+单号」键且**每一处**"
                  f"出现都被小节锚点限定（`xref`：`如 §1.3 的例 3 所证` / `一文 §9 的注 7` / "
                  f"`### §D 例 4：保守系`）；"
                  f"分属 Q 层 (formula_tag)、图像域、题集/书目域与**别章契约**辖域，不是本章条目域"
                  f"漏登记（判据 `item_numbering_integrity.domain_suppressed_mentions`；"
                  f"逐键域归属可用 `mention_domains_of` 复核）：")
            for k in _emd[:40]:
                print(f"  · {k}")
            if len(_emd) > 40:
                # 🔴 日志截断只许截**呈现**，不许截**账**：全量清单必须在盘上有
                # 一份机器可读副本，否则「非阻断」等于「不可复核」。
                _tail = (f"全量清单见 {_det_abs} 的 \"extra_mention_domain\" 桶"
                         if _det_abs else "全量清单未落盘（本结果无 extract_dir，写不了旁路）")
                print(f"  · …（其余 {len(_emd) - 40} 个从略；{_tail}）")
        _att = r.get('extra_attested')
        if _att:
            _ars = r.get('extra_attested_reasons') or {}
            print(f"\nEXTRA-MENTION · 印面确证豁免 ({len(_att)}, 非阻断、不计数): 已回源 PDF 逐页"
                  f"核对，形状虽与「正文提到而契约无记录」相同，印面确为**原书笔误/误指/引他文之号**"
                  f"（登记处 `<extract>/ignore_b_mention_{{章}}.json`，CLI "
                  f"`verify/item_numbering_integrity/script/attest_b_mention.py`；🔴 空理由不生效，"
                  f"真漏登记一律补登记/补写正文，禁止用本通道消音）：")
            for k in _att:
                print(f"  ✓ {k} — {_ars.get(str(k), '')}")
    if r['blocking']:
        problems += 1
        print(f"\nB-LAYER BLOCKING ({len(r['blocking'])}): extraction may have missed items — resolve before writing:")
        for w in r['blocking']:
            print(f"  ! {w.strip()}")
    if r['warnings']:
        print("\nExtraction warnings (non-blocking, re-scan clean):")
        for w in r['warnings']:
            print(f"  {w}")
    # b_tail_warnings are now in blocking (above), no separate section needed
    if r.get('b_gap_warnings'):
        print("\nB-LAYER NUMBERING GAP CHECK (non-blocking, verify against source):")
        for w in r['b_gap_warnings']:
            print(f"  ~ {w.strip()}")
    # E-LAYER: figure completeness (analog of B-layer) — only if figure extraction ran.
    # （fig_skipped = 本章在 figure_index.json 中没有图条目：属正常静默跳过，
    #   汇总行的 FgMiss='-' 已传达该状态，不再逐文件打印噪声行。）
    if not r.get('fig_skipped'):
        # Language-aware figure prefix: honor the book's own figure labels
        # (the `ordinal` Figure group's `name`) instead of a hardcoded 图.
        try:
            from lib.figure_io import load_fig_labels
            _fig_labels = load_fig_labels(r.get('extract_dir', ''))
            _fig_prefix = '图' if any('图' in l for l in _fig_labels) else (
                (_fig_labels[0] + ' ') if _fig_labels and _fig_labels[0] != '图' else 'Fig. ')
        except Exception:
            _fig_prefix = '图'
        if r['fig_missing']:
            problems += 1
            print(f"\nE-LAYER FIGURE COMPLETENESS MISSING ({len(r['fig_missing'])}): caption(s) referenced in "
                  f"chapter OCR but no matching crop in figure_index.json — re-run extract_figures.py on "
                  f"those pages or register in ignore_fig_ch{r['ch']}.json:")
            for k in r['fig_missing']:
                try:
                    print(f"  ! {_fig_prefix}{k}")
                except UnicodeEncodeError:
                    print(f"  ! fig-{k.encode('ascii', errors='replace').decode('ascii')}")
        if r['fig_extra']:
            print(f"\nE-LAYER FIGURE EXTRA ({len(r['fig_extra'])}): cropped label not found as a caption in OCR "
                  f"(possible mislabel / duplicate caption pairing, review; after confirming the crop is real "
                  f"register it in ignore_fig_ch{r['ch']}.json):")
            for k in r['fig_extra']:
                try:
                    print(f"  ~ {_fig_prefix}{k}")
                except UnicodeEncodeError:
                    print(f"  ~ fig-{k.encode('ascii', errors='replace').decode('ascii')}")
        if r['fig_invalid']:
            problems += 1
            print(f"\nE-LAYER FIGURE VALIDITY ERRORS ({len(r['fig_invalid'])}):")
            for l in r['fig_invalid']:
                print(l)
        if r['fig_invalid_warn']:
            print(f"\nE-LAYER FIGURE SUSPICIOUS ({len(r['fig_invalid_warn'])}):")
            for l in r['fig_invalid_warn']:
                print(l)
        if r.get('fig_misattributed'):
            problems += 1
            print(f"\nE-LAYER FIGURE MISATTRIBUTED ({len(r['fig_misattributed'])}): "
                  f"figure floats outside / inside the wrong item block (its caption "
                  f"references an item but it is not inside that item's block):")
            for l in r['fig_misattributed']:
                print(l)
        # --- figure embed coverage (detect-but-not-embedded false-green) ---
        if r.get('fig_zero_embed'):
            problems += 1
            print(f"\nE-LAYER FIGURE NOT EMBEDDED (BLOCKING): figure_index.json has "
                  f"figures for this chapter but the markdown embeds ZERO <img>. "
                  f"Either embed_figures.py was never run after (re-)detection/merge, "
                  f"or the note cites none of them. Re-run: python embed_figures.py "
                  f"<book_dir> --chapter {r['ch']}. Unembedded crops:")
            for n in r.get('fig_unembedded', []):
                try:
                    print(f"  ! {n}")
                except UnicodeEncodeError:
                    print(f"  ! {n.encode('ascii', errors='replace').decode('ascii')}")
        elif r.get('fig_unembedded'):
            print(f"\nE-LAYER FIGURE PARTIAL COVERAGE ({len(r['fig_unembedded'])}): "
                  f"detected figure(s) not embedded in the markdown (non-blocking — "
                  f"the note does not cite them; embed-when-referenced rule; "
                  f"确认有意省略者（如章末习题配图而习题不收录）登记到 "
                  f"ignore_fig_ch{r['ch']}.json（label 或裁剪文件名 + 理由）后豁免）:")
            for n in r['fig_unembedded']:
                print(f"  ~ {n}")

    # ===========================================================================
    # F-LAYER FORMAT: 统一格式校验总结。
    # 所有格式相关 finding 在单一 F-LAYER FORMAT 段内呈现；任一子项非空即阻断 FAIL。
    # ---- KaTeX（原 C 层）----
    if r['katex_errors']:
        problems += 1
        print(f"\nF-LAYER FORMAT · KaTeX ({len(r['katex_lines'])}):")
        for l in r['katex_lines']:
            try:
                print(f"  x {l}")
            except UnicodeEncodeError:
                print(f"  x {l.encode('ascii', errors='replace').decode('ascii')}")
    # ---- 超长显示公式行（tag 重叠风险，WARN 非阻断）----
    if r.get('long_formula_rows'):
        print(f"\nF-LAYER FORMAT · 长公式行 (WARN, non-blocking; {len(r['long_formula_rows'])}): "
              f"display rows so long that \\tag may overlap the formula — wrap per "
              f"writing-rules「超长显示公式折行」, or allow container scroll "
              f"(tools/scan_long_formulas.py 同阈值检测, tools/wrap_long_formulas.py 折行):")
        for l in r['long_formula_rows']:
            print(f"  ~ {l}")
    # ---- 引用块连续性（原 G 层）----
    if r.get('quote_gaps'):
        problems += 1
        print(f"\nF-LAYER FORMAT · Quote continuity ({len(r['quote_gaps'])}): a bare blank line "
              f"inside a `> **证明/例` block breaks it into separate boxes — "
              f"convert the blank to `> ` (empty-quote line) so the block stays contiguous:")
        for g in r['quote_gaps']:
            print(g)
    if r.get('nested_bq'):
        problems += 1
        print(f"\nF-LAYER FORMAT · Nested blockquote ({len(r['nested_bq'])}): `> > **证明/例` nested "
              f"blockquotes detected — use single `>` level (proof inside example must "
              f"use `> **证明**`, not `> > **证明**`):")
        for g in r['nested_bq']:
            print(g)
    ex_gaps, ex_warns = r.get('ex_proof_gaps', ([], []))
    if ex_gaps:
        problems += 1
        print(f"\nF-LAYER FORMAT · Example-proof gap ({len(ex_gaps)}): example and its proof are NOT "
              f"in the same contiguous blockquote — remove empty lines between them so "
              f"the entire example+proof uses the same `>` level:")
        for g in ex_gaps:
            print(g)
    if ex_warns:
        print(f"\nF-LAYER FORMAT · Example-proof warn ({len(ex_warns)}): blank `>` line between "
              f"example and proof (visual spacing OK, but can be removed):")
        for w in ex_warns:
            print(w)
    ex_no_bq = r.get('ex_no_bq', [])
    if ex_no_bq:
        problems += 1
        print(f"\nF-LAYER FORMAT · Example not in blockquote ({len(ex_no_bq)}): example blocks "
              f"must be wrapped in `>` blockquotes (writing-rules V-F) — add `> ` prefix:")
        for g in ex_no_bq:
            print(g)
    ex_scope = r.get('ex_bq_scope', [])
    if ex_scope:
        problems += 1
        print(f"\nF-LAYER FORMAT · Example block scope ({len(ex_scope)}): an "
              f"`> **Example/例 …**` blockquote swallowed prose that belongs AFTER the "
              f"printed end of the example — duplicated top-level prose (DUP), a following "
              f"section heading (SECTION), or a standalone numbered item head (ITEM). "
              f"Move those lines back to their own top-level section (keep every \\tag):")
        for g in ex_scope:
            print(g)
    # ---- 结构标签守卫（原 H 层）----
    h_bq = r.get('h_structural_bq', [])
    if h_bq:
        problems += 1
        print(f"\nF-LAYER FORMAT · Structural-in-blockquote ({len(h_bq)}): labels like "
              f"定义/定理/引理/推论/命题/断言/公理/Theorem/Definition/Lemma/Corollary/Proposition/Axiom "
              f"must be TOP-LEVEL (no `>` wrapper) — remove the `> ` prefix:")
        for g in h_bq:
            print(g)
    h_stmt = r.get('h_stmt_bq', [])
    if h_stmt:
        problems += 1
        print(f"\nF-LAYER FORMAT · Statement-in-blockquote ({len(h_stmt)}): a definition/theorem/lemma/"
              f"corollary/proposition's STATEMENT content (`（N）` / `**（N）**` / `$$` / `- （a）` "
              f"inside the item, before any `> **证明/例/注`) must be TOP-LEVEL — unwrap those "
              f"`>` lines. `>` is reserved for proof/example/note/footnote only:")
        for g in h_stmt:
            print(g)
    h_ul = r.get('h_ul_bq', [])
    if h_ul:
        problems += 1
        print(f"\nF-LAYER FORMAT · Unlabeled blockquote ({len(h_ul)}): a `>` blockquote must start "
              f"with a recognized label (证明/证/例/注/说明/脚注). Found plain text in `>` "
              f"without any label — remove the `>` prefix or add a label:")
        for g in h_ul:
            print(g)
    h_mbq = r.get('h_mbq', [])
    if h_mbq:
        problems += 1
        print(f"\nF-LAYER FORMAT · Missing blockquote ({len(h_mbq)}): labels like 证明/证/例/注/说明/注记 "
              f"must be wrapped in `>` — add `> ` prefix:")
        for g in h_mbq:
            print(g)
    # ---- 条目分隔符完整性（原 I 层）----
    i_sep = r.get('i_sep_gaps', [])
    if i_sep:
        problems += 1
        print(f"\nF-LAYER FORMAT · Missing separator ({len(i_sep)}): consecutive items without `---` "
              f"between them — insert `---` (blank line + --- + blank line) between each pair:")
        for g in i_sep:
            print(g)
    # ---- 条目 ↔ 描述性散文分隔符（I 层第二判据，语言无关）----
    iprose = r.get('i_prose_sep', [])
    if iprose:
        problems += 1
        print(f"\nF-LAYER FORMAT · Missing separator before prose ({len(iprose)}): a `> **例/证明**` "
              f"block ends and the next block is descriptive prose without `---` — insert "
              f"`---` (blank line + --- + blank line) between them:")
        for g in iprose:
            print(g)
    # ---- 条目内分隔符（原 J 层）----
    j_hd = r.get('j_header_dash', [])
    if j_hd:
        problems += 1
        print(f"\nF-LAYER FORMAT · Header-dash ({len(j_hd)}): a `---` sits INSIDE an item block "
              f"(between the header and its first `**(N)**` sub-point, OR between two "
              f"`**(i)**`/`**(i+1)**` sub-points) — remove that `---` so the item's parts "
              f"stay directly connected (matching `**引理3.3**` … `(1)` … `(2)` style, "
              f"no `---` between them):")
        for g in j_hd:
            print(g)
    # ---- 证明-列表间距（原 K 层）----
    k_list = r.get('k_proof_list', [])
    if k_list:
        problems += 1
        print(f"\nF-LAYER FORMAT · List-tail blank ({len(k_list)}): a new block "
              f"(blockquote / `$$` / top-level `**label**` / `<div`) directly follows a "
              f"list item without a blank line — the renderer lazy-continues it INTO the "
              f"item, shifting it right. Insert a blank line between:")
        for g in k_list:
            print(g)
    # ---- 分隔符空行（原 L 层）----
    l_sep = r.get('l_sep_blanks', [])
    if l_sep:
        problems += 1
        print(f"\nF-LAYER FORMAT · Separator blank-lines ({len(l_sep)}): every `---` separator "
              f"must have a blank line immediately before AND after it — "
              f"insert missing blank line(s):")
        for g in l_sep:
            print(g)
    # ---- 标题上方空行（L 层扩展）----
    # 🔴 规则15（format_verify.md:385）：标题下紧跟 `---` 永不合法。
    # 2026-11-12 全局审计前 F 层已 emit `heading_sep`，但 report.py 从未读取该键，
    # 结论里既不打印也不计入 problems —— 规则形同虚设。现按 SSOT:419 接线。
    h_sep = r.get('heading_sep', [])
    if h_sep:
        problems += 1
        print(f"\nF-LAYER FORMAT · Heading separator ({len(h_sep)}): a `---` sits "
              f"directly under a section heading (rule 15) — remove it:")
        for g in h_sep:
            print(g)
    h_blank = r.get('heading_blank_above', [])
    if h_blank:
        problems += 1
        print(f"\nF-LAYER FORMAT · Heading blank-above ({len(h_blank)}): a heading "
              f"directly follows a list item / paragraph — the renderer absorbs it "
              f"into that block and indents the whole section (not flush-left). "
              f"Insert one blank line above each flagged heading:")
        for g in h_blank:
            print(g)
    # ---- 数学块引用泄漏（原 M 层）----
    m_dm = r.get('m_dm_gt', [])
    if m_dm:
        problems += 1
        print(f"\nF-LAYER FORMAT · Displaymath-gt ({len(m_dm)}): `>` lines found inside "
              f"`$$...$$` display math blocks — strip the blockquote prefix from "
              f"these lines:")
        for g in m_dm:
            print(g)
    # ---- 引用块空行过多（原 N 层）----
    n_bq = r.get('n_bq_empty', [])
    if n_bq:
        problems += 1
        print(f"\nF-LAYER FORMAT · BQ-empty-lines ({len(n_bq)}): excessive consecutive empty "
              f"`>` lines inside blockquote (max 1 allowed between content) — "
              f"collapse extras to a single empty `>` line:")
        for g in n_bq:
            print(g)

    # O-LAYER: ordinal sub-item gap detection (non-blocking warning).
    # Detects gaps in parenthesized numbered sequences (1), (2), (3)...
    # within annotation/remark blocks. HEAD/INTERNAL gaps are likely omissions;
    # TAIL gaps (from OCR cross-ref) are review suggestions.
    o_gaps = r.get('o_subitem_gaps', [])
    if o_gaps:
        blocking_o = [g for g in o_gaps if g.strip().startswith('x')]
        warning_o = [g for g in o_gaps if g.strip().startswith('~')]
        if blocking_o:
            problems += 1
            print(f"\nO-LAYER SUBITEM GAPS ({len(blocking_o)}): parenthesized numbered "
                  f"sequence has missing entries — review and add omitted items:")
            for g in blocking_o:
                print(g)
        if warning_o:
            print(f"\nO-LAYER SUBITEM TAIL ({len(warning_o)}): OCR cross-reference "
                  f"suggests possible tail omissions (non-blocking, review):")
            for g in warning_o:
                print(g)

    # P-LAYER: anti-regression gate (content/structure defects, blocking, never auto-fix).
    # Catches the Vakil incident class: exercise-consolidation blocks, OCR/header
    # noise, bare item numbers (missing title), and missing sections vs structure contract.
    p_exer = r.get('p_exer_block', [])
    p_noise = r.get('p_noise', [])
    p_bare = r.get('p_bare_item', [])
    p_miss = r.get('p_missing_sec', [])
    p_extra = r.get('p_extra_item', [])
    p_verbose = r.get('p_verbose', [])
    p_proof_verbose = r.get('p_proof_verbose', [])
    if p_exer:
        problems += 1
        print(f"\nP-LAYER EXERCISE CONSOLIDATION BLOCK ({len(p_exer)}): exercises must be "
              f"inline at their original page position (`**练习 N.M.X（Exercise N.M.X）：**`), "
              f"NOT pulled into a `### 练习`/`### Exercises` block at section/chapter end — "
              f"remove the consolidation block and restore each exercise in place:")
        for g in p_exer:
            print(g)
    if p_noise:
        problems += 1
        print(f"\nP-LAYER OCR/HEADER NOISE ({len(p_noise)}): page headers/footers/copyright "
              f"lines must be stripped — summaries are rewritten, never verbatim OCR:")
        for g in p_noise:
            print(g)
    if p_bare:
        problems += 1
        print(f"\nP-LAYER BARE ITEM NUMBER ({len(p_bare)}): number-first items need their "
              f"printed title inside the label (`**N.M.K（标题）：**` or `**定义 N.M.K**：`), "
              f"not a bare `**N.M.K**` with the title dropped into the body:")
        for g in p_bare:
            print(g)
    if p_miss:
        problems += 1
        print(f"\nP-LAYER MISSING SECTION vs CONTRACT ({len(p_miss)}): structure contract "
              f"(per-chapter contract book_structure/ch{{N}}.json) is the writing contract — "
              f"every section must be emitted in order; add the missing `## §`:")
        for g in p_miss:
            print(g)
    if p_extra:
        problems += 1
        print(f"\nP-LAYER FABRICATED ITEM vs CONTRACT ({len(p_extra)}): structure contract "
              f"(per-chapter contract book_structure/ch{{N}}.json) is the writing contract — "
              f"do NOT invent numbered items the source lacks "
              f"(e.g. a `**X.1.1（Implicit）：**` where §X.1 is prose); delete or demote to prose/remark:")
        for g in p_extra:
            print(g)
    if len(p_verbose) >= VERBOSE_PARA_GATE:
        problems += 1
        print(f"\nP-LAYER VERBOSE TOP-LEVEL PROSE ({len(p_verbose)} ≥ {VERBOSE_PARA_GATE}): "
              f"these paragraphs are either copied verbatim from the book (high literal "
              f"overlap with page_*.json) or are unreadable walls of prose (>1200 chars). "
              f"REWORD them — do NOT delete content: keep every variable / formula / "
              f"concept name (see docs/writing-rules.md 保真分级 Tier 2). "
              f"Long-but-reworded paragraphs are NOT a violation (readability first, "
              f"not raw length); "
              f"definitions/theorems/examples/exercises AND remarks (Remark/Aside, Tier 1: kept "
              f"complete with only OCR fixes) are exempt:")
        for g in p_verbose:
            print(g)
    if len(p_proof_verbose) >= VERBOSE_PROOF_GATE:
        problems += 1
        print(f"\nP-LAYER VERBOSE PROOF/SOLUTION BLOCK ({len(p_proof_verbose)} ≥ {VERBOSE_PROOF_GATE}): "
              f"proofs and example solutions must be condensed to enumerated core steps (Tier 3), NOT a "
              f"verbatim translation of the book's proof paragraph. Each step = one sentence with a "
              f"`1. 2. 3. …` marker; the number of steps is unlimited (the `1,2,3` in the rule is "
              f"illustrative) — but a wall of un-numbered prose is forbidden. Remarks (Remark/Aside) "
              f"are Tier 1 (kept complete), exempt:")
        for g in p_proof_verbose:
            print(g)

    # Q-LAYER: formula sequence-label audit (opt-in; no-op when `formula` map absent).
    # FABRICATED / INCONSISTENT -> always FAIL (blocking).
    # MISSING -> FAIL (blocking) UNLESS the number is explicitly registered in
    #   `formula.ignore`.  writing-rules 硬性要求 7 规定：书源所有带编号公式
    #   （含描述性散文/推导过程中的编号公式）都必须 1:1 出现在总结并挂
    #   \tag；因此一个"未在 ignore 登记的 MISSING"等价于"总结漏写了公式"，
    #   必须阻断以防漏写。合法省略（如纯排版重复）须显式写进 `formula.ignore`。
    # LETTER-LED (q_ll): WARN, NON-BLOCKING — letter/Roman-led numbering
    #   (A.3)/(I.2) is NOT validated yet (reserved; norm()/patterns are
    #   digit-led).  Per the Q-layer SSOT (formula_tag.md) this is a WARN +
    #   downgrade, NOT a blocking FAIL: the layer skips 1:1 validation of those
    #   numbers and asks for human reconciliation via formula_audit.md.  This
    #   avoids BOTH a silent false-green pass AND the old bug where the probe
    #   misfired on algebraic `(n-1)` / reference `(Fig. 19)` parentheticals and
    #   spuriously blocked every chapter of a digit-led book (Kreyszig).
    # Content correctness is left to human reconciliation via
    # <extract_dir>/formula_audit.md (written by verify_all).
    # 🔴 2026-11-13：Q 层未配置而总结含编号公式 → 阻断，不再只是 stderr WARN。
    q_unconf = r.get('q_unconfigured', []) or []
    if q_unconf:
        problems += 1
        print(f"\nQ-LAYER UNCONFIGURED ({len(q_unconf)}): 总结含 `\\tag{{...}}` 公式，"
              f"但 verify_config.json 缺 `formula` 配置 → Q 层未运行；"
              f"按 verify.md:44 不得宣称「公式校验通过」:")
        for row in q_unconf:
            print(f"  ! {row}")
    q_checked = r.get('q_checked', False)
    if q_checked:
        q_fab = r.get('q_fabricated', []) or []
        q_inc = r.get('q_inconsistent', []) or []
        q_miss = r.get('q_missing', []) or []
        q_om = r.get('q_order_mismatch', []) or []
        q_mp = r.get('q_misplaced', []) or []
        q_tm = r.get('q_tag_mismatch', []) or []
        evidence = r.get('q_evidence_review') or {}
        if evidence:
            n = sum(len(evidence[k]) for k in ("order", "misplaced", "pairing"))
            print(f"\nQ-LAYER [REVIEW] 原页配对证据不足，{n} 项候选需复核"
                  "（顺序、位置、标签配对，详见 verify_detail）")
        if q_fab:
            problems += 1
            print(f"\nQ-LAYER FORMULA FABRICATED ({len(q_fab)}): summary \\tag number "
                  f"not found in the book-source formula-number set S (fabricated / "
                  f"mis-copied) — must match a real source number 1:1:")
            for row in q_fab:
                print(f"  ! {row.get('number', '')}  {row.get('summary_latex', '')}")
        if q_inc:
            problems += 1
            print(f"\nQ-LAYER FORMULA INCONSISTENT ({len(q_inc)}): duplicate \\tag number "
                  f"or cross-chapter number (first component != ch) — fix numbering:")
            for row in q_inc:
                print(f"  ! {row.get('number', '')}  {row.get('summary_latex', '')}")
        if q_miss:
            problems += 1
            print(f"\nQ-LAYER FORMULA MISSING ({len(q_miss)}) [FAIL, blocking]: "
                  f"书源带编号公式在总结中缺失（漏写公式）。"
                  f"恢复该公式并挂 \\tag{{<原书编号>}}；若确属可省略的排版重复，"
                  f"须显式登记到 `formula.ignore`。未登记的遗漏一律阻断以防漏写：")
            for row in q_miss:
                print(f"  ! {row.get('number', '')}  {row.get('source_text', '')}")
        if q_om:
            print(f"\nQ-LAYER FORMULA ORDER_MISMATCH ({len(q_om)}) [WARN, non-blocking]: "
                  f"summary document order disagrees with the book's reading order "
                  f"(sequence offset / shuffle) — verify formulas are listed in the "
                  f"same order as the book:")
            for row in q_om:
                print(f"  ~ {row.get('number', '')}  {row.get('summary_latex', '')}")
        if q_mp:
            print(f"\nQ-LAYER FORMULA MISPLACED ({len(q_mp)}) [WARN, non-blocking]: "
                  f"summary formula's enclosing section differs from the book-side "
                  f"definition section — check the \\tag is under the right section:")
            for row in q_mp:
                print(f"  ~ {row.get('number', '')}  {row.get('summary_latex', '')}")
        if q_tm:
            # 「同号配错式」：号在集合里、顺序也单调，唯独**正文**不是印面那一号的中
            # 式子（漏贴标签 + 后续 tag 整体错位一格，或给印面无号展示式补号）。
            # 集合成员 / ORDER / MISPLACED 三支与章级契约对账都看不见它，故独立成族。
            # 先降级为 WARN（新判据，跨书普查校准中），取证毕再议是否阻断。
            print(f"\nQ-LAYER FORMULA TAG_MISMATCH ({len(q_tm)}) [WARN, non-blocking]: "
                  f"\\tag 的号与**正文**配错——该式子印面另有其号（多为「漏贴一枚印面"
                  f"标签 + 后续 \\tag 整体错位一格」或「给印面无号展示式贴号」）。"
                  f"按印面逐条把号挂回各自式子（含改写正文里的交叉引用），"
                  f"源/译两套单元都要改：")
            for row in q_tm:
                print(f"  ~ {row.get('number', '')}  {row.get('summary_latex', '')}"
                      f"  |  {row.get('source_text', '')}")
        q_ll = r.get('q_letter_led', []) or []
        if q_ll:
            # NON-BLOCKING WARN (per formula_tag.md SSOT): the source carries
            # letter/Roman-led equation numbers but this book's formula config
            # did NOT select the matching lead (the probe only runs for digit-
            # configured books), so those numbers went unvalidated.  Downgrade to
            # a WARN asking the operator to pick the lead and/or reconcile via
            # formula_audit.md.  Does NOT count toward `problems`, never FAILs.
            print(f"\nQ-LAYER FORMULA LETTER-LED ({len(q_ll)}) [WARN, non-blocking]: "
                  f"书源含字母/罗马开头公式编号 (A.3)/(I.2)/(II.5)，但本书 formula 配置"
                  f"未选用对应编号家族——字母章位请设 \"letter_ch\": true（或 type 15，"
                  f"三段 (A.2.1) 为 type 17），"
                  f"罗马章位请设 \"type\": 16（lead=roman，三段 (II.1.3) 为 type 18）后重跑 verify；该部分公式序标"
                  f"**降级为 WARN、不阻断**，并请人工核对 formula_audit.md。")
            for row in q_ll:
                print(f"  ~ {row if isinstance(row, str) else row.get('source_text', '')}")
        q_fab_n, q_inc_n, q_miss_n = len(q_fab), len(q_inc), len(q_miss)
        q_om_n, q_mp_n = len(q_om), len(q_mp)
        q_tm_n = len(q_tm)
        q_ll_n = len(q_ll)
    else:
        q_fab_n = q_inc_n = q_miss_n = 0
        q_om_n = q_mp_n = q_tm_n = 0
        q_ll_n = 0
    q_part = (f"/ {q_fab_n} q-fab / {q_inc_n} q-inc / {q_miss_n} q-miss "
              f"/ {q_om_n} q-om / {q_mp_n} q-mp / {q_tm_n} q-tm / {q_ll_n} q-ll "
              if q_checked else "")
    if q_unconf:
        q_part += f"/ {len(q_unconf)} q-unconfigured "

    # U-LAYER: unit structural reading order (contract page monotonicity). BLOCKING.
    # 补各层盲区：B 层只查同节前缀序标单调、反向覆盖只比集合（同集合任意排列放行），
    # 都看不见跨节/跨页错位——「全绿仍读起来次序混乱」的根因。与 gate_units 章级闸 ⑪
    # 同源（lib/unit_order.check_unit_order）。
    u_order = r.get('unit_order_problems', []) or []
    if u_order:
        problems += 1
        print(f"\nU-LAYER UNIT ORDER ({len(u_order)}): 合并后的总结单元**不符合原书结构阅读顺序**"
              f"——某单元的源书页码**早于**排在其前面的单元（阅读顺序倒退，即使各层全绿读起来仍乱）。"
              f"请在该章 manifest（units/<章>/manifest.json）把错位单元移动到正确位置，使拼接顺序 "
              f"遵循契约 page_start 单调（与 gate_units 章级闸 ⑪ 同一判据）：")
        for g in u_order:
            print(f"  ! {g}")

    # ---- 交付 md 自身阅读顺序（缺陷①，WARN 非阻断）----
    # 上面那条 U 层测的是**源 manifest** 顺序（隐含「merge 之后交付 md 不再被改」）；
    # 本条把被测顺序换成**交付 md 文本自身**：单元身份仍按 manifest 解析，先后取自
    # 「该单元正文在交付文本里的唯一偏移」（lib/unit_order.md_unit_positions）。
    # 判据与阻断侧同源（_monotonic_problems），差别只在被测序列。
    md_order = r.get('md_order_problems', []) or []
    md_st = r.get('md_order_stats', {}) or {}
    for key, level in (("content_errors", "BLOCKING"), ("content_review", "REVIEW")):
        findings = md_st.get(key) or []
        if findings:
            if key == "content_errors":
                problems += 1
            print(f"\nU-LAYER CONTENT [{level}] ({len(findings)}) 单元与成稿对账")
            for finding in findings[:12]:
                print(f"  {finding}")
            if len(findings) > 12:
                print("  完整清单见 verify_detail")
    if md_order:
        print(f"\nU-LAYER DELIVERED ORDER ({len(md_order)}) [WARN, non-blocking]: "
              f"**交付 md 文本里读到的**单元次序与原书页码矛盾（跨页/跨节错位）——manifest 全绿"
              f"只证明「拼接时次序对」，证明不了「交付 md 现在次序对」（合并后交付侧做过"
              f"整块搬移 / 换文件 / 节序重排）。修法 = 按印面把交付 md 里的单元块整块搬回"
              f"正确页序（🔴 交付侧只许整块搬移，绝不重 merge），并同步该章 manifest 与契约；"
              f"同页之内的先后本判据**不作断言**（契约列表序在交付侧无印面证据，见 "
              f"lib/unit_order._monotonic_problems），要修的是契约登记不是交付块：")
        for g in md_order:
            print(f"  ~ {g}")
    # 🔴 2026-11-12：无证据不得静音。旧实现 `if md_st:` 让空账本整段消失，
    # 结论仍是 PASS —— 直接违反本段下面「coverage 低时『没有问题』根本不能作为证据」
    # 的声明，也违反本模块 docstring「零覆盖绝不显示成通过」。
    _u_noev = bool(not md_st or md_st.get('unmeasured'))
    if _u_noev:
        problems += 1
        print(f"\nU-LAYER DELIVERED ORDER [BLOCKED]: 无证据 —— 交付顺序判据未能运行"
              f"（{(md_st or {}).get('reason') or 'md_order_stats 为空'}）。"
              f"不得把「没测」当作「没问题」：须先恢复契约 / units manifest / 交付 md，"
              f"再重跑校验。")
    if md_st and not _u_noev:
        # 覆盖率是这道闸的**可信度**，必须与问题同屏：定位不到 = 跳过 = 不测，
        # 所以 coverage 低时「没有问题」根本不能作为证据。
        _un = md_st.get('unlocated') or []
        _um = md_st.get('um_keys') or []
        _amb = md_st.get('amb_keys') or []
        # 全部可测正文均在交付中消失。重复文本的定位歧义不等同于正文缺失。
        if _un and not _amb and not md_st.get('located') and len(_un) == md_st.get('expected'):
            problems += 1
            print("U-LAYER [BLOCKED] 可测单元正文全部未在交付中找到，请核对当前版本。")
        print(f"\nU-LAYER DELIVERED ORDER COVERAGE: 已定位 {md_st.get('located')}/"
              f"{md_st.get('expected')}（{md_st.get('coverage')}%，单元侧 = "
              f"{md_st.get('units_dir')}）" + ("" if not _un else
              f"；未定位 {len(_un)} 条（整块正文在交付里出现 0 次 = 单元与交付脱钩，须取证；"
              f"前 {min(len(_un), 12)} 条：{', '.join(_un[:12])}"
              + ("，全量见 verify_detail 旁路" if len(_un) > 12 else "") + "）")
              # 「量不到」= 整块正文 <6 字（空正文占位 / 极短节头），三条锚点规则结构上都
              # 吃不到它（lib/unit_order.split_unmeasurable）。已从分母剔出，但**必须同屏**：
              # 只报 coverage 100% 而不说这几条没测，等于把「工具量不到」静音成「交付没问题」。
              + ("" if not _um else
              f"；另有量不到 {md_st.get('unmeasurable')} 条（正文 <6 字，占位/短头，不计入分母；"
              f"前 {min(len(_um), 12)} 条：{', '.join(_um[:12])}"
              + ("，全量见 verify_detail 旁路" if len(_um) > 12 else "") + "）")
              # 「歧义」= 整块正文在交付里出现 ≥2 次：内容确实在，但位置不可唯一判定，
              # 本闸对它不判序。与「读不到」分开报，否则「工具不敢猜位置」会冒充「交付丢内容」。
              + ("" if not _amb else
              f"；位置歧义 {md_st.get('ambiguous')} 条（整块正文在交付里出现 ≥2 次，不判序；"
              f"前 {min(len(_amb), 12)} 条：{', '.join(_amb[:12])}"
              + ("，全量见 verify_detail 旁路" if len(_amb) > 12 else "") + "）"))
    # S-LAYER: 证据充分的错挂阻断，其他疑点单列。
    # 边界错位 = 上一节尾巴挂到下一节标题后 / 下一节开头留在上一节末尾 /
    # 同段内容在边界两侧重复。D 层（节头连续）与 B 层（编号连续）都看不见，
    # 必须单独列；修复是整块搬移 + manifest 同步，本层只报不改。
    sb_findings = r.get('section_boundary_findings', []) or []
    sb_stats = r.get('section_boundary_stats', {}) or {}
    # 错挂（stranded_opening）= 下一节开头正文被挂在上一节末尾，是实质错误、
    # 必须整块搬回正确单元，不是「提示」。severity='blocking' 的 S 层 finding
    # 计入 problems → 本章 FAIL；其余边界警告仍是非阻断 WARN。
    sb_blocking = [f for f in sb_findings
                   if isinstance(f, dict) and f.get('severity') == 'blocking']
    if sb_blocking:
        problems += 1
        print(f"\nS-LAYER MISATTRIBUTION / BLOCKING ({len(sb_blocking)}): "
              f"节标题与正文的归属或位置不一致，"
              f"须按印面把整块搬回所属单元并同步 units/manifest（禁止手改交付 md）：")
        for f in sb_blocking:
            print(f"  ! §{f.get('section') or '?'} (line {f.get('line') or 0}) "
                  f"{(f.get('detail') or '')[:260]}")
    sb_findings = [f for f in sb_findings if not isinstance(f, dict)
                   or f.get("severity") != "blocking"]
    if sb_findings:
        print(f"\nS-LAYER SECTION BOUNDARY ({len(sb_findings)}) [WARN, non-blocking]: "
              f"节头附近存在**跨节内容错位 / 重复**（上一节尾巴落在新节标题之后、"
              f"本节开头留在上一节末尾，或同段文本在边界两侧各一份）。"
              f"修复 = 按印面把整块正文搬回所属单元，并同步该章 units/manifest，"
              f"禁止直接手改交付 md；详情见 lib/section_boundary：")
        for f in sb_findings[:40]:
            if not isinstance(f, dict):
                print(f"  ~ {f}")
                continue
            loc = f.get('file') or '?'
            ln = f.get('file_line') or f.get('line') or 0
            kinds = ','.join(f.get('kinds') or [])
            print(f"  ~ §{f.get('section') or '?'} ({loc}:{ln}) [{kinds}] "
                  f"{(f.get('detail') or '')[:260]}")
        if len(sb_findings) > 40:
            print(f"  …（其余 {len(sb_findings) - 40} 条从略，全量见 verify_detail 旁路）")
    elif sb_stats.get('unmeasured'):
        print(f"\nS-LAYER SECTION BOUNDARY [WARN/NO-EVIDENCE]: "
              f"{(sb_stats or {}).get('reason') or 'section_boundary_stats 为空'}")
    # B-LAYER BLOCKING 包含「重要概念首项缺失」检测（原 Q 层逻辑）：
    # 书中某节某类别（定义/定理/引理/推论/命题）首项在总结中缺失 → 该 finding
    # 已追加进 r['blocking']，于上方 "B-LAYER BLOCKING" 段统一展示。

    # F-LAYER FORMAT 聚合计数：
    # 任一格式子项非空即计入 F 总数；ex_warns 为非阻断 warn，不计入阻断计数。
    f_n = (len(r.get('katex_lines', [])) + len(r.get('quote_gaps', [])) + len(r.get('nested_bq', []))
           + len(ex_gaps) + len(h_bq) + len(h_stmt) + len(h_ul) + len(h_mbq)
           + len(i_sep) + len(j_hd) + len(k_list) + len(l_sep) + len(h_blank) + len(m_dm) + len(n_bq)
           + len(r.get('heading_sep', [])) + len(ex_scope))

    if problems:
        print(f"\nFAIL: {len(r['truly_missing'])} truly missing / {len(r['blocking'])} B-layer blocking "
              f"/ {len(d.get('continuity_sections', []))} D-layer section-gaps "
              f"/ {len(d.get('missing_sections', []))} D-layer missing tail sections "
              f"/ {len(r.get('fig_missing', []))} fig-missing / {len(r.get('fig_invalid', []))} fig-invalid "
              f"/ {len(r.get('fig_misattributed', []))} fig-misattributed "
              f"/ F:{f_n} F-layer-format "
              f"/ {len([g for g in o_gaps if g.strip().startswith('x')])} o-layer-subitem "
              f"/ {len(p_exer)} p-layer-exer-block / {len(p_noise)} p-layer-noise "
              f"/ {len(p_bare)} p-layer-bare-item / {len(p_miss)} p-layer-missing-sec "
              f"/ {len(p_extra)} p-layer-fabricated-item "
              f"/ {len(p_verbose)} p-layer-verbose-prose / {len(p_proof_verbose)} p-layer-verbose-proof "
              f"/ {len(u_order)} u-layer-order / {1 if _u_noev else 0} u-layer-no-evidence "
              f"/ {len(md_st.get('content_errors') or [])} u-layer-content "
              f"/ {len(sb_blocking)} s-layer-misattributed "
              f"{q_part}— {os.path.basename(md)}")
        return 'FAIL'
    else:
        q_suffix = f" Q:{q_fab_n}/{q_inc_n}/{q_miss_n}" if q_checked else ""
        print(f"\nPASS: {os.path.basename(md)} (entries={len(r['entry_keys'])}, mentioned-only={len(r['mentioned_only'])}){q_suffix}")
        return 'PASS'
