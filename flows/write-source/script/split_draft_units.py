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
    python flows/write-source/script/split_draft_units.py <extract_dir> [ch ...] [--force]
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
from collections import Counter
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
from lib.unit_markers import marker_line_mismatch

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


def _done_keys(recs):
    """按文档顺序给每条单元记录分配身份键 ``(单元类型, 节点类型, 键, 同身份出现序号)``。

    🔴 必须带 ``ntype`` + 出现序号：条目编号在多数教材里**按编号家族各自重启**，
    同一章会出现单元类型与 ``key`` 全同、但节点类型不同的多个单元（``3.1-1`` 同时是
    Definition / Theorem / Lemma / Example）。旧版只用 ``(type, key)``，撞键即「整桶
    丢弃」，于是这些家族里**所有**已改好单元被静默打回 DRAFT——契约修正后重建 = 成批
    销毁 agent 劳动（Lehmann《Elements of Large-Sample Theory》ch3 实测：49 个 DONE
    只留住 29 个，其中 20 个正文源逐字节未变，纯属身份撞键误伤）。
    身份漂移不会误保旧稿：调用方还要求「旧记录 hash == 新渲染 hash」（正文源逐字节
    未变）才搬迁，对不上就保守回 DRAFT 重写。
    """
    cnt, out = {}, []
    for u in recs:
        base = (u.get("type"), u.get("ntype") or "", str(u.get("key")))
        occ = cnt.get(base, 0)
        cnt[base] = occ + 1
        out.append(base + (occ,))
    return out


def _load_done_index(out_dir, new_units=None):
    """旧 manifest → ``{身份键: 旧单元记录}``（身份键见 `_done_keys`）。

    只登记首行确为 `DONE` 的单元——`DRAFT` 单元没有劳动可保护，重建本就是目的。
    """
    mpath = os.path.join(out_dir, "manifest.json")
    folder = Path(out_dir)
    if not folder.exists() or not any(folder.iterdir()):
        return {}
    try:
        old = json.loads(Path(mpath).read_text(encoding="utf-8-sig"))
        old_units = old["units"]
        if not isinstance(old_units, list):
            raise ValueError("units 必须为列表")
        names = [u["file"] for u in old_units]
        if any(not n or Path(n).name != n or not n.endswith(".md") for n in names):
            raise ValueError("单元文件名异常")
        if len(set(names)) != len(names) or set(names) != {f.name for f in folder.glob("*.md")}:
            raise ValueError("清单与实际单元文件不一致")
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        raise RuntimeError(f"{mpath} 无法安全重建已 DONE 单元，请先恢复清单和单元文件：{error}") from error
    keys = _done_keys(old_units)
    # 旧版清单没有 ntype。只有新旧两边的 (type, key) 均唯一、标题一致时，
    # 才能为本次匹配推断节点类型。计数包含 DRAFT，以免误认同号的另一条。
    # _write_units 仍须核对原稿 hash，且不修改旧清单。
    if new_units is not None and any("ntype" not in u for u in old_units):
        new_keys = _done_keys(new_units)
        old_counts = Counter((t, key) for t, _, key, _ in keys)
        new_counts = Counter((t, key) for t, _, key, _ in new_keys)
        unique = {}
        for k, u in zip(new_keys, new_units):
            t, nt, key, _ = k
            if (nt and key.strip() and u.get("key") is not None
                    and old_counts[t, key] == new_counts[t, key] == 1):
                unique[t, key] = (k, u.get("name") or "")
        for i, (k, u) in enumerate(zip(keys, old_units)):
            match = unique.get((k[0], k[2]))
            if ("ntype" not in u and u.get("key") is not None and match
                    and (u.get("name") or "") == match[1]):
                keys[i] = match[0]
    out, seen = {}, set()
    for k, u in zip(keys, old_units):
        fn = os.path.join(out_dir, u.get("file") or "")
        text = Path(fn).read_text(encoding="utf-8-sig")
        first = text.split("\n", 1)[0]
        if not _is_done_first_line(first):
            if not _DRAFT_RE.match(first):
                raise RuntimeError(f"{fn} 单元标记无法识别，拒绝重建")
            continue
        if mismatch := marker_line_mismatch(first, u, "源"):
            raise RuntimeError(f"{fn} {mismatch}，拒绝重建，请先核对文件与正文归属")
        if not u.get("hash") or not isinstance(u["hash"], str):
            raise RuntimeError(f"{fn} 缺少原稿哈希，拒绝重建")
        if not re.fullmatch(r"[0-9a-f]{40}", u["hash"]):
            raise RuntimeError(f"{fn} 原稿哈希格式错误，拒绝重建")
        if k in out:
            # 旧 manifest 自身身份重复（正常流程产不出，损坏账本才可能）：该键整桶丢弃。
            seen.add(k)
            continue
        # 连正文一起读进内存：调用方随后可能整目录清空重建（--force），
        # 届时旧文件已不在磁盘上。
        out[k] = dict(u, _text=text)
    for k in seen:
        out.pop(k, None)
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


def split_chapter(ext, ch_key, language, force=False, keep_done=False):
    """拆分单章：产出 units/ch{N}/ 目录 + manifest.json。返回 manifest 路径。

    `keep_done`（契约修正后重建单元用，见 main 的 --keep-done 说明）：正文源未变
    的已改好单元原样保留，正文变了的照常回 DRAFT。
    """
    cpath = chapter_json_path(ext, ch_key)
    if not os.path.exists(cpath):
        raise SystemExit("[split_draft_units] 缺 %s——先跑 build_structure + attach_content。" % cpath)
    with open(cpath, encoding="utf-8") as f:
        node = json.load(f)
    # 复用 render_draft 的图片上下文（figure_index 索引 + 图号标签 + 书根）
    _rd._FIGCTX.clear()
    fp = os.path.join(ext, "figure_index.json")
    try:
        with open(fp, encoding="utf-8") as f:
            idx = json.load(f)
    except Exception:
        idx = []
    _rd._FIGCTX["index_by_basename"] = {
        os.path.basename(e.get("file") or ""): e
        for e in (idx if isinstance(idx, list) else [])}
    _rd._FIGCTX["labels"] = _rd._load_fig_labels(ext)
    _rd._FIGCTX["book_dir"] = os.path.dirname(os.path.abspath(ext.rstrip("/\\")))
    _rd._CTX["prev"] = "heading"

    units = _emit_units(node, language)
    out_dir = os.path.join(ext, OUT_SUB, unit_dir_name(ch_key))
    if not force and os.path.isdir(out_dir):
        with os.scandir(out_dir) as entries:
            if next(entries, None) is not None:
                print("[split_draft_units] %s 已存在 units 目录，跳过（--force 覆盖）。" % chapter_label(ch_key))
                return os.path.join(out_dir, "manifest.json")
    # 先完整写完新目录，再切换。旧单元在同盘留底，写入失败不影响已改稿。
    old = _load_done_index(out_dir, units if keep_done else None)
    previous = Path(out_dir) / "manifest.json"
    final_md = (json.loads(previous.read_text(encoding="utf-8-sig")).get("final_md", "")
                if keep_done and previous.is_file() else "")
    if old and not keep_done:
        raise RuntimeError("已有 DONE 单元，请使用 --force --keep-done")
    parent = Path(out_dir).parent
    parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".draft-", dir=parent) as tmp:
        staged = Path(tmp) / "units"
        staged.mkdir()
        _write_units(staged, units, ch_key, language, old, keep_done, final_md)
        backup = None
        if os.path.isdir(out_dir):
            backups = Path(ext) / "_draft_backups"
            backups.mkdir(exist_ok=True)
            backup = Path(tempfile.mkdtemp(prefix=Path(out_dir).name + "-", dir=backups)) / "units"
            _replace_unit_dir(out_dir, backup)
        try:
            _replace_unit_dir(staged, out_dir)
        except BaseException:
            if backup is not None:
                try:
                    _replace_unit_dir(backup, out_dir)
                except OSError as exc:
                    raise RuntimeError(f"草稿切换失败且未能恢复 {out_dir}，旧稿保留在 {backup}") from exc
            raise
    print(f"[split_draft_units] 已写入 {out_dir}" + (f"；旧稿备份 {backup}" if backup else ""))
    return os.path.join(out_dir, "manifest.json")


def _write_units(out_dir, units, ch_key, language, _done_idx, keep_done, final_md=""):
    manifest = {
        "chapter_key": str(ch_key),
        "language": language,
        "final_md": final_md,
        "units": [],
    }
    kept = 0
    new_keys = _done_keys(units)
    for i, u in enumerate(units, start=1):
        fn = _unit_filename(i, u["type"], u["key"], u["name"])
        body = _body_lines(u["lines"])
        h = _hash_text("\n".join(body))
        mark = DRAFT_MARK.replace("DRAFT unit", "DONE unit").format(
            id="%04d" % i, type=u["type"], key=u["key"], name=u["name"])
        old_u = _done_idx.get(new_keys[i - 1]) if keep_done else None
        if old_u and old_u.get("hash") == h:
            # 🔴 正文源逐字节未变 ⇒ 该单元的已改好稿子仍然有效：原样搬迁（只换
            # 文件名 / id），DONE 标记与正文一并保留，manifest 记回旧 hash。
            # 源变了的（哪怕一个字符）走下面的正常 DRAFT 重写路径。
            body_txt = "\n".join(old_u["_text"].split("\n")[1:]).rstrip()
            with open(os.path.join(out_dir, fn), "w", encoding="utf-8") as f:
                f.write(mark + "\n" + body_txt + "\n")
            kept += 1
            manifest["units"].append({
                "id": "%04d" % i, "file": fn, "type": u["type"],
                "ntype": u.get("ntype") or "", "key": u["key"],
                "name": u["name"], "tags": u.get("ntags") or [],
                "images": u.get("nimages") or [],
                "content": u.get("ncontent") or 0, "hash": h,
                **({"merge": old_u["merge"]} if "merge" in old_u else {})})
            continue
        text = DRAFT_MARK.format(id="%04d" % i, type=u["type"], key=u["key"],
                                 name=u["name"]) + "\n" + "\n".join(body).rstrip() + "\n"
        with open(os.path.join(out_dir, fn), "w", encoding="utf-8") as f:
            f.write(text)
        manifest["units"].append({
            "id": "%04d" % i,
            "file": fn,
            "type": u["type"],
            "ntype": u.get("ntype") or "",
            "key": u["key"],
            "name": u["name"],
            "tags": u.get("ntags") or [],
            "images": u.get("nimages") or [],
            "content": u.get("ncontent") or 0,
            "hash": h,
        })
    mpath = os.path.join(out_dir, "manifest.json")
    with open(mpath, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    print("[split_draft_units] %s -> %d units (%s)%s" % (
        chapter_label(ch_key), len(units), out_dir,
        " | 保留已改好单元 %d（正文源未变）" % kept if keep_done else ""))
    return mpath


def _count_done(ext, keys):
    """在任何一章动笔前，核实全部旧稿。"""
    return sum(len(_load_done_index(os.path.join(ext, OUT_SUB, unit_dir_name(k))))
               for k in keys)


def main():
    keep_done = "--keep-done" in sys.argv[1:]
    argv = [a for a in sys.argv[1:] if a not in ("--force", "--keep-done")]
    force = "--force" in sys.argv[1:]
    if not argv:
        print(__doc__)
        return 2
    ext = argv[0]
    # 🔴 灌注 kind 注册表（Chapter/Appendix/Supplement 三分依赖 chapter_map 的显式 kind）
    try:
        from data.book_structure.book_structure import prime_chapter_kinds
        prime_chapter_kinds(ext)
    except Exception:
        pass
    if not os.path.exists(os.path.join(ext, "_extraction_done.json")):
        print("[split_draft_units] BLOCKED: 缺 _extraction_done.json（MM Repair 未完成）。")
        return 2
    try:
        chapters = [int(x) for x in argv[1:]]
    except ValueError:
        chapters = argv[1:]
    keys = [k for k in list_chapter_keys(ext)
            if not chapters or k in {str(c) for c in chapters}]
    if not keys:
        print("[split_draft_units] 无匹配的章节契约")
        return 2
    if force:
        # 毁稿护栏：--force 且不带 --keep-done 会把已改好的单元一起打回 DRAFT。
        # 契约修正后重建（Etingof 边界切带那类场景）必须显式带 --keep-done，
        # 否则静默作废 agent 劳动 = 不可逆损失，宁可停下来问。
        try:
            n_done = _count_done(ext, keys)
        except (OSError, RuntimeError, ValueError) as error:
            print(f"[split_draft_units] BLOCKED: {error}")
            return 2
        if n_done and not keep_done:
            print("[split_draft_units] BLOCKED: 目标章已有 %d 个 DONE 单元，"
                  "--force 会全部打回 DRAFT。" % n_done)
            print("  契约修正后重建请改用 `--force --keep-done`"
                  "（正文源未变的 DONE 单元原样保留，源变了的回 DRAFT 重写）。")
            return 2
    language = _rd._book_language(ext)
    for k in keys:
        split_chapter(ext, k, language, force=force, keep_done=keep_done)
    return 0


if __name__ == "__main__":
    sys.exit(main())
