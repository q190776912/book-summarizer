"""Regression tests for chapter-local section typography auto-detection.

Katok prints body section heads as `N. Title` (chapter-local) and page headers as
`C.N. Title`; the generic scanner rejects the body heads and anchors sections on
the running headers.  `make_config` now detects this book-wide fingerprint so
`chapter_local_sections` can be set without a manual declaration.
"""
import json
import sys

sys.path.insert(0, "config/verify_config")
from make_config import _detect_chapter_local_sections


def _page(path, entries):
    """entries = [(text, y), ...] -> page_*.json with 8-point polys."""
    blocks = [{"text": t, "poly": [100.0, float(y)] + [0.0] * 6} for t, y in entries]
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"page": 1, "text": blocks, "formulas": []}, f)


def test_detects_katok_shape(tmp_path):
    _page(tmp_path / "page_540.json", [
        ("2. Hyperbolic sets for smooth maps", 500),
        ("3. Continuity of entropy", 800),
    ])
    _page(tmp_path / "page_541.json", [
        ("16.2. Hyperbolic sets for smooth maps", 60),
        ("16.3. Continuity of entropy", 60),
    ])
    _page(tmp_path / "page_553.json", [
        ("1. The Smale attractor", 500),
        ("2. The DA map and the Plykin attractor", 900),
    ])
    _page(tmp_path / "page_554.json", [
        ("17.1. The Smale attractor", 60),
        ("17.2. The DA map and the Plykin attractor", 60),
    ])
    fire, info = _detect_chapter_local_sections(str(tmp_path))
    assert fire is True, info
    assert len(info["matched"]) >= 2


def test_running_headers_alone_do_not_fire(tmp_path):
    _page(tmp_path / "page_541.json", [
        ("16.2. Hyperbolic sets for smooth maps", 60),
        ("16.3. Continuity of entropy", 60),
    ])
    _page(tmp_path / "page_554.json", [
        ("17.1. The Smale attractor", 60),
        ("17.2. The DA map and the Plykin attractor", 60),
    ])
    fire, info = _detect_chapter_local_sections(str(tmp_path))
    assert fire is False, info


def test_body_headings_alone_do_not_fire(tmp_path):
    _page(tmp_path / "page_540.json", [("2. Hyperbolic sets for smooth maps", 500)])
    _page(tmp_path / "page_553.json", [("1. The Smale attractor", 500)])
    fire, info = _detect_chapter_local_sections(str(tmp_path))
    assert fire is False, info


def test_single_chapter_single_section_is_not_enough(tmp_path):
    _page(tmp_path / "page_540.json", [("2. Hyperbolic sets for smooth maps", 500)])
    _page(tmp_path / "page_541.json", [("16.2. Hyperbolic sets for smooth maps", 60)])
    fire, info = _detect_chapter_local_sections(str(tmp_path))
    assert fire is False, info
