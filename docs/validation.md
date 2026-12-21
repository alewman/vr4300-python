<!-- SPDX-License-Identifier: MIT -->
# Validation: the oracles and the rung ladder

Tiers (Phase 0 rules): 1 hardware-captured > 2 manufacturer documents > 3 community documents
and tests that pass on real hardware > 4 HDL reimplementations > 5 emulators. A low tier is
a **detector**, never a **judge**.

**There is no tier-1 oracle for the VR4300 that we hold.** No die netlist or trace exists
(n64brew shows a die *photograph*, not a model); we have no console. The strongest judges
are tier-3 self-checking test ROMs written and run on real units by their authors; we
trust their verdicts as theirs.

## The oracles

| Oracle | Tier | Licence | Pin | Decides | Cannot decide |
| --- | --- | --- | --- | --- | --- |
| NEC VR4300 User's Manual U10504EJ7V0UMJ1 | 2 | NEC, all rights reserved: facts only, cite page | SHA-256 `bcf8fd85...` | semantics, encodings, interlock rules, documented cycle counts | the N64 deviations (SRA, MULT inputs, imprecise LDI), undefined cases, CP0 hazards on this part |
| MIPS R4000/R4400 User's Manual, 2nd ed. | 2 | MIPS, all rights reserved: facts only | SHA-256 `075775a6...` | the architecture (TLB, exceptions, 64-bit modes) | anything pipeline- or cache-specific (8-stage part, secondary cache) |
| n64brew wiki: VR4300, COP1, MIPS III instructions | 3 | CC BY-SA 4.0: facts only | revisions in `scripts/pinned_wiki.json` | the deviations it reports, the FPU special cases (rung 3: the qNaN pattern, half mode) | its own uncited claims stay HYPOTHESIS until a test ROM agrees |
| nemu64-test (thelemmy) and its predecessor n64-systemtest (lemmy-64) | 3 | MIT: code OK with notice | `9a8b9f7`, `196f542` | 1,125 listed tests: arithmetic 396, RSP 243, COP1 88, cache 53, TLB 46+11, COP0 44, exceptions, traps, timing 18; self-checking verdicts | only what its author measured; must be **built** (cargo + nust64): not built tonight |
| krom's N64 tests (PeterLemon/N64: CPUTest/CPU, CP0, CP1, Exceptions) | 3 | Unlicense | `7085543` | per-instruction results on screen, hardware photos (PNG) beside many | timing; verdict by picture compare, so a renderer is needed (or a RAM-result read) |
| Dillon's n64-tests (26 per-instruction ROMs) | 3 | none stated: run only | release zip SHA-256 `28ee0af7...` | ALU results; a pass/fail convention ("young emulators") | everything else |
| N64-Cache-Emulation-Tests (Mr-Wiseguy) | 3 | none stated: closed box, never fetched here (pin dropped 2026-12-21; to be built and run from emu-tools-gpl) | `149b01d` (upstream, for the record) | whether caches are modelled | cycle costs |
| bigbass1997/n64-tests | 3 | BSD-2-Clause | `68e4a9f` | SI and timing probes | |
| cen64 `vr4300/` | 5 | BSD-3-Clause | `e0641c8` | a stage-by-stage comparator | nothing on its own |
| ares `ares/n64/cpu/` | 5 | ISC | `6e67c8b` | a comparator (interpreter + recompiler) | nothing on its own |
| MAME 0.285 `n64` (mips3 core) | 5 | GPL-2.0+/BSD-3 mix: closed box, run only | `/usr/games/mame` | register state per instruction of real code (mame-oracle.md) | timing: it charges **1 cycle per instruction** (measured: 1,000,000 traced instructions = 1,000,000 cycles) |
| MiSTer N64 core (Robert Peip) | 4 | GPL-3.0: closed box | not pinned | a hardware-style reimplementation to run | the source is never opened |
| mupen64plus, simple64, gopher64, Project64, Dillonb/n64 (dgb-n64), r64emu | 5 | GPL (mupen64plus GPL-2.0, gopher64 GPL-3.0, r64emu GPL-3.0); dgb-n64 no licence file | not pinned | nothing tonight: closed boxes only, never read | |

Why nemu64-test is the centre: it is MIT (so its tests may even be cited line by line with
notice), self-checking (no picture comparison), and covers the corners the manual does
not (reserved CP0 registers, the COP2 behaviour, the hazards). Its author's expectations
are tier 3: they say "on hardware"; we did not see the runs.

## The rung ladder (proposed; each rung has an exit test)

| Rung | Content | Exit test (judge) |
| --- | --- | --- |
| 0 | decode table generated from UM Figure 16-1; registers; a bus interface; a pure-functional harness | every encoding of the figure decodes to its row; reserved rows raise RI or are phi as the figure says |
| 1 | integer ISA, 32- and 64-bit, delay slots, likely branches, LL/SC, unaligned loads, the N64 deviations | Dillon's 26 ROMs pass; krom CPUTest/CPU all match their photos (through the board or a minimal frame-buffer reader); MAME register lockstep over krom's ADD..XOR runs from the entry point |
| 2 | CP0, exceptions, interrupts, TLB | krom CP0 and Exceptions (era3-26: board and MAME lockstep, "Rung 2 results"); nemu64-test `cop0`, `tlb`, `tlb64`, `exception_instructions`, `traps`, `overflow_exception`, `address_error_exception`, `privilege`, `cop_unusable` (era3-28: its libdragon IPL3 needs `SWC1`, rung 3) |
| 3 | CP1 | krom CP1 (era3-27: board and MAME lockstep, "Rung 3 results"); nemu64-test `cop1` (88) (era3-28) |
| 4 | caches and the write buffer, CACHE ops | nemu64-test `cache` (47 in its base build), `cop0`'s cache rows, `address_error_exception`'s two CACHE rows (2026-12-08: "Rung 4 results"); N64-Cache-Emulation-Tests owed (no prebuilt ROM, no licence: it would need a MIPS GCC from emu-tools-gpl to build and run as a black box) |
| 5 | timing: interlocks, multiply/divide, FPU latency, exceptions' cost, cache-miss costs with a fixed-latency bus | nemu64-test `timing` (18) and the `cycle`/`timing` feature builds; UM chapter 4 figures reproduced |
| 6 | CP0 hazards | nemu64-test `cop0hazard` feature build |

Rungs 1-6 need a minimal board (RDRAM, a PI that serves the ROM, the MI interrupt, a
frame-buffer reader or the test ROM's result in RAM): that is n64-python's M1, so the core
and the board's M1 are built together, as sh2-python and sega32x-python were.

Rung 1 was split (era3-05, 2026-12-04): the **core-side judges** here, the **board-side
judges** (Dillon's 26 ROMs, krom's photos through a frame-buffer reader) in era3-12 with
n64-python's M1. The core side needs no board: `validation/harness.py` is flat RDRAM
with the program where IPL3 puts it, and every other access logged.

## Rung 1 results (core side)

The judge here is MAME (tier 5, a detector): `validation/compare_regs.py` compares the
core's PC, GPRs, HI, LO and CP0 SR, LLAddr and EPC with MAME's before every instruction
of each of krom's 45 CPUTest/CPU programs, from the instruction after the cartridge entry
to the program's final loop. Counts per ROM are in [status.md](status.md). Where the core
and MAME differ, each difference is classified with the evidence that decides it; in every
class so far a tier-3 source sides with the core, and none of them is a hardware run we
saw:

| Class | MAME 0.285 (OBSERVED) | The core, and why |
| --- | --- | --- |
| divide by zero (DIV, DIVU, DDIV, DDIVU) | HI and LO unchanged | LO = -1 (or +1 for a negative signed dividend), HI = the dividend: nemu64-test div.rs's expectations and krom's CPUDIV/DIVU/DDIV/DDIVU PNGs (PASS on every case); HYPOTHESIS until nemu64-test runs here |
| DIV/DDIV of the most negative value by -1 | the MAME process ends there | LO = that value, HI = 0 (krom's PNGs, nemu64-test); the rest of the program then runs on the core alone, uncompared, to its final loop |
| LL/LLD: LLAddr | the virtual address | bits 31-4 of the physical address (krom's LL_LLD_SC_SCD PNG: 0x3C0; nemu64-test ll_sc.rs) |
| SC/SCD after LL | fails (rt 0, no store) | succeeds (rt 1, stored), as the PNG shows; the harness undoes the core's store so memory keeps following MAME |

What the lockstep cannot see: the N64 deviations (SRA/SRAV from 64 bits, MULT/DIV's
35-bit second operand) are not exercised by krom's programs, which load sign-extended
words; the unit tests carry them (n64brew, nemu64-test vectors). Timing is not compared
(MAME charges one cycle per instruction), nor the caches (rung 4).

## Rung 2 results

Two judges, both over krom's CPUTest/CP0 (2 programs) and CPUTest/Exceptions (17):

**Through n64-python's board** (a detached worktree of n64-python `65f65be`, branch
`krom-cp0`, with this core on `PYTHONPATH`; `validation/run_krom.py --folder CP0` or `--folder Exceptions`
there): the cartridge's own 6102 IPL3 on this core, then the program, its verdicts read
from the frame buffer and compared with krom's pictures (the PASS/FAIL words in order;
COP0Register by where the words sit, its lines carry live register values). These
programs judge CP0 values "before" anything happens, and their pictures show the state
the author's launcher left at the entry (Status 0x241000E0 with SR set, Cause 0xB000007C,
EPC/ErrorEPC/BadVAddr all ones, Context 0x007FFFF0, EntryHi 0xDEF5E0AB): the runner
applies that state at the entry point (decision 14), a test-harness input named as such.
The board branch also wires the MI's line to Int0 and gives the functional IPL1 its
Config write (0x0006E463, DOC: n64brew Initial Program Load; found by COP0Register).

**MAME 0.285 register lockstep** (`validation/run_cputest.py --folder CP0` or `--folder Exceptions`,
`compare_regs.py --rung2`): as rung 1, plus Cause, BadVAddr, EntryHi, Index, PageMask,
EntryLo0/1, Wired and Compare compared before every instruction; MAME given the same
launcher state at its entry breakpoint (`mame_trace.py --launcher`). Inputs from MAME,
counted: Count (MAME's cycles, not the hardware's; the core's own timer sets IP7 from
MAME's Count), the interrupt pins (Cause IP6-2, the board's, after every instruction),
MFC0 of Count and Random (MAME keeps no Random), and the CP0 registers MAME has no symbol
for, taken at their first read. MAME's interrupts are scheduled events with no trace line
of their own: when MAME's next line is an interrupt entry at the core's PC, the core is
given that line's Count and pins and takes the boundary itself (its own IP7, masks and
entry decide); where IP7 rises on MAME's next line, the core gets that line's Count.

| Class | MAME 0.285 (OBSERVED) | The core, and why |
| --- | --- | --- |
| Cause.CE on an exception other than Coprocessor Unusable | keeps the old CE (3, the launcher's) | clears it: krom's pictures (CE 3 before, 0 during), nemu64-test address_error_exception |
| TLB miss with Status.KX set | the 32-bit refill vector, 0x80000000 | the XTLB refill vector, 0x80000080: UM Table 6-3, krom's TLB pictures (Handler PC 0x80000080) |
| an exception taken with EXL set | clears Cause.BD | keeps BD with EPC: UM Figure 6-14, krom's TLBReadMissNestedDelay (Cause 0x80000008 nested) |
| a misaligned LW/LH/LD/SW/SH/SD | no exception; reads the aligned word | Address Error (AdEL/AdES): UM 6.4.7, krom's ExceptionUnaligned pictures (EPC, Cause 0x10, BadVAddr, Context 0x00400000) |
| MTC0 Cause | writes more than IP1-IP0 (all ones read back 0xFFFF03FF) | only IP1-IP0: UM 6.3.6, krom's COP0Cause picture |
| PRId | 0x0B00 | 0x0B22: krom's COP0Register picture, n64brew (retail units), nemu64-test |
| the timer's edge | Cause.IP7 rises a few instructions after its own Count reaches Compare (its timer is a scheduled event) | IP7 when Count (MAME's, an input) reaches Compare: UM 6.3.4; a MAME timing artefact either way |

As at rung 1, every class is one where a tier-3 source sides with the core; none is a
hardware run we saw. Counts per ROM are in [status.md](status.md).

## Rung 3 results

Two judges over krom's CPUTest/CP1 (the brief's 15 programs: 13 single programs, the C
folder's 16 conditions and its FPUCompare matrix of 16 more, and CP1TIMINGNTSC: 46 ROMs).

**Through n64-python's board** (a worktree of n64-python branch `krom-cp1`, from `krom-cp0`
`1262b97`, with this core on `PYTHONPATH`; `validation/run_krom.py --folder CP1` there,
`KROM_N64` pointing at this repository's `reference/src/krom-n64`): the cartridge's own
6102 IPL3 on this core (Status 0x34000000 at the entry: CU1 and FR set), then the program.
The PASS/FAIL programs are judged as rung 1's (no red result cell, the picture's verdict
text); COP1FullMode and the 16 FPUCompare programs print tables of values (FCR31 after each
compare, coloured by C), so their verdict is the whole screen against the picture. No
launcher state is applied (these programs judge no CP0 value).

**MAME 0.285 register lockstep** (`validation/run_cputest.py --folder CP1 -- --resync`,
`compare_regs.py --rung3`, `mame_trace.py --cp1`): rung 1's fields plus FPR0-FPR31 (as
64-bit patterns) and FCR31 (MAME's `CCR31`) before every instruction, from the cartridge
entry to the final loop. MAME's FPU runs on its host's floats: a detector.

| Class | MAME 0.285 (OBSERVED) | The core, and why |
| --- | --- | --- |
| FCR31 after an FPU operation | leaves the Cause and Flag bits as they were (an inexact ADD.D, a compare against a NaN: FCR31 unchanged but C) | sets them: UM 7.2.4, Table 8-2; krom's FPUCompare pictures show 0x00010040 (V cause and flag) after C.LT.S against 0x7FBFFFFF, and the board's screens match them pixel for pixel |
| a 32-bit result (S or W) | keeps fd's upper word | clears it: nemu64-test UpperBitsOf32BitOperationFull (decision 22); krom's programs store the low word (SWC1), so their pictures cannot tell |
| NEG.fmt of -0 | gives -0 (CP1TIMINGNTSC negates f0 = 0 in a loop: MAME's f0 stays -0) | +0, the sign flipped: nemu64-test NEG.S/NEG.D rows (-0 -> 0) |

All three are differences in state krom's PASS/FAIL programs do not print; in the first
the FPUCompare pictures side with the core. CP1TIMINGNTSC is classified with rung 5 on the
board (instructions per VI line: the I-cache, the board's bus costs and the FPU latencies),
as CPUTIMINGNTSC was at rung 1; in the lockstep it runs as a register program (its VI
reads served from MAME): 128,025,001 lines, about 90 minutes live.

## Rung 4 results

The judge is nemu64-test (tier 3) through n64-python's board (`validation/run_nemu64.py`
there, this core on `PYTHONPATH`, then pinned), with the rules restated as unit tests in
`tests/test_cache.py`; counts in [status.md](status.md), rules and evidence in
[caches.md](caches.md).

| Judge | Before (core `492d6b9`) | Rung 4 |
| --- | --- | --- |
| nemu64-test `cache` | 10 / 47 | **47 / 47** |
| nemu64-test `cop0` (its 9 cache rows) | 29 / 38 | **38 / 38** |
| nemu64-test `address_error_exception` (CACHE misaligned) | 9 / 11 | **11 / 11** |
| nemu64-test `cart_memory` (the write decay, a loop's cost) | 21 / 22 | **22 / 22** |
| nemu64-test base build, all | 983 / 1040 | **1032 / 1040** (FCR0, endian_re left) |
| nemu64-test `timing` build | 3 / 26 finish | **26 / 26 finish, 10 pass** (Random rows, Count overflow, rsp_timing, three CPU timing rows) |
| MAME lockstep replays, rungs 1-3 | 45, 17, 2, 46 | unchanged |

The board needed one change of its own to get past `rdram_regs::Read00`: a cached read of
the RDRAM registers is a 4-word line fill, which the board froze on (n64-python's bus, a
board rule; TEST ROM: the test expects the kseg1 values through kseg0). Not judged at rung
4: the miss and uncached costs against a console (the `timing` build's LoadMiss* and
LoadFromUncached* rows measure them with the board's bus costs: rung 5 with M6).

## Rung 5 results

The judge is nemu64-test's `timing` feature build (tier 3; `run_nemu64.py --build timing`
in n64-python, this core on `PYTHONPATH`, then pinned): 26 tests, 1604 values (cop0's four
Timing rows, rsp_timing 4, timing 18), each a cycle count its author measured on consoles.
The rules are restated in `tests/test_pipeline.py`; counts in [status.md](status.md), rules
and evidence in [timing.md](timing.md) "Rung 5 as built".

| Judge | Rung 4 (core `fa68aa1`) | Rung 5 |
| --- | --- | --- |
| `timing` build, tests | 10 / 26 pass | **22 / 26 pass**; the four left are the board's (`LoadMiss*`, `LoadFromUncached*`: n64-python M6) |
| `timing` build, values | "Failed 1338 of 1604" | "Failed 21 of 1604" (the four board tests' values) |
| cop0 `CompareInterruptSignalling2` | 799 iterations for 666, 7 values fail | **7 / 7** |
| `CPURegisterDependency` | 352 values fail | **pass** |
| `COP1Instructions32`, `64` | 303, 331 values fail | **pass** |
| `COP1RegisterDependency` | 139 values fail | **pass** |
| `Exceptions`, `HiLoInterlockTiming`, `SingleInstructionCPUTiming`, `LikelyBranchCycleCount`, `HalfCycleExactCalibration`, `PreciseMeasureJustNOPs`, `UncachedWriteBufferTest` | fail | **pass** |
| MAME lockstep replays, rungs 1-3 | 45, 17, 2, 46 | unchanged (registers only: the timing does not reach them) |
| `timing` build with n64-python M6 (its RDRAM time) and decision 61 | - | **26 / 26**, "Failed 0 of 1604" |
| `cycle` build (13 values, built this sitting) | 0 / 12 | 0 / 12: stage-level corners (status.md) |

What the timing judge cannot see: stage-internal order (where a stall falls among a
PCycle's phases), the ITM stall, the store-then-load stall (no row has a load right after
a store), and anything a measurement loop's calibration hides (the absolute Count phase).

## Downstream finding: Count read right after a write (2026-12-12; settled 2026-12-13, decision 62)

Found by n64-python running libdragon's test suite (`tests/test_ticks.c`, libdragon `e356bf3`,
Unlicense; built by emu-tools-gpl `tools/n64-testroms` 0.1.0, `testrom.z64` SHA-1
`080fac06d6f1c44cf07b6b81d9368a23e6f99fc3`) through the board at n64-python `75fa7ba`
(this core at `5baa663`). Reported here, the core being where Count's phase is defined
(decision 52); not fixed.

- **What the test expects (TEST ROM, the authors' consoles; verdicts not captured by us).**
  With interrupts off and the loop run twice so it sits in the I-cache, `MTC0 Count` with 0
  followed directly by `MFC0 Count` reads 0, and the same with 0xFFFFFFFF reads 0xFFFFFFFF
  (the inlined `TICKS_READ()`, assertion at `test_ticks.c:97`). Its second part does the same
  through a function call (`get_ticks()`), the read a few instructions after the write, and
  expects the same values. The test is flagged too strict for emulators (`TEST_FLAGS_NO_EMULATOR`,
  skipped in the suite's emulator build), so it is a console expectation.
- **This core, through the board.** The first part fails: it reads **0x00000001 and 0x00000000**,
  the value written plus one. Decision 52 puts the first increment one PCycle into the writing
  instruction, so the very next instruction's read already sees it; the test says a read in the
  next instruction does not. Decision 52's absolute phase was FITTED (HalfCycleExactCalibration
  fixes it only modulo its reads), so this is the first judge that bears on it.
- **ares v148 (`0aafd85`, OBSERVED, emu-tools `tools/ares` 0.2.0).** Passes the first part and
  fails the second: **0x00000008 and 0x00000007** through `get_ticks()`. Not a vote: a lead that
  ares's phase differs from ours, and that neither matches every read distance.
- **Repro.** `EMU_TOOLS_GPL=… PYPY_GC_NURSERY=1M python3 validation/run_libdragon.py --python
  .venv-pypy/bin/python --out DIR --case testrom` in n64-python (about 14 minutes), then the
  lines after `**** Starting test: test_ticks` in `DIR/testrom/isviewer.txt`. A unit test here
  needs only: MTC0 Count, r ; MFC0 r2, Count (and the same with a few instructions between, as
  `get_ticks()` compiles), from the I-cache, reading the written value.
- **What would settle it.** The relation between the write and the next increment that makes
  both parts read back the written value (and keeps HalfCycleExactCalibration's deltas 1, 0, 1),
  then the `cop0hazard` build's absolute reads (rung 6). Downstream (n64-python, n64-rust) take
  the fix by repin.

### Settled (2026-12-13): decision 62

Times below in half-PClocks from the start of the MTC0 (2 PCycles, decision 55); a read at
time t sees every increment at or before t.

- **The absolute reads.** nemu64-test 9a8b9f7 cop0 `CountHazards` (MIT; a cop0hazard-build
  test, TEST ROM: its author's console) runs NOP, MTC0 Count, then four MFC0 Count (reads at
  4, 6, 8, 10) and expects the value, the value, the value, the value + 1, for 0, 100, 0x1234,
  0x8000000, 0xFFFFFFFC and 0xFFFFFFFF. With `HalfCycleExactCalibration`'s deltas (reads at
  8, 10, 12, 14 differ by 1, 0, 1) the increments come at 10, 14, 18 ... : decision 52's
  phase (2 modulo 4) with the increments at 2 and 6 swallowed. That is decision 62. It also
  gives `test_ticks`'s first part (a read at 4: the value) and leaves every timing row's
  difference alone (the measurement loop reads Count 12 or more half-PClocks after its
  calibration MTC0, past the swallowed ones).
- **No rule passes `test_ticks`'s second part with them.** In the e356bf3 build
  (`testrom.elf`, disassembled with the family's toolchain, emu-tools-gpl
  `tools/mips64-toolchain`), the MTC0 sits in `JAL get_ticks`'s delay slot and `get_ticks()`
  reads Count after calling `disable_interrupts()`: 12 instructions and one load interlock
  (`LW v0` then `BLTZ v0`) after the MTC0, the read at 30. `CountHazards` puts the first
  increment at 10, so a console that passes it cannot read the written value at 30: the second
  part fails on the console too (HYPOTHESIS: inferred from `CountHazards`, no console run of
  e356bf3 seen). The core now reads **value + 6** there (0x00000006, 0x00000005); before, +8;
  ares v148 +8 (OBSERVED, above).
- **Why the test expects it.** libdragon's history (GitHub, read 2026-12-13): `test_ticks.c`
  last changed at `849f280` (2024-04-24), when `get_ticks()` read Count first (a 64-bit
  accumulator, no call before the MFC0: the read right after the MTC0 in the delay slot, at
  4, as the first part's); `2350c13` (2026-06-21, "n64sys: make get_ticks() interrupt-safe")
  put `disable_interrupts()` before the read and left the test as it was. The second part's
  expectation is the older code's; the test is flagged `TEST_FLAGS_NO_EMULATOR`, so the suite's
  emulator build never runs it.
- **What would change it.** A console run of e356bf3's `test_ticks` passing (it would
  contradict `CountHazards`); a judge reading Count four or more instructions after a write.

## What no judge decides

- The multiplication bug's exact conditions (no test ROM we hold; U9).
- Behaviour in the undefined CACHE combinations and on uncached addresses (U12).
- SysAD external requests (U13).
- Anything stage-internal (why a stall is where it is) beyond its total.
- IP7's exact lag (decision 53: fitted to a test that fixes it only within a range). Count's
  absolute reads after a write are judged since decision 62 (`CountHazards`, the finding
  above); Count's phase before any write is not.
