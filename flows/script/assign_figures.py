"""Assign figure numbers (图 X.X.X) to detected figures — the SUMMARY phase.

This is **phase 2** of the skill's two-phase figure pipeline. It reads the raw
detection store ``figure_detect.json`` (produced by ``extract_figures.py``) plus
the chapter's OCR page JSONs, and for every detected figure recovers its
semantic label:

  (a) from its caption OCR text (``cap_text``) if it contains "图 X.X.X" /
      "Figure X.X";
  (b) otherwise from the nearest "图 X.X.X" caption in the chapter's OCR by
      reading order / position (same page, vertical proximity) — this is the
      "根据位置信息 + json 信息判断这张图属于哪张图" step.

Detected crops (named ``det_p{PAGE}_{IDX}.png`` by detection) are then renamed
to ``chNN_figX.X.X.png`` (matched) or ``chNN_unnamed_K.png`` (unmatched, still
embedded at summary as "图(未标号)"), and the assigned ``figure_index.json`` is
written — the file ``verify_chapter.py`` (figure layer E, unified) consumes.

figure-layer (E, unified) semantics after assignment:
  * a 图X.X.X referenced in OCR with NO nearby detected figure => E-layer (fig_missing)
    MISSING (truly missed -> re-detect that page, or declare it in
    ``figure_manual_chN.json`` and run ``apply_manual_figures.py``).
  * a detected figure that could not be matched to any 图X.X.X => kept as
    ``chNN_unnamed_K.png`` (label=null). It is NOT a FAIL — it was found, just
    unnamed. Embed it as "图(未标号)".

Manual figures (``source=="manual"`` in figure_index.json, produced by
``apply_manual_figures.py``) are ALWAYS preserved across re-assignments.

Two modes:
    python assign_figures.py <pdf> --out DIR --book            # assign ALL chapters
    python assign_figures.py <pdf> --out DIR --ch N --start S --end E  # one chapter

(The PDF path is used only for one thing: re-cropping the UNION of same-label
disjoint boxes — a multi-panel figure the layout detector emits as one box per
panel. See `_dedupe_by_label`. Without a readable PDF that step falls back to
the previous behaviour of keeping the largest single crop.)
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
import figure_index
import figure_detect
import chapter_map

import os
import sys
import glob
import json
import argparse

import numpy as np


# ----------------------------------------------------------------------------
# reuse detection helpers (kept in extract_figures.py)
# ----------------------------------------------------------------------------
from extract_figures import (  # noqa: E402
    load_ocr_text, center_of_poly, parse_fig_label,
    chapter_for_page, load_chapter_map, render_page,
)
from lib.figure_io import (load_fig_labels, load_fig_components,
                          load_fig_label_re, load_fig_letter_ch, figure_dir)  # noqa: E402


def load_figure_detect(out_dir):
    """Load the RAW detection store (figure_detect.json) — a list of detection
    entries produced by extract_figures.py, each carrying ``cap_text`` (the
    caption OCR) and ``bbox`` used by assign_chapter's labeling.

    NOTE: this is the *detection* store, NOT figure_index.json. Loading it via
    figure_index.FigureIndex would filter entries to Figure fields and DROP
    ``cap_text`` (Figure has ``caption``, not ``cap_text``), which would break
    the caption-based labeling path and force the weaker proximity fallback.
    Use the FigureDetect adapter (the store's real model) to preserve all keys.
    """
    p = os.path.join(out_dir, "figure_detect.json")
    if not os.path.exists(p):
        return None
    try:
        return list(figure_detect.FigureDetect.load(p).data)
    except Exception:
        return None


from lib.figure_io import load_figure_index, fig_label_from_match
from figure_index import merge_index  # figure_index.json instantiation lives with its model


def gather_refs(out_dir, start, end, ch=None):
    """Collect every figure caption (图X.X / Figure X.X / …) in the chapter's
    OCR pages, with its (page, cy) position. Returns list of (label, page, cy).

    Which caption PREFIX counts as a figure label is BOOK-SPECIFIC — read from
    the `ordinal` Figure group's `name` (see config/verify_config/verify_config.md),
    NOT a hardcoded 图/figure/fig list — so a book that numbers figures "Fig." or
    in another language is honored.

    OCR often splits a caption like "图 6.1.1" across several text items, so we
    reconstruct each page's text in reading order (sorted by y) and regex-find
    the figure label on the joined string — this yields the full label
    (1/2/3 component per Figure group `type` -> depth) instead of a partial fragment,
    and we map the match back to its line's y."""
    # 🔴 章号下发：`ch` 决定读 `verify_config.json` 的哪一段（正文 / 附录 /
    # 补篇）。附录用字母章位图号（`Figure B.1`）的书，不按章路由就会拿正文
    # 的 `N.M` 形态去匹配，该章的图注一条也认不出来（见 lib/figure_io
    # `._segment_keys_for_ch`）。
    pat = load_fig_label_re(out_dir, ch)
    refs = []
    for pno in range(start, end + 1):
        ocr = load_ocr_text(os.path.join(out_dir, f"page_{pno:03d}.json"))
        items = []
        for it in ocr:
            t = it.get("text", "")
            if not t:
                continue
            y = center_of_poly(it["poly"])[1] if it.get("poly") else 0
            items.append((t, y))
        items.sort(key=lambda x: x[1])
        parts, ranges, pos = [], [], 0
        for t, y in items:
            a = pos
            parts.append(t)
            pos += len(t)
            ranges.append((a, pos, y))
            parts.append("\n")
            pos += 1
        full = "".join(parts)
        for m in pat.finditer(full):
            s = m.start()
            y = 0
            for (a, b, yy) in ranges:
                if a <= s < b:
                    y = yy
                    break
            refs.append((fig_label_from_match(m), pno, y))
    return refs


def _refresh_chapters(det_all, out_dir):
    """用**当前** chapter_map.json 就地重算每条检测的所属章，消除检测期烘焙的
    陈旧 `chapter`（🔴 根因修复 Evans 附录 B/C：附录边界在 figure_detection 跑完后
    才被修正，figure_detect.json 里页 719/720 仍记着旧章 "B"，assign 只是照抄，于是
    属于附录 C 的边界拉直图被错挂到附录 B）。

    保守：仅当新推导出的章是一个**确定命中**（非 0/None 的区间覆盖）且与存储值不同
    时才改写；落在所有区间之外的页保留原值，绝不把有主图甩成孤儿。无 chapter_map
    或读失败时原样返回，行为与旧版一致。"""
    cm = load_chapter_map(out_dir)
    if not cm:
        return det_all
    changed = 0
    for e in det_all:
        try:
            pg = int(e.get("page"))
        except (TypeError, ValueError):
            continue
        newch = chapter_for_page(pg, cm)
        if newch not in (0, None) and newch != e.get("chapter"):
            e["chapter"] = newch
            changed += 1
    if changed:
        print(f"[assign] 依当前 chapter_map 重挂 {changed} 条陈旧检测章号")
    return det_all


def bbox_center(bbox):
    return ((bbox[0] + bbox[2]) / 2.0, (bbox[1] + bbox[3]) / 2.0)


# Detection bboxes live in the pixel space of `extract_figures.render_page` at
# its default dpi — a union re-crop must render at the SAME dpi or the crop is
# offset. Keep the two in sync (extract_figures.run_full_book / run_chapter).
_DETECT_DPI = 200
# Two same-label boxes overlapping by at least this IoU are ONE figure seen
# twice (detector noise); below it they are separate panels of that figure.
_IOU_DUP = 0.30


def _bbox(e):
    b = e.get("bbox") or [0, 0, 0, 0]
    return [b[0], b[1], b[2], b[3]]


def _area(b):
    return max(0, b[2] - b[0]) * max(0, b[3] - b[1])


def _iou(a, b):
    iw = min(a[2], b[2]) - max(a[0], b[0])
    ih = min(a[3], b[3]) - max(a[1], b[1])
    if iw <= 0 or ih <= 0:
        return 0.0
    inter = iw * ih
    union = _area(a) + _area(b) - inter
    return inter / float(union) if union > 0 else 0.0


def _union_box(boxes):
    return [min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes)]


def _overlap_clusters(entries):
    """Greedy clustering of same-label entries whose boxes overlap (>= _IOU_DUP).

    One cluster = the detector seeing the same panel several times; several
    clusters on one page = several panels of one numbered figure."""
    clusters = []
    for e in entries:
        b = _bbox(e)
        target = None
        for c in clusters:
            if any(_iou(b, _bbox(m)) >= _IOU_DUP for m in c):
                target = c
                break
        if target is None:
            clusters.append([e])
        else:
            target.append(e)
    return clusters


def _union_recrop(pdf_path, page, boxes, dst, dpi=_DETECT_DPI):
    """Render `page` and save the union of `boxes` over `dst`. True on success."""
    if not pdf_path or not os.path.exists(pdf_path):
        return False
    try:
        import pymupdf as fitz
        import numpy as _np
        from PIL import Image as _PILImage
        doc = fitz.open(pdf_path)
        try:
            arr, (W, H) = render_page(doc, int(page) - 1, dpi)
        finally:
            doc.close()
        x0, y0, x1, y1 = _union_box(boxes)
        crop = arr[max(0, y0):min(H, y1), max(0, x0):min(W, x1)]
        if crop.size == 0:
            return False
        _PILImage.fromarray(_np.ascontiguousarray(crop[:, :, ::-1])).save(dst)
        return os.path.exists(dst)
    except Exception as exc:               # never break assignment over a crop
        print(f"[assign_figures] 多面板并集重裁失败（退回最大单框）: {exc}")
        return False


def _dedupe_by_label(assigned, fig_dir, pdf_path=None, dpi=_DETECT_DPI):
    """Collapse same-label detections; fold disjoint panels into one union crop.

    Returns the surviving entries in their original order. Dropped entries have
    their crop files removed (they are phantom duplicates / already folded into
    the union image)."""
    groups = {}
    for e in assigned:
        if e.get("label"):
            groups.setdefault(e["label"], []).append(e)
    dropped = set()
    for es in groups.values():
        if len(es) < 2:
            continue
        pages = {e.get("page") for e in es}
        clusters = _overlap_clusters(es)
        keep = max(es, key=lambda e: _area(_bbox(e)))
        if len(pages) == 1 and len(clusters) > 1:
            # Multi-panel figure: one number, several disjoint boxes on one page.
            dst = os.path.join(fig_dir, os.path.basename(keep["file"]))
            if _union_recrop(pdf_path, next(iter(pages)),
                             [_bbox(e) for e in es], dst, dpi):
                # `bbox` IS the union — figure_index.json's Figure schema has no
                # room for a panel count, and the box says it better.
                keep["bbox"] = _union_box([_bbox(e) for e in es])
                dropped.update(id(e) for e in es if e is not keep)
                continue
        # Genuinely duplicate boxes (or no PDF to re-crop with): the largest
        # crop is the complete figure, the rest are noise.
        dropped.update(id(e) for e in es if e is not keep)
    kept = []
    for e in assigned:
        if id(e) in dropped:
            _fp = os.path.join(fig_dir, os.path.basename(e["file"]))
            if os.path.exists(_fp):
                try:
                    os.remove(_fp)
                except OSError:
                    pass
            continue
        kept.append(e)
    return kept


def assign_chapter(det_all, ch, start, end, out_dir, pdf_path=None):
    """Assign labels to one chapter's detected figures; rename crops; return
    the list of assigned entries (label-filled) for this chapter."""
    fig_dir = figure_dir(out_dir)      # 书根 figure/（2026-09-01 起与总结 md 同级）
    def _ch_tag(c):
        # 章号文件名标签（chapter_label 同判据）：数字章 "ch" + 补零两位，
        # 附录字母章（附录 A/B…）为 "appendix" + 大写字母——附录不叫 ch。
        try:
            return f"ch{int(c):02d}"
        except (TypeError, ValueError):
            return f"appendix{str(c).upper()}"

    _tag = _ch_tag(ch)
    os.makedirs(fig_dir, exist_ok=True)
    labels = load_fig_labels(out_dir, ch)
    fig_components = load_fig_components(out_dir, ch)
    fig_letter = load_fig_letter_ch(out_dir, ch)

    ch_dets = [e for e in det_all if e.get("chapter") == ch]
    ch_dets.sort(key=lambda e: (e["page"], e.get("fig_idx", 0)))

    refs = gather_refs(out_dir, start, end, ch)
    used_refs = set()  # indices into refs claimed by a figure

    # ---- cleanup: drop previous NON-manual chNN_* crops for this chapter ----
    existing_idx = load_figure_index(out_dir)
    protected = {e["file"] for e in existing_idx
                 if e.get("chapter") == ch and e.get("source") == "manual"}
    for f in glob.glob(os.path.join(glob.escape(fig_dir), f"{_tag}_*")):
        rel = "figure/" + os.path.basename(f)
        if rel not in protected:
            try:
                os.remove(f)
            except OSError:
                pass

    assigned, unnamed_k = [], 0
    for det in ch_dets:
        label = (parse_fig_label(det.get("cap_text"), labels, fig_components,
                                fig_letter)
                if det.get("cap_text") else None)

        if not label:
            # proximity fallback: same page, nearest unused 图X.X.X by vertical gap
            fig_cx, fig_cy = bbox_center(det["bbox"])
            best, best_i, best_d = None, None, 1e18
            for i, (rlabel, rpage, rcy) in enumerate(refs):
                if i in used_refs or rpage != det["page"]:
                    continue
                d = abs(rcy - fig_cy)
                if d < best_d and d < 500:   # same-page window (~half page @200dpi)
                    best_d, best, best_i = d, rlabel, i
            if best is not None:
                label, used_refs_add = best, best_i
                used_refs.add(used_refs_add)

        if label:
            base = f"{_tag}_fig{label}.png"
        else:
            unnamed_k += 1
            base = f"{_tag}_unnamed_{unnamed_k:02d}.png"

        src = os.path.join(fig_dir, os.path.basename(det["file"]))
        dst = os.path.join(fig_dir, base)
        if os.path.exists(src):
            if os.path.exists(dst):
                # dst exists: if it is a manual figure, keep it and drop the
                # redundant detection crop; else it is a duplicate label -> suffix
                if "figure/" + base in protected:
                    try:
                        os.remove(src)
                    except OSError:
                        pass
                    continue
                # duplicate label from two detections -> _2 suffix
                k = 2
                while os.path.exists(os.path.join(fig_dir, f"{_tag}_fig{label}_{k}.png")):
                    k += 1
                base = f"{_tag}_fig{label}_{k}.png"
                dst = os.path.join(fig_dir, base)
            os.rename(src, dst)

        assigned.append({
            "chapter": ch,
            "page": det["page"],
            "fig_idx": det.get("fig_idx", 0),
            "label": label,
            "bbox": det["bbox"],
            "conf": det.get("conf"),
            "file": f"figure/{base}",
            "caption": det.get("cap_text"),
            "source": "detect",
        })

    # ---- dedupe by (chapter, label) ----
    # The layout detector frequently emits 2-3 overlapping "figure" boxes for a
    # single actual figure (figure + a nearby formula/diagram box), and all of
    # them pair with the SAME caption, so without dedupe we would emit phantom
    # entries chNN_fig22.png / chNN_fig22_2.png that the figure (E) layer counts
    # as multiple figures and marks as missing/extra.
    # 🔴 "One number = one figure" does NOT mean "one number = one box": a
    # multi-panel figure (`FIGURE 1.6.1(a)` + `FIGURE 1.6.1(b)`) is emitted as
    # two DISJOINT boxes that both belong to that number. Lehmann《Elements of
    # Large-Sample Theory》 p46 lost panel (b) to the old keep-largest rule
    # (判据测试 flows/script/tests/test_dedupe_multi_panel_union.py). Hence
    # `_dedupe_by_label` folds disjoint same-page boxes into one union crop and
    # only drops genuinely overlapping duplicates.
    return _dedupe_by_label(assigned, fig_dir, pdf_path=pdf_path)


# `merge_index` is defined in `data/figure_index/figure_index.py` (one-JSON-one-directory
# rule) and imported above via `from figure_index import merge_index`.


def write_figure_index_md(out_dir):
    """Write figure_index.md from the current figure_index.json (all chapters)."""
    entries = load_figure_index(out_dir)
    md_lines = [f"- 图 {e['label']}：![图 {e['label']}]({e['file']})"
                for e in entries if e.get("label")]
    md_lines += [f"- 图(未标号, p{e['page']})：![fig]({e['file']})"
                 for e in entries if not e.get("label")]
    with open(os.path.join(out_dir, "figure_index.md"), "w", encoding='utf-8') as f:
        f.write("\n".join(md_lines) + "\n")


def prune_stale_index(out_dir):
    """删掉「裁图已不在盘上」的非 manual 索引条目（陈旧孤儿）。

    章的划分一旦变化（例如附录从数字章 11..26 迁到字母章 A..P），按章合并的
    `merge_index` 只会替换「本次处理到的章」的条目，旧章的记录既不会被触碰、
    其 `chNN_*` 裁图也早已不存在 → figure_index.json 里留下指向不存在文件的
    幽灵条目，E 层与契约图片对账随后全部失真。manual 条目一律保留。
    """
    fig_dir = figure_dir(out_dir)
    idx = load_figure_index(out_dir) or []
    kept, dropped = [], []
    for e in idx:
        f = e.get("file") or ""
        if e.get("source") == "manual":
            kept.append(e)
            continue
        if f and os.path.exists(os.path.join(fig_dir, os.path.basename(f))):
            kept.append(e)
        else:
            dropped.append(e)
    if dropped:
        with open(os.path.join(out_dir, "figure_index.json"), "w", encoding="utf-8") as fh:
            json.dump(kept, fh, ensure_ascii=False, indent=2)
        print(f"[prune] 清除 {len(dropped)} 条裁图已不存在的陈旧 figure_index 条目"
              f"（章 {sorted({str(e.get('chapter')) for e in dropped})}）")
    return kept, dropped


def run_book(pdf_path, out_dir):
    det = load_figure_detect(out_dir)
    if det is None:
        print("ERROR: figure_detect.json not found — run extract_figures.py --book first")
        sys.exit(2)
    # 🔴 先按当前 chapter_map 重挂陈旧检测章号，再据章分组（见 _refresh_chapters）
    det = _refresh_chapters(det, out_dir)
    chap_map = {}
    cm_path = os.path.join(out_dir, "chapter_map.json")
    if os.path.exists(cm_path):
        try:
            raw = chapter_map.load_chapter_map_raw(cm_path)
            chapters = raw.get("chapters")
            if chapters is not None:
                # accept both "start"/"end" and "start_page"/"end_page" keys
                def _se(ch):
                    return (ch.get("start") or ch.get("start_page"),
                            ch.get("end") or ch.get("end_page"))
                chap_map = {(ch.get("num") if ch.get("num") is not None else ch.get("ch")):
                            {"start": _se(ch)[0], "end": _se(ch)[1]}
                            for ch in chapters}
            else:
                chap_map = {int(k): v for k, v in raw.items()}
        except Exception:
            chap_map = {}

    def _ch_sort_key(ch):
        # 数字章号按数值排前，字母章号（附录 A/B…）按字符串排末尾
        try:
            return (0, int(str(ch)), "")
        except (TypeError, ValueError):
            return (1, 0, str(ch))

    chapters = sorted({e["chapter"] for e in det}, key=_ch_sort_key)
    total_assigned = 0
    for ch in chapters:
        if ch in chap_map:
            start, end = chap_map[ch].get("start"), chap_map[ch].get("end")
        else:
            # chapter not in map (e.g. ch00 front matter): use detected page range
            pg = [e["page"] for e in det if e["chapter"] == ch]
            start, end = min(pg), max(pg)
        assigned = assign_chapter(det, ch, start, end, out_dir, pdf_path=pdf_path)
        merge_index(out_dir, ch, assigned)
        n_label = sum(1 for e in assigned if e.get("label"))
        print(f"  chapter {ch}: {len(assigned)} figures, {n_label} named, "
              f"{len(assigned) - n_label} unnamed")
        total_assigned += len(assigned)
    if not chapters:
        # 无图书：仍要落一份空 figure_index.json —— 它是 figure_detection 步的完成
        # 证据，缺失会让顺序闸永久卡死（"检测跑完但零图" ≠ "没跑检测"）。
        merge_index(out_dir, None, [])
    # 🔴 本次未再分配的章（旧章号 / 章划分变更后）留下的孤儿条目必须清掉，
    #    否则索引里会出现指向不存在裁图的幽灵记录（见 prune_stale_index）。
    prune_stale_index(out_dir)
    write_figure_index_md(out_dir)
    print(f"[done] assigned {total_assigned} figures -> figure_index.json")


def run_chapter(pdf_path, out_dir, ch, start, end):
    det = load_figure_detect(out_dir)
    if det is None:
        print("ERROR: figure_detect.json not found — run extract_figures.py --book first")
        sys.exit(2)
    det = _refresh_chapters(det, out_dir)
    assigned = assign_chapter(det, ch, start, end, out_dir, pdf_path=pdf_path)
    merge_index(out_dir, ch, assigned)
    write_figure_index_md(out_dir)
    n_label = sum(1 for e in assigned if e.get("label"))
    print(f"[done] chapter {ch}: {len(assigned)} figures, {n_label} named, "
          f"{len(assigned) - n_label} unnamed -> figure_index.json")


def main():
    ap = argparse.ArgumentParser(description="Assign 图X.X.X labels to detected figures (summary phase)")
    ap.add_argument("pdf_path", nargs="?",
                    help="source PDF (accepted for symmetry; auto-discovered from --out parent if omitted)")
    ap.add_argument("--out", required=True, help="chapter extract dir")
    ap.add_argument("--book", action="store_true", help="assign ALL chapters")
    ap.add_argument("--ch", type=int, help="chapter number (single-chapter mode)")
    ap.add_argument("--start", type=int, help="1-based start page")
    ap.add_argument("--end", type=int, help="1-based end page")
    args = ap.parse_args()

    pdf_path = args.pdf_path
    if not pdf_path:
        # The union re-crop needs the PDF; discover it in the book dir (parent
        # of _extract) instead of silently degrading to the largest single box.
        parent = os.path.dirname(os.path.abspath(args.out.rstrip("\\/")))
        cands = [f for f in sorted(os.listdir(parent)) if f.lower().endswith(".pdf")] \
            if os.path.isdir(parent) else []
        if len(cands) == 1:
            pdf_path = os.path.join(parent, cands[0])
            print(f"[assign_figures] PDF 自动定位: {pdf_path}")
        elif cands:
            print(f"[assign_figures] WARN: 书目录有多个 PDF {cands}，"
                  f"未定位 → 多面板并集重裁将退回最大单框，请显式传 pdf_path")

    if args.book:
        run_book(pdf_path, args.out)
    else:
        if not (args.ch and args.start and args.end):
            print("ERROR: provide --book, OR --ch/--start/--end (single chapter)")
            sys.exit(2)
        run_chapter(pdf_path, args.out, args.ch, args.start, args.end)


if __name__ == "__main__":
    main()
