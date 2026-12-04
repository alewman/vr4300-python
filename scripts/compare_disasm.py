#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Rung 0: compare the disassembler with MAME's text (a closed-box detector, tier 5).

Two inputs, both recorded by our scripts into the ignored ``tests/mame_traces/``:

- a trace (``scripts/mame_trace.py --opcode``): each ``T.trace`` line carries the word
  MAME executed (``OP=XXXXXXXX``), its address and MAME's text. Lines repeat (loops), so
  each distinct (word, address) pair is compared once and counted with its line count;
- the probe (``scripts/mame_dasm_probe.py``): ``words.txt`` and MAME's ``dasm.txt``, one
  line per word written, covering every cell of the decode table.

Differences are grouped by class: MAME's mnemonic against ours. A class listed in
``KNOWN`` is a place where MAME's MIPS core names an encoding the VR4300 reserves or the
other way round (docs/disassembler.md); everything else is a disassembler bug.

    python scripts/compare_disasm.py tests/mame_traces/CPUADD-maincpu-op/T.trace
    python scripts/compare_disasm.py --probe tests/mame_traces/dasm-probe

Exit 0 when every line matches or differs only in a known class.
"""

from __future__ import annotations

import argparse
import collections
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# VR4300_SRC: another copy of the package (for seeded-fault runs).
sys.path.insert(0, os.environ.get("VR4300_SRC", str(ROOT / "src")))

from vr4300_python.disasm import disassemble  # noqa: E402

LINE = re.compile(r"OP=([0-9A-F]{8}) ([0-9A-F]{8}): (.*)$")

#: (ours, MAME's) first words where the two decoders disagree by design: MAME's MIPS core
#: also serves MIPS IV and other parts, the VR4300's figure reserves those encodings
#: (UM Figure 16-1, 17-3), and MAME lacks a few the figure has.
KNOWN = {
    (".word", "movf"), (".word", "movt"), (".word", "movz"), (".word", "movn"),
    (".word", "pref"), (".word", "lwxc1"), (".word", "ldxc1"), (".word", "swxc1"),
    (".word", "sdxc1"), (".word", "prefx"), (".word", "mad"), (".word", "madu"),
    (".word", "mul"), (".word", "bc1f"), (".word", "bc1t"), (".word", "bc1fl"),
    (".word", "bc1tl"),
    ("cop0", "rfe"),  # function 10h: xi on the VR4300 (RI), MIPS I's RFE in MAME
    (".word", "cop1"),  # primary 13h: reserved on the VR4300, MIPS IV's COP1X in MAME
    ("bc0fl", ".word"), ("bc0tl", ".word"), ("bc2fl", ".word"), ("bc2tl", ".word"),
}  # fmt: skip


def _known(ours: str, theirs: str) -> bool:
    a, b = ours.split()[0], theirs.split()[0] if theirs else "?"
    if (a, b) in KNOWN:
        return True
    # COP1 under a reserved rs or function: MAME prints a MIPS IV name or "op.?";
    # the VR4300 raises the FPU's unimplemented operation (17-3 gamma).
    if a in ("cop1", ".word") and (
        b.endswith(".?")
        or b.split(".")[0]
        in ("movf", "movt", "movz", "movn", "recip", "rsqrt", "madd", "msub", "nmadd", "nmsub")
    ):
        return True
    return False


def compare_trace(path: Path, show: int) -> tuple[int, int, int, int, collections.Counter]:
    """(lines, matched lines, distinct pairs, distinct words, classes of differing lines)."""
    pairs: collections.Counter[tuple[str, str, str]] = collections.Counter()
    with path.open(encoding="ascii", errors="replace") as handle:
        for raw in handle:
            m = LINE.search(raw)
            if m is not None:
                pairs[(m.group(1), m.group(2), m.group(3).rstrip())] += 1
    lines = matched = 0
    classes: collections.Counter[str] = collections.Counter()
    shown = 0
    for (word, address, theirs), count in sorted(pairs.items()):
        ours = disassemble(int(word, 16), int(address, 16))
        lines += count
        if ours == theirs:
            matched += count
            continue
        kind = "known" if _known(ours, theirs) else "bug"
        classes[
            f"{kind}: ours {ours.split()[0]} / MAME {theirs.split()[0] if theirs else '?'}"
        ] += count
        if shown < show and kind == "bug":
            shown += 1
            print(f"  {address} OP={word}: ours {ours!r}, MAME {theirs!r}")
    words = len({w for w, _, _ in pairs})
    return lines, matched, len(pairs), words, classes


def compare_probe(folder: Path, show: int) -> tuple[int, int, collections.Counter]:
    words = (folder / "words.txt").read_text(encoding="ascii").splitlines()
    texts = (folder / "dasm.txt").read_text(encoding="latin-1").splitlines()
    classes: collections.Counter[str] = collections.Counter()
    matched = shown = 0
    for entry, text in zip(words, texts, strict=True):
        address, word, table, key = entry.split()
        mame_address, _bytes, theirs = text.split(None, 2)
        assert mame_address.rstrip(":") == address, (entry, text)
        ours = disassemble(int(word, 16), int(address, 16))
        theirs = theirs.rstrip()
        if ours == theirs:
            matched += 1
            continue
        kind = "known" if _known(ours, theirs) else "bug"
        classes[f"{kind}: ours {ours.split()[0]} / MAME {theirs.split()[0]}"] += 1
        if shown < show and kind == "bug":
            shown += 1
            print(f"  {table} {key} {address} OP={word}: ours {ours!r}, MAME {theirs!r}")
    return len(words), matched, classes


def _report(classes: collections.Counter) -> int:
    bugs = 0
    for name, count in sorted(classes.items(), key=lambda kv: (-kv[1], kv[0])):
        print(f"  {name} x{count}")
        if name.startswith("bug"):
            bugs += count
    return bugs


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("paths", nargs="*", type=Path, help="T.trace files")
    parser.add_argument("--probe", type=Path, help="a mame_dasm_probe.py output folder")
    parser.add_argument("--show", type=int, default=10, help="unexplained differences to print")
    args = parser.parse_args()
    if not args.paths and not args.probe:
        parser.error("give a T.trace or --probe")
    bugs = 0
    for path in args.paths:
        lines, matched, pairs, words, classes = compare_trace(path, args.show)
        print(
            f"{path}: {matched} / {lines} lines match ({pairs} distinct word/address pairs, "
            f"{words} distinct words)"
        )
        bugs += _report(classes)
    if args.probe:
        total, matched, classes = compare_probe(args.probe, args.show)
        print(f"probe {args.probe}: {matched} / {total} words match")
        bugs += _report(classes)
    print(f"unexplained differences: {bugs}")
    return 0 if bugs == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
