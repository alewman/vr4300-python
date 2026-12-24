<!-- SPDX-License-Identifier: MIT -->
# vr4300-python

> **Lineage:** **vr4300-python** → vr4300-rust → vr4300-rust-fast ·
> fixes start in vr4300-python and flow down by merges ·
> [family charter](https://github.com/alewman/emulator-lineage/blob/main/docs/charter.md)

The NEC VR4300 is the processor of the Nintendo 64 (1996): a 64-bit MIPS III CPU running at
93.75 MHz, with a memory-management unit, a floating-point unit and two small caches on the
chip. This repository is that processor written in plain Python as a reference. Each
instruction is one short function in a restricted, checkable form that cites the page of
NEC's manual its rule comes from; everything outside the chip is reached through bus requests
handed to the host, each with the time it took. It is the specification the family's N64
work is built from, so it is written to be read and checked, not to be fast.

**Choose this repository** to learn how the VR4300 behaves, and where the N64's part differs
from the MIPS manuals, or to build a machine in Python around it. To run N64 software you
need the whole console: [n64-python](https://github.com/alewman/n64-python). The Rust
versions (vr4300-rust, vr4300-rust-fast) are not public yet.

## What works, and what does not

**Works.** The whole integer instruction set, in 32- and 64-bit modes, with the N64 part's
known deviations. The system coprocessor (CP0): the 32-entry TLB, exceptions, interrupts,
NMI and soft reset. The floating-point unit, computed with integers only, in all four
rounding modes. The instruction and data caches with every CACHE operation, and the write
buffer. Time, as stall rules: multiply and divide, the load interlock, the FPU's latencies,
exception entry, cache misses. A disassembler and state snapshots come with it.

**Not here.** Anything finer than an instruction with its stalls: the pipeline's five
stages are not stepped, so code that modifies itself inside a fetched block and the CP0
hazards (the next piece of work, not started) are not modelled.
Reverse-endian user mode is not modelled, and coprocessor 2 is only the latch a program can
see. There is no debugger. Version 0.1.0.dev0, not on PyPI, no continuous integration yet,
and the API may change.

**Not known.** No check in this repository was captured from a chip by this project. The
strongest evidence is test programs whose authors report running them on consoles
(nemu64-test, krom's tests); the instruction-by-instruction comparison is against another
emulator (MAME), which shows agreement between two programs and nothing about the chip. Two
sources disagree on the FPU's revision register, and one is followed. Two timing programs
count within 0.14 to 1.72 % of their author's console figure and never exactly. Several
corners no test reaches are marked HYPOTHESIS in [docs/decisions.md](docs/decisions.md).

## A short example

Python 3.11 or newer (CPython or PyPy), no dependencies.

```console
git clone https://github.com/alewman/vr4300-python
cd vr4300-python
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
```

```python
from vr4300_python import VR4300, RamSysAD, disassemble

bus = RamSysAD()  # 8 MiB of plain memory that answers every bus request and logs it
program = (0x2408002A, 0x00084080, 0x01084821)
for i, word in enumerate(program):
    bus.ram[0x1000 + 4 * i : 0x1004 + 4 * i] = word.to_bytes(4, "big")

cpu = VR4300(bus)
cpu.set_pc(0xA0001000)  # an uncached address: every fetch is a request on the bus
for word in program:
    print(disassemble(word, cpu.pc))  # li $t0,0x2a / sll $t0,$t0,2 / addu $t1,$t0,$t0
    cpu.step()  # one instruction

assert (cpu.gpr[8], cpu.gpr[9]) == (168, 336)
assert [entry[:2] for entry in bus.log] == [("read", 0x1000), ("read", 0x1004), ("read", 0x1008)]
assert cpu.time > 0  # counted in half cycles of the 93.75 MHz clock
```

The host owns everything outside the chip and passes it in as one object with four methods
(single and block reads and writes), each returning how long the request took; `step()` runs
one instruction and advances `cpu.time`. Registers are plain attributes.
[docs/start-here.md](docs/start-here.md) describes the boundary.

## How it is tested, and what each test proves

The work was done in numbered stages ("rungs" 0 to 5); each row names where its expected
answers came from. Rows marked "through the board" ran in n64-python, with a real boot.

| Test | Its answers came from | Passing shows | It cannot show |
| --- | --- | --- | --- |
| Decode: 672 cells of the manual's two opcode figures | NEC's manual | every instruction word decodes to the manual's entry | an error in the manual |
| 2,489 unit tests | the manuals; values restated from nemu64-test and the n64brew wiki | the code does what those documents say | that the documents are the chip |
| Disassembly against MAME: 35,623,888 of 35,623,888 lines of one program, and 3,722 of 4,176 probe words (the other 454 in 9 explained classes) | another emulator, run as a program | two decoders print the same text | anything about hardware |
| krom's 110 CPU test programs side by side with MAME, registers compared after every instruction | another emulator | 110 of 110 reach their final loop with every difference classified | that either matches the chip; time |
| The same programs through the board, judged by their expected screens; Dillon's n64-tests 26 of 26 | the test authors | 108 of 110 show the expected verdicts; the two timing programs do not | whether the screens are console captures |
| nemu64-test through the board: 1,032 of 1,040 base tests, 26 of 26 timing tests, 4 of 12 stage-level tests | its author, who runs it on consoles | registers, TLB, exceptions, FPU, caches and 1,604 timing values as expected; the failures are the gaps named above | DMA and bus times, which are the board's |
| 102 faults put in on purpose | - | all 102 are caught by the unit tests; three were missed at first and their tests strengthened | - |

The unit tests were rerun for this page: 2,487 passed and 2 skipped on CPython 3.14 and on
PyPy 7.3.23 (`2c61ae2`, 2026-12-23; the two need MAME recordings, about 1.5 GB, and were
last run with them, and passed, on 2026-12-13). Every other count was recorded between
2026-12-04 and 2026-12-23. The core's behaviour last changed in `d3ded5c` (2026-12-23: a
branch in a jump's delay slot). The comparison with MAME was last recorded on 2026-12-08,
before that change and the one before it (`0a07110`, a write to the Count register).
[docs/status.md](docs/status.md) has every row.

```console
.venv/bin/python -m pytest -q             # seconds
python3 scripts/gen_decode.py --check     # the decode table still matches the manual's figures
python3 -I scripts/fetch_references.py    # manuals, test ROMs, comparison sources: reference/
MAME_ROMPATH=... python3 validation/run_cputest.py --live --jobs 4 -- --resync  # record MAME
python3 validation/run_cputest.py -- --resync                                   # replay: 45 of 45
```

The side-by-side runs need MAME and its `n64` set, which holds the console's boot ROM (the
reader's own, found through `MAME_ROMPATH`, run and never read).

## Where it sits in the family

This is one of a family of emulators that keeps three versions of each part. The Python one
(this) is the specification, where hardware behaviour is defined and corrected; the Rust one
(vr4300-rust) transcribes it line by line and must match it on every bus request; the fast
one (vr4300-rust-fast) makes that faster without changing a request or its time. A bug found
in a Rust version, or in the console built on this core, is reported here, fixed here, and
carried down by merges. On 2026-12-23 n64-python depends on this core at commit `d3ded5c`;
both Rust versions follow `0a07110` and have the change of `d3ded5c` still to take.

## More to read

- [docs/start-here.md](docs/start-here.md): the chip, its clocks, the boundary with the
  board, the address spaces, the N64 part's deviations.
- [docs/isa.md](docs/isa.md), [docs/cp0-tlb.md](docs/cp0-tlb.md), [docs/fpu.md](docs/fpu.md),
  [docs/caches.md](docs/caches.md), [docs/timing.md](docs/timing.md): each part in turn.
- [docs/status.md](docs/status.md), [docs/validation.md](docs/validation.md),
  [docs/decisions.md](docs/decisions.md): the counts, what each check can decide, and each
  choice with its evidence tag.
- [docs/handler-subset.md](docs/handler-subset.md): the restricted form every instruction
  function keeps to. [docs/README.md](docs/README.md) lists the rest.
- [docs/history.md](docs/history.md), [docs/handoff-brief.md](docs/handoff-brief.md): history.

## Licence and credits

MIT; see [LICENSE](LICENSE). Every source file carries an SPDX header. Nothing fetched is
committed (`reference/` is ignored). The test ROMs fetched include Nintendo's IPL3 boot code
inside their headers (most homebrew built with the old toolchains carries the CIC-6102
IPL3): run only, never committed, copied or read. The PIF ROM is the player's own, found
through `MAME_ROMPATH`.

The behaviour comes from NEC's VR4300 User's Manual and the MIPS R4000/R4400 User's Manual
(Joe Heinrich), both their owners' copyright and used for facts only, and from the n64brew
wiki (CC BY-SA 4.0, facts only). The checks are nemu64-test and n64-systemtest (MIT,
lemmy-64), krom's N64 tests (Unlicense, Peter Lemon), Dillon's n64-tests (no licence stated:
run only, nothing committed) and libdragon's test suite (Unlicense). MAME 0.285 is run as a
closed box for comparison and its source is never opened; ares (ISC) was run as a program
once. No emulator's source code informed the core;
[docs/provenance.md](docs/provenance.md) has the full record.
