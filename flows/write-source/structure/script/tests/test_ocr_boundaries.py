"""Regressions where a valid chapter skeleton still yielded a misplaced proof or exercise."""
import json

import pytest

from lib import boot

boot.setup()
import attach_content as ac
import build_structure as bs


def block(text, x, y, right, height=24):
    return {"text": text, "poly": [x, y, right, y, right, y+height, x, y+height]}


def page(root, n, *blocks):
    data = {"page": n, "text": blocks}
    (root / f"page_{n:03}.json").write_text(json.dumps(data), encoding="utf-8")


def test_proof_crossing_page_not_in_exercises(tmp_path):
    page(tmp_path, 1, block("定理1.1 测试", 60, 240, 440), block("证明 由假设可知", 60, 300, 480))
    page(tmp_path, 2, block("请参阅习题1.2", 55, 115, 270),
         block("由此得到所需的结论。", 60, 220, 460), block("□", 480, 222, 498),
         block("习题1.20", 180, 300, 320), block("习题1.2", 180, 420, 320),
         block("1. 求这个方程的解。", 60, 480, 350))
    ex = {"key": "1.2", "type": "exercise", "name": "习题 1.2", "page_start": 2}
    th = {"key": "定理1.1", "type": "theorem", "name": "定理1.1 测试", "page_start": 1}
    assert ac._item_anchor(str(tmp_path), ex) == (2, 420)
    chapter = {"key": "1", "type": "chapter", "page_start": 1, "page_end": 2,
               "sub_sec": [th, ex]}
    result, _ = ac.build_chapter_contract(str(tmp_path), chapter)
    theorem, exercise = (next(b for b in result["sub_sec"] if b["type"] == kind)
                         for kind in ("theorem", "exercise"))
    proof = next(b for b in theorem["sub_sec"] if b.get("type") == "proof")
    assert proof["page_end"] == 2 and "所需的结论" in str(proof)
    assert "求这个方程" in str(exercise) and "所需的结论" not in str(exercise)


@pytest.mark.parametrize("prefix", ["", "3-4. ", "3-4 "])
def test_same_page_folded_heading_beats_running_head(tmp_path, prefix):
    title = "Geometry of Curves"
    page(tmp_path, 1, block(prefix + title + " 124", 530, 55, 850),
         block("Previous exercise ends here.", 50, 210, 800),
         block(prefix + "Geometry of", 60, 350, 400), block("Curves", 60, 384, 230))
    key = "3-4" if prefix else "U1"
    node = {"key": key, "name": ("3-4 " if prefix else "") + title, "page_start": 1}
    assert ac._section_anchor(str(tmp_path), node) == (1, 350)


@pytest.mark.parametrize("x,y", [(680, 384), (60, 925)])
def test_distant_heading_fragments_are_not_joined(tmp_path, x, y):
    page(tmp_path, 1, block("Geometry of", 60, 350, 400), block("Curves", x, y, x+150))
    assert bs._find_title_pos(str(tmp_path), "Geometry of Curves", 1, 1) is None


def test_glued_words_and_case_retain_position(tmp_path):
    page(tmp_path, 1, block("MoreExamples", 60, 230, 460),
         block("LOCAL COORDINATES", 60, 330, 450), block("5.21ExampleCompute", 60, 490, 380))
    assert bs._find_title_pos(str(tmp_path), "More Examples", 1, 1) == (1, 230)
    assert bs._find_title_pos(str(tmp_path), "Local Coordinates", 1, 1) == (1, 330)
    assert bs._item_pos(str(tmp_path), {"page": 1, "key": "例5.21"}) == (1, 490)


def line(text, x, right, y=400):
    return dict(text=text, x=x, x1=right, y=y, bottom=y+20, page=1, kind="text")


def test_side_label_keeps_fragments_and_leaves_other_column():
    blocks = [line("Example 4", 60, 164), line("Find", 170, 220, 397),
              line("the minimum.", 230, 360, 397), line("Another column", 710, 940, 396)]
    ac._align_line_edges(blocks)
    assert [b["y"] for b in blocks] == [400, 400, 400, 396]
    originals = [line("1.2 Uniform Convergence", 60, 280), blocks[-1]]
    assert ac._drop_heading_residue(originals[1:], originals, originals[0]["text"]) == originals[1:]


@pytest.mark.parametrize("mark", ["口", "□", "∎", "Q.E.D.", "证毕"])
def test_qed_ends_after_last_equation_even_if_higher(mark):
    formula = dict(kind="formula", display=False, latex="u=v", page=1, x=60, x1=350, y=400, bottom=420)
    end = line(mark, 420, 446, 397)
    blocks = [line("Proof. By substitution,", 60, 300, 348), end, formula,
              line("Next topic.", 60, 310, 490)]
    ac._align_line_edges(blocks)
    ordered = sorted(blocks, key=lambda b: (b["y"], b["x"]))
    items, tail = ac._split_proofs("1", ac._filter_noise(ordered, 800, 1))
    assert items[0]["sub_sec"][-2]["formula"] == "u=v"
    assert tail == [blocks[-1]]
    other = line(mark, 910, 933, 397)
    ac._align_line_edges([other, formula])
    assert other["y"] == 397


def test_proof_start_can_also_be_end():
    first = line("Proof. Direct. □", 60, 260)
    second = line("Applications.", 60, 290, 460)
    _, tail = ac._split_proofs("1", [first, second])
    assert tail == [second]


def test_short_last_line_precedes_right_aligned_qed_in_same_column():
    blocks = [line("Proof. This gives the", 80, 830, 370),
              line("□", 812, 830, 397), line("desired result.", 80, 235)]
    ac._align_line_edges(blocks)
    items, tail = ac._split_proofs("1", sorted(blocks, key=lambda b: (b["y"], b["x"])))
    assert not tail
    assert items[0]["sub_sec"][-2]["text"] == "desired result."
