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


@pytest.mark.parametrize("units", [[], [{}], None, "bad"])
def test_unusable_manifest_cannot_pass_audit_or_mark(ext, units):
    put(ext / "book_structure/units/ch1/manifest.json", {"language": "en", "units": units})
    assert not pe.write_chapters_present(ext.parent, ext)[0]
    assert not pe.write_chapters_ok(ext.parent, ext)[0]


def test_source_mark_and_merge_use_the_same_chapter_gate(ext):
    marker, file = source(ext, "en")
    file.write_text(marker + "Every group here is finite.", encoding="utf8")
    manifest = file.with_name("manifest.json")
    manifest.write_bytes(b"\xef\xbb\xbf" + manifest.read_bytes())
    with patch("gate_units._render_check_chapter", return_value=["render failed"]) as render:
        assert pe.write_chapters_present(ext.parent, ext)[0]
        render.assert_not_called()
        ok, detail = pe.write_chapters_ok(ext.parent, ext)
        assert not ok and "render failed" in detail
        render.assert_called_once()
    assert pe.write_chapters_ok(ext.parent, ext)[0]
    file.write_bytes(b"")
    assert not pe.write_chapters_present(ext.parent, ext)[0]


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


def _merge_cli(ext, *args):
    import merge_units
    with patch.object(sys, "argv", ["merge_units", str(ext), *args]):
        return merge_units.main()


@pytest.mark.parametrize("invalid", ["empty", "absent", "excluded", "bad_contract",
                                      "wrong_key", "empty_contract"])
def test_invalid_input_preserves_delivery(ext, invalid):
    marker, file = source(ext, "en")
    manifest = file.with_name("manifest.json")
    if invalid in {"empty", "absent"}:
        put(manifest, {"language": "en", **({"units": []} if invalid == "empty" else {})})
    else:
        file.write_text(marker + "Every group is finite.", encoding="utf8")
        if invalid == "excluded":
            obj = json.loads(manifest.read_bytes())
            obj["units"][0]["merge"] = False
            put(manifest, obj)
        elif invalid in ("wrong_key", "empty_contract"):
            put(ext / "book_structure/ch1.json", {} if invalid == "empty_contract" else
                {"key": "2", "type": "chapter", "sub_sec": []})
        else:
            (ext / "book_structure/ch1.json").write_text("{", encoding="utf8")
    out = ext.parent / "Chapter1_Groups.md"
    out.write_bytes(b"keep")
    assert _merge_cli(ext, "--all") != 0
    assert out.read_bytes() == b"keep"


def test_missing_contract_stops_single_and_whole_book(ext):
    marker, unit = source(ext, "en")
    unit.write_text(marker + "Every group is finite.", encoding="utf8")
    missing = unit.parent.parent / "ch2"
    put(missing / "manifest.json", json.loads(unit.with_name("manifest.json").read_bytes()))
    (missing / unit.name).write_bytes(unit.read_bytes())
    assert not gate_chapter(str(ext), 2)[0]
    out = ext.parent / "Chapter1_Groups.md"
    out.write_bytes(b"unchanged")
    with pytest.raises(SystemExit):
        _merge_cli(ext, "2")
    assert _merge_cli(ext, "--all") != 0
    assert out.read_bytes() == b"unchanged"


@pytest.mark.parametrize("target", ["Chapter2_Rings.md", "shared.md"])
@pytest.mark.parametrize("explicit", [True, False])
def test_cross_chapter_output_is_not_overwritten(ext, explicit, target):
    marker, unit = source(ext, "en")
    unit.write_text(marker + "Every group here is finite.", encoding="utf8")
    mp = unit.with_name("manifest.json")
    meta = json.loads(mp.read_bytes())
    path = ext.parent / target
    path.write_bytes(b"original second chapter")
    put(ext / "book_structure/ch2.json",
        {"key": "2", "type": "chapter", "name": "2 Rings", "sub_sec": []})
    put(mp.parent.parent / "ch2/manifest.json", dict(meta, final_md=target))
    if not explicit:
        put(mp, dict(meta, final_md=target))
    with pytest.raises(SystemExit):
        _merge_cli(ext, "1", *(["-o", str(path)] if explicit else []))
    assert path.read_bytes() == b"original second chapter"


@pytest.mark.parametrize("formula", ["$x＝1$", "$x=12，34$", "$x=１$", "$$\nx＋y=z\n$$"])
def test_english_math_is_not_damaged_during_merge(ext, formula):
    marker, unit = source(ext, "en")
    unit.write_text(marker + "Consider the following condition.\n\n" + formula + "\n", encoding="utf8")
    ok, msg = gate_chapter(str(ext), 1)
    assert not ok and "英文清洗" in msg
    out = ext.parent / "Chapter1_Groups.md"
    out.write_bytes(b"unchanged")
    assert _merge_cli(ext, "--all") != 0
    assert out.read_bytes() == b"unchanged"


def test_rebuild_keeps_delivery_policy(ext):
    path = Path(split.split_chapter(str(ext), 1, "en"))
    data = json.loads(path.read_bytes())
    unit = data["units"][0]
    unit["merge"] = False
    data["final_md"] = "Chapter1_Custom.md"
    put(path, data)
    (path.parent / unit["file"]).write_text(
        split.DONE_MARK.format(**unit) + "\n# Chapter 1 Groups\n", encoding="utf8")
    split.split_chapter(str(ext), 1, "en", force=True, keep_done=True)
    new = json.loads(path.read_bytes())
    assert new["units"][0]["merge"] is False
    assert new["final_md"] == data["final_md"]


@pytest.mark.parametrize("args", [
    ("1", "2", "-o", "preview.md"), ("--all", "1", "-o", "preview.md"),
    ("1", "--al"), ("1", "--units-dir", "other"), ("1", "-o", ""),
])
def test_bad_cli_arguments_do_not_fall_through_to_publish(ext, args):
    marker, unit = source(ext, "en")
    unit.write_text(marker + "Every group is finite.", encoding="utf8")
    with patch("merge_units.write_text") as write:
        assert _merge_cli(ext, *args) == 2
    write.assert_not_called()


def test_existing_split_file_is_not_a_chapter_destination(ext):
    marker, unit = source(ext, "en")
    unit.write_text(marker + "Every group is finite.", encoding="utf8")
    section = ext.parent / "Chapter1_1.2_Rings.md"
    section.write_bytes(b"old section")
    with pytest.raises(SystemExit):
        _merge_cli(ext, "1", "-o", str(section))
    assert section.read_bytes() == b"old section"
    preview = ext.parent / "preview.md"
    assert _merge_cli(ext, "1", "-o", str(preview)) == 0
    assert "Every group" in preview.read_text(encoding="utf8")


@pytest.mark.parametrize("invalid", ["directory", "readonly", "write_failure", "new_file"])
def test_batch_retains_old_outputs_on_late_error(ext, invalid):
    import merge_units as merge
    marker, unit = source(ext, "en")
    unit.write_text(marker + "This chapter describes finite groups.", encoding="utf8")
    u2 = unit.parent.parent / "ch2"
    put(ext / "book_structure/ch2.json",
        {"key": "2", "type": "chapter", "name": "2 Rings", "sub_sec": []})
    put(u2 / "manifest.json", json.loads(unit.with_name("manifest.json").read_bytes()))
    (u2 / unit.name).write_text(marker + "The ring has a multiplicative identity.", encoding="utf8")
    first, second = ext.parent / "Chapter1_Groups.md", ext.parent / "Chapter2_Rings.md"
    if invalid != "new_file":
        first.write_bytes(b"retain\r\noriginal\r\n")
    if invalid == "directory":
        second.mkdir()
    else:
        second.write_bytes(b"old")
        if invalid == "readonly":
            second.chmod(0o444)
    writer = merge.write_text
    calls = []

    def write(path, text):
        calls.append(Path(path))
        if Path(path) == second:
            raise PermissionError("locked")
        return writer(path, text)

    try:
        with patch.object(merge, "write_text", write):
            assert _merge_cli(ext, "--all") == 1
        assert calls == ([first, second] if invalid in ("write_failure", "new_file") else [])
        if invalid == "new_file":
            assert not first.exists()
        else:
            assert first.read_bytes() == b"retain\r\noriginal\r\n"
        assert second.is_dir() or second.read_bytes() == b"old"
    finally:
        if invalid == "readonly":
            second.chmod(0o644)


@pytest.mark.parametrize("text", ["", "This is just prose.", "# Chapter 2: Groups", "# 第 2 章 群"])
def test_invalid_chapter_heading_is_rejected(ext, text):
    unit = dict(id="0001", type="chapter", key="1", name="", file="chapter.md")
    d = ext / "book_structure/units/ch1"
    put(d / "manifest.json", {"language": "en", "units": [unit]})
    (d / unit["file"]).write_text(split.DONE_MARK.format(**unit) + "\n" + text, encoding="utf8")
    assert not gate_chapter(str(ext), 1)[0]


@pytest.mark.parametrize("heading", ["# Chapter 1: Groups", "**Chapter 1. Groups**"])
def test_chapter_heading_alone_cannot_erase_body(ext, heading):
    unit = dict(id="0001", type="chapter", key="1", name="", file="chapter.md")
    d = ext / "book_structure/units/ch1"
    put(d / "manifest.json", {"language": "en", "units": [unit]})
    (d / unit["file"]).write_text(split.DONE_MARK.format(**unit) + "\n" + heading + "\n", encoding="utf8")
    target = ext.parent / "Chapter1_Groups.md"
    target.write_bytes(b"keep")
    assert _merge_cli(ext, "--all") == 1
    assert target.read_bytes() == b"keep"


def test_manifest_cannot_double_count_one_short_unit(ext):
    marker, file = source(ext, "en")
    file.write_text(marker + "Every group is finite.", encoding="utf-8-sig")
    mp = file.with_name("manifest.json")
    data = json.loads(mp.read_bytes())
    data["units"] *= 2
    put(mp, data)
    assert not gate_chapter(str(ext), 1)[0]
    assert _merge_cli(ext, "--all") == 1
    data["units"].pop()
    put(mp, data)
    assert _merge_cli(ext, "--all") == 0
    text = (ext.parent / "Chapter1_Groups.md").read_text(encoding="utf8")
    assert text.strip() == "Every group is finite."


def test_original_preserved_if_recovery_is_blocked(ext):
    import merge_units as merge
    first, second = ext.parent / "first.md", ext.parent / "second.md"
    first.write_bytes(b"old")
    writer = merge.write_text

    def write(path, body):
        if path == second:
            raise OSError("locked")
        writer(path, body)

    import os
    replace = os.replace

    def replace_file(src, dst):
        if Path(src).suffix == ".md":
            raise PermissionError("cannot restore")
        replace(src, dst)

    with patch.object(merge, "write_text", write), patch.object(os, "replace", replace_file):
        with pytest.raises(OSError, match="回滚失败"):
            merge._publish_batch(ext, [(1, "units", first, "new"), (2, "units", second, "second")])
    copies = list(ext.glob(".merge-backup-*/*.md"))
    assert len(copies) == 1 and copies[0].read_bytes() == b"old"


def test_translation_inherits_and_checks_exclusion(ext):
    marker, file = source(ext, "en")
    file.write_text(marker + "This paragraph is omitted.", encoding="utf8")
    mp = file.with_name("manifest.json")
    src = json.loads(mp.read_bytes())
    src["units"][0]["merge"] = False
    put(mp, src)
    target = Path(init_chapter(str(ext), 1))
    (target.parent / file.name).write_text(marker + "此段省略。", encoding="utf8")
    obj = json.loads(target.read_bytes())
    assert obj["units"][0]["merge"] is False
    assert check_chapter_parity(str(ext), 1)[0]
    del obj["units"][0]["merge"]
    put(target, obj)
    assert not check_chapter_parity(str(ext), 1)[0]


@pytest.mark.parametrize("case", ["language", "same_target", "overwrite_source", "formula"])
def test_translation_outputs_checked_before_writing(ext, case):
    marker, file = source(ext, "fr")
    math = "\n\n$$\nx=y\n$$\n"
    file.write_text(marker + "Tous les groupes du chapitre sont finis." + math, encoding="utf8")
    init_chapter(str(ext), 1)
    base = ext / "book_structure"
    cn, en = (base / s / "ch1" for s in ("units-translate", "units-translate-en"))
    (cn / file.name).write_text(marker + "这些群都是有限群。" + math, encoding="utf8")
    (en / file.name).write_text(marker + "These groups are finite." + math, encoding="utf8")
    path = en / "manifest.json"
    data = json.loads(path.read_bytes())
    if case == "language":
        del data["language"]
    elif case == "formula":
        (en / file.name).write_text(marker + "These groups are finite." + math.replace("x=y", "x=y^2"),
                                    encoding="utf8")
        assert _merge_cli(ext, "--all", "--units-dir", "units-translate-en") == 1
        with pytest.raises(SystemExit):
            _merge_cli(ext, "1", "--units-dir", "units-translate-en")
    else:
        data["final_md"] = ("第1章_Groups.md" if case == "same_target" else "Original-fr-Chapter1_Groups.md")
    put(path, data)
    out = ext.parent / "第1章_Groups.md"
    out.write_bytes(b"keep")
    assert _merge_cli(ext, "--all", "--units-dir", "units-translate") == 1
    assert list(ext.parent.glob("*.md")) == [out]
    assert out.read_bytes() == b"keep"


def test_same_name_page_count_pdf_replacement(ext):
    from lib import extraction_state as state
    pdf = ext.parent / "sample.pdf"

    def make_pdf(text):
        with pymupdf.open() as doc:
            doc.new_page().insert_text((24, 60), text)
            pdf.write_bytes(doc.tobytes())

    make_pdf("one")
    put(ext / "page_001.json", {"page": 1, "text": [{"text": "one"}]})
    state.record(ext, pdf, 1, "complete", set(), new_run=True)
    assert not state.pending_pages(ext, pdf, 1)
    assert pe.pages_all_landed(str(ext.parent), str(ext))[0]
    make_pdf("two")
    with pytest.raises(ValueError, match="PDF"):
        state.pending_pages(ext, pdf, 1)
    assert not pe.pages_all_landed(str(ext.parent), str(ext))[0]
    pending = state.start(ext, pdf, 1, print, [(1, 1)])
    assert pending == {1}
    put(ext / "page_001.json", {"page": 1, "text": [{"text": "two"}]})
    state.confirm_batch(ext, 1, 1, pending)
    state.record(ext, pdf, 1, "complete", pending)
    assert pe.pages_all_landed(str(ext.parent), str(ext))[0]


def test_volume_map_and_no_pages_after_failed_run(ext):
    from lib.page_dir import resolve_page_dir
    for i in (1, 2):
        folder = ext / f"vol{i}"
        put(folder / "chapter_map.json", {"chapters": [dict(num=i, kind=1, start=1, end=1)]})
        put(folder / "page_001.json", {"page": 1, "text": []})
        put(folder / "_mm_repair/manifest.json", {"pages": {}, "total_flagged": 0})
    for i in (1, 2):
        assert Path(resolve_page_dir(str(ext), i)) == ext / f"vol{i}"
    assert pe.mm_repair_complete(str(ext.parent), str(ext))[0]
    (ext / "vol2/page_001.json").unlink()
    put(ext / "vol2/_extraction_state.json", {"status": "failed", "pending": [1]})
    assert not pe.pages_all_landed(str(ext.parent), str(ext))[0]
    assert not pe.mm_repair_complete(str(ext.parent), str(ext))[0]
    assert Path(resolve_page_dir(str(ext), 2)) == ext / "vol2"


def _verify_cli(*args):
    from verify.script import verify_chapter
    with patch.object(sys, "argv", ["verify_chapter", *map(str, args)]), pytest.raises(SystemExit) as done:
        verify_chapter.main()
    return done.value.code


@pytest.fixture
def ready_md(ext):
    put(ext / "verify_config.json", dict(ch=dict(
        strict=True, chapter_first=True, section_scoped=False, language="en",
        ordinal=[dict(type=2, name=["uncat"], scope=2)])))
    marker, file = source(ext, "en")
    body = "Every group here is finite."
    file.write_text(marker + body, encoding="utf8")
    put(ext / "page_001.json", dict(page=1, text=[dict(text=body)], formulas=[]))
    md = ext.parent / "Chapter1_Groups.md"
    md.write_text("# Chapter 1 Groups\n\n" + body + "\n", encoding="utf8")
    return md


def test_verify_does_not_pass_unrelated_delivery(ext, ready_md):
    assert _verify_cli("--all", ext, ext.parent) == 0
    assert _verify_cli("--all", ext, ext.parent, "--only-lang", "en-US") == 0
    ready_md.write_text("# Chapter 1 Groups\n\nAn entirely different text.\n", encoding="utf8")
    assert _verify_cli("--all", ext, ext.parent) == 1


def test_manual_runtime_input_is_used_by_batch_and_single(ext, ready_md):
    manual = ext.parent / "manual.json"
    manual.write_text("{", encoding="utf8")
    for args in [("--all", ext, ext.parent), (1, 1, 1, ready_md, ext)]:
        assert _verify_cli(*args, "--manual", manual) == 2
    put(manual, [dict(key="定理1.3", label="定理", page=1, text="Missing theorem")])
    assert _verify_cli("--all", ext, ext.parent, "--manual", manual) == 1
    assert _verify_cli(1, 1, 1, ready_md, ext, "--manual", manual) == 1
    assert _verify_cli("--all", ext, ext.parent) == 0


def test_preflight_and_fix_argument_order(ext, ready_md):
    from verify.script import verify_chapter as vc
    args = [1, 1, 1, ready_md, ext]
    body = "# Chapter 1 Groups\n\n**Theorem 1.1** First.\n\n**Theorem 1.2** Second.\n"
    ready_md.write_text(body, encoding="utf8")
    flags = ["--fix", "--fix-force"]
    assert _verify_cli(*args, "--preflight", *flags) == 0
    assert ready_md.read_text(encoding="utf8") == body
    for argv in [flags + args, args + flags]:
        ready_md.write_text(body, encoding="utf8")
        with patch.object(vc, "fix_all_layers", wraps=vc.fix_all_layers) as fix:
            _verify_cli(*argv)
            assert fix.call_count == 1
        assert "\n---\n" in ready_md.read_text(encoding="utf8")


def test_many_chapter_fix_scopes_and_preflights_before_writes(ext, ready_md):
    args = ("--all", ext, ext.parent, "--fix", "--fix-force")
    zh = ext.parent / "第1章_群.md"
    bad = "# 第1章 群\n\n**定理 1.1** 群。\n\n**定理 1.2** 有限群。\n\n$$\nx=y\n"
    zh.write_text(bad, encoding="utf8")
    assert _verify_cli(*args, "--only-lang", "en") == 0
    assert zh.read_text(encoding="utf8") == bad
    assert _verify_cli(*args) == 1
    assert zh.read_text(encoding="utf8") == bad
    put(ext / "chapter_map.json", dict(chapters=[dict(num=i, kind=1, start=i, end=i) for i in (1, 2)]))
    (ext.parent / "第2章_群.md").write_text("# 第2章 群\n", encoding="utf8")
    assert _verify_cli("--all", ext, ext.parent, "--only-lang", "en") == 1


def test_literal_brackets_in_book_directory_never_select_a_sibling(tmp_path):
    from lib.snapshot_guard import _collect
    from verify.script.verify_chapter import chapter_md_groups
    book = tmp_path / "Book[2]"
    for n, directory in enumerate((book, tmp_path / "Book2"), 1):
        put(directory / "_extract" / f"page_{n:03}.json", {"page": n})
        (directory / f"Chapter1_Book{n}.md").write_text(f"Book {n}", encoding="utf8")
    ext = book / "_extract"
    chapter = str(book / "Chapter1_Book1.md")
    assert pe._page_nums(ext) == [1]
    assert pe._md_group_lang(book, 1, "en") == [chapter]
    assert chapter_md_groups(book, 1) == [[chapter]]
    files = {Path(p) for p, _ in _collect(ext, book, include_pages=True)}
    assert files == {Path(chapter), ext / "page_001.json"}


def test_split_languages_and_original_names(ext):
    from flows.script.embed_figures import chap_mds
    from tools import split_chapters as sc
    from verify.script.verify_chapter import duplicate_merged_deliveries, chapter_md_groups, _group_lang
    book = ext.parent
    names = ["Original-fr-Chapter1_A.md", "Original-it-Chapter1_B.md", "Chapter1_Groups.md", "第1章_群.md"]
    for name in names:
        (book / name).write_text("sample", encoding="utf8")
    assert {Path(p).name for p in chap_mds(str(book), 1)} == set(names)
    assert {_group_lang(g) for g in chapter_md_groups(str(book), 1)} == {"cn", "en", "fr", "it"}
    assert not duplicate_merged_deliveries(str(book))
    (book / "Original-fr-Chapter1_Old.md").write_text("old", encoding="utf8")
    assert duplicate_merged_deliveries(str(book))[0][:2] == ("fr", "Chapter1")
    assert sc.merged_file_head(names[0]) == ("fr", "Chapter1")
    assert sc.section_file_key("Original-fr-Chapter1_1-2_Foo.md") == ("fr", 1, "1-2")


def test_dash_pairing_catches_missing_and_repeated_sections(ext):
    for name in ["Chapter1_1-1_A.md", "Chapter1_1-2_B.md", "第1章_1-1_甲.md"]:
        (ext.parent / name).touch()
    def problems():
        return pe._split_form_pairing_problems(str(ext.parent), 1, ["cn", "en"])
    assert problems()
    (ext.parent / "第1章_1-2_乙.md").touch()
    assert not problems()
    (ext.parent / "第1章_1-2_丙.md").touch()
    assert problems()


def test_failed_split_keeps_both_sources(ext):
    from tools import split_chapters
    en = ext.parent / "Chapter1_Groups.md"
    zh = ext.parent / "第1章_群.md"
    en.write_text("# Groups\n\n## §1 Intro\n\nOne.\n\n## §2 Two\n\nTwo.", encoding="utf8")
    zh.write_text("无可识别节标题。" * 8, encoding="utf8")
    with patch.object(sys, "argv", ["split_chapters", str(ext.parent), "--threshold", "10"]):
        with pytest.raises(SystemExit) as result:
            split_chapters.main()
        assert result.value.code
    assert set(ext.parent.glob("*.md")) == {en, zh}


@pytest.mark.parametrize("numbers", [("1", "2", "1"), ("2", "1"), ("1", "1"), ("1", "3")])
def test_split_refuses_reordered_or_unpaired_editions_before_writing(ext, numbers):
    from tools import split_chapters
    book = ext.parent
    for filename, keys in [("Chapter1_3D_Geometry.md", ["1", "2"]), ("第1章_几何.md", numbers)]:
        body = "# Chapter 1\n\n" + "".join(f"## §{k} Part\n\nText {k}.\n\n" for k in keys)
        (book / filename).write_text(body, encoding="utf8")
    original = {p: p.read_bytes() for p in book.glob("*.md")}
    with patch.object(sys, "argv", ["split_chapters", str(book), "--threshold", "10"]):
        with pytest.raises(SystemExit, match="节号"):
            split_chapters.main()
    assert {p: p.read_bytes() for p in book.glob("*.md")} == original


def test_split_checks_already_split_language_and_ignores_fenced_headings(ext):
    from tools import split_chapters as sc
    book = ext.parent
    md = book / "Chapter1_3D_Geometry.md"
    assert sc.chapter_num_from_filename(md) == (1, "en")
    md.write_text("# Geometry\n\n## §1 One\n\n~~~md\n## §3 Demo\n~~~\n\n## §2 Two\n\nEnd.",
                  encoding="utf-8-sig")
    (book / "第1章_1_甲.md").write_text("甲", encoding="utf8")
    with patch.object(sys, "argv", ["split_chapters", str(book)]):
        with pytest.raises(SystemExit, match="节号"):
            sc.main()
        assert md.exists() and len(list(book.glob("*.md"))) == 2
        (book / "第1章_2_乙.md").write_text("乙", encoding="utf8")
        sc.main()
    files = sorted(book.glob("Chapter*.md"))
    assert [p.name for p in files] == ["Chapter1_1_One.md", "Chapter1_2_Two.md"]
    assert all(p.read_text(encoding="utf8").startswith("# Geometry\n") for p in files)
    assert "## §3 Demo" in files[0].read_text(encoding="utf8")


@pytest.mark.parametrize("mixed", [True, False])
def test_single_language_delivery_conflicts_block_audit_and_verify(ext, ready_md, mixed):
    first = ext.parent / "Chapter1_1.1_Groups.md"
    if not mixed:
        ready_md.rename(first)
    (ext.parent / "Chapter1_1.1_Old.md").write_text("stale", encoding="utf8")
    assert not pe.merge_source_present(ext.parent, ext)[0]
    assert _verify_cli("--all", ext, ext.parent) == 1
    with patch("verify.script.verify_chapter.fix_all_layers") as fix:
        assert _verify_cli("--all", ext, ext.parent, "--fix", "--fix-force") == 1
        fix.assert_not_called()


def test_archive_keeps_both_generations(ext):
    from tools.split_chapters import reconcile_merged_files
    old = ext.parent / "Chapter1_Old.md"
    (ext.parent / "Chapter1_New.md").write_bytes(b"current")
    for version in (b"older", b"old"):
        old.write_bytes(version)
        os.utime(old, (1000000000, 1000000000))
        assert reconcile_merged_files(str(ext.parent)) == (1, 0)
    assert {p.read_bytes() for p in (ext / "_superseded_split_md").rglob("*.md")} == {b"older", b"old"}


def test_whole_translation_missing_in_unfiltered_verify(ext, ready_md):
    put(ext / "book_structure/units-translate/ch1/manifest.json", {"language": "cn", "units": []})
    assert _verify_cli("--all", ext, ext.parent) == 1
    assert _verify_cli("--all", ext, ext.parent, "--only-lang", "en") == 0


def test_nested_ocr_points_match_flat_input(ext):
    from lib.section_boundary import PageCtx
    nested = [[12, 201], [160, 201], [160, 230], [12, 230]]
    for poly in (nested, [v for pair in nested for v in pair]):
        put(ext / "page_001.json", {"page": 1, "text": [{"text": "Vector spaces", "poly": poly}]})
        assert PageCtx(str(ext), 1, 1, 1).find_heading("Vector spaces") == (1, 201)
