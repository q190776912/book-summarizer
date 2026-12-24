"""Integration regressions with synthetic books. No network, GPU or corpus needed."""
import json
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

import pytest
import pymupdf

import lib.boot
lib.boot.setup()

from flows._flow_contract import physical_evidence as pe, _chapter_map_keys
from lib import flow_gate as ledger
from tools import flow_runner as runner
import split_draft_units as split
from build_structure import _extract_items, _section_of_key
from check_structure_completeness import scan_raw_items
from check_translate_parity import check_chapter_parity, _labels, _SEC_RE
from extract_items_en import extract_items_en
from gate_units import gate_chapter
from init_translate_units import init_chapter
from make_config import _build_config_dict
from verify_config import BookConfig


def put(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


@pytest.fixture
def ext(tmp_path):
    folder = tmp_path / "_extract"
    put(folder / "chapter_map.json", {"chapters": [{"num": 1, "kind": 1, "start": 1, "end": 1}]})
    put(folder / "_extraction_done.json", {"done": True})
    put(folder / "book_structure/ch1.json", {"key": "1", "type": "chapter",
                                              "name": "1 Groups", "sub_sec": []})
    return folder


@pytest.mark.parametrize("case", ["missing", "corrupt", "orphan", "bom"])
@pytest.mark.parametrize("keep", [True, False])
def test_never_erase_done(ext, case, keep):
    mp = Path(split.split_chapter(str(ext), "1", "en"))
    md = next(mp.parent.glob("*.md"))
    md.write_text(md.read_text(encoding="utf-8").replace("DRAFT", "DONE") + "Retain this.\n",
                  encoding="utf-8")
    if case == "missing":
        mp.unlink()
    elif case == "corrupt":
        mp.write_text("{", encoding="utf-8")
    elif case == "orphan":
        put(mp, {"units": []})
    else:
        mp.write_text(mp.read_text(encoding="utf-8"), encoding="utf-8-sig")
    if case == "bom" and keep:
        split.split_chapter(str(ext), "1", "en", force=True, keep_done=True)
    else:
        with pytest.raises(RuntimeError):
            split.split_chapter(str(ext), "1", "en", force=True, keep_done=keep)
    assert "Retain this." in md.read_text(encoding="utf-8")


def test_flow_order_and_new_book(tmp_path):
    d = str(tmp_path)
    assert runner.cmd_mark(d, "extract", "place_pdf") != 0
    assert runner.cmd_verify(d, "write_source", "merge_all") != 0
    assert runner.cmd_mark(d, "prep", "env") == 0
    assert runner.cmd_mark(d, "extract", "extract_text") != 0
    assert runner.cmd_mark(d, "extract", "place_pdf") == 0
    assert ledger.is_done(d, "prep", "env")


def test_volume_launch_and_bootstrap(tmp_path):
    pdf = tmp_path / "volume I.pdf"
    with pymupdf.open() as doc:
        doc.new_page()
        doc.save(str(pdf))
    d = str(tmp_path)
    vol = tmp_path / "_extract" / "vol1"
    for flow, step in (("prep", "env"), ("extract", "place_pdf")):
        ledger.mark(d, flow, step, extract_dir=vol)
    with patch.object(runner.subprocess, "Popen") as spawn, patch.object(runner.subprocess, "call", return_value=0) as call:
        assert runner.cmd_run(d, "extract", "extract_text", str(pdf), str(vol)) == 0
        args = (spawn if os.name == "nt" else call).call_args[0][0]
        assert "--extract-dir" in args and str(vol) in args
    assert not ledger.is_done(d, "extract", "extract_text", vol)
    put(vol / "page_001.json", {"page": 1, "text": [{"mm_reviewed": True}]})
    put(vol / "_mm_repair/manifest.json", {"pages": {"001": {"entries": [{"resolved": True}]}}})
    ledger.bootstrap(d, str(vol))
    assert (vol / "_extraction_done.json").exists()
    assert not (vol.parent / "_extraction_done.json").exists()


def test_old_map_includes_appendix(ext):
    put(ext / "chapter_map.json", {"1": {"name": "Groups"}, "A": {"name": "Appendix"}})
    assert _chapter_map_keys(str(ext)) == ["1", "A"]
    put(ext / "completeness_reports/ch1_completeness_report.json", {"gate": {"passed": True}})
    assert not pe.structure_ok(str(ext.parent), str(ext))[0]


def test_mm_marker_does_not_override_bad_evidence(ext):
    check = lambda: pe.mm_repair_complete(str(ext.parent), str(ext))[0]
    put(ext / "page_001.json", {"page": 1, "text": []})
    assert not check()
    mp = ext / "_mm_repair/manifest.json"
    put(mp, {})
    assert not check()
    mp.write_text("{", encoding="utf-8")
    assert not check()
    put(mp, {"pages": {"001": {"entries": [{"resolved": True}]}}})
    assert not check()
    put(ext / "page_001.json", {"page": 1, "text": [{"mm_reviewed": True}]})
    assert check()
    put(mp, {"pages": {"002": {"entries": [{"resolved": True}]}}})
    assert not check()


def test_failed_bootstrap_revokes_orphaned_completion(ext):
    book = str(ext.parent)
    put(ext / "page_001.json", {"page": 1, "text": []})
    ledger.mark(book, "write_source", "config")
    assert not ledger.bootstrap(book, str(ext))[0]
    assert ledger.is_done(book, "extract", "extract_text")
    assert not (ext / "_extraction_done.json").exists()
    assert not ledger.is_done(book, "write_source", "config")


def mm_entry(current, kind="text", resolved=False):
    return {"type": kind, "key": f"{kind}:0", "index": 0,
            "current": current, "resolved": resolved}


@pytest.mark.parametrize("section,payload", [
    ("to_structured", {}), ("to_structured", []), ("to_structured", "  "),
    ("to_structured", [{"type": "formula", "latex": "x"}, {"type": "text"}]),
    ("to_structured", [{"type": "unknown", "text": "x"}]),
    ("corrections", None), ("corrections", " "), ("corrections", [{"type": "formula", "latex": 2}]),
])
def test_bad_repair_never_writes_even_earlier_pages(ext, section, payload):
    import mm_repair_apply as mm
    folder = ext / "_mm_repair"
    put(ext / "page_001.json", {"page": 1, "text": [{"text": "first"}]})
    put(ext / "page_002.json", {"page": 2, "text": [{"text": "second"}]})
    put(folder / "manifest.json", {"pages": {
        "001": {"entries": [mm_entry("first")]}, "002": {"entries": [mm_entry("second")]}}})
    put(folder / "repairs.json", {"ok": {"001": ["text:0"]}, section: {"002": {"text:0": payload}}})
    before = {p: p.read_bytes() for p in [ext / "page_001.json", ext / "page_002.json", folder / "manifest.json"]}
    for dry in [True, False]:
        assert mm.apply(ext, dry=dry) != 0
        assert all(p.read_bytes() == original for p, original in before.items())


def test_repair_checks_original_and_handles_identical_values(ext):
    import mm_repair_apply as mm
    page = ext / "page_001.json"
    folder = ext / "_mm_repair"
    put(page, {"page": 1, "text": [{"text": "original"}], "formulas": [{"latex": "x"}]})
    put(folder / "manifest.json", {"pages": {"001": {"entries": [
        mm_entry("different"), mm_entry("x", "formula")]}}})
    put(folder / "repairs.json", {"corrections": {"001": {"text:0": "replacement", "formula:0": "x"}}})
    original = page.read_bytes()
    assert mm.apply(ext) != 0 and original == page.read_bytes()
    put(folder / "manifest.json", {"pages": {"001": {"entries": [
        mm_entry("original"), mm_entry("x", "formula")]}}})
    put(folder / "repairs.json", {"corrections": {"001": {"text:0": "original", "formula:0": "x"}}})
    assert mm.apply(ext) == 0
    data = json.loads(page.read_bytes())
    assert data["text"][0]["mm_reviewed"] and data["formulas"][0]["mm_reviewed"]
    assert mm._maybe_write_extraction_done(ext)


@pytest.mark.parametrize("other", [{}, {"ok": {"001": ["text:0", "text:1"]}}])
def test_conversion_rejects_partial_or_conflicting_rulings(ext, other):
    import mm_repair_apply as mm
    folder = ext / "_mm_repair"
    page = ext / "page_001.json"
    put(page, {"page": 1, "text": [{"text": "a"}, {"text": "b"}]})
    put(folder / "manifest.json", {"pages": {"001": {"entries": [
        mm_entry("a"), dict(mm_entry("b"), key="text:1", index=1)]}}})
    put(folder / "repairs.json", {"to_structured": {"001": {"text:0": "x"}}, **other})
    original = page.read_bytes()
    assert mm.apply(ext) != 0
    assert page.read_bytes() == original


def test_reextract_reaudits_only_replaced_pages_and_keeps_history(ext):
    import mm_repair_apply as mm
    import mm_repair_audit as audit
    from lib import extraction_state as state
    pdf = ext.parent / "source.pdf"
    with pymupdf.open() as doc:
        for _ in range(2):
            doc.new_page(width=120, height=120)
        doc.save(str(pdf))
    folder = ext / "_mm_repair"
    decision = folder / "vision_decision.json"
    put(decision, {"enabled": False})
    for n in (1, 2):
        put(ext / f"page_{n:03d}.json", {"page": n, "text": [{"text": "old", "mm_reviewed": True}]})
    mp = folder / "manifest.json"
    put(mp, {"status": "applied", "pages": {
        key: {"entries": [mm_entry("old", resolved=True)]} for key in ("001", "002")}})
    for name in ("repairs.json", "repairs_part_001.json"):
        put(folder / name, {"ok": {"001": ["text:0"], "002": ["text:0"]}})
    old = mp.read_bytes()
    pending = state.start(ext, pdf, 2, print, [(2, 2)])
    assert audit.audit(str(pdf), str(ext), .8, .3, 72, 72) == 0
    assert json.loads(mp.read_bytes())["pages"].keys() == {"001"}
    put(ext / "page_002.json", {"page": 2, "text": [{"text": "new", "score": .2,
        "poly": [10, 10, 100, 10, 100, 20, 10, 20]}]})
    state.confirm_batch(ext, 2, 2, pending)
    state.record(ext, pdf, 2, "complete", pending)
    assert not mm._maybe_write_extraction_done(ext)
    assert audit.audit(str(pdf), str(ext), .8, .3, 72, 72) == 1
    assert json.loads(decision.read_bytes()) == {"enabled": False}
    assert any(f.read_bytes() == old for f in folder.glob("_before_ocr_*/manifest.json"))
    assert json.loads((folder / "repairs_part_001.json").read_bytes())["ok"] == {"001": ["text:0"]}
    assert mm.apply(ext) == 0
    pages = json.loads(mp.read_bytes())["pages"]
    assert pages["001"]["entries"][0]["resolved"]
    assert not pages["002"]["entries"][0]["resolved"]
    assert not mm._maybe_write_extraction_done(ext)
    put(folder / "repairs.json", {"corrections": {"002": {"text:0": [
        {"type": "text", "text": "value"}, {"type": "formula", "latex": "x"}]}}})
    assert mm.apply(ext) == 0
    assert mm._maybe_write_extraction_done(ext)
    revised = json.loads((ext / "page_002.json").read_bytes())
    assert revised["text"][0]["text"] == "value" and revised["formulas"][0]["latex"] == "x"
    ledger.mark(str(ext.parent), "extract", "extract_text")
    ledger.mark(str(ext.parent), "extract", "mm_repair")
    ledger.mark(str(ext.parent), "write_source", "config")
    assert audit.audit(str(pdf), str(ext), .8, .3, 72, 72, recheck=[(2, "text:0", "verify")]) == 1
    assert not (ext / "_extraction_done.json").exists()
    assert ledger.is_done(str(ext.parent), "extract", "extract_text")
    assert not ledger.is_done(str(ext.parent), "extract", "mm_repair")
    assert not ledger.is_done(str(ext.parent), "write_source", "config")
    assert mm.apply(ext) != 0
    assert json.loads((ext / "page_002.json").read_bytes()) == revised
    put(folder / "recheck.json", {"corrections": {"002": {"text:0": "updated"}}})
    assert mm.apply(ext, repairs_path=folder / "recheck.json") == 0
    assert mm._maybe_write_extraction_done(ext)
    revised = json.loads((ext / "page_002.json").read_bytes())
    assert revised["text"][0]["text"] == "updated" and len(revised["formulas"]) == 1


def test_empty_audit_cannot_be_reused_after_ocr(ext):
    from lib import extraction_state as state
    import mm_repair_audit as audit
    import mm_repair_apply as mm
    pdf = ext.parent / "source.pdf"
    with pymupdf.open() as doc:
        doc.new_page()
        doc.save(str(pdf))
    put(ext / "_mm_repair/manifest.json", {"pages": {}, "total_flagged": 0, "status": "applied"})
    put(ext / "_mm_repair/repairs.json", {})
    pending = state.start(ext, pdf, 1, print, [(1, 1)])
    put(ext / "page_001.json", {"page": 1, "text": []})
    state.confirm_batch(ext, 1, 1, pending)
    state.record(ext, pdf, 1, "complete", pending)
    assert not pe.mm_repair_complete(str(ext.parent), str(ext))[0]
    assert mm.apply(ext) != 0
    (ext.parent / "wrong.pdf").write_bytes(pdf.read_bytes())
    with pytest.raises(ValueError, match="PDF"):
        audit.audit(str(ext.parent / "wrong.pdf"), str(ext), .8, .3, 72, 72)
    assert audit.audit(str(pdf), str(ext), .8, .3, 72, 72) == 0
    assert mm.apply(ext) == 0
    assert mm._maybe_write_extraction_done(ext)


@pytest.mark.parametrize("with_state", [False, True])
def test_page_count_uses_actual_single_page_pdf(ext, with_state):
    source = ext / "book_singlepage.pdf"
    for pdf, count in [(ext.parent / "book.pdf", 1), (source, 2)]:
        with pymupdf.open() as doc:
            for _ in range(count):
                doc.new_page()
            doc.save(str(pdf))
    for n in (1, 2):
        put(ext / f"page_{n:03d}.json", {"page": n, "text": []})
    # A relocated book must resolve against its own files, not an old absolute path.
    put(ext / "_mm_repair/manifest.json", {"pdf": "old/_extract/" + source.name,
        "pages": {}, "total_flagged": 0, "status": "applied"})
    if with_state:
        put(ext / "_extraction_state.json", {"pdf": source.name, "pages": 2, "status": "complete"})
    check = lambda: pe.pages_all_landed(str(ext.parent), str(ext))[0]
    assert check()
    (ext / "page_002.json").unlink()
    assert not check()
    source.unlink()
    assert not check()


def test_pipeline_batch_failure_and_reextract(ext):
    pdf = ext.parent / "sample.pdf"
    with pymupdf.open() as doc:
        for _ in range(53):
            doc.new_page()
        doc.save(str(pdf))
    for flow, step in [("extract", "mm_repair"), ("write_source", "structure")]:
        ledger.mark(str(ext.parent), flow, step)
    stub = """
import sys,runpy,types,pathlib,json
def batch(*a, **kw):
    if a[6] == 51:
        raise RuntimeError('simulated batch failure')
    for n in range(a[6],a[7]+1):
        pathlib.Path(a[5], f'page_{n:03d}.json').write_text(json.dumps({'page':n,'text':[]}))
sys.modules['torch']=types.ModuleType('torch')
sys.modules['extract_book']=types.SimpleNamespace(init_models=lambda log:(None,None,None,'cpu'),process_batch=batch)
runpy.run_path('flows/extract/pipeline/script/extract_pipeline.py', run_name='__main__')
"""
    proc = subprocess.run([sys.executable, "-c", stub, str(pdf), "--force"], cwd=lib.boot.root(),
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert proc.returncode != 0 and "simulated batch failure" in proc.stderr
    assert len(list(ext.glob("page_*.json"))) == 50
    assert not (ext / "_extraction_done.json").exists()
    assert not ledger.is_done(str(ext.parent), "write_source", "structure")
    assert not ledger.is_done(str(ext.parent), "extract", "mm_repair")
    assert not pe.pages_all_landed(str(ext.parent), str(ext))[0]
    state = ext / "_extraction_state.json"
    evidence = state.read_bytes()
    state.unlink()
    assert not pe.pages_all_landed(str(ext.parent), str(ext))[0]
    state.write_bytes(evidence)
    # Force-retry may leave all old files in place. Resume MUST redo the failed span.
    for n in range(51, 54):
        put(ext / f"page_{n:03d}.json", {"page": n, "text": [{"text": "stale"}]})
    assert not pe.pages_all_landed(str(ext.parent), str(ext))[0]
    retry = stub.replace("if a[6] == 51:", "if a[6] != 51:")
    proc = subprocess.run([sys.executable, "-c", retry, str(pdf)], cwd=lib.boot.root(),
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert proc.returncode == 0, proc.stderr
    assert pe.pages_all_landed(str(ext.parent), str(ext))[0]
    assert not json.loads((ext / "page_053.json").read_bytes())["text"]
    (ext / "page_013.json").write_bytes(b"{")
    assert not pe.pages_all_landed(str(ext.parent), str(ext))[0]


@pytest.mark.parametrize("ordinary", [[], ["1.1", "1.2", "1.3"]])
def test_config_to_contract(ext, ordinary):
    nums = ordinary + ["1A.1", "1A.2", "1B.1", "1B.2"]
    put(ext / "page_001.json", {"page": 1, "text": [
        {"text": f"Proposition {n}. Let X be a space."} for n in nums]})
    cfg = _build_config_dict(str(ext), str(ext / "verify_config.json"))[0]
    book = BookConfig.from_dict(cfg)
    assert book.has_style(19)
    assert book.primary_type == (2 if ordinary else 19)
    items = _extract_items(str(ext), 1, 1, 1, book)
    assert [it["key"] for it in items] == ["命题" + n for n in nums]
    raw = scan_raw_items(str(ext), 1, 1, 1, book.primary_type, True, "en", groups=book.ordinal)
    assert len(set(it["canon"] for it in raw)) == len(nums)
    assert _section_of_key("命题1A.1", book.primary_type) == "1.A"


def test_alnum_letters_and_reference(ext):
    import string
    put(ext / "page_001.json", {"text": [{"text": "Theorem 1A.1 implies the result."}]})
    put(ext / "page_002.json", {"text": [{"text": f"Theorem1{x}.1. The result."}
                                        for x in string.ascii_uppercase] +
         [{"text": "THEOREM 1.2. The statement."}, {"text": "EXAMPLE 1.1. A sample."}]})
    items = extract_items_en(str(ext), 1, 2, want_examples=False, alnum_items=True)
    assert all(it["page"] == 2 for it in items)
    assert sorted(it["key"].lower() for it in items) == sorted([
        f"theorem 1{x.lower()}.1" for x in string.ascii_uppercase] + ["theorem 1.2"])
    assert _labels("**Theorem 1A.2**") != _labels("**定理 1B.3**")
    assert _SEC_RE.findall("## §1.A") != _SEC_RE.findall("## §1.B")


def source(ext, lang):
    src = ext / "book_structure/units/ch1"
    u = dict(id="0001", type="desc", key="intro", name="", file="intro.md")
    put(src / "manifest.json", {"language": lang, "units": [u]})
    return split.DONE_MARK.format(**u) + "\n", src / "intro.md"


def test_translation_drift(ext):
    marker, src = source(ext, "en")
    src.write_text(marker + "Every group here is finite.", encoding="utf-8")
    dest = Path(init_chapter(str(ext), 1)).parent / src.name
    dest.write_text(marker + "这里的群都是有限群。", encoding="utf-8")
    assert check_chapter_parity(str(ext), 1)[0]
    src.write_text(marker + "Every group here is infinite.", encoding="utf-8")
    init_chapter(str(ext), 1)
    assert not check_chapter_parity(str(ext), 1)[0]
    assert not gate_chapter(str(ext), 1, "units-translate")[0]
    init_chapter(str(ext), 1, force=True)
    assert "DRAFT unit:" in dest.read_text(encoding="utf-8")
    assert not check_chapter_parity(str(ext), 1)[0]
    dest.write_text(marker + "这里的群都是无限群。", encoding="utf-8")
    assert check_chapter_parity(str(ext), 1)[0]


def test_third_language(ext):
    from merge_units import merge_chapter
    from verify.script.verify_chapter import chapter_md_groups, _group_lang
    marker, src = source(ext, "fr")
    src.write_text(marker + "Tous les groupes du chapitre sont finis.", encoding="utf-8")
    init_chapter(str(ext), 1)
    assert not pe.translate_chapters_present(str(ext.parent), str(ext))[0]
    files = [merge_chapter(str(ext), 1)]
    for sub, body in [("units-translate", "本章中的群都是有限群。"),
                      ("units-translate-en", "Every group in this chapter is finite.")]:
        (ext / "book_structure" / sub / "ch1" / src.name).write_text(marker + body, encoding="utf-8")
        files.append(merge_chapter(str(ext), 1, units_sub=sub))
    assert len(set(files)) == 3
    assert {_group_lang(g) for g in chapter_md_groups(str(ext.parent), 1)} == {"cn", "en", "fr"}
    assert pe.translate_chapters_ok(str(ext.parent), str(ext))[0]


def test_preserve_source_language_and_items(ext):
    from make_config import main
    put(ext / "page_001.json", {"page": 1, "text": [
        {"text": f"Proposition 1.{i}. Cette application est continue."} for i in range(1, 7)]})
    assert main([str(ext), "--language", "fr"]) == 0
    assert main([str(ext), "--force"]) == 0
    cfg = json.loads((ext / "verify_config.json").read_text(encoding="utf-8"))
    book = BookConfig.from_dict(cfg["ch"])
    assert book.language == "fr"
    assert len(_extract_items(str(ext), 1, 1, 1, book)) == 6


@pytest.mark.parametrize("bad", ["Tous les groupes du chapitre sont finis!", "本章中的群都是有限群。"])
def test_english_target_checks(ext, bad):
    marker, src = source(ext, "fr")
    src.write_text(marker + "Tous les groupes du chapitre sont finis.", encoding="utf-8")
    init_chapter(str(ext), 1)
    base = ext / "book_structure"
    en = base / "units-translate-en"
    (base / "units-translate/ch1" / src.name).write_text(marker + "本章中的群都是有限群。", encoding="utf-8")
    (en / "ch1" / src.name).write_text(marker + bad, encoding="utf-8")
    assert not check_chapter_parity(str(ext), 1)[0]
    ok, problems = gate_chapter(str(ext), 1, "units-translate-en")
    assert not ok and not any("质量校验执行失败" in m for m in problems)
    en.rename(base / "omitted")
    assert "units-translate-en" in str(check_chapter_parity(str(ext), 1)[1])
