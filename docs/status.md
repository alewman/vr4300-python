<!-- SPDX-License-Identifier: MIT -->
# Status

The first section is the latest change, of 2026-12-23, with the counts it renewed. The second
is the whole state as checked on 2026-12-22 at `7ce1338`, before that change. After them
comes the record of every rung as it was measured, kept as written.

## The sitting of 2026-12-23: a branch in a jump's delay slot

An independent review found that a conditional branch **not taken** in a taken jump's delay
slot ended the jump after one instruction (J to T with such a BEQ in its slot ran T, then the
instruction after the BEQ's own slot), and that a likely branch there lost the jump. The
cause: decision 34 made a not-taken branch lead to its own address + 8, right only outside a
delay slot. Every branch and jump now counts from `next_pc`, the instruction that follows it
in execution order (decision 63; decision 34's BD and EPC hold). The table's counts below are
older except these:

| Check | Command | Count, 2026-12-23 |
| --- | --- | --- |
| Unit tests | `.venv/bin/python -m pytest -q`, the same on PyPy | **2487 passed, 2 skipped** on each (251 new; 221 of the changed file's 286 failed on the code before, counted before the review's 17 were added) |
| Seeded faults, all | `python3 scripts/seeded_faults.py --python .venv/bin/python` | **101 / 101** caught (5 new, `--slots-only`; 3 re-aimed at the new lines); after the review a sixth, JAL's region: `--slots-only` **6 / 6**, the other 96 not rerun (`src/` changed in a comment only) |
| nemu64-test `cycle` build, through the board | n64-python `run_nemu64.py --build cycle` | **4 / 12**, was 0 / 12: the four "Within delay slot" tests pass; left: self-modifying code in a fetched block (6), an FPU exception fired by CTC1 (2), both rung 6 |
| Decode table | `gen_decode.py --check` | up to date |

The other rungs through the board: n64-python's status.md, the same date. Not rerun: the
lockstep replays against MAME. The snapshot format is unchanged. A review the same day found that
no test tells a **jump** in the slot taken from one ignored, and that nemu64-test's source reads
it as ignored: decision 63 now says so, why this core takes it, and that it is HYPOTHESIS.
**This is behaviour**:
vr4300-rust and vr4300-rust-fast, at `0a07110`, have it to carry; n64-python pins it
(`d3ded5c`) since the same day. The unit tests and the decode check were run once more at
`2c61ae2`, with the counts above.

## The state on 2026-12-22 (`7ce1338`), before that change

The code is that of `0a07110` (2026-12-13): `git diff 0a07110 7ce1338 -- src tests validation
data` is empty; since then only documents, a file mode in `scripts/fetch_references.py`, one
pin dropped from `scripts/pinned_repos.json` and `.gitignore` changed.

Words used below: a **rung** is one numbered stage of the work with its own checks (0 decode,
1 integer instructions, 2 CP0, 3 the FPU, 4 the caches, 5 time, 6 the CP0 hazards); a
**lockstep** run steps this core and MAME side by side and compares registers after every
instruction; a **replay** does the same against MAME's recorded output; **classified** means
a difference whose cause is written down; **seeded faults** are one-line faults put into the
code on purpose to show the checks can fail; "through the board" means run in n64-python,
the whole console, with this core as its CPU.

| Check | Command | Latest count | Recorded |
| --- | --- | --- | --- |
| Unit tests | `.venv/bin/python -m pytest -q` (CPython 3.14.4; PyPy 7.3.23 the same) | **2236 passed, 2 skipped** on each without the MAME recordings; **2238 passed** with them | rerun 2026-12-22 at `7ce1338` (without); with them, `0a07110`, 2026-12-13 |
| Decode table against the manual's figures | `python3 scripts/gen_decode.py --check` | up to date | rerun 2026-12-22 at `7ce1338` |
| Seeded faults, all rungs | `python3 scripts/seeded_faults.py --python .venv/bin/python` | **96 / 96** caught; three were missed when first run (one at rung 2, two at rung 5) and their tests strengthened | `0a07110`, 2026-12-13 |
| Lockstep replays against MAME 0.285 (krom's CPUTest) | `python3 validation/run_cputest.py [--folder F] -- --resync` | CPU **45 / 45**, CP0 **2 / 2**, Exceptions **17 / 17**, CP1 **46 / 46** to their final loops, every difference classified | `abf2434` and the tree with decision 61 (`5baa663`), 2026-12-08; no run is recorded here after decision 62 (`0a07110`) |
| Disassembly against MAME 0.285 | `scripts/compare_disasm.py` (below) | **35,623,888 / 35,623,888** lines; probe 3,722 / 4,176 words, the other 454 in 9 known classes | 2026-12-04 (rung 0) |
| Through the board: Dillon's n64-tests; krom's pictures | n64-python `validation/run_dillon.py`, `run_krom.py` | **26 / 26**; CPU **44 / 45**, CP0 **2 / 2**, Exceptions **17 / 17**, CP1 **45 / 46** (the two TIMINGNTSC programs classified) | with this core at `0a07110`: n64-python `c77a551`, 2026-12-13 (Dillon's again 2026-12-22) |
| Through the board: nemu64-test | n64-python `validation/run_nemu64.py`, `--build timing`, the `cycle` build | base **1032 / 1040** (left: FCR0, decision 30; `endian_re`, decision 37); timing **26 / 26**; cycle **0 / 12**, classified for rung 6 | base 2026-12-18 and timing 2026-12-13 (n64-python's status.md); cycle 2026-12-08 |
| Through the board: libdragon's `test_ticks` | n64-python `run_libdragon.py --case testrom` | first part passes; the second fails as decision 62 predicts | 2026-12-13 |

**Not rerun on 2026-12-22.** Everything but the unit tests and the decode check: the seeded
faults take about 70 minutes and the replays need MAME's recordings, on a shared machine.
The gap to know about is the lockstep replays, last recorded before decision 62 changed
what a write to Count does.

**Upstream and downstream.** This is the top of its line. On 2026-12-22 n64-python
(`pyproject.toml`), vr4300-rust and vr4300-rust-fast (`scripts/fetch_vr4300python.sh` in
each) all followed `0a07110`, and nothing was waiting to travel; the section above has what
changed on 2026-12-23.

**Branches.** `main` is the line; `sysad-lanes` and `public-2026-12-21` are merged into it.

**Owed.** Rung 6 (the CP0 hazards) and the stage-level corners ("Next", at the end);
N64-Cache-Emulation-Tests and bigbass1997's n64-tests, pinned or recorded but not run; a
continuous-integration workflow.

## The record, rung by rung

Every rung, its command, its count, and the date measured. The commit is the one that
records this file's numbers (`git log -1 -- docs/status.md`); counts were measured on the
tree of that commit. Runs used `nice taskset -c 0-19,21-31` on a shared machine (load
10-15 from other agents at rung 0, 40-60 at rung 1).

## Rungs

| Rung | Judge | Count | Measured |
| --- | --- | --- | --- |
| 0 decode | UM Figures 16-1 and 17-3 (tier 2), transcribed in `data/um-opcode-figures.txt` | 672 cells (primary, SPECIAL, CP0 function 64 each; REGIMM, COPz rs and rt for z = 0-2 32 each; COP1 S/D/W/L 64 each); every cell decodes to its own row with its other bits clear, set and random (10 words each); reserved cells raise what the figure's key says (docs/decode.md) | 2026-12-04 |
| 0 disassembler | MAME 0.285, krom CPUADD from the cartridge entry, 60 frames (tier 5) | **35,623,888 / 35,623,888** lines (5,009 word/address pairs, 369 distinct words, 17 mnemonics) | 2026-12-04 |
| 0 disassembler | MAME 0.285 `dasm` probe over every decode cell (tier 5) | 3,722 / 4,176 words identical; the other 454 in 9 known classes where MAME's MIPS IV decoder and the VR4300's figure disagree; **0 unexplained** (docs/disassembler.md) | 2026-12-04 |
| 0 handler lint | docs/handler-subset.md | the 4 built handlers keep to the subset; the lint catches 23 seeded faults, two data accesses, 3 effects outside their class (42 tests) | 2026-12-04 |
| 0 registers, bus | UM 6.4.4, chapter 12 (tier 2) | cold reset as UM 6.4.4; snapshots round-trip through JSON and continue identically; SysAD single 1-4 bytes, blocks 2/4/8 words; misaligned accesses raise AdEL/AdES | 2026-12-04 |
| 0 gate | seeded one-line faults (`scripts/seeded_faults.py`) | **16 / 16** caught | 2026-12-04 |
| 1 integer ISA (core side) | MAME 0.285 register lockstep (tier 5) over krom's 45 CPUTest/CPU programs (all of the folder), from the cartridge entry to each program's final loop (`validation/run_cputest.py`) | **45 / 45 pass to their final loop** (178,938,368 lines compared; 0 unclassified divergences; 17 classified, in four classes where krom's PNGs side with the core: [validation.md](validation.md)); per ROM below | 2026-12-04 |
| 1 unit tests | UM chapter 16 (tier 2); n64brew and nemu64-test vectors (tier 3) | `tests/test_integer.py`, `tests/test_bits.py`: sign extension, SRA/SRAV, MULT/MULTU/DIV inputs, divide by zero and overflow, delay slots, likely branches, links, unaligned loads and stores, LL/SC/ERET, CP0 moves | 2026-12-04 |
| 1 gate | seeded one-line faults | **24 / 24** caught by the suite (16 of rung 0, 8 of rung 1); through the lockstep replays alone, 4 / 8 rung-1 faults (below) | 2026-12-04 |
| 1 board side | Dillon's 26 ROMs and krom's 45 CPUTest/CPU programs through n64-python M1 (its `7e54535`, this core at `03e5131`): the functional IPL1-2, the cartridge's own 6102 IPL3 on this core, then the test (tier 3) | **Dillon 26 / 26 PASS** (r30 = -1); **krom 44 / 45** show only PASS, **44 / 44** with a picture match its verdict text (41 pixel-identical); CPUTIMINGNTSC classified (instructions per VI line: needs the I-cache, rung 4, and the board's bus costs, M6). nemu64-test built (SHA-256 `f76f8bae...`, n64-python docs/validation.md) but not run: its libdragon IPL3 stops at `SWC1` (rung 3) | 2026-12-04 |
| 2 board side | krom's CPUTest/CP0 (2) and CPUTest/Exceptions (17) through n64-python's board (worktree of `65f65be`, branch `krom-cp0`; the launcher state at the entry, validation.md "Rung 2 results"), verdicts from the frame buffer against krom's pictures (tier 3) | **CP0 2 / 2**, **Exceptions 15 / 17** show only PASS and match their picture's verdict text (core `88b79a8`, board branch `krom-cp0` `1262b97`); classified: ExceptionCompareDisabled's "No clear" row (Count delta 0x101 where the picture shows 0x45 in a 0-0x100 range: every fetch is an uncached SysAD read until the I-cache, rung 4, and the board's bus costs, M6) and ExceptionVIIntrDisabled (the board's VI raises its interrupt only when V_CURRENT is read: M3's; the core runs the same program in lockstep with MAME's pins with 0 divergences). Rung 1 on the same board: Dillon 26 / 26, krom CPU 44 / 45 (unchanged) | 2026-12-04 |
| 2 core side | MAME 0.285 register lockstep (tier 5) over the same 19 programs from the cartridge entry to the final loop (`run_cputest.py --folder CP0` and `--folder Exceptions`, each `-- --resync`; compare_regs.py `--rung2`) | **19 / 19 pass to their final loop** (245,046,828 lines compared; 0 unclassified divergences; 27 classified in seven classes: six where krom's pictures or the manual side with the core, and MAME's late timer edge, a timing artefact: validation.md "Rung 2 results"); per ROM below | 2026-12-04 |
| 2 unit tests | UM chapters 5-6 (tier 2); nemu64-test and krom expectations (tier 3) | `tests/test_cp0.py`: 44 tests (registers' masks and side effects, exception entry, interrupts, NMI, soft reset, the TLB, the 32- and 64-bit segments, Watch); `test_handler_subset.py` 405 (124 handlers) | 2026-12-04 |
| 2 gate | seeded one-line faults | **38 / 38** by the suite (24 of rungs 0-1, 14 of rung 2: the six the brief names, BD in a delay slot, EXL and interrupts, Random and Wired, a refill at the general vector, the address-error load writing rt, Compare's write and IP7, and eight more), full run at `c095924` (the run at `375427a` gave 37 / 38: the NMI-in-a-delay-slot fault, caught once its test was added). Through five short rung-2 replays, 4 / 14 (below) | 2026-12-04 |
| 2 nemu64-test | `cop0`, `tlb`, `tlb64`, `exception_instructions`, `traps`, `overflow_exception`, `address_error_exception`, `privilege`, `cop_unusable`, `jumps`, `arithmetic` (tier 3: its author's console runs), through n64-python's board (`validation/run_nemu64.py`, its era3-28 commit; this core at the commit recording this row) | **cop0 29 / 38** (the 9 others test the caches: rung 4), **tlb 46 / 46**, **tlb64 11 / 11**, **exception_instructions 24 / 24**, **traps 14 / 14**, **overflow_exception 15 / 15**, **address_error_exception 9 / 11** (CACHE at a misaligned address should raise AdEL: rung 4), **privilege 6 / 6**, **cop_unusable 26 / 26**, **jumps 19 / 19**, **arithmetic 396 / 396** (divide by zero: U1/U3 settled as built). Not ours yet: `cache` 10 / 47 (rung 4), `endian_re` 2 / 9 (Status.RE not modelled, decision 37). Found and fixed on the way: decisions 33-42 | 2026-12-07 |
| 3 board side | krom's CPUTest/CP1, all 46 ROMs (the brief's 15 programs: 13 single, C's 16 conditions and 16 FPUCompare matrices, CP1TIMINGNTSC) through n64-python's board (worktree of branch `krom-cp1`, from `krom-cp0` `1262b97`, with `run_krom.py --folder CP1`), verdicts from the frame buffer against krom's pictures (tier 3); COP1FullMode and FPUCompare judged by the whole screen | **45 / 46 PASS**; **45 / 45** with a picture match its verdict, **all 45 pixel-identical** (480/480 or 240/240 lines); CP1TIMINGNTSC classified with rung 5 (instructions per VI line: the I-cache, the board's bus costs and the FPU latencies, as CPUTIMINGNTSC); core `5f2f046`, board `krom-cp1` `69953d0`. Rungs 1-2 on the same board and core, unchanged: Dillon 26 / 26, krom CPU 44 / 45, CP0 2 / 2, Exceptions 15 / 17 | 2026-12-04 |
| 3 core side | MAME 0.285 register lockstep (tier 5) with FPR0-FPR31 and FCR31 added to the compared fields (`run_cputest.py --folder CP1 -- --resync`, `compare_regs.py --rung3`, `mame_trace.py --cp1`), from the cartridge entry to the final loop | **46 / 46 pass to their final loop** (192,618,396 lines; 0 unclassified divergences; classified in three classes: MAME leaves FCR31's Cause and Flag bits (krom's FPUCompare pictures side with the core), MAME keeps a 32-bit result's upper word (nemu64-test, decision 22), MAME's NEG of -0 gives -0 (nemu64-test NEG rows)). The 45 programs but CP1TIMINGNTSC: 64,593,395 lines, 279 classified; CP1TIMINGNTSC: 128,025,001 lines, 2,470,719 classified (1,235,360 upper word, 1,235,359 NEG of -0: it negates f0 = 0 in a loop), 25,492,200 VI_V_CURRENT reads served from MAME | 2026-12-04 |
| 3 unit tests | UM chapters 7, 8, 17 (tier 2); n64brew and nemu64-test `cop1` expectations (tier 3) | `tests/test_fpu.py`: 74 tests (the soft-float against exact rationals in all four modes and bit for bit against the host's IEEE to nearest; special operands, overflow/underflow defaults, the FS flush, conversions and ranges, the 16 compare conditions, FCR31's settling; the handlers: FR pairing, upper words, traps, CTC1, CFC1, BC1, CU1, a faulting LWC1); `test_handler_subset.py` 580 (182 handlers) | 2026-12-04 |
| 3 gate | seeded one-line faults | **8 / 8** rung-3 faults caught by the suite (FR = 0 pairing reversed, a rounding mode ignored, flags not sticky, CU1 unchecked, a denormal source not trapping, fs's bit 0 kept with FR = 0, the NaN kinds swapped, the Cause field not replaced); the full run **46 / 46** (38 of rungs 0-2, 8 of rung 3) at `5f2f046`. Through five rung-3 replays, 1 / 8 (below) | 2026-12-04 |
| 3 nemu64-test | `cop1` through n64-python's board (as above) | **73 / 74**: `CFC1CTC1_0` expects FCR0 0x0A00, the core reads 0x0B00 (n64brew, OBSERVED on retail units): two tier-3 sources disagree, decision 30 kept | 2026-12-07 |
| 3 libdragon IPL3 | nemu64-test's ROM (n64-python `reference/build/nemu64-test-9a8b9f7.z64`, SHA-256 `f76f8bae...`) booted on the board | IPL3 r7 runs **past `SWC1`** and reaches the cartridge entry 0x8006A018 after 2,799,449 instructions (Status 0x34000000, FCR31 0x00801004 there); nemu64-test's runner then runs its tests (FPE exceptions taken by its handlers) until its first **MFC2** at 0x800AB0A0 (Status 0x64000000: CU2 set; COP2 is not built, "later rung"); the screen is still black there (the runner's output is era3-28's to read) | 2026-12-04 |
| 4 unit tests | UM chapter 11, p.402-405, Figure 5-18, 4.9 (tier 2); nemu64-test `cache`, cop0 cache and Random rows, address_error_exception CACHE rows (tier 3), restated | `tests/test_cache.py`: 25 tests (where the caches apply: K0, C, xkphys; I-cache fill, staleness, index; D-cache fill, write-back, the tag's address, partial stores; every CACHE operation, nemu64-test's five `test_cache_instruction` tables and its keeps-dirty rows; CACHE's AdEL and TLB checks; a miss's time, the write buffer; a snapshot holding lines; Random's reset after Wired, all 64 Wired values) | 2026-12-08 |
| 4 gate | seeded one-line faults | **74 / 74** caught by the suite (54 of rungs 0-3 and era3-28, 20 of rung 4: K0 and C ignored, an 8 KB I-cache index, a store not dirtying, a fill keeping dirty, VA12 in a write-back address, no SClock sync, each CACHE rule broken once, CACHE's AdEL dropped, uncached stores stalling, a five-entry buffer, loads not draining it, Random's reset at the MTC0 or one late) | 2026-12-08 |
| 1-3 replays at rung 4 | the lockstep replays unchanged (the harness runs kseg0 uncached, decision 51) | CPU **45 / 45**, Exceptions **17 / 17**, CP0 **2 / 2**, CP1 **46 / 46**, every line and classified count as in the rows above | 2026-12-08 |
| 4 board side | through n64-python's board (its `5f6ea73` plus the RDRAM-register line fill, this core's working tree = the commit recording this row), nemu64-test base build (`run_nemu64.py`) | **cache 47 / 47** (was 10 / 47), **cop0 38 / 38** (was 29 / 38), **address_error_exception 11 / 11** (was 9 / 11), cart_memory **22 / 22** (the write decay now passes: was 21 / 22); the whole list **1032 / 1040** (was 983 / 1040), "Failed 8 of 4637" (was 60): left FCR0 (decision 30) and endian_re (decision 37) | 2026-12-08 |
| 4 board side | nemu64-test `timing` feature build (`run_nemu64.py --build timing`) | **26 / 26 finish** (was 3: Compare (signalling 2) waited forever), **10 / 26 pass** (cop0 Random (decrement), Random (masking), Count (overflow); rsp_timing 4 / 4; timing RepeatedMFC0Count, CachedLoadsAndStoreTiming, CacheSizeTest); "Failed 1338 of 1604" values. Left for rung 5: Compare (signalling 2) loops 799 times for 666 (the MFC0-to-SRL load interlock, LDI), the interlocks, multiply/divide and FPU latencies, the cache-miss and uncached costs with M6's bus | 2026-12-08 |
| 4 board side | Dillon's 26, krom CPUTest/CPU (45) on the same board | Dillon **26 / 26**; krom **44 / 45**, 44 / 44 verdict text, 41 pixel-identical (unchanged; CPUTIMINGNTSC classified: rung 5 and M6) | 2026-12-08 |
| 4 board side | krom CPUTest/CP0, Exceptions, CP1 and the PI DMA dumps through n64-python pinned to `fa68aa1` | CP0 **2 / 2**; Exceptions **17 / 17** (was 16 / 17: ExceptionCompareDisabled's Count delta is in its picture's range once the loop runs from the I-cache); CP1 **45 / 46**, all 45 pixel-identical (unchanged); PI DMA dumps 24,512 / 24,512, timing 24,509 / 24,512 (unchanged) | 2026-12-08 |
| 5 unit tests | UM 4.2, 4.3, 4.6, 4.7, Tables 3-12 and 7-14 (tier 2); nemu64-test `timing` and cop0 `compare` rows (tier 3), restated | `tests/test_pipeline.py`: 24 tests (the multiply/divide stall, the load interlock's raw fields per class, MFC0 and r0, J/JAL, across a taken branch, the nullified slot, MTC0 2, CACHE 6, exception entry 3/4, Count's phase after a write, IP7's lag and its cancel, the FPU's times and trivial cases, a trapping FPU operation, the FPU interlock, a snapshot between a load and its use) | 2026-12-08 |
| 5 gate | seeded one-line faults | **20 / 20** rung-5 faults caught by the suite (the first run 18 / 20: J/JAL interlocking and Compare not cancelling passed weak tests, both strengthened and re-run; `--rung5-only`: MULT short, DIV not stalling, MTC0 in one, J/JAL interlocking, COP1 moves on rs, MFC0 not setting, rt ignored, r0 interlocking, the nullified slot free, BREAK's entry, Count's phase, IP7 at once, Compare not cancelling, MUL's power of two, SQRT.D's time, CVT.S.D, the FPU interlock on fs only, no FPU interlock, a trapping FPU operation's time, a restore losing the load register) | 2026-12-08 |
| 5 gate, whole | seeded one-line faults, all rungs, on the tree with decision 61 | **95 / 95** caught (rungs 0-4's 74; rung 5's 20 and decision 61's one; three rung-4 faults re-anchored where decision 61 moved their lines, unchanged in effect) | 2026-12-08 |
| 1-3 replays at rung 5 | the lockstep replays unchanged | CPU **45 / 45**, Exceptions **17 / 17**, CP0 **2 / 2**, CP1 **46 / 46**, every ROM's line and classified count as recorded above (run at `abf2434` and again on the tree with decision 61; the harness's `_tick_count` stub takes the new `start` argument) | 2026-12-08 |
| 5 board side | nemu64-test `timing` build through n64-python's board (`run_nemu64.py --build timing`, this core's working tree on `PYTHONPATH`, then pinned) | **22 / 26 pass** (was 10): cop0 **4 / 4** (Compare (signalling 2) 666 for 666), rsp_timing 4 / 4, timing **14 / 18** (every CPU row: Just NOPs, half-cycle calibration, single instructions, MULT/DIV to MFLO, Exceptions, the cached loads and stores, COP1 32 and 64, the write buffer, CPU and COP1 register dependency, the likely branch, Repeated MFC0 Count, the cache size); "Failed 21 of 1604" (was 1338): the four left are the board's `LoadMiss*` and `LoadFromUncached*` (n64-python M6) | 2026-12-08 |
| 5 board side, with M6 | the same build, n64-python with its M6 RDRAM time and the VI's share, this core with decision 61 (an uncached read with a miss's stall) | **26 / 26 pass**, "Failed 0 of 1604": LoadMiss (VI off) median 41, LoadFromUncached (VI off) median 32-33, the VI-on rows within their ranges (n64-python status.md, "M6") | 2026-12-08 |
| 5 board side | nemu64-test `cycle` feature build (built this sitting, SHA-256 `e4d66405...`, n64-python validation.md) | **0 / 12** before and after (13 values): stage-level corners outside decision 2's model: self-modifying code inside a fetched block (6), a CTC1-raised exception followed by MFC1/MFC2 (2), a branch inside a delay slot adding its offset to the jump's target (4): classified, rung 6 or a stage-level refinement | 2026-12-08 |
| decision 62 unit tests | nemu64-test cop0 `CountHazards` (cop0hazard build, tier 3) and libdragon `test_ticks`'s first part, restated; Count's first increment timing IP7 | `tests/test_pipeline.py`: 2 tests added (six values times four starting phases: v, v, v, v + 1; IP7 from half-PClock 12 after MTC0 Count <- 0 with Compare = 1) | 2026-12-13 |
| decision 62 gate | seeded one-line faults | **96 / 96** caught, all rungs (the 95 before; decision 62's fault, a write swallowing no increment, caught; "a write to Count leaving its phase" re-anchored on the new line, unchanged in effect) |  2026-12-13 |
| decision 62 board side | libdragon e356bf3 `testrom` through n64-python (`run_libdragon.py --case testrom`, this core's working tree on `PYTHONPATH`) | `test_ticks`: the first part passes (was 0x00000001 and 0x00000000); the second fails, **0x00000006 and 0x00000005** through `get_ticks()` (was not reached; ares +8), as decision 62 predicts and as the console would too (validation.md, "Settled") | 2026-12-13 |
| 6 | not started | | |

"Matches MAME" is about the disassembler's text and the agreement of two decoders, not about
hardware. The decode's authority is the manual (tier 2); where the manual leaves a cell's
behaviour open, the choice is provisional and named (docs/decode.md, C6-C8).

## Commands (the gate)

```sh
cd vr4300-python
python3 -m venv .venv && .venv/bin/pip install "pytest>=8"                 # once
pypy3.11 -m venv .venv-pypy && .venv-pypy/bin/pip install "pytest>=8"
nice .venv/bin/python -m pytest -q                                           # 2238 passed (CPython 3.14.4)
nice env PYPY_GC_NURSERY=1M .venv-pypy/bin/python -m pytest -q               # 2238 passed (PyPy 7.3.23, Python 3.11)
python3 scripts/gen_decode.py --check                                        # decode table up to date
nice python3 scripts/seeded_faults.py --python .venv/bin/python             # 96 / 96 caught (about 70 min on a loaded machine; --nemu64-only: era3-28's 8; --rung4-only: 20; --rung5-only: 22)
nice python3 validation/run_cputest.py -- --resync                           # rung 1 replay: 45 / 45 (about 5 min; CPUTIMINGNTSC alone 3); without --resync the five ROMs with classified MAME differences stop at their first one (40 / 45)
nice python3 validation/run_cputest.py --folder Exceptions -- --resync       # rung 2 replay: 17 / 17
nice python3 validation/run_cputest.py --folder CP0 -- --resync              # rung 2 replay: 2 / 2
nice python3 validation/run_cputest.py --folder CP1 -- --resync              # rung 3 replay: 46 / 46 (CP1TIMINGNTSC alone about 3 min)
ruff check src tests scripts && ruff format --check src tests scripts
```

The recordings (ignored, `tests/mame_traces/`; pytest skips their two comparisons when
they are absent, and runs them in about 30 s when present):

```sh
export MAME_ROMPATH="<the folder holding MAME's n64.zip>"
python -I scripts/fetch_references.py                                        # krom's ROMs -> reference/
nice python3 -I scripts/mame_trace.py reference/src/krom-n64/CPUTest/CPU/ADD/CPUADD.N64 \
    --frames 60 --opcode --no-regs                                           # about 9 min, 1.46 GB
nice python3 -I scripts/mame_dasm_probe.py reference/src/krom-n64/CPUTest/CPU/ADD/CPUADD.N64   # 20 s
nice env PYPY_GC_NURSERY=1M pypy3.11 scripts/compare_disasm.py \
    tests/mame_traces/CPUADD-maincpu-op/T.trace --probe tests/mame_traces/dasm-probe          # 25 s
```

## Rung 1: the lockstep, ROM by ROM

`nice taskset -c 0-19,21-31 python3 validation/run_cputest.py -- --resync` (replay; `--live` records
anew from MAME, about 3-4 minutes a ROM on a loaded machine). Lines compared run from the
instruction after the entry point to the first arrival at the final `Loop:` (the loop's
own VI polling is not compared by default: `--iterations N`). "Classified" counts
differences from MAME that the harness recognises and attributes (validation.md, "Rung 1
results"); after each the core takes MAME's registers and goes on.

| ROM | Lines compared | Classified | Notes |
| --- | ---: | ---: | --- |
| CPUADD | 1,275,128 | 0 | - |
| CPUADDU | 1,274,342 | 0 | - |
| CPUAND | 1,461,796 | 0 | - |
| CPUDADD | 1,464,195 | 0 | - |
| CPUDADDU | 1,463,439 | 0 | - |
| CPUDDIV | 1,356,279 | 2 | 2 divide by zero; MAME's process ended at the overflowing divide; 70,059 instructions after it on the core alone |
| CPUDDIVU | 1,397,120 | 2 | 2 divide by zero |
| CPUDIV | 1,194,971 | 2 | 2 divide by zero; MAME's process ended at the overflowing divide; 58,464 instructions after it on the core alone |
| CPUDIVU | 1,230,712 | 2 | 2 divide by zero |
| CPUDMULT | 1,319,019 | 0 | - |
| CPUDMULTU | 1,410,647 | 0 | - |
| CPUDSUB | 1,254,146 | 0 | - |
| CPUDSUBU | 1,254,595 | 0 | - |
| CPULB | 1,168,257 | 0 | - |
| CPULD | 1,925,806 | 0 | - |
| CPULH | 1,193,851 | 0 | - |
| LL_LLD_SC_SCD | 1,398,625 | 9 | 5 LL/LLD; 4 SC/SCD after LL |
| CPULW | 1,508,256 | 0 | - |
| CPUSB | 1,094,453 | 0 | - |
| CPUSD | 1,924,638 | 0 | - |
| CPUSH | 1,095,173 | 0 | - |
| CPUSW | 1,393,789 | 0 | - |
| CPUMULT | 1,188,550 | 0 | - |
| CPUMULTU | 1,189,006 | 0 | - |
| CPUNOR | 1,253,749 | 0 | - |
| CPUOR | 1,460,879 | 0 | - |
| CPUDSLL | 1,553,335 | 0 | - |
| CPUDSLL32 | 1,560,638 | 0 | - |
| CPUDSLLV | 1,556,023 | 0 | - |
| CPUDSRA | 1,553,209 | 0 | - |
| CPUDSRA32 | 1,560,257 | 0 | - |
| CPUDSRAV | 1,555,727 | 0 | - |
| CPUDSRL | 1,553,345 | 0 | - |
| CPUDSRL32 | 1,560,649 | 0 | - |
| CPUDSRLV | 1,555,999 | 0 | - |
| CPUSLL | 1,333,445 | 0 | - |
| CPUSLLV | 1,333,934 | 0 | - |
| CPUSRA | 1,333,319 | 0 | - |
| CPUSRAV | 1,333,808 | 0 | - |
| CPUSRL | 1,333,455 | 0 | - |
| CPUSRLV | 1,333,944 | 0 | - |
| CPUSUB | 1,147,712 | 0 | - |
| CPUSUBU | 1,148,160 | 0 | - |
| CPUXOR | 1,461,753 | 0 | - |
| CPUTIMINGNTSC | 118,018,235 | 0 | a timing program: it counts instructions between VI half-lines for 42 instructions; 23,503,148 VI_V_CURRENT reads served from MAME, so its counts are MAME's timing (one cycle an instruction), not the hardware's: agreement here says the core computes the same registers from the same inputs (about 85 minutes live) |

Accesses outside RDRAM: PIF RAM (one write, N64_INIT) and the VI registers (writes; the
reads of VI_V_CURRENT served from MAME's next line), nothing else.

One whole iteration of a final loop: CPUADD with `--iterations 1` compares **5,940,134**
lines, 0 divergences, to the second arrival at `Loop:` (1,554,997 VI_V_CURRENT reads
served from MAME; recording `CPUADD-loop1.zst`).

**Seeded faults through the lockstep** (`scripts/seeded_faults.py --lockstep CPUADD
CPUDADDU LL_LLD_SC_SCD CPUMULT CPUDIV --python pypy3.11`): caught: the delay slot
skipped, DADDU without its 64-bit carry, ERET keeping the LLbit, a branch target off by
4. Missed, each for a reason: a likely branch's slot (krom's programs use no likely
branch), SRA as the manual says and MULT's rt from bit 31 (krom's programs load
sign-extended words, where the two readings agree), LL not setting the LLbit (MAME's
SC fails anyway, so the mutant agrees with MAME). The unit tests catch all four.

## What rung 1 built, and what it did not

Built: the integer handlers in `_arith.py`, `_logic.py`, `_shift.py`, `_muldiv.py`,
`_branch.py`, `_trap.py`, `_loadstore.py` (every form of UM Figure 16-1's integer cells,
each with its page), the CP0 moves (MFC0, DMFC0, MTC0, DMTC0) on a plain register file
and ERET (`_system.py`), the division helpers of `_bits.py`, the partial store
`_write_part`, and `validation/` (the harness, the lockstep, the batch runner).

Not built at rung 1: exception entry, CFC0/CTC0, the TLB operations, CP0's side effects
and writable bits (all rung 2, below), CACHE's effect (rung 4), the FPU (rung 3).

Provisional (each marked in its module): the N64 deviations (n64brew, OBSERVED; decision
4), divide by zero (nemu64-test and krom's PNGs; TEST ROM since era3-28: nemu64-test's `arithmetic` 396 / 396 on the board, U1/U3),
LWR sign-extending where the manual says "not affected (in 32-bit mode)", a partial
doubleword store as two single writes, a successful SC leaving the LLbit set. (MTC0
keeping the value sign-extended was replaced at rung 2: MTC0 moves all 64 bits,
decision 8.)

## Rung 2: the board and the lockstep, ROM by ROM

`nice taskset -c 0-19,21-31 python3 validation/run_cputest.py --folder Exceptions -- --resync`
(and `--folder CP0`); `--live` records anew (MAME_ROMPATH; `-- --resync --frames 3000
--seconds 30` for the long waits). Lines run from the instruction after the entry to the
first arrival at the final loop (COP0Register: one whole iteration, its screen is drawn in
the loop). Replays measured on this file's commit. "Inputs" are MAME's values the core takes (validation.md): Count at an MFC0,
the timer's Count where IP7 rises, an interrupt's boundary.

| ROM | Board | Lockstep lines | Classified | Notes |
| --- | --- | ---: | ---: | --- |
| COP0Cause | PASS | 29,691,053 | 2 | MTC0 Cause x 2 (MAME writes more than IP1-0); the timer: 1 input |
| COP0Register | PASS | 1,003,997 | 1 | PRId (MAME 0x0B00); Config taken from MAME at its first read |
| ExceptionCompareDisabled | classified (timing) | 116,078,330 | 4 | Cause.CE x 2; the timer's edge x 2 (MAME's IP7 a few instructions late); four waits of 2^24 Counts (about 37 minutes live, `-- --resync --frames 6000 --seconds 60`) |
| ExceptionCompareRegisters | PASS | 29,798,011 | 1 | Cause.CE; the timer interrupt's boundary: 1 input |
| ExceptionSyscall | PASS | 1,067,263 | 1 | Cause.CE |
| ExceptionSyscallDelay | PASS | 1,067,279 | 2 | Cause.CE x 2 |
| ExceptionSyscallDelay2 | PASS | 1,067,252 | 1 | Cause.CE |
| ExceptionSyscallWhileInException | PASS | 1,067,345 | 2 | Cause.CE x 2 |
| ExceptionTLBReadMiss | PASS | 1,114,966 | 1 | the XTLB vector |
| ExceptionTLBReadMissDelay | PASS | 1,114,906 | 1 | the XTLB vector |
| ExceptionTLBReadMissNested | PASS | 1,115,041 | 2 | the XTLB vector, Cause.CE |
| ExceptionTLBReadMissNestedDelay | PASS | 1,114,998 | 2 | the XTLB vector, BD kept under EXL |
| ExceptionTLBWriteMiss | PASS | 1,114,964 | 1 | the XTLB vector |
| ExceptionTLBWriteMissDelay | PASS | 1,115,015 | 1 | the XTLB vector |
| ExceptionTEQ | PASS | 1,070,619 | 1 | Cause.CE |
| ExceptionTEQDelay | PASS | 1,070,668 | 2 | Cause.CE x 2 |
| ExceptionUnaligned | PASS | 1,072,408 | 1 | MAME raises no Address Error |
| ExceptionUnalignedDelay | PASS | 1,072,335 | 1 | MAME raises no Address Error |
| ExceptionVIIntrDisabled | classified (M3: the board's VI) | 53,230,378 | 0 | 7,456,545 MFC0 Count reads served from MAME (its Sleep loop) |

**Seeded faults through the lockstep** (`scripts/seeded_faults.py --rung2-only --lockstep
ExceptionSyscallDelay ExceptionTLBReadMissNestedDelay ExceptionUnaligned ExceptionTEQDelay
COP0Register --python pypy3.11`): 4 / 14 caught (BD in a delay slot, a refill
at the general vector, the address-error load writing rt, EPC overwritten under EXL).
Missed, each for a reason: Cause.CE kept and the XTLB vector never used (the mutant then
agrees with MAME, whose differences are classified), MTC0 moving 32 bits (krom's programs
write sign-extended values), the global bit (no TLB entry is written), EXL and
interrupts, Compare's write and IP7, Int0 in IP3 (only the long Compare/VIIntr programs
take interrupts), Random (not compared), Context after an address error (MAME raises
none), NMI (no program raises one). The unit tests catch all fourteen.

## What rung 2 built, and what it did not

Built (era3-26): `cp0.py` (every CP0 register's writable bits and side effects, the
reserved registers' latch, Count/Compare and IP7, Random and Wired, the 32-entry TLB and
TLBR/TLBWI/TLBWR/TLBP, translation for the 32- and 64-bit Kernel, Supervisor and User
segments, exception entry with EPC, Cause.BD/CE/ExcCode and the vectors, the Watch
exception, the interrupt pins, NMI and soft reset); CFC0/CTC0 (inert); MTC0 moving 64
bits; the step that takes interrupts at the boundary and an excepting instruction's
exception after its handler, **keeping rt** (rung 1's open item: a load raising Address
Error leaves rt unchanged: `test_a_load_raising_address_error_leaves_rt_unchanged` and a
seeded fault). docs/cp0-tlb.md has each register's evidence; decisions.md rows 8-20 the
provisional choices.

Not built: BC0F/BC0T/BC0FL/BC0TL (decision 20), the cache-error exception (rung 4), the
bus-error exceptions (no board raises them; SysAD has no error signal in `bus.py` yet),
TLB shutdown (U7), the CP0 hazards (rung 6) and an exception's cost (rung 5).

Board interface (rung 2): `set_interrupt_pins(level)` (Int4-0, level-sensitive), `nmi()`,
`reset(cold=False)` (soft reset); n64-python's branch `krom-cp0` wires the MI to Int0.

## Rung 3: the board and the lockstep

Board: `run_krom.py --folder CP1` in n64-python's worktree (branch `krom-cp1`; `KROM_N64` =
this repository's `reference/src/krom-n64`, this core first on `PYTHONPATH`, PyPy, 6 jobs:
about one minute). Every PASS/FAIL program shows only PASS and its picture's words; every
picture matches pixel for pixel, the 17 table programs (COP1FullMode, FPUCompare) by
their whole screens.

Lockstep: `nice taskset -c 0-19,21-31 python3 validation/run_cputest.py --folder CP1 -- --resync`
(replay; `--live` records anew from MAME). Lines from the instruction after the entry to the
first arrival at the final loop; classified as in validation.md "Rung 3 results".

| ROM | Lines | Classified | ROM | Lines | Classified |
| --- | ---: | ---: | --- | ---: | ---: |
| CP1ABS | 1,256,141 | 7 | CP1CEQ | 1,414,409 | 0 |
| CP1ADD | 1,397,776 | 9 | CP1CF | 1,413,559 | 0 |
| CP1CEIL | 1,542,088 | 25 | CP1CLE | 1,414,409 | 0 |
| COP1FullMode | 1,470,343 | 0 | CP1CLT | 1,414,409 | 0 |
| CP1CVT | 1,626,660 | 15 | CP1CNGE | 1,415,259 | 0 |
| CP1DIV | 1,397,785 | 11 | CP1CNGL | 1,415,259 | 0 |
| CP1FLOOR | 1,543,788 | 25 | CP1CNGLE | 1,416,109 | 0 |
| CP1MUL | 1,397,792 | 12 | CP1CNGT | 1,415,259 | 0 |
| CP1NEG | 1,256,135 | 7 | CP1COLE | 1,415,259 | 0 |
| CP1ROUND | 1,543,788 | 25 | CP1COLT | 1,415,259 | 0 |
| CP1SQRT | 1,148,575 | 7 | CP1CSEQ | 1,415,259 | 0 |
| CP1SUB | 1,397,783 | 7 | CP1CSF | 1,414,409 | 0 |
| CP1TRUNC | 1,543,788 | 25 | CP1CUEQ | 1,415,259 | 0 |
| CP1TIMINGNTSC | 128,025,001 | 2,470,719 | | | |
| FPUCompare-c.eq.s .. c.un.s (16) | 1,464,447-1,464,604 each, 23,431,909 in all | 13 each in LE, LT, NGE, NGL, NGLE, NGT, SEQ, SF (104); 0 in the 8 others | CP1CULE, CP1CULT, CP1CUN | 1,415,259, 1,415,259, 1,414,409 | 0 |

**Seeded faults through the lockstep** (`scripts/seeded_faults.py --rung3-only --lockstep
CP1ADD CP1CVT COP1FullMode FPUCompare-c.lt.s CP1ROUND --python pypy3.11`):
1 / 8 caught (the FR = 0 pairing reversed, by COP1FullMode). Missed, each for a reason:
krom's programs round to nearest (RP ignored), never read FCR31 after an inexact operation
and MAME leaves its Cause and Flag bits anyway (flags not sticky, Cause not replaced: the
mutants differ from MAME only in classified bits), run with CU1 set (CU1 unchecked), hold
no denormal (a denormal not trapping), run in full mode for arithmetic (fs's bit 0), and
use one NaN, 0x7FBFFFFF, only in compares, where the mutant's extra V bits differ from MAME
only in FCR31's classified Cause and Flag bits (the NaN kinds; the board's FPUCompare
screens would show them).
The unit tests catch all eight.

The FPUCompare differences are the eight conditions that raise V on the NaN column (the
signalling ones, and every condition on a signalling NaN): MAME leaves FCR31's V bits.

## What rung 3 built, and what it did not

Built (era3-27): `_softfloat.py` (the integer soft-float: rounding in four modes, the
special operands, overflow, underflow and the FS flush, every conversion of UM Table 7-8,
the compare), `_fpu.py` (every COP1 handler of Figure 17-3: LWC1/SWC1/LDC1/SDC1,
MTC1/MFC1/DMTC1/DMFC1, CTC1/CFC1, BC1F/BC1T/BC1FL/BC1TL, ADD/SUB/MUL/DIV/SQRT/ABS/MOV/NEG
in S and D, CVT, ROUND, TRUNC, CEIL, FLOOR, C.cond), the FR = 0 pairing, the primitive
`_fr`, a faulting LWC1/LDC1 keeping its register (cpu.py), the rung-3 lockstep
(`--rung3`, `--cp1`, two MAME classes) and n64-python's `run_krom.py --folder CP1` (its
branch `krom-cp1`). docs/fpu.md has the account, decisions.md rows 21-32 the provisional
choices.

Not built: the FPU latencies and the trivial-case two-cycle completions (rung 5), the
multiplication bug of early steppings (U9), COP2 (MFC2 and the rest still raise "later
rung"; nemu64-test's `cop2` group reaches MFC2: era3-28).

## What rung 4 built, and what it did not

Built (2026-12-08): `cache.py` (both caches with their tags, valid and dirty bits and data,
the line fills and write-backs, every CACHE operation of UM p.404 as the console does them,
the write buffer, a miss's stall from UM Tables 11-1 and 11-2), the bus method `_cache_op`
(CACHE's translation and AdEL), the cache attribute of each translation (`xlat_cached`:
Config.K0, the TLB's C, xkphys), Random's reset two instructions after an MTC0 to Wired;
the snapshot carries all of it. docs/caches.md is the account, decisions.md rows 43-51 the
provisional choices. Not built: the COp, DCB, LDI and multiply interlocks, the cache-miss
restart's phase (rung 5); the cache-error exception (no parity on this part, UM B.1.2).
N64-Cache-Emulation-Tests owed (no prebuilt ROM; no licence: built and run from
emu-tools-gpl only, which does not build it yet; this repository's pin was dropped
2026-12-21).

## What rung 5 built, and what it did not

Built (2026-12-08): `pipeline.py` (the per-row timing table, the load interlock with the
N64's raw-field reading, the FPU's times, trivial cases and interlock, the exception
entry's cost), the step's order of charges, Count's phase after a write and IP7's lag
(`cp0.py`), the stall state in the snapshot (`load_dest`, `fpu_dest`, `count_phase`,
`ip7_due`). docs/timing.md "Rung 5 as built" is the account, decisions.md rows 52-60 the
provisional choices. Not built: ITM, DCB's store-then-load stall, CP0I, the CP0 hazards
(rung 6), the cycle build's stage-level corners (above), interrupts' entry cost.

## Next

Rung 6 (CP0 hazards, the `cop0hazard` build), with the `cycle` build's corners (a branch in
a delay slot is done: decision 63, 2026-12-23): self-modifying code inside a fetched block, a CTC1-raised exception's staging. LWR/LDR's
BadVAddr on a TLB miss (decision 41) and CFC2/CTC2's latch (decision 36) stay HYPOTHESIS.
