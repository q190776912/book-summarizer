"""独立核对单元、交付正文和标签。定位成功不代表内容相同。"""
import re
from collections import Counter, defaultdict

from lib.unit_order import norm_text

_TAG = re.compile(r"(?<!\\)\\tag\*?\s*\{\s*([^{}\n]+?)\s*\}")
_SEP = re.compile(r"(?m)^[ \t]*---[ \t]*$")
_STAR = re.compile(r"\\ast(?![A-Za-z])")
# 仅用于对齐正文已不相同的单元，显示公式先于行内式。保留位置以便复核。
_MATH = re.compile(r"(?<!\\)\$\$(.+?)(?<!\\)\$\$|(?<!\\)\$([^$\n]+?)(?<!\\)\$", re.S)
_TEXT_OR_UNDERSCORE = re.compile(r"\\text(?:rm|sf|tt|bf|it|normal|md)?\s*\{[^}]*\}|\\_")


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


def duplicate_bodies(records):
    """合并前检查同章中重复收录的长正文。短标题、空单元和合法省略不参与。"""
    seen = {}
    repeated = []
    for u, text in records:
        if u.get("merge") is False or u.get("type") not in ("item", "exercise", "desc"):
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


def delivery_integrity(units, raw_bodies, positions, md_text):
    """按真实参与拼接的单元检查。结果分为直接冲突和需人工判断的差异。"""
    blocking, review = [], []
    owners = defaultdict(list)
    source_tags = Counter()
    md = _compact(md_text)
    math_view = None
    for u, raw, pos in zip(units, raw_bodies, positions):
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
        if text in md:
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
