# -*- coding: utf-8 -*-
r"""纯标签头 + 直接裸编号步骤 的半包证明块回归（2026-12-16）。

事故：Weibel 同调代数 CN 侧 41 处 `> **证明**：/概要/梗概` 纯标签头后
紧跟裸 `1. 2. 3.` 步骤（Lee ISM 例8.36 为 `(a)(b)(c)`），证明正文没进
引用块——旧 `check_g_quote_continuity` 只检测「裸空行劈开块」，漏掉这一
形态；且 `item_head_inline_body` 对中文 `> **证明**：` 把结尾 `：`
误判成正文，使纯标签头被当 run-in 完全跳过。两处已修，本测试锁死。
"""
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'verify', 'format_verify', 'script'))

from verify.script.struct_labels import item_head_inline_body  # noqa: E402
from format_verify import check_g_quote_continuity           # noqa: E402


class TestPureLabelHalfWrap(unittest.TestCase):
    def _check(self, text):
        fd, path = tempfile.mkstemp(suffix='.md')
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                f.write(text)
            return check_g_quote_continuity(path)
        finally:
            os.unlink(path)

    def test_cn_colon_is_not_inline_body(self):
        for ln in ('> **证明**：', '> **证明概要**：', '> **证明梗概**：',
                   '> **证明**（Koszul）：'):
            self.assertIsNone(item_head_inline_body(ln), ln)

    def test_en_runin_still_inline_body(self):
        self.assertEqual(item_head_inline_body('> **Proof.** Define psi'), 'Define psi')

    def test_pure_label_then_bare_steps_detected(self):
        text = ('## § S\n\n> **证明**：\n'
                '1. 第一步。\n2. 第二步。\n\n---\n')
        f = self._check(text)
        self.assertTrue(any('BARE proof/example body' in x for x in f), f)

    def test_wrapped_body_not_flagged(self):
        text = ('## § S\n\n> **证明**：\n> 1. 第一步。\n> 2. 第二步。\n\n---\n')
        self.assertEqual(self._check(text), [])

    def test_runin_head_then_next_section_not_flagged(self):
        text = ('## § S\n\n> **Proof.** Done. $\\blacksquare$\n\n'
                '---\n\n**Theorem 2.** Next.\n')
        self.assertEqual(self._check(text), [])


if __name__ == '__main__':
    unittest.main(verbosity=2)
