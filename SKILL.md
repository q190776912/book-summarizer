---
name: book-summarizer
description: "Summarizes a textbook (local PDF or knowledge base) into chapter-by-chapter markdown notes: numbered definitions/theorems/examples, proof sketches, KaTeX. Language: CN book→CN only; EN book→CN+EN; other→original+CN+EN. HARD REQUIREMENTS: (0) never copy OCR formulas directly — correct+rewrite; (1) no mojibake; (2) include ALL labeled/bare-numbered items and examples; (3) bold inline labels, not ### headings. CN version annotates key terms with (English) from source text when available."
---

# Book Summarizer

把一本教材转化成逐章结构化 markdown 总结（定义 / 定理 / 例题 + 证明梗概 + KaTeX），用于复习、参考或间隔重复。

## When to Use

用户想要：
- 把本地 PDF 教材总结成逐章笔记
- 从知识库中的书生成结构化 markdown（定义 / 定理 / 证明）
- 产出 KaTeX 友好的数学笔记

## 目录结构（书目录契约）

```
<corpus_root>\<书名>\       ← 每个书一个文件夹（corpus_root 见 user_config.json / README 配置章节）
  ├─ <书名>.pdf            ← 源 PDF（必须在此专属目录内，保留原名）
  ├─ _extract\              ← 提取目录：所有后台数据（page_*.json / chapter_map.json / figure_* / _mm_repair/）
  │   └─ book_structure\    ← 内容化分章契约 ch{N}.json（附录 appendix{X}.json）+ units\ch{N}\（附录 units\appendix{X}\）每 item 一单元的拆分目录（write-source 步骤 4）
  ├─ 第1章_章名.md           ← 中文版
  ├─ Chapter1_Name.md       ← 英文版（仅英文/他语种书时有）
  └─ ...
```

> **附录命名总则（全局）**：附录的一切随章命名一律用 `appendix{X}`（X=A..Z，取自 chapter_map 字母章键），**"ch" 只属于数字章**——分章契约 `appendix{X}.json`、单元目录 `units\appendix{X}\` / `units-translate\appendix{X}\`、完整性报告 `appendix{X}_completeness_report.json`、随章侧车文件 `ignore_appendix{X}.json` / `manual_overrides_appendix{X}.json`、图像基名 `appendix{X}_fig*.png`、日志/报告显示标签亦为 `appendix{X}`（`lib` 级判据 = `data/book_structure/book_structure.py` 的 `chapter_label`，与 `chapter_json_name` / `unit_dir_name` 同源）。原书后部附录（结构契约章节点 `name` 含 `Appendix X`，或章键为字母）最终 md 按附录命名——英文 `AppendixX_Name.md`、中文 `附录X_中文名.md`（Name 取自契约章名，不重排号）；`chapter_md_groups` / flow 物理证据均已识别该形态。**无编号附录（有序标缺失，禁止伪造）**：原书附录若**没有印刷序标**（既非 `Appendix A` 也非数字号），**严禁**按「第 N 节」补一个伪造的数字序标（如把它登记成 `ch7` / `appendix7` / `附录7`）。正确做法：chapter_map 里该章**键直接写 `appendix`**（`kind=2`，`num`/键 = `"appendix"`，`name` 只放裸标题如 `附录`）——命名 SSOT `chapter_ordinal` 见「键 == 前缀词」即把序标归**空**，于是契约 `appendix.json`、单元目录 `units\appendix\`、标签 `appendix`、H1 `# 附录`、最终 md `附录.md`（英文书 `Appendix.md`）一律退回**裸名**，不带任何序标；判据与字母附录/数字章同源（`data/book_structure/book_structure.py`）。补篇无号同理写键 `supplement`。内部标题体系照旧用原书序标（如 `## §A.1`、`**Proposition A.1**`；无号附录正文直接用 `**定理 N**` 等原书条目号，不冠章号）。🔴 **本条已有机械闸，不再靠人记得住文档**：`lib/appendix_ordinal.py` 接在 `config/verify_config/make_config.py`（chapter_map 最早消费点）fail-closed——附录/补篇的**阿拉伯数字序标**必须能在「该章页窗 + 前置目录区」的印刷文字层里找到「附录/补篇词 + 该数字」相邻共现的证据，取不到即拒绝生成配置（成因实测：印面裸标题 `Algebraic Appendix` 被顺着正文章号登记成 ch5，整条链长出 `appendix5.json` / `units/appendix5/` / `附录5_*.md` 假号）。只判数字序标，字母/罗马一律放过（跨书普查 51 书 / 41 章证明数字侧零假阳）。命名侧同源判据：`render_draft._chapter_heading` 与 `merge_units._final_md_name` 对裸名附录**不得**从标题首词猜序标（实测 `Algebraic Appendix` 曾被切成 `# Appendix Algebraic: Appendix` / `AppendixAlgebraic_Appendix.md`；判据测试 `flows/write-source/script/tests/test_bare_appendix_heading_and_md_name.py`、闸测试 `lib/tests/test_appendix_ordinal_evidence.py`）。

> **上下册 / 多册书**：PDF 与总结 md 均留在书级目录（`<书名>.pdf` 保持原位**原名不动**）；`_extract\` 内按册分子目录（`_extract\上册\`、`_extract\下册\`），各册提取数据（page_*.json / chapter_map.json / figure_* / _mm_repair/ 及 flow 账本 `.flow_gate.json`）落在对应册目录，由流水线 `--extract-dir` 指定（见 `flows/extract/extract.md` 分支 D）。**内容化分章契约、完整性报告、ignore 文件统一存放在 `_extract\book_structure\`（唯一位置），不再按册分散**——多册书的后续子流程均以 `<书目录>/_extract` 为 extract_dir 操作，flow_runner 自动汇总各册数据。

> **临时文件隔离**：Agent 生成的所有临时脚本 / 日志必须放入 `_extract\`；根目录只允许 `.pdf`、`.md`、`_extract\` 三类。

## 首次使用配置（前置，prep 之前）

机器特定路径集中在 **skill 根目录 `user_config.json`**（gitignored，不随仓库上传；加载优先级：`BKS_*` env > `user_config.json` > 代码内置默认值；`lib/user_config.py` 统一读取，权重子路径由 `model_root` 派生，无需手配）。**首次使用（`user_config.json` 缺失或依赖路径失效）时，Agent 必须走下面流程，禁止静默使用内置默认值开工**：

1. 跑 `python lib/user_config.py status`，读 JSON 的 `resolved`（各键 `exists` 真假）与 `missing`（含 `default` / `discovered` 候选）。
2. 依赖探测：`missing` 为空 → 直接开工；非空 → 逐项**向用户提问**，顺序：先给 `discovered` 自动探测结果与内置 `default` 作选项 → 用户选已有目录或填新路径。
3. 依赖确实不存在（用户回答"没有"）→ **询问是否安装**：是 → 按 [`flows/prep/ref/environment.md`](flows/prep/ref/environment.md) 引导安装（conda 环境 + ModelScope 权重 + cudnn 对齐）；否 → 停在 prep，不强行继续。
4. 确认后把最终值写入 `user_config.json`（UTF-8），再进 prep。

> env 覆盖 `BKS_CORPUS_ROOT` / `BKS_MODEL_ROOT` / `BKS_CONDA_ENV_NAME` / `BKS_CONDA_ENV_PATH` / `BKS_PADDLEOCR_CACHE` 仅供脚本直调场景，交互式首次配置以写 `user_config.json` 为准。

## 主流程（Stage 0 → 2，唯一主干）

> 每个阶段是一个独立 `flows/<name>/<name>.md`（统一模板：目的 / 前置 / 步骤 / 本阶段规则 / 出口 / 相关代码 / 子流程）。点开链接看该阶段的完整规则与命令。通用校验 `verify` 是**顶层公用文档**（与 `flows` 并行，路径 `verify`），被 `write-source`（最终校验步骤 8；步骤 4 另有内容完整性闸门脚本）复用，不属于某个流程阶段。

| Stage | 流程 | 一句话 | 关键约束 |
|-------|------|--------|---------|
| 0 | [`prep`](flows/prep/prep.md) | 环境检查（conda pdfextract + torch CUDA） | — |
| 1 | [`extract`](flows/extract/extract.md) | 归位 PDF + 启动**后台**文本提取 + 轮询做 MM Repair，以 `_extraction_done.json` 收尾 | 防停滞（extract 规则1）；多册书逐册串行（extract 规则2）；视觉识别询问式全书一次（extract 规则3）；**MM Repair 门（extract/mm_repair 流程 规则1）** |
| 2 | [`write-source`](flows/write-source/write-source.md) | 步骤 1 **config 子流程**（chapter_map + `verify_config.json`）→ 步骤 2 **figure_detection 子流程**（图检测+分配）→ 步骤 3 **structure 子流程**（`build_structure` 按章**一步产出含内容的完整契约** `ch{N}.json`（层级嵌套小节 + description/proof/text/formula含tag/image 内容块）+ 🔴 章节/条目完整性查漏回填闸门，`gate.passed` 才放行；回填后自动重建该章内容）→ 步骤 4 **拆分单元**（纯脚本：内容完整性闸门 `check_content_completeness` + `split_draft_units` 拆出 `units/ch{N}/`（附录 `units/appendix{X}/`）每 item 一单元目录）→ 步骤 5 **逐个按写作要求改好（agent 核心步）+ 强制门控**（agent **逐个改好每个单元**：写作要求全部在此落实（公式重写 / Tier 压缩 / 格式），并把首行 DRAFT→DONE → 🔴 `gate_units` 强制门控：每单元存在+DONE+**单元级质量校验通过**（公式闭合 / 围栏形态（单行 `$$` 块 / 缺空行·空 `>` 行 / `\tag` 出块外）/ 无裸命令·裸 Unicode 字符·裸箭头（数学必须 KaTeX）/ 结构标签 / 块引用结构（嵌套 `> >`、例/证明断裂、`>` 块无标签或标签未包 `>`、列表后无空行、连续空 `>` 行，复用 verify F/H 层单元可查项（含 F 层规则17 例块边界 `ex_bq_scope`））/ 无 OCR 残留 + 内容审阅残留（QED 框「口」/ 乱码重复片段 / 编码损坏 / 单元内私造标题 / `@@ARRAY@@` 类占位符残留 / 空 `$$…$$` 展示块——后两条对 `section`/`chapter` 标头单元也跑）/ **首行标记 ↔ 本侧 manifest 记录逐字对账**（`lib/unit_markers.marker_manifest_mismatch`，与步骤 6 的 parity 判据 12 同源；此前只有 parity 比这一对，写源期人工截断 `name=` 能一路绿到翻译阶段，中文书则永不暴露；复位用 `tools/sync_translate_markers.py`——它按**契约**对 `id/type/key/name` 逐字段双侧裁定，登记处才是错的一侧时拒绝写盘并提示先修 manifest；脱账的机械成因之一是整文件格式重写工具（`tools/_wrap_raw_math.py` / `tools/normalize_math_cli.py`）把首行 `name=` 里的裸 Unicode 包成 `$\in$`，现二者经 `lib.unit_markers.outside_marker` 跳过首行）/ **契约 tag 对账**（缺编号公式 = 漏写、多出 = 编造，均不通过）/ **契约 ↔ manifest 双向对账 + 标签须契约在账**（正向 = tag/图片对账；反向章级闸 ⑩ = `unit_node_entries` 真值，契约里每个应成单元的节点都须有单元记录，按「习题 / 结果项」分桶 + `sec_ordinals` 序标归一比较，漏记录 = 该条内容 merge 后整条消失；质量校验第 23 项 = 行首粗体头 `**2.4.3.**` / `**Exercise 13.3.3\***` / `**习题 13.3.3**` 里的三级序标必须是契约键（`chapter_ordinals` 真值），拦「OCR 把跨节习题整段挂成 description → 单元有题面而契约无条目」）/ **契约图片对账 + 空正文闸 + 章级图片覆盖**（manifest 按契约节点写入 `images`/`content`：缺图 = 内容丢失、多图 = 编造/错位；契约节点有内容块而正文清空 = 不通过，幻影节点 content=0 允许空；契约任一图全无单元嵌入或单元嵌契约外图 = 章级 FAIL，`unnamed` 占位图与同章标号图别名配对）+ **真实 KaTeX 渲染**（按章批量，错误映射回单元），判断标准是「写对」而非「重写」，**校验执行失败 = 不通过（fail-closed）**）才 exit 0（每个 item 都不漏））→ 步骤 6 **逐单元翻译**（仅英文书；`init_translate_units` 初始化清单（元数据+src_hash，不复制正文）→ agent 逐个看一个源单元生成一个翻译单元 `units-translate/ch{N}/`（附录 `units-translate/appendix{X}/`）（DONE）→ 双重门控 `gate_units --units-dir units-translate`（🔴 翻译前置硬闸：先重跑源章门控，源单元未全部修正完成即拒绝——源先于译，防译文基于旧源作废）+ `check_translate_parity` 1:1 同构闸（🔴 src_hash 漂移/快照缺失均 FAIL；🔴 单元**按 `file` 配对**而非按 manifest 下标 zip，顺序分叉本身单列一条 FAIL））→ 步骤 7 **拼接**（`merge_units --all` 纯脚本机械执行，一次拼源+译两组 `ChapterN_*.md` / `第N章_*.md` 并按 V-F 重建 `---` 分隔线，**无 agent 参与**；🔴 拼接后合并形态章 md >60000 字符必须随即跑 `tools/split_chapters.py` 按节拆分，否则 `merge_all` 证据复核硬拒 mark（规则3 机械闸）；🔴 落账证据强制「逐单元改好+门控通过」+ 契约骨架节/编号项在位，脱离单元 = mark 硬拒）→ 步骤 8 批量校验至 PASS（一次覆盖源+译两版；🔴 含 B/O 层序标校验，缺号缺口经 `backfill_ordinals.py` 回填归属单元） | config 在 MM 修复后统一生成只一次（config_setting 步骤 1）；🔴 **图检测前必须 config 先行**；🔴 **structure 完整性闸门是拆分的硬闸（规则7）**；内容完整性闸门（描述/证明/图片/文字块齐备）在步骤 4；源语言优先（规则1）；拆章（规则3）；写源期间**禁逐章 verify（规则2）**；单元公式是 OCR 原样**严禁照抄**（步骤 5 重写校正）；单元不经 verify（初版全量保真） |

> 🔴 **写源硬闸（全阶段不可绕过）**：Stage 2 `write-source` 严禁在 MM Repair 的 `apply` 写回 `page_*.json` 完成前启动。验证标准：该章 `page_*.json` 含 `mm_repaired`/`mm_reviewed` 标记、且 `_mm_repair/manifest.json` 中该章对应页**每条目 `resolved == true`**。`manifest.status == "applied"` 因 `apply` 无条件设置而**不可作为完成判据**（会出现"已 applied 但大量未修"假绿）；`repairs.json` 有 resolved 条目 ≠ `apply` 已写回（前者只是中间产物，后者才是出口）。MM Repair 全流程与验证命令见 [`extract/mm_repair`](flows/extract/mm_repair/mm_repair.md) 出口条件；extract 出口 = `_extraction_done.json`（见 [`extract`](flows/extract/extract.md) 出口条件）。

## 🔒 流程强制顺序执行（flow_gate，死命令：上一步没做完不能进下一步）

所有 flow（prep → extract → write_source；翻译是 write_source 的内置步骤）的步骤**严格有序、机械不可跳步**。
违规会被两层同时拦截：① `tools/flow_runner.py` 的顺序闸（flow 前置 + 同 flow 内顺序）；
② 关键加载器自断言上游（`make_config` / `ConfigLoader` / `mm_repair_apply` /
`build_structure` / `verify_chapter`）。机制、顺序、判据、标准工作流与**禁止清单**
见 [`flows/_flow_gate.md`](flows/_flow_gate.md)（唯一权威）。要点：

- `_extraction_done.json` 只能由 `mm_repair_apply.py` 在「条目全 resolved + 每页有
  mm 标记」**真完成时**写出；历史书用 `flow_runner.py bootstrap` 依物理证据补写，
  **禁止手 touch 冒充完成**。
- `make_config.py` 缺 `_extraction_done.json` 时**硬退出、绝不写退化默认文件**；
  生成的 `verify_config.json` 带 `_provenance` 戳，`ConfigLoader` 据此 + marker
  双重识别，**手写 config 再也无法被下游消费**。
- 推进步骤走 `python tools/flow_runner.py run <book_dir> <flow> <step>`；agent 步
  做完用 `verify` 复核 + `mark` 落账。**禁止手填账本、禁止手写/手改 config 绕过护栏。**
- 🔴 **子代理一律禁止执行删除命令，禁止手敲含中文（CJK）的路径**（路径一律从
  列目录结果取）——2026-09-28 一次子代理"清理幽灵目录"把整棵书目录 `rm -rf` 删光。
  主代理只有一条**有限**清理权（可删自己本轮写的一次性脚本/探针输出，须走白名单守卫脚本，
  交付形态文件与校验回执不在授权内）；四条边界与措辞见 [`flows/_flow_gate.md`](flows/_flow_gate.md)
  禁止清单，**下放给子代理的删除授权一律无效**。
  `flow_runner` 现会在每次 `mark`/`run` 前**复演已完成步的产物是否在位**（轻量投影 `PRESENCE_EVIDENCE`，产物消失即硬拒并给回滚
  命令），并在 `mark` 后自动快照到 `<extract>/_snapshots/`；单独巡检用
  `python tools/flow_runner.py audit <book_dir>`（默认快；`--deep` 重跑完整 `EVIDENCE`；
  落账当下仍由完整 `EVIDENCE` 深度复核当前步）。两层判据与不变量见
  [`flows/_flow_gate.md`](flows/_flow_gate.md) 第 5 节。

## 退出条件

**英文书：源语言（英文）+ 翻译版（中文）章数 == `chapter_map` 总章数，且两版均 `verify PASS + KaTeX OK`；中文书无翻译阶段，源语言（中文）章数 == `chapter_map` 总章数即达成**。唯一退出信号是"已写章数 == 总章数"，不得提前停。

## 核心脚本速查（路径相对 skill 根目录）

| 阶段 | 脚本 |
|------|------|
| 提取（文本） | `flows/extract/pipeline/script/extract_pipeline.py` · `launch_pipeline.sh` |
| 配置（write-source 步骤 1） | `config/verify_config/make_config.py`（生成 `verify_config.json`） |
| 图检测（write-source 步骤 2） | `flows/script/extract_figures` · `…/assign_figures.py` |
| 内容化 + 拆分（write-source 步骤 3–4） | `flows/write-source/structure/script/build_structure.py`（第 1 步一步产出含内容完整契约，描述信息 `description` 节点 + 条目文字/公式/图片内容块 + 证明 `proof` 子节点按 `sub_sec` 文档顺序挂入分章契约 `_extract/book_structure/ch{N}.json`（附录 `appendix{X}.json`），幂等可重跑；噪声过滤 / 行内公式拼接 / 标题剥离 / 行间公式 tag 键；🔴 印面**无序号节末标题**（`Summary`/`Overview`…独占一行）登记为有名 `description` 节点，页眉带复本仍按家具删除——判据、两层根因与跨书普查见 `flows/write-source/structure/structure.md`）+ `flows/write-source/script/split_draft_units.py`（步骤 4：由内容化契约拆出 `units/ch{N}/`（附录 `units/appendix{X}/`）每 item 一单元目录 + `manifest.json`，首行 DRAFT 标记；渲染复用 `render_draft.py` 纯函数） |
| MM Repair | `flows/extract/mm_repair/script/mm_repair_audit.py` · `…/mm_repair_text_compare.py` · `…/mm_repair_apply.py` |
| 写作（步骤 5 改单元 + 步骤 7 拼接） | `flows/write-source/script/gate_units.py`（🔴 步骤 5 强制门控：每单元 DONE + **单元级质量校验通过**（check_unit_quality.py：公式闭合 / 围栏形态（单行 `$$` 块、`$$` 附着内容、缺空行·空 `>` 行、`\tag` 出块外）/ 无裸命令·裸 Unicode 字符·裸箭头（数学必须 KaTeX）/ 结构标签 / 块引用结构（嵌套 `> >`、例/证明断裂、blockquote内 bare blank line 打断连续性、`>` 块无标签或标签未包 `>`、列表后无空行、连续空 `>` 行，复用 verify F/H 层单元可查项（含 F 层规则17 例块边界 `ex_bq_scope`））/ 无 OCR 残留与内容审阅残留（QED 框「口」/ 乱码重复片段 / 编码损坏 / 单元内私造标题）/ **首行标记 ↔ 本侧 manifest 记录逐字对账**（`lib/unit_markers`，与 parity 判据 12 同源，源/译两目录各判各的登记处）/ **契约 tag 对账**（`chapter_tag_map` 真值，缺失=漏写、多出=编造）/ **契约 ↔ manifest 双向对账**（正向 = tag/图片对账；反向章级闸 ⑩ = `unit_node_entries` 真值，契约里每个应成单元的节点都须有单元记录，按「习题 / 结果项」分桶 + `norm_secnum`/`sec_ordinals` 序标归一比较，漏记录 = 该条内容 merge 后整条消失）+ **单元标签编号须在契约登记**（质量校验第 23 项，`chapter_ordinals` 真值：行首粗体头 `**2.4.3.**` / `**Exercise 13.3.3\***` / `**习题 13.3.3**` 里的三级序标必须是契约键——OCR 把跨节习题整段挂成 description 时契约无该条目而单元有题面，此前只在步骤 8 verify P 层暴露且标签式形态漏检）/ **契约图片对账 + 空正文闸 + 章级图片覆盖**（`node_images`/`chapter_images` 真值经 manifest `images`/`content` 透传：缺图/多图/正文被整体清空 = FAIL；`unnamed` 占位图与同章标号图别名配对；老 manifest 按 key 唯一回退 + 章级闸兜底）/ **单元结构阅读顺序（页码单调，⑪）**：`lib/unit_order.check_unit_order`（纯函数，与合并后 U 层 `verify/unit_order/` 共用）以契约各节点 `page_start`（原书物理页 = 结构阅读顺序真值）为锚，断言 manifest/合并单元序**页码单调不减**；另经 `lib/unit_order.check_same_page_section_order` 检查**同页内**「上一节编号条目落在下一节头之后」与「本节条目落在本节头之前」两形态（只认 3+ 分量编号自带的小节归属，2 分量章级编号跳过）——专补 B 层「同节前缀内单调」与覆盖闸⑩「集合比较任意排列放行」的跨节/跨页盲区；判据：同键取首见页、同页允许、`type=chapter` 跳过、章末 dash 习题（原始键 `N-M`，须在 `norm_secnum` 归一前判，否则 `-`→`.` 与真点分序标 `5.10` 撞车）豁免且不推进游标、锚点缺失跳过不重置游标（判据测试 `lib/tests/test_unit_order.py`）/ 按章批量**真实 KaTeX 渲染**（katex_validate.js，错误映射回单元），「写对」非「重写」，校验执行失败 = 不通过（fail-closed））才 exit 0；🔴 翻译前置硬闸（`--units-dir units-translate`）：先重跑源章门控，源单元未全部修正完成即拒绝——源先于译）+ `flows/write-source/script/merge_units.py`（🔴 步骤 7 纯脚本拼接：**自带强制门控**——拼接前先跑 gate_units，任一单元未改对即直接报错拒绝拼接；按 manifest 合并全部单元成最终 md，按 V-F 重建 `---` 分隔线，无 agent 参与）；格式化 CLI 工具 `tools/wrap_examples_bq` · `tools/fmt_proofs.py` · `verify/format_verify/script/check_katex.py`（KaTeX 检测，由 `verify/format_verify/` 提供）· `verify/format_verify/script/fix_katex.py`（KaTeX 修复，由 `verify/format_verify/` 提供；注：全层 `--fix` 默认禁用，须 `--fix --fix-force` 并通过 PREFLIGHT 围栏门才执行；独立 CLI 内置同款 PREFLIGHT 写回守卫）· `verify/script/audit_counts.py` · `tools/split_chapters.py`（🔴 规则3 超大章按节拆分：合并形态章 md >60000 字符未拆 = `merge_all` 证据复核硬拒 mark，机械闸在 `flows/_flow_contract.py` 的 `merge_all_ok`，判据测试 `flows/write-source/script/tests/test_rule3_split_gate.py`；🔴 **规则3 只管数字章（kind=1）**：字母序标附录 / 补篇（`附录X`/`AppendixX`/`补篇S`/`SupplementS`）豁免超阈拆分硬拦——`split_chapters.py` 从不扫描字母合篇、超阈也无从「拆」，不得据此拒 mark（用户裁定 2026-10-01，Katok 实测；判据测试 `test_rule3_letter_kind_exempt.py`）；注：源版「顶层例/证包裹进 `>` + 连续性」由 verify 的 format_verify（F 层）的 `h_mbq` 检测规则及 `{h,h_stmt,h_ul,h_mbq,c,g,…}` 系列 fixer 在 `--fix`（🔴 默认禁用，须 `--fix-force` + PREFLIGHT）自动兜底） |
| 嵌图 | 无独立流程脚本——图片经内容化分章契约 image 块随草稿继承（内容完整性闸门保证齐备）；`flows/script/embed_figures.py` 仅作格式逻辑参考 |
| 校验 | `verify/script/verify_chapter.py` · `config/ignore_chN/manage_ignore.py` · O 层 TAIL 印面确证豁免 `verify/subitem_continuity/script/attest_o_tail.py`（写 `<extract>/ignore_o_tail_{chapter_label}.json`；仅登记已核对印面确认无尾缺的 `~` 行，空理由/签名不符一律不生效） |
| 公式对账 | Q 层（`verify/formula_tag/`，opt-in `formula` 配置）覆盖序标集合成员 + 序列顺序(ORDER_MISMATCH) + 小节定位(MISPLACED)；字母章位编号 `(A.3)` 须 `formula.letter_ch: true` 或 formula-only `type: 15`、罗马章位 `(II.5)` 须 formula-only `type: 16`（`lead=roman`）、**三段**章位 `(A.2.1)` / `(II.1.3)`（Katok 附录A/补篇S 实测）须 formula-only `type: 17` / `type: 18`——这些码不进 `ORDINAL_CODES`/`ORDINAL_DEPTH`，`make_config` 对页区间自动保守探测写入（`appendix` / `supplement` 段落 `formula` 键；**已存在但缺该键的老配置**由 `_backfill_missing_formula_cfg` 增量补写，只写探测值、不碰 `ch` 段与既有 `formula`）；公式内容保真人工核对 |
| 结构修复（写源后 remediation） | `tools/restructure_by_ocr.py`：B 层报 ORDERING BLOCKING（条目被放错 §）时，以 OCR `page_*.json` 派生 item→section 真值图 + 贪心单调门把条目归位到源书真实 §（逐字保真、不编造）；先 report 模式核对移动项，确认后 `--apply` 写回（自动备份）。与 write-source「不得重排」规则互补：仅纠正确定性错节，不动正确顺序。**小节锚点扫歪（§N.M.1 被锚到别的小节页）**：根因与预防在 `build_structure`（`_has_foreign_sibling` 异号兄弟否决 + `_toc_band_bottom`/`_hit_below_toc_band` 带下命中原位采用），检测在 `check_structure_completeness.subsection_order_problems`（同父小节键逆序 = 步骤3 BLOCKING，D 层只比 §N.M 对 level 3 失明）。**单元已写毕的旧契约不要重建**（会作废 DONE 单元）：定点修补 = 契约里把节点插回数字键序 + 页码改回现算真锚点，并把该节点的单元记录在 `manifest.json` 里移到同一位置（`merge_units` 按 manifest 顺序拼接，单元文件名与 id 不必随位置排序，正文零损失）；纯标题壳节点（manifest `content=0`）可安全搬动，带内容子块的节点须人工判定归属。修补脚本属特定书，放该书 `_extract/`。**（通用跨书）「锚点/节序」门控 blocker 清零三件套（contract-only，绝不移交/重 merge，全 52 库实测 anchor/归属/节序清零、交付逐字节不变）**：① `tools/clamp_anchor_pages.py <ch{N}.json> [--commit]`——`check_contract_anchors` 报「锚点与树序矛盾」时，其本质是 OCR 把节点 `page_start` 命到较早页导致前序页码「向后跳」；正解是沿前序把**向后节点的 page_start 抬到 running_max**（按阅读序单调），**严禁改用「按 page_start 重排子节点」**——页码序≠编号序时重排会制造 `residual_b_blocking`（顺序错乱），比原状更糟。② `tools/fix_section_ties.py`——`subsection_order_problems`（同父 section 键逆序）若为**同页 tie**，只在共享同一 `page_start` 的 section 槽位间按键重排（前序页码序列不变 → 不动锚点）；若该两节之间夹着更高页的条目/兄弟，任何重排都会破锚点（自检转红、fail-closed 拒写），属**真冲突**，须回源核页码。③ 若「顶层 section」实为某节内第 N 条编号注记被误解析（正文常自证，如「下面§2及§3…」表明本章仅三节），正解是把该节点 `type` 由 section **降为 description**（去提升，保留子树、不删内容），使其退出小节键序比较。逐本一键驱动 `tools/remediate_anchor_gate.sh <_extract_dir> [id]`：备份→对全部契约跑 ①②→复扫，锚点/归属/节序任一恶化或 units md5 变化即整体回滚（fail-closed）。三件套只改 `book_structure/*.json`，**绝不 `merge_units`**（已完成书重 merge 会触发新增门控如「单元标题须为契约 name 前缀」）。 |
| 收官后返修（🔴 禁重 merge / 禁重 init：改动只落在 契约 + manifest + 单元，交付侧只许整块搬移、同行机械替换，或**单章**复位到 `merge(units)`） | **编号账**：`tools/backfill_formula_tags.py`（印面有号而契约无账 → `--node` + `--block`/`--needle` 登记，契约/manifest/单元/台账四本同步）· `tools/deregister_formula_tags.py`（反向：契约假号摘除，判据共用闸门 ⑭；同一块的 `tag`+`tags` 算**一处**，摘剩的号自动提升为 `tag`。🔴 **四类缺陷四条出口，互斥且机械分诊**：① ⑭ 判毒的幻影 = 默认通道；② `--mispaired --host <契约节点 key|non-display>` =「号真印但挂错块」的唯一合法出口（该号须在契约里恰好登记一处，真主是展示块时待办先打印回填命令）；③ `--false-anchor --anchor-kind <page-number|section-number|math-glyph|list-marker|other>` =「印面从未以此号编号、⑭ 却被一个**假锚点**（页眉页码 / 节题 `§6.2` / `\boldsymbol{0}` / `-3/(4m²)` 的分母 / 列表 `1.` `2.`）挡住判不到毒」的出口——工具自己把裸锚的**原块文本+页码**打进台账（`bare_anchors`），且只要找得到 `(N)` 括号锚就拒并指路 ②，两通道不可能混用；④ 真印却被抽取器漏号 = **不许摘**，走 `config/verify_config/register_formula.py` 登记 `formula.known_book`（登记后 ⑭ 与本工具同时看见它）。读页口径必须走 `lib.page_dir.node_page_dir`（多册书的 `page_*.json` 只在 `_extract/上册|下册/`，flat 口径下 ⑭ 的「缺页文件不判」会让整章 fail-open 静默失效——2026-10-30 数学分析实测 2 个幻影因此漏网）。**判据失明普查（只读）**：`tools/census_gate14_bare_blindness.py`——主输出按章统计「bare-only 腿被比例压死时的裸块锚点 tag」（该腿是**反单调**比例判据：幻影越多越不判毒）并拆 `self_anchored`/`offpage`/`far`/`unmeas` 四档定位嫌疑；`--loader-diff` 比 flat vs 含册目录两种读页口径各点名哪些章，**新增 FAIL 数即该修复的代价**，须逐条印面确证后再销账（放宽判据类改动一律先普查，「零命中」不算证据）；**锚点形态普查 / A-B（只读）**：`tools/census_gate14_anchor_forms.py`——`--dump` 按章快照 ⑭ 的锚点**站点全集**（paren/bare → 号 → 页 → 原块）+ `known_true` 四档（粗体素数 `7 c'` / 星号 `7^*` / 带点号 `2. 7. 5` / 壳宏包编号）是否仍产锚点，`--ab OLD NEW` 报站点差集 + 裁决变化 + 🔴**反向误伤核**（消失站点的原块若只含排版壳宏＝真锚被吃掉，必须归零）。⑭ 的折平 `lib/tag_attestation._label_forms` **只**许删 `_LATEX_STYLE_MACROS` 里的**排版壳**：无差别删宏名会把 `\left( { \frac { 1 } { n \pi } } \right)` 折成 `(1n)`，即**造出**印面上并不存在的括号锚点 → 幻影拿到自证、`--false-anchor` 反被机械误拒并分流到 `--mispaired`（2026-10-30 数学分析 ch15 `1x` 实测；A/B 776 契约行 / 1,412,735 去重块：paren 站点 −3430/+15、bare −7343/+1、新裁决仅 1 条且裁页确证为幻影、`known_true` 四档全数保住）。**字母尾腿失明普查（只读）**：`tools/census_gate14_lettered_blindness.py`——⑭ 第三腿 `lettered_leg_enabled` 专抓「本章体例不用字母尾」的公式残渣幻影（`2M` / `9x` / `2p` 型）；`--dump` 按章快照契约里的字母尾号 + 印面侧/契约侧两路证据，`--ab` 跑两遍裁决对照（分母读**全量**契约 tag、裁决只作用于未登记号；旧写法先摘登记号再数同一列表 = **登记越多闸越弱**，2026-10-30 数学分析把 `known_book` 写成 `1..30` 时该腿在全语料点名 0 处＝死代码），`--show-blind` 列「字母尾号非空而腿关」的章。🔴 2026-10-31 基线：书 58 ｜ 章 472 ｜ 余下字母尾号 93（**豁免 91 / 失明 2**）｜ 点名 **0** ｜ `printed-lettered` **0 章**。「点名 0」**不等于腿死**：known_true 控件必须拿**摘账前的备份契约**（`_extract/_bak_deregister_tags/<ts>/book_structure+chN.json`）当 A 侧复现点名（读活契约只会得到「已干净」的假阴性，2026-10-31 实测 Gelfand–Manin ch5 即此坑）；`printed-lettered 0 章`＝该分支当前只有合成负向测在守，别当已实测过的语料形态；失明 2 号（数学分析 ch8 `2M` 页窗独立编号 4 块、LawrenceEvans-SDE chC `2k` 0 块）是**按设计量不到**，照实报出、不得批量豁免静音。**单元↔交付对齐**：`tools/mirror_unit_line.py`（**单元为真值**，把交付里漂移的那一行按单元改写）· 同工具 `--delete-line`（单元侧 `deregister_formula_tags` 摘掉**独占一行**的 `\tag` 后，交付必须跟着少行——一次可摘**多行**，2026-10-31 数学分析 ch18 实测同一块两行 `1D`/`2p`）：判据＝待删每行归一化后整行只有 `\tag` 且前后都接得上单元行、全部候选偏移须指向**同一组**行、删完须与单元逐行相等，否则整条零写入拒绝；写盘按原行号**从大到小**逐行删并复核「行数 −N、其余每行逐字节相同、再用 `align` 归零」——多行形态靠收窄形状证据支持，**不是**放宽「位置唯一」· `tools/sync_delivery_from_units.py`（**单元为真值、整章粒度**：把交付复位成 `merge(units)`——走拼接器**同一个** `_assemble`（默认强制门控），逐段打印差异 + 每行归属单元，`--commit` 时备份先于写、按交付**自身**换行符写回、写后逐字节复核、落账 `_delivery_sync_from_units.jsonl`。`mirror_unit_line` 结构上量不到的**移动形**（一次删除 + 一次插入：2026-10-31 数值分析 ch1 幻影 `\tag{2.3}` 从「印面不编号的对齐块」搬到 `ε(A^*)` 展示块，p20/p21 裁剪确证）与**围栏形/多段差异**目前只有这一条合法出口。🔴 两条纪律：① 它**不判真值方向**，只保证「交付 == merge(units)」，判错方向会把错的东西整章印上去 ⇒ 每一段都得人读；② 它**不是**「禁重 merge」的解禁——只写这一章、门控必过，全书级 `merge_units --all` 照旧禁止。边界：按节拆分形态交付 → 拒（那要同步的是拆分件，走 `tools/split_chapters.py`）、要删掉含 `<img` 的交付行 → 拒（拼接器注入的图单元侧没有 = 真丢内容）、缺 manifest → 拒。负向测试 `tools/tests/test_sync_delivery_from_units.py`（13 例：dry-run 零写入 / 幂等复跑不再落账 / 拆分形态与 `<img` 与缺 manifest 三拒 / 门控失败零写入 / 写后复核不等须 REFUSE / LF 与 CRLF 各自守恒 / `merge:false` 单元不得被印进交付 / 移动形须拆成删+插两段并报归属单元）。· `tools/sync_unit_from_delivery.py`（**交付为真值**，把过期单元按跨度整块回灌；🔴 内容丢失闸按**跨度**对照而不是按整份交付——`--span` 取短了会拒绝并指出该句在交付第几行，那是该改跨度，不是该补 `--evidence`）。两支都要求先按印面裁剪目视取证，`--evidence` 写进 JSONL 台账。**交付内「同一条 display 连印两遍」（只读）**：`tools/census_adjacent_dup_display.py`——印面把「条目标号 + 式子」印在**同一行**时，收割期却切成 `description`（只持那行公式）+ 紧邻编号项**两个节点** → 两个单元 → merge 后同一条式子印两遍，写手还会补一句印面并不存在的桥接散文（2026-10-31 遍历论_孙文祥 ch6 D23 / D18 实测，D18 的「推论6.4.1 的结论为」= 臆造）。两档口径：`GAP`（行距 ≤20）**只是背景量**（跨 59 书 99 条，多数为证明末/推导链的合法复述，做成闸门必假拒）；`SHAPE`（两份之间**只剩**空行 / `---` / `#` 标题 / 粗体条头）才可点名，🔴 2026-11-06 基线 **0 条 / 0 本**（原 6 条 / 2 本＝Katok ch13+ch6、Fraleigh ch17 已随后续交付修动消失；同日郑大钟冒出 12 条，逐条读下来**全是归一假阳**，见下）。真修在**收割处**（`attach_content` / `lib.numbering`：式子与条目号同行须归同一节点），交付侧走四本账定点手术（契约删节点+块重挂父 / manifest 摘记录 / 单元文件**移入**备份目录 / 交付**整行**删除），禁重 merge。known_true 控件 `--control`：`_extract/_bak_d23_dedup/*/第6章_变分原理.md` 须点名 2 处、`_bak_d18_dedup/*` 须只点名 1 处（同时验「抓得到」与「已修的不再抓」）——🔴 假阳归零后这两个控件**更要跑**：「0 命中」在缺控件时等于判据失明。负向测试 `tools/tests/test_census_adjacent_dup_display.py`（15 例：中间一句散文 ⇒ 只落 GAP；前后**任一份**带 `>` 围栏 ⇒ 不配——该用例在收窄前实测失败，收窄后 GAP 148→105 而 SHAPE 6 条不变 = 纯假阳防护；多行块配对基准须是**结束行**，否则 SHAPE 永不成立 = 静默失明；**两条只差 `\\text{}` 中文的公式不得配对** + 反向「逐字相同仍须点名」+ 字节锁 `dup_core` 与 parity `block_core` 的**分叉点**）。🔴 内核口径自此**分叉**：探测器用自己的 `dup_core()`，**保留** `\\text{}` 体；`census_unit_delivery_coverage.block_core()` 经 `check_translate_parity._flatten_math` 删体，那是跨语种 parity 的正确设计（源 `\\text{and}` ≡ 译 `\\text{且}`），搬到「同一份交付里同一条式子印两遍」就是把 `$Q(s)\\text{ 非奇异}\\iff…$` 和 `$Q(s)\\text{ 奇异}\\iff…$` 认成同一条（与 ⑭ 折平造 `(1n)` 假锚同类错误）。 |

各脚本的详细用途与各层 `--fix`（🔴 全层默认禁用，须 `--fix --fix-force` + PREFLIGHT）范围见 [`flows`](flows) 对应流程文档；通用校验文档（层级语义 / 顺序 / 字节契约）见 [`verify`](verify)。

## 代码位置（重要）

代码按流程组织在对应 `flows/<stage>/script/<pkg>/` 目录；通用校验 `verify` 的代码在技能根级 `verify`（与 `flows` 并行），每层一个 `<语义名>/` 子包（实现 `<snake>.py` + 子流程文档 `<snake>.md`，位于 `verify/<语义名>/`），注册表与总编排见 `verify/verify.md` 与各校验层子包 `verify/<语义名>/`：

- `flows/write-source/structure/script`（结构骨架 `scan_skeleton` + 编号项抽取 `extract_items*` + `build_structure` + `attach_content` 的 `build_chapter_contract` 内容挂载，按章产出含内容完整契约 `ch{N}.json`）· `flows/extract/pipeline/script` · `flows/extract/script`（共享库 `build_ocr`/`build_vakil_bundle`）。源侧查漏 + 混合回填由 `verify/script/check_structure_completeness.py` 负责。
- `flows/write-source/script`（`split_draft_units.py`：步骤 4 由内容化分章契约拆出每 item 一单元目录 `units/ch{N}/`（附录 `units/appendix{X}/`）；`gate_units.py`：步骤 5 agent 逐个改好单元后跑强制门控；`merge_units.py`：步骤 7 纯脚本按 manifest 顺序拼接单元成最终 md；`render_draft.py`：单元渲染库——纯渲染函数被 split/merge 复用）。
- `flows/extract/mm_repair/script`
- `flows/script`
- `tools`（生产期格式化 CLI 工具：`wrap_examples_bq` / `fmt_proofs` / `fmt_extras` / `split_chapters` / `proof_steps` / `_wrap_raw_math` 等；维护类：`cleanup_scratch`（🔴 主代理有限清理权的唯一入口，白名单 + 保护名单 + 整批不删 + 留证回执，判据测试 `tools/tests/test_cleanup_scratch_guard.py`，见 `_flow_gate.md` 禁止清单）；生产期格式化 CLI 工具集中于此处；其中格式修复类由 verify 的 format_verify（F 层）在 `--fix`（🔴 默认禁用，须 `--fix --fix-force` + PREFLIGHT）兜底，编辑性变换（证明步骤编号 / `$$` 归一）仍以 CLI 工具保留）🔴 **`tools/` 只放通用、可跨书复用的工具**；特定书/章节的处理脚本（如硬编码某书路径的 `_diag_ch5.py` / `_dump_contract.py`）必须放进对应书的 `_extract/`，**不得留在本目录**。
- `verify`：通用校验引擎顶层包（`verify_chapter.py` 总编排、`register_all.py` 自动注册、`report.py` 字节输出；每个校验层一个 `<语义名>/` 子包，位于 `verify/<语义名>/`，含实现 `<snake>.py` 与子流程文档 `<snake>.md`）。
> ⚠️ **共享基础件定位（消除"extract 依赖 verify"错觉）**：`verify_config`（位于 `config/verify_config/`）与 `key_parse`（位于 `lib/key_parse.py`）属跨流程**共用基础件**——extract、config 工具与 verify 均依赖，并非 verify 私有；extract 反向 import 它们属正常基础件复用，不构成流程耦合。

- `data/<json_name>/`：每个中间产物 JSON **独占一个目录**（如 `data/chapter_map`、`data/figure_index`），内含 `<json_name>.md`（数据结构说明）+ `<json_name>.py`（模型类；统一基类 `JsonData` 位于 `data/lib/json_data.py`，chapter_map / figure_index / figure_embed_overrides / repairs 已接入，其余模型类暂为普通类——新增模型建议接入基类）；JSON 数据结构索引见 `data/data_schema.md`。各 JSON 的校验/编排脚本就近放在消费它的流程或 `verify` 层内，不在 `data`。
- `lib`：**公用方法与变量锚点**，保留在技能根目录，被所有包 import。当前含：
  - `boot.py`：统一引导机制（`setup()` 把根目录 + `lib` + `flows`/`verify`/`config`/`data` 四树下任意深度的 `script` 目录、以及 `data/` 与 `config/` 的每个直接子目录注入 `sys.path`）。
  - `user_config.py`：用户配置加载器（`user_config.json` + `BKS_*` env 覆盖 + 代码内置 `_DEFAULTS` 默认值；`weight_paths()` 由 `model_root` 派生 PDF-Extract-Kit 权重路径）。
  - `numbering.py` / `regexlib.py`：跨流程的编号、正则常量。
  - `util.py`：`chapter_of_page()` 等无状态小工具（集中提供，无状态、无第三方依赖，供各包按需 `from lib.util import ...` 调用）。
  - `figure_io.py`：`load_figure_index()`——`figure_index.json` 的统一读取（统一返回 `[]`；调用方仅做真值/迭代判断）。
  - `normalize_math.py`：公式定界符修复库（`normalize()` / `fix_backticks()` / `stats()`）——纯函数、无第三方依赖，被格式 / 校验流水线按需 `from lib.normalize_math import ...` 调用。对应的命令行入口在 `tools/normalize_math_cli.py`（直接 `python tools/normalize_math_cli.py <files>` 改写文件，会写 `.bak_mathfix` 备份）。
  - `unit_markers.py`：单元首行标记 ↔ **本侧** `manifest.json` 记录 的逐字对账判据（`MARKER_RE` / `marker_manifest_mismatch`）——被 `gate_units`（步骤 5 门控，源/译两目录）与 `check_translate_parity`（步骤 7 判据 12）共用，判据只此一份；manifest 是登记处，故比对对象是「文件首行 vs 本侧记录」而非「源文件 vs 译文文件」。同模块还提供首行标记的**格式保护件** `is_unit_marker_line` / `outside_marker`（对除首行标记之外的文本跑整文件重写函数，再把原首行逐字接回），消费者是 `tools/_wrap_raw_math.py` 与 `tools/normalize_math_cli.py`——这两个工具会就地重写整个单元，若碰到首行会把 `name=` 里的裸 Unicode 包成数学、制造与 manifest 的逐字脱账。
  - `appendix_ordinal.py`：附录/补篇**数字序标的印刷证据**判据（`appendix_ordinal_problems`）——在「该章页窗 + 前置目录区」的 OCR 文字层里找「附录/补篇词与该数字相邻共现」，取不到即判定为伪造序标（实测成因：印面裸标题 `Algebraic Appendix` 被顺着正文章号登记成 ch5 → `appendix5.json` / `units/appendix5/` / `附录5_*.md` 整条假号链）。接在 `config/verify_config/make_config.py` 的 chapter_map 硬闸位上 fail-closed（判据测试 `lib/tests/test_appendix_ordinal_evidence.py`，含 make_config 正反例）。🔴 只判阿拉伯数字序标：字母/罗马序标（`A. Point-Set Topology` / 印 `附录Ⅰ` 而登记 A…P 等多样印面形态）一律放过，跨书普查（51 书 / 41 个带序标附录章）证明只在数字序标上零假阳。

各包仍用包名互相 `import`（如 `verify/script/structure_io.py` → `from key_parse import keys_in_md …`）。为保证嵌套目录下 import 不断，**`lib/boot.py`** 提供统一引导：每个入口脚本顶部有一段自包含引导——向上找到含 `SKILL.md` 的技能根，把根目录 + `lib` + 上述四树全部 `script` 目录与 `data/`、`config/` 直接子目录注入 `sys.path`，再 `import lib.boot; lib.boot.setup()`。因此**无论从哪个目录运行哪个脚本，包都能按名 import**，兄弟关系不再依赖物理同居。

约定：
- `flows/<stage>/ref/` 下除 SSOT 文档外，各流程的脚本索引写在流程文档「相关代码」节（无单独的 script/README.md）。
- 🔴 **技能根目录整洁（禁放临时脚本）**：根目录只允许 `SKILL.md` / `README.md` / `user_config.json` / `.gitignore` 与两个入口文件（`cli.py` 单入口路由器、`launch_pipeline.sh` extract 启动器），以及 `config/` `data/` `docs/` `flows/` `lib/` `tools/` `verify/` 七个包目录。任何一次性探路脚本、特定书/章节脚本、状态报告（`_*.py` / `*_status.txt` 等）一律**不得落在根目录**——通用工具进 `tools/`，特定书的脚本进该书的 `_extract/`（与硬规则 1 一致）。`.gitignore` 已根锚定 `/_*.py` 兜底，但**不靠它**：落盘前就要选对位置。
- `flows/<stage>/ref/`：本流程 SSOT 文档（格式 / 保真 / 校验层 / 图片流水线等）。
- `tools`：**命令行修复 / 维护工具**目录（直接 `python tools/<x>.py` 运行，自举把技能根注入 `sys.path`，与流水线脚本分离，不在 `flows` 或 `lib` 内）。其中 `check_undefined_names.py` 是**未定义名静态检查**（pyflakes-lite，无参即扫全库）——专抓 `py_compile` 查不出的 `NameError` 类错：函数体引用了签名里没有、也非局部/外层/模块级/内置的名字，**以及模块级 / 类体语句里的自由名**（按语句顺序增量累积绑定，`for`/`with`/推导式/`except … as` 目标名在同语句内算已绑定；2026-09-28 实测 `_LABEL_CANON` 未 import 就让完整性闸门一加载即崩，旧实现只进 `def` 体因而漏网）。🔴 2026-11-09 修复：**推导式目标在 Python 3 有独立作用域、不外泄到所在函数**，现按「函数绑定 + 本推导式目标」单独判定（旧实现把目标算进函数绑定集，`tools/resync_figure_refs.py:895` 的 `NameError` 曾因此全库零报）；🔴 2026-11-09 二轮修复：模块级 / 类体同步改为「本作用域绑定 + 本推导式目标」分组判定（`_module_bindings` / `_bindings_in_stmt` / `_header_bindings` 不再把推导式目标回灌外层绑定集），三处作用域已统一，跨推导式同名遮蔽不再漏报；判回归仍建议同时跑 `ruff check . --select F821` 作交叉验证。改动 `flows`/`verify` 后建议两者都跑一次。
- 公用的工具 / 常量请放进 `lib`，不要在各包间重复定义。
