"""Detect figures from a PDF using PDF-Extract-Kit's DocLayout-YOLO layout model.

This is the **detection phase** of the skill's two-phase figure pipeline.

  Phase 1 (this module) — DETECTION (invoked by the `figure_detection` sub-flow,
    AFTER book config / verify_config.json has been generated, so it reads the
    book's own figure-label convention):
    DocLayout-YOLO's layout detection boxes text + image + formula in one pass.
    For every `figure` (class 3) box on every page we crop the region at the
    SAME 200-DPI used by the MFD+OCR pipeline and save it with a *positional /
    random* name ``det_p{PAGE:03d}_{IDX:02d}.png`` — **NO** semantic "图 X.X.X"
    name yet. We also record the box position (bbox), the chapter (via
    chapter_map.json), the detection confidence, and the caption OCR text
    (``cap_text``) recovered from the matching ``figure_caption`` (class 4)
    box. Everything is written to ``figure_detect.json``.

  Phase 2 (assign_figures.py) — ASSIGNMENT (runs at chapter-summary time):
    Reads ``figure_detect.json`` + the chapter's OCR page JSONs, recovers each
    figure's "图 X.X.X" label from (a) its caption text or (b) the nearest
    "图 X.X.X" caption by position, renames the crop to
    ``chNN_figX.X.X.png`` (matched) or ``chNN_unnamed_K.png`` (unmatched), and
    writes the assigned ``figure_index.json`` that ``verify_chapter.py`` (figure
    layer E, unified) consumes.

Keeping the two phases separate means detection is a dumb "save everything +
position" pass, and the semantic naming is deferred until we know the chapter
context — exactly the workflow described for this skill.

Two entry points:
  * run_full_book(pdf, out_dir, ...) -> detect on ALL pages (1..N), assign each
        to a chapter via chapter_map.json (pages outside any range -> ch 0),
        write a single global ``figure_detect.json``. Called by the
        ``figure_detection`` sub-flow (after config).
  * run_chapter(pdf, out_dir, ch, start, end, ...) -> re-detect a single
        chapter's pages (merges into the existing global figure_detect.json;
        removes that chapter's old det crops first). For targeted re-runs.

CLI:
    python extract_figures.py <pdf> --out DIR --book
    python extract_figures.py <pdf> --out DIR --ch N --start S --end E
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
import figure_detect
from figure_detect import FigureDetect
from page_json import PageJson
from lib.figure_io import (load_fig_labels, load_fig_components,
                          load_fig_letter_ch, build_fig_label_re,
                          FIGURE_LABELS_DEFAULT, fig_label_from_match,
                          figure_dir)


import os, sys

from deskew import (
    render_page as _deskew_render_page,
    DEFAULT_MAX_ANGLE as DESKEW_MAX_ANGLE,
    DEFAULT_THRESHOLD as DESKEW_THRESHOLD,
)

import os
import re
import sys
import glob
import json
import argparse

import numpy as np
import pymupdf as fitz
from PIL import Image
import cv2
import torch
import torch.nn as nn
import torch.nn.functional as F


def _safe_dilated_conv(self, x, dilation):
    """Drop-in replacement for doclayout_yolo's DilatedBlock.dilated_conv.

    The stock code does `bn = self.dcv.bn` and breaks on ultralytics>=8.3,
    which deletes the `bn` attribute during the auto-fuse that happens on
    `predict()`. This version tolerates a fused (bn folded into conv, `bn`
    set to Identity or deleted) or un-fused Conv.
    """
    conv = self.dcv.conv
    weight = conv.weight
    bias = conv.bias
    padding = dilation * (self.k // 2)
    out = F.conv2d(x, weight, bias, stride=1, padding=padding, dilation=dilation)
    bn = getattr(self.dcv, "bn", None)
    if bn is not None and not isinstance(bn, nn.Identity):
        out = bn(out)
    act = getattr(self.dcv, "act", None)
    if act is not None and not isinstance(act, nn.Identity):
        out = act(out)
    return out


# Monkeypatch the version-drift bug (doclayout_yolo 0.0.4 vs ultralytics 8.4.x).
try:
    from doclayout_yolo.nn.modules.g2l_crm import DilatedBlock
    DilatedBlock.dilated_conv = _safe_dilated_conv
except Exception:
    pass


# Default weights path (DocLayout-YOLO, from PDF-Extract-Kit 1.0 ModelScope repo).
from lib.user_config import weight_paths
DEFAULT_WEIGHTS = weight_paths()["layout_weight"]


def render_page(doc, pno, dpi, deskew_mode="auto",
                max_angle=DESKEW_MAX_ANGLE, threshold=DESKEW_THRESHOLD):
    """Render pdf page `pno` (0-based) at `dpi`; return (BGR ndarray, (W,H)).

    Delegates to the shared ``deskew.render_page`` so that figure
    bounding boxes live in the SAME coordinate space as the text/formula
    boxes produced by ``extract_book.py`` (both must use the identical
    deskew render, otherwise caption matching and the figure layer (E) breaks).
    """
    img_bgr, (W, H), _ = _deskew_render_page(
        doc, pno, dpi, mode=deskew_mode, max_angle=max_angle, threshold=threshold)
    return img_bgr, (W, H)


def load_ocr_text(json_path):
    """Load page_NNN.json text items (each has 'poly' + 'text'). Return list.

    page_NNN.json is a PageJson (OCR engine output, a dict with a "text"
    key) — NOT a FigureDetect list. Use the PageJson adapter, not
    FigureDetect, otherwise .load() of a dict returns [] and .get() fails.
    """
    if not json_path or not os.path.exists(json_path):
        return []
    try:
        data = PageJson.load(json_path).data
    except Exception:
        return []
    return data.get("text", []) or []


def center_of_poly(poly):
    poly = PageJson.flat_poly(poly)
    if len(poly) < 2 or len(poly) % 2:
        raise ValueError("无效 OCR 多边形")
    xs = poly[0::2]
    ys = poly[1::2]
    return (sum(xs) / len(xs), sum(ys) / len(ys))


def caption_text_for_bbox(ocr_items, bbox):
    """Reconstruct the caption string for a caption bbox from OCR text items
    whose center falls inside the bbox (coordinate spaces must match).

    🔴 y-only band: “FIGURE 10.17” and “Occupancy measurements …” share y but
    have disjoint x — a strict bbox would drop the description half. Union of
    label-line x0..x1 is too wide (swallows body text on other columns), so
    use the band’s y-range plus the caption label’s own x as a center."""
    if not bbox:
        return None
    x0, y0, x1, y1 = bbox
    parts = []
    for it in ocr_items:
        poly = it.get("poly")
        if not poly:
            continue
        cx, cy = center_of_poly(poly)
        if y0 <= cy <= y1:
            parts.append((cx, cy, it.get("text", "")))
    if not parts:
        return None
    # keep only items near the label’s x (or the whole band if no x center)
    xs = [p[0] for p in parts]
    mid = (x0 + x1) / 2.0 if x1 > x0 else (min(xs) + max(xs)) / 2.0
    span = max(x1 - x0, max(xs) - min(xs), 1.0)
    keep = [p for p in parts if abs(p[0] - mid) <= max(span, 200.0)]
    if not keep:
        keep = parts
    keep.sort(key=lambda t: t[1])
    return "".join(t for _, _, t in keep)


def _ocr_row_boxes(ocr_items, fig_labels, fig_components, fig_letter):
    """Join OCR items into reading-order lines; return label-bearing line bboxes.

    YOLO figure_caption class misses some display captions (large-caps
    “FIGURE 9.1” tables, letter-spaced “F I G U R E 10.17” below a multi-panel
    figure). Fall back to OCR lines that parse_fig_label recognizes so those
    real captions still pair with the crop above/below them."""
    items = []
    for it in ocr_items or []:
        poly = it.get("poly")
        t = it.get("text") or ""
        if not poly or not t.strip():
            continue
        xs, ys = poly[0::2], poly[1::2]
        items.append({
            "text": t,
            "x0": min(xs), "x1": max(xs),
            "y0": min(ys), "y1": max(ys),
            "cy": sum(ys) / len(ys),
        })
    if not items:
        return []
    items.sort(key=lambda r: (round(r["cy"], 1), r["x0"]))
    lines, cur = [], None
    for r in items:
        if cur is not None and abs(r["cy"] - cur["cy"]) <= 6:
            cur["x0"] = min(cur["x0"], r["x0"])
            cur["x1"] = max(cur["x1"], r["x1"])
            cur["y0"] = min(cur["y0"], r["y0"])
            cur["y1"] = max(cur["y1"], r["y1"])
            cur["cy"] = (cur["y0"] + cur["y1"]) / 2.0
            cur["text"] = (cur["text"] or "") + r["text"]
        else:
            if cur is not None:
                lines.append(cur)
            cur = dict(r)
    if cur is not None:
        lines.append(cur)
    boxes = []
    # Caption lines are short display strings, not body prose. Body lines like
    # “Let X denote the number of heads. Figure 9.1 gives …” also parse_fig_label
    # and must NOT be OCR-fallback candidates (they would steal the pair from
    # the real “FIGURE 9.1” line below the table). Reject: long lines, or any
    # line where the label match is NOT preceded only by the label word itself
    # (display captions start with FIGURE / 图 / …, body refs sit mid-sentence).
    for ln in lines:
        txt = ln["text"] or ""
        if len(txt.strip()) > 90:
            continue
        m = (build_fig_label_re(fig_labels, fig_components, fig_letter)
             .search(txt) if txt else None)
        if m is None:
            continue
        prefix = txt[:m.start()].strip()
        # allow OCR junk like “9.2 do(The numbers …” only if it is the caption
        # itself (short, starts with the label word); reject sentence prefixes.
        if prefix and not re.fullmatch(r"[A-Za-z图\s\.\-—–]*", prefix):
            continue
        if len(prefix) > 24:          # body prose before the label
            continue
        boxes.append([int(ln["x0"]), int(ln["y0"]), int(ln["x1"]), int(ln["y1"])])
    return boxes


# 章开页的**大号独占一行章号**（GTM/Springer 体例，如 Apostol p169 的 "8"、
# p261 的 "12"）会被 DocLayout-YOLO 以中等置信度（实测 0.49/0.53）框成插图，
# 于是笔记里凭空多出一张「未标号图」其实是章节序号本身。
_BARE_NUM_LINE_RE = re.compile(r"^\s*[0-9]{1,3}\s*\.?\s*$")


def is_display_numeral_box(ocr_items, box, page_h):
    """True 表示该「图」框其实就是开页章号数字，不是插图。

    判据四条全中才算（缺一即放行，宁可留图不误删）：
      ① 框内**恰好一个** OCR 文本块；
      ② 该块文本恰为一个 1-3 位数字（4 位以上如照片里的年份 "2024" 不算）；
      ③ 该块面积 ≥ 框面积的 50%，即「框就是这个数字本身」。
         🔴 实测教训：Apostol p70 的 Figure 3.1（qd 点阵图）框内只剩一个孤立坐标
         数字（其余标签走公式通道），①② 都过而图是真的；加上 ③ 后该块仅占框
         面积 0.2%，正确放行。
      ④ 框心位于页面上部（章号在标题带内）。
    """
    if not ocr_items or not page_h or not box:
        return False
    x0, y0, x1, y1 = box
    box_area = max(1.0, (x1 - x0) * (y1 - y0))
    inside = []
    for it in ocr_items:
        poly = it.get("poly")
        if not poly:
            continue
        cx, cy = center_of_poly(poly)
        if x0 <= cx <= x1 and y0 <= cy <= y1:
            inside.append(it)
    if len(inside) != 1:
        return False
    txt = (inside[0].get("text") or "").strip()
    if not _BARE_NUM_LINE_RE.match(txt):
        return False
    poly = inside[0]["poly"]
    blk_area = max(1.0, (max(poly[0::2]) - min(poly[0::2]))
                   * (max(poly[1::2]) - min(poly[1::2])))
    if blk_area / box_area < 0.5:
        return False
    return (y0 + y1) / 2.0 < 0.25 * page_h


# Figure-label prefixes are BOOK-SPECIFIC — each book declares its OWN
# convention in the `ordinal` Figure group (name = prefix list, type -> depth =
# component count); see config/verify_config/verify_config.md.  The detection
# reads it through lib.figure_io.load_fig_labels / build_fig_label_re so it
# honors the book's actual Figure / 图 / Fig. numbering, NOT a hardcoded list.


def parse_fig_label(text, labels=None, components=2, letter_ch=False):
    """Extract the sequential number after a figure-label prefix in `text`.

    The prefix list is BOOK-SPECIFIC (the `ordinal` Figure group's `name`; derived
    via lib.figure_io.load_fig_labels); when `labels` is None the default prefix
    set is used. `components` (1–3) controls how many number segments a label may
    have — derived from the Figure group's `type` (-> ORDINAL_DEPTH = `depth`),
    see lib.figure_io.build_fig_label_re. Returns the number string
    (e.g. "5.1") or None.

    A label is recognized only when it precedes a *sequential* number of the
    configured segment count; with components=2 a bare "3" is NOT a figure label,
    which keeps body text like "equation 3" from being mistaken for a caption.
    Books with a global-integer figure sequence (Kreyszig, components=1) DO accept
    a bare integer ("Fig. 23" -> "23") because the required "Fig." prefix already
    disambiguates it from "equation 3".

    🔴 `letter_ch`（2026-10-19）：True 时首分量为字母（附录 `Figure B.1`）。
    """
    if not text:
        return None
    if labels is None:
        labels = FIGURE_LABELS_DEFAULT
    m = build_fig_label_re(labels, components, letter_ch).search(text)
    return fig_label_from_match(m)


def load_chapter_map(out_dir):
    """Load chapter_map.json (int chapter -> {start,end,...}) if present.
    Supports two formats:
      1. Flat dict: {"1": {"start": 1, "end": 30, ...}, "2": ...}
      2. Nested list: {"chapters": [{"num": 1, "start": 17, "end": 72, ...}, ...]}
    """
    p = os.path.join(out_dir, "chapter_map.json")
    if os.path.exists(p):
        try:
            raw = PageJson.load(p).data
            chapters = raw.get("chapters")
            if chapters is not None:
                # accept both "start"/"end" and "start_page"/"end_page" keys
                def _se(ch):
                    return (ch.get("start") or ch.get("start_page"),
                            ch.get("end") or ch.get("end_page"))
                return {(ch.get("num") if ch.get("num") is not None else ch.get("ch")):
                        {"start": _se(ch)[0], "end": _se(ch)[1]}
                        for ch in chapters}
            # flat dict: keys may be int-like ("1","2") or appendix letters
            # ("A","B") — keep letters as-is (chapter_for_page passes them
            # through); only int() the numeric ones.
            out = {}
            for k, v in raw.items():
                try:
                    out[int(k)] = v
                except (TypeError, ValueError):
                    out[k] = v
            return out
        except Exception:
            return None
    return None


def chapter_for_page(pno, chap_map):
    """Return chapter number (1-based) for a 1-based page, or 0 if outside all ranges.

    🔴 根因修复（Evans 附录 B/C 错挂）：旧实现按 dict 迭代顺序返回**第一个**覆盖该页
    的章，于是章区间一旦重叠（附录边界 OCR 校正前后、或夹页归属歧义），结果随插入
    顺序漂移——一张实际属于附录 C 的图会被判给附录 B。现在收集**所有**覆盖该页的章，
    取**区间最窄**的那个（最具体、最贴近图实际所在的小节），再按「起点靠后 → 章键
    字典序」稳定打破平局。非重叠章集下只有唯一命中，返回值与旧行为逐字一致（零回归）；
    仅在存在重叠时给出确定答案，而不是赌迭代顺序。"""
    if not chap_map:
        return 0
    best_ch = None
    best_key = None
    for ch, info in chap_map.items():
        if ch is None:
            continue
        s = info.get("start")
        e = info.get("end")
        if s and e and s <= pno <= e:
            # (区间宽度, -起点, 章键) 最小 = 最窄区间优先，同宽取起点更靠后者，再按章键稳定
            key = (e - s, -s, str(ch))
            if best_key is None or key < best_key:
                best_key, best_ch = key, ch
    if best_ch is None:
        return 0
    try:
        return int(best_ch)
    except (TypeError, ValueError):
        return best_ch   # appendix letter chapter ("A") — pass through


def load_layout_model(weights, device):
    """Load DocLayout-YOLO. Prefer doclayout_yolo.YOLOv10 (handles dict output);
    fall back to ultralytics.YOLO if unavailable."""
    model = None
    loader = None
    try:
        from doclayout_yolo import YOLOv10
        model = YOLOv10(weights)
        loader = "doclayout_yolo.YOLOv10"
    except Exception as e:
        from ultralytics import YOLO
        model = YOLO(weights)
        loader = f"ultralytics.YOLO(fallback:{e})"
    if model is None:
        raise RuntimeError("failed to load layout model (loader=%s)" % loader)
    return model, loader


def detect_on_page(model, arr, W, H, conf, imgsz, device, fig_id, cap_id):
    """Return (figs, caps) lists; each item [x0,y0,x1,y1,conf] in 200-DPI px."""
    res = model.predict(arr, imgsz=imgsz, conf=conf, device=device, verbose=False)[0]
    boxes = res.boxes
    figs, caps = [], []
    for i in range(len(boxes)):
        cls = int(boxes.cls[i])
        c = float(boxes.conf[i])
        x0, y0, x1, y1 = [int(v) for v in boxes.xyxy[i].tolist()]
        x0, y0 = max(0, x0), max(0, y0)
        x1, y1 = min(W, x1), min(H, y1)
        if cls == fig_id:
            figs.append([x0, y0, x1, y1, c])
        elif cls == cap_id:
            caps.append([x0, y0, x1, y1, c])
    return figs, caps


_FIG_CTX_CACHE = {}


def _fig_ctx_for_ch(out_dir, ch):
    """(labels, components, letter_ch) for chapter `ch`, memoized per (dir, ch).

    🔴 附录/补篇可用**字母章位**图号（`Figure B.1`），与正文 `Figure 3.1` 形态不同；
    不按章解析就会拿正文的数字核去套附录图题，一条也认不出 —— 连带后果是
    「有标号才合并 caption」判据恒假，附录图注不会被裁进图里。
    """
    key = (out_dir, str(ch))
    hit = _FIG_CTX_CACHE.get(key)
    if hit is None:
        hit = (load_fig_labels(out_dir, ch),
               load_fig_components(out_dir, ch),
               load_fig_letter_ch(out_dir, ch))
        _FIG_CTX_CACHE[key] = hit
    return hit


def process_page(model, arr, W, H, ocr_items, fig_id, cap_id, ch, pno,
                 fig_dir, conf, imgsz, device, fig_labels=None, fig_components=2,
                 out_dir=None, fig_letter=False):
    """Detect + crop figures on one page (DETECTION ONLY: positional names, no
    semantic label yet). Returns (entries, md_lines).

    Caption handling: a figure whose paired caption carries a sequential label
    (图 X.X / Fig X.X, see parse_fig_label) is cropped TOGETHER with its caption
    (label + following description text) as one image. A figure whose caption
    has no sequential label — or has no caption at all — is cropped alone.
    """
    if out_dir is not None:
        # 按本章所属配置段解析图号体例（正文 / 附录 / 补篇可各立一体例）
        fig_labels, fig_components, fig_letter = _fig_ctx_for_ch(out_dir, ch)
    figs, caps = detect_on_page(model, arr, W, H, conf, imgsz, device, fig_id, cap_id)
    entries, md_lines = [], []
    fi = 0
    for (x0, y0, x1, y1, confg) in figs:
        # 开页大号章号不是插图（见 is_display_numeral_box）
        if is_display_numeral_box(ocr_items, (x0, y0, x1, y1), H):
            md_lines.append(f"- 图(判为开页章号数字, 忽略, p{pno}, bbox=({x0},{y0},{x1},{y1}))")
            continue
        fi += 1
        # pair with nearest caption (by center distance, vertical-weighted) so
        # the captions text can be matched at assignment time
        cap_txt = None
        best = None
        best_d = 1e18
        cx = (x0 + x1) / 2
        cy = (y0 + y1) / 2
        for c in caps:
            ccx = (c[0] + c[2]) / 2
            ccy = (c[1] + c[3]) / 2
            d = abs(ccy - cy) + 0.5 * abs(ccx - cx)
            if d < best_d:
                best_d, best = d, c
        # YOLO caption class sometimes misses display captions (FIGURE 9.1
        # tables / F I G U R E 10.17 under a multi-panel figure). Pair those
        # from OCR label-bearing lines; existing YOLO pairs are left alone.
        if best is None:
            for c in _ocr_row_boxes(ocr_items, fig_labels, fig_components,
                                    fig_letter):
                ccx = (c[0] + c[2]) / 2
                ccy = (c[1] + c[3]) / 2
                d = abs(ccy - cy) + 0.5 * abs(ccx - cx)
                if d < best_d:
                    best_d, best = d, c
        cap_txt = caption_text_for_bbox(ocr_items, best[:4]) if best else None

        # YOLO caption class sometimes splits “FIGURE 10.17” from its description
        # line (adjacent but disjoint x). Rebuild “FIGURE …description…” from
        # the same y-band so assign_figures sees a full caption.
        if cap_txt and parse_fig_label(cap_txt, fig_labels, fig_components,
                                       fig_letter) is None and best is not None:
            band = caption_text_for_bbox(
                ocr_items,
                [best[0] - 200, best[1] - 2, best[2] + 400, best[3] + 2])
            if band and parse_fig_label(band, fig_labels, fig_components,
                                        fig_letter) is not None:
                cap_txt = band

        # Does the paired caption carry a sequential label (图 X.X / Fig X.X)?
        # If yes, crop the figure + its caption (label + description) as ONE
        # image; otherwise crop the figure alone. This is the required
        # "include caption iff it has a label" logic.
        has_label = (bool(cap_txt) and parse_fig_label(
            cap_txt, fig_labels, fig_components, fig_letter) is not None)

        # Crop region: figure box by default; extend to include the caption
        # (union of figure + caption boxes) only when a labeled caption exists.
        # 🔴 Only a *nearby* labeled caption belongs in the union: a multi-panel
        # figure box may already include a mid-page caption, and a later
        # figure’s caption sits inside that box’s y-span — without this guard
        # crop10.17 swallowed “Occupancy measurements …” and lost Figure 10.17.
        cx0, cy0, cx1, cy1 = x0, y0, x1, y1
        if best is not None and has_label:
            bccy = (best[1] + best[3]) / 2.0
            bccx = (best[0] + best[2]) / 2.0
            near = (bccy >= y0 - 80 and bccy <= y1 + 120
                    and bccx >= x0 - 40 and bccx <= x1 + 40)
            if near:
                cx0 = min(x0, best[0]); cy0 = min(y0, best[1])
                cx1 = max(x1, best[2]); cy1 = max(y1, best[3])
        # OCR-line fallback boxes are int(); YOLO boxes are int already.
        cx0, cy0, cx1, cy1 = (int(round(v)) for v in (cx0, cy0, cx1, cy1))

        crop = arr[cy0:cy1, cx0:cx1]
        if crop.size == 0:
            continue
        # positional / random name — NO 图X.X.X yet (assignment phase does that)
        fname = f"det_p{pno:03d}_{fi:02d}.png"
        fpath = os.path.join(fig_dir, fname)
        # NOTE: cv2.imwrite fails SILENTLY (returns False, no exception) on
        # Windows paths with non-ASCII chars and on some array layouts, which
        # would leave a dangling detection entry with no crop file. Prefer PIL
        # (BGR->RGB via contiguous copy), verify the file was actually written,
        # and only then append the entry. If BOTH writers fail, skip the entry
        # so figure_index never references a non-existent crop.
        import numpy as _np
        _written = False
        try:
            from PIL import Image as _PILImage
            _PILImage.fromarray(_np.ascontiguousarray(crop[:, :, ::-1])).save(fpath)
            _written = os.path.exists(fpath)
        except Exception:
            _written = False
        if not _written:
            try:
                import cv2 as _cv2
                if _cv2.imwrite(fpath, _np.ascontiguousarray(crop)):
                    _written = os.path.exists(fpath)
            except Exception:
                _written = False
        if not _written:
            # crop could not be persisted — drop the entry rather than leave a
            # phantom detection (the figure can be re-detected on a re-run).
            md_lines.append(f"- 图(检测跳过, p{pno}, 裁图写入失败)")
            continue
        entries.append({
            "chapter": ch,
            "page": pno,
            "det_id": f"p{pno}_{fi}",
            "fig_idx": fi,
            "label": None,                 # filled by assign_figures.py
            "bbox": [cx0, cy0, cx1, cy1],  # figure box, or figure+caption if labeled
            "conf": round(confg, 3),
            "file": f"figure/{fname}",
            "cap_text": cap_txt,          # raw caption OCR, used at assignment
            "source": "detect",
        })
        md_lines.append(f"- 图(检测, p{pno}, 未命名)：![fig](figure/{fname})")
    return entries, md_lines


def _write_detect(out_dir, entries, md_lines):
    figure_detect.FigureDetect(data=entries).dump(os.path.join(out_dir, "figure_detect.json"))
    with open(os.path.join(out_dir, "figure_detect.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md_lines) + "\n")


def detected_pages_set(out_dir):
    """Return a set of 1-based page numbers that have been detected in figure_detect.json."""
    dp = os.path.join(out_dir, "figure_detect.json")
    if not os.path.exists(dp):
        return set()
    try:
        entries = figure_detect.FigureDetect.load(dp).data
        return {e["page"] for e in entries}
    except Exception:
        return set()


def detect_pages_range(pdf_path, out_dir, start, end, model=None,
                       weights=DEFAULT_WEIGHTS, dpi=200, conf=0.25,
                       imgsz=1280, device="0", chap_map=None, deskew="auto"):
    """Incremental detection on pages start..end (1-based), appending to
    existing figure_detect.json.

    Unlike run_full_book() which overwrites, this function is designed for
    per-batch incremental use.  It loads the layout model if not provided,
    renders each page, detects figures, assigns chapters via chapter_map,
    and merges new entries into figure_detect.json without disturbing
    previously detected pages.

    Returns (model, new_entries) — pass model back on subsequent calls to
    keep the model resident in VRAM across batches.
    """
    fig_dir = figure_dir(out_dir)      # 书根 figure/（2026-09-01 起与总结 md 同级）
    os.makedirs(fig_dir, exist_ok=True)

    if model is None:
        model, _ = load_layout_model(weights, device)

    names = model.names
    fig_id = next((k for k, v in names.items() if str(v).lower() == "figure"), 3)
    cap_id = next((k for k, v in names.items() if str(v).lower() == "figure_caption"), 4)

    if chap_map is None:
        chap_map = load_chapter_map(out_dir)
    fig_labels = load_fig_labels(out_dir)
    fig_components = load_fig_components(out_dir)

    doc = fitz.open(pdf_path)
    new_entries = []
    for pno in range(start, end + 1):
        arr, (W, H) = render_page(doc, pno - 1, dpi, deskew_mode=deskew)
        json_path = os.path.join(out_dir, f"page_{pno:03d}.json")
        ocr_items = load_ocr_text(json_path)
        ch = chapter_for_page(pno, chap_map)
        e, _ = process_page(model, arr, W, H, ocr_items, fig_id, cap_id,
                            ch, pno, fig_dir, conf, imgsz, device, fig_labels,
                            fig_components, out_dir=out_dir)
        new_entries += e
    doc.close()

    # Merge: append new entries to existing figure_detect.json
    dp = os.path.join(out_dir, "figure_detect.json")
    existing = []
    if os.path.exists(dp):
        try:
            existing = figure_detect.FigureDetect.load(dp).data
        except Exception as _e:
            # 🔴 下面 merged = existing + new_entries 会覆盖写回同一文件；
            # 读失败降级成 [] 会永久丢掉历史图检测条目（同 apply_manual_figures）。
            raise RuntimeError(
                "[extract_figures] figure_detect.json 读取/解析失败，拒绝以空账本"
                "覆盖写回: %s (%r)" % (dp, _e)) from _e
    merged = existing + new_entries
    figure_detect.FigureDetect(data=merged).dump(dp)

    return model, new_entries


def run_full_book(pdf_path, out_dir, weights=DEFAULT_WEIGHTS,
                  dpi=200, conf=0.25, imgsz=1280, device="0", deskew="auto"):
    """Detection phase: detect figures on every page (1..N), assign chapter via
    chapter_map.json (pages outside any range -> ch 0), write one global
    figure_detect.json. Detection crops get positional names det_pNNN_KK.png;
    NO semantic 图X.X.X name is assigned here (that is assign_figures.py)."""
    fig_dir = figure_dir(out_dir)      # 书根 figure/（2026-09-01 起与总结 md 同级）
    os.makedirs(fig_dir, exist_ok=True)
    # remove previous DETECTION artefacts (keep any chNN_* assigned/manual crops)
    for old in glob.glob(os.path.join(glob.escape(fig_dir), "det_*.png")):
        try:
            os.remove(old)
        except OSError:
            pass
    dp = os.path.join(out_dir, "figure_detect.json")
    if os.path.exists(dp):
        try:
            os.remove(dp)
        except OSError:
            pass

    model, loader = load_layout_model(weights, device)
    names = model.names
    fig_id = next((k for k, v in names.items() if str(v).lower() == "figure"), 3)
    cap_id = next((k for k, v in names.items() if str(v).lower() == "figure_caption"), 4)
    print(f"[info] loader={loader}; figure class id={fig_id}, figure_caption id={cap_id}; names={names}")

    chap_map = load_chapter_map(out_dir)
    fig_labels = load_fig_labels(out_dir)
    fig_components = load_fig_components(out_dir)
    doc = fitz.open(pdf_path)
    total = doc.page_count
    all_entries, all_md = [], []
    for pno in range(1, total + 1):
        arr, (W, H) = render_page(doc, pno - 1, dpi, deskew_mode=deskew)
        json_path = os.path.join(out_dir, f"page_{pno:03d}.json")
        ocr_items = load_ocr_text(json_path)
        ch = chapter_for_page(pno, chap_map)
        e, md = process_page(model, arr, W, H, ocr_items, fig_id, cap_id,
                             ch, pno, fig_dir, conf, imgsz, device, fig_labels,
                             fig_components, out_dir=out_dir)
        all_entries += e
        all_md += md
        if pno % 20 == 0 or pno == total:
            print(f"  figure detect pages {pno}/{total}: {len(all_entries)} crops so far")
    doc.close()
    _write_detect(out_dir, all_entries, all_md)
    print(f"[done] saved {len(all_entries)} detection crops to {fig_dir} (positional names)")
    print(f"[done] detection store -> {os.path.join(out_dir, 'figure_detect.json')}")
    print(f"[next] run assign_figures.py to name figures (图X.X.X) at summary time")
    return all_entries


def run_chapter(pdf_path, out_dir, ch, start, end, weights=DEFAULT_WEIGHTS,
                dpi=200, conf=0.25, imgsz=1280, device="0", deskew="auto"):
    """Re-detect a single chapter's pages; merge into the existing global
    figure_detect.json and remove this chapter's previously-saved det crops
    (by page range) first."""
    fig_dir = figure_dir(out_dir)      # 书根 figure/（2026-09-01 起与总结 md 同级）
    os.makedirs(fig_dir, exist_ok=True)
    # remove this chapter's old det crops (named det_p{PAGE}_{IDX}.png)
    for old in glob.glob(os.path.join(glob.escape(fig_dir), "det_*.png")):
        try:
            base = os.path.basename(old)
            # det_p{page}_{idx}.png -> page = int after 'det_p'
            pg = int(base[len("det_p"):].split("_")[0])
            if start <= pg <= end:
                os.remove(old)
        except (ValueError, IndexError):
            pass

    model, loader = load_layout_model(weights, device)
    names = model.names
    fig_id = next((k for k, v in names.items() if str(v).lower() == "figure"), 3)
    cap_id = next((k for k, v in names.items() if str(v).lower() == "figure_caption"), 4)
    print(f"[info] loader={loader}; chapter={ch} pages {start}..{end}")
    fig_labels = load_fig_labels(out_dir)
    fig_components = load_fig_components(out_dir)

    doc = fitz.open(pdf_path)
    entries, md = [], []
    for pno in range(start, end + 1):
        arr, (W, H) = render_page(doc, pno - 1, dpi, deskew_mode=deskew)
        json_path = os.path.join(out_dir, f"page_{pno:03d}.json")
        ocr_items = load_ocr_text(json_path)
        e, m = process_page(model, arr, W, H, ocr_items, fig_id, cap_id,
                            ch, pno, fig_dir, conf, imgsz, device, fig_labels,
                            fig_components, out_dir=out_dir)
        entries += e
        md += m
    doc.close()

    # merge: drop existing det entries for this chapter, append new
    dp = os.path.join(out_dir, "figure_detect.json")
    existing = []
    if os.path.exists(dp):
        try:
            existing = figure_detect.FigureDetect.load(dp).data
        except Exception as _e:
            # 🔴 下面 merged = existing + new_entries 会覆盖写回同一文件；
            # 读失败降级成 [] 会永久丢掉历史图检测条目（同 apply_manual_figures）。
            raise RuntimeError(
                "[extract_figures] figure_detect.json 读取/解析失败，拒绝以空账本"
                "覆盖写回: %s (%r)" % (dp, _e)) from _e
    existing = [e for e in existing if e.get("chapter") != ch]
    merged = existing + entries
    _write_detect(out_dir, merged, [])  # md_lines only meaningful for full-book
    print(f"[done] chapter {ch}: {len(entries)} detection crops; detection store now {len(merged)} entries")
    return entries


def _find_pdf(out_dir):
    """Auto-discover PDF from _extract parent directory."""
    parent = os.path.dirname(os.path.abspath(out_dir))
    for f in sorted(os.listdir(parent)):
        if f.lower().endswith(".pdf"):
            return os.path.join(parent, f)
    return None


def main():
    ap = argparse.ArgumentParser(description="Figure DETECTION (DocLayout-YOLO) — positional names, no 图X.X.X yet")
    ap.add_argument("pdf_path", nargs="?",
                    help="path to PDF (optional if --out given; auto-discovered from _extract parent)")
    ap.add_argument("--out", required=True, help="chapter extract dir (contains page_NNN.json)")
    ap.add_argument("--book", action="store_true",
                    help="full-book mode: detect figures on ALL pages, chapter via chapter_map.json")
    ap.add_argument("--ch", type=int, help="chapter number (single-chapter mode)")
    ap.add_argument("--start", type=int, help="1-based json page number (start, inclusive)")
    ap.add_argument("--end", type=int, help="1-based json page number (end, inclusive)")
    ap.add_argument("--dpi", type=int, default=200)
    ap.add_argument("--conf", type=float, default=0.25)
    ap.add_argument("--imgsz", type=int, default=1280)
    ap.add_argument("--device", default="0")
    ap.add_argument("--weights", default=DEFAULT_WEIGHTS)
    args = ap.parse_args()

    pdf_path = args.pdf_path
    if not pdf_path:
        pdf_path = _find_pdf(args.out)
        if not pdf_path:
            print("ERROR: no pdf_path argument and could not auto-discover PDF in parent of --out")
            sys.exit(2)
        print(f"[auto] discovered PDF: {pdf_path}")

    if args.book:
        run_full_book(pdf_path, args.out, args.weights, args.dpi,
                      args.conf, args.imgsz, args.device)
    else:
        if not (args.ch and args.start and args.end):
            print("ERROR: provide --book, OR --ch/--start/--end (single chapter)")
            sys.exit(2)
        run_chapter(pdf_path, args.out, args.ch, args.start, args.end,
                    args.weights, args.dpi, args.conf, args.imgsz, args.device)


if __name__ == "__main__":
    main()
