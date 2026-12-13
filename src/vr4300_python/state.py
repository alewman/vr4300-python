# SPDX-License-Identifier: MIT
"""ChipState: a snapshot of everything inside the VR4300 that the core models so far.

A snapshot loads into a fresh chip and the chip continues identically (the sh2-rust lesson
of 2026-11-25, handoff-brief "Snapshots"). Rung 0 holds the architectural registers, the
branch-delay state, the pending exception and the time; each later rung adds its state
here in the same commit (the TLB at rung 2, the caches and write buffer at rung 4, the
pipeline's stall state at rung 5; rung 2 added the TLB, the reserved registers' latch and
a pending NMI; the COP2 moves' latch came with n64-python's nemu64-test run; rung 4 added
both caches' tags, bits and data, the write buffer and Random's pending reset), and tests/test_state.py checks that every attribute of
the chip is in the snapshot, so nothing is left out by accident.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, fields


@dataclass(frozen=True)
class ChipState:
    gpr: tuple[int, ...]  # 32 general registers, 64 bits each; gpr[0] is always 0
    hi: int  # HI and LO, 64 bits each
    lo: int
    pc: int  # the virtual address of the next instruction (64 bits, sign-extended)
    delay_target: int  # -1, or the branch target the next instruction (a delay slot) leads to
    ll_bit: int  # LLbit (UM 16, LL/SC)
    cp0: tuple[int, ...]  # 32 CP0 registers as stored (cp0.py gives them their behaviour)
    cp0_latch: int  # the last value written to any CP0 register (read by the reserved ones)
    tlb: tuple[int, ...]  # 32 TLB entries, 5 integers each: mask, EntryHi, EntryLo0, EntryLo1, G
    nmi_pending: int  # 1 between the NMI pin's edge and the next instruction boundary
    fpr: tuple[int, ...]  # 32 FPU registers, 64 bits each (FGR0-FGR31, UM 7.2)
    fcr0: int  # FPU Implementation/Revision
    fcr31: int  # FPU Control/Status
    cop2_latch: int  # the 64-bit value the COP2 moves write and read (no COP2 on the N64)
    exc_code: int  # -1, or the ExcCode an instruction raised and step() has not yet taken
    random_reset: int  # instructions until Random goes to 31 after an MTC0 to Wired (0: none)
    icache_ptag: tuple[int, ...]  # 512 I-cache lines: PA[31:12]
    icache_valid: tuple[int, ...]  # ... their valid bits
    icache_data: tuple[int, ...]  # ... their 4096 words, line by line
    dcache_ptag: tuple[int, ...]  # 512 D-cache lines: PA[31:12]
    dcache_valid: tuple[int, ...]  # ... valid bits
    dcache_dirty: tuple[int, ...]  # ... dirty bits (kept while a line is invalid: cache.py)
    dcache_data: tuple[int, ...]  # ... their 8192 bytes, line by line
    write_buffer: tuple[int, ...]  # the times (half-PClocks) its entries finish, oldest first
    load_dest: int  # the GPR the previous instruction loaded, for the load interlock (0: none)
    fpu_dest: int  # the fd the previous FPU operation wrote, for the FPU's interlock (-1: none)
    count_phase: int  # Count's divide-by-two phase in half-PClocks (bits 1-0) and the
    # increments a write to Count still swallows (above them, 0-2), set by a write to Count
    ip7_due: int  # the time (half-PClocks) a Count/Compare match's IP7 is due (0: none)
    time: int  # half-PClocks since construction

    def to_dict(self) -> dict:
        """Plain types only (lists and integers), for JSON."""
        return {k: list(v) if isinstance(v, tuple) else v for k, v in asdict(self).items()}

    @classmethod
    def from_dict(cls, data: dict) -> ChipState:
        names = {f.name for f in fields(cls)}
        if set(data) != names:
            raise ValueError(f"fields differ: {sorted(set(data) ^ names)}")
        return cls(**{k: tuple(v) if isinstance(v, list) else v for k, v in data.items()})


STATE_FIELDS = tuple(f.name for f in fields(ChipState))

__all__ = ["STATE_FIELDS", "ChipState"]
