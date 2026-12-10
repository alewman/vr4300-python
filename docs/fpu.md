<!-- SPDX-License-Identifier: MIT -->
# CP1: the floating-point unit

Built at rung 3 (work-queue task era3-27, 2026-12-04): `src/vr4300_python/_fpu.py` (the
handlers) over `src/vr4300_python/_softfloat.py` (the integer soft-float). The counts are
in [status.md](status.md), the provisional choices in [decisions.md](decisions.md) rows
21-32.

Sources: UM chapters 7, 8 and 17 (tier 2, DOC); n64brew COP1 (tier 3, facts only, pinned
revision 5933; OBSERVED by its authors); nemu64-test `src/tests/cop1` (lemmy-64, MIT, pin
`9a8b9f7`; its author's hardware runs, TEST ROM, tier 3, read for facts: run by era3-28);
krom's CPUTest/CP1 programs and pictures (Unlicense, tier 3; run here through n64-python's
board). The method of the soft-float (one exact value, rounded once, in integers) is the
family's, from sh4-python's `fpu.py` and docs/fpu.md (MIT, ours), read for its shape only:
another chip, another manual, no code shared.

## Registers

- `fpr`: 32 registers of 64 bits; `fcr0` (FCR0, read-only) and `fcr31` (FCR31, the
  Control/Status register) (UM 7.2, Figure 7-1, Table 7-1). FCR0 is 0x0B00 on retail units
  (n64brew, OBSERVED; decided in advance). nemu64-test `CFC1CTC1_0` expects 0xA00: a
  conflict between two tier-3 sources, left to era3-28's run (decision 30).
- **Status.FR = 1**: each number names one 64-bit register.
- **Status.FR = 0** (the R4000 pairing, UM 7.2.1-7.2.2): for the loads, stores and moves
  a 32-bit access to an even number is that register's low word, to an odd number the
  **high word of the even register below**; a 64-bit access (LDC1, SDC1, DMTC1, DMFC1)
  ignores bit 0. TEST ROM: krom's COP1FullMode picture (pixel-identical on the board) and
  nemu64-test `full_vs_half_mode`. The computational instructions ignore bit 0 of **fs
  only** (ft and fd as numbered): UM says an odd number is undefined there; nemu64-test
  and n64brew (Full Mode vs Half Mode) say fs (decision 21).
- **32-bit results** (S and W) clear the upper word of fd; LWC1 and MTC1 keep it; MOV.S
  copies all 64 bits (nemu64-test `UpperBitsOf32BitOperationFull`; decision 22). MAME
  0.285 keeps the upper word (a classified lockstep difference).
- The handlers read Status.FR through the primitive `_fr()` (docs/handler-subset.md).

## FCR31 (UM 7.2.4, Figure 7-2)

| Bits | Field | The core |
| --- | --- | --- |
| 1-0 | RM | RN, RZ, RP, RM (Table 7-3) for every rounded result and CVT.W/L |
| 6-2 | Flags V Z O U I | OR'd with an operation's causes **unless the exception is taken** ("only the Cause bit is influenced", UM 7.2.4) |
| 11-7 | Enables V Z O U I | a Cause bit with its Enable bit takes the Floating-Point exception |
| 17-12 | Cause E V Z O U I | replaced by every computational, conversion and compare instruction except MOV (decision 27) |
| 23 | C | set by C.cond.fmt and CTC1 only |
| 24 | FS | flush underflowed results (below) |

Writable bits: 0x0183FFFF (nemu64-test `CFC1CTC1_31`). CTC1 to FCR31 takes the exception
**at the CTC1** when the new Cause bits meet their Enables, or E is set (UM 7.2.4; nemu64-test
`FireExceptionViaCTC1`, EPC = the CTC1; decision 28). CTC1 to FCR0 or a reserved number is
ignored; CFC1 of a reserved number reads 0 (decision 29). The exception is ExcCode 15 (FPE)
through the general vector, with the destination register unchanged (UM 8.2.2-8.2.7).

## The soft-float (`_softfloat.py`)

Pure functions on bit patterns: each takes the operands, the format and FCR31, and returns
(result, cause). No host float, no loop, no division operator (docs/handler-subset.md): the
significand division is 64 restoring steps (`wide_divmod`, the steps of `_bits.udivmod64`
without the mask), the square root 96 digit-by-digit steps (`isqrt`), the bit length
`x.bit_length()` (a listed builtin since 2026-12-10, handler-subset.md "Builtins"; it
replaced `bitlen`, a binary search written out). Every result is computed **exactly** (Python's
integers) and rounded **once** (`round_pack`).

| Case | What the core does | Evidence |
| --- | --- | --- |
| NaN kinds | fraction MSB **set = signalling**, clear = quiet (reversed from IEEE 754-2008) | DOC UM 7.3 p.218; n64brew |
| denormal or quiet-NaN source (computational and conversion instructions, not MOV, not compares) | E (unimplemented), destination unchanged | DOC UM 8.2.7, Table 8-2; nemu64-test ("Signalling NANs aren't supported" in its Rust naming) |
| signalling-NaN source | V; the FPU's qNaN 0x7FBFFFFF / 0x7FF7FFFF_FFFFFFFF | DOC UM 8.2.3, Table 8-1; the pattern n64brew (OBSERVED), nemu64-test |
| inf - inf, 0 x inf, 0/0, inf/inf, sqrt(x < 0) | V, the FPU's qNaN | DOC UM 8.2.3 |
| x / 0, x finite non-zero | Z, a signed infinity | DOC UM 8.2.4 |
| overflow | O and I always together; Table 8-1's default per RM (inf, or the largest normal) | DOC UM 8.2.5, Table 8-2 note *1 |
| underflow (a non-zero result whose rounded magnitude, exponent unbounded, is below 2^Emin) | FS = 1 with U and I disabled: Table 7-2's flush value (+-0, or +-2^Emin toward the rounding direction) with U and I; otherwise E. The VR4300 never produces a denormal | DOC UM 8.2.6 (after rounding), 8.2.7, Tables 7-2 and 8-2; nemu64-test DIV.S flush rows; n64brew (decision 24) |
| exact zero sums | +0, or -0 rounding toward minus infinity; sqrt(-0) = -0 | IEEE 754 (UM: "fully conforms ... with system software"); HYPOTHESIS for this chip (decision 31) |
| CVT.W/L.fmt, ROUND/TRUNC/CEIL/FLOOR | E for any NaN, an infinity, a denormal, and a rounded result outside W's -2^31..2^31-1 or L's -(2^53-1)..2^53-1; I when inexact | DOC UM 8.2.7 "Restrictions"; the ranges TEST ROM nemu64-test CVT.W/CVT.L rows (2^53 and -2^53 both E) (decision 25) |
| CVT.S.L, CVT.D.L | E for a long outside -2^55..2^55-1 | DOC UM 7.5.2 (bits 63:55 all zeroes or ones); nemu64-test CVT.D.fmt rows (decision 26) |
| CVT.S.D, CVT.D.S | infinities convert; NaNs and denormals as any operation | TEST ROM nemu64-test CVT.S.fmt "f64::INFINITY" |
| C.cond.fmt | four bits: unordered, equal, less, signal-when-unordered (UM p.566's Operation); a signalling NaN raises V for every condition, a quiet NaN only with bit 3; denormals compare as values; C kept when the exception is taken | DOC UM p.565-566, 8.2.3, 8.2.7; TEST ROM krom's FPUCompare pictures (16 conditions x 49 pairs, pixel-identical on the board) |
| MOV.fmt | a copy: no exception for any operand, FCR31 untouched | DOC UM 7.2.4, 8.2.7 "Caution" |

## Checks

- `tests/test_fpu.py`: the soft-float against an oracle written apart from it (exact
  rationals with `fractions`, the host's IEEE doubles and `struct` singles, in the test
  only): +, -, x, / in all four modes on 300 random pairs a format (round once, I exactly
  when inexact), 2,000 pairs bit for bit against the host to nearest (and sqrt); then the
  special operands, each rounding mode, overflow and underflow defaults, the FS flush,
  conversions and their ranges, the 16 compare conditions, FCR31's settling, and the
  handlers (FR pairing, upper words, the trap leaving fd and the flags, sticky flags,
  CTC1's exception at the CTC1, CFC1, BC1T/F/TL/FL, CU1 clear, a faulting LWC1).
- Seeded faults (`scripts/seeded_faults.py`, from index `RUNG3`): the FR = 0 pairing
  reversed, a rounding mode ignored, flags not sticky, CU1 unchecked, a denormal source
  not trapping, fs's bit 0 kept with FR = 0, the NaN kinds swapped, the Cause field not
  replaced.
- krom's CPUTest/CP1 through n64-python's board and in register lockstep with MAME 0.285
  ([validation.md](validation.md), "Rung 3 results").

## Timing (UM Table 7-14, p.233): rung 5

Pipeline cycles: ADD/SUB 3 (S and D), MUL 5 (S) / 8 (D), DIV and SQRT 29 (S) / 58 (D),
ABS/MOV/NEG 1, ROUND/TRUNC/CEIL/FLOOR 5, CVT.S.D 2, CVT.S from W/L 5, CVT.D.S 1, CVT.D from
W/L 5, CVT.W/L 5, C.cond 1. "If the result ... is needed by the subsequent instruction,
one additional pipeline clock is required"; trivial cases (an input whose result is
obvious) "take two pipeline clocks" (footnote 2). nemu64-test's COP1 timing test says the
same in its comment ("If a trivial special case is detected ... 2 cycles"), and "it is
unclear how slow exception throwing operations are" (U11). Rung 3 charges every FPU
instruction one PCycle, as every other instruction (decided in advance): krom's
CP1TIMINGNTSC is classified with rung 5, as CPUTIMINGNTSC was.

## The multiplication bug

Early steppings give wrong results for some FP multiplies with special operands
(start-here.md item 4). It is a property of a revision (PRId 0x0B10 boards), so it would be
a machine-row switch, off by default, with no judge we can run (U9). Not modelled
(decision 4).
