# vr4300-python

> **Lineage:** **vr4300-python** → vr4300-rust → vr4300-rust-fast (none built yet) ·
> fixes start in vr4300-python and flow down by merges ·
> [family charter](https://github.com/alewman/emulator-lineage/blob/main/docs/charter.md)

A readable, pure-Python **NEC VR4300** core, to be built: the 64-bit MIPS III CPU of the
Nintendo 64 (93.75 MHz), with its system control coprocessor (CP0: the TLB and
exceptions), its floating-point unit (CP1), its 16 KB instruction and 8 KB data caches,
its write buffer and its five-stage pipeline. The first board to use it is
[n64-python](../n64-python) (Phase 0 beside this one); the iQue Player and the 64DD are
the same CPU.

**Status (2026-12-04): rung 0 passes** ([docs/status.md](docs/status.md)). The decode
table is generated from the manual's opcode figures (UM Figures 16-1 and 17-3: 672 cells,
every one decoding to its own row); a disassembler prints MAME's text and agrees with MAME
0.285 on all 35,623,888 lines of krom's CPUADD trace and on every cell of a `dasm` probe
outside nine known classes where MAME's MIPS IV decoder and the VR4300 differ; the register
file, cold reset and snapshots, and the SysAD request protocol exist; the handlers keep to a
declared subset, linted from the first handler ([docs/handler-subset.md](docs/handler-subset.md)).
**No instruction semantics yet** (rung 1 is next). "Agrees with MAME" is about decoding and
text, not hardware. Local git only, no remote; the open decisions are recorded in
[docs/decisions.md](docs/decisions.md).

Start with [docs/start-here.md](docs/start-here.md), then
[docs/handoff-brief.md](docs/handoff-brief.md) and [docs/status.md](docs/status.md).

```sh
python3 -m venv .venv && .venv/bin/pip install "pytest>=8"
.venv/bin/python -m pytest -q                  # rung 0; PyPy 3.11 the same
python3 scripts/gen_decode.py --check          # the decode table matches the transcription
```

```sh
python -I scripts/fetch_references.py          # manuals, test ROMs, comparators -> reference/
python -I scripts/fetch_wiki.py                # pinned n64brew wiki revisions -> reference/wiki/
MAME_ROMPATH=... python -I scripts/mame_trace.py reference/src/krom-n64/CPUTest/CPU/ADD/CPUADD.N64 --opcode
MAME_ROMPATH=... python -I scripts/mame_dasm_probe.py reference/src/krom-n64/CPUTest/CPU/ADD/CPUADD.N64
```

Nothing fetched is committed (`reference/` is ignored). The test ROMs fetched include
Nintendo's IPL3 boot code inside their headers (most homebrew built with the old
toolchains carries the CIC-6102 IPL3): never commit, copy or ship them.

Licence: MIT (LICENSE). Every source file carries an SPDX header.
