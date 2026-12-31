"""独立核对单元、交付正文和标签。定位成功不代表内容相同。"""
import re
from collections import Counter, defaultdict

from lib.unit_continuity import transitions
from lib.unit_order import norm_text
from lib.translation_integrity import equivalence_conflict, uniformity_conflict

_TAG = re.compile(r"(?<!\\)\\tag\*?\s*\{\s*([^{}\n]+?)\s*\}")
_SEP = re.compile(r"(?m)^[ \t]*---[ \t]*$")
_STAR = re.compile(r"\\ast(?![A-Za-z])")
# 仅用于对齐正文已不相同的单元，显示公式先于行内式。保留位置以便复核。
_MATH = re.compile(r"(?<!\\)\$\$(.+?)(?<!\\)\$\$|(?<!\\)\$([^$\n]+?)(?<!\\)\$", re.S)
_TEXT_OR_UNDERSCORE = re.compile(r"\\text(?:rm|sf|tt|bf|it|normal|md)?\s*\{[^}]*\}|\\_")
_ITEM_HEAD = re.compile(
    r"^[ \t>]*(?:#{1,6}[ \t]+)?(?:\*\*)?(?:[\u4e00-\u9fff]{0,10}(?=定理))?"
    r"(习题|练习题?|应用|定理|引理|例题?|性质|命题|推论|定义|"
    r"exercises?|problems?|applications?|theorem|lemma|example|property|proposition|corollary|definition)"
    r"(?:[ \t]*[（(][^()\n）]{1,80}[)）])?[ \t]*(\d+(?:[.-]\d+)+)(?!\d|[.-]\d|[ \t]*[）)])",
    re.M | re.I)
_TABLE = re.compile(r"(?m)^[ \t>]*\|(.+\|)[ \t]*\n[ \t>]*\|[ \t:|-]+[ \t]*\n"
                    r"((?:[ \t>]*\|.*\|[ \t]*(?:\n|$))+)")
_DANGLING_JOIN = re.compile(r"(?m)^\$\$[ \t]*\n\s*([与和及])\s*\n[ \t]*(?:试求|求|证明|试证)")
_STEP_TITLE = re.compile(r"^[ \t>]*\d+[.、]\s+\*\*[\u4e00-\u9fff][^*\n]{1,30}。")
_TITLE_ONLY = re.compile(r"没有正文|只有标题|no\s*body\s*text|only\s*(?:its\s*)?title", re.I)
_ALT = re.compile(r"""\balt\s*=\s*(["'])(.*?)\1""", re.I)
_MIXED_PAREN = re.compile(r"\([^()\n（）]+）|（[^()\n（）]+\)")
EN_CLEAN_CHARS = re.compile(r"[\u4e00-\u9fff\u3000-\u303f\uff00-\uffef]+")
_IMAGE_SRC = re.compile(r"""<img\b[^>]*?\bsrc\s*=\s*(["'])(.*?)\1""", re.I)
_CHAPTER_NUM = re.compile(r"^(?:Chapter\s*(\d+)\b|第\s*(\d+)\s*章)", re.I)


def chapter_heading_issue(text, key):
    """Accept legacy printed chapter heads as well as Markdown H1."""
    first = text.strip().partition("\n")[0].strip()
    title = re.sub(r"^#\s+", "", first).strip("* \t")
    number = _CHAPTER_NUM.match(title)
    if not title or not (re.match(r"^#\s+", first) or number or
                         re.match(r"^(?:附录|补篇|Appendix\b|Supplement\b)", title, re.I)):
        return "章标题缺失或首行不是章标题"
    if number and str(key).isdigit() and int(number[1] or number[2]) != int(key):
        return f"标题章号与当前章 {key} 不一致：{first[:90]}"


def english_cleanup_risks(text):
    """Name the original fragment before English cleanup can alter a formula or image."""
    if not EN_CLEAN_CHARS.search(text):
        return
    if "$" in text:
        from check_mathjax import iter_math_fragments
        for line, _, expr in iter_math_fragments(text):
            if hit := EN_CLEAN_CHARS.search(expr):
                sample = expr[max(0, hit.start() - 22):hit.end() + 22]
                yield line, f"英文清洗会改变数学公式 {sample!r}，请对照原书修正"
    for match in _IMAGE_SRC.finditer(text):
        if EN_CLEAN_CHARS.search(match[2]):
            line = text.count("\n", 0, match.start()) + 1
            yield line, f"英文清洗会改变图片路径 {match[2]!r}，请核对原文件"


def unsafe_english_alt(line):
    """OCR 的汉字可能实际是参数。不要先删除再猜原符号。"""
    for m in _ALT.finditer(line):
        alt = m[2].strip()
        if (re.search(r"[\u4e00-\u9fff]", alt) and
                re.search(r"[=<>≤≥]|[\u4e00-\u9fff]\s*[_^]\d|入\s*[0-9₀-₉]", alt)):
            return alt[:90]
        if re.search(r"[\u4e00-\u9fff]{2,}", alt) and not re.search(r"[a-zA-Z]{3,}", alt):
            return alt[:90]


def normalize_english_punctuation(line):
    """仅转换有配对证据的括号，保留既有孤立标点清理行为。"""
    line = _MIXED_PAREN.sub(lambda m: "(" + m[0][1:-1] + ")", line)
    return re.sub(r"(?<=\*\*)：(?=[A-Za-z0-9$])", " ", line)


def _compact(text):
    text = _STAR.sub("*", _SEP.sub("", text))
    # 保留控制词末尾的必要分界，避免 \alpha x 与 \alphax 被折叠成同一串。
    return norm_text(re.sub(r"(\\[a-zA-Z]+)\s+(?=[a-zA-Z])", r"\1" + "\0", text)).replace("\0", " ")


def _math_key(expr, display, quote_depth=0):
    # 与 katex_validate.js 的 Markdown 下划线处理一致，保留 \text 中的转义。
    expr = _TEXT_OR_UNDERSCORE.sub(lambda m: "_" if m[0] == r"\_" else m[0], expr)
    expr = _STAR.sub("*", expr)
    expr = re.sub(r"\\operatorname\*?\s*(\{[^{}]+\})(?:\s*\\limits(?![A-Za-z]))*",
                  r"\\operatorname\1", expr)
    if display:
        # 只有起始定界符本身位于引用块时才去掉同层前缀。
        # 普通多行公式的续行可能从大于号起笔。
        for _ in range(quote_depth):
            expr = re.sub(r"(?m)^[ \t]*>[ \t]?", "", expr)
        if r"\begin{aligned}" in expr:
            expr = re.sub(r"\\(?:begin|end)\{aligned\}|(?<!\\)&|\\\\", "", expr)
        expr = re.sub(r"\\q{1,2}uad(?![A-Za-z])", " ", expr)
        # 只折叠编号前的句末标点，保留小数点及条件列表中的逗号。
        expr = re.sub(r"[,.](?=\s*\\tag\*?\s*\{)", ".", expr)
    return _compact(expr)


def _math_view(text):
    """公式用占位符代替，保留两侧散文，便于逐个单元定位同一句中的改动。"""
    expressions = {}
    chunks = []
    end = offset = 0
    for m in _MATH.finditer(text):
        part = _compact(text[end:m.start()])
        offset += len(part)
        prefix = text[text.rfind("\n", 0, m.start()) + 1:m.start()] if m[1] else ""
        depth = prefix.count(">") if not prefix.strip(" \t>") else 0
        expressions[offset] = _math_key(m[1] or m[2], bool(m[1]), depth)
        chunks.extend((part, "\0"))
        offset += 1
        end = m.end()
    chunks.append(_compact(text[end:]))
    return "".join(chunks), expressions


def _formula_change(unit, delivered):
    view, exprs = _math_view(unit)
    if not exprs:
        return None
    md, formulas = delivered
    start = md.find(view)
    if start < 0 or md.find(view, start + 1) >= 0:
        return None
    for off, old in exprs.items():
        new = formulas.get(start + off)
        if new is None or new == old:
            continue
        # 显式展示首处不同，长公式也能看到真正的差异。
        k = next((i for i, pair in enumerate(zip(old, new)) if pair[0] != pair[1]),
                 min(len(old), len(new)))
        left = max(k - 18, 0)
        return "%s → %s" % (old[left:k+35], new[left:k+35])
    return ""  # 正文和公式均已对齐，仅存在排版差异


def _repeated_prose(text):
    """长句被 OCR 连续粘贴两次。只取散文起点，避开表格、公式及短句。"""
    for line in text.splitlines():
        line = line.lstrip(" >\t")
        if len(line) < 160 or not re.match(r"[A-Za-z\u4e00-\u9fff]", line):
            continue
        end = line.find(line[:40], 80)
        if end >= 0 and line.startswith(line[:end].rstrip(), end):
            paragraph = line[:end].rstrip()
            if paragraph.endswith((".", "。", "!", "！", "?", "？")) and len(
                    re.findall(r"[a-zA-Z\u4e00-\u9fff]", paragraph)) >= 50:
                return paragraph[:45]
    return None


def _contained_bodies(records):
    """不同起点的完整段落包含。只比长散文，不拦短引文和复用的公式。"""
    chunks, spans = [], []
    length = 0
    for u, text in records:
        if not text or u.get("merge") is False or u.get("type") not in ("item", "exercise", "desc"):
            continue
        body = _compact(text)
        if len(body) < 100:
            continue
        chunks.append(body)
        spans.append((length, length + len(body), u.get("file", "?"), text))
        length += len(body) + 1
    chapter = "\0".join(chunks)
    for body, (start, end, name, raw) in zip(chunks, spans):
        if chapter.find(body, 0, start) < 0 and chapter.find(body, end) < 0:
            continue
        if len(re.findall(r"[a-zA-Z\u4e00-\u9fff]", _MATH.sub("", raw))) < 40:
            continue
        for other, (_, _, owner, _) in zip(chunks, spans):
            if len(other) > len(body) and body in other:
                yield f"单元 {name} 的完整长正文已包含在 {owner} 中，请核对拼接范围"
                break


def _overlap_problems(records):
    """同号的题和定理可以共存。跨单元同类同号还须有正文或嵌入位置的证据。"""
    yield from _contained_bodies(records)
    seen = defaultdict(list)
    previous = None
    for u, text in records:
        if not text or u.get("merge") is False:
            continue
        name = u.get("file", "?")
        repeated = _repeated_prose(text)
        if repeated:
            yield f"单元 {name} 长正文连续重复：{repeated}…"
        if "$$" in text and (join := _DANGLING_JOIN.search(text)):
            yield f"单元 {name} 公式后单独一行“{join[1]}”紧接新指令，检查连接词位置"
        if "**" in text:
            for line in text.splitlines():
                if _STEP_TITLE.match(line) and line.count("**") == 1:
                    yield f"单元 {name} 编号步骤的粗体标题未闭合：{line.strip()[:45]}"
                    break
        if u.get("type") not in ("item", "exercise", "desc", "chapter", "section"):
            continue
        if previous:
            prev, other = previous
            # 章首单元有时同时带了导言和下一节标题，导言又被收进紧邻正文。
            if u.get("type") == "desc" and prev.get("type") == "chapter":
                intro = re.sub(r"(?m)^\s*#.*$", "", other)
                intro = re.sub(r"[\s。，,、]", "", intro)
                if len(intro) >= 80 and re.sub(r"[\s。，,、]", "", text).startswith(intro):
                    yield f"单元 {prev.get('file', '?')} 与 {name} 重复收录章首导言"
        previous = u, text
        for m in _ITEM_HEAD.finditer(text):
            kind, number = m[1].lower(), m[2].replace("-", ".")
            # 同一单元可能同时有粗体标题和原文标题。仅比较不同文件。
            tail = text[m.end():m.end()+600]
            lead = re.sub(r"[\s>*:：。，.,$]", "", tail)[:100]
            nested = bool(text[:m.start()].strip(" \t>\n-*"))
            bold = m[0].lstrip(" >\t").startswith("**")
            heading = bold or not tail.split("\n", 1)[0].strip() or tail.startswith(("\u3000", ". ", "。"))
            if len(lead) < 40:
                continue
            for other, start, embedded, marked, section in seen[kind, number]:
                if name == other:
                    continue
                if ((heading or section) and lead[:40] == start[:40] or
                        (nested != embedded and bold and marked and number.count(".") >= 2
                         and lead[:10] == start[:10]) or
                        (heading and section and _shared_display(section, tail))):
                    yield f"单元 {other} 与 {name} 重复收录 {kind} {number}，请核对正文归属"
                    break
            seen[kind, number].append((name, lead, nested, bold, tail if heading else ""))


def _shared_display(left, right):
    """同类同号条目改写后，独立的长公式可作为重复的第二份证据。"""
    def keys(text):
        for m in _MATH.finditer(text):
            if m[1]:
                prefix = text[text.rfind("\n", 0, m.start()) + 1:m.start()]
                depth = prefix.count(">") if not prefix.strip(" \t>") else 0
                expr = _math_key(m[1], True, depth)
                if len(expr) >= 40:
                    yield expr
    return not set(keys(left)).isdisjoint(keys(right))


def duplicate_bodies(records, *, review=None):
    """合并前检查同章中重复收录的长正文。短标题、空单元和合法省略不参与。"""
    records = list(records)
    seen = {}
    repeated = list(_overlap_problems(records))
    for blocking, message in transitions(records):
        if blocking:
            repeated.append(message)
        elif review is not None:
            review.append(message)
    for u, text in records:
        if not text or u.get("merge") is False or u.get("type") not in ("item", "exercise", "desc"):
            continue
        body = _compact(text)
        if len(body) < 40 or body.startswith(("§", "#")):
            continue
        if body in seen:
            repeated.append("单元 %s 与 %s 正文重复，请核对编号和归属" %
                            (seen[body], u["file"]))
        else:
            seen[body] = u["file"]
    return repeated


def _tables(text):
    for m in _TABLE.finditer(text):
        header = tuple(norm_text(s) for s in m[1].rstrip("|").split("|"))
        rows = tuple(norm_text(s.lstrip(" >\t")) for s in m[2].splitlines())
        if len(header) >= 2:
            yield rows, header


def _table_conflict(raw, md_tables):
    for rows, header in _tables(raw):
        matches = md_tables.get(rows, set())
        if len(matches) == 1 and header not in matches:
            other = next(iter(matches))
            if Counter(header) == Counter(other):
                return "数据行相同但表头列序不同：" + " | ".join(header) + " → " + " | ".join(other)


def _text_conflict(raw, text, md):
    """已确认单元无法整段对齐。只拦截有独立证据的正文变动。"""
    if "<img" in raw and (alt := unsafe_english_alt(raw)) and _compact(alt) not in md:
        return "图片替代文字的中文说明或数学符号在成稿中有变化：" + alt
    if _MIXED_PAREN.search(raw):
        clean = _compact(normalize_english_punctuation(raw))
        if clean not in md and re.sub("[（）]", "", text) in md:
            return "清理全角标点后丢失配对括号"
    if _TITLE_ONLY.search(raw):
        heading = re.match(r"^>*\*\*([^*]+)\*\*", text)
        if heading and md.count(heading[0]) == 1:
            start = md.index(heading[0]) + len(heading[0])
            if not _TITLE_ONLY.search(md[start:start+100]):
                return "单元明示原文只有标题，成稿正文不符，请核对补充内容来源"
    if len(text) < 36:
        return None
    # 限定词可能在开头。按唯一的首段或尾段定位，要求余下整段完全一致。
    start = md.index(text[:24]) if md.count(text[:24]) == 1 else None
    if start is None:
        if md.count(text[-24:]) != 1:
            return None
        end = md.index(text[-24:]) + 24
    for delta in (-4, -3, -2, -1, 1, 2, 3, 4):
        length = len(text) + delta
        offset = start if start is not None else end - length
        if offset < 0 or offset + length > len(md):
            continue
        delivered = md[offset:offset+length]
        short, long = (text, delivered) if delta > 0 else (delivered, text)
        size = abs(delta)
        k = next((j for j, (a, b) in enumerate(zip(short, long)) if a != b), len(short))
        word = long[k:k+size]
        if (k < 2 or len(short) - k < 2 or short[k:] != long[k+size:]
                or not re.fullmatch(r"[\u4e00-\u9fff]+", word)):
            continue
        if (word in {"无偏", "独立", "非", "不", "正", "负", "有限", "光滑", "最优"}
                or long[k:k+size+1] in short and re.match(r"[\u4e00-\u9fff]", short[k:])):
            context = slice(max(0, k-10), k+size+12)
            return "单元与成稿用词不一致：" + text[context] + " → " + delivered[context]


def delivery_integrity(units, raw_bodies, positions, md_text, *, read_original=None):
    """按真实参与拼接的单元检查。结果分为直接冲突和需人工判断的差异。"""
    blocking, review = [], []
    records = list(zip(units, raw_bodies))
    blocking.extend(_overlap_problems(records))
    for error, message in transitions(records):
        (blocking if error else review).append(message)
    owners = defaultdict(list)
    source_tags = Counter()
    md = _compact(md_text)
    math_view = None
    md_tables = None
    for (u, raw), pos in zip(records, positions):
        if u.get("merge") is False:
            continue
        name = u.get("file") or "未登记文件名"
        if raw is None:
            blocking.append("无法读取单元 %s" % name)
            continue
        source_tags.update(map(norm_text, _TAG.findall(raw)))
        text = _compact(raw)
        if len(text) < 6:
            continue
        if pos is not None:
            owners[pos].append((name, len(text)))
        if read_original and ("在同胚意义下" in raw or "自由同痕" in raw):
            if issue := equivalence_conflict(read_original(u), raw):
                blocking.append(f"{name} {issue}")
        if text in md:
            continue
        if (read_original and "一致性" in text and text.replace("一致性", "相合性") in md
                and uniformity_conflict(read_original(u))):
            blocking.append(f"{name} 原文为 uniformity，成稿将“一致性”改为“相合性”，请核对统计含义")
            continue
        conflict = _text_conflict(raw, text, md)
        if conflict:
            blocking.append(f"{name} {conflict}")
            continue
        if "|" in raw:
            if md_tables is None:
                md_tables = defaultdict(set)
                for rows, header in _tables(md_text):
                    md_tables[rows].add(header)
            conflict = _table_conflict(raw, md_tables)
            if conflict:
                blocking.append(f"{name} {conflict}")
                continue
        if "$" in raw:
            if math_view is None:
                math_view = _math_view(md_text)
            delta = _formula_change(raw, math_view)
            if delta is not None:
                if delta:
                    blocking.append("%s 公式内容不同（单元 → 成稿）%s" % (name, delta))
                continue
        review.append("%s 正文未完整匹配，需核对改写或遗漏" % name)

    for pos, matches in owners.items():
        if len(matches) < 2:
            continue
        target = blocking if sum(size >= 40 for _, size in matches) >= 2 else review
        target.append("多个单元定位到同一处（偏移 %d）%s" %
                      (pos, "、".join(name for name, _ in matches)))
    # 用次数而非集合，避免同号两次被一份成稿抵消。独立于原书 OCR 豁免。
    md_tags = Counter(map(norm_text, _TAG.findall(md_text)))
    for label, diff in (("单元侧多出", source_tags - md_tags),
                        ("成稿侧多出", md_tags - source_tags)):
        if diff:
            blocking.append("公式标签次数不一致，%s %s" %
                            (label, "、".join("%s × %d" % pair for pair in sorted(diff.items()))))
    return blocking, review
