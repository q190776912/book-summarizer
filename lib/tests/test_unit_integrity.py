"""单元门控和交付核对必须独立于 OCR、翻译及位置覆盖率。"""
from lib.unit_integrity import delivery_integrity, duplicate_bodies


def check(source, target, pos=0):
    return delivery_integrity([{"file": "x.md"}], [source], [pos], target)


def test_formula_changes_after_unique_prefix_block():
    for a, b in [("2^n", "27^n"), ("2^{nR-1} - 1", "2^{nR-1}"),
                 (r"\alpha x", r"\alphax"), (r"\hat x", r"\bar x")]:
        header = "A unique first line\n"
        errors, _ = check(header + "$" + a + "$", header + "$" + b + "$")
        assert errors and "公式内容不同" in errors[0]


def test_tag_count_and_swap_block_even_with_same_chapter_set():
    a = r"$$x\tag{2.1}$$" + "\n"
    b = r"$$y\tag{2.2}$$"
    assert check(a + b, a + b.replace("2.2", "2.1"))[0]
    swapped = a.replace("2.1", "2.2") + b.replace("2.2", "2.1")
    assert check("same " + a + b, "same " + swapped)[0]
    assert check(a, a + a)[0]


def test_display_relation_at_start_of_line_is_not_a_quote():
    assert check("test $$x\n> y$$", "test $$x\ny$$")[0]
    assert check("test\n> $$\n> x\n> > y\n> $$", "test\n> $$\n> x\n> y\n> $$")[0]


def test_omitted_units_and_presentation_changes():
    x = r"$$\operatorname* {l i m}_{n} x \ast y$$"
    y = r"$$\operatorname{lim}\limits\_{n} x * y$$"
    assert check(x, y) == ([], [])
    assert check("one\n---\ntwo", "one\ntwo") == ([], [])
    assert delivery_integrity([{"file": "z", "merge": False}], [r"$x\tag{2.3}$"],
                              [0], "") == ([], [])
    assert check("this is revised", "this is rephrased")[1]
    assert check(None, "content")[0]


def test_shared_location_and_duplicate_before_merge():
    a = {"type": "item", "file": "a", "key": "B.2"}
    b = {"type": "item", "file": "b", "key": "B.3"}
    x = "**Theorem B.3** An identical theorem and proof in both files."
    errors, _ = delivery_integrity([a, b], [x, x], [0, 0], x)
    assert any("同一处" in x for x in errors)
    assert duplicate_bodies([(a, x), (b, x)])
    assert not duplicate_bodies([(a, x), (dict(b, merge=False), x)])
    assert not duplicate_bodies([(a, "Proof"), (b, "Proof")])
    assert not delivery_integrity([a, b], [x, x], [None, None], x + x)[0]
