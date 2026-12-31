"""Find unresolved local equation references even when both copies lost the tag."""

from bisect import bisect_right
from collections import defaultdict
import json
from pathlib import Path
import re

_NUM = r"\d{1,4}(?:\.\d{1,4}){1,3}"
_TAG = re.compile(r"(?<!\\)\\tag\*?\s*\{\s*(" + _NUM + r")\s*\}")
_PART = re.compile(r"(?<!\\)\\tag\*?\s*\{\s*(" + _NUM + r")([a-z])\s*\}", re.I)
_SECTION = re.compile(r"^#{2,4}\s*§?\s*(\d+(?:[.-]\d+)?)(?![\d.-])")
_RESULT = re.compile(r"^\*\*\s*(" + _NUM + r")\s+[^*]{1,100}(?:公式|\bformula)[)）]?\s*\*\*", re.I)
_REF = re.compile(r"(?:(?<![a-zA-Z0-9_.])|(?<=\beq\.)|(?<=\beqs\.))"
                  r"[(（]\s*(" + _NUM + r")\s*[)）]", re.I)
_OMITTED = re.compile(r"^[(（]?(?:公式|式)\s*[(（]?\s*(" + _NUM + r")\s*[)）]?\s*[,，、]?\s*编号从略")
_NON_EQ = re.compile(
    r"(?:§|定理|命题|引理|推论|定义|例题?|习题|图|表|章节?|小节|第|"
    r"\b(?:(?:theorem|lemma|proposition|definition|example|exercise|"
    r"section|chapter|figure|diagram|table)s?|corollar(?:y|ies)|(?:fig|sec|thm)s?\.))\s*$", re.I)
_LIST_JOIN = re.compile(r"\s*(?:[,，、]\s*)?(?:and|or|to|和|与|及|或|至|到|[-–—~])?\s*", re.I)
_FORMULA = re.compile(r"(?:公式|式|\b(?:eqs?\.|equations?|formulas?))\s*$", re.I)
_INLINE = re.compile(r"`+[^`\n]*`+|<[^>\n]*>|(?<!\\)\$(?:\\.|[^$\\\n])*\$")
_FENCE = re.compile(r"^([`~])\1{2,}")
_INTRO = re.compile(r"^(?:is|are|为|如下|式)?\s*[:：,，.。]?$", re.I)
_USE = re.compile(r"(?:公式|由|见|代入|根据|利用|式|联立|比较|结合|"
                  r"\b(?:eqs?\.|equations?|formulas?|from|using|see|by))\s*$", re.I)
_OTHER_TARGET = re.compile(
    r"^(?:节|章|小节|小题|[,，]?\s*(?:in|of|from)\s+(?:the\s+)?"
    r"(?:chapter|section|appendix|supplement|theorem|lemma|exercise|figure|table)\b)", re.I)
_DIAGRAM = re.compile(r"(?:图|\bdiagram)\s*$", re.I)


def _hide_inline(m):
    # Explicit equation citations can themselves be typeset, e.g. 式 $(2.3)$.
    if m[0].startswith("$") and _FORMULA.search(m.string[:m.start()]):
        ref = m[0][1:-1].strip()
        if _REF.fullmatch(ref):
            return " " + ref
    return " "


def _mentions(prose):
    """Carry the noun across lists such as 'Figures (2.1) and (2.2)'."""
    end = None
    other = False
    for m in _REF.finditer(prose):
        prefix = prose[:m.start()].rstrip()
        suffix = prose[m.end():].lstrip()
        if end is None or not _LIST_JOIN.fullmatch(prose[end:m.start()]):
            other = bool(_NON_EQ.search(prefix))
        end = m.end()
        if not other and not _OTHER_TARGET.match(suffix):
            yield m, prefix, suffix


def reference_ignores(ext, chapter, global_ignore):
    """Use the same global and per-chapter label forms as Q. Never import figure ignores."""
    keys = set(global_ignore or ())
    path = Path(ext) / f"ignore_{chapter}.json"
    if path.is_file():
        try:
            local = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            local = None
        if isinstance(local, (dict, list)):
            keys.update(str(k) for k in local)
    # Keep the section until we know where the candidate display occurs.
    return {str(k).strip().replace("-", ".") for k in keys}


def _blocks(text):
    """Yield (opening line, display, contents) without code or quote prefixes."""
    parts = []
    start = fence = None
    for line_no, line in enumerate(text.splitlines(), 1):
        line = line.lstrip(" \t>")
        if fence:
            if line.startswith(fence) and not line[len(fence):].strip(fence[0] + " \t"):
                fence = None
            continue
        if start is None and (match := _FENCE.match(line)):
            fence = match[0]
            continue
        if start is None and not line.startswith("$$"):
            prose = _INLINE.sub(_hide_inline, line).strip()
            if prose or "<img" in line:
                yield line_no, False, prose or "<img>"
            continue
        if start is None:
            start, line = line_no, line[2:]
        if line.rstrip().endswith("$$"):
            parts.append(line.rstrip()[:-2])
            yield start, True, "\n".join(parts)
            parts = []
            start = None
        else:
            parts.append(line)


def equation_references(text, ignored=()):
    """Return (line, blocking, message) triples. A jump in numbering alone is valid."""
    if "$$" not in text or (r"\tag" not in text and "编号从略" not in text):
        return []
    anchors, omitted, gaps = set(), {}, []
    parts = defaultdict(set)
    sections = {}
    section = None
    introductions = defaultdict(set)
    refs = defaultdict(list)
    last = None
    unnumbered = []
    previous = ""
    after_display = False
    for line, display, body in _blocks(text):
        if not display and (heading := _SECTION.match(body)):
            section = heading[1].replace("-", ".")
        sections[line] = section
        if not display:
            if result := _RESULT.match(body):
                anchors.add(result[1])
            if body == "<img>":
                for m in _REF.finditer(previous):
                    if _DIAGRAM.search(previous[:m.start()]):
                        anchors.add(m[1])
            if after_display and (m := _OMITTED.match(body)):
                omitted.setdefault(m[1], line)
            matches = list(_mentions(body))
            for m, prefix, suffix in matches:
                if re.match(r"[,，]?\s*编号从略", suffix):
                    continue
                if after_display and (not prefix or prefix.endswith("对应")) and not body[m.end():].strip(" ,，.。)）"):
                    anchors.add(m[1])
                    continue
                explicit = bool(_USE.search(prefix) or suffix.startswith(("式", "代入", "两边")))
                refs[m[1]].append((line, explicit or len(matches) > 1))
            previous = body
            after_display = False
            continue

        tags = _TAG.findall(body)
        for number, suffix in _PART.findall(body):
            parts[line, number].add(suffix.lower())
        anchors.update(tags)
        if not tags:
            # Allow a plain number attached to the equation or on a separate line.
            for match, prefix, suffix in _mentions(previous):
                if (prefix.endswith("对应") or
                        (_INTRO.fullmatch(suffix) and (not prefix or _FORMULA.fullmatch(prefix)
                         or (_FORMULA.search(prefix) and suffix in (":", "："))
                         or re.match(r"^(?:is|are|为|如下)", suffix, re.I)))):
                    introductions[match[1]].add(line)
            for m in _REF.finditer(body):
                # A decimal argument, e.g. f (2.2), is not an equation label.
                before, after = body[:m.start()], body[m.end():]
                if (not before.strip() or
                        (not after.strip(" \t\r\n,，.。") and
                         re.search(r"(?:\\(?:q{1,2}uad|hfill)|\n|  )\s*$", before))):
                    anchors.add(m[1])
            unnumbered.append(line)
        elif len(tags) == 1:
            prefix, tail = tags[0].rsplit(".", 1)
            seq = int(tail)
            if last and last[0] == prefix and seq == last[1] + 2 and unnumbered:
                gaps.append((f"{prefix}.{seq-1}", last[2], line, unnumbered))
            last = prefix, seq, line
            unnumbered = []
        else:
            last, unnumbered = None, []
        previous = ""
        after_display = True

    def exempt(num, lines):
        return num in ignored or all(
            sections[p] and f"{sections[p]}#{num}" in ignored for p in lines)

    findings = [(line, False, f"公式后注明式 ({num}) 编号从略，请核对是否应保留原页编号")
                for num, line in omitted.items() if num not in anchors and not exempt(num, [line])]
    for num, lo, hi, candidates in gaps:
        if num in anchors or num in omitted:
            continue
        group = defaultdict(set)
        for p in candidates:
            group[sections[p]].update(parts.get((p, num), ()))
        if any({"a", "b"} <= suffixes for suffixes in group.values()):
            continue
        cites = [(p, explicit) for p, explicit in refs.get(num, ()) if lo - 40 <= p <= hi + 40]
        if not cites:
            continue
        if introductions.get(num, set()).intersection(candidates):
            continue
        # Several displays can belong to a single derivation. Never assign
        # the missing label by counting formulas. A pre-declared omission
        # can still leave a misleading backward reference, but cannot block.
        strong = [p for p, explicit in cites if explicit and p > candidates[-1]]
        if not strong and len(cites) < 2:
            continue
        waived = exempt(num, candidates)
        blocking = bool(strong and len(candidates) == 1 and not waived)
        where = "、".join(map(str, candidates[:5]))
        note = "（已登记豁免，仅复核引用）" if waived else ""
        findings.append((strong[0] if strong else cites[-1][0], blocking,
                         f"正文引用 ({num})，相邻公式编号之间有未标号公式（第 {where} 行），"
                         f"请核对原页及编号归属{note}"))
    return findings


def unit_reference_problems(records, ignored=()):
    """Resolve across included unit boundaries and point back to the citing file."""
    texts, names, starts = [], [], []
    line = 1
    for unit, body in records:
        if unit.get("merge") is False or not body:
            continue
        starts.append(line)
        texts.append(body)
        names.append(unit.get("file", "?"))
        line += body.count("\n") + 1
    for pos, blocking, reason in equation_references("\n".join(texts), ignored):
        if blocking:
            index = bisect_right(starts, pos) - 1
            yield f"单元 {names[index]} 正文 L{pos-starts[index]+1}（拼接前全章 L{pos}）{reason}"
