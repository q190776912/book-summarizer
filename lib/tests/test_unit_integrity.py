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


def test_containment_without_same_start_is_checked_at_both_stages():
    parts = [{"type": "item", "file": "a"}, {"type": "desc", "file": "b"}]
    short = ("This argument uses an independent hypothesis. "
             "The following construction verifies all the required conditions for the given example.")
    long = "**Lemma 1.2** Some introductory text\n\n" + short
    for units, bodies in [(parts, [long, short]), (parts[::-1], [short, long])]:
        assert any("包含" in s for s in duplicate_bodies(zip(units, bodies)))
        assert delivery_integrity(units, bodies, [0, 32], long)[0]
    assert not duplicate_bodies([(parts[0], long), (dict(parts[1], merge=False), short)])
    assert not duplicate_bodies([(parts[0], long), (parts[1], short[:20])])


def test_numbered_overlap_requires_independent_evidence():
    a = {"type": "exercise", "file": "ex"}
    b = {"type": "item", "file": "eg"}
    body = "\n1. " + "设样本独立且来自具有有限二阶矩的总体，比较下列各估计量的方差。" * 2
    first = "**习题 6.1**" + body + "\n2. 求样本均值。"
    second = "**例 6.1.6** 计算结果。\n\n**习题6.1**" + body + "\n2. 求均值。"
    assert duplicate_bodies([(a, first), (b, second)])
    for other in (second.replace("习题", "定理"), second.replace("习题6.1", "习题6.12"),
                  second.replace("设样本独立", "假设不独立")):
        assert not duplicate_bodies([(a, first), (b, other)])


def test_named_statement_and_rendered_prose_reference_are_distinct():
    formula = "\n\n$$\n" + " + ".join(f"x_{n}" for n in range(15)) + "\n$$"
    records = [({"type": "item", "file": "t"}, "**Lemma 4.4.2** Let X be a surface." + formula)]
    another = {"type": "desc", "file": "d"}
    assert not duplicate_bodies(records + [(another, "Lemma 4.4.2 is related to this estimate." + formula)])
    assert duplicate_bodies(records + [(another, "**Lemma 4.4.2** A rewritten statement." + formula)])


def test_repeated_prose_inside_one_unit():
    para = "An extension of this algebra is called separable if every such extension is semisimple."
    assert duplicate_bodies([({"type": "desc", "file": "d"}, para + para)])
    assert not duplicate_bodies([({"type": "desc", "file": "d"}, para)])


def test_table_permutation_requires_the_same_unique_rows():
    table = "| city | rain | sun |\n|---|---|---|\n| rain | .4 | .1 |\n| sun | .1 | .4 |"
    swap = table.replace("| rain | sun |", "| sun | rain |")
    assert any("列序" in s for s in check(table, swap)[0])
    assert not check(table, swap.replace(".4", ".3"))[0]
    assert not check(table, table + "\n\n" + swap)[0]


def test_editorial_change_needs_context():
    unit = "**例 4.2** 这是估计量的一致性。"
    md = unit.replace("一致性", "相合性")
    def compare(original):
        return delivery_integrity([{"file": "a"}], [unit], [0], md,
                                  read_original=lambda _: original)
    assert compare("UMVU. The uniformity of this conclusion.")[0]
    assert not compare("UMVU and consistency.")[0]
    assert not check(unit, md)[0]
    assert check("**Example 3.4** This example has no body text.", "**Example 3.4** Added content.")[0]
    assert check("The map (modulo constants） is well defined.", "The map (modulo constants is well defined.")[0]
    assert not check("The map (modulo constants） is well defined.", "The map (modulo constants) is well defined.")[0]


def test_equivalence_qualifiers_checked_before_and_after_merge():
    from lib.translation_integrity import translation_problems
    unit = {"type": "item", "file": "example.md"}
    for src, bad, good, contrast in [
        ("A smooth structure unique up to diffeomorphism.", "在同胚意义下唯一。", "在微分同胚意义下唯一。",
         "Classify the spaces up to homeomorphism."),
        ("The curves are freely homotopic.", "这两条曲线自由同痕。", "这两条曲线自由同伦。",
         "They are also isotopic."),
    ]:
        assert translation_problems([(unit, src, bad)], "cn")
        assert delivery_integrity([unit], [bad], [0], bad, read_original=lambda _, text=src: text)[0]
        assert not translation_problems([(unit, src, good)], "cn")
        assert not translation_problems([(unit, src + " " + contrast, bad)], "cn")
        assert not translation_problems([(unit, src, bad)], "en")


def test_conjunction_between_formulas_is_valid():
    unit = {"type": "exercise", "file": "1"}
    first = "$$\ny=1\n$$\n\n与\n\n"
    second = "$$\nx=2\n$$\n\n"
    assert not duplicate_bodies([(unit, first + second + "求和。")])
    assert duplicate_bodies([(unit, first + "求常数 c。")])


def test_chapter_intro_overlap_and_unclosed_numbered_step():
    chapter = {"type": "chapter", "file": "ch"}
    desc = {"type": "desc", "file": "desc"}
    intro = "前面讨论了一元函数的连续性。本章将要讨论多元函数的连续性。" * 3
    assert duplicate_bodies([(chapter, "# 标题\n" + intro + "\n## §1"),
                             (desc, intro.replace("。", "，") + "现在从积集开始。")])
    assert duplicate_bodies([(desc, "> 1. **检查良定义性。先取任意代表元。")])
    assert not duplicate_bodies([(desc, "> 1. **检查良定义性。**先取任意代表元。")])


def test_unique_qualifier_insertion_blocks_but_general_rewrite_does_not():
    intro = "下面给出一个含未知参数的估计问题，其中假设估计量具有有限方差。"
    source = intro + "对于任一估计量都有如下结论。"
    assert check(source, source.replace("任一估计量", "任一无偏估计量"))[0]
    assert check(source.replace("任一估计量", "任一无偏估计量"), source)[0]
    assert check("对于任一无偏估计量，" + intro, "对于任一估计量，" + intro)[0]
    assert not check(source, source.replace("任一", "每一个"))[0]
    assert not check(source, (source.replace("任一", "任一无偏") + "\n") * 2)[0]
