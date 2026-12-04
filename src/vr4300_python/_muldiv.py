# SPDX-License-Identifier: MIT
"""Multiply and divide handlers, and the HI/LO moves (rung 1).

UM chapter 16 (tier 2, DOC) for the defined cases. Three things the manual leaves open are
taken from tier-3 sources and are provisional (docs/decisions.md, decision 4; C5):

- **MULT and DIV read their operands as the N64's part does**, not as sign-extended 32-bit
  values. The manual (MULT p.479, DIV p.415): "In 64-bit mode, the operands must be valid
  32-bit, sign-extended values"; other inputs are undefined. n64brew (VR4300 > Sign
  extension bugs; OBSERVED by the wiki's authors on PRId 2.2 units, tier 3): "mult acts as
  a 64-bit by 35-bit signed multiplication, meaning the second operand is sign-extended
  on bit 34"; "div usually acts as a 32-bit by 35-bit signed division (the dividend is
  sign-extended on bit 31 while the divisor is sign-extended on bit 34)". nemu64-test
  ``mul.rs`` (MIT, pin 9a8b9f7; tier 3, the author's hardware runs, not run here) expects
  the same products (tests/test_muldiv.py carries its vectors). n64brew says the quotient
  "is not correct" when bits 63 and 31 of the divisor differ and that how it arises is
  unclear: this core computes the 35-bit division there too (HYPOTHESIS, no judge).
  MULTU and DIVU are not named by n64brew: they read bits 31-0, unsigned (HYPOTHESIS for
  inputs that are not sign-extended; nemu64-test ``mul.rs`` agrees for MULTU).
- **Division by zero** (U1, U3). The manual: "If the divisor is zero, the result is
  undefined" (DIV p.415). This core gives what nemu64-test ``div.rs`` expects (tier 3, not
  yet run here): DIV and DDIV: LO = -1 for a dividend >= 0, +1 for a negative one;
  DIVU and DDIVU: LO = -1; HI = the dividend in all four. krom's CPUDIV, CPUDIVU, CPUDDIV
  and CPUDDIVU programs check the same values and their PNGs (beside each program in
  PeterLemon/N64, recorded in docs/validation.md as captures from hardware; tier 3) show
  PASS for every divide-by-zero case, and for -2^31 / -1 (LO 0x80000000, HI 0) and
  -2^63 / -1. HYPOTHESIS until nemu64-test runs here (era3-12): neither source's run was
  seen by us. MAME 0.285 leaves HI and LO unchanged instead (OBSERVED, a detector's
  difference: validation/compare_regs.py classifies it).
- **Timing**: none here. MULT/DIV take 5/37 (DMULT/DDIV 8/69) PCycles (UM Table 3-12, p.76);
  their stalls are rung 5's rules (docs/handler-subset.md, "Timing"). The result is
  written to HI and LO at once.

Every handler keeps to docs/handler-subset.md (checked by tests/test_handler_subset.py).
"""

from ._bits import M32, M64, s64, sdivmod64, sext32, sext35, udivmod64


class MulDiv:
    """Handlers of the ``muldiv`` family (scripts/gen_decode.py ``FAMILY_OF``)."""

    # -- HI and LO -----------------------------------------------------------------------

    def _op_mfhi(self, op):
        """MFHI rd (UM p.472)."""
        self.gpr[(op >> 11) & 31] = self.hi

    def _op_mflo(self, op):
        """MFLO rd (UM p.473)."""
        self.gpr[(op >> 11) & 31] = self.lo

    def _op_mthi(self, op):
        """MTHI rs (UM p.477)."""
        self.hi = self.gpr[(op >> 21) & 31]

    def _op_mtlo(self, op):
        """MTLO rs (UM p.478)."""
        self.lo = self.gpr[(op >> 21) & 31]

    # -- 32-bit multiply and divide ------------------------------------------------------

    def _op_mult(self, op):
        """MULT rs, rt (UM p.479), as the N64's VR4300 does it (module docstring): the
        whole of rs times rt sign-extended from bit 34, 64 bits kept; LO gets bits 31-0,
        HI bits 63-32, each sign-extended."""
        gpr = self.gpr
        # OBSERVED (n64brew), not the manual's "must be sign-extended" (p.479).
        product = (s64(gpr[(op >> 21) & 31]) * s64(sext35(gpr[(op >> 16) & 31]))) & M64
        self.lo = sext32(product)
        self.hi = sext32(product >> 32)

    def _op_multu(self, op):
        """MULTU rs, rt (UM p.481): bits 31-0 of each, unsigned."""
        gpr = self.gpr
        product = (gpr[(op >> 21) & 31] & M32) * (gpr[(op >> 16) & 31] & M32)
        self.lo = sext32(product)
        self.hi = sext32(product >> 32)

    def _op_div(self, op):
        """DIV rs, rt (UM p.415), as the N64's VR4300 does it (module docstring): the
        dividend sign-extended from bit 31, the divisor from bit 34; LO the quotient, HI
        the remainder, each sign-extended from bit 31."""
        gpr = self.gpr
        dividend = sext32(gpr[(op >> 21) & 31])
        # OBSERVED (n64brew): the divisor's bits 34-0, not 31-0 (the manual: p.415).
        divisor = sext35(gpr[(op >> 16) & 31])
        if divisor == 0:
            # HYPOTHESIS (U1): nemu64-test div.rs's expectation; the manual: undefined.
            self.lo = 1 if dividend >> 63 else M64
            self.hi = dividend
        else:
            quotient, remainder = sdivmod64(dividend, divisor)
            self.lo = sext32(quotient)
            self.hi = sext32(remainder)

    def _op_divu(self, op):
        """DIVU rs, rt (UM p.417): bits 31-0 of each, unsigned; LO the quotient, HI the
        remainder, each sign-extended from bit 31."""
        gpr = self.gpr
        dividend = gpr[(op >> 21) & 31] & M32
        divisor = gpr[(op >> 16) & 31] & M32
        if divisor == 0:
            # HYPOTHESIS (U1): nemu64-test div.rs's expectation; the manual: undefined.
            self.lo = M64
            self.hi = sext32(dividend)
        else:
            quotient, remainder = udivmod64(dividend, divisor)
            self.lo = sext32(quotient)
            self.hi = sext32(remainder)

    # -- 64-bit multiply and divide ------------------------------------------------------

    def _op_dmult(self, op):
        """DMULT rs, rt (UM p.421): the signed 128-bit product; LO bits 63-0, HI 127-64."""
        gpr = self.gpr
        product = s64(gpr[(op >> 21) & 31]) * s64(gpr[(op >> 16) & 31])
        self.lo = product & M64
        self.hi = (product >> 64) & M64

    def _op_dmultu(self, op):
        """DMULTU rs, rt (UM p.422): the unsigned 128-bit product."""
        gpr = self.gpr
        product = gpr[(op >> 21) & 31] * gpr[(op >> 16) & 31]
        self.lo = product & M64
        self.hi = product >> 64

    def _op_ddiv(self, op):
        """DDIV rs, rt (UM p.413): signed 64-bit; LO the quotient, HI the remainder."""
        gpr = self.gpr
        dividend = gpr[(op >> 21) & 31]
        divisor = gpr[(op >> 16) & 31]
        if divisor == 0:
            # HYPOTHESIS (U3): nemu64-test div.rs's expectation; the manual: undefined.
            self.lo = 1 if dividend >> 63 else M64
            self.hi = dividend
        else:
            self.lo, self.hi = sdivmod64(dividend, divisor)

    def _op_ddivu(self, op):
        """DDIVU rs, rt (UM p.414): unsigned 64-bit; LO the quotient, HI the remainder."""
        gpr = self.gpr
        dividend = gpr[(op >> 21) & 31]
        divisor = gpr[(op >> 16) & 31]
        if divisor == 0:
            # HYPOTHESIS (U3): nemu64-test div.rs's expectation; the manual: undefined.
            self.lo = M64
            self.hi = dividend
        else:
            self.lo, self.hi = udivmod64(dividend, divisor)
