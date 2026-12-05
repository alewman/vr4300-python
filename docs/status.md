<!-- SPDX-License-Identifier: MIT -->
# Status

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
| 2-6 | not started | | |

"Matches MAME" is about the disassembler's text and the agreement of two decoders, not about
hardware. The decode's authority is the manual (tier 2); where the manual leaves a cell's
behaviour open, the choice is provisional and named (docs/decode.md, C6-C8).

## Commands (the gate)

```sh
cd vr4300-python
python3 -m venv .venv && .venv/bin/pip install "pytest>=8"                 # once
~/.local/bin/pypy3.11 -m venv .venv-pypy && .venv-pypy/bin/pip install "pytest>=8"
nice .venv/bin/python -m pytest -q                                           # 1744 passed (CPython 3.14.4)
nice env PYPY_GC_NURSERY=1M .venv-pypy/bin/python -m pytest -q               # 1744 passed (PyPy 7.3.23, Python 3.11)
python3 scripts/gen_decode.py --check                                        # decode table up to date
nice python3 scripts/seeded_faults.py --python .venv/bin/python             # 24 / 24 caught (about 25 min)
nice python3 validation/run_cputest.py -- --resync                           # rung 1 replay: 45 / 45 (about 5 min; CPUTIMINGNTSC alone 3); without --resync the five ROMs with classified MAME differences stop at their first one (40 / 45)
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
nice env PYPY_GC_NURSERY=1M ~/.local/bin/pypy3.11 scripts/compare_disasm.py \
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

Not built: exception entry (traps, overflow, address errors, SYSCALL and BREAK raise their
ExcCode and `step()` stops with `NotImplementedError`: rung 2; when it is built, a load
that raises Address Error must leave rt unchanged, which the handlers do not yet ensure),
CFC0/CTC0, the TLB operations and CACHE (rung 2/4), CP0's side effects and writable bits
(rung 2), the FPU (rung 3).

Provisional (each marked in its module): the N64 deviations (n64brew, OBSERVED; decision
4), divide by zero (nemu64-test and krom's PNGs; HYPOTHESIS until nemu64-test runs, U1/U3),
LWR sign-extending where the manual says "not affected (in 32-bit mode)", a partial
doubleword store as two single writes, MTC0 keeping the value sign-extended, a successful
SC leaving the LLbit set.

## Next

Rung 1 is closed by the board-side judges above (era3-12, 2026-12-04). Rung 2 next:
exception entry first (the traps and overflow handlers already raise their codes), with the
open item that a load raising Address Error leaves rt unchanged. nemu64-test (built by
n64-python M1) runs once rungs 2-3 exist: its libdragon IPL3 needs `SWC1`, its runner
`CTC1` and exception entry; its `arithmetic` group then settles U1/U3 and the deviations.
CACHE has no effect until rung 4 (`03e5131`, raised by n64-python M1: every IPL3 runs it).
