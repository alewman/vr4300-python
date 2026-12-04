<!-- SPDX-License-Identifier: MIT -->
# The disassembler and MAME's text

Rung 0, 2026-12-04. `src/vr4300_python/disasm.py` decodes with our table (decode.md) and
prints MAME 0.285's text, so a MAME trace can be compared with our decode line by line.
MAME is a closed box here (validation.md, tier 5): its source was not opened, and the
conventions were read from its output only (OBSERVED). "Matches MAME" is about the text and
the decode's agreement with MAME's decoder, not about hardware.

## Two recordings

1. **The krom CPUADD trace** (the brief's comparison):
   `MAME_ROMPATH=... python -I scripts/mame_trace.py reference/src/krom-n64/CPUTest/CPU/ADD/CPUADD.N64 --frames 60 --opcode --no-regs`.
   The trace starts at the cartridge's entry point (trap 3: never from reset), and each
   line carries the word MAME executed (`OP=`, a dword read at the PC). 60 frames, 1.46 GB,
   about 9 minutes under load; `--no-regs` leaves out the register dump, which would hit
   the file-size cap first.
2. **The dasm probe**, `python -I scripts/mame_dasm_probe.py <cart>`: for every cell of the
   decode table, six words (the cell's selecting bits fixed; the other bits clear, set, and
   four seeded random fills), then every CACHE op, every CP0 register, and immediates either
   side of MAME's decimal/hexadecimal switch: 4,176 words. They are written into RDRAM
   (physical 0x380000) through MAME's Lua memory interface and listed with the debugger's
   `dasm` command; the machine is stopped right after, nothing runs them. The cartridge
   only gets the machine running.

Both go to the ignored `tests/mame_traces/`; neither contains Nintendo code (the trace
starts after IPL3; the probe's words are ours).

## Results (2026-12-04)

| Recording | Count | Differences |
| --- | --- | --- |
| CPUADD trace, 60 frames | **35,623,888 / 35,623,888** lines (5,009 distinct word/address pairs, 369 distinct words, 17 mnemonics) | none |
| dasm probe | 3,722 / 4,176 words identical | 454, all in the known classes below; **0 unexplained** |

The known classes, where MAME's MIPS decoder (it also serves MIPS IV parts) and the
VR4300's figure disagree by design. Our text stays the VR4300's:

| Class | Words | Ours | MAME |
| --- | --- | --- | --- |
| COP1 BC with rt 04h-1Fh (17-3: asterisk) | 172 | `.word ... /*invalid*/` | `bc1f target,cc` (MIPS IV condition codes) |
| COP1 functions 11h-13h, 15h, 16h under S/D/W/L (17-3: gamma) | 121 | `cop1 0x...` | `movf`/`movt`/`movz`/`movn`/`recip`/`rsqrt` |
| COP1 under a reserved rs (17-3: gamma) | 103 | `cop1 0x...` | the function with format `?` (`add.?`) |
| BC0FL, BC0TL, BC2FL, BC2TL (16-1: named) | 24 | `bc0fl target` | `.word ... /*invalid*/` |
| SPECIAL 01h, 0Ah, 0Bh (16-1: asterisk) | 18 | `.word` | `movf`/`movt`, `movz`, `movn` |
| primary 33h (16-1: asterisk) | 6 | `.word` | `pref` |
| primary 13h (16-1: asterisk) | 6 | `.word` | MIPS IV COP1X: `lwxc1`, `cop1 0x...`, `nmsub.?` |
| primary 1Ch (16-1: asterisk) | 3 | `.word` | `mad`, `madu` |
| CP0 function 10h (16-1: xi) | 1 | `cop0 0x0000010` | `rfe` (MIPS I) |

`scripts/compare_disasm.py` counts each line as a match, a known class (`KNOWN` and
`_known`), or a bug; it exits 1 on any bug. `tests/test_disasm.py` runs both comparisons
when the recordings are present, and checks 61 lines taken from them (and the four known
classes' text) when they are not.

## The conventions (OBSERVED)

Listed in `disasm.py`'s docstring: lower-case mnemonics padded to 10 columns; `$0` and the
ABI names; `f0`-`f31`; MAME's CP0 names (`Index` ... `Error` for register 7, `ECC`,
`CacheError`, `cpr21`-`cpr25`, `cpr31`); `ccrN`, `cprN`; signed immediates decimal below 10,
`0x` hex from 10; logical immediates `0x%04x`; shift amounts decimal, the +32 forms as
`dsll`/`dsrl`/`dsra` with 32 added; the pseudo-instructions `nop`, `move` (ADDU/OR with
rs = 0), `neg`/`negu`, `not`, `li` (ADDIU/ORI with rs = 0), `b`, `bal`, `beqz`, `bnez`,
`beqzl`, `bnezl`; `jalr rs,rd` (rs alone when rd = 31); no code on SYSCALL, BREAK or the
traps; `cache <name>,$base(offset)` with MAME's R4000 op names (secondary-cache names
included); `c.cond.fmt fs,ft,cc` and `bc1x target,cc`; TLBR..ERET by name only with bits
24-6 clear, otherwise `cop0 0x%07x`; reserved words `.word 0x%08x /*invalid*/`.

Not seen by either recording (so not verified): nothing in the decode table, since the
probe covers every cell; but only the field values the probe drew (six per cell) and the
extras. A sweep of every value of every field was not done.
