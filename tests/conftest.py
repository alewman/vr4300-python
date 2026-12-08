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


#: Config.K0 values (UM Figure 5-16, Table 5-6): 010 uncached, any other cached.
K0_UNCACHED, K0_CACHED = 2, 3


def make(
    words: list[int], *, at: int = 0x80001000, k0: int = K0_UNCACHED
) -> tuple[VR4300, RamSysAD]:
    """A core with ``words`` in RAM at the kseg0 or kseg1 address ``at``, pc there.

    kseg0 is uncached by default (Config.K0 = 010), so the tests of rungs 0-3 see every
    fetch, load and store as the SysAD request it is; the caches' tests (rung 4) pass
    ``k0=K0_CACHED``."""
    bus = RamSysAD()
    for i, word in enumerate(words):
        offset = (at & 0x1FFFFFFF) + 4 * i
        bus.ram[offset : offset + 4] = word.to_bytes(4, "big")
    core = VR4300(bus)
    core.cp0[16] = (core.cp0[16] & ~7) | k0
    core.set_pc(at)
    bus.log.clear()
    return core, bus
