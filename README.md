# vr4300-python

> **Lineage:** **vr4300-python** → [vr4300-rust](../vr4300-rust) (rungs 0-3 transcribed
> line by line, pinned to `492d6b9`, every rung of its ladder identical: its docs/status.md)
> → vr4300-rust-fast (planned) ·
> fixes start in vr4300-python and flow down by merges ·
> [family charter](https://github.com/alewman/emulator-lineage/blob/main/docs/charter.md)

A readable, pure-Python **NEC VR4300** core, being built rung by rung: the 64-bit MIPS III
CPU of the Nintendo 64 (93.75 MHz), with its system control coprocessor (CP0: the TLB and
exceptions), its floating-point unit (CP1), its 16 KB instruction and 8 KB data caches,
its write buffer and its five-stage pipeline. The first board to use it is
[n64-python](../n64-python) (Phase 0 beside this one); the iQue Player and the 64DD are
the same CPU.

**Status (2026-12-08): rungs 0, 1, 2, 3 and 4 pass** ([docs/status.md](docs/status.md)). The
decode table is generated from the manual's opcode figures (UM Figures 16-1 and 17-3); a
disassembler prints MAME's text. **Rung 1** adds the whole integer ISA (32- and 64-bit
arithmetic, logic, shifts, multiply and divide, branches with delay slots and likely
forms, traps, aligned and unaligned loads and stores, LL/SC) in the declared handler subset
([docs/handler-subset.md](docs/handler-subset.md)), with the N64's observed deviations
(SRA/SRAV, MULT/DIV inputs) taken from n64brew; its gate runs each of krom's 45
CPUTest/CPU programs in register lockstep with MAME 0.285, and through n64-python's M1
Dillon's 26 ROMs pass and 44 of krom's 45 match their pictures' verdicts (the timing
program waits for the caches). **Rung 2** adds CP0 (every register's writable bits and
side effects), the 32-entry TLB and the 32- and 64-bit segments, exception entry with its
vectors, interrupts, NMI and soft reset ([docs/cp0-tlb.md](docs/cp0-tlb.md)); krom's
CPUTest/CP0 and CPUTest/Exceptions programs run through n64-python's board (17 of 19 show
their pictures' verdicts; one waits for the caches, one for the board's VI) and in
register lockstep with MAME, every difference classified (krom's pictures side with the
core in each class). **Rung 3** adds the FPU (CP1) over an integer soft-float (no host
float in the semantics: [docs/fpu.md](docs/fpu.md)): every instruction of UM chapter 17,
the four rounding modes, the VR4300's unimplemented-operation traps, the FR = 0 register
pairing; krom's 46 CPUTest/CP1 programs run through n64-python's board (45 match their
pictures pixel for pixel; the timing program waits for rung 5) and in register lockstep
with MAME with the FPU registers compared. nemu64-test's whole base build runs through
n64-python's board (era3-28): its rung-2 and rung-3 groups pass but for the cache rows
(rung 4), Status.RE and FCR0 (two tier-3 sources disagree); ten rules it found are fixed
(decisions 33-42). "Agrees with MAME" is fidelity to a detector, not hardware accuracy; krom's
pictures are the author's expected screens. **Rung 4** (2026-12-08) adds the 16 KB
I-cache and 8 KB write-back D-cache with every CACHE operation as nemu64-test's console
runs show them (the D-cache's dirty bit is its own bit; Create_Dirty_Exclusive does not set
it), CACHE's address checks, the four-entry write buffer, a miss's stall from the manual's
tables, and Random's reset two instructions after a write to Wired
([docs/caches.md](docs/caches.md)): through n64-python's board nemu64-test's `cache` group
passes 47 / 47, `cop0` 38 / 38, the base build 1032 / 1040, and its Timing build now runs to
its end. **Rung 5** (2026-12-08) adds the pipeline's time as stall rules
([docs/timing.md](docs/timing.md)): the multiply/divide unit stalling the whole pipeline,
the load interlock with the N64's raw-field reading, the FPU's times with their trivial
cases and its own interlock, a nullified slot's PCycle, an exception's entry, Count's phase
after a write; nemu64-test's Timing build passes 22 / 26 through n64-python's board, the
four left being the board's memory costs. Not yet: CP0 hazards and the `cycle` build's
stage-level corners (rung 6). Remote: `alewman/vr4300-python`, private (decision 6). The open
decisions are in [docs/decisions.md](docs/decisions.md).

Start with [docs/start-here.md](docs/start-here.md), then
[docs/handoff-brief.md](docs/handoff-brief.md) and [docs/status.md](docs/status.md).

```sh
python3 -m venv .venv && .venv/bin/pip install "pytest>=8"
.venv/bin/python -m pytest -q                  # rungs 0-5; PyPy 3.11 the same
python3 scripts/gen_decode.py --check          # the decode table matches the transcription
```

```sh
python -I scripts/fetch_references.py          # manuals, test ROMs, comparators -> reference/
python -I scripts/fetch_wiki.py                # pinned n64brew wiki revisions -> reference/wiki/
MAME_ROMPATH=... python -I scripts/mame_trace.py reference/src/krom-n64/CPUTest/CPU/ADD/CPUADD.N64 --opcode
MAME_ROMPATH=... python -I scripts/mame_dasm_probe.py reference/src/krom-n64/CPUTest/CPU/ADD/CPUADD.N64
MAME_ROMPATH=... python3 validation/run_cputest.py --live --jobs 4 -- --resync   # rung 1: lockstep, recorded
python3 validation/run_cputest.py -- --resync                                  # replay the recordings (45 / 45)
python3 validation/run_cputest.py --folder Exceptions -- --resync              # rung 2 (17 / 17)
python3 validation/run_cputest.py --folder CP0 -- --resync                     # rung 2 (2 / 2)
python3 validation/run_cputest.py --folder CP1 -- --resync                     # rung 3 (46 / 46)
```

Nothing fetched is committed (`reference/` is ignored). The test ROMs fetched include
Nintendo's IPL3 boot code inside their headers (most homebrew built with the old
toolchains carries the CIC-6102 IPL3): never commit, copy or ship them.

Licence: MIT (LICENSE). Every source file carries an SPDX header.
