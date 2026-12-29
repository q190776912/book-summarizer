"""Shared recognition of original-language, merged and split chapter filenames."""
import os
import re

_ORIGINAL = re.compile(r"^Original-([a-z]{2,3}(?:-[a-z0-9]+)*)-(?=Chapter|Appendix|Supplement)")
_SECTION = re.compile(r"^(?:第\d+章_?|Chapter\d+_)(\d+(?:[.-]\d+)*)")
_HEAD = re.compile(r"^(第\d+章|Chapter\d+|(?:附录|补篇|Appendix|Supplement)[a-zA-Z0-9]*)(?:[_.]|$)")


def edition(path):
    """Return (language, filename without Original-<code>-)."""
    name = os.path.basename(path)
    match = _ORIGINAL.match(name)
    if match:
        return match[1], name[match.end():]
    if name.startswith(("第", "附", "补")):
        return "cn", name
    if name.startswith(("Chapter", "Appendix", "Supplement")):
        return "en", name
    return None, name


def section_number(path):
    m = _SECTION.match(edition(path)[1])
    return m[1] if m else None


def section_sort(number):
    return tuple(map(int, re.split(r"[.-]", number)))


def delivery_key(path):
    """Recognize the owning edition and chapter, including split section files."""
    lang, name = edition(path)
    if not name.lower().endswith(".md"):
        return None
    head = _HEAD.match(name[:-3])
    return (lang, head[1]) if head else None


def merged_key(path):
    if section_number(path):
        return None
    return delivery_key(path)
