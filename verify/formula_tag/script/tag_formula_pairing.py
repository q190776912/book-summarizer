r"""tag_formula_pairing.py — Q 层「印面标签 ↔ 展示式正文」**配对**校验（专判同号配错式）。

为什么需要这一族（Katok《Introduction to the Modern Theory of Dynamical Systems》
ch2 §2.6 / §2.8 / ch4 §4.4 实测，2026-10-03）：

既有 Q 判据全部建立在**编号集合**上——FABRICATED/MISSING 比集合成员、
ORDER_MISMATCH 比首现顺序、MISPLACED 比归属小节；`gate_units` 的契约 tag 对账也是
**章级集合**比较。于是一种缺陷可以一路全绿穿过整条链：

  写手漏贴某一枚印面标签（印面 `(2.6.1)` 那行展示式在交付物里不带 tag），
  随后把后面每一枚 `\tag` **整体错位一格**（印面 `(2.6.2)` 的式子挂成 `\tag{2.6.1}`），
  末了再给印面**无号**的展示式贴上一枚号补齐集合。

章级集合仍是完整的、顺序仍单调、归属仍对——**没有任何一条既有判据会响**，
只有当某枚号被贴到**别的章节**（本书 `\tag{2.6.5}` 孤儿挂在 §2.8）时才偶然露出一条
MISPLACED。交付物里的正文与编号却是错配的，读者按号检索会取到错的式子。

本模块把「号」和「式」重新钉在一起：以 `page_*.json` 构造书侧真值账
`印面标签 -> 该标签所在行的展示式 latex`，再与总结里
`$$ ... \tag{X} ... $$` 的正文做**归一化**相似度对账，只有当
「正文高度匹配**另一个**印面号（≥ `hi`）且**不**匹配自己那个号」时才开报——
即「配错号」；两边都配不上属内容改写（散文式重排、Tier 压缩），本族**不判**，
宁缺勿滥。

判据取向：
  * **只可能少报，不会多报**：无书侧账（`len(printed) < 3`）、总结号在书里查无载体
    （`known_book` / 抽取漏收，MISSING 一支已管）、正文过短（归一化 < `min_body`
    字符，`(1)` 型 trivial 式）、**正文只剩箭头/堆叠命令骨架**（`connector_share`
    ≥ 0.5，Leinster 交换图族）一律跳过——与 Q 层既有的「无证据不判」同一约定。
  * **降级为 WARN、不阻断**（`q_tag_mismatch`）：新缺陷族先取证不先执法，跨 51 书
    普查校准阈值后再议是否升级。
"""
import os
import re
import difflib
from typing import Dict, List, NamedTuple, Optional, Set, Tuple

from page_json import PageJson
from lib.page_dir import resolve_page_dir
from lib.numbering import formula_num_core

from formula_tag import (SourceFormulaIndex, _tail_pre_guard,
                         formula_latex_text)


# 总结侧：一个 `$$ ... $$` 展示块 + 其中的 `\tag{...}`
_BLOCK_RE = re.compile(r'\$\$(.*?)\$\$', re.S)
_TAG_RE = re.compile(r'\\tag\s*\{([^}]*)\}')

# 印面侧标签块：整块就是一枚带括号的编号（`(2.6.1)` / `（2.6.1）`，可带尾随句点）
# 🔴 形状核与 `lib.numbering.formula_num_core` 同源（与 build_formula_patterns /
# attach_content / 完整性闸门一个口径），段数由本书 `formula.type` 决定。
# 🔴 这三个是**模板串**（`%s` 处填编号核），不是已编译正则——编译在
# `printed_tag_bodies` 里按本书 ncomp 现做。
_LAB_ALONE = r'^\s*[（(]\s*(%s)\s*[）)]\s*[.。]?\s*$'
_LAB_TAIL = r'[（(]\s*(%s)\s*[）)]\s*[.。]?\s*$'
_LAB_HEAD = r'^\s*[（(]\s*(%s)\s*[）)]\s*'

# 页内标签与展示式的垂直配对窗口（源图 DPI 像素）：右缘标签通常与其式子**同行**，
# 但 OCR 的多行 array 会把式子拉高，故留 80px。同页多枚标签时，每条展示式行只归
# **最近的那枚号**所有（见 `printed_tag_bodies` 里的 Voronoi 归属），不再用固定
# 并窗——旧并窗会让相邻两枚号拿到逐字相同的两个账身，账本对自己失去判别力。
_LABEL_MATCH_DX = 80.0

# 🔴 文字行尾标签（形态④）的垂直配对窗口，比上面**紧得多**：只有当这条 OCR 文字行
# 本身就是那行公式的转写时，行尾的 `(N.M.K)` 才是**这行的号**。散文回指（"using
# (20.5.1) yields"）虽也以号结尾，但它所在行不与任何展示式同行，故被这个窄窗挡掉。
_GLUED_TEXT_LABEL_DY = 20.0

# 数学串归一化：OCR 侧与交付侧的唯一可比形态。
# ① 去掉排版壳命令（`\mathrm{Id}` 与 `\operatorname{Id}` 必须折成同一个 `id`）；
# ② 去掉**一切**非字母数字（空格/花括号/`\`/运算符/中文标点全消），因为 OCR 的
#    `{ \lambda ^ { 2 } }` 与手写的 `\lambda^{2}` 只差在空白与括号；
# ③ 小写。
# 🔴 定界符**尺寸命令族必须列全**（real-analysis ch14 (14.6) 实测，2026-10-03）：
# 旧写法 `big|Big|bigg|Bigg` 后面跟 `\b`，遇到 `\biggl\{` 时 `big` 与 `gl` 之间没有
# 词边界 → 整条不剥，书侧串凭空多出 `biggl` 五个字母，把本来 r=1.00 的自身匹配压到
# 0.79（差 0.01 就越过 `hi` 误报）。按「长名在前」重排，`l/r/m` 与星号变体一并覆盖。
_SHELL_CMDS = re.compile(
    r'\\(?:mathrm|text|textrm|textnormal|operatorname|mathbf|boldsymbol|emph|'
    r'ensuremath|mathit|mathsf|mathtt|pmb|bm|displaystyle|scriptstyle|textstyle|'
    r'stystyle|limits|colon|quad|'
    r'qquad\\*|;|,|!|nonumber|notag)\b\s*|'
    r'\\(?:Biggl|Biggr|biggl|biggr|Biglm|Bigrm|biglm|bigrm|Bigl|Bigr|bigl|bigr|'
    r'Bigg|bigg|Big|big|left|right)\b\s*|'
    r'\\(?:left|right)?[.,;:!]\s*|'
    # 🔴 以下两支是 Koopman《Koopman Operator》实测（2026-10-04）补齐的同族壳：
    # ① **旧式字体开关**（`{\bf x}` / `\it …`，无花括号组、只管到定界符为止）。
    #    交付侧一律写 `\mathbf{x}` 现代形式，印面 OCR 却常输 `\bf`——壳名不剥则
    #    书侧多 `bf` 两字符，p316 的 (11.17) 自身匹配被压到 0.78（差 0.02 就误报）。
    #    `\\(?:...)` 已要求命令名字母边界，`\bf` 不会吃掉 `\bm`/`\boldsymbol`。
    # ② **定界符命令**（`\lvert`/`\rvert`/`\Vert`/`\mid`/`\langle`…）。它们与裸
    #    `|`/`\|`/`<` 是同一数学内容的两种写法（交付用 `\lVert…\rVert`，OCR 输 `|`），
    #    而非字母数字的裸符已被 `_NON_ALNUM` 抹掉，命令名必须同族剥净才可比
    #    （Koopman p447 (16.24) 实测：留着 `lrvert` 六字符把 r=1.00 压成假「配错号」）。
    r'\\(?:boldmath|unboldmath|rmfamily|bfseries|mdseries|itshape|scshape|'
    r'tiny|small|footnotesize|scriptsize)\b\s*|'
    r'\\(?:bf|it|rm|sf|tt|cal|mit|os)\b|'
    r'\\(?:lvert|rvert|Lvert|Rvert|vert|Vert|lVert|rVert|lmoustache|rmoustache|'
    r'langle|rangle|lfloor|rfloor|lceil|rceil|ulcorner|urcorner|llcorner|lrcorner|'
    r'backslash|setminus|mid|divideontimes)\b\s*|'
    # ③ **花体/字母族**（`\mathcal`/`\mathbb`/`\mathscr`/`\mathfrak`，Koopman ch6
    # (6.10)·ch16 (16.40) 实测，2026-10-04）：印面 OCR 输 `\mathfrak { p } _ { 0 }`，
    # 交付侧写 `\mathbf{p}_0`（同一枚哥特体字母的两种转写）。留着 `mathfrak` 六个
    # 字符把 r=1.00 的同一条式子压到 0.78（差 0.02 就误报）。字体壳一律不携带数学内容。
    r'\\(?:mathcal|mathbb|mathscr|mathfrak|mathbold|mathsfit|mathnormal|'
    r'mathrlap|mathllap|mathclap|ClassOperatorName)\b\s*|'
    # ④ **记号别名壳 `\prime`**（Katok ch9 (9.3.2) 实测，2026-10-04）：印面把导数撇
    #    排成 `x ^ { \prime }`、交付侧写 `x'`——裸 `'` 是非字母（`_NON_ALNUM` 抹掉）、
    #    `prime` 却是五个字母，于是**同一条式子**的自身匹配从 r=1.00 被压到 0.45，
    #    反被「只差 `partial` 骨架」的邻号 (9.4.2) 配到 0.82 → 正确的交付读成配错号。
    #    `\prime` 与 `'` 同义、`\nolimits`/`\strut` 纯排版，一律不携带数学内容
    #    （`\displaystyle`/`\textstyle`/`\limits`/`\ensuremath` 第一支已在管，此处只补
    #    同族漏项）。
    r'\\(?:prime|nolimits|strut|mathstrut|scriptscriptstyle)\b\s*')
# 🔴 排版环境壳必须整体剥掉（Katok §2.6 实测）：OCR 把「两行共用一个编号」的
# 显示式存成一条 `\begin{array}{r} 行1 \\ 行2 \end{array}`，交付侧同一条式子却常写成
# 裸的两行。留着 `beginarrayr`/`endarray` 这 15 个字符会把本来**逐字相同**的正文
# 稀释到 r=0.78（差 0.02 就漏报）。环境名与其对齐参数（`{r}`/`{lllll}`/`{rl}`）
# 都是纯排版信息，两侧同剥不影响任何数学内容。
_ENV_SHELL = re.compile(
    r'\\(?:begin|end)\s*\{[a-zA-Z*]+\}\s*(?:\{[^{}]*\}\s*)?')
_NON_ALNUM = re.compile(r'[^0-9A-Za-z]+')
# 🔴 「同式误读/残缺」豁免的包含度下限（见 `pairing_problems` 里的同式误读豁免）。
# 必须**高于** `hi`：真移位的两格印面是不同式子，包含度上不去（Lee (9.25) 的印面残段
# 对 (9.26) 整式恰好 0.800）；而同一枚式子的两种转写（希腊字母被 OCR 读成形近拉丁
# 字母、矩阵式只读到上半）包含度 ≈ 1.0。51 书普查两样本之间无数据，取 0.90。
_CONTAINMENT_EXEMPT = 0.90

# 🔴 同一个希腊字母的**斜体/正体两种命令名**折成同一个记号（Koopman p447 实测，
# 2026-10-04）：印面排 `\varPhi`，OCR 有时输 `\varPhi`、有时输 `\Phi`，交付侧统一写
# `\Phi`；`varphi`(6) vs `phi`(3) 的差异把两条本来同一枚字母的串拉开。词表**封闭**
# （只列 LaTeX 标准 `\var*` 变体），避免 `\variable` 之类被误折。
_VAR_GREEK = re.compile(r'\\var(e(?:psilon|ll)?|phi|rho|theta|varepsilon|pi|kappa|'
                        r'sigma|delta|Gamma|Delta|Lambda|Phi|Pi|Sigma|Upsilon)'
                        r'(?![A-Za-z])')

# 🔴 连字/堆叠命令**词表**（Leinster《Basic Category Theory》ch5 交换图实测，
# 2026-10-03）：OCR 读交换图时把整条展示式写成命令名串，归一化后大部分字符是命令名
# 而不是数学内容——印面 `(5.21)` 读成 `xlongrightarrowatopiotaatopchi`（30 字符里 20
# 个是 `longrightarrow`/`atop`），真内容只剩 `x`/`iota`/`chi` 三个字母。后果是判据的
# 两个前提被**同时颠倒**：
#   * 同一张图换了箭头写法就不像：交付 `\xrightarrow{f_i}` vs 印面
#     `\stackrel{f_i}{\longrightarrow}` → 自身 r=0.67 < `hi`（本应 1.00）；
#   * 两条不同的图被读错后反而很像：交付 `5.15` 对印面 `(5.17)` r=0.85 ≥ `hi`。
# 于是「配错号」在**完全正确**的交付上一路开报（普查里 Leinster 6 行全是这一类）。
# 这种账身/正文不携带任何可比对的数学证据 → 不收账、不判（fail-open，与「账太薄不判」
# 「正文过短不判」同一取向）。词表只收**无歧义的多字符名**：`to`/`over` 这类会撞进
# 普通字母串的词一律不进（Katok 的 `\circ`/`\bigcap`/`\overline` 等实义命令同样不在表内）。
_CONNECTOR_NAMES = (
    'longrightarrowfrom', 'longleftrightarrow', 'longleftarrow', 'longrightarrow',
    'Longrightarrow', 'rightleftharpoons', 'leftrightsquigarrow', 'twoheadrightarrow',
    'twoheadleftarrow', 'dashedrightarrow', 'dashrightarrow', 'dashleftarrow',
    'overrightarrow', 'overleftarrow', 'hookrightarrow', 'hookleftarrow',
    'xleftrightarrow', 'xRightarrow', 'xleftarrow', 'xrightarrow', 'Rightarrow',
    'Leftarrow', 'leftarrow', 'rightarrow', 'leftrightarrow', 'impliedby',
    'squigarrow', 'nearrow', 'searrow', 'swarrow', 'nwarrow', 'uparrow',
    'downarrow', 'mapsto', 'harpoon', 'implies', 'stackrel', 'underset',
    'overset', 'phantom', 'atop', 'xmapsto')
_CONNECTOR = re.compile('|'.join(sorted({n.lower() for n in _CONNECTOR_NAMES},
                                        key=len, reverse=True)))
# 🔴 阈值 0.50 是**测出来的**，不是猜的（51 书全库占比普查，2026-10-03；一次性校准
# 探针按「特定书脚本落该书 `_extract/`」的契约留在
# `代数几何/Leinster2014BasicCategoryTheory/_extract/_q_tm_share_probe.py`，
# 复跑同一命令即可重测分布）：印面账身 n=1182、交付正文 n=2329，p90 均为 0.000；
#   * Katok 全部 42 行开报的 claimed owner 占比**都是 0.000**（真缺陷一侧根本没有
#     箭头词表），阈值取 0.01 与 0.50 对真缺陷毫无差别；
#   * Leinster 6 行假阳的 claimed owner 是 0.550 / 0.909，取 0.50 全部静音；
#   * 0.20~0.50 之间**全是真式子**（Apostol `o(1) as x\to\infty`、real-analysis
#     `n\rightarrow b`、Leinster `a\leq b\;c\implies a<c`、Katok (15.3.1) 等）——
#     阈值一旦降到 0.5 以下就开始丢真证据。故取「命令名占到归一化串**一半及以上**
#     = 除箭头骨架外没有可比内容」这一字面判据（`share >= 0.50` 即排除）。
_CONNECTOR_SHARE_MAX = 0.50


def norm_math(s: str) -> str:
    """latex -> 仅字母数字的小写串（书侧 OCR 与交付侧手写可比的同一形态）。"""
    if not s:
        return ''
    s = _VAR_GREEK.sub(r'\\\1', str(s))
    s = _ENV_SHELL.sub(' ', s)
    s = _SHELL_CMDS.sub('', s)
    return _NON_ALNUM.sub('', s).lower()


def connector_share(norm: str) -> float:
    """归一化串里被连字/堆叠命令名占住的字符比例（0~1，重叠按最长名优先各计一次）。"""
    if not norm:
        return 0.0
    hit = sum(m.end() - m.start() for m in _CONNECTOR.finditer(norm))
    return hit / float(len(norm))


def _evidence_bearing(norm: str) -> bool:
    """这条归一化正文是否携带可比对的数学内容（箭头词表撑起来的图不算）。"""
    return connector_share(norm) < _CONNECTOR_SHARE_MAX


def _labelcores(ncomp: Optional[int], lead: Optional[str]) -> str:
    """本书公式编号的正则核（不含括号、无捕获组），与 Q 层抽取侧同源。"""
    return formula_num_core(ncomp, lead=lead or 'digit')


class _FormulaLine(NamedTuple):
    y: float
    latex: str
    half_height: float
    left: float
    right: float

    @property
    def width(self):
        return self.right - self.left


def _display_at(index, label_ys, lines, owners):
    """合并最近标签名下的公式行，保留原识别顺序，逐字重复只记一次。"""
    y, _num, half_height = label_ys[index]
    cands = [(abs(row.y - y), i) for i, row in enumerate(lines)
             if abs(row.y - y) <= _LABEL_MATCH_DX]
    if not cands:
        return ''
    # Katok p669 (20.5.7) 的短行 i = u , s 比公式本身更近。保留原有的
    # 碎片筛选，先在本号内筛，避免邻号的大公式把本号较窄的行挤掉。
    subst = [(d, i) for d, i in cands if len(norm_math(lines[i].latex)) >= 8]
    local = [(d, i) for d, i in subst if owners[i] == index]
    # 共享 array 较靠近另一个编号时，本号可能只剩下邻段里的行内式。
    # 没有本号的行触及标签框时，仍按整个窗口寻找主行。
    if not any(d <= half_height + lines[i].half_height for d, i in local):
        local = []
    group = local or subst or cands
    widest = max(lines[i].width for _d, i in group)
    wide = [(d, i) for d, i in group if lines[i].width >= 0.5 * widest] or group
    distance, anchor_idx = min(wide)
    anchor = lines[anchor_idx]
    # 多个标签共用一条 array 或主行离标签较远时，沿用单行兜底。
    if not local or distance > half_height + anchor.half_height:
        return anchor.latex
    # 同一行可能被识别两次，两个转写甚至用了不同的箭头命令。
    # 中心落在已选行的纵向范围内时，不把它当作另一行拼接。
    selected = [anchor_idx]
    for d, i in sorted(wide):
        row = lines[i]
        # 邻段的行内式也可能进 80px 窗口。合并的行须触及标签纵向范围，
        # 且水平交集至少覆盖较窄行的一半，避免误收仅边缘相交的散文公式。
        overlap = min(anchor.right, row.right) - max(anchor.left, row.left)
        if (d > half_height + row.half_height or overlap <= 0
                or overlap < 0.5 * min(anchor.width, row.width)):
            continue
        if any(abs(row.y - lines[j].y) <= max(row.half_height, lines[j].half_height)
               for j in selected):
            continue
        selected.append(i)
    owned = [lines[i].latex for i in sorted(selected)]
    # 🔴 同一条**逐字重复**的行不并第二次（Arnold 经典力学 ch9 实测，
    # 2026-10-03）：OCR 把同一行公式重复输出（raw-latex 双检），并窗把重复
    # 行也拼进账身 → 书侧串长一倍 → r_self 系统性偏低 → 明明配对了自己
    # 的条目反被读成「配错号」。归一化相同即视为同一行。
    # 🔴 曾试过把这条去重放宽到「近似重复」（归一化 r ≥ 0.80 视作同一次读取）
    # 并把窗口内的每一行**额外单列成候选**（Koopman p61/p447 实测思路）：
    # 51 书普查里它确实静音了 Koopman 的几条假阳，但**同时吞掉了真缺陷**——
    # Lee ch9 (9.25) 一整格从印面账里消失（该号在账里查无载体 → 判据按
    # 「无证据不判」放行），而那一格正是交付把 (9.26) 的式子贴在 (9.25) 上的
    # 实证。账身归属一旦被动过，判据的证据基础就不再是可复核的书侧真值，故
    # **保持逐字去重 + 整块并入**，错配噪声改由 `pairing_problems` 侧的
    # 「包含度闸」处理（见 `_containment`）。
    joined: List[str] = []
    seen_lines: Set[str] = set()
    for lx in owned:
        key = norm_math(lx)
        if key and key in seen_lines:
            continue
        seen_lines.add(key)
        joined.append(lx)
    return ' '.join(joined)


def printed_tag_bodies(extract_dir: str, ch, start, end,
                       ncomp: Optional[int] = None,
                       lead: Optional[str] = None
                       ) -> Dict[str, List[str]]:
    r"""书侧真值账：`{印面编号: [该编号所指展示式的 latex, ...]}`。

    四种印面形态都收（与 Q 层 `SourceFormulaIndex` 的形态口径一致）：
      ① 独立标签块 `text[]` 整块 = `(N.M.K)` → 就近挂同页展示式；
      ② 标签并进公式行**尾部**（`… \le M (9)`）→ 式子就是这条 latex 去掉尾号；
      ③ 标签在公式行**开头**（`(4.3)\quad …`，Han–Lin 型）→ 同上；
      ④ 标签并进**整行公式的 OCR 文字转写**尾部（`… i = u, s. (20.5.5)`，Katok 实测）
         → 挂同页与该文字行**同行**（±`_GLUED_TEXT_LABEL_DY`）的展示式。

    同一号多次出现（印面重排/回指）保留**全部**正文，比较时取最优，避免「重印行
    被 OCR 切坏」把真确配错淹没。
    """
    core = _labelcores(ncomp, lead)
    alone_re = re.compile(_LAB_ALONE % core)
    tail_re = re.compile(_LAB_TAIL % core)
    head_re = re.compile(_LAB_HEAD % core)

    out: Dict[str, List[str]] = {}
    pdir = resolve_page_dir(extract_dir, ch)
    for pg in range(int(start), int(end) + 1):
        fp = os.path.join(pdir, f'page_{pg:03d}.json')
        if not os.path.exists(fp):
            continue
        try:
            data = PageJson.load(fp).data
        except Exception:
            continue
        lines: List[_FormulaLine] = []
        for fb in (data.get('formulas') or []):
            lx = formula_latex_text(fb)
            if not lx:
                continue
            bb = (fb.get('bbox') if isinstance(fb, dict) else None) or [0, 0, 0, 0]
            try:
                top, bottom = float(bb[1]), float(bb[3])
            except Exception:
                continue
            try:
                left, right = sorted((float(bb[0]), float(bb[2])))
            except Exception:
                left = right = 0.0
            lines.append(_FormulaLine((top + bottom) / 2, lx, abs(bottom - top) / 2, left, right))
        if not lines:
            continue

        def _record(num_raw: str, body: str) -> None:
            n = SourceFormulaIndex.norm(num_raw)
            if not n:
                return
            body = (body or '').strip()
            nb = norm_math(body)
            if len(nb) < 8:
                return
            # 箭头词表撑起来的交换图 = 没有可比内容，不进账（见 `_CONNECTOR_NAMES`）
            if not _evidence_bearing(nb):
                return
            out.setdefault(n, [])
            if body not in out[n]:
                out[n].append(body)

        # 🔴 先收集本页所有**独立标签块**的 y，再按「最近标签」把每条展示式行分给
        # 唯一一枚号（Voronoi，±`_LABEL_MATCH_DX` 内才认领）。旧实现是「取最近一条
        # 行再并 ±25px 邻行」，于是**相邻两枚号各自把对方的行也并了进来**：Katok
        # p109 的 (2.6.4)/(2.6.5) 两行 array 因此得到两个**逐字相同**的账身，账本
        # 对自己没有判别力，任何「配错号」结论都站不住（普查里 Leinster 的
        # ch5 (5.17) 亦是同一形态）。
        label_ys: List[Tuple[float, str, float]] = []
        for b in (data.get('text') or []):
            txt = ((b.get('text') if isinstance(b, dict) else '') or '').strip()
            if not txt or len(txt) > 40:
                continue
            m = alone_re.fullmatch(txt)
            if not m:
                continue
            poly = (b.get('poly') if isinstance(b, dict) else None) or []
            if len(poly) < 8:
                continue
            try:
                top, bottom = float(poly[1]), float(poly[7])
            except (TypeError, ValueError):
                continue
            label_ys.append(((top + bottom) / 2, m.group(1), abs(bottom - top) / 2))

        # ① 独立标签块。按索引提前决定归属，等距时取 OCR 顺序在前的标签。
        # 最近距离总是小于或等于当前距离，不能用这个条件排除当前标签。
        owners = [min((abs(row.y - label[0]), j) for j, label in enumerate(label_ys))[1]
                  for row in lines] if label_ys else []
        for index, (_y, num_raw, _h) in enumerate(label_ys):
            body = _display_at(index, label_ys, lines, owners)
            if body:
                _record(num_raw, body)

        # ②③ 标签并进 latex
        for row in lines:
            lx = row.latex
            mt = tail_re.search(lx)
            if mt and _tail_pre_guard(lx[:mt.start()]):
                _record(mt.group(1), lx[:mt.start()] + ' ' + lx[mt.end():])
                continue
            mh = head_re.match(lx)
            if mh:
                _record(mh.group(1), lx[mh.end():])

        # ④ 标签并进 **OCR 文字行**尾部（Katok p669 (20.5.5)/(20.5.6) 实测，
        # 2026-10-03）：印面右缘的号被 OCR 连同整行公式一起输出一条长 text 行
        # （`… i = u, s. (20.5.5)`）。旧账只认 latex 侧的尾号（形态②），文字行形态
        # 一律漏收 → 该号在书侧账里**没有载体**，「同号配错式」读不出（MISSING 也只
        # 看到印面无此号）。判据三条全中才收：行长 >40（不是独立标签块，那种走形态①）
        # + 去掉行尾标点后正好以该号结尾 + 同页有一条展示式的中心 y 落在该行 y
        # ±`_GLUED_LABEL_DY`（窄窗=「这行就是那行公式的转写」，散文回指不满足）。
        # 🔴 不进 `label_ys`：形态①的 Voronoi 归属口径一字不动，这里只**追加**账身。
        for b in (data.get('text') or []):
            txt = ((b.get('text') if isinstance(b, dict) else '') or '').strip()
            if not txt or len(txt) <= 40:
                continue
            poly = (b.get('poly') if isinstance(b, dict) else None) or []
            if len(poly) < 8:
                continue
            mg = tail_re.search(txt.rstrip(' \t.,;:'))
            if not mg:
                continue
            gy = (float(poly[1]) + float(poly[7])) / 2.0
            near = [row.latex for row in lines if abs(row.y - gy) <= _GLUED_TEXT_LABEL_DY]
            if not near:
                continue
            seen_glued: Set[str] = set()
            joined_glued: List[str] = []
            for lx in near:
                key = norm_math(lx)
                if key and key in seen_glued:
                    continue
                seen_glued.add(key)
                joined_glued.append(lx)
            _record(mg.group(1), ' '.join(joined_glued))
    return out


def summary_tag_bodies(md_file: str) -> List[Tuple[str, str]]:
    """交付侧：`[(归一化编号, 该 `$$` 块去掉 `\tag` 后的正文), ...]`（文档序）。"""
    try:
        with open(md_file, encoding='utf-8') as f:
            md = f.read()
    except Exception:
        return []
    out: List[Tuple[str, str]] = []
    for block in _BLOCK_RE.finditer(md):
        mtag = _TAG_RE.search(block.group(1))
        if not mtag:
            continue
        n = SourceFormulaIndex.norm(mtag.group(1))
        if not n:
            continue
        body = (block.group(1)[:mtag.start()] + ' '
                + block.group(1)[mtag.end():])
        out.append((n, body))
    return out


def _ratio(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()


# 🔴 2026-11-12 全局审计：此处原有逐字等价的同名 `_containment`（仅 docstring
# 措辞不同），被下方实现静默覆盖。已删除，唯一 SSOT 保留下方实现。


def _containment(a: str, b: str) -> float:
    r"""`a` 被 `b` **包含**的程度：a 里能被匹配进 b 的字符占 `len(a)` 的比例（0~1）。

    `_ratio` 是对称的长度归一比值（`2M/(|a|+|b|)`），一条**残缺**的印面正文与它的
    完整版本比，分母被完整版撑大 → 明明逐字包含也只能到 0.75 上下（Koopman p447
    (16.40) 实测）。本函数将 `M` 除以**第一个参数 `a` 的长度**（非对称；调用方需双向各调一次），于是
    「同一式子的两种不等长转写」≈ 1.0，而「两条不同的式子」仍然很低。
    """
    if not a or not b:
        return 0.0
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    matched = sum(bl.size for bl in sm.get_matching_blocks())
    return matched / float(len(a))


# 🔴 书侧配对账本自洽率下限（2026-11-08 线性系统理论郑大钟第二版根治）。
# 一章里「总结贴在该号上的正文」能与「书侧为该号记下的任一账身」配上(>=hi)的比例，
# 低于此值说明整章书侧账本普遍读烂/错位一格，用它反推「配错号/顺序错/放错节」
# 都没有根据 —— 按 Q 层既有「账太薄不判 / 无证据不判」哲学整章降级，只作用于
# ORDER_MISMATCH / MISPLACED / TAG_MISMATCH 三个 WARN 支，绝不触碰阻断支。
# 标定（59 本全库，_tmp_20261108_fullcheck/q_ledger_coherence.py）：
#   线性系统 12/13 章 0.191~0.476（ch1 仅 2 枚号、无告警）；
#   OCR 质量同样差的 高等代数 0.853~1.000 / statistical-inference 0.800~1.000 /
#   analytic-number-theory 0.592~1.000 / Elliptic PDE 0.750~0.889 均远离阈值。
#   抽样里唯一误命中 数值分析 ch5 = 0.444（该章三个 WARN 支本就为 0）。
#   全库 59 本 A/B 实测降级面为 7 本 24 章（其中 12 章零告警），见
#   verify/formula_tag/formula_tag.md 的「标定」节——抽样每章只取第一份 md，
#   低估了双语书影响面，以全库 A/B 为准。
LEDGER_COHERENCE_MIN = 0.50


def ledger_coherence(printed: Dict[str, List[str]],
                     summary: List[tuple],
                     hi: float = 0.80,
                     min_body: int = 12,
                     min_samples: int = 8):
    """书侧配对账本的**自洽率**：多少号能配上自己那格的印面账身。

    返回 ``float``（0~1）或 ``None``（样本不足/无可比账本 → 不降级，照常判）。
    口径与 `pairing_problems` 的入账门槛一致：只计归一化正文 >= `min_body`
    且书侧确有载体的号，每个号按总结首见取一次。纯函数，不读页、不改状态。
    """
    if not printed or not summary:
        return None
    total = ok = 0
    seen: Set[str] = set()
    for n, body in summary:
        if n in seen:
            continue
        seen.add(n)
        own = printed.get(n)
        if not own:
            continue
        nb = norm_math(body)
        if len(nb) < min_body:
            continue
        total += 1
        # 🔴 2026-11-13：度量口径与 `pairing_problems` 对齐。后者对「同一枚
        # 式子的残缺/误读账身」用 `_containment >= 0.90` 豁免（见 :607-615），
        # 本函数此前只用对称 `_ratio`，残缺账身被长度差压到 ~0.75 < hi →
        # 整章被误判「账本不自洽」→ ORDER/MISPLACED/TAG 三支 WARN 被撤（覆盖空洞）。
        _nps = [norm_math(p) for p in own]
        if (max(_ratio(nb, np) for np in _nps) >= hi
                or max(_containment(np, nb) for np in _nps) >= _CONTAINMENT_EXEMPT):
            ok += 1
    if total < min_samples:
        return None
    return ok / float(total)


def _ledger_gap_between(printed, n, m):
    """n 与 claimed owner m 之间是否隔着「有编号却无账身」的账本空洞。

    仅处理同前缀的两段编号 (C.N)：相隔 >=2 且**闭区间内恰好一个**号无
    账身，才返回 True —— 密集标签页上 Voronoi 整体错配一格的物理痕迹是
    「连续编号序列里恰好漏一格」（Cover & Thomas ch16: 16.150/151/153
    有账身、16.152 空洞）。🔴 反向锁：区间内多处无载体属正常**稀疏账本**
    （Koopman 5.17~5.32 只登记 3 个号），不得据此豁免；三段号 / 跨前缀
    号亦不在此列。
    """
    try:
        pa, pb = str(n).split('.'), str(m).split('.')
        if len(pa) != 2 or len(pb) != 2 or pa[0] != pb[0]:
            return False
        lo, hi = sorted((int(pa[1]), int(pb[1])))
    except (ValueError, IndexError):
        return False
    if hi - lo < 2:
        return False
    holes = [k for k in range(lo, hi + 1)
             if not printed.get('%s.%d' % (pa[0], k))]
    return len(holes) == 1


def pairing_problems(extract_dir: str, ch, start, end, md_file: str,
                     ncomp: Optional[int] = None,
                     ignore: Optional[Set[str]] = None,
                     lead: Optional[str] = None,
                     hi: float = 0.80,
                     min_body: int = 12,
                     printed: Optional[Dict[str, List[str]]] = None,
                     ledger_coherence_val: Optional[float] = None, *,
                     summary_by_file: Optional[Dict[str, List[Tuple[str, str]]]] = None
                     ) -> List[dict]:
    r"""总结里「正文与编号配错」的行（非阻断 WARN 族 `q_tag_mismatch`）。

    开报条件（四条同时成立）：
      * 总结某块 `\tag{n}` 的正文 `b`，对书侧**另一号** `m != n` 的最大相似度 ≥ `hi`；
      * 对**自己那号** `n` 的最大相似度 < `hi`（或书侧根本没有 `n` 的载体——那一支
        由 MISSING 负责，这里只在 `n` 有载体时判，否则 `b` 无从比较）；
      * `len(norm_math(b)) >= min_body`（trivial 式子不配）；
      * 🔴 **对手号归属仲裁**：`b` 对 `(m)` 的匹配必须**高过总结自己贴在 `(m)`
        那一格上的正文**对 `(m)` 的匹配。真移位时 `(m)` 那一格装的是 `(m-1)` 的
        式子，必然低分，故不误伤；反之若 `(m)` 那一格本来就配对了，说明 `b` 与
        印面 `(m)` 相符只是「同式两印 / 同骨架短式互冒充 / 书侧账被 OCR 污染」，
        属假阳（51 书普查实测：Apostol 16 行 + Arnold 7 行 + real-analysis 2 行 +
        Leinster 2 行**全**为此类，此一支即抑制其中 8/9，且 Katok 真移位一行不少）。

    单分量编号书（`ncomp == 1`，形如 `(9)`）**整体不判**：这类书按节重启编号，同一
    式子在不同节各印一次、骨架相同的短式（`\sum \square`、`n^s`、同余式族）彼此
    互为「高匹配的另一号」——实测 Arnold 经典力学 7/7、Apostol 16/16 全为假阳，
    且无一条真缺陷可用来标定阈值，故宁缺勿滥（`q_tag_mismatch` 对该形态直接返回空）。

    箭头/堆叠命令占归一化正文一半以上的条目（交换图被 OCR 读成命令名串）两侧都**不
    进账也不判**——判据的两个前提在那种页面上会被同时颠倒（见 `_CONNECTOR_NAMES`）。

    `ignore`（Q 层已合并的全局 + 章级 `ignore_ch{N}.json` 键）里的号一律跳过。
    分节普查可传入同一语种按阅读顺序提取的 `summary_by_file`。归属比较使用
    整章各编号首次出现的正文，返回的候选仍只来自当前 `md_file`。
    返回行与 Q 层其他族同形：`number / status / summary_latex / source_text`。
    """
    if ncomp == 1:
        return []
    if printed is None:
        printed = printed_tag_bodies(extract_dir, ch, start, end, ncomp, lead)
    # 书侧账太薄 = 抽取没建立可比真值（老 OCR 页 / 无编号书 / 段数配错），
    # 此时任何「配错」结论都没有根据 —— 无证据不判。
    if len(printed) < 3:
        return []
    # 🔴 **对手号一侧的账身下限与正文下限对称**（Koopman ch5 (5.32) / ch16 (16.24)
    # 实测，2026-10-04）：入账门槛 `_record` 只有 8 字符，交付侧却要求 ≥ `min_body`(12)。
    # 于是 OCR 切出的半行残段（几个字母）能进账，被判据当成「另一枚号的载体」：短残段
    # 与任何正经正文的 `SequenceMatcher` 比值都能到 0.8+（分母小），把**正确**的交付读成
    # 配错号。**只筛对手侧**：`own`（自己那号的载体）必须留全，因为「该号在印面存在」
    # 这件事本身就是判据的前提，残段也是存在的证据（Lee ch9 (9.25) 实测：自己那号只有
    # 一条短残段可读，而交付正文与邻号 (9.26) **逐字相符** r=1.00 —— 这一支正是真移位
    # 的铁证，若把残段一并筛掉就退化成「无载体不判」而整条漏放）。
    claim_side = {k: [p for p in v if len(norm_math(p)) >= min_body]
                  for k, v in printed.items()}
    claim_side = {k: v for k, v in claim_side.items() if v}
    ign: Set[str] = set()
    for k in (ignore or set()):
        nn = SourceFormulaIndex.norm(str(k).split('#')[-1])
        if nn:
            ign.add(nn)
    if summary_by_file is None:
        summary_by_file = {md_file: summary_tag_bodies(md_file)}
    summary = summary_by_file[md_file]
    # 🔴 章级「书侧账本判别力」闸：整章账本自洽率过低时，任何「配错号」结论
    # 都无据（低质量 OCR 让多数号自己配不上自己，共享骨架的异号却拿高分）。
    # 与 `len(printed) < 3` 的「账太薄不判」是同一哲学的推广：账本有但不可用。
    # 单调（只减少告警、绝不新增）。🔴 该闸**只服务显式调用方**（普查工具 /
    # 判据测试）：Q 层 `formula_tag.run()` 不传 `ledger_coherence_val`，因为章级
    # 降级在那里统一处理——先取本函数的原始 rows 供 `[Q-LAYER EVIDENCE-DEGRADED]`
    # 逐号留痕，再把 ORDER / MISPLACED / TAG 三支清空。若在这里提前 return []，
    # 降级日志会丢掉被跳过的号。见 verify/formula_tag/formula_tag.md。
    if (ledger_coherence_val is not None
            and ledger_coherence_val < LEDGER_COHERENCE_MIN):
        return []
    carrier: Dict[str, str] = {}          # 号 -> 总结贴在它那一格上的正文（首现）
    for section in summary_by_file.values():
        for n_, b_ in section:
            carrier.setdefault(n_, b_)
    rows: List[dict] = []
    seen: Set[str] = set()
    for n, body in summary:
        if n in ign or n in seen:
            continue
        nb = norm_math(body)
        if len(nb) < min_body:
            continue
        if not _evidence_bearing(nb):
            continue        # 交付侧同样是「只剩箭头骨架」的图：无证据不判
        own = printed.get(n)
        if not own:
            continue                      # 书侧无载体 → MISSING 一支已管，此处不判
        self_r = max(_ratio(nb, norm_math(p)) for p in own)
        if self_r >= hi:
            continue                      # 配上自己 = 正常
        # 🔴 **同式误读豁免（containment）**（Koopman p? (5.32) 实测，2026-10-04）：
        # 印面把大写希腊字母 `\Lambda` 的 OCR 读成拉丁 `A`，于是自己那格的账身
        # `L_iV_i=V_iA_i`（归一化 8 字符）与交付正文 `L_iV_i=V_i\varLambda_i`（13 字符）
        # 只差**一枚字母的形状**，`_ratio` 却被长度惩罚压到 0.76 < `hi`；与此同时邻号
        # (5.17) 的同族短式 `L_i=V_i\varLambda_iV_i^{-1}`（14 字符）反而配到 0.81 ≥
        # `hi`。判据于是把**完全正确**的一格读成配错号。
        # 用**非对称包含度**认这条：自己那格的印面正文（或其被交付正文包含的部分）
        # 与交付正文互为子序列形态（`_containment ≥ _CONTAINMENT_EXEMPT`）= 同一枚式子
        # 的两种转写（差在字母形状/长度壳），不是「另一号的式子被贴过来」。
        # 阈值必须**高于** `hi`，且经普查标定不能吃掉真移位：Lee ch9 (9.25) 那格真缺陷
        # 的印面残段 `aubufusphi` 对交付正文（(9.26) 的整式）包含度**恰好 0.800**，
        # 取 0.80 即把这条铁证静音；取 0.90 则保留它（真移位两侧的包含度 ≤ 0.80）、
        # 又静音 Koopman (5.32)（同式误读包含度 1.000）。51 书普查里 23 行的两侧包含度
        # 全部 ≤ 0.800 或全部 = 1.000，两支在 0.80~0.90 之间**无样本**（标定探针
        # `动力系统/…Katok/_extract/_tm_contain_calib.py`）。
        if any(_containment(norm_math(p), nb) >= _CONTAINMENT_EXEMPT for p in own):
            continue
        best_m, best_r = None, 0.0
        for m, bodies in claim_side.items():
            if m == n or m in ign:
                continue
            r = max(_ratio(nb, norm_math(p)) for p in bodies)
            if r > best_r:
                best_m, best_r = m, r
        if best_m is None or best_r < hi:
            continue                      # 哪边都配不上 = 内容改写，本族不判
        # 🔴 **同式残缺闸（containment）**（Koopman p447 (16.40) 实测，2026-10-04）：
        # 印面 OCR 常把同一条式子读成**两份不等长的账身**——(16.40) 那行只读上半
        # （`[f(X)]~N(0,[k(Φ,Φ) k(Φ,Ψ(x')]`，34 字符），(16.41) 的窗口里却混进一条
        # `cls=None` 的**完整 k 型读**（48 字符，实为上一行的重复幻觉）。于是交付里配对
        # 正确的 (16.40) 正文对邻号 r=0.97 > 对自己 r=0.70，`_ratio` 的对称差被**长度差**
        # 单方面拉低——这不是「配错号」，是「自己那号的账身残缺」。
        # 判据：若自己那号的某条印面正文（≥ `min_body`，排除残段碰巧被包含）与 claimed
        # owner 的正文**互相包含**（`_containment ≥ hi`，即一方的匹配字符几乎全落在
        # 另一方里），则两格装的是同一条式子，账本无法分辨归属 → 无证据不判。
        # 真移位（Katok (9.3.2) 配 (9.4.2)、Lee (9.25) 配 (9.26)）的两侧是**不同**的
        # 式子，互相包含率远低于 `hi`，故不受影响。
        claim = max((norm_math(p) for p in claim_side[best_m]),
                    key=lambda pm: _ratio(nb, pm), default='')
        if any(_containment(op, claim) >= hi or _containment(claim, op) >= hi
               for op in (norm_math(p) for p in own)
               if len(op) >= min_body):
            continue
        # 🔴 **账本判别力闸**： claimed owner `(best_m)` 的印面正文若与**别的印面号**
        # 也高度相似，那本账对 `(best_m)` 就没有判别力——「b 像 (m)」不构成「b 属于
        # (m)」的证据（Leinster ch5 实测：交换图被 OCR 读成 `xlongrightarrowatopiotaatop`
        # 一类的乱码串，归一化后 20/26 个字符是箭头命令名，任两张图之间都能配到
        # 0.83-0.85；Apostol 的同骨架短式族同理）。无证据不判，与账太薄 / 过短两支
        # 同一约定。两侧都用 `claim_side`（≥ `min_body`）：残段之间的 0.8+ 是长度差的
        # 产物，不构成「账本失去判别力」的证据。
        if any(_ratio(claim, norm_math(p)) >= hi
               for m2, bodies in claim_side.items()
               if m2 != best_m for p in bodies):
            continue
        # 🔴 归属仲裁：`(best_m)` 那一格自己配得好 = `b` 只是「另一个长得像的式子」
        holder = carrier.get(best_m)
        holder_r = 0.0
        if holder is not None and holder is not body:
            hn = norm_math(holder)
            if len(hn) >= min_body:
                holder_r = max(_ratio(hn, norm_math(p)) for p in claim_side[best_m])
        if best_r <= holder_r:
            continue
        # 局部账本空洞守卫 (2026-11-12 Cover & Thomas ch16): 印面密集标签页
        # 上 Voronoi 把标签与展示式整体错配一格时, 会留下「有标签无账身」
        # 的唯一空洞 (本例 16.152 为 None, 其余 150/151/153 都有账身),
        # 相邻号的正文则被算到隔了数格的另一号 (16.150 -> 16.153).
        # 此时「b 像 (m)」只是错位
        # 账本的产物, 不构成「b 属于 (m)」的证据 -> 无证据不判. 真移位一格
        # (Lee 9.25->9.26) 相隔 1 不在此列; 三段号 (Katok 9.3.2->9.4.2)
        # 不走本分支. 单调: 只减少告警.
        if _ledger_gap_between(printed, n, best_m):
            continue
        seen.add(n)
        rows.append({
            'number': n,
            'status': 'TAG_MISMATCH',
            'summary_latex': (body or '').strip()[:60],
            'source_text': (f'正文与印面 ({best_m}) 相符 r={best_r:.2f}，'
                            f'与自己的 ({n}) 不符 r={self_r:.2f}'
                            + (f'（而总结贴在 ({best_m}) 的正文对 ({best_m}) '
                               f'仅 r={holder_r:.2f}，故该格也错位）'
                               if holder_r else '')),
        })
    return rows
