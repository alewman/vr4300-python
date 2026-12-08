# SPDX-License-Identifier: MIT
"""The caches and the write buffer (rung 4): the 16 KB I-cache, the 8 KB D-cache, the
CACHE instruction's operations, and the cost of a miss and of an uncached store.

Not a handler module (docs/handler-subset.md): the bus methods of cpu.py (``_fetch``,
``_read``, ``_write``, ``_write_part``, ``_cache_op``) call in here after the address is
translated. Sources, strongest first where they meet: nemu64-test's ``cache`` group and
its cop0 cache rows (``reference/src/nemu64-test`` in n64-python, MIT, tier 3: its
author's expectations from runs on real units, which we have not seen; cited by test
name); the NEC VR4300 User's Manual (UM, tier 2, page cited). docs/caches.md is the
account, with every rule and its evidence.

The organisation (UM 11.2, p.275-278; DOC):

- I-cache: 16 KB, direct mapped, 512 lines of 8 words (32 bytes), indexed by VA[13:5],
  each line a 20-bit physical tag (PA[31:12]) and a valid bit.
- D-cache: 8 KB, direct mapped, write-back, 512 lines of 4 words (16 bytes), indexed by
  VA[12:4], each line a physical tag, a valid bit and a dirty bit.

The line's physical address is its tag with the index's page-offset bits (PA[11:5] or
PA[11:4]); the index bit above the page (VA13 or VA12) is not part of it (UM p.403: "the
address ... to be written is the address in the cache tag"; TEST ROM: nemu64-test
``CacheLineIndexPtagConflict``, two virtual lines of one physical line written back each
to its tag's address).

**The dirty bit is its own bit**, apart from valid, on this part (TEST ROM, nemu64-test
9a8b9f7, each named where used): a store sets it; a fill clears it; Hit_Write_Back and a
miss's write-back clear it; the invalidating operations clear valid only and leave it
(``HitInvalidateKeepsDirtyFlag``, ``HitWriteBackInvalidateKeepsDirtyFlag``,
``IndexWriteBackInvalidateKeepsDirtyFlag``); Index_Store_Tag writes the tag and valid
only (``WriteCacheLineManually*``, ``IndexStoreTagDirtyIsNotWrittenBack``, ``MoveCacheLine``);
Create_Dirty_Exclusive does not set it (``DataCacheCreateDirtyExclusive``: the lines it
creates are not written back when replaced; the manual's "set the cache state to dirty"
is not what the console does). A line is written back only when it is valid and dirty.
Index_Load_Tag shows valid alone: PState 11 (D) or 10 (I) when valid, 00 when not (UM
Figure 5-18, Caution 1; TEST ROM ``DataCacheIndexLoadTag``: "Even though it is clear, it
will come back as dirty").

Power-on state: "Neither a cold reset nor a soft reset makes the state of a cache invalid"
(UM 11.4, p.283); what a cache holds at power-on is not known to us: every line invalid,
tag 0, clean, data 0 (HYPOTHESIS; every IPL3 invalidates both caches before using them,
DOC: n64brew PIF-NUS > Console startup). Resets do not touch the caches.

**Time** (half-PClocks, decision 1). A hit costs nothing beyond the instruction's PCycle
(UM p.274: "The instruction and data caches can be read in one PClock cycle"; a store's
second cycle overlaps the next instruction: the store-then-access stall is rung 5's). A
miss stalls the pipeline for UM Table 11-1 (D) or 11-2 (I): the stall's detection (1
PCycle), the hand-off to the write buffer and the pipeline-start signal (1), the
synchronisation to SClock (1 to 2: here 1 PCycle plus the half-PClocks to the next SClock
edge, SClock edges at multiples of three half-PClocks from time 0), the transfer to the
external SysAD bus (2), the memory's time and the line's transfer (the board's answer to
the block read, in SClocks), and the last transfer into the cache (1): DOC for the rows,
HYPOTHESIS for where the board's SClocks end and the core's PCycles begin (the table
counts the line's transfer as 2 or 8 cycles; the board's block read includes it).
Uncached loads and fetches cost the board's answer only, as at rungs 0-3.

**The write buffer** (UM 4.9, p.120): four entries; it holds uncached stores and the
dirty line of a miss (or of a CACHE write-back), "and the pipeline continues". Here: each
such write is sent to the board at once (so the board sees every request in program
order, UM 12.4.1), and its bus time runs in the buffer, not in the pipeline; a fifth write
waits for the oldest entry to finish; any read on SysAD (an uncached load or fetch, a
line fill) waits until the buffer is empty (the buffer drains in order before a read goes
out: timing.md). DOC for the four entries and the stall when full; HYPOTHESIS for the
rest (the time the board stamps on a buffered write is its issue time, not its drain
time; nemu64-test's ``UncachedWriteBufferTest``, a rung-5 judge, measures it).
"""

from __future__ import annotations

from .bus import FETCH, HALF_PCLOCKS_PER_SCLOCK, LOAD, WRITEBACK

#: Lines, and the index and word masks (UM 11.2.1-11.2.3; DOC).
ICACHE_LINES = DCACHE_LINES = 512
ICACHE_WORDS = 8 * ICACHE_LINES  # 4096 words: 16 KB
DCACHE_BYTES = 16 * DCACHE_LINES  # 8192 bytes: 8 KB
#: The CACHE instruction's op field: bits 1-0 the cache, bits 4-2 the operation (UM p.403).
CACHE_I, CACHE_D = 0, 1
TAGLO = 28  # CP0 register 28 (UM Table 1-2)
#: TagLo's fields (UM Figure 5-18, p.155; DOC): PTagLo in bits 27-8, PState in bits 7-6.
#: Only PState's upper bit (bit 7) reaches the line's valid bit (UM B.1.1, p.620: "write
#: the bit 7 of the TagLo register using ... Index_Store_Tag_D"; TEST ROM: nemu64-test
#: ``WriteCacheLineManually*`` and ``InstructionCacheIndexStoreTag``: 10 and 11 make the
#: line valid, 00 and 01 invalid).
PSTATE_VALID_I, PSTATE_VALID_D = 0b10 << 6, 0b11 << 6
#: The write buffer's entries (UM 4.9, p.120; DOC).
WRITE_BUFFER_ENTRIES = 4
#: A miss's stall before and after the board's answer, in half-PClocks (UM Tables 11-1 and
#: 11-2, module notes): detection 1 PCycle + hand-off 1 + synchronisation 1 (+ up to the
#: next SClock edge) + the external transfer 2 + the transfer into the cache 1.
MISS_BEFORE = 2 * (1 + 1 + 1 + 2)
MISS_AFTER = 2 * 1


class Caches:
    """The I-cache, the D-cache and the write buffer (a mixin of ``VR4300``)."""

    def _caches_power_on(self) -> None:
        """Every line invalid, tag 0, clean, data 0 (HYPOTHESIS, module notes); the write
        buffer empty."""
        self.icache_ptag = [0] * ICACHE_LINES
        self.icache_valid = [0] * ICACHE_LINES
        self.icache_data = [0] * ICACHE_WORDS
        self.dcache_ptag = [0] * DCACHE_LINES
        self.dcache_valid = [0] * DCACHE_LINES
        self.dcache_dirty = [0] * DCACHE_LINES
        self.dcache_data = bytearray(DCACHE_BYTES)
        self.write_buffer = []  # the times its entries finish, oldest first

    # -- the SysAD side: reads wait for the write buffer, writes go into it --------------

    def _bus_idle(self) -> None:
        """Before a read goes out on SysAD: the write buffer drains first (module notes)."""
        buffer = self.write_buffer
        if buffer:
            if buffer[-1] > self.time:
                self.time = buffer[-1]
            buffer.clear()

    def _buffered(self, sclocks: int) -> None:
        """A write the write buffer holds, already sent to the board, whose bus time is
        ``sclocks``: it finishes after the entries before it; a fifth entry stalls the
        pipeline until the oldest finishes (UM 4.9: "the pipeline continues" otherwise)."""
        buffer = self.write_buffer
        now = self.time
        while buffer and buffer[0] <= now:
            buffer.pop(0)
        if len(buffer) == WRITE_BUFFER_ENTRIES:
            self.time = now = buffer.pop(0)
        start = buffer[-1] if buffer and buffer[-1] > now else now
        buffer.append(start + self._half_pclocks(sclocks))

    def _miss(self, paddr: int, words: int, kind: int) -> tuple[int, ...]:
        """A line fill: the stall of UM Table 11-1 or 11-2 around the board's block read of
        ``words`` words (module notes); the line's words in address order."""
        self._bus_idle()
        time = self.time + MISS_BEFORE
        time += -time % HALF_PCLOCKS_PER_SCLOCK[self.ratio]  # to the next SClock edge
        self.time = time
        data, sclocks = self.bus.block_read(paddr, words, kind)
        self.time += self._half_pclocks(sclocks) + MISS_AFTER
        return data

    def _uncached_read(self, paddr: int, size: int, kind: int) -> int:
        """An uncached load or fetch: the same stall around the board's single read (or
        2-word block read for a doubleword) as a miss's (rung 5, decision 61: UM 12.5.4
        and 12.1 make an uncached load a system event like a miss, and Table 11-1's rows
        before and after the memory's time are taken to apply; HYPOTHESIS by analogy,
        FITTED with the board's RDRAM time to nemu64-test ``LoadFromUncached*`` and
        ``LoadMiss*``)."""
        self._bus_idle()
        time = self.time + MISS_BEFORE
        time += -time % HALF_PCLOCKS_PER_SCLOCK[self.ratio]  # to the next SClock edge
        self.time = time
        if size == 8:  # an uncached doubleword is a 2-word block (UM Table 12-5)
            (high, low), sclocks = self.bus.block_read(paddr, 2, kind)
            value = (high << 32) | low
        else:
            value, sclocks = self.bus.read(paddr, size, kind)
        self.time += self._half_pclocks(sclocks) + MISS_AFTER
        return value

    # -- the I-cache ---------------------------------------------------------------------

    def _icache_fetch(self, vaddr: int, paddr: int) -> int:
        """The instruction word at a cached ``vaddr`` (physical ``paddr``): from its line,
        which is filled first on a miss (UM 11.3.3: "the requested cache line is read from
        the main memory and written to the instruction cache ... and the instruction cache
        is reaccessed")."""
        index = (vaddr >> 5) & 511
        if not self.icache_valid[index] or self.icache_ptag[index] != paddr >> 12:
            self._icache_fill(index, paddr)
        return self.icache_data[(vaddr >> 2) & 4095]

    def _icache_fill(self, index: int, paddr: int) -> None:
        """Line ``index`` from memory: an 8-word block read (UM 11.3.3, Table 12-5), the tag
        from ``paddr``, valid."""
        data = self._miss(paddr, 8, FETCH)
        self.icache_data[8 * index : 8 * index + 8] = data
        self.icache_ptag[index] = paddr >> 12
        self.icache_valid[index] = 1

    # -- the D-cache ---------------------------------------------------------------------

    def _dcache_line(self, vaddr: int, paddr: int, store: int) -> int:
        """The byte offset in ``dcache_data`` of the line holding ``paddr`` (indexed by
        ``vaddr``), filled first on a miss; a store marks it dirty (UM 11.3.2: on a store
        miss "the missed cache line is ... replaced with the new cache line merged with the
        store data")."""
        index = (vaddr >> 4) & 511
        if not self.dcache_valid[index] or self.dcache_ptag[index] != paddr >> 12:
            self._dcache_fill(index, paddr)
        if store:
            self.dcache_dirty[index] = 1
        return index << 4

    def _dcache_fill(self, index: int, paddr: int) -> None:
        """Line ``index`` from memory (UM 11.3.2, "Data Load Miss", "Data Store Miss"): a
        valid dirty line goes to the write buffer, the new line is read (a 4-word block),
        then the buffer writes the old one to the address its tag names. The new line is
        clean."""
        data = self.dcache_data
        base = index << 4
        victim = None
        if self.dcache_valid[index] and self.dcache_dirty[index]:
            victim = self._line_address(index), self._dcache_words(base)
        words = self._miss(paddr, 4, LOAD)
        for i, word in enumerate(words):
            data[base + 4 * i : base + 4 * i + 4] = word.to_bytes(4, "big")
        self.dcache_ptag[index] = paddr >> 12
        self.dcache_valid[index] = 1
        self.dcache_dirty[index] = 0
        if victim is not None:
            self._buffered(self.bus.block_write(victim[0], victim[1], WRITEBACK))

    def _dcache_words(self, base: int) -> tuple[int, ...]:
        data = self.dcache_data
        return tuple(int.from_bytes(data[base + 4 * i : base + 4 * i + 4], "big") for i in range(4))

    def _line_address(self, index: int) -> int:
        """The physical address of D-cache line ``index``: its tag and the index's
        page-offset bits PA[11:4] (module notes)."""
        return (self.dcache_ptag[index] << 12) | ((index << 4) & 0xFF0)

    def _dcache_write_back(self, index: int) -> None:
        """Line ``index`` written to memory through the write buffer (a 4-word block write,
        UM Table 12-8)."""
        address = self._line_address(index)
        self._buffered(self.bus.block_write(address, self._dcache_words(index << 4), WRITEBACK))

    def _dcache_read(self, vaddr: int, paddr: int, size: int) -> int:
        """``size`` bytes (1, 2, 4 or 8, aligned) at a cached address, big-endian."""
        at = self._dcache_line(vaddr, paddr, 0) | (paddr & 15)
        return int.from_bytes(self.dcache_data[at : at + size], "big")

    def _dcache_write(self, vaddr: int, paddr: int, size: int, value: int) -> None:
        """The low ``size`` bytes of ``value`` at a cached address (a run inside one line)."""
        at = self._dcache_line(vaddr, paddr, 1) | (paddr & 15)
        self.dcache_data[at : at + size] = (value & ((1 << (8 * size)) - 1)).to_bytes(size, "big")

    # -- the CACHE instruction (UM p.402-405) ---------------------------------------------

    def _cache_operation(self, op: int, vaddr: int, paddr: int) -> None:
        """CACHE's operation ``op`` (bits 20-16 of the instruction) on the line ``vaddr``
        indexes, with ``paddr`` its translation. The cache attribute of the address is
        not consulted: the manual calls CACHE on an uncached address undefined (U12), and
        nemu64-test's ``WriteBackCacheDataIndexWriteBackInvalidateUncachedAddress`` runs
        Index_Write_Back_Invalidate through kseg1 as through kseg0 (TEST ROM); Hit
        operations there compare the tag as for a cached address (HYPOTHESIS). The
        combinations the manual does not list (D op 7, I ops 3 and 7, the secondary caches
        2 and 3) do nothing (HYPOTHESIS, U12)."""
        which, operation = op & 3, op >> 2
        ptag = paddr >> 12
        if which == CACHE_I:
            index = (vaddr >> 5) & 511
            hit = self.icache_valid[index] and self.icache_ptag[index] == ptag
            if operation == 0:
                # Index_Invalidate: invalid, and the tag takes the address's, valid or not
                # (TEST ROM: nemu64-test ``InstructionCacheIndexInvalidate``, "ptag
                # mismatch" rows: the tag reads back as the operand's page)
                self.icache_valid[index] = 0
                self.icache_ptag[index] = ptag
            elif operation == 1:  # Index_Load_Tag (UM Figure 5-18)
                valid = PSTATE_VALID_I if self.icache_valid[index] else 0
                self.cp0[TAGLO] = (self.icache_ptag[index] << 8) | valid
            elif operation == 2:  # Index_Store_Tag: PTagLo and bit 7
                taglo = self.cp0[TAGLO]
                self.icache_ptag[index] = (taglo >> 8) & 0xFFFFF
                self.icache_valid[index] = (taglo >> 7) & 1
            elif operation == 4:  # Hit_Invalidate
                if hit:
                    self.icache_valid[index] = 0
            elif operation == 5:  # Fill: from memory, whatever the line held
                self._icache_fill(index, paddr)
            elif operation == 6:
                # Hit_Write_Back: "write back the data unconditionally" when the line
                # holds the address (UM p.404), as one 8-word block write ("for I-cache
                # only", Table 12-8); TEST ROM: nemu64-test ``InstructionCacheHitWriteBack``
                # (written on a hit, not on a miss, not when invalid)
                if hit:
                    address = (ptag << 12) | ((index << 5) & 0xFE0)
                    words = tuple(self.icache_data[8 * index : 8 * index + 8])
                    self._buffered(self.bus.block_write(address, words, WRITEBACK))
        elif which == CACHE_D:
            index = (vaddr >> 4) & 511
            valid = self.dcache_valid[index]
            hit = valid and self.dcache_ptag[index] == ptag
            if operation == 0:
                # Index_Write_Back_Invalidate: a valid line is written back when dirty,
                # made invalid (dirty kept), and takes the address's tag; an invalid line is
                # left as it is (TEST ROM: nemu64-test ``DataCacheIndexWriteBackInvalidate``,
                # tags of the valid lines 3-4 move to the operand's page, the invalid line 5
                # keeps its own; ``IndexWriteBackInvalidateKeepsDirtyFlag``)
                if valid:
                    if self.dcache_dirty[index]:
                        self._dcache_write_back(index)
                    self.dcache_valid[index] = 0
                    self.dcache_ptag[index] = ptag
            elif operation == 1:  # Index_Load_Tag: PState 11 for any valid line
                state = PSTATE_VALID_D if valid else 0
                self.cp0[TAGLO] = (self.dcache_ptag[index] << 8) | state
            elif operation == 2:  # Index_Store_Tag: PTagLo and bit 7; dirty untouched
                taglo = self.cp0[TAGLO]
                self.dcache_ptag[index] = (taglo >> 8) & 0xFFFFF
                self.dcache_valid[index] = (taglo >> 7) & 1
            elif operation == 3:
                # Create_Dirty_Exclusive: on a miss a valid dirty line is written back;
                # the line takes the address's tag and is valid, but not dirty (TEST ROM:
                # nemu64-test ``DataCacheCreateDirtyExclusive``, module notes); the new
                # line's dirty bit cleared on a miss (HYPOTHESIS: as a fill leaves it)
                if not hit:
                    if valid and self.dcache_dirty[index]:
                        self._dcache_write_back(index)
                    self.dcache_dirty[index] = 0
                    self.dcache_ptag[index] = ptag
                    self.dcache_valid[index] = 1
            elif operation == 4:  # Hit_Invalidate: dirty kept (TEST ROM, module notes)
                if hit:
                    self.dcache_valid[index] = 0
            elif operation == 5:  # Hit_Write_Back_Invalidate: dirty kept (TEST ROM)
                if hit:
                    if self.dcache_dirty[index]:
                        self._dcache_write_back(index)
                    self.dcache_valid[index] = 0
            elif operation == 6:
                # Hit_Write_Back: written back when dirty, then clean (UM B.1.1, p.620:
                # "The Dirty bit ... can be cleared by the CACHE instruction Hit_Write_Back";
                # TEST ROM: nemu64-test ``DataCacheHitWriteBack``)
                if hit and self.dcache_dirty[index]:
                    self._dcache_write_back(index)
                    self.dcache_dirty[index] = 0


__all__ = ["Caches", "DCACHE_BYTES", "DCACHE_LINES", "ICACHE_LINES", "ICACHE_WORDS"]
