"""verify_detail.py — 非阻断明细的**机器可读旁路**（缺陷③的根治处）。

动机
----
`report.print_result` 为控制日志长度会对长清单截断（旧实现只截
`extra_mention_domain`，`…（其余 N 个从略）`）。日志是给人看的，截断本身合理；
不合理的是**被截掉的那部分在盘上不留任何副本**：
2026-10-23 修茆诗松时，B 层「领域归属豁免」有 228 个键，日志只印出 40 个，
剩下的既要靠人回忆、又要靠重跑探针脚本才能复核——「非阻断 ≠ 不可审计」这条
要求当时没有任何机械出口。

本模块把 `print_result` 手里已经算好的**全部非阻断桶**原样落成一份 JSON
（`<extract>/verify_detail/<md 名>.json`，只写非空桶），并让截断行点名该路径。
判定与阻断口径一律不变：本文件只读 `r`、只写旁路产物，不参与 PASS/FAIL。

写失败（只读盘 / 权限）也不影响 verify：返回 None，调用方按「无旁路」出文案。
"""
import io
import json
import os
import re

from lib import boot

boot.setup()

# 桶名 → r 里的键。逐条与 report.print_result 的展示段对齐，新增非阻断桶时同步。
# 阻断项（truly_missing / blocking / F 层 / U 层…）**不进旁路**：它们必须整条看，
# 截断即判据缺陷，不该用「反正 JSON 里有」来兜。
NONBLOCKING_BUCKETS = (
    ("label_warns", "label_warns"),
    ("mentioned_only", "mentioned_only"),
    ("extra_mention", "extra"),
    ("extra_entry", "extra_entry"),
    ("extra_mention_domain", "extra_mention_domain"),
    ("extra_attested", "extra_attested"),
    ("extra_attested_reasons", "extra_attested_reasons"),
    ("b_gap_warnings", "b_gap_warnings"),
    ("warnings", "warnings"),
    ("ignored_hit", "ignored_hit"),
    ("fig_extra", "fig_extra"),
    ("fig_unembedded", "fig_unembedded"),
    ("fig_invalid_warn", "fig_invalid_warn"),
    ("long_formula_rows", "long_formula_rows"),
    ("o_subitem_tail_warnings", "o_subitem_tail_warnings"),
    ("q_order_mismatch", "q_order_mismatch"),
    ("q_misplaced", "q_misplaced"),
    ("q_tag_mismatch", "q_tag_mismatch"),
    ("q_evidence_review", "q_evidence_review"),
    ("q_letter_led", "q_letter_led"),
    # U 层「交付 md 自身顺序」= 非阻断 WARN（判据见 lib/unit_order.check_delivered_order）。
    ("md_order_problems", "md_order_problems"),
    # S 层章节边界内容错位 = 非阻断 WARN（判据见 lib/section_boundary）。
    ("section_boundary_findings", "section_boundary_findings"),
)


def _computed(r):
    """不能直接从 `r` 取一个键就落盘的桶（与 report 的展示口径同源）。"""
    out = {}
    gaps = r.get("o_subitem_gaps") or []
    tail = [g for g in gaps if str(g).strip().startswith("~")]
    if tail:
        out["o_subitem_tail_warnings"] = _plain(tail)
    # U 层交付顺序的**定位明细**：只在「有问题」或「有单元没定位上」时才是信息——
    # 否则每章每语种都会多出一个小 JSON（收官书满 corpus 的零信息产物）。
    st = r.get("md_order_stats") or {}
    if st and (r.get("md_order_problems")
               or st.get("content_errors") or st.get("content_review")
               or int(st.get("located") or 0) != int(st.get("expected") or 0)
               # 「量不到」也触发：分母已剔掉它们，覆盖率会显示 100%，此时旁路 JSON
               # 是这些条目的**唯一全量落点**（报告行只印前 12 条）。
               # 「位置歧义」不需要单独条件：它留在分母里却没被定位，`located != expected`
               # 已经把它兜住了（这正是它与「量不到」的差别）。
               or int(st.get("unmeasurable") or 0) > 0):
        out["md_order_stats"] = _plain(st)
    # S 层：只在有 finding 或无证据时落盘；零 finding 的章不产出空旁路。
    sb = r.get("section_boundary_stats") or {}
    if sb and (r.get("section_boundary_findings") or sb.get("unmeasured")):
        out["section_boundary_stats"] = _plain(sb)
    return out

SUBDIR = "verify_detail"


def _plain(v):
    """JSON 可序列化：dict/list 原样，其余转 str（键/警告行本就是 str 或 int）。"""
    if isinstance(v, dict):
        return {str(k): _plain(x) for k, x in v.items()}
    if isinstance(v, (list, tuple, set)):
        return [_plain(x) for x in v]
    return v if isinstance(v, (str, int, float, bool)) or v is None else str(v)


def detail_path(extract_dir, md_file, chapter=None):
    """旁路文件的绝对路径；extract_dir 为空时返回 None（无落点，不猜）。

    按节合并的临时视图复用文件名，明细须按章、语种分开。
    去掉开头的点和下划线，避免隐藏明细。单文件和旧式含章号的视图保持原名。
    """
    if not extract_dir or not md_file:
        return None
    stem = os.path.splitext(os.path.basename(md_file))[0]
    # The temporary view is reused for every split chapter of a language.
    # The durable receipt must be unique even when the path to the view is not.
    merged = re.fullmatch(r"\._verify_merged_(view|pair)(?:-[\w-]+\.tmp)?(_[\w-]+)?", stem)
    if merged and chapter is not None:
        from data.book_structure.book_structure import chapter_label
        label = chapter_label(chapter)
        if not re.fullmatch(r"[\w.-]+", label):
            return None
        kind = "pair_" if merged[1] == "pair" else ""
        stem = f"verify_merged_{kind}{label}{merged[2] or ''}"
    stem = stem.lstrip("._")
    return os.path.join(extract_dir, SUBDIR, stem + ".json")


def dump(r):
    """把 `r` 的非阻断明细写成 JSON，返回**相对 extract_dir** 的展示路径或 None。

    全部桶为空 → 不建目录、不写文件（收官书绝大多数章节如此，避免零信息产物）。
    """
    path = detail_path(r.get("extract_dir"), r.get("md"), r.get("ch"))
    if not path:
        return None
    detail = {}
    for name, key in NONBLOCKING_BUCKETS:
        val = r.get(key)
        if isinstance(val, (list, tuple, set, dict)) and len(val):
            detail[name] = _plain(val)
    detail.update(_computed(r))
    if not detail:
        return None
    payload = {
        "md": os.path.basename(r["md"]),
        "chapter": r.get("ch"),
        "counts": {k: len(v) for k, v in detail.items()},
        "detail": detail,
    }
    if r.get("section_files"):
        payload["section_files"] = [os.path.basename(p) for p in r["section_files"]]
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with io.open(path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=1, sort_keys=True)
    except OSError:
        return None
    return f"{SUBDIR}/{os.path.basename(path)}"
