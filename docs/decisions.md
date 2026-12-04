<!-- SPDX-License-Identifier: MIT -->
# Decisions

Where each open decision at the end of [handoff-brief.md](handoff-brief.md) stands, recorded
2026-12-04 (work-queue task era3-04) so the build never stops to ask. The brief stays the
Phase 0's record; this file is the current status.

- **taken (provisional)**: a chip-level or structural choice, taken by default under Aubrey's
  rule of 2026-11-12 (take the Phase 0's recommendation, mark it provisional); the row says
  what would change it.
- **settled**: answered by a family rule or a later decision, cited.
- **Aubrey**: a policy question only Aubrey answers; the build proceeds on the stated fallback.

Counts: 5 taken (provisional), 1 settled, 1 Aubrey.

| # | Decision | Status | What the build does |
| --- | --- | --- | --- |
| 1 | Names | taken (provisional) | Repository `vr4300-python`, package `vr4300_python` (the family's naming rule), chip class `VR4300`, snapshot `ChipState`. Time is counted in half-PClocks (handoff-brief; one SClock = 3 half-PClocks at the N64's 2:3 ratio, Count advances every 4). |
| 2 | Modelling level | taken (provisional) | Instruction-level semantics; a transaction-level SysAD bus (single reads and writes of 1-4 bytes, blocks of 2, 4 and 8 words: UM Tables 12-4 to 12-9); the interlocks of UM 4.6 as stall rules computed from a small pipeline state; the I-cache, D-cache and write buffer modelled (timing.md). A stage-by-stage model stays possible as a refinement inside the core, judged by the same timing tests; it would change this row. |
| 3 | Build nemu64-test | taken (provisional) | Built later, in era3-12 (n64-python M1), in a scratch directory outside the repository, after checking `nust64`'s licence on crates.io and adding it to sources.md; the built ROM's SHA-256 is pinned in the repository, the ROM itself never committed. It boots with libdragon's open IPL3 (Unlicense), so no Nintendo code is involved. |
| 4 | The N64 deviations | taken (provisional) | SRA/SRAV take their bits from the whole 64-bit register, MULT/DIV leak the upper bits of inputs that are not sign-extended, and the load interlock compares register fields (imprecise): modelled as hardware does (n64brew: VR4300, tier 3, OBSERVED by the wiki's authors), with the manual's wording cited as the reason the line looks wrong (start-here.md, items 1-3; C5). The multiplication bug of early steppings is **not modelled** until a judge exists (U9). A test-ROM verdict against any of the three would change this row. Rung 1 (era3-05) built the first two (`_shift.py`, `_muldiv.py`), with nemu64-test's MULT vectors as unit tests; krom's CPUTest programs do not exercise them (they load sign-extended words). Divide by zero follows nemu64-test div.rs and krom's PNGs (HYPOTHESIS, U1/U3). |
| 5 | Semantics in a restricted form | taken (provisional) | The decode is generated from UM Figure 16-1 and Figure 17-3 (`scripts/gen_decode.py`, `data/um-opcode-figures.txt`); the handlers keep to the subset named in [handler-subset.md](handler-subset.md), checked from rung 0 by `tests/test_handler_subset.py`, which also proves it can fail on seeded faults. A later proposal for the JIT path (emulator-lineage docs/proposals/2026-11-jit.md) would change the subset, not the rule. |
| 6 | Local until rung 3 | Aubrey | The flip to public is his. Fallback in force: local git only, no remote, through rung 3; then a provenance check (nothing from GPL source, nothing of Nintendo's) and the family's minimal CI (PyPy only), and the command is left for him. |
| 7 | sources.md rows | settled | emulator-lineage docs/sources.md already carries n64brew (CC BY-SA 4.0, facts only), nemu64-test and n64-systemtest (MIT), krom's PeterLemon/N64 (Unlicense), Dillonb/n64-tests and Mr-Wiseguy/N64-Cache-Emulation-Tests (no licence: run only), bigbass1997/n64-tests (BSD-2-Clause), cen64 (BSD-3-Clause except `rdp/`), ares (ISC), libdragon (Unlicense) and the NEC VR4300 and MIPS R4000/R4400 manuals (facts only), checked 2026-12-04. Not there yet: `nust64` (crates.io; era3-12 checks its licence before building) and MAME's `mips3` device files (their `license:` lines unchecked; MAME stays a closed box here, the binary run only). |
