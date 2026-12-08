# SPDX-License-Identifier: MIT
"""Rung 0: the SysAD request protocol (UM chapter 12) and the core's bus methods."""

from __future__ import annotations

import pytest

from conftest import make
from vr4300_python.bus import (
    FETCH, LOAD, STORE, RamSysAD, block_base, drive, sclocks_to_half_pclocks,
)  # fmt: skip
from vr4300_python.cpu import EXC_ADEL, EXC_ADES


def test_single_transfers_stay_inside_one_word_and_are_big_endian():
    bus = RamSysAD()
    bus.ram[0x100:0x108] = bytes.fromhex("0011223344556677")
    assert bus.read(0x100, 4, LOAD) == (0x00112233, 1)
    assert bus.read(0x101, 3, LOAD) == (0x112233, 1)  # LWL/LWR's 3-byte size (Table 12-6)
    assert bus.read(0x107, 1, LOAD) == (0x77, 1)
    with pytest.raises(ValueError):
        bus.read(0x102, 4, LOAD)  # crosses a word
    with pytest.raises(ValueError):
        bus.read(0x100, 8, LOAD)  # 8 bytes is a 2-word block, not a single read
    bus.write(0x102, 2, 0xABCD, STORE, 0xABCD)
    assert bus.ram[0x100:0x104] == bytes.fromhex("0011abcd")


def test_blocks_are_aligned_words_in_address_order():
    bus = RamSysAD()
    bus.ram[0x20:0x40] = bytes(range(32))
    words, sclocks = bus.block_read(0x2C, 8, FETCH)  # an I-cache line: 8 words
    assert block_base(0x2C, 8) == 0x20 and words[0] == 0x00010203 and len(words) == 8
    assert sclocks == 8
    # a D-cache line: the 16-byte block around 0x2C starts at 0x20
    assert bus.block_read(0x2C, 4, LOAD)[0] == (0x00010203, 0x04050607, 0x08090A0B, 0x0C0D0E0F)
    with pytest.raises(ValueError):
        bus.block_read(0x20, 3, LOAD)
    with pytest.raises(ValueError):
        bus.block_write(0x20, (0,) * 3, STORE)  # 2, 4 or 8 words (8: the I-cache's, rung 4)


def test_time_conversion():
    # MasterClock:PClock 1:1.5 on the N64: one SClock is 1.5 PClocks, 3 half-PClocks.
    assert sclocks_to_half_pclocks(1) == 3
    assert sclocks_to_half_pclocks(10, 2) == 40
    assert sclocks_to_half_pclocks(1, 4) == 8


def test_core_bus_methods_issue_the_documented_requests():
    core, bus = make([])
    core.gpr[0] = 0
    core._write32(0xFFFFFFFFA0002000, 0x11223344)  # kseg1: a single word write
    assert core._read16(0xFFFFFFFFA0002002) == 0x3344
    core._write64(0xFFFFFFFF80002008, 0x0102030405060708)  # a doubleword: a 2-word block
    assert core._read64(0xFFFFFFFF80002008) == 0x0102030405060708
    assert core._read8(0xFFFFFFFF80002003) == 0x44
    assert [entry[0] for entry in bus.log] == ["write", "read", "block_write", "block_read", "read"]
    assert bus.log[2][3] == (0x01020304, 0x05060708)
    assert core.exc_code == -1


def test_misaligned_accesses_raise_address_error_and_make_no_request():
    core, bus = make([])
    assert core._read32(0xFFFFFFFF80002002) == 0
    assert core.exc_code == EXC_ADEL and bus.log == []
    core.exc_code = -1
    core._write16(0xFFFFFFFF80002001, 0)
    assert core.exc_code == EXC_ADES and bus.log == []


def test_a_single_write_drives_the_shifted_register_on_every_lane():
    """The whole bus word of a sub-word store: the register shifted so its low byte sits
    in the last valid lane; higher lanes carry its next bytes, lower lanes zeros. TEST
    ROM: nemu64-test 9a8b9f7 cart_memory::write (SB of 0x123456BA at offset 1 reads back
    0x56BA0000; SB 0xBA and SH 0xBADC at offset 0 read back 0xBA000000, 0xBADC0000);
    DOC: n64brew Memory map (SB of 0x12345678 to 0x04600011 writes 0x56780000)."""
    assert drive(0x123456BA, 0x10000001, 1) == 0x56BA0000
    assert drive(0xBA, 0x10000000, 1) == 0xBA000000
    assert drive(0xBADC, 0x10000000, 2) == 0xBADC0000
    assert drive(0x12345678, 0x04600011, 1) == 0x56780000
    assert drive(0xFFFFFFFF_89ABCDEF, 0x10000004, 4) == 0x89ABCDEF
    core, bus = make([])
    core.gpr[0] = 0
    core._write8(0xFFFFFFFFA0002001, 0xFFFFFFFF_123456BA)  # SB: rt passed whole
    core._write16(0xFFFFFFFFA0002002, 0x1234_5678_9ABC_DEF0)  # SH at lane 2: no shift
    assert bus.words == [0x56BA0000, 0x9ABCDEF0]
    assert bus.ram[0x2000:0x2004] == bytes.fromhex("00badef0")  # only the valid bytes
    # SWR at lane 1 (the word's first two bytes): the register shifted left by 16
    core.gpr[5] = 0xAABBCCDD
    core._write_part(0xFFFFFFFFA0002000, 2, core.gpr[5])
    assert bus.log[-1][1:4] == (0x2000, 2, 0xCCDD) and bus.words[-1] == 0xCCDD0000
