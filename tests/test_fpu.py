# SPDX-License-Identifier: MIT
"""Rung 3 unit tests: CP1 (the FPU) and its integer soft-float.

Sources, by tier: UM chapters 7, 8 and 17 (tier 2, DOC): the formats, FCR31, Table 7-2's
flush values, Table 8-1's defaults, Table 8-2's internal results, 8.2.7's unimplemented
operation list, each instruction's page. Where the manual says less: n64brew COP1 (tier
3, facts only, OBSERVED by its authors) and nemu64-test ``src/tests/cop1`` (lemmy-64, MIT,
pin 9a8b9f7; Copyright (c) 2021 lemmy-64: its author's expectations from hardware runs,
tier 3, not run here: era3-28 runs it). The rows quoted from nemu64-test are restated as
bit patterns here, not copied code.

Host floats appear only as **the test's oracle** (Python's IEEE doubles, ``struct`` for
singles, ``fractions`` for exact values); the core's semantics use none.
"""

from __future__ import annotations

import math
import random
import struct
from fractions import Fraction

import pytest
from conftest import make
from vr4300_python import _softfloat as sf

M64, M32 = 0xFFFFFFFFFFFFFFFF, 0xFFFFFFFF
S, D = sf.FMT_S, sf.FMT_D
RN, RZ, RP, RM = 0, 1, 2, 3
E, V, Z, O, U, I = (1 << b for b in (17, 16, 15, 14, 13, 12))  # noqa: E741
FS = 1 << 24
STATUS, CAUSE = 12, 13
FULL = 0x34000000  # CU1, CU0, FR (IPL3's Status at a cartridge's entry: MAME's handover)
HALF = 0x30000000  # CU1, CU0, FR clear


def f2b(x):
    return struct.unpack("<I", struct.pack("<f", x))[0]


def d2b(x):
    return struct.unpack("<Q", struct.pack("<d", x))[0]


def b2f(b):
    return struct.unpack("<f", struct.pack("<I", b))[0]


def b2d(b):
    return struct.unpack("<d", struct.pack("<Q", b))[0]


MIN_S, MAX_S = 0x00800000, 0x7F7FFFFF  # smallest normal, largest finite single
MIN_D, MAX_D = 0x0010000000000000, 0x7FEFFFFFFFFFFFFF
INF_S, INF_D = 0x7F800000, 0x7FF0000000000000
#: On the VR4300 the fraction's MSB set is a *signalling* NaN (UM 7.3, p.218).
SNAN_S, QNAN_IN_S = 0x7FC00000, 0x7F800001
SNAN_D, QNAN_IN_D = 0x7FF8000000000000, 0x7FF0000000000001
DENORM_S, DENORM_D = 0x00000001, 0x0000000000000001
NAN_S, NAN_D = 0x7FBFFFFF, 0x7FF7FFFFFFFFFFFF  # the FPU's own qNaN (n64brew)


# -- the soft-float against an oracle --------------------------------------------------


def _value(bits, fmt):
    """The exact value of a finite pattern."""
    return Fraction(b2d(bits)) if fmt == D else Fraction(b2f(bits))


def _neighbours(bits, fmt):
    """The two finite patterns around ``bits`` (toward -inf, toward +inf)."""
    x = b2d(bits) if fmt == D else b2f(bits)
    if fmt == D:
        return d2b(math.nextafter(x, -math.inf)), d2b(math.nextafter(x, math.inf))
    down = f2b(x) - 1 if x > 0 else f2b(x) + 1 if x < 0 else 0x80000001
    up = f2b(x) + 1 if x > 0 else f2b(x) - 1 if x < 0 else 0x00000001
    return down, up


def _random_normal(rnd, fmt, spread):
    exp = rnd.randint(-spread, spread)
    if fmt == D:
        return d2b(rnd.choice((-1, 1)) * rnd.uniform(1, 2) * 2.0**exp)
    return f2b(rnd.choice((-1, 1)) * rnd.uniform(1, 2) * 2.0**exp)


OPS = {
    "add": (sf.add, lambda a, b: a + b),
    "sub": (sf.sub, lambda a, b: a - b),
    "mul": (sf.mul, lambda a, b: a * b),
    "div": (sf.div, lambda a, b: a / b),
}


@pytest.mark.parametrize("fmt", [S, D])
@pytest.mark.parametrize("name", sorted(OPS))
def test_arithmetic_rounds_the_exact_value_once_in_every_mode(name, fmt):
    """UM Table 7-3: the result is the exact value rounded in FCR31.RM's mode; I exactly
    when the result differs from the exact value (UM 8.2.2). Oracle: exact rationals."""
    function, exact = OPS[name]
    rnd = random.Random(f"{name}{fmt}")
    for _ in range(300):
        a = _random_normal(rnd, fmt, 30)
        b = _random_normal(rnd, fmt, 30)
        truth = exact(_value(a, fmt), _value(b, fmt))
        for mode in (RN, RZ, RP, RM):
            result, cause = function(a, b, fmt, mode)
            if truth == 0:
                assert result & ~(1 << (63 if fmt else 31)) == 0
                continue
            got = _value(result, fmt)
            down, up = _neighbours(result, fmt)
            lo, hi = _value(down, fmt), _value(up, fmt)
            assert (cause & I != 0) == (got != truth), (hex(a), hex(b), mode)
            if mode == RN:
                assert abs(got - truth) <= abs(lo - truth) and abs(got - truth) <= abs(hi - truth)
            elif mode == RP:
                assert got >= truth > lo
            elif mode == RM:
                assert got <= truth < hi
            else:
                assert abs(got) <= abs(truth) and (
                    truth > 0 and hi > truth or truth < 0 and lo < truth
                )


@pytest.mark.parametrize("fmt", [S, D])
def test_round_to_nearest_matches_the_host_ieee_arithmetic(fmt):
    """Round to nearest, ties to even (UM Table 7-3), the host's default: +, -, x, / and
    sqrt agree bit for bit on normal operands with normal results."""
    rnd = random.Random(fmt)
    to_bits, from_bits = (d2b, b2d) if fmt == D else (f2b, b2f)
    for _ in range(2000):
        a, b = _random_normal(rnd, fmt, 60), _random_normal(rnd, fmt, 60)
        x, y = from_bits(a), from_bits(b)
        for name, (function, exact) in OPS.items():
            # a double result rounded to single is correctly rounded for these ops
            assert function(a, b, fmt, RN)[0] == to_bits(exact(x, y)), (name, x, y)
        assert sf.sqrt(a & ~(1 << (63 if fmt else 31)), fmt, RN)[0] == to_bits(math.sqrt(abs(x)))


def test_nemu64_division_rows_in_each_rounding_mode():
    # nemu64-test DIV.S: 1/10 and -1/10 in the four modes (0.1f32, 0.099999994f32)
    one, ten = f2b(1.0), f2b(10.0)
    assert sf.div(one, ten, S, RN) == (f2b(0.1), I)
    assert sf.div(one, ten, S, RZ) == (f2b(0.099999994), I)
    assert sf.div(one, ten, S, RM) == (f2b(0.099999994), I)
    assert sf.div(one, ten, S, RP) == (f2b(0.1), I)
    minus = f2b(-1.0)
    assert sf.div(minus, ten, S, RM) == (f2b(-0.1), I)
    assert sf.div(minus, ten, S, RP) == (f2b(-0.099999994), I)


# -- special operands (UM 8.2.3, 8.2.7, Table 8-2) ------------------------------------


@pytest.mark.parametrize(
    ("a", "b", "fmt"),
    [
        (QNAN_IN_S, f2b(2.0), S),
        (f2b(2.0), QNAN_IN_S, S),
        (DENORM_S, f2b(2.0), S),
        (f2b(2.0), DENORM_S, S),
        (QNAN_IN_S, SNAN_S, S),  # nemu64-test: "Mixing both types of NAN cause unimplemented"
        (SNAN_S, DENORM_S, S),  # "Mixing NAN with subnormal cause unimplemented"
        (QNAN_IN_D, d2b(2.0), D),
        (DENORM_D, d2b(2.0), D),
    ],
)
def test_a_quiet_nan_or_denormal_source_is_unimplemented(a, b, fmt):
    # UM Table 8-2 "Denormalized source", "Q-NaN": E with the exception enabled or not
    for function in (sf.add, sf.sub, sf.mul, sf.div):
        assert function(a, b, fmt, 0)[1] == E
    assert sf.sqrt(a, fmt, 0)[1] == E or sf.sqrt(b, fmt, 0)[1] == E


def test_a_signalling_nan_source_is_invalid_and_gives_the_fpus_qnan():
    # UM 8.2.3, Table 8-1; the pattern: n64brew COP1 > Special Cases
    assert sf.add(SNAN_S, f2b(2.0), S, 0) == (NAN_S, V)
    assert sf.div(f2b(2.0), SNAN_S, S, 0) == (NAN_S, V)
    assert sf.mul(SNAN_D, d2b(2.0), D, 0) == (NAN_D, V)
    assert sf.sqrt(SNAN_D, D, 0) == (NAN_D, V)
    assert sf.absolute(SNAN_S, S) == (NAN_S, V)  # ABS and NEG are arithmetic (UM 8.2.3)
    assert sf.negate(SNAN_D, D) == (NAN_D, V)
    assert sf.absolute(QNAN_IN_S, S)[1] == E and sf.negate(DENORM_D, D)[1] == E


def test_invalid_operations():
    # UM 8.2.3: inf - inf, 0 x inf, 0/0, inf/inf, sqrt of a negative number
    inf, minf = INF_S, INF_S | 0x80000000
    assert sf.add(inf, minf, S, 0) == (NAN_S, V)
    assert sf.sub(inf, inf, S, 0) == (NAN_S, V)
    assert sf.mul(0, inf, S, 0) == (NAN_S, V)
    assert sf.div(0, 0x80000000, S, 0) == (NAN_S, V)
    assert sf.div(inf, minf, S, 0) == (NAN_S, V)
    assert sf.sqrt(f2b(-2.0), S, 0) == (NAN_S, V)
    assert sf.sqrt(minf, S, 0) == (NAN_S, V)
    assert sf.sqrt(0x80000000, S, 0) == (0x80000000, 0)  # sqrt(-0) = -0


def test_division_by_zero_and_infinities():
    # UM 8.2.4: a finite non-zero dividend over zero: Z and a properly signed infinity
    assert sf.div(f2b(2.0), 0x80000000, S, 0) == (INF_S | 0x80000000, Z)
    assert sf.div(d2b(-2.0), 0, D, 0) == (INF_D | 1 << 63, Z)
    assert sf.div(f2b(2.0), INF_S, S, 0) == (0, 0)
    assert sf.mul(INF_S, f2b(-3.0), S, 0) == (INF_S | 0x80000000, 0)
    assert sf.add(INF_D, d2b(-1e300), D, 0) == (INF_D, 0)


def test_zero_results_and_signs():
    # IEEE 754 6.3: x - x is +0, or -0 rounding toward minus infinity
    one = f2b(1.0)
    assert sf.sub(one, one, S, RN) == (0, 0)
    assert sf.sub(one, one, S, RM) == (0x80000000, 0)
    assert sf.add(0x80000000, 0x80000000, S, RN) == (0x80000000, 0)
    assert sf.add(0x80000000, 0, S, RN) == (0, 0)
    assert sf.mul(0x80000000, one, S, RN) == (0x80000000, 0)


@pytest.mark.parametrize(
    ("mode", "positive", "negative"),
    [
        (RN, INF_S, INF_S | 0x80000000),
        (RZ, MAX_S, MAX_S | 0x80000000),
        (RP, INF_S, MAX_S | 0x80000000),
        (RM, MAX_S, INF_S | 0x80000000),
    ],
)
def test_overflow_gives_table_8_1_default_with_o_and_i(mode, positive, negative):
    # UM Table 8-1 (per mode); Table 8-2 note *1: O and I always together
    two = f2b(2.0)
    assert sf.mul(MAX_S, two, S, mode) == (positive, O | I)
    assert sf.mul(MAX_S | 0x80000000, two, S, mode) == (negative, O | I)


def test_underflow_without_fs_is_unimplemented():
    # UM 8.2.6/8.2.7; nemu64-test DIV.S "f32::MIN_POSITIVE / 2 will cause unimplemented"
    for mode in (RN, RZ, RP, RM):
        assert sf.div(MIN_S, f2b(2.0), S, mode)[1] == E
    assert sf.mul(MIN_D, d2b(0.75), D, 0)[1] == E  # an exact denormal result too


@pytest.mark.parametrize(
    ("mode", "positive", "negative"),
    [
        (RN, 0, 0x80000000),
        (RZ, 0, 0x80000000),
        (RP, MIN_S, 0x80000000),
        (RM, 0, MIN_S | 0x80000000),
    ],
)
def test_underflow_with_fs_flushes_to_table_7_2(mode, positive, negative):
    # UM Table 7-2 (p.213), 8.2.6; nemu64-test DIV.S flush-denorm rows
    two = f2b(2.0)
    assert sf.div(MIN_S, two, S, FS | mode) == (positive, U | I)
    assert sf.div(MIN_S | 0x80000000, two, S, FS | mode) == (negative, U | I)


def test_underflow_with_fs_but_u_or_i_enabled_is_unimplemented():
    # UM 8.2.6: "If the underflow exception or inexact operation exception is enabled ...
    # the unimplemented operation exception (E) occurs"
    two = f2b(2.0)
    assert sf.div(MIN_S, two, S, FS | 1 << 8)[1] == E
    assert sf.div(MIN_S, two, S, FS | 1 << 7)[1] == E
    assert sf.div(MIN_S, two, S, FS | 1 << 11)[1] == U | I  # V's enable does not matter


def test_a_result_rounded_up_to_the_smallest_normal_is_not_an_underflow():
    # UM 8.2.6: MIPS detects underflow after rounding
    # (1 - 2^-52) x (1 + 2^-52) x 2^-1022 = (1 - 2^-104) x 2^-1022: below 2^Emin, rounded
    # to nearest it is 2^Emin (no underflow); toward zero it stays below (underflow: E)
    a, b = 0x3FEFFFFFFFFFFFFE, MIN_D + 1
    assert sf.mul(a, b, D, RN) == (MIN_D, I)
    assert sf.mul(a, b, D, RZ)[1] == E
    assert sf.mul(a, b, D, FS | RZ) == (0, U | I)


# -- conversions (UM 7.5.2, 8.2.7 "Restrictions") -------------------------------------


def test_float_to_int_rounding_and_ties():
    # nemu64-test CVT.L rows: 4.5 -> 4, 5.5 -> 6, 6.5 -> 6, 7.5 -> 8 (to nearest, even)
    for x, n in ((4.5, 4), (5.5, 6), (6.5, 6), (7.5, 8), (8.5, 8)):
        assert sf.convert_to_int(d2b(x), D, 1, RN) == (n, I)
    assert sf.convert_to_int(d2b(4.4), D, 1, RP) == (5, I)
    assert sf.convert_to_int(d2b(-4.4), D, 1, RM) == ((-5) & M64, I)
    assert sf.convert_to_int(d2b(-4.4), D, 1, RZ) == ((-4) & M64, I)
    assert sf.convert_to_int(f2b(-4.4), S, 0, RP) == ((-4) & M32, I)
    assert sf.convert_to_int(MIN_D, D, 1, RP) == (1, I)
    assert sf.convert_to_int(MIN_D | 1 << 63, D, 1, RM) == (M64, I)
    assert sf.convert_to_int(d2b(16.0), D, 0, RN) == (16, 0)


def test_float_to_int_out_of_range_infinity_nan_denormal_are_unimplemented():
    # UM 8.2.7 "Restrictions"; ranges: nemu64-test CVT.W and CVT.L rows (TEST ROM)
    w = sf.convert_to_int
    assert w(d2b(2147483647.0), D, 0, RN) == (0x7FFFFFFF, 0)
    assert w(d2b(2147483648.0), D, 0, RN)[1] == E
    assert w(d2b(-2147483648.0), D, 0, RN) == (0x80000000, 0)
    assert w(d2b(-2147483649.0), D, 0, RN)[1] == E
    assert w(d2b(2147483647.5), D, 0, RP)[1] == E  # the rounded result decides
    assert w(d2b(9007199254740991.0), D, 1, RN) == (9007199254740991, 0)
    assert w(d2b(9007199254740992.0), D, 1, RN)[1] == E
    assert w(d2b(-9007199254740991.0), D, 1, RN) == ((-9007199254740991) & M64, 0)
    assert w(d2b(-9007199254740992.0), D, 1, RN)[1] == E
    for bad in (INF_D, INF_D | 1 << 63, SNAN_D, QNAN_IN_D, DENORM_D):
        assert w(bad, D, 0, RN)[1] == E and w(bad, D, 1, RZ)[1] == E


def test_int_to_float():
    # UM p.573, p.577; CVT.[S,D].L's range (UM 7.5.2), nemu64-test CVT.D.fmt rows
    assert sf.convert_from_int(9, 1, D, RN) == (d2b(9.0), 0)
    assert sf.convert_from_int((-7) & M32, 0, S, RN) == (f2b(-7.0), 0)
    assert sf.convert_from_int((1 << 55) - 4, 1, D, RN) == (d2b(3.6028797018963964e16), 0)
    assert sf.convert_from_int((1 << 55) - 3, 1, D, RN) == (d2b(3.6028797018963964e16), I)
    assert sf.convert_from_int((1 << 55) - 2, 1, D, RZ) == (d2b(3.6028797018963964e16), I)
    assert sf.convert_from_int((1 << 55) - 2, 1, D, RP) == (d2b(3.602879701896397e16), I)
    assert sf.convert_from_int(1 << 55, 1, D, RN)[1] == E
    assert sf.convert_from_int((-(1 << 55)) & M64, 1, D, RN) == (d2b(-(2.0**55)), 0)
    assert sf.convert_from_int((-(1 << 55) - 1) & M64, 1, D, RN)[1] == E
    assert sf.convert_from_int(0x11223344, 0, S, RN) == (f2b(float(0x11223344)), I)


def test_float_to_float():
    # nemu64-test CVT.S.fmt: infinities convert; f64::MAX overflows; 3.40282348e38 is
    # inexact to nearest but overflows rounding up
    assert sf.convert_float(INF_D, D, S, RN) == (INF_S, 0)
    assert sf.convert_float(d2b(1.7976931348623157e308), D, S, RN) == (INF_S, O | I)
    assert sf.convert_float(d2b(3.40282348e38), D, S, RN) == (MAX_S, I)
    assert sf.convert_float(d2b(3.40282348e38), D, S, RP) == (INF_S, O | I)
    assert sf.convert_float(d2b(4.123456789123456), D, S, RZ) == (f2b(4.1234565), I)
    assert sf.convert_float(MIN_D, D, S, RN)[1] == E
    assert sf.convert_float(MIN_D, D, S, FS | RP) == (MIN_S, U | I)
    assert sf.convert_float(f2b(1.5), S, D, RN) == (d2b(1.5), 0)
    assert sf.convert_float(0x80000000, S, D, RN) == (1 << 63, 0)
    assert sf.convert_float(SNAN_S, S, D, RN) == (NAN_D, V)
    assert sf.convert_float(DENORM_S, S, D, RN)[1] == E


# -- compare (UM p.565-566) -----------------------------------------------------------

NAMES = ["F", "UN", "EQ", "UEQ", "OLT", "ULT", "OLE", "ULE",
         "SF", "NGLE", "SEQ", "NGL", "LT", "NGE", "LE", "NGT"]  # fmt: skip


@pytest.mark.parametrize("cond", range(16))
def test_compare_conditions(cond):
    one, two, nan = f2b(1.0), f2b(2.0), NAN_S
    less = bool(cond & 4)
    equal = bool(cond & 2)
    unordered = bool(cond & 1)
    assert sf.compare(one, two, S, cond) == (less, 0), NAMES[cond]
    assert sf.compare(two, one, S, cond) == (False, 0)
    assert sf.compare(one, one, S, cond) == (equal, 0)
    assert sf.compare(0, 0x80000000, S, cond) == (equal, 0)  # +0 = -0 (UM p.565)
    assert sf.compare(DENORM_S, 0, S, cond) == (False, 0)  # denormals are values (8.2.7)
    signal = V if cond & 8 else 0
    assert sf.compare(nan, one, S, cond) == (unordered, signal)
    assert sf.compare(one, SNAN_S, S, cond) == (unordered, V)  # always (UM 8.2.3)


def test_krom_fpucompare_pictures():
    # krom's FPUCompare pictures (TEST ROM): C.LT.S of -inf and 0x7FBFFFFF and C.EQ.S
    assert sf.compare(INF_S | 0x80000000, f2b(-1.0), S, 12) == (True, 0)
    assert sf.compare(f2b(1.0), NAN_S, S, 12) == (False, V)
    assert sf.compare(f2b(1.0), NAN_S, S, 2) == (False, 0)


def test_settle_replaces_cause_and_accumulates_flags_unless_trapping():
    # UM 7.2.4: the Cause field is the last operation's; Flags are sticky; when the
    # exception is taken only the Cause bits change
    fcr31 = sf.settle(0, I)
    assert fcr31 == I | 1 << 2
    fcr31 = sf.settle(fcr31, Z)
    assert fcr31 == Z | 1 << 5 | 1 << 2  # I's flag kept, I's cause gone
    enabled = 1 << 10  # Z enabled
    assert sf.settle(enabled, Z) == enabled | Z and sf.traps(enabled | Z)
    assert sf.settle(0, E) == E and sf.traps(E)  # E has no enable: always taken


# -- the handlers ----------------------------------------------------------------------


def cop1(fmt, ft, fs, fd, funct):
    return (0x11 << 26) | (fmt << 21) | (ft << 16) | (fs << 11) | (fd << 6) | funct


def move(rs, rt, fs):
    return (0x11 << 26) | (rs << 21) | (rt << 16) | (fs << 11)


def mem(op, ft, base, offset=0):
    return (op << 26) | (base << 21) | (ft << 16) | (offset & 0xFFFF)


MFC1, DMFC1, CFC1, MTC1, DMTC1, CTC1 = 0, 1, 2, 4, 5, 6
LWC1, LDC1, SWC1, SDC1 = 0x31, 0x35, 0x39, 0x3D
ADD, SUB, MUL, DIV, SQRT, ABS, MOV, NEG = range(8)
FMT_S, FMT_D, FMT_W, FMT_L = 16, 17, 20, 21


def core_at(words, status=FULL):
    core, bus = make(words)
    core.cp0[STATUS] = status
    return core, bus


def run(core, n):
    for _ in range(n):
        core.step()


def excode(core):
    return (core.cp0[CAUSE] >> 2) & 31


def test_full_mode_moves_keep_the_other_half():
    # nemu64-test full_vs_half_mode FullMode: MTC1 writes the low word, keeps the high
    core, _ = core_at([move(DMTC1, 1, 3), move(MTC1, 2, 3), move(MFC1, 4, 3), move(DMFC1, 5, 3)])
    core.gpr[1], core.gpr[2] = 0xCCCCDDDDEEEEFFFF, 0x12345678FFFFEEEE
    run(core, 4)
    assert core.fpr[3] == 0xCCCCDDDDFFFFEEEE
    assert core.gpr[4] == 0xFFFFFFFFFFFFEEEE and core.gpr[5] == 0xCCCCDDDDFFFFEEEE


def test_half_mode_pairs_odd_registers_with_the_even_one_below():
    # UM 7.2.1, Figure 7-1; krom COP1FullMode, nemu64-test HalfMode: an odd number is the
    # high word of the even register; a 64-bit access ignores bit 0
    core, _ = core_at(
        [
            move(MTC1, 1, 0),
            move(MTC1, 2, 1),
            move(DMTC1, 3, 5),
            move(MFC1, 4, 1),
            move(DMFC1, 5, 4),
        ],
        status=HALF,
    )
    core.gpr[1], core.gpr[2], core.gpr[3] = 0x33332222, 0x77776666, 0x4455445566776677
    core.fpr[5] = 0x1234
    run(core, 5)
    assert core.fpr[0] == 0x7777666633332222 and core.fpr[1] == 0
    assert core.fpr[4] == 0x4455445566776677 and core.fpr[5] == 0x1234
    assert core.gpr[4] == 0x77776666 and core.gpr[5] == 0x4455445566776677


def test_half_mode_loads_and_stores():
    words = [mem(LWC1, 1, 6, 0x100), mem(LDC1, 5, 6, 0x108), mem(SWC1, 1, 6, 0x110)]
    core, bus = core_at(words, status=HALF)
    core.gpr[6] = 0xFFFFFFFF80000000
    bus.ram[0x100:0x104] = (0x11111111).to_bytes(4, "big")
    bus.ram[0x108:0x110] = (0x0101010110101010).to_bytes(8, "big")
    core.fpr[0] = 0xDECAFBAD0BADF00D
    run(core, 3)
    assert core.fpr[0] == 0x111111110BADF00D  # krom COP1FullMode's second row
    assert core.fpr[4] == 0x0101010110101010 and core.fpr[5] == 0
    assert bus.ram[0x110:0x114] == (0x11111111).to_bytes(4, "big")


def test_half_mode_arithmetic_ignores_bit_0_of_fs_only():
    # nemu64-test UpperBitsOf32BitOperationHalf: ADD.S $1, $29, $30 reads f28; ADD.S $2,
    # $28, $31 reads f31; results land in fd as numbered with the upper word cleared
    core, _ = core_at([cop1(FMT_S, 30, 29, 1, ADD), cop1(FMT_S, 31, 28, 2, ADD)], status=HALF)
    core.fpr[28] = 0x0123456700000000 | f2b(-10.0)
    core.fpr[29] = 0x0123456700000000 | f2b(10.0)
    core.fpr[30] = 0x0123456700000000 | f2b(16.0)
    core.fpr[31] = 0x0123456700000000 | f2b(-16.0)
    run(core, 2)
    assert core.fpr[1] == f2b(6.0) and core.fpr[2] == f2b(-26.0)


def test_single_results_clear_the_upper_word_and_mov_s_copies_it():
    # nemu64-test UpperBitsOf32BitOperationFull
    core, _ = core_at([cop1(FMT_S, 30, 28, 0, ADD), cop1(FMT_S, 0, 31, 7, MOV)])
    core.fpr[28] = 0x0123456700000000 | f2b(-10.0)
    core.fpr[30] = 0x0123456700000000 | f2b(16.0)
    core.fpr[31] = 0x01234567C1800000
    run(core, 2)
    assert core.fpr[0] == f2b(6.0) and core.fpr[7] == 0x01234567C1800000


def test_an_enabled_exception_leaves_fd_and_the_flags_and_raises_fpe():
    # UM 8.2.2: "The Destination register is not modified"; 7.2.4: only Cause changes
    core, _ = core_at([move(CTC1, 1, 31), cop1(FMT_S, 2, 1, 3, DIV)])
    core.gpr[1] = 1 << 7  # I enabled
    core.fpr[1], core.fpr[2], core.fpr[3] = f2b(1.0), f2b(10.0), 0xABCD
    run(core, 2)
    assert excode(core) == 15 and core.cp0[14] == 0xFFFFFFFF80001004
    assert core.fpr[3] == 0xABCD and core.fcr31 == (1 << 7) | I


def test_flags_are_sticky_and_cause_is_the_last_operations():
    core, _ = core_at([cop1(FMT_S, 2, 1, 3, DIV), cop1(FMT_S, 2, 2, 4, ADD), move(CFC1, 5, 31)])
    core.fpr[1], core.fpr[2] = f2b(1.0), f2b(10.0)
    run(core, 3)
    assert core.fcr31 == 1 << 2  # I's flag from DIV; ADD 10 + 10 is exact
    assert core.gpr[5] == 1 << 2


def test_rounding_mode_comes_from_fcr31():
    core, _ = core_at([move(CTC1, 1, 31), cop1(FMT_S, 2, 1, 3, DIV), cop1(FMT_S, 0, 3, 4, 0x24)])
    core.gpr[1] = RZ
    core.fpr[1], core.fpr[2] = f2b(1.0), f2b(10.0)
    run(core, 3)
    assert core.fpr[3] == f2b(0.099999994)
    assert core.fpr[4] == 0  # CVT.W.S of 0.0999...: 0 toward zero


def test_a_denormal_operand_traps_unimplemented():
    core, _ = core_at([cop1(FMT_D, 2, 1, 3, ADD)])
    core.fpr[1], core.fpr[2], core.fpr[3] = DENORM_D, d2b(1.0), 7
    core.step()
    assert excode(core) == 15 and core.fcr31 == E and core.fpr[3] == 7


def test_mov_of_a_nan_or_denormal_raises_nothing_and_keeps_fcr31():
    # UM 8.2.7 "Caution": no exception for a transfer; UM 7.2.4: MOV leaves the fields
    core, _ = core_at([cop1(FMT_S, 0, 1, 2, MOV)])
    core.fpr[1] = QNAN_IN_S
    core.fcr31 = I
    core.step()
    assert core.fpr[2] == QNAN_IN_S and core.fcr31 == I and core.exc_code == -1


def test_cfc1_fcr0_and_ctc1_masks():
    # FCR0 0x0B00 (n64brew, OBSERVED, decided in advance); FCR31's bits (nemu64-test)
    core, _ = core_at([move(CFC1, 1, 0), move(CTC1, 2, 31), move(CFC1, 3, 31), move(CTC1, 2, 0)])
    core.gpr[2] = 0xFFFFFFFF & ~(0x1F << 7) & ~E  # no enable and no E: no exception
    run(core, 4)
    assert core.gpr[1] == 0x0B00
    assert core.gpr[3] == 0x0181F07F and core.fcr0 == 0x0B00


def test_ctc1_raising_an_enabled_cause_takes_the_exception_at_the_ctc1():
    # UM 7.2.4; nemu64-test FireExceptionViaCTC1 and its E twin: EPC is the CTC1
    for value in ((1 << 9) | O, E):
        core, _ = core_at([0, move(CTC1, 2, 31)])
        core.gpr[2] = value
        run(core, 2)
        assert excode(core) == 15 and core.cp0[14] == 0xFFFFFFFF80001004
        assert core.fcr31 == value


def test_compare_and_branch():
    # C.LT.S then BC1T / BC1F / BC1FL (UM p.561-566)
    words = [cop1(FMT_S, 2, 1, 0, 0x3C), 0, 0x45010004, 0, 0, 0, 0x45020004, 0x00000000]
    core, _ = core_at(words)
    core.fpr[1], core.fpr[2] = f2b(1.0), f2b(2.0)
    run(core, 4)  # C.LT.S, NOP, BC1T +4, delay slot
    assert core.fcr31 & 1 << 23 and core.pc == 0xFFFFFFFF8000101C
    core, _ = core_at([cop1(FMT_S, 1, 2, 0, 0x3C), 0x45020004, 0x24010001])  # BC1FL taken
    core.fpr[1], core.fpr[2] = f2b(1.0), f2b(2.0)
    run(core, 3)
    assert core.gpr[1] == 1 and core.pc == 0xFFFFFFFF80001018
    core, _ = core_at([cop1(FMT_S, 1, 2, 0, 0x3C), 0x45030004, 0x24010001])  # BC1TL not taken
    core.fpr[1], core.fpr[2] = f2b(1.0), f2b(2.0)
    run(core, 2)
    assert core.gpr[1] == 0 and core.pc == 0xFFFFFFFF8000100C


def test_a_trapping_compare_keeps_c():
    core, _ = core_at([cop1(FMT_S, 2, 1, 0, 0x3C)])  # C.LT.S, V enabled, NaN operand
    core.fcr31 = (1 << 11) | (1 << 23)
    core.fpr[1], core.fpr[2] = NAN_S, f2b(1.0)
    core.step()
    assert excode(core) == 15 and core.fcr31 == (1 << 11) | (1 << 23) | V


def test_cu1_clear_raises_coprocessor_unusable_for_every_cp1_form():
    # UM 6.3.5 CU; rung 2's gate: COP1, LWC1/LDC1/SWC1/SDC1
    for word in (cop1(FMT_S, 2, 1, 3, ADD), mem(LWC1, 1, 0), mem(SDC1, 1, 0), 0x45000001):
        core, _ = core_at([word], status=0x14000000)
        core.step()
        assert excode(core) == 11 and (core.cp0[CAUSE] >> 28) & 3 == 1


def test_a_faulting_lwc1_leaves_the_register():
    # UM 6.4.7: an Address Error; the destination keeps its value (as a GPR load's does)
    core, _ = core_at([mem(LWC1, 3, 0, 2), mem(LDC1, 5, 0, 4)], status=HALF)
    core.fpr[2], core.fpr[4] = 0x1122334455667788, 0x99
    core.step()
    assert excode(core) == 4 and core.fpr[2] == 0x1122334455667788
    core.pc = 0xFFFFFFFF80001004
    core.cp0[STATUS] = HALF
    core.step()
    assert core.fpr[4] == 0x99


def test_conversions_through_the_handlers():
    core, _ = core_at(
        [cop1(FMT_W, 0, 1, 2, 0x21), cop1(FMT_D, 0, 2, 3, 0x0C), cop1(FMT_L, 0, 4, 5, 0x20)]
    )
    core.fpr[1] = 0xFFFFFFFF00000000 | ((-7) & M32)  # CVT.D.W reads the low word only
    core.fpr[4] = (1 << 55) - 4
    run(core, 3)
    assert core.fpr[2] == d2b(-7.0)
    assert core.fpr[3] == (-7) & M32  # ROUND.W.D, the upper word cleared
    assert core.fpr[5] == f2b(float((1 << 55) - 4))


def test_nemu64_add_underflow_rows_and_sqrt_inexact_row():
    # nemu64-test ADD.S: 1.5285104e-37 + -1.5391543e-37 with flush-denorm, per mode
    # (-0, -0, -0, -1.1754944e-38), and the operands negated (+0, +0, +1.1754944e-38, +0)
    a, b = f2b(1.5285104e-37), f2b(-1.5391543e-37)
    expected = {RN: 0x80000000, RZ: 0x80000000, RP: 0x80000000, RM: MIN_S | 0x80000000}
    negated = {RN: 0, RZ: 0, RP: MIN_S, RM: 0}
    for mode in (RN, RZ, RP, RM):
        assert sf.add(a, b, S, FS | mode) == (expected[mode], U | I)
        assert sf.add(a ^ 0x80000000, b ^ 0x80000000, S, FS | mode) == (negated[mode], U | I)
        assert sf.add(a, b, S, mode)[1] == E
    # nemu64-test SQRT.S: "inexact can happen even if sqrt*sqrt==original"
    assert sf.sqrt(f2b(1.06731965e-23), S, RN) == (f2b(3.2669859e-12), I)
