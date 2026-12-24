#!/usr/bin/env python3
"""mm_repair_apply.py — 把 agent 的多模态补全写回 page_*.json。

读取:
    <extract_dir>/_mm_repair/manifest.json   （由 mm_repair_audit.py 生成）
    <extract_dir>/_mm_repair/repairs.json     （由 agent 视觉补全后写出）

repairs.json 格式:
{
  "corrections": {
     "001": { "text:3": "修正后的文本", "formula:0": "修正后的 LaTeX" },
     ...
  },
  "ok": {
     "001": ["text:5", "formula:2"],   // agent 确认 OCR 正确、无需改的条目
     ...
  },
  "to_structured": {
     "001": { "text:9": "x^2 + y^2 = r^2" },   // 字符串：整行即一个公式
     "002": { "text:3": [                        // 分段列表：一行拆成 文本+公式+文本
               {"type":"text","text":"("},
               {"type":"formula","latex":"k = 0,1,\\dots,n"},
               {"type":"text","text":")"} ] },
     ...
  },
  "unavailable": {                        // 经多轮视觉审读仍不可恢复（纯 OCR 噪声 / 严重乱码）
     "091": ["text:23", "formula:4"],     // 形态同 ok：按页归集的条目键列表
     ...
  }
}

对 corrections: 把 text[].text / formulas[].latex 改为正确值，
  设 mm_repaired=true，原值存入 text_ocr / latex_ocr。
对 ok: 设 mm_reviewed=true（值不变，避免下一轮重复送审）。
对 unavailable: 条目经多轮视觉审读仍不可恢复（纯 OCR 噪声 / 严重乱码）→ 设 per-entry
  mm_unavailable=true + 页级 data["MM_UNAVAILABLE"]=true + manifest 该条目 resolved=true
  （闸门放行）。下游 dump_chapter_ocr.py 会跳过 mm_unavailable 条目，不污染内容。
  🔴 不可恢复必须诚实标 unavailable，绝不强行编造修正值。
对 to_structured: 把被 OCR 误判为文本的整行（或整行中的一段）公式，转成 formulas[]
  的新 item，设 mm_converted=true；随后**删除原 text 项**（不保留低置信原 OCR
  文本，不存 text_ocr）。

  to_structured 的值支持两种形态：
    (a) 字符串：整行即一个公式（旧行为），用该 text 的 poly 求包围盒作 bbox。
    (b) 分段列表：整行其实是「文本 + 公式 + 文本 + …」交错，例如
          [{"type":"text","text":"("},
           {"type":"formula","latex":"k = 0,1,\\dots,n"},
           {"type":"text","text":")"}]
        此时把整行 x 区间按各段权重切成子区间，文本段回填 text[]（带子 poly）、
        公式段按 (y,x) 顺序插入 formulas[]，从而**保留行内阅读顺序**，而非把整
        行压成单一公式或追加到 formulas 末尾。原 text 项被这些段整体替代/删除。

  单字符串形态回写后 summary 按正常公式渲染 mm_converted 项即可；分段形态下
  行内文本与公式均带正确 (y,x)，下游按 (page,poly_y) 合并时顺序自然正确。

  反向（公式→文本）：若 MFD 把一条纯文本误判为公式，agent 在 to_structured 里
  对该 formula:<i> 写同样的两种形态；apply 会把公式项从 formulas[] 移除、按
  (y,x) 插回对应 text[] 项（设 mm_converted=true），从而把误判公式还原为文本。
  分段列表中若同时含 formula 段，则文本段转回 text[]、公式段保留为原公式项的 latex。
回写 page_NNN.json，并更新 manifest 中对应条目的 resolved=true。

用法:
    python mm_repair_apply.py <extract_dir> [--dry]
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
import repairs
import mm_repair_manifest
from page_json import PageJson
from lib.extraction_state import check_audit_run

import sys, os, json, argparse, glob, time
sys.stdout.reconfigure(encoding="utf-8")

REPAIR_DIRNAME = "_mm_repair"


def poly_to_bbox(poly):
    """把 OCR 的 poly（[[x,y],...] 或扁平 [x0,y0,x1,y1,...]）转成 [x0,y0,x1,y1] 包围盒。"""
    if not poly:
        return [0, 0, 0, 0]
    if isinstance(poly[0], (list, tuple)):
        pts = poly
    else:
        pts = [[poly[i], poly[i + 1]] for i in range(0, len(poly) - 1, 2)]
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return [min(xs), min(ys), max(xs), max(ys)]


def insert_formula_by_position(formulas, new_f):
    """把新公式按 (y, x) 顺序插入 formulas[]，保证阅读顺序（而非追加到末尾）。"""
    b = new_f.get("bbox") or [0, 0, 0, 0]
    y = b[1] if len(b) >= 2 else 0
    x = b[0] if len(b) >= 1 else 0
    lo, hi = 0, len(formulas)
    while lo < hi:
        mid = (lo + hi) // 2
        mb = formulas[mid].get("bbox") or [0, 0, 0, 0]
        my = mb[1] if len(mb) >= 2 else 0
        mx = mb[0] if len(mb) >= 1 else 0
        if (my, mx) < (y, x):
            lo = mid + 1
        else:
            hi = mid
    formulas.insert(lo, new_f)


def route_misfiled_segments(corr, tf_map, key, log=None):
    """把误投进 ``corrections`` 的非字符串值改道到 ``to_structured``，返回是否改道。

    分段列表（``[{"type":"text",...},{"type":"formula",...}]``）的归宿是
    ``to_structured`` —— 只有那条路径会把一段行拆成 text[]/formulas[] 新条目。
    代理把它写在 ``corrections`` 里时，原样落盘会让 ``page_*.json`` 的
    ``text`` / ``latex`` 字段变成 **list**，而所有按字符串消费页 JSON 的读取方
    （``build_chapter_map`` 的页行扫描、``scan_skeleton``、``dump_chapter_ocr``）
    当场崩（Evans《PDE》实测：p274 text:7 / p276 text:16 让 chapter_map 构建
    AttributeError）。改道后的语义与代理本意一致，故不丢弃内容、只纠投递口。
    """
    val = corr.get(key)
    if key not in corr or isinstance(val, str):
        return False
    tf_map[key] = corr.pop(key)
    if log is not None:
        log.append(f"  [FORMAT] {key}: 非字符串写在 corrections → 按 to_structured 处理")
    return True


def valid_replacement(value):
    """Reject the entire replacement if even one segment would erase content."""
    if isinstance(value, str):
        return bool(value.strip())
    if not isinstance(value, list) or not value:
        return False
    for segment in value:
        if not isinstance(segment, dict) or segment.get("type") not in ("text", "formula"):
            return False
        field = "text" if segment["type"] == "text" else "latex"
        content = segment.get(field)
        if not isinstance(content, str) or not content.strip():
            return False
    return True


def bbox_to_poly(bbox):
    """把 [x0,y0,x1,y1] 包围盒转成 OCR 的 poly（4 角点扁平 [x0,y0,x1,y0,x1,y1,x0,y1]）。"""
    if not bbox or len(bbox) < 4:
        return [0, 0, 0, 0, 0, 0, 0, 0]
    x0, y0, x1, y1 = bbox[0], bbox[1], bbox[2], bbox[3]
    return [x0, y0, x1, y0, x1, y1, x0, y1]


def insert_text_by_position(texts, new_t):
    """把新 text 按 (y, x) 顺序插入 text[]，保证阅读顺序（与 insert_formula_by_position 对称）。"""
    b = poly_to_bbox(new_t.get("poly")) if new_t.get("poly") else [0, 0, 0, 0]
    y, x = b[1], b[0]
    lo, hi = 0, len(texts)
    while lo < hi:
        mid = (lo + hi) // 2
        mb = poly_to_bbox(texts[mid].get("poly")) if texts[mid].get("poly") else [0, 0, 0, 0]
        my, mx = mb[1], mb[0]
        if (my, mx) < (y, x):
            lo = mid + 1
        else:
            hi = mid
    texts.insert(lo, new_t)


def open_verdict_gate(mm_dir):
    """Refuse to apply while the merge reported unruled manifest/mode-B entries.

    data/repairs/repairs.py (检测趟) writes _merge_report.json; this趟 (修复趟)
    reads the SAME file instead of re-implementing the predicate.  An unruled
    mode-B `ok` is not a confirmation — it only says the embedded text layer
    matches our own OCR, and apply would still stamp it mm_reviewed.
    Books that never ran the merging step have no report file and pass.
    """
    path = os.path.join(mm_dir, "_merge_report.json")
    if not os.path.isfile(path):
        return True, ""
    try:
        rep = json.load(open(path, encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        return False, "MM_APPLY: _merge_report.json unreadable (%s) — re-run the merge" % exc
    open_q = {k: len(rep.get(k) or []) for k in
              ("missing", "base_unreviewed", "base_unrevisited")}
    bad = {k: n for k, n in open_q.items() if n}
    if bad or rep.get("collisions"):
        return False, ("MM_APPLY: merge left %s (+%d collision(s)) — repairs.json on disk is "
                       "STALE; settle these with a visual wave, re-merge, then apply."
                       % (open_q, len(rep.get("collisions") or [])))
    return True, ""


def apply(extract_dir, dry=False, repairs_path=None):
    mm_dir = os.path.join(extract_dir, REPAIR_DIRNAME)
    manifest_path = os.path.join(mm_dir, "manifest.json")
    default_repairs = Path(mm_dir) / "repairs.json"
    if repairs_path is None:
        repairs_path = default_repairs
    using_default = Path(repairs_path).resolve() == default_repairs.resolve()
    if not os.path.isfile(manifest_path):
        print("MM_APPLY: no manifest.json — run mm_repair_audit.py first")
        return 1
    if not os.path.isfile(repairs_path):
        print("MM_APPLY: no repairs.json — agent must produce it first (or it's empty)")
        return 1
    allowed, why = open_verdict_gate(mm_dir)
    if not allowed:
        print(why)
        return 1

    manifest = mm_repair_manifest.MmRepairManifest.load(manifest_path).data
    try:
        check_audit_run(extract_dir, manifest)
    except (ValueError, AttributeError, OSError) as exc:
        print(f"MM_APPLY: {exc}")
        return 1
    rep = repairs.Repairs.load(repairs_path).to_dict()
    # 归一化 part 文件的页码键为零填充 3 位（"71" -> "071"），与 manifest 键一致，
    # 否则 <100 页的 corrections/ok/to_structured 会因键不匹配被静默丢弃（Bug 2026-08-17）。
    _norm = lambda d: {f"{int(p):03d}": v for p, v in (d or {}).items()}
    corrections = _norm(rep.get("corrections"))
    ok = _norm(rep.get("ok"))
    to_structured = _norm(rep.get("to_structured"))
    unavailable = _norm(rep.get("unavailable"))

    applied = 0
    reviewed = 0
    converted = 0
    converted_text = 0
    log = []
    writes = []

    for pstr, page_info in manifest.get("pages", {}).items():
        pno = int(pstr)
        pf = os.path.join(extract_dir, f"page_{pno:03d}.json")
        if not os.path.isfile(pf):
            print(f"MM_APPLY: 缺少清单页 {pf}，未写入")
            return 1
        data = PageJson.load(pf).data
        texts = data.get("text", [])
        formulas = data.get("formulas", [])
        changed = False

        corr = corrections.get(pstr, {})
        ok_set = set(ok.get(pstr, []))
        tf_map = to_structured.get(pstr, {})
        unavail_set = set(unavailable.get(pstr, []))
        to_delete = []  # 本页待删除的 text 索引（整行转成单个公式，无文本段）
        text_replacements = {}  # idx -> [新 text 段 dict]，整行拆成多段时替代原项
        to_delete_formula = []  # 本页待删除的 formula 索引（整条误判、实际是纯文本）
        text_insertions = []  # 公式→文本 转换产生的新 text 项（按阅读顺序插回）
        formula_insertions = []  # text→公式 转换产生的新 formula 项（按 (y,x) 插入，loop 外统一落盘）

        for e in page_info.get("entries", []):
            # 幂等护栏：manifest 已 resolved 的条目（含 to_structured 插入/删除后的索引偏移）
            # 一律跳过，杜绝重跑时把相邻元素当原条目二次转换/写错位置。
            if e.get("resolved") is True:
                continue
            key = e["key"]
            kind = e["type"]
            idx = e["index"]
            blocks = texts if kind == "text" else formulas
            field = "text" if kind == "text" else "latex"
            if (kind not in ("text", "formula") or type(idx) is not int
                    or key != f"{kind}:{idx}" or not 0 <= idx < len(blocks)
                    or ("current" in e and blocks[idx].get(field, "" if kind == "text" else None) != e["current"])):
                print(f"MM_APPLY: {pstr} {key} 与审计时的条目不符，请重新审计，未写入")
                return 1
            decisions = sum(key in group for group in (corr, tf_map, ok_set, unavail_set))
            if not decisions:
                continue
            if using_default and e.get("source") == "recheck":
                print(f"MM_APPLY: {pstr} {key} 为返修项，请用 --repairs 指定本次独立裁决，未写入")
                return 1
            if decisions > 1:
                print(f"MM_APPLY: {pstr} {key} 含冲突裁决，未写入")
                return 1
            route_misfiled_segments(corr, tf_map, key, log)
            if (key in corr or key in tf_map) and not valid_replacement(corr.get(key, tf_map.get(key))):
                print(f"MM_APPLY: {pstr} {key} 修正值为空或分段格式无效，未写入")
                return 1
            entry = blocks[idx]
            if key not in unavail_set:
                entry.pop("mm_unavailable", None)
            if key in ok_set or (key in corr and corr[key] == entry.get(field)):
                entry["mm_reviewed"] = True
                e["resolved"] = True
                reviewed += 1
                changed = True
            elif key in corr:
                entry.setdefault(field + "_ocr", entry.get(field))
                entry[field] = corr[key]
                entry["mm_repaired"] = True
                e["resolved"] = True
                applied += 1
                changed = True
                log.append(f"  page {pno:03d} {key}: {field} repaired")
            elif kind == "text" and key in tf_map:
                # 被误判为文本的整行（或整行中的一段）→ 拆成 formulas[]/text[] 新段。
                # to_structured 值可以是：
                #   - 字符串：整行即一个公式（旧行为）；
                #   - 分段列表：一行其实是「文本+公式+文本+…」交错，需保留行内顺序。
                val = tf_map[key]
                line_bbox = poly_to_bbox(entry.get("poly"))
                if isinstance(val, str):
                    segs = [{"type": "formula", "latex": val}]
                else:
                    segs = val

                def _seg_weight(s):
                    if s.get("type") == "formula":
                        b = s.get("bbox")
                        if b and len(b) == 4:
                            return max(1, b[2] - b[0])
                        return max(1, len(s.get("latex", "")) * 6)
                    return max(1, len(s.get("text", "")))

                weights = [_seg_weight(s) for s in segs]
                total = sum(weights) or 1
                x0, y0, x1, y1 = (list(line_bbox) + [0, 0, 0, 0])[:4]
                cursor = x0
                repl_text_segs = []
                for s, w in zip(segs, weights):
                    seg_w = (x1 - x0) * w / total
                    seg_x0, seg_x1 = cursor, cursor + seg_w
                    cursor = seg_x1
                    if s.get("type") == "formula":
                        b = s.get("bbox")
                        if not (b and len(b) == 4):
                            b = [seg_x0, y0, seg_x1, y1]
                        new_f = {
                            "bbox": b,
                            "conf": None,
                            "latex": s.get("latex", ""),
                            "mm_converted": True,
                        }
                        # 关键：仅【收集】，loop 外统一插入。杜绝 loop 内即时 insert 导致
                        # 同页后续 formula corrections 的 formulas[idx] 索引漂移（Bug B index-drift）。
                        formula_insertions.append(new_f)
                        converted += 1
                        log.append(f"  page {pno:03d} {key}: segment formula "
                                   f"(latex {len(new_f['latex'])} chars, bbox {b})")
                    else:
                        sub_poly = [seg_x0, y0, seg_x1, y0, seg_x1, y1, seg_x0, y1]
                        repl_text_segs.append({
                            "poly": sub_poly,
                            "text": s.get("text", ""),
                            "score": entry.get("score", 0),
                            "mm_converted": True,
                        })
                        log.append(f"  page {pno:03d} {key}: segment text "
                                   f"({len(s.get('text', ''))} chars)")
                # 原 text 项：要么整体删除（无文本段），要么被文本段替代
                if repl_text_segs:
                    text_replacements[idx] = repl_text_segs
                else:
                    to_delete.append(idx)
                changed = True
                e["resolved"] = True

            elif kind == "formula" and key in tf_map:
                # 被 MFD 误判为公式的整条（或整条中的一段）实际是文本 → 转回 text[]。
                # to_structured 值语义与 text 方向对称：
                #   - 字符串：整条公式实际就是一个文本串；
                #   - 分段列表：公式内「文本 + 公式 + …」交错，文本段转回 text[]，
                #     公式段留在 formulas[]（合并为原公式项的 latex）。
                val = tf_map[key]
                fbbox = entry.get("bbox") or [0, 0, 0, 0]
                if isinstance(val, str):
                    segs = [{"type": "text", "text": val}]
                else:
                    segs = val
                text_segs = [s for s in segs if s.get("type") == "text"]
                formula_segs = [s for s in segs if s.get("type") == "formula"]
                if text_segs:
                    for s in text_segs:
                        text_insertions.append({
                            "poly": bbox_to_poly(fbbox),
                            "text": s.get("text", ""),
                            "score": entry.get("conf") if isinstance(entry.get("conf"), (int, float)) else 0,
                            "mm_converted": True,
                        })
                        converted_text += 1
                        log.append(f"  page {pno:03d} {key}: formula→text "
                                   f"({len(s.get('text', ''))} chars)")
                if formula_segs:
                    merged_latex = " ".join(s.get("latex", "") for s in formula_segs)
                    entry.setdefault("latex_ocr", entry.get("latex"))
                    entry["latex"] = merged_latex
                    entry["mm_repaired"] = True
                    applied += 1
                    log.append(f"  page {pno:03d} {key}: formula kept, latex updated "
                               f"({len(merged_latex)} chars)")
                    changed = True
                else:
                    to_delete_formula.append(idx)
                    changed = True
                e["resolved"] = True

            elif key in unavail_set:
                # 条目经多轮视觉审读仍不可恢复（纯 OCR 噪声 / 严重乱码碎片）。
                # reviewed-but-unrecoverable：resolved=True（闸门放行），
                # 并标 mm_unavailable 让下游 write-source/verify 跳过、不污染内容。
                entry["mm_unavailable"] = True
                e["resolved"] = True
                e["mm_unavailable"] = True
                data["MM_UNAVAILABLE"] = True
                changed = True

        if (to_delete or text_replacements or text_insertions or to_delete_formula or formula_insertions):
            # Later verdicts must never address indices shifted by this partial apply.
            if any(not e.get("resolved") for e in page_info["entries"]):
                print(f"MM_APPLY: {pstr} 结构转换会移动未裁决条目的位置，请先完成该页裁决，未写入")
                return 1

        # 循环外用统一重建 text[]/formulas[]：先跳过被整体转换的项，再把拆分出的
        # 段按阅读顺序放回。单趟重建避免删除/插入导致的索引错位。
        if to_delete or text_replacements or text_insertions:
            new_texts = []
            for i, t in enumerate(texts):
                if i in to_delete:
                    continue
                if i in text_replacements:
                    new_texts.extend(text_replacements[i])
                    continue
                new_texts.append(t)
            for nt in sorted(text_insertions,
                             key=lambda t: (poly_to_bbox(t.get("poly"))[1],
                                            poly_to_bbox(t.get("poly"))[0])):
                insert_text_by_position(new_texts, nt)
            data["text"] = new_texts
            texts = data["text"]
        if formula_insertions or to_delete_formula:
            # 先按【原始】索引删公式 → 再按 (y,x) 位置插新公式（顺序关键，否则索引错位）。
            # 删除用原始索引（在插入前计算），插入用 bbox 绝对位置，与删除互不干扰，
            # 保证最终阅读顺序与「插入后删除」等价（根除 Bug B）。
            new_formulas = [f for i, f in enumerate(formulas)
                            if i not in to_delete_formula]
            for nf in formula_insertions:
                insert_formula_by_position(new_formulas, nf)
            data["formulas"] = new_formulas
            formulas = data["formulas"]

        if changed and not dry:
            if data.get("MM_UNAVAILABLE") and not any(b.get("mm_unavailable") for b in texts + formulas):
                data.pop("MM_UNAVAILABLE")
            writes.append((pf, data))

    # 仅当 manifest 所有条目均已 resolved 才标 applied；否则标 partial，杜绝假绿
    _all_resolved = all(
        e.get("resolved") is True
        for _p in manifest.get("pages", {}).values()
        for e in _p.get("entries", [])
    )
    manifest["status"] = "applied" if _all_resolved else "partial"
    manifest["applied"] = applied
    manifest["reviewed"] = reviewed
    manifest["converted"] = converted
    manifest["converted_text"] = converted_text
    if not dry:
        # Validate every page before committing. A bad later verdict must not
        # leave earlier insertions/deletions paired with stale manifest indices.
        try:
            check_audit_run(extract_dir, manifest)
        except (ValueError, OSError) as exc:
            print(f"MM_APPLY: {exc}")
            return 1
        for pf, data in writes:
            PageJson(data=data).dump(pf)
        mm_repair_manifest.MmRepairManifest(data=manifest).dump(manifest_path)

    for line in log:
        print(line)
    print(f"MM_APPLY DONE: {applied} repaired, {reviewed} confirmed-ok, "
          f"{converted} text→formula, {converted_text} formula→text"
          + (" (DRY RUN, no files changed)" if dry else ""))
    return 0


def _maybe_write_extraction_done(extract_dir):
    """仅在 MM Repair 真完成时写出 _extraction_done.json。

    真完成 = manifest 全部条目 resolved 且每页 page_*.json 至少含一个
    mm_repaired/mm_reviewed/mm_converted 标记（或整页 MM_UNAVAILABLE）。
    任一不满足则告警且不写，杜绝「手 touch 假绿 / apply 已跑但大量未修」被当作完成。
    """
    from lib.extraction_state import check_repair, write_json
    from flows._flow_contract import physical_evidence
    marker = Path(extract_dir) / "_extraction_done.json"
    book = Path(extract_dir).resolve().parent
    if book.name == "_extract":
        book = book.parent
    ok, detail = physical_evidence.pages_all_landed(str(book), extract_dir)
    if ok:
        ok, detail = check_repair(extract_dir)
    if not ok:
        marker.unlink(missing_ok=True)
        print(f"[mm_repair_apply] {detail}，暂不写完成标记")
        return False
    m = json.loads((marker.parent / "_mm_repair" / "manifest.json").read_text(encoding="utf-8-sig"))
    total = sum(len(pg["entries"]) for pg in m["pages"].values())
    write_json(marker, {"generated_by": "mm_repair_apply.py", "resolved": total, "total": total,
                        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S")})
    print(f"[mm_repair_apply] MM Repair 通过，已写出 {marker}")
    return True


def main():
    ap = argparse.ArgumentParser(description="Apply multimodal repairs to page_*.json")
    ap.add_argument("extract_dir")
    ap.add_argument("--dry", action="store_true", help="preview only, no writes")
    ap.add_argument("--repairs", default=None, help="path to repairs.json (default: <mm_dir>/repairs.json)")
    args = ap.parse_args()
    rc = apply(args.extract_dir, dry=args.dry, repairs_path=args.repairs)
    # 非 dry 且 apply 成功 → 仅在真完成时写出 _extraction_done.json
    if not args.dry and rc == 0:
        _maybe_write_extraction_done(args.extract_dir)
    sys.exit(rc)


if __name__ == "__main__":
    main()
