# SPDX-License-Identifier: MIT
"""Logical handlers: AND, OR, XOR, NOR and their immediate forms (rung 1).

UM chapter 16 (tier 2, DOC). The register forms work on all 64 bits; the immediate forms
zero-extend their 16-bit immediate (ANDI p.376: "zero-extended").

Every handler keeps to docs/handler-subset.md (checked by tests/test_handler_subset.py).
"""

from ._bits import M64


class Logic:
    """Handlers of the ``logic`` family (scripts/gen_decode.py ``FAMILY_OF``)."""

    def _op_and(self, op):
        """AND rd, rs, rt (UM p.375)."""
        gpr = self.gpr
        gpr[(op >> 11) & 31] = gpr[(op >> 21) & 31] & gpr[(op >> 16) & 31]

    def _op_or(self, op):
        """OR rd, rs, rt (UM p.484)."""
        gpr = self.gpr
        gpr[(op >> 11) & 31] = gpr[(op >> 21) & 31] | gpr[(op >> 16) & 31]

    def _op_xor(self, op):
        """XOR rd, rs, rt (UM p.542)."""
        gpr = self.gpr
        gpr[(op >> 11) & 31] = gpr[(op >> 21) & 31] ^ gpr[(op >> 16) & 31]

    def _op_nor(self, op):
        """NOR rd, rs, rt (UM p.483)."""
        gpr = self.gpr
        gpr[(op >> 11) & 31] = ~(gpr[(op >> 21) & 31] | gpr[(op >> 16) & 31]) & M64

    def _op_andi(self, op):
        """ANDI rt, rs, immediate (UM p.376): the immediate zero-extended."""
        gpr = self.gpr
        gpr[(op >> 16) & 31] = gpr[(op >> 21) & 31] & (op & 0xFFFF)

    def _op_ori(self, op):
        """ORI rt, rs, immediate (UM p.485): the immediate zero-extended."""
        gpr = self.gpr
        gpr[(op >> 16) & 31] = gpr[(op >> 21) & 31] | (op & 0xFFFF)

    def _op_xori(self, op):
        """XORI rt, rs, immediate (UM p.543): the immediate zero-extended."""
        gpr = self.gpr
        gpr[(op >> 16) & 31] = gpr[(op >> 21) & 31] ^ (op & 0xFFFF)
