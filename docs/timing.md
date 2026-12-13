<!-- SPDX-License-Identifier: MIT -->
# Timing: pipeline, interlocks, caches, write buffer, SysAD

Sources: UM chapter 4 (pipeline), 11 (caches), 12 (system interface), Table 3-12
(multiply/divide), Table 7-14 (FPU). Tier 2 unless marked. TEST ROM lines are
nemu64-test's expectations (tier 3).

## The pipeline (UM 4.1, p.90-93)

Five stages, one PCycle each, each PCycle split into phases F1/F2:

| Stage | Work begun there (UM Table 4-1) |
| --- | --- |
| IC | instruction cache fetch; micro-TLB read |
| RF | I-cache tag check; register file read; decode; instruction virtual address (branches); branch compare |
| EX | ALU; data virtual address |
| DC | data cache read; joint-TLB read (data); load alignment; data cache tag check |
| WB | data cache write; register file write |

- Branch delay: one slot (UM 4.2); the target's IC follows the delay slot's.
- Load delay: the next instruction may use the loaded register; a 1-cycle **LDI**
  interlock is inserted (UM 4.3, 4.6.5), imprecisely detected on the N64 (start-here.md).
- Store then load: a store keeps the D-cache busy in DC and WB; an immediately following
  D-cache access stalls one PCycle (UM p.61, "Store Delay Slot"; 4.6.7 DCB).

## Interlocks (UM 4.6, p.106-113)

| Interlock | Stage | Cost (UM) |
| --- | --- | --- |
| ITM, instruction micro-TLB miss | RF | 3 PCycles to refill from the JTLB |
| ICB, I-cache busy (miss) | RF | until the whole 32-byte line is in the cache (bus-dependent: board) |
| MCI, multicycle instruction | EX | the instruction's latency (MULT 5, DIV 37, DMULT 8, DDIV 69 PCycles; FPU Table 7-14) |
| LDI, load use | EX | 1, plus the DCB time on a miss, plus 1 |
| DCM, D-cache miss | DC | 1 for the detection, then DCB |
| DCB, D-cache busy | DC | store-then-access 1; a miss until the 16-byte line is read (board) |
| COp, CACHE instruction | DC | an I-cache op until done; some D-cache ops 2 PCycles |
| CP0I, CP0 bypass | DC | 1 (an exception's CP0 write in WB against a CP0 read in DC) |

Priorities when several arise: UM 4.7.4-4.7.8 (a DC stall resolves before an RF stall;
EX may complete a multicycle op unless a load dependency exists).

**The integer multiply/divide stalls the whole pipeline**, not only a later MFHI/MFLO:
UM p.76 ("the VR4300 stalls the entire pipeline"), and TEST ROM: nemu64-test
`timing` "MULT; MFLO" 6 cycles, "MULT; 1 NOP; MFLO" 7, "MULT; 4 NOPs; MFLO" 10 (each NOP
adds one: the stall is not hidden by independent work); DIV; MFLO 38; DDIV; MFLO 70.
This differs from the R4000 (whose HI/LO interlock only stalls a reader), so an R4000-based
mental model gives the wrong cycles (C4).

## Caches (UM chapter 11, p.274-285)

- I-cache: 16 KB, direct mapped, 512 lines of 32 bytes, index VA[13:5], physical tag
  PA[31:12] + valid.
- D-cache: 8 KB, direct mapped, write-back, 512 lines of 16 bytes, index VA[12:4], tag
  PA[31:12] + valid + dirty.
- Cache attribute from the TLB entry's C field, or Config.K0 for kseg0; kseg1 uncached.
- CACHE instruction (UM p.402-405): op[1:0] selects I or D; op[4:2]: Index_Invalidate (I)
  / Index_Write_Back_Invalidate (D), Index_Load_Tag, Index_Store_Tag,
  Create_Dirty_Exclusive (D), Hit_Invalidate, Hit_Write_Back_Invalidate (D) / Fill (I),
  Hit_Write_Back (D: if dirty; I: "unconditionally"). Undefined: unlisted combinations, a
  secondary cache, uncached addresses (U12: what hardware does there).
- **The N64 needs the caches modelled.** Games and libultra rely on writeback and
  invalidation around DMA (osWritebackDCache before a PI/SP DMA reads RDRAM; osInvalDCache
  after a DMA writes it): a core without a D-cache shows DMA data the hardware would hide
  (stale lines) and hides bugs the hardware shows. Test ROMs:
  `Mr-Wiseguy/N64-Cache-Emulation-Tests` (stale lines and writeback), nemu64-test `cache`
  (53 tests, incl. "UnusedBitsInCacheReadWrite"). The cost is also the speed: every load and
  store does a tag check in Python (domains-and-speed in n64-python).

## Write buffer (UM 4.9, p.120)

Four entries, each a physical address, a size and up to a doubleword; it holds uncached
stores and the dirty line of a miss; "the pipeline continues"; a load or store needing the
bus while the buffer is full stalls. The text also says it holds "eight words (32 bytes),
equal to the data cache line size", but the D-cache line is 16 bytes (C1). The order of a
buffered uncached store against a later uncached load to an RCP register is observable
(an RCP register write followed by a read of a status register): the board needs to see
the store first, so the buffer drains in order before a read goes out (UM chapter 12
"Successive Processing of Request"; to be read in full at rung 6).

## SysAD (UM chapter 12)

Processor requests: single read (1 to 8 bytes), block read (an I-cache line = 8 words, a
D-cache line = 4 words), single write, block write (a dirty line). External requests
(the RCP does not use them on the N64 as far as we know: U13). The VR4300 side of each
transaction is the core's; how many SClocks the RCP takes to answer is the board's (n64brew:
SysAD Interface, RDRAM Interface and the RI registers; the board's Phase 0).
PClock:SClock is 3:2 on the N64 (93.75 : 62.5 MHz), so a bus transaction's length in PCycles
is not an integer number of SClocks: the core keeps time in PClock half-phases or in
MasterClock thirds. **Recommended: time in units of 1/3 of a PCycle-pair**, i.e. the
VR4300 counts in PClock cycles and the board's SClock events are placed at multiples of
1.5 PClocks, kept exact as integers by counting in units of half a PClock (one SClock =
3 half-PClocks). The Count register then advances every 4 half-PClocks.

## The modelling level (charter axis B)

| Option | What it models | Evidence available | Cost |
| --- | --- | --- | --- |
| instruction | results; a fixed cycle cost per instruction (MAME: 1) | DOC + tests | cheapest |
| **instruction + stall accounting** (recommended) | results; per-instruction base 1 PCycle plus the interlocks of UM 4.6 computed from a small pipeline state (last load's destination, multiply busy-until, D-cache busy, the write buffer), cache hits and misses with the bus time the board returns | UM chapter 4 tables; nemu64-test `timing` (18 tests) and `cache`; n64-systemtest `cycle`/`timing` features | moderate |
| cycle (stage by stage) | every stage of every instruction each PCycle, as cen64 does | the same; no extra judge decides stage-internal behaviour | 3-5x the above in Python |

The charter's era 3 row says "transaction level appears in specifications". For the
VR4300 the recommendation is **instruction-level semantics with transaction-level bus
timing and the documented interlocks as stall rules**, because (1) every judge we can run
observes cycles only through Count (half-PClock resolution) and through bus order, (2) the
UM gives interlocks as rules with fixed costs, and (3) a stage-by-stage model adds no
observable the judges can check. A stage-level model stays possible later (it would be a
refinement inside the same core, judged by the same timing tests). Handoff Open
decision 2.

## Rung 5 as built (2026-12-08)

The code is `src/vr4300_python/pipeline.py` (the mixin `Pipeline`: the per-row timing
table, the load and FPU interlocks, the exception entry's cost, `fpu_cycles`), called
from `step()` in `cpu.py`; Count's phase and IP7's lag are in `cp0.py`. Tests:
`tests/test_pipeline.py` (24, one or more per statement or test row). Seeded faults: the
20 after `RUNG5` in `scripts/seeded_faults.py`. The judge is nemu64-test 9a8b9f7's
`timing` feature build through n64-python's board (tier 3: its author's console runs, not
ours); every rule below names the test row it was taken from, or says FITTED or
HYPOTHESIS. Decisions 52-60 hold the provisional choices.

The step charges, in this order: the interlock stall (before the handler: an EX-stage
stall precedes the DC-stage data access, UM 4.6.5), the handler with its bus time, the
multicycle extra (after the handler: of the rows that have one, only CACHE makes a bus
request, a write-back, which therefore goes out before its extra PCycles: HYPOTHESIS),
the nullified slot's PCycle, one PCycle, and for an
exception the FPU operation's time and the entry's cost. Where in its PCycles an
instruction's bus request falls is HYPOTHESIS beyond that order (decision 60).

| Rule | Cost (PCycles, total) | Evidence |
| --- | --- | --- |
| a simple instruction | 1 | UM 4.1; TEST ROM `PreciseMeasureJustNOPs` |
| MULT(U), DMULT(U), DIV(U), DDIV(U) | 5, 8, 37, 69; the whole pipeline waits (MFHI/MFLO never do) | UM Table 3-12, p.76; TEST ROM `SingleInstructionCPUTiming`, `HiLoInterlockTiming` |
| MTC0, DMTC0 | 2 | TEST ROM `SingleInstructionCPUTiming` ("Writes need 2 cycles"); the cause unknown |
| ERET | 2 | FITTED: `Exceptions` Roundtrip (BREAK 15) against JustFire (5), the handler's own instructions counted; no row times ERET alone |
| CACHE | 6 | TEST ROM `CPURegisterDependency` (D Index_Load_Tag); every other operation HYPOTHESIS (UM 4.6.8: "some D-cache ops 2 PCycles", I-cache ops "until complete") |
| a likely branch not taken | its nullified slot still takes its PCycle | UM 4.2; TEST ROM `LikelyBranchCycleCount` |
| the load interlock (LDI) | +1 when the previous instruction loaded a GPR (the loads, LL/LLD, MFC0/DMFC0; not into r0) that the next instruction's raw fields name: rs and rt for SPECIAL, REGIMM, I-type, loads and stores, COP0 rows; rt only for COP1 rows; rs only for LWC1/SWC1/LDC1/SDC1; none for J/JAL | UM 4.3, 4.6.5; decision 4 (imprecise: n64brew, OBSERVED); TEST ROM `CPURegisterDependency` (352 values) |
| an exception's entry | +3 (Syscall, Breakpoint, RI, CpU) or +4 (Ov, Tr, AdEL/AdES, FPE, TLB, Watch) PCycles after the instruction's own; the ROM's figures (5, 6) end one PCycle later, at the handler's MFC0 | UM 4.7 (2 PCycles' stall and the abort); TEST ROM `Exceptions` (the classes); TLB, Watch and fetch-stage exceptions HYPOTHESIS (no row); interrupts, NMI and resets still cost nothing (decision 17, HYPOTHESIS) |
| an FPU operation | ADD/SUB 3, MUL.S 5, MUL.D 8, DIV.S/SQRT.S 29, DIV.D/SQRT.D 58, ROUND/TRUNC/CEIL/FLOOR/CVT to W or L 5, CVT.S/D.W/L 5, CVT.S.D 2, CVT.D.S, ABS, NEG, MOV, C.cond 1 | DOC UM Table 7-14; TEST ROM `COP1Instructions32`, `COP1Instructions64` |
| the trivial cases | 2: ADD/SUB/DIV with a zero, infinity, NaN or denormal operand; MUL also with a power of two; SQRT of a negative value, zero, infinity, NaN, denormal; CVT from W/L of zero, or of a long too large (E); a conversion to W/L that raises E on a NaN, denormal or infinity, to W on \|x\| >= 2^32, to L on any value too large | TEST ROM, same tests (their comments: "MUL.S has these trivial cases: NAN, INFINITY, NEG_INFINITY, 0, -0, underflows and any power of two"; "Too large numbers are trivial if exponent >= 0b10011111") |
| an FPU operation that traps | its time, then the entry (+4) | TEST ROM `COP1Instructions32` (JustFire rows: cycles + 5); an S/D operation in the W or L format runs a trivial case's 2 first (`Exceptions`: 7) |
| the FPU interlock | +1 when an FPU operation's raw fs or ft field names the previous FPU operation's fd (single-input operations too, through their unused ft field); MTC1/DMTC1 set none; compares write no fd | TEST ROM `COP1RegisterDependency` ("Instructions with a single input ... still creates a dependency on it"; "MTC1 never creates a dependency") |
| a write to Count | sets the phase of Count's divide-by-two: an increment due one PCycle into the writing instruction, then every two PCycles; the first two swallowed, so the next three instructions after a 2-PCycle MTC0 read the value written and the first increment is seen five PClocks after the write's start | TEST ROM `HalfCycleExactCalibration` (the phase, decision 52); TEST ROM cop0 `CountHazards` and libdragon `test_ticks` (the absolute reads, decision 62) |
| Count reaching Compare | IP7 visible one PClock later; a write to Compare cancels one on its way | FITTED to cop0 `CompareInterruptSignalling2` (decision 53); the cancel HYPOTHESIS |

Not built: the ITM stall (the micro-TLB is not modelled: no judge sees it, HYPOTHESIS that
none of ours would); the store-then-load DCB stall (`CachedLoadsAndStoreTiming`'s single
instructions and `CPURegisterDependency`'s store rows pass without it: no row puts a
load right after a store); CP0I; the CP0 hazards (rung 6); the multiplication bug (U9).
A miss's and an uncached read's cost are the core's fixed share (a miss's stall, which an
uncached read now has too: decision 61) plus the board's answer; judged together with
n64-python M6's RDRAM time by nemu64-test's `LoadMiss*` and `LoadFromUncached*` rows
(26 / 26 with both), the split between the two shares HYPOTHESIS.
