<!-- SPDX-License-Identifier: MIT -->
# The caches, the write buffer and CACHE (rung 4)

Built 2026-12-08 (work-queue task era3-rung4). The code is `src/vr4300_python/cache.py`
(the mixin `Caches`), reached from the bus methods of `cpu.py` (`_fetch`, `_read`,
`_write`, `_write_part`, and the new `_cache_op` that CACHE calls); the cache attribute of
each translation comes from `cp0.py` (`xlat_cached`); Random's reset after a write to
Wired is in `cp0.py` and `step()`. Tests: `tests/test_cache.py`. Seeded faults: the 20
after `RUNG4` in `scripts/seeded_faults.py`.

Evidence, strongest first where sources meet: nemu64-test 9a8b9f7 (thelemmy/lemmy-64, MIT,
read in n64-python's `reference/src/nemu64-test`; tier 3: its author's expectations from
runs on real consoles, which we have not seen), cited by test name; the NEC VR4300 User's
Manual U10504EJ7V0UMJ1 (UM, tier 2, page cited). "Matches nemu64-test's expectation"
through n64-python's board is the judge; nothing here was measured on a console by us.

## Organisation (UM 11.2, p.275-278; DOC)

| | I-cache | D-cache |
| --- | --- | --- |
| size, lines, line | 16 KB, 512, 8 words (32 bytes) | 8 KB, 512, 4 words (16 bytes) |
| index | VA[13:5] | VA[12:4] |
| tag | PA[31:12] and valid | PA[31:12], valid and dirty |
| policy | read only | write-back, allocate on load and store misses (UM 11.3.2) |
| fill | 8-word block read, sequential (UM 11.3.3) | 4-word block read (UM 11.3.2) |

Where the caches apply (UM Table 5-6, Figure 5-16, Table 5-5, p.136; DOC): kseg0 and
ckseg0 by Config.K0, kseg1 and ckseg1 never, a mapped page by its TLB entry's C field,
xkphys by address bits 61-59; C or K0 = 010 is uncached, any other value cached; kuseg
under Status.ERL is unmapped and uncached. The core's state after a cold reset leaves K0 at
000 (cached); on the N64 the board's IPL1 writes Config (n64-python `boot.py`).

A line's physical address is its tag with the index's page-offset bits (PA[11:5] or
PA[11:4]); the index bit above the page (VA13, VA12) is not part of it: a write-back goes
to the address the tag names (UM p.403; TEST ROM `CacheLineIndexPtagConflict`).

## The dirty bit and the CACHE operations

The console keeps the D-cache's dirty bit apart from valid. Each rule below is a TEST ROM
row of nemu64-test (`src/tests/cache/dcache.rs`, `icache.rs`, `src/tests/cop0/*cache*`) or
the manual where it is silent on the difference:

| Event | Effect | Evidence |
| --- | --- | --- |
| a store (hit or miss) | the line is dirty | UM 11.3.2 |
| a line fill | the new line is clean; a valid dirty victim is written back after the fill, through the write buffer | UM 11.3.1-11.3.2 |
| a miss on an invalid line | no write-back, whatever its dirty bit | TEST ROM `WriteCacheLineManuallyInvalid` |
| Index_Load_Tag (D) | TagLo = PTag in 27-8, PState 11 when valid (clean or dirty), 00 when not; other bits 0 | UM Figure 5-18 Caution 1; TEST ROM `DataCacheIndexLoadTag` |
| Index_Load_Tag (I) | PState 10 when valid | UM Figure 5-18; TEST ROM `InstructionCacheIndexStoreTag` |
| Index_Store_Tag (D, I) | the tag from TagLo 27-8, valid from TagLo bit 7 (00, 01 invalid; 10, 11 valid); dirty untouched | UM B.1.1 (bit 7); TEST ROM `WriteCacheLineManually*`, `IndexStoreTagDirtyIsNotWrittenBack`, `MoveCacheLine`, `UnusedBitsInCacheReadWrite` (TagLo 0xFFFFFFFF reads back 0x0FFFFFC0) |
| Index_Write_Back_Invalidate (D) | a valid line: written back when dirty, invalid, dirty kept, and its tag becomes the operand's page; an invalid line: untouched | TEST ROM `DataCacheIndexWriteBackInvalidate` (tags of lines 3-4 move to the operand's page, line 5's does not), `IndexWriteBackInvalidateKeepsDirtyFlag` |
| Index_Invalidate (I) | invalid, and the tag becomes the operand's page, valid or not | TEST ROM `InstructionCacheIndexInvalidate` ("ptag mismatch" rows) |
| Create_Dirty_Exclusive (D) | on a hit nothing; on a miss a valid dirty line is written back, then the line takes the operand's tag, valid, **not dirty** | TEST ROM `DataCacheCreateDirtyExclusive` (the manual says "set the cache state to dirty"; the lines it creates are not written back when replaced); dirty cleared on a miss: HYPOTHESIS |
| Hit_Invalidate (D, I) | on a hit invalid; dirty kept | UM p.404; TEST ROM `HitInvalidateKeepsDirtyFlag`, `InstructionCacheHitInvalidate` |
| Hit_Write_Back_Invalidate (D) | on a hit written back when dirty, invalid, dirty kept | TEST ROM `HitWriteBackInvalidateKeepsDirtyFlag`, `DataCacheHitWriteBackInvalidate` |
| Hit_Write_Back (D) | on a hit written back when dirty, then clean | UM B.1.1 ("can be cleared by ... Hit_Write_Back"); TEST ROM `DataCacheHitWriteBack` |
| Fill (I) | the line read from memory, valid | UM p.404; TEST ROM `InstructionCacheFill` |
| Hit_Write_Back (I) | on a hit the line written as one 8-word block | UM p.404, Table 12-8 ("8 words, for I-cache only"); TEST ROM `InstructionCacheHitWriteBack` |
| unlisted combinations (D 7, I 3 and 7, caches 2-3) | nothing | HYPOTHESIS (UM: undefined; U12) |

CACHE's access (UM p.402-405): the address is base + offset, translated as a load (TLB Miss
and TLB Invalid may be raised, never TLB Modification); it must be word-aligned, else
Address Error (AdEL), BadVAddr the address (TEST ROM: address_error_exception
`UnalignedCacheData`, `UnalignedCacheInstruction`). The address's own cache attribute is
not consulted (TEST ROM `WriteBackCacheDataIndexWriteBackInvalidateUncachedAddress`: an
index operation through kseg1 acts as through kseg0); Hit operations on an uncached address
compare the tag as usual (HYPOTHESIS: the manual calls it undefined, U12). No Watch
exception (HYPOTHESIS).

Power-on: every line invalid, tag 0, clean, data 0 (HYPOTHESIS: "Neither a cold reset nor
a soft reset makes the state of a cache invalid", UM 11.4, and the power-on contents are
unknown; every IPL3 invalidates both caches first). Resets do not touch the caches.

## Time

| Event | Cost (half-PClocks) | Evidence |
| --- | --- | --- |
| a hit (fetch, load or store) | 0 beyond the instruction's PCycle | UM p.274 ("read in one PClock cycle"); the store's second cycle and the store-then-load stall are rung 5's |
| a miss | 10 (stall detection 1 PCycle, hand-off to the write buffer 1, synchronisation 1, transfer to the external bus 2), then up to the next SClock edge (0-2), then the board's block read, then 2 (into the cache) | UM Tables 11-1 and 11-2 for the rows; HYPOTHESIS for the split: the tables' "M" and the line's transfer (2 or 8 cycles) are taken as the board's answer to the block read |
| an uncached load or fetch | after the write buffer has drained, a miss's stall around the board's answer (10, the SClock edge, the answer, 2): rung 5, decision 61 | HYPOTHESIS by analogy with UM Table 11-1; FITTED with the board's RDRAM time to nemu64-test `LoadFromUncached*` and `LoadMiss*`; the drain: timing.md |
| an uncached store, a write-back | 0 to the pipeline: the write buffer holds it (four entries); a fifth waits for the oldest | UM 4.9 (DOC); the timing of a buffered write against the board's clock: HYPOTHESIS |

The write buffer sends each write to the board when it is issued, so the board sees every
request in program order (UM 12.4.1), stamped with its issue time; the buffer's own clock
only decides when the pipeline must wait. Not modelled at rung 4: the COp interlock of a
CACHE instruction, the store-then-access stall (DCB), the load interlock (LDI), the
multiply/divide stall, the cache-miss restart's exact phase ("Critical Doubleword First",
UM 11.3.2): rung 5.

## Random after a write to Wired

Random decrements once per instruction from 31 down to Wired (UM 5.4.2; TEST ROM cop0
`RandomDecrement`). A write to Wired sets it to 31 (UM 5.4.2), but not at once: the
instruction after the MTC0 still reads Random's old sequence, the second after it reads
31, the third 30 (TEST ROM: `RandomDecrement`, MTC0 Wired, two NOPs, MFC0 Random reads one
step after 31; `RandomMasking` reads 27 six instructions on; `RandomReadEarly`, a
CP0-hazard row, reads the old sequence right after the MTC0 and 31 one instruction later).
Built as a countdown, `random_reset`: the MTC0 to Wired sets it to 2; `step()` counts it
down after Random's own step and sets Random to 31 when it reaches 0. This replaces
decision 16's reading (31 at the MTC0 itself). Per instruction, not per PCycle: the tests
run without stalls (HYPOTHESIS for a stalled pipeline, rung 5).

## The harnesses

The rung 0-3 unit tests run with kseg0 uncached (`tests/conftest.py`, `make(k0=...)`,
Config.K0 = 010), so every fetch, load and store there is the SysAD request it was written
against; the caches' tests pass `k0=K0_CACHED`. The MAME lockstep (`validation/
compare_regs.py`) also sets K0 = 010: MAME 0.285 models no cache contents, and uncached the
harness's RDRAM is the core's memory (SC's undo, the instruction words it reads).

## What no judge we hold decides

- What a cache holds at power-on (no capture; every boot invalidates it).
- CACHE on an uncached address beyond nemu64-test's index row; the unlisted combinations.
- Create_Dirty_Exclusive's dirty bit on a miss of an invalid line that was dirty.
- The split of a miss's time between the core and the board; a buffered write's time.
