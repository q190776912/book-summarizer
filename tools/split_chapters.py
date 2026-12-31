import os
import sys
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

r"""将一个过大的章总结文件，按「节」拆分成每节一个独立总结文件。

用户规则（2026-07-28，2026-08-03 修订）：拆分粒度 = 原书小节标题的格式，
按标题首部编号识别，支持两种书中实际格式：
  1) 节标题式（`§N` 章内节标题风格）：标题以 § 前缀 + 单个整数开头
     （如 `## §2. Derived Categories are Triangulated`，节内条目从 1 起号）。
  2) `N.M` 编号式（Vakil 风格）：标题首部编号为 N.M（恰好一个小数点），
     不论其 markdown 级数（## / ### 都算）也不论是否带 § 前缀。
     子节 N.M.P（两个小数点）留在父节文件内，不单独成文件。
  3) dash 节号式（do Carmo 风格）：标题编号为 `§N-M`（§ 必须存在），N 须等于章号。
三种格式可共存于同一文件，按各自匹配到的顺序拆分。
  - 阈值与配对：中文总结或英文总结「只要有一个」字符数超过 60000，就把**两者都**拆分
    （即使另一个未超阈值也要拆，保证同一章的中英文保持一致的分拆状态）。
  - 命名：中文 `第{N}章_{M}_{名称}.md`；英文 `Chapter{N}_{M}_{名称}.md`
    （{M} = 节号——§N 式即 N，N.M 式即 N.M，§N-M 式即 N-M；名称取自标题编号之后的文本，
    剔除 Windows 非法字符与空白。节号与名称之间也有一个下划线）。
  - 章开头的引言/导语（第一个节标题之前的内容）并入第 1 节文件。
  - 幂等：重复运行会跳过已拆分的节文件（第N章_M_... / ChapterN_M_...），不会二次拆分；对已合并源文件则确定性覆盖已生成的节文件。
  - **默认在拆分成功后删除源合并文件**（节文件已 100% 覆盖其内容，无需保留）；
    加 `--keep` 可保留源文件。

用法：
    python split_chapters.py <book_dir> [--threshold 60000] [--dry-run] [--keep]
    python split_chapters.py <book_dir> --reconcile [--dry-run]   # 只回收旧名残档（节号 + 同章重复合并稿）

<book_dir> 下同时扫描 `第*章*.md` 与 `Chapter*.md`，按章号配对；
若某章任一语言超阈值，则中文与英文（若存在）都会按各自标题拆分。
"""
import os
import re
import sys
import time
import argparse
from lib.delivery_names import edition, merged_key, section_number, section_sort
from lib.extraction_state import write_text
from verify.format_verify.script.check_mathjax import display_context

DEFAULT_THRESHOLD = 60000

# 节拆分标题，三种书中实际格式（三选一）：
#   1) `§N` 章内节标题风格：§ 必须存在（避免把节内条目 `### N. 标题` 误判为节），
#      节号后允许一个可选句点（`## §1. 标题`），其后必须是空白或行尾。
#   2) Vakil 风格：`N.M`（恰好一个小数点），§ 前缀可选；
#      lookahead 防止把 N.M.P 的 "N.M" 误判为节。
#   3) do Carmo 风格：`§N-M`（dash 节号），§ 必须存在；首数字须等于章号，
#      lookahead 防止把子节 `§N-M.P` 误判。
SPLIT_RE = re.compile(
    r'^(#{1,6})\s*'
    r'(?:§\s*(\d+)\s*\.?(?=\s|$)'
    r'|§\s*(\d+)-(\d+)(?=\s|$)'
    r'|§?\s*(\d+)\.(\d+)(?=\s|$))'
)
# 4) 无编号具名节（Lee《Smooth Manifolds》等）：顶级节以 `## § 名称` 印出、
#    名称不以数字开头（子节为 `### § …`，不参与拆分）。原书以节名（非序号）
#    交叉引用，故无 `§N` / `N.M` 号可锚；拆分时按出现顺序赋 1..k 序数作节号，
#    仅用于文件名（正文标题原样保留 `## § 名称`，不伪造印刷序号）。
#    字母式节号（Axler `## §2A 外测度`——`§`+数字+字母，SPLIT_RE 三式均不中）：
#    首分支 `\s*\d+[A-Za-z]+\s+` 消费印刷节标、名称组取其后非数字起始文本；
#    序数键 1..k 与英文版手工拆分 `ChapterN_1..k` 的键位逐节对齐（规则3 配对闸
#    要求两语节号集合一致）。`## §5 Numbered`（数字+空白）与 `§2.1`（点分）两分支
#    均不中 → 仍 None，由 SPLIT_RE 编号路径处理（正/负向用例见 test_split_named_sections）。
NAMED_SEC_RE = re.compile(r'^##(?!#)\s+§(?:\s*\d+[A-Za-z]+\s+|\s+)(\D[^\n]*?)\s*$')
H1_RE = re.compile(r'^#\s+')


def _chapter_prefix(num, lang):
    if lang == 'zh':
        return f"第{num}章_"
    tag = "" if lang == "en" else f"Original-{lang}-"
    return f"{tag}Chapter{num}_"


def chapter_num_from_filename(fn):
    """合并章文件的章号与语种。"""
    lang, name = edition(fn)
    m = re.match(r"^(?:第(\d+)章|Chapter(\d+))", name)
    if not m or not merged_key(fn):
        return None, None
    return int(m[1] or m[2]), "zh" if lang == "cn" else lang


def _archive(book_dir, arch, name):
    """同日多轮回收也保留每一版。独占预留目标名，不能替换已有备份。"""
    folder = Path(arch)
    folder.mkdir(parents=True, exist_ok=True)
    src = Path(book_dir) / name
    candidate = folder / name
    i = 0
    while True:
        try:
            candidate.touch(exist_ok=False)
            break
        except FileExistsError:
            i += 1
            candidate = folder / f"{src.stem}.{i}{src.suffix}"
    try:
        os.replace(src, candidate)
    except BaseException:
        candidate.unlink(missing_ok=True)
        raise


def sanitize_name(name, maxlen=60):
    """生成合法、可读的文件名：
    - 去掉 § 前缀；
    - 去掉 $...$ 数学块（文件名里不能带反斜杠/$，正文标题仍保留完整 LaTeX）；
    - 去掉 Windows 非法字符 <>:"/\\|?* 及残留 $；
    - 去掉空白；长度封顶 maxlen（此时已无 LaTeX，截断安全）。
    """
    name = name.replace('§', '')
    name = re.sub(r'\$[^$]*\$', '', name)        # 行内/块级数学
    name = re.sub(r'[<>:"/\\|?*$]', '', name)    # Windows 非法字符 + 残留 $
    name = re.sub(r'\s+', '', name)
    name = name.strip()
    name = name.lstrip('.。;；:：,，')              # §N. 标题编号后残留的句点
    if len(name) > maxlen:
        cut = name[:maxlen]
        # 截断点落在括号英文段名内 → 不把尾 `)` 截丢（Koopman 实测：
        # `第5章_5.3_…(TheKoopman…Eigenfunctions).md` 生成 dangling 尾括号名）
        if cut.count("(") > cut.count(")"):
            shortened = name[:maxlen - 1]
            cut = shortened + ")" if shortened.count("(") > shortened.count(")") \
                else cut.rstrip("(")
        name = cut
    return name


def _plan_split(path, threshold, num, lang, force=False):
    """计算内容及有序文件名，规划阶段不写入。"""
    # 与按节重拼的校验视图一致，保留单独 CR 供公式检查定位。
    with open(path, encoding='utf-8-sig', newline='') as f:
        text = f.read().replace('\r\n', '\n')
    if not force and len(text) <= threshold:
        return len(text), {}

    lines = text.split('\n')
    hidden, opening = display_context(lines)
    if opening is not None:
        raise ValueError(f"{path} 第 {opening + 1} 行展示公式未闭合，拒绝拆分")

    # 定位章标题（H1），每个节文件都带上它，保证各自独立可渲染。
    title_row = next((i for i, line in enumerate(lines) if i not in hidden and H1_RE.match(line)), None)
    title = lines[title_row] if title_row is not None else None

    buckets = {}          # (key, sname) -> 该节正文行（含自身节标题行）
    order = []            # 节首次出现顺序
    intro = []            # 章开头引言（第一个节之前、标题之后的内容）
    current = None
    first_key = None
    named_ctr = 0         # 无编号具名节的序数计数器（1..k）

    for i, l in enumerate(lines):
        key = None
        m = SPLIT_RE.match(l) if i not in hidden else None
        if m:
            sec = m.group(2)                     # `§N` 章内节标题（节内从 1 起号，无需核对章号）
            if sec is not None:
                key = sec
            elif m.group(3) is not None:         # `§N-M` dash 式（do Carmo）
                key = f"{m.group(3)}-{m.group(4)}" if int(m.group(3)) == num else None
            elif m.group(5) and int(m.group(5)) == num:
                key = f"{m.group(5)}.{m.group(6)}"
            else:
                key = None                       # N.M 式但首数字≠章号：属于其它章的标题，跳过
            if key is not None:
                sname = sanitize_name(l[m.end():].strip())
        elif i not in hidden and (nm := NAMED_SEC_RE.match(l)):
            named_ctr += 1
            key = str(named_ctr)
            sname = sanitize_name(nm.group(1))
        if key is not None:
            # verify 按节号排序重拼，倒序或复用节号会移动原文。
            if current and section_sort(key) <= section_sort(current[0]):
                raise ValueError(f"{path} 第 {i + 1} 行节号重复或逆序：{current[0]} → {key}")
            current = (key, sname)
            buckets[current] = [l]
            order.append(current)
            if first_key is None:
                first_key = current
            continue
        if current is None:
            if i == title_row:
                continue             # 标题行稍后逐文件补回，这里跳过
            intro.append(l)
        else:
            buckets[current].append(l)

    new_content = {}
    for k in order:
        key, sname = k
        content = []
        if title is not None:
            content.append(title)
        body = intro + buckets[k] if k == first_key else buckets[k]
        # H1 与首个内容行（通常是 `## §` 节标题）之间必须有一个空行，
        # 否则 verify F 层 heading-blank-above 报警（且按节重拼的合并视图
        # 里标题会被并进上一块渲染）。
        if title is not None and body and body[0].strip() != '':
            content.append('')
        if k == first_key:
            content.extend(intro)
        content.extend(buckets[k])
        out = '\n'.join(content).rstrip('\n') + '\n'
        fname = _chapter_prefix(num, lang) + f"{key}_{sname}.md"
        new_content[fname] = out
    return len(text), new_content


def split_one_file(path, threshold, num, lang, dry_run=False, force=False):
    size, content = _plan_split(path, threshold, num, lang, force)
    if not content:
        return []
    return _write_split(path, num, lang, size, content, dry_run)


def _write_split(path, num, lang, size, new_content, dry_run):
    written = []
    plan = list(new_content)
    if not dry_run:
        for fname, body in new_content.items():
            outpath = os.path.join(os.path.dirname(path), fname)
            write_text(outpath, body)
            written.append(outpath)

    # 🔴 同名节旧残档回收：节文件名含标题截断，标题一改（如节名统一轮）就换名，
    # 旧名文件不会被动到 → 同一节留下两份交付物，章级重拼视图里内容/`\tag` 双份，
    # Q 层判「duplicate \tag number」硬 FAIL（Katok ch1 1.5 实测）。凡本节号下
    # 与本轮所写不同名、且内容与本轮所写逐字相同的残档，移入
    # `<book>/_extract/_superseded_split_md/<日期>/`（**移动不删**，可回滚）；
    # 内容不同者一律保留并打印告警——那意味着正文真的分叉了，须人工裁决。
    prefix = _chapter_prefix(num, lang)
    stems = {prefix + section_number(name) + '_' for name in plan}
    superseded, diverged = [], []
    book_dir = os.path.dirname(path)
    for name in sorted(os.listdir(book_dir)):
        if not name.endswith('.md') or name in plan:
            continue
        stem = next((s for s in stems if name.startswith(s)), None)
        if stem is None:
            continue                        # 不属于本轮任何节号：不动
        newf = next((f for f in plan if f.startswith(stem)), None)
        new = new_content.get(newf or '')
        if new is None:
            diverged.append(name)
            continue
        try:
            with open(os.path.join(book_dir, name), encoding='utf-8') as f:
                old = f.read()
        except OSError:
            continue
        (superseded if old == new else diverged).append(name)

    if superseded or diverged:
        arch = os.path.join(book_dir, '_extract', '_superseded_split_md',
                            time.strftime('%Y%m%d'))
        print(f"  [节号回收] {prefix}{len(superseded)} 个同节旧名残档 / "
              f"{len(diverged)} 个内容分叉（分叉不动）")
        for name in diverged:
            print(f"     ⚠ 保留（内容与本轮所写不一致，须人工裁决）: {name}")
        for name in superseded:
            print(f"     → 移入归档: {name}")
            if not dry_run:
                os.makedirs(arch, exist_ok=True)
                _archive(book_dir, arch, name)

    verb = "将拆分(计划)" if dry_run else "已拆分"
    print(f"  [{verb}] {os.path.basename(path)} ({size} 字符) -> {len(plan)} 个节文件: {', '.join(plan)}")
    return written


def section_file_key(fn):
    """节文件名 -> (lang, 章号, 节号)。"""
    lang, name = edition(fn)
    sec = section_number(name)
    m = re.match(r"^(?:第(\d+)章|Chapter(\d+))", name)
    if not name.endswith(".md") or not sec or not m:
        return None
    return ("zh" if lang == "cn" else lang, int(m[1] or m[2]), sec)


def _delivery_rank(book_dir, name):
    """「当前交付」排序键（配合 `list.sort(..., reverse=True)`）。

    主键 = mtime（最新者为当前交付）；mtime 并列时（文件被复制/还原过，时间戳
    拉平）以字节数更多者为次键——更完整的一份才是真正交付，且裁决确定可回演，
    不受文件名先后这类偶然因素影响。
    """
    st = os.stat(os.path.join(book_dir, name))
    return (st.st_mtime, st.st_size)


def reconcile_section_files(book_dir, dry_run=False):
    """回收「同一节号多份交付物」的残档（标题改名后旧文件名不会被覆盖）。

    每组（同节号 ≥2 份）以「当前交付」= mtime 最新者为保留者，mtime 并列
    （复制/还原过的文件）时取字节更多者，保证裁决确定可回演；其余**逐字相同**者移入
    `<book>/_extract/_superseded_split_md/<日期>/`（移动不删，可回滚）；
    内容分叉者保留并报告——那需要人工判断哪一份才是正文。
    """
    groups = {}
    for fn in sorted(os.listdir(book_dir)):
        if not fn.endswith('.md'):
            continue
        k = section_file_key(fn)
        if k:
            groups.setdefault(k, []).append(fn)
    dup = {k: v for k, v in groups.items() if len(v) > 1}
    if not dup:
        print(f"[reconcile] 无同节号残档（共 {len(groups)} 个节文件）。")
        return 0, 0
    arch = os.path.join(book_dir, '_extract', '_superseded_split_md',
                        time.strftime('%Y%m%d'))
    moved = kept_diverged = 0
    for (lang, num, key), names in sorted(dup.items()):
        names.sort(key=lambda f: _delivery_rank(book_dir, f), reverse=True)
        cur, rest = names[0], names[1:]
        cur_text = open(os.path.join(book_dir, cur), encoding='utf-8').read()
        print(f"  {lang} ch{num} sec{key}: 保留 {cur}")
        for name in rest:
            other = open(os.path.join(book_dir, name), encoding='utf-8').read()
            if other != cur_text:
                kept_diverged += 1
                print(f"     ⚠ 分叉保留（内容与所保留者不同，须人工裁决）: {name}")
                continue
            moved += 1
            print(f"     → 同节旧名残档，移入归档: {name}")
            if not dry_run:
                os.makedirs(arch, exist_ok=True)
                _archive(book_dir, arch, name)
    print(f"[reconcile] 移动 {moved} 个同节残档，保留 {kept_diverged} 个内容分叉。"
          + ("（dry-run 未写入）" if dry_run else f" 归档目录: {arch}"))
    return moved, kept_diverged


TAG_RE = re.compile(r'\\tag\{([^}]*)\}')


def merged_file_head(fn):
    key = merged_key(fn)
    if not key:
        return None
    lang, head = key
    return ("zh" if lang == "cn" else lang, head)


def _read_md(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


def reconcile_merged_files(book_dir, dry_run=False):
    """回收「同一章同语种两份合并稿」的旧名残档（改名后旧文件不会被覆盖）。

    「当前交付」= mtime 最新者；mtime 并列（复制/还原过的文件）时取字节更多者，
    保证裁决确定可重演。其余者**当且仅当其 `\tag` 集合是保留者的子集**（= 同一
    交付的较早版本，不含保留者没有的编号公式）时移入
    `<book>/_extract/_superseded_split_md/<日期>/`（**移动不删**，可回滚）。
    tag 集合不是子集关系者一律保留并报告——那两份正文真的分叉，须人工裁决。
    """
    buckets = {}
    for fn in sorted(os.listdir(book_dir)):
        k = merged_file_head(fn)
        if k:
            buckets.setdefault(k, []).append(fn)
    dup = {k: v for k, v in buckets.items() if len(v) > 1}
    if not dup:
        print(f"[reconcile] 无同章重复合并稿（共 {len(buckets)} 个章-语种桶）。")
        return 0, 0
    arch = os.path.join(book_dir, '_extract', '_superseded_split_md',
                        time.strftime('%Y%m%d'))
    moved = kept = 0
    for (lang, head), names in sorted(dup.items()):
        names.sort(key=lambda f: _delivery_rank(book_dir, f), reverse=True)
        cur, rest = names[0], names[1:]
        cur_tags = set(TAG_RE.findall(_read_md(os.path.join(book_dir, cur))))
        print(f"  {lang} {head}: 保留 {cur}")
        for name in rest:
            other = set(TAG_RE.findall(_read_md(os.path.join(book_dir, name))))
            if not other <= cur_tags:
                kept += 1
                print(f"     ⚠ 分叉保留（含保留者没有的 tag: "
                      f"{sorted(other - cur_tags)[:6]}，须人工裁决）: {name}")
                continue
            moved += 1
            print(f"     → 同章旧名残档（tag 集合为其子集），移入归档: {name}")
            if not dry_run:
                os.makedirs(arch, exist_ok=True)
                _archive(book_dir, arch, name)
    print(f"[reconcile] 合并稿回收：移动 {moved} 份，分叉保留 {kept} 份。"
          + ("（dry-run 未写入）" if dry_run else f" 归档目录: {arch}"))
    return moved, kept


def main():
    ap = argparse.ArgumentParser(description="按节拆分过大的章总结文件")
    ap.add_argument("book_dir", help="书籍目录（含 第*章*.md / Chapter*.md）")
    ap.add_argument("--threshold", type=int, default=DEFAULT_THRESHOLD, help="字符数阈值，默认 60000")
    ap.add_argument("--dry-run", action="store_true", help="只打印计划，不写文件")
    ap.add_argument("--keep", action="store_true", help="拆分后保留源合并文件（默认删除）")
    ap.add_argument("--reconcile", action="store_true",
                    help="只回收旧名残档（同节号多份 / 同章同语种两份合并稿），移入 _extract/_superseded_split_md/ 不删除；有内容分叉则 exit 1，不做拆分")
    args = ap.parse_args()

    book_dir = args.book_dir
    if not os.path.isdir(book_dir):
        print(f"错误：目录不存在 {book_dir}", file=sys.stderr)
        sys.exit(2)

    if args.reconcile:
        m1, k1 = reconcile_section_files(book_dir, dry_run=args.dry_run)
        m2, k2 = reconcile_merged_files(book_dir, dry_run=args.dry_run)
        sys.exit(1 if (k1 + k2) else 0)

    merged, sections = {}, {}
    for fn in os.listdir(book_dir):
        if not fn.endswith('.md'):
            continue
        num, lang = chapter_num_from_filename(fn)
        if num is not None:
            merged.setdefault(num, []).append((lang, os.path.join(book_dir, fn)))
            continue
        match = section_file_key(fn)
        if match:
            lang, num, key = match
            sections.setdefault(num, {}).setdefault(lang, []).append(key)

    jobs = []
    for num, editions in sorted(merged.items()):
        over = any(len(Path(f).read_text(encoding="utf-8")) > args.threshold for _, f in editions)
        if not over and num not in sections:
            continue
        if len({lang for lang, _ in editions}) != len(editions):
            raise SystemExit(f"第 {num} 章同一语言存在多个合并稿，请先 --reconcile")
        layouts = {lang: tuple(sorted(keys, key=section_sort))
                   for lang, keys in sections.get(num, {}).items()}
        for lang, filename in editions:
            try:
                size, content = _plan_split(filename, args.threshold, num, lang, force=True)
            except ValueError as exc:
                raise SystemExit(str(exc)) from exc
            if not content:
                raise SystemExit(f"无法识别节标题，无法拆分 {filename}，原文件已保留。")
            if len({os.path.normcase(n) for n in content}) != len(content):
                raise SystemExit(f"{filename} 节文件名冲突，原文件已保留。")
            planned = tuple(map(section_number, content))
            if set(layouts.get(lang, ())) - set(planned):
                raise SystemExit(f"{filename} 存在本轮未覆盖的旧节号，请先核对节文件。")
            layouts[lang] = planned
            jobs.append((filename, num, lang, size, content))
        if len(set(layouts.values())) > 1:
            raise SystemExit(f"第 {num} 章各语言节号不一致，未写入：{layouts}")

    for job in jobs:
        _write_split(*job, dry_run=args.dry_run)
    if not args.dry_run and not args.keep:
        for filename, *_ in jobs:
            os.remove(filename)
            print(f"  [已删除源文件] {os.path.basename(filename)}")

    if not jobs:
        print("没有超过阈值的章节，无需拆分。")
    elif args.dry_run:
        print("\n(dry-run 完成，未写入任何文件)")
    else:
        print("\n完成。已拆分的源合并文件默认已删除（--keep 可保留）。")


if __name__ == '__main__':
    main()
