<!-- SPDX-License-Identifier: MIT -->
# vr4300-python documents (Phase 0)

| Document | What it holds |
| --- | --- |
| [start-here.md](start-here.md) | the chip, the clocks, the core/board boundary, the address spaces, the N64 deviations |
| [isa.md](isa.md) | the decode (UM Figure 16-1) and the instruction families' corners |
| [cp0-tlb.md](cp0-tlb.md) | CP0 registers, TLB, exceptions, interrupts, the CP0 hazards |
| [fpu.md](fpu.md) | CP1: formats, Unimplemented Operation, rounding, latencies |
| [timing.md](timing.md) | pipeline, interlocks, caches, write buffer, SysAD, the modelling level |
| [validation.md](validation.md) | oracles with tiers, licences, pins; the rung ladder |
| [mame-oracle.md](mame-oracle.md) | the MAME trace recipe that ran, its traps |
| [handoff-brief.md](handoff-brief.md) | scope, names, boundary, U/C lists, rungs, open decisions |

The speed discussion for the whole machine (CPU, RSP, RDP, threads, no-JIT targets) is in
n64-python's `docs/domains-and-speed.md`.
