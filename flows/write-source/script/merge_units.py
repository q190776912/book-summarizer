"""merge_units.py — write-source 步骤 7 收尾：把全部单元拼接成最终章 md

背景
----
拆分脚本 ``split_draft_units.py`` 把整章草稿切成按写作顺序的单元文件
（``units/ch{N}/NNNN_<type>_<key>.md``，4 位编号；附录章目录 ``units/appendix{X}/``）；agent 经 ``gate_units.py`` 强制门控逐个改好后，
本脚本把这些单元**按 manifest 顺序拼接**成最终的源语言章 md
（``ChapterN_*.md`` / ``第N章_*.md``），并按 ``docs/writing-rules.md`` V-F 的
「条目级 ``---`` 分隔线」规则在单元之间重建分隔线。

🔴 **强制门控到脚本层**：拼接前**默认先跑 ``gate_units`` 门控**——
任一单元未改好（首行非 DONE / 质量校验未过 / 缺失）即**直接报错拒绝拼接**，防止
agent 绕过门控直接 merge。仅调试可传 ``require_gate=False``（本脚本不暴露该开关，
供测试 / 库调用方显式使用）。

翻译版拼接（英文书；同一流程内）
-------------------------------------------------------------
同一脚本拼接翻译单元目录，只加 ``--units-dir units-translate``：
    python flows/write-source/script/merge_units.py <extract_dir> <ch> --units-dir units-translate
  * 输出文件名由翻译 manifest 的 ``language`` 决定（cn → ``第N章_*.md``）；
  * 单章优先使用 -o，其次使用 manifest.final_md，最后按契约章名自动生成。
  * 批量使用 --all --units-dir units-translate，第三语言原书会输出中文及英文译稿。
    各入口先检查目标语种、同构性和输出路径，英文稿按需清理标题中的 CJK。

分隔线状态机（与 render_draft 的 ``_CTX`` 等价，逐字对齐 V-F）：
  * ``section`` 标题之前（非首单元）**总是**加 ``---``（等价原「每节末 ``---``」）；
  * ``item`` 之前：prev=``desc``/``item`` 时加 ``---``；prev=``heading``/``None`` 不加；
  * ``desc`` 之前：prev=``item`` 时加 ``---``（条目尾随散文）；prev=``desc``/``heading`` 不加；
  * ``chapter`` 章标题在最前，无前置分隔；
  * 拼接后再用 render_draft 的 ``_tidy_separators`` 合并堆叠 ``---``、保证上下空行。

merge:false（在账但不进最终 md，2026-10-01）
-------------------------------------------------------------
manifest 单元记录可带 ``"merge": false``：该单元仍受 gate 全套门控（⑦文件对账 /
⑩反向对账 / DONE / 质量校验），但拼接时**跳过**——用于「章末集中习题块」类内容：
writing-rules V-I 规定集中习题块在最终总结中一律省略，而修书方可同时要求习题在
单元层保留（习题单元 + 习题节壳单元打此标记，两侧 manifest 均须携带以保 parity）。

英文侧标题清洗闸（``heading_emptied_by_cjk_clean``，2026-10-30）
-------------------------------------------------------------
``clean_cjk``（仅 ``language == "en"``）整行删 CJK。一条**题名只有中文**的标题
（``# Chapter 7: 线性演化方程``）洗完后只剩 ``# Chapter 7:``，交付里那一章就没有题名。
写侧源单元语言闸豁免 ``#`` 行（双语括注合法），故本脚本在拼接前 **拒绝**这种形态：
须把单元标题改成书印的英文题名（章级 = ``_extract/chapter_map.json`` 的 ``name_en``
或章扉页文字层；节级 = 该节印面标题行）。合法双语标题（``# Chapter 1: 基本概念
Basic Concepts``）与印面本就纯编号的节题（``### §7.1.1``）不受影响；全架 56 本普查
命中 9 条、零假阳。

用法
----
    python flows/write-source/script/merge_units.py <extract_dir> <ch> [-o <out_md>]
           [--units-dir <sub>] [--no-clean-cjk]
    # <sub>：units（源语言，默认）| units-translate（翻译版）
    # 输出文件名优先级：-o > manifest.final_md > 按 language + 契约章名自动生成
输出
----
    <book_dir>/ChapterN_<name>.md   （英文书源版）
    <book_dir>/第N章_<name>.md       （中文书源版 / 英文书翻译版）
"""
import json
import os
import re
import shutil
import stat
import sys
import tempfile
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
from data.book_structure.book_structure import (chapter_json_path, chapter_label,
                                                unit_dir_name, chapter_ordinal)
import render_draft as _rd
import split_draft_units as _split
import gate_units as _gate
from lib.extraction_state import write_text
from lib.delivery_names import delivery_key, section_number
from lib.unit_integrity import (EN_CLEAN_CHARS, english_cleanup_risks,
                                normalize_english_punctuation, unsafe_english_alt)
from lib.translation_targets import language as normalize_language, targets, units_for
from verify.script.struct_labels import (
    insert_item_separators as _insert_item_seps,
    insert_prose_separators as _insert_prose_seps)

_DONE_RE = re.compile(r"<!-- book-summarizer (?:DRAFT|DONE) unit: id=\S+ type=\S+ key=(.*?) name=(.*?) -->")


def _vf_section_sep_needed(prev, lines):
    """V-F 状态机：一个 `section` 单元之前是否该插 `---`（纯函数，可单测）。

    🔴 上一个单元是标题类（父节标题）时不插 —— 否则这条线的前置非空行正是
    父节标题，落在规则15 禁止的「标题正下方」（2026-11-12 全库 336 个 md 实测）。
    """
    return bool(lines) and prev != "heading"
_CH_NAME = re.compile(r"^([0-9A-Za-z]+)\s+(.+)$", re.DOTALL)


def _read_body(path):
    """读单元文件正文：去掉首行标记注释，返回正文行列表。"""
    # 门控和实际拼接之间文件仍可能变动。读取失败绝不能当作合法空单元。
    with open(path, encoding="utf-8-sig") as f:
        raw = f.read()
    m = _DONE_RE.match(raw)
    body = raw[m.end():] if m else raw
    return body.lstrip("\r\n").rstrip("\n").split("\n")


# CJK（含全/半角标点）字符类：文件名语种守卫与正文 clean_cjk 共用同一口径。
_CJK_RE = re.compile(r"[\u4e00-\u9fff\u3000-\u303f\uff00-\uffef]")
_CJK_RUN_RE = EN_CLEAN_CHARS

# 🔴 标题「被清洗掏空」检测（2026-10-30 Evans 4 章 + Arnold ODE 5 章实测）。
# clean_cjk 整行删 CJK：一条题名只有中文的标题（`# Chapter 7: 线性演化方程`）清洗后
# 只剩 `# Chapter 7:`——**交付里那一章没有题名**。写侧的源单元语言闸
# （check_unit_quality #24 `source_language_problems`）**豁免 `#` 标题行**（双语标题是
# 写手给读者的括注），两道口径叠起来恰好没人拦：闸放行、merge 掏空。
# 只认「剥 CJK 前题名区非空 → 剥后为空」这一种形态，故合法双语标题
# （`# Chapter 1: 基本概念 Basic Concepts`）与印面本就是纯编号的节题
# （`### §7.1.1`，Evans 书内实测存在）都不受影响。全架 56 本普查命中 9 条、零假阳
# （探针 p605_empty_en_headings_census.py）。
_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s*(.*)$")
# 编号骨架 = 「Chapter 7」「§2.1」「Appendix A」「第 3 章」这类**不是题名**的部分。
_NUM_SKELETON_RE = re.compile(
    r"^\s*(?:(?:chapter|section|appendix|part|exercises?|problems?)"
    r"\s*[\dIVXLC.]+(?:\s*\.\d+)*"
    r"|[\u7b2c][\u4e00-\u9fff\d]+[\u7ae0\u8282\u90e8\u5f55][\u4e00-\u9fff\d]*"
    r"|[\u00a7]?\d+(?:\.\d+)*)"
    r"[\s.:()\u2014-]*", re.I)


def _title_region(rest):
    s = rest
    for _ in range(3):                     # 「Chapter 7 §2.1 :」这种连写最多剥三层
        m = _NUM_SKELETON_RE.match(s)
        if not m or m.end() == 0:
            break
        s = s[m.end():]
    return s.strip(" \t:.\u2014\uff1a")


def heading_emptied_by_cjk_clean(line):
    """该标题行经 CJK 清洗后是否**连题名一起没了** → 返回 (剥前题名, 剥后残留) 或 None。"""
    m = _HEADING_RE.match(line)
    if not m:
        return None
    rest = m.group(1)
    if not _CJK_RUN_RE.search(rest):
        return None
    before = _title_region(rest)
    after = _title_region(_CJK_RUN_RE.sub("", rest))
    return (before, after) if before and not after else None



def _map_name_en(ext, ch_key):
    """chapter_map 里该章的**英文名**（无则空串）。英文版文件名用它，避免中文契约
    标题被拼进 `ChapterN_*.md`（见 _final_md_name）。取不到一律静默回退，不报错。"""
    try:
        from data.chapter_map.chapter_map import load_chapter_records
        for rec in load_chapter_records(ext):
            if str(rec.get("num")) == str(ch_key):
                return str(rec.get("name_en") or "")
    except Exception:
        pass
    return ""


def _final_md_name(ch_key, language, chapter_name, name_en=""):
    """由章号 + 语种 + 契约章名生成最终文件名。

    三类走向（🔴 按 kind 判定，2026-09-08 起 Supplement 不再被称作 Appendix）：
      章 kind=1      Chapter4_*.md        / 第4章_*.md
      附录 kind=2    AppendixA_*.md       / 附录A_*.md
      附录无号 kind=2 Appendix.md          / 附录.md         （无印刷序标 → 裸名）
      补篇 kind=3    SupplementS_*.md     / 补篇S_*.md
    无编号附录（键 "appendix"，序标空）不得伪造序标（2026-09-21 用户裁定）。

    🔴 **源语言为英文的书，其英文版文件名不得带中文**（`name_en` 参数，2026-09-26
    Kreyszig 实测）：契约 `ch{N}.json` 的 `name` 常按中文标题登记（本书 `name` =
    「5 进一步应用：巴拿赫不动点定理」），旧实现不分语种直接拿它拼名，于是英文版
    产出 `Chapter5_进一步应用：巴拿赫不动点定理.md`——**同书其余 82 个英文文件都是
    拆节时按文内英文标题生成的 ASCII 名**，只有未被拆分的章露出中文，形同一本书
    两套语言规则。故 `language == "en"` 时优先用 chapter_map 的 `name_en`，并在
    兜底处剥掉残留 CJK（宁可短名，也不要跨语种文件名）。
    """
    if language not in ("cn", "en"):
        from lib.translation_targets import language as normalize
        code = normalize(language)
        name = _final_md_name(ch_key, "en", chapter_name)
        return name if code == "en" else (_final_md_name(ch_key, "cn", chapter_name)
                                           if code == "cn" else f"Original-{code}-{name}")
    ordinal = ""
    rest = ""
    # 🔴 无编号附录/补篇（章键 == kind 前缀词 → 序标归空）：文件名一律裸名
    # （Appendix.md / 附录.md / Supplement.md / 补篇.md），**不拼标题 slug**，
    # 更不得从标题首词猜序标（实测 "Algebraic Appendix" 旧行为产出
    # "AppendixAlgebraic_Appendix.md"）。与 SKILL.md 附录命名总则、Serre
    # 《Linear Representations》已收官形态一致。
    try:
        _bare = chapter_ordinal(ch_key) == ""
    except Exception:
        _bare = False
    m = None if _bare else _CH_NAME.match(chapter_name or "")
    if m:
        tok, rest = m.group(1), m.group(2).strip()
        # name 若以占位键开头（无号附录契约名 "appendix …"）→ 序标归空
        ordinal = "" if chapter_ordinal(tok) == "" else tok
    else:
        ordinal = chapter_ordinal(ch_key)     # 无编号附录 → ""
    if language == "en" and (_CJK_RE.search(rest or "")
                             or _CJK_RE.search(chapter_name or "")):
        # 契约名带中文（标题整体或 CJK 前缀形如「附录 A 提示」）→ 英文版改用 chapter_map
        # 的英文名；**契约名本就 ASCII 时一律不动**（旧形态逐字保持，含 "Appendix A
        # Hints" 把字母留在标题里的情况）。无英文名可退时剥掉中文，宁可短名。
        rest = (name_en or "").strip() or _CJK_RE.sub(" ", rest or "").strip()
    rest = re.sub(r'[\\/:*?"<>|\r\n\s]+', "_", rest).strip(" _")
    kind = 2
    try:
        from data.book_structure.book_structure import chapter_kind
        _k = str(ch_key)
        kind = chapter_kind(int(_k) if _k.isdigit() else _k)
    except Exception:
        kind = 1 if str(ch_key)[:1].isdigit() else 2
    if kind == 3:
        head = "Supplement%s" % ordinal if language == "en" else "补篇%s" % ordinal
    elif kind == 1:
        head = "Chapter%s" % ordinal if language == "en" else "第%s章" % ordinal
    else:
        head = "Appendix%s" % ordinal if language == "en" else "附录%s" % ordinal
    return (head + ("_" + rest if rest else "") + ".md")


def _assemble(ext, ch_key, units_sub="units", clean_cjk=None, require_gate=True):
    """拼接单章为 ``(lines, owners)``。

    ``lines`` 为最终章 md 行序列；``owners`` 等长并行，``owners[i]`` = 该行归属的
    单元文件（相对 ``out_dir`` 的文件名），或 ``None``（分割线 / 空行）。

    🔴 与 ``merge_chapter`` 共用同一拼接逻辑（分隔线状态机 + ``_tidy_separators`` +
    ``clean_cjk``），**不**另起炉灶——确保 ``owners`` 与真实合并 md 逐行对齐，
    回填时才能把「合并 md 上的序标缺口」精确映射回源单元。
    """
    out_dir = os.path.join(ext, _ac.OUT_DIR_NAME, units_sub, unit_dir_name(ch_key))
    mpath = os.path.join(out_dir, "manifest.json")
    if not os.path.exists(mpath):
        raise SystemExit("[merge_units] %s 缺 %s/manifest.json（先 "
                         "split_draft_units / init_translate_units 初始化清单）。" % (chapter_label(ch_key), units_sub))
    if require_gate:
        review = []
        ok_g, gdet = _gate.gate_chapter(ext, ch_key, units_sub=units_sub, review=review)
        if not ok_g:
            raise SystemExit(
                "[merge_units] 🔴 强制门控未通过（%s / %s），拒绝拼接：\n%s\n"
                "须先把全部单元按 writing-rules 改好 / 译好（首行 DONE + 质量校验通过）、"
                "重跑 gate_units 通过后再 merge。" % (chapter_label(ch_key), units_sub, gdet))
        for line in review:
            print(f"[merge_units] {chapter_label(ch_key)} {units_sub} [复核] {line}", file=sys.stderr)
    with open(mpath, encoding="utf-8-sig") as f:
        manifest = json.load(f)
    language = manifest.get("language") or "cn"

    lines, owners = [], []
    prev = None          # heading / desc / item
    for u in manifest.get("units") or []:
        if u.get("merge") is False:
            # 🔴 在账但**按书写要求不进最终 md** 的单元（writing-rules V-I 习题收录
            # 规则：章末集中习题块一律省略）——单元层保留（gate ⑩ 反向对账照常
            # 要求其存在、DONE、质量过关），只在拼接时跳过；分隔线状态机视同
            # 不存在（prev 不变）。记录级开关由修书方写入 manifest，两侧（源/译）
            # 均须携带以保 parity。
            continue
        up = os.path.join(out_dir, u["file"])
        if not os.path.exists(up):
            raise SystemExit("[merge_units] %s 缺单元文件 %s（须先 gate_units 门控）。"
                             % (chapter_label(ch_key), u["file"]))
        utype = u["type"]
        body = _read_body(up)
        rel = u["file"]  # 单元文件名（相对 out_dir）；回填据此定位源单元
        # 分隔线状态机（V-F：条目级 ---，标题下第一元素不加）
        if utype == "section":
            # 非首单元的节标题之前总是 ---（等价原「每节末 ---」）。
            # 🔴 2026-11-12 根因修复：父节标题单元后紧跟子节标题单元时，这条线
            # 的「最近前置非空行」正是父节标题，即落在规则15 禁止的
            # 「标题正下方」（`check_heading_separators`）。实测 62 本交付库有
            # 336 个章级 md 因此违规。上一个单元是标题类时**不插线** ——
            # 标题后本来就该直接跟内容，无需分隔线。
            if _vf_section_sep_needed(prev, lines):
                lines.append("---"); lines.append(""); owners.append(None); owners.append(None)
        elif utype in ("item", "exercise"):
            if prev in ("desc", "item", "exercise"):
                lines.append("---"); lines.append(""); owners.append(None); owners.append(None)
        elif utype == "desc":
            if prev == "item":            # 条目尾随散文
                lines.append("---"); lines.append(""); owners.append(None); owners.append(None)
        # chapter 标题/其他：无前置分隔
        if body:
            lines.extend(body)
            owners.extend([rel] * len(body))
            lines.append(""); owners.append(None)
        # 🔴 空正文单元（契约幻影 desc：OCR 块挂到邻节、单元只剩 DONE 标记）
        # 不得参与分隔线状态机——否则节标题后紧跟空 desc，条目到来时按
        # prev=desc 插 `---`，正好落在规则 15 禁止的「标题正下方」
        # （an-intro ch5 §5.7 实测）。视同 `merge:false`：账照记、线不插。
        if not any(x.strip() for x in body):
            continue
        prev = {"section": "heading", "chapter": "heading",
                "item": "item", "desc": "desc", "exercise": "item"}.get(utype, prev)

    # 🔴 条目级 `---` 分隔线补齐（I-LAYER 归一化，与 check_i_separators /
    # fix_i_separators 共用 struct_labels.insert_item_separators 同一检测逻辑）：
    # 单元之间的分隔线状态机不覆盖**单元内部**——当一个契约节点打包了「定义 + 例1 +
    # 例2 …」多个条目时，条目之间缺 `---` 会让 step-8 verify 的 I 层报错。故在拼接
    # 产物上统一补齐。对已满足分隔线的章节是**空操作**（跨书 / 幂等安全）。
    # owners 同步插入 None 以保持逐行对齐（回填据此定位源单元）。
    lines, owners = _insert_item_seps(lines, owners)

    # 整理分隔线 + 空行（复用 render_draft，并同步 owners）
    lines, owners = _rd._tidy_separators(lines, owners)
    if clean_cjk is None:
        clean_cjk = (normalize_language(language) == "en")
    if clean_cjk:
        for n, reason in english_cleanup_risks("\n".join(lines)):
            raise SystemExit(f"[merge_units] {owners[n-1]} L{n} {reason}")
        emptied = []
        for i, ln in enumerate(lines):
            hit = heading_emptied_by_cjk_clean(ln)
            if hit:
                emptied.append((owners[i], ln.strip(), hit[0]))
        if emptied:
            raise SystemExit(
                "[merge_units] 🔴 英文侧标题的**题名只有中文**，被 CJK 清洗整条删掉（%d 处）"
                "——这样拼出的交付里那些章/节**没有题名**（`# Chapter 7:`）。"
                "题名列 = 剥 CJK 前剩下的中文题名：\n%s\n"
                "修法 = 把该单元标题行改成**书印的英文题名**（章级题名取 "
                "`_extract/chapter_map.json` 的 `name_en`，或章扉页 page_NNN.json 文字层；"
                "节级取该节印面标题行）。双语括注（`# Chapter 1: 基本概念 Basic Concepts`）"
                "本身合法，闸只拦「剥完什么都不剩」；🔴 不得反过来用 --no-clean-cjk 放行，"
                "那会把中文标题混进英文版。"
                % (len(emptied), "\n".join(
                    "  x %s L%d: %r（题名 %r 会整条消失）" % (f or "?", i + 1, ln, t)
                    for (i, (f, ln, t)) in enumerate(emptied))))
        for i, ln in enumerate(lines):
            if not _CJK_RE.search(ln):
                continue
            if "<img" in ln:
                danger = unsafe_english_alt(ln)
                if danger:
                    raise SystemExit(f"[merge_units] {owners[i]} L{i+1} 英文图注清洗会丢失说明或"
                                     f"疑似数学符号，请核对原图：{danger}")
                # 单独的“图”是旧版占位符。保留一个英文标签，不要留下空 alt。
                ln = re.sub(r"""(\balt\s*=\s*)(["'])\s*图\s*\2""", r"\1\2Figure\2", ln)
            lines[i] = _CJK_RUN_RE.sub("", normalize_english_punctuation(ln))
        # owners 不受影响（行数不变，仅内容去 CJK）

    # 🔴 单元边界上的「`>` item 块 → 顶层散文」分隔线补齐（V-F / `i_prose_sep`，与
    # `check_i_prose_separator` 共用 `struct_labels` 同一检测逻辑）：上面的类型状态机
    # 只在 `desc` 接在 `item` 后补线，而一个契约节点常把「节标题 + 例块」打进**同一个
    # section 单元**——块尾在上一单元、散文在下一 `desc` 单元时 `prev == "heading"`，
    # 那条**判据必需**的线就永远补不出来（Fraleigh ch25 实测：复位把交付里的 `---` 删掉，
    # 事后整书 verify `F:2`）。 owners 在此仍逐行有效 ⇒ 只补**跨单元**的缺口；单元内部缺
    # 的那条归单元层闸（跑同一判据，且带「译本结构继承源本」豁免），拼接器不改写过闸单元
    # 的正文。必须排在最后一步：检测对象就是本函数返回的那份文本形制（跨架 1415 章次-侧
    # A/B 实测：边界口径零翻面）。
    lines, owners = _insert_prose_seps(lines, owners)
    return lines, owners


_SIDES = ("units", "units-translate", "units-translate-en")


def _output_for(ext, ch_key, units_sub, out_md=None):
    """解析正式成稿路径，禁止用缺失或矛盾的语种推断文件名。"""
    out_dir = os.path.join(ext, _ac.OUT_DIR_NAME, units_sub, unit_dir_name(ch_key))
    mpath = os.path.join(out_dir, "manifest.json")
    if not os.path.exists(mpath):
        raise SystemExit("[merge_units] %s 缺 %s/manifest.json（先 "
                         "split_draft_units / init_translate_units 初始化清单）。" % (chapter_label(ch_key), units_sub))
    with open(mpath, encoding="utf-8-sig") as f:
        manifest = json.load(f)
    if not isinstance(manifest, dict):
        raise ValueError(f"{mpath} 清单格式无效")
    language = normalize_language(manifest.get("language"))
    if units_sub != "units" and (language not in ("en", "cn") or units_for(language) != units_sub):
        raise ValueError(f"{mpath} 与译稿语种 {language} 不匹配")
    book_dir = os.path.dirname(os.path.abspath(os.fspath(ext).rstrip("/\\")))
    # 输出文件名优先级：-o > manifest.final_md > 按 language + 契约章名自动生成
    explicit = bool(out_md)
    if not explicit:
        want = manifest.get("final_md") or ""
        if not isinstance(want, str):
            raise ValueError(f"{mpath} 的 final_md 必须是文件名")
        want = want.strip()
        if want:
            out_md = want if os.path.isabs(want) else os.path.join(book_dir, want)
    if not out_md:
        try:
            with open(chapter_json_path(ext, ch_key), encoding="utf-8-sig") as f:
                chapter_name = (json.load(f).get("name") or "")
        except Exception:
            chapter_name = ""
        out_md = os.path.join(book_dir, _final_md_name(ch_key, language, chapter_name,
                                                       _map_name_en(ext, ch_key)))

    return os.fspath(out_md), language


def _check_destination(ext, ch_key, language, out_md, *, explicit):
    """Check writability only for the selected output, never an unrelated edition."""
    if Path(out_md).is_symlink():
        raise ValueError(f"成稿目标是符号链接，拒绝覆盖：{out_md}")
    dest = Path(out_md).resolve()
    root = Path(ext).resolve().parent
    if (dest.suffix.lower() != ".md" or (not explicit and dest.parent != root)
            or dest.is_relative_to((Path(ext) / _ac.OUT_DIR_NAME).resolve())):
        raise ValueError(f"成稿路径无效，禁止写入单元或覆盖非 Markdown 文件：{out_md}")
    if dest.exists() and (not dest.is_file() or not dest.stat().st_mode & stat.S_IWRITE):
        raise ValueError(f"成稿目标不是可写文件：{out_md}")
    if dest.is_file() and section_number(dest):
        raise ValueError(f"整章合并不能覆盖分节稿：{out_md}")
    owner = delivery_key(dest)
    if owner and owner != delivery_key(_final_md_name(ch_key, language, "")):
        raise ValueError(f"成稿文件名与 {chapter_label(ch_key)} / {language} 不匹配：{out_md}")


def _output_owners(ext):
    """Index all declared and default outputs once, across chapters and editions."""
    owners = {}
    base = Path(ext) / _ac.OUT_DIR_NAME
    for key in _gate.checked_chapter_keys(ext, _SIDES):
        for side in _SIDES:
            if (base / side / unit_dir_name(key) / "manifest.json").is_file():
                path, _ = _output_for(ext, key, side)
                owners.setdefault(Path(path).resolve(), set()).add((str(key), side))
    return owners


def _prepare_chapter(ext, ch_key, units_sub, clean_cjk, out_md=None, require_gate=True,
                     *, owners=None):
    """生成待写入内容。单章、批量及指定译语的正式输出都经过此入口。"""
    explicit = bool(out_md)
    out_md, lang = _output_for(ext, ch_key, units_sub, out_md)
    _check_destination(ext, ch_key, lang, out_md, explicit=explicit)
    if units_sub != "units":
        from check_translate_parity import check_chapter_parity
        ok, problems = check_chapter_parity(ext, ch_key, target=lang)
        if not ok:
            raise SystemExit("；".join(problems[:5]))
    if owners is None:
        owners = _output_owners(ext)
    conflicts = owners.get(Path(out_md).resolve(), set()) - {(str(ch_key), units_sub)}
    if conflicts:
        raise ValueError(f"{ch_key} / {units_sub} 与 {sorted(conflicts)} 的输出路径冲突：{out_md}")
    lines, _owners = _assemble(ext, ch_key, units_sub, clean_cjk, require_gate)
    body = "\n".join(lines).rstrip()
    if not any(ln.strip() and ln.strip() != "---" and not re.match(r"^\s*#{1,6}\s", ln)
               and not (i == 0 and re.match(r"^\s*(?:\*\*)?(?:Chapter\s*\d+|第\s*\d+\s*章|附录|补篇)", ln, re.I))
               for i, ln in enumerate(lines)):
        raise SystemExit(f"{chapter_label(ch_key)} / {units_sub} 拼接正文为空或仅剩标题，拒绝覆盖 {out_md}")
    return out_md, body + "\n"


def _publish(ch_key, units_sub, out_md, body):
    write_text(out_md, body)
    print("[merge_units] %s (%s) -> %s" % (chapter_label(ch_key), units_sub, out_md))
    return out_md


def _publish_batch(ext, outputs):
    """Keep the original files until the last atomic replacement succeeds."""
    outputs = list(outputs)
    root = Path(ext).resolve()
    backup = Path(tempfile.mkdtemp(prefix=".merge-backup-", dir=root))
    originals = {}
    written = []
    keep_backup = False
    try:
        for _, _, path, _ in outputs:
            dest = Path(path)
            if dest.exists():
                saved = backup / f"{len(originals)}.md"
                shutil.copy2(dest, saved)
                originals[dest] = saved
        for _, _, path, body in outputs:
            write_text(path, body)
            written.append(Path(path))
    except BaseException as error:
        failed = []
        for dest in reversed(written):
            try:
                if dest in originals:
                    os.replace(originals[dest], dest)
                else:
                    dest.unlink(missing_ok=True)
            except OSError as exc:
                failed.append(f"{dest} ← {originals.get(dest, '新增')} ({exc})")
        if failed:
            keep_backup = True
            raise OSError(f"部分成稿回滚失败，旧稿保留在 {backup}：{failed}") from error
        raise
    finally:
        if not keep_backup and backup.resolve().parent == root:
            try:
                shutil.rmtree(backup)
            except OSError as exc:
                print(f"[merge_units] 临时备份未能清理：{backup} ({exc})")
    for key, side, path, _ in outputs:
        print(f"[merge_units] {chapter_label(key)} ({side}) -> {path}")


def merge_chapter(ext, ch_key, out_md=None, clean_cjk=None, require_gate=True,
                  units_sub="units"):
    """校验并原子替换一份正式成稿。定位、预览使用 merge_chapter_map。"""
    try:
        output = _prepare_chapter(ext, ch_key, units_sub, clean_cjk, out_md, require_gate)
    except (OSError, ValueError) as err:
        raise SystemExit(f"[merge_units] {err}") from err
    return _publish(ch_key, units_sub, *output)


def merge_chapter_map(ext, ch_key, units_sub="units", require_gate=False, tmp_dir=None):
    """拼接单章并返回 ``(tmp_md, owners, out_dir)``——供回填定位序标缺口。

    * ``tmp_md``：拼接产物写入 ``ext`` 下的临时文件（``_bf_merged_tmp_<章>.md``），
      **不覆盖**最终章 md；
    * ``owners``：与 ``tmp_md`` 逐行对齐，``owners[i]`` = 该行归属单元文件名
      （相对 ``out_dir``）或 ``None``；
    * ``out_dir``：单元目录绝对路径，用于把 ``owners`` 中的相对文件名解析为真实路径。

    🔴 与 ``merge_chapter`` 共用 ``_assemble``，保证 owners 与真实合并 md 逐行一致。
    回填（backfill_ordinals）据此把「合并 md 上的序标缺口」映射回源单元文件。
    """
    out_dir = os.path.join(ext, _ac.OUT_DIR_NAME, units_sub, unit_dir_name(ch_key))
    tmp = os.path.join(tmp_dir or ext,
                       "_bf_merged_tmp_%s_%d.md" % (unit_dir_name(ch_key), os.getpid()))
    lines, owners = _assemble(ext, ch_key, units_sub, clean_cjk=None, require_gate=require_gate)
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("\n".join(lines).rstrip() + "\n")
    return tmp, owners, out_dir


def main():
    argv = list(sys.argv[1:])
    if any(argv.count(opt) > 1 for opt in ("--units-dir", "--all", "--no-clean-cjk", "-o")):
        print("[merge_units] 参数重复，拒绝写入。")
        return 2
    units_sub = "units"
    if "--units-dir" in argv:
        i = argv.index("--units-dir")
        if i + 1 >= len(argv):
            print("[merge_units] --units-dir 缺参数（units | units-translate）。")
            return 2
        units_sub = argv[i + 1]
        argv = argv[:i] + argv[i + 2:]
    clean_cjk = None if "--no-clean-cjk" not in argv else False
    argv = [a for a in argv if a != "--no-clean-cjk"]
    merge_all = "--all" in argv
    argv = [a for a in argv if a != "--all"]
    valid_single = (len(argv) in (2, 4) and not argv[1].startswith("-")
                    and (len(argv) == 2 or (argv[2] == "-o" and argv[3].strip()
                                            and not argv[3].startswith("-"))))
    if (units_sub not in _SIDES or not argv or argv[0].startswith("-")
            or (len(argv) != 1 if merge_all else not valid_single)):
        print(__doc__)
        return 2
    ext = argv[0]
    # 🔴 灌注 kind 注册表：文件名/H1 的 Chapter / Appendix / Supplement 三分 relying
    # 于 chapter_map 的显式 kind（而非「章号是否数字」猜测）。未灌注会静默回落旧
    # 形态判据，把 Supplement 写成 Appendix。
    try:
        from data.book_structure.book_structure import prime_chapter_kinds
        prime_chapter_kinds(ext)
    except Exception:
        pass
    if merge_all:
        # 先校验整批内容和路径；任一章失败时，不写入本批任何正式成稿。
        from data.book_structure.book_structure import list_chapter_keys
        fails, plan, skipped = [], {}, 0
        keys = list_chapter_keys(ext)
        if not keys:
            print("[merge_units] 缺分章契约")
            return 2
        try:
            owners = _output_owners(ext)
        except (SystemExit, OSError, ValueError) as exc:
            print(f"[merge_units] 预检失败：{exc}")
            return 1
        for k in keys:
            try:
                sides = [units_sub]
                if units_sub == "units-translate":
                    src = Path(ext) / _ac.OUT_DIR_NAME / "units" / unit_dir_name(k) / "manifest.json"
                    meta = json.loads(src.read_text(encoding="utf-8-sig"))
                    sides = [units_for(lang) for lang in targets(meta.get("language"))]
                    if not sides:
                        skipped += 1
                        continue
                for side in sides:
                    path, body = _prepare_chapter(ext, k, side, clean_cjk, owners=owners)
                    dest = Path(path).resolve()
                    if dest in plan:
                        raise ValueError(f"与 {plan[dest][0]} 章输出路径冲突：{path}")
                    plan[dest] = (k, side, path, body)
            except (SystemExit, OSError, ValueError) as e:
                print("[merge_units] %s 拼接失败: %s" % (chapter_label(k), e))
                fails.append(k)
        if fails:
            print("[merge_units] 🔴 %d 章拼接失败: %s（须修复单元后重跑）" % (len(fails), fails))
            return 1
        if plan:
            try:
                _publish_batch(ext, plan.values())
            except OSError as exc:
                print(f"[merge_units] 批量写入失败：{exc}")
                return 1
        print("[merge_units] --all 完成: %d 份拼接, %d 章跳过（无翻译单元）" % (len(plan), skipped))
        return 0
    ch = argv[1].strip()
    m_ch = re.match(r"^(?:ch|appendix)(.+)$", ch, re.I)
    if m_ch:                       # 容错 "ch3" / "appendixA" → "3" / "A"
        ch = m_ch.group(1)
    from data.book_structure.book_structure import norm_chapter_key
    ch = norm_chapter_key(ch)      # "3" → int 3，"A" → "A"（unit_dir_name 契约键型）
    out_md = argv[3] if len(argv) == 4 else None
    merge_chapter(ext, ch, out_md=out_md, clean_cjk=clean_cjk, units_sub=units_sub)
    return 0


if __name__ == "__main__":
    sys.exit(main())
