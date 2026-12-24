"""
verify_chapter.py — the single MANDATORY gate for a chapter. It enforces ALL
completeness/validity layers in one command.

All verification layers live as independent modules under `verify/`,
registered in `verify/script/register_all.py` and orchestrated by
`verify/base.VerifyManager`.  This file is now a THIN SHELL:

  * The authoritative layer REGISTRY (ordered list, --fix scope) is
    `verify/verify.md` (SSOT).  Per-layer semantics / thresholds /
    byte-contract live in `verify/<semantic_name>/<snake>.md` — do NOT duplicate
    them here.  Run order == each layer's `order` attribute (auto-discovered).
  * Configuration is read ONCE by `config.ConfigLoader` (the single source
    of truth for verify_config.json + chapter_map.json + figure_index.json +
    per-chapter ignore/manual files).  Layers read config through their
    VerifyContext; nothing is passed field-by-field anymore (`disable` /
    `scheme` / `ignore_*` passthrough are gone).
  * `verify_one(...)` delegates to `VerifyManager.verify_one(...)`, which returns
    the SAME byte-compatible result dict the old inline implementation produced
    (so `report.print_result`, `verify_all` and `main` are unchanged).
  * `--fix` calls `fix_all_layers(md)`, a backward-compatible shim that delegates
    to `VerifyManager.fix(...)`, returning the same {h,h_stmt,h_ul,h_mbq,g,i,j,k,l,m,n}
    change dict.

Exit 0 only when there is NO truly-missing item AND NO B-layer blocking issue
AND NO KaTeX error AND (if figure_index.json present) NO missing-figure gap AND
NO invalid figure AND NO quote-block continuity gap (G-layer).
Referenced by write-source 步骤 8（批量校验硬闸）。
"""
import os
import sys
import atexit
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
from page_json import PageJson
from lib.page_dir import resolve_page_dir

import sys, os, json, glob, re
from contextlib import contextmanager


from verify_config import ConfigLoader, ConfigError, _norm_win
from verify.script.base import VerifyManager
from verify.script.register_all import LAYER_REGISTRY
from verify.script.report import print_result
# --ignore / --ignore-figure loaders.
from verify.script.ignore_files import load_ignore, load_ignore_fig
# 🔒 PREFLIGHT（2026-08 复盘落地）：围栏/公式块前置检查表（只读）。
from verify.script.preflight import print_preflight


def _preflight_gate(md_file):
    """🔒 PREFLIGHT 门（--fix 启用前必跑）：输出围栏/公式块检查表。

    返回 True 时才允许进入 fixer 管线（围栏配对且无 \\tag 落在块外）。
    只读，永不修改文件。
    """
    from verify.script.preflight import preflight_md
    pf = preflight_md(md_file)
    print('[PREFLIGHT] %s: fences=%d balanced=%s blocks=%d tags=%d (in=%d)'
          % (os.path.basename(md_file), pf['fences'],
             'YES' if pf['balanced'] else 'NO', pf['blocks'],
             pf['tags_total'], pf['tags_in']))
    if not pf['balanced']:
        print('  !! 围栏不配对：禁止 --fix（含 --fix-force）。先修复 $$ 围栏'
              '（步骤见 verify/format_verify/format_verify.md「前置守卫」）。')
        return False
    if pf['tags_outside']:
        print('  !! 有 \\tag 落在配对块外（%s）：先以公式行/\\tag 为锚点整体重建'
              '公式块，再跑 fixer。'
              % ','.join(pf['tags_outside'][:8]))
        return False
    return True


def _fix_disabled_hint(md_file):
    """全层 --fix 默认禁用提示。"""
    print('[FIX] 全层 --fix 已默认禁用（防止 G 层在内容未归位时污染正文，'
          '2026-08 Ch1/Ch6 事故）。请改为：')
    print('      1) 单层修复：按需选择性调用对应 fixer 或手工定点修改；')
    print('      2) 整章自动修复：确认文件围栏配对后，显式加 --fix-force 越过。')
    print('      （--fix-force 仅在围栏配对 + 无块外 \\tag 时生效；'
          '不配对时即使 --fix-force 也拒绝运行。）')


def _fix_requested(argv):
    """True when the caller asked for the full-layer fix pipeline."""
    return '--fix' in argv and '--fix-force' in argv

def _section_num_from_filename(fn):
    """Extract the section number (as str) from a split section filename.

    Section files follow the rule-D naming: `第{N}章_{M}_{名称}.md` (zh) or
    `Chapter{N}_{M}_{名称}.md` (en) — one underscore after the chapter marker,
    another after the section id {M}. Legacy forms without the second
    underscore (`第{N}章_{M}{名称}.md`, `第{N}章{M}{名称}.md`) still parse.
    🔴 Section id {M} may use dot (`3.2`) OR dash (`5-2`) as its intra-chapter
    separator — do Carmo's `Chapter5_5-2_...` uses dash (76 files, verified
    across corpus). Old regex `[\\d.]+` truncated `5-2` to `5`, making every
    section of that chapter share one sort key → `chapter_md_groups` fell back
    to lexicographic order (5-10, 5-11, 5-1, …) → U-layer delivered-order gate
    produced 132 false "late-page-before-early-page" reports. Both this regex
    and the sort key in `chapter_md_groups` must split on `[.\\-]` together.
    Returns None if the name is not a section file (e.g. the merged
    第N章_*.md / ChapterN_*.md file).
    """
    base = re.sub(r"^Original-[a-z0-9-]+-", "", os.path.basename(fn))
    m = None
    if base.startswith('第') and '章' in base:
        m = re.match(r'^第\d+章_?(\d+(?:[.\-]\d+)*)', base)
    else:
        m = re.match(r'^Chapter\d+_(\d+(?:[.\-]\d+)*)', base)
    if not m:
        return None
    sec = m.group(1)
    if not sec or sec.endswith('.'):
        return None
    return sec


from data.book_structure.book_structure import chapter_label, chapter_ordinal


def _appendix_letter(book_dir, ch):
    """Return 'A'..'Z' when the structure contract names chapter `ch`
    ``Appendix <L> ...`` (math-textbook back-matter units), else None.

    SSOT for the letter is the per-chapter contract
    `_extract/book_structure/{ch{N},appendix{X}}.json` (written by
    build_structure from the PDF headings) — never guessed from filenames.
    """
    ext = os.path.join(book_dir, '_extract')
    try:
        from data.book_structure.book_structure import BookStructure
        bs = BookStructure.load(ext, book_dir)
    except Exception:
        return None
    if bs is None:
        return None
    node = bs.find_chapter(str(ch))
    if node is None:
        return None
    m = re.search(r'\bAppendix\s+([A-Z])\b', str(node.name or ''))
    if m:
        return m.group(1)
    # Also match "A Title" pattern (appendix without "Appendix" prefix)
    m2 = re.match(r'^([A-Z])\s+\S', str(node.name or ''))
    if m2 and m2.group(1) in 'ABCDEFGHIJKLMNOPQRSTUVWXYZ':
        return m2.group(1)
    return None


def chapter_md_groups(book_dir, ch):
    """Return per-language verification groups for chapter `ch`.

    A group is a list of .md files that together form one language's full
    chapter: either the single merged file or the rule-D section files sorted
    by section number.  Naming follows the chapter kind (2026-09-08):
      kind=1 chapter    → 第N章_*.md / ChapterN_*.md
      kind=2 appendix   → + 附录L_*.md / AppendixL_*.md
      kind=3 supplement → + 补篇L_*.md / SupplementL_*.md   (L = 章字母位)
    """
    groups = []
    pats = [
        (f'第{ch}章_*.md', f'第{ch}章*.md'),       # zh chapter
        (f'Chapter{ch}_*.md', f'Chapter{ch}_*.md'),  # en chapter
    ]
    # kind-aware appendix/supplement letter patterns（letter = 章字母位本身）。
    kind = 1
    try:
        from data.book_structure.book_structure import chapter_kind, prime_chapter_kinds
        prime_chapter_kinds(os.path.join(book_dir, '_extract'))
        kind = chapter_kind(ch)
    except Exception:
        kind = 1 if str(ch)[:1].isdigit() else 2
    if kind == 2:
        lab = chapter_ordinal(ch)
        if lab:
            pats.append((f'附录{lab}_*.md', f'附录{lab}*.md'))          # zh appendix
            pats.append((f'Appendix{lab}_*.md', f'Appendix{lab}_*.md'))  # en appendix
        else:
            pats.append(('附录.md', '附录.md'))                          # 无编号附录（裸名）
            pats.append(('附录_*.md', '附录_*.md'))
            pats.append(('Appendix.md', 'Appendix.md'))
            pats.append(('Appendix_*.md', 'Appendix_*.md'))
        # 🔴 无编号附录的**带标题中文形制**（`附录_XXX.md`，merge_units 按 manifest
        #    `final_md` 写出，与 flows/_flow_contract.py::_md_group 的
        #    `["附录.md", "附录_*.md", …]` 同源）必须一并识别：旧实现只认裸名
        #    `附录.md`，于是这类中文版附录文件**整本不进 verify**（静默漏检，
        #    Serre GTM42 实测 `--all` 报 39/39 而磁盘 40 个 md，2026-09-29 根治）。
    elif kind == 3:
        lab = chapter_ordinal(ch)
        if lab:
            pats.append((f'补篇{lab}_*.md', f'补篇{lab}*.md'))            # zh supplement
            pats.append((f'Supplement{lab}_*.md', f'Supplement{lab}_*.md'))  # en supplement
        else:
            pats.append(('补篇.md', '补篇.md'))                           # 无编号补篇（裸名）
            pats.append(('补篇_*.md', '补篇_*.md'))
            pats.append(('Supplement.md', 'Supplement.md'))
            pats.append(('Supplement_*.md', 'Supplement_*.md'))
    # Keep original-language chapters distinct from their English translation.
    for merged_pat, sec_pat in list(pats):
        if merged_pat.startswith(("Chapter", "Appendix", "Supplement")):
            pats.append(("Original-*-" + merged_pat, "Original-*-" + sec_pat))
    for merged_pat, sec_pat in list(pats):
        if merged_pat.endswith("_*.md") and not merged_pat.startswith(("附录_", "补篇_", "Appendix_", "Supplement_")):
            plain = merged_pat.replace("_*.md", ".md")
            if (plain, plain) not in pats:
                pats.append((plain, plain))
    for merged_pat, sec_pat in pats:
        merged = [f for f in glob.glob(os.path.join(book_dir, merged_pat))
                  if _section_num_from_filename(f) is None]
        if merged:
            groups.append(sorted(merged))
            continue
        sec = [(f, _section_num_from_filename(f))
               for f in glob.glob(os.path.join(book_dir, sec_pat))]
        sec = [(f, n) for f, n in sec if n is not None]
        if not sec:
            continue
        sec.sort(key=lambda x: tuple(int(p) for p in re.split(r'[.\-]', x[1])))
        groups.append([f for f, n in sec])
    return groups


_MERGED_VIEW_LANG = re.compile(r"^\._verify_merged_(?P<label>.+)_(?P<lang>cn|en)\.md$")

# 🔴 2026-11-12：临时章视图按「用途 + 语言」复用固定文件名，进程退出时统一清理。
# 旧实现每组新建+删除一个文件，52 章的书在单条命令内累计 ~100 次删除，触发宿主
# safe-delete 50 次批量确认墙，verify 中途退出、日志无 PASS 行（假失败）。
_TMP_VIEWS = set()


def _cleanup_tmp_views():
    for p in list(_TMP_VIEWS):
        try:
            os.remove(p)
        except OSError:
            pass
    _TMP_VIEWS.clear()


atexit.register(_cleanup_tmp_views)


def _group_lang(grp):
    """判定一个 md 组属于哪种语言：cn（中文）/ en（英文）/ None（未知）。

    依据组内首个文件名前缀（与 chapter_md_groups 的命名约定同源）：
      cn → 第N章_* / 附录*_* / 附录.md / 补篇*_* / 补篇.md
      en → ChapterN_* / Appendix*_* / Appendix.md / Supplement*_* / Supplement.md

    🔴 合并视图（`_merged_temp_path` 写出的 `._verify_merged_<章>_<lang>.md`）也认：
    那种文件名以 `.` 起头、既不是 `第N章` 也不是 `ChapterN`，只把语种写在末尾。消费方
    拿到的是**视图路径**而不是组，若这里返回 None，「按语种配对单元侧」就会退回源侧
    （实测 2026-10-23：Weibel ch10 中文合并视图拿英文单元正文去定位 → 1/152 命中 →
    交付顺序判据在整章中文侧什么都不测，还打印得像个结论）。语种本来就是视图文件名
    必须携带的信息（见 `_merged_temp_path` 文档），此处只是把它读回来。
    """
    if not grp:
        return None
    b = os.path.basename(grp[0])
    original = re.match(r"^Original-([a-z]{2,3}(?:-[a-z0-9]+)*)-(?:Chapter|Appendix|Supplement)", b)
    if original:
        return original[1]
    if b[:1] in ('第', '附', '补'):
        return 'cn'
    if b.startswith('Chapter') or b.startswith('Appendix') or b.startswith('Supplement'):
        return 'en'
    m = _MERGED_VIEW_LANG.match(b)
    return m.group('lang') if m else None


# 🔴 同一「章 + 语种」的多份合并交付物 = 重复交付（见 duplicate_merged_deliveries）
_DUP_HEAD = re.compile(r'^(第\d+章|Chapter\d+|附录[0-9A-Za-z]*|Appendix[0-9A-Za-z]*'
                       r'|补篇[0-9A-Za-z]*|Supplement[0-9A-Za-z]*)'
                       r'(?:[_.]|$)')


def duplicate_merged_deliveries(book_dir):
    """返回 [(语种, 章前缀, [文件名…])]：同一章同语种存在 ≥2 份**合并稿**。

    交付契约是每个 (章, 语种) 只有一种形态：要么一份合并稿，要么一组节文件
    （节文件由 `_section_num_from_filename` 排除，另有 `--reconcile` 判据）。
    合并稿写出时不会覆盖**旧名**文件（章名一旦换形制，如 `第9章_测度论熵.md` →
    `第9章_Measure-Theoretic_Entropy.md`），旧文件就留在盘上当第二份交付；
    `chapter_md_groups` 会把同前缀的合并稿全部并进同一个组 → 该章正文/`\tag`
    在校验视图里出现两次。Q 层开着的书会报 duplicate \\tag 硬 FAIL（Katok ch1），
    Q 层没开的书则**静默通过**（IntroDS 第9章 实测）——故此判据必须独立于 Q 层。

    判据跨语料普查校准（50 书 / 全部章前缀桶）：命中 1 组，即 IntroDS 第9章 本身，
    零假阳。
    """
    buckets = {}
    for fn in sorted(os.listdir(book_dir)):
        if not fn.endswith('.md'):
            continue
        if _section_num_from_filename(fn) is not None:
            continue                       # 节文件另有判据
        m = _DUP_HEAD.match(fn)
        if not m:
            continue
        head = m.group(1)
        lang = 'cn' if head[:1] in ('第', '附', '补') else 'en'
        buckets.setdefault((lang, head), []).append(fn)
    return [(lang, head, names) for (lang, head), names in sorted(buckets.items())
            if len(names) > 1]


def _norm_lang(token):
    """归一化语言标记：zh/cn → 'cn'，en → 'en'，其余（含 None/空）→ None。"""
    if not token:
        return None
    t = str(token).strip().lower()
    if t in ('cn', 'zh', 'zh-cn', 'zh_hans', '中文'):
        return 'cn'
    if t in ('en', 'english'):
        return 'en'
    return t if re.fullmatch(r"[a-z]{2,3}(?:-[a-z0-9]+)*", t) else None


def _merge_section_files(section_files):
    """Merge section files back into one full-chapter content string."""
    merged_lines = []
    title_seen = False
    for i, fp in enumerate(section_files):
        with open(fp, encoding='utf-8-sig') as f:
            lines = f.read().split('\n')
        for j, line in enumerate(lines):
            if j == 0 and line.startswith('# ') and not title_seen:
                merged_lines.append(line)
                title_seen = True
                continue
            if j == 0 and line.startswith('# ') and title_seen:
                continue
            merged_lines.append(line)
    return '\n'.join(merged_lines).rstrip('\n') + '\n'


def _merged_temp_path(book_dir, ch, section_files, kind='view'):
    """Write merged chapter content to a temp file and return its path.

    🔴 文件名必须携带**本组语言**（Iwaniec–Kowalski 解析数论 ch7/ch15 实测 2026-09-29）：
    🔴 2026-11-12 起文件名按「用途 + 语言」复用（不再含章号），见
    `_TMP_VIEWS`：避免逐组删除触发宿主批量删除确认墙。
    按节拆分的章会被并回一个临时文件再跑各层，而若干「译版豁免」判据
    （`verbose_gates.is_translated_md`）读的就是文件名的中文侧前缀。旧名
    `._verify_merged_ch{N}.md` 两侧共用、以 `.` 起头 → 中文侧节文件被并出的临时视图
    失去「译版」身份，Tier-3 证明分条闸只对 EN 源侧跑过、却在 CN 合并视图上复活，
    于是同一内容「源过 / 译不过」（本书 ch7 1 处、ch15 2 处 `**证明梗概。**` 假阳）。
    """
    lang = _group_lang(section_files)
    suffix = f'_{lang}' if lang else ''
    # kind 区分主视图 / 译组配对视图，避免互相覆盖；label 段仍能被
    # _MERGED_VIEW_LANG 读回语种（只要求末尾 _cn / _en）。
    tmp = os.path.join(book_dir, f'._verify_merged_{kind}{suffix}.md')
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write(_merge_section_files(section_files))
    _TMP_VIEWS.add(tmp)
    return tmp


def _src_lang_group(grp, groups):
    """本章**译组** `grp` 的源语言配对组 = 同章唯一的非中文组；缺失或歧义 → None。

    三语书（原文 + 中 + 英）会有两个非中文组 → 不猜哪一个才是配对源，返回 None，
    于是「结构继承源本」豁免一条都不生效（fail-closed）。
    """
    original = [g for g in groups if _group_lang(g) not in (None, "cn", "en")]
    if len(original) == 1:
        return original[0]
    others = [g for g in groups if g is not grp and _group_lang(g) != 'cn']
    return others[0] if len(others) == 1 else None


@contextmanager
def _src_pair_view(book_dir, ch, grp, groups):
    """译组的源语言**整章配对视图**路径；无配对 → None（退出时清理自建临时视图）。

    verify_all 消费的是合并后的章视图，配对侧也必须给章视图，两侧才在同一粒度比
    顶层标签族 / 分隔线指纹。所有文档级「译本继承」判据只经此口读配对。
    """
    if _group_lang(grp) != 'cn':
        yield None
        return
    pair = _src_lang_group(grp, groups)
    if not pair:
        yield None
        return
    if len(pair) > 1:
        yield _merged_temp_path(book_dir, ch, pair, kind='pair')
        return
    yield pair[0]


def source_pair_for_md(book_dir, ch, md_file):
    """`--fix` 侧的配对解析（不建临时视图）：节文件 ↔ 同节序源文件，整章 ↔ 整章。

    与 `_src_pair_view` 同一份「唯一非中文组」判据（`_src_lang_group`），因为检测趟
    与修复趟必须共用同一配对口径——否则 verify 已豁免的写法会被 `--fix-force` 再
    「修」成与源本分歧的结构。形制不对齐（一侧整章、一侧按节）时返回 None：
    宁可不豁免，也不拿整章去比一节。
    """
    if not book_dir or ch is None:
        return None
    groups = chapter_md_groups(book_dir, ch)
    me = next((g for g in groups if md_file in g), None)
    if me is None or _group_lang(me) != 'cn':
        return None
    pair = _src_lang_group(me, groups)
    if not pair:
        return None
    if len(pair) == len(me):
        return pair[me.index(md_file)]
    return pair[0] if len(pair) == 1 else None


def _make_loader(ext, book_dir, extra_ignore=None, manual_override=None):
    """Construct the single ConfigLoader (config source of truth).

    Enforces the mandatory book-config gate (config_setting 流程 规则1) before
    any verification: a **missing** config file is treated as a hard error
    (``allow_absent=False`` -> raise ConfigError -> exit 2), because per the
    rule "文件缺失不能用默认配置，必须重新配置" and "任何 verify 跑起来之前，
    配置必须完整". A present-but-incomplete config (no ordinal / invalid
    section hierarchy) also raises ConfigError.  All verify call sites
    (verify_one / verify_all / fix_all_layers / --all --fix) route through this
    helper, so the gate is applied uniformly.  (scan_skeleton uses its own
    ``require_complete(allow_absent=True)`` warn+default safety net — that is a
    deliberate carve-out, not a verify path.)
    """
    # 🔒 上游闸补充：verify 依赖分章契约（book_structure/ch{N}.json / appendix{X}.json / supplement{S}.json）
    # 作为编号项基准（分章契约是唯一格式；整书单文件 book_structure.json 不被读取）。
    # 缺失说明 structure 子流程未跑完（或跳步），禁止校验——否则 data_provider
    # 无基准、编号项查漏失效。这是"上一步没做完不能进下一步"在 verify 端的落地。
    from data.book_structure.book_structure import list_chapter_keys
    if not list_chapter_keys(ext):
        bs = os.path.join(ext, "book_structure")
        raise ConfigError(
            f"[verify] BLOCKED: 缺分章契约 {bs}{os.sep}ch{{N}}.json / appendix{{X}}.json / supplement{{S}}.json"
            f"（structure 子流程未产出，或产出为零章）。"
            f"须先完成 structure 子流程（build_structure + 完整性闸门）"
            f"再跑 verify。严禁跳步。"
        )
    loader = ConfigLoader(ext, book_dir or os.path.dirname(ext) or ext,
                          extra_ignore=extra_ignore,
                          manual_override=manual_override)
    loader.require_complete(allow_absent=False)
    return loader


def verify_one(ch, start, end, md, ext, book_dir=None, extra_ignore=None,
               src_pair_md=None, manual_override=None):
    """Verify a single chapter. Returns the byte-compatible result dict.

    All configuration is read by a ConfigLoader built from <ext>/<book_dir>;
    no config is passed field-by-field.

    `src_pair_md`：`md` 为**译本**时其同章源语言配对 md（F 层「结构继承源本」豁免的
    唯一入口，由 `verify_all` 经 `_src_pair_view` 解析）。None = 解析不出配对 →
    一条都不豁免（fail-closed）。
    """
    loader = _make_loader(ext, book_dir, extra_ignore=extra_ignore,
                          manual_override=manual_override)
    mgr = VerifyManager(LAYER_REGISTRY, loader)
    return mgr.verify_one(ch, start, end, md, ext, src_pair_md=src_pair_md)


def _lookup_item_detail(key, items):
    """Look up an item by key in the extracted items list.
    Returns dict with label, page, text (first 150 chars), or None."""
    for it in items:
        if it['key'] == key:
            return {
                'label': it.get('label', ''),
                'page': it.get('page', '?'),
                'text': it.get('text', '').strip()[:150]
            }
    return None


def _load_page_context(ext, ch, key, items):
    """Try to find the page JSON and return surrounding lines for a missing item."""
    detail = _lookup_item_detail(key, items)
    if not detail or detail['page'] == '?':
        return None
    try:
        pg = int(detail['page'])
    except ValueError:
        return None
    fp = os.path.join(resolve_page_dir(ext, ch), f'page_{pg:03d}.json')
    if not os.path.exists(fp):
        return None
    with open(fp, encoding='utf-8') as f:
        data = PageJson.load(fp).data
    text_blocks = data.get('text', [])
    item_text = detail['text']
    for block in text_blocks:
        txt = block.get('text', '')
        if item_text[:30] in txt:
            return txt.strip()[:200]
    return None


def _write_formula_audit(ext, rows):
    """Aggregate Q-LAYER audit rows across chapters into <ext>/formula_audit.md.

    Machine only checks sequence-label structure; formula CONTENT correctness is
    left to human reconciliation via the side-by-side summary/source dump.

    Identical rows are collapsed: `--all` verifies every language group of every
    chapter, so the same row is fed in once per group without this.  Row order
    of first appearance is preserved.
    """
    path = os.path.join(ext, 'formula_audit.md')
    seen = set()
    uniq = []
    for r in rows:
        key = (r.get('number'), r.get('status'), r.get('summary_latex'),
               r.get('source_text'))
        if key in seen:
            continue
        seen.add(key)
        uniq.append(r)
    rows = uniq
    fab = [r for r in rows if r.get('status') == 'FABRICATED']
    inc = [r for r in rows if r.get('status') == 'INCONSISTENT']
    miss = [r for r in rows if r.get('status') == 'MISSING']
    lines = [
        "# 公式序标对账报告（Formula Sequence-Label Audit）\n",
        "> 由 verify Q 层（verify_config.json 配置 `formula` map 时启用）生成。机器仅做**序标结构**校验"
        "（编造/错位/跨章/遗漏）；公式**内容正确性**请人工对账（本报告并排给出"
        "总结 LaTeX 与书源文本片段）。\n",
        "## 汇总\n",
        f"- 对账行数: {len(rows)}",
        f"- 编造 FABRICATED: {len(fab)}",
        f"- 不一致 INCONSISTENT: {len(inc)}",
        f"- 遗漏 MISSING: {len(miss)}",
        "",
        "## 明细\n",
        "| 序标(normalized) | 状态 | 总结公式LaTeX(截断60字) | 书源文本片段(截断60字) |",
        "|---|---|---|---|",
    ]
    for r in rows:
        number = (r.get('number') or '').replace('|', '\\|')
        status = r.get('status', '')
        sl = (r.get('summary_latex') or '').replace('|', '\\|')
        st = (r.get('source_text') or '').replace('|', '\\|')
        lines.append(f"| {number} | {status} | {sl} | {st} |")
    lines.append("")
    try:
        with open(path, 'w', encoding='utf-8') as f:
            f.write('\n'.join(lines))
        print(f"\n[Q] formula_audit.md written -> {path}")
    except Exception as e:  # pragma: no cover - best-effort report
        print(f"\n[Q] WARNING: failed to write formula_audit.md: {e}")


def verify_all(ext, book_dir, extra_ignore=None, only_lang=None,
               manual_override=None):
    """Verify all chapters using chapter_map.json (read by ConfigLoader).
    Returns True if all pass.

    only_lang（'cn'/'zh' → 中文；'en' → 英文；None → 全部）：只校验指定语言的 md 组，
    供 merge_source 步在翻译**之前**只校源版；merge_translation 末步不传（源+译全覆盖）。
    """
    only_lang = _norm_lang(only_lang)
    loader = _make_loader(ext, book_dir, extra_ignore=extra_ignore,
                          manual_override=manual_override)
    if not loader.chapters:
        cm_path = os.path.join(ext, 'chapter_map.json')
        print(f"ERROR: chapter_map.json not found / empty at {cm_path}")
        return False

    results = []
    matched_count = 0
    skipped = []
    # Q-LAYER audit aggregation (only meaningful when a chapter enabled the `formula` map).
    q_active = False
    all_q_rows = []

    def _ch_sort_key(c):
        v = c.ch
        try:
            return (0, int(str(v)), "")
        except (TypeError, ValueError):
            return (1, 0, str(v))

    for info in sorted(loader.chapters.values(), key=_ch_sort_key):
        ch = info.ch
        start, end = info.start, info.end

        groups = chapter_md_groups(book_dir, ch)
        if not groups:
            print(f"{chapter_label(ch)}: SKIP — no .md file found")
            skipped.append(ch)
            continue
        # 🔴 配对解析始终用**未过滤**的全语言组：`--only-lang cn` 只影响「校哪些组」，
        # 不能顺手抹掉译本的配对源（否则同一份译本 md 在带/不带 --only-lang 时结论
        # 不同 → merge_source（only-lang=en）与 merge_translation（全覆盖）口径分叉）。
        all_groups = groups
        if only_lang:
            groups = [g for g in all_groups if _group_lang(g) == only_lang]
            if not groups:
                print(f"{chapter_label(ch)}: SKIP — no [{only_lang}] .md file found")
                continue

        for grp in groups:
            matched_count += 1
            if len(grp) == 1:
                md = grp[0]
                md_display = os.path.basename(md)
            else:
                md = _merged_temp_path(book_dir, ch, grp)
                md_display = (f"{os.path.basename(grp[0]).split('_')[0]}_"
                              f"合并{len(grp)}节")
            with _src_pair_view(book_dir, ch, grp, all_groups) as src_pair:
                r = verify_one(ch, start, end, md, ext, book_dir,
                               extra_ignore=extra_ignore, src_pair_md=src_pair)
            print(f"--- Chapter {ch}: {md_display} ---")
            status = print_result(r)
            r['status'] = status
            r['md'] = md_display
            results.append(r)
            if r.get('q_checked'):
                q_active = True
                all_q_rows.extend(r.get('q_rows', []) or [])
            print()

    # Summary
    print("=" * 60)
    print("SUMMARY:")
    all_pass = True
    for r in results:
        status = r['status']
        if status != 'PASS':
            all_pass = False
        tm = len(r['truly_missing'])
        bl = len(r['blocking'])
        ke = len(r['katex_lines'])
        dmiss = len(r['d_layer'].get('missing_sections', []))
        dcont = len(r['d_layer'].get('continuity_sections', []))
        fgmiss = '-' if r.get('fig_skipped') else len(r.get('fig_missing', []))
        fginv = '-' if r.get('fig_skipped') else len(r.get('fig_invalid', []))
        if r.get('fig_skipped'):
            emb_disp = '-'
        else:
            emb_disp = f"{r.get('fig_embedded', 0)}/{r.get('fig_detected', 0)}"
        ggaps = len(r.get('quote_gaps', []))
        epg = len(r.get('ex_proof_gaps', [[]])[0]) if r.get('ex_proof_gaps') else 0
        hbq = len(r.get('h_structural_bq', []))
        hstmt = len(r.get('h_stmt_bq', []))
        hul = len(r.get('h_ul_bq', []))
        hmbq = len(r.get('h_mbq', []))
        isp = len(r.get('i_sep_gaps', []))
        jsp = len(r.get('j_header_dash', []))
        ksp = len(r.get('k_proof_list', []))
        lsp = len(r.get('l_sep_blanks', []))
        hblank = len(r.get('heading_blank_above', []))
        mdm = len(r.get('m_dm_gt', []))
        nbq = len(r.get('n_bq_empty', []))
        nbq_nested = len(r.get('nested_bq', []))
        # F-LAYER FORMAT 聚合（原 C/G/H/I/J/K/L/M/N 九层统一为代号 F）：
        # 所有格式子项 finding 数求和，单一 F 计数呈现。
        f_n = (ke + ggaps + epg + hbq + hstmt + hul + hmbq
               + isp + len(r.get('i_prose_sep', [])) + jsp + ksp + lsp + hblank
               + mdm + nbq + nbq_nested + len(r.get('heading_sep', []))
               + len(r.get('ex_bq_scope', [])))
        osub = len([g for g in r.get('o_subitem_gaps', []) if g.strip().startswith('x')])
        qf = len(r.get('q_fabricated', []) or [])
        qi = len(r.get('q_inconsistent', []) or [])
        qm = len(r.get('q_missing', []) or [])
        # 🔴 Q 层未启用（formula 配置缺失）时不得显示成 "QF:0/0/0" —— 那看起来
        # 像「查过且零问题」，直接违反 verify.md:44 的 no-op 红线。
        q_disp = (f"QF:{qf}/{qi}/{qm}" if r.get('q_checked')
                  else ("Q:UNCONFIGURED" if r.get('q_unconfigured') else "Q:SKIPPED"))
        print(f"  {chapter_label(r['ch']):>9s}: {status:4s}  M:{tm} B:{bl} Dc:{dcont} Dmiss:{dmiss} "
              f"FgMiss:{fgmiss} FgInv:{fginv} Emb:{emb_disp} F:{f_n} Osub:{osub} "
              f"{q_disp}  {os.path.basename(r['md'])}")

    pass_count = sum(1 for r in results if r['status'] == 'PASS')
    print(f"\nPASS: {pass_count}/{len(results)}")

    # Q-LAYER formula audit report — only when some chapter enabled the `formula` map.
    if q_active and all_q_rows:
        _write_formula_audit(ext, all_q_rows)
    # 🔴 语言过滤时空匹配 = 该语种 md 一个都没校验到（尚未拼接 / 语言标记错），
    # 绝不能当成 PASS 放行（否则 merge_source 证据会在源版根本没拼出来时假绿）。
    if matched_count == 0:
        print("[verify_all] BLOCKED: 一个 md 都没校验到（未拼接或命名不符）——视为未通过。")
        return False
    if only_lang and matched_count == 0:
        print(f"[only-lang={only_lang}] BLOCKED: 没有任何 [{only_lang}] 版 md 被校验到"
              f"（未拼接或语言不符）——视为未通过。")
        return False
    if skipped:
        print("[verify_all] BLOCKED: %d 章未找到任何 md（%s）——该章未参与校验，不得计入 PASS"
              % (len(skipped), ", ".join(chapter_label(c) for c in skipped[:8])))
        return False
    return all_pass


def _flag_value(flag):
    """Return the value following `flag` on the command line, or None."""
    if flag in sys.argv:
        i = sys.argv.index(flag)
        if i + 1 < len(sys.argv) and not sys.argv[i + 1].startswith('-'):
            return sys.argv[i + 1]
    return None


def _strip_flags(argv, flags_with_value):
    """Drop each flag token and its following value from argv (positional parse)."""
    out = []
    skip = False
    for a in argv:
        if skip:
            skip = False
            continue
        if a in flags_with_value:
            skip = True
            continue
        out.append(a)
    return out


def _fences_balanced(md_file):
    """🔒 PREFLIGHT guard: True when the file's `$$` fences are even (paired).

    An unpaired fence flips the parity of every later block, so any
    block-scope fixer would "repair" against a wrong map (2026-08 Ch1/Ch6
    incidents).  Read-only check via verify/script/preflight.py."""
    from verify.script.preflight import preflight_md
    return preflight_md(md_file)['balanced']


def fix_all_layers(md_file, book_dir=None, force=False, ch=None):
    """Deprecated shim → VerifyManager.fix. Kept for backward-compatible callers
    (main / --fix). Returns the same change dict as the old fix_all_layers.

    🔒 前置守卫（2026-08 复盘落地）：`$$` 围栏不配对时**拒绝运行全部 fixer**
    （fail fast 优于静默污染），并返回 {'preflight_blocked': 1}。CLI 需显式
    `--fix-force` 越过；编程调用传 force=True。

    `ch` 已知时按 `_src_lang_group` 同一口径解析译本的源语言配对 md，交给 H 层
    修复器做「结构继承源本」豁免——检测趟豁免、修复趟照包 = 判据分叉。
    """
    if not force and not _fences_balanced(md_file):
        print(f"[PREFLIGHT] BLOCKED: {os.path.basename(md_file)} 的 $$ 围栏不配对，"
              f"已拒绝运行 --fix（按块作用域修复在错位配对下会污染正文）。"
              f"先修围栏，或显式使用 --fix-force 越过本守卫。")
        return {'preflight_blocked': 1}
    ext = os.path.join(book_dir, '_extract') if book_dir else os.path.dirname(md_file)
    book_dir = book_dir or os.path.dirname(md_file)
    loader = _make_loader(ext, book_dir)
    mgr = VerifyManager(LAYER_REGISTRY, loader)
    return mgr.fix(md_file, src_pair_md=source_pair_for_md(book_dir, ch, md_file))


def _run_ignore_audit(ext, chapter=None):
    """🔴 B 层（条目编号完整性）校验的强制最后一步，隶属 D/B 结构完整性域。

    作用域严格限定为 **编号 ignore**（B 层 item_numbering_integrity 消费的
    ignore / known_gaps / ignore_keys + 各 ignore_chN.json）。它**不是**对所有
    17 个校验层的全局末步：
      * Q 层公式豁免走独立命名空间 `formula.ignore`，不被本审计覆盖；
      * E 层图豁免走 `ignore_fig`，不被本审计覆盖。

    仅当被验证章节存在「编号 ignore 条目」时本步才生效（即"有 ignore 的 D/B
    校验流程"才需此步）；编号 ignore 为空时静默返回 0（审计对本次校验不适用）。
    返回 SUSPECT 数；>0 时校验流程不应 PASS（交由 agent 复核 / 补 manual_overrides）。
    """
    try:
        from verify.script.audit_ignore import run_audit, _print_report
    except Exception as e:
        # 🔴 ignore 审计是防「用 ignore 掩盖真实缺陷」的最后一道闸；
        # 导入失败时返回 0 等于把闸门关掉后照样判 PASS。
        raise RuntimeError("[IGNORE-AUDIT] audit_ignore 导入失败，拒绝静默跳过: %r" % (e,)) from e
    rep = run_audit(ext, chapter)
    if rep["total"] == 0:
        # 无编号 ignore → 审计不在本次 D/B 校验作用域内，静默跳过（不污染其他层输出）。
        return 0
    print()
    print("[IGNORE-AUDIT] B 层(条目编号) ignore 条目 agent 审计（D/B 域强制最后一步）")
    _print_report(rep)
    return rep["suspect_count"]


def main():
    try:
        _main_impl()
    except ConfigError as e:
        # Mandatory book-config gate (rule H) failed — surface the message and
        # exit non-zero (exit 2) so the agent knows to fix verify_config.json.
        print(e)
        sys.exit(2)


def _main_impl():
    # 🔴 `--manual` 是人工补漏覆盖文件在 verify 侧的运行时入口（两种模式共用）。
    # 旧版只在单章分支取过一次值却从不消费，用户按 help 传参静默无效。
    manual_path = _flag_value('--manual')
    if manual_path and not os.path.exists(_norm_win(manual_path)):
        print("[verify] --manual 指向的文件不存在：%s" % manual_path,
              file=sys.stderr)
        sys.exit(2)
    ignore_path = _flag_value('--ignore')
    ignore_keys = load_ignore(ignore_path)
    ignore_fig_global = load_ignore_fig(_flag_value('--ignore-figure'))
    extra_ignore = list(ignore_keys) + list(ignore_fig_global)

    # Apply --fix flag (auto-correct format-layer fixers: H/G/I/J/K/L/M/N, etc.) before verification
    if '--fix' in sys.argv:
        if not _fix_requested(sys.argv):
            if '--all' not in sys.argv:
                args_fix = _strip_flags(sys.argv[1:], ('--manual', '--ignore', '--ignore-figure'))
                args_fix = [a for a in args_fix if a != '--fix']
                if len(args_fix) >= 4:
                    _fix_disabled_hint(args_fix[3])
        elif '--all' not in sys.argv:
            # `--fix --fix-force` (NO-VALUE flags): strip them separately so
            # _strip_flags does NOT consume the next positional (the chapter
            # number) as a "value" and shift every argument.
            args_fix = _strip_flags(sys.argv[1:], ('--manual', '--ignore', '--ignore-figure'))
            args_fix = [a for a in args_fix if a not in ('--fix', '--fix-force')]
            if len(args_fix) >= 4:
                md_file = args_fix[3]
                ext_fix = args_fix[4] if len(args_fix) > 4 else None
                book_dir_fix = os.path.dirname(ext_fix) if ext_fix else None
                if _preflight_gate(md_file):
                    print(f"[FIX] Auto-correcting layers on {os.path.basename(md_file)}...")
                    from data.book_structure.book_structure import norm_chapter_key
                    res = fix_all_layers(md_file, book_dir=book_dir_fix, force=True,
                                         ch=norm_chapter_key(args_fix[0]))
                    parts = [f"{k}={v}" for k, v in res.items() if v > 0]
                    if parts:
                        print(f"[FIX] Applied: {', '.join(parts)}")
                    else:
                        print(f"[FIX] No changes needed")
                else:
                    print("[FIX] 未执行：PREFLIGHT 门未通过。")

    # 🔒 PREFLIGHT mode: print the read-only fence/tag checklist and exit.
    # Covers both single-chapter (`--preflight ch start end md ext`) and
    # `--all --preflight ext book_dir`.  Never modifies files.
    if '--preflight' in sys.argv:
        if '--all' in sys.argv:
            pos_pf = [a for a in _strip_flags(sys.argv[1:], ('--manual', '--ignore', '--ignore-figure'))
                      if a not in ('--all', '--preflight', '--fix', '--fix-force')]
            if len(pos_pf) < 2:
                print("Usage: verify_chapter.py --all --preflight <extract_dir> <book_dir>")
                sys.exit(2)
            ext_pf, book_pf = _norm_win(pos_pf[0]), _norm_win(pos_pf[1])
            files = []
            for fn in sorted(glob.glob(os.path.join(book_pf, '*.md'))):
                files.append(fn)
            ok = print_preflight(files, label='--all')
        else:
            pos_pf = [a for a in _strip_flags(sys.argv[1:], ('--manual', '--ignore', '--ignore-figure'))
                      if a not in ('--preflight', '--fix', '--fix-force')]
            if len(pos_pf) < 5:
                print("Usage: verify_chapter.py --preflight <ch> <start> <end> <md_file> <extract_dir>")
                sys.exit(2)
            ok = print_preflight([_norm_win(pos_pf[3])], label=chapter_label(pos_pf[0]))
        sys.exit(0 if ok else 1)

    # --all mode: verify all chapters
    if '--all' in sys.argv:
        # NOTE: '--fix' is a no-value flag (handled via `if '--fix' in sys.argv`
        # below), so it must NOT be in this tuple — otherwise _strip_flags would
        # consume the token after it (e.g. '--all') as a "value" and drop it.
        pos_flags = ('--manual', '--ignore', '--ignore-figure', '--only-lang')
        pos = _strip_flags(sys.argv[1:], pos_flags)
        # Strip the no-value '--fix' flag from positional parsing (it is detected
        # separately via `if '--fix' in sys.argv` below). Keeps '--all' and the
        # two positional args intact regardless of --fix ordering.
        pos = [a for a in pos if a != '--fix']
        i = pos.index('--all')
        if i + 2 >= len(pos):
            print("Usage: python verify_chapter.py --all <extract_dir> <book_dir> [--ignore noise.json] [--ignore-figure fig_noise.json] [--only-lang cn|en]")
            sys.exit(2)
        ext = _norm_win(pos[i + 1])
        book_dir = _norm_win(pos[i + 2])
        # 🔴 交付形态硬闸：同一 (章, 语种) 有两份合并稿 = 同一章正文交付两次，
        # 校验视图里内容/`\tag` 双份（Q 层未开的书此前会静默 PASS）。先拦后验。
        dups = duplicate_merged_deliveries(book_dir)
        if dups:
            print("[verify] BLOCKED: 同一章存在多份合并交付物（旧名残档未被回收）：")
            for lang, head, names in dups:
                print("    %s(%s): %s" % (head, lang, names))
            print("  修复：python tools/split_chapters.py \"%s\" --reconcile"
                  "  （把被取代者移入 _extract/_superseded_split_md/<日期>/，**移动不删除**）"
                  % book_dir)
            sys.exit(1)

        # 🔴 灌注 kind 注册表（Chapter/Appendix/Supplement 三分依赖显式 kind）
        try:
            from data.book_structure.book_structure import prime_chapter_kinds
            prime_chapter_kinds(ext)
        except Exception:
            pass

        # Apply --fix --fix-force to all chapters before verification
        # (plain --fix is disabled by default; see _fix_disabled_hint)
        if '--fix' in sys.argv and not _fix_requested(sys.argv):
            print("[FIX] 全层 --fix 已默认禁用（--all 批处理同理）；"
                  "如确需整书自动修复，改用 --fix --fix-force（仍受 PREFLIGHT 门约束）。")
        if _fix_requested(sys.argv):
            loader = _make_loader(ext, book_dir, extra_ignore=extra_ignore,
                                  manual_override=manual_path)
            chapters = loader.chapters
            if chapters:

                def _ch_sort_key2(c):
                    v = c.ch
                    try:
                        return (0, int(str(v)), "")
                    except (TypeError, ValueError):
                        return (1, 0, str(v))

                for info in sorted(chapters.values(), key=_ch_sort_key2):
                    for grp in chapter_md_groups(book_dir, info.ch):
                        for md_file in grp:
                            res = fix_all_layers(md_file, book_dir=book_dir,
                                                 force='--fix-force' in sys.argv,
                                                 ch=info.ch)
                            parts = [f"{k}={v}" for k, v in res.items() if v > 0]
                            if parts:
                                print(f"[FIX] {os.path.basename(md_file)}: {', '.join(parts)}")
            else:
                for grp in _all_md_files(book_dir):
                    for md_file in grp:
                        res = fix_all_layers(md_file, book_dir=book_dir,
                                             force='--fix-force' in sys.argv)
                        parts = [f"{k}={v}" for k, v in res.items() if v > 0]
                        if parts:
                            print(f"[FIX] {os.path.basename(md_file)}: {', '.join(parts)}")

        only_lang = _flag_value('--only-lang')
        ok = verify_all(ext, book_dir, extra_ignore=extra_ignore,
                        only_lang=only_lang, manual_override=manual_path)
        # 🔴 强制最后一步：有 ignore 的校验流程收尾必须跑 agent 审计。
        suspect = _run_ignore_audit(ext)
        if suspect:
            ok = False
        sys.exit(0 if ok else 1)

    # Single-chapter mode — strip flags AND their values from positional args.
    fix_requested = '--fix' in sys.argv
    args = _strip_flags(sys.argv[1:], ('--manual', '--ignore', '--ignore-figure'))
    args = [a for a in args if a != '--fix']
    if len(args) < 5:
        print("Usage: python verify_chapter.py <ch> <start> <end> <md_file> <extract_dir> "
              "[--manual overrides.json] [--ignore noise.json] [--ignore-figure fig_noise.json]")
        print("       python verify_chapter.py --all <extract_dir> <book_dir> [--ignore noise.json] [--ignore-figure fig_noise.json] [--only-lang cn|en] [--manual overrides.json]")
        print("  <extract_dir> is REQUIRED — the book's _extract folder (e.g. D:\\study\\book\\<书名>\\_extract).")
        print("  --manual: 人工补漏 JSON（书级覆盖，经 ConfigLoader.manual_for_chapter 并入 B 层真值；两种模式均生效，只作用于本次进程，不写回 verify_config.json）")
        print("  --ignore: JSON list/dict of confirmed-noise keys (removed before A/B compare)")
        print("  --ignore-figure: JSON list/dict of confirmed-noise figure labels, e.g. [\"6.7.9\"]")
        print("  --fix: 已默认禁用（2026-08-28）。须与 --fix-force 同用才执行全层自动修复")
        print("  --fix-force: 显式启用全层修复（仍受 PREFLIGHT 围栏门约束；不配对文件即使 force 也拒绝运行）")
        print("  --preflight: read-only fence/tag checklist (fences/blocks/tags in-out), no fix")
        print("  ordinal(数组) / language / strict / ignore / manual are")
        print("  configured in <book>/_extract/verify_config.json (see verify/verify.md).")
        print("  ordinal / section_types 必须在 <book>/_extract/verify_config.json")
        print("  显式配置（缺失 ordinal 将直接报错 exit 2；缺失文件仅警告并沿用默认 ordinal=3）。")
        sys.exit(2)

    # `manual_path` 已在 _main_impl 开头取值并校验，此处不再重复解析。

    # 章号归一：数字章 → int，附录字母章（"A"/"B"…）保留原串（裸 int() 会对
    # 附录章 ValueError，单章校验无法定点跑附录）。
    from data.book_structure.book_structure import norm_chapter_key
    ch = norm_chapter_key(args[0]); start = int(args[1]); end = int(args[2])
    md = args[3]
    ext = _norm_win(args[4])
    book_dir_single = os.path.dirname(ext) if ext else None

    if fix_requested:
        if not _fix_requested(sys.argv):
            _fix_disabled_hint(md)
        elif _preflight_gate(md):
            res = fix_all_layers(md, book_dir=book_dir_single, force=True, ch=ch)
            parts = [f"{k}={v}" for k, v in res.items() if v > 0]
            if parts:
                print(f"[FIX] {chapter_label(ch)}: {', '.join(parts)}")
        else:
            print("[FIX] 未执行：PREFLIGHT 门未通过。")
    r = verify_one(ch, start, end, md, ext, book_dir_single,
                   extra_ignore=extra_ignore,
                   src_pair_md=source_pair_for_md(book_dir_single, ch, md),
                   manual_override=manual_path)
    status = print_result(r)
    # 🔴 强制最后一步：有 ignore 的校验流程收尾必须跑 agent 审计。
    suspect = _run_ignore_audit(ext, ch)
    sys.exit(0 if (status == 'PASS' and suspect == 0) else 1)


def _all_md_files(book_dir):
    """Yield (group_of_md_files) for every chapter present, for --fix --all."""
    import glob as _glob
    out = []
    for fn in sorted(_glob.glob(os.path.join(book_dir, '*.md'))):
        out.append([fn])
    return out


if __name__ == '__main__':
    main()
