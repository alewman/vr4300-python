<!-- SPDX-License-Identifier: MIT -->
# vr4300-python documents

| Document | What it holds |
| --- | --- |
| [start-here.md](start-here.md) | the chip, the clocks, the core/board boundary, the address spaces, the N64 deviations |
| [isa.md](isa.md) | the decode (UM Figure 16-1) and the instruction families' corners |
| [cp0-tlb.md](cp0-tlb.md) | CP0 registers, TLB, exceptions, interrupts, the CP0 hazards |
| [fpu.md](fpu.md) | CP1: formats, Unimplemented Operation, rounding, latencies |
| [caches.md](caches.md) | the I- and D-caches, every CACHE operation, the write buffer (rung 4 as built) |
| [timing.md](timing.md) | pipeline, interlocks, caches, write buffer, SysAD, the modelling level |
| [validation.md](validation.md) | oracles with tiers, licences, pins; the rung ladder |
| [mame-oracle.md](mame-oracle.md) | the MAME trace recipe that ran, its traps |
| [handoff-brief.md](handoff-brief.md) | scope, names, boundary, U/C lists, rungs, open decisions (Phase 0's record) |
| [decisions.md](decisions.md) | where each open decision stands: taken, settled, or Aubrey's |
| [status.md](status.md) | the current state first, then every rung: its command, its count, the date |
| [provenance.md](provenance.md) | where every piece came from, licences, verdicts, author respect |
| [history.md](history.md) | history: the README's rung-by-rung log, moved on 2026-12-22 |
| [decode.md](decode.md) | the decode table from the figures: chain, marks, C6-C8 |
| [disassembler.md](disassembler.md) | MAME's text, the two recordings, the known differences |
| [handler-subset.md](handler-subset.md) | the restricted form handlers keep to, and its lint |

The speed discussion for the whole machine (CPU, RSP, RDP, threads, no-JIT targets) is in
n64-python's `docs/domains-and-speed.md`.
