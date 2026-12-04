# SPDX-License-Identifier: MIT
"""Rung 0: the SysAD request protocol (UM chapter 12) and the core's bus methods."""

from __future__ import annotations

import pytest

from conftest import make
from vr4300_python.bus import (
    FETCH, LOAD, STORE, RamSysAD, block_base, sclocks_to_half_pclocks,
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
    bus.write(0x102, 2, 0xABCD, STORE)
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
        bus.block_write(0x20, (0,) * 8, STORE)  # 8-word block writes are "for test" only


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
