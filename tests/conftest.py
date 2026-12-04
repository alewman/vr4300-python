# SPDX-License-Identifier: MIT
"""Shared helpers: the package on the path (VR4300_SRC: another copy, for seeded faults),
and a core on a RAM bus with a program in it."""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, os.environ.get("VR4300_SRC", str(ROOT / "src")))

from vr4300_python import VR4300  # noqa: E402
from vr4300_python.bus import RamSysAD  # noqa: E402


def make(words: list[int], *, at: int = 0x80001000) -> tuple[VR4300, RamSysAD]:
    """A core with ``words`` in RAM at the kseg0 or kseg1 address ``at``, pc there."""
    bus = RamSysAD()
    for i, word in enumerate(words):
        offset = (at & 0x1FFFFFFF) + 4 * i
        bus.ram[offset : offset + 4] = word.to_bytes(4, "big")
    core = VR4300(bus)
    core.set_pc(at)
    bus.log.clear()
    return core, bus
