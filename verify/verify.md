# Flow: verify（批量校验 / 通用校验关卡）

> 统一模板：目的 / 前置 / 步骤 / 本阶段规则 / 出口 / 相关代码 / 子流程
> 本流程是**语言无关**的校验逻辑，源语言总结与翻译语言总结共用同一套。
> `write-source`（步骤 8）引用本流程对**源语言 + 翻译语言两组 md** 一次性校验（源版与翻译版共用同一套校验）。
>
> **本文件同时是「更大的公用子流程」**：它编排 `verify/<snake>/script/` 下的全部 10 个校验层模块（注册表见下表），
> 既可被 `verify_chapter.py` 批量驱动，也可被其他消费者（如 `../flows/write-source`
> 或外部 skill）整体或按层引用。每层自身的语义 / 阈值 / `--fix` 范围 / 字节契约键是各自 `verify/<snake>/<snake>.md` 的 SSOT。

## 目的
某语言全部初稿写完后，**一次性批量校验该语言全部章节**，未过则修复后重验，直至 `verify PASS + KaTeX OK`（🔴 全层 `--fix` 已默认禁用，修复纪律见下方步骤 0 / 步骤 3：默认选择性单层修复 / 手工定点修改，确需自动修复用 `--fix --fix-force` 并先过 PREFLIGHT）。
## 前置
- 待校验语言的全部章节初稿写完。
- `_extract/verify_config.json` 完整合法（含 `formula` map 若书有公式）。
- `ctx.language` 由 config 的 `language` 字段决定（`en` / `cn`），仅作记录与标签语言提示；**EN/CN 的实际校验目标由文件名约定决定**（`ChapterN_*.md` 为英文源版、`第N章_*.md` 为中文派生版）。各校验层不依赖 `language` 切换逻辑，故无需为不同语言写两套校验。

## 校验层注册表（SSOT）
所有校验层脚本在 `verify/<snake>/script/<snake>.py`，子流程文档 `<snake>.md` 在 `verify/<snake>/` 目录内（与 `script/` 并列），
由 `script/register_all.py` 遍历 `verify/*/script/` 自动发现并注册（无 `__init__.py`，下划线前缀模块跳过）。🔴 2026-11-12 起：层模块默认仍按裸名导入以保持可 patch，但**裸名解析到别的文件时**（实测 `unit_order` 曾撞 `lib/unit_order.py` 纯 helper，U 层被静默剔除而报告仍全绿，且只在全量 pytest 进程里复现）改按显式文件 spec 加载到唯一别名；导入/注册失败一律 fail-closed 抛错，末尾另有「注册层数 == 发现的层目录数」完整性闸。缺任何一层都不得出结论。`code` 为稳定字母代号（被 `SKILL.md` 与 per-book 记忆广泛引用，**不可更改**）；
`name` 为语义名。`order` 决定运行顺序，`auto_fixable` / `fix_order` 决定 `--fix` 修复顺序（🔴 全层 `--fix` 默认禁用，见步骤 0 与步骤 3 修复纪律）。

| code | 语义名 | 模块（snake） | order | auto_fixable | fix_order | 子流程文档 |
|------|--------|---------------|-------|--------------|-----------|------------|
| EXTRACT | data-provider | data_provider | 0 | 否 | — | [data_provider](data_provider/data_provider.md) |
| D | section-continuity | section_continuity | 1 | 否 | — | [section_continuity](section_continuity/section_continuity.md) |
| S | section-boundary（节头附近跨节内容错位 / 重复：上一节尾巴挂到新节标题后、本节开头留在上一节、边界两侧同段重复；WARN 非阻断） | section_boundary | 2 | 否 | — | [section_boundary](section_boundary/section_boundary.md) |
| B | item-numbering-integrity | item_numbering_integrity | 3 | 否 | — | [item_numbering_integrity](item_numbering_integrity/item_numbering_integrity.md) |
| E | figure（图完整性 + 图有效性） | figure_completeness | 5 | 否 | — | [figure_completeness](figure_completeness/figure_completeness.md) |
| F | format-verify（统一格式校验：KaTeX + Markdown 粗体渲染 + 引用块 + 结构标签 + 条目分隔 + 证明间距 + 分隔空行 + 标题上空行 + 数学泄漏 + 引用块空行 + Example 块边界 `ex_bq_scope`） | format_verify | 6 | 否 | — | [format_verify](format_verify/format_verify.md) |
| O | subitem-continuity | subitem_continuity | 15 | 否 | — | [subitem_continuity](subitem_continuity/subitem_continuity.md) |
| P | verbose-gates | verbose_gates | 16 | 否 | — | [verbose_gates](verbose_gates/verbose_gates.md) |
| Q | formula-tag | formula_tag | 17 | 否 | — | [formula_tag](formula_tag/formula_tag.md) |
| U | unit-order（合并后结构阅读顺序、单元衔接、交付正文对账、公式回引） | unit_order | 18 | 否 | — | [unit_order](unit_order/unit_order.md) |

按节拆分的章节复用校验临时文件。复核时从本次运行的 `_extract/verify_detail/` 读取含章号和语种的明细，例如 `verify_merged_ch3_cn.json`。其中 `section_files` 按阅读顺序列出实际成稿。旧版的 `verify_merged_view_cn.json` 等文件可能只保留最后一次写入，不能代表全书。没有提示的章节不生成新明细。

🔴 **2026-11-13 两条 fail-closed 补强**：
- **U 层无证据不得静音**：`unit_order` 在契约/单元缺失、units manifest 为空、交付 md 读失败时原返回 `{}`，而 `report.py` 用 `if md_st:` 把覆盖率整段跳过 → 「没测」被显示成「没问题」，与本层 docstring「零覆盖绝不显示成通过」直接矛盾。现 U 层恒返回带 `unmeasured: True` 的显式账本（md 读失败按 B/P 层同口径 fail-closed 抛错），`report.py` 对无证据打印 `[BLOCKED]` 并计入 `problems` 与 FAIL 行 `u-layer-no-evidence`。全库 1487 个校验组实测原有覆盖率打印齐全，改动零冲击。判据测试 `verify/tests/test_heading_sep_and_unit_order_gate.py`。
- **临时章视图复用（根治宿主 safe-delete 假失败）**：`verify_all` 原先每组新建 `._verify_merged_ch{N}_{lang}.md` 并立即删除，52 章的书在单条命令内累计 ~100 次删除，触发宿主 50 次批量删除确认墙 → verify 中途退出、日志无 PASS 行。现按「用途（view/pair）+ 语言」复用固定文件名，`atexit` 统一清理最多 4 个文件；文件名仍以 `_cn` / `_en` 结尾，`_group_lang` 与译版豁免判据照常工作。判据测试 `verify/tests/test_merged_view_reuse.py`。

## 步骤（有序）
0. **🔒 前置检查表 PREFLIGHT（凡要跑 `--fix` 前必做）**：先跑只读检查表确认 `$$` 围栏配对（fences 为偶）且无 `\\tag` 落在配对块外，才允许进入任何块作用域修复：
   ```powershell
   python verify/script/verify_chapter.py --preflight <ch> <start> <end> <md> <extract>
   python verify/script/verify_chapter.py --all --preflight <extract_dir> <book_dir>
   ```
   - **机制**：Q 层 `_BLOCK_RE = \$\$(.*?)\$\$` 为顺序非贪婪配对——一个落单 `\$\$` 会使其后所有块的奇偶归属整体翻转，`\\tag` 全部被挤出块外；此时邻接启发式 fixer（G 层等）按错误的块图“修复”会静默污染正文（2026-08 实测两起：Ch1 顶层正文被吞进引用块、Ch6 补围栏越补 OUTSIDE 越多 12→18）。
   - **三数不变量**：`fences`（须偶）/ `blocks`（配对块数）/ `tags in vs OUTSIDE`（\\tag 应全部在块内）。OUTSIDE 非空时先以公式行/`\\tag` 为锚点**整体确定性重建**公式块（引用块内保留 `> ` 前缀），禁止逐处补围栏。
   - **CLI 守卫（🔴）**：**全层 `--fix` 默认禁用**——裸 `--fix` 只输出禁用提示，不运行任何 fixer（防止内容未归位时 G 层等邻接启发式修复污染正文，2026-08 Ch1/Ch6 事故）。确需整章自动修复时用 `--fix --fix-force`：仍须先过 PREFLIGHT 门（围栏配对且无块外 `\tag`，任一不满足即使 force 也拒绝）；G 层 fixer 另有独立内置守卫（不配对时跳过并报 `[G-FIXER] BLOCKED`）双保险。
1. **🔴 Q 层前置（若书有公式）**：确认 `verify_config.json` 含 `"formula"` map；缺失则按书实际公式编号推导写入（扫 `page_*.json` 的 `text[]` 实测段数：`C.N`→`type 2`(depth 2)，`C.S.N`/`C.S-N`→`type 3`(depth 3)，单分量 `(N)`→`type 1`(depth 1)，章级 `scope=2`），再写 `{"type":<码>,"scope":2,"ignore":[]}`（`depth` 由 `type` 经 `ORDINAL_DEPTH` 派生，不单独配置）。严禁在 `formula` 为 `None` 的 no-op 状态下宣称"公式校验通过"。`verify_all` 的 SUMMARY 行对未启用 Q 的章显示 `Q:SKIPPED`（旧实现显示 `QF:0/0/0`，看起来像查过且零问题）；2026-11-12 复核现有 13 本 Q 未启用书的章级 md 中 `\tag{` 计数为 0，属正当 no-op。🔴 2026-11-13：若总结**含** `\tag{...}` 而 `formula` 配置缺失，Q 层 emit `q_unconfigured` 阻断键，`report.py` 判 FAIL 并打印 `Q-LAYER UNCONFIGURED`（此前仅 stderr WARN、结论仍 PASS）；SUMMARY 行该章显示 `Q:UNCONFIGURED`。
2. 批量校验：
   ```powershell
   python verify/script/verify_chapter.py --all <extract_dir> <book_dir>   # exit 0 才算通过
   ```
3. 未过时的修复纪律（🔴 **全层 `--fix` 默认禁用**）：默认走**选择性单层修复 / 手工定点修改**（裸 LaTeX 包数学模式、围栏重建等本就不在 fixer 范围内）；确需整章自动修复时，先跑步骤 0 的 `--preflight` 确认围栏配对且无块外 `\tag`，再显式 `--fix --fix-force`（仍受 PREFLIGHT 门约束），随后**不带 fix 旗标复验**确认 `exit 0`；至多 2 轮仍不过则继续定点修，**严禁停下来问用户**。
4. 校验层顺序、语义、`--fix` 范围、字节契约键集合见上方注册表表格与本文件各子流程文档链接（每层脚本 `verify/<snake>/script/<snake>.py`，文档 `verify/<snake>/<snake>.md`，各自 SSOT）。
5. 公式序标保真（序列顺序 `ORDER_MISMATCH` + 小节定位 `MISPLACED`）已由 Q 层（`verify/formula_tag/`，opt-in `formula` 配置）覆盖；公式**内容**保真仍靠人工核对（机器不判内容对错）。
6. 🔴 **B 层（条目编号完整性）ignore 条目 agent 审计 —— D/B 结构完整性域的强制最后一步**：本审计**只作用于编号 ignore**（`verify_config.json` 的 `ignore` / `known_gaps` / `ignore_keys` + 各 `ignore_ch{N}.json`），即 B 层 `item_numbering_integrity` 实际消费的集合。**它是 D 层（section-continuity，§ 结构连续性）与 B 层（条目编号）这一"结构完整性"域的收尾步骤，不是对全部 10 个校验层的全局末步**——Q 层公式豁免（`formula.ignore`）、E 层图豁免（`ignore_fig`）各有独立命名空间，不在此审计范围内。仅当被验证章节存在编号 ignore 条目时本步才生效（“有编号 ignore 的 D/B 校验流程”才需此步）；编号 ignore 为空时本步静默跳过（审计对本次校验不适用）。
   ```bash
   python verify/script/audit_ignore.py <extract_dir> [--chapter N] [--json]
   ```
   - 判定（三种 verdict）：
     - **SUSPECT**（退出码 1）= ignore 了真实存在的条目 / 掩盖连续序列洞（前后都是契约正邻居 `prev`、`nxt`，却无证据塞了 ignore）/ 源侧有『带标签但无编号』条头（OCR 丢号迹象）→ 优先用 `manual_overrides_ch{N}.json` 补回真实缺项；仅当确认确为书本身稀疏编号才保留 ignore 并补举证。
     - **SAFE** = 无邻居、无对应源内容，疑似真·OCR 噪点 / 稀疏编号（agent 复核并举证）。
     - 🟢 **ACCEPTED**（非阻断，审计通过）= 序列洞型 ignore（`prev`/`nxt` 均在契约中），但**理由含显式证据标记**（`VERIFIED-SPARSE` / `源书真实跳号` / `已核实跳号` / `sparse numbering` 之一）→ 判定为「书源真实无此号，总结如实省略，非隐藏缺项」。该 verdict **不计入 SUSPECT、不抬高退出码**（`audit_ignore.py` 退出码仍为 0，校验可 PASS），仅作非阻断记录；但仅当理由携带上述证据标记时才成立——**无证据标记的序列洞 ignore 一律仍判 SUSPECT**，防误用护栏不降级。
   - 🔧 **B 层稀疏跳号 ignore 的匹配**：`item_numbering_integrity` 的 `emit(n)` 已对 § 内按标签分组的条目**额外匹配裸键 `C.S-N` 形式的 ignore**（如 `4.9-3`）——无论该节按 `Definition`/`Theorem` 等何种标签分组，裸键 ignore 都能命中抑制。这是让「书源真实稀疏跳号」类 ignore（如 §4.9 实际为 4.9-1、4.9-2 → 4.9-4）能正确生效、同时仍走审计 ACCEPTED 例外的关键。
   - 🔧 **B 层顺序校验（ORDERING，始终 BLOCKING）**：同一「节前缀」内按阅读顺序去重后的编号序列必须单调不减；若出现「大号在前、小号在后」（如 2.6-8 掉到 2.6-11 之后、§2.7 洗牌 `[9,1,2,3,6,7,8,5,10,11,4]`）即判 `WARN (BLOCKING)`，**不随 `strict` 降级**（"靠后的号跑到前面之后"属确定性错误，必须修）。该检查只比对 `.md` 自身编号、与契约 `page_start` 无关——既绕开契约被习题/章首页污染的问题，也暴露了 Ch2 §2.6/§2.7 的真实错序。去重排除章首摘要/TOC 与证明标题 `X.Y-Z 的证明`，避免 Ch4 CN 章首"四块基石"列表造成的伪回归。详见 [item_numbering_integrity](item_numbering_integrity/item_numbering_integrity.md) 的「顺序校验」小节。
   - **`verify_chapter.py` 已自动在 B 层收尾执行此步**（单章模式审该章、`--all` 模式审全书）；出现 SUSPECT 时整体退出码非 0，校验不得判 PASS，须先复核 / 补 `manual_overrides` 再重验。
   - 写书前校验 `check_structure_completeness.py`（D/B 预检）同样在报告中附 `ignore_audit` 字段（SUSPECT 数），CLI 输出 `IGNORE-AUDIT(suspect=N)`。

## 本阶段规则（🔴 内联）
- **规则1 批量纪律（最高优先级）**：🚫 **禁止逐章校验**（含"用第 1 章做 pilot 提前 verify"的变体）。唯一正确顺序：**先写完全书某语言初稿 → 全书配置定型 → 本阶段用 `verify_chapter.py --all` 一次性批量校验**。全书完成后最终汇报一次性给出。
  - 原因：书级配置需待全书编号形态定型后，D 层 `section_types`（深度经 `SECTION_TYPE_DEPTH` 派生）/ Q 层 `formula` 序标映射 / ordinal 分组都依赖全书编号形态，单章 verify 结果失真、属无效功；B–Q 若干判定需整章 / 整书上下文。
- **`--all` 自动发现章节文件**：合并文件（`第N章_*` / `ChapterN_*`）存在直接校验；否则按节拆分文件（`第N章_M_...` / `ChapterN_M_...`，旧式无第二个下划线亦兼容）每语言一组，临时合并回整章校验（B 层完整性需整章一次通过），中英文各计一条结果；`--fix --all` 逐节文件单独修复。
- **规则5 修复顺序闸门**：安全顺序 = 基线还原 → 围栏审计（一次性、从后往前，禁止边修边重扫——迭代重扫曾致死循环）→ 公式块确定性重建（保留引用块 `> ` 前缀）→ 引用连续性 → 风格收尾 → 每步 verify。每步之间跑 verify + PREFLIGHT 三数比对，异常立即从备份回滚，绝不在损坏状态上叠加修改；并行手工编辑纪律见规则4。
- **失败处理**：任何一条不通过都算失败，必须修正后重验；修正方向严格单向（先源后译）。
- **规则2 ignore 审计铁律（防误用隐藏真实缺项 · 仅限 B 层编号域 / D-B 结构完整性域）**：只要被验证章节存在「编号 ignore」条目（`verify_config.json` 的 `ignore` / `known_gaps` / `ignore_keys` 或 `ignore_ch{N}.json` 非空），**该 D/B 校验流程的收尾强制包含一步 agent 审计**（`audit_ignore.py`，`verify_chapter.py` 已自动执行）。SUSPECT（退出码 1）即判定该 ignore 在隐藏真实缺项，校验**不得 PASS**——先经 `manual_overrides_ch{N}.json` 补回真实缺项，或确认确为书本身稀疏编号 / 真噪点并补举证，再重验。绝不允许为求 PASS 把序列洞塞进 ignore。注：Q 层 `formula.ignore`、E 层 `ignore_fig` 不在此审计范围内。（🟢 例外：带 `VERIFIED-SPARSE` 等显式证据标记的序列洞 ignore 判 `ACCEPTED`，非阻断、不阻止 PASS——因其是书源真实跳号而非隐藏缺项；无证据标记则仍 SUSPECT。）
- **规则3 控制台编码（Windows GBK 崩溃防护）**：层报告含 ⚠ · —— 等 GBK 不可编码字符，zh-CN 控制台管道输出会在收尾报告处抛 `UnicodeEncodeError`（实测 chaos-fractals：--all 全部校验完成后崩在 `audit_ignore._print_report` 的 ⚠，拿不到退出码）。防护已集中落在 `lib/boot.py::_force_utf8_stdio()`（每个入口脚本的 `_boot.setup()` 自动把 stdout/stderr 重配置为 UTF-8 + errors=replace），无需逐脚本处理；异常包装环境（IDE 捕获/非常规管道）下仍建议 `$env:PYTHONIOENCODING='utf-8'` 兜底。
- **规则4 `--fix` 批处理独占树（防手工修改被吞）**：`--fix` / `--all --fix` 运行期间**禁止并行手工编辑任何 `.md`**——批处理对每文件"读新→有变更才写回"，运行期插入的手工修改属 lost-update 高危窗口（2026-08-23 chaos-fractals 实测：批量运行结束回写后，同窗口期的手工编辑丢失）。正确姿势：先完成全部手工修改 → 单跑一次校验（不带 `--fix`）确认 → 再按需跑 `--fix`；或 `--fix` 结束后再做手工修改。另注意 F 层「裸 LaTeX 命令在数学环境外」类问题（naked `\bigcup`/`\max`/`\mathrm` 等）**不在任何 fixer 自动修复范围内，必须手工包 `$...$` / `$$…$$`**；`--fix` 对其零改动（沙箱实证），勿期待自动兜底。

## 出口条件
- 出口：`verify/script/verify_chapter.py --all` 对**该语言全部章节 `exit 0`**（`verify PASS + KaTeX OK`），且**收尾的 B 层编号 ignore agent 审计无 SUSPECT**（存在编号 ignore 条目时 `audit_ignore.py` 退出码须为 0；SUSPECT 即未通过）。

## 相关代码（路径相对 skill 根目录）
- `script/verify_chapter.py`：统一强制校验关卡（`--all` / `--fix`）。
- `script/register_all.py`：遍历 `verify/*/script/` 自动发现并注册校验层模块。
- `script/base.py`：`VerifyLayer` / `LayerRegistry` / `VerifyManager` / `DEFAULT_RESULT` / `VerifyContext`（所有层的基类与编排入口）。
- `script/report.py`：`print_result` 字节输出（与 `DEFAULT_RESULT` 键集同步）。
- `../config/verify_config/make_config.py`：配置生成。
- `../config/ignore_chN/manage_ignore.py`：维护忽略清单（ignore keys / figures）。

## 子流程
- **各校验层**：`verify/<snake>/<snake>.md`（脚本在 `verify/<snake>/script/<snake>.py`，见上方注册表表格链接）——每层一个可独立引用的公用子流程。

## 新增一个校验层（模块约定）
1. 在 `verify/<snake>/script/` 下新建 `<snake>.py` 模块（`<snake>` 为小写蛇形语义名）。
2. 在 `<snake>.py` 中定义 `VerifyLayer` 子类，设 `code='<唯一大写字母或 EXTRACT>'`、`name='<语义名>'`、`order=<整数>`、`auto_fixable=<bool>`（可修复再设 `fix_order`）；无需 `__init__.py`，`register_all` 遍历 `verify/<snake>/script/` 发现该模块。
   共用 helper 放 `verify/script/`（如 `base.py`、`fig_common.py`、`struct_labels.py`）；`register_all` 仅扫描 `verify/<snake>/script/` 形式的层包，故 `script/` 下的模块不会被当作层注册。
3. 写入 `<snake>.md`：按统一模板（目的 / 前置 / 步骤 / 本阶段规则 / 出口 / 相关代码 / 子流程）写本层 SSOT；若声明字节契约键，用 ```` ```contract-keys ```` 块。
4. `script/register_all.py` 经 `importlib` 扫描 `verify/*/script/` 自动发现（按裸名 `import`；无 `__init__.py`，下划线前缀模块跳过），**无需手动登记**；将本层加入上方注册表表格。
5. 如需被其他消费者单独引用，在入口脚本跑过 `lib.boot.setup()` 后直接 `from <snake> import <Class>` 即可（裸名 import，boot 已将 `**/script` 注入 sys.path）。
