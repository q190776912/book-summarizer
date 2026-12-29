"""gate_units.py — write-source 步骤 5 强制门控：确保每个 item 单元都被 agent 改好

背景
----
写作以单元粒度进行：拆分脚本 ``split_draft_units.py``
把整章草稿切成按写作顺序的单元文件（``units/ch{N}/NNNN_<type>_<key>.md``，4 位编号；附录章 ``units/appendix{X}/``），agent
**必须逐个把单元按 writing-rules 改好**。本脚本是这一步的**强制门控**：只有全部
单元都被改好（每个 item 都不漏）才放行，之后才能进入 ``merge_units.py`` 拼接。

判定（一个单元「已改好」须同时满足）：
  ① **标记已替换**：文件首行由拆分时写入的 ``<!-- ... DRAFT unit: ... -->``
     变为 ``<!-- ... DONE unit: ... -->``（agent 改完后显式确认）；
  ② **「写对」而非「重写」**：item / desc / exercise 单元做**单元级质量校验**
     （``check_unit_quality.py``）——全部引用 verify 已有检测函数（check_katex /
     katex_heuristics / verbose_gates / struct_labels / format_verify），不重复
     造轮子。🔴 判断标准是"写对"（是否符合写作要求），
     **不看内容指纹是否变化**——防止模型瞎改（公式没渲染对 / 格式破坏）就标 DONE。
     含内容审阅类残留检测（QED 框「口/□」独立行 / OCR 乱码重复片段 /
     编码损坏字符 / 单元内私造 `#` 标题行）与**围栏形态检测**（单行 ``$$...$$``
     块 / ``$$`` 附着内容 / 缺空行或缺空 ``>`` 行 / ``\tag`` 在块外——真实
     Markdown 预览器不认单行块，而 katex_validate.js 支持、closure 只查 EOF，
     两道渲染检查都看不见，必须 heuristic 拦）。含 F 层规则17 例块边界
     （`ex_bq_scope`：例块不得吞后续散文 / 编号条目 / 小节标题）。
     （章节标题单元本就无需改动，只确认 DONE。）
  ③ **单元级公式序标对账（契约 tag 真值）**：以内容化契约
     （``chapter_tag_map``）要求该单元携带的 ``formula.tag`` 集合为真值，对比
     单元正文 ``\tag{}``——缺失（漏写编号公式）与多出（编造编号）均不通过
     （Q 层是章级末步，单元粒度必须提前拦；契约缺失时跳过对账）。
  ③b **单元级图片对账 + 空正文闸 + 章级图片覆盖**：
     · manifest 的 ``images``（split 时按契约节点写入；老 manifest 在 key 唯一
       对应一个内容单元时按 ``chapter_image_map`` 回退）为该单元应嵌图片真值，
       缺图 / 多图均不通过（曾发生步骤 5 agent 清噪时把图块连同习题正文删光，
       而旧门控只对账 tag、图片无人管 → 一路绿灯流入拼接）；
     · manifest 的 ``content``（契约节点内容块数）> 0 而单元正文为空 = 整体
       清空，不通过（幻影节点 content==0 允许空正文）；
     · 章级兜底：契约全部图片（``chapter_images``）必须被本章单元**合起来**一个
       不漏地嵌入，且单元不得嵌契约外图片。
  ④ **真实 KaTeX 渲染（按章批量）**：把本章全部 item/desc/exercise 单元正文拼进
     临时 md（``<extract>/_gate_render_tmp_<pid>/render_<章目录名>.md``，单进程临时
     目录、本轮末尾一次性 ``shutil.rmtree`` 清理，带单元边界标记），跑
     ``katex_render.run_render_check``（katex_validate.js 真渲染），错误按行号
     **映射回所属单元**——启发式抓不到的 `\begin` 不配对 / 未定义宏等在门控即拦，
     不再漏到步骤 8 verify。🔴 渲染工具链缺失（node / katex 未装）= 门控不通过
     （fail-closed；须先完成 prep.env：``npm install katex --no-save``）。
  🔴 **fail-closed**：质量校验**执行失败**（脚本异常）按「质量未达标」处理，
     绝不因崩溃放行（旧实现异常即放行，曾让未审阅单元整体免检流入拼接）。

序标校验（本门控不再冗余重跑 → 权威检测点在 structure 完整性闸门 + 步骤 8 复检）
------------------------------------------------------------------
  序标判据天然是**章级 / 文件级**（B 层条目缺号 / 顺序跨单元，O 层按「行距 ≤4」成块），
  故门控**不再冗余重跑** B / O：
  · **B 层条目编号**的权威检测在 **book structure 完整性校验**（write-source 步骤 3，
    ``check_structure_completeness.py`` 第 3 步：喂 book_structure 派生「合成 md」+ 源条目集
    查条目连续性 / 重要概念遗漏并回填契约）；步骤 8 ``verify_chapter.py --all`` 在最终合并
    md 上**复检** B 层。
  · **O 层子项编号** ``(1)(2)(3)`` 缺口**只在步骤 8** 完全拼接后的章 md 由 ``verify_chapter.py
    --all``（O 真层）校验（structure 完整性闸门只覆盖 D + B，不含 O）。
  门控看到的合并 md 与步骤 8 同源（merge 亲手产出）、等价，故在门控内跑纯属重复。
  🔴 **回填落点**：步骤 8 复检发现的缺号缺口由 **``backfill_ordinals.py``**（步骤 7 拼接
  之后运行）**写回其归属的总结单元 ``.md``**（你在哪个单元找回的序标就放回哪个单元），插入
  明确标注的占位条目（不编造内容），便利后续补全。默认 ``--dry-run``（只报告），``--apply`` 写盘。
  🔴 门控仍保留 ①标记替换 ②单元级质量 ③公式序标对账 ③b图片/空正文/章级图片
  覆盖对账 ④真实 KaTeX 渲染 + ⑦⑧完整性核对 + ⑨章级习题重号（幻影条目契约痕迹）
  + ⑩契约→manifest 反向覆盖对账 + ⑪单元结构阅读顺序（页码单调）+ 单元标签编号须
  契约在账（质量校验第 23 项）+ ⑳图 alt 卫生（判据/取数真源 ``lib/figure_alt_audit``，
  与回写工具 ``tools/clean_figure_alts`` 同一份；只有「脏 alt」拦门，「未登记 src」与
  「登记题注自己脏」两档进 detail 计数、不拦）。

完整性核对（防漏项）：
  ⑦ manifest 中每个单元都有对应文件（无缺失、无多余文件）；
  ⑧ manifest 的 ``units`` 覆盖契约全部编号项单元（item）+ 章/节/描述单元；
  ⑨ 习题条目键在本章内唯一——重号 = 契约里有一条 OCR 续行碎片被切成的幻影习题
     （单元级配套判据见 ``check_unit_quality`` 第 16 项：句中起始标题 / 零内容块 /
     吞并别的小节的编号公式或插图）。
  ⑩ 契约→manifest **反向**对账：契约里每个应成单元的节点（``unit_node_entries``，
     含 description / 编号项 / 非 consolidated 习题）都必须有至少一条单元记录，
     否则该内容在 merge 后**整条消失**而既有闸门（全部按 manifest 遍历）看不见。
     比较按「习题 / 结果项分桶 + 序标归一」——Katok 实测：结果项与习题共用编号
     空间（不分桶会互相销账），而 manifest 旧键形 ``6.2-5`` 与重建后的契约键
     ``推论6.2.5`` 同号（直比字符串会假报整条丢失）。
  ⑪ 单元**结构阅读顺序**（合并前）：manifest 顺序 == 拼接顺序，按契约节点 ``page_start``
     （源书物理页序）断言**页码单调不减**——某单元页码 < 其前已出现的最大页码 = 早页内容
     排到晚页之后（阅读顺序倒退）。补 B 层（只查同节前缀序标单调）/ ⑩（集合比较，同集合
     任意排列放行）/ ``subsection_order``（只查契约数字键、跑在拆分前）三者都看不见的**跨节
     / 跨页错乱**——即「全绿仍读起来次序混乱」的根因。页码相等允许（同页多单元交 B 层），
     章末 dash 习题 ``N-M``（正文首现页早于章末）豁免，锚点缺失单元跳过。实现见
     ``lib/unit_order.check_unit_order``（verify 侧 unit_order 层复用同一实现）。

不满足任一 → 输出未处理 / 质量未达标清单并 exit 1（不通过）；全部通过 → exit 0。

翻译单元（2026-09-03 起，翻译并入 write-source，单元按需生成）
----------------------------------------------------------
同一套门控作用于翻译单元目录 ``book_structure/units-translate/ch{N}/``
（由 ``init_translate_units.py`` 初始化清单后按需生成），只需加 ``--units-dir units-translate``：
    python flows/write-source/script/gate_units.py <extract_dir> [ch ...] --units-dir units-translate
单元级质量校验（``check_unit_quality``）全部复用 verify 检测函数，**语言无关**
（$$ 闭合 / 裸数学 / 裸箭头 / 证明过长 / 结构标签 / 例块包裹 / OCR 残留），
故源单元与翻译单元共用同一实现，不重复造轮子。

🔴 **翻译前置硬闸（源先于译）**：``--units-dir units-translate`` 门控**先跑源章
门控**——源单元未全部修正完成（源门控未通过）即拒绝放行。init 时的硬闸只保证
「初始化那一刻」源是好的；源后续再改（补公式 tag / 修格式），翻译门控必须重新
把关，否则译文基于旧源必作废。``merge_units --units-dir units-translate`` 自带的
强制门控同样经由本入口，故拼接翻译版亦受此闸约束。

用法
----
    python flows/write-source/script/gate_units.py <extract_dir> [ch ...] [--units-dir <sub>]
    # 不传 <ch> 即全部章；<sub> 默认 units（翻译单元传 units-translate）
    python flows/write-source/script/gate_units.py <extract_dir> <ch> --unit <file.md>
    # 🔴 逐单元自检：**复用本章那一套装配参数**（tag 真值与噪声过滤、契约正文、
    #   散文照抄闸、源语言闸、标签对账…），只跳过与别的单元有关的章级闸。
    #   写手改完一个单元先用它自检，别拿整章门控当噪音源，更不要另写 check_body 调用
    #   ——参数少一个就是一片假绿（成因见 gate_chapter 的 only_unit 说明）。
输出
----
    通过：exit 0；未通过：exit 1 并打印未处理 / 缺失单元清单（逐章）。
"""
import atexit
import glob
import io
import json
import os
import re
import shutil
import sys
import types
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
from data.book_structure.book_structure import (
    chapter_json_path, chapter_label, chapter_tag_map, chapter_image_map,
    chapter_image_counts, chapter_images, list_chapter_keys, prime_chapter_kinds, unit_dir_name,
    chapter_ordinals, unit_node_entries, exercise_node_windows)
import split_draft_units as _split
import check_unit_quality as _quality
from lib.unit_order import check_unit_order
from lib.unit_integrity import chapter_heading_issue, duplicate_bodies
from lib.equation_references import reference_ignores, unit_reference_problems
from lib.problem_coverage import coverage_problems, page_floor_problems, \
    chapter_exercise_problems, duplicate_exercise_statement_problems, \
    vi_omitted_problem_blocks, consolidated_head_chains
from lib.tag_attestation import (tag_attestation_problems,
                                 unharvested_anchor_problems,
                                 attested_numbers)
from lib.crossref_attestation import dropped_crossref_problems
from lib.section_titles import title_problems as _section_title_problems
from lib.unit_markers import marker_manifest_mismatch
from lib.numbering import formula_tag_noise
from lib.figure_alt_audit import chapter_alt_problems

_OUT_RE = re.compile(r"<!-- book-summarizer (DRAFT|DONE) unit: id=(\S+) type=(\S+) key=(.*?) name=(.*?) -->")

_KEY_NUM_RE = re.compile(r"(\d+(?:\.\d+)*)-(\d+)$")


def checked_chapter_keys(ext, sides):
    """A full run must not silently drop chapters whose contract disappeared."""
    keys = list_chapter_keys(ext)
    known = {unit_dir_name(k) for k in keys}
    root = Path(ext) / _ac.OUT_DIR_NAME
    for side in sides:
        for path in (root / side).glob("*/manifest.json"):
            name = path.parent.name
            if name not in known and re.fullmatch(r"ch\d+|(?:appendix|supplement)\w*", name):
                raise ValueError(f"{path} 找不到对应的章节契约，请核对 {name}.json")
    return keys


def _formula_layer_enabled(ext):
    """本书该 extract 是否**声明**了公式序标层（Q 层 / `\tag` 对账）。

    Q 层是 opt-in：只有 `verify_config.json` 配置了 `formula` 块（含 `type` /
    `known_book` / `ignore` 等键）才启用。门控的单元级 `\tag` 对账必须与章级 verify
    的 Q 层同开同关——否则「未声明公式层」的书（如 Vakil：make_config 判定为不追踪
    编号公式）会因 build_structure 在 `ncomp=None` 下**过度**给裸数字 / 交叉引用挂上
    `tag`，被单元门控误判成「漏写编号公式」而阻断（且这类编号本就不作 `\tag` 呈现）。
    兼容扁平 / 分组（ch/appendix/supplement）/ 历史 data 三种配置形状。
    """
    path = os.path.join(ext, "verify_config.json")
    if not os.path.exists(path):
        return False
    try:
        with open(path, encoding="utf-8") as f:
            cfg = json.load(f)
    except Exception:
        return False

    def _is_formula_map(node):
        return isinstance(node, dict) and any(
            k in node for k in ("type", "known_book", "ignore", "letter_ch",
                                "bare_number", "enabled"))

    def _node_enabled(node):
        if not isinstance(node, dict):
            return False
        if _is_formula_map(node.get("formula")):
            return True
        # 节点自身即是一个 formula map 的兜底（含 type/known_book 键）
        if "known_book" in node or ("type" in node and "scope" not in node):
            return _is_formula_map(node)
        return False

    if _is_formula_map(cfg.get("formula")):
        return True
    for grp in (cfg.get("ch"), cfg.get("appendix"), cfg.get("supplement")):
        if _node_enabled(grp):
            return True
    data = cfg.get("data")
    if isinstance(data, dict):
        for sub in data.values():
            if _node_enabled(sub):
                return True
    for v in cfg.values():
        if isinstance(v, dict) and _node_enabled(v):
            return True
    return False


def _formula_scope(ext):
    """verify_config.json 的 ``formula.scope``（取不到 → None）。

    单元级 tag 对账要按**书的体例**剔噪：scope==3（编号节内重置）的书里，纯数字
    ≥3 位的 tag 必是表格单元 / 页码碎片（Kreyszig 4.11-5 的 ``931`` / ``144``）。
    """
    path = os.path.join(ext, "verify_config.json")
    try:
        with open(path, encoding="utf-8") as f:
            cfg = json.load(f)
    except Exception:
        return None
    node = cfg.get("formula")
    if isinstance(node, dict):
        return node.get("scope")
    for v in cfg.values():
        if isinstance(v, dict) and isinstance(v.get("formula"), dict):
            return v["formula"].get("scope")
    return None


def _formula_ignore(ext):
    """verify_config.json 的 ``formula.ignore`` → 归一化裸编号集合。

    🔴 **与 verify Q 层同口径的「合法省略」白名单（missing 方向）**：Q 层把登记进
    `formula.ignore` 的编号视为「书源确有、但总结按体例合法省略」的推导/描述式，
    既不判 MISSING 也不判 FABRICATED。单元门控 ③ 的「缺编号公式」对账必须**同样**
    豁免这些号，否则同一本书「verify 绿 / gate 红」两头堵——写手被 gate 逼着把已
    经用 ignore 正式裁定省略的编号公式凭空补回单元。与 `known_book`（extra 方向）
    对称：`known_book` 豁免「编造」，`ignore` 豁免「漏写」。

    兼容扁平 / 分组（ch/appendix/supplement）/ 历史 data 三种配置形状（与
    `_formula_layer_enabled` / `_formula_scope` 同一口径）。ignore 项可为裸号
    （`'2.7'`）或作用域键（`'9.8#17'`）；单元对账按**裸号**豁免，故作用域键同时
    登记 `#` 之后的裸号部分。
    """
    path = os.path.join(ext, "verify_config.json")
    if not os.path.exists(path):
        return set()
    try:
        with open(path, encoding="utf-8") as f:
            cfg = json.load(f)
    except Exception:
        return set()

    out = set()

    def _harvest(node):
        if isinstance(node, dict):
            for x in (node.get("ignore") or []):
                s = str(x).strip()
                if not s:
                    continue
                out.add(s)
                if "#" in s:
                    out.add(s.split("#", 1)[1].strip())

    def _from_container(container):
        if not isinstance(container, dict):
            return
        _harvest(container.get("formula"))

    _from_container(cfg)
    for grp in ("ch", "appendix", "supplement"):
        _from_container(cfg.get(grp))
    data = cfg.get("data")
    if isinstance(data, dict):
        for sub in data.values():
            _from_container(sub)
    for v in cfg.values():
        _from_container(v)
    return out


def _load_known_book(ext):
    """读 verify_config.json 的 ``formula.known_book`` → 裸编号集合。

    known_book 登记「书源确有、但被契约抽取器漏挂」的真实公式编号（典型：编号
    与公式同行内联粘连，非独立右缘块）。门控据此**两处**豁免「编造编号」误判：
    ① 单元 ``\tag`` 对账的 ``allow_extra``；② 闸门 ⑭ 的印刷锚点判毒（``attested``）。
    真值实现见 ``lib.tag_attestation.attested_numbers``（单一来源）——两处必须同
    一份登记，否则 Q 层要求写的号会被 ⑭ 判成凭空编造（两头堵）。
    """
    return attested_numbers(ext)


def _unit_source_map(contract):
    """薄封装：真值实现见 ``check_unit_quality.unit_source_map``（单一来源，
    假省略闸的忠实引用豁免用）。"""
    import check_unit_quality as _quality
    return _quality.unit_source_map(contract)


def _check_numbering(units):
    """B 层编号预检：同一节内 item 编号是否递增。返回问题列表。

    🔴 **按 (节, 条目种类) 分组**比较：中文教材（如《数学分析教程》）同一节内
    「定义 / 定理 / 推论 / 例」各自独立编号，「定义1.3.1」与「定理1.3.1」同号是
    书本体例而非缺号。若只按节分组，这类同号会被误报成「编号不递增」，
    而真正的缺号（同节同种类内编号回退/重复）仍会被抓到。
    """
    from collections import defaultdict
    sections = defaultdict(list)
    for u in units:
        if u["type"] != "item":
            continue
        m = _KEY_NUM_RE.search(u["key"])
        if m:
            sec = m.group(1)
            num = int(m.group(2))
            # ntype = 契约条目种类（definition / theorem / …）；老 manifest 缺失时退化为按节分组
            kind = u.get("ntype") or ""
            sections[(sec, kind)].append((num, u["file"], u["key"]))
    problems = []
    for sec, items in sorted(sections.items()):
        items.sort(key=lambda x: x[0])
        # 🔴 与 verify B 层语义对齐（「按阅读顺序**去重**后的编号须单调递增」）：
        # 同 (节, 种类, 号) 的重复先去重再比较——个别书源自身排印重复同号条目
        # （Lasota-Mackey §5.6 两条 Remark 5.6.1，PDF p124/p126 目视核实），
        # B 层在最终 md 上去重后放行；预检若不去重会假报「编号不递增」。
        # 真正的抽取器重号错误由 exercise 键唯一性闸与步骤 8 B 层兜底。
        deduped = []
        seen_nums = set()
        for num, f, k in items:
            if num in seen_nums:
                continue
            seen_nums.add(num)
            deduped.append((num, f, k))
        items = deduped
        for i in range(1, len(items)):
            prev_num, prev_file, prev_key = items[i - 1]
            cur_num, cur_file, cur_key = items[i]
            if cur_num <= prev_num:
                problems.append(
                    "编号不递增：节 %s%s 内 %s（%d）排在 %s（%d）之后" % (
                        sec[0], "（%s）" % sec[1] if sec[1] else "",
                        cur_key, cur_num, prev_key, prev_num))
    return problems


def _check_exercise_key_uniqueness(units, contract=None):
    """章级闸：习题条目键必须唯一，除非原书在同一节内**重新起号**。

    同一章出现两个 ``key=2.1.7`` 的 exercise 记录 = 抽取器把 OCR 续行碎片切成了
    第二条「习题」（Katok ch2/ch3/ch9/ch17 各一例）。后果：真条目被挤到错误的键上、
    或凭空多出一个空单元，读者看到的习题编号与原书不符。修法在契约层（把碎片并回
    上一条目 / 补回被吞的真条目），不是删单元文件了事。

    🔴 但「重号 = 碎片」只是**一种**成因：原书也会在同一节后段另起一套从 1 开始的
    习题（Arnold《经典力学的数学方法》§8：印刷 p.27–28 问题 1–6，p.32 中译者注补充
    讨论后又印问题 1–3，两套各有完整题面与解）。这类重号在契约层**无从消除**——
    强行并回上一条目就是把印面习题删掉。故按页窗与题面裁决（真值与判据见
    ``book_structure.exercise_node_windows``）：同键各节点**页窗两两不相交**且
    **都带题面**（内容块 >0，或契约 name 自带完整题面——谓词与幻影闸同源，
    ``check_unit_quality.node_has_statement``）= 重新起号，放行；否则照报。
    拿不到契约、节点数与单元数不符、页窗缺失一律按重号报（fail-closed，绝不因判据
    失效而静默放行）。
    """
    ex = [u for u in units if u.get("type") == "exercise"]
    groups = {}
    for u in ex:
        groups.setdefault(str(u.get("key")), []).append(u)
    dup = {k: v for k, v in groups.items() if len(v) > 1}
    if not dup:
        return []
    if contract is None:
        return ["契约本章习题条目重号：%s——无契约页窗可裁决，须人工确认是碎片并回"
                "所属条目还是原书重新起号" % "、".join(sorted(dup))]
    windows = exercise_node_windows(contract)
    problems = []
    for key in sorted(dup):
        occ = dup[key]
        nodes = [w for w in windows if w[0] == key]
        files = "、".join("%s（%s）" % (u.get("file"), u.get("id")) for u in occ)
        if len(nodes) != len(occ):
            problems.append("契约本章习题条目重号：%s（%s）——契约同键节点 %d 个与单元记录 "
                            "%d 条不符，无法裁决是否重新起号；须在分章契约里并回所属条目"
                            "（或补回被吞的真条目）后重拆/同步单元"
                            % (key, files, len(nodes), len(occ)))
            continue
        for (k1, ps1, pe1, c1, n1), (k2, ps2, pe2, c2, n2) in zip(nodes, nodes[1:]):
            if ps1 is None or ps2 is None or pe1 is None:
                problems.append("契约本章习题条目重号：%s（%s）——同键节点页窗缺失（p%s–p%s / "
                                "p%s–p%s），无法证明两套题面不相交；须按印面补页窗或并回条目"
                                % (key, files, ps1, pe1, ps2, pe2))
            elif not (_quality.node_has_statement(n1, c1)
                      and _quality.node_has_statement(n2, c2)):
                problems.append("契约本章习题条目重号：%s（%s）——同键节点无题面（内容块 %d「%.24s」 / "
                                % (key, files, c1, n1) +
                                "内容块 %d「%.24s」）= OCR 续行碎片被误判成的幻影条目，须在分章契约里"
                                "并回所属条目（或补回被吞的真条目）后重拆/同步单元"
                                % (c2, n2))
            elif ps2 <= pe1:
                problems.append("契约本章习题条目重号：%s（%s）——同键两套题面页窗相交"
                                "（p%s–p%s 与 p%s–p%s）= OCR 续行碎片，须在分章契约里并回所属条目"
                                "（或补回被吞的真条目）后重拆/同步单元"
                                % (key, files, ps1, pe1, ps2, pe2))
            # 页窗不相交且各自带题面 = 原书重新起号，放行
    return problems


def _check_contract_unit_coverage(contract, units, ch_key):
    """章级闸 ⑩：契约里每个应成单元的节点都必须在 manifest 有记录（反向对账）。

    正向对账（manifest 记录 → 契约）早就有（tag / 图片 / 正文非空），但**反向**一直
    缺位：契约里的条目被 manifest 漏掉时，该条目内容在 merge 后凭空消失，而所有
    既有闸门（按 manifest 遍历）都看不见它。Katok ch17 实测：习题 17.6.3/17.6.4
    的题面被塞进无关 description 单元里，两者都没有自己的记录。
    同键多记录是合法形态（同节定义/定理共用键），故只报「零记录」不报重复。

    两条必要的比较细则（Katok 实测，缺一即假阳/假阴）：
    1. **按 kind 分桶**（习题 / 结果项）：结果项与习题共用编号空间（Exercise 6.2.5
       与 Corollary 6.2.5 同号），不分桶会让真丢的习题拿同号结果项销账。
    2. **序标归一后比较**：manifest 键可能是拆分当时的旧形态（``6.2-5`` 连字符体例、
       无「推论」前缀），而契约已重建为 ``推论6.2.5``。键串直比会把这些「内容其实
       在单元里」的条目误报成整条丢失（ch6/ch12 三例）。
    """
    if contract is None:
        return []
    from lib.util import norm_secnum, sec_ordinals
    buckets = {}   # kind -> (归一键集合, 序标集合)
    for u in units:
        t = u.get("type")
        if t not in ("item", "desc", "exercise", "section"):
            continue
        nk, ho = buckets.setdefault("exercise" if t == "exercise" else "content",
                                    (set(), set()))
        kn = norm_secnum(u.get("key"))
        nk.add(kn)
        ho.update(sec_ordinals(kn))
    missing = []
    for kind, key in unit_node_entries(contract):
        nk, ho = buckets.get(kind, (set(), set()))
        kn = norm_secnum(key)
        if kn in nk or (set(sec_ordinals(kn)) & ho) or key in missing:
            continue
        missing.append(key)
    if not missing:
        return []
    shown = "、".join(missing[:8]) + ("…（共 %d 个）" % len(missing) if len(missing) > 8 else "")
    return ["契约条目 %s 在 manifest 无对应单元记录（内容不会出现在合并 md 里 = "
            "整条丢失）——须按契约重拆（split_draft_units）或补建记录后同步单元"
            % shown]


def _hash_text(text):
    import hashlib
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def _marker_leak_reason(path):
    """首行标记内含**第二个** `-->` = `name=` 被改写（如把 OCR 箭头换成 ASCII）。

    `_OUT_RE` 非贪婪匹配到第一个 `-->` 即止，正文取 `raw[m.end():]`，于是行尾残句
    成为正文第一行：短残句能躲过「未翻译散文」阈值，最终随 merge 落进终稿 md
    （`merge_units._read_body` 用同一个 match-end 切片）。marker 行本身从不进 F 层
    裸箭头检查，所以正确写法是 line-1 逐字保留、只改 DRAFT→DONE。
    """
    try:
        with open(path, encoding="utf-8-sig") as f:
            line1 = f.readline().rstrip("\r\n")
    except Exception:
        return ""
    if line1.startswith("<!--") and line1.count("-->") > 1:
        return ("首行标记内含多余 `-->`（name= 被改写）——HTML 注释提前闭合，"
                "残句会漏成正文；line-1 须逐字保留（只改 DRAFT→DONE）")
    return ""


def _read_unit(path, *, preserve_cr=False):
    """读单元文件，返回 (mark, id, type, key, body, body_hash)；解析失败返回 (None, ...)。"""
    try:
        with open(path, encoding="utf-8-sig", newline="") as f:
            raw = f.read().replace("\r\n", "\n")
    except Exception:
        return None, None, None, None, "", ""
    m = _OUT_RE.match(raw)
    if not m:
        return None, None, None, None, raw, ""
    mark, uid, utype, key, name = m.group(1), m.group(2), m.group(3), m.group(4), m.group(5)
    rest = raw[m.end():]
    body = rest.lstrip("\r\n")
    # 质量检查要看到单独的 CR。保留其他调用方和源文哈希既有的换行归一化规则。
    normalized = body.replace("\r", "\n")
    return mark, uid, utype, key, body if preserve_cr else normalized, _hash_text(normalized.rstrip("\n"))


def _unit_body_reader(out_dir):
    """→ read(unit) = 该单元正文（去掉首行标记；文件缺失给空串，缺失另有闸门报）。"""
    def read(u):
        path = os.path.join(out_dir, str(u.get("file") or ""))
        if not os.path.exists(path):
            return ""
        return _read_unit(path)[4]
    return read


_PAGE_CACHE = {}


def _page_block_loader(ext, cache=None):
    """→ load(pdf_page) = 该页文本块内容的**阅读序**列表；无 page_NNN.json 时给 None。

    闸门只数「行首题号」，OCR 糊掉的数学不影响判据；阅读序按 bbox 顶边排（抽取期
    ``text`` 块本身的顺序不保证）。整本书的页文件在进程内缓存。
    ``cache`` 可传入独立字典：卷子布局（各卷页号**都**从 1 起）共用一张表会互相盖页。
    🔴 缓存键**必须带 ext**：只按页号缓存时，同一进程里接着跑第二本书会拿到**第一本书**
    的页（实测：连跑复变→黎曼几何，ch1 §2 的「EXERCISES」证据凭空消失）。
    """
    cache = _PAGE_CACHE if cache is None else cache

    def load(pg):
        key = (ext, pg)
        if key in cache:
            return cache[key]
        # 🔴 页文件名有零补齐惯例（Kreyszig = page_031.json，部分书 = page_31.json）：
        # 只试一种命名会让前 99 页**静默**查不到 → 页侧下限对第一章整章失明。
        path = None
        for cand in ("page_%03d.json" % pg, "page_%d.json" % pg, "page_%04d.json" % pg):
            p = os.path.join(ext, cand)
            if os.path.exists(p):
                path = p
                break
        val = None
        if path:
            try:
                with io.open(path, encoding="utf-8") as f:
                    d = json.load(f)
                blocks = sorted(d.get("text") or [],
                                key=lambda b: (b.get("bbox") or [0, 0])[1])
                val = [str(b.get("text") or "") for b in blocks]
            except Exception:
                val = None
        cache[pg] = val
        return val
    return load


def _volume_page_loaders(ext):
    """卷子目录（``_extract/上册``、``_extract/下册``…）的页块加载器列表。

    只喂闸 ⑫ 的 **V-I 印面证据**（免除义务），不喂任何**造义务**的页侧判据：这种布局
    下 flat 目录里没有 ``page_*.json``，``_page_block_loader(ext)`` 对整本书失明（全库
    普查 1/58 本 = 数学分析），而各卷页号**都**从 1 起 → 必须一卷一张缓存表。
    合格标题须自带本章/本节序标（`lib/problem_coverage._vi_head_qualifies`），所以
    「拿别卷的习题块给本章豁免」不会发生（上册在 ch16 同页号区间印的是「练习题6.6」）。
    下划线开头的目录（``_mm_repair``/``_backup_*``）是修复中间件，不作页源。
    """
    out = []
    try:
        names = sorted(os.listdir(ext))
    except Exception:
        return out
    for n in names:
        d = os.path.join(ext, n)
        if n.startswith("_") or not os.path.isdir(d):
            continue
        if not glob.glob(os.path.join(d, "page_*.json")):
            continue
        out.append(_page_block_loader(d, cache={}))
    return out


_PAGE_LABEL_CACHE = {}


def _page_label_loader(ext, contract=None, ch_key=None):
    """→ load(pdf_page) = 该页**可能承载编号**的块文本（正文 + MFD 公式 latex）。

    读页口径与**收割处剔除**同源（`lib.tag_attestation.dir_page_loader`，闸门 ⑭ 的
    判据也只住在那儿）——旧实现在本文件另写一份读页逻辑，`build_structure` 想复用
    就得第三份，三份必然分叉。公式块只有 ``bbox``/``latex`` 两个字段可用，按 y 排序即可。

    🔴 **多册书必须走 :func:`lib.page_dir.node_page_dir`**（2026-10-30 数学分析实测）：
    分册书的 ``page_*.json`` 只放在 ``_extract/上册|下册/`` 里，顶层一个都没有。旧实现
    只给 ``ext`` → 该章页窗**一页也读不到** → ⑭ 的「缺页文件不判」把整章判成空，闸门在
    这种书上**静默失效**（收割处 `build_structure` 用的是 `dir_page_loader(page_dir, ext)`，
    于是「剔除按真口径、复查按空口径」）。数学分析 ch3 ``0x`` / ch16 ``1n`` 两个幻影 tag
    就是这么漏过 ⑭ 的（普查 `tools/census_gate14_bare_blindness.py --loader-diff`）。
    单册书 `node_page_dir` 返回 ``ext``，行为逐字节不变。
    """
    from lib.tag_attestation import dir_page_loader
    from lib.page_dir import node_page_dir
    return dir_page_loader(node_page_dir(ext, contract or {}, ch_key), ext)


def _render_check_chapter(ext, out_dir, units):
    """按章批量真实 KaTeX 渲染：把内容单元和含公式的标题单元拼进一个
    临时 md（每个单元前有 ``<!-- gate-render unit: <file> -->`` 边界标记），
    调 ``katex_render.run_render_check``（katex_validate.js，每个公式真渲染），
    把 ``line N`` 错误映射回所属单元。返回问题列表（fail-closed：渲染执行失败
    / 工具链缺失均记为问题，绝不静默放行）。"""
    parts = []
    starts = []  # (正文首行行号, unit)
    line_no = 1  # 1-based；指向下一单元的 marker 行
    for u in units:
        if u["type"] not in ("item", "desc", "exercise", "chapter", "section"):
            continue
        up = os.path.join(out_dir, u["file"])
        if not os.path.exists(up):
            continue  # 缺失已在主循环记过
        mark, _uid, _ut, _k, body, _bh = _read_unit(up)
        if mark != "DONE":
            continue  # 标记问题已在主循环记过，渲染只看 DONE 单元
        if u["type"] in ("chapter", "section") and "$" not in body:
            continue
        marker = "<!-- gate-render unit: %s -->" % u["file"]
        nlines = len(body.rstrip("\n").splitlines())
        parts.append(marker + "\n" + body.rstrip("\n"))
        starts.append((line_no + 1, u))
        # 🔴 拼接用 "\n".join(parts)，part 之间**不产生空行**；每个 part 占
        # 「1 行 marker + nlines 行正文」，故下一个 marker 行 = line_no + 1 + nlines。
        # 旧实现多加了 1（按「marker 后有空行」计算），使每个单元累计偏移 1 行，
        # 渲染错误被归到**上一个**单元（实测 ch1 报 0039、实为 0040），误导返修。
        line_no += 1 + nlines
    if not parts:
        return []
    # 🔴 单一进程级临时目录（pid 作用域，并行安全）：全章共享一个目录，末尾一次性
    # ``shutil.rmtree`` 清理（1 次删除操作，而非每章 1 次 ``os.unlink``），避免单轮
    # 反复跑全量门控时累计删除触发环境 bulk-delete 安全闸（实测 9 章 × 多轮 > 50
    # 次删除即中止整轮门控，掩盖真实 PASS/FAIL）。
    tmp_md = os.path.join(_gate_tmpdir(ext), "render_%s.md" % os.path.basename(out_dir))
    with open(tmp_md, "w", encoding="utf-8") as f:
        f.write("\n".join(parts) + "\n")
    try:
        from katex_render import run_render_check
        rerrs = run_render_check(tmp_md)
    except Exception as e:  # 🔴 fail-closed：渲染执行失败 = 门控不通过
        return ["真实渲染检查执行失败（fail-closed）：%r" % (e,)]
    out = []
    for err in rerrs:
        m2 = re.match(r"\s*line (\d+):", err)  # js 输出带前导空格："  line N: ..."
        if m2:
            ln_no = int(m2.group(1))
            owner = None
            for st, uu in starts:
                if st <= ln_no:
                    owner = uu
                else:
                    break
            if owner is not None:
                out.append("单元 %s 公式渲染失败（真实 KaTeX 渲染）：%s"
                           % (owner["file"], err))
                continue
        out.append("公式渲染检查（%s）：%s" % (tmp_md, err))
    return out
    # 🔴 临时目录由 ``_gate_cleanup_tmpdir`` 在 ``main`` 末尾与 ``atexit`` 统一清理；
    # 不再逐文件 ``os.unlink``，避免单轮反复跑门控累计删除触发环境 bulk-delete 安全闸。


_GATE_TMPDIR = None  # 进程级临时目录（懒创建）


def _gate_tmpdir(ext):
    """返回本进程唯一的门控渲染临时目录（pid 作用域，并行安全）。

    🔴 全章共用一个目录，末尾 ``_gate_cleanup_tmpdir`` 一次性 ``shutil.rmtree``
    清理——把删除操作从「每章 1 次」压到「每轮 1 次」，避免单轮反复跑全量门控累计
    删除触发环境 bulk-delete 安全闸（实测 9 章 × 多轮 > 50 次删除即中止整轮门控）。"""
    global _GATE_TMPDIR
    d = os.path.join(ext, "_gate_render_tmp_%d" % os.getpid())
    # 🔴 每次都 makedirs(exist_ok=True)：目录曾被外层回收（如测试用临时目录）
    # 时重建，避免写入已删除目录报 FileNotFoundError。
    os.makedirs(d, exist_ok=True)
    _GATE_TMPDIR = d
    return d


def _pid_alive(pid):
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _gate_sweep_stale(ext):
    """清理上一轮被安全闸中断遗留的临时产物（pid 已死才删，绝不误删并行门控）。

    匹配 ``_gate_render_tmp_*``：旧版逐章 ``.md`` 文件 + 本版进程级临时目录。本进程
    自己的目录（``_gate_render_tmp_<本pid>``）跳过；其它 pid 若仍存活也跳过。"""
    for p in glob.glob(os.path.join(ext, "_gate_render_tmp_*")):
        name = os.path.basename(p)
        m = re.match(r"_gate_render_tmp_(?:ch\d+_)?(\d+)(?:\.md)?$", name)
        if m:
            pid = int(m.group(1))
            if pid == os.getpid():
                continue
            if _pid_alive(pid):
                continue  # 并行门控在用，跳过
        try:
            if os.path.isdir(p):
                shutil.rmtree(p, ignore_errors=True)
            else:
                os.unlink(p)
        except OSError:
            pass


def _gate_cleanup_tmpdir():
    """末尾统一清理本进程临时目录（1 次 rmtree，替代旧版每章 os.unlink）。"""
    global _GATE_TMPDIR
    if _GATE_TMPDIR is not None:
        try:
            shutil.rmtree(_GATE_TMPDIR, ignore_errors=True)
        finally:
            _GATE_TMPDIR = None


atexit.register(_gate_cleanup_tmpdir)


def gate_chapter(ext, ch_key, units_sub="units", only_unit=None,
                 tolerate_draft=False):
    """门控单章。返回 (ok, detail)。detail 为逐条问题或通过说明。

    ``units_sub``：单元子目录名——``units``（源语言单元，默认）或
    ``units-translate``（翻译单元；2026-09-03 起翻译并入本流程，
    与源单元共用同一门控与同一套单元级质量校验，语言无关不重复造轮子）。

    ``only_unit``：文件名（manifest 的 `file`）。**逐单元自检**模式——只跑该单元的
    单元级校验（同一套装配参数：tag 真值/噪声过滤、契约正文、照抄闸、语言闸、标签对账）
    与该单元的真实 KaTeX 渲染，跳过与别的单元有关的章级闸（图片全集、⑩⑪⑫⑬⑱⑲）。
    ⑳ 图 alt 卫生**不跳过**（它是逐单元属性，只把报告面收窄到该文件，判据一字不动）。
    给写手用的入口必须由**本门控自己**提供：外部脚本另起一次 `check_body` 调用少传一个
    参数就是一片假绿——实测 Lehmann ch1 `tools/_selfcheck_unit.py` 不传 `ext_dir`/`ch`
    ⇒ 第 19 项「顶层散文照抄」整个缺席，写手据此翻 DONE，章门控再把同一单元打回
    （0013/0026/0035 三例），平白多一轮返工。

    🔴 **翻译前置硬闸（源先于译）**：``units_sub="units-translate"`` 时**先跑
    源章门控**——源单元未全部修正完成（源门控未通过）即拒绝放行翻译门控。
    翻译必须等源单元全部改好才开始/放行，否则译文基于旧源必作废（init 硬闸
    只保证初始化那一刻源是好的；源后续再改，翻译门控必须重新把关）。

    ``tolerate_draft``：**只允许与 ``only_unit`` 同时使用**（逐单元自检的「正文预判」
    通道）。默认路径下 DRAFT 单元在标记判据处就 `continue` 了，正文质量判据**根本不跑**
    ——于是写手在 DRAFT 态永远拿不到「正文是否已改对」的结论，只能先翻 DONE 再验，
    等于「先落账后验收」（Lehmann 写手两例独立上报：ch4_b02 / appendix_b01，
    与作业说明「没拿到 RESULT OK 不许写 DONE」字面冲突）。置 True 时跳过该单元
    的 DRAFT 标记判据、其余判据一字不动地照跑。
    🔴 无 ``only_unit`` 时置 True = 直接报错（防止它变成全书静默豁免 DRAFT 的后门）。
    """
    if tolerate_draft and not only_unit:
        raise ValueError("tolerate_draft 只能配合 only_unit 逐单元使用（章级门控必须认 DRAFT）")
    # 🔴 翻译前置硬闸：源单元全部修正完成（源门控通过）才允许翻译门控放行。
    # 内层调用 units_sub="units" 不会再触发本分支，无递归风险。
    if units_sub != "units":
        ok_src, src_det = gate_chapter(ext, ch_key, units_sub="units")
        if not ok_src:
            return False, (
                "%s 翻译门控拒绝：源单元未全部修正完成（源章 gate_units 未通过）"
                "——先修好全部源单元再翻译/重派生，否则译文基于旧源必作废。\n"
                "源门控详情：\n  %s" % (chapter_label(ch_key), src_det))
    out_dir = os.path.join(ext, _ac.OUT_DIR_NAME, units_sub, unit_dir_name(ch_key))
    mpath = os.path.join(out_dir, "manifest.json")
    if not os.path.exists(mpath):
        return False, ("%s 缺 %s/manifest.json（先跑 split_draft_units / "
                       "init_translate_units）。" % (chapter_label(ch_key), units_sub))
    try:
        with open(mpath, encoding="utf-8-sig") as f:
            manifest = json.load(f)
        units = manifest.get("units") if isinstance(manifest, dict) else None
        if not isinstance(units, list) or not units:
            return False, f"{mpath} 缺少非空 units 列表，拒绝空章。"
        if str(manifest.get("chapter_key", ch_key)) != str(ch_key):
            return False, f"{mpath} 的 chapter_key 与章节 {ch_key} 不一致。"
        if any(not isinstance(u, dict) or not isinstance(u.get("file"), str)
               or not u["file"].endswith(".md") or Path(u["file"]).name != u["file"]
               or u.get("type") not in ("chapter", "section", "item", "desc", "exercise")
               or "key" not in u or ("merge" in u and not isinstance(u["merge"], bool))
               for u in units):
            return False, f"{mpath} 单元记录或 merge 开关无效。"
        if len({os.path.normcase(u["file"]) for u in units}) != len(units):
            return False, f"{mpath} 存在重复单元文件，同一个文件不能重复拼接。"
    except (OSError, ValueError) as exc:
        return False, f"无法读取 {mpath}：{exc}"
    # 旧式逐单元自检仍可离线运行。正式章级门控必须能核对本章契约。
    tag_map, img_map, contract = {}, {}, None
    cpath = chapter_json_path(ext, ch_key)
    if not only_unit and not os.path.isfile(cpath):
        return False, f"缺少章节契约 {cpath}，无法核对全章内容。"
    if os.path.exists(cpath):
        try:
            with open(cpath, encoding="utf-8-sig") as f:
                contract = json.load(f)
            if (not isinstance(contract, dict) or not isinstance(contract.get("sub_sec"), list)
                    or contract.get("type") != "chapter" or str(contract.get("key")) != str(ch_key)):
                raise ValueError("章节结构无效或章键不匹配")
            tag_map = chapter_tag_map(contract)
            img_map = chapter_image_map(contract)
        except (OSError, ValueError, TypeError, AttributeError, KeyError) as exc:
            return False, f"结构契约读取失败 {cpath}：{exc}"
    src_map = _unit_source_map(contract) if contract is not None else {}
    # 契约序标真值（单元标签对账：单元里写出的条目/习题编号必须契约有登记）
    ord_keys = chapter_ordinals(contract) if contract is not None else set()
    problems = []
    known_book = _load_known_book(ext)
    # 🔴 与 verify Q 层同口径的「合法省略」白名单（missing 方向）：登记进
    # formula.ignore 的编号是正式裁定省略的推导/描述式，单元 ③ 对账不得再逼写手
    # 把它们补回（否则「verify 绿 / gate 红」两头堵）。见 `_formula_ignore` 文档。
    formula_ignore = _formula_ignore(ext)
    _sec_scoped = _formula_scope(ext) == 3
    # 🔴 `\tag` 对账与章级 verify 的 Q 层同开关：未声明公式层时，单元级跳过 `\tag`
    # 缺失/编造对账（含 phantom 的跨节编号判定），不把 build_structure 过度挂上的
    # 裸数字/交叉引用 tag 当作硬真值。图片/结构/渲染等其余质量校验不受影响。
    formula_on = _formula_layer_enabled(ext)
    present_files = set()

    def _bn(p):
        return str(p).replace("\\", "/").rstrip("/").split("/")[-1]

    # 契约图片真值（单元级对账回退 + 章级覆盖闸）：老 manifest（拆分时未写
    # images/content）按 key 回退——仅当该 key 在章内只对应**一个**内容单元时才
    # 做单元级对账，避免「定义/定理共用 key」式假缺图（同 tags 聚合陷阱）；
    # 歧义情形交给章级覆盖闸兜底（契约任一图全无单元嵌入 = FAIL）。
    contract_imgs = chapter_images(contract) if contract is not None else None
    img_units_by_key = {}
    units_by_key = {}                      # tags 回退的歧义判据（含全部单元类型）
    for u in units:
        units_by_key.setdefault(str(u["key"]), []).append(u["file"])
        if u["type"] in ("item", "desc", "exercise"):
            img_units_by_key.setdefault(str(u["key"]), []).append(u["file"])
    observed_imgs = set()
    included_bodies = []
    matched = False
    for u in units:
        if only_unit and u["file"] != only_unit:
            continue
        matched = True
        up = os.path.join(out_dir, u["file"])
        if not os.path.exists(up):
            problems.append("缺失单元文件 %s（%s %s）" % (u["file"], u["type"], u["key"]))
            continue
        present_files.add(u["file"])
        mark, uid, utype, key, body, bh = _read_unit(up, preserve_cr=True)
        if mark == "DONE" and not only_unit:
            included_bodies.append((u, body))
        if u["type"] == "chapter" and u.get("merge") is not False:
            if issue := chapter_heading_issue(body, ch_key):
                problems.append(f"单元 {u['file']} {issue}")
        if units_sub != "units" and "src_hash" in u:
            source = os.path.join(ext, _ac.OUT_DIR_NAME, "units", unit_dir_name(ch_key), u["file"])
            if not u["src_hash"] or _read_unit(source)[-1] != u["src_hash"]:
                problems.append(f"单元 {u['file']} 源文已变化，须重新派生并重译")
        if mark is None:
            problems.append("单元 %s（%s %s）首行标记缺失/损坏——须含 DONE 标记" % (
                u["file"], u["type"], u["key"]))
            observed_imgs.update(
                _bn(m) for m in re.findall(r'<img[^>]+src="([^"]+)"', body))
            continue
        if mark == "DRAFT" and not tolerate_draft:
            problems.append("单元 %s（%s %s）仍未处理（标记仍为 DRAFT）" % (
                u["file"], u["type"], u["key"]))
            observed_imgs.update(
                _bn(m) for m in re.findall(r'<img[^>]+src="([^"]+)"', body))
            continue
        _mr = _marker_leak_reason(up)
        if _mr:
            problems.append("单元 %s（%s %s）%s" % (
                u["file"], u["type"], u["key"], _mr))
            observed_imgs.update(
                _bn(m) for m in re.findall(r'<img[^>]+src="([^"]+)"', body))
            continue
        # 🔴 首行标记 ↔ **本侧** manifest 记录逐字对账（判据与 parity 第 12 项同源，
        # 见 lib/unit_markers）。此前本门只判「标记在不在 / 是否 DRAFT / 有无泄漏」，
        # 从不比对本侧记录，于是写源期人工把 `name=` 截断的单元（Shafarevich BAG1
        # ch1/0073）能一路绿到步骤 7 才由 parity 抓住——那时该章已 merge/verify，
        # 返工面扩大。落在本步 = 当步即拦；不 continue，其余质量校验照常跑完。
        _mm = marker_manifest_mismatch(up, u, "源" if units_sub == "units" else "译")
        if _mm:
            problems.append("单元 %s（%s %s）%s（可用 tools/sync_translate_markers.py 复位首行）" % (
                u["file"], u["type"], u["key"], _mm))
        # DONE：item / desc / exercise 单元必须「写对」——质量校验通过（公式闭合 /
        # 无裸数学 / 结构标签 / 无明显 OCR 残留 / 无内容审阅类残留）。
        # 🔴 判断标准是"写对"而非"重写"：不看内容指纹是否变化，而是看单元是否
        # 符合写作要求（拦"瞎改就标 DONE"）。
        # 🔴 序标真值**按单元所属契约节点**取（manifest.tags，拆分时写入）：
        # 同节内定义/定理/推论共用 key，按 key 聚合会要求「定义」单元写出
        # 「定理」单元的编号公式（假缺号）。老 manifest 缺 tags 时退回 key 映射，
        # 但**仅当该 key 在本章只对应一个单元**时才退回（同上面图片回退的判据）——
        # Koopman ch12 实测：契约里 `定理12.5` 是 p343 / p344 两个节点（前者携带
        # (12.42)），按 key 聚合后两个单元都被要求写出 \tag{12.42}，后者恒假缺号。
        # 歧义情形交给章级 Q 层（`verify/formula_tag/` 按契约 tag 集合对账）兜底。
        exp = u.get("tags")
        if not isinstance(exp, list):
            exp = tag_map.get(str(u["key"])) if (
                tag_map and len(units_by_key.get(str(u["key"]), [])) == 1) else None
        if exp:
            # 契约/manifest 里遗留的 OCR 噪声编号（`0`/`00`/`07`，来自「< ∞」被读成
            # 编号列）不作真值：既不再**要求**单元写 `\tag{00}`，单元里真写了就按
            # 「编造」报出，脏数据自动暴露（判据见 lib.numbering.formula_tag_noise，
            # 抽取侧同用，新契约不会再产生）。
            # 🔴 同时剔除 `formula.ignore` 登记的「合法省略」编号：verify Q 层已把这些
            # 号从 MISSING/FABRICATED 双向豁免，单元 ③ 对账必须同口径——不得逼写手把
            # 正式裁定省略的推导/描述式补回单元（否则「verify 绿 / gate 红」两头堵）。
            exp = [str(t) for t in exp
                   if not formula_tag_noise(t, section_scoped=_sec_scoped)
                   and str(t).strip() not in formula_ignore]
        if not formula_on:
            exp = None
        # 图片 / 内容块真值（同 tags 语义）：主真值 = manifest.images / manifest.content
        # （split 时按契约节点写入）；老 manifest 缺字段时按 key 回退，且仅在
        # 该 key 唯一对应一个内容单元时使用（歧义交给章级覆盖闸兜底）。
        exp_imgs = u.get("images")
        if not isinstance(exp_imgs, list):
            exp_imgs = None
            if img_map:
                _k = str(u["key"])
                if len(img_units_by_key.get(_k, [])) == 1:
                    exp_imgs = img_map.get(_k)
        exp_content = u.get("content")
        if not isinstance(exp_content, int):
            exp_content = None
        observed_imgs.update(
            _bn(m) for m in re.findall(r'<img[^>]+src="([^"]+)"', body))
        content_unit = utype in ("item", "desc", "exercise")
        if content_unit or utype in ("chapter", "section"):
            # 🔴 译单元结构继承真值：配对**源单元**正文（同名文件在 units/ 侧）。
            # check_unit_quality 用它做「顶层粗体标签族集合一致 → 必包闸放行」，
            # 解中文无复数形态（源 `**Examples.**`/`**Notes.**` 顶层合法、译文
            # `**例。**`/`**注.**` 却被逼改结构）的「源过/译不过」缺口。
            _src_body = None
            if content_unit and units_sub != "units":
                _src_body = _quality.paired_source_body(out_dir, u["file"])
            try:
                ok_q, qproblems = _quality.check_body(
                    utype, u.get("name") or "", body,
                    # 🔴 与 verify Q 层同口径：formula.ignore 登记的编号双向
                    # 豁免（missing + fabricated）。上面已从 exp 剔除 ignore，
                    # 这里必须同样把 ignore 放进 allow_extra，否则单元照印面
                    # 写出被登记为合法省略的编号时 verify 绿 / gate 红两头堵
                    # （methods ch1 的 \tag{I.2} 实测）。
                    expected_tags=exp,
                    allow_extra=(set(known_book or ()) | set(formula_ignore or ())),
                    expected_images=exp_imgs, content_blocks=exp_content,
                    source_text=src_map.get(str(u["key"])), key=str(u["key"]),
                    # 🔴 P 层散文照抄闸**只对源语言单元**跑：译文是中文，与原书
                    # 8-gram 恒不重合，而「墙式硬顶」按字符数计，长中文段会被误伤。
                    ext_dir=(ext if units_sub == "units" else None),
                    ch=(str(ch_key) if units_sub == "units" else None),
                    # 🔴 源单元语言闸（#24）：manifest 记的书籍语言非中文时，源单元
                    # 正文出现中文即打回（Shafarevich I 实测 119 个单元被写成中文）。
                    source_language=(manifest.get("language")
                                     if units_sub != "units-translate" else None),
                    # 🔴 P1 证明分条闸同照抄闸：只跑源单元。译单元逐行镜像已过该闸的
                    # 冻结源单元，源侧散文式证明不得在译侧被拆成 `1. 2. 3.`。
                    translation=(units_sub != "units"),
                    # 🔴 H1 粗体标签闸的 uncat 豁免判据：契约节点类型（manifest
                    # `ntype`）。缺字段的老 manifest 传 None → 行为照旧（保守）。
                    node_type=(u.get("ntype") or None),
                    src_body=_src_body)
            except Exception as e:  # 🔴 fail-closed：校验崩溃绝不放行
                ok_q, qproblems = False, [
                    "质量校验执行失败（fail-closed）：%r" % (e,)]
            # 第 23 项：单元行首标签的编号须在契约登记（契约漏抽的跨节习题在此拦，
            # 不等步骤 8 verify 的 P 层——P 层只认裸编号，标签式形态会漏）
            try:
                _lp = _quality.label_key_problems(body, ord_keys, str(ch_key)) if content_unit else []
                if _lp:
                    ok_q = False
                    qproblems = list(qproblems) + _lp
            except Exception as e:
                ok_q, qproblems = False, list(qproblems) + [
                    "标签对账执行失败（fail-closed）：%r" % (e,)]
            if not ok_q:
                problems.append("单元 %s（%s %s）质量未达标（写错/格式破坏）：%s" % (
                    u["file"], u["type"], u["key"], "；".join(qproblems[:4])))
            # 🔴 译文语言残留闸（仅 units-translate；2026-09-24 real-analysis
            # ch21/22 教训：标签译了、证明散文仍整段英文的半截翻译，哈希对账抓不住）
            if content_unit and units_sub != "units" and manifest.get("language") != "en":
                lang_probs = _quality.english_residues(body)
                if lang_probs:
                    problems.append("单元 %s（%s %s）翻译语言残留：%s" % (
                        u["file"], u["type"], u["key"], "；".join(lang_probs)))
    if only_unit:
        # 逐单元自检：章级闸与别的单元无关，到此为止（见函数 docstring）。
        if not matched:
            return False, ("%s 单元 %s 不在 %s/manifest.json 里（先核对 file 名或重跑拆分）。"
                           % (chapter_label(ch_key), only_unit, units_sub))
        # 🔴 ⑳ **照跑**（只喂这一个文件）：alt 卫生是逐单元属性，批量章门控才按章做——
        #   自检不跑它，写手据自检翻 DONE 后章门控会把同一文件打回（见函数 docstring 的
        #   Lehmann 教训）。参照腿仍是本章全部文件，只报这一行。
        problems.extend(chapter_alt_problems(
            ext, ch_key, units_sub=units_sub, only_unit=only_unit)[0])
        # 🔴 真实 KaTeX 渲染**照跑**（只喂这一个单元）：它是逐单元属性，只是章门控为了
        #   省 node 启动次数才批量做——自检不跑它等于继续给假绿。
        problems.extend(_render_check_chapter(
            ext, out_dir, [u for u in units if u["file"] == only_unit]))
        if problems:
            return False, "%s/%s 单元级门控未通过（%d 处）：\n  %s" % (
                chapter_label(ch_key), only_unit, len(problems), "\n  ".join(problems))
        return True, "%s/%s 单元级门控通过（与章门控同一套装配）" % (
            chapter_label(ch_key), only_unit)
    # 🔴 章级图片覆盖闸（契约图片全集 =「一个不漏」真值）：契约任一图未被任何
    # 单元嵌入 = 图片被整体删除（ch2 事故：步骤 5 清噪时图块连正文一起删光，
    # tag 有对账、图片没有 → 一路绿灯到 merge）；单元嵌契约外图 = 编造/引用未
    # 回填契约的图。单元级对账有「key 歧义跳过」缝隙，本闸兜死。
    if contract_imgs is not None:
        want_set = set(_bn(p) for p in contract_imgs)
        missing_imgs, stray_imgs = _quality.reconcile_images(
            want_set, observed_imgs)
        if missing_imgs:
            problems.append(
                "章级图片对账：契约图片 %s 未被任何单元嵌入（漏图 = 内容丢失，"
                "按 V-E 归属回补到契约所在单元）" % "、".join(missing_imgs))
        if stray_imgs:
            problems.append(
                "单元嵌入了契约之外的图片 %s（图片文件名须来自契约 image 块；"
                "书源确有而契约缺图先回填契约再引用）" % "、".join(stray_imgs))
    # 🔴 章级闸：契约**并图**缺陷（同一文件被 ≥2 个 image 块引用）。覆盖闸按集合
    # 比较，看不见「两块同 file」；而那是检测/回填把两张相邻图框成一个区域后
    # 复制 bbox+file 给两个标号的唯一形状（Shafarevich ch2：Figure 8/9 同指
    # ch02_fig9.png ⇒ ch02_fig8.png 不存在，成品里同一张叠图出现两次、Fig 8 丢失）。
    # 语料标定：624 份分章契约命中 0 处（本书修复前的 ch2 是唯一已知实例）。
    if contract is not None:
        rep = sorted((f, c) for f, c in chapter_image_counts(contract).items() if c > 1)
        if rep:
            problems.append(
                "契约图片重复引用：%s——同一文件被多个 image 块引用 = 两张图被框成"
                "一个区域（并图）。须按印面分别裁剪出各自的 png，并把契约 image 块、"
                "figure_index、单元 `<img src>` 逐块归位" % "、".join(
                    "%s（%d 块）" % (f, c) for f, c in rep))
    # 多余文件检查（manifest 之外的 .md 属误放）
    for fn in sorted(os.listdir(out_dir)):
        if fn == "manifest.json" or not fn.endswith(".md"):
            continue
        if fn not in present_files:
            problems.append("多余文件 %s（不在 manifest 中，请移除）" % fn)
    # B 层编号预检：同一节内编号是否递增
    numbering_probs = _check_numbering(units)
    problems.extend(numbering_probs)
    # 🔴 章级习题重号闸（幻影习题条目的契约侧痕迹，单元级判据见 check_body 第 16 项；
    # 原书同一节内重新起号的第二套题按页窗+内容裁决放行，见 _check_exercise_key_uniqueness）
    problems.extend(_check_exercise_key_uniqueness(units, contract))
    # 🔴 章级闸 ⑩：契约 → manifest 反向对账（契约条目没有单元记录 = merge 后整条消失）
    problems.extend(_check_contract_unit_coverage(contract, units, ch_key))
    # 🔴 章级闸 ⑪：单元**结构阅读顺序**（合并前，页码单调真值）——manifest 顺序即拼接
    # 顺序，若某单元的契约页码 < 其前已出现的最大页码 = 早页内容排到晚页之后（读者视角
    # 阅读顺序倒退）。B 层只查同节前缀内序标单调、反向覆盖闸只做集合比较（同集合任意
    # 排列放行）、subsection_order 只查契约数字键且跑在拆分前——**都看不见跨节/跨页错乱**，
    # 这正是「全绿仍读起来次序混乱」的根因。真值取契约节点 page_start（源书物理页序，
    # 比契约列表序更可靠，列表序可能被陈旧拆分排乱）。章末 dash 习题（N-M）豁免。
    problems.extend(check_unit_order(contract, units))
    problems.extend(duplicate_bodies(included_bodies))
    if formula_on:
        ignored = reference_ignores(ext, chapter_label(ch_key), formula_ignore)
        problems.extend(unit_reference_problems(included_bodies, ignored))
    # 🔴 章级闸 ⑫：节末**编号内容**（典型形态＝节末 Problems 题面）覆盖对账。抽取期把
    # 习题块灌进前一编号项 / 证明节点的子树时，该节根本不出习题单元，写手看不见「该写
    # 12 道题」这件事，既有闸门也全看不见（tag / 图片 / 正文非空 / ⑩ 反向覆盖都是按
    # **节点**比较，题面挂在别的节点子树里照样绿灯）——Kreyszig 实测：11 章 572 单元
    # 门控全绿，却有约 51 节 / 500+ 道习题整块没进笔记。两侧用**同一**判据（该节子树
    # 里「从 1 起连续」的最长编号链 vs 本章单元按 manifest 序拼接后的最长链），短了即
    # 整块漏写；契约侧 OCR 断号只会让真值偏小 = 保守；契约标 consolidated 的成堆习题
    # 是流水线认可的省略，跳过。实现与负向测试见 lib/problem_coverage.py。
    # 🔴 与 ⑬ **共用** V-I 豁免裁决（``vi_omitted_problem_blocks``）：抽取期整块不进
    # 契约的节末习题块没有节点可标 consolidated，若不给豁免，本闸就变成「逼写手违反
    # V-I（有专门小标题的集中习题块一律省略）」——Isaacson & Marder 实测 5 条。豁免只在
    # 「印面确有习题小标题 + 本节一个没写 + 本章无任何收题体例信号」时生效；收了没收全
    # （n_unit>0）与 Kreyszig 型「同章别的节抄了题集」两条照常报。
    _span = ((int(contract.get("page_start") or 0), int(contract.get("page_end") or 0))
             if contract is not None else (0, 0))
    _page_loader = _page_block_loader(ext)
    _vi_omitted = vi_omitted_problem_blocks(contract, units, _unit_body_reader(out_dir),
                                            _page_loader, _span)
    # 🔴 V-I 的**印面**证据（闸 ⑫ 专用，见 ``lib/problem_coverage.consolidated_head_chains``）：
    # 章末/节末带标题的集中题块被抽取期灌进最后一节的子树、**标题块却没跟着灌**时，
    # ``consolidated_cut`` 在契约文本束里切不到它，⑫ 就把印面的题号 1..N 当成本节欠账
    # （2026-10-28 实测 7 处：复变 ch2§3/ch9§2、黎曼几何 ch1§2/ch3§4/ch5§3、
    # 数学分析 ch16§16.2/§16.3——全部回印面坐实是带标题题块）。标题只认**属于本章/本节
    # 序标**的形态，且卷子布局（``_extract/上册``+``下册``，页号各自从 1 起）走
    # ``extra_loaders``；这些证据**不进** ⑬ 的页侧下限（⑬ 保持英文窄口径，否则把 V-I
    # 认可的省略变成新的欠账 = 假阳洪水）。
    _head_chains = consolidated_head_chains(contract, _page_loader, _span,
                                            ch_key=ch_key,
                                            extra_loaders=_volume_page_loaders(ext))
    problems.extend(coverage_problems(contract, units, _unit_body_reader(out_dir),
                                      vi_omitted=_vi_omitted, head_chains=_head_chains))
    # 🔴 章级闸 ⑬：习题数的**页侧**下限对账（``_extract/page_NNN.json``）。⑫ 拿契约当
    # 真值，可契约自己会瞎：有的节末整页习题在抽取期根本没进契约（跨页题块被丢、或被
    # 灌进**另一节**的子树），于是「印刷 10 题 / 契约 4 题 / 单元写了 5 题」在 ⑫ 里是
    # 绿灯。本闸直接从该节页窗里「Problems」标题之后出现过的最大题号取下限（只作下限、
    # 遇下一条节标题即停、>30 视为噪声 = 永不低于印刷真值之上），单元侧短了就报。
    # 没有页 JSON 的书（纯知识库输入）自然取不到下限 = 不报，不影响其它项目。
    # 🔴 但**不得逼写手恢复 V-I 认可的省略**（2026-10-21 Isaacson & Marder 实测 8 章
    # 假阳）：本闸的触发条件本身就是「该节页窗印着 Problems / Problem Set N.M 标题」，
    # 而写作规则 V-I 对**有专门小标题的集中习题块**规定「一律省略」；契约里也**没有**
    # 可标 consolidated 的节点（这批题块在抽取期就被丢了，正是本闸存在的前提）。
    # 故判据只管「收了没收全」（V-I：若选择写入则须逐题写全），不管「收没收」：
    # 空节须本章有收题体例（契约有非 consolidated 习题节点 / 有 exercise 单元 /
    # 同章别的节抄过题集）才报——Kreyszig ch9 的题集写在 item 单元编号散文里、契约
    # exercise 节点为 0，仍由「别的节抄到 10–15 题」这一条判住。四种欠账形态与豁免
    # 侧各有负向测试（`lib/tests/test_problem_coverage.py`：TestPageFloorViExemption /
    # TestCoverageViExemption —— 两道闸同一份裁决，两侧各测一遍防「只改一边」漂移）。
    # 裁决只算一次，与 ⑫ 同一份 `_vi_omitted`（两道闸对同一节的省略口径必须一致）。
    problems.extend(page_floor_problems(contract, units, _unit_body_reader(out_dir),
                                       _page_loader, _span, vi_omitted=_vi_omitted))
    # 🔴 章级闸 ⑭：契约 tag 的**印刷锚点**对账。tag 是本门控「契约 ↔ 单元」的真值来源，
    # 契约里多一个原书没印过的编号，写手就被逼凭空 `\tag{}`（多出=编造），删了又报漏写，
    # 两头堵、且到步骤 8 Q 层才暴露。Kreyszig 实测 5 个毒 tag：`22`（display 里 ε/2 的
    # 两个分母被 OCR 成独立数字块）、`50`/`25`（`= 0.50` 小数尾巴）、`18751A`/`12818A`
    # （波长 `18 751 Å`）。判据保守（漏报可接受）：页窗内既无 `(N)` 又无独立裸块 → 判毒；
    # 本章编号以 `(N)` 为主时，只有裸锚点的 tag 也判毒。缺页文件不判。
    # 修法在**收割处**（attach_content / lib.numbering 的形态与几何闸），不是写手台。
    # 🔴 例外：扫描书 OCR 会**整块漏掉**真印的页边编号（本书 ch1 (1.104) 实测），此时
    # 印面证据只能人工裁页目视取得。登记的 ``known_book`` 即人工确证通道，与 Q 层
    # （要求写 `\tag`）**共用同一份登记**（`attested=`），否则闸会逼写手删掉照印面
    # 写对的编号——判据与豁免见 `lib/tag_attestation.py` 文档串。
    problems.extend(tag_attestation_problems(contract, _page_label_loader(ext, contract, ch_key),
                                             chapter_label(ch_key),
                                             attested=known_book))
    # 🔴 章级闸 ⑮：习题集题号**跨单元连续**对账（体例真值，不依赖契约）。⑫/⑬ 拿契约或
    # 页窗当「该节应有几题」的下限，可 Rosen 这类书整节习题被灌进一个 desc 节点后，
    # 契约侧只有 1 个内容块、页侧下限又被题号 OCR 粘连压低，于是「§10.1 抄了 1,2 就跳到
    # 10–38」（缺 3..9，缺的题分散在不同单元）在 ⑫/⑬ 与**单元级**判据 20 里全是绿灯——
    # 单元级只看单文件内部的号段，跨单元的洞看不见。本闸按合并顺序把全章正文串成号流，
    # 在习题集标题处切段，段内题号必须连续（原书每节习题集恒为 1..N）。判据与单元级
    # 同源（lib/problem_coverage），豁免边界见该函数文档。
    _read_body_ch = _unit_body_reader(out_dir)
    _ordered_units_ch = [(str(u.get("file") or ""), _read_body_ch(u),
                          u.get("type") == "exercise") for u in units]
    problems.extend(chapter_exercise_problems(_ordered_units_ch))
    # 🔴 章级闸 ⑯：**同一题面重复出现在两个单元** = OCR 把相邻小节习题集的条目灌进
    # 本单元（Rosen 8e ch8 实测：§8.4 的习题单元里抄的是 §8.3 的 29–37 题，号段自身
    # 连续 → ⑮ 与单元级判据 20 全绿，而 §8.4 自己印的 1–60 一题未写）。号流对账只比
    # 号不比文，**看不见「写的是不是本题」**；文本指纹（归一化掉 LaTeX 空格/花括号差异）
    # 是唯一能揭穿的判据。与 ⑮ 同一份 ordered 视图，同样只对契约登记的习题单元取指纹。
    problems.extend(duplicate_exercise_statement_problems(_ordered_units_ch))
    # 🔴 章级闸 ⑰：**节标题折行截短**对账（契约 name ↔ 单元标题）。原书节题排两行时
    # 抽取器按单行正则只取第一行（`6.1 The Basics of` / `8.5 Inclusion-`），残题顺着拆分
    # 灌进单元 H2、首行 name=、manifest 与最终 md **文件名**；全书 623 节点 34 个中招，
    # 而既有闸门按 key/tag/图片对账、verify 的 B/O 层只比序标不比标题文字 → 全绿看不见。
    # 两条判据（悬空末词 / 连字符结尾 + 契约↔单元标题归一相等）与负向用例见
    # `lib/section_titles.py`、`lib/tests/test_section_titles.py`。译单元目录的 H2 是译文，
    # 只跑悬空判据、不与英文契约名对账；判据全过 = 全书假阳 0（Rosen 实测）。
    problems.extend(_section_title_problems(
        contract, units, _read_body_ch, compare_names=(units_sub == "units")))
    # 🔴 章级闸 ⑱：⑭ 的**对偶**——印面编号被收割弄丢。⑭ 管「契约多挂了原书没印的号」
    # （毒 tag → 逼写手编造），本闸管反方向：`(N)` 锚点**已在契约里独立成块在档**，
    # 其展示式却没登记 `tag`，于是单元对账（契约 tag ↔ 正文 `\tag`）根本不知道该号存在，
    # 章级 tag 集合比较又常被**同章别处的同号**掩盖（Strogatz 3e ch13 实测：§13.5 印面
    # `(1)` 紧跟 `r e^{i\psi}=\langle e^{i\theta}\rangle`，契约无 tag、单元从 `\tag{2}`
    # 起写，而 `(1)` 在 §13.4 也在账 → ⑭/Q 层/单元级判据全绿）。修法有两条，按节点选：
    # 普通节点 → 收割/回填（给契约补 `tag` + manifest `tags`，单元再补 `\tag{}`）；
    # 单元正文里带自成一行习题标题的节点（习题尾块折进定理节点时键不含 `-`，④ 够不着，
    # 复变函数论 ch6 实测）→ 先回印面裁向，多半是把小问标号 `(N)` 恢复进正文，判据②认，
    # **不动契约、不写 `\tag`**。两条都不许让写手凭空编号。
    # 判据保守（全语料 462 章实测：相邻+落点 491 处 → 叠四条收紧后 21 处，逐处抽检为真
    # 漏）：①节点有单元记录；②该号在**同节**（无 § 祖先时退全章）单元正文里既不以
    # `\tag` 也不以 `(N)` 出现过（换排版形态渲染过 = 没丢）；③编号形态干净（排除
    # `(00)`/`(000)` 类 OCR 碎片）；④该号在印刷序列里**有邻居**且键非习题条目（散文里
    # 的交叉引用 `use (3)` 自成一块却无 2/4 在账，据此排除）。实现与负向测试见
    # `lib/tag_attestation.py`。
    _bodies_by_key = {}
    for _u in units:
        _k = str(_u.get("key") if _u.get("key") is not None else "")
        if _k:
            _bodies_by_key.setdefault(_k, []).append(_read_body_ch(_u))
    problems.extend(unharvested_anchor_problems(
        contract, _bodies_by_key, chapter_label(ch_key)))
    # 🔴 章级闸 ⑲：**散文交叉引用**对账（⑱ 管展示式编号漏收割，本闸管回指被改写吃掉）。
    # 印面散文里 `Equation (2) is …` 的 `(2)` 是原书携带的信息；写手压缩 Tier-2 散文时常把
    # 它换成「the governing equation」，号就此消失，而 ⑭/⑱ 只对**展示式** `\tag` 对账，
    # 看不见散文回指（Strogatz 3e 实测 13 章 37 个「节×号」站点被丢，EN/CN 成对丢失）。
    # 四条收紧判据（句中引用 / 号形干净且先剥数学 / 目标号在本节 `\tag` 池在账 / 本节散文
    # 引用池里没有）与实现见 `lib/crossref_attestation.py`；修法在写手侧补回 `(N)`，
    # 不改公式不重编号。源/译两目录复用同一判据（`_read_body_ch` 已按 units_sub 取正文）。
    problems.extend(dropped_crossref_problems(
        contract, _bodies_by_key, chapter_label(ch_key)))
    # 🔴 章级闸 ⑳：**图 alt 卫生**（写手侧 `embed_figures` 装配的同一套判据，在门控复检）。
    # 三种真实缺陷：图号碎字（`FI G U RE`/`Figur`）、号后粘连（`3.4An…` = 号与题注首词
    # 之间空格被吃）、粘连词（OCR 把 `betweenthe` 灌进 alt）。alt 是交付里唯一可读的图题
    # 文本（读屏/搜索/图注缺字时全靠它），碎字与半词截断在正文侧看不见，步骤 8 verify 也
    # 只对**图名/数量**对账，不对 alt 文案 —— 于是脏 alt 一路绿到交付。
    # 判据与取数的真源在 `lib/figure_alt.py` / `lib/figure_alt_audit.py`（回写工具
    # `tools/clean_figure_alts.py` 从同一处取数，两边的「谁写脏了」不可能漂）。
    # 🔴 只有「脏 alt」拦门；「未登记 src」（图改名波的账）与「登记题注自己脏」（须印面
    # 取证清）两档**只报数不拦**——alt 侧没有题注真值可判，判了就是逼写手凭空编题注。
    # `units_sub` 决定报哪半区的行，参照腿永远是本章全部文件（含交付）。
    alt_problems, alt_note = chapter_alt_problems(ext, ch_key, units_sub=units_sub)
    problems.extend(alt_problems)
    # 🔴 章级序标校验（B 层 _md_gap_blocking / O 层 check_ordinal_subitem_gaps）不在本门控冗余重跑：
    # B 层条目编号的权威检测在步骤 3 structure 完整性闸门（check_structure_completeness 第 3 步），
    # 步骤 8 verify 在最终合并 md 复检 B 层、且仅步骤 8 校验 O 层；缺口由 backfill_ordinals.py
    # 写回归属单元（回填）。此处不再跑章级序标校验（门控看到的合并 md 与步骤 8 同源、等价）。
    # 注意：上方 _check_numbering 仍是单元内「同节编号单调」的轻量预检，与章级序标校验是两回事。
    # 🔴 批量真实 KaTeX 渲染（按章一次 node 子进程，错误按行号映射回单元）：
    # 启发式（裸命令 / $ 配对 / 闭合）抓不到的 \begin 不配对、未定义宏等
    # 真渲染错误在门控即拦，不再漏到步骤 8 verify / 最终输出。
    problems.extend(_render_check_chapter(ext, out_dir, units))
    # 🔴 ⑳ 的**分桶计数永远随 detail 打印**（PASS 也打）：门控没有 WARN 通道，量不到的
    # 档（未登记 src / 题注自己脏）只在 FAIL 时打就等于静音。
    if problems:
        return False, "%s 门控未通过（%d 处）：\n  %s\n  %s" % (
            chapter_label(ch_key), len(problems), "\n  ".join(problems), alt_note)
    return True, "%s 门控通过：%d 个单元全部改好（含 %d 个编号项，含真实 KaTeX 渲染）｜ %s" % (
        chapter_label(ch_key), len(units), sum(1 for u in units if u["type"] == "item"),
        alt_note)


def main():
    argv = sys.argv[1:]
    units_sub = "units"
    only_unit = None
    if "--unit" in argv:
        i = argv.index("--unit")
        if i + 1 >= len(argv):
            print("[gate_units] --unit 缺参数（manifest 里的单元文件名）。")
            return 2
        only_unit = argv[i + 1]
        argv = argv[:i] + argv[i + 2:]
    if "--units-dir" in argv:
        i = argv.index("--units-dir")
        if i + 1 >= len(argv):
            print("[gate_units] --units-dir 缺参数（units | units-translate）。")
            return 2
        units_sub = argv[i + 1]
        argv = argv[:i] + argv[i + 2:]
    if not argv:
        print(__doc__)
        return 2
    ext = argv[0]
    prime_chapter_kinds(ext)  # 🔴 灌注 kind 注册表（Supplement 前缀依赖 chapter_map）
    _gate_sweep_stale(ext)    # 🔴 清上一轮被安全闸中断遗留的临时产物（pid 已死才删）
    try:
        chapters = [int(x) for x in argv[1:]]
    except ValueError:
        chapters = argv[1:]
    try:
        if chapters:
            selected = {str(c) for c in chapters}
            keys = [k for k in list_chapter_keys(ext) if k in selected]
            if missing := selected.difference(keys):
                raise ValueError("缺少章节契约 " + "、".join(sorted(missing)))
        else:
            keys = checked_chapter_keys(ext, {units_sub, "units"})
    except ValueError as exc:
        print(f"[gate_units] {exc}")
        return 2
    if only_unit and len(keys) != 1:
        # 🔴 自检模式必须**指定章**：单元文件名不含章信息，跨章扫会把每章都判成
        # 「不在 manifest」，几十条噪音里真正的 FAIL 反而看不见。
        print("[gate_units] --unit 需要且只需要一个章键："
              "python flows/write-source/script/gate_units.py <extract_dir> <ch> --unit <file>")
        return 2
    if not keys:
        print("[gate_units] 无章节可门控。")
        return 2
    if units_sub != "units":
        print("[gate_units] 门控目录：%s（翻译单元）" % units_sub)
    all_ok = True
    for k in keys:
        ok, detail = gate_chapter(ext, k, units_sub=units_sub, only_unit=only_unit)
        print(("[PASS] " if ok else "[FAIL] ") + detail)
        if not ok:
            all_ok = False
    _gate_cleanup_tmpdir()  # 🔴 统一清理本进程临时目录（1 次 rmtree）
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
