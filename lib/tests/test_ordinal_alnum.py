"""Tests for OrdinalAlnum (type 19, digit+letter chapter-position style).

体例（Hatcher《Algebraic Topology》Additional Topics）：条目 ``Proposition 1A.1``
（章号+大写字母紧贴作首分量 + ``.`` + 条目号）。本测试锁三件事：
  1) 抽键正确（``命题1A.1``）；
  2) **与既有全部风格互斥**——任何输入至多被一个风格 judge 命中；
  3) 旧的 ``_TAIL_GUARD`` 不再让 type 1 把 ``Proposition 1A.1`` 截成 ``命题1``。
"""
import lib.boot as _boot
_boot.setup()

import pytest

from lib.ordinal_styles import OrdinalAlnum, OrdinalStyle
from verify_config import ORDINAL_CODES, ORDINAL_DEPTH, ORDINAL_ALNUM


def _all_styles():
    return [OrdinalStyle._REGISTRY[c]() for c in sorted(OrdinalStyle._REGISTRY) if c != 0]


def test_registration_and_depth():
    assert ORDINAL_ALNUM == 19
    assert ORDINAL_ALNUM in ORDINAL_CODES
    assert ORDINAL_DEPTH[ORDINAL_ALNUM] == 2
    a = OrdinalStyle.get(19)
    assert isinstance(a, OrdinalAlnum)
    assert a.code == 19 and a.depth == 2 and a.name == 'alnum'


def test_extract():
    a = OrdinalAlnum()
    assert a.extract('**Proposition 1A.1**') == '命题1A.1'
    assert a.extract('**Lemma 1B.3**') == '引理1B.3'
    assert a.extract('**Theorem 2B.3**') == '定理2B.3'
    assert a.extract('**Example 3H.6**') == '例3H.6'
    assert a.extract('**命题4A.2**') == '命题4A.2'
    # page (bare, no bold) form for classification
    assert a.judge('Proposition 1A.1. There is a right action', page=True) is True
    assert a.extract('Proposition 1A.1') is None  # entry_re requires **


def test_negative_not_alnum():
    a = OrdinalAlnum()
    # 类别互斥：以下全属别的类型，不得被 alnum 认领
    assert a.extract('**Theorem 1.2**') is None       # type 2
    assert a.extract('**Definition 1.1.1**') is None  # type 3
    assert a.extract('**Theorem 1**') is None          # type 1
    assert a.extract('**Theorem A.1**') is None        # type 13/14
    assert a.extract('**Corollary A**') is None        # type 12
    assert a.extract('**Exercise 2.3.A**') is None     # type 8
    # 小写字母不是章位（`1a.1` 非 alnum）
    assert a.extract('**Proposition 1a.1**') is None
    # 前置更长首段不得被尾巴截获（3.1A.2 的 1A.2）
    assert a.extract('**Proposition 3.1A.2**') is None
    # 无标签裸号不收
    assert a.extract('**1A.1**') is None


@pytest.mark.parametrize('sample,expect_code', [
    ('**Proposition 1A.1**', 19),
    ('**Lemma 1B.3**', 19),
    ('**Theorem 1.2**', 2),
    ('**Definition 1.1.1**', 3),
    ('**Theorem 1**', 1),
    ('**Lemma A.1**', 14),
    ('**Definition A.1.1**', 13),
    ('**Corollary A**', 12),
    ('**Exercise 2.3.A**', 8),
    ('**Example 12.1a**', 2),
])
def test_mutual_exclusion_single_hit(sample, expect_code):
    hits = [s.code for s in _all_styles() if s.judge(sample, page=True)]
    assert hits == [expect_code], (sample, hits)


def test_old_tail_guard_no_longer_steals_alnum():
    # 回归：加守卫前 type 1 把 `Proposition 1A.1` 截成 `命题1`
    s1 = OrdinalStyle.get(1)
    assert not s1.judge('**Proposition 1A.1**', page=True)
    assert s1.extract('**Proposition 1A.1**') is None
    # 但普通单号条目不受影响
    assert s1.extract('**Proposition 1**') == '命题1'
    # 单号 + 字母后缀（`Example 12a` 形态是 type 2；单级小写后缀仍可）
    assert s1.extract('**Theorem 1a**') == '定理1a'


def test_key_to_tuple_and_scope():
    a = OrdinalAlnum()
    assert a._key_to_tuple('命题1A.1') == (1, 1, 1)
    assert a._key_to_tuple('定理2B.3') == (2, 2, 3)
    # 1A.1..1A.3 然后 1B.1 回 1 → 字母节级重置（3）
    keys = ['命题1A.1', '命题1A.2', '命题1A.3', '命题1B.1', '命题1B.2']
    assert a.detect_scope(keys) == 3
