<!-- SPDX-License-Identifier: MIT -->
# The decode table: from the manual's figures to `_decode.py`

Rung 0, 2026-12-04. The decode is generated from the manual, not from any emulator
(handoff-brief, decisions taken in advance): ares (ISC) and cen64 (BSD-3) were not opened.

## The chain

1. **The figures**, NEC VR4300 User's Manual U10504EJ7V0UMJ1: Figure 16-1 "VR4300 Opcode Bit
   Encoding" (printed pages 544-545) and Figure 17-3 "Bit Encoding for FPU Instructions"
   (pages 613-614). Tier 2 (DOC), facts only. The PDF pages were rendered and read by
   eye; `pdftotext -layout` misplaces cells of Figure 17-3's function table (it prints
   SUB under MUL).
2. **The transcription**, [`data/um-opcode-figures.txt`](../data/um-opcode-figures.txt):
   one line per figure row, its eight cells with the figure's marks in ASCII, and the
   printed page; and, for each FPU computational function, the formats its own page in
   chapter 17 says are valid (page cited per line).
3. **The generator**, `scripts/gen_decode.py`: makes concrete mnemonics (`MF` under COP0
   is `MFC0`; `ADD` under format S is `ADD.S`; `C.EQ` under D is `C.EQ.D`), the handler
   name, the family (module), and each instruction's own page in chapter 16 or 17 (read
   from the manual's page headers; the table `PAGES`). `--check` exits 1 when the file is
   stale.
4. **The table**, `src/vr4300_python/_decode.py` (generated; do not edit): one `Form` per
   value of each field: `PRIMARY`, `SPECIAL`, `REGIMM`, `COP_RS[z]` and `COP_RT[z]`
   (z = 0, 1, 2), `CP0_FUNCTION`, `COP1_FMT[fmt]` (S, D, W, L); 672 cells in all, and
   `decode(op)`, which walks them in the figure's order.

## What each mark does

| Figure mark | Where | Handler, or the check `step()` makes (`cpu.gate`) |
| --- | --- | --- |
| `*` asterisk | 16-1 (primary, SPECIAL, REGIMM); 17-3 (COP1 BC rt 04h-1Fh) | `_reserved`: Reserved Instruction (ExcCode 10) |
| gamma | 16-1 (COPz rs and rt) | `_reserved`: Reserved Instruction |
| gamma | 17-3 (COP1 rs, FPU function) | `_fpu_unimplemented`: FCR31 cause E, Floating-Point exception (ExcCode 15) |
| xi | 16-1 CP0 function 10h | `_reserved`: "a reserved instruction exception on only VR4300 processors" |
| phi | 16-1 CP0 function (58 cells) | `_phi`: no exception, nothing happens (HYPOTHESIS beyond "no exception": rung 2's judges) |
| delta | CACHE | runs; CP0 must be usable (Kernel mode or Status.CU0), else Coprocessor Unusable |
| chi | ERET | runs: "valid only on VR4000 series processors", which the VR4300 is |
| epsilon | 64-bit operations (DADD, LD, DMFC0...) | Reserved Instruction in 32-bit User or Supervisor mode (Status.UX/SX clear) |
| eta | 17-3: DMFC1, DMTC1, the L format, ROUND.L/TRUNC.L/CEIL.L/FLOOR.L, CVT.L | Unimplemented operation (ExcCode 15) in 32-bit User or Supervisor mode |
| (none: `fmt`) | a (format, function) pair the instruction's page does not list (ADD.W, CVT.S.S, C.EQ.L...) | `_fpu_unimplemented`, provisional (C7) |

Every coprocessor instruction (COPz, LWCz/SWCz/LDCz/SDCz) first needs Status.CUz set; CP0
is always usable in Kernel mode (UM 6.3.5). `gate()` checks the coprocessor first, then
epsilon/eta: the order is HYPOTHESIS (UM Figure 4-12 puts CPU before RSVD in the RF stage).

## Contradictions and choices (continuing handoff-brief's C1-C5)

- **C6. The two figures mark COP1's unused rs values differently.** Figure 16-1's COPz rs
  table marks rs 03h, 07h and 09h-0Fh gamma (Reserved Instruction) for every coprocessor;
  Figure 17-3's own "sub" table marks the same cells, and the unused formats 12h, 13h,
  16h-1Fh, gamma under its own key (Unimplemented Operation). **Taken (provisional):**
  COP1 follows Figure 17-3, the more specific figure; COP0 and COP2 follow 16-1. Judge:
  nemu64-test `cop1` and `cop_unusable` (rung 3).
- **C7. Invalid (format, function) pairs.** Figure 17-3 names a function for every format
  but each instruction's page says which formats are valid ("valid only in the single- and
  double-precision floating-point formats", ADD.fmt p.560; CVT.S from D, W, L p.577). The
  pages do not say what an invalid pair does. **Taken (provisional):** Unimplemented
  Operation, as for the gamma cells (n64brew: COP1 lists "N/A" and "doesn't exist" for
  those conversions, tier 3). Judge: nemu64-test `cop1` (rung 3).
- **C8. COP2 on a chip without CP2.** Figure 16-1 gives COP2 the full COPz encoding (MFC2,
  DMFC2, CFC2, MTC2, DMTC2, CTC2, BC2F/T/FL/TL, COP2) and LWC2/SWC2/LDC2/SDC2 primary
  slots; they decode as such, and what they do with Status.CU2 set is U5 (rung 2).
  DMFC2/DMTC2 have no page of their own (the figure only).
- **The CP0 function field alone selects TLBR..ERET.** The figure keys the CP0 function
  table on bits 5-0 under CO; the instruction pages draw bits 24-6 as zero. The decode
  follows the figure (bits 24-6 ignored): HYPOTHESIS, judged at rung 2. MAME's
  disassembler names these only with bits 24-6 clear (disassembler.md), which is text, not
  decode.

## Exit test (rung 0)

`tests/test_decode.py`: the committed table is the generated one; the transcription has
its 64 or 32 cells per table, four pages, and Figure 17-3's Opcode table names the same
cells as 16-1's; every one of the 672 cells decodes to its own row with its other bits
clear, set, and random (10 words per cell); the reserved counts are the hand counts of the
figure; the formats follow each page; the gate's checks; the built handlers live in their
family's module and cite their page.
