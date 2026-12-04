# SPDX-License-Identifier: MIT
"""Shift handlers: the 32-bit shifts and the 64-bit D-forms (rung 1).

UM chapter 16 (tier 2, DOC), with one N64 deviation (decision 4, docs/decisions.md):

**SRA and SRAV** take their bits from the whole 64-bit register. The manual (SRA p.509)
says the shift fills with copies of bit 31: ``temp <- (GPR[rt]31)^s || GPR[rt]31..s``.
n64brew (VR4300 > 32-bit Shift Right Arithmetic Bug; tier 3, OBSERVED by the wiki's
authors on retail units) reports that hardware shifts the 64-bit value and then
sign-extends the new bit 31: ``rd = (int64)(int32)((int64)rt >> sa)``. 0x0123456789ABCDEF
>> 16 gives 0x00000000456789AB, not the manual's 0xFFFFFFFFFFFF89AB. The hardware wins
(C5); the line below that does it says so. nemu64-test ``shifts.rs`` expects the same
(tier 3, the author's runs on hardware; not yet run here).

SLL, SRL and SRLV follow the manual: they work on bits 31-0 and sign-extend the result.

Every handler keeps to docs/handler-subset.md (checked by tests/test_handler_subset.py).
"""

from ._bits import M32, M64, s64, sext32


class Shift:
    """Handlers of the ``shift`` family (scripts/gen_decode.py ``FAMILY_OF``)."""

    # -- 32-bit shifts -------------------------------------------------------------------

    def _op_sll(self, op):
        """SLL rd, rt, sa (UM p.503): bits 31-0 shifted left, sign-extended."""
        gpr = self.gpr
        gpr[(op >> 11) & 31] = sext32(gpr[(op >> 16) & 31] << ((op >> 6) & 31))

    def _op_srl(self, op):
        """SRL rd, rt, sa (UM p.511): bits 31-0 shifted right with zeros, sign-extended."""
        gpr = self.gpr
        gpr[(op >> 11) & 31] = sext32((gpr[(op >> 16) & 31] & M32) >> ((op >> 6) & 31))

    def _op_sra(self, op):
        """SRA rd, rt, sa (UM p.509), as the N64's VR4300 does it (module docstring)."""
        gpr = self.gpr
        # OBSERVED (n64brew): bits sa+31..sa of the 64-bit register, not bit 31 copied
        # (the manual's p.509 text); then sign-extended from the new bit 31.
        gpr[(op >> 11) & 31] = sext32(gpr[(op >> 16) & 31] >> ((op >> 6) & 31))

    def _op_sllv(self, op):
        """SLLV rd, rt, rs (UM p.504): as SLL by bits 4-0 of rs."""
        gpr = self.gpr
        gpr[(op >> 11) & 31] = sext32(gpr[(op >> 16) & 31] << (gpr[(op >> 21) & 31] & 31))

    def _op_srlv(self, op):
        """SRLV rd, rt, rs (UM p.512): as SRL by bits 4-0 of rs."""
        gpr = self.gpr
        gpr[(op >> 11) & 31] = sext32((gpr[(op >> 16) & 31] & M32) >> (gpr[(op >> 21) & 31] & 31))

    def _op_srav(self, op):
        """SRAV rd, rt, rs (UM p.510), as the N64's VR4300 does it (as SRA, by bits 4-0 of
        rs)."""
        gpr = self.gpr
        # OBSERVED (n64brew): the 64-bit register shifted, as SRA above; the manual says
        # bit 31 is copied in (p.510).
        gpr[(op >> 11) & 31] = sext32(gpr[(op >> 16) & 31] >> (gpr[(op >> 21) & 31] & 31))

    # -- 64-bit shifts -------------------------------------------------------------------

    def _op_dsll(self, op):
        """DSLL rd, rt, sa (UM p.423)."""
        gpr = self.gpr
        gpr[(op >> 11) & 31] = (gpr[(op >> 16) & 31] << ((op >> 6) & 31)) & M64

    def _op_dsrl(self, op):
        """DSRL rd, rt, sa (UM p.429)."""
        gpr = self.gpr
        gpr[(op >> 11) & 31] = gpr[(op >> 16) & 31] >> ((op >> 6) & 31)

    def _op_dsra(self, op):
        """DSRA rd, rt, sa (UM p.426): the sign bit 63 shifted in."""
        gpr = self.gpr
        gpr[(op >> 11) & 31] = (s64(gpr[(op >> 16) & 31]) >> ((op >> 6) & 31)) & M64

    def _op_dsll32(self, op):
        """DSLL32 rd, rt, sa (UM p.425): shift by sa + 32."""
        gpr = self.gpr
        gpr[(op >> 11) & 31] = (gpr[(op >> 16) & 31] << (((op >> 6) & 31) + 32)) & M64

    def _op_dsrl32(self, op):
        """DSRL32 rd, rt, sa (UM p.431): shift by sa + 32."""
        gpr = self.gpr
        gpr[(op >> 11) & 31] = gpr[(op >> 16) & 31] >> (((op >> 6) & 31) + 32)

    def _op_dsra32(self, op):
        """DSRA32 rd, rt, sa (UM p.428): shift by sa + 32, the sign bit 63 shifted in."""
        gpr = self.gpr
        gpr[(op >> 11) & 31] = (s64(gpr[(op >> 16) & 31]) >> (((op >> 6) & 31) + 32)) & M64

    def _op_dsllv(self, op):
        """DSLLV rd, rt, rs (UM p.424): by bits 5-0 of rs."""
        gpr = self.gpr
        gpr[(op >> 11) & 31] = (gpr[(op >> 16) & 31] << (gpr[(op >> 21) & 31] & 63)) & M64

    def _op_dsrlv(self, op):
        """DSRLV rd, rt, rs (UM p.430): by bits 5-0 of rs."""
        gpr = self.gpr
        gpr[(op >> 11) & 31] = gpr[(op >> 16) & 31] >> (gpr[(op >> 21) & 31] & 63)

    def _op_dsrav(self, op):
        """DSRAV rd, rt, rs (UM p.427): by bits 5-0 of rs, the sign bit 63 shifted in."""
        gpr = self.gpr
        gpr[(op >> 11) & 31] = (s64(gpr[(op >> 16) & 31]) >> (gpr[(op >> 21) & 31] & 63)) & M64
