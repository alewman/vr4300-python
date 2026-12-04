# SPDX-License-Identifier: MIT
"""The pure helpers of _bits.py: sign extensions and the division without '/' (rung 1)."""

from __future__ import annotations

import random

import pytest

from conftest import ROOT  # noqa: F401  (puts the package on the path)
from vr4300_python._bits import M64, s64, sdivmod64, sext35, udivmod64

EDGES = [0, 1, 2, 3, 7, 0x7FFFFFFF, 0x80000000, 0xFFFFFFFF, 0x100000000,
         0x7FFFFFFFFFFFFFFF, 0x8000000000000000, M64, M64 - 1]  # fmt: skip


def _pairs():
    rng = random.Random(4300)
    pairs = [(n, d) for n in EDGES for d in EDGES if d]
    for _ in range(2000):
        width = rng.choice((8, 32, 64))
        pairs.append((rng.getrandbits(64), rng.getrandbits(width) or 1))
    return pairs


@pytest.mark.parametrize("n,d", _pairs()[:400])
def test_udivmod64_is_divmod(n, d):
    assert udivmod64(n, d) == divmod(n, d)


def test_udivmod64_random():
    for n, d in _pairs():
        assert udivmod64(n, d) == divmod(n, d)


def test_sdivmod64_truncates_toward_zero():
    for n, d in _pairs():
        a, b = s64(n), s64(d)
        q = abs(a) // abs(b) * (1 if (a < 0) == (b < 0) else -1)
        r = a - q * b
        assert sdivmod64(n, d) == (q & M64, r & M64), (hex(n), hex(d))


def test_sdivmod64_overflow_case():
    # -2^63 / -1: the quotient does not fit and wraps to -2^63, the remainder is 0.
    assert sdivmod64(0x8000000000000000, M64) == (0x8000000000000000, 0)


def test_sext35():
    assert sext35(0x00000004_00000000) == 0xFFFFFFFC_00000000
    assert sext35(0x00000008_00000000) == 0
    assert sext35(0x000000EE_FFFFFFFF) == 0xFFFFFFFE_FFFFFFFF
    assert sext35(0xFFFFFFFF_80000000) == 0xFFFFFFFF_80000000
