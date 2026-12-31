# Sub-flow: write-source / structure（统一结构骨架 + 完整性闸门 / write-source 内强制生成）

> 统一模板：目的 / 前置 / 步骤 / 本阶段规则 / 出口 / 相关代码 / 子流程

## 目的
**统一结构骨架 / 写作契约 + verify 编号项基准**：structure 子流程按章产出分章契约 `ch{N}.json`（附录 `appendix{X}.json`，骨架与内容同文件），一次产出同时满足两类需求：

- **write-source 写作契约**：全书按章顺序的章节树，几节写几节、顺序照抄、每个编号项（定义/定理/例/…）必须落地、印刷标题进 `name`、练习全量纳入 `type:"exercise"`。
- **verify 编号项基准**：展平树、过滤 `type!="exercise"` 即得本书编号项 `key` 集合（data_provider 直接读此 JSON 作为编号项基准，不经抽取器，见 `verify/data_provider`）。

> 本文件是《结构契约 + verify 基准》的**唯一权威（SSOT）**。底层扫描/抽取（`scan_skeleton.py` / `extract_items*.py`）仅作为 `build_structure.py` 的内部依赖被调用；本阶段只跑 `build_structure.py` 产 JSON。

遇到跨页证明或续题时，检查新标题的实际纵坐标。若它落在页顶，而原页中部才出现节名或习题号，前一项的结尾可能被分给下一项。节头排序与正文归属共用 `build_structure._section_y`，折行标题必须同页、近邻且横向重叠。题号与题干、公式与证毕符可能被 OCR 读成多个轻微错行的块。定位测试见 [跨页和同行边界](script/tests/test_ocr_boundaries.py)。

## 前置
- 全书 `page_*.json` 已落盘且过 MM Repair（extract 主流程出口满足）。
- `verify_config.json` 已就绪（编号模式由 `ordinal` 自动判定；图检测是否完成不影响本产物）。

## 步骤（有序）

> 🔴 **第 1 步即产出含全部正文内容的完整契约**——`build_structure` 生成骨架后**立即**调 `build_chapter_contract` 挂入 description / proof / text / formula / image 内容块并写回同一文件，`ch{N}.json` 就是"整章信息的唯一载体"（`attach_content.py` 的 attach CLI 仅保留为全章重挂的**手动维护入口**，不在流程步骤内）。后续只剩校验与回填：**第 1 步生成完整契约 → 第 2 步 `section_continuity` 校验遗漏章节并回填 → 第 3 步 `item_numbering_integrity` 校验遗漏定义/定理/例等重要概念并回填 → 第 4 步「完整 + 连续」闸门复核**。
> 四步都必须在 **write-source 写书之前**完成，否则漏抓的编号项不会出现在总结 MD 里。
> 第 2 / 3 步都建议先 `--backfill` 之前的 dry-run 报告 review，确认 `readable` 项无误后再写回。

**第 1 步 · 生成完整契约（骨架 + 内容一步到位）**
```powershell
python flows/write-source/structure/script/build_structure <extract_dir>
# 不传 <ch> 即扫全部章；也可指定章：build_structure.py <extract_dir> 1 2 3
# 编号模式（三级/两级/en/vakil/ross/hum…）由 <extract_dir>/verify_config.json
# 的 ordinal 自动判定，无需 --scheme
```
按章产出完整契约 `ch{N}.json`（附录 `appendix{X}.json`）：`sub_sec` 内按章顺序**层级嵌套**全部章节（`1.2.1` 挂进 `1.2` 的 `sub_sec`、`1.2.1.1` 挂进 `1.2.1`，与原书标题层级同构）与条目，并携带**描述信息（章首序言 / 节导语 / 证明后尾随段落 → `description` 节点，与定理同级）+ 每个编号项 / 练习的文字、公式内容块 + 条目内证明（`proof` 子节点）+ 图片（`image` 路径）块**。要点：
- 🔴 与 MM Repair 同一硬闸：缺 `_extraction_done.json` 拒绝运行。
- **层级归属保真**：小节按 key 数字段嵌套；条目默认按其编号末段派生所属节，`verify_config.json` 置 `"chapter_scoped_items": true` 时（章内计数器书，如编著集 "Theorem 2.6" = 第2章第6个定理而非 §2.6 的条目）**只按页码就近归节**，禁止号→节绑定（否则条目错挂数字巧合节、B 层乱序）。
- 内容块自动处理：页眉 / 页脚 / 版权行 / 页码噪声过滤；行内公式（MFD `cls=0`）按 x 位置拼回宿主文本行恢复阅读序；行间公式同行右缘的编号 tag（`(2.17)` 独立文本块）挂到公式块 `tag` 键并从散文流剔除——**跨章守卫**：`formula.scope==2`（章级编号）且章键为数字/单字母时，候选 tag 首段（按 `.`/`-`/`–` 分割）若 ≠ 当前章号则**拒绝挂载**（如第 3 章页面上 OCR 碎片 `2-1`、跨章引用 `定理2.1` 不会被误挂成本章编号公式；`scope==3` 节级编号、`appendix` 等非数字章键不触发守卫）；条目 / 小节正文开头按序匹配契约 `name` 的归一化前缀时剥离印刷标题（宁重复不误删）；证明标记 / QED 识别失败不拆（宁整不碎）。
- 本步幂等：重跑即整章重建（内容随骨架重挂）。

**第 2 步 · 章节查漏 + 回填（复用 `section_continuity` / D 层）**
```powershell
python verify/script/check_structure_completeness.py <extract_dir> [ch ...]            # dry-run：只出报告
python verify/script/check_structure_completeness.py <extract_dir> [ch ...] --backfill  # 写回分章契约
```
- 章节完整性 → 复用公共子流程 `verify/section_continuity`（语义名 **section-continuity**，`check_d_layer`）的 raw 重扫能力（直接扫 `page_*.json`，独立于 `extract_items`）。
- 把分章契约派生出「合成 md」（`## §C.S` 标题）喂给 D 层，D 层比对「书中真值章节集」vs 契约，检出**遗漏章节**：内部洞（`continuity_sections`）+ 尾部缺节（`missing_sections`），回填分章契约的 `section` 节点。
- 🔴 **只校验章节级（level 2 = C.S）**：`book_structure` 建模 `chapter → section（递归嵌套子节）→ 条目`，D 层只取 `levels[2]`（level 1 = 章前缀、level 2 = 节），不查 subsection（否则会把每个 C.S-K 条目误报成「缺失 subsection」）。

**第 3 步 · 重要概念查漏 + 回填（复用 `item_numbering_integrity` / B 层）**
- 条目完整性 → 复用公共子流程 `verify/item_numbering_integrity`（语义名 **item-numbering-integrity**，B 层）的编号完整性逻辑。为避免与 verify 端（B 层读「已写好的 .md」）冲突，structure 阶段把契约派生出「合成 md」（非练习条目 → `**key Label**` 粗体头，按 `type` 反推标签，确保 B 层能解析）喂给 B 层，让其分组 / 编号 / ignore 逻辑校验条目连续性。
- 具体**回填**由「源条目集（`scan_raw_items` 跨校验：标题锚定、全方案 / 全类型，抓抽取器漏检）− 契约」的结构化差集驱动（保留 `scan_raw_items` 作为稳健源侧交叉校验），只回填**重要概念**（排除练习类）：
  - 🔴 **类型词形近补救**（单一真源 `lib/label_typo.py`，Apostol ch2 实测 2026-09-28）：印刷「Theorem 2.7」被 OCR 读成「Theorerm 2.7」时，按正字构造的类型词正则**整体失配** → 该条既不入契约也不在源侧候选，差集为空，闸门只剩 B 层「序列不连续」死锁，`manual_overrides` 之外无处可解。判据四重（宁缺毋滥）：块首 ≥5 字母纯字母词 / 非正字也非正字复数形 / 与词表**恰好一个**类型词编辑距离恰为 1 / 其后紧跟点分条目序标。**两侧必须共用**：`extract_items_en`（抽取器）与 `check_structure_completeness.scan_raw_items`（源侧查漏）都调 `label_typo_normalize`——只有校验侧有补救时，校验看得见而契约看不见，每轮重建都要重跑一次 `--backfill` 才绿，那是补数据不是根治。只替换块首一个词（偏移量不变），正文内容块仍逐字来自 `page_*.json`。判据测试 `flows/write-source/structure/script/tests/test_label_typo_extractor_rescue.py`（抽取器侧，含复数形/散文近似词/块中引用/无序标四条负向）+ `verify/script/tests/test_label_typo_source_scan.py`（源侧）。
  - `readable`（编号 / 标签 / 页码 / 标题都能从 OCR 干净取出）→ 脚本**自动回填**；
  - `reference`（块内命中强引用标记 see/refer to/cf./the following…，或数字前置三级无显式标签）→ **不**自动回填，交人工 / agent 复核（多半是引用而非定义）；
  - `needs_agent`（OCR 字母↔数字无法干净还原）→ 交 agent 凭读图 / 知识回填（沿用 `config/manual_overrides_chN` + `（OCR无法识别）`，见 `verify/missing_label_policy.md`）。
  - `shared_counter`（共享计数器书专属）：该编号已以**另一标签**落在契约里（契约 `评注4.2`，源侧又扫到 `Corollary 4.2 implies…`）。共享一个升序计数器时同号全书只出现一次，源侧这处必是交叉引用/折行续句 → 不回填、闸门不拦，仅留痕供复核（Han-Lin《Elliptic PDEs》ch4 实测）。
  - `section_title`（节题伪装）：数字前置方案（`*_nf`）把**小节标题行**读成条头——`5.1 Definition and basic properties of …` 的 label 是从标题首词抓来的伪「Definition 5.1」，而契约里同一序标本来就是 `section` 节点。判据：候选带 label 且 snippet 归一文本（剥开头数字、忽略大小写标点）与契约同序标小节标题互为前缀 → 不回填、闸门不拦，且**不喂给 B 层**（否则留下幻影尾号）（Apostol《Introduction to Analytic Number Theory》ch5 §5.1 实测；判据测试 `verify/script/tests/test_section_title_phantom.py`）。同号但文本不符的真条头仍 `readable`。整行**精确相等**不受前缀匹配的 8 字符下限约束（短节题「15.4 Example」归一后仅 `example`，Koopman ch15 p421 实测 2026-10-28）；短前缀（`example` ⊂ `examples and extensions…`）仍须 ≥8 字符且判 `readable`。
  - `type_shadow`（契约以无类型 `uncat` 节点承载该 canon，印刷类型词被 OCR 吞）、`suffix_confusion`（字母后缀序标被形近折成数字，`1b`→`18`；契约已持真身 `定理1b`）：同类幻影豁免，均不回填、不拦闸、不喂 B 层（Kreyszig ch4 / do Carmo ch5 实测）。

确认 `readable` 项无误后，**先备份再写回**：
```powershell
# 写回前建议备份（防止误填可秒回退）：
#   cp -r book_structure <备份目录>/
python verify/script/check_structure_completeness.py <extract_dir> [ch ...] --backfill
```
回填节点与第 1 步**逐字段一致**（`key` 三级=`C.S-N`、两级中文=`标签C.S`、两级英文=`标签 C.S`；
`type` 共用同一张 `_LABEL_TO_TYPE` 映射；`name = "key 印刷标题"`；`page_start/page_end = 页码`），
故 write-source / verify 可原样消费。🔴 **回填写回时同步重建该章内容**：树被原地修改后先 `clear_raw_recursive()` 丢过期保真视图，再 `build_chapter_contract` 幂等重挂（新回填条目同样获得 text/formula 内容块），写回单章文件——`ch{N}.json` 恒为完整契约。

**第 4 步 · 完整 + 连续 闸门（收尾保证）**
回填后**重跑第 2 / 第 3 步**，断言：遗漏章节 / 可读遗漏项 / B 层 `blocking`**全部归零**，保证 `book_structure` 既**完整**（无遗漏章节 / 无遗漏定义定理例）又**连续**（章节序列 / 条目编号无洞）。闸门结果在报告 `gate` 字段（`passed` / `residual_sections` / `residual_readable_items` / `residual_b_blocking` / `b_gap_ordinal_occupancy`）。只有 `gate.passed == true` 才允许进入 write-source 的单元拆分（步骤 4）。

- 🔴 **序标占用豁免**（`ordinal_occupancy_sets` + `occupied_ordinal`，Apostol ch7 / ch12 实测 2026-09-28）：B 层按**标签**分桶校连续，而两种真实印刷体例必然造出**假缺号**——① 同章多标签**共用一条计数器**（ch7 印 定理7.1-7.3、引理7.4-7.8、定理7.9-7.10：Theorem 桶的「缺号 4..8」其实由 Lemma 在账）；② 序标被**节标题**占用（ch12 印 §12.11，条目 12.10 → 12.12 是真印刷）。判据：该序标在契约**确有**另一节点（异标签条目 → `item` / section → `section`）**且**源侧差集在该序标**没有**报出 `readable` 遗漏。后半句是安全网：真漏抽的条头必先被 `scan_raw_items` 抓到 → `residual_readable_items` 非空 → 闸门照拦，所以本豁免只放过「书中本无此条」的体例。放过项**不静默**，全部登记 `gate.b_gap_ordinal_occupancy` 供复核——这是「账说了算」，取代 `ignore_chN` 的「人说了算」。判据测试 `verify/script/tests/test_ordinal_occupancy_gap.py`（含三级书不受影响 + readable 遗漏压过占用的负向）。

> 🔴 **顺序铁律**：第 1 → 2 → 3 → 4 步（含完整性闸门）必须在**write-source 单元拆分（步骤 4）**之前完成。回填后的编号项会作为「必须落地」节点出现在总结 MD；若先写书再回填，已写的 MD 会缺这些条目。B 层报「缺号」时**先查序标占用**（上一条：该号在契约另有账 = 共享计数器/节号占用，机械豁免），确属**作者跳号**（该序标全书无任何账，如 ch5 无 Theorem 5.1、ch20 无 Theorem 20.4/20.5）才按 verify 规则登记 `ignore_ch{N}.json` 豁免，**不得**为凑连续而编造条目。

## 源侧完整性校验与回填（写书前兜底）

### 动机
`build_structure` 本身只做「抽取 + 合并」，**不内嵌源侧缺口恢复**（源侧缺口恢复由校验层负责；抽取器只负责把 raw 条目抓出来）。
若只靠抽取器，漏抓的定义/定理/例会安静地缺进 JSON；非三级书不在 structure 阶段做源侧查漏。
本步骤在「写书之前」调用校验层的源侧重完整性工具（`verify/script/check_structure_completeness.py`，复用 `section_continuity` 公共子流程 + 独立标题锚定扫描），把查漏从
「写完 MD 才发现」提前到「抽完即查、源侧兜底」。

### 复用的公共校验能力
章节 / 条目完整性均复用 verify 的 `section_continuity`（D 层）与 `item_numbering_integrity`（B 层）公共能力（语义名 **section-continuity** / **item-numbering-integrity**）——本阶段只把 `book_structure` 派生「合成 md」喂入，不另立评判逻辑。具体 raw 重扫方式、levels 取值、合成 md 格式与回填状态分流见 **§步骤 第 2 / 3 步**，此处不重复逐步行文。

### 比对与混合回填
比对「书中真值集」vs 分章契约得到遗漏清单，按 `readable` / `reference` / `needs_agent` 三态分流回填（状态定义、回填节点字段约束与 §步骤 第 3 步**逐字段一致**，均见 **§步骤 第 3 步**，此处不重复）。回填写回命令与闸门判定见 **§步骤 第 2 / 4 步**。

### 健壮性要点
- **多位数章节号**（ch10 / ch11 …）已支持：数字串按 OCR 容错（`A→4, B→8, O→0, S→5 …`）整段归一，避免单字符捕获导致漏扫整章。
- **两级数字前置无标签**的匹配（大概率是章节号，如 `10.2`）直接丢弃，避免把章节当条目录入。
- 章节查漏复用 `section_continuity` 公共能力，与 verify 端同源。
- 🔴 **页眉带复本不得当习题区信号**（`scan_skeleton.is_running_head` / `page_x_extent`，Apostol 实测 2026-09-28）：印刷把当前习题块标题**作为页眉**重复印在每页页首**右侧**（p155 页眉 "Exercises for Chapter 7" x0=721 y=59，而正文左边界 x0≈71、正文起始 y≈155）。判据两条同时成立：块顶 `y < _HEAD_BAND_Y(100)` 且 块首 `x0 > 本页左边界 + 1/4 页宽跨度`。三处消费方共用它——① `scan_skeleton` 习题区闩锁（页眉抢先解锁会吞同页其后正文条目），② `build_structure._exercise_region_start`（ITEM 剔除区界），③ `_exercise_block_pos` / `_chapter_end_exercise_start`（章末集中块锚点）；缺 poly 时一律 fail-open（宁闩不漏）。判据测试 `flows/write-source/structure/script/tests/test_bare_chapter_exercises.py`。
- **章末集中习题按裸单号印刷**的书（Apostol「1. Prove that…」「2. …」）由 `scan_skeleton.STICKY_EXER_BARE` 收录：仅在闩锁已开时接受**严格 +1 递增**的 `N.` / `N)` 行（首字母大写或 `(` 起头），且与三段题号（`7.1` 形态）共存时**点分形态胜出**（仲裁丢弃裸号行），避免正文公式碎片（"1 = A(k)…"）被当习题。

### 产物
`<extract_dir>/completeness_reports/ch<N>_completeness_report.json`（附录章 `appendix<X>_completeness_report.json`，文件名段 = `chapter_label`），含：
`contract_items / raw_items_scanned / raw_sections_present / missing_sections /
missing_items[{key,label,page,snippet,canon,has_label,status}] / backfilled_items / backfilled_sections /
section_detail{continuity,tail} / b_layer{blocking,b_gap_warnings,b_tail_warnings} /
gate{passed,residual_sections,residual_readable_items,residual_b_blocking}`。
先 review 报告（dry-run），确认 `readable` 项无误后再 `--backfill` 写回；写回后**第 4 步闸门**
（`gate.passed == true`）才允许进入 write-source。

## 节点 Schema
```jsonc
{
  "key": "1.1-1",        // 书原生编号（语言无关）：三级 "1.1-1" / en "定义 1.2" /
                        //   vakil "1.2.1" / 练习 "1.2.A" / 章节 "1.1" / 章 "1"
  "type": "definition", // chapter | section | definition | theorem | lemma |
                        //   corollary | proposition | example | exercise | remark | uncat
  "name": "1.1-1 Definition (Metric space, metric).",  // 带序标的纯标题，不含正文
  "page_start": 18,
  "page_end": 18,       // 叶子 == page_start；容器取末代子孙页
  "sub_sec": [ /* 仅 chapter / section 含此键，递归同结构 */ ]
}
```
- **顶层即该章 `chapter` 节点（无书根包装）**；书根仅由 `BookStructure.load` 聚合各分章文件时在内存构造（`key=-1, type=-1`）。整书单文件 `book_structure.json` 不是合法产物、不被读取。
- **`name` 带序标**：序标位置随书（前/后皆可），与原文一致；只含标题不含正文内容。
- **练习全量纳入** `type:"exercise"`（verify 展平取 key 集时过滤掉即可，不强制写作落地）。
- **`page_end`**：叶子 `== page_start`；容器（chapter/section）取**末代子孙页**。

### 内容块与派生节点（第 1 步随契约产出，仅分章内容契约）

分章文件顶层即该章 `chapter` 节点；其 `sub_sec`（含章 / 节的 `sub_sec`）在**文档顺序**下混合四类元素：① 结构节点、② `description` 节点（描述信息，与定理同级）、③ `proof` 节点（证明，条目子节点）、④ 内容块（`text` / `formula`+`display` / `image`）。

> 🔴 **节点与内容块的完整 Schema、实书样例、字段语义（`line_start` / `indent` / `display` 等）的 SSOT 见 [`data/book_structure/book_structure.md`](../../../data/book_structure/book_structure.md) §2–§5**——本节只承载产出规则与流程语义，不重复 schema。

- **产生规则**：章 / 节的描述散文聚合为 `description` 节点置于各自 `sub_sec` 最前；条目正文内容块与 `proof` 子节点按陈述 → 证明的阅读序挂在条目节点 `sub_sec`；条目末个 proof 之后的尾随散文聚合为与该条目**同级**的 description 节点（插在其后）。
- 🔴 **无序号节末标题登记为有名 description 节点**（`attach_content`，2026-10-20 Lehmann《Elements of Large-Sample Theory》根治）：印面每节/每章末尾独占一行的 `Summary` / `Summing Up` / `Overview` / `Review` / `Conclusions` / `Discussion` / `Recapitulation` / `Perspectives`（**大写起首、结尾无句号**，可带尾随 `:`）是**小结的标题**，其下散文（Lehmann 是编号要点列表）需要一个带标题的落点，否则草稿渲染成散文里一句光秃秃的 `Summary`，标题语义只能靠写源阶段的 agent 手工重建。两层缺一层都不成立，实测（Lehmann 43 处）：
  1. **家具层**（`_filter_noise`）：该词每节重印一遍，落在页首/页尾绝对边带时会被「边带重复文本 = 页眉/页脚家具」规则整章删掉——Lehmann 8 章里 7 章的 `Summary` 全灭（ch1 6/6、ch7 8/8），只剩正文带里的 7 处幸存。**判据不新建第二套页眉规则**，复用 `scan_skeleton.is_running_head`（页首带 **且** 明显右移）：命中页眉带 ⇒ 照旧当家具删，正文带 ⇒ 豁免保留。豁免本身**故意比登记判据宽**（只看整块匹配词族，不卡词形也不卡 `line_start`）——宽出来的块只是「留在内容流里当正文」，既不会丢内容也不会假登记。词表只收「节末/章末概述」词族，🔴 不收 `Remark` / `Note` / `Comment` / `Proof`（定理环境名同样居中独占一行，收进来＝把条目当节标题）。
  2. **登记层**（pass 1 / pass 2）：`_lift_head_word`（词在桶首 → 剥出标题词作节点 `name`）+ `_cut_at_tail_head`（词在桶**中间**，锚点分派无上界时相邻节的小结与上一条目尾料同桶 → 从词处切成两段，前段照旧、后段以该词为桶首再登记）；`fill()` 按桶依次 `_emit`，`D{n}` 仍严格按文档序递增。**只在剥掉标题后仍有正文时**才建节点（光一个标题词 = 印面没有小结内容，不建幻影节点）。`name` 随单元记录进 `manifest.json`，渲染见 `render_draft._emit_desc_node`（独立粗体标题行 `**Summary**`）。
  - **跨书只读普查校准**（探针落该书 `_extract/_errata/`，**只在内存重算契约、绝不写盘**）：
    · 早期严格普查（`census_summary_heads_corpus.py`，57 书）：符合「整块=词 + 正文页窗 + **明显偏离正文左缘** + 其下有长正文」的候选 47 处，**修复前登记数 0** ⇒ 是漏识不是「别的书没有」。
    · 最终判据比它宽（不要求偏离左缘，只要求不在页眉带），故另跑**词形分档普查**（`probe_tail_head_form_breakdown.py`）：全库候选 63 处 = `大写起首 + 无句号` **59**（Lehmann 43 / Ross《A First Course in Probability》10 = 章末要点回顾真标题，印在正文带 / Strogatz 6）+ `小写起首 + 句号` **4**（Apostol p141、Rosen p176 ×2、Humphreys p43）。后者逐页看上下文（`probe_tail_head_page_context.py`）确认全是**段落折行的最后一行**恰好只剩该词（`…some of the` / `discussion.`、`…in light` / `summary.`、`…the desired` / `conclusion.`）⇒ 判据收到「大写起首 + 无句号」一档：真形态 **59 处全部仍然命中**（其中 Strogatz 6 处随后由判据 1 的页眉带家具规则单独删除 ⇒ 实际登记 53 = Lehmann 43 + Ross 10），已知假阳 4 处全灭；全库 `Summary.`（大写带句号）与 `summary`（小写无句号）零出现，**放宽须再普查**。
    · 假阳侧另有 Strogatz 6 处：印面判定为**偶数页页眉**（同行右侧书码）与章首标题，正是判据 1 的页眉带分支 ⇒ 继续当家具删除，登记数 0（`probe_tail_head_truth_check.py` 复核）。
    · 守恒对账（`probe_isolation_coverage.py` 派到 12 本被标记书，`_run_coverage_all.py --part I --nparts 4`）：**🔴 异常块 0 / 全 12 书**（标题词块允许从内容流剥进 `name`，其余一块不少）。
  - **判据测试**：`flows/write-source/structure/script/tests/test_standalone_tail_head_registration.py`（19 项：词族正例 / 词形档负例（折行尾行）/ 整句不是标题 / 环境名不收录 / 非 `line_start` 不算 / 家具豁免正反例（含「豁免故意比登记宽」）/ 页眉带共用 `is_running_head` / 桶首登记与桶中间切开）+ 下游两层 `flows/write-source/script/tests/test_render_named_description_unit.py`（6 项：有名 → 独立粗体标题行、无名照旧纯段落、run-in 不提升、门控 #11c/#23 不得把契约来的标题当私造，反向确证真 `##` 私造标题照拦）。词表按普查实测形态收紧（`Summing` 与 `Up` 之间只允许空白），无空格的 `Summing-up` 库里零出现。
  - 🔴 **不动已收官书的契约**：本节改的是 `attach_content` 产出逻辑，只对**新构建 / 重跑 structure 的章**生效；已交付书的 `ch{N}.json` 与 DONE 单元一律不重建（重建会作废单元）。
    · 顺带一条**既有现象**（改版必然，非本次引入）：用当前管线对**已交付契约**重跑步骤 4 闸门必然报过期——Lehmann 实测 `check_content_completeness.check_chapter` 内存复算 = 7 章全 FAIL、缺块 110 / 多块 2（缺块以公式块为主，来自本任务系列先前的锚点/页眉带改版；闸门每章只样列 12 行，未逐类拆分计数）。所以**交付书禁止重跑 structure/draft 两步**（`flow_runner audit` 只复演产物在位、不重算契约，不受影响）。
- **proof 拆分**：证明标记（`PROOF` / `Proof` / `Solution` / `证明` / `证：` / `解：`，块首匹配；中文与陈述同行被 OCR 合并时按句末标点 + 「证」边界内联拆分）开启，至 QED（`口` / `□` / `∎` / `证毕` / `Q.E.D.` / 纯 `\square` 型公式）或块流末尾收束；识别失败**不拆**（宁整不碎）；练习（exercise）的「证明：…」属题干任务不拆。
- **🔴 断块交叉引用幻影守卫（`extract_items_en3.py`，2026-09-22 Katok 实测）**：三级英文书 `Label C.S.N` 条头判据「块首锚定 + 号后句点/大写」在 OCR 把一句拆成两块时会误升**句中交叉引用**为**同号重复条目**，产幻影节点（真条头在别处已抽到，`dedup_items` 因两现文本不同而全保留）。两种形态与对策：(1) **跨块连字拼接的无连字符分支**——上块尾恰为完整标签词、下块以裸号起（`…as in Lemma` + `2.4.7. If f is close…` 拼成幻影 `Lemma 2.4.7`，与 p94 真条头同号二现）；仅当上块该词之前的文本**为空或以句读终止**（`. : ; 。 ： ! ?`）才允许无连字符拼接，句中尾（`…as in`）拒绝（连字符断词 `Proposi-`+`tion` 分支不受限）。(2) **块首回指**——交叉引用标签词正落在新块块首（`…the assertion of` | `Proposition 2.1.3. Then…`）；`_emit` 内若匹配在真块首、上一块**明显停在句中**（末字符为小写字母/逗号）且该 key **本章已首次抽到**，判为回指丢弃。判据保守：真·首现条头 key 未见过、合法同号重印通常起于句读边界，均不受影响。全书 22 章回归：0 全量丢失、0 新增、14 处 `2→1` 去幻影且保留的皆为真陈述页。
- **图片**：取自 `figure_index.json`（page/bbox 并入阅读序，路径**相对书根**）；无图管线则零图片块；渲染按原嵌图格式（flex div + `<img>`），**无单独嵌图步骤**。
- **已知近似（调整步骤兜底）**：无证明条目之后的游离段落仍留在该条目正文内（无边界信号不做切分）；证明无 QED 收尾时收束到该条目块流末尾（可能并入条目后段讨论，调整时拆出）；OCR 文本行与其行内公式的校正 latex 天然并存（内容重复，调整时保留公式、清理乱码）；图注文字 / 证明结尾框等残余噪声由调整清理。
- **完整性闸门**：由 `verify/script/check_content_completeness.py` 校验（确定性复算比对 + 图片独立真值 + 证明覆盖审计），在 write-source 步骤 4（拆分单元）前执行，FAIL 严禁拆分。
- 消费方：`flows/write-source/script/split_draft_units.py`（拆出每 item 一单元目录，渲染复用 `render_draft.py` 纯函数）；`_is_block` 判定与派生节点指纹排除见 `attach_content.py`。

## 构建逻辑（与 `verify/data_provider` 同一套抽取分派）
1. **章节骨架**优先来自 `scan_skeleton` 的 `SEC` 扫描（含印刷标题）；当某方案 `SEC` 捕获不全（en 两级、vakil）时，用「条目键派生章节号」补齐缺失章节。
   - 🔴 **印刷节头跨行（悬挂续行）必须并回标题**：扫描件把一行排不下的节头断成两块（`3.2 The big oh notation.` / `Asymptotic equality of` / 后续块回到节头左边界），只取首块 → 契约节名丢尾巴，最终 md 的 `## §N.M` 标题不完整；而**奇数页页眉印的是完整标题**，内容完整性闸门 ②c 会把页眉判成「丢失正文块」双重报错。判据 = `scan_skeleton.heading_continuation`（几何：续行块左移 ≥30 且比节头块窄、行距 8–72、第三块**回到节头左边界**且比续行宽——段落缩进/正文行不会回到左边界，故不会把正文首行误并进标题；文本：≤60 字符、句末无标点、非数字/非 `Word 9` 形、不是另一个节头）。实测 Apostol《Introduction to Analytic Number Theory》6 章（p65/p159/p177 同型）。判据测试 `flows/write-source/structure/script/tests/test_heading_continuation.py`（16 项，含真页几何正例 + 单页/双页端到端 `scan()` + 缩进正文/条目头/裸单号/段落间距等负例）。
2. **条目节点权威来自抽取器**（`extract_items` / `extract_items_en` / `extract_items_vakil` / `extract_items_ross` / `extract_items_hum` 等，按 `ordinal` 选路，与 data_provider 一致），`label → type`：
   `定义→definition`、`定理→theorem`、`引理→lemma`、`推论→corollary`、`命题→proposition`、`例→example`、`评注/注→remark`、`uncat→uncat`。**抽取器里的 `练习/习题` 类键被排除**（练习只来自下一步的 `EXER`）。
3. **练习来自 `scan_skeleton` 的 `EXER` 扫描**（统一来源），与条目分开，避免重复计数。
4. **挂接**：每个条目/练习优先按「派生章节号命中」挂到对应 section；命中失败则按**页码归最近 SEC**。`verify_config.json` 置 `"chapter_scoped_items": true`（章内计数器书）时一律页码归节。section 的 `page_start = 子项最小页`、`page_end = 末代子孙页`（叶子 `== start`）。产出前按 key 数字段**层级嵌套**（`1.2.1` → `1.2.sub_sec`）并重排为文档序。

## 本阶段规则（🔴 内联）
- **JSON 是契约，不是参考**：
  - 有几个 `section` 就必须写几节 `## §N.M`（原书小节**带序标**时），顺序照抄，一个不能少、不能颠倒；原书小节**无序号标**时写 `## § <标题>`（数字留空，仅保留 `§`，详见 `docs/writing-rules.md`「小节序标必须尊重原书」），并须在 `verify_config.json` 的 `section_types` 里把**章层级与小节层级都写为 `0`**（如 Silverman `"section_types": [0, 0]`，第一个 `0`=章层级、第二个 `0`=小节层级，对应 `type 0` / `depth 0`；单层级无序号标书才用 `[0]`）；
  - 每个非 `exercise` 节点都必须在总结里落地；`exercise` 按习题收录规则处理（穿插习题原位保留，章末整块习题省略），故不强制落地；
  - 节点 `name` 的印刷标题必须写进条目标签，不得丢弃；
  - JSON 里没有的编号，不许出现在总结里（无中生有）。
- **不能只靠抽取器的裸键**：它不含节标题 / 练习 / 印刷标题；只拿它写作必然漏节、乱序、丢标题。统一消费本 JSON。
- **写完后自查**：非 exercise 的 `section` 数应等于总结 `## §` 标题数（`section_types` 含 `0` 时按位置/数量对齐，允许 md 小节多于契约未记的小节）；非 exercise 节点 `key` 集合应与总结编号一致。

## 出口条件
- 出口：全部章的**完整契约** `ch{N}.json` / `appendix{X}.json` 已生成（第 1 步：骨架 + description / proof / 内容块一步到位；章节按层级嵌套），且第 2–4 步查漏回填闸门通过（回填后内容同步重建）。分章契约作为 write-source 的写作契约、verify 的编号项基准与单元拆分（`split_draft_units`）输入采用。

## 已知局限（实现层，非契约缺陷）
- **en 两级（ordinal=4）章节检测为近似**：skeleton 的 `SEC` 行对部分 en 书乱匹配，章节号由条目键派生，可能多出空章节（条目仍正确捕获、按序归位）。写章时以「派生章节 + 源书实际节标题」为准。
- **非标准编号书（如中文散文式「第一章…、1中导出…」）可能抽不到条目**：属该书既有局限（正则未覆盖），JSON 退化为空章节节点，不崩溃。
- **配置错配书**（如 `language=cn` 但正文为英文的 Evans）：cn 解析器抓不到章节标题，section `name` 缺标题（仅派生章节号），结构/条目仍正确。

## 相关代码（路径相对 skill 根目录）
- `flows/write-source/structure/script/build_structure`：统一结构 + 内容契约生成（本子流程；第 1 步一步产出完整契约）。
- `flows/write-source/structure/script/attach_content`：`build_chapter_contract` 内容挂载实现（由 build_structure 与 completeness 回填共用；`attach()` CLI 仅作全章重挂的手动维护入口）。
- `flows/write-source/structure/script/scan_skeleton`：`SEC` / `EXER` 扫描（被 build_structure 调用）。
- `flows/write-source/structure/script/extract_items` + 变体（`_en` / `_gm` / `_vakil` 等）：编号项抽取（被 build_structure 按 `ordinal` 调用）。

## 子流程
无（`scan_skeleton` 与 `extract_items*` 为 build_structure 的内部依赖模块，不单独作为子流程）。
