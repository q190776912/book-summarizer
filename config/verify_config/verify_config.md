# `verify_config.json` 配置说明

> 书级配置文件，位于本书 `_extract/verify_config.json`。是 `verify_chapter.py` / `flows/write-source/structure/script/scan_skeleton` 的**唯一配置源**（配置缺失时 verify 硬失败，见 `config_setting` 流程 规则1；scan 仅告警安全网）。半自动生成脚本见 [`./make_config.py`](./make_config.py)（**需人工核对**，不声称自动正确）。

## 字段总览

| 字段 | 类型 | 说明 |
|------|------|------|
| `ordinal` | `List[GroupConfig]` | 必填。**分组选择器**：数组里每个对象 = 一组**共用同一条计数器**的条目标签（见下方「分组语义」核心节）。数组首元素 `type` 即 `primary_type`，自动反推编号模式与小节层级。 |
| `language` | `str` | 🔴 **无默认值，主配置必填**（no-default，与 `strict` / `chapter_first` / `section_scoped` 同列「主配置必填四件套」，由 `require_complete` 强制：主配置缺 `language` 即 `exit 2`）。取值 `'cn'` / `'en'` = **正文主体语言**，决定编号解析、条目标签匹配与渲染语种，须从本书实际体例确定，**不得静默回落 `'cn'`**（旧文档「默认 `'cn'`」＝禁止）。`make_config` 依 `primary_type` 家族派生并无条件写出，故生成的书恒通过；appendix/supplement 覆盖段可省略（= 继承正文）。 |
| `strict` | `bool` | 🔴 **无默认值，主配置必填**（no-default，由 `require_complete` 强制）：缺号是否严格判失败（`true`=结构性缺号即 FAIL，`false`=降级）。不得静默按 `true`——须依书确定后显式写。与 `chapter_first` / `section_scoped` / `language` 同列「主配置必填四件套」；其余结构开关（`exercise_shared_numbering` / `sections_global` / `numeric_local_sections` / `chapter_scoped_items` / `gm_bare_numbered` / `chapter_local_sections` / `chapter_local_numbering`）沿用「缺席=中性 False、探测只落 True」约定，不强制在场。 |
| `ignore` | `List[str]` | 章节忽略列表（合并旧 `known_gaps` + `ignore_keys` + `ignore_fig` 语义）。 |
| `formula` | `object?` | **仅书含公式序标时存在**：`{type, scope, ignore:[]}`（`depth` 由 `type` 经 `ORDINAL_DEPTH` 派生，字母/罗马型 15/16 经 `resolve_formula_type` 派生，均不单独配置；见 `config_setting` 流程 规则3）。🔴 **`scope`（1=book/2=chapter/3=section）为必填、无默认值**：只要声明了 `type`，缺 `scope` 或取值越界即在加载期 `ConfigError`（exit 2），不再静默按章级；`make_config.detect_formula` 从书证派生 scope，证据不足时**省略**交 agent 补定。🔴 **`bare_number` 同为必填、无默认值**：声明了 `type` 就必须显式带布尔 `bare_number`（强制在 `require_complete` 逐段门，非 `from_dict`；见下一行）。 |
| `exercise_shared_numbering` | `bool` | **练习与条目共用同一条章内计数器**的书（Lee《Intro to Smooth Manifolds》：Theorem 1.2 / Example 1.3 / Exercise 1.6 是同一条 1..N 序列上的连续槽位）置 `true`。B 层默认把练习/问题强制划入独立编号窗（`:ex:`，为 Katok 那种「练习按节重排」的书而设），对共享序列的书会把每个定理号报成「练习缺号」——整章数百条结构性假 BLOCKING。Problem 无论此开关如何都独立开窗（`N-M` 编号与条目的 `N.M` 不同形，合并会撞号）。默认 `false`。 |
| （无 `figure` 字段） | — | 🔴 **图序标不再单独成块**，而是 `ordinal` 里的一个 **Figure 组**：`{"type": <components>, "name": ["图","Figure","Fig",…], "scope": <components>}`。`type` 经 `ORDINAL_DEPTH` 派生的 `depth` 即图号**段数（components）**：`1`=全局整数 / `2`=章.图 / `3`=章.节.图 / **`0`=无图编号（显式零匹配）**。图号前缀词写进该组 `name`（Figure/图/Fig/Scheme/Illustration…），由 `lib.figure_io.load_fig_labels` 读取；`components`（=depth）由 `load_fig_components` 从组的 `type` 派生。🔴 **Figure 组必须存在**（2026-09-24 起）：`load_fig_components` 缺组直接抛 `ConfigError`、verify 全书中断，**没有任何静默回落**（旧「不放组即可，figure_io 回落默认」语义已废）。`make_config.py` 探测印刷图题系列自动落组——无图题系列的图书落 `type: 0`；手工修 config 同理，禁止删组。若需显式**零标签**（禁止任何图号前缀词），保留过渡 `{"figure": {"labels": []}}` 由 figure_io 识别为标记号（见下）。 |
| `formula.bare_number` | `bool` | 🔴 **无默认值（no-default，2026-10-01）**：凡 `formula` 块声明了 `type`（开启 Q 层）就**必须显式带布尔** `bare_number`，缺即在完整性门 `require_complete` `exit 2`（旧「默认 `true`」＝静默兜底，一律禁止）。含义：Q 层抽书源公式编号时是否**额外收录裸 `N.M`**（正文里任何数字 token 都算）。两类书须显式置 `false`：① **正文满是带号交叉引用**（Lee：满页 `(Fig. 1.2)`，外加 `1-11` 这种 Problem 标签）；② **印刷编号一律带括号**的扫描书——Apostol《Introduction to Analytic Number Theory》实测裸数字变体把**页码**（`205`）、**OCR 碎片**（`0`）、**表单元**（p277 Bernoulli 数 `42`）全收进独立真值集，ch10 一次报出 176 条幻影「漏写公式」。置 `false` 后只认显式形态 `(N.M)` / `Eq. N.M` / `Equation N.M` / `式（N.M）`。🔴 **强制层 = `require_complete` 而非 `from_dict`**（与 `strict`/`language` 同则）：真实书 config 里此前普遍缺席、探测器又可能判不交（留空），放 from_dict 会误伤程序化 / 测试构造的 formula map，故 `from_dict` 保持宽容、只在逐段完整性门要求在场；判据是 raw dict 里 key 在不在场，故显式 `false` 也照样通过。只含 `ignore`/`known_book` 而无 `type` 的**登记式**残块不选体例、豁免本门。`make_config` 现由 `detect_bare_number` **据书页证据探测** `bare_number`（逐块比较「公式号落点」里裸排 `N.M` vs 括号/`Eq.`/`式` 标注形态：括号主导且裸落点≈0→`false`；裸落点成规模→`true`；样本过少或混叠无明确优势→判不交、**留空**，由本门挡下后交 agent 依书补定；单级/字母/罗马章位等**恒不 emit 裸变体**的 inert 形状给可复核的显式 `true`——该值对其抽取无作用，非静默兜底）。操作者旧登记值优先由 `_load_old_formula` 回贴、探测器不覆盖，故 `--force` 重生成对判得清的书多能自动补；存量未回填且探测仍判不交的真实书会被本门挡下，正是提示其补定。 |
| `section_types` | `List[int]` | **逐层级**列表，从**章层级（元素 0）**排到最深的 `## §` 层级；每个元素 = 该层级 `## §` 标题携带的数字段数（ordinal depth），**不是**"章/节/小节"角色名：`1`=一级序标 `## §N`、`2`=二级序标 `## §N.M`、`3`=三级序标 `## §N.M.K`、`4`=四级序标 `## §N.M.K.L`、`5`=**字母标号子节**（Karlin/Arnold 体例原书印 `A. Title`，md 写 `### §A`，父节靠位置；Arnold 式附录的字母**节**也归此形态语境）、`0`=**无序号标**。深度由段数经 `SECTION_TYPE_DEPTH` 派生，**不单独配置**。**列表长度必须等于章节层级总数（章计入）**——单层级书是 `[0]`、章+无序号标小节的书是 `[0, 0]`（两个层级，**不能合并成一个**）。多数由 `primary_type` 自动反推（见 `ORDINAL_SECTION_TYPES`，标准书会 prepend 章前缀 `1`）；仅四级子小节 `1.1.1.1` 需显式覆盖 `section_types`。「章=1/节=2」只是**标准书**下这些段数的*典型称呼*，并非硬语义——一本书完全可以 `section_types: [1, 1, 1]` 或 `[0, 0]`（Silverman）。缺节闸门对含 `0` 的层级按「位置/数量」比对、绝不编造 `## §N`。 |
| `sections_global` | `bool` | **全书全局单序标节号书**（Arnold《数学方法》：节印 `§12．变分法`，§1..§52 跨章连续、首分量**不是**章号）置 `true`。D 层通用路径据此豁免「token 首分量==章号」前缀要求（该要求对全局节号书毫无意义且必产幻影尾节），改为「契约节号 ∪ md 已写」交集验收；配合 `section_types` 含 role `5` 时校验裸字母子块（原书印 `A. 变分`，父节靠位置；md 写 `### §A`）。与 `chapter_local_sections` 正交（那是每章重起）。默认 `false`，标准 §C.S 书零影响。 |


### `chapter_local_sections` 自动探测（2026-12-22）

`chapter_local_sections` 原属「只能人工声明」的结构开关（`make_config --force` 仅从旧账回贴）。现新增**整书全页**指纹探测：页顶带（y<150）反复印 `C.N. Title`、正文带（y≥170）印同号同题的 `N. Title`，且正文页不晚于该页眉首现页；要求 >=2 章 × 每章 >=2 节同时命中（Katok 命中 20 章，跨 61 书其余零命中）。命中即写 `chapter_local_sections: true`，使 `build_structure` 走 `_chapter_local_sections_from_markdown` / `_find_chapter_local_section_page`，按正文节头定锚，不再把页眉当节头。其余章内重起体例仍可人工声明；探测异常一律 `(False, {})`，保守不动其它书。判据测试 `config/verify_config/tests/test_chapter_local_sections_detection.py`。


🔴 **图号段数（`components`）现在 = Figure 组的 `depth`**，由该组的 `type` 经 `ORDINAL_DEPTH` 派生（`type:1`→段数1、`type:2`→2、`type:3`→3），**不再写独立的 `components` 字段**。三种体例：
- `1` = **全局整数序列**（如 Kreyszig "Fig. 1" / "Fig. 23" … 全书连续编号到 ~270）。此类书 Figure 组用 `{"type":1,...}`，否则 "Fig. 23" 因只有 1 段被正则判为非图号，全部图沦为未命名。
- `2` = 章.图（"Fig. 3.1"），**历史默认行为**（Figure 组 `type:2`）。
- `3` = 章.节.图（"Fig. 3.1.2"），更严格（Figure 组 `type:3`）。

`lib/figure_io.build_fig_label_re(labels, components)` 据此生成对应段数的捕获组；`load_fig_label_re(out_dir)` 从 `ordinal` 的 Figure 组一次性读取 `labels`(name) + `components`(depth)。OCR 鲁棒性：`fig_label_alt` 对含 `i` 的前缀额外生成 `[il]` 变体，容忍 "Fig."→"Flg."（i 误读为 l）这类扫描噪声。

## `ordinal` 数组：分组语义（核心）

`ordinal` 之所以是**数组**而非单个对象，唯一的理由就是——**条目标签按"是否共用同一条计数器"分组**：

- **同一个对象（`name` 数组）里的标签 = 一同升序、共用一条计数器的标签**。例如 Kreyszig 的 `Definition / Theorem / Lemma / Corollary / Example` 共用同一条"节内连续号"，所以放进同一个 `name`：`["Definition","Theorem","Lemma","Corollary","Example"]`。
- **不是一同升序、各自独立计数的标签 = 新增一个对象**，绝不塞进别的组的 `name` 里。例如 Kreyszig 的 `Problem` 是节末独立编号（自己从 1 起号、不与主类交织），必须单独成组：`{"type":3,"name":["Problem"],...}`。
- 一句话判据：**"一同升序就放一起，不是就不能放一起。"**

### 为什么分组必须准确（与编号校验的因果）

B 层（`item_numbering_integrity`）的编号连续性/缺号检查**在组内部**进行，且**不同组永不合并**：

- 正确分组（每组 = 恰好一条真实计数器）：组内编号拼成一条连续升序序列，校验能找到**真正的**缺号。
- 把两条独立计数器误放进同一组 → 它们的编号拼不到一条连续序列 → 产生**假缺号**（误报缺号）。
- 把一条计数器误拆成两组 → 每组只见序列的一部分 → 同样产生**假缺号**。

⇒ **分组的唯一正确标准 = 标签是否共用同一条计数器**，与标签叫什么名字无关。

### `name` 匹配规则（中英双语规范化）

- `name` 里的字符串是"标签类别"，经 `_canon_label` 规范化后再与条目标签比对，所以**中英文自动对齐**：`定理`↔`Theorem`、`定义`↔`Definition`、`练习`↔`Exercise`/`习题`、`评注`↔`Remark`/`注`/`Note`、`例`↔`Example`、`命题`↔`Proposition`、`公理`↔`Axiom` 等。
- 某条目标签匹配不到任何具名组的 `name` → 落入 **`uncat` 兜底组**（`uncat_group()` 回退到 `ordinal[0]`）。
- 实践中两种合法用法：
  1. **整本书只用一个计数器**（最常见）：直接一个 `uncat` 组即可，B 层把全部条目当一条序列校验连续性。
  2. **书里有多个独立计数器**（如习题单独编号）：拆成多个具名组，并保留一个 `uncat` 组兜底未显式列出的标签。

### 主类与 Remark/Exercise 的判定约定

- **主类**（定义/定理/引理/推论/命题/例/公理）在绝大多数书里**共用同一条主计数器**，因此默认同组。`make_config` 也默认把主类视为同组，并通过扫描数据来确认。
- **Remark（评注/注/Note）与 Exercise（习题/练习/Problem）**是否进主组，唯一标准仍是"是否与主类一同升序"：
  - 若它们和主类交织共用一条号 → 进主组 `name`；
  - 若它们各自独立计数（如节末习题 `Problem 6.3-2` 与正文 `Definition 6.3-2` 在同一窗口各自从 1 起号、甚至同号碰撞）→ **独立成组**。
- ⚠️ **并行独立计数器的判别信号**：同一 scope 窗口内（如同一 `章.节`）候选标签与主类**出现相同的末位号**（数字碰撞），即二者并行编号、互不连续 → 必须分拆，不可因"没各自归 1"就误判为同组。`make_config` 的 `_shares_main_counter` 正是据此决定 Remark/Exercise 是否独立成组。

### `primary_type` 与默认派生

- `primary_type` = **第一个非 `uncat` 组**的 `type`（`primary_group()`，全 `uncat` 时回退 `ordinal[0]`）。它驱动小节层级（`ORDINAL_SECTION_TYPES`）与默认语言（`ORDINAL_LANGUAGE_DEFAULT`）的反推。
- `language` 在 `from_dict` 里按 `primary_type` 家族**尽力派生**（CN 家族→cn，EN 家族→en），仅供程序构造 / 文件缺失路径兜底、避免崩解；🔴 **真实书的完整性闸 `require_complete` 现在要求主配置显式声明 `language`**（no-default，见「字段总览」），这一派生**不再是允许的真实书默认**——`make_config` 依家族派生后无条件写出，手写/legacy 缺项即 `exit 2`。

## GroupConfig 字段

| 字段 | 类型 | 说明 |
|------|------|------|
| `type` | `int`（0–4、8–14） | 编号风格码，**同时编码段数（depth）与结构风格**（见下「类型表」）。`depth` 由 `type` 经 `ORDINAL_DEPTH` 派生，不再作为独立字段。 |
| `name` | `List[str]` | 该组覆盖的**标签类别**（如 `["定理","定义"]`；可含中英文，靠规范化匹配）。同组标签共用一条计数器。🔴 **无默认值**（no-default，与 `type` / `scope` 同则）：声明了真实体例（`type != 0`）的组**必须显式给出非空**字符串数组，缺失 / 空数组 `[]` / 非数组 / 含非字符串元素一律 `exit 2`——绝不再悄悄回落 `["uncat"]`（省略＝伪造「本组不匹配任何具名标签」这一体例事实）。**通用兜底桶须显式写 `["uncat"]`**（这是作者的真实决策，允许，但必须写出来）。唯一例外：`type 0`（UNNUMBERED）组 name 无语义，允许省略（占位 `["uncat"]`，与 scope 对 type 0 的豁免对称）。`make_config` 每条生成分支都显式写检出标签，故 `--force` 重生成产出必可通过本校验。`GroupConfig` dataclass 的 `["uncat"]` 默认仅覆盖程序化构造，不是加载默认。 |
| `scope` | `int` | 计数器重置边界：`1`=全书（book）/`2`=章（chapter）/`3`=节（section）。🔴 **无默认值**（no-default）：声明了真实体例（`type != 0`）的组**必须显式给出** `scope`，缺失或非法（越界 / 非整数）一律 `exit 2`——绝不再悄悄回落 `scope=2`，重置窗口设错会致跨章/跨节计数串号。唯一例外：`type 0`（UNNUMBERED，无编号）组的 scope 无语义（永不参与重置），允许省略。`make_config` 每条生成分支都显式写 scope，故 `--force` 重生成产出必可通过本校验。 |

### `type` 类型表（0–4、8–14）

> 合法码集合 = `ORDINAL_CODES`（`verify_config.py`）；`type` 只取上表列出的码。

| code | 名称 | 段数(depth) | 编号样式 | 具体示例 | 代表书/风格 |
|------|------|----------|---------|---------|-----------|
| 0 | unnumbered | 0 | 条目**不带编号** | `Definition.` / `定理`（裸标签，无数字） | 条目无编号书；亦为「未声明 `ordinal`」的内部兜底 |
| 1 | single | 1 | 单级（仅一个连续号，无章/节位） | `定义 1` / `Theorem 1` | 单级编号书 |
| 2 | two_level | 2 | CN 两级 `N.M`（节优先；无章过滤，定理族共用一条连续号） | `定义 1.1` / `定理 2.3` / `引理 4.5`（章.号） | 中文二级标签 |
| 3 | three_level | 3 | CN 三级 `N.M.K` | `定理 1.2.3` / `定义 3.2.1` / `引理 2.4.7`（章.节.号） | 多数中文教材（如 Kreyszig 中文版） |
| ~~4~~ | ~~en~~ 🔴已弃用→并入 2 | 2 | （历史码，加载期不再映射，出现即 `exit 2`）EN 两级 `N.M`（章优先；富英文标签词） | **现配置为 `{"type":2,...}`**（见 type 2 行） | 英文两级书（如 Strogatz） |
| 8 | vakil | 3 | EN 三级、**数字在前**（`N.M.item`，习题用字母位 `N.M.A`） | `Theorem 1.2.3` / `Exercise 1.2.A` / `Proposition 4.5.B`（章.节.号） | Vakil《Foundations of Algebraic Geometry》 |
| ~~9~~ | ~~en3~~ 🔴已弃用→并入 3 | 3 | （历史码，加载期不再映射，出现即 `exit 2`）EN 三级、**标签在前** `C.S.N`（显式英文标签词，天然排除图号/公式号） | **现配置为 `{"type":3,...}`**（见 type 3 行） | Lasota & Mackey《Chaos, Fractals, and Noise》 |
| 13 | app | 3 | 附录**字母章位**三级：章位是**单字母**（A/B/C…）而非数字，条目 `Label A.S.N`、节标题 `A.S`（如 `A.1 Categories` / `A.6 Adjoint Functors`） | `Definition A.1.1` / `Theorem A.6.2` / `Example A.3.4` / `Exercise A.4.1`（字母章位.节.号） | Weibel《An Introduction to Homological Algebra》Appendix A |
| ~~10~~ | ~~cn3lab~~ 🔴已弃用→并入 3 | 3 | （历史码，加载期不再映射，出现即 `exit 2`）CN 三级「**标签紧贴编号**」：`labelC.S.N`（中文标签与三级编号**无空格紧贴**，且**同一 `C.S.N` 编号被多种标签复用**——定义/定理/推论/例各自独立计数，定义1.3.1 与 定理1.3.1 同印 ".1" 但属不同条目） | **现配置：仍 `type 3`，但按标签族拆成多个 ordinal 组**（定义/定理/推论/例 各自成组、均 `type:3`；习题独立编号用 `type:1`；图另立 `type:3` 组）——独立计数器靠**分组**实现，而非旧 type 10。🔴 切勿用单个 `type:3` `uncat` 组（会把同节内定义/定理并成一条计数器 → B 层假缺号） | 常庚哲/史济怀《数学分析教程》等中文教材（标签紧贴编号、同号多标签） |

> `depth`（段数）一律由 `type` 经 `ORDINAL_DEPTH` 派生，上表「段数(depth)」列即为其唯一来源；配置里**不要**再写 `depth` 字段。

> 🔴 **CN 三级「标签紧贴编号」书（旧 cn3lab / type 10）的正确配置**：`type 10` 已于 2026-09-21 退役并入 `type 3`，加载期不再有任何透明映射（写 `type 10` 直接 `exit 2`）。但「同一 `C.S.N` 编号被定义/定理/推论/例多种标签复用、各自独立从 1 起号」的语义**仍须保留**——现由**按标签族拆分 ordinal 组**实现：`ordinal` 里定义、定理类、例（以及独立编号的习题、图）各自成一个组，全部 `type: 3`（习题若单级则 `type: 1`）。这样每个标签族各自计数，契约键 `1.3-1` 在「定义组」与「定理组」里是不同条目、互不覆盖。`make_config.py` 探测到该体例时会**自动按标签族拆成多个 `type 3` 组**。🔴 若你手改配置，务必保持分组，**切勿塌成单个 `type: 3` `uncat` 组**——那会把同节内"定义1.3.1 / 定理1.3.1 / 推论1.3.1"并成一条计数器 → 契约键 `1.3-1` 一号多义 → B 层假缺号（TAIL/EXTRA）、门控假报「编号不递增」。

## 分章配置 map：verify_config.json 的 `ch` / `appendix` / `supplement`

> 一些书的**正文 / 附录 / 补篇三者编号体例不一致**（最典型：正文是数字三级 `Theorem 10.9.13`，附录/补篇换成字母章位 `Definition A.1.1` / `Theorem S.1.1`；标签集、小节层级、计数器重置边界也可能不同）。把三者约定硬塞进同一份扁平配置必然顾此失彼。因此 `verify_config.json` 写成**外层 map**，由 `chapter_map` 的 `kind` 路由到对应子配置：

```json
{
  "ch":        { "ordinal": [...], ... },   // kind=1 正文章
  "appendix":  { "ordinal": [...], ... },   // kind=2 附录章（可选）
  "supplement":{ "ordinal": [...], ... },   // kind=3 补篇章（可选）
  "_special_same_style": ["appendix"]       // 可选：make_config 已扫过该 kind 并判明「与正文同体例」
}
```

- **顶层带 `ordinal`（旧扁平格式）** → 视作只有正文；缺失的 appendix/supplement 回退主配置，行为与历史**完全一致（零回归）**。
- **顶层是 map（含 `ch`）** → 按 kind 路由：kind=1→`ch`、kind=2→`appendix`、kind=3→`supplement`；某类缺省即回退 `ch`。
- **`_special_same_style`（已裁决的回退）** → 值是 make_config **扫过其页区间**并判明编号首段仍是数字章号（即与正文同体例，无需独立子配置）的 kind 清单。`config_for_chapter` 对这些 kind 的回退**静默**（那是正确行为，不是错配）；没被扫过的 kind 仍发警告。Serre GTM42 实测：附录无字母章位编号，`--force` 重生成永远只会重复同一结论，因此警告的补救口径必须是"这条声明落账"，而不是"再跑一次 --force"。
- **生成**：由 `make_config.py` 分别扫各 kind 的页区间半自动产出（同样打 `_provenance` 戳、同样过 `_extraction_done.json` 上游闸——**无手写侧门**）；检测偏差直接改 `verify_config.json` 本身即可（`make_config.py` 在文件已存在且非 `--force` 时跳过，不会覆盖手动修改）。
- **校验**：`require_complete()` 对三类子配置套用**同一套闸门**（ordinal 必为合法数组、type∈合法码、section_types 角色码合法）。

🔴 **缺子配置的回退不是无害的（Lee 2e 实测）**：书的附录条目印作 `Theorem A.1`（字母章位），回退到数字章号的正文配置后，`config_for_chapter` 的 chapter-first 数字比对把这些条目**全部判为跨章引用丢弃**——build_structure 抽出 0 条，整附录被塞进单个 description 节点（数万字符原始 OCR），而下游一切「照常运行」。因此：
  * `ConfigLoader.config_for_chapter` 遇到**未被裁决**的缺省回退时发**一次性 stderr 警告**（`_warn_missing_special_config`，进程级去重）——看到它就说明该书的 verify_config.json 需要升级；kind 已在 `_special_same_style` 里声明的则静默（同体例是结论，不是漏配）；
  * `make_config.py`（非 `--force`）对已存在的外层 map 做**增量升级**：缺 `appendix`/`supplement` 键而书的章节映射确有该 kind 的章时，自动补写该键（既有键原样保留，`--force` 才整份重生成）；扫过后判明同体例的，补写的是 `_special_same_style` 声明。补写了子配置的必须**重跑 build_structure 重建这些章的契约**。

### 章类判定与路由（`ConfigLoader.chapter_kind` / `config_for_chapter`）

与分章契约命名（`chapter_label` 依 `kind` 把数字章写成 `ch{N}`、附录章 `appendix{X}`、补篇章 `supplement{S}`）**严格同源**：

1. `chapter_map.json` 显式 `kind`（1 章 / 2 附录 / 3 补篇）优先；
2. 章名含 `Appendix`/`附录` 或 `Supplement`/`补篇`；
3. 章号**非数字**（字母章 `A`/`B`/`S`/…）回退为附录。

🔴 **Supplement（补篇）与 Appendix（附录）是两个不同概念**——Katok 书的 Supplement（S.x.y 编号）是补篇而非附录。二者分别落键（`appendix` / `supplement`）、分别路由、分别命名（侧车 `ignore_appendix{A}.json` / `ignore_supplement{S}.json`、契约 `appendix{A}.json` / `supplement{S}.json`），**绝不可让 Supplement 回退到 Appendix 配置或被称作 appendix**。

非字母章书完全不受影响：每个正文章都是数字章号 + 普通章名，`chapter_kind` 一律返回 `KIND_CHAPTER`。

### 路由（`ConfigLoader.config_for_chapter`）

按 kind 选定基底子配置（缺省回退 `ch`），再叠加该章侧车 ignore（文件名段走 `chapter_label`：数字章 `ignore_ch{N}.json`、附录章 `ignore_appendix{A}.json`、补篇章 `ignore_supplement{S}.json`）。三类配置互不污染。

### 键规范化（md 侧 / 契约侧）

`type 13` 的条目键形如 `定义A.1-1`（规范中文标签 + 字母章位 `A.S` + `-` + 条目号 `N`）。`lib/key_parse.py`（md 侧 `keys_in_md`）与 `verify/script/structure_io.py`（契约侧 `read_structure_items`）均按同一规则把 `Definition A.1.1` / `A.1.1`（裸号）规范化为该键，确保 B 层对账无误。附录章位是**单字母**（可含 C/D/M 等罗马同形字母），与罗马数字串章位（多字符 `[IVXLCDM]+`）正则不可混用，故独立成码。

## 如何选定每个 group 的 `type`（判定树）

> 判定树**只用于确定各组的 `type`**（即编号风格码）；分组（哪些标签同组）由上一节"是否共用计数器"决定。配置在源语言初稿全部完成后统一生成（`make_config.py` 可半自动探测，但判定不清时以此树为准、人工核对）。翻译派生版不参与配置生成。

读 TOC / 抽一页原文，看编号长什么样？

- 编号形如 定义1.1 / 定理1.1 / 引理1.2 …（只有 章.号 两级，且 定理族共用一个连续号）→ 两级 + 双计数器（中文二级标签）→ `{"type":2,"name":["uncat"],"scope":2}`
- 编号形如 1.1-2 / 3.2-7（三级 章.节-号）→ 默认 three-level → `{"type":3,"name":["uncat"],"scope":3}`（CN 三级书通常设 `scope:3`，不要用 make_config 默认的 `scope:2`）
- 英文书编号形如 Theorem 1.2 / Lemma 3.4（EN 两级，无章号位）→ `{"type":2,"name":["uncat"],"scope":2}`（旧 type 4 已退役并入 2）
- 节基 EN 两级（如 Fraleigh：按节编号、首数是节号、无章号位）→ **并入 type 2**，并设 `"chapter_first": false` + `"section_scoped": true`：`{"ordinal":[{"type":2,"name":[...合并后的文本标签...],"scope":2}],"chapter_first":false,"section_scoped":true,"language":"en"}`。`chapter_first:false` 让抽取/结构/校验把 key 首数当作「节」而非「章」；`section_scoped:true` 让抽取器额外捕获「数字在前」标题（`26.4 Lemma`）与编号图表（`Table 1.20` / `Figure 3.6`）。
- Vakil 风格 EN 三级、数字在前（如 `1.2.3` 条目、`1.2.A` 习题）→ `{"type":8,"name":["uncat"],"scope":3}`
- 不确定 / 跑 verify 出现负偏移的 "1.x-y"（x、y 比真实条目小很多）→ 几乎肯定是三级正则误吃公式/枚举 → 先用 `verify_chapter.py`（消费分章契约 `book_structure/ch{N}.json`）或人工核对确认真实条目齐全；确为两级书设 `type:2`，确为三级书但有几个真·OCR 噪点用 `--ignore` 登记（写入 `_extract/ignore_ch{N}.json`，附 `ignore_ch{N}.md` 举证）

> 以上为单组（combined，单个 `uncat` group）最简写法。若某书每类条目独立计数（如 Koopman 的 Theorem/Lemma/Definition/… 各自从 1 起号），须把 `ordinal` 拆成多个具名 group（每个 label 一类），并保留一个 `uncat` 兜底组，例如 `{"ordinal":[{"type":2,"name":["Example"],"scope":2},{"type":2,"name":["Theorem"],"scope":2},…,{"type":2,"name":["uncat"],"scope":2}]}`（见 `verify/item_numbering_integrity/item_numbering_integrity.md`）。

## `from_dict` 严格校验

- 旧整型 `{"ordinal": int}` / 字符串 `ordinal` **直接拒绝**，提示重跑 `make_config --force`（`exit 2`）。
- 🔴 **`type` 必须显式声明，无默认值**（no-default / must-match）：组里缺 `type`（或缺 `ordinal` 整键）**一律拒绝并报「编号体例匹配不成功」**（`exit 2`），**绝不默默套用 type 3**——凭空补一个三级方案＝伪造体例，会把整本书按错误体例解析。
- 🔴 **`scope` 必须显式声明，无默认值**（no-default / must-match）：凡声明了真实体例（`type != 0`）的组**必须显式给出** `scope`∈{1,2,3}，缺 `scope` 或非法（越界 / 非整数）**一律 `exit 2`**——绝不再悄悄回落 `SCOPE_CHAPTER`（scope=2）。计数器重置窗口设错会致跨章/跨节计数串号、伪造缺号，与 `type`/`formula.scope` 同一 no-default 原则，判不清一律交人工/agent 依书体例定夺。**唯一例外**：`type 0`（UNNUMBERED，无编号）组的 scope 无语义（永不参与重置），允许省略（写了则照常校验合法性）。`make_config` 每条 ordinal 生成分支都显式写 scope（含继承分支与 `_repaste_old_scopes` 只覆写不删），故 `--force` 重生成产出的配置必可通过本校验。
- 🔴 **`name` 必须显式声明，无默认值**（no-default / must-match，与 `type`/`scope` 同则）：凡声明了真实体例（`type != 0`）的组**必须显式给出非空**字符串数组 `name`（本组要匹配的条目标签集合），缺 `name` / 空数组 `[]` / 非数组 / 含非字符串元素**一律 `exit 2`**——绝不再悄悄回落 `["uncat"]`（省略＝伪造「本组不匹配任何具名标签」这一体例事实）。通用兜底桶须**显式**写 `["uncat"]`（真实决策，允许，但必须写出来）。**唯一例外**：`type 0`（UNNUMBERED）组 name 无语义，允许省略（占位 `["uncat"]`，与 scope 对 type 0 的豁免对称；一旦写了仍按非空数组校验）。`make_config` 每条 ordinal 生成分支都显式写检出标签，故 `--force` 重生成产出必可通过本校验。
- `type 0`（UNNUMBERED，段数 0）**可由用户显式声明**：表示本书**条目不带编号**（`Definition.` / `定理` 之类裸标签，无数字）。它同时是「未声明 `ordinal`」时由代码内部产生的兜底组。`depth` 对 type 0 投影为 **0**（不是幻影的 3）。⚠️ 节的体例是**正交的独立轴**：`type 0` 只说明条目无编号，节仍按 `section_types` 各自判定；无数字小节书（`## § <标题>`）须显式写 `section_types: [1, 0]`（role 0 = 无序号标层级）。
- 逐组校验：`type` ∈ `ORDINAL_CODES` = {0,1,2,3,8,12,13,14}（`depth` 由 `type` 经 `ORDINAL_DEPTH` 派生，不单独校验；两级序标 + `chapter_first:false` 组合用 type 2；13/14 = 附录字母章位三级/两段；0 = 条目无编号）、`scope`∈{1,2,3}，否则 `exit 2`。🔴 已弃用码 4/9/10/11 不再登记（4→2、9/10→3、11→1），出现即 `exit 2`——加载期不做透明映射，存量 config 须改写为规范码。
- 无 `uncat` 组不自动追加、不警告（`uncat` 是显式决策；无 `uncat` 时 `uncat_group()` 回退 `ordinal[0]`）。

## 顶层字段：`chapter_first` / `section_scoped`

这两个字段**无默认值、主配置必填**（no-default，与 `strict` / `language` 同列「主配置必填四件套」，由 `require_complete` 强制：主配置缺任一项即 `exit 2`，绝不静默兜底）。取值**须从本书体例确定**——`make_config` 无条件写出这四项，故生成的书恒通过，只有手写/legacy 缺项才被挡。**与 `ordinal` type 代码无关**——任何 type 只要节基都会启用。

- **`chapter_first`（bool，必填、无默认）**：条目 key 的首个数字究竟是**章**还是**节**（不限于 EN 两级；节基 EN 书如此，但节基语义本身跨 type 成立）。
  - `true`（章基书，如 Strogatz / Koopman）：`"Theorem 6.1"` = 第 6 章第 1 条，段号取 `"6.1"`。
  - `false`（节基书，如 Fraleigh）：`"Theorem 8.1"` = §8 第 1 条，首数即「节号」，段号取 `"8"`。
  - 影响抽取（`extract_items_en` 的跨章前向引用过滤）、结构（`build_structure._section_of_key` 派生段号）、校验（`check_structure_completeness` 的 canon 解析）。
- **`section_scoped`（bool，必填、无默认）**：节基书（`chapter_first:false`，**不限 type**）置 `true`；让抽取器额外捕获**数字在前**标题（`26.4 Lemma`、`24.2 Corollary`）与**编号图表**（`Table 1.20` / `Figure 3.6`），因为节基来源把文本条目与图表共享同一个 per-section 计数器。章基书须显式写 `false`（其来源不这么印，开启也不会多抓，但为明确语义不得省略、不静默兜底）。

> `make_config.py` 在 `chapter_map.json` 声明 `"chapter_first": false` 的节基书（任何 type）时，会自动写出这两个字段，并把全部 label（含 Table/Figure）collapse 为单组合并计数器。

## JSON 示例

> 🔴 以下示例聚焦 `ordinal` / `formula` 体例，是**片段**：一份真实**主配置**还必须显式带「主配置必填四件套」`strict` / `chapter_first` / `section_scoped` / `language`（no-default，由 `require_complete` 强制，缺失即 `exit 2`）。部分示例为省篇幅未列出（有的已带 `strict` / `language`）。`make_config.py --force` 会自动写出这四项——手填时勿漏：章基书 `"chapter_first": true, "section_scoped": false`，节基书反之，`strict` 依书判定，`language` 取正文主体语言 `"cn"` 或 `"en"`。

**多独立计数器书（Kreyszig，正确分组范本）** — 主类共用一条节内计数器，`Problem` 独立成组；`Axiom/Note/Proposition/Remark` 无真实标题或纯噪声，不进配置：

```json
{
  "ordinal": [
    {"type": 3, "name": ["Definition", "Theorem", "Lemma", "Corollary", "Example"], "scope": 3},
    {"type": 3, "name": ["Problem"], "scope": 3}
  ],
  "strict": true,
  "language": "en",
  "formula": {"type": 1, "scope": 3, "ignore": [], "bare_number": true}
}
```

CN 三级（含公式序标，单组最简写法）：

```json
{
  "ordinal": [{"type": 3, "name": ["uncat"], "scope": 2}],
  "strict": true,
  "language": "cn",
  "formula": {"type": 2, "scope": 2, "ignore": [], "bare_number": true}
}
```

EN 两级：

```json
{
  "ordinal": [{"type": 2, "name": ["uncat"], "scope": 2}],
  "strict": true,
  "language": "en"
}
```

指定图序标体例（本书图号用 "图" / "Fig"，章.图体例 → Figure 组 `type:2`）：

```json
{
  "ordinal": [
    {"type": 3, "name": ["uncat"], "scope": 2},
    {"type": 2, "name": ["图", "Fig"], "scope": 2}
  ],
  "language": "cn"
}
```

全局整数图号书（如 Kreyszig，图号 "Fig. 1" … "Fig. 270" 连续 → Figure 组 `type:1`；主类共用一条节内计数器、`Problem` 独立成组）：

```json
{
  "ordinal": [
    {"type": 3, "name": ["Definition", "Theorem", "Lemma", "Corollary", "Example"], "scope": 3},
    {"type": 3, "name": ["Problem"], "scope": 3},
    {"type": 1, "name": ["Fig", "Figure"], "scope": 1}
  ],
  "language": "en",
  "formula": {"type": 1, "scope": 3, "ignore": [], "bare_number": true}
}
```

无图序标（🔴 **仍须放 Figure 组**，用 `type: 0` 显式声明「无图编号」——`load_fig_components` 缺组即抛 `ConfigError` 中断全书 verify，2026-09-24 起无静默默认；`make_config.py` 会自动探测图题并落此组）：

```json
{
  "ordinal": [
    {"type": 3, "name": ["uncat"], "scope": 2},
    {"type": 0, "name": ["Figure"], "scope": 2}
  ],
  "language": "cn"
}
```

> 🔴 若需**显式零标签**（严格禁止任何图号前缀词、不回落默认前缀 `["图","Figure","Fig"]`），保留过渡写法 `{"figure": {"labels": []}}`——`lib.figure_io.load_fig_labels` 仍识别空数组 `[]` 为"无图标签"标记号，返回真正的零匹配集。注意这与上面的 `type: 0`（零**分量**，图号段数为 0、不匹配任何编号）是两个正交通道：普通"无图书"用 `type: 0` 即可，无需 `labels: []`。

## 附录：小节标题 `§` 的 OCR 漏识诊断（D 层）

本项目实测到的现象（D 层 `section_continuity` 统一容忍，机制见 `verify/section_continuity/section_continuity.md`）：

| 真值 | OCR 误读 | 出现位置 | 处理 |
|---|---|---|---|
| §1.6 | `81.6` | Ch1 尾部 | D 层 `section_continuity`（`D_SEC_HEAD_A`）统一容忍 §/S/8 OCR 变形 |
| §2.5 | `S2.5` | Ch2 | D 层 `section_continuity`（`D_SEC_HEAD_A`）统一容忍 §/S/8 OCR 变形 |
| 普通 § | `§ 6.6`（中间有空格） | 多章 | D 层 `D_SEC_HEAD_C` 处理短块 |

> 注意：D 层 `section_continuity` 的 `sec_re`（`D_SEC_HEAD_A` 等）只容错 `§/S/8` 三种开头；若某节在分章契约（`book_structure/ch{N}.json`）扫描结果中缺失，先用 `--verbose` 看原始文本，再人工确认是否又是一种新的 OCR 变形。
