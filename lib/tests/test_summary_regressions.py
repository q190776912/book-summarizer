from lib.section_boundary import scan_text, scan_chapter_files
from verify.format_verify.script.check_mathjax import lost_command_problems


def test_lost_tex_notation_and_exclusions():
    text = r"""$$
lim_{k to infty} | f_k -|_p = 0
$$
> $begin{array}{r}x end{array}$
$x + mathbf {R}$
"""
    assert [ln for ln, _ in lost_command_problems(text)] == [2, 4, 5]
    good = r"""$\lim_{k\to\infty}\|f_k-f\|_p=0$ and $\text{left and right}$
$\operatorname{varphi}$ and $\epsilon \leq \varepsilon$
~~~tex
$lim_{k to infty}$
~~~
"""
    assert not list(lost_command_problems(good))


def test_title_identity_preserves_number_and_parent():
    lines = ["## §3.3 Functions", "### 1. Examples", "first.",
             "## §3.4 Functions", "### 1. Examples", "second.",
             "### 1. Examples", "third."]
    assert [r["line"] for r in scan_text(lines) if "dup_heading" in r["kinds"]] == [7]


def test_missing_tables_include_empty_headings():
    lines = ["## §2.1 Table", "## §2.2 表", "Some definitions.",
             "## §2.3 Table", "| x | y |", "## §2.4 表", '<img src="fig.png">']
    assert [r["line"] for r in scan_text(lines) if "table_without_body" in r["kinds"]] == [1, 2]


def test_neighbouring_split_files_report_both_locations(tmp_path):
    a, b, c = [tmp_path / (s + ".md") for s in "abc"]
    overlap = "This proof ends by using the unique extension to the algebraic closure."
    a.write_text("# A\nSome introduction", encoding="utf8")
    b.write_text('# A\n' + overlap + '\n<img src="g.png">', encoding="utf8")
    c.write_text('# B\n' + overlap + '\n<img src="g.png">', encoding="utf8")
    rows, _ = scan_chapter_files([a, b], next_files=[c])
    assert [(r["file"], r["file_line"]) for r in rows] == [("b.md", 2), ("b.md", 3)]
    assert "c.md L2" in rows[0]["detail"]
    assert not scan_chapter_files([a, b])[0]
