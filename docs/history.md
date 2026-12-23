<!-- SPDX-License-Identifier: MIT -->
# History: each rung as it was reached

> **History.** This was the "History" section of README.md, and below it the README's status
> block, until 2026-12-22: moved here whole and kept as written (only link targets changed,
> to start from this folder). The current state is in [status.md](status.md) and the
> [README](../README.md); where they differ, they are right.

Each rung as it was reached; the counts are those of the day, kept as measured.

**Rung 0 (2026-12-04):** the decode table generated from UM Figures 16-1 and 17-3; a
disassembler printing MAME's text; the handler lint
([docs/handler-subset.md](handler-subset.md)).

**Rung 1 (2026-12-04):** the whole integer ISA (32- and 64-bit arithmetic, logic, shifts,
multiply and divide, branches with delay slots and likely forms, traps, aligned and
unaligned loads and stores, LL/SC) in the declared handler subset, with the N64's observed
deviations (SRA/SRAV, MULT/DIV inputs) taken from n64brew; its gate runs each of krom's 45
CPUTest/CPU programs in register lockstep with MAME 0.285, and through n64-python's M1
Dillon's 26 ROMs pass and 44 of krom's 45 match their pictures' verdicts (the timing
program waits for the caches).

**Rung 2 (2026-12-04):** CP0 (every register's writable bits and side effects), the
32-entry TLB and the 32- and 64-bit segments, exception entry with its vectors, interrupts,
NMI and soft reset; krom's CPUTest/CP0 and CPUTest/Exceptions programs run through
n64-python's board (17 of 19 show their pictures' verdicts; one waits for the caches, one
for the board's VI) and in register lockstep with MAME, every difference classified
(krom's pictures side with the core in each class).

**Rung 3 (2026-12-04):** the FPU (CP1) over an integer soft-float: every instruction of
UM chapter 17, the four rounding modes, the VR4300's unimplemented-operation traps, the
FR = 0 register pairing; krom's 46 CPUTest/CP1 programs run through n64-python's board (45
match their pictures pixel for pixel; the timing program waits for rung 5) and in register
lockstep with MAME with the FPU registers compared.

**nemu64-test (2026-12-07):** its whole base build runs through n64-python's board: its
rung-2 and rung-3 groups pass but for the cache rows (rung 4), Status.RE and FCR0 (two
tier-3 sources disagree); ten rules it found are fixed (decisions 33-42).

**Rung 4 (2026-12-08):** the 16 KB I-cache and 8 KB write-back D-cache with every CACHE
operation as nemu64-test's console runs show them (the D-cache's dirty bit is its own bit;
Create_Dirty_Exclusive does not set it), CACHE's address checks, the four-entry write
buffer, a miss's stall from the manual's tables, and Random's reset two instructions after
a write to Wired: through n64-python's board nemu64-test's `cache` group passes 47 / 47,
`cop0` 38 / 38, the base build 1032 / 1040, and its Timing build runs to its end. A private
remote was created (decision 6).

**Rung 5 (2026-12-08):** the pipeline's time as stall rules: the multiply/divide unit
stalling the whole pipeline, the load interlock with the N64's raw-field reading, the FPU's
times with their trivial cases and its own interlock, a nullified slot's PCycle, an
exception's entry, Count's phase after a write; nemu64-test's Timing build passes 22 / 26
through n64-python's board, the four left being the board's memory costs, then 26 / 26
with n64-python's M6 and an uncached read's miss stall (decision 61).

**Decision 62 (2026-12-13):** a write to Count swallows its first two increments
(nemu64-test `CountHazards`), found downstream by libdragon's `test_ticks` through
n64-python's board and fixed here first.

## The README's status block as it stood on 2026-12-22

A readable, pure-Python **NEC VR4300** core, and the family's specification of it: the
64-bit MIPS III CPU of the Nintendo 64 (93.75 MHz), with its system control coprocessor
(CP0: the TLB and exceptions), its floating-point unit (CP1), its 16 KB instruction and
8 KB data caches, its write buffer and its pipeline's time. Its board is
[n64-python](https://github.com/alewman/n64-python), which pins it; the iQue Player and the
64DD are the same CPU. The Rust tiers are built:
[vr4300-rust](https://github.com/alewman/vr4300-rust) transcribes this core line by line,
identical at every SysAD request, and
[vr4300-rust-fast](https://github.com/alewman/vr4300-rust-fast) is its speed tier, every
request and time unchanged; both carry `0a07110` (decision 62, 2026-12-13).

**Status (2026-12-13): rungs 0 to 5 pass; rung 6 (the CP0 hazards) is not started**
([docs/status.md](status.md)):

- **0**, the decode table generated from the manual's opcode figures (UM Figures 16-1 and
  17-3) and a disassembler that prints MAME's text (35,623,888 / 35,623,888 lines);
- **1**, the whole integer ISA with the N64's deviations (SRA/SRAV, the MULT/DIV inputs:
  n64brew);
- **2**, CP0, the 32-entry TLB, the 32- and 64-bit segments, exceptions, interrupts, NMI and
  soft reset ([docs/cp0-tlb.md](cp0-tlb.md));
- **3**, the FPU over an integer soft-float, no host float in the semantics
  ([docs/fpu.md](fpu.md));
- **4**, the I- and D-caches with every CACHE operation, the four-entry write buffer and
  Random's reset after Wired ([docs/caches.md](caches.md));
- **5**, the pipeline's time as stall rules: the multiply/divide stalls, the load interlock
  on raw fields, the FPU's times and interlock, exception entry, Count's phase after a
  write (the first two increments swallowed: decision 62), an uncached read's miss stall
  ([docs/timing.md](timing.md)).

Its judges: krom's CPUTest programs in register lockstep with MAME 0.285, CPU **45 / 45**,
CP0 **2 / 2**, Exceptions **17 / 17**, CP1 **46 / 46** to their final loops, every
difference classified. Through n64-python's board, the cartridge's own IPL3 running on this
core: Dillon's n64-tests **26 / 26**; krom's pictures CPU **44 / 45**, CP0 **2 / 2**,
Exceptions **17 / 17**, CP1 **45 / 46** (the two TIMINGNTSC programs count within
0.14-1.72 % of their author's console, never exactly); nemu64-test's base build
**1032 / 1040** (left: FCR0, where two sources disagree, and Status.RE, not modelled) and its
Timing build **26 / 26** with the board's memory time. Its `cycle` build is 0 / 12, every
failure a stage-level corner classified for rung 6. Unit tests: **2238** on CPython and
PyPy (two of them skip until the MAME recordings are made); seeded one-line faults
**96 / 96** caught.

**Evidence.** Each rule carries its evidence tag (MEASURED, DIE, TEST ROM, DOC, OBSERVED,
FITTED, HYPOTHESIS; [docs/decisions.md](decisions.md)). The test ROMs' expectations,
from their authors' consoles, are the judges; MAME is a detector run as a program, so
"agrees with MAME" is fidelity to a detector, not hardware accuracy.
