"""verify/script/structure_io.py — 统一消费 extract/structure 产物：分章契约（SSOT）。

从 verify/data_provider/script/data_provider.py 抽出的纯数据读取逻辑；
不再依赖抽取管线代码，仅读取其产物 JSON 文件（分章契约
``ch{N}.json`` / ``appendix{X}.json``，由 ``data/book_structure/book_structure.py``
的 BookStructure 模型聚合加载）。
exercise / problem / chapter / section 节点被排除，返回非练习/问题的编号项列表
（key / label / page / text）。
"""
import os
import sys
import json
import re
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

from data.book_structure.book_structure import BookStructure

from key_parse import keys_in_md, _first_num
from verify_config import (ORDINAL_TWO_LEVEL, ORDINAL_THREE_LEVEL,
                           ORDINAL_HUM, ORDINAL_APP, ORDINAL_APP2,
                           ORDINAL_ALNUM,
                           _canon_label,
                           TYPE_TO_LABEL_CN as TYPE_TO_LABEL)
# TYPE_TO_LABEL 单源自 config/verify_config（类型词表单一来源），此处不再手抄。


# （TYPE_TO_LABEL 已单源导入：type -> 规范中文标签，见 config/verify_config。）


#: 附录字母章号条目键（`ORDINAL_APP` / type 13）：首字母章位 + 节号 + 条目号，
#: 分隔符与正文一致走通配集（点 / 连字符 / 全角变体）。
_APP_ITEM_RE = re.compile(
    r'^([A-Za-z])[.\-－．·–〜](\d+)[.\-－．·–〜](\d+)(?![\d.\-－．·–〜])')

#: 两段式附录条目（附录级编号，无节号）：`Theorem D.1` → 规范键 `定理D.1`
#: ——Lee ISM 附录实测（D.1-D.6 等）。负向断言排除三段前缀（`A.1.1` 先走三段式）。
_APP_ITEM2_RE = re.compile(
    r'^([A-Za-z])[.\-－．·–〜](\d+)(?![.\-－．·–〜]\d)')


def read_structure_items(ext_dir, ch, primary_type=None):
    """读分章契约，定位章节节点，展平为非 exercise/problem 的编号项列表。

    返回 None 表示 JSON 不存在/损坏；返回 list（可能为空）表示已采用 JSON 路径。
    exercise / problem / chapter / section 节点被排除。

    `primary_type`（可选）= `BookConfig.primary_type`。仅当它是
    `ORDINAL_APP`（13，附录字母章号体例）时启用「字母章位」键规范化
    （`A.1.1` → `定义A.1-1`）；其余取值 / 缺省一律走既有逻辑，零回归。
    🔴 该分支**必须**由 `primary_type` 显式开启：`I.2-13` 这类罗马章号键
    （Gelfand–Manin）在字形上与 `A.1-1` 同构，无类型闸门会被误判成附录键。
    """
    bs = BookStructure.load(ext_dir)
    if bs is None:
        return None
    nodes = bs.chapter_items(ch)
    if not nodes:
        return []
    items = []
    for n in nodes:
        # 🔴 问题节点（problem 类型，Lee 2e 章末 Problems）：键 = 正名「问题」+
        # 点式两段号（'1-1' → '问题1.1'）——与 keys_in_md 的 Problem 组分支对
        # md 头 'Problem 1-1' / '问题1-1' 输出的键形**逐字一致**（实测），A 层
        # truly_missing / extra 两侧才能 1:1 相交。
        if n.type == 'problem':
            _pm = re.match(r'^(\d{1,2})[-.](\d{1,3})$', str(n.key or '').strip())
            if _pm:
                items.append({
                    'key': f"问题{_pm.group(1)}.{_pm.group(2)}",
                    'label': '问题',
                    'page': n.page_start,
                    'text': n.name,
                })
            else:
                # 单编号「Problem 1」型正式命名问题（非章末两断号 Problems N-M）：
                # 两段式正则不中时，从裸 key（'1'）或 name 末尾整数（'问题1'/
                # 'Problem 1'）取单号，输出规范键 问题{N}，与 keys_in_md 对 md 头
                # '问题1' / 'Problem 1' 的键形一致。build_structure 从不产出单号
                # problem 节点，故本分支只影响手工补全的契约，零回归。
                _rawk = str(n.key or '').strip()
                _sm = re.match(r'^(?:问题)?\s*(\d{1,3})$', _rawk)
                if not _sm:
                    _sm = re.search(r'(\d{1,3})\s*$', str(n.name or '').strip())
                if _sm:
                    items.append({
                        'key': f"问题{_sm.group(1)}",
                        'label': '问题',
                        'page': n.page_start,
                        'text': n.name,
                    })
            continue
        # Canonicalize the structure key into the SAME key space that
        # `keys_in_md` emits for the .md, so the A-layer truly-missing / extra
        # comparison intersects 1:1.
        #
        # * Three-level books (ORDINAL_THREE_LEVEL, e.g. Kreyszig) store item
        #   keys as '1.1-1' (section-item, dash) and `keys_in_md` emits them
        #   BARE ('1.1-1') — no label.  The legacy code applied
        #   `TYPE_TO_LABEL + \d+(?:\.\d+)*`, which (a) prepended the label and
        #   (b) only captured the dotted section path, dropping the dash item
        #   component.  That produced '定义1.1' AND collapsed every item in a
        #   section into one key, so NOTHING matched the bare md keys and the
        #   whole chapter was falsely reported truly-missing + extra.  For any
        #   key whose numeric path carries a dash ('N.S-N') we now emit the bare
        #   dash form, normalized from any wildcard separator.
        # * Two-level / EN / EN3 books keep the legacy label-prefixed, dotted
        #   behavior ('定义1.1' / 'Remark1.1.1'), which already matches
        #   `keys_in_md`'s output for those ordinals (their keys have no dash).
        raw = (n.key or n.name or '')
        # ORDINAL_APP (type 13) / ORDINAL_APP2 (type 14)：附录字母章位
        # `A.1.1`（三级）→ 规范键 `定义A.1-1`；`B.4`（两段，Lee ISM）→
        # `定理B.2`（与 key_parse.keys_in_md 的对应分支同构）。必须先于下面的
        # 「首个数字串」通用分支，否则 `A.1.1` 会被截成 `1.1` 而丢掉字母章位。
        # 🔴 契约键可能内嵌标签（Lee 契约实测 `例A.4` / `定理B.2` 中文标签形，
        # build_structure 落盘产物）——先试裸号，失败则剥标签前缀重试，输出
        # 统一为「规范中文标签 + 字母号」，与 keys_in_md 的 md 侧键 1:1 对齐。
        if primary_type in (ORDINAL_APP, ORDINAL_APP2):
            _cands = [raw.strip()]
            _pm = re.match(
                r'^[A-Za-z\u4e00-\u9fff]+?([A-Za-z](?:[.\-－．·–〜]\d+)+)'
                r'(?![\d.\-－．·–〜])$', raw.strip())
            if _pm:
                _cands.append(_pm.group(1))
            _done = False
            for _s in _cands:
                _am = _APP_ITEM_RE.match(_s)
                if _am:
                    _canon = (TYPE_TO_LABEL.get(n.type, 'uncat')
                              + f"{_am.group(1).upper()}.{_am.group(2)}-{_am.group(3)}")
                    items.append({
                        'key': _canon,
                        'label': TYPE_TO_LABEL.get(n.type, 'uncat'),
                        'page': n.page_start,
                        'text': n.name,
                    })
                    _done = True
                    break
                _am2 = _APP_ITEM2_RE.match(_s)
                if _am2:
                    _canon2 = (TYPE_TO_LABEL.get(n.type, 'uncat')
                               + f"{_am2.group(1).upper()}.{_am2.group(2)}")
                    items.append({
                        'key': _canon2,
                        'label': TYPE_TO_LABEL.get(n.type, 'uncat'),
                        'page': n.page_start,
                        'text': n.name,
                    })
                    _done = True
                    break
            if _done:
                continue
        # ORDINAL_HUM (Humphreys GTM 9): keys use English labels with § prefix
        # (e.g. "Theorem §4.1", "Lemma §10.2B"). The markdown uses bare labels
        # without numbers (**Theorem**: / **Corollary A**:), so strip the §+number
        # and apply _canon_label to produce keys like "定理" / "推论 A" that
        # keys_in_md's ENTRY_RE_HUM can match.
        if '§' in raw:
            # Extract letter suffix before stripping (e.g. "Lemma §10.2B" -> "B")
            _letter_m = re.search(r'§\s*\d+(?:\.\d+)*([A-Za-z])', raw)
            _letter = _letter_m.group(1) if _letter_m else ''
            # Extract slot-suffix (e.g. "Corollary §10.2-2" -> "-2")
            _slotsuffix_m = re.search(r'§\s*\d+(?:\.\d+)*-([\d]+)', raw)
            _slotsuffix = f"-{_slotsuffix_m.group(1)}" if _slotsuffix_m else ''
            # Extract number suffix for examples (e.g. "Example §22.4-1" -> "1")
            _exnum_m = re.search(r'§\s*\d+(?:\.\d+)*-(\d+)$', raw)
            _exnum = _exnum_m.group(1) if _exnum_m else ''
            # Extract appendix marker (e.g. "Lemma §23.App" -> "App")
            _app_m = re.search(r'§\s*\d+\.(App\w*)', raw)
            _app = _app_m.group(1) if _app_m else ''
            _label = re.sub(r'§\s*\d+(?:\.\d+)*[A-Za-z]?(?:-[\d]+)?(?:\.\w+)?', '', raw).strip()
            _label = re.sub(r'\s+', ' ', _label)
            _canon = _canon_label(_label)
            if _letter:
                _canon = f"{_canon} {_letter.upper()}"
            elif _exnum:
                _canon = f"{_canon}{_exnum}"
            elif _app:
                _canon = f"{_canon} {_app}"
            elif _slotsuffix:
                _canon = f"{_canon}{_slotsuffix}"
            # 🔴 本分支自己收尾：键 = 裸标签（`定理` / `推论 A`），**没有**可用于
            # 下面「首个数字串」分支的 `num_raw`。历史上这里落到函数级共用的
            # `items.append`，后来共用 append 被拆进各数字分支，本分支漏了收尾，
            # 于是一路走到 `if '-' in num_raw:`——首个 § 节点即 UnboundLocalError
            # （实测 Robinson《Lie Algebras》ch1-7 全崩），若上一节点恰好绑过
            # `num_raw` 则更糟：用**陈旧的数字串**造出别人的键，静默污染 B 层真值集。
            items.append({
                'key': _canon,
                'label': TYPE_TO_LABEL.get(n.type, 'uncat'),
                'page': n.page_start,
                'text': n.name,
            })
            continue
        # Ross 体例（ORDINAL_ROSS）：字母位键 "Example 2a" —— 规范键保留字母位
        # （例2a）。通用分支的 `\d+(?:[.\-…]\d+)+` 会把字母截掉（例2），与 md 侧
        # key_parse 的 例2a 永不交集 → 整书例题假性 truly-missing。故先试
        # 「标签 + 数字 + 单字母」形态，命中则直接用 公理/例/命题 规范标签。
        else:
            _ross_m = re.match(r'^[A-Za-z]+\s+(\d{1,2}(?:\.\d{1,3})?)([A-Za-z])$', raw.strip())
            # 🔴 **中文标签型**字母位键（do Carmo 实测 2026-10-05）：契约键内嵌中文
            # 标签且**无空格**（`定理1a` / `定义8a` / `例1a`），上面 EN 分支要求
            # `\s+` 故一律漏判 → 落到通用「首个数字串」分支把字母截掉
            # （`定理1a` → `定理1`），与 md 侧照印面写的 `定理1a` 永不交集 →
            # 每章成排 EXTRA-ENTRY「契约漏登记印面条目」（do Carmo ch4/ch5 六键
            # × 中英；Ross 契约键 `例1a`… 同族、同因）。此处按同构输出
            # 「规范标签 + 数字 + 字母」，与 key_parse 的 md 侧键 1:1 对齐。
            # 🔴 只对**中文标签**开（EN 标签仍要求空格）：`D34a` 这类
            # 「单字母 + 数字 + 字母」的非条目键（Shafarevich《Basic AG 1》ch1）
            # 不得被误吃成条目键。
            if not _ross_m:
                _ross_m = re.match(
                    r'^[\u4e00-\u9fff]+\s*(\d{1,2}(?:\.\d{1,3})?)([A-Za-z])$',
                    raw.strip())
            if _ross_m:
                _canon = TYPE_TO_LABEL.get(n.type, 'uncat') + _ross_m.group(1) + _ross_m.group(2).lower()
                # 同 § 分支：字母位键没有 `num_raw`，必须自己收尾（否则落到下面的
                # `if '-' in num_raw:` → UnboundLocalError / 陈旧键）。
                items.append({
                    'key': _canon,
                    'label': TYPE_TO_LABEL.get(n.type, 'uncat'),
                    'page': n.page_start,
                    'text': n.name,
                })
                continue
            else:
                # ORDINAL_ALNUM（type 19，Hatcher Additional Topics 体例）：
                # 条目键形 `命题1A.1`（章号+紧贴大写字母.条目号）。通用数字分支
                # `\d+(?:[.-]\d+)+` 在 `1B.1` 的字母处断开、只能抓到首段 `1`，
                # 塌成 `例1`，与 md 侧键 `例1B.1` 永不交集 → 整章双重误报
                # （TRULY MISSING + EXTRA-ENTRY）。此处显式按 alnum 形态还原，
                # 与 key_parse 的 md 侧键 1:1 对齐。
                _alnum_m = re.search(
                    r'(\d{1,2})([A-Za-z])[.\-．·－–](\d{1,3})', raw)
                if _alnum_m:
                    _canon = (TYPE_TO_LABEL.get(n.type, 'uncat')
                              + f"{int(_alnum_m.group(1))}"
                              + _alnum_m.group(2).upper()
                              + f".{int(_alnum_m.group(3))}")
                    items.append({
                        'key': _canon,
                        'label': TYPE_TO_LABEL.get(n.type, 'uncat'),
                        'page': n.page_start,
                        'text': n.name,
                    })
                    continue
                m = re.search(r'\d+(?:[.\-．·－–]\d+)+', raw)
                if not m:
                    m = re.search(r'\d+', raw)
                num_raw = m.group(0) if m else ''
                if not num_raw:
                    # 🔴 纯字母序标条目（Shafarevich《Basic AG 1》I ch3 Chevalley
                    # 定理 A–D，manual_overrides 登记后契约键即 `定理 A`）：raw 无任何
                    # 数字，走下面的「首个数字串」分支会得到空号，四条定理塌成同一个
                    # 裸标签 `定理`，与 md 侧键 `定理 A`…`定理 D` 完全不相交 →
                    # TRULY MISSING + EXTRA 双向误报。此处按 ORDINAL_HUM 的 `§` 分支
                    # 同构输出「规范标签 + 空格 + 大写字母」，与
                    # `lib/key_parse.ENTRY_RE_TWO_LETTER_C` 的 md 侧键 1:1 对齐。
                    _let_m = re.search(r'(?<![A-Za-z0-9])([A-Z])(?![A-Za-z0-9])', raw)
                    if _let_m:
                        _canon = f"{TYPE_TO_LABEL.get(n.type, 'uncat')} {_let_m.group(1).upper()}"
                        items.append({
                            'key': _canon,
                            'label': TYPE_TO_LABEL.get(n.type, 'uncat'),
                            'page': n.page_start,
                            'text': n.name,
                        })
                        continue
        if '-' in num_raw:
            # Three-level: emit the BARE dash form ('1.1-1').  keys_in_md also
            # emits this same bare form (via KEY_RE), so the B-layer
            # truly-missing / extra comparison intersects 1:1 on the numeric
            # path.  The md additionally carries labeled heads (**定义1.1.1**);
            # those are reconciled against the bare contract key by the
            # label-tolerant comparison in item_numbering_integrity.run, NOT by
            # emitting a second labeled contract key here (which would surface
            # contract type/label mismatches as false truly-missing).
            _bare = _normalize_threelevel(num_raw)
            _lbl = TYPE_TO_LABEL.get(n.type, 'uncat')
            items.append({'key': _bare, 'label': _lbl,
                          'page': n.page_start, 'text': n.name})
            continue
        _num = re.search(r'\d+(?:\.\d+)*', num_raw)
        _number = _num.group(0) if _num else ''
        _canon = TYPE_TO_LABEL.get(n.type, 'uncat') + _number
        items.append({
            'key': _canon,
            'label': TYPE_TO_LABEL.get(n.type, 'uncat'),
            'page': n.page_start,
            'text': n.name,
        })
    return items


def _normalize_threelevel(s):
    """Normalize a three-level numeric path to bare dash form 'N.S-N',
    regardless of the original separators (dots / dashes / fullwidth)."""
    parts = re.split(r'[.\-－．]', s)
    parts = [p for p in parts if p]
    if len(parts) >= 3:
        return f'{parts[0]}.{parts[1]}-{parts[2]}'
    return s


def md_keys_for_chapter(md_file, cfg, ch):
    """返回某章在 md 中出现过的 (entry_keys, all_keys)，已按章过滤。

    这是 EXTRACT 子流程层与 check_structure_completeness 公共脚本共用的
    「md 键集」取数缝，从 data_provider.ExtractLayer.run 抽出，避免公共
    编排脚本反向依赖 data_provider 子流程内部函数。
    """
    # chapter=ch：带显式异章限定词（of Chap. X / 第X章…）的正文提及不进
    # all_keys，A 层 EXTRA 不再被跨章引用刷屏（详见 key_parse._is_foreign_chapter_ref）。
    entry_keys, all_keys = keys_in_md(md_file, groups=cfg.ordinal, chapter=ch)
    # Chapter-scoping of md keys: only valid when the first number of a key
    # IS the chapter (chapter_first == True).  For chapter_first == False
    # books (e.g. Karlin & Taylor, where `Theorem 3.1` = §3 item 1 and `Example 2`
    # = chapter-2 example 2 — neither carries a chapter digit), the .md file is
    # already chapter-scoped, so applying `_first_num(k) == ch` would wrongly
    # drop every two-level key (first number == section) and every single-level
    # example whose item number ≠ chapter.  Skip the filter in that case.  This
    # mirrors the correct handling in check_structure_completeness.scan_raw_items
    # (the `if chapter_first and first != ch` guard).
    #
    # 🔴 2026-08-26 fix: 单层键（无点分隔符，如 `例1`、`Remark 2`）的首数是
    # 条目号而非章号，chapter_first 过滤会把它们全部误删（例1→首数1≠3→丢弃）。
    # 仅对点分两层键（`定理3.3`、`命题3.7`）应用章过滤；单层键不过滤。
    if (cfg.primary_type in (ORDINAL_TWO_LEVEL, ORDINAL_THREE_LEVEL, ORDINAL_ALNUM)
            and getattr(cfg, "language", None) not in (None, "", "cn", "zh") and cfg.chapter_first):
        entry_keys = {k for k in entry_keys if '.' not in k or _first_num(k) == ch}
        all_keys = {k for k in all_keys if '.' not in k or _first_num(k) == ch}
    return entry_keys, all_keys
