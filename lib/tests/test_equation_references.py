"""Equation references must resolve even when the source and delivered notes agree."""
import pytest

from lib.equation_references import equation_references, reference_ignores, unit_reference_problems


def display(tex):
    return "$$\n" + tex + "\n$$"


left = display(r"a=x\tag{8.4.2}")
middle = display(r"b=y")
right = display(r"c=z\tag{8.4.4}")
cite = "显然，假定（8.4.4）比（8.4.3）要强。"


def chapter(*bodies, ref=cite):
    return "\n\n".join([left, *bodies, right, ref])


def test_local_reference_points_to_a_single_missing_equation():
    text = chapter(middle)
    hits = equation_references(text)
    assert len(hits) == 1
    line, blocking, msg = hits[0]
    assert text.splitlines()[line-1] == cite
    assert blocking and "(8.4.3)" in msg and "第 5 行" in msg
    assert not equation_references(text.replace("b=y", r"b=y\tag{8.4.3}"))
    assert not equation_references(chapter())
    assert not equation_references(chapter(middle, ref="The proof is complete."))
    assert not equation_references(text.replace("8.4.4", "8.5.4"))


@pytest.mark.parametrize("ref", [
    "Lemma (8.4.3) applies.", "参见定理（8.4.3）。", "See Figure (8.4.3).",
    "See $(8.4.3)$.", "`See (8.4.3)`", "```md\nSee (8.4.3)\n```",
    "See (8.4.3) in Chapter 1.", "由（8.4.3）节可知。",
    "See Theorems (8.4.2) and (8.4.3).", "参见定理（8.4.2）及（8.4.3）。",
    "Figures (8.4.1), (8.4.2), and (8.4.3).", "参见图（8.4.1）、（8.4.2）与（8.4.3）。",
])
def test_other_domains_are_not_references_to_equations(ref):
    assert not equation_references(chapter(middle, ref=ref))


@pytest.mark.parametrize("ref", [
    "By Eq.(8.4.3) this follows.", "By formula (8.4.3), the claim follows.",
    "将（8.4.3）代入上式即可。", "图（8.4.3）\n\nFrom (8.4.3) we obtain this bound.",
    "由式 $(8.4.3)$ 可知。", "By Eq. $(8.4.3)$, this follows.",
    "See Theorem (8.4.2) and equation (8.4.3).",
    "See Equations (8.4.2) and (8.4.3).",
])
def test_local_citations_in_prose(ref):
    assert equation_references(chapter(middle, ref=ref))[0][1]


@pytest.mark.parametrize("placed", [
    "(8.4.3)\n" + middle, middle + "\n\n（8.4.3）",
    display(r"b=y\qquad (8.4.3)"), "Equation (8.4.3) is\n\n" + middle,
    "得到图 (8.4.3)\n\n<img src='x'>\n\n" + middle,
    "对式 (8.4.2) 求导，得式 (8.4.3)：\n\n" + middle,
    "Differentiating Equation (8.4.2) yields Equation (8.4.3):\n\n" + middle,
])
def test_plain_labels_and_diagrams_are_not_missing(placed):
    assert not equation_references(chapter(placed))


@pytest.mark.parametrize("extra", ["See (2.2).", "由（2.2）", "参见式（2.2）。", ""])
def test_unrelated_intro_or_decimal_does_not_supply_missing_label(extra):
    text = "\n\n".join([display(r"a=x\tag{2.1}"), middle, display(r"c=z\tag{2.3}"),
                       "由式（2.2）可知。"])
    hits = equation_references(text + "\n\n" + extra + "\n\n" + display("u=f (2.2)"))
    assert hits and hits[0][1]


def test_ambiguous_and_exempt_references_do_not_block(tmp_path):
    assert not equation_references(chapter(middle, display("a=b")))[0][1]
    (tmp_path / "ignore_ch8.json").write_text('{"8.4-3": "verified"}', encoding="utf-8")
    (tmp_path / "ignore_fig_ch8.json").write_text('["8.4.2"]', encoding="utf-8")
    ignored = reference_ignores(tmp_path, "ch8", ["3#4.1"])
    assert ignored == {"3#4.1", "8.4.3"}
    assert not equation_references(chapter(middle), ignored)[0][1]
    assert reference_ignores(tmp_path, "ch7", []) == set()
    text = middle + "\n（式 10.1，编号从略）或简写为……"
    assert not equation_references(text)[0][1]
    assert not equation_references(text, {"10.1"})


def test_numbering_across_included_units_only():
    records = [({"file": "a"}, left), ({"file": "b"}, middle),
               ({"file": "c"}, right), ({"file": "d"}, cite)]
    issues = list(unit_reference_problems(records))
    assert len(issues) == 1 and "单元 d 正文 L1" in issues[0]
    assert not list(unit_reference_problems(records, {"8.4.3"}))
    records[1][0]["merge"] = False
    assert not list(unit_reference_problems(records))


def test_scoped_waiver_stays_with_the_candidate(tmp_path):
    ignored = reference_ignores(tmp_path, "ch3", ["7.2#8.4-3"])
    text = chapter(middle)
    for heading in ["", "## §3.4 Test\n", "## §7.20 Different\n"]:
        assert equation_references(heading + text, ignored)[0][1]
    assert not equation_references("## §7.2 Target\n" + text, ignored)[0][1]
    assert equation_references("## §3.4 Test\n" + text.replace(cite, "## §7.2 Target\n"+cite), ignored)[0][1]


def test_grouped_and_named_results():
    a = display(r"x=y\tag{8.4.3a}")
    b = display(r"x=z\tag{8.4.3b}")
    assert not equation_references(chapter(a, b))
    assert equation_references(chapter(a))
    assert equation_references(chapter("## §3.1 A", a, "## §3.2 B", b))
    assert not equation_references(chapter("**8.4.3 反演公式 (Inversion Formula)**", middle))
    assert equation_references(chapter("**8.4.3 Other result**", middle))
