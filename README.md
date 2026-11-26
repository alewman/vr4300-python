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

**Status (2026-11-25): Phase 0 only.** Documents, pinned references, fetch scripts, a
MAME trace recipe that ran, and the handoff brief. **No emulator code.** Local git only,
no remote.

Start with [docs/start-here.md](docs/start-here.md), then
[docs/handoff-brief.md](docs/handoff-brief.md).

```sh
python -I scripts/fetch_references.py          # manuals, test ROMs, comparators -> reference/
python -I scripts/fetch_wiki.py                # pinned n64brew wiki revisions -> reference/wiki/
MAME_ROMPATH=... python -I scripts/mame_trace.py reference/src/krom-n64/CPUTest/CPU/ADD/CPUADD.N64
```

Nothing fetched is committed (`reference/` is ignored). The test ROMs fetched include
Nintendo's IPL3 boot code inside their headers (most homebrew built with the old
toolchains carries the CIC-6102 IPL3): never commit, copy or ship them.

Licence: MIT (LICENSE). Every source file carries an SPDX header.
