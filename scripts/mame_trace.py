#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Record MAME 0.285's per-instruction trace of the N64's VR4300 (or its RSP).

MAME is a detector here, never a judge (docs/mame-oracle.md, tier 5). Its value
is register state after every instruction of real boot code, from a machine that
runs a cartridge deterministically.

    python -I scripts/mame_trace.py reference/src/krom-n64/CPUTest/CPU/ADD/CPUADD.N64
    python -I scripts/mame_trace.py game.z64 --frames 3 --cpu rsp

The run boots MAME's ``n64`` driver, which needs the MAME romset ``n64.zip``
(Nintendo's PIF boot ROM ``pifntsc.bin`` and two 128-byte RDP tables) in the
folder named by ``MAME_ROMPATH``. That romset is read in place; nothing from it
is copied. Output goes to a fresh directory under ``tests/mame_traces/``
(ignored): ``error.log`` holds one line per instruction (``noloop``: loops not
collapsed), ``T pc r1 .. r31 hi lo totalcycles`` (``--cp0`` adds SR, LLAddr and EPC
before totalcycles; ``--cp0x`` rung 2's CP0 fields; ``--cp1`` FPR0-FPR31 and FCR31), and ``T.trace`` holds MAME's disassembly of each instruction
(``--regs-to-trace``: the register lines go into ``T.trace`` instead,
each before its disassembly line, and error.log holds none). ``--opcode`` prefixes each
``T.trace`` line with ``OP=<the instruction word>`` (rung 0: ``scripts/compare_disasm.py`` disassembles the
same word and compares the text). With ``--from-reset`` (the PIF boot ROM, console
firmware) MAME's disassembly goes to /dev/null instead, and ``--opcode`` and
``--regs-to-trace`` are refused: the firmware is run and observed, never read.

The trace stops after ``--frames`` emulated frames (default 1: about 1.56 M
VR4300 cycles at 93.75 MHz), then MAME exits. A file-size cap (``--max-mb``)
stops a runaway trace.
"""

from __future__ import annotations

import argparse
import os
import resource
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAME = "/usr/games/mame"
CPUS = {"maincpu": ":maincpu", "rsp": ":rsp"}
# MAME 0.285's mips3 state symbols are the ABI names (r1 is "at"); checked by listing
# manager.machine.devices[":maincpu"].state. Lower-case "r1" names do not exist and
# make the trace action print nothing (the first run's trap).
REGISTERS = (
    "at,v0,v1,a0,a1,a2,a3,t0,t1,t2,t3,t4,t5,t6,t7,s0,s1,s2,s3,s4,s5,s6,s7,t8,t9,k0,k1,gp,sp,fp,ra"
)


#: --cp0: the CP0 registers rung 1's lockstep also compares (MAME's symbol names: SR is
#: Status; ErrorEPC has no symbol in MAME 0.285).
CP0_FIELDS = "SR,LLAddr,EPC"
#: --cp0x (rung 2): the other CP0 registers MAME 0.285 names (Context, XContext, ErrorEPC,
#: Config, WatchLo/Hi and TagLo/Hi have no symbol there), after CP0_FIELDS.
CP0X_FIELDS = "Cause,BadVAddr,EntryHi,Index,PageMask,EntryLo0,EntryLo1,Wired,Compare,Count,Random"
#: --cp1 (rung 3): the FPU's 32 registers as 64-bit patterns and FCR31 (MAME 0.285's symbols
#: FPR0-FPR31 and CCR31, listed from manager.machine.devices[":maincpu"].state; FPS/FPD are
#: the same registers as floats), after the CP0 fields.
CP1_FIELDS = ",".join(f"FPR{n}" for n in range(32)) + ",CCR31"
#: --launcher: the CP0 state krom's CP0 and Exceptions pictures show at the cartridge's entry
#: (their "before" column, TEST ROM: the author's launcher left it; n64-python's
#: validation/run_krom.py applies the same on the board), set at the entry breakpoint
#: before the trace starts. Context and ErrorEPC have no MAME symbol and are not set.
LAUNCHER = "SR=241000E0;Cause=B000007C;EPC=FFFFFFFFFFFFFFFF;BadVAddr=FFFFFFFFFFFFFFFF;" + (
    "EntryHi=C00000FFDEF5E0AB"
)


def lua_script(
    cpu: str,
    frames: int,
    entry: int | None,
    opcode: bool = False,
    regs: bool = True,
    cp0: bool = False,
    to_trace: bool = False,
    cp0x: bool = False,
    launcher: bool = False,
    cp1: bool = False,
    from_reset: bool = False,
) -> str:
    # The RSP's symbols are R1-R31 (and V0-V31, 128 bits wide, not printable here).
    rsp = ",".join(f"R{n}" for n in range(1, 32))
    fields = f"pc,{REGISTERS},hi,lo" if cpu == "maincpu" else f"pc,{rsp}"
    if cp0 and cpu == "maincpu":
        fields += f",{CP0_FIELDS}"
        if cp0x:
            fields += f",{CP0X_FIELDS}"
        if cp1:
            fields += f",{CP1_FIELDS}"
    count = fields.count(",") + 1
    fmt = " ".join(["T"] + ["%X"] * count + ["%d"])
    # --opcode: a dword read of the program space at the PC, masked to MAME's 32-bit
    # logical addresses (trap 2), written before MAME's own text on each trace line.
    # The trace command takes one action: both commands go inside its braces.
    prefix = 'tracelog "OP=%08X ",d@(pc&ffffffff);' if opcode else ""
    # --regs-to-trace: tracelog writes into the trace file, which can be a FIFO; MAME's
    # error.log cannot (OBSERVED 2026-12-04: nothing ever arrived through a FIFO there).
    command = "tracelog" if to_trace else "logerror"
    log = f'{command} "{fmt}\\\\n",{fields},totalcycles' if regs else ""
    # ``noloop`` keeps MAME from collapsing loops (OBSERVED 2026-12-04: without it, a
    # loop's repeats are neither written nor given their action, so register lines go
    # missing).
    # From reset the trace runs Nintendo's PIF boot ROM (console firmware: run and observed,
    # never disassembled or read, Aubrey 2026-12-07), so MAME's disassembly goes to
    # /dev/null and only the register lines (error.log) reach the disk.
    target = "/dev/null" if from_reset else "T.trace"
    trace = f"trace {target},{CPUS[cpu]},noloop,{{{prefix}{log}}}"
    if entry is None:
        start = [f"dbg:command('{trace}')"]
    else:
        # Start at the cartridge's entry point, after IPL1-3: the boot code before it
        # is Nintendo's (the PIF ROM, and the IPL3 most cartridges carry) and is
        # neither traced nor read.
        setup = f"{LAUNCHER};" if launcher else ""
        start = [f"dbg:command('bpset {entry:X},1,{{{setup}{trace};go}}')"]
    return (
        "\n".join(
            [
                "local dbg = manager.machine.debugger",
                f'dbg.visible_cpu = manager.machine.devices["{CPUS[cpu]}"]',
                *start,
                "dbg:command('go')",
                "frames = 0",
                "subscription = emu.add_machine_frame_notifier(function()",
                "  frames = frames + 1",
                f"  if frames >= {frames} then",
                "    dbg:command('trace off')",
                "    manager.machine:exit()",
                "  end",
                "end)",
            ]
        )
        + "\n"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("cart", type=Path)
    parser.add_argument("--cpu", choices=sorted(CPUS), default="maincpu")
    parser.add_argument("--frames", type=int, default=1)
    parser.add_argument("--max-mb", type=int, default=400)
    parser.add_argument("--driver", default="n64")
    parser.add_argument(
        "--opcode",
        action="store_true",
        help="prefix each T.trace line with OP=<instruction word> (compare_disasm.py)",
    )
    parser.add_argument(
        "--no-regs",
        action="store_true",
        help="leave the register line out of error.log (a longer disassembly trace)",
    )
    parser.add_argument(
        "--cp0", action="store_true", help=f"add {CP0_FIELDS} to each register line (rung 1)"
    )
    parser.add_argument(
        "--cp0x", action="store_true", help=f"with --cp0, also add {CP0X_FIELDS} (rung 2)"
    )
    parser.add_argument(
        "--launcher", action="store_true", help="set krom's launcher CP0 state at the entry"
    )
    parser.add_argument(
        "--cp1", action="store_true", help="with --cp0, also add the FPRs and FCR31 (rung 3)"
    )
    parser.add_argument(
        "--regs-to-trace",
        action="store_true",
        help="write the register lines into T.trace (which may be a FIFO), not error.log",
    )
    parser.add_argument(
        "--out",
        type=Path,
        help="the output directory (may exist; validation/compare_regs.py --live puts a FIFO "
        "named T.trace there)",
    )
    parser.add_argument("--seconds", type=int, default=5, help="MAME's -seconds_to_run")
    parser.add_argument(
        "--from-reset",
        action="store_true",
        help="trace from reset (runs Nintendo's PIF boot code: registers to error.log only; "
        "MAME's disassembly goes to /dev/null)",
    )
    args = parser.parse_args()
    if args.from_reset and args.cpu == "maincpu" and (args.opcode or args.regs_to_trace):
        # --opcode would log the PIF ROM's instruction words, --regs-to-trace would mix the
        # register lines with MAME's disassembly of it: console firmware is never read.
        parser.error("--from-reset takes neither --opcode nor --regs-to-trace")
    rompath = os.environ.get("MAME_ROMPATH")
    if not rompath:
        print("set MAME_ROMPATH to the folder holding n64.zip")
        return 2
    out = args.out or (
        ROOT
        / "tests"
        / "mame_traces"
        / f"{args.cart.stem}-{args.cpu}{'-op' if args.opcode else ''}"
    )
    out.mkdir(parents=True, exist_ok=args.out is not None)
    entry = None
    if args.cpu == "maincpu" and not args.from_reset:
        with args.cart.open("rb") as handle:
            header = handle.read(0x40)
        entry = int.from_bytes(header[8:12], "big")  # MAME's program space is 32-bit
    (out / "trace.lua").write_text(
        lua_script(
            args.cpu,
            args.frames,
            entry,
            args.opcode,
            not args.no_regs,
            args.cp0,
            args.regs_to_trace,
            args.cp0x,
            args.launcher,
            args.cp1,
            args.cpu == "maincpu" and args.from_reset,
        ),
        encoding="utf-8",
    )
    command = [
        "nice",
        MAME,
        args.driver,
        "-cart",
        str(args.cart.resolve()),
        "-rompath",
        rompath,
        "-video",
        "none",
        "-sound",
        "none",
        "-nothrottle",
        "-noreadconfig",
        "-skip_gameinfo",
        "-debug",
        "-debugger",
        "none",
        "-log",
        "-autoboot_script",
        "trace.lua",
        "-seconds_to_run",
        str(args.seconds),
    ]
    cap = args.max_mb << 20

    def limit() -> None:
        resource.setrlimit(resource.RLIMIT_FSIZE, (cap, cap))

    result = subprocess.run(command, cwd=out, preexec_fn=limit, check=False)
    log = out / "error.log"
    lines = (
        sum(1 for line in log.open(encoding="latin-1") if line.startswith("T "))
        if log.is_file()
        else 0
    )
    print(f"exit {result.returncode}; {lines} trace lines in {log}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
