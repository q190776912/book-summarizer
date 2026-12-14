# F 层 — FORMAT（format_verify，统一格式校验）

> 本文件是 **F 层（统一格式校验层）** 的唯一权威详情（SSOT）。语义 / 阈值 / `--fix` 范围 / 实现均只在此描述；汇总索引与全局架构见 [`../verify.md`](../verify.md)。
> **新增 / 修改本层只改此文件 + 汇总表加一行 + 必要代码**，不要在其他文档重复描述。
> **注册机制**：本层脚本位于 `verify/format_verify/script/format_verify.py`，由 `verify/script/register_all.py` 用 `importlib` 按裸名扫描 `verify/*/script/` 自动发现并注册。`code = 'F'` 是稳定字母代号（被 `SKILL.md` 与 per-book 记忆广泛引用，**不可更改**）；新增层无需改 `register_all.py` / `VerifyManager` / CLI。

## 目的
统一全部「格式」类校验：KaTeX 渲染校验 + 引用块连续性/嵌套/例证空隙 + 结构标签守卫（4 子项）+ 条目分隔符完整性/条目内分隔符 + 证明-列表间距 + 分隔符空行 + 标题上方空行 + 数学块引用泄漏 + 引用块空行过多。任一子项非空即整章 FAIL（KaTeX 与结构类同阻断）。

## 步骤（实际校验流程）
全部检测函数为内联实现（与原九个格式校验逐字一致，超长公式行检测独立成模块），`run()` 一次性返回下方 21 个字节契约键。本子流程按如下步骤逐项校验（仅描述「做什么」，具体判定标准见下方 `## 规则`）：

1. 加载章节 markdown，并调用 `verify/format_verify/script/check_katex.py` 子进程做 KaTeX 真渲染校验。
2. 扫描显示公式块，检查「单行过长 → `\tag` 与公式重叠」风险（`long_formula_rows`，WARN 非阻断，阈值见 `long_row_check.py`）。〔**当前默认关闭**：`LONG_FORMULA_CHECK_ENABLED` 为假时本项恒返回空列表；恢复设环境变量 `BOOKSUM_LONG_FORMULA=1`。〕
3. 扫描 `>` 引用块，检查连续性 / 嵌套 / 例证空隙（原 G 层）。
4. 扫描结构标签守卫——结构标签在引用块内 / 陈述内容误包 / 无标签引用块 / 须进引用块的标签在顶层（原 H 层，4 子项）。
5. 检查条目间分隔符完整性——连续 item 间缺 `---`（原 I 层）。
6. 检查条目内分隔符误用——`---` 落在条目块内部（标题↔子点 / 子点↔子点）（原 J 层）。
7. 检查证明-列表间距——编号列表紧接 `> **证明**` 缺空行（原 K 层）。
8. 检查分隔符上下空行——`---` 上下缺空行（原 L 层）。
9. 检查数学块引用泄漏——`$$...$$` 内有 `>` 行，以及引用块 `> $$ … > $$` 的**围栏内**空 `>` 行（原 M 层，2 子项）。
10. 检查引用块空行过多——`>` 块内连续空 `>` 行超过 1（原 N 层）。
11. 检查标题上方空行——任意 ATX 标题（`#`…`######`）上一行非空（紧接列表项/段落）即缺空行（新规则，L 层扩展；文件首行、代码围栏与 `$$` 块内豁免）。

> 上述规则即 [`docs/writing-rules.md`](../../docs/writing-rules.md)（SSOT）定义的格式规则，由这些校验 + katex 子进程 + 格式管线脚本共同强制。本层含一项专项检查：`long_formula_rows`（显示公式行过长 → `\tag` 重叠风险，WARN 非阻断；规则/修法见 `docs/writing-rules.md`「超长显示公式折行」）。

## 规则（检测规则定义）

> 每条规则给出：**语义** + **错误格式**（被判定为非法的写法）+ **正确格式**（应当写成的写法）+ 契约键 / 阻断性 / `--fix` / 原层代号。约定：结构标签（`**定义 N.N**`、`**定理 N.N**`、`**引理**`、`**推论**` 等）与陈述内容位于顶层；证明、例、注、说明等附属块一律用 `>` 块引用包裹（`> **证明**`、`> **例 N**`、`> **注**` …）。🔴 该约定**按语义而非按语言**成立：附属块标签的中英词（注↔Note/Remark、例↔Example、证明↔Proof、解答↔Solution）在必包/开吻两张词表里**成对出现**，否则同一本书会出现「EN 源过 / CN 译不过」（见检测规则8 h_mbq）。

### 检测规则1 · KaTeX 渲染校验（原 C 层，检测 + `--fix` 自动修复、阻断 FAIL）
调用 `verify/format_verify/script/check_katex.py` 子进程对全章每个 `$...$` / `$$...$$` 做**真实 KaTeX 渲染**，抓出渲染失败（非法命令、括号/环境不匹配、转义定界符、行内 `$` 未配对、不支持宏、嵌套块引用 `> > $$` 等）。子进程启动失败（缺失 node / katex JS 运行时）时降级为 `(False, [])`，绝不令 `verify_one` 崩溃（仅当 katex 运行时就绪时才真正校验）。另导出 `check_display_math_closure(lines)` 函数供单元级质量校验（`check_unit_quality.py`）复用，检测 `$$` / `> $$` 在 EOF 未闭合。契约键 `katex_errors`(bool) / `katex_lines`(list)。**检测 + 自动修复**：检测由 `check_katex.py` 子进程完成；修复由 `verify/format_verify/script/fix_katex.py`（code `C`，fix_order 2，纯正则/字符串变换、无需 node）经 `register_fixer` 注册，经 `verify_chapter.py` 的 `--fix` 调用（🔴 全层 `--fix` 默认禁用，须 `--fix --fix-force` 并通过 PREFLIGHT 门，见下方「前置守卫」）；亦可独立运行 `python verify/format_verify/script/fix_katex.py <book_dir>`（🔴 独立 CLI 内置同款 PREFLIGHT 写回守卫：围栏不配对 / 块外 `\tag` 时跳过不写回）。

**错误格式（KaTeX 渲染失败，阻断 FAIL）：**
```text
$x \in \R$                       ← \R 未定义（应为 \mathbb{R}）
$\alhpa$                         ← 拼写错误命令
$$\begin{matrix} a \end{matrix}$$   ← \begin/\end 不匹配
$ a > b $$                      ← 行内 $ 未配对 / 转义定界符
> > $$x = y$$                   ← 嵌套块引用包裹展示公式
```

**正确格式（KaTeX 可渲染）：**
```text
$x \in \mathbb{R}$
$$\begin{pmatrix} a & b \\ c & d \end{pmatrix}$$
$$x = y$$
```

#### 根因总览（实测 8 类模式）
| # | 问题模式 | 根因 |
|---|---------|------|
| 1 | `$formula，` 未闭合 `$` | 中文逗号/句号放在 `$` 内未补 `$`；缺闭合 `$` 会吞噬紧随的 `$$` |
| 2 | `$$` 包裹非数学内容 | 自动脚本在含中文 / `$...$` 的行外加 `$$...$$` |
| 3 | 断裂的命令（`\int` → `\in t`） | 修复脚本替换时破坏命令间距 |
| 4 | `$$` 包裹 `## §` 节标题 | 自动脚本误把标题行包进 `$$` |
| 5 | CD 交换图语法错误 | `@A\int A` 在 KaTeX CD 中无法解析；`@VV\text{RN} A` 尾字符应为 `V` |
| 6 | 集合符号 `{x` 花括号未转义 | `$A_n={x$` → 缺 `\{` / `\}` |
| 7 | `$$\text{N}pt\]` 对齐参数 | `\\[\text{N}pt]` 被改写为 `$$\text{N}pt]` |
| 8 | `$$` 块内空行 | 空白行插入 `$$` 内部，部分渲染器中断显示块 |
| 9 | 展示围栏损伤：转义 `\$\$`、重复 `$$`、`$$` 块内 body 被 `$…$` 包裹 | 批量正则把「孤立数学行提升为展示块」时留下；三类都非法 KaTeX |
| 12 | `$...$` 内裸 `*` / `_` 被 Markdown 强调解析劈开 | 🔴 **不是 KaTeX 语法问题**：渲染器先跑 Markdown emphasis，行内多个 `F^*` 配成 `<em>`，把 `$...$` 劈成多段 DOM 文本节点，KaTeX auto-render 再也配不成 `$` 对 → 公式字面显示。`katex_validate.js` 把公式抽出来单独渲染，永远看不到 Markdown 层，故旧版全绿漏检 |

> 修复由 `verify/format_verify/script/fix_katex.py`（code `C`，纯字符串变换，不含 `check_katex --fix` 的级联破坏风险）一站式覆盖模式 1–11（含单行 `$$…$$` 显示数学拆分、展示围栏损伤归一）；亦可独立运行 `python verify/format_verify/script/fix_katex.py <book_dir>`（加 `--dry-run` 预览；🔴 独立 CLI 自 2026-09 起内置 PREFLIGHT 写回守卫，与 `verify --fix` 同级），复验 `python verify/format_verify/script/check_katex.py <file>`。
>
> 🔴 **模式 11 的判定（展示围栏损伤归一）**：一处批量正则若想把「孤立数学行提升为展示块」，会留下三种形态——① 围栏被转义成 `\$\$`（该块根本没进数学模式）；② 同一前缀的 `$$` 在相邻两行重复（空块把后续围栏配对整体错位，块内 `\tag` 全被挤出块外）；③ `$$` 块 body 被行内 `$…$` 包裹（`$` 在 `$$…$$` 内永远非法 → KaTeX `Can't use function '$' in math mode`）。三者都由模式 11 归一（剥内层 `$`、折叠重复围栏、还原 `\$\$`、补回块内丢失的 `>` 前缀）。检测侧由 `check_katex` Pass 1g（`find_display_fence_damage_errors`，纯行形态、不需渲染即可报）与写源单元门控的 F8 同步覆盖；回归测试见 `verify/tests/test_fix_katex_fence.py`。
>
> 🔴 **模式 2 的保守判定（2026-08 Kreyszig 事故修复）**：旧启发式「块内含中文且首行非反斜杠命令 → 拆围栏」把 `\text{中文}` 公式与字母开头的合法显示式（如 `p(\alpha x)=… \text{对所有 }…`）成批误拆（单章最多 -14 对围栏）。现规则：剥离 `$…$` 行内段后，仅当**行外文本含 CJK 散文且全块无任何 LaTeX 结构**（无命令/`&`/`^`/`_`/`{}`/`\begin{}`）或包裹 `##` 标题时才拆；纯关系式（`x=y+z.` 这类无命令块）一律保留围栏（疑错从有）。回归测试见 `verify/tests/test_fix_katex_fence.py`。
>
> 🔴 **模式 12 的判定与修复（2026-12 Lee ISM 命题 17.2 事故修复；同日三轮迭代后的终局口径）**：Markdown emphasis 在 KaTeX 之前解析，行内/段落内裸 `*` / `_` 配对成 `<em>` 会把公式劈成多段 DOM 文本节点，KaTeX auto-render 配不成 `$` 对。三个检测 pass（均在 `katex_heuristics.py`，markdown-it 不可用时优雅降级）：
> - **Pass 1k `find_emphasis_math_errors`**：行级渲染，若某 `$…$` 内容不再连续出现即报；排除代码块、`<img alt>`、`[x](y)`/`(\le)` 链接等异根因。
> - **Pass 1l `find_bold_parse_failures`**：段落级渲染，`**` 无法闭合时整段字面显示；数学跨度用「首字符+Mk+尾字符」占位保持侧翼判定一致；排除代码块/HTML/`(**)`案例标号/`**数字`难度星标（Rosen 印刷原样）。
> - **Pass 1m `find_display_block_emphasis_errors`**：三行 `$$` 惯例使展示公式为单段，裸 `*`/`_` **跨内容行**配对（行级看不见）。比较用**行级规范化**（markdown 剥续行行首缩进）；异根因排除：`](` 链接、行首列表/`#`/独行 `=`/`-`（setext，`_EM_STRUCT_RE` 容 0-3 缩进）、行尾单 `\`（hard-break，剥后须再 strip）。
>
> **修法（终局，等价性已逐类用 node KaTeX 验证）**：① 公式内（含展示块内容）裸 `*` → `\ast`，`\ast` 紧贴字母补空格（`F^\astM`→`F^\ast M`）；**排除** `\text{…}` 组（text mode 无 `\ast`）与 `\tag{…}` 内容及 `\tag*`/`\operatorname*` 等控制字星号语法（`\ast` 会破坏 limits/标签语义）。② 下划线只修**开启端**（CommonMark run 级判据）：`_` 前为标点 → `\_`；前为空白 → 删空白；前为字母数字（intraword，如 `x_i`）→ 永不开启，不动。🔴 ` _`（前加空格）是**错误变换**——intraword `_` 本安全，加空格反而造开启端；`\relax_` 否决（subscript 附着变空基）；`\sb` KaTeX 未定义。③ `katex_validate.js` 加 **mdUnescape**：viewer 的 markdown emphasis 跨 `$…$` 扫描时会先把 `\_` 还原成 `_` 再喂 KaTeX，校验器须同步（仅 `\_`；`\text{…}` 组内的 `\_` 保留——text mode 裸 `_` 非法）。回归测试 `verify/tests/test_emphasis_math_span.py`（20 例）。🔴 **调用方行尾陷阱**：`check_katex.process_file` 用 `readlines()`（每行带尾 `\n`），三个 `find_*` 入口各自 `rstrip('\r\n')` 归一——否则段落 join 会在每对行间多出空行，跨行粗体对被打断成假阳性（a-friendly ch27 实测 2 条假 FAIL）。

#### 手动修复要点
- **模式 1（缺闭合 `$`）**：搜"奇数个 `$` 的行"，查是否以 `$formula，` / `$formula.` 结尾且之后有 `$$`；在末尾标点前补 `$`（如 `记 $\langle h,\mu\rangle=\int_X h(x)\,\mu(dx).`）。
- **模式 2（`$$` 包非数学）**：把 `$$ 中文/含 $...$ 文本 $$` 还原为裸文本（或仅保留内部 `$...$`），如 `$$ 上箭头表示积分算子, 下箭头表示 Radon–Nikodym 导数. $$` → 裸文本。
- **模式 5（CD 交换图）**：
  ```text
  \begin{CD}
  \mathcal M_a @>P>> \mathcal M_a\\
  @V\int VV @VV\text{RN}V\\   ← 下箭头 + 积分标签
  L^1_+ @>P>> L^1_+
  \end{CD}
  ```
  KaTeX CD 箭头：`@>>>` 右 / `@<<<` 左 / `@VVV` 下 / `@AAA` 上；带标签 `@>label>>` / `@VlabelV` / `@AlabelA`；方向标记字符（V/A/\>/<）须首尾匹配；`\int` 作上箭头标签会失败，改用 `@V\int VV`。

#### 验证后的残余警告（非失败）
`check_katex` 报告的 "naked LaTeX command" / "raw Unicode math arrow" 是**外观警告**，不影响渲染（中文正文引用数学符号时不需全程数学模式）。需消除可给单符号加 `$` 包裹，非强制。

#### 修复纪律（禁止）
- 勿串联多层 fix 脚本（各自只修自己模式而未知模式被前一个破坏）→ 统一用 `fix_katex.py` 一站式修复。
- 勿在替换中破坏命令间距（`\int` → `\in t`、`\infty` → `\in fty` 类）。

### 检测规则2 · quote_gaps（原 G 层，可 `--fix`）
一个 `> **证明/例**` 块处于「激活态」时，若遇**裸空行**且其后的首个非空行**仍以 `>` 续上但并非新的 item 头**（同一 blockquote 被劈成两段），判连续性被切断；应把该空行改为 `> `（空引用行）以维持块连续。另一类保留判定：**半包例子**（`>` 组除头行外没有任何正文行，正文裸奔在顶层，V-F 328）——应把正文收进 `>`。允许作为「块间分隔」的裸空行：其后为新的 item 头（`> **例/Example/证明/Proof**`）/ `---` / 任意层级 ATX 标题（`#`…`######`）/ 顶层 `**标签**` / `$$` / 表格 / `<div`；**以及正文完整的 item 块结束后接顶层散文**——该处确实结束了块，缺的是 `---`，由规则 9b（`i_prose_sep`）在两侧同口径报出。契约键 `quote_gaps`。开块头判据 = `struct_labels.G_ITEM_BQ_HEAD_RE`（🔴 语言无关，勿再退回只认中文的 `G_HEAD`）。

**错误格式（块被裸空行切断）：**
```text
> **证明**
> 第一步。

> 第二步。
       ↑ 此处是裸空行，证明块被切断
```

**正确格式（用 `> ` 空引用行维持连续）：**
```text
> **证明**
> 第一步。
>
> 第二步。
```

### 检测规则3 · nested_bq（原 G 层，可 `--fix`）
`> > **证明/例**` 二级嵌套块引用必须展平为单层 `>`。契约键 `nested_bq`。**可自动修复**：`verify/format_verify/script/fix_blockquote_continuity.py`（code `G`）经 `register_fixer` 注册，`verify --fix` 自动把 `> > **` 展平为 `> **`。

**错误格式（嵌套块引用）：**
```text
> > **证明**
> > 内容。
```

**正确格式（单层块引用）：**
```text
> **证明**
> 内容。
```

### 检测规则4 · ex_proof_gaps（原 G 层，可 `--fix`）
`> **例**` 陈述与其后的 `> **证明**` 之间，不得出现**裸空行**或**裸 `$$`** 把二者割裂；同一引用行也不得把「例」与「证明」**拼在一起**。二者必须处于**同一连续 `>` 块**内（例头 → 内容 → `> **证明**`，中间无切断）。契约键 `ex_proof_gaps` 为二元组 `([阻断], [警告])`，**可自动修复**：`fix_blockquote_continuity.py`（code `G`）合并例证空隙（删去二者之间的裸空行/顶层内容并重新包进同一 `>` 块），并拆分同行例+证明（`> **例…**…**证明…**` → 两行独立 `>`）。

**错误格式（例与证明被裸空行割裂 / 同行拼接）：**
```text
> **例 1.3** 这是例的内容。

> **证明** 这是证明。        ← 例块与证明块之间被裸空行切断

> **例 1.4** 内容。**证明** 证明。   ← 例与证明拼在同一引用行
```

**正确格式（例、证明处同一连续 `>` 块，中间无切断）：**
```text
> **例 1.3** 这是例的内容。
> **证明** 这是证明。

> **例 1.4** 内容。
> **证明** 证明。
```

### 检测规则4b · ex_no_bq（原 G 层，不 `--fix`）
writing-rules V-F 要求 example 块必须被 `>` 块引用包裹。检测未被 `>` 包裹的 example 行（`**例 N.N**` / `**Example N.N**` 出现在顶层而非 `>` 内）。契约键 `ex_no_bq`。

**错误格式（example 未被 `>` 包裹）：**
```text
**例 1.3** 这是例的内容。
```

**正确格式（example 在 `>` 块引用内）：**
```text
> **例 1.3** 这是例的内容。
```

### 检测规则5 · h_structural_bq（原 H 层，可 `--fix`）
结构标签（`**定义 N.N**` / `**定理 N.N**` / `**引理**` / `**推论**` …，含「名称 + 关键词」体例如 `**斯捷克洛夫定理 4.11-4**`、`**Weierstrass Approximation Theorem 4.11-5**`）不得被 `>` 块引用吞掉，必须位于**顶层**；证明另起 `> **证明**` 块。关键词嵌入名称时同样判定（如 `斯捷克洛夫定理` 末字为「定理」）。契约键 `h_structural_bq`。

**错误格式（结构标签被包进 `>`）：**
```text
> **定理 1.2** 设 X 是紧空间。

> **证明** ...
```
```text
> **斯捷克洛夫定理 4.11-4 (数值积分).** 满足 4.11-2 的过程对每个连续函数收敛。   ← 名称 + 定理 也被块引用吞掉，同样非法
```

**正确格式（结构标签在顶层）：**
```text
**定理 1.2** 设 X 是紧空间。

> **证明** ...
```
```text
**斯捷克洛夫定理 4.11-4 (数值积分).** 满足 4.11-2 的过程对每个连续函数收敛。

> **证明** ...
```

### 检测规则6 · h_stmt_bq（原 H 层，可 `--fix`）
条目陈述区内的枚举/`$$`/`- （a）` 等内容若被 `>` 误包，须解包到顶层（「示例」块整体含内部 `**（N）**` 合法保留在 `>` 内）。判定边界：陈述区 = `[标题行+1, 首个合法 `>` 块起点)`。契约键 `h_stmt_bq`。

**错误格式（陈述内容被 `>` 包裹）：**
```text
**定义 1.1** 

> （1）第一条。

> （2）第二条。
```

**正确格式（陈述内容在顶层）：**
```text
**定义 1.1** 

（1）第一条。

（2）第二条。
```

### 检测规则7 · h_ul_bq（原 H 层，可 `--fix`）
无标签的 `>` 块（内容既非 证明/证/例/注/说明/脚注/**解**）不得留在块引用内，须去掉 `>` 前缀回到顶层。契约键 `h_ul_bq`。

> 🔴 **中英词表必须成对**（Rosen 8e 译单元实测，2026-09-26）：合法开吻词表 `_H_UL_OPENERS`
> 里写了 EN `Solution` 却不写 CN `解`，而 write-source 简报强制把 `**Solution.**` 译成
> `**解。**` ⇒ 每个解答块都被判无标签，并连带块内每一行 `> 1.` / `> $$` 重复报错（一个单元 4 处假阳）。
> 同理 `G_TERM` 若不含**顶级表格行**（`|…|`），则「`> **例 N。**` + 裸空行 + 表格」在**译层**报断裂，
> 而英文源不报（`G_HEAD` 只认中文 证明/证/例，EN `**Example 1.**` 从不开块）。
> **加/删任一侧的标签词或终止符，另一侧必须同步**；判据测试
> `verify/tests/test_cn_solution_opener_and_table_term.py`（含两条负向，防把真阳判没了）。

**错误格式（无标签内容被包进 `>`）：**
```text
> 这段文字不属于任何证明/例/注，却被包进引用块。

> **证明** ...
```

**正确格式（非附属内容置于顶层）：**
```text
这段文字不属于任何证明/例/注，应放在顶层。

> **证明** ...
```

### 检测规则8 · h_mbq（原 H 层，可 `--fix`）
应当进 `>` 的标签（证明/证/例/注/注记/说明/脚注 ↔ Proof/Example/Solution/Note/**Remark(s)**…）若写在顶层，须补 `> ` 前缀包成块引用。契约键 `h_mbq`。

🔴 **注释类标签必须双语同判**（2026-09-27 根治）：本表历史上有 CN `注` 却无 EN `Remark`，
于是同一本书「EN 源 `**Remark 2.5.8**` 放行 / CN 译 `**注 2.5.8**` FAIL」，译者只能凭空给中文加
`>` 而英文没有（Robinson 步骤6 实测 4 例）。判据 SSOT = 上文第 29 行「证明、例、注、说明等附属块一律 `>` 包裹」，
补词时**成对补齐**（注↔Note/Remark、例↔Example、证明↔Proof、解答↔Solution），
回归测试：`verify/tests/test_h_mbq_bilingual_remark.py`（含「结构条目 定理/Definition 仍留顶层」「`**Remarkable.**` 不被误伤」两条负向对照）。

**错误格式（应进块的标签在顶层）——关键：不仅裸 `**证明**`，凡带内容的真实条目也会被抓（编号在前/在后都算）：**
```text
**证明** 这是证明内容。                       ← 裸标签
**Example 1.1-2**: Brief description.          ← 关键词在前、带内容
**Remark 2.5.8** Holonomy maps…                ← EN 注释类（旧版漏抓，已补）
**3.1-3 Example (Euclidean space)**: desc      ← 编号在前、带内容
**3.1-3 例子（欧氏空间）**: 空间…              ← 中文编号在前、带内容
```

**正确格式（补 `> ` 前缀；例/证明的 `$$` 公式块、图、列表也一并缩进进块引用）：**
```text
> **证明** 这是证明内容。
> **Example 1.1-2**: Brief description.
> **Remark 2.5.8** Holonomy maps…
> **3.1-3 Example (Euclidean space)**: desc
> $$ x = y $$
> **3.1-3 例子（欧氏空间）**: 空间…
```

### 检测规则9 · i_sep_gaps（原 I 层，可 `--fix`）
两个相邻**独立条目**（`**定义 N.N**` / `> **例 N**` 等）之间若无 `---`、也无节标题自然分隔，须插入 `---`（前后各一空行）。注意：**定理/定义与其「证明」之间不应有 `---`**（证明是条目内部附属块，非独立条目），I 层天然豁免不报。跳过分隔 >100 行的条目对。契约键 `i_sep_gaps`。

### 检测规则9b · i_prose_sep（item 块 ↔ 描述性散文；Strogatz 3e 2026-09-27 根治）
writing-rules V-F「item 上方或下方是描述性散文时必须加 `---`」的机械化：一个 `>` **item 块**（头行 = 例/Example/证明(思路/梗概/概要)/Proof/解答/Solution，且头行之外还有正文行）结束后的第一个非空行若是**顶层散文**（既非 `---` / 标题 / 顶层 `**标签**` / `$$` / 表格 / `<div`，也非新的 `>` 块）→ 报缺 `---`。块尾的空 `>` 行（`>` / `> `）是块**内**留白、不算分隔线，其后接散文同样报。契约键 `i_prose_sep`。

🔴 **判据必须语言无关**：本条与 G 层 `quote_gaps` 的开块判据同源（`struct_labels.G_ITEM_BQ_HEAD_RE`）。旧版 G 层用只认中文「证明|证|例」的 `lib.regexlib.G_HEAD` 开块 ⇒ 同一结构在**英文源单元不开块**（判不出）、在**中文译单元判「bare blank 断裂」假 FAIL**，译者为过关把合法分块空行改写成空 `>` 行或私加 `---`，源/译两版结构分叉（本书实测 18 处 EN 同位裸奔 / 11 处 CN 空 `>` 规避）。现分工：G 层只报 ①**真断裂**（裸空行后引号块以非头行形态续上）②**半包例子**（`>` 组只有头行、正文裸奔在顶层，V-F 328）；「块后散文缺 `---`」一律由本条在两侧同口径报出。判据测试 `verify/tests/test_g_head_bilingual_and_prose_separator.py`（同一结构 CN 头与 EN 头必须同判定）+ `verify/tests/test_cn_solution_opener_and_table_term.py`。

条目识别（`I_ITEM_RE`）已覆盖三种体例：**关键词开头**（`**定理 4.3-3**`）、**编号在前**（`**4.2-1 汉恩-巴拿赫定理**` / `**4.11-2 Requirement.**` 含非关键词尾词）、**名称+关键词+尾随编号**（含多词英文名，如 `**Hahn-Banach Theorem 4.3-1**`、`**Polya Convergence Theorem 4.11-3**`、`**Weierstrass Approximation Theorem 4.11-5**`、`**斯捷克洛夫定理 4.11-4**`）。故分隔线校验对命名定理同样强制——旧 `I_ITEM_STRUCT_RE`/`I_ITEM_NUMFIRST_RE` 只认关键词开头与编号在前尾词为结构关键词，曾对名称前缀定理假绿（如 §4.11 的 4.11-3/4/5、§4.3 的 Hahn-Banach 三连定理）。

**错误格式（相邻条目缺 `---`）：**
```text
**定义 1.1** ...

**定理 1.2** ...
```

**正确格式（条目间用 `---` 分隔）：**
```text
**定义 1.1** ...

---

**定理 1.2** ...
```

### 检测规则10 · j_header_dash（原 J 层，可 `--fix`）
顶层条目块（从标题行到其全部 `**（N）**` 子点）**内部**不得出现 `---`；`---` 只用于**不同**顶层条目之间。覆盖两种：标题↔首个子点之间、子点↔子点之间。契约键 `j_header_dash`。

**错误格式（`---` 落在条目块内部）：**
```text
**定理 1.2** 陈述。

---

**（1）** 第一子点。
```

**正确格式（条目块内无 `---`，子点直接接续）：**
```text
**定理 1.2** 陈述。

**（1）** 第一子点。
```

### 检测规则11 · k_proof_list（原 K 层，可 `--fix`）
列表（任意缩进：顶层 `1.` / `1)` / `(1)` / `- * +`，或 4 空格缩进 `N.` / `(a)` 伪列表）的**最后一个列表项**与其后紧跟的**新块**之间**必须有一空行**；否则渲染器把新块惰性续接进该列表项，右偏移到列表层级内。判定为「新块」的后随行：`>` 引用块（证明/例/注）、`$$` 展示公式、顶层 `**标签**` 陈述、`<div` 图容器。不判：后续列表项、更深缩进的**下级**内容、标题（归 heading_blank_above）、普通续行散文（合法 lazy continuation）。真实事故：Koopman ch12 定理 12.2 列表第 2 项直接接 `> **Proof sketch**`。契约键 `k_proof_list`。

**错误格式（编号列表紧接证明块，缺空行）：**
```text
2. For each $\varepsilon>0$, ... $\nabla V\,F(x)+\nabla V\,G(x)u<0$.
> **Proof sketch**: Condition (2) is the small-control property...   ← 证明被吸进第 2 项，右偏移
```

**正确格式（列表与新块间留一空行）：**
```text
2. For each $\varepsilon>0$, ... $\nabla V\,F(x)+\nabla V\,G(x)u<0$.

> **Proof sketch**: Condition (2) is the small-control property...
```

### 检测规则12 · l_sep_blanks（原 L 层，可 `--fix`）
每个 `---` 的**上方和下方都必须紧邻一个空白行**（`正文\n\n---\n\n正文`）；否则 `---` 可能被误解为 setext 标题下划线或被渲染器吞没。契约键 `l_sep_blanks`。

**错误格式（`---` 上下缺少空行）：**
```text
**定义 1.1** ...
---
**定理 1.2** ...
```

**正确格式（`---` 上下各一空行）：**
```text
**定义 1.1** ...

---

**定理 1.2** ...
```

### 检测规则13 · m_dm_gt（原 M 层，可 `--fix`）
两条子判据共用契约键 `m_dm_gt`。

**(a) 公式块内不得有 `>` 前缀行。** `$$...$$` 显示公式块内部每一行都**不得以 `>`（块引用标记）开头**；块引用上下文的 `>` 泄漏进公式块会导致 KaTeX 渲染失败（`>` 在数学模式非法）。

**错误格式（公式块内有 `>` 行）：**
```text
$$
> x = y + z
$$
```

**正确格式（公式块内无 `>` 前缀）：**
```text
$$
x = y + z
$$
```

**(b) 引用块 display math 的围栏内不得有空 `>` 行。** 两条形制只差那一条空行落在围栏外还是围栏内：
```text
甲（正确）  > $$  /  公式  /  > $$  /  >  /  散文      空 `>` 行在整对围栏**之外**
乙（违规）  > $$  /  公式  /  >   /  > $$  /  散文      空 `>` 行落在围栏**之内**
```
🔴 这是渲染断裂不是排版洁癖：CommonMark 里块引用内的空行**结束当前块** ⇒ `$$` 围栏被劈成两段，关门 `> $$` 与其后散文并进同一段。cmark-gfm（GitHub 自己的解析器）实测乙形给出 `<p>$$ … 公式</p><p>$$\n散文</p>`，数学块不闭合、散文被吞进数学段。

**`--fix` 对 (b) 的动作唯一 = 删掉围栏内那条空 `>` 行**，不是搬到围栏外：单元门控 F7c 本来就强制要求开门 `> $$` **前**已有一条空 `>` 行（全架甲形 52214 处 100% 如此），乙只是**多**了一条落在围栏内；搬出去只会造出两条连续空 `>` 行，撞规则14 `n_bq_empty`。

**拒删闸与 SSOT**：某块内「第一条与最后一条被点名空行」之外两侧都还有内容 ⇒ 那条空行真的在分隔两段内容，删它会并块 → 该块**不动**并计一条 REFUSE，交人工分诊（2026-11-01 全架普查该形态 0 处）。未配对的开门围栏不猜关门。「哪条空行能安全删」只在 `format_verify.bq_deletable_inner_blanks()` 判一份：M 层修复器 `script/fix_math_blockquote_leak.py` 与全架批修入口 `tools/fix_bq_math_blank.py` 都 import 它——两份决策迟早分叉，分叉的后果是闸照判据整条删、工具却拒删，同一形态在两条链上得到相反处置。回归证据：`verify/tests/test_m_dm_gt_autofix.py`、`verify/tests/test_m_dm_gt_bq_inner_blank.py`、`flows/write-source/script/tests/test_bq_math_inner_blank_unit_gate.py`。

### 检测规则14 · n_bq_empty（原 N 层，可 `--fix`）
`> **证明**` / `> **例**` / `> **注**` 等块引用内，连续空 `>` 行（仅 `>` 或 `> `）**不得超过 1 行**（多余空 `>` 行是提取噪声/视觉填充，徒增文件体积）。契约键 `n_bq_empty`。

**错误格式（块内连续空 `>` 行超过 1）：**
```text
> **证明**
>
>
> 内容。
```

**正确格式（块内最多 1 行空 `>`）：**
```text
> **证明**
>
> 内容。
```

### 检测规则15 · heading_sep（原 L 层扩展，可 `--fix`）
紧邻**任意层级节标题**（`## ` / `### ` / …，正则 `^#{2,6}\s`）之下的 `---` 永不合法——合法分隔线只活在「引子段落下方」或「相邻 item 之间」。契约键 `heading_sep`。**可自动修复**：`verify/format_verify/script/fix_separator_spacing.py`（code `L`）在修复 `l_sep_blanks` 之前先删除这种「标题 → `---`」分隔线。

**错误格式（`---` 直接坐在标题下）：**
```text
## 2.1 节标题
---
> **例 2.1-1** ...
```

**正确格式（标题与首块之间无 `---`）：**
```text
## 2.1 节标题

> **例 2.1-1** ...
```

### 检测规则16 · heading_blank_above（新规则，可 `--fix`）
任意 ATX 标题（`#`…`######`，正则 `^#{1,6}\s`）的**上一行必须为空行**。标题若紧接有序列表项（`10. …`）或普通段落行，渲染器会把标题吸进上方块——标题及其下整节随之缩进、失去左对齐（真实事故：Koopman ch12 算法列表第 10 项直接接 `## §12.5`，整节被吞进列表项）。豁免：文件首行（其上无内容）、```` ``` ````/`~~~` 代码围栏内、`$$` 数学块内。契约键 `heading_blank_above`。**可自动修复**：`verify/format_verify/script/fix_separator_spacing.py`（code `L`）在分隔符修复之后为每个缺空行的标题补一个空行（幂等）。

**错误格式（标题紧接列表项/段落，整节被吸进上方块）：**
```text
10. *Feedback.* Set $u=k(z)=...$.
## §12.5 Simulation Results      ← 标题上一行非空，§12.5 整节缩进不左对齐
```

**正确格式（标题上方留一空行）：**
```text
10. *Feedback.* Set $u=k(z)=...$.

## §12.5 Simulation Results
```

### 检测规则17 · ex_bq_scope（Example 块边界，阻断）

`> **Example …**` / `> **例…**` 块引用必须**在原书 Example 环境结束处收口**（Lee 一类教材印面以 `//` 标记结束）。写源若继续把后续 OCR 文本包进同一 `>` 块，后续小节的描述散文、编号公式、习题、甚至下一小节标题都会变成「例子的一部分」，且同一段文字常同时在顶层再印一遍（2026-11-15 全库审计实测 26 个 EN 块 / 12 个 CN 块，`introduction-to-smooth-manifolds` 的 Example 9.50 / 14.27 / 9.52 是标本）。契约键 `ex_bq_scope`。

机器只认三类**低误报硬信号**（63 本书语料标定，2026-11-15）：

| 信号 | 判据 | 为什么不误报 |
|---|---|---|
| `DUP` | 块内散文行归一化后与**同一 md 的顶层散文行**逐字相同（行长 ≥80、归一后 ≥60 字符） | 正常写作不会把同一段正文既放进例子又印在顶层 |
| `SECTION` | 块内出现 `##`/`###` 标题行，或块内加粗标题短语与交付文本的 `## §`/`### §` 标题归一化相同 | 例子内部不会出现下一节标题 |
| `ITEM` | 块内行首是**独立编号条目头**：加粗 `**Exercise 14.6**` / `**定理 3.1**`，或 `Exercise 14.28. Prove …` / `习题 2.3 证明 …` | 正常行文 `Theorem 2.4.3 assumes …`、`Problem 13-21 shows …` 是句中引用，不匹配；全库收紧实验仅命中真条目 |

🔴 **明确不查**：章节级叙述短语（`In this section we describe…`）、Example 内的 `	ag{}` 编号公式、`Theorem 8.37 gives…` 式回指——这些在多本书（概率统计 / 同调代数 / 曲线曲面）里都是合法体例，拿它们当判据会制造大面积假阳。判据只负责「结构越界」，公式编号归属仍由 Q 层负责。

**修复方向（不是删除）**：把越界行**搬回**所属 `desc` / `section` 单元与交付顶层，编号公式随段归位并同步 manifest / 契约 / `verify_config.json` 的 tag 归属；EN 先修、CN 1:1 同步。禁止直接删块内段落求绿——部分编号公式只存在于块内，删了即丢公式（no-fabrication 红线）。本判据 `auto_fixable = False`，无 fixer：内容归属需人回源 PDF 裁定。

**单元级左移**：单元门控 `check_unit_quality._run_format_verify_unit_checks` 调用**同一个** `check_example_block_scope(lines)`（2026-11-16 接入），写源期单元内出现 ITEM / SECTION / DUP 即 FAIL，不必等拼接后的整章 verify；跨单元的 DUP 仍由文档级 F 层兜底（判据测试 `flows/write-source/script/tests/test_ex_bq_scope_unit_gate.py`）。

**错误形态（越界）：**
```text
> **Example 14.27.** … A similar computation shows that …
>
> Recall the classical vector calculus operators on $\mathbb{R}^n$ …   ← 下一段正文
> 	ag{14.24}
>
> Exercise 14.28. Prove that diagram (14.27) commutes …                 ← 独立习题
```

**正确形态（收口）：**
```text
> **Example 14.27.** … A similar computation shows that …

---

Recall the classical vector calculus operators on $\mathbb{R}^n$ …

**Exercise 14.28.** Prove that diagram (14.27) commutes …
```

## 阻断性与可修复（出口判定）
- 除 `long_formula_rows`（WARN 非阻断，不参与 FAIL 判定）外，其余键中任一非空（KaTeX 除外：仅 `katex_lines` 非空且 returncode≠0 时阻断）→ 整章 FAIL。`ex_bq_scope`（规则17）阻断，且**无自动修复器**：`report.py` 的 F 段打印逐行明细并计入 `problems`，`verify_chapter.py` 的 F 聚合 `f_n` 同步计入（避免 `heading_sep` 死键事故重演）。
- ✅ **2026-11-13 已闭环**（原为 11-12 全局审计查出的死键）：`heading_sep`（规则15）此前由 F 层 emit 进结果字典，但 `report.py` 与 `verify_chapter.py` 的 F 聚合、`problems` 计数均未读取，规则形同虚设。现已计入 `problems`、F 计数与 FAIL 行；从根因修 `merge_units` 的 V-F 状态机（父节标题后紧跟子节标题时不再插 `---`，纯函数 `_vf_section_sep_needed` 可测）；并按 SSOT fixer `_remove_heading_seps` 的**同一规则**全书机械清理 **336 个章级 md / 427 条违规行**（备份于 `_tmp_20261111_bookcheck/md_backup/`；逐文件守恒校验：非空行序列、`\tag{` / `$$` / `>` / `#` 计数不变，正文零改动）。接线后实测 convex ch2/ch3 报 `F:3 FAIL`，清理后恢复 `PASS 28/28`；全库 62 本复跑 0 违规。判据测试 `verify/tests/test_heading_sep_and_unit_order_gate.py`。
- 本检测层 `auto_fixable = False`：**自动修复不由本层完成**，改由下方 FIXERS 注册表（按原 fixer 代号）执行，字节兼容不变。

## 出口条件
任一格式子项非空 → 整章 FAIL（KaTeX 渲染错误亦阻断）。

## 相关代码（`verify/format_verify/script/format_verify.py`）
- `code = 'F'`，`order = 6`，`auto_fixable = False`。
- `run()` 返回元数据含 21 个字节契约键（见下方）。`ex_proof_gaps` 为二元组 `([], [])`（阻断, 警告），`long_formula_rows` 为 WARN 清单（非阻断），其余为 list。

## 子流程（自动修复）
自动修复逻辑位于 `verify/format_verify/script/fix_*.py`，各自在模块顶层调用 `register_fixer(code, fix_order, apply_fix)` 注册，**fixer 代号沿用原层字母**，fix-dict 键顺序字节兼容不变：

| fixer 代号 | 修复模块 | fix_order | fix_dict 键 | 修复对象 |
|-----------|----------|-----------|-------------|----------|
| H | fix_structural_label_guard.py | 1 | `h`, `h_stmt`, `h_ul`, `h_mbq`（硬约束顺序） | h_structural_bq / h_stmt_bq / h_ul_bq / h_mbq |
| C | fix_katex.py | 2 | `c` | katex 模式综合修复（模式 1–11，纯字符串变换；含单行 `$$…$$` 拆分、展示围栏损伤归一） |
| G | fix_blockquote_continuity.py | 5 | `g` | quote_gaps / nested_bq（展平） / ex_proof_gaps（合并例证空隙 + 拆分同行例+证明） |
| I | fix_item_separator.py | 6 | `i` | i_sep_gaps |
| J | fix_intra_item_dash.py | 7 | `j` | j_header_dash |
| K | fix_proof_list_spacing.py | 8 | `k` | k_proof_list |
| L | fix_separator_spacing.py | 9 | `l` | l_sep_blanks / heading_sep（删除标题下的 `---`）/ heading_blank_above（标题上方补空行，最后执行） |
| M | fix_math_blockquote_leak.py | 10 | `m` | m_dm_gt |
| N | fix_blockquote_spacing.py | 11 | `n` | n_bq_empty |

> `--fix` 最终写回的变更字典顺序固定为 `{h, h_stmt, h_ul, h_mbq, c, g, i, j, k, l, m, n}`（键序固定为上述顺序，新增 `c` 为 KaTeX 自动修复）。
>
> 🔒 **前置守卫与 --preflight**：围栏（`\$\$`）不配对时一切按块作用域的判断都不可信——Q 层 `\$\$(.*?)\$\$` 顺序非贪婪配对，一个落单 `\$\$` 使其后所有块的奇偶归属整体翻转。因此（🔴）：① `verify_chapter.py --preflight` 提供只读检查表（fences / blocks / \\tag in-out 三数不变量，exit code 判通过）；② **全层 `--fix` 默认禁用**——裸 `--fix` 不运行任何 fixer，仅打印指引；确需自动修复用 `--fix --fix-force`，且仍须过 PREFLIGHT 门（围栏配对 + 无块外 `\\tag`，任一不满足即使 force 也拒绝）；③ G 层 fixer 内置同款守卫（不配对时跳过并报 `[G-FIXER] BLOCKED`）——fail fast 优于静默污染（2026-08 实测：Ch1 顶层正文被吞进引用块即 G 层在错位配对下运行所致）；④ 不变量在**归一形态**上计算——转义围栏 `\$\$` 与同前缀相邻重复 `$$` 都是可修的围栏损伤（模式 11 的目标），先折成 `$$` 再配对，否则守卫会拒绝运行那个正好能修好它的 fixer；报告行附 `escaped=` / `doubled=` 计数。
>
> 🔧 **修复顺序纪律（同场事故教训）**：安全顺序 = 基线还原 → 围栏修复（一次性、从后往前，禁止边修边重扫）→ 公式块以公式行/`\\tag` 为锚点整体重建（引用块内保留 `> ` 前缀，行级重建剥前缀会产生成批裸 LaTeX）→ 引用连续性 → 风格收尾 → 每步 verify。OUTSIDE 非空时禁止逐处补围栏（Ch6 实测越补越乱 12→18）。

## 字节契约键
```contract-keys
katex_errors
katex_lines
long_formula_rows
quote_gaps
nested_bq
ex_proof_gaps
ex_no_bq
ex_bq_scope
h_structural_bq
h_stmt_bq
h_ul_bq
h_mbq
i_sep_gaps
i_prose_sep
j_header_dash
k_proof_list
l_sep_blanks
heading_sep
heading_blank_above
m_dm_gt
n_bq_empty
```
