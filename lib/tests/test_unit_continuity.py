"""Cases where matching the merged chapter to its source is insufficient."""
import pytest

from lib.section_boundary import scan_chapter_files, scan_text
from lib.unit_continuity import transitions
from lib.unit_integrity import delivery_integrity, duplicate_bodies


def records(*pairs):
    return [({"file": f"{i}.md", "type": kind}, text)
            for i, (kind, text) in enumerate(pairs, 1)]


def check_delivery(rows):
    units, bodies = zip(*rows)
    return delivery_integrity(units, bodies, [None] * len(rows), "\n\n".join(bodies))


@pytest.mark.parametrize("rows", [
    records(("item", "**定理 3.1** 设 $A$ 为非负不可约矩阵，则"),
            ("section", "## §3.2 习题")),
    records(("item", "**Proposition 3.1** If the series is convergent, then"),
            ("section", "## Exercises")),
    records(("desc", "This argument finally supplies a uniform bound for the")),
    records(("item", "The two maps agree; we leave the verification of the last identity to the reader."),
            ("desc", "We leave the verification of the last identity to the reader.")),
    records(("desc", "The necessary and sufficient condition for this system to have a unique solution "
             "is\n\n$$\nx>0\n$$\n\nfor each parameter."),
            ("item", "**Lemma 2.7.** The necessary and sufficient condition for this system to have "
             "a unique solution is $x>0$ for each parameter.")),
])
def test_block_at_merge_and_verify_even_if_the_chapter_matches(rows):
    problems = duplicate_bodies(rows)
    assert problems and "1.md" in problems[0]
    errors, _ = check_delivery(rows)
    assert problems[0] in errors
    rows[0][0]["merge"] = False
    assert not duplicate_bodies(rows)
    assert not check_delivery(rows)[0]


def test_overlap_uses_manifest_order_and_omission_policy():
    body = "Each vector admits a unique representation in this basis."
    rows = records(("item", "The calculation is complete.\n\n> " + body),
                   ("exercise", "A problem not intended for delivery."),
                   ("desc", body))
    rows[1][0]["merge"] = False
    rows[0][0]["file"] = "z.md"
    assert any("z.md → 3.md" in error for error in duplicate_bodies(rows))
    assert not duplicate_bodies(rows[::-1])


def test_nearly_repeated_proof_is_review_only():
    proof = ("We choose disjoint intervals around the critical points and restrict each branch "
             "to one of these intervals. The resulting functions agree on every intersection "
             "and therefore determine a unique continuous function on the union.")
    rows = records(("item", "**Lemma 3.7** Statement.\n\n> **Proof.** " + proof),
                   ("desc", "**Proof.** " + proof.replace("every", "each")))
    assert not duplicate_bodies(rows)
    errors, review = check_delivery(rows)
    assert not errors and len(review) == 1
    assert "1.md → 2.md" in review[0]


def test_longer_match_after_repeated_short_phrase_across_intervening_unit():
    phrase = "The following bound is uniform in the parameter."
    proof = " ".join(f"On the interval numbered {i} the same estimate holds." for i in range(9))
    rows = records(("item", "**Example 1.2** " + "A separate introductory sentence. " * 6 +
                    "\n" + proof + "\n" + phrase),
                   ("item", "**Recall.** The previous example concerns a different norm."),
                   ("item", "**Lemma 1.3** " + phrase + "\n$$\n|x| < 1\n$$\n" + proof))
    assert any(not level and "1.md → 3.md" in msg for level, msg in transitions(rows))


def test_greater_than_at_display_line_start_must_not_disappear():
    intro = "Every admissible function is subject to the following additional restriction"
    first = intro + "\n\n$$\nx\n> y\n$$\n\non the stated domain."
    second = "**Theorem 2.1** " + first.replace("> y", "y")
    assert not duplicate_bodies(records(("desc", first), ("item", second)))


@pytest.mark.parametrize("pairs", [
    [("desc", "The next result is"), ("item", "**Theorem 1.1** All points are isolated.")],
    [("item", "**定理 3.1** 设 $A$ 为非负不可约矩阵，则"), ("desc", "$$\nx=1\n$$")],
    [("desc", "The proof is left to the"), ("desc", "reader.")],
    [("desc", "We obtain $n!$ and $k!$ from the product. The identity holds!")],
    [("desc", "~~~text\nA function admitting the\n~~~")],
    [("exercise", "Determine the determinant of the given linear map in this basis. Use expansion."),
     ("exercise", "Determine the determinant of the given linear map in this basis. Use reduction.")],
    [("item", "**Theorem 1.2** Let a compact metric space be equipped with a positive measure. "
              "Then continuous functions are integrable."),
     ("item", "**Theorem 1.3** Let a compact metric space be equipped with a positive measure. "
              "Then closed sets are measurable.")],
])
def test_legitimate_transitions(pairs):
    assert not list(transitions(records(*pairs)))


def test_sentence_and_punctuation_ambiguity_do_not_block():
    rows = records(("desc", r"Thus $d x^i \, !$ The coordinate change is defined by"),
                   ("section", "## §2.2 New material"))
    errors, review = check_delivery(rows)
    assert not errors and len(review) == 2
    assert all("1.md" in msg for msg in review)
    assert not duplicate_bodies(rows)


def test_early_review_preserves_proof_and_matches_delivery():
    text = r"$\exists y \, (\alpha\in A \land \, z = B_\alpha \land x\in z)$"
    rows = records(("item", "**推论 1.1** " + text))
    review = []
    assert not duplicate_bodies(rows, review=review)
    assert len(review) == 1 and "量词" in review[0] and "1.md" in review[0]
    assert check_delivery(rows) == ([], review)
    for good in [text.replace("exists y", "exists z"), text.replace("B_", "y + B_"),
                 r"$\exists y (x \in z)$", r"$\exists y (\forall z (z = t \land x\in z))$"]:
        assert not list(transitions(records(("item", good))))


@pytest.mark.parametrize("left,kind,right", [
    ("**Counting** A problem originally posed by", "desc", "**Example 3.** A pair of rabbits."),
    ("**兔子问题** 这个问题最早由", "desc", "**例 3** 某位数学家提出。"),
    ("d. Find a parametrized curve such that", "item", "## §6 New material"),
    ("d. 证明存在一条闭曲线满足下列条件，使得", "item", "## §6 下一节"),
    ("The two real functions $f$ and $g$ defined by", "exercise", "## §1 A construction"),
])
def test_dangling_phrase_before_new_unit(left, kind, right):
    rows = records((kind, left), ("section" if right.startswith("#") else "item", right))
    errors = duplicate_bodies(rows)
    assert errors and errors == check_delivery(rows)[0]
    assert not duplicate_bodies(records((kind, left), ("desc", "$$\nx = 2.\n$$")))


def test_shared_derivation_needs_order_and_an_independent_anchor():
    eq = [r"$\phi\colon A\times B \longrightarrow C$",
          r"$\phi(a,b)=\operatorname{tr}(a)\operatorname{tr}(b)$",
          r"$\phi(I_n,I_n)=\operatorname{tr}(I_n)^2$"]
    example = "**Example 4.2.** Given " + ", we obtain ".join(eq) + "."
    def check(before):
        return duplicate_bodies(records(("desc", before), ("item", example)))
    assert check("Start with " + ". Next ".join(eq) + ".")
    assert not check("The next example uses " + ", ".join(eq) + ".")
    assert not check("Start with " + ". Next ".join(reversed(eq)) + ".")
    assert not check("Use " + ", ".join(eq).replace(")^2", ")^3") + ".")
    assert not check("**Example 4.1.** Compare " + ", ".join(eq) + ".")


def test_proof_end_repeated_before_exercise_not_inside_problem():
    chain = " and ".join(f"$a_{{{n}}}=b_{{{n}}}+c_{{{n}}}+d_{{{n}}}$" for n in range(3))
    proof = ("item", "**Theorem 1.3.** Statement.\n\n> **Proof.** " + chain + ".")
    intro = "**Exercises 1.2**\n\nIn the proof of the theorem, "
    assert duplicate_bodies(records(proof, ("exercise", intro + chain + ".\n\n1. Find a solution.")))
    assert not duplicate_bodies(records(proof, ("exercise", intro + "we used:\n\n1. Show " + chain)))


def test_conflicting_dimensions_require_two_matches_and_overlapping_prose():
    shared = ("At each point in this open set the derivative acts on the chosen vector. "
              "We evaluate the derivative at the inverse image to obtain its coordinate components. ")
    def calc(name, rows):
        return "$$\n" + name + r"=\begin{pmatrix}" + rows + r"\end{pmatrix}" + "\n$$\n"
    square = r"1&1\\x&-y"
    row = r"x&-y"
    a = ("item", "**Example 1.** " + shared + "\n" + calc("DF(x)", square) + calc("DF(y)", square))
    b = ("desc", shared + "\n" + calc("D F(x)", row) + calc("D F(y)", row))
    errors, _ = check_delivery(records(a, b))
    assert any("2×2" in m and "1×2" in m for m in errors)
    assert not duplicate_bodies(records(a, ("desc", shared + "\n" + calc("DF(x)", row))))
    assert not duplicate_bodies(records(a, ("desc", b[1].replace("D F", "D G"))))
    assert not duplicate_bodies(records(a, ("desc", b[1].replace(shared, "A different problem."))))


def test_prose_in_empty_section_is_located_in_original_split_file(tmp_path):
    first, second = tmp_path / "a.md", tmp_path / "b.md"
    first.write_text("# Chapter 7\n## §7.1 Intro\nLocal notation.", encoding="utf8")
    second.write_text("# Chapter 7\n## §7.2 Suppose the map extends and that\n"
                      "## §7.3 The space of continuous functions\nText.", encoding="utf8")
    findings, _ = scan_chapter_files([first, second])
    assert [(r["file"], r["file_line"]) for r in findings if "prose_heading" in r["kinds"]] == [
        ("b.md", 2)]
    assert all(r["severity"] != "blocking" for r in findings)
    titles = ["## §1.1 The Image of a Projective Variety is Closed",
              "## §1.2 Hausdorff Spaces and Compactness",
              "## §1.3 Example: Let this be an explicitly labelled example"]
    assert not any("prose_heading" in r["kinds"] for r in scan_text(titles))
