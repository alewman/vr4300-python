# SPDX-License-Identifier: MIT
"""The rung-1 test harness: RDRAM as a flat array, the test program where IPL3 would have
put it, and every other address logged (docs/validation.md, docs/status.md).

Not a board (n64-python owns the N64's memory map and the RCP): this is the least the
core needs to run one of krom's CPUTest programs from its entry point in lockstep with
MAME (validation/compare_regs.py).

- **RDRAM**: 8 MiB of flat memory at physical 0 (the N64's RDRAM with the Expansion Pak;
  n64brew: Memory map, tier 3). Every request answers at once (one SClock per word:
  timing is rung 5's and this harness claims nothing about it).
- **The program**: the ROM's bytes from 0x1000, 1 MiB of them, at the physical address
  of the header's entry point (header word 0x08), as IPL3 copies them (n64brew: Initial
  Program Load, tier 3). Nothing else of the boot is reproduced: no Nintendo code (the
  PIF ROM, the IPL3 in the ROM's first 4 KiB) is read or run here; the trace starts after
  IPL3 and the core takes MAME's registers at that point (``compare_regs.py``).
- **Everything else** (the RCP's registers, PIF RAM, the cartridge bus): each read is
  first offered to ``serve`` (the comparison answers it from MAME's trace); otherwise
  the harness returns what was last written to that word, or zero. Every access outside
  RDRAM is counted by region and by how it was answered.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

RDRAM_SIZE = 0x800000
IPL3_COPY = 0x100000  # 1 MiB from ROM offset 0x1000 (n64brew: Initial Program Load)

#: Physical regions for the access counts (n64brew: Memory map, tier 3); names only.
REGIONS = (
    (0x03F00000, 0x04000000, "RDRAM registers"),
    (0x04000000, 0x04100000, "SP (RSP memory and registers)"),
    (0x04100000, 0x04300000, "DP"),
    (0x04300000, 0x04400000, "MI"),
    (0x04400000, 0x04500000, "VI"),
    (0x04500000, 0x04600000, "AI"),
    (0x04600000, 0x04700000, "PI"),
    (0x04700000, 0x04800000, "RI"),
    (0x04800000, 0x04900000, "SI"),
    (0x05000000, 0x1FC00000, "cartridge / 64DD"),
    (0x1FC00000, 0x1FC007C0, "PIF ROM"),
    (0x1FC007C0, 0x1FC00800, "PIF RAM"),
)


def region(paddr: int) -> str:
    for low, high, name in REGIONS:
        if low <= paddr < high:
            return name
    return "unmapped"


def read_rom(path: Path) -> tuple[bytes, int]:
    """The ROM image (big-endian ``.z64``/``.N64`` order) and its entry point."""
    data = path.read_bytes()
    if data[:4] != b"\x80\x37\x12\x40":
        raise SystemExit(f"{path}: not a big-endian N64 image (first word {data[:4].hex()})")
    return data, int.from_bytes(data[8:12], "big")


class Harness:
    """A SysAD responder (vr4300_python.bus.SysAD): RDRAM plus a logged elsewhere."""

    def __init__(self, rom: bytes, entry: int, serve=None) -> None:
        self.ram = bytearray(RDRAM_SIZE)
        base = entry & 0x1FFFFFFF
        program = rom[0x1000 : 0x1000 + IPL3_COPY]
        self.ram[base : base + len(program)] = program
        self.serve = serve
        self.stored: dict[int, int] = {}  # word address outside RDRAM -> last value written
        self.reads: Counter = Counter()  # (region, "served" | "stored") -> count
        self.writes: Counter = Counter()  # region -> count

    # -- outside RDRAM -------------------------------------------------------------------

    def _other_read(self, paddr: int, size: int) -> int:
        value = self.serve(paddr, size) if self.serve is not None else None
        if value is not None:
            self.reads[region(paddr), "served"] += 1
            return value
        self.reads[region(paddr), "stored"] += 1
        word = self.stored.get(paddr & ~3, 0)
        shift = 8 * (4 - (paddr & 3) - size)
        return (word >> shift) & ((1 << (8 * size)) - 1)

    def _other_write(self, paddr: int, size: int, value: int) -> None:
        self.writes[region(paddr)] += 1
        shift = 8 * (4 - (paddr & 3) - size)
        mask = ((1 << (8 * size)) - 1) << shift
        old = self.stored.get(paddr & ~3, 0)
        self.stored[paddr & ~3] = (old & ~mask) | ((value << shift) & mask)

    # -- SysAD ---------------------------------------------------------------------------

    def read(self, paddr: int, size: int, kind: int) -> tuple[int, int]:
        if paddr + size <= RDRAM_SIZE:
            return int.from_bytes(self.ram[paddr : paddr + size], "big"), 1
        return self._other_read(paddr, size), 1

    def write(self, paddr: int, size: int, value: int, kind: int, word: int = 0) -> int:
        if paddr + size <= RDRAM_SIZE:
            self.ram[paddr : paddr + size] = (value & ((1 << (8 * size)) - 1)).to_bytes(size, "big")
        else:
            self._other_write(paddr, size, value)
        return 1

    def block_read(self, paddr: int, words: int, kind: int) -> tuple[tuple[int, ...], int]:
        base = paddr & ~(4 * words - 1)
        if base + 4 * words <= RDRAM_SIZE:
            ram = self.ram
            return tuple(
                int.from_bytes(ram[base + 4 * i : base + 4 * i + 4], "big") for i in range(words)
            ), words
        if words == 2 and self.serve is not None:
            value = self.serve(base, 8)
            if value is not None:
                self.reads[region(base), "served"] += 1
                return ((value >> 32) & 0xFFFFFFFF, value & 0xFFFFFFFF), words
        return tuple(self._other_read(base + 4 * i, 4) for i in range(words)), words

    def block_write(self, paddr: int, data: tuple[int, ...], kind: int) -> int:
        base = paddr & ~(4 * len(data) - 1)
        for i, word in enumerate(data):
            self.write(base + 4 * i, 4, word, kind, word)
        return len(data)


def final_loop(rom: bytes, entry: int) -> list[int]:
    """Candidates for the address of a krom test's final ``Loop:``: a backward ``j`` within
    0x200 bytes whose delay slot is a ``nop`` and with no other jump between its target and
    itself. Every CPUTest program ends ``Loop: ... j Loop; nop`` (their .asm files), so the
    first candidate in program order is the loop; ``compare_regs.py --loop`` overrides."""
    found = []
    base = entry & 0xFFFFFFFF
    for offset in range(0x1000, min(len(rom), 0x1000 + IPL3_COPY) - 4, 4):
        word = int.from_bytes(rom[offset : offset + 4], "big")
        if word >> 26 != 2 or int.from_bytes(rom[offset + 4 : offset + 8], "big") != 0:
            continue
        address = base + offset - 0x1000
        target = (address & 0xF0000000) | ((word & 0x03FFFFFF) << 2)
        if not (address - 0x200 <= target <= address):
            continue
        body = [
            int.from_bytes(rom[o : o + 4], "big")
            for o in range(offset - (address - target), offset, 4)
        ]
        jumps = [w for w in body if w >> 26 in (2, 3) or (w >> 26 == 0 and w & 0x3E == 0x08)]
        if not jumps:
            found.append(target)
    if not found:
        # krom's COP0Register redraws its whole screen inside its loop (longer than 0x200
        # bytes, with jumps in its body): the longest backward ``j`` with a ``nop`` slot
        best = (0, None)
        for offset in range(0x1000, min(len(rom), 0x1000 + IPL3_COPY) - 4, 4):
            word = int.from_bytes(rom[offset : offset + 4], "big")
            if word >> 26 != 2 or int.from_bytes(rom[offset + 4 : offset + 8], "big") != 0:
                continue
            address = base + offset - 0x1000
            target = (address & 0xF0000000) | ((word & 0x03FFFFFF) << 2)
            if address - 0x10000 <= target <= address and address - target > best[0]:
                best = (address - target, target)
        if best[1] is not None:
            found.append(best[1])
    return found


__all__ = ["Harness", "IPL3_COPY", "RDRAM_SIZE", "final_loop", "read_rom", "region"]
