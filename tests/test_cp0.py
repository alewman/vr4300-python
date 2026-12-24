# SPDX-License-Identifier: MIT
"""Rung 2 unit tests: CP0's registers, exception entry, interrupts and the TLB, one or more
per paragraph of UM chapters 5 and 6 (tier 2), and where the part departs from or adds to
the manual, nemu64-test's expectations (thelemmy/lemmy-64, MIT, pin 9a8b9f7,
``src/tests/{cop0,tlb,address_error_exception,exception_instructions}``; Copyright (c)
2021 lemmy-64: its author's expectations from hardware runs, tier 3, not run here) and
krom's CPUTest/Exceptions pictures (Unlicense, tier 3)."""

from __future__ import annotations

import pytest
from conftest import make
from vr4300_python import VR4300
from vr4300_python.bus import RamSysAD
from vr4300_python.cp0 import stored_pagemask

M64, M32 = 0xFFFFFFFFFFFFFFFF, 0xFFFFFFFF
NOP = 0
A0, A1, T0, T1 = 4, 5, 8, 9
INDEX, RANDOM, LO0, LO1, CONTEXT, PAGEMASK, WIRED = 0, 1, 2, 3, 4, 5, 6
BADVADDR, COUNT, ENTRYHI, COMPARE, STATUS, CAUSE, EPC, PRID = 8, 9, 10, 11, 12, 13, 14, 15
CONFIG, LLADDR, WATCHLO, WATCHHI, XCONTEXT, ERROREPC = 16, 17, 18, 19, 20, 30
GENERAL, GENERAL_BEV = 0xFFFFFFFF80000180, 0xFFFFFFFFBFC00380
ENTRY = 0xFFFFFFFF80001000


def cop0(rs, rt=0, rd=0):
    return (0x10 << 26) | (rs << 21) | (rt << 16) | (rd << 11)


def mtc0(rt, rd):
    return cop0(4, rt, rd)


def mfc0(rt, rd):
    return cop0(0, rt, rd)


def dmtc0(rt, rd):
    return cop0(5, rt, rd)


def dmfc0(rt, rd):
    return cop0(1, rt, rd)


TLBR, TLBWI, TLBWR, TLBP, ERET = (0x42000000 | f for f in (1, 2, 6, 8, 0x18))
SYSCALL = 0x0000000C


def lw(rt, base, offset=0):
    return (0x23 << 26) | (base << 21) | (rt << 16) | (offset & 0xFFFF)


def sw(rt, base, offset=0):
    return (0x2B << 26) | (base << 21) | (rt << 16) | (offset & 0xFFFF)


def beq(rs, rt, offset):
    return (4 << 26) | (rs << 21) | (rt << 16) | (offset & 0xFFFF)


def core_at(words, status=0x24000000, **regs):
    """A core in kernel mode, BEV and ERL clear (vectors in kseg0), CU0 set."""
    core, bus = make(words)
    core.cp0[STATUS] = status
    for name, value in regs.items():
        core.gpr[int(name[1:])] = value & M64
    return core, bus


def steps(core, n):
    for _ in range(n):
        core.step()


def excode(core):
    return (core.cp0[CAUSE] >> 2) & 31


# -- the registers (UM 5.4, 6.3) -------------------------------------------------------


def test_index_keeps_p_and_six_bits():
    # UM 5.4.1; nemu64-test IndexMasking: 0xFFFFFFFF -> 0x8000003F, and P is writable
    core, _ = core_at([mtc0(A0, INDEX), mfc0(T0, INDEX)], a4=M32)
    steps(core, 2)
    assert core.cp0[INDEX] == 0x8000003F and core.gpr[T0] == 0xFFFFFFFF8000003F


def test_random_is_read_only_and_wired_resets_it():
    # UM 5.4.2 / 5.4.4: writing Wired sets Random to 31; Random ignores writes
    core, _ = core_at([mtc0(A0, WIRED), mtc0(A1, RANDOM), NOP], a4=0xFFFFFFFF, a5=0)
    core.step()
    # the instruction after the MTC0 still sees Random's old sequence (31 -> 30); the reset
    # to 31 lands at the end of that next instruction (rung 4: nemu64-test RandomDecrement,
    # RandomMasking, RandomReadEarly; cp0.py)
    assert core.cp0[WIRED] == 63 and core.cp0[RANDOM] == 30  # nemu64-test WiredMasking
    core.step()
    assert core.cp0[RANDOM] == 31  # the write ignored; the reset lands
    core.step()
    assert core.cp0[RANDOM] == 30


def test_random_counts_down_from_31_to_wired():
    # nemu64-test RandomDecrement's model: if random == wired: 31 else (random - 1) & 63
    core, _ = core_at([NOP] * 40)
    core.cp0[WIRED], core.cp0[RANDOM] = 28, 31
    seen = []
    for _ in range(8):
        core.step()
        seen.append(core.cp0[RANDOM])
    assert seen == [30, 29, 28, 31, 30, 29, 28, 31]


def test_tlb_entry_registers_masks():
    # nemu64-test tlb: EntryLo & 0x3FFFFFFF, EntryHi & 0xC00000FF_FFFFE0FF, PageMask & 0x1FFE000
    core, _ = core_at([dmtc0(A0, LO0), dmtc0(A0, LO1), dmtc0(A0, ENTRYHI), dmtc0(A0, PAGEMASK)],
                      a4=M64)  # fmt: skip
    steps(core, 4)
    assert core.cp0[LO0] == core.cp0[LO1] == 0x3FFFFFFF
    assert core.cp0[ENTRYHI] == 0xC00000FFFFFFE0FF and core.cp0[PAGEMASK] == 0x01FFE000


def test_context_and_xcontext_write_only_ptebase():
    # UM 6.3.1 / 6.3.9; nemu64-test ContextMasking, XContextMasking: BadVPN2 is read-only
    core, _ = core_at([dmtc0(A0, CONTEXT), dmtc0(A0, XCONTEXT)], a4=M64)
    core.cp0[CONTEXT], core.cp0[XCONTEXT] = 0x123450, 0x1_2345_6780
    steps(core, 2)
    assert core.cp0[CONTEXT] == 0xFFFFFFFFFF800000 | 0x123450
    assert core.cp0[XCONTEXT] == 0xFFFFFFFE00000000 | 0x1_2345_6780


def test_mtc0_moves_all_64_bits():
    # nemu64-test ContextMixedBitWriting, ExceptPCNoMasking: MTC0 of a value that is not
    # sign-extended reads back whole from a 64-bit register
    core, _ = core_at([mtc0(A0, EPC), mtc0(A0, ERROREPC)], a4=0xF7654321_89ABCDEF)
    steps(core, 2)
    assert core.cp0[EPC] == core.cp0[ERROREPC] == 0xF7654321_89ABCDEF


def test_badvaddr_and_prid_are_read_only():
    core, _ = core_at([dmtc0(A0, BADVADDR), mtc0(A0, PRID)], a4=M64)
    steps(core, 2)
    assert core.cp0[BADVADDR] == 0 and core.cp0[PRID] == 0x0B22


def test_count_is_32_bits_and_dmfc0_zero_extends():
    # nemu64-test Count: MTC0 0xFFFF0000 (not sign-extended) -> MFC0 sign-extends, DMFC0 not
    core, _ = core_at([mtc0(A0, COUNT), mfc0(T0, COUNT), dmfc0(T1, COUNT)], a4=0xFF0000FF_FFFF0000)
    steps(core, 3)
    assert core.gpr[T0] >> 32 == M32 and core.gpr[T1] >> 32 == 0
    assert 0xFFFF0000 <= core.gpr[T1] <= 0xFFFF0010


def test_count_advances_every_two_pclocks():
    # UM 6.3.3: half the PClock. A SYNC costs 1 PCycle plus its uncached fetch here: a miss's
    # stall around the bus's 1 SClock (decision 61): 19 half-PClocks for the first, 18 after
    core, _ = core_at([0xF] * 8)
    steps(core, 8)
    assert core.time == 19 + 7 * 18 and core.cp0[COUNT] == core.time // 4


def test_count_reaching_compare_sets_ip7_and_a_compare_write_clears_it():
    # UM 6.3.4: IP7 when Count equals Compare; "Writing a value to the Compare register, as
    # a side effect, clears the timer interrupt"
    core, _ = core_at([NOP] * 4 + [mtc0(A0, COMPARE)], a4=0x100)
    core.cp0[COUNT], core.cp0[COMPARE] = 0xFFFFFFFE, 1  # wraps through zero
    steps(core, 4)
    assert core.cp0[CAUSE] & (1 << 15) and core.cp0[COUNT] < 0x20
    core.step()
    assert not core.cp0[CAUSE] & (1 << 15)


def test_status_masks():
    # Figure 6-6: TS read-only, bits 23 and 19 zero; nemu64-test StatusMasking (bit 19) and
    # StatusIs32Bit (the upper half ignored)
    core, _ = core_at([dmtc0(A0, STATUS)], a4=M64)
    core.step()
    assert core.cp0[STATUS] == 0xFF57FFFF


def test_cause_writes_only_ip1_ip0():
    # UM 6.3.6: "All the bits, except IP1 and IP0, are read-only" (krom COP0Cause)
    core, _ = core_at([mtc0(A0, CAUSE)], a4=M32)
    core.step()
    assert core.cp0[CAUSE] == 0x300


def test_config_writes_ep_be_k0_only():
    # UM Figure 5-16; nemu64-test ConfigMasking: (prev & 0x7F00800F) | 0x80F91B90 reads back
    # (prev & 0x7F00800F) | 0x00066460
    core, _ = core_at([mtc0(A0, CONFIG)])
    previous = core.cp0[CONFIG]
    core.gpr[A0] = (previous & 0x7F00800F) | 0x80F91B90
    core.step()
    assert core.cp0[CONFIG] == (previous & 0x7F00800F) | 0x00066460


def test_lladdr_watch_and_compatibility_registers():
    # nemu64-test LLAddrIs32Bit, PErrMasking (0xFF), CacheErrMasking (0), TagHiMasking (0),
    # TagLoMasking (32 bits); UM Figure 6-9 for WatchLo/WatchHi
    words = [dmtc0(A0, n) for n in (LLADDR, WATCHLO, WATCHHI, 26, 27, 28, 29)]
    core, _ = core_at(words, a4=M64)
    steps(core, 7)
    cp0 = core.cp0
    assert (cp0[17], cp0[18], cp0[19]) == (M32, 0xFFFFFFFB, 0xF)
    assert (cp0[26], cp0[27], cp0[28], cp0[29]) == (0xFF, 0, M32, 0)


def test_reserved_registers_read_the_last_cp0_write():
    # nemu64-test UnusedRegistersWriteRead / ExtraMtc0: one latch shared by every CP0 write
    core, _ = core_at([mtc0(A0, 7), mfc0(T0, 7), mtc0(A1, COMPARE), dmfc0(T1, 31)],
                      a4=0x13171A1E, a5=0x8BADF00D)  # fmt: skip
    steps(core, 4)
    assert core.gpr[T0] == 0x13171A1E and core.gpr[T1] == 0x8BADF00D  # a5 as written


def test_cfc0_and_ctc0_do_nothing():
    # UM p.406/408 "not valid for CP0"; nemu64-test: recognised, inert, no exception
    core, _ = core_at([cop0(2, T0, 12), cop0(6, A0, 12)], a4=5)
    core.gpr[T0] = 7
    before = core.cp0[STATUS]
    steps(core, 2)
    assert core.gpr[T0] == 7 and core.cp0[STATUS] == before and core.pc == ENTRY + 8


# -- exception entry (UM 6.4) ----------------------------------------------------------


def test_syscall_entry_epc_cause_exl_vector():
    # UM 6.4.10 and Figure 6-14: EPC, ExcCode 8, EXL, the general vector (BEV clear / set)
    core, _ = core_at([SYSCALL])
    core.cp0[CAUSE] = 0x3000007C  # CE 3 and a stale ExcCode: CE cleared (krom's pictures)
    core.step()
    assert core.pc == GENERAL and core.cp0[EPC] == ENTRY
    assert core.cp0[CAUSE] == 8 << 2 and core.cp0[STATUS] & 2
    core, _ = core_at([SYSCALL], status=0x24400000)  # BEV
    core.step()
    assert core.pc == GENERAL_BEV


def test_exception_in_a_delay_slot_sets_bd_and_epc_to_the_branch():
    # UM 6.3.7: EPC is the branch, Cause.BD set (krom's SyscallDelay, TLBReadMissDelay)
    core, _ = core_at([beq(0, 0, 4), SYSCALL])
    steps(core, 2)
    assert core.cp0[EPC] == ENTRY and core.cp0[CAUSE] >> 31 == 1


def test_exl_keeps_epc_and_bd_and_sends_tlb_misses_to_the_general_vector():
    # Figure 6-14: EXL = 1 skips EPC and BD; UM 6.4.8: a TLB miss with EXL set uses the
    # common vector (krom's TLBReadMissNested: 0x80000180)
    core, _ = core_at([lw(T0, A0)], status=0x24000002, a4=0x10000)
    core.cp0[EPC] = 0x1234
    core.step()
    assert core.pc == GENERAL and core.cp0[EPC] == 0x1234 and excode(core) == 2


def test_a_load_raising_address_error_leaves_rt_unchanged():
    # The open item of rung 2: the excepting load completes no write (UM 6.4.7); BadVAddr,
    # Context and XContext take the address (krom's ExceptionUnaligned: Context 0x00400000
    # for 0x80000001; nemu64-test address_error_exception)
    core, _ = core_at([lw(T0, A0, 1)], a4=0xFFFFFFFF80000000)
    core.gpr[T0] = 0x5555
    core.step()
    assert core.gpr[T0] == 0x5555 and excode(core) == 4
    assert core.cp0[BADVADDR] == 0xFFFFFFFF80000001 and core.cp0[CONTEXT] == 0x00400000


def test_store_address_error_is_ades_and_stores_nothing():
    core, bus = core_at([sw(A1, A0, 2)], a4=0xFFFFFFFF80000100, a5=0x11223344)
    core.step()
    assert excode(core) == 5 and bus.ram[0x100:0x108] == bytes(8)


def test_a_misaligned_pc_is_an_address_error_at_the_fetch():
    # UM 6.4.7 / 6.4.3: Address error - Instruction fetch; EPC and BadVAddr the bad PC
    core, _ = core_at([0x00800008, NOP])  # JR a0
    core.gpr[A0] = 0xFFFFFFFF80001102
    steps(core, 3)
    assert excode(core) == 4 and core.cp0[EPC] == core.cp0[BADVADDR] == 0xFFFFFFFF80001102


def test_user_mode_cannot_reach_kseg0():
    # UM 6.4.7: "Reference the Kernel address space from User or Supervisor mode"
    core, _ = core_at([NOP])
    core.cp0[STATUS] = 0x10  # KSU = user; the fetch at kseg0 fails
    core.step()
    assert excode(core) == 4 and core.pc == GENERAL


def test_coprocessor_unusable_sets_ce():
    # UM 6.4.12: CE holds the coprocessor (COP1 without CU1)
    core, _ = core_at([0x44000000], status=0x04000000)  # MFC1 with CU1 clear
    core.step()
    assert excode(core) == 11 and (core.cp0[CAUSE] >> 28) & 3 == 1


def test_eret_returns_to_errorepc_when_erl_is_set():
    # UM p.434
    core, _ = core_at([ERET], status=0x24000006)
    core.cp0[ERROREPC], core.cp0[EPC] = 0xFFFFFFFF80002000, 0xFFFFFFFF80003000
    core.step()
    assert core.pc == 0xFFFFFFFF80002000 and core.cp0[STATUS] & 6 == 2


# -- interrupts (UM 6.4.18, chapter 14) ------------------------------------------------


def test_a_software_interrupt_is_taken_when_enabled():
    core, _ = core_at([mtc0(A0, CAUSE), NOP, NOP], status=0x24000101, a4=0x100)
    core.step()  # IP0 set; taken before the next instruction
    core.step()
    assert core.pc == GENERAL and excode(core) == 0 and core.cp0[EPC] == ENTRY + 4


def test_interrupts_are_masked_by_ie_exl_erl_and_im():
    for status in (0x24000100, 0x24000103, 0x24000105, 0x24000001):
        core, _ = core_at([NOP, NOP], status=status)
        core.cp0[CAUSE] = 0x100
        steps(core, 2)
        assert core.pc == ENTRY + 8, hex(status)


def test_an_interrupt_before_a_delay_slot_points_epc_at_the_branch():
    core, _ = core_at([beq(0, 0, 4), NOP, NOP], status=0x24000401)
    core.step()
    core.set_interrupt_pins(1)  # Int0 -> IP2
    core.step()
    assert core.cp0[EPC] == ENTRY and core.cp0[CAUSE] >> 31 == 1
    assert core.cp0[CAUSE] & 0x7C00 == 0x400


def test_the_timer_interrupt_end_to_end():
    # a NOP costs 18-19 half-PClocks here (its uncached fetch, decision 61): Count reaches 4
    # at time 16, IP7 is due at 18 (decision 53), inside the first step (0 -> 19), and the
    # interrupt is taken before the second instruction
    core, _ = core_at([NOP] * 16, status=0x24008001)
    core.cp0[COMPARE] = 4
    steps(core, 2)
    assert core.pc == GENERAL and core.cp0[EPC] == ENTRY + 4
    assert excode(core) == 0 and core.cp0[CAUSE] & (1 << 15)


def test_nmi_and_soft_reset():
    # UM 6.4.6: NMI whatever Status says; ErrorEPC, ERL SR BEV set, TS clear, reset vector
    core, _ = core_at([NOP, NOP], status=0x24200000)
    core.step()
    core.nmi()
    core.step()
    assert core.pc == 0xFFFFFFFFBFC00000 and core.cp0[ERROREPC] == ENTRY + 4
    assert core.cp0[STATUS] == 0x24000000 | (1 << 22) | (1 << 20) | 4
    # UM 6.4.5: soft reset keeps ErrorEPC when ERL is already set
    core.reset(cold=False)
    assert core.cp0[ERROREPC] == ENTRY + 4 and core.cp0[STATUS] & (1 << 20)


# -- the TLB (UM 5.3, 5.4.10-5.4.11) ---------------------------------------------------


def test_pagemask_pairs_as_the_tlb_keeps_them():
    # nemu64-test TLBWriteReadPageMask
    for written, kept in [(0b1 << 13, 0), (0b10 << 13, 0b11 << 13), (0b1000 << 13, 0b1100 << 13),
                          (0b00111111111 << 13, 0b00011111111 << 13), (0x017FC000, 0x1FFE000)]:  # fmt: skip
        assert stored_pagemask(written) == kept


def tlb_write(core, index, mask, hi, lo0, lo1):
    """Write a TLB entry as TLBWI would, then put EntryHi (the current ASID) back."""
    current = core.cp0[ENTRYHI]
    core.cp0[INDEX], core.cp0[PAGEMASK], core.cp0[ENTRYHI] = index, mask, hi
    core.cp0[LO0], core.cp0[LO1] = lo0, lo1
    core._tlb_write(index)
    core.cp0[ENTRYHI] = current


def test_tlbwi_tlbr_round_trip():
    # nemu64-test TLBWriteReadBackEntry: PFN 25-6 kept, G the AND of both, VPN2 under the
    # mask read back as 0 (mask 16K: 0xFFFFE0FF -> 0xFFFF80FF)
    core, _ = core_at([TLBWI, dmtc0(0, ENTRYHI), TLBR])
    core.cp0[INDEX], core.cp0[PAGEMASK], core.cp0[ENTRYHI] = 5, 0b11 << 13, 0xFFFFE0FF
    core.cp0[LO0], core.cp0[LO1] = 0x3FFFFFFF, 0x3FFFFFFE
    steps(core, 3)
    assert core.cp0[ENTRYHI] == 0xFFFF80FF and core.cp0[PAGEMASK] == 0b11 << 13
    assert core.cp0[LO0] == 0x03FFFFFE and core.cp0[LO1] == 0x03FFFFFE


def test_tlbwr_writes_the_entry_random_names():
    core, _ = core_at([TLBWR])
    core.cp0[RANDOM], core.cp0[ENTRYHI] = 17, 0x4000
    core.step()
    assert core.tlb[5 * 17 + 1] == 0x4000


def test_tlbp_finds_the_entry_or_sets_p():
    # nemu64-test TLBPMatch: a miss leaves Index = 0x80000000
    core, _ = core_at([TLBP, TLBP])
    tlb_write(core, 9, 0, 0x00042001, 0, 0)  # VPN2 of 0x42000, ASID 1
    core.cp0[ENTRYHI] = 0x00042001
    core.step()
    assert core.cp0[INDEX] == 9
    core.cp0[ENTRYHI] = 0x00042002  # another ASID, not global
    core.step()
    assert core.cp0[INDEX] == 0x80000000


def test_mapped_loads_even_and_odd_pages_asid_and_global():
    core, bus = core_at([lw(T0, A0), lw(T1, A0, 0x1000)], a4=0x00400000)
    bus.ram[0x7000:0x7004] = b"\x11\x22\x33\x44"
    bus.ram[0x9000:0x9004] = b"\x55\x66\x77\x88"
    tlb_write(core, 3, 0, 0x00400000, (7 << 6) | 2, (9 << 6) | 2)  # V, PFN 7 / 9, ASID 0
    steps(core, 2)
    assert core.gpr[T0] == 0x11223344 and core.gpr[T1] == 0x55667788
    core, _ = core_at([lw(T0, A0)], a4=0x00400000)
    tlb_write(core, 3, 0, 0x00400005, (7 << 6) | 2, (9 << 6) | 2)  # ASID 5, not global
    core.step()
    assert excode(core) == 2 and core.pc == 0xFFFFFFFF80000000  # a miss: the refill vector
    core, bus = core_at([lw(T0, A0)], a4=0x00400000)
    bus.ram[0x7000:0x7004] = b"\x11\x22\x33\x44"
    tlb_write(core, 3, 0, 0x00400005, (7 << 6) | 3, (9 << 6) | 3)  # global in both
    core.step()
    assert core.gpr[T0] == 0x11223344


def test_a_16_mb_page():
    core, bus = core_at([lw(T0, A0)], a4=0x01234568)
    bus.ram[0x234568:0x23456C] = b"\xca\xfe\xba\xbe"
    tlb_write(core, 0, 0x01FFE000, 0, 2, 2)  # 16 MB pages at 0 and 16 MB, PFN 0
    core.step()
    assert core.gpr[T0] == 0xFFFFFFFFCAFEBABE


def test_tlb_invalid_and_modified():
    # UM 6.4.8: V clear -> TLBL at the common vector; D clear on a store -> Mod
    core, _ = core_at([lw(T0, A0)], a4=0x00400000)
    tlb_write(core, 3, 0, 0x00400000, 7 << 6, 7 << 6)
    core.step()
    assert excode(core) == 2 and core.pc == GENERAL
    core, _ = core_at([sw(T0, A0)], a4=0x00400000)
    tlb_write(core, 3, 0, 0x00400000, (7 << 6) | 2, 0)
    core.step()
    assert excode(core) == 1 and core.pc == GENERAL


def test_a_miss_fills_badvaddr_context_xcontext_entryhi_and_picks_the_vector():
    # UM 6.4.8; Table 6-3: +0x000 in 32-bit mode, +0x080 when KX is set (krom's TLB
    # pictures: Status 0x241000E0 -> handler 0x80000080, Context 0, EntryHi ASID kept)
    for status, vector in ((0x24000000, 0xFFFFFFFF80000000), (0x24000080, 0xFFFFFFFF80000080)):
        core, _ = core_at([sw(T0, A0)], status=status, a4=0x12345678)
        core.cp0[ENTRYHI] = 0xAB
        core.step()
        assert core.pc == vector and excode(core) == 3
        assert core.cp0[BADVADDR] == 0x12345678
        assert core.cp0[CONTEXT] == (0x12345678 >> 9) & 0x7FFFF0
        assert core.cp0[XCONTEXT] == (0x12345678 >> 9) & 0x7FFFFFF0
        assert core.cp0[ENTRYHI] == 0x12344000 | 0xAB


def test_erl_makes_kuseg_unmapped():
    # UM p.136: with ERL set kuseg is the physical address (VR4400 compatibility)
    core, bus = core_at([lw(T0, A0)], status=0x24000004, a4=0x00000100)
    bus.ram[0x100:0x104] = b"\x01\x02\x03\x04"
    core.step()
    assert core.gpr[T0] == 0x01020304


def test_64_bit_kernel_segments():
    # UM Table 5-4 and p.139: xkphys uses bits 31-0; bits 58-32 set -> Address Error;
    # beyond xkuseg's 1 TB -> Address Error
    core, bus = core_at([lw(T0, A0)], status=0x24000080, a4=0x9000000000000200)
    bus.ram[0x200:0x204] = b"\x0a\x0b\x0c\x0d"
    core.step()
    assert core.gpr[T0] == 0x0A0B0C0D
    for bad in (0x9000000100000200, 0x0000010000000000, 0x4000010000000000):
        core, _ = core_at([lw(T0, A0)], status=0x24000080, a4=bad)
        core.step()
        assert excode(core) == 4 and core.cp0[BADVADDR] == bad, hex(bad)


def test_supervisor_32_bit_segments():
    # UM Table 5-2: suseg and sseg mapped; kseg0 an Address Error
    core, _ = core_at([NOP], status=0x24000008)  # KSU = supervisor
    core.set_pc(0xC0001000)
    core.step()  # sseg: mapped, the zeroed TLB misses
    assert excode(core) == 2
    core, _ = core_at([NOP], status=0x24000008)
    core.step()  # kseg0 from supervisor mode
    assert excode(core) == 4


def test_watch_exception():
    # UM 6.4.17: a load of the watched physical doubleword with R set; not while EXL
    core, _ = core_at([lw(T0, A0)], a4=0xFFFFFFFF80000104)
    core.cp0[WATCHLO] = 0x100 | 2
    core.step()
    assert excode(core) == 23 and core.pc == GENERAL


def test_a_cold_reset_core_is_still_snapshot_complete():
    core = VR4300(RamSysAD())
    assert len(core.snapshot().tlb) == 160 and core.snapshot().cp0_latch == 0


def test_nmi_before_a_delay_slot_points_errorepc_at_the_branch():
    # UM 6.3.12: ErrorEPC is the preceding branch when the instruction is in a delay slot
    core, _ = core_at([beq(0, 0, 4), NOP, NOP])
    core.step()
    core.nmi()
    core.step()
    assert core.cp0[ERROREPC] == ENTRY and core.pc == 0xFFFFFFFFBFC00000


# -- COP2: no coprocessor on the N64, its moves on one latch (nemu64-test cop_unusable) ----


def cop2(rs, rt=0, rd=0):
    return (0x12 << 26) | (rs << 21) | (rt << 16) | (rd << 11)


def test_cop2_moves_share_one_64_bit_latch_whatever_the_register():
    """nemu64-test 9a8b9f7 cop_unusable "MFC2/MTC2/DMFC2/DMTC2" (TEST ROM)."""
    value = 0x0123456789ABCDEF
    words = [cop2(4, T0, 5), cop2(0, A0, 6), cop2(1, A1, 31), cop2(5, T0, 7), cop2(0, T1, 30)]
    core, _ = core_at(words, status=0x44000000, r8=value)  # CU2 set
    steps(core, 3)  # MTC2 t0, $5; MFC2 a0, $6; DMFC2 a1, $31
    assert core.gpr[A0] == 0xFFFFFFFF89ABCDEF and core.gpr[A1] == value
    core.gpr[T0] = 0x1122334455667788
    steps(core, 2)  # DMTC2 t0, $7; MFC2 t1, $30
    assert core.gpr[T1] == 0x0000000055667788 and core.cop2_latch == 0x1122334455667788
    assert core.exc_code == -1 and core.pc == ENTRY + 20


def test_cop2_without_cu2_is_unusable_and_its_reserved_rows_raise_ri_with_ce_2():
    """CU2 clear: Coprocessor Unusable, CE = 2; CU2 set: CFC2/CTC2 raise nothing,
    DCFC2/DCTC2 and a computational COP2 row raise RI with CE = 2 (TEST ROM: nemu64-test
    cop_unusable). COP3 raises RI with CE = 0 (TEST ROM)."""
    core, _ = core_at([cop2(0, T0, 1)])
    core.step()
    assert excode(core) == 11 and (core.cp0[CAUSE] >> 28) & 3 == 2
    for word, code in ((cop2(2, T0, 6), -1), (cop2(6, T0, 6), -1), (cop2(3, T0, 6), 10),
                       (cop2(7, T0, 6), 10), (cop2(0x10), 10)):  # fmt: skip
        core, _ = core_at([word], status=0x44000000)
        core.step()
        if code < 0:
            assert core.pc == ENTRY + 4
        else:
            assert core.pc == GENERAL and excode(core) == code
            assert (core.cp0[CAUSE] >> 28) & 3 == 2
    core, _ = core_at([0x13 << 26], status=0x84000000)  # COP3 with CU3 set
    core.step()
    assert excode(core) == 10 and (core.cp0[CAUSE] >> 28) & 3 == 0


def test_bc0_is_never_taken_and_its_slot_is_a_delay_slot():
    """nemu64-test exception_instructions COP0_RECOGNISED_RS: BC0 raises nothing and "is
    never taken" (TEST ROM comment; decision 20)."""
    bc0 = [cop0(8, rt, 0) | 0x10 for rt in range(4)]  # BC0F/BC0T/BC0FL/BC0TL, offset 16
    for word, nullified in zip(bc0, (0, 0, 1, 1)):
        core, _ = core_at([word, NOP, NOP])
        core.step()
        assert core.exc_code == -1 and core.pc == ENTRY + (8 if nullified else 4)
        core.step()
        assert core.pc == ENTRY + 8 + 4 * nullified


def test_an_exception_in_a_not_taken_branchs_slot_sets_bd():
    """nemu64-test address_error_exception "Unaligned LW exception (delay slot)": BNE never
    taken, LW misaligned in its slot: Cause 0x80000010, EPC at the BNE (TEST ROM; UM 6.3.6)."""
    core, _ = core_at([(5 << 26) | (1 << 21) | (1 << 16) | 2, lw(0, A0), NOP], r4=0x80002001)
    steps(core, 2)
    assert core.cp0[CAUSE] & 0x8000007C == 0x80000010 and core.cp0[EPC] == ENTRY
    assert core.pc == GENERAL


def test_a_wide_address_in_32_bit_mode_raises_address_error():
    """nemu64-test address_error_exception "LW/SW with address not sign extended": in
    32-bit kernel mode 0x00000000_80xxxxxx is AdEL/AdES, BadVAddr all 64 bits (TEST ROM)."""
    for word, code in ((lw(0, A0), 4), (sw(0, A0), 5)):
        core, _ = core_at([word], r4=0x0000000080002000)
        core.step()
        assert excode(core) == code and core.cp0[BADVADDR] == 0x0000000080002000


def test_swr_tlb_miss_reports_its_own_address():
    """nemu64-test tlb "Store misaligned after 4k page, expect TLBS": SWR at page + 1 gives
    TLBS with BadVAddr page + 1, not the word's start (TEST ROM)."""
    swr = (0x2E << 26) | (A0 << 21)
    core, _ = core_at([swr], r4=0x12345001)
    core.cp0[ENTRYHI] = 0x55  # an ASID no zeroed entry matches
    core.step()
    assert excode(core) == 3 and core.cp0[BADVADDR] == 0x12345001


def test_address_error_writes_entryhi_vpn2():
    """nemu64-test tlb64 "LW TLB Miss or Address Exception (64 bit addressing mode)": an
    address beyond xkuseg's 2^40 raises AdEL and EntryHi takes R and VPN2 (TEST ROM)."""
    core, _ = core_at([lw(0, A0)], status=0x240000E0, r4=0x1000020FFF4)  # KX, SX, UX
    core.cp0[ENTRYHI] = 0x12
    core.step()
    assert excode(core) == 4 and core.cp0[ENTRYHI] == 0x20E012


def test_a_link_in_a_jumps_delay_slot_links_to_the_jumps_target_plus_4():
    """nemu64-test jumps "JAL: Within delay slot of J": RA = J's target + 4, and J's
    target runs next (TEST ROM; decision 39)."""
    j = (2 << 26) | (((ENTRY + 0x40) >> 2) & 0x03FFFFFF)
    jal = (3 << 26) | (((ENTRY + 0x80) >> 2) & 0x03FFFFFF)
    core, _ = core_at([j, jal] + [NOP] * 40)
    steps(core, 2)
    assert core.gpr[31] == ENTRY + 0x44 and core.pc == ENTRY + 0x40
    core, _ = core_at([jal, NOP])  # outside a slot: PC + 8
    core.step()
    assert core.gpr[31] == ENTRY + 8


# -- a branch in a taken jump's delay slot (decision 63) -----------------------------------

#: The outer jump's target.
OUTER = ENTRY + 0x100
#: name: (word with offset 8, r1 when taken, r1 when not taken, likely). BC1's condition is
#: FCR31.C, set from the same value; BC0 is never taken (decision 20).
SLOT_BRANCHES = {
    "BEQ": (4 << 26 | 1 << 21, 0, 1, False),
    "BNE": (5 << 26 | 1 << 21, 1, 0, False),
    "BLEZ": (6 << 26 | 1 << 21, 0, 1, False),
    "BGTZ": (7 << 26 | 1 << 21, 1, 0, False),
    "BLTZ": (1 << 26 | 1 << 21, M64, 0, False),
    "BGEZ": (1 << 26 | 1 << 21 | 1 << 16, 0, M64, False),
    "BLTZAL": (1 << 26 | 1 << 21 | 0x10 << 16, M64, 0, False),
    "BGEZAL": (1 << 26 | 1 << 21 | 0x11 << 16, 0, M64, False),
    "BC1F": (0x45000000, 0, 1, False),
    "BC1T": (0x45010000, 1, 0, False),
    "BC0F": (0x41000000, None, 0, False),
    "BC0T": (0x41010000, None, 0, False),
    "BEQL": (0x14 << 26 | 1 << 21, 0, 1, True),
    "BNEL": (0x15 << 26 | 1 << 21, 1, 0, True),
    "BLEZL": (0x16 << 26 | 1 << 21, 0, 1, True),
    "BGTZL": (0x17 << 26 | 1 << 21, 1, 0, True),
    "BLTZL": (1 << 26 | 1 << 21 | 2 << 16, M64, 0, True),
    "BGEZL": (1 << 26 | 1 << 21 | 3 << 16, 0, M64, True),
    "BLTZALL": (1 << 26 | 1 << 21 | 0x12 << 16, M64, 0, True),
    "BGEZALL": (1 << 26 | 1 << 21 | 0x13 << 16, 0, M64, True),
    "BC1FL": (0x45020000, 0, 1, True),
    "BC1TL": (0x45030000, 1, 0, True),
    "BC0FL": (0x41020000, None, 0, True),
    "BC0TL": (0x41030000, None, 0, True),
}
OUTER_JUMPS = {
    "J": (2 << 26) | ((OUTER >> 2) & 0x03FFFFFF),
    "JAL": (3 << 26) | ((OUTER >> 2) & 0x03FFFFFF),
    "JR": 2 << 21 | 8,
    "JALR": 2 << 21 | 3 << 11 | 9,
    "BEQ": beq(0, 0, (OUTER - ENTRY - 4) >> 2),
}


def slot_core(outer, branch, r1):
    core, bus = core_at([OUTER_JUMPS[outer], SLOT_BRANCHES[branch][0] | 8], r1=r1, r2=OUTER)
    core.fcr31 = (r1 & 1) << 23
    return core, bus


def pcs(core, n):
    out = []
    for _ in range(n):
        core.step()
        out.append(core.pc)
    return out


@pytest.mark.parametrize("outer", OUTER_JUMPS)
@pytest.mark.parametrize("branch", SLOT_BRANCHES)
def test_a_branch_not_taken_in_a_jumps_slot_leaves_the_jump(branch, outer):
    """The jump goes on: its target, then the instruction after it (HYPOTHESIS, the pipeline;
    UM 16.3 leaves it undefined; nemu64-test's "BEQ: Within delay slot of J, but not taken"
    agrees). A likely branch nullifies the instruction it would have made its slot: the one
    at the jump's target."""
    _word, _taken, r1, likely = SLOT_BRANCHES[branch]
    core, _ = slot_core(outer, branch, r1)
    if likely:
        assert pcs(core, 3) == [ENTRY + 4, OUTER + 4, OUTER + 8]
    else:
        assert pcs(core, 4) == [ENTRY + 4, OUTER, OUTER + 4, OUTER + 8]


@pytest.mark.parametrize("outer", OUTER_JUMPS)
@pytest.mark.parametrize("branch", [b for b, row in SLOT_BRANCHES.items() if row[1] is not None])
def test_a_branch_taken_in_a_jumps_slot_adds_its_offset_to_the_jumps_target(branch, outer):
    """nemu64-test's cycle build, "BEQ: Within delay slot of J" and "... of JR", "BGEZAL:
    Within delay slot of J" and "... of BEQ": the offset (8 words) counts from the outer
    target, whose instruction runs as the slot (TEST ROM for those; the other conditional
    forms by analogy: HYPOTHESIS)."""
    core, _ = slot_core(outer, branch, SLOT_BRANCHES[branch][1])
    assert pcs(core, 4) == [ENTRY + 4, OUTER, OUTER + 0x20, OUTER + 0x24]
    if "AL" in branch:
        assert core.gpr[31] == OUTER + 4  # decision 39


@pytest.mark.parametrize("branch", [b for b, row in SLOT_BRANCHES.items() if not row[3]])
def test_a_not_taken_branchs_own_slot_keeps_bd_and_epc(branch):
    """Decision 34, every form that has a slot when not taken: an exception there sets BD
    and EPC points at the branch, outside a jump's slot as before."""
    word, _taken, r1, _likely = SLOT_BRANCHES[branch]
    core, _ = core_at([word | 8, SYSCALL], r1=r1)
    core.fcr31 = (r1 & 1) << 23
    steps(core, 2)
    assert core.cp0[EPC] == ENTRY and core.cp0[CAUSE] >> 31 == 1 and excode(core) == 8


def test_an_exception_in_a_branch_in_a_jumps_slot_points_at_the_jump():
    """The branch in the slot is itself in a delay slot: an interrupt before it, or a
    coprocessor branch without its coprocessor, gives EPC = the jump, BD set (UM 6.3.6)."""
    core, _ = core_at([OUTER_JUMPS["J"], 0x45010008], status=0x04000000)  # CU1 clear
    steps(core, 2)
    assert excode(core) == 11 and core.cp0[EPC] == ENTRY and core.cp0[CAUSE] >> 31 == 1


@pytest.mark.parametrize("jump", ["J", "JAL", "JR", "JALR"])
@pytest.mark.parametrize("outer", ["J", "JAL", "JR", "JALR"])
def test_a_jump_in_a_jumps_slot_is_taken_after_one_instruction(outer, jump):
    """HYPOTHESIS (decision 63): the instruction at the first target runs as the second
    jump's slot. nemu64-test's source reads its own cases as "ignored"; their layouts give
    the same result either way, so no test tells the two apart."""
    second = OUTER + 0x40
    word = {"J": 2 << 26 | (second >> 2 & 0x03FFFFFF), "JAL": 3 << 26 | (second >> 2 & 0x03FFFFFF),
            "JR": 4 << 21 | 8, "JALR": 4 << 21 | 5 << 11 | 9}[jump]  # fmt: skip
    core, _ = core_at([OUTER_JUMPS[outer], word], r2=OUTER, r4=second)
    assert pcs(core, 4) == [ENTRY + 4, OUTER, second, second + 4]
    if jump in ("JAL", "JALR"):  # TEST ROM for JAL in a J's slot: the link is written
        assert core.gpr[31 if jump == "JAL" else 5] == OUTER + 4


@pytest.mark.parametrize("op", [2, 3])
def test_a_jump_in_a_jumps_slot_takes_the_region_of_the_first_jumps_target(op):
    """J or JAL in the slot of a JR that leaves the 256 MiB region: bits 63-28 from the JR's
    target, the instruction the J is followed by (HYPOTHESIS, decision 63)."""
    j = (op << 26) | (0x2000 >> 2)
    jr = 2 << 21 | 8
    core, _ = core_at([jr, j], r2=0xFFFFFFFFA0001100)
    assert pcs(core, 3) == [ENTRY + 4, 0xFFFFFFFFA0001100, 0xFFFFFFFFA0002000]
