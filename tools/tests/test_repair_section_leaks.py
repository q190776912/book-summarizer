"""双语切分后，两份清单都应与契约同序，旧单元和新单元各保留一份。"""
import json
from pathlib import Path

import pytest

from tools import repair_section_leaks as repair


def _chapter(tmp_path, monkeypatch, earlier=(), orphan=False):
    ext = tmp_path / "_extract"
    children = [{"type": "description", "key": f"D{i}", "page_start": 2, "y": y}
                for i, y in enumerate(earlier, 1)]
    chapter = {"type": "chapter", "key": "1", "sub_sec": [
        {"type": "section", "key": "U1", "page_start": 1, "sub_sec": children},
        {"type": "section", "key": "U2", "page_start": 2, "page_end": 4,
         "sub_sec": [{"type": "description", "key": "D7"}]},
    ]}
    for side, language in (("units", "en"), ("units-translate", "cn")):
        folder = Path(repair.manifest_dir(ext, "1", side))
        folder.mkdir(parents=True)
        records = []
        for key in ["U1", *(n["key"] for n in children), *(["D8"] if orphan else []), "U2", "D7"]:
            kind = "section" if key.startswith("U") else "desc"
            uid = f"{len(records) + 1:04d}"
            name = f"{uid}_{kind}.md"
            records.append({"id": uid, "file": name, "type": kind, "key": key})
            marker = f"<!-- book-summarizer DONE unit: id={uid} type={kind} key={key} name= -->"
            text = f"First paragraph for {key} {language}.\n\nSecond paragraph."
            (folder / name).write_bytes(f"{marker}\n\n{text}\n".encode())
        (folder / "manifest.json").write_text(
            json.dumps({"units": records, "language": language}), encoding="utf-8")
    path = Path(repair.chapter_json_path(ext, "1"))
    path.write_text(json.dumps(chapter), encoding="utf-8")
    monkeypatch.setattr(repair.BookStructure, "load", lambda ext: None)
    monkeypatch.setattr(repair, "plan_chapter", lambda *args: ([], chapter))
    monkeypatch.setattr(repair, "snapshot_delivery", lambda *args: {})
    monkeypatch.setattr(repair, "regenerate_and_verify", lambda *args: None)
    monkeypatch.setattr(repair.csl, "_node_anchor", lambda ext, ch, node: (2, node["y"]))
    monkeypatch.setattr(repair.csl, "_page_blocks", lambda ext, ch, pg: {
        2: [(0, 30, "First paragraph for D7 en.")],
        3: [(0, 10, "First paragraph for D8 en.")],
    }.get(pg, []))
    return ext


def _split(ext):
    repair.run_desc_split(ext, ext.parent, "1", "D7", 1, "U1",
                          repair.Backup(ext, "test", False), False)


@pytest.mark.parametrize("anchors,expected", [
    ([50], ["D8", "D1"]),
    ([10, 50], ["D1", "D8", "D2"]),
    ([10, 20], ["D1", "D2", "D8"]),
])
def test_split_uses_contract_order_for_both_manifests(tmp_path, monkeypatch, anchors, expected):
    ext = _chapter(tmp_path, monkeypatch, anchors)
    _split(ext)
    tree = json.loads(Path(repair.chapter_json_path(ext, "1")).read_text(encoding="utf-8"))
    assert [n["key"] for n in tree["sub_sec"][0]["sub_sec"]] == expected
    for side, man in repair.sides_of(ext, "1"):
        assert [r["key"] for r in man["units"]] == ["U1", *expected, "U2", "D7"], side


def test_split_inserts_before_orphan_exactly_once(tmp_path, monkeypatch):
    ext = _chapter(tmp_path, monkeypatch, orphan=True)
    _split(ext)
    for side, man in repair.sides_of(ext, "1"):
        assert [r["key"] for r in man["units"]] == ["U1", "D9", "D8", "U2", "D7"], side


def test_earlier_orphan_uses_source_page_on_both_sides(tmp_path, monkeypatch):
    ext = _chapter(tmp_path, monkeypatch, orphan=True)
    monkeypatch.setattr(repair.csl, "_page_blocks", lambda ext, ch, pg: {
        1: [(0, 10, "First paragraph for D8 en.")],
        2: [(0, 30, "First paragraph for D7 en.")],
    }.get(pg, []))
    _split(ext)
    for side, man in repair.sides_of(ext, "1"):
        assert [r["key"] for r in man["units"]] == ["U1", "D8", "D9", "U2", "D7"], side


def test_manual_move_checks_source_page_only_up_to_destination(tmp_path, monkeypatch):
    ext = _chapter(tmp_path, monkeypatch, orphan=True)
    pages = []

    def blocks(ext, ch, pg):
        pages.append(pg)
        assert pg <= 3
        return [(0, 10, "First paragraph for D8 en.")] if pg == 1 else []

    monkeypatch.setattr(repair.csl, "_page_blocks", blocks)
    for side, man in repair.sides_of(ext, "1"):
        moved = man["units"].pop()
        nodes = [{"type": "description", "key": "D7", "page_start": 2}]
        repair._manifest_rehome_span(man, "U1", {"U1"}, nodes, [moved], ext, "1", side, {})
        assert [r["key"] for r in man["units"]] == ["U1", "D8", "D7", "U2"]
    assert pages == [1, 1]


def test_split_preserves_crlf_and_translation_source_hashes(tmp_path, monkeypatch):
    import gate_units
    ext = _chapter(tmp_path, monkeypatch)
    for path in ext.rglob("*.md"):
        path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
    _split(ext)
    source = Path(repair.manifest_dir(ext, "1", "units"))
    translated = repair.load_manifest(ext, "1", "units-translate")
    for rec in translated["units"]:
        if rec["key"] not in {"D7", "D8"}:
            continue
        path = source / rec["file"]
        assert b"\n" not in path.read_bytes().replace(b"\r\n", b"")
        assert rec["src_hash"] == gate_units._read_unit(path)[-1]


def _snapshot(ext):
    return {p.relative_to(ext): p.read_bytes() for p in (ext / "book_structure").rglob("*")
            if p.is_file()}


def test_split_refuses_mismatched_paragraphs_before_writing(tmp_path, monkeypatch):
    ext = _chapter(tmp_path, monkeypatch)
    folder = Path(repair.manifest_dir(ext, "1", "units-translate"))
    path = next(folder.glob("*_desc.md"))
    path.write_bytes(path.read_bytes() + b"\nThird paragraph.\n")
    before = _snapshot(ext)
    with pytest.raises(RuntimeError, match="段落数不一致"):
        _split(ext)
    assert _snapshot(ext) == before


@pytest.mark.parametrize("failure", ["collision", "gate", "ambiguous_chapter"])
def test_cli_failed_split_preserves_originals_and_exits_nonzero(tmp_path, monkeypatch, failure):
    ext = _chapter(tmp_path, monkeypatch)
    argv = [str(tmp_path), "--ch", "1", "--desc-split", "D7:1:U1", "--apply"]
    if failure == "collision":
        folder = Path(repair.manifest_dir(ext, "1", "units-translate"))
        (folder / "0004_desc.md").write_bytes(b"unregistered notes")
    elif failure == "ambiguous_chapter":
        argv.extend(["--ch", "2"])
    else:
        def refuse(*args):
            raise SystemExit("gate refused")
        monkeypatch.setattr(repair, "regenerate_and_verify", refuse)
    before = _snapshot(ext)
    assert repair.main(argv) != 0
    assert _snapshot(ext) == before
