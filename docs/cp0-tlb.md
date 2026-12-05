<!-- SPDX-License-Identifier: MIT -->
# CP0: the TLB, exceptions, interrupts and hazards

Sources: UM chapter 5 (memory management), chapter 6 (exceptions), chapter 14
(interrupts), chapter 19 (CP0 hazards); R4400 UM chapters 4-6. Tier 2 unless marked.
Test-ROM facts are from nemu64-test (`reference/src/nemu64-test`, MIT, tier 3: its author
writes the expectations from runs on real units; we have not run it: era3-28 does) and
krom's CPUTest/CP0 and CPUTest/Exceptions (Unlicense, tier 3: the author's expected
screens). By the charter's order a test ROM's verdict outranks the manual where they
differ; each such place is named below.

**Built at rung 2 (era3-26, 2026-12-04)** in `src/vr4300_python/cp0.py` behind the
primitives of [handler-subset.md](handler-subset.md) (`_cp0_read`, `_cp0_write`,
`_tlb_read`, `_tlb_write`, `_tlb_probe`), with the step in `cpu.py`. Instruction level: a
CP0 write is seen by the next instruction, and taking an exception costs nothing beyond
its instruction (the decisions taken in advance; the hazards are rung 6's, the cost rung
5's).

## Registers (UM Table 1-2, p.46)

MFC0 gives bits 31-0 sign-extended; DMFC0 the register as stored, a 32-bit register
zero-extended (TEST ROM: nemu64-test `Count`: DMFC0 after MTC0 0xFFFF0000 reads
0x00000000FFFF0000). **MTC0 moves all 64 bits of rt** to a 64-bit register, as DMTC0 does
(TEST ROM: `ContextMixedBitWriting`, `XContextMaskingMixed`, `ExceptPCNoMasking`; the
manual says "bits 31-0"); a 32-bit register keeps its low 32 bits.

| # | Register | Writable bits (stored width) | Side effects and notes | Evidence |
| --- | --- | --- | --- | --- |
| 0 | Index | 0x8000003F | P (bit 31) writable; TLBP writes it; bit 5 ignored by TLBR/TLBWI | DOC 5.4.1; TEST ROM IndexMasking |
| 1 | Random | none | 31 on cold reset and on a Wired write; after every instruction `31 if Random == Wired else (Random - 1) & 63` | DOC 5.4.2; TEST ROM RandomDecrement's model, RandomMasking |
| 2, 3 | EntryLo0/1 | 0x3FFFFFFF | | TEST ROM EntryLo0Masking(64) |
| 4 | Context | 0xFFFFFFFFFF800000 (PTEBase) | BadVPN2 (22-4) read-only, written by TLB exceptions **and address errors** | DOC 6.3.1; TEST ROM ContextMasking, krom ExceptionUnaligned (Context 0x00400000 for 0x80000001) |
| 5 | PageMask | 0x01FFE000 | | TEST ROM PageMaskMasking |
| 6 | Wired | 0x3F | a write sets Random to 31 | DOC 5.4.4; TEST ROM WiredMasking |
| 8 | BadVAddr | none (64 bits) | written by address errors and TLB exceptions | DOC 6.3.2; TEST ROM BadVAddrReadOnly |
| 9 | Count | 32 bits | +1 every two PClocks (four half-PClocks of `time`) | DOC 6.3.3; TEST ROM Count |
| 10 | EntryHi | 0xC00000FFFFFFE0FF | TLB exceptions write R and VPN2, keep ASID | DOC 5.4.3; TEST ROM EntryHiMasking |
| 11 | Compare | 32 bits | a write clears IP7; Count reaching Compare sets IP7 | DOC 6.3.4 |
| 12 | Status | 0xFF57FFFF (32 bits) | TS (21) read-only, bits 23 and 19 zero | DOC Figure 6-6; TEST ROM StatusMasking, StatusIs32Bit |
| 13 | Cause | 0x00000300 (IP1-0) | IP7 the timer, IP6-2 the Int4-0 pins, BD/CE/ExcCode by exception entry | DOC 6.3.6; TEST ROM krom COP0Cause |
| 14 | EPC | all 64 bits | | TEST ROM ExceptPCNoMasking |
| 15 | PRId | none | 0x0B22 (0x0B10 on early units, a machine-row parameter) | OBSERVED n64brew; TEST ROM ProcessorRevisionIdMasking |
| 16 | Config | 0x0F00800F (EP, BE, K0/CU) | EC read-only from the clock ratio; bits 23-16, 14-4 fixed 0x00066460 | DOC Figure 5-16; TEST ROM ConfigMasking |
| 17 | LLAddr | 32 bits | LL/LLD write bits 31-4 of the physical address | TEST ROM LLAddrIs32Bit, ll_sc.rs |
| 18, 19 | WatchLo, WatchHi | 0xFFFFFFFB, 0xF | the Watch exception on a load (R) or store (W) to the physical doubleword | DOC 6.3.8, 6.4.17 |
| 20 | XContext | 0xFFFFFFFE00000000 (PTEBase) | R (32-31) and BadVPN2 (30-4) written by TLB exceptions and address errors | DOC 6.3.9; TEST ROM XContextMasking, address_error_exception |
| 26 | PErr | 0xFF | | TEST ROM PErrMasking |
| 27 | CacheErr | none (0) | | TEST ROM CacheErrMasking |
| 28 | TagLo | 32 bits (the manual names fewer) | the CACHE tag transfer is rung 4's | TEST ROM TagLoMasking |
| 29 | TagHi | none (0) | | TEST ROM TagHiMasking |
| 30 | ErrorEPC | all 64 bits | NMI and soft reset write it | TEST ROM ErrorEPCNoMasking |
| 7, 21-25, 31 | reserved | | a read returns the last value written to **any** CP0 register (one latch, `cp0_latch`, in the snapshot) | TEST ROM UnusedRegisters* (three tests); the manual says nothing |

**CFC0, CTC0**: "not valid for CP0" (UM p.406/408); they do nothing and raise nothing
(TEST ROM: nemu64-test exception_instructions `COP0_RECOGNISED_RS`). BC0F/BC0T (nemu64-test:
"never taken") are not built yet (open item).

**Cold reset** sets what UM 6.4.4 names; the registers it calls undefined, and the TLB, are
0 (HYPOTHESIS: no judge sees them; krom's pictures show a launcher's state, not a cold
reset's, validation.md).

## The TLB (UM 5.1-5.4)

32 entries, each `mask, EntryHi, EntryLo0, EntryLo1, G` (five integers in `tlb`, in the
snapshot). TLBWI/TLBWR keep each EntryLo's PFN (25-6), C, D and V, G as the AND of both G
bits (UM Figure 5-10), EntryHi without the VPN2 bits under the mask, and the mask **in
pairs**: each pair of PageMask bits becomes 11 when its upper bit is set and 00 otherwise
(TEST ROM: nemu64-test `TLBWriteReadPageMask`, `TLBWriteReadBackEntry`; UM Table 5-7
calls other values undefined). TLBR gives G back in both EntryLo registers. TLBP writes
the matching index or Index = 0x80000000 (TEST ROM: `TLBPMatch`).

A match: VPN2 under the entry's mask (bits 31-13 in 32-bit mode; R and bits 39-13 in
64-bit mode, UM p.156), and the ASID unless G. The lowest matching index wins; two
matches ("TLB shutdown", Status.TS) are not modelled (HYPOTHESIS, U7). The odd page is
selected by the bit above the page offset. V clear: TLB Invalid; a store with D clear:
TLB Modification; no match: TLB Miss (refill).

## Translation (UM 5.2, Tables 5-1 to 5-5)

The mode is Kernel when KSU = 0 or EXL or ERL; the address space is 64-bit when the mode's
KX, SX or UX bit is set. In 32-bit mode the address is the sign extension of its bits
31-0 (HYPOTHESIS: the manual describes only 32-bit addresses there). 32-bit: kuseg/suseg/
useg mapped (unmapped in Kernel mode with ERL set, UM p.136), kseg0/kseg1 unmapped
(physical = virtual less the base), ksseg/sseg and kseg3 mapped, the rest an Address
Error. 64-bit: xkuseg (1 TB), xksseg, xkseg (to 0xC00000FF7FFFFFFF), cksseg and ckseg3
mapped; xkphys unmapped with bits 31-0 as the physical address and an Address Error when
bits 58-32 are not 0 (UM p.139); ckseg0/ckseg1 unmapped; the rest an Address Error.
Caches are not modelled yet (rung 4): kseg0 and cached pages are reached uncached.

## Exceptions (UM chapter 6) and their order

The step checks in UM 6.4.3's order: NMI, then an enabled interrupt at the instruction
boundary (it replaces the instruction: EPC points at it); then the fetch (Address Error,
TLB); the decode marks (Coprocessor Unusable before Reserved Instruction); the handler's
own (Syscall, Breakpoint, Trap, Overflow, the FPU's); its data access (Address Error, TLB
Miss/Invalid, Modification, Watch). The first raised wins. **An instruction that raises
an exception completes no register write**: the step puts rt back (the open item of rung
1: a load raising Address Error leaves rt unchanged).

Entry (UM Figure 6-14 (a)): when EXL was clear, EPC = the instruction (or the branch,
with Cause.BD set, for a delay slot); when EXL was set, EPC and BD stay (TEST ROM: krom's
TLBReadMissNestedDelay shows Cause 0x80000008 in the nested handler; MAME 0.285 clears
BD there). Cause.ExcCode is written, Cause.CE holds the coprocessor of a Coprocessor
Unusable exception and **0 for every other** (TEST ROM: krom's pictures, CE 3 before,
0 during; the manual calls it undefined). EXL is set.

Vectors (UM Tables 6-3, 6-4): base 0x80000000 (BEV clear) or 0xBFC00200 (BEV set; the
text's "0x8000 0180" for BEV is read as a misprint of the table); +0x000 TLB refill and
+0x080 XTLB refill, both only with EXL clear, the refill chosen by the current mode's
KX/SX/UX (TEST ROM: krom's TLB pictures, KX = 1: 0x80000080); +0x180 everything else
(a TLB miss with EXL set included). Cache Error (+0x100) is never raised until the caches
exist (rung 4).

Address errors write BadVAddr, Context and XContext (above), not EntryHi (HYPOTHESIS);
TLB exceptions write BadVAddr, Context, XContext and EntryHi. NMI and Soft Reset (UM
6.4.5-6.4.6) go to 0xBFC00000 with ERL, SR, BEV set and TS cleared (RP too on soft reset),
ErrorEPC = the PC (the branch for a delay slot; on soft reset only when ERL was clear).

The Watch exception is not raised while EXL is set (UM: "postponed": HYPOTHESIS that it
is dropped, not held).

## Interrupts (UM chapter 14)

Cause.IP7 is the timer (Count reaching Compare, crossing included when one step advances
Count by more than one); IP6-IP2 are the Int4-Int0 pins, level-sensitive, set by the board
through `set_interrupt_pins(level)` (bit n = Int n); IP1-IP0 are software. An interrupt is
taken at an instruction boundary when Status.IE = 1, EXL = 0, ERL = 0 and (IP & IM) != 0.
`nmi()` takes NMI at the next boundary; `reset(cold=False)` is a soft reset at once. On the
N64 the MI drives Int0 (IP2); n64-python wires it (branch `krom-cp0`, era3-28 merges). The
cycle at which a changed pin becomes visible (the source hazard of 3) is rung 6's (U8).

## CP0 hazards (UM chapter 19, Table 19-1, p.621)

The CP0 registers and the TLB are **not interlocked**; software must space instructions.
Table 19-1's numbers run up to 8, more stages than this pipeline has: a compatibility
guarantee, not this part's behaviour (C2). What code that breaks the rule sees is rung 6's,
judged by nemu64-test's `cop0hazard` tests. One such place is already known: nemu64-test's
`RandomDecrement` (a timing-level test) sees one decrement fewer three instructions after
an MTC0 to Wired than this core's instruction-level model (Random set to 31, then stepped
with the MTC0 itself).
