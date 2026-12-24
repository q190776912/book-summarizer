"""Translation destinations shared by unit generation, parity, merge and verification."""
from __future__ import annotations

import re


def language(code):
    code = str(code or "").strip().lower().replace("_", "-")
    if code in ("cn", "中文", "chinese", "zh") or code.startswith("zh-"):
        return "cn"
    if code in ("en", "english") or code.startswith("en-"):
        return "en"
    if not re.fullmatch("[a-z]{2,3}(-[a-z0-9]+)*", code):
        raise ValueError(f"缺少或无法识别源语言代码 {code!r}")
    return code


def targets(code):
    src = language(code)
    if src == "cn":
        return ()
    return ("cn",) if src == "en" else ("cn", "en")


def units_for(target):
    return {"cn": "units-translate", "en": "units-translate-en"}[target]
