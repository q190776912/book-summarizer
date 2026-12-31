import json
from pathlib import Path
import subprocess
from unittest.mock import patch

import pytest

from tools import remediate_anchor_gate as repair


@pytest.fixture
def book(tmp_path):
    ext = tmp_path / "Book [2]" / "_extract"
    folder = ext / "book_structure"
    folder.mkdir(parents=True)
    (ext / "chapter_map.json").write_text(
        '{"chapters":[{"num":1,"kind":1,"start":1,"end":3}]}', encoding="utf8")
    contract = folder / "ch1.json"
    contract.write_text(json.dumps(dict(type="chapter", key="1", page_start=1, sub_sec=[
        dict(type="section", key="1.2", page_start=3, sub_sec=[]),
        dict(type="section", key="1.1", page_start=2, sub_sec=[])])), encoding="utf8")
    unit = folder / "units-translate-en/ch1/01.md"
    unit.parent.mkdir(parents=True)
    unit.write_bytes(b"English edition")
    return ext, contract, unit


def report(args, *, stdin, check):
    assert check and stdin == subprocess.DEVNULL
    directory = Path(args[-1].split("=", 1)[1])
    gate = dict.fromkeys(repair.METRICS, [])
    gate["passed"] = True
    (directory / "ch1_completeness_report.json").write_text(
        json.dumps(dict(gate=gate)), encoding="utf8")


def test_only_contract_changes_after_successful_audits(book):
    ext, contract, unit = book
    original = contract.read_bytes()
    with patch.object(repair.subprocess, "run", side_effect=report):
        repair.remediate(ext)
    assert next((ext / "_bak_anchor_fix").glob("*/ch1.json")).read_bytes() == original
    sections = json.loads(contract.read_bytes())["sub_sec"]
    assert [(s["key"], s["page_start"]) for s in sections] == [("1.1", 3), ("1.2", 3)]
    assert unit.read_bytes() == b"English edition"
    assert (ext / "completeness_reports/ch1_completeness_report.json").is_file()


def test_real_gate_reports_before_and_after(book):
    ext, _, _ = book
    cfg = dict(ch=dict(strict=True, chapter_first=True, section_scoped=False, language="en",
                       ordinal=[dict(type=2, name=["uncat"], scope=2)]))
    (ext / "verify_config.json").write_text(json.dumps(cfg), encoding="utf8")
    (ext / "_extraction_done.json").write_text('{"done":true}', encoding="utf8")
    for n in (1, 2, 3):
        page = dict(page=n, text=[dict(text="A group", poly=[0, 0, 8, 0, 8, 10, 0, 10])], formulas=[])
        (ext / f"page_{n:03}.json").write_text(json.dumps(page), encoding="utf8")
    repair.remediate(ext)
    backup = next((ext / "_bak_anchor_fix").iterdir())
    for phase, expected in [("before", False), ("after", True)]:
        path = backup / phase / "ch1_completeness_report.json"
        assert json.loads(path.read_bytes())["gate"]["passed"] is expected


def test_report_publication_failure_restores_the_contract(book):
    ext, contract, _ = book
    original = contract.read_bytes()
    (ext / "completeness_reports").write_bytes(b"occupied")
    with patch.object(repair.subprocess, "run", side_effect=report):
        with pytest.raises(OSError):
            repair.remediate(ext)
    assert contract.read_bytes() == original
    assert (ext / "completeness_reports").read_bytes() == b"occupied"


@pytest.mark.parametrize("failure", ["backup", "no-report", "crash", "worse", "unit-drift"])
def test_failure_never_keeps_an_unverified_repair(book, failure):
    ext, contract, unit = book
    original = contract.read_bytes()

    def run(args, **opts):
        directory = Path(args[-1].split("=", 1)[1])
        if directory.name == "before":
            return report(args, **opts)
        assert contract.read_bytes() != original
        if failure == "no-report":
            return
        if failure == "crash":
            raise subprocess.CalledProcessError(1, args)
        report(args, **opts)
        if failure == "unit-drift":
            unit.write_bytes(b"concurrent edit")
        if failure == "worse":
            path = directory / "ch1_completeness_report.json"
            data = json.loads(path.read_bytes())
            data["gate"]["residual_attribution"] = ["wrong parent"]
            path.write_text(json.dumps(data), encoding="utf8")

    with patch.object(repair.subprocess, "run", side_effect=run) as process:
        if failure == "backup":
            with patch.object(repair.shutil, "copy2", side_effect=OSError("backup failed")):
                with pytest.raises(OSError, match="backup failed"):
                    repair.remediate(ext)
            process.assert_not_called()
        else:
            with pytest.raises((OSError, ValueError, subprocess.CalledProcessError)):
                repair.remediate(ext)
            assert process.call_count == 2
    assert contract.read_bytes() == original
    assert not (ext / "completeness_reports").exists()
    if failure == "unit-drift":
        assert unit.read_bytes() == b"concurrent edit"
