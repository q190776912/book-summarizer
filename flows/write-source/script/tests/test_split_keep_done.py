# -*- coding: utf-8 -*-
"""Regression: `split_draft_units --force --keep-done` (contract 修正后重建单元).

Why this exists
---------------
A contract fix (e.g. the chapter-boundary band clip) re-renders every unit, and
plain `--force` wiped ~300 already-rewritten DONE units with it. `--keep-done`
preserves a DONE unit verbatim when its **source rendering** hash is unchanged.
The first implementation of that feature silently kept **0** units in every
chapter, because it looked for the substring `" DONE unit "` while the mark is
`book-summarizer DONE unit:` — the same wrong predicate also made the
`--force`-without-`--keep-done`毁稿 guard return 0 and let the wipe through.
Both protections failing *open* is exactly what these tests forbid.

Runs under stdlib unittest:
  python flows/write-source/script/tests/test_split_keep_done.py
"""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

for _c in [Path(__file__).resolve(), *Path(__file__).resolve().parents]:
    if (_c / "SKILL.md").exists():
        _ROOT = str(_c)
        break
else:
    _ROOT = str(Path(__file__).resolve().parents[3])
sys.path.insert(0, str(Path(_ROOT) / "flows" / "write-source" / "script"))

import split_draft_units as sdu  # noqa: E402

DONE_MARK = "<!-- book-summarizer DONE unit: id=0001 type=desc key=D1 name= -->"
DRAFT_MARK = "<!-- book-summarizer DRAFT unit: id=0001 type=desc key=D1 name= -->"


def _unit(lines, utype="desc", key="D1", name="", ntype="description"):
    return {"type": utype, "key": key, "name": name, "lines": list(lines),
            "ntype": ntype, "ntags": [], "nimages": [], "ncontent": 1}


class Base(unittest.TestCase):
    def setUp(self):
        self.ext = tempfile.mkdtemp(prefix="bks_keepdone_")
        self.addCleanup(shutil.rmtree, self.ext)
        os.makedirs(os.path.join(self.ext, "book_structure"))
        with open(os.path.join(self.ext, "_extraction_done.json"), "w") as f:
            json.dump({"ok": True}, f)
        with open(os.path.join(self.ext, "book_structure", "ch1.json"), "w",
                  encoding="utf-8") as f:
            json.dump({"key": "1", "type": "chapter", "name": "One", "sub_sec": []}, f)
        self._emit = sdu._emit_units
        self.addCleanup(setattr, sdu, "_emit_units", self._emit)

    def emit(self, units):
        sdu._emit_units = lambda node, lang: units

    def dir_of(self, ch="1"):
        return os.path.join(self.ext, sdu.OUT_SUB, "ch%s" % ch)

    def read(self, fn):
        with open(os.path.join(self.dir_of(), fn), encoding="utf-8") as f:
            return f.read().replace("\r\n", "\n")

    def first(self):
        return json.load(open(os.path.join(self.dir_of(), "manifest.json"),
                              encoding="utf-8"))["units"][0]["file"]

    def mark_done(self, fn, body):
        first = self.read(fn).splitlines()[0].replace("DRAFT unit:", "DONE unit:")
        with open(os.path.join(self.dir_of(), fn), "w", encoding="utf-8") as f:
            f.write(first + "\n" + body + "\n")

    def review_and_apply(self):
        report = sdu.preview_chapter(self.ext, "1", "en")
        self.assertEqual(report["status"], "review")
        with self.assertRaisesRegex(RuntimeError, "preview"):
            sdu.split_chapter(self.ext, "1", "en", force=True, keep_done=True)
        return sdu.split_chapter(self.ext, "1", "en", force=True, keep_done=True,
                                 accept_changes=report["review_id"])


class TestDoneMarkPredicate(Base):
    def test_real_mark_recognized(self):
        self.assertTrue(sdu._is_done_first_line(DONE_MARK))
        self.assertTrue(sdu._is_done_first_line(DONE_MARK + "\r\n"))

    def test_draft_mark_rejected(self):
        self.assertFalse(sdu._is_done_first_line(DRAFT_MARK))
        self.assertFalse(sdu._is_done_first_line(""))

    def test_space_form_is_not_the_mark(self):
        # locks the bug: a predicate that demands " DONE unit " matches nothing.
        self.assertNotIn(" DONE unit ", DONE_MARK)


class TestKeepDone(Base):
    def legacy_manifest(self, units, excluded=True):
        self.emit(units)
        mp = Path(sdu.split_chapter(self.ext, "1", "en"))
        data = json.loads(mp.read_bytes())
        for u in data["units"]:
            u.pop("ntype")
        if excluded:
            data["units"][0]["merge"] = False
        self.mark_done(data["units"][0]["file"], "旧版已改稿")
        mp.write_text(json.dumps(data), encoding="utf-8")
        return mp

    def test_legacy_unique_source_keeps_done_and_exclusion(self):
        mp = self.legacy_manifest([_unit(["原稿"])])
        self.emit([_unit(["原稿"])])
        sdu.split_chapter(self.ext, "1", "en", force=True, keep_done=True)
        u = json.loads(mp.read_bytes())["units"][0]
        self.assertEqual(u["ntype"], "description")
        self.assertIs(u["merge"], False)
        self.assertEqual(self.read(u["file"]), DONE_MARK + "\n旧版已改稿\n")

    def test_legacy_matching_requires_unique_nonempty_key_name_and_same_source(self):
        for case in ("old_duplicate", "new_duplicate", "empty_key", "name", "source"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as ext:
                with patch.object(self, "ext", ext):
                    path = Path(ext) / "book_structure"
                    path.mkdir()
                    (path / "ch1.json").write_text('{"key":"1","type":"chapter","sub_sec":[]}',
                                                  encoding="utf-8")
                    key = "" if case == "empty_key" else "D1"
                    orig = _unit(["原稿"], key=key)
                    other = _unit(["原稿"], key=key, ntype="other", name="另一项")
                    mp = self.legacy_manifest([orig, other] if case == "old_duplicate" else [orig],
                                              excluded=False)
                    new = _unit(["变更" if case == "source" else "原稿"], key=key,
                                name="改名" if case == "name" else "")
                    self.emit([new, other] if case == "new_duplicate" else [new])
                    self.review_and_apply()
                    for u in json.loads(mp.read_bytes())["units"]:
                        self.assertIn(" DRAFT unit:", self.read(u["file"]))

    def test_legacy_missing_hash_still_blocks_rebuild(self):
        mp = self.legacy_manifest([_unit(["原稿"])])
        data = json.loads(mp.read_bytes())
        data["units"][0].pop("hash")
        mp.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "缺少原稿哈希"):
            sdu.split_chapter(self.ext, "1", "en", force=True, keep_done=True)
        self.assertIn("旧版已改稿", self.read(self.first()))

    def test_invalid_hash_cannot_silently_reset_done(self):
        mp = self.legacy_manifest([_unit(["原稿"])])
        data = json.loads(mp.read_bytes())
        for invalid in (" ", "abcd", "z" * 40, "0" * 40 + "\n"):
            with self.subTest(invalid=invalid):
                data["units"][0]["hash"] = invalid
                mp.write_text(json.dumps(data), encoding="utf-8")
                with self.assertRaisesRegex(RuntimeError, "原稿哈希格式错误"):
                    sdu.split_chapter(self.ext, "1", "en", force=True, keep_done=True)
                self.assertIn("旧版已改稿", self.read(self.first()))

    def test_swapped_done_units_do_not_get_relabelled(self):
        self.emit([_unit(["A"]), _unit(["B"], key="D2")])
        mp = Path(sdu.split_chapter(self.ext, "1", "en"))
        a, b = [mp.parent / u["file"] for u in json.loads(mp.read_bytes())["units"]]
        self.mark_done(a.name, "first revised text")
        self.mark_done(b.name, "second revised text")
        aa, bb = a.read_bytes(), b.read_bytes()
        a.write_bytes(bb)
        b.write_bytes(aa)
        original = mp.read_bytes()
        with self.assertRaisesRegex(RuntimeError, "manifest"):
            sdu.split_chapter(self.ext, "1", "en", force=True, keep_done=True)
        self.assertEqual((a.read_bytes(), b.read_bytes(), mp.read_bytes()), (bb, aa, original))
        self.assertFalse((Path(self.ext) / "_draft_backups").exists())

    def test_untouched_done_body_survives(self):
        self.emit([_unit(["原始正文"])])
        sdu.split_chapter(self.ext, "1", "en", force=True)
        fn = self.first()
        self.mark_done(fn, "agent 改好的稿子 $x$")
        h_old = json.load(open(os.path.join(self.dir_of(), "manifest.json"),
                               encoding="utf-8"))["units"][0]["hash"]
        self.emit([_unit(["原始正文"])])              # 正文源不变
        sdu.split_chapter(self.ext, "1", "en", force=True, keep_done=True)
        txt = self.read(self.first())
        self.assertTrue(txt.startswith(DONE_MARK), txt.splitlines()[0])
        self.assertIn("agent 改好的稿子", txt)
        self.assertNotIn("原始正文", txt)
        self.assertEqual(json.load(open(os.path.join(self.dir_of(), "manifest.json"),
                                        encoding="utf-8"))["units"][0]["hash"], h_old)

    def test_changed_source_falls_back_to_draft(self):
        self.emit([_unit(["原始正文"])])
        sdu.split_chapter(self.ext, "1", "en", force=True)
        fn = self.first()
        self.mark_done(fn, "agent 改好的稿子")
        self.emit([_unit(["契约修正后的新正文"])])
        self.review_and_apply()
        txt = self.read(self.first())
        self.assertIn("DRAFT unit:", txt.splitlines()[0])
        self.assertIn("契约修正后的新正文", txt)
        self.assertNotIn("agent 改好的稿子", txt)

    def test_cross_family_shared_key_all_preserved(self):
        """同一节内 Definition/Theorem 共用编号键 `1.1-1`：两个 DONE 都必须保住。

        🔴 这是旧实现「(type, key) 撞键整桶丢弃」的误伤锁：编号按家族重启时
        ``item`` + ``key`` 相同而 ``ntype`` 不同属**常态**，丢桶 = 成批作废稿子
        （Lehmann ch3 实测 49 个 DONE 只留 29 个，20 个纯误伤）。
        """
        units = [_unit(["定理正文"], utype="item", key="1.1-1", ntype="theorem"),
                 _unit(["定义正文"], utype="item", key="1.1-1", ntype="definition")]
        self.emit(units)
        sdu.split_chapter(self.ext, "1", "en", force=True)
        recs = json.load(open(os.path.join(self.dir_of(), "manifest.json"),
                              encoding="utf-8"))["units"]
        self.mark_done(recs[0]["file"], "定理的稿子")
        self.mark_done(recs[1]["file"], "定义的稿子")
        self.assertEqual(len(sdu._load_done_index(self.dir_of())), 2)
        self.emit([_unit(u["lines"], utype=u["type"], key=u["key"],
                         ntype=u["ntype"]) for u in units])
        sdu.split_chapter(self.ext, "1", "en", force=True, keep_done=True)
        recs = json.load(open(os.path.join(self.dir_of(), "manifest.json"),
                              encoding="utf-8"))["units"]
        self.assertIn("定理的稿子", self.read(recs[0]["file"]))
        self.assertIn("定义的稿子", self.read(recs[1]["file"]))

    def test_same_identity_duplicates_indexed_by_occurrence(self):
        """连 ntype 也相同的重复身份键（同家族同号两节点）按出现序号区分，各自保留。"""
        units = [_unit(["第一段"], utype="item", key="1.1-1", ntype="example"),
                 _unit(["第二段"], utype="item", key="1.1-1", ntype="example")]
        self.emit(units)
        sdu.split_chapter(self.ext, "1", "en", force=True)
        recs = json.load(open(os.path.join(self.dir_of(), "manifest.json"),
                              encoding="utf-8"))["units"]
        self.mark_done(recs[0]["file"], "第一段稿子")
        self.mark_done(recs[1]["file"], "第二段稿子")
        self.emit(units)
        sdu.split_chapter(self.ext, "1", "en", force=True, keep_done=True)
        recs = json.load(open(os.path.join(self.dir_of(), "manifest.json"),
                              encoding="utf-8"))["units"]
        self.assertIn("第一段稿子", self.read(recs[0]["file"]))
        self.assertIn("第二段稿子", self.read(recs[1]["file"]))

    def test_occurrence_drift_never_keeps_wrong_body(self):
        """同身份前面多出一个节点 ⇒ 序号整体漂移：hash 对不上就回 DRAFT，不得搬错稿。"""
        units = [_unit(["甲"], utype="item", key="1.1-1", ntype="example"),
                 _unit(["乙"], utype="item", key="1.1-1", ntype="example")]
        self.emit(units)
        sdu.split_chapter(self.ext, "1", "en", force=True)
        recs = json.load(open(os.path.join(self.dir_of(), "manifest.json"),
                              encoding="utf-8"))["units"]
        self.mark_done(recs[0]["file"], "甲的稿子")
        self.mark_done(recs[1]["file"], "乙的稿子")
        self.emit([_unit(["丙"], utype="item", key="1.1-1", ntype="example")] + units)
        self.review_and_apply()
        recs = json.load(open(os.path.join(self.dir_of(), "manifest.json"),
                              encoding="utf-8"))["units"]
        # 位置 0 是全新的丙（无旧稿）；位置 1/2 的旧稿源已错位 ⇒ 一律保守回 DRAFT
        for r in recs:
            self.assertIn("DRAFT unit:", self.read(r["file"]).splitlines()[0])
        self.assertIn("丙", self.read(recs[0]["file"]))

    def test_draft_units_are_not_indexed(self):
        self.emit([_unit(["A"], key="D1")])
        sdu.split_chapter(self.ext, "1", "en", force=True)
        self.assertEqual(sdu._load_done_index(self.dir_of()), {})


class TestRebuildPreview(Base):
    def setUp(self):
        super().setUp()
        self.folder = Path(self.dir_of())
        self.mp = self.folder / "manifest.json"
        self.src = _unit(["A"])
        self.ex = _unit(["B"], "exercise", "2-4", "Exercise 2.4", "exercise")

    def cli(self, *args):
        stream = io.StringIO()
        with patch.object(sys, "argv", ["split", self.ext, *args]), contextlib.redirect_stdout(stream):
            code = sdu.main()
        return code, stream.getvalue()

    def save(self, manifest):
        self.mp.write_text(json.dumps(manifest), encoding="utf-8")

    def make_old(self, missing=True):
        self.emit([self.src, self.ex])
        sdu.split_chapter(self.ext, "1", "en")
        data = json.loads(self.mp.read_bytes())
        a, b = data["units"]
        b.update(merge=False, legacy_field=42)
        if missing:
            b.pop("hash")
        b.pop("ntype")
        self.mark_done(a["file"], "已润色的说明")
        self.mark_done(b["file"], "已润色的习题")
        self.save(data)
        self.emit([self.src])
        return data

    def tree(self):
        return {p.relative_to(self.ext): p.read_bytes() if p.is_file() else None
                for p in Path(self.ext).rglob("*")}

    def test_preview_keeps_excluded_missing_hash_and_files_verbatim(self):
        data = self.make_old()
        a, b = data["units"]
        unit = self.folder / b["file"]
        original = b"\xef\xbb\xbf" + unit.read_bytes().rstrip() + b"  \r\n\r\n"
        unit.write_bytes(original)
        note = self.folder / "review.txt"
        note.write_bytes(b"old")
        src = self.folder / a["file"]
        src.rename(self.folder / "custom.md")
        a["file"] = "custom.md"
        a["comment"] = "不要丢弃核对记录"
        self.save(data)
        before = self.tree()
        code, response = self.cli("--preview", "--json", "1")
        self.assertEqual(code, 0, response)
        self.assertEqual(json.loads(response)["chapters"][0]["counts"], {"kept": 1, "excluded": 1})
        self.assertEqual(self.tree(), before)
        self.assertEqual(self.cli("--force")[0], 2)
        self.assertEqual(self.tree(), before)
        for _ in range(2):
            self.assertEqual(self.cli("--force", "--keep-done")[0], 0)
            self.assertEqual(unit.read_bytes(), original)
            self.assertEqual(note.read_bytes(), b"old")
            rows = json.loads(self.mp.read_bytes())["units"]
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[1], b)
            self.assertEqual(rows[0]["file"], "custom.md")
            self.assertEqual(rows[0]["comment"], "不要丢弃核对记录")
        backups = list((Path(self.ext) / "_draft_backups").glob("*/units"))
        self.assertEqual(len(backups), 2)
        self.assertTrue(all((d / b["file"]).read_bytes() == original for d in backups))

    def test_same_exercise_in_contract_and_normalized_collision_stay_blocked(self):
        data = self.make_old()
        for key in ("2-4", "2.4", "unrelated"):
            # 第三种情形中新单元占用了保留习题的 id。
            self.emit([self.src, dict(self.ex, key=key)])
            before = self.tree()
            code, response = self.cli("--dry-run", "--json")
            self.assertEqual(code, 2, response)
            r = json.loads(response)["chapters"][0]
            self.assertEqual(r["counts"]["blocked"], 1)
            self.assertNotIn("review_id", r)
            self.assertEqual(self.cli("--force", "--keep-done", "--accept-changes", "fake")[0], 2)
            self.assertEqual(self.tree(), before)
        self.assertNotIn("hash", data["units"][1])

    def test_exclusion_never_bypasses_bad_markers_or_invalid_hashes(self):
        data = self.make_old()
        b = data["units"][1]
        for change in ({"hash": "bad"}, {"merge": 0}, {"merge": True}, {"id": "other"}):
            data["units"][1] = dict(b, **change)
            self.save(data)
            before = self.tree()
            code, response = self.cli("--preview", "--json")
            self.assertEqual(code, 2, response)
            self.assertEqual(json.loads(response)["chapters"][0]["status"], "blocked")
            self.assertEqual(self.tree(), before)

    def test_hidden_exercise_and_invalid_contract_are_not_treated_as_absent(self):
        self.make_old()
        cp = Path(self.ext) / "book_structure" / "ch1.json"
        ch = json.loads(cp.read_bytes())
        hidden = {"type": "problem", "key": "2.4", "consolidated": True}
        section = {"type": "section", "consolidated": True, "sub_sec": [hidden]}
        for child in (hidden, section, None, {"sub_sec": "bad"}):
            ch["sub_sec"] = [child]
            cp.write_text(json.dumps(ch), encoding="utf-8")
            before = self.tree()
            rc, response = self.cli("--preview", "--json")
            self.assertEqual(rc, 2, response)
            self.assertEqual(json.loads(response)["chapters"][0]["status"], "blocked")
            self.assertEqual(self.cli("--force", "--keep-done")[0], 2)
            self.assertEqual(before, self.tree())

    def test_collect_all_missing_active_hashes(self):
        data = self.make_old()
        for u in data["units"]:
            u.update(merge=True, hash="")
        self.save(data)
        code, response = self.cli("--preview", "--json")
        self.assertEqual(code, 2, response)
        self.assertEqual(json.loads(response)["chapters"][0]["counts"]["blocked"], 2)

    def test_diff_distinguishes_removed_unit_from_new_occupant_and_is_read_only(self):
        data = self.make_old(missing=False)
        data["units"][1]["merge"] = True
        self.save(data)
        self.emit([dict(self.src, lines=["改了原稿"]), _unit(["新位置"], key="D2")])
        before = self.tree()
        rc, response = self.cli("--preview", "--diff", "--json")
        self.assertEqual(rc, 0, response)
        r = json.loads(response)["chapters"][0]
        items = {row["action"]: row for row in r["details"]}
        self.assertIn("-已润色的说明", items["reset"]["diff"])
        self.assertIn("+改了原稿", items["reset"]["diff"])
        self.assertIn("-已润色的习题", items["removed"]["diff"])
        self.assertNotIn("+新位置", items["removed"]["diff"])
        self.assertEqual(self.cli("--force", "--keep-done")[0], 2)
        self.assertEqual(self.cli("--diff", "--force")[0], 2)
        self.assertEqual(before, self.tree())

    def test_json_preview_unknown_chapter_fails_without_partial_result(self):
        code, response = self.cli("--preview", "--json", "1", "404")
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(response)["chapters"], [])
        self.assertIn("404", json.loads(response)["error"])
        self.assertFalse(self.folder.exists())

    def test_explicit_reset_preserves_exclusion_and_refuses_stale_review(self):
        data = self.make_old(missing=False)
        self.emit([self.src, dict(self.ex, lines=["updated"])])
        opt = ("--force", "--keep-done")
        def preview():
            code, response = self.cli("--preview", "--json")
            self.assertEqual(code, 0, response)
            r = json.loads(response)["chapters"][0]
            self.assertEqual(r["counts"]["reset"], 1)
            return r["review_id"]
        first = preview()
        self.assertEqual(self.cli(*opt)[0], 2)
        self.mark_done(data["units"][1]["file"], "新改动")
        second = preview()
        self.assertNotEqual(first, second)
        self.assertEqual(self.cli(*opt, "--accept-changes", first)[0], 2)
        self.emit([self.src, dict(self.ex, lines=["updated again"])])
        self.assertEqual(self.cli(*opt, "--accept-changes", second)[0], 2)
        self.assertFalse((Path(self.ext) / "_draft_backups").exists())
        self.assertEqual(self.cli(*opt, "--accept-changes", preview())[0], 0)
        b = json.loads(self.mp.read_bytes())["units"][1]
        self.assertIs(b["merge"], False)
        self.assertIn(" DRAFT unit:", self.read(b["file"]))
        self.assertIn("新改动", next((Path(self.ext) / "_draft_backups").glob(
            "*/units/" + b["file"])).read_text(encoding="utf-8"))

    def test_batch_preflight_never_writes_earlier_chapter_when_later_chapter_blocked(self):
        self.make_old()
        ch2 = Path(self.ext) / "book_structure" / "ch2.json"
        ch2.write_text('{"type":"chapter","key":"2","sub_sec":[]}', encoding="utf-8")
        second = Path(self.dir_of("2"))
        second.mkdir()
        (second / "manifest.json").write_text("{", encoding="utf-8")
        before = self.tree()
        for options in [("1", "2"), ("1", "404"), ("1", "--unknown")]:
            code, _ = self.cli(*options, "--force", "--keep-done")
            self.assertEqual(code, 2)
            self.assertEqual(before, self.tree())

    def test_changed_snapshot_after_planning_is_not_overwritten(self):
        d = self.make_old()
        plan = sdu._prepare(self.ext, "1", "en", True)
        self.mark_done(d["units"][0]["file"], "后来修改")
        before = self.tree()
        with self.assertRaisesRegex(RuntimeError, "旧稿已变"):
            sdu._commit(self.ext, plan)
        self.assertEqual(before, self.tree())

    def test_archive_is_preserved_but_never_reintroduced_as_a_unit(self):
        self.make_old()
        archive = self.folder / "_dropped"
        (archive / "empty").mkdir(parents=True)
        (archive / "old.md").write_bytes(b"unlisted historical note")
        self.assertEqual(self.cli("--force", "--keep-done")[0], 0)
        self.assertEqual((archive / "old.md").read_bytes(), b"unlisted historical note")
        self.assertTrue((archive / "empty").is_dir())
        self.assertNotIn("old.md", self.mp.read_text(encoding="utf-8"))

    def test_link_inside_archive_blocks_even_an_approved_rebuild(self):
        self.make_old()
        archive = self.folder / "_dropped"
        archive.mkdir()
        (archive / "old.md").write_bytes(b"history")
        original = Path.is_symlink
        before = self.tree()
        with patch.object(Path, "is_symlink", lambda p: p.name == "old.md" or original(p)):
            self.assertEqual(self.cli("--force", "--keep-done")[0], 2)
        self.assertEqual(before, self.tree())


class TestForceGuard(Base):
    def test_transient_directory_lock_retries_switch(self):
        self.emit([_unit(["A"])])
        locked = PermissionError("temporary lock")
        locked.winerror = 32
        replace = os.replace
        attempts = []

        def switch(src, dst):
            attempts.append((src, dst))
            if len(attempts) == 1:
                raise locked
            return replace(src, dst)

        with patch.object(sdu.os, "replace", switch), patch.object(sdu.time, "sleep") as sleep:
            sdu.split_chapter(self.ext, "1", "en", force=True)
        sleep.assert_called_once()
        self.assertEqual(attempts, [attempts[0]] * 2)
        self.assertIn("A", self.read(self.first()))

    def test_persistent_switch_failure_restores_done_chapter(self):
        self.emit([_unit(["A"])])
        sdu.split_chapter(self.ext, "1", "en", force=True)
        self.mark_done(self.first(), "保留已有改稿")
        replace = os.replace
        locked = PermissionError("access denied")
        locked.winerror = 5

        def switch(src, dst):
            if Path(src).parent.name.startswith(".draft-"):
                raise locked
            return replace(src, dst)

        with patch.object(sdu.os, "replace", switch), patch.object(sdu.time, "sleep") as sleep:
            with self.assertRaises(PermissionError):
                sdu.split_chapter(self.ext, "1", "en", force=True, keep_done=True)
        self.assertEqual(sleep.call_count, 3)
        self.assertIn("保留已有改稿", self.read(self.first()))

    def test_directory_created_during_retry_is_never_replaced(self):
        src, dst = Path(self.ext) / "staged", Path(self.ext) / "new"
        src.mkdir()
        locked = PermissionError("temporary lock")
        locked.winerror = 32
        with patch.object(sdu.os, "replace", side_effect=locked) as switch, \
                patch.object(sdu.time, "sleep", side_effect=lambda _: dst.mkdir()):
            with self.assertRaises(FileExistsError):
                sdu._replace_unit_dir(src, dst)
        switch.assert_called_once()
        self.assertTrue(dst.is_dir() and src.is_dir())

    def test_unrelated_permission_error_is_not_retried(self):
        with patch.object(sdu.os, "replace", side_effect=PermissionError("denied")), \
                patch.object(sdu.time, "sleep") as sleep:
            with self.assertRaises(PermissionError):
                sdu._replace_unit_dir(self.ext, self.dir_of())
        sleep.assert_not_called()

    def _run(self, argv):
        old = sys.argv
        sys.argv = ["split_draft_units.py"] + argv
        try:
            return sdu.main()
        finally:
            sys.argv = old

    def test_force_with_done_units_blocked(self):
        self.emit([_unit(["A"], key="D1")])
        sdu.split_chapter(self.ext, "1", "en", force=True)
        fn = self.first()
        self.mark_done(fn, "不可作废的稿子")
        self.assertEqual(self._run([self.ext, "--force"]), 2)
        self.assertIn("不可作废的稿子", self.read(fn))       # 未被毁

    def test_force_keep_done_proceeds(self):
        self.emit([_unit(["A"], key="D1")])
        sdu.split_chapter(self.ext, "1", "en", force=True)
        fn = self.first()
        self.mark_done(fn, "不可作废的稿子")
        self.emit([_unit(["A"], key="D1")])
        self.assertEqual(self._run([self.ext, "--force", "--keep-done"]), 0)
        self.assertIn("不可作废的稿子", self.read(self.first()))

    def test_force_without_done_units_allowed(self):
        self.emit([_unit(["A"], key="D1")])
        sdu.split_chapter(self.ext, "1", "en", force=True)
        self.assertEqual(self._run([self.ext, "--force"]), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
