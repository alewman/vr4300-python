#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Ask MAME 0.285's debugger to disassemble every cell of the decode table (a detector, tier 5).

The krom CPUADD trace (scripts/mame_trace.py --opcode) shows only the few dozen forms a
test program runs. This probe shows MAME's text for all of them, without opening MAME's
source: it writes instruction words, made from our own decode table, into RDRAM through
MAME's Lua memory interface and runs the debugger's ``dasm`` command over them. Nothing
runs those words: the machine is stopped right after.

    MAME_ROMPATH=... python -I scripts/mame_dasm_probe.py reference/src/krom-n64/CPUTest/CPU/ADD/CPUADD.N64

The cartridge only gets the machine running (MAME's n64 driver wants one); it is not
traced. The words: for each cell of each table, ``--variants`` words with the cell's
selecting fields fixed and the other bits drawn from a seeded generator, plus the word
with the other bits all clear and all set; then every CACHE op, every CP0 register and
immediates either side of the decimal/hexadecimal switch (``extras``). Output: ``tests/mame_traces/dasm-probe/``
(ignored): ``words.txt`` (address, word, table, key), ``dasm.txt`` (MAME's lines).
``scripts/compare_disasm.py --probe`` compares them with ours.
"""

from __future__ import annotations

import argparse
import os
import random
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from vr4300_python._decode import COP1_FMT, COP_RS, COP_RT  # noqa: E402

MAME = "/usr/games/mame"
OUT = ROOT / "tests" / "mame_traces" / "dasm-probe"
#: Where the words go: physical RDRAM 0x00380000, seen by the debugger at kseg0.
PHYSICAL, VIRTUAL = 0x00380000, 0x80380000


def cells() -> list[tuple[str, int, int, int]]:
    """(table, key, fixed bits, mask of the fixed bits) for every cell."""
    out = []
    for key in range(64):
        out.append(("primary", key, key << 26, 0x3F << 26))
        out.append(("special", key, key, (0x3F << 26) | 0x3F))
        out.append(
            (
                "cp0_function",
                key,
                (0x10 << 26) | (1 << 25) | key,
                (0x3F << 26) | (0x1F << 21) | 0x3F,
            )
        )
    for key in range(32):
        out.append(("regimm", key, (1 << 26) | (key << 16), (0x3F << 26) | (0x1F << 16)))
    for z in range(len(COP_RS)):
        for key in range(32):
            out.append(
                (f"cop{z}_rs", key, ((0x10 + z) << 26) | (key << 21), (0x3F << 26) | (0x1F << 21))
            )
        for key in range(len(COP_RT[z])):
            out.append(
                (
                    f"cop{z}_rt",
                    key,
                    ((0x10 + z) << 26) | (8 << 21) | (key << 16),
                    (0x3F << 26) | (0x1F << 21) | (0x1F << 16),
                )
            )
    for code, table in COP1_FMT.items():
        for key in range(len(table)):
            out.append(
                (
                    table[0].table,
                    key,
                    (0x11 << 26) | (code << 21) | key,
                    (0x3F << 26) | (0x1F << 21) | 0x3F,
                )
            )
    return out


def extras() -> list[tuple[int, str, int]]:
    """Words that show a field's whole range: every CACHE op, every CP0 register name, and
    the immediates at the edges of MAME's decimal/hexadecimal switch."""
    out = []
    for op in range(32):  # CACHE op,0x10(a0)
        out.append(((0x2F << 26) | (4 << 21) | (op << 16) | 0x10, "primary", 0x2F))
    for rd in range(32):  # MFC0 t0,rd and DMTC0 t0,rd
        out.append(((0x10 << 26) | (8 << 16) | (rd << 11), "cop0_rs", 0))
        out.append(((0x10 << 26) | (5 << 21) | (8 << 16) | (rd << 11), "cop0_rs", 5))
    for imm in (9, 10, 15, 16, -9, -10, -16, 0x7FFF, -0x8000, 0x100, -0x100):
        out.append(((0x09 << 26) | (9 << 21) | (8 << 16) | (imm & 0xFFFF), "primary", 0x09))
        out.append(((0x09 << 26) | (8 << 16) | (imm & 0xFFFF), "primary", 0x09))
        out.append(((0x23 << 26) | (9 << 21) | (8 << 16) | (imm & 0xFFFF), "primary", 0x23))
        out.append(((0x01 << 26) | (9 << 21) | (0x08 << 16) | (imm & 0xFFFF), "regimm", 0x08))
    for sa in (9, 10, 16, 31):
        out.append(((9 << 16) | (8 << 11) | (sa << 6) | 0x02, "special", 0x02))
    return out


def words(variants: int, seed: int) -> list[tuple[int, str, int]]:
    rng = random.Random(seed)
    out = []
    for table, key, fixed, mask in cells():
        free = ~mask & 0xFFFFFFFF
        if table == "cp0_function":
            free = 0x01FFFFC0 & ~(1 << 25)  # bits 24-6: the figure leaves them to the op
        choices = [0, free] + [rng.getrandbits(32) & free for _ in range(variants)]
        for bits in choices:
            out.append((fixed | bits, table, key))
    return out + extras()


LUA = """
local dbg = manager.machine.debugger
local space = manager.machine.devices[":maincpu"].spaces["program"]
local words = {{ {words} }}
frames = 0
subscription = emu.add_machine_frame_notifier(function()
  frames = frames + 1
  if frames == 2 then
    for i, w in ipairs(words) do
      space:write_u32({physical} + 4 * (i - 1), w)
    end
    dbg:command('dasm dasm.txt,{virtual:X},{length:X},1')
    manager.machine:exit()
  end
end)
dbg:command('go')
"""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("cart", type=Path)
    parser.add_argument("--variants", type=int, default=4)
    parser.add_argument("--seed", type=int, default=4300)
    args = parser.parse_args()
    rompath = os.environ.get("MAME_ROMPATH")
    if not rompath:
        print("set MAME_ROMPATH to the folder holding n64.zip", file=sys.stderr)
        return 2
    OUT.mkdir(parents=True, exist_ok=True)
    listing = words(args.variants, args.seed)
    with (OUT / "words.txt").open("w", encoding="ascii") as handle:
        for i, (word, table, key) in enumerate(listing):
            handle.write(f"{VIRTUAL + 4 * i:08X} {word:08X} {table} {key}\n")
    script = LUA.format(
        words=", ".join(str(w) for w, _, _ in listing),
        physical=PHYSICAL,
        virtual=VIRTUAL,
        length=4 * len(listing),
    )
    (OUT / "probe.lua").write_text(script, encoding="utf-8")
    command = [
        "nice",
        MAME,
        "n64",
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
        "-autoboot_script",
        "probe.lua",
        "-seconds_to_run",
        "5",
    ]
    result = subprocess.run(command, cwd=OUT, capture_output=True, text=True, check=False)
    dasm = OUT / "dasm.txt"
    if not dasm.exists():
        print(result.stdout[-2000:], result.stderr[-2000:], sep="\n", file=sys.stderr)
        return 1
    lines = sum(1 for _ in dasm.open(encoding="latin-1"))
    print(f"{len(listing)} words, {lines} lines in {dasm}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
