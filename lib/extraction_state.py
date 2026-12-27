"""Shared page count, extraction status and MM repair evidence for both OCR entry points."""
import hashlib
import json
import warnings
import os
import tempfile
import uuid
from pathlib import Path

from lib import flow_gate

STATE = "_extraction_state.json"


def write_json(path, data):
    write_text(path, json.dumps(data, ensure_ascii=False, indent=2))


def write_text(path, text):
    path = Path(path)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent,
                                    delete=False, suffix=".tmp") as tmp:
        try:
            tmp.write(text)
        except BaseException:
            tmp.close()
            Path(tmp.name).unlink(missing_ok=True)
            raise
    try:
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def invalidate(ex, book_dir, log, *, keep_ocr=False):
    ex = Path(ex).resolve()
    root = Path(book_dir).resolve() / "_extract"
    for folder in ([ex, root] if ex.parent == root else [ex]):
        (folder / "_extraction_done.json").unlink(missing_ok=True)
        ledger = Path(flow_gate.ledger_path(book_dir, folder))
        if ledger.exists():
            data = json.loads(ledger.read_text(encoding="utf-8-sig"))
            steps = data["steps"]
            for key in list(steps):
                if (key == "extract.mm_repair" or key.startswith("write_source.")
                        or (not keep_ocr and key == "extract.extract_text")):
                    del steps[key]
            write_json(ledger, data)
    log("已撤销依赖旧页面的完成状态。")


def read_state(ex):
    path = Path(ex) / STATE
    return json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}


def _retire_page_verdicts(ex, numbers, log):
    """A new OCR run can assign the same text:N to a completely different block."""
    mm = Path(ex) / "_mm_repair"
    if not mm.is_dir():
        return
    # Back up the original documents. Leave other pages and the vision decision alone.
    edits = {}
    sections = ("corrections", "ok", "to_structured", "unavailable", "deferred")
    for pattern in ("manifest.json", "repairs.json", "repairs_part_*.json", "_frag_*.json",
                    "repairs.base.json", "repairs.modeB.json"):
        for path in mm.glob(pattern):
            original = path.read_bytes()
            data = json.loads(original.decode("utf-8-sig"))
            changed = False
            for section in (("pages",) if path.name == "manifest.json" else sections):
                pages = data.get(section) or {}
                for key in list(pages):
                    if int(key) in numbers:
                        del pages[key]
                        changed = True
            if changed:
                if path.name == "manifest.json":
                    data["status"] = "pending"
                    data["total_flagged"] = sum(len(v["entries"]) for v in data["pages"].values())
                edits[path] = original, data
    if not edits:
        return
    backup = Path(tempfile.mkdtemp(prefix="_before_ocr_", dir=mm))
    for path, (original, _) in edits.items():
        (backup / path.name).write_bytes(original)
    log(f"重提取页的旧 MM 记录已备份至 {backup}")
    for path, (original, data) in edits.items():
        if path.read_bytes() != original:
            raise RuntimeError(f"MM 记录正在更新，请稍后重试：{path}")
        write_json(path, data)


def check_audit_run(ex, manifest, *, final=False):
    """A parallel audit can process stable batches, but cannot attest to later pages."""
    meta = read_state(ex)
    if manifest.get("ocr_run") != meta.get("ocr_run"):
        raise ValueError("OCR 状态与清单不匹配，请重新运行 mm_repair_audit.py")
    if final and meta.get("ocr_run") and manifest.get("audited_pages") != list(range(1, meta["pages"] + 1)):
        raise ValueError("审计尚未覆盖本轮 OCR 全部页面，请重新运行 mm_repair_audit.py")
    if not isinstance(manifest.get("pages"), dict):
        raise ValueError("缺少有效的 manifest.pages")
    if not manifest["pages"] and manifest.get("total_flagged") != 0:
        raise ValueError("空清单缺少零条目审计记录")


def _pdf_digest(pdf):
    digest = hashlib.sha256()
    with open(pdf, "rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _check_pdf_version(meta, pdf):
    expected = meta.get("pdf_sha256")
    if expected:
        if _pdf_digest(pdf) != expected:
            raise ValueError("PDF 内容已变化，禁止复用旧页。请用新目录或 --force 全量重提。")
    else:
        warnings.warn(f"{pdf} 的旧提取状态无内容指纹，无法确认版本。建议全量重提。",
                      RuntimeWarning, stacklevel=2)


def pending_pages(ex, pdf, count, *, replace_all=False):
    """Old page files can survive a failed --force batch. Never resume past them."""
    state = Path(ex) / STATE
    if not state.is_file():
        return set()
    meta = read_state(ex)
    if meta.get("pdf") != Path(pdf).name or meta.get("pages") != count:
        raise ValueError("输出目录属于不同 PDF 或页数已变，请选择新的 --extract-dir")
    if not replace_all:
        _check_pdf_version(meta, pdf)
    return set(meta.get("pending", ()))


def start(ex, pdf, count, log, ranges):
    replacing = set()
    for lo, hi in ranges:
        replacing.update(range(lo, hi + 1))
    full = replacing == set(range(1, count + 1))
    pending = pending_pages(ex, pdf, count, replace_all=full)
    pending.update(replacing)
    invalidate(ex, Path(pdf).resolve().parent, log)
    record(ex, pdf, count, "running", pending, new_run=True)
    _retire_page_verdicts(ex, replacing, log)
    return pending


def record(ex, pdf, count, status, pending, *, new_run=False):
    if pending and status == "complete":
        status = "incomplete"
    old = read_state(ex)
    run = uuid.uuid4().hex if new_run else old.get("ocr_run")
    data = {"pdf": Path(pdf).name, "pages": count, "ocr_run": run,
            "status": status, "pending": sorted(pending)}
    if new_run:
        data["pdf_sha256"] = _pdf_digest(pdf)
    elif old.get("pdf_sha256"):
        data["pdf_sha256"] = old["pdf_sha256"]
        if status == "complete":
            _check_pdf_version(old, pdf)
    write_json(Path(ex) / STATE, data)


def confirm_batch(ex, lo, hi, pending):
    for n in range(lo, hi + 1):
        data = read_page(Path(ex) / f"page_{n:03d}.json", n)
        if data.get("page") != n or not isinstance(data.get("text"), list):
            raise ValueError(f"OCR 第 {n} 页内容不完整")
    pending.difference_update(range(lo, hi + 1))


def read_page(path, number):
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or int(data.get("page", number)) != number:
        raise ValueError(f"页码与文件名不一致 {path.name}")
    return data


def check_count(book_dir, folder, actual):
    """Compare against the PDF used by OCR, including local single-page editions."""
    path = Path(folder) / STATE
    meta = read_state(folder)
    if path.exists() and (meta.get("status") != "complete" or meta.get("pending")):
        raise ValueError(f"OCR 未成功结束 {meta.get('status')}")
    expected = int(meta["pages"]) if path.exists() else None
    pdfs = list(Path(book_dir).glob("*.pdf"))
    source = meta.get("pdf")
    if not meta:
        # Older extracts only recorded the OCR input in the MM manifest.
        legacy = Path(folder) / "_mm_repair" / "manifest.json"
        if legacy.is_file():
            try:
                source = json.loads(legacy.read_text(encoding="utf-8-sig")).get("pdf")
            except (ValueError, AttributeError):
                # The MM gate reports unreadable manifests separately.
                pass
    if source:
        # Do not open absolute paths from a moved book or guess by matching page count.
        name = Path(source.replace("\\", "/")).name
        candidates = set(pdfs + list(Path(folder).glob("*.pdf")))
        matches = [p for p in candidates if p.name == name and p.is_file()]
        if candidates and len(matches) != 1:
            raise ValueError(f"无法唯一匹配提取用 PDF {name}")
        pdfs = matches
    elif len(pdfs) > 1:
        pdfs = [p for p in pdfs if Path(folder).name in p.stem]
        if len(pdfs) != 1:
            raise ValueError("多册 PDF 无法唯一匹配，请按册运行 extract_pipeline --extract-dir")
    if meta.get("pdf_sha256") and not pdfs:
        raise ValueError(f"找不到提取用 PDF {source}，无法核验版本")
    if pdfs:
        if meta:
            _check_pdf_version(meta, pdfs[0])
        import pymupdf
        with pymupdf.open(str(pdfs[0])) as pdf:
            if expected is not None and expected != pdf.page_count:
                raise ValueError(f"PDF 页数已变化，提取时 {expected} 页，当前 {pdf.page_count} 页")
            expected = pdf.page_count
    if expected is not None and actual != expected:
        raise ValueError(f"应有 {expected} 页，实际 {actual} 页")
    if meta:
        confirm_batch(folder, 1, actual, set())


def check_repair(ex):
    """Marker alone is insufficient. Only pages actually flagged require MM annotations."""
    folder = Path(ex)
    try:
        manifest = json.loads((folder / "_mm_repair" / "manifest.json").read_text(encoding="utf-8-sig"))
        check_audit_run(folder, manifest, final=True)
        pages = manifest["pages"]
        if not any(folder.glob("page_*.json")):
            raise ValueError("无有效页")
        for key, item in pages.items():
            number = int(key)
            entries = item["entries"]
            if not isinstance(entries, list) or not entries or any(e.get("resolved") is not True for e in entries):
                return False, f"第 {number} 页仍有未 resolved 的修复项"
            page = read_page(folder / f"page_{number:03d}.json", number)
            if page.get("MM_UNAVAILABLE") is True:
                continue
            blocks = page.get("text", []) + page.get("formulas", [])
            if not any(isinstance(b, dict) and any(b.get(k) is True for k in
                       ("mm_repaired", "mm_reviewed", "mm_converted")) for b in blocks):
                return False, f"第 {number} 页缺少 MM 写回标记"
        return True, f"MM Repair 已复核 {len(pages)} 个清单页"
    except (ValueError, TypeError, KeyError, AttributeError, OSError) as err:
        return False, f"MM Repair 证据无效：{err}"
