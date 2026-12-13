# SPDX-License-Identifier: MIT
"""Rung 5 unit tests: the pipeline's time. One or more per statement of UM chapter 4 (4.2,
4.3, 4.6, 4.7), Table 3-12 and Table 7-14 (tier 2), and where the console departs from or
adds to the manual, nemu64-test's expectations (thelemmy/lemmy-64, MIT, pin 9a8b9f7,
``src/tests/timing/mod.rs`` and ``src/tests/cop0/compare.rs``; Copyright (c) 2021 lemmy-64:
its author's expectations from hardware runs, tier 3, not run here), each restated with
the test row it comes from. pipeline.py has the rules.

The core runs from warm caches (every fetch and load hits), so a sequence's time is the
pipeline's alone: one PCycle is two half-PClocks."""

from __future__ import annotations

from conftest import K0_CACHED, make
from vr4300_python import ChipState, VR4300
from vr4300_python.pipeline import fpu_cycles

NOP = 0
R0, V0, V1, A0, A1, A2, A3, T0, T3 = 0, 2, 3, 4, 5, 6, 7, 8, 11
COUNT, COMPARE, STATUS, CAUSE, WIRED = 9, 11, 12, 13, 6
IP7 = 1 << 15


def special(fn, rs=0, rt=0, rd=0, sa=0):
    return (rs << 21) | (rt << 16) | (rd << 11) | (sa << 6) | fn


def itype(op, rs, rt, imm=0):
    return (op << 26) | (rs << 21) | (rt << 16) | (imm & 0xFFFF)


def addiu(rt, rs, imm=0):
    return itype(0x09, rs, rt, imm)


def addi(rt, rs, imm=0):
    return itype(0x08, rs, rt, imm)


def lw(rt, base, offset=0):
    return itype(0x23, base, rt, offset)


def ld(rt, base, offset=0):
    return itype(0x37, base, rt, offset)


def lui(rt, imm=0):
    return itype(0x0F, 0, rt, imm)


def lwc1(ft, base, offset=0):
    return itype(0x31, base, ft, offset)


def beq(rs, rt, offset):
    return itype(0x04, rs, rt, offset)


def beql(rs, rt, offset):
    return itype(0x14, rs, rt, offset)


def j(target):
    return (0x02 << 26) | ((target >> 2) & 0x03FFFFFF)


def mfc0(rt, rd):
    return (0x10 << 26) | (rt << 16) | (rd << 11)


def mtc0(rt, rd):
    return (0x10 << 26) | (4 << 21) | (rt << 16) | (rd << 11)


def dmtc0(rt, rd):
    return (0x10 << 26) | (5 << 21) | (rt << 16) | (rd << 11)


def mfc1(rt, fs):
    return (0x11 << 26) | (rt << 16) | (fs << 11)


def mtc1(rt, fs):
    return (0x11 << 26) | (4 << 21) | (rt << 16) | (fs << 11)


def cfc1(rt, fs):
    return (0x11 << 26) | (2 << 21) | (rt << 16) | (fs << 11)


def cop1(fmt, fn, fd, fs, ft=0):
    """COP1 computational: fmt 16 S, 17 D, 20 W, 21 L (UM Figure 17-3)."""
    return (0x11 << 26) | (fmt << 21) | (ft << 16) | (fs << 11) | (fd << 6) | fn


def cache_op(op, base, offset=0):
    return (0x2F << 26) | (base << 21) | (op << 16) | (offset & 0xFFFF)


MULT, MULTU, DIV, DIVU = 0x18, 0x19, 0x1A, 0x1B
DMULT, DMULTU, DDIV, DDIVU = 0x1C, 0x1D, 0x1E, 0x1F
MFLO, MFHI, SYNC, SLL, BREAK, ADD = 0x12, 0x10, 0x0F, 0x00, 0x0D, 0x20
S, D, W = 16, 17, 20
F_ADD, F_MUL, F_DIV, F_SQRT, F_ABS, F_CVT_S, F_ROUND_W = 0, 2, 3, 4, 5, 0x20, 0x0C


def core_for(words, *, fpu=False):
    """A core running ``words`` at 0x80001000 from a warm I-cache, V1 pointing at a data
    word at 0x80002000 in a warm D-cache line (the measurement harness's $3 and its
    conditions): every fetch and load hits, so time is the pipeline's alone."""
    core, bus = make(list(words), k0=K0_CACHED)
    # the data doubleword points at itself, as the harness's memory[0] does
    bus.ram[0x2000:0x2008] = (0xFFFFFFFF80002000).to_bytes(8, "big")
    for i in range(len(words) + 8):
        address = 0xFFFFFFFF80001000 + 4 * i
        core._icache_fetch(address, address & 0x1FFFFFFF)
    core._read32(0xFFFFFFFF80002000)
    core.time = 0
    core.gpr[V1] = 0xFFFFFFFF80002000
    if fpu:
        core.cp0[STATUS] |= 0x24000000  # CU1 and FR
    return core, bus


def cycles(words, steps=None, *, fpu=False, setup=None):
    """PCycles taken by the first ``steps`` instructions run (all of ``words`` by default)."""
    core, _ = core_for(words, fpu=fpu)
    if setup:
        setup(core)
    start = core.time
    for _ in range(len(words) if steps is None else steps):
        core.step()
    return (core.time - start) // 2


# -- one PCycle each (UM 4.1) ---------------------------------------------------------------


def test_simple_instructions_take_one_pcycle_each():
    # UM 4.1 (p.90): one instruction issued per PCycle; TEST ROM timing "Just NOPs"
    assert cycles([NOP] * 6) == 6
    assert cycles([addiu(A3, R0, 1), special(0x21, A3, A3, T0), lui(T3, 5)]) == 3


# -- the multiply/divide unit (MCI, UM 4.6.4; Table 3-12) -----------------------------------


def test_multiply_and_divide_latencies():
    # UM Table 3-12; TEST ROM SingleInstructionCPUTiming: MULT 5, DMULT 8, DIV 37, DDIV 69
    for fn, total in ((MULT, 5), (MULTU, 5), (DMULT, 8), (DMULTU, 8)):
        assert cycles([special(fn, R0, R0)]) == total
    for fn, total in ((DIV, 37), (DIVU, 37), (DDIV, 69), (DDIVU, 69)):
        assert cycles([special(fn, R0, R0)]) == total


def test_the_multiply_stalls_the_whole_pipeline():
    # UM p.76 ("the VR4300 stalls the entire pipeline"); TEST ROM HiLoInterlockTiming:
    # "MULT; MFLO" 6, "MULT; 4 NOPs; MFLO" 10, "DIV; 36 NOPs; MFLO" 74: NOPs never hide it
    assert cycles([special(MULT, A0, V0), special(MFLO, rd=A2)]) == 6
    assert cycles([special(MULT, A0, V0)] + [NOP] * 4 + [special(MFLO, rd=A2)]) == 10
    assert cycles([special(DIV, A0, V0)] + [NOP] * 36 + [special(MFLO, rd=A2)]) == 74


# -- the load interlock (LDI, UM 4.3, 4.6.5) ------------------------------------------------


def test_a_load_used_by_the_next_instruction_stalls_one_pcycle():
    # UM 4.6.5, Figure 4-16; TEST ROM CPURegisterDependency "LW $A2; ADDIU $A3, $A2" 3,
    # "LW $A2; ADDIU $T0, $A3" 2
    assert cycles([lw(A2, V1), addiu(A3, A2)]) == 3
    assert cycles([lw(A2, V1), addiu(T0, A3)]) == 2
    assert cycles([lw(A2, V1), NOP, addiu(A3, A2)]) == 3  # one instruction between: none


def test_the_interlock_compares_raw_fields_even_outputs():
    # decision 4 (n64brew, OBSERVED); TEST ROM CPURegisterDependency: "Oddly, even output
    # registers cause a data dependency": ADDI $A2, $T0 and LUI $A2 stall; SLL with rs=$A2
    # stalls; SYNC stalls on rs and rt, not rd
    assert cycles([lw(A2, V1), addi(A2, T0)]) == 3
    assert cycles([lw(A2, V1), lui(A2)]) == 3
    assert cycles([lw(A2, V1), lui(A3)]) == 2
    assert cycles([lw(A2, V1), special(SLL, rs=A2, rt=R0, rd=R0, sa=1)]) == 3
    assert cycles([lw(A2, V1), special(SYNC, rs=A2)]) == 3
    assert cycles([lw(A2, V1), special(SYNC, rt=A2)]) == 3
    assert cycles([lw(A2, V1), special(SYNC, rd=A2)]) == 2


def test_a_load_into_r0_does_not_interlock():
    # TEST ROM "Loading into R0 doesn't cause a data dependency"
    assert cycles([lw(R0, V1), addiu(A3, R0)]) == 2


def test_cp0_reads_interlock_and_cop1_reads_and_mfhi_do_not():
    # TEST ROM "Reads from COP0 create a data dependency", "Reads from COP1 don't",
    # "MFLO/MFHI don't create a data dependency"
    assert cycles([mfc0(A2, WIRED), addiu(A3, A2)]) == 3
    assert cycles([mfc1(A2, 0), addiu(A3, A2)], fpu=True) == 2
    assert cycles([special(MFLO, rd=A2), addiu(A3, A2)]) == 2


def test_mtc0_meets_a_load_of_its_rs_field():
    # TEST ROM "MTC0 always has a dependency on $4" (its rs field is 00100; DMTC0's 00101)
    assert cycles([lw(A0, V1), mtc0(R0, 7)]) == 4  # LW 1, MTC0 2, the stall 1
    assert cycles([lw(A1, V1), mtc0(R0, 7)]) == 3
    assert cycles([lw(A1, V1), dmtc0(R0, 7)]) == 4


def test_cop1_moves_compare_rt_only_and_lwc1_rs_only():
    # TEST ROM "MTC1 doesn't have the weird behavior that MTC0 has"; CFC1's rs field (00010)
    # does not meet a load of $2; LWC1 $F11 after LD $T3 (11) does not stall
    assert cycles([lw(A2, V1), mtc1(A2, 0)], fpu=True) == 3
    assert cycles([lw(A0, V1), mtc1(A3, 6)], fpu=True) == 2
    assert cycles([lw(V0, V1), cfc1(A3, 31)], fpu=True) == 2
    assert cycles([ld(T3, V1), lwc1(T3, V1)], fpu=True) == 2
    assert cycles([ld(T3, V1), lwc1(0, T3)], fpu=True) == 3


def test_j_and_jal_do_not_interlock():
    # TEST ROM "JAL does not stall if the previous instruction just loaded $31"
    # the jump's target field carries $T3 in the word's bits 25-21 (target bits 27-23) and
    # in bits 20-16 (target bits 22-18)
    target = 0x80001000 | (T3 << 23) | (T3 << 18)
    assert cycles([lw(T3, V1), j(target)], steps=2) == 2


def test_the_interlock_follows_a_taken_branch_to_its_target():
    # TEST ROM test_register_dependency: the load in a taken branch's delay slot, its user at
    # the target costs the dependency's cycle too (expected + 1 with the branch)
    words = [beq(R0, R0, 4), lw(A2, V1), NOP, NOP, NOP, addiu(A3, A2)]
    assert cycles(words, steps=3) == 4


# -- branches and CP0 writes ----------------------------------------------------------------


def test_a_likely_branch_not_taken_spends_its_slots_pcycle():
    # UM 4.2; TEST ROM LikelyBranchCycleCount: NOP; BEQL (not taken); [slot]; NOP = 4
    assert cycles([NOP, beql(V1, R0, 1), NOP, NOP], steps=3) == 4


def test_cp0_writes_take_two_pcycles_reads_one():
    # TEST ROM SingleInstructionCPUTiming: "Writes need 2 cycles", "Reads from COP0 need 1"
    assert cycles([mtc0(R0, 7)]) == 2
    assert cycles([dmtc0(R0, 7)]) == 2
    assert cycles([mfc0(V0, WIRED)]) == 1


def test_cache_takes_six_pcycles():
    # TEST ROM CPURegisterDependency "LD $T4; CACHE (DataIndexLoadTag) $V1" 7, and 8 when the
    # load meets its rt field (the operation, 00101)
    assert cycles([ld(T0, V1), cache_op(0b00101, V1)]) == 7
    assert cycles([ld(A1, V1), cache_op(0b00101, V1)]) == 8


# -- exceptions (UM 4.7) --------------------------------------------------------------------


def test_an_exceptions_entry_costs_three_or_four_pcycles():
    # UM 4.7 ("the pipeline stalls for 2 PCycles" and aborts); TEST ROM timing Exceptions:
    # BREAK, SYSCALL, RI, CpU 5 cycles to the handler's first MFC0; Ov, Tr, AdEL 6 (that
    # MFC0 is one PCycle after the step that takes the exception)
    assert cycles([special(BREAK)]) == 1 + 3
    core, _ = core_for([special(ADD, V0, A0, R0)])
    core.gpr[V0], core.gpr[A0] = 0x7FFFFFFF, 1
    start = core.time
    core.step()
    assert core.cp0[CAUSE] >> 2 & 31 == 12 and (core.time - start) // 2 == 1 + 4


# -- Count and Compare ----------------------------------------------------------------------


def test_a_write_to_count_sets_its_phase():
    # TEST ROM HalfCycleExactCalibration: MTC0 Count, two NOPs, then four MFC0 Count read
    # deltas of 1, 0, 1 whatever the phase before the write
    for before in range(4):
        words = [NOP] * before + [mtc0(R0, COUNT), NOP, NOP]
        words += [mfc0(A0, COUNT), mfc0(A1, COUNT), mfc0(A2, COUNT), mfc0(A3, COUNT)]
        core, _ = core_for(words)
        core.time = before  # any half-PClock phase
        for _ in words:
            core.step()
        a0, a1, a2, a3 = (core.gpr[r] for r in (A0, A1, A2, A3))
        assert (a1 - a0, a2 - a1, a3 - a2) == (1, 0, 1)


def test_a_write_to_count_holds_through_three_reads():
    # TEST ROM nemu64-test 9a8b9f7 cop0 CountHazards (a cop0hazard-build test): NOP, MTC0
    # Count, then four MFC0 Count read the value, the value, the value, the value + 1, for
    # six values (0xFFFFFFFF wrapping to 0); and libdragon e356bf3 test_ticks, the inlined
    # TICKS_READ() right after C0_WRITE_COUNT reads the value written (decision 62)
    for value in (0, 100, 0x1234, 0x8000000, 0xFFFFFFFC, 0xFFFFFFFF):
        for before in range(4):
            words = [NOP, mtc0(T0, COUNT)]
            words += [mfc0(A0, COUNT), mfc0(A1, COUNT), mfc0(A2, COUNT), mfc0(A3, COUNT)]
            core, _ = core_for(words)
            core.time = before  # any half-PClock phase
            core.gpr[T0] = value
            for _ in words:
                core.step()
            reads = tuple(core.gpr[r] & 0xFFFFFFFF for r in (A0, A1, A2, A3))
            assert reads == (value, value, value, (value + 1) & 0xFFFFFFFF)


def test_the_first_count_after_a_write_times_ip7():
    # decision 62 with decision 53: after MTC0 Count <- 0 (2 PCycles), the first increment
    # comes five PClocks after the MTC0's start, so Count reaches Compare = 1 at time 10 and
    # IP7 is seen from time 12: an MFC0 of Cause at 10 does not see it, one at 12 does
    words = [mtc0(R0, COUNT), NOP, NOP, NOP, mfc0(T0, CAUSE), mfc0(T3, CAUSE)]
    core, _ = core_for(words)
    core.cp0[STATUS] = 0  # interrupts off
    core.cp0[COUNT], core.cp0[COMPARE] = 0x55, 1
    for _ in words:
        core.step()
    assert not core.gpr[T0] & IP7 and core.gpr[T3] & IP7
    # the second increment at 14, the end of the last MFC0; the phase left, nothing held
    assert core.cp0[COUNT] == 2 and core.count_phase == 2


def test_ip7_is_seen_one_pclock_after_count_reaches_compare():
    # UM 6.3.4 gives no timing; TEST ROM cop0 CompareInterruptSignalling2 (its loop count
    # (offset - 2) / 3) needs an MFC0 of Cause in the PCycle Count reaches Compare not to see
    # IP7 yet (decision 53)
    words = [NOP, NOP, mfc0(T0, CAUSE), mfc0(T3, CAUSE)]
    core, _ = core_for(words)
    core.cp0[STATUS] = 0  # interrupts off
    core.cp0[COUNT], core.cp0[COMPARE] = 0, 1  # Count reaches 1 at time 4
    for _ in words:
        core.step()
    assert not core.gpr[T0] & IP7 and core.gpr[T3] & IP7


def test_a_write_to_compare_cancels_an_ip7_on_its_way():
    # UM 6.3.4: a write to Compare clears the timer interrupt (an IP7 not yet visible too:
    # HYPOTHESIS)
    # Count reaches Compare (1) at time 4, the end of the second NOP; IP7 is due at 6, inside
    # the MTC0, which cancels it
    words = [NOP, NOP, mtc0(R0, COMPARE), mfc0(T0, CAUSE)]
    core, _ = core_for(words)
    core.cp0[STATUS] = 0
    core.cp0[COUNT], core.cp0[COMPARE] = 0, 1
    core.step()
    core.step()
    assert core.ip7_due == 6
    core.step()
    core.step()
    assert not core.gpr[T0] & IP7


# -- the FPU (UM Table 7-14) ----------------------------------------------------------------


def f32(x):
    import struct

    return struct.unpack(">I", struct.pack(">f", x))[0]


def f64(x):
    import struct

    return struct.unpack(">Q", struct.pack(">d", x))[0]


def test_fpu_cycles_and_trivial_cases():
    # DOC UM Table 7-14; TEST ROM COP1Instructions32/64: ADD 3 (trivial: 0, inf, NaN: 2);
    # MUL.S 5, MUL.D 8 (trivial also any power of two); DIV.S 29, DIV.D 58 (trivial: 0, inf,
    # NaN); SQRT trivial on a negative input; conversions to W/L 5; CVT.S.D 2; ABS 1
    assert fpu_cycles("ADD.S", f32(1.0), f32(3.0), 0) == 3
    assert fpu_cycles("ADD.S", f32(0.0), f32(-1000.0), 0) == 2
    assert fpu_cycles("MUL.S", f32(123.0), f32(0.66), 0) == 5
    assert fpu_cycles("MUL.S", f32(123.0), f32(64.0), 0) == 2
    assert fpu_cycles("MUL.D", f64(1.1), f64(2.1), 0) == 8
    assert fpu_cycles("DIV.S", f32(123.0), f32(1.0), 0) == 29
    assert fpu_cycles("DIV.D", f64(1.5), f64(0.0), 0) == 2
    assert fpu_cycles("SQRT.D", f64(2.0), 0, 0) == 58
    assert fpu_cycles("SQRT.S", f32(-123.0), 0, 0) == 2
    assert fpu_cycles("ROUND.W.S", f32(0.0), 0, 0) == 5
    assert fpu_cycles("CVT.S.W", 0, 0, 0) == 2 and fpu_cycles("CVT.S.W", 7, 0, 0) == 5
    assert fpu_cycles("CVT.S.D", f64(0.1111), 0, 0) == 2
    assert fpu_cycles("CVT.D.S", f32(0.5), 0, 0) == 1
    assert fpu_cycles("ABS.D", f64(-3.0), 0, 0) == 1


def test_a_conversion_that_cannot_fit_is_trivial_only_far_out():
    # TEST ROM "ROUND.W.S is 5 cycles. In the exception case, subnormal and nan are trivial.
    # Too large numbers are trivial if exponent >= 0b10011111"; L: too large is trivial
    e = 1 << 17
    assert fpu_cycles("ROUND.W.S", f32(2147483600.0), 0, e) == 5
    assert fpu_cycles("ROUND.W.S", f32(4294967300.0), 0, e) == 2
    assert fpu_cycles("TRUNC.L.S", f32(9007199000000000.0), 0, e) == 2


def test_an_fpu_operation_runs_its_time_on_the_step():
    # TEST ROM COP1Instructions32 "MUL.S" 123.0 x 0.66: 5 cycles
    def setup(core):
        core.fpr[2], core.fpr[4] = f32(123.0), f32(0.66)

    assert cycles([cop1(S, F_MUL, 0, 2, 4)], fpu=True, setup=setup) == 5


def test_a_trapping_fpu_operation_runs_its_time_then_the_entry():
    # TEST ROM COP1Instructions32 "DIV.S (15/0)" with every enable on: 7 (trivial 2 + 5);
    # Exceptions "ADD.W (doesn't exit)" 7: an S/D operation in the W format. The ROM's
    # count ends at the handler's first instruction (its MFC0 of Count), one PCycle after
    # the step that takes the exception (as BREAK's 5 is this step's 1 + 3, above)
    def setup(core):
        core.fpr[2], core.fpr[4] = f32(15.0), f32(0.0)
        core.fcr31 = 0x00000F80

    assert cycles([cop1(S, F_DIV, 0, 2, 4)], fpu=True, setup=setup) == 7 - 1
    assert cycles([cop1(W, F_ADD, 0, 2, 4)], fpu=True) == 7 - 1


def test_the_fpu_interlock_compares_raw_fs_and_ft_with_the_last_fd():
    # TEST ROM COP1RegisterDependency: "ADD.S (ft)" 7, "(no dependency)" 6; single-input
    # operations still meet the previous fd through their unused ft field; MTC1 never
    # creates a dependency; ADD.S then C.F.S on it 5
    def setup(core):
        core.fpr[2], core.fpr[4] = f32(12345678.0), f32(0.55)
        core.gpr[A0] = f32(2.5)  # MTC1's value (a zero would make ADD.S trivial)

    add = cop1(S, F_ADD, 0, 2, 4)
    assert cycles([add, cop1(S, F_ADD, 6, 2, 4)], fpu=True, setup=setup) == 6
    assert cycles([add, cop1(S, F_ADD, 6, 2, 0)], fpu=True, setup=setup) == 7
    assert cycles([add, cop1(S, F_ADD, 6, 0, 4)], fpu=True, setup=setup) == 7
    assert cycles([add, cop1(S, F_ABS, 6, 2, 0)], fpu=True, setup=setup) == 3 + 1 + 1
    assert cycles([add, cop1(S, F_ABS, 6, 2, 2)], fpu=True, setup=setup) == 3 + 1
    assert cycles([add, cop1(S, 0x30, 0, 0, 4)], fpu=True, setup=setup) == 5  # C.F.S
    assert cycles([mtc1(A0, 0), cop1(S, F_ADD, 6, 0, 4)], fpu=True, setup=setup) == 4


# -- snapshots ------------------------------------------------------------------------------


def test_a_snapshot_between_a_load_and_its_use_continues_identically():
    # the stall state is in the snapshot (state.py): a load's interlock survives a reload
    words = [lw(A2, V1), addiu(A3, A2), cop1(S, F_ADD, 0, 2, 4), cop1(S, F_ADD, 6, 0, 4)]
    core, bus = core_for(words, fpu=True)
    core.step()
    state = ChipState.from_dict(core.snapshot().to_dict())
    fresh = VR4300(bus)
    fresh.restore(state)
    for chip in (core, fresh):
        for _ in range(3):
            chip.step()
    assert fresh.snapshot() == core.snapshot()
    assert state.load_dest == A2
