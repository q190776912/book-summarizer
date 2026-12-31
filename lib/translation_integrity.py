"""双语单元的正文完整性。只对能给出具体缺失证据的差异阻断。"""
import re


_PART = re.compile(r"^[ \t>]*(?:[-*] +|\*\*)?[(（]([a-z])[)）]", re.M)
_PART_ANY = re.compile(r"[(（]([a-z])[)）]")
_UNFINISHED = re.compile(r"(?:通过|运用|利用|根据|由|应用|结合|借助)(?:对)?(?:定理|引理|命题|公式|推论|式|性质)?$")
_UNBIASED = re.compile(r"\b(?:any|every|each|an?)\s+unbiased\s+estimator\b", re.I)
_SMOOTH = re.compile(r"\bif\s+(\$[^$\n]+\$)\s+is\s+smooth\s+over\s+(\$[^$\n]+\$)", re.I)
_STATEMENT = re.compile(r"^\s*(?:>\s*)?\*\*(?:Theorem|Lemma|Proposition|Corollary)\b", re.I)
_PAREN = re.compile(r"[(（][^()（）\n]*[)）]")
_QUANTITIES = re.compile(r"\bsample\s+quantities\b[^.!?;]{0,60}\bpopulation\s+"
                         r"(?:analogues?|quantities|counterparts?)\b", re.I)
_SIZE_PAIR = re.compile(r"样本量\s*(?:与|和|跟|、)\s*总体量")


def _quantities_conflict(source, target):
    if not _SIZE_PAIR.search(target) or not _QUANTITIES.search(source):
        return False
    # 对齐得上时只比较对应句。别处正确讨论样本容量不能替代这里的统计量。
    en = [s for s in re.split(r"(?<=[.!?;])\s+|\n\s*\n", source) if s.strip()]
    cn = [s for s in re.split(r"(?<=[。！？；])\s*|\n\s*\n", target) if s.strip()]
    if len(en) == len(cn):
        return any(_QUANTITIES.search(s) and _SIZE_PAIR.search(t)
                   and not re.search(r"\bsample\s+size\b", s, re.I) for s, t in zip(en, cn))
    # 合句或拆句时，只有原文也在比较两个容量，或译文已另行表达统计量时才保留歧义。
    return (not re.search(r"\bsample\s+size\b[^.!?;]{0,60}\bpopulation\s+size\b", source, re.I)
            and not re.search(r"样本(?:统计量|矩|均值|方差)", target))


def _lost_parts(source, target):
    """原文的连续分项，在译文中可合行，或改用全角、数字序号。"""
    parts = _PART.findall(source)
    if len(parts) < 2 or parts != list("abcdefghijklmnopqrstuvwxyz"[:len(parts)]):
        return []
    present = set(_PART_ANY.findall(target))
    for i, letter in enumerate(parts, 1):
        if re.search(rf"(?:[（(]{i}[）)]|(?:^|\s){i}[.、])", target):
            present.add(letter)
    return [f"({k})" for k in parts if k not in present]


_UP_TO_DIFFEO = re.compile(r"\bup\s+to\s+(?:a\s+)?diffeomorphisms?\b", re.I)
_UP_TO_HOMEO = re.compile(r"\bup\s+to\s+(?:a\s+)?homeomorphisms?\b", re.I)


def equivalence_conflict(source, target):
    """按限定语比较。不要因同章同时讨论同胚与微分同胚而全局替换术语。"""
    if not source:
        return
    if ("在同胚意义下" in target and _UP_TO_DIFFEO.search(source)
            and not _UP_TO_HOMEO.search(source)):
        return "等价关系不一致：up to diffeomorphism 对应“在微分同胚意义下”，请核对原句"
    if ("自由同痕" in target and re.search(r"\bfreely homotopic\b|\bfree homotop(?:y|ies)\b", source, re.I)
            and not re.search(r"\bisotop(?:y|ies|ic)\b", source, re.I)):
        return "等价关系不一致：free homotopy 对应“自由同伦”，请核对原句"


def _condition_loss(source, target):
    """只比较明确的前提，证明里的同名术语不能抵扣定理条件。"""
    if _UNBIASED.search(source):
        statement = re.split(r"(?m)^[ \t>]*\*\*证明", target, maxsplit=1)[0]
        for sentence in re.split(r"(?mi)^[ \t>]*\*\*proof\b", source, maxsplit=1)[0].splitlines():
            if not _UNBIASED.search(sentence):
                continue
            variables = re.findall(r"\$(?:[a-zA-Z]|\\[a-zA-Z]+)\$", sentence)
            candidates = [line for line in statement.splitlines()
                          if "估计" in line and all(x in line for x in variables)]
            if (len(candidates) == 1 and variables and "估计量" in candidates[0]
                    and not re.search(r"无偏|不偏|unbiased", statement, re.I)):
                return "原文限定无偏估计量，译文未找到无偏条件"
    if _STATEMENT.match(source):
        condition = _SMOOTH.search(source.split("\n\n", 1)[0])
        if condition:
            statement = re.split(r"(?m)^[ \t>]*\*\*证明", target, maxsplit=1)[0]
            if (all(var in statement for var in condition.groups())
                    and not re.search(r"光滑|平滑|smooth", statement, re.I)):
                return f"定理前提在译文缺失：{condition[0]}"
    if "相合性" in target and uniformity_conflict(source):
        return "统计术语不一致：原文为 uniformity，译为相合性，请核对估计量性质"
    if _quantities_conflict(source, target):
        return "统计术语不一致：sample quantities 指样本统计量，不能将其与总体量的匹配译为样本量相等"
    return equivalence_conflict(source, target)


def uniformity_conflict(source):
    """统计语境中的歧义词须回到英文单元核实，不能见到 UMVU 就禁止相合性。"""
    return bool(source and re.search(r"\buniformity\b", source, re.I)
                and re.search(r"\b(?:UMVU|UMVUE|minimum variance)\b", source, re.I)
                and not re.search(r"\bconsisten(?:cy|t|tly)\b", source, re.I))


def _prose_key(text):
    return re.sub(r"[\s，。,:：；;、>*]", "", _PAREN.sub("", text))


def translation_problems(records, lang):
    """records 按清单配对。标题两侧的正文也要互查，防止后一节引言替代前一节。"""
    errors = []
    bodies = [(u, s, t) for u, s, t in records if u.get("merge") is not False
              and u.get("type") in ("item", "exercise", "desc")]
    for index, (unit, source, target) in enumerate(bodies):
        name = unit["file"]
        if not source.strip():
            continue
        if not target.strip():
            errors.append(f"单元 {name} 源正文非空，译文正文为空")
            continue
        if unit.get("type") == "exercise":
            missing = _lost_parts(source, target)
            if missing and (_UNFINISHED.search(target.rstrip(" \t\r\n>"))
                            or (len(missing) >= 2 and len(target) * 3 < len(source))):
                errors.append(f"单元 {name} 译文疑似截断，未找到习题分项 {' '.join(missing)}")
        if lang == "cn":
            message = _condition_loss(source, target)
            if message:
                errors.append(f"单元 {name} {message}")
        if len(source) >= 400 and len(target) * 5 < len(source):
            text = _prose_key(target)
            for j in (index - 1, index + 1):
                if 0 <= j < len(bodies):
                    other, old, new = bodies[j]
                    if (len(text) >= 30 and text == _prose_key(new)
                            and _prose_key(source) != _prose_key(old)):
                        errors.append(f"单元 {name} 译文大幅缩短且与相邻 {other['file']} 正文重复，"
                                      "请检查缺段或错位")
                        break
    return errors
