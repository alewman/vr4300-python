#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Rung 1's gate: run one of krom's CPUTest programs from its entry point and compare the
core's registers with MAME's, instruction by instruction (MAME is a closed-box detector,
tier 5; docs/mame-oracle.md, docs/validation.md).

The method is r3000a-python's rung-2 lockstep (validation/compare_regs.py there; MIT,
ours), rewritten for the VR4300 and the N64. MAME's trace (``scripts/mame_trace.py --cp0
--regs-to-trace``) gives one line per instruction: the PC, the 31 GPRs, HI, LO and CP0 SR,
LLAddr and EPC **before** the instruction at that PC runs. MAME's trace starts after the
instruction at the cartridge's entry point (its breakpoint there turns the trace on), so
the core takes every register from MAME's first line (the handover from IPL3: s4, s6,
sp...; docs/mame-oracle.md) and the program from ``validation/harness.py``, and then
steps. Before every step the core's state must equal the line's.

Inputs the CPU does not decide come from MAME and are counted (``harness.py``): a load
from outside RDRAM (VI_V_CURRENT_LINE, the PI's status...) is answered with the value
MAME's next line shows in the load's rt; a store outside RDRAM is kept and counted.

The run stops when the program reaches its final ``Loop:`` (``--iterations N``: after N
whole iterations of it; each is about two frames of VI polling, some 3 M lines), found in
the ROM by ``harness.final_loop`` or given with ``--loop``.

    nice python3 validation/compare_regs.py ROM --live --record T.zst   # MAME now, keep it
    nice python3 validation/compare_regs.py ROM --trace T.zst            # replay a recording
    ... --resync      # at a divergence take MAME's registers and go on, classifying each

A divergence is **classified** when ``classify`` recognises it as a documented difference
between MAME and this core (each class names its evidence); an unclassified divergence
fails the run. Exit 0 when the final loop was reached and every divergence (if any, with
``--resync``) is classified.
"""

from __future__ import annotations

import argparse
import os
import signal
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# VR4300_SRC: another copy of the package (seeded faults run mutants this way).
sys.path.insert(0, os.environ.get("VR4300_SRC", str(ROOT / "src")))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from harness import Harness, final_loop, read_rom  # noqa: E402

from vr4300_python import VR4300  # noqa: E402
from vr4300_python._bits import M32, M64, s32, s64, sext32, sext35  # noqa: E402
from vr4300_python.disasm import disassemble  # noqa: E402

#: The fields of a line, in MAME's order (scripts/mame_trace.py --cp0).
NAMES = ["pc", *(f"r{n}" for n in range(1, 32)), "hi", "lo", "SR", "LLAddr", "EPC"]
WIDTH = len(NAMES)
HI, LO, SR, LLADDR, EPC = 32, 33, 34, 35, 36
#: --rung2: MAME's other CP0 symbols (scripts/mame_trace.py --cp0x), after EPC.
NAMES_RUNG2 = ["Cause", "BadVAddr", "EntryHi", "Index", "PageMask", "EntryLo0", "EntryLo1",
               "Wired", "Compare", "Count", "Random"]  # fmt: skip
CAUSE, BADVADDR, ENTRYHI, INDEX, PAGEMASK, ENTRYLO0, ENTRYLO1 = range(37, 44)
WIRED, COMPARE, COUNT, RANDOM = range(44, 48)
#: The CP0 register numbers of the --rung2 fields.
CP0_OF = {CAUSE: 13, BADVADDR: 8, ENTRYHI: 10, INDEX: 0, PAGEMASK: 5, ENTRYLO0: 2,
          ENTRYLO1: 3, WIRED: 6, COMPARE: 11, COUNT: 9, RANDOM: 1}  # fmt: skip
#: Compared fields: Count and Random are inputs, not compared (rung 2, below).
COMPARED = WIDTH
RUNG2 = False


def use_rung2() -> None:
    """Rung 2's lockstep (docs/validation.md, "Rung 2 results"): the 11 more CP0 fields.

    Count is an input: MAME 0.285 charges its own cycles (about one an instruction; Count
    is its cycles / 2, OBSERVED), not the hardware's, so before every instruction the
    core's Count is brought to MAME's through the core's own timer (``_tick_count``: IP7
    is set by the core when Count reaches Compare). Random is not compared (MAME 0.285
    shows 0 throughout, OBSERVED: it does not keep Random in its state), and an MFC0 of
    Random is served from MAME, counted. The interrupt pins (Cause IP6-IP2) are the
    board's: the core's are set from MAME's line before every instruction, as a board
    drives them (``set_interrupt_pins``). CP0 registers MAME has no symbol for (Context,
    XContext, ErrorEPC, Config, the Watch and Tag registers, PErr, CacheErr) are taken
    from MAME at their first MFC0/DMFC0 (the handover; MAME's reset leaves its own values
    in them), then compared through the GPR they are read into."""
    global NAMES, WIDTH, COMPARED, RUNG2
    if not RUNG2:
        NAMES = NAMES + NAMES_RUNG2
        WIDTH = len(NAMES)
        COMPARED = COUNT
        RUNG2 = True


#: --rung3: the FPU's fields (scripts/mame_trace.py --cp1), after rung 1's: FPR0-FPR31 and
#: FCR31. Set by use_rung3.
FPU = -1
RUNG3 = False


def use_rung3() -> None:
    """Rung 3's lockstep (docs/validation.md, "Rung 3 results"): the 32 FPU registers (64-bit
    patterns) and FCR31 are compared after every instruction, besides rung 1's fields.
    MAME's FPU is a detector (tier 5): its arithmetic runs on the host's floats."""
    global NAMES, WIDTH, COMPARED, RUNG3, FPU
    if RUNG2:
        raise SystemExit("--rung3 runs with rung 1's fields, not --rung2's")
    if not RUNG3:
        FPU = WIDTH
        NAMES = NAMES + [f"f{n}" for n in range(32)] + ["FCR31"]
        WIDTH = len(NAMES)
        COMPARED = WIDTH
        RUNG3 = True


#: Loads whose rt shows the loaded value on the next line: primary opcode -> bytes.
#: VI_V_CURRENT (n64brew: Video Interface, tier 3): the half-line the krom programs poll.
VI_V_CURRENT = 0x04400010
LOADS = {0x20: 1, 0x21: 2, 0x23: 4, 0x24: 1, 0x25: 2, 0x27: 4, 0x30: 4, 0x34: 8, 0x37: 8}


# -- traces: MAME's text, and a compact recording ------------------------------------------


def parse_mame(lines):
    """MAME's ``T pc r1..r31 hi lo SR LLAddr EPC totalcycles`` lines as lists of ints."""
    for line in lines:
        if line.startswith("T "):
            tokens = line.split()
            yield [int(t, 16) for t in tokens[1 : WIDTH + 1]]


def parse_recording(lines):
    """The recording's lines: ``pc`` then ``index:value`` for each field that changed."""
    values = [0] * WIDTH
    for line in lines:
        tokens = line.split()
        values = values[:]
        values[0] = int(tokens[0], 16)
        for token in tokens[1:]:
            index, _, value = token.partition(":")
            values[int(index)] = int(value, 16)
        yield values


class Recorder:
    """Writes the compared lines, as deltas, through zstd."""

    def __init__(self, path: Path) -> None:
        self.process = subprocess.Popen(
            ["zstd", "-q", "-f", "-3", "-o", str(path)], stdin=subprocess.PIPE, text=True
        )
        self.previous = [None] * WIDTH

    def add(self, values: list[int]) -> None:
        previous = self.previous
        parts = [f"{values[0]:X}"]
        parts += [f"{i}:{values[i]:X}" for i in range(1, WIDTH) if values[i] != previous[i]]
        self.process.stdin.write(" ".join(parts) + "\n")
        self.previous = values

    def close(self) -> None:
        self.process.stdin.close()
        self.process.wait()


def replay(path: Path):
    process = subprocess.Popen(["zstd", "-dc", str(path)], stdout=subprocess.PIPE, text=True)
    yield from parse_recording(process.stdout)
    process.wait()


def live(
    rom: Path, workdir: Path, frames: int, seconds: int, rung2: bool = False,
    launcher: bool = False, rung3: bool = False,
):  # fmt: skip
    """Run MAME now and read its trace through a FIFO (nothing of it is written to disk)."""
    workdir.mkdir(parents=True, exist_ok=True)
    fifo = workdir / "T.trace"
    if fifo.exists():
        raise SystemExit(f"{fifo} exists: give another --work directory")
    os.mkfifo(fifo)
    mame = subprocess.Popen(
        [
            "python3", "-I", str(ROOT / "scripts" / "mame_trace.py"), str(rom), "--cp0",
            "--regs-to-trace", "--frames", str(frames), "--seconds", str(seconds), "--max-mb",
            "100000", "--out", str(workdir),
            *(["--cp0x"] if rung2 else []), *(["--launcher"] if launcher else []),
            *(["--cp1"] if rung3 else []),
        ],
        start_new_session=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )  # fmt: skip
    try:
        with fifo.open(encoding="latin-1") as handle:
            yield from parse_mame(handle)
    finally:
        if mame.poll() is None:
            # MAME blocks on the FIFO once we stop reading, and a MAME under its debugger
            # was seen to outlive SIGTERM (2026-12-04): the whole group gets SIGKILL.
            os.killpg(mame.pid, signal.SIGKILL)
        mame.wait()
        fifo.unlink()  # the FIFO this run made (it holds no data)


# -- classification of a divergence --------------------------------------------------------


def classify(
    op: int, before: list[int], mame: list[int], core: list[int], linked: bool = False
) -> str | None:
    """Name a divergence after the instruction ``op`` when it is a documented difference
    between MAME and the core; None otherwise. ``before`` is the state both started from,
    ``mame`` and ``core`` the states after. ``linked``: an LL or LLD ran since the last
    ERET (the only case in which the core's SC may succeed where MAME's fails)."""
    diff = {i for i in range(COMPARED) if mame[i] != core[i]}
    primary, funct = op >> 26, op & 63
    rs, rt, rd, sa = (op >> 21) & 31, (op >> 16) & 31, (op >> 11) & 31, (op >> 6) & 31
    if primary == 0 and funct in (3, 7) and diff == {rd}:  # SRA, SRAV
        shift = sa if funct == 3 else before[rs] & 31
        manual = sext32(s32(before[rt]) >> shift)
        if mame[rd] == manual and core[rd] == sext32(before[rt] >> shift):
            return (
                "SRA/SRAV of a register that is not a sign-extended 32-bit value: MAME gives "
                "the manual's result (p.509), the core n64brew's OBSERVED one (decision 4)"
            )
    if primary == 0 and funct == 0x18 and diff <= {HI, LO}:  # MULT
        manual = (s32(before[rs]) * s32(before[rt])) & M64
        if (mame[LO], mame[HI]) == (sext32(manual), sext32(manual >> 32)):
            product = (s64(before[rs]) * s64(sext35(before[rt]))) & M64
            if (core[LO], core[HI]) == (sext32(product), sext32(product >> 32)):
                return (
                    "MULT of registers that are not sign-extended 32-bit values: MAME "
                    "multiplies bits 31-0, the core n64brew's 64-by-35-bit product (decision 4)"
                )
    if primary == 0 and funct in (0x1A, 0x1B, 0x1E, 0x1F) and diff <= {HI, LO}:
        divisor = before[rt] if funct >= 0x1E else before[rt] & M32
        if funct == 0x1A:
            divisor = sext35(before[rt])
        if divisor == 0:
            return (
                f"divide by zero: MAME gives HI={mame[HI]:X} LO={mame[LO]:X}, the core "
                "nemu64-test div.rs's expectation (U1/U3, HYPOTHESIS)"
            )
        if funct == 0x1A and sext32(before[rt]) != before[rt]:
            return (
                "DIV by a register that is not a sign-extended 32-bit value: the core "
                "follows n64brew's 35-bit divisor (decision 4), MAME the low 32 bits"
            )
    if primary in (0x30, 0x34) and diff == {LLADDR}:  # LL, LLD
        vaddr = (before[rs] + ((op & 0xFFFF) ^ 0x8000) - 0x8000) & M32
        if mame[LLADDR] == vaddr and core[LLADDR] == (vaddr & 0x1FFFFFFF) >> 4:
            return SC_LLADDR
    if RUNG2 and diff == {CAUSE} and (mame[CAUSE] ^ core[CAUSE]) & ~0x30000000 == 0:
        if core[CAUSE] & 0x30000000 == 0 and (mame[CAUSE] >> 2) & 31 != 11:
            return CAUSE_CE
    if RUNG2 and primary in ALIGNED and (core[CAUSE] >> 2) & 31 in (4, 5):
        size = ALIGNED[primary]
        vaddr = (before[rs] + ((op & 0xFFFF) ^ 0x8000) - 0x8000) & M64
        if vaddr & (size - 1) and mame[CAUSE] == before[CAUSE] and mame[EPC] == before[EPC]:
            return MAME_NO_ADE
    if RUNG2 and CAUSE in diff and (mame[CAUSE] ^ core[CAUSE]) == 0x8000:
        rest = diff - {CAUSE}
        mfc0_cause = op >> 21 in (0x200, 0x201) and rd == 13 and rest == {rt}
        if not rest or (mfc0_cause and (mame[rt] ^ core[rt]) & M32 == 0x8000):
            return TIMER_EDGE
    if RUNG2 and op >> 21 in (0x204, 0x205) and rd == 13 and diff == {CAUSE}:
        if (core[CAUSE] ^ before[CAUSE]) & ~0x300 == 0:
            return MAME_CAUSE_WRITE
    if RUNG2 and op >> 21 in (0x200, 0x201) and rd == 15 and diff == {rt}:
        if (mame[rt], core[rt]) == (0xB00, 0xB22):
            return MAME_PRID
    if RUNG2 and diff <= {0, CAUSE} and (mame[CAUSE] ^ core[CAUSE]) & ~0x30000000 == 0:
        refill = (core[CAUSE] >> 2) & 31 in (2, 3) and before[SR] & 0x82 == 0x80
        if refill and (core[0], mame[0]) == (0xFFFFFFFF80000080, 0xFFFFFFFF80000000):
            return XTLB_VECTOR
    if RUNG2 and diff == {CAUSE} and (mame[CAUSE] ^ core[CAUSE]) & ~0xB0000000 == 0:
        if before[SR] & 2 and core[CAUSE] >> 31 == before[CAUSE] >> 31 != mame[CAUSE] >> 31:
            return BD_KEPT
    if RUNG2 and EPC in diff and diff <= {EPC, CAUSE} and core[EPC] == (mame[EPC] - 4) & M64:
        if core[CAUSE] >> 31 and not mame[CAUSE] >> 31:
            if (mame[CAUSE] ^ core[CAUSE]) & ~0xB0000000 == 0:
                return NOT_TAKEN_SLOT
    if RUNG3 and diff == {FPU + 32} and primary == 0x11:
        fcr31 = FPU + 32
        unchanged = (mame[fcr31] ^ before[fcr31]) & FCR31_STATUS == 0
        if unchanged and (core[fcr31] ^ mame[fcr31]) & ~FCR31_STATUS == 0:
            return MAME_NO_FCR31
    if RUNG3 and primary == 0x11 and funct == 7 and (op >> 21) & 31 in (16, 17):  # NEG
        fd, fs, wide = FPU + sa, FPU + (rd if before[SR] >> 26 & 1 else rd & 30), op >> 21 & 1
        mask, sign = (M64, 1 << 63) if wide else (M32, 1 << 31)
        if diff <= {fd, FPU + 32} and before[fs] & mask & ~sign == 0:
            if core[fd] & mask == (before[fs] ^ sign) & mask and mame[fd] & mask == sign:
                return MAME_NEG_ZERO
    if RUNG3 and primary == 0x11 and single_result(op):
        fd = FPU + sa
        rest = diff - {fd, FPU + 32}
        fcr31 = FPU + 32
        if fcr31 in diff and (
            (mame[fcr31] ^ before[fcr31]) & FCR31_STATUS
            or (core[fcr31] ^ mame[fcr31]) & ~FCR31_STATUS
        ):
            rest.add(fcr31)  # not MAME's untouched Cause/Flag bits: leave it unclassified
        if fd in diff and not rest and (core[fd] ^ mame[fd]) & M32 == 0:
            if core[fd] >> 32 == 0 and mame[fd] >> 32 == before[fd] >> 32:
                return MAME_UPPER_WORD
    sc = primary in (0x38, 0x3C)
    if sc and linked and diff == {rt} and (mame[rt], core[rt]) == (0, 1):  # SC, SCD
        return SC_FAILS
    return None


#: The LL/SC differences (OBSERVED, MAME 0.285, krom's LL_LLD_SC_SCD): MAME's LLAddr holds
#: the virtual address and its SC/SCD after an LL fails; the core gives what krom's PNG of
#: the program on hardware shows (LLAddr 0x3C0 for the line at 0x3C00, SC succeeding: rt 1,
#: the word stored) and nemu64-test ll_sc.rs expects (tier 3).
SC_LLADDR = (
    "LL/LLD: MAME's LLAddr holds the virtual address, the core's bits 31-4 of the physical "
    "address (krom's LL_LLD_SC_SCD PNG, nemu64-test ll_sc.rs)"
)
SC_FAILS = (
    "SC/SCD after LL: MAME's fails (rt 0, nothing stored), the core's succeeds as krom's "
    "LL_LLD_SC_SCD PNG shows (rt 1); the core's store is undone so memory follows MAME's"
)


#: Rung 2 (OBSERVED, MAME 0.285): MAME leaves Cause.CE as it was on an exception other than
#: Coprocessor Unusable; the core clears it, as krom's Syscall, Trap, TLB and Unaligned
#: pictures show (CE 3 before, 0 during: TEST ROM) and nemu64-test's address-error
#: expectations (Cause 0x10 with CE preset to 2).
CAUSE_CE = (
    "Cause.CE on an exception other than Coprocessor Unusable: MAME keeps the old CE, the "
    "core clears it (krom's exception pictures, nemu64-test address_error_exception)"
)


#: Rung 2 (OBSERVED, MAME 0.285): MAME's timer is an event; its Cause.IP7 rises a few
#: instructions after its own Count reaches Compare (krom's ExceptionCompareDisabled: Count
#: = Compare at one line, IP7 five lines on). The core sets IP7 when Count (MAME's, an
#: input) reaches Compare (UM 6.3.4), so the two can differ in IP7 alone for a few lines.
TIMER_EDGE = (
    "the timer: Cause.IP7 rises when Count reaches Compare in the core (UM 6.3.4, Count "
    "from MAME), a few instructions later in MAME (its timer is a scheduled event)"
)
#: Rung 2 (OBSERVED, MAME 0.285): an MTC0 to Cause writes more than IP1-IP0 in MAME (all
#: ones read back 0xFFFF03FF); the core writes only IP1-IP0, as UM 6.3.6 says and krom's
#: COP0Cause picture shows (all ones: 0x30000300 under its mask).
MAME_CAUSE_WRITE = (
    "MTC0 Cause: MAME writes more than IP1-IP0, the core only IP1-IP0 (UM 6.3.6, krom's "
    "COP0Cause picture)"
)
#: Rung 2 (OBSERVED, MAME 0.285): MAME's PRId reads 0x0B00; the core gives the retail
#: units' 0x0B22 (krom's COP0Register picture; n64brew; nemu64-test).
MAME_PRID = "PRId: MAME 0x0B00, the core 0x0B22 (krom's COP0Register picture, n64brew)"
#: Loads and stores that raise Address Error when misaligned: primary opcode -> bytes.
ALIGNED = {0x21: 2, 0x23: 4, 0x25: 2, 0x27: 4, 0x37: 8, 0x29: 2, 0x2B: 4, 0x3F: 8}
#: Rung 2 (OBSERVED, MAME 0.285): a misaligned LW/LH/LD/SW/SH/SD raises no Address Error in
#: MAME (it reads the aligned word: krom's ExceptionUnaligned loads 0x3C018000 from
#: 0x80000001); the core takes AdEL/AdES as UM 6.4.7 and krom's pictures show (EPC
#: 0x80001220, Cause 0x10, BadVAddr 0x80000001, Context 0x00400000). After the resync the
#: core's Context and XContext go back to what they were (MAME wrote nothing there).
MAME_NO_ADE = (
    "a misaligned load or store: MAME 0.285 raises no Address Error (it reads the aligned "
    "word), the core does as UM 6.4.7 and krom's ExceptionUnaligned pictures show"
)
#: Rung 2 (OBSERVED, MAME 0.285): a TLB miss with Status.KX set (krom's launcher state) goes
#: to MAME's 32-bit refill vector 0x80000000; the core's goes to the XTLB refill vector
#: 0x80000080 (UM 6.4.8, Table 6-3; krom's TLB pictures: Handler PC 0x80000080).
XTLB_VECTOR = (
    "TLB miss with KX set: MAME takes the 32-bit refill vector (+0x000), the core the XTLB "
    "refill vector (+0x080) as UM Table 6-3 and krom's TLB pictures say"
)
#: Rung 2 (OBSERVED, MAME 0.285): an exception taken with EXL already set clears MAME's
#: Cause.BD; the core keeps BD with EPC (UM Figure 6-14; krom's TLBReadMissNestedDelay
#: picture: Cause 0x80000008 in the nested handler).
BD_KEPT = (
    "an exception with EXL set: MAME clears Cause.BD, the core keeps it with EPC (UM Figure "
    "6-14, krom's ExceptionTLBReadMissNestedDelay picture)"
)

#: era3-28 (OBSERVED, MAME 0.285): an exception in the delay slot of a conditional branch
#: that was not taken: MAME takes it as outside any slot (EPC at the faulting instruction,
#: BD clear), the core sets BD with EPC at the branch (UM 6.3.6; TEST ROM: nemu64-test
#: "Syscall (delay slot)", "Unaligned LW exception (delay slot)", decision 34).
NOT_TAKEN_SLOT = (
    "an exception in a not-taken branch's delay slot: MAME clears Cause.BD and points EPC "
    "at the instruction, the core sets BD with EPC at the branch (decision 34, nemu64-test)"
)


#: Rung 3 (OBSERVED, MAME 0.285): MAME's FPU leaves FCR31's Cause and Flag bits as they were
#: after an operation (krom's CP1ADD: ADD.D of inexact operands, FCR31 0 after it); the core
#: sets them as UM 7.2.4 and Table 8-2 say and krom's FPUCompare pictures show (FCR31
#: 0x00010040 after C.LT.S against a NaN).
FCR31_STATUS = 0x0003F07C
MAME_NO_FCR31 = (
    "FCR31 after an FPU operation: MAME leaves the Cause and Flag bits as they were, the core "
    "sets them (UM 7.2.4, Table 8-2; krom's FPUCompare pictures)"
)


#: Rung 3 (OBSERVED, MAME 0.285): an instruction with a 32-bit result (S or W) leaves the
#: upper word of fd as it was in MAME; the core clears it, as nemu64-test
#: UpperBitsOf32BitOperationFull expects from hardware (TEST ROM; decision 22). krom's
#: programs store the result with SWC1 (the low word), so their pictures cannot tell.
MAME_UPPER_WORD = (
    "a 32-bit FPU result: MAME keeps fd's upper word, the core clears it (nemu64-test "
    "UpperBitsOf32BitOperationFull; decision 22)"
)


#: Rung 3 (OBSERVED, MAME 0.285): NEG of a zero gives -0 in MAME whatever the zero's sign
#: (krom's CP1TIMINGNTSC negates f0 = 0 again and again: MAME's f0 stays -0); the core flips
#: the sign, as nemu64-test NEG.S/NEG.D expect from hardware (-0 -> +0; TEST ROM).
MAME_NEG_ZERO = (
    "NEG of -0: MAME gives -0, the core +0 (the sign flipped, nemu64-test NEG.S/NEG.D rows)"
)


def single_result(op: int) -> bool:
    """A COP1 computational or conversion instruction whose result is 32 bits (S or W)
    and is not MOV.S (which copies all 64 bits): fmt S with a function other than MOV,
    CVT.D, CVT.L and the .L roundings and the compares; CVT.S and CVT.W and the .W
    roundings from any format."""
    fmt, funct = (op >> 21) & 31, op & 63
    if fmt not in (16, 17, 20, 21) or funct >= 0x30:
        return False
    if funct in (0x20, 0x24) or 0x0C <= funct <= 0x0F:  # CVT.S, CVT.W, ROUND..FLOOR.W
        return True
    return fmt == 16 and funct <= 7 and funct != 6


#: Why a trace may end early without a fault of the core's (OBSERVED 2026-12-04, MAME 0.285):
#: MAME's process ends at the DIV (or DDIV) of the most negative value by -1, the one
#: quotient that overflows; the trace stops with that instruction's line.
MAME_DIV_END = (
    "MAME 0.285 ended at a DIV/DDIV of the most negative value by -1 (OBSERVED: its process "
    "stops there; the host's divide overflows); the rest ran on the core alone, not compared"
)


def mame_dies_here(op: int, before: list[int] | None) -> bool:
    """True when ``op``, run from ``before``, is the divide MAME does not survive."""
    if before is None or op >> 26 or op & 63 not in (0x1A, 0x1E):
        return False
    rs, rt = before[(op >> 21) & 31], before[(op >> 16) & 31]
    if op & 63 == 0x1A:
        return sext32(rs) == 0xFFFFFFFF80000000 and sext32(rt) == M64
    return rs == 0x8000000000000000 and rt == M64


# -- the lockstep --------------------------------------------------------------------------


def core_values(core: VR4300) -> list[int]:
    cp0 = core.cp0
    values = [
        core.pc, *core.gpr[1:], core.hi, core.lo,
        cp0[12] & M32, cp0[17] & M32, cp0[14],
    ]  # fmt: skip
    if RUNG2:
        # BadVAddr and EntryHi as MAME prints them, bits 31-0 (OBSERVED: its 64-bit CP0
        # registers print as 32-bit values, as EPC does); Count and Random not compared
        values += [cp0[13], sext32(cp0[8]), sext32(cp0[10])]
        values += [cp0[0], cp0[5], cp0[2], cp0[3], cp0[6], cp0[11], cp0[9], cp0[1]]
    if RUNG3:
        values += [*core.fpr, core.fcr31]
    return values


def mame_values(line: list[int]) -> list[int]:
    """MAME's line in the core's terms: the PC and EPC sign-extended (MAME prints 32-bit
    addresses; OBSERVED), SR and LLAddr as 32-bit registers."""
    values = line[:]
    values[0] = sext32(line[0])
    values[EPC] = sext32(line[EPC])
    if RUNG2:
        values[BADVADDR] = sext32(line[BADVADDR])
        values[ENTRYHI] = sext32(line[ENTRYHI])
    return values


def take(core: VR4300, line: list[int]) -> None:
    """Load MAME's state into the core (the handover, or a resync)."""
    core.pc = sext32(line[0])
    core.gpr[1:] = line[1:32]
    core.hi, core.lo = line[HI], line[LO]
    core.cp0[12], core.cp0[17], core.cp0[14] = line[SR], line[LLADDR], sext32(line[EPC])
    core.delay_target = -1
    if RUNG2:
        for field, number in CP0_OF.items():
            core.cp0[number] = line[field]
        core.cp0[8], core.cp0[10] = sext32(line[BADVADDR]), sext32(line[ENTRYHI])
    if RUNG3:
        core.fpr[:] = line[FPU : FPU + 32]
        core.fcr31 = line[FPU + 32]


class Lockstep:
    def __init__(self, rom: Path, lines, loop: int, iterations: int) -> None:
        data, entry = read_rom(rom)
        self.harness = Harness(data, entry, serve=self.serve)
        self.core = VR4300(self.harness)
        # kseg0 uncached (Config.K0 = 010) from rung 4 on: this lockstep compares registers
        # with MAME, which models no cache contents; uncached, the harness's RDRAM stays the
        # core's memory, so SC's undo and the instruction words read here see what the core
        # sees. The caches have their own judges (tests/test_cache.py, nemu64-test's cache
        # group through n64-python). A program that writes Config takes its own K0.
        self.core.cp0[16] = (self.core.cp0[16] & ~7) | 2
        self.lines = lines
        self.loop = loop
        self.iterations = iterations
        self.op = 0
        self.next: list[int] | None = None
        self.unserved: Counter = Counter()
        self.alone_line = -1
        self.undo: tuple[int, bytes] | None = None
        self.adopted: set[int] = set()  # CP0 registers taken from MAME at their first read
        self.inputs: Counter = Counter()  # rung 2's inputs from MAME, by kind
        if RUNG2:
            self.core._tick_count = lambda ticks, start=-1: None  # Count follows MAME (use_rung2)

    def serve(self, paddr: int, size: int) -> int | None:
        """MAME's value for the load now running: its rt on the next line."""
        if self.alone_line >= 0 and paddr == VI_V_CURRENT:
            # The core alone (after MAME ended): a stand-in VI half-line that steps by
            # one each read, so the program's WaitScanline loops end. Not the VI's timing.
            self.alone_line = (self.alone_line + 1) % 0x20E
            return self.alone_line
        size_of = LOADS.get(self.op >> 26)
        rt = (self.op >> 16) & 31
        if size_of is None or rt == 0 or self.next is None:
            self.unserved["not a plain load to a register, or the trace's end"] += 1
            return None
        return self.next[rt] & ((1 << (8 * size)) - 1)

    def run(self, show: int, resync: bool, recorder: Recorder | None, limit: int | None):
        core = self.core
        lines = iter(self.lines)
        line = next(lines, None)
        if line is None:
            raise SystemExit("the trace is empty")
        take(core, line)
        compared = arrivals = 0
        divergences: list[tuple] = []
        reasons: Counter = Counter()
        before: list[int] | None = None
        previous_op = 0
        linked = False
        reached = False
        stopped = ""
        while line is not None:
            if recorder is not None:
                recorder.add(line)
            mame = mame_values(line)
            ours = core_values(core)
            if ours[:COMPARED] != mame[:COMPARED]:
                diffs = [
                    (NAMES[i], ours[i], mame[i]) for i in range(COMPARED) if ours[i] != mame[i]
                ]
                reason = classify(previous_op, before, mame, ours, linked) if before else None
                divergences.append((compared, line[0], previous_op, diffs, reason))
                reasons[reason or "UNCLASSIFIED"] += 1
                if len(divergences) <= show:
                    where = before[0] if before else 0
                    print(
                        f"line {compared + 1}: after {where:08X} {disassemble(previous_op, where)}"
                    )
                    for name, a, b in diffs:
                        print(f"    {name:6} core {a:016X}  MAME {b:016X}")
                    if reason:
                        print(f"    classified: {reason}")
                if not resync:
                    stopped = "first divergence"
                    break
                take(core, line)
                if reason == MAME_NO_ADE:
                    core.cp0[4], core.cp0[20] = self.contexts
                if reason == SC_FAILS and self.undo is not None:
                    offset, data = self.undo  # MAME did not store: neither does the core
                    self.harness.ram[offset : offset + len(data)] = data
            compared += 1
            if line[0] == self.loop:
                arrivals += 1
                if arrivals > self.iterations:
                    reached = True
                    break
            if limit is not None and compared >= limit:
                stopped = "--limit"
                break
            self.next = next(lines, None)
            # The word about to run (for serve() and the classification), read from RDRAM
            # without a bus request: the programs run from kseg0 RDRAM.
            address = core.pc & 0x1FFFFFFC
            self.op = int.from_bytes(self.harness.ram[address : address + 4], "big")
            before = mame
            previous_op = self.op
            self.undo = None
            if self.op >> 26 in (0x30, 0x34):  # LL, LLD
                linked = True
            elif self.op == 0x42000018:  # ERET
                linked = False
            if self.op >> 26 in (0x38, 0x3C):  # SC, SCD: keep the bytes they may store
                size = 4 if self.op >> 26 == 0x38 else 8
                base = core.gpr[(self.op >> 21) & 31] + ((self.op & 0xFFFF) ^ 0x8000) - 0x8000
                offset = base & 0x7FFFFF & -size
                self.undo = (offset, bytes(self.harness.ram[offset : offset + size]))
            if RUNG2:
                self._rung2_inputs(line)
                self.contexts = core.cp0[4], core.cp0[20]
            try:
                core.step()
            except NotImplementedError as error:
                stopped = f"the core stopped at line {compared}: {error}"
                break
            if RUNG2 and self.next is not None:
                self._rung2_reads()
                self._rung2_interrupt()
            line = self.next
        self.mame_ended = ""
        self.alone = 0
        if line is None and not stopped:
            stopped = "the trace ended before the final loop"
            if mame_dies_here(self.op, before):
                # The rest of the program runs on the core alone, not compared: it must
                # reach the final loop without stopping. Its verdicts on screen are krom's
                # photos' to judge (era3-12).
                self.mame_ended = MAME_DIV_END
                reached, stopped = self._run_alone()
        return compared, divergences, reasons, reached, arrivals, stopped

    #: CP0 registers MAME 0.285 has no symbol for (use_rung2).
    UNSEEN = (4, 16, 18, 19, 20, 26, 27, 28, 29, 30)

    def _rung2_inputs(self, line: list[int]) -> None:
        """Before an instruction: Count to MAME's (through the core's timer) and the pins."""
        core = self.core
        delta = (line[COUNT] - core.cp0[9]) & M32
        if delta:
            VR4300._tick_count(core, delta)
        core.set_interrupt_pins((line[CAUSE] >> 10) & 0x1F)

    def _rung2_interrupt(self) -> None:
        """After an instruction: when MAME's next line is an interrupt taken at the core's
        new PC, give the core that line's Count and pins and let it take the boundary.

        MAME schedules its interrupts as events: its Count and Cause show the timer or a
        pin only on the line where it has already taken the interrupt (OBSERVED: Count
        steps from Compare - 1 to Compare + 3 across the entry), and its trace has no line
        for the entry itself. The core's own logic (IP7 at Compare, the masks, the entry)
        then decides whether it takes it (counted as an input)."""
        core, nxt = self.core, self.next
        # the pins after the instruction, as MAME's board drives them (an MI register
        # write changes Int0 within the instruction that makes it)
        core.set_interrupt_pins((nxt[CAUSE] >> 10) & 0x1F)
        if nxt[CAUSE] & 0x8000 and not core.cp0[13] & 0x8000:
            # IP7 rises on MAME's next line: its Count there is the timer's (as above)
            self._rung2_inputs(nxt)
            self.inputs["the timer: Count from MAME's line where IP7 rises"] += 1
        if (
            (nxt[CAUSE] >> 2) & 31 == 0
            and sext32(nxt[EPC]) == core.pc
            and sext32(nxt[0]) in (0xFFFFFFFF80000180, 0xFFFFFFFFBFC00380)
        ):
            self._rung2_inputs(nxt)
            status = core.cp0[12]
            if core.cp0[13] & status & 0xFF00 and status & 7 == 1:
                core.step()  # the boundary: the core takes the interrupt itself
                self.inputs["an interrupt: Count and the pins from MAME's entry line"] += 1

    def _rung2_reads(self) -> None:
        """After an MFC0/DMFC0: Random and Count served from MAME (its Count moves within an
        instruction by its own cycles); an unseen register adopted."""
        op = self.op
        if op >> 21 not in (0x200, 0x201):  # MFC0, DMFC0
            return
        core, rt, rd = self.core, (op >> 16) & 31, (op >> 11) & 31
        if rt == 0:
            return
        theirs = self.next[rt]
        if rd in (1, 9):
            if core.gpr[rt] != theirs:
                core.gpr[rt] = theirs
                self.inputs[f"MFC0 {'Random' if rd == 1 else 'Count'} served from MAME"] += 1
        elif rd in self.UNSEEN and rd not in self.adopted:
            self.adopted.add(rd)
            if core.gpr[rt] != theirs:
                core.cp0[rd] = theirs if op >> 21 == 0x201 else theirs & M32
                if rd in (4, 20, 30):  # 64-bit registers read by MFC0: keep the extension
                    core.cp0[rd] = theirs
                core.gpr[rt] = theirs
                self.inputs[f"CP0 register {rd} taken from MAME at its first read"] += 1

    def _run_alone(self, limit: int = 20_000_000) -> tuple[bool, str]:
        core = self.core
        self.next = None
        self.alone_line = 0
        while self.alone < limit:
            if core.pc & M32 == self.loop:
                return True, ""
            address = core.pc & 0x1FFFFFFC
            self.op = int.from_bytes(self.harness.ram[address : address + 4], "big")
            try:
                core.step()
            except NotImplementedError as error:
                return False, f"the core alone stopped: {error}"
            self.alone += 1
        return False, "the core alone did not reach the final loop"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("rom", type=Path)
    parser.add_argument("--trace", type=Path, help="replay a recording (.zst) made with --record")
    parser.add_argument("--mame-log", type=Path, help="read a plain error.log of mame_trace.py")
    parser.add_argument("--live", action="store_true", help="run MAME now (MAME_ROMPATH)")
    parser.add_argument("--record", type=Path, help="with --live: keep the compared lines (.zst)")
    parser.add_argument("--work", type=Path, help="MAME's working directory for --live")
    parser.add_argument("--frames", type=int, default=600, help="MAME's frame limit (--live)")
    parser.add_argument("--seconds", type=int, default=12, help="MAME's -seconds_to_run")
    parser.add_argument("--loop", type=lambda s: int(s, 16), help="the final loop's address")
    parser.add_argument(
        "--iterations", type=int, default=0, help="whole loop iterations compared (0: to its start)"
    )
    parser.add_argument("--resync", action="store_true", help="take MAME's state and go on")
    parser.add_argument(
        "--rung2", action="store_true", help="compare MAME's other CP0 fields (use_rung2)"
    )
    parser.add_argument(
        "--launcher", action="store_true", help="--live: MAME gets krom's launcher state"
    )
    parser.add_argument(
        "--rung3", action="store_true", help="compare the FPRs and FCR31 too (use_rung3)"
    )
    parser.add_argument("--show", type=int, default=5, help="divergences to print")
    parser.add_argument("--limit", type=int, help="stop after this many lines")
    args = parser.parse_args()
    if sum((args.live, args.trace is not None, args.mame_log is not None)) != 1:
        parser.error("give one of --live, --trace, --mame-log")
    if args.rung2:
        use_rung2()
    if args.rung3:
        use_rung3()
    data, entry = read_rom(args.rom)
    loop = args.loop
    if loop is None:
        candidates = final_loop(data, entry)
        if not candidates:
            raise SystemExit("no final loop found: give --loop")
        loop = candidates[0]
    if args.live:
        if not os.environ.get("MAME_ROMPATH"):
            raise SystemExit("set MAME_ROMPATH to the folder holding MAME's n64.zip")
        work = args.work or ROOT / "tests" / "mame_traces" / f"live-{args.rom.stem}-{os.getpid()}"
        lines = live(
            args.rom, work, args.frames, args.seconds, args.rung2, args.launcher, args.rung3
        )
    elif args.mame_log:
        lines = parse_mame(args.mame_log.open(encoding="latin-1"))
    else:
        lines = replay(args.trace)
    recorder = Recorder(args.record) if args.record else None
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    run = Lockstep(args.rom, lines, loop, args.iterations)
    try:
        compared, divergences, reasons, reached, arrivals, stopped = run.run(
            args.show, args.resync, recorder, args.limit
        )
    finally:
        if recorder is not None:
            recorder.close()
        if args.live:
            lines.close()
    harness = run.harness
    print(f"ROM {args.rom.name}: entry {entry:08X}, final loop {loop:08X}")
    reads = ", ".join(f"{r} {how} {n}" for (r, how), n in sorted(harness.reads.items()))
    writes = ", ".join(f"{r} {n}" for r, n in sorted(harness.writes.items()))
    print(f"outside RDRAM: reads {reads or 'none'}; writes {writes or 'none'}")
    for reason, n in run.unserved.items():
        print(f"    unserved: {n} x {reason}")
    for kind, n in run.inputs.items():
        print(f"    input: {n} x {kind}")
    unclassified = reasons.pop("UNCLASSIFIED", 0)
    for reason, n in reasons.most_common():
        print(f"    classified x {n}: {reason}")
    if args.resync and divergences:
        kinds = Counter(
            (disassemble(op, 0).split()[0], tuple(d[0] for d in diffs))
            for _, _, op, diffs, reason in divergences
            if reason is None
        )
        for (mnemonic, names), n in kinds.most_common(10):
            print(f"    unclassified: {mnemonic} {' '.join(names)} x {n}")
    if run.mame_ended:
        print(f"    {run.mame_ended}: {run.alone} instructions")
    status = "reached" if reached else f"NOT reached ({stopped})"
    print(
        f"lockstep: {compared} lines compared; {len(divergences)} divergences "
        f"({len(divergences) - unclassified} classified, {unclassified} unclassified); "
        f"final loop {status} after {arrivals} arrivals"
    )
    return 0 if reached and unclassified == 0 and (args.resync or not divergences) else 1


if __name__ == "__main__":
    sys.exit(main())
