"""Regression tests for the same-page section-heading ↔ numbered-item order check.

Katok ch16/ch17 (2026-12-22): page-monotonicity (gate ⑪) allows same-page ties,
B-layer ORDERING only compares numbered items inside one section prefix and never
sees `## §N.M` headings, so two shapes slipped through every gate:

  * a section's own head item sits BEFORE that section's heading on the same page;
  * the previous section's exercise sits AFTER the next section's heading.

These tests pin both shapes as BLOCKING while keeping legitimate nested-section
and chapter-level two-component numbering silent.
"""
import lib.boot as b
b.setup()

from lib.unit_order import (check_contract_anchors, check_same_page_section_order,
                            check_unit_order)


def _sec(key, page, children=None):
    return {"key": key, "type": "section", "page_start": page, "page_end": page,
            "consolidated": False, "sub_sec": children or []}


def _item(key, page, ntype="theorem"):
    return {"key": key, "type": ntype, "page_start": page, "page_end": page}


def _contract(*nodes, root_page=540):
    return {"key": "17", "type": "chapter", "page_start": root_page, "page_end": 560,
            "sub_sec": list(nodes)}


def test_previous_section_tail_after_new_heading_is_flagged():
    c = _contract(
        _sec("17.1", 558, [_item("17.1.1", 558, "exercise")]),
        _sec("17.2", 558, [_item("17.2.1", 558, "lemma")]),
    )
    # simulate the broken contract: exercise 17.1.1 is registered under §17.2,
    # after that section's heading, both on p558
    c["sub_sec"][1]["sub_sec"] = [
        _item("17.1.1", 558, "exercise"), _item("17.2.1", 558, "lemma")]
    p = check_same_page_section_order(c)
    assert len(p) == 1 and "上一节尾巴跨节" in p[0], p
    assert check_contract_anchors(c) == p  # wired into build-time闸


def test_current_section_head_before_own_heading_is_flagged():
    c = _contract(
        _item("定理16.2.1", 541),
        _sec("16.2", 541, [_item("推论16.2.3", 542, "corollary")]),
    )
    p = check_same_page_section_order(c)
    assert len(p) == 1 and "本节开头留在上一节末尾" in p[0], p
    units = [{"type": "item", "key": "定理16.2.1"},
             {"type": "section", "key": "16.2"},
             {"type": "item", "key": "推论16.2.3"}]
    up = check_unit_order(c, units)
    assert len(up) == 1 and "本节开头留在上一节末尾" in up[0], up


def test_correct_order_and_nested_subsections_are_silent():
    c = _contract(
        _sec("16.1", 540, [_item("定理16.1.1", 540)]),
        _sec("16.2", 541, [_item("定理16.2.1", 541),
                           _sec("16.2.1", 541, [_item("引理16.2.2", 541, "lemma")])]),
    )
    assert check_same_page_section_order(c) == []
    assert check_contract_anchors(c) == []
    units = [{"type": "item", "key": "定理16.1.1"},
             {"type": "section", "key": "16.2"},
             {"type": "item", "key": "定理16.2.1"},
             {"type": "section", "key": "16.2.1"},
             {"type": "item", "key": "引理16.2.2"}]
    assert check_unit_order(c, units) == []


def test_two_component_chapter_level_numbers_are_not_inferred():
    # Exercise 2.6 is a chapter-level exercise (not §2.6); Koopman 评注5.3 is a
    # chapter-level remark. Guessing a section from these 2-component numbers
    # produced 40+ false positives in the full-corpus census.
    c = _contract(
        _sec("2.5", 102, [_item("2.5", 102, "exercise")]),
        _sec("2.6", 108, [_item("2.6-1", 108, "theorem")]),
    )
    c["sub_sec"][0]["sub_sec"].append(_item("2.6", 102, "exercise"))
    assert check_same_page_section_order(c) == []
