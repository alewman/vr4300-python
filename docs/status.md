<!-- SPDX-License-Identifier: MIT -->
# Status

Every rung, its command, its count, and the date measured. The commit is the one that
records this file's numbers (`git log -1 -- docs/status.md`); counts were measured on the
tree of that commit. Runs used `nice taskset -c 0-19,21-31` on a shared machine (load
10-15 from other agents).

## Rungs

| Rung | Judge | Count | Measured |
| --- | --- | --- | --- |
| 0 decode | UM Figures 16-1 and 17-3 (tier 2), transcribed in `data/um-opcode-figures.txt` | 672 cells (primary, SPECIAL, CP0 function 64 each; REGIMM, COPz rs and rt for z = 0-2 32 each; COP1 S/D/W/L 64 each); every cell decodes to its own row with its other bits clear, set and random (10 words each); reserved cells raise what the figure's key says (docs/decode.md) | 2026-12-04 |
| 0 disassembler | MAME 0.285, krom CPUADD from the cartridge entry, 60 frames (tier 5) | **35,623,888 / 35,623,888** lines (5,009 word/address pairs, 369 distinct words, 17 mnemonics) | 2026-12-04 |
| 0 disassembler | MAME 0.285 `dasm` probe over every decode cell (tier 5) | 3,722 / 4,176 words identical; the other 454 in 9 known classes where MAME's MIPS IV decoder and the VR4300's figure disagree; **0 unexplained** (docs/disassembler.md) | 2026-12-04 |
| 0 handler lint | docs/handler-subset.md | the 4 built handlers keep to the subset; the lint catches 23 seeded faults, two data accesses, 3 effects outside their class (42 tests) | 2026-12-04 |
| 0 registers, bus | UM 6.4.4, chapter 12 (tier 2) | cold reset as UM 6.4.4; snapshots round-trip through JSON and continue identically; SysAD single 1-4 bytes, blocks 2/4/8 words; misaligned accesses raise AdEL/AdES | 2026-12-04 |
| 0 gate | seeded one-line faults (`scripts/seeded_faults.py`) | **16 / 16** caught | 2026-12-04 |
| 1-6 | not started (era3-05: rung 1) | | |

"Matches MAME" is about the disassembler's text and the agreement of two decoders, not about
hardware. The decode's authority is the manual (tier 2); where the manual leaves a cell's
behaviour open, the choice is provisional and named (docs/decode.md, C6-C8).

## Commands (the gate)

```sh
cd vr4300-python
python3 -m venv .venv && .venv/bin/pip install "pytest>=8"                 # once
~/.local/bin/pypy3.11 -m venv .venv-pypy && .venv-pypy/bin/pip install "pytest>=8"
nice .venv/bin/python -m pytest -q                                           # 817 passed (CPython 3.14.4)
nice env PYPY_GC_NURSERY=1M .venv-pypy/bin/python -m pytest -q               # 817 passed (PyPy 7.3.23, Python 3.11)
python3 scripts/gen_decode.py --check                                        # decode table up to date
nice python3 scripts/seeded_faults.py --python .venv/bin/python             # 16 / 16 caught (about 8 min)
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

## What rung 0 built, and what it did not

Built: `_decode.py` (generated), `disasm.py`, `bus.py` (the SysAD request protocol and a
RAM responder for tests), `state.py` (`ChipState`), `cpu.py` (`VR4300`: registers, cold
reset, `step()` with dispatch, the figure-mark checks `gate()`, the delay slot and nullify
plumbing, the bus methods for kseg0/kseg1), `_system.py` and `_fpu.py` (the reserved,
phi and unimplemented cells, SYNC), `_bits.py` (pure helpers).

Not built, and where `step()` stops with `NotImplementedError` naming the rung: every
other handler (rung 1 integer, rung 2 CP0/TLB/CACHE/COP2, rung 3 FPU), exception entry
(rung 2), mapped addresses (rung 2), soft reset and NMI (rung 2), the caches and write
buffer (rung 4: until then kseg0 is reached uncached and instruction fetches are single
word reads), stall timing (rung 5: each instruction costs one PCycle plus its bus time).

## Next

era3-05 (rung 1): the integer handlers in `_arith.py` ... `_loadstore.py`, keeping to
docs/handler-subset.md (the lint picks every new handler up), and MAME register lockstep on
krom's CPUTest from the cartridge entry (`scripts/mame_trace.py` without `--no-regs`).
