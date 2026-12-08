# SPDX-License-Identifier: MIT
"""The SysAD bus as the core sees it: processor requests at transaction level (rung 0).

The VR4300 reaches everything outside the chip through SysAD, a 32-bit multiplexed address
and data bus clocked by SClock (UM chapter 12). The core is always the master that issues
requests on the N64 (external requests: none known, handoff-brief U13). The board answers
them: this module is the boundary, and the core never knows what is at an address
(start-here.md, "What the core owns").

A processor request is one of (UM 12.11.3-12.11.4, Tables 12-4 to 12-9, p.335-336):

- a **single read** or **single write** of 1, 2, 3 or 4 valid bytes within one word: a
  load or store to an uncached area, and LWL/LWR/SWL/SWR there (the 3-byte size);
- a **block read** of 2 words (a doubleword to an uncached area), 4 words (a D-cache line
  fill, 16 bytes) or 8 words (an I-cache line fill, 32 bytes);
- a **block write** of 2 words (an uncached doubleword), 4 words (a D-cache line written
  back) or 8 words (an I-cache line written back by CACHE Hit_Write_Back: Table 12-8, "for
  I-cache only (for test)"; rung 4).

The processor issues requests strictly in order, one pending at a time (UM 12.4.1): the
board sees them in program order (the write buffer, rung 4, holds stores but drains in
order). At this level a request is one call that returns its data and how long it took.

Conventions (the core's, not the hardware's wires; the board maps them to the byte lanes
it needs, n64-python C3):

- ``paddr`` is the 32-bit physical byte address of the first valid byte; for a block it is
  the address of the word the CPU needs (the line is the aligned block around it).
- Data is big-endian (the N64 drives the BE pin high: MAME's device is "VR4300 (big)"):
  a single transfer's value is the ``size`` bytes at ``paddr`` as one unsigned integer,
  the byte at ``paddr`` most significant; a block is a tuple of 32-bit words in address
  order, starting at the aligned block's first word. The order the words cross the bus in
  (sequential for the I-cache, sub-block for the D-cache: UM 12.12.2) is a timing matter
  for rung 5, not a data matter: HYPOTHESIS that no judge we hold sees it.
- Time: the board returns each request's length in **SClock cycles**; the core converts
  (``sclocks_to_half_pclocks``). DOC: UM Table 1-1 and n64brew: VR4300, Clock Timing,
  for the N64's 62.5 MHz SClock = MasterClock and 93.75 MHz PClock (ratio 2:3).
- ``kind`` says why the request was made, for the board's bookkeeping and the sync rule
  (handoff-brief, "The import boundary"): it never changes what the request is.
- A single write also passes ``word``: the whole 32-bit word the processor drives on
  SysAD's data lines for it, all four byte lanes, not only the valid ones (``value`` is
  the valid bytes taken out of it). A device that honours the byte lanes reads ``value``;
  one that latches the bus word whole (the N64's RCP registers and its PI, which take a
  sub-word write as a 32-bit one) reads ``word``. The store's source is shifted so its
  low-order byte lands in the last valid lane (``drive``): the lanes to the left of the
  valid ones carry the register's next higher bytes, the lanes to the right zeros.
  TEST ROM for SB and SH (nemu64-test 9a8b9f7 ``cart_memory::write``: SB of 0x123456BA
  at cart offset 1 reads back 0x56BA0000; SB 0xBA and SH 0xBADC at offset 0 read back
  0xBA000000 and 0xBADC0000); DOC (n64brew Memory map, "SB of 0x12345678 to 0x04600011
  writes 0x56780000"); HYPOTHESIS for SWL, SWR, SDL and SDR (the same shifter assumed:
  no test we hold stores them outside RDRAM). The SysAD Interface page's "aligned and
  repeated" reading (n64-python C3) is not what the cartridge test sees. Decided
  2026-12-07 (n64-python era3-28, its open interface corner).
"""

from __future__ import annotations

from typing import Protocol

# Why a request was made. The core passes one of these with every request.
FETCH = 0  # an instruction fetch (uncached, or an I-cache line fill)
LOAD = 1  # a data load (uncached, or a D-cache line fill)
STORE = 2  # a data store (uncached, or drained from the write buffer)
WRITEBACK = 3  # a dirty D-cache line written back (a miss's victim, or a CACHE op)

KIND_NAMES = ("fetch", "load", "store", "writeback")

#: Valid sizes, in bytes, of a single read or write (UM Tables 12-6, 12-9).
SINGLE_SIZES = (1, 2, 3, 4)
#: Valid lengths, in words, of a block read (Table 12-5) and a block write (Table 12-8).
BLOCK_READ_WORDS = (2, 4, 8)
BLOCK_WRITE_WORDS = (2, 4, 8)


class SysAD(Protocol):
    """What the board gives the core: four kinds of processor request."""

    def read(self, paddr: int, size: int, kind: int) -> tuple[int, int]:
        """Single read of ``size`` (1-4) bytes at ``paddr``: (value, SClocks taken)."""
        ...

    def write(self, paddr: int, size: int, value: int, kind: int, word: int) -> int:
        """Single write of the low ``size`` (1-4) bytes of ``value`` at ``paddr``, with
        ``word`` the whole 32-bit data word driven on the bus (module notes): SClocks."""
        ...

    def block_read(self, paddr: int, words: int, kind: int) -> tuple[tuple[int, ...], int]:
        """Block read of ``words`` (2, 4, 8) words around ``paddr``: (words, SClocks)."""
        ...

    def block_write(self, paddr: int, data: tuple[int, ...], kind: int) -> int:
        """Block write of ``data`` (2 or 4 words) at the aligned block of ``paddr``: SClocks."""
        ...


def drive(source: int, paddr: int, size: int) -> int:
    """The 32-bit data word a single write of ``size`` bytes at ``paddr`` drives on SysAD:
    the store's ``source`` shifted so its low-order byte sits in the last valid lane,
    cut to 32 bits (module notes: TEST ROM for SB/SH, HYPOTHESIS for the partial stores)."""
    return (source << (8 * (4 - (paddr & 3) - size))) & 0xFFFFFFFF


def block_base(paddr: int, words: int) -> int:
    """The address of a block's first word: ``paddr`` aligned down to the block's size."""
    return paddr & ~(4 * words - 1) & 0xFFFFFFFF


#: Half-PClocks per SClock at each MasterClock:PClock ratio the VR4300 offers (UM Table
#: 1-1, p.35: 1:1.5, 1:2, 1:3, 1:4; PClock = MasterClock x ratio, SClock = MasterClock).
#: The N64 runs 1.5 (DOC: n64brew: VR4300, Clock Timing): one SClock is 3 half-PClocks.
HALF_PCLOCKS_PER_SCLOCK = {1.5: 3, 2: 4, 3: 6, 4: 8}


def sclocks_to_half_pclocks(sclocks: int, ratio: float = 1.5) -> int:
    """A bus duration in SClocks as the core's time unit, the half-PClock."""
    return sclocks * HALF_PCLOCKS_PER_SCLOCK[ratio]


class RamSysAD:
    """A plain memory answering every request, for tests: ``size`` bytes of RAM at physical
    0, mirrored, every request taking ``latency`` SClocks; every request is logged as
    (kind of request, paddr, size or words, value or words, why)."""

    def __init__(self, size: int = 0x800000, latency: int = 1) -> None:
        self.ram = bytearray(size)
        self.mask = size - 1
        self.latency = latency
        self.log: list[tuple[str, int, int, int | tuple[int, ...], int]] = []
        self.words: list[int] = []  # each single write's whole bus word, in order

    def _check_single(self, paddr: int, size: int) -> None:
        if size not in SINGLE_SIZES or (paddr & 3) + size > 4:
            raise ValueError(f"a single transfer stays inside one word: {paddr:#x} size {size}")

    def read(self, paddr: int, size: int, kind: int) -> tuple[int, int]:
        self._check_single(paddr, size)
        offset = paddr & self.mask
        value = int.from_bytes(self.ram[offset : offset + size], "big")
        self.log.append(("read", paddr, size, value, kind))
        return value, self.latency

    def write(self, paddr: int, size: int, value: int, kind: int, word: int) -> int:
        self._check_single(paddr, size)
        offset = paddr & self.mask
        value &= (1 << (8 * size)) - 1
        self.ram[offset : offset + size] = value.to_bytes(size, "big")
        self.log.append(("write", paddr, size, value, kind))
        self.words.append(word)
        return self.latency

    def block_read(self, paddr: int, words: int, kind: int) -> tuple[tuple[int, ...], int]:
        if words not in BLOCK_READ_WORDS:
            raise ValueError(f"block read of {words} words")
        base = block_base(paddr, words) & self.mask
        data = tuple(
            int.from_bytes(self.ram[base + 4 * i : base + 4 * i + 4], "big") for i in range(words)
        )
        self.log.append(("block_read", paddr, words, data, kind))
        return data, self.latency * words

    def block_write(self, paddr: int, data: tuple[int, ...], kind: int) -> int:
        if len(data) not in BLOCK_WRITE_WORDS:
            raise ValueError(f"block write of {len(data)} words")
        base = block_base(paddr, len(data)) & self.mask
        for i, word in enumerate(data):
            self.ram[base + 4 * i : base + 4 * i + 4] = (word & 0xFFFFFFFF).to_bytes(4, "big")
        self.log.append(("block_write", paddr, len(data), tuple(data), kind))
        return self.latency * len(data)


__all__ = [
    "BLOCK_READ_WORDS", "BLOCK_WRITE_WORDS", "FETCH", "KIND_NAMES", "LOAD", "RamSysAD",
    "SINGLE_SIZES", "STORE", "SysAD", "WRITEBACK", "block_base", "drive", "sclocks_to_half_pclocks",
]  # fmt: skip
