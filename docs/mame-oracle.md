<!-- SPDX-License-Identifier: MIT -->
# MAME as a detector (tier 5)

MAME 0.285 at `/usr/games/mame`, driver `n64` ("Nintendo 64 (NTSC)"), run as a closed box:
its source is never opened (GPL-2.0+/BSD-3 mix). Devices (`mame -listdevices n64`):
`maincpu` "NEC VR4300 (big) @ 93.75 MHz", `rsp` "Nintendo & SGI Reality Signal Processor
RSP @ 62.50 MHz", `rcp`, `dac1`, `dac2`, `screen`. The romset `n64.zip` (read in place from
`MAME_ROMPATH`) holds `pifntsc.bin` (2048 bytes, SHA-1 `9174eadc...`: Nintendo's PIF boot
ROM, as MAME dumps it, 64 bytes longer than No-Intro's 1984-byte PIF images), and two
128-byte tables `normpnt.rom`, `normslp.rom` (RDP tables). Nothing from it is copied.

## The recipe that ran (2026-11-25)

```sh
MAME_ROMPATH=... python -I scripts/mame_trace.py reference/src/krom-n64/CPUTest/CPU/ADD/CPUADD.N64 --frames 60
```

The script writes a Lua autoboot script that sets a breakpoint at the cartridge's entry point
(header word 0x08; `bpset 80001000,1,{trace ...;go}`) so that the trace **starts after
IPL1-IPL3**, then traces `:maincpu` with `noloop` and an action
`logerror "T pc at v0 ... ra hi lo totalcycles"`, and exits after N frames. Command line:
`-video none -sound none -nothrottle -noreadconfig -skip_gameinfo -debug -debugger none
-log -autoboot_script trace.lua -seconds_to_run 5`, under `nice` with a file-size limit.

Result (MEASURED on this run): 1,374,700 trace lines in about 30 s wall time before the
400 MB cap stopped it; the first traced instruction is at 0x80001004 with the IPL3's
handover state in the registers (for example `s6` = 0x3F, the CIC-6102 seed; `s4` = 1,
the TV type; `sp` = 0xA4001FF0). **MAME's `totalcycles` advances by exactly one per
instruction** (1,000,000 lines = 1,000,000 cycles), and the entry is reached at cycle
58,189,543 (about 0.62 s of emulated time after reset, MAME's figure, not hardware's).

## Traps (each met tonight)

1. **Register symbols are the ABI names** (`at v0 v1 a0..a3 t0..t9 s0..s7 k0 k1 gp sp fp ra`,
   `HI`, `LO`, `PC`, CP0 names such as `Status`, `Count`, FPU `FPR0`...); `r1`-style names
   do not exist and a trace action naming them prints nothing, silently. Listed with
   `manager.machine.devices[":maincpu"].state`. The RSP's symbols are `R0`-`R31`, `V0`-`V31`,
   `PC`, `SR`.
2. **Breakpoint addresses are 32-bit** (`80001000`); a sign-extended 64-bit address never
   hits, and the run exits early with an empty trace.
3. **Tracing from reset traces Nintendo's PIF ROM and IPL3.** The first run did that (409,804
   disassembly lines into `T.trace`); it was moved unread into the ignored `trash/`. The
   default now starts at the entry point; `--from-reset` exists for boot studies and its
   output must never be committed or read as a source. Since 2026-12-07 a `--from-reset`
   run sends MAME's disassembly to /dev/null and refuses `--opcode` and `--regs-to-trace`,
   so only register lines reach `error.log` (re-measured: 409,804 instructions, as in the
   first run); the first run's `T.trace` was moved out of the repository, unopened, to a
   backup folder for firmware traces outside it (2026-12-07).
4. **The RSP trace showed only 20 instructions** over 4 emulated seconds of krom's
   RSPCPUADD (with and without `-nodrc`); the PC sat at 0x18. Not resolved: either the test
   starts the RSP in a way MAME's trace does not follow, or MAME's RSP tracing needs another
   option. The RSP's referee is therefore not MAME until this is understood (rsp-python Phase 0).
5. **`noloop` means "do not collapse loops"** (OBSERVED 2026-12-04, era3-05): a trace
   command without it writes a loop's first pass only and runs no action for the repeats,
   so register lines go missing (14,303 lines instead of 1.27 M to CPUADD's final loop).
   `scripts/mame_trace.py` always passes it.
   **MAME's `error.log` cannot be a FIFO** (OBSERVED: MAME ran 10 minutes and nothing
   arrived), so the rung-1 lockstep has the register lines written with `tracelog` into
   the trace file (`--regs-to-trace`), which can: each line comes before its
   instruction's disassembly line.
6. **The first register line is the state after the entry point's instruction**: the
   breakpoint at the entry turns the trace on, and the trace starts with the next
   instruction (CPUADD: the first line is at 0x80001004, `lui a0` at 0x80001000 already
   done). The lockstep takes its handover there; the entry instruction is not compared.
7. **Speed with every register**: about 10,000 lines a second on a loaded machine (load
   50-60, 2026-12-04; 37 fields a line, about 600 bytes). The rung-1 lockstep reads it
   through a FIFO and records only the changed fields (zstd), never the text.
8. Test ROMs built with the old toolchains carry Nintendo's 6102 IPL3 (218 of the fetched ROMs:
   IPL3 CRC-32 `90bb6cb5`); libdragon builds carry its open IPL3. Both are only run.

9. **CP0 symbols** (OBSERVED 2026-12-04, era3-26): `maincpu` names Index, Random,
   EntryLo0/1, PageMask, Wired, BadVAddr, Count, EntryHi, Compare, SR, Cause, EPC,
   LLAddr (and the FPU's); Context, XContext, ErrorEPC, Config, WatchLo/Hi, TagLo/Hi,
   PErr and CacheErr have none. `mame_trace.py --cp0x` traces the named ones.
   **Random reads 0 throughout** (MAME does not keep it in its state). **Count is MAME's
   totalcycles / 2**, and totalcycles is MAME's (about one an instruction), so Count and
   the timer interrupt follow MAME's timing, not the hardware's: the rung-2 lockstep
   takes Count from MAME as an input.
10. **Registers can be set at the entry breakpoint**: `bpset 80001000,1,{SR=241000E0;...;
    trace ...;go}` (`mame_trace.py --launcher`, krom's launcher state). 64-bit CP0
    registers print as 32-bit values (EPC, BadVAddr, EntryHi).
11. **Behaviours where MAME 0.285 differs from krom's pictures** (classified in the
    rung-2 lockstep, validation.md): a misaligned LW/LH/LD/SW/SH/SD raises no Address
    Error (the aligned word is read); a TLB miss with KX set goes to the 32-bit refill
    vector; Cause.CE is kept by exceptions other than Coprocessor Unusable; an exception
    taken with EXL set clears Cause.BD; MTC0 Cause writes more than IP1-IP0; PRId reads
    0x0B00. **Its interrupts are scheduled events**: Count and Cause show the timer or a
    pin only on the line where the interrupt is already taken (Count jumps from Compare - 1
    to Compare + 3 across the entry), and IP7 can rise a few instructions after Count
    reaches Compare; the trace has no line for the entry itself.

## What it decides

Register values after each instruction of real code, from a machine that boots: a detector
for rungs 1-3 (results). Never timing (one cycle per instruction), never caches (MAME's
mips3 core does not model the VR4300's caches as far as its output shows: to be measured
with N64-Cache-Emulation-Tests run in MAME, U14).
