"""按书修正契约锚点和同页节序，改动前后用独立的完整性报告复查。"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import lib.boot
lib.boot.setup()

from data.book_structure.book_structure import chapter_label
from data.chapter_map.chapter_map import load_chapter_records
from lib.unit_order import check_contract_anchors
from tools.clamp_anchor_pages import clamp_stream
from tools.fix_section_ties import fix

CHECK = ROOT / "verify/script/check_structure_completeness.py"
METRICS = ("residual_anchor_order", "residual_attribution", "residual_section_order")


def _units(folder):
    return {path.relative_to(folder): hashlib.md5(path.read_bytes()).digest()
            for side in ("units", "units-translate", "units-translate-en")
            for path in (folder / side).rglob("*.md")}


def _audit(ext, reports, labels):
    # 每轮只读本轮报告，命令成功退出却漏掉某章也必须拒绝。
    reports.mkdir()
    subprocess.run([sys.executable, "-X", "utf8", str(CHECK), str(ext),
                    f"--report-dir={reports}"], stdin=subprocess.DEVNULL, check=True)
    counts = {}
    for label in labels:
        path = reports / f"{label}_completeness_report.json"
        gate = json.loads(path.read_text(encoding="utf-8-sig"))["gate"]
        if not isinstance(gate["passed"], bool) or not all(isinstance(gate[k], list) for k in METRICS):
            raise ValueError(f"完整性报告无效 {path}")
        counts[label] = tuple(len(gate[k]) for k in METRICS) + (int(not gate["passed"]),)
    return counts


def remediate(ext, book_id="book"):
    ext = Path(ext).resolve()
    folder = ext / "book_structure"
    records = load_chapter_records(ext)
    labels = [chapter_label(r["num"], r["kind"]) for r in records]
    if (not labels or len(set(labels)) != len(labels)
            or any(not re.fullmatch(r"\w+", label) for label in labels)):
        raise ValueError("章节映射为空、重复或章键不合法")
    contracts = [folder / f"{label}.json" for label in labels]
    if any(not p.is_file() or p.is_symlink() for p in contracts):
        raise ValueError("缺少章节契约或契约为符号链接")

    backups = ext / "_bak_anchor_fix"
    backups.mkdir(exist_ok=True)
    prefix = re.sub(r"[^\w.-]", "_", book_id) + time.strftime("_%Y%m%d_%H%M%S_")
    backup = Path(tempfile.mkdtemp(prefix=prefix, dir=backups))
    print(f"契约备份 {backup}", flush=True)
    pending = backup / "pending"
    pending.mkdir()
    changes = []
    for path in contracts:
        original = backup / path.name
        shutil.copy2(path, original)
        if original.read_bytes() != path.read_bytes():
            raise ValueError(f"备份校验失败 {path}")
        tree = json.loads(original.read_text(encoding="utf-8-sig"))
        if tree.get("type") != "chapter" or not isinstance(tree.get("sub_sec"), list):
            raise ValueError(f"契约结构无效 {path}")
        clamped = clamp_stream(tree)
        moved = fix(tree)
        if check_contract_anchors(tree):
            raise ValueError(f"修正后锚点仍然逆序，未写入 {path}")
        if clamped or moved:
            (pending / path.name).write_text(json.dumps(tree, ensure_ascii=False, indent=2),
                                            encoding="utf8")
            changes.append(path)

    units = _units(folder)
    before = _audit(ext, backup / "before", labels)
    destination = ext / "completeness_reports"
    rollback = backup / "rollback"
    rollback.mkdir()
    applied = []

    def publish(source, target):
        # 在替换前先准备原件。即使复制下一份文件时空间不足也能直接复位。
        if target.exists():
            shutil.copy2(target, rollback / target.name)
        os.replace(source, target)
        applied.append(target)

    try:
        for path in changes:
            if path.read_bytes() != (backup / path.name).read_bytes():
                raise ValueError(f"备份后契约已变更 {path}")
            publish(pending / path.name, path)
        after = _audit(ext, backup / "after", labels)
        for label in labels:
            if any(new > old for old, new in zip(before[label], after[label])):
                raise ValueError(f"{label} 锚点、归属、节序或完整性恶化 {before[label]} → {after[label]}")
        if _units(folder) != units:
            raise ValueError("源或译文单元正文发生变化，请核对修改来源")
        destination.mkdir(exist_ok=True)
        for label in labels:
            name = f"{label}_completeness_report.json"
            shutil.copy2(backup / "after" / name, pending / name)
            publish(pending / name, destination / name)
    except BaseException as error:
        failures = []
        for path in reversed(applied):
            old = rollback / path.name
            try:
                if old.exists():
                    os.replace(old, path)
                else:
                    os.replace(path, pending / path.name)
            except OSError as exc:
                failures.append(str(exc))
        if failures:
            raise RuntimeError(f"回滚未完成，备份见 {backup}，{failures}") from error
        print(f"核验或写入失败，已回滚 {len(applied)} 份文件，备份见 {backup}", file=sys.stderr)
        raise

    print(f"KEEP 已复核 {len(labels)} 章，修正 {len(changes)} 章，"
          f"仍有 {sum(row[-1] for row in after.values())} 章未通过完整性检查")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("extract_dir", type=Path)
    parser.add_argument("book_id", nargs="?", default="book")
    args = parser.parse_args()
    try:
        remediate(args.extract_dir, args.book_id)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f"返修失败，{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
