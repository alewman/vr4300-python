# SPDX-License-Identifier: MIT
"""Rung 1 unit tests: the integer handlers against the manual, and against tier-3
observations where the N64's part departs from it (docs/decisions.md, decision 4).

Vectors marked nemu64-test come from nemu64-test (thelemmy/lemmy-64, MIT, pin 9a8b9f7,
``src/tests/arithmetic/{mul,div}.rs``; Copyright (c) 2021 lemmy-64): its author's
expectations from hardware runs, tier 3, not run here (era3-12 builds it). n64brew
vectors are the wiki's (VR4300 page, CC BY-SA 4.0, facts only).
"""

from __future__ import annotations

import pytest

from conftest import make
from vr4300_python.cpu import CP0_LLADDR, CP0_STATUS

M64 = 0xFFFFFFFFFFFFFFFF
NOP = 0
A0, A1, A2, T0, T1, T2, RA = 4, 5, 6, 8, 9, 10, 31


def r(funct, rs=0, rt=0, rd=0, sa=0):
    return (rs << 21) | (rt << 16) | (rd << 11) | (sa << 6) | funct


def i(op, rs, rt, imm):
    return (op << 26) | (rs << 21) | (rt << 16) | (imm & 0xFFFF)


def regimm(rt_code, rs, imm):
    return (1 << 26) | (rs << 21) | (rt_code << 16) | (imm & 0xFFFF)


def run(words, steps=1, **regs):
    core, bus = make(words)
    for name, value in regs.items():
        core.gpr[int(name[1:])] = value & M64
    for _ in range(steps):
        core.step()
    return core, bus


# -- 32-bit sign extension (UM 3.1) ---------------------------------------------------------


@pytest.mark.parametrize(
    "word,a,b,expected",
    [
        (r(0x21, A0, A1, T0), 0x7FFFFFFF, 1, 0xFFFFFFFF80000000),  # ADDU wraps, sign-extends
        (r(0x23, A0, A1, T0), 0, 1, M64),  # SUBU
        (r(0x2D, A0, A1, T0), 0xFFFFFFFF, 1, 0x100000000),  # DADDU: the 64-bit carry
        (r(0x2D, A0, A1, T0), M64, 1, 0),  # DADDU wraps at 64 bits
        (r(0x2F, A0, A1, T0), 0, 1, M64),  # DSUBU
        (r(0x00, 0, A1, T0, 31), 0, 1, 0xFFFFFFFF80000000),  # SLL sign-extends bit 31
        (r(0x02, 0, A1, T0, 0), 0, 0x12345678_80000000, 0xFFFFFFFF80000000),  # SRL 0
        (r(0x02, 0, A1, T0, 4), 0, 0xFFFFFFFF_80000000, 0x08000000),  # SRL zero-fills bit 31
        (r(0x38, 0, A1, T0, 4), 0, 0x0123456789ABCDEF, 0x123456789ABCDEF0),  # DSLL
        (r(0x3F, 0, A1, T0, 0), 0, 0x8000000000000000, 0xFFFFFFFF80000000),  # DSRA32 by 32
        (r(0x2A, A0, A1, T0), M64, 0, 1),  # SLT signed
        (r(0x2B, A0, A1, T0), M64, 0, 0),  # SLTU unsigned
        (r(0x27, A0, A1, T0), 0, 0, M64),  # NOR
    ],
)
def test_register_forms(word, a, b, expected):
    core, _ = run([word], a4=a, a5=b)
    assert core.gpr[T0] == expected


def test_immediates_sign_or_zero_extend():
    core, _ = run([i(0x09, A0, T0, 0xFFFF)], a4=0)  # ADDIU -1
    assert core.gpr[T0] == M64
    core, _ = run([i(0x0D, A0, T0, 0x8000)], a4=0)  # ORI zero-extends
    assert core.gpr[T0] == 0x8000
    core, _ = run([i(0x0F, 0, T0, 0x8000)])  # LUI sign-extends
    assert core.gpr[T0] == 0xFFFFFFFF80000000
    core, _ = run([i(0x0B, A0, T0, 0xFFFF)], a4=5)  # SLTIU: 5 < 0xFFFF...FFFF unsigned
    assert core.gpr[T0] == 1
    core, _ = run([i(0x19, A0, T0, 0xFFFF)], a4=0xFFFFFFFF)  # DADDIU: 64-bit
    assert core.gpr[T0] == 0xFFFFFFFE


def test_add_overflow_raises_and_leaves_rd():
    core, _ = make([r(0x20, A0, A1, T0)])
    core.gpr[A0], core.gpr[A1], core.gpr[T0] = 0x7FFFFFFF, 1, 0x55
    core.step()  # Integer Overflow (UM 6.4.15): taken at the general vector (BEV set)
    assert core.gpr[T0] == 0x55
    assert (core.cp0[13] >> 2) & 31 == 12 and core.cp0[14] == 0xFFFFFFFF80001000
    assert core.pc == 0xFFFFFFFFBFC00380
    core, _ = run([r(0x2C, A0, A1, T0)], a4=0xFFFFFFFF, a5=1)  # DADD: no 64-bit overflow
    assert core.gpr[T0] == 0x100000000


# -- SRA/SRAV: the N64 deviation (n64brew, OBSERVED; the manual p.509 says otherwise, C5) --


def test_sra_takes_bits_from_the_whole_register():
    # n64brew's example: 0x0123456789ABCDEF >> 16 -> 0x00000000456789AB on hardware; the
    # manual's text would give 0xFFFFFFFFFFFF89AB.
    core, _ = run([r(0x03, 0, A1, T0, 16)], a5=0x0123456789ABCDEF)
    assert core.gpr[T0] == 0x00000000456789AB
    core, _ = run([r(0x07, A0, A1, T0)], a4=16, a5=0x0123456789ABCDEF)  # SRAV
    assert core.gpr[T0] == 0x00000000456789AB


def test_sra_of_a_sign_extended_value_is_the_manuals():
    core, _ = run([r(0x03, 0, A1, T0, 4)], a5=0xFFFFFFFF80000000)
    assert core.gpr[T0] == 0xFFFFFFFFF8000000


# -- MULT and DIV inputs (n64brew, nemu64-test mul.rs/div.rs) -------------------------------

MULT_VECTORS = [  # (rs, rt, HI:LO) from nemu64-test mul.rs MULT
    (0x00000000_FFFFFFFF, 0x10, 0x00000000_0000000F_FFFFFFFF_FFFFFFF0),
    (0x000000EE_FFFFFFFF, 0x10, 0x00000000_00000EEF_FFFFFFFF_FFFFFFF0),
    (0x10, 0x000000EE_FFFFFFFF, 0xFFFFFFFF_FFFFFFEF_FFFFFFFF_FFFFFFF0),
    (0x00000FF0_12345678, 0x00012334, 0x00000000_12212175_00000000_30EBF860),
    (0x00012334, 0x00000FF0_12345678, 0x00000000_000014B5_00000000_30EBF860),
    (0x0000000F_70000001, 0x10, 0x00000000_000000F7_00000000_00000010),
    (0x10, 0x0000000F_70000001, 0xFFFFFFFF_FFFFFFF7_00000000_00000010),
    (1, 0x00000004_00000000, 0xFFFFFFFF_FFFFFFFC_00000000_00000000),
    (1, 0x00000008_00000000, 0),
]
MULTU_VECTORS = [  # nemu64-test mul.rs MULTU
    (0x000000EE_FFFFFFFF, 0x10, 0x00000000_0000000F_FFFFFFFF_FFFFFFF0),
    (0x10, 0x000000EE_FFFFFFFF, 0x00000000_0000000F_FFFFFFFF_FFFFFFF0),
    (0xFFFFFFFF_7FFFFFF1, 0x10, 0x00000000_00000007_FFFFFFFF_FFFFFF10),
]


@pytest.mark.parametrize("rs,rt,hilo", MULT_VECTORS)
def test_mult_reads_rs_whole_and_rt_from_bit_34(rs, rt, hilo):
    core, _ = run([r(0x18, A0, A1)], a4=rs, a5=rt)
    assert (core.hi, core.lo) == (hilo >> 64, hilo & M64)


@pytest.mark.parametrize("rs,rt,hilo", MULTU_VECTORS)
def test_multu_reads_bits_31_0(rs, rt, hilo):
    core, _ = run([r(0x19, A0, A1)], a4=rs, a5=rt)
    assert (core.hi, core.lo) == (hilo >> 64, hilo & M64)


def test_dmult_and_dmultu():
    core, _ = run([r(0x1C, A0, A1)], a4=M64, a5=2)  # -1 * 2
    assert (core.hi, core.lo) == (M64, M64 - 1)
    core, _ = run([r(0x1D, A0, A1)], a4=M64, a5=2)
    assert (core.hi, core.lo) == (1, M64 - 1)


@pytest.mark.parametrize(
    "funct,rs,rt,lo,hi",
    [  # nemu64-test div.rs: (dividend, divisor, quotient, remainder)
        (0x1A, 0x01234567, 0, M64, 0x01234567),  # DIV by zero, dividend >= 0
        (0x1A, 0, 0, M64, 0),
        (0x1A, 0xFFFFFFFF_F1234567, 0, 1, 0xFFFFFFFF_F1234567),  # dividend < 0
        (0x1A, 0xFFFFFFFF_80000000, M64, 0xFFFFFFFF_80000000, 0),  # overflow
        (0x1B, 0x01234567, 0, M64, 0x01234567),  # DIVU by zero
        (0x1B, 0xFFFFFFFF_F1234567, 0, M64, 0xFFFFFFFF_F1234567),
        (0x1E, 0x01234567_89ABCDEF, 0, M64, 0x01234567_89ABCDEF),  # DDIV by zero
        (0x1E, 0xF1234567_89ABCDEF, 0, 1, 0xF1234567_89ABCDEF),
        (0x1E, 0x80000000_00000000, M64, 0x80000000_00000000, 0),  # overflow
        (0x1F, 0x01234567_89ABCDEF, 0, M64, 0x01234567_89ABCDEF),  # DDIVU by zero
        (0x1F, 0xF1234567_89ABCDEF, 0, M64, 0xF1234567_89ABCDEF),
    ],
)
def test_divide_by_zero_and_overflow(funct, rs, rt, lo, hi):
    # HYPOTHESIS (U1, U3): nemu64-test's expectations; the manual says "undefined" (p.415).
    core, _ = run([r(funct, A0, A1)], a4=rs, a5=rt)
    assert (core.lo, core.hi) == (lo, hi)


def test_div_signs_and_divisor_from_bit_34():
    core, _ = run([r(0x1A, A0, A1)], a4=sext(-7), a5=2)
    assert (core.lo, core.hi) == (sext(-3), sext(-1))  # truncation toward zero
    core, _ = run([r(0x1B, A0, A1)], a4=0xFFFFFFFF, a5=0x10)  # DIVU 32-bit unsigned
    assert (core.lo, core.hi) == (0x0FFFFFFF, 0xF)
    # OBSERVED (n64brew): the divisor's bit 34 is its sign; 0x4_00000002 reads as
    # -0x3_FFFFFFFE, so 100 / that is 0 remainder 100.
    core, _ = run([r(0x1A, A0, A1)], a4=100, a5=0x00000004_00000002)
    assert (core.lo, core.hi) == (0, 100)


def sext(value):
    return value & M64


def test_hi_lo_moves():
    core, _ = run([r(0x11, A0), r(0x13, A1), r(0x10, rd=T0), r(0x12, rd=T1)], 4, a4=7, a5=9)
    assert (core.gpr[T0], core.gpr[T1]) == (7, 9)


# -- delay slots and likely branches (UM 4.2, BEQL p.386) ---------------------------------


def test_a_taken_branch_runs_its_delay_slot():
    # BEQ r0,r0,+2; ADDIU t0,t0,1 (slot); ADDIU t1,t1,1 (skipped); target: ADDIU t2,t2,1
    words = [i(0x04, 0, 0, 2), i(0x09, T0, T0, 1), i(0x09, T1, T1, 1), i(0x09, T2, T2, 1)]
    core, _ = run(words, 3)
    assert (core.gpr[T0], core.gpr[T1], core.gpr[T2]) == (1, 0, 1)


def test_a_likely_branch_not_taken_nullifies_its_slot():
    # BNEL r0,r0 (not taken): the slot is skipped
    words = [i(0x15, 0, 0, 2), i(0x09, T0, T0, 1), i(0x09, T1, T1, 1)]
    core, _ = run(words, 2)
    assert (core.gpr[T0], core.gpr[T1]) == (0, 1)
    # BEQL taken: the slot runs
    words = [i(0x14, 0, 0, 2), i(0x09, T0, T0, 1), i(0x09, T1, T1, 1), i(0x09, T2, T2, 1)]
    core, _ = run(words, 3)
    assert (core.gpr[T0], core.gpr[T1], core.gpr[T2]) == (1, 0, 1)


def test_a_normal_branch_not_taken_runs_its_slot():
    words = [i(0x05, 0, 0, 2), i(0x09, T0, T0, 1), i(0x09, T1, T1, 1)]
    core, _ = run(words, 3)
    assert (core.gpr[T0], core.gpr[T1]) == (1, 1)


def test_link_forms_link_even_when_not_taken():
    core, _ = run([regimm(0x10, A0, 4), NOP, NOP], 2, a4=0)  # BLTZAL not taken
    assert core.gpr[RA] == 0xFFFFFFFF80001008 and core.pc == 0xFFFFFFFF80001008
    core, _ = run([regimm(0x12, A0, 4), i(0x09, T0, T0, 1), NOP], 1, a4=0)  # BLTZALL
    assert core.gpr[RA] == 0xFFFFFFFF80001008 and core.pc == 0xFFFFFFFF80001008


def test_jumps():
    core, _ = run([(3 << 26) | (0x80002000 >> 2 & 0x3FFFFFF), NOP], 2)  # JAL
    assert core.pc == 0xFFFFFFFF80002000 and core.gpr[RA] == 0xFFFFFFFF80001008
    core, _ = run([r(0x09, A0, 0, A0), NOP], 2, a4=0xFFFFFFFF80003000)  # JALR a0,a0
    assert core.pc == 0xFFFFFFFF80003000 and core.gpr[A0] == 0xFFFFFFFF80001008


# -- loads and stores ----------------------------------------------------------------------


def _ram(bus, address, data):
    bus.ram[address : address + len(data)] = data


def test_loads_extend():
    core, bus = make([i(0x20, A0, T0, 0), i(0x24, A0, T1, 0), i(0x21, A0, T2, 0),
                      i(0x27, A0, A1, 0), i(0x23, A0, A2, 0)])  # fmt: skip
    _ram(bus, 0x2000, bytes.fromhex("80818283"))
    core.gpr[A0] = 0xFFFFFFFF80002000
    for _ in range(5):
        core.step()
    assert core.gpr[T0] == 0xFFFFFFFFFFFFFF80  # LB
    assert core.gpr[T1] == 0x80  # LBU
    assert core.gpr[T2] == 0xFFFFFFFFFFFF8081  # LH
    assert core.gpr[A1] == 0x80818283  # LWU
    assert core.gpr[A2] == 0xFFFFFFFF80818283  # LW


@pytest.mark.parametrize(
    "op,offset,expected",
    [  # memory 00 11 22 33 44 55 66 77 at A0; rt before = 0xAAAAAAAA_BBBBBBBB (big-endian)
        (0x22, 0, 0x0000000000112233),  # LWL 0: the whole word
        (0x22, 1, 0x00000000112233BB),  # LWL 1 (UM p.461's example: 1 2 3 D)
        (0x22, 3, 0x0000000033BBBBBB),
        (0x26, 3, 0x0000000000112233),  # LWR 3: the whole word
        (0x26, 0, 0xAAAAAAAABBBBBB00),  # LWR 0: one byte; bits 63-8 kept (nemu64-test rdram)
        (0x26, 4, 0xAAAAAAAABBBBBB44),  # LWR 4 (p.464's example: A B C 4)
        (0x1A, 0, 0x0011223344556677),  # LDL 0
        (0x1A, 3, 0x33445566_77BBBBBB),  # LDL 3
        (0x1B, 7, 0x0011223344556677),  # LDR 7
        (0x1B, 2, 0xAAAAAAAA_BB001122),  # LDR 2
    ],
)
def test_unaligned_loads(op, offset, expected):
    core, bus = make([i(op, A0, T0, offset)])
    _ram(bus, 0x2000, bytes.fromhex("0011223344556677"))
    core.gpr[A0] = 0xFFFFFFFF80002000
    core.gpr[T0] = 0xAAAAAAAA_BBBBBBBB
    core.step()
    assert core.gpr[T0] == expected


@pytest.mark.parametrize(
    "op,offset,after",
    [  # memory 00..77; rt = 0x8899AABB_CCDDEEFF
        (0x2A, 1, "00CCDDEE44556677"),  # SWL 1: the high three bytes of rt's word
        (0x2E, 1, "EEFF223344556677"),  # SWR 1: the low two bytes
        (0x2C, 6, "0011223344558899"),  # SDL 6
        (0x2D, 2, "DDEEFF3344556677"),  # SDR 2
        (0x2C, 2, "00118899AABBCCDD"),  # SDL 2: across both words
    ],
)
def test_unaligned_stores(op, offset, after):
    core, bus = make([i(op, A0, T0, offset)])
    _ram(bus, 0x2000, bytes.fromhex("0011223344556677"))
    core.gpr[A0] = 0xFFFFFFFF80002000
    core.gpr[T0] = 0x8899AABB_CCDDEEFF
    core.step()
    assert bytes(bus.ram[0x2000:0x2008]).hex().upper() == after


# -- LL/SC and the LLbit ---------------------------------------------------------------------


def test_ll_sc_with_the_llbit():
    # LL t0,0(a0); SC t0,4(a0): the store succeeds and t0 = 1; LLAddr = paddr >> 4
    core, bus = make([i(0x30, A0, T0, 0), i(0x38, A0, T0, 4)])
    _ram(bus, 0x3C00, bytes.fromhex("BADDECAF00000000"))
    core.gpr[A0] = 0xFFFFFFFF80003C00
    core.step()
    assert core.gpr[T0] == 0xFFFFFFFFBADDECAF and core.ll_bit == 1
    assert core.cp0[CP0_LLADDR] == 0x3C0
    core.step()
    assert core.gpr[T0] == 1 and bytes(bus.ram[0x3C04:0x3C08]).hex() == "baddecaf"


def test_sc_without_the_llbit_fails_and_stores_nothing():
    core, bus = make([i(0x38, A0, T0, 0)])
    core.gpr[A0], core.gpr[T0] = 0xFFFFFFFF80003C00, 0x12345678
    core.step()
    assert core.gpr[T0] == 0 and bytes(bus.ram[0x3C00:0x3C04]) == bytes(4)


def test_eret_clears_the_llbit_and_returns_at_once():
    eret = (0x10 << 26) | (1 << 25) | 0x18
    core, _ = make([i(0x30, A0, T0, 0), eret, i(0x09, T1, T1, 1)])
    core.gpr[A0] = 0xFFFFFFFF80003C00
    core.cp0[CP0_STATUS] = 1 << 1  # EXL
    core.cp0[14] = 0xFFFFFFFF80004000  # EPC
    core.step()
    core.step()
    assert core.ll_bit == 0 and core.pc == 0xFFFFFFFF80004000
    assert core.cp0[CP0_STATUS] == 0 and core.gpr[T1] == 0  # no delay slot


def test_cp0_moves_are_a_register_file():
    mtc0 = (0x10 << 26) | (4 << 21) | (A0 << 16) | (17 << 11)
    mfc0 = (0x10 << 26) | (0 << 21) | (T0 << 16) | (17 << 11)
    core, _ = run([mtc0, mfc0], 2, a4=0xFFFFFFFF)
    # LLAddr holds 32 bits (rung 2: TEST ROM, nemu64-test LLAddrIs32Bit); MFC0 sign-extends
    assert core.gpr[T0] == M64 and core.cp0[CP0_LLADDR] == 0xFFFFFFFF


def test_cache_has_no_effect_without_caches():
    """CACHE (UM p.402) with no caches modelled (rung 4): nothing changes but the PC and
    the time, and no bus request is made (n64-python M1's 6102 boot met it, era3-12)."""
    words = [i(0x2F, A0, 0x08, 0x10), i(0x2F, A0, 0x19, 0)]  # Index_Store_Tag I; Hit_Inv D
    core, bus = make(words)
    core.gpr[A0] = 0xFFFFFFFF80000000
    before = list(core.gpr), core.cp0[2:9] + core.cp0[10:]  # Random and Count step
    core.step()
    core.step()
    assert (list(core.gpr), core.cp0[2:9] + core.cp0[10:]) == before
    assert core.pc == 0xFFFFFFFF80001008
    assert [entry for entry in bus.log if entry[4] != 0] == []  # only the two fetches
