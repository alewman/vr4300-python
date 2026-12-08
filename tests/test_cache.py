# SPDX-License-Identifier: MIT
"""Rung 4 unit tests: the I-cache, the D-cache, the CACHE instruction, the write buffer,
and Random's reset after a write to Wired. One or more per statement of UM chapter 11, the
CACHE page (p.402-405), Figure 5-18 and 4.9 (tier 2), and where the console departs from
or adds to the manual, nemu64-test's expectations (thelemmy/lemmy-64, MIT, pin 9a8b9f7,
``src/tests/cache``, ``src/tests/cop0``, ``src/tests/address_error_exception``; Copyright
(c) 2021 lemmy-64: its author's expectations from hardware runs, tier 3, not run here),
each restated here with the test it comes from. cache.py has the rules."""

from __future__ import annotations

from conftest import K0_CACHED, make
from vr4300_python import ChipState, VR4300
from vr4300_python.bus import FETCH, LOAD, WRITEBACK
from vr4300_python.cache import MISS_AFTER, MISS_BEFORE

NOP = 0
A0, A1, T0 = 4, 5, 8
WIRED, RANDOM, TAGLO, CONFIG, STATUS = 6, 1, 28, 16, 12
KSEG0, KSEG1 = 0xFFFFFFFF80000000, 0xFFFFFFFFA0000000
#: CACHE op fields (UM p.403-404; nemu64-test src/cop0.rs ``CacheOp``)
I_INDEX_INVALIDATE, I_INDEX_LOAD_TAG, I_INDEX_STORE_TAG = 0b000_00, 0b001_00, 0b010_00
I_HIT_INVALIDATE, I_FILL, I_HIT_WRITE_BACK = 0b100_00, 0b101_00, 0b110_00
D_INDEX_WB_INVALIDATE, D_INDEX_LOAD_TAG, D_INDEX_STORE_TAG = 0b000_01, 0b001_01, 0b010_01
D_CREATE_DIRTY_EXCLUSIVE, D_HIT_INVALIDATE = 0b011_01, 0b100_01
D_HIT_WB_INVALIDATE, D_HIT_WRITE_BACK = 0b101_01, 0b110_01


def ori(rt, rs, imm):
    return (0x0D << 26) | (rs << 21) | (rt << 16) | (imm & 0xFFFF)


def mtc0(rt, rd):
    return (0x10 << 26) | (4 << 21) | (rt << 16) | (rd << 11)


def mfc0(rt, rd):
    return (0x10 << 26) | (rt << 16) | (rd << 11)


def cache(op, base, offset=0):
    return (0x2F << 26) | (base << 21) | (op << 16) | (offset & 0xFFFF)


def cached_core(words=(), at=0x80001000):
    """kseg0 cached (Config.K0 = 011), Kernel mode with ERL and BEV clear."""
    core, bus = make(list(words), at=at, k0=K0_CACHED)
    core.cp0[STATUS] = 0
    return core, bus


def taglo(ptag, pstate):
    return (ptag << 8) | (pstate << 6)


def ram32(bus, paddr):
    return int.from_bytes(bus.ram[paddr : paddr + 4], "big")


def set_ram32(bus, paddr, value):
    bus.ram[paddr : paddr + 4] = value.to_bytes(4, "big")


def load_tag(core, op, vaddr):
    core._cache_op(op, vaddr)
    return core.cp0[TAGLO]


# -- where the caches apply (UM Table 5-6, Figure 5-16, Table 5-5) ------------------------


def test_kseg0_is_cached_by_config_k0_and_kseg1_never():
    core, bus = cached_core()
    core._read32(KSEG0 + 0x2000)
    assert bus.log[-1][:3] == ("block_read", 0x2000, 4)  # a D-cache line fill
    core._read32(KSEG1 + 0x2000)
    assert bus.log[-1][:3] == ("read", 0x2000, 4)  # kseg1: a single read
    core.cp0[CONFIG] = (core.cp0[CONFIG] & ~7) | 2  # K0 = 010: kseg0 uncached
    core._read32(KSEG0 + 0x3000)
    assert bus.log[-1][:3] == ("read", 0x3000, 4)


def test_a_mapped_page_is_cached_unless_its_c_is_010():
    core, bus = cached_core()
    pfn = 0x4000 >> 12
    for c, kind in ((3, "block_read"), (2, "read")):
        core.cp0[2] = (pfn << 6) | (c << 3) | 0b111  # EntryLo0: PFN, C, D, V, G
        core.cp0[3] = core.cp0[2]
        core.cp0[10], core.cp0[5] = 0x00010000, 0  # EntryHi: VPN2 of 0x00010000; 4 KB
        core._tlb_write(0)
        core._read32(0x00010000 + 0x40 * c)
        assert bus.log[-1][0] == kind and bus.log[-1][1] == 0x4000 + 0x40 * c


def test_xkphys_cache_attribute_is_address_bits_61_59():
    core, bus = cached_core()
    core.cp0[STATUS] |= 1 << 7  # KX: 64-bit kernel addressing
    core._read32(0x9000000000005000)  # attribute 2: uncached (UM Table 5-5)
    assert bus.log[-1][:2] == ("read", 0x5000)
    core._read32(0x9800000000005000)  # attribute 3: cached
    assert bus.log[-1][:2] == ("block_read", 0x5000)


# -- the I-cache (UM 11.2.1, 11.3.3) ------------------------------------------------------


def test_a_cached_fetch_reads_a_whole_8_word_line_once():
    core, bus = cached_core([NOP] * 16, at=0x80001000)
    core.step()
    assert bus.log == [("block_read", 0x1000, 8, (0,) * 8, FETCH)]
    for _ in range(7):
        core.step()
    assert len(bus.log) == 1  # the other seven words come from the line
    core.step()
    assert bus.log[-1][:3] == ("block_read", 0x1020, 8)


def test_the_icache_keeps_old_instructions_until_its_line_is_invalidated():
    # nemu64-test icache ``ModifyCached``, cop0 ``IcacheUncachedPatchStallsUntilInvalidate``
    core, bus = cached_core([ori(T0, 0, 0x1111), NOP], at=0x80001000)
    core.step()
    assert core.gpr[T0] == 0x1111
    set_ram32(bus, 0x1000, ori(T0, 0, 0x2222))  # memory changes behind the cache
    core.set_pc(0x80001000)
    core.step()
    assert core.gpr[T0] == 0x1111  # stale
    core._cache_op(I_HIT_INVALIDATE, KSEG0 + 0x1000)
    core.set_pc(0x80001000)
    core.step()
    assert core.gpr[T0] == 0x2222


def test_a_fetch_16_kb_away_replaces_the_line_va_13_5_indexes():
    core, bus = cached_core([ori(T0, 0, 1)], at=0x80001000)
    set_ram32(bus, 0x5000, ori(T0, 0, 2))  # +16 KB: the same index, another tag
    core.step()
    core.set_pc(0x80005000)
    core.step()
    core.set_pc(0x80001000)
    core.step()  # the first line was replaced: fetched again
    assert [e[1] for e in bus.log] == [0x1000, 0x5000, 0x1000]
    core.set_pc(0x80003000)  # +8 KB: another index (VA13 differs)
    core.step()
    core.set_pc(0x80001000)
    core.step()  # still held
    assert [e[1] for e in bus.log] == [0x1000, 0x5000, 0x1000, 0x3000]


def test_icache_tag_operations():
    core, _bus = cached_core()
    line = KSEG0 + 0x2000
    # Index_Store_Tag: PTagLo and bit 7; 00 and 01 invalid, 10 and 11 valid, read as 10
    # (UM Figure 5-18; TEST ROM: nemu64-test ``InstructionCacheIndexStoreTag``)
    for pstate, read in ((0b00, 0b00), (0b01, 0b00), (0b10, 0b10), (0b11, 0b10)):
        core.cp0[TAGLO] = taglo(0x12345, pstate) | 0xF000003F  # unused bits ignored
        core._cache_op(I_INDEX_STORE_TAG, line)
        core.cp0[TAGLO] = 0xFFFFFFFF
        assert load_tag(core, I_INDEX_LOAD_TAG, line + 0x4000) == taglo(0x12345, read)
    # Index_Invalidate: invalid, the tag from the address, valid or not (TEST ROM:
    # ``InstructionCacheIndexInvalidate``, "ptag mismatch" rows)
    core._cache_op(I_INDEX_INVALIDATE, line + 0x4000)
    assert load_tag(core, I_INDEX_LOAD_TAG, line) == taglo(0x6, 0)
    core._cache_op(I_INDEX_INVALIDATE, line)
    assert load_tag(core, I_INDEX_LOAD_TAG, line) == taglo(0x2, 0)


def test_icache_hit_invalidate_and_fill():
    # TEST ROM: ``InstructionCacheHitInvalidate``, ``InstructionCacheFill``,
    # cop0 ``IcacheHitInvalidateClearsValidWhenLineHits``, ``IcacheFillOpcodeLoadsLineFromRam``
    core, bus = cached_core()
    line = KSEG0 + 0x3000
    set_ram32(bus, 0x3004, 0xCAFE0001)
    core._cache_op(I_FILL, line)
    assert bus.log[-1][:3] == ("block_read", 0x3000, 8) and bus.log[-1][4] == FETCH
    assert load_tag(core, I_INDEX_LOAD_TAG, line) == taglo(0x3, 0b10)
    assert core.icache_data[(0x3004 >> 2) & 4095] == 0xCAFE0001
    core._cache_op(I_HIT_INVALIDATE, line + 0x4000)  # a miss: nothing
    assert load_tag(core, I_INDEX_LOAD_TAG, line) == taglo(0x3, 0b10)
    core._cache_op(I_HIT_INVALIDATE, line)  # a hit: invalid, tag kept
    assert load_tag(core, I_INDEX_LOAD_TAG, line) == taglo(0x3, 0)


def test_icache_hit_write_back_writes_the_line_on_a_hit_only():
    # UM p.404 ("write back the data unconditionally"), Table 12-8 (8 words, I-cache only);
    # TEST ROM: ``InstructionCacheHitWriteBack``, cop0 ``IcacheHitWritebackPushesLineToRam``
    core, bus = cached_core()
    line = KSEG0 + 0x3000
    set_ram32(bus, 0x3000, 0x4444)
    core._cache_op(I_FILL, line)
    set_ram32(bus, 0x3000, 0x5555)
    core._cache_op(I_HIT_WRITE_BACK, line + 0x4000)  # a miss: nothing
    assert ram32(bus, 0x3000) == 0x5555
    core._cache_op(I_HIT_WRITE_BACK, line + 12)
    assert bus.log[-1][:3] == ("block_write", 0x3000, 8) and bus.log[-1][4] == WRITEBACK
    assert ram32(bus, 0x3000) == 0x4444
    set_ram32(bus, 0x3000, 0x2323)
    core._cache_op(I_HIT_INVALIDATE, line)
    core._cache_op(I_HIT_WRITE_BACK, line)  # invalid: not written
    assert ram32(bus, 0x3000) == 0x2323


# -- the D-cache (UM 11.2.2, 11.3.1, 11.3.2) ----------------------------------------------


def test_a_cached_load_fills_a_4_word_line():
    core, bus = cached_core()
    set_ram32(bus, 0x2008, 0x12345678)
    assert core._read32(KSEG0 + 0x2008) == 0x12345678
    assert bus.log == [("block_read", 0x2008, 4, (0, 0, 0x12345678, 0), LOAD)]
    assert (
        core._read16(KSEG0 + 0x200A) == 0x5678 and core._read64(KSEG0 + 0x2008) >> 32 == 0x12345678
    )
    assert len(bus.log) == 1


def test_cached_and_uncached_views_differ_until_the_line_is_written_back():
    # write-back (UM 11.3.1); TEST ROM: nemu64-test ``ReadCachedVsUncached``,
    # ``WriteBack*``, cop0 ``DcacheStaleAfterUncachedStore``
    core, bus = cached_core()
    core._write32(KSEG0 + 0x2000, 0x11223344)  # a store miss: the line is filled, merged
    core._write32(KSEG1 + 0x2004, 0xAABBCCDD)  # memory behind the cache
    assert ram32(bus, 0x2000) == 0  # not written through
    assert core._read32(KSEG0 + 0x2004) == 0  # the line's copy, filled before
    assert core._read32(KSEG1 + 0x2000) == 0
    core._read8(KSEG0 + 0x2000 + 8 * 1024 + 15)  # the same index 8 KB on: replaced
    assert ram32(bus, 0x2000) == 0x11223344 and ram32(bus, 0x2004) == 0  # the whole line
    assert ram32(bus, 0x2010) == 0  # not the next line


def test_a_dirty_line_is_written_after_the_fill_to_the_address_its_tag_names():
    core, bus = cached_core()
    core._write32(KSEG0 + 0x2010, 7)
    bus.log.clear()
    core._read32(KSEG0 + 0x4010)  # +8 KB: same index
    assert [(e[0], e[1], e[4]) for e in bus.log] == [
        ("block_read", 0x4010, LOAD),
        ("block_write", 0x2010, WRITEBACK),
    ]
    core._read32(KSEG0 + 0x2010)  # the new line was clean: no write back now
    assert bus.log[-1][0] == "block_read"


def test_the_write_back_address_comes_from_the_tag_not_the_index():
    # two 4 KB pages on one physical page: their lines sit at indexes 256 apart (VA12)
    # (TEST ROM: nemu64-test ``CacheLineIndexPtagConflict``)
    core, bus = cached_core()
    pfn = 0x6000 >> 12
    core.cp0[2] = core.cp0[3] = (pfn << 6) | (3 << 3) | 0b111
    core.cp0[10], core.cp0[5] = 0x0DEA0000, 0
    core._tlb_write(0)
    set_ram32(bus, 0x6000, 0x01234567)
    assert core._read32(0x0DEA0000) == core._read32(0x0DEA1000) == 0x01234567
    core._write32(0x0DEA0000, 0xC0FFE000)
    core._write32(0x0DEA1000, 0xF00D0000)
    core._cache_op(D_HIT_WB_INVALIDATE, 0x0DEA0000)
    assert ram32(bus, 0x6000) == 0xC0FFE000
    core._cache_op(D_HIT_WB_INVALIDATE, 0x0DEA1000)
    assert ram32(bus, 0x6000) == 0xF00D0000


def test_partial_stores_go_into_the_line():
    core, bus = cached_core()
    core._write_part(KSEG0 + 0x2001, 3, 0x112233)  # SWL-like: bytes 1-3
    core._write_part(KSEG0 + 0x2005, 2, 0xAABB, 1)  # SWR-like: the 2 bytes ending at 5
    assert core._read64(KSEG0 + 0x2000) == 0x00112233AABB0000
    assert all(e[0] == "block_read" for e in bus.log)


# -- the D-cache's CACHE operations (UM p.404; the console's dirty bit: cache.py) ---------


def test_dcache_index_load_tag_shows_valid_alone():
    # UM Figure 5-18, Caution 1; TEST ROM: nemu64-test ``DataCacheIndexLoadTag``
    core, _bus = cached_core()
    p = KSEG0 + 0x12340
    core.cp0[TAGLO] = 0x12345678_FFFFFFFF & 0xFFFFFFFF
    core._read32(p)
    core._cache_op(D_HIT_WB_INVALIDATE, p)
    assert load_tag(core, D_INDEX_LOAD_TAG, p) == taglo(0x12, 0)  # invalid, tag kept
    core._read32(p)
    assert load_tag(core, D_INDEX_LOAD_TAG, p) == taglo(0x12, 0b11)  # clean reads 11
    core._write32(p, 0)
    assert load_tag(core, D_INDEX_LOAD_TAG, p) == taglo(0x12, 0b11)  # dirty: the same


def test_dcache_store_tag_writes_the_tag_and_valid_not_dirty():
    # TEST ROM: ``WriteCacheLineManually*``, ``UnusedBitsInCacheReadWrite``,
    # ``IndexStoreTagDirtyIsNotWrittenBack``, ``MoveCacheLine``
    core, bus = cached_core()
    line = KSEG0 + 0x2000
    core.cp0[TAGLO] = 0xFFFFFFFF
    core._cache_op(D_INDEX_STORE_TAG, line)
    assert load_tag(core, D_INDEX_LOAD_TAG, line) == 0x0FFFFFC0
    # a clean line marked "dirty" by Index_Store_Tag is not written back
    core.cp0[TAGLO] = 0
    core._cache_op(D_INDEX_STORE_TAG, line)
    set_ram32(bus, 0x2010, 0x11112222)
    core._read32(KSEG0 + 0x2010)
    set_ram32(bus, 0x2010, 0x33334444)
    core.cp0[TAGLO] = taglo(0x2, 0b11)
    core._cache_op(D_INDEX_STORE_TAG, KSEG0 + 0x2010)
    core._cache_op(D_INDEX_WB_INVALIDATE, KSEG0 + 0x2010)
    assert ram32(bus, 0x2010) == 0x33334444
    # a dirty line moved to another tag keeps its data and its dirty bit
    core._write32(KSEG0 + 0x2020, 0x01234567)
    core.cp0[TAGLO] = taglo(0x4, 0b00)  # invalid for a while: dirty kept
    core._cache_op(D_INDEX_STORE_TAG, KSEG0 + 0x2020)
    core.cp0[TAGLO] = taglo(0x4, 0b11)
    core._cache_op(D_INDEX_STORE_TAG, KSEG0 + 0x2020)
    core._read8(KSEG0 + 0x2024)  # a miss: the moved line is written back to its new tag
    assert ram32(bus, 0x4020) == 0x01234567


def _cache_instruction_table(op):
    """nemu64-test ``test_cache_instruction`` (cache/dcache.rs) restated on the core: six
    lines prepared dirty/clean/invalid, dirty/clean/invalid, the operation on the first
    three at their own addresses (hits, and an invalid line) and the last three 8 KB on
    (misses), then their tags, memory, and what a later replacement writes back."""
    core, bus = cached_core()
    c, u = KSEG0 + 0x10000, KSEG1 + 0x10000  # 8 KB aligned
    for i in range(6):  # the lines as the ROM's earlier tests leave them: tag ``c``
        core._read32(c + 16 * 1024 + 16 * i)
    for i in range(6):
        core._cache_op(D_INDEX_WB_INVALIDATE, c + 16 * i)
    for i in range(6):
        core._write32(u + 16 * i, 0)
        core._write32(u + 8 * 1024 + 16 * i, 0)
    core._write32(c + 0 * 16, 0x222)
    core._read32(c + 1 * 16)
    core._write32(c + 3 * 16, 0)
    core._read32(c + 4 * 16)
    for i in range(6):
        core._write32(u + 16 * i, 0x111)
    for offset in (0, 16, 32, 8 * 1024 + 48, 8 * 1024 + 64, 8 * 1024 + 80):
        core._cache_op(op, c + offset)
    tags = [load_tag(core, D_INDEX_LOAD_TAG, c + 16 * i) - (0x10000 >> 4) for i in range(6)]
    result0 = [core._read32(u + 16 * i) for i in range(6)]
    for i in range(6):
        core._write32(u + 16 * i, 1)
        core._write32(u + 8 * 1024 + 16 * i, 1)
    for i in range(6):
        core._read32(c + 16 * 1024 + 16 * i)
    result1 = [core._read32(u + 16 * i) for i in range(6)]
    result2 = [core._read32(u + 8 * 1024 + 16 * i) for i in range(6)]
    return tags, result0, result1, result2


def test_dcache_operations_as_nemu64_test_tabulates_them():
    # TEST ROM: nemu64-test cache/dcache.rs, the five ``test_cache_instruction`` rows
    rows = {
        D_HIT_WB_INVALIDATE: (
            [0, 0, 0, 0xC0, 0xC0, 0], [0x222, 0x111, 0x111, 0x111, 0x111, 0x111],
            [1, 1, 1, 0, 1, 1], [1] * 6,
        ),
        D_HIT_WRITE_BACK: (
            [0xC0, 0xC0, 0, 0xC0, 0xC0, 0], [0x222, 0x111, 0x111, 0x111, 0x111, 0x111],
            [1, 1, 1, 0, 1, 1], [1] * 6,
        ),
        D_HIT_INVALIDATE: ([0, 0, 0, 0xC0, 0xC0, 0], [0x111] * 6, [1, 1, 1, 0, 1, 1], [1] * 6),
        D_INDEX_WB_INVALIDATE: (
            [0, 0, 0, 0x200, 0x200, 0], [0x222, 0x111, 0x111, 0, 0x111, 0x111], [1] * 6, [1] * 6,
        ),
        D_CREATE_DIRTY_EXCLUSIVE: (
            [0xC0, 0xC0, 0xC0, 0x2C0, 0x2C0, 0x2C0], [0x111, 0x111, 0x111, 0, 0x111, 0x111],
            [0x222, 1, 1, 1, 1, 1], [1] * 6,
        ),
    }  # fmt: skip
    for op, expected in rows.items():
        assert _cache_instruction_table(op) == expected, f"op {op:#x}"


def test_invalidating_operations_keep_the_dirty_bit():
    # TEST ROM: ``HitInvalidateKeepsDirtyFlag``, ``HitWriteBackInvalidateKeepsDirtyFlag``,
    # ``IndexWriteBackInvalidateKeepsDirtyFlag``
    for op in (D_HIT_INVALIDATE, D_HIT_WB_INVALIDATE, D_INDEX_WB_INVALIDATE):
        core, bus = cached_core()
        c, u = KSEG0 + 0x10000, KSEG1 + 0x10000
        core.cp0[TAGLO] = taglo(0x10, 0)
        core._read32(c)  # valid
        core._write32(c + 16, 0x01234567)  # valid, dirty
        core._read32(c + 32)
        core._write32(c + 48, 0x01234567)
        core._cache_op(D_INDEX_STORE_TAG, c + 32)  # invalid
        core._cache_op(D_INDEX_STORE_TAG, c + 48)  # invalid, dirty
        for i in range(4):
            core._cache_op(op, c + 16 * i)
        for i in range(4):
            core._write32(u + 16 * i, 0)
        core.cp0[TAGLO] = taglo(0x10, 0b11)
        for i in range(4):
            core._cache_op(D_INDEX_STORE_TAG, c + 16 * i)
        for i in range(4):
            core._read32(c + 8 * 1024 + 16 * i)
        assert [core._read32(c + 16 * i) for i in range(4)] == [0, 0x01234567, 0, 0x01234567]


# -- CACHE's address checks (UM p.405) ----------------------------------------------------


def test_cache_with_a_misaligned_address_raises_address_error():
    # TEST ROM: nemu64-test address_error_exception ``UnalignedCacheData``,
    # ``UnalignedCacheInstruction``: aligned to 8 or 4 no exception, to 2 AdEL
    for op in (D_INDEX_WB_INVALIDATE, I_INDEX_INVALIDATE):
        core, bus = cached_core([cache(op, A0, 4), cache(op, A0, 2), NOP])
        core.gpr[A0] = KSEG0 + 0x2000
        core.step()
        assert core.pc == KSEG0 + 0x1004
        core.step()
        assert core.pc == 0xFFFFFFFF80000180
        assert (core.cp0[13] >> 2) & 31 == 4 and core.cp0[13] & 0x3000007C == 0x10
        assert core.cp0[8] == KSEG0 + 0x2002 and core.cp0[14] == KSEG0 + 0x1004


def test_cache_on_an_unmapped_page_raises_a_tlb_load_miss_never_modification():
    core, _bus = cached_core([cache(D_HIT_WB_INVALIDATE, A0), NOP])
    core.gpr[A0] = 0x00400000  # kuseg, no entry
    core.step()
    assert (core.cp0[13] >> 2) & 31 == 2 and core.cp0[8] == 0x00400000  # TLBL (refill)
    core, _bus = cached_core([cache(D_CREATE_DIRTY_EXCLUSIVE, A0), NOP])
    core.cp0[2] = core.cp0[3] = (0x7 << 6) | (3 << 3) | 0b011  # V, G, not D
    core.cp0[10], core.cp0[5] = 0x00400000, 0
    core._tlb_write(0)
    core.gpr[A0] = 0x00400000
    core.step()
    assert core.pc == KSEG0 + 0x1004  # no TLB Modification (UM p.403)


# -- time (UM Tables 11-1, 11-2; 4.9) -----------------------------------------------------


def test_a_hit_costs_nothing_and_a_miss_the_tables_stall():
    core, bus = cached_core()
    # a D-cache line fill on RamSysAD: 4 words at 1 SClock each = 12 half-PClocks
    assert (32 + MISS_BEFORE) % 3 == 0  # the request reaches the bus on an SClock edge
    core.time = 32
    core._read32(KSEG0 + 0x2000)
    assert core.time == 32 + MISS_BEFORE + 0 + 12 + MISS_AFTER
    before = core.time
    core._read32(KSEG0 + 0x2004)
    assert core.time == before
    core.time = 33  # off the edge: the synchronisation waits 2 more half-PClocks
    core._read32(KSEG0 + 0x3000)
    assert core.time == 33 + MISS_BEFORE + 2 + 12 + MISS_AFTER
    # an I-cache line fill: 8 words = 24 half-PClocks, around one PCycle for the step
    core, bus = cached_core([NOP])
    core.time = 32
    core.step()
    assert core.time == 32 + MISS_BEFORE + 24 + MISS_AFTER + 2


def test_uncached_stores_go_through_a_four_entry_write_buffer():
    core, bus = cached_core()
    bus.latency = 10  # 30 half-PClocks a single write
    for i in range(4):
        core._write32(KSEG1 + 0x2000 + 4 * i, i)
    assert core.time == 0  # "the pipeline continues" (UM 4.9)
    assert len(bus.log) == 4  # each already sent, in order
    core._write32(KSEG1 + 0x2010, 4)  # a fifth waits for the oldest to finish
    assert core.time == 30
    core._read32(KSEG1 + 0x2000)  # a read waits for the buffer to empty, then its own time
    # (since decision 61 an uncached read has a miss's stall around it: 150 + MISS_BEFORE
    # is 160, waiting to the SClock edge at 162)
    assert core.time == 5 * 30 + MISS_BEFORE + 2 + 30 + MISS_AFTER


def test_an_uncached_load_has_a_misss_stall_around_the_boards_answer():
    # decision 61 (HYPOTHESIS by analogy with UM Table 11-1; FITTED with the board's time to
    # nemu64-test LoadFromUncached*): the stall before, the wait to an SClock edge, the
    # board's single read, the transfer in
    core, bus = cached_core()
    bus.latency = 5  # 15 half-PClocks
    core.time = 1
    core._read32(KSEG1 + 0x2000)
    assert core.time == 1 + MISS_BEFORE + 1 + 15 + MISS_AFTER  # 11 -> 12, the next edge


def test_a_snapshot_with_lines_held_round_trips_and_continues_identically():
    import json

    words = [ori(T0, 0, 1), (0x2B << 26) | (A0 << 21) | (T0 << 16), NOP, NOP, NOP]
    core, bus = cached_core(words)
    core.gpr[A0] = KSEG0 + 0x2000
    core.step()
    core.step()  # a dirty line, a filled I-cache line
    saved = ChipState.from_dict(json.loads(json.dumps(core.snapshot().to_dict())))
    assert saved == core.snapshot()
    fresh = VR4300(bus)
    fresh.restore(saved)
    for _ in range(3):
        core.step()
        fresh.step()
    assert fresh.snapshot() == core.snapshot()
    assert fresh.dcache_dirty[(0x2000 >> 4) & 511] == 1


# -- Random after a write to Wired (cp0.py) -----------------------------------------------


def _simulate(cycles, wired):
    random = 31
    for _ in range(cycles):
        random = 31 if random == wired else (random - 1) & 63
    return random


def test_random_decrement_as_nemu64_test_expects():
    # TEST ROM: nemu64-test cop0 ``RandomDecrement``: MTC0 Wired; NOP; NOP; MFC0 Random
    # reads simulate(1); 14 NOPs on, simulate(16); 14 more, simulate(31); 68 more,
    # simulate(100); for every Wired value 0-63
    program = [NOP, mtc0(A0, WIRED), NOP, NOP, mfc0(8, RANDOM)]
    program += [NOP] * 14 + [mfc0(9, RANDOM)] + [NOP] * 14 + [mfc0(10, RANDOM)]
    program += [NOP] * 68 + [mfc0(11, RANDOM)]
    for wired in range(64):
        core, _bus = make(program)
        core.gpr[A0] = wired
        for _ in program:
            core.step()
        got = [core.gpr[r] for r in (8, 9, 10, 11)]
        assert got == [_simulate(n, wired) for n in (1, 16, 31, 100)], wired


def test_random_masking_and_read_early_as_nemu64_test_expects():
    # TEST ROM: ``RandomMasking`` (27), ``RandomReadEarly`` (a CP0-hazard row: 21, 29; 21, 31)
    core, _bus = make([NOP, mtc0(0, WIRED), NOP, NOP, mtc0(A0, RANDOM), NOP, NOP, mfc0(8, RANDOM)])
    core.gpr[A0] = 0xFFFFFFFF
    for _ in range(8):
        core.step()
    assert core.gpr[8] == 27
    for gap, expected in ((0, 29), (1, 31)):
        program = [NOP, mtc0(A0, WIRED)] + [NOP] * 11 + [mfc0(8, RANDOM), NOP, NOP]
        program += [mtc0(A1, WIRED)] + [NOP] * gap + [mfc0(9, RANDOM)]
        core, _bus = make(program)
        core.gpr[A0], core.gpr[A1] = 20, 5
        for _ in program:
            core.step()
        assert (core.gpr[8], core.gpr[9]) == (21, expected)
