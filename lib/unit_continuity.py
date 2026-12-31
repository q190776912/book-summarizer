"""Look for broken or duplicated transitions even when both copies agree.

The manifest defines reading order. Only literal evidence or a clearly
unfinished statement can block a merge. Similar neighbouring arguments,
including repeated displays, are leads for checking the printed page.
"""
import re
from collections import deque

# Do not compare sampled text for equality. Normalisation here is lossy.
_LAYOUT = re.compile(
    r"\\(?:left|right|quad|qquad|displaystyle|blacksquare|square)\b|"
    r"\\(?:begin|end)\{aligned\}|\\[,!; ]|\\\\|\*\*|(?<!\\)[&$]|\s+")
_SCRIPT = re.compile(r"([_^])\{([0-9a-zA-Z*])\}")
_LABEL = re.compile(r"^\*\*[^*\n]{1,100}\*\*[：:]?\s*")
_MATH = re.compile(r"(?<!\\)\$\$.*?(?<!\\)\$\$|(?<!\\)\$[^$\n]*?(?<!\\)\$", re.S)
_PROSE = re.compile(r"[A-Za-z\u4e00-\u9fff]")
_RESULT = re.compile(r"^\*\*[^*\n]*(?:定理|命题|引理|推论|theorem|lemma|proposition|corollary)", re.I)
_INCOMPLETE = re.compile(
    r"\b(?:the|and|or|of|for|by|in|is|are|such that|we let|will|if|to|with|that|then)$"
    r"|(?:，且|，则|，使得|。设|就有|由|在|为|是|中有)$", re.I)
_BROKEN_INTRO = re.compile(
    r"(?:\band|，且|\b(?:prove|show|establish|derive) (?:in|the)|\$\s*(?:is|are|为))$", re.I)
_CONDITION = re.compile(r"[,，]\s*(?:则|then)$", re.I)
_BANG = re.compile(r"(?<![\\$])\$(?!\$)[^$\n\x60]+\\[,;]\s+!\s*\$(?:\s+[A-Z]|$)", re.M)
_BULLET = re.compile(r"(?m)^[ \t]*[-+*][ \t]+(?=\([a-z0-9]+\))")
_TABLE = re.compile(r"(?m)^[ \t]*\|?[ \t]*:?-{3,}:?[ \t]*\|[ \t]*:?-{3,}")
_EXERCISES = re.compile(r"^#{1,6}\s+.*(?:习题|练习|exercises?\b|problems?\b)", re.I)
_NEW_ITEM = re.compile(r"^\*\*(?:例|习题|练习|证明|example\b|exercise\b|proof\b)", re.I)
_CONTINUED = re.compile(r"^(?:[（(]接上题|[（(]续[）)]|\(continued\))", re.I)
_EXAMPLE = re.compile(r"^\*\*(?:example|例题?)\s*(\d+(?:[.-]\d+)*)(?!\d|[.-]\d)", re.I)
_EXERCISE = re.compile(r"^\*\*(?:习题|练习|exercises?\b|problem\b)", re.I)
_PREVIEW = re.compile(r"\b(?:next|following|previous)\s+(?:example|problem)\b|"
                      r"\b(?:recall|revisit)\b|下例|下一例|回顾|上例|前例", re.I)
_EXISTS = re.compile(r"\\exists\s*([a-zA-Z])(?![a-zA-Z])\s*(?:\\[,;]\s*)?\(")
_MATRIX = re.compile(
    r"([^=]{2,120})=\s*\\begin\{([pbvBV]?matrix)\}(.*?)\\end\{\2\}\s*[,.;，。]?", re.S)
_EDGE = 1800


def _key(text):
    return _SCRIPT.sub(r"\1\2", _LAYOUT.sub("", _BULLET.sub("", text)))


def _runs(left, right):
    """Find long matches on bounded edges, advancing through the right side.

    A short phrase at the end of the first proof can recur at the beginning
    of the second. Don't let that hide a much longer match further along.
    """
    width = 24
    j = previous = 0
    while j + width <= len(right):
        i = left.find(right[j:j + width])
        if i < 0:
            j += width // 2
            continue
        start, head = i, j
        while start and head > previous and left[start - 1] == right[head - 1]:
            start -= 1
            head -= 1
        i += width
        j += width
        while i < len(left) and j < len(right) and left[i] == right[j]:
            i += 1
            j += 1
        yield start, head, i, j
        previous = j


def _overlap(left, right, description, gap):
    """Report a repeated tail or near-containment, not a common opening."""
    if min(len(left), len(right)) < 50:
        return
    runs = list(_runs(left, right))
    if not runs:
        return
    best = max(runs, key=lambda r: r[2] - r[0])
    lo, _, hi, _ = best
    longest = hi - lo
    if longest < 50:
        return
    # Extend around the longest match. Only count ordered, disjoint
    # fragments on both sides of it, never multiple copies of a formula.
    start, head, end, stop = best
    size = longest
    pivot = runs.index(best)
    for a, b, c, _ in reversed(runs[:pivot]):
        if c <= start:
            start, head = a, b
            size += c - a
    for a, _, c, d in runs[pivot + 1:]:
        if a >= end:
            end, stop = c, d
            size += c - a
    # A full explanation can also precede the labelled item. Two numbered
    # results often share their assumptions, so require a distinct tail.
    if start >= 100 and longest >= 300 and len(left) - end <= 60:
        return left[lo:hi]
    if gap or (not description and (start < 100 or longest < 90 or size < 180)):
        return
    if description and size >= .9 * min(len(left), len(right)):
        return left[lo:hi]
    # A long calculation may be followed by a short comment on either side.
    if description and longest >= 350 and size >= .7 * min(len(left), len(right)):
        return left[lo:hi]
    if len(left) - end > 40 or head > 100 or size < 110:
        return
    if size >= .65 * max(len(left) - start, stop):
        return left[lo:hi]


def _paragraph(text):
    # The same displayed equation can occur inline in the second copy.
    return " ".join(_MATH.sub(lambda m: "$" + m[0].strip("$").strip() + "$", text).split())


def _exact_tail(left, right, left_type, right_type):
    """Require a complete independent paragraph, including its punctuation.

    Keep TeX operators and variable names. Never use the lossy overlap key.
    """
    if right_type == "desc":
        body = right
        if not left.endswith("\n" + right):
            # A separate sentence may have been capitalised after splitting.
            if (not re.match(r"[A-Z][a-z]", right) or
                    not left.endswith(("; " + right[0].lower() + right[1:],
                                       ". " + right))):
                return False
    elif left_type == "desc" and right_type == "item" and _LABEL.match(right):
        body = left
        if body[-1] != right[-1] or _paragraph(_LABEL.sub("", right)) != _paragraph(left):
            return False
    else:
        return False
    if not body.endswith((".", "。", "!", "！", "?", "？")) or body.startswith(("#", "|", "<")):
        return False
    return len(_PROSE.findall(_MATH.sub("", body))) >= 45


def _formulas(text):
    # Only compare entire expressions. Preserve TeX operators and text spacing.
    return [m[0].strip("$").strip() for m in _MATH.finditer(text)]


def _binding_hint(text):
    """Only flag a simple scope with an unused witness and a plausible replacement.

    Vacuous quantification is legal. Never change the formula automatically.
    """
    if r"\exists" not in text:
        return
    for math in _MATH.finditer(text):
        for match in _EXISTS.finditer(math[0]):
            variable = match[1]
            body, close, _ = math[0][match.end():match.end()+360].partition(")")
            if not close or "(" in body or r"\exists" in body or r"\forall" in body:
                continue
            if re.search(rf"(?<![\\a-zA-Z]){variable}(?![a-zA-Z])", body):
                continue
            witness = re.search(r"(?:^|\\land\b|\\wedge\b)\s*(?:\\[,;]\s*)?([a-zA-Z])\s*=", body)
            if witness and re.search(rf"\\in\s*{witness[1]}(?![a-zA-Z])", body[witness.end():]):
                return f"存在量词约束 {variable}，括号内等式与隶属关系使用 {witness[1]}，请对读原式"


def _repeated_calculation(left, right, left_type, right_type):
    """Require independent evidence beyond a common topic or a shared hypothesis."""
    if left_type == "desc" and right_type == "item" and (label := _EXAMPLE.match(right)):
        if "$" not in left or "$" not in right:
            return False
        before = _EXAMPLE.match(left)
        if before and before[1] != label[1]:
            return False
        if not before and (_PREVIEW.search(left) or left.startswith("**")):
            return False
        a, b = _formulas(left), _formulas(right)
        if len(b) < 3 or not a:
            return False
        # A description can contain additional material after a labelled example.
        # For an unlabelled description require the same opening and final result.
        if not before and (a[0] != b[0] or a[-1] != b[-1]):
            return False
        available = set(a)
        it = iter(a)
        matched = set()
        for expr in b:
            if len(expr) >= 10 and expr in available and expr in it:
                matched.add(expr)
        return len(matched) >= 3 and sum(map(len, matched)) >= 100
    if (left_type == "item" and right_type == "exercise" and _EXERCISE.match(right)
            and re.search(r"\*\*(?:证明|proof\b)", left, re.I)
            and re.search(r"证明中|in the proof of", right[:150], re.I)):
        # A complete chain from the end of the proof, before the first problem.
        prefix = re.split(r"(?m)^\s*1[.、]\s+", right, maxsplit=1)[0]
        chain = _formulas(left)[-3:]
        if len(set(chain)) == 3 and min(map(len, chain)) >= 20:
            other = _formulas(prefix)
            return any(other[j:j+3] == chain for j in range(len(other)-2))
    return False


def _matrix_shapes(text):
    """Collect only explicit rectangular displays with a single left-hand side."""
    shapes = {}
    for expr in _formulas(text):
        m = _MATRIX.fullmatch(expr)
        if not m or r"\begin" in m[3] or r"\dots" in m[3] or r"\cdots" in m[3]:
            continue
        key = re.sub(r"\\(?:left|right)\b|\\[,;! ]|\s+", "", m[1])
        rows = [row for row in m[3].split(r"\\") if row.strip()]
        widths = {row.count("&") + 1 for row in rows}
        if len(widths) == 1 and "(" in key:
            shapes.setdefault(key, set()).add((len(rows), widths.pop()))
    return {k: next(iter(v)) for k, v in shapes.items() if len(v) == 1}


def _matrix_conflicts(left, right):
    if left.count("matrix}") < 4 or right.count("matrix}") < 4:
        return []
    a, b = _matrix_shapes(left), _matrix_shapes(right)
    return [f"{k} ({r}×{c} / {b[k][0]}×{b[k][1]})"
            for k, (r, c) in a.items() if k in b and b[k] != (r, c)]


def _unfinished(text, following, kind=None):
    last = text.rsplit("\n", 1)[-1].strip()
    if len(last) < 14 or last.startswith(("#", "<", "|", "!", "$$", "\\")):
        return
    if not _INCOMPLETE.search(last) or not _PROSE.search(_MATH.sub("", last)):
        return
    if not following:
        return bool(_CONDITION.search(last) or re.search(
            r"\b(?:the|and|of|we let|such that|will|if|with)$|(?:，且|，使得|这是由)$", last, re.I))
    if _EXERCISES.match(following) and _RESULT.match(last) and _CONDITION.search(last):
        return True
    if following.startswith("#"):
        # A numbered problem part is still awaiting its conclusion, or the
        # definitions of the functions have been separated by a section title.
        if (re.match(r"^(?:[a-z]\.|[(（][a-z][)）])\s*", last, re.I)
                and re.search(r"(?:\bsuch that|，使得)$", last, re.I)):
            return True
        if kind == "exercise" and last.count("$") >= 4 and last.lower().endswith(" defined by"):
            return True
    if _EXAMPLE.match(following) and re.search(
            r"\b(?:originally\s+)?(?:posed|proposed) by$|(?:最初|最早)由$", last, re.I):
        return True
    if following.startswith("#") or _NEW_ITEM.match(following):
        return False
    if _CONTINUED.match(following):
        stem = re.sub(r"^[0-9]+[.、]\s*", "", last)
        if len(stem) >= 30 and stem[:30] in following[:90]:
            return False
    # Introductions like 'the next result is **Lemma ...**' are intentional.
    if following.startswith("**") and _BROKEN_INTRO.search(last):
        return False


def _lines(text):
    # A leading > in an unquoted display is a relation, not Markdown.
    lines = []
    display = quoted = False
    for line in text.strip().splitlines():
        if not display:
            quoted = line.startswith(">")
        if quoted:
            line = line.removeprefix(">").lstrip(" \t")
        if line.strip() == "$$":
            display = not display
        lines.append(line.rstrip())
    return "\n".join(lines).strip()


def transitions(records):
    """Yield (blocking, message) for active units in actual merge order."""
    previous = None
    recent = deque(maxlen=2)
    for unit, raw in records:
        if unit.get("merge") is False or not raw or not raw.strip():
            continue
        kind = unit.get("type")
        name = unit.get("file", "?")
        text = _lines(raw)
        if not text:
            continue
        if previous:
            prev, body, prev_kind = previous
            level = _unfinished(body, text, prev_kind)
            if level is not None:
                yield level, f"断句复核 {prev} → {name}，前一单元末句可能未完「{body.splitlines()[-1][-65:]}」"
        previous = None
        # Avoid interpreting a listing, table or figure markup as prose.
        if kind not in ("item", "exercise", "desc", "section") or any(
                marker in text for marker in ("~~~", "```")):
            recent.clear()
            continue
        if kind == "section":
            _, _, text = text.partition("\n")
            text = text.strip()
        if not text:
            continue
        if "!" in text and _BANG.search(text):
            yield False, f"标点复核 {name}，行内公式末尾间距后有感叹号，请区分阶乘与句末标点"
        previous = name, text, kind
        if hint := _binding_hint(text):
            yield False, f"量词复核 {name}，{hint}"
        if "<img" in text or "<table" in text or ("|" in text and _TABLE.search(text)):
            recent.clear()
            continue
        right = _key(text[:2 * _EDGE])[:_EDGE]
        for gap, (owner, other, other_type, left) in enumerate(reversed(recent)):
            if other_type == kind == "exercise" or other == text:
                continue
            label = f"{owner} → {name}"
            if not gap and _exact_tail(other, text, other_type, kind):
                yield True, f"重复正文 {label}，相邻单元逐字重复同一完整段落，请核对原页与归属"
                break
            if not gap and _repeated_calculation(other, text, other_type, kind):
                yield True, f"重复推导 {label}，多条完整公式同序重复，请核对例题或证明与习题的归属"
                break
            shared = _overlap(left, right, "desc" in (kind, other_type), gap)
            if shared:
                # An isolated reused symbol can change meaning. Require a repeated
                # passage and two different matching expressions with conflicting shapes.
                conflicts = (_matrix_conflicts(other, text)
                             if not gap and other_type == "item" and kind == "desc" else [])
                if len(conflicts) >= 2:
                    yield True, f"矩阵维数冲突 {label}，重复计算中同名矩阵的行列数不一致：" + "、".join(conflicts[:2])
                else:
                    yield False, f"重叠复核 {label}，请比对证明、题目或计算是否重复收录「{shared[:55]}」"
                break
        tail = _key(text[-2 * _EDGE:])[-_EDGE:] if len(text) > _EDGE else right
        recent.append((name, text, kind, tail))
    if previous:
        prev, body, _ = previous
        if _unfinished(body, ""):
            yield True, f"断句复核 {prev}，章末句子可能未完「{body.splitlines()[-1][-65:]}」"
