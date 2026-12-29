"""split_draft_units.py — write-source 步骤 4：把草稿拆分为「每 item 一单元」的目录

背景
----
写源以**单元粒度**进行：把整章草稿拆成**按写作顺序排列的单元文件目录**
``units/ch{N}/``（附录章 ``units/appendix{X}/``，本文件各 ``ch{N}`` 处附录章同理换 ``appendix{X}``，判据统一走 ``chapter_label``）：每个单元是一个独立 md
文件（章标题 / 节标题 / 描述散文 / 单个编号项 各一单元），agent **必须逐个改好**
（强制门控，见 ``gate_units.py``），最后用 ``merge_units.py`` 拼接成最终章 md。

单元粒度与
``docs/writing-rules.md`` 的「item」一致：

  * ``chapter`` 单元：``# 章标题``（章首序言是其后独立的 ``desc`` 单元）；
  * ``section`` 单元：``## §...`` 标题行（其下描述/编号项各为独立单元）；
  * ``desc`` 单元：描述散文（章首序言 / 节导语 / 条目尾随段；无名 = 纯段落，
    印面**无序号节末标题**被登记进节点 ``name`` 时 = 标题行 + 段落，见 ``_render_desc``）；
  * ``item`` 单元：单个编号项（定义/定理/例等，含其内部 proof 子节点）；
  * ``exercise`` 单元：练习与问题节点（problem 类型，Lee 2e 章末 Problems；
    单元层不分 exercise/problem——身份由节点 type 与印刷头承载）。

单元按文档顺序编号（``0001``、``0002`` …，4 位零填充防超千单元），文件名
``NNNN_<type>[_<key>].md``（key 经 sanitize，如 ``0006_exercise_A_2.md``、
``0003_section_U1.md``、``0001_chapter_A.md``），文件首行为 HTML 标记（``<!-- book-summarizer DRAFT
unit: ... -->``）。门控依据此标记判断「该单元是否已被 agent 改好」；拼接依据
manifest 的单元序列 + 单元类型重建 ``---`` 分隔线。

数据源与门控
------------
与 ``render_draft`` 同一硬闸：缺 ``_extraction_done.json``（MM Repair 未完成）
拒绝拆分。读取 ``<extract_dir>/book_structure/ch{N}.json``（内容化分章契约，
由 build_structure + attach_content 产出），渲染逻辑复用 ``render_draft`` 的纯
渲染函数（``_chapter_heading`` / ``_item_header_name`` / ``_render_item`` /
``_walk_mixed``），但**单元内部不做跨单元 ``---`` 决策**——分隔线全部由
``merge_units.py`` 按 V-F 规则统一重建（见 ``docs/writing-rules.md`` V-F）。

用法
----
    python flows/write-source/script/split_draft_units.py <extract_dir> [ch ...] [--force --keep-done]
    python flows/write-source/script/split_draft_units.py <extract_dir> [ch ...] --preview [--diff] [--json]
    # 不传 <ch> 即全部章；--force 覆盖已存在的 units 目录（否则已存在则跳过）
输出
----
    <extract_dir>/book_structure/units/ch{N}/manifest.json
    <extract_dir>/book_structure/units/ch{N}/NNNN_<type>[_<key>].md  （每单元一个）
"""
import hashlib
import json
import os
import re
import tempfile
import sys
import time
from pathlib import Path

for _c in [Path(__file__).resolve(), *Path(__file__).resolve().parents]:
    if (_c / "SKILL.md").exists():
        _ROOT = str(_c)
        break
else:
    _ROOT = str(Path(__file__).resolve().parents[2])
for _p in (_ROOT, os.path.join(_ROOT, "lib")):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import lib.boot as _boot
_boot.setup()

sys.stdout.reconfigure(encoding="utf-8")

import attach_content as _ac
import data.book_structure.book_structure as _bs
from data.book_structure.book_structure import (chapter_json_path, chapter_label, list_chapter_keys,
                                                unit_dir_name)
import render_draft as _rd
import draft_rebuild

# 兼容使用旧拆稿脚本接口的清单核对工具。
_done_keys = draft_rebuild.done_keys
_load_done_index = draft_rebuild.load_done_index

OUT_SUB = os.path.join(_ac.OUT_DIR_NAME, "units")     # book_structure/units


def _is_block(el):
    return _ac._is_block(el)


# ---------------------------------------------------------------------------
# 单元文件命名与标记
# ---------------------------------------------------------------------------
# 拆分时写入的 DRAFT 标记（门控据此判断"未处理"；agent 改好后须改为 DONE）
DRAFT_MARK = "<!-- book-summarizer DRAFT unit: id={id} type={type} key={key} name={name} -->"
DONE_MARK = "<!-- book-summarizer DONE unit: id={id} type={type} key={key} name={name} -->"

_DRAFT_RE = re.compile(r"<!-- book-summarizer DRAFT unit: id=(\S+) type=(\S+) key=(.*?) name=(.*?) -->")
_DONE_RE = re.compile(r"<!-- book-summarizer DONE unit: id=(\S+) type=(\S+) key=(.*?) name=(.*?) -->")


def _is_done_first_line(line):
    """首行是否 DONE 标记。

    🔴 判据必须用 `_DONE_RE`（或含冒号的字面量）：标记实文是 `DONE unit: id=…`，
    按 `" DONE unit "`（unit 后带空格）匹配永远为假——--keep-done 会静默保留 0 个
    单元、--force 护栏会静默放行，两处保护同时失效（2026-09-27 Etingof 实测踩中）。
    """
    return bool(_DONE_RE.match(line or "")) or "book-summarizer DONE unit:" in (line or "")


def _sanitize(name):
    """文件名安全化：去路径分隔符与控制字符（保留中文/字母数字/下划线）。"""
    return re.sub(r'[^\w\u4e00-\u9fff-]+', '_', str(name or "")).strip("_")


def _unit_filename(idx, utype, key, name):
    """``NNNN_<type>[_<key>].md``（4 位零填充，防超千单元）。

    所有类型都追加 sanitize 后的 ``key``（章节 ``A``、小节 ``U1``、说明 ``D1``、
    条目/习题 ``A.4``→``A_4``），使文件名可直接辨识单元；``key`` 为空时退化为
    ``NNNN_<type>.md``。
    """
    base = "%04d_%s" % (idx, utype)
    if key:
        base += "_" + _sanitize(key)
    return base + ".md"


def _hash_text(text):
    """单元正文指纹（不含首行标记），供门控对比"是否被改过"。"""
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# 单元渲染（复用 render_draft 纯函数；不做跨单元 --- 决策）
# ---------------------------------------------------------------------------
def _render_chapter(node, lang):
    return [_rd._chapter_heading(node, lang), ""]


def _render_section(node, lang):
    """仅标题行：`#` 数 = level + 1（chapter 为 level 0 → `#`；小节 level=1 →
    `## §`、level=2 → `### §` …），忠实保留原书小节层级。无序号标小节 ``## § name``，
    有编号小节 ``§N.M`` → ``##``、``§N.M.K`` → ``###``（level 由序标段数推导，
    见 render_draft.section_heading_level；显式 level 字段优先）。
    🔴 数值本地子块（``bare_head``，Arnold《ODE》逐 § 重启的裸单号二级小节）：
    与 render_draft._render_node 同一渲染——只印裸局部号 + 标题（``### {local}. {title}``），
    不带 §、不投影父 § 号，令拆分 DRAFT 头与最终 render、D 层校验口径完全一致。"""
    key = str(node.get("key") or "")
    name = (node.get("name") or "").strip()
    lvl = _rd.section_heading_level(key, name, node)
    prefix = "#" * (lvl + 1)
    if re.fullmatch(r"U\d+", key):
        return [prefix + " § " + name, ""]
    if node.get("bare_head"):
        _k = re.findall(r"\d+", key)
        _local = _k[-1] if _k else ""
        _title = name
        if _local and name.startswith(key + " "):
            _title = name[len(key) + 1:]
        elif name.startswith(key):
            _title = name[len(key):].strip()
        return [prefix + " " + (f"{_local}. {_title}".strip()), ""]
    return [prefix + " §" + name, ""]


def _render_desc(node, lang):
    out = []
    _rd._emit_desc_node(node, out, False, lang)
    return out


def _render_item(node, lang):
    out = []
    _rd._render_item(node, out, lang)
    return out


# ---------------------------------------------------------------------------
# 深度优先遍历，产出 (type, key, name, lines) 单元流
# ---------------------------------------------------------------------------
def _emit_units(node, lang):
    units = []

    def emit(utype, key, name, lines, node=None):
        # ntags = 该**契约节点自身**的编号公式序标真值（不按 key 聚合：同节内
        # 定义/定理/推论各自独立编号，共用 key，聚合会让门控要求「定义」单元
        # 写出「定理」单元的编号公式）。ntype = 契约节点类型（definition /
        # theorem / …），供门控按 kind 分组做编号单调预检。
        ntags = _bs.node_tags(node) if isinstance(node, dict) else []
        # nimages / ncontent 同为**契约节点自身**真值：门控据此做「缺图/多图」与
        # 「正文被整体清空」对账（agent 清噪时连图带正文删光曾漏过全部闸门）。
        nimages = _bs.node_images(node) if isinstance(node, dict) else []
        ncontent = _bs.node_content_count(node) if isinstance(node, dict) else 0
        units.append({"type": utype, "key": key or "", "name": name or "",
                      "ntype": (node.get("type") or "") if isinstance(node, dict) else "",
                      "ntags": ntags,
                      "nimages": nimages,
                      "ncontent": ncontent,
                      "lines": lines})

    def walk_container(container):
        for child in container.get("sub_sec") or []:
            if _is_block(child):
                # 章/节直接裸内容块（attach 一般已聚合为 description，此处兜底）
                emit("desc", "", "", [_to_lines(child)])
                continue
            t = child.get("type")
            if t == "section":
                if child.get("consolidated"):
                    # 章末集中习题**节**（V-I 整节省略）：不出单元、不下钻。
                    continue
                emit("section", str(child.get("key") or ""),
                     (child.get("name") or "").strip(),
                     _render_section(child, lang), child)
                walk_container(child)
            elif t == "description":
                # name 非空 = 印面**无序号节末标题**（`Summary`…，attach 登记进节点
                # name）；一并写进单元记录，写手/译者的清单里看得见「这是有名小结块」
                # 而非一段无名散文。
                emit("desc", str(child.get("key") or ""),
                     str(child.get("name") or "").strip(),
                     _render_desc(child, lang), child)
            elif t == "proof":
                continue            # proof 是 item 内部附属，由 item 单元渲染
            elif t in ("exercise", "problem"):
                if child.get("consolidated"):
                    continue        # 章末集中习题块省略（writing-rules 习题收录规则）
                # 🔴 独立 exercise 单元类型：Weibel 等书「结果项」与「习题项」共用
                # 同节编号空间（如 Definition 1.2.2 与 Exercise 1.2.2 同号），若也发
                # 成 item 单元会与结果项同名文件互覆盖。故习题用专属 exercise 单元
                # 类型（文件名 ``NNNN_exercise_<key>.md``），类型段与 item 区分、
                # 不冲突；merge/gate
                # 均识别该类型（习题单元门控只需 DONE 标记，不做 item 级质量校验）。
                # problem 节点（Lee 2e 章末问题，独立类型）同走本通道——单元层
                # 只分通道，身份由节点 type 与印刷头（"Problem N-M."）承载。
                emit("exercise", str(child.get("key") or ""),
                     (child.get("name") or "").strip(),
                     _render_item(child, lang), child)
            else:
                emit("item", str(child.get("key") or ""),
                     (child.get("name") or "").strip(),
                     _render_item(child, lang), child)

    emit("chapter", str(node.get("key") or ""), (node.get("name") or "").strip(),
         _render_chapter(node, lang), node)
    walk_container(node)
    return units


def _to_lines(block):
    """单个内容块 → 渲染行（兜底，正常路径经 desc/item 渲染）。"""
    if "text" in block:
        return (block.get("text") or "").strip()
    if "formula" in block:
        return "$$" + (block.get("formula") or "") + "$$"
    return ""


def _body_lines(lines):
    """单元正文：去尾随空行（首行标记 + 正文由写文件时拼接）。"""
    out = list(lines)
    while out and not out[-1].strip():
        out.pop()
    return out


def _replace_unit_dir(src, dst):
    """Retry short Windows sharing conflicts without replacing a new destination."""
    delays = iter((0.025, 0.075, 0.2))
    while True:
        if os.path.lexists(dst):
            raise FileExistsError(f"单元目录已存在，拒绝覆盖 {dst}，待切换目录为 {src}")
        try:
            os.replace(src, dst)
            return
        except PermissionError as exc:
            delay = next(delays, None)
            if (delay is None or getattr(exc, "winerror", None) not in (5, 32, 33)
                    or not os.path.isdir(src)):
                raise
            time.sleep(delay)


def _contract_exercises(node):
    """覆盖集中编排、不会拆出单元的习题，防止保留单元与其撞号。"""
    pending = [node]
    while pending:
        child = pending.pop()
        if not isinstance(child, dict) or not isinstance(child.get("sub_sec", []), list):
            raise ValueError("章节结构包含无效的 sub_sec 节点")
        if child.get("type") in ("exercise", "problem"):
            yield child
        pending.extend(child.get("sub_sec", []))


def _prepare(ext, ch_key, language, keep_done):
    ext = os.fspath(ext)
    cpath = chapter_json_path(ext, ch_key)
    if not os.path.exists(cpath):
        raise RuntimeError("[split_draft_units] 缺 %s——先跑 build_structure + attach_content。" % cpath)
    with open(cpath, encoding="utf-8-sig") as f:
        node = json.load(f)
    if (not isinstance(node, dict) or str(node.get("key")) != str(ch_key)
            or node.get("type") != "chapter" or not isinstance(node.get("sub_sec"), list)):
        raise RuntimeError(f"{cpath} 章节结构或编号无效")
    exercises = list(_contract_exercises(node))
    # 复用 render_draft 的图片上下文（figure_index 索引 + 图号标签 + 书根）
    _rd._FIGCTX.clear()
    fp = os.path.join(ext, "figure_index.json")
    try:
        with open(fp, encoding="utf-8-sig") as f:
            idx = json.load(f)
    except FileNotFoundError:
        idx = []
    _rd._FIGCTX["index_by_basename"] = {
        os.path.basename(e.get("file") or ""): e
        for e in (idx if isinstance(idx, list) else [])}
    _rd._FIGCTX["labels"] = _rd._load_fig_labels(ext)
    _rd._FIGCTX["book_dir"] = os.path.dirname(os.path.abspath(ext.rstrip("/\\")))
    _rd._CTX["prev"] = "heading"

    units = _emit_units(node, language)
    manifest = {"chapter_key": str(ch_key), "language": language, "final_md": "", "units": []}
    drafts = {}
    for i, u in enumerate(units, start=1):
        fn = _unit_filename(i, u["type"], u["key"], u["name"])
        body = "\n".join(_body_lines(u["lines"]))
        rec = {
            "id": "%04d" % i, "file": fn, "type": u["type"], "ntype": u.get("ntype") or "",
            "key": u["key"], "name": u["name"], "tags": u.get("ntags") or [],
            "images": u.get("nimages") or [], "content": u.get("ncontent") or 0,
            "hash": _hash_text(body),
        }
        manifest["units"].append(rec)
        text = DRAFT_MARK.format(**rec) + "\n" + body.rstrip() + "\n"
        drafts[fn] = text.replace("\n", os.linesep).encode("utf-8")
    folder = Path(ext) / OUT_SUB / unit_dir_name(ch_key)
    return draft_rebuild.plan_rebuild(folder, manifest, drafts, keep_done, exercises)


def preview_chapter(ext, ch_key, language):
    """按 --force --keep-done 对账，无文件写入。"""
    return _prepare(ext, ch_key, language, True)[2]


def _guard(report, accepted):
    if report["status"] == "blocked":
        issues = [f"{r['file']} {r['reason']}" for r in report["details"] if r["action"] == "blocked"]
        raise RuntimeError(f"{issues[0]} 等 {len(issues)} 项，拒绝重建")
    if report["status"] == "review" and report["review_id"] not in accepted:
        raise RuntimeError("重建会影响已完成单元，先用 --preview 核对；若已核对，请检查预览是否过期")


def _commit(ext, plan):
    before, output, report = plan
    ch_key = report["chapter"]
    out_dir = Path(ext) / OUT_SUB / unit_dir_name(ch_key)
    parent = out_dir.parent
    parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".draft-", dir=parent) as tmp:
        staged = Path(tmp) / "units"
        staged.mkdir()
        for name, raw in output.items():
            if raw is None:
                (staged / name).mkdir()
            else:
                (staged / name).write_bytes(raw)
        backup = None
        if draft_rebuild.snapshot(out_dir) != before:
            raise RuntimeError(f"{out_dir} 旧稿已变，请重新预览")
        if out_dir.is_dir():
            backups = Path(ext) / "_draft_backups"
            backups.mkdir(exist_ok=True)
            backup = Path(tempfile.mkdtemp(prefix=out_dir.name + "-", dir=backups)) / "units"
            _replace_unit_dir(out_dir, backup)
        try:
            if backup is not None and draft_rebuild.snapshot(backup) != before:
                raise RuntimeError(f"{out_dir} 切换期间旧稿已变，请重新预览")
            _replace_unit_dir(staged, out_dir)
        except BaseException:
            if backup is not None:
                try:
                    _replace_unit_dir(backup, out_dir)
                except OSError as exc:
                    raise RuntimeError(f"草稿切换失败且未能恢复 {out_dir}，旧稿保留在 {backup}") from exc
            raise
    print(f"[split_draft_units] 已写入 {out_dir}" + (f"；旧稿备份 {backup}" if backup else ""))
    return str(out_dir / "manifest.json")


def split_chapter(ext, ch_key, language, force=False, keep_done=False, *, accept_changes=None):
    """已完成单元会退稿、移位或移除时，仅接受本章当前预览对应的 review_id。"""
    folder = Path(ext) / OUT_SUB / unit_dir_name(ch_key)
    if not force and folder.is_dir() and any(folder.iterdir()):
        print(f"[split_draft_units] {chapter_label(ch_key)} 已存在 units 目录，跳过。")
        return str(folder / "manifest.json")
    plan = _prepare(ext, ch_key, language, keep_done)
    _guard(plan[2], {accept_changes})
    if accept_changes is not None and accept_changes != plan[2].get("review_id"):
        raise RuntimeError("预览已过期，请重新核对")
    return _commit(ext, plan)


def _add_diffs(plan):
    """按单元身份而非文件名对比，避免把新占用旧文件名的单元当作原文。"""
    import difflib
    before, output, report = plan
    for item in report["details"]:
        if item["action"] not in ("reset", "removed", "moved"):
            continue
        name, target = item["file"], item.get("target")
        src = before[name].decode("utf-8-sig").splitlines()
        dst = output[target].decode("utf-8-sig").splitlines() if target else []
        item["diff"] = list(difflib.unified_diff(src, dst, fromfile=name,
                                                  tofile=target or "/dev/null", lineterm=""))


def _display(report):
    labels = {"kept": "保留", "draft": "新草稿", "excluded": "保留排除习题",
              "moved": "移位", "reset": "退回草稿", "removed": "移除", "blocked": "阻断"}
    counts = "，".join(f"{labels[k]} {n}" for k, n in report["counts"].items())
    print(f"[{chapter_label(report['chapter'])}] {report['status']} {counts}")
    for item in report["details"]:
        if item["action"] in ("moved", "reset", "removed", "blocked"):
            print(f"  {item['file']}  {item['reason']}")
            for line in item.get("diff", []):
                print(line)
    if "review_id" in report:
        print(f"  核对上述变更后可加 --accept-changes {report['review_id']}")


def main():
    import argparse
    parser = argparse.ArgumentParser(allow_abbrev=False, description="拆分或预览源单元重建")
    parser.add_argument("extract_dir")
    parser.add_argument("chapters", nargs="*")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--keep-done", action="store_true")
    parser.add_argument("--preview", "--dry-run", action="store_true",
                        help="只读预览 --force --keep-done 的逐章影响")
    parser.add_argument("--json", action="store_true", help="以 JSON 输出预览")
    parser.add_argument("--diff", action="store_true", help="预览时显示受影响已改稿的逐行差异")
    parser.add_argument("--accept-changes", action="append", default=[], metavar="REVIEW_ID",
                        help="认可已核对的单章变更，可按章重复传入")
    try:
        args = parser.parse_intermixed_args()
    except SystemExit as e:
        return e.code
    def fail(reason):
        if args.json:
            print(json.dumps({"chapters": [], "error": reason}, ensure_ascii=False))
        else:
            print(f"[split_draft_units] BLOCKED: {reason}")
        return 2

    if (args.json or args.diff) and not args.preview:
        return fail("--json 和 --diff 仅用于 --preview")
    if args.accept_changes and (args.preview or not (args.force and args.keep_done)):
        return fail("--accept-changes 仅用于 --force --keep-done")
    ext = args.extract_dir
    _bs.reset_chapter_kinds()
    _bs.prime_chapter_kinds(ext)
    if not (Path(ext) / "_extraction_done.json").is_file():
        return fail("缺 _extraction_done.json（MM Repair 未完成）。")
    requested = {str(int(k)) if k.isdecimal() else k for k in args.chapters}
    keys = [k for k in list_chapter_keys(ext) if not requested or k in requested]
    if not keys or requested.difference(keys) or len(set(keys)) != len(keys):
        return fail(f"章节契约不存在或章号冲突 {sorted(requested.difference(keys))}")
    language = _rd._book_language(ext)
    try:
        if not args.force and not args.preview:
            for k in keys:
                split_chapter(ext, k, language, keep_done=args.keep_done)
            return 0

        # 先核对所有目标章。预览不建目录，不写备份，不更新门控状态。
        plans = []
        reports = []
        for k in keys:
            try:
                plan = _prepare(ext, k, language, args.keep_done or args.preview)
                if args.diff:
                    _add_diffs(plan)
            except (OSError, RuntimeError, ValueError, KeyError, TypeError, AttributeError) as error:
                reports.append({"chapter": k, "status": "blocked", "counts": {"blocked": 1},
                                "details": [{"action": "blocked", "file": unit_dir_name(k),
                                             "reason": str(error)}]})
            else:
                plans.append(plan)
                reports.append(plan[2])
        if args.json:
            print(json.dumps({"chapters": reports}, ensure_ascii=False))
        else:
            for report in reports:
                _display(report)
        if any(r["status"] == "blocked" for r in reports):
            return 2
        if args.preview:
            return 0
        accepted = set(args.accept_changes)
        if accepted.difference(r.get("review_id") for r in reports):
            raise RuntimeError("预览已过期或与目标章不符，请重新核对")
        for report in reports:
            _guard(report, accepted)
        for plan in plans:
            _commit(ext, plan)
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, AttributeError) as error:
        return fail(str(error))
    return 0


if __name__ == "__main__":
    sys.exit(main())
