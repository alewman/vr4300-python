# SPDX-License-Identifier: MIT
"""Rung 0: the register file, reset, the snapshot, and the step's plumbing."""

from __future__ import annotations

import json

import pytest

from conftest import make
from vr4300_python import VR4300, ChipState
from vr4300_python.bus import RamSysAD
from vr4300_python.cpu import CP0_CONFIG, CP0_PRID, CP0_RANDOM, CP0_STATUS, RESET_VECTOR
from vr4300_python.state import STATE_FIELDS

SYNC, NOP = 0x0000000F, 0x00000000

#: Attributes of the chip that are not state: its wiring and configuration, the step's
#: per-instruction scratch (``nullify``, ``return_target`` and ``next_pc`` are set before every
#: handler; ``exc_refill`` and ``exc_ce`` are set with an exception and cleared by its
#: entry in the same step; ``xlat_cached`` is set by every translation for the access that
#: asked for it, rung 4) and the dispatch.
NOT_STATE = {"bus", "ratio", "prid", "nullify", "return_target", "next_pc", "_handlers",
             "exc_refill", "exc_ce", "xlat_cached", "_timing"}  # fmt: skip


def test_every_attribute_is_in_the_snapshot_or_declared_not_state():
    chip = VR4300(RamSysAD())
    assert set(vars(chip)) == set(STATE_FIELDS) | NOT_STATE
    assert len(vars(chip)) < 80  # PyPy keeps instances below 80 attributes off dicts


def test_cold_reset_as_the_manual_says():
    # UM 6.4.4 (p.183): ERL and BEV set, TS SR RP clear; Config BE set, EP clear, EC from
    # DivMode (1:1.5 -> 111b, Figure 5-16); Random 31; the PC at the reset vector.
    chip = VR4300(RamSysAD())
    assert chip.pc == RESET_VECTOR == 0xFFFFFFFFBFC00000
    assert chip.cp0[CP0_STATUS] == (1 << 22) | (1 << 2)
    config = chip.cp0[CP0_CONFIG]
    assert config >> 28 == 0b111 and config & (1 << 15) and (config >> 24) & 15 == 0
    assert chip.cp0[CP0_RANDOM] == 31
    assert chip.cp0[CP0_PRID] == 0x0B22 and chip.fcr0 == 0x0B00
    assert VR4300(RamSysAD(), ratio=2).cp0[CP0_CONFIG] >> 28 == 0
    assert VR4300(RamSysAD(), prid=0x0B10).cp0[CP0_PRID] == 0x0B10


def test_a_snapshot_round_trips_through_json_and_continues_identically():
    core, bus = make([SYNC] * 8)
    core.gpr[5] = 0xFFFFFFFF80001234
    core.hi, core.lo, core.fpr[3], core.fcr31 = 1, 2, 0x3FF0000000000000, 0x01000000
    core.ll_bit, core.cp0[9] = 1, 0x1234
    core.step()
    core.step()
    saved = ChipState.from_dict(json.loads(json.dumps(core.snapshot().to_dict())))
    assert saved == core.snapshot()
    fresh = VR4300(bus)
    fresh.restore(saved)
    for _ in range(4):
        core.step()
        fresh.step()
    assert fresh.snapshot() == core.snapshot()
    with pytest.raises(ValueError):
        ChipState.from_dict({**saved.to_dict(), "extra": 1})


def test_step_runs_sync_and_r0_stays_zero():
    core, bus = make([SYNC, SYNC])
    core.gpr[0] = 7  # nothing writes r0; step() keeps it 0 even if something did
    core.step()
    assert core.gpr[0] == 0 and core.pc == 0xFFFFFFFF80001004
    # one PCycle (2 half-PClocks) plus the fetch: since decision 61 a miss's stall (10, then
    # to the SClock edge at 12) around the bus's one SClock (3 half-PClocks at 1:1.5), 2 more
    assert core.time == 12 + 3 + 2 + 2
    assert bus.log == [("read", 0x1000, 4, SYNC, 0)]


def test_a_branch_target_is_taken_after_the_delay_slot():
    core, _ = make([SYNC, SYNC, SYNC])
    core.delay_target = 0xFFFFFFFF80001000  # as a branch handler would leave it
    core.step()  # the delay slot
    assert core.pc == 0xFFFFFFFF80001000


def test_unbuilt_handlers_say_their_rung_and_exceptions_are_taken():
    core, _ = make([0x49000000])  # BC2F: not built (no COP2 on the N64; nothing runs it)
    core.cp0[CP0_STATUS] |= 1 << 30  # CU2: past the coprocessor check
    with pytest.raises(NotImplementedError, match="later rung"):
        core.step()
    core, _ = make([0x0000000E])  # SPECIAL 0Eh: reserved -> RI, taken (rung 2)
    core.step()
    assert (core.cp0[13] >> 2) & 31 == 10 and core.pc == 0xFFFFFFFFBFC00380
    core, _ = make([NOP], at=0x80001000)
    core.cp0[CP0_STATUS] = 0  # ERL clear: kuseg is mapped
    core.set_pc(0x00010000)  # (the zeroed TLB maps VPN2 0, ASID 0: invalid entries)
    core.step()  # no entry matches: a TLB miss on the fetch, at the refill vector
    assert (core.cp0[13] >> 2) & 31 == 2 and core.pc == 0xFFFFFFFF80000000


def test_an_unimplemented_fpu_cell_sets_cause_e_and_raises_fpe():
    # Figure 17-3's gamma (p.614) and UM 8.2.7: the E cause bit, then the FP exception.
    core, _ = make([0x46000010])  # COP1 fmt S, function 10h: gamma
    core.cp0[CP0_STATUS] |= 1 << 29  # CU1
    core.fcr31 = 0x3F << 12  # stale cause bits are cleared first
    core.step()
    assert (core.cp0[13] >> 2) & 31 == 15
    assert core.fcr31 == 1 << 17


def test_phi_cells_do_nothing():
    core, _ = make([0x42000003])  # CP0 function 03h: phi
    before = core.snapshot()
    core.step()
    after = core.snapshot()
    assert after.pc == before.pc + 4 and after.exc_code == -1
    # Random (1) steps and Count (9) advances; nothing else changes
    assert after.gpr == before.gpr
    assert after.cp0[2:9] + after.cp0[10:] == before.cp0[2:9] + before.cp0[10:]
