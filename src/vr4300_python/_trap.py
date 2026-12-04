# SPDX-License-Identifier: MIT
"""Trap handlers: SYSCALL, BREAK and the conditional traps (rung 1).

UM chapter 16 (tier 2, DOC). Each raises its exception through ``_exception`` (UM Table
6-2, p.172: Sys 8, Bp 9, Tr 13); ``step()`` takes it after the handler, and exception
entry is rung 2's (until then the step stops there with ``NotImplementedError``). The
code fields of SYSCALL and BREAK are not read by the CPU (BREAK p.401: "The code field
is available for transferring parameters to the exception handler").

Every handler keeps to docs/handler-subset.md (checked by tests/test_handler_subset.py).
"""

from ._bits import s64, sext16

#: Cause.ExcCode values (UM Table 6-2, p.172; DOC).
EXC_SYS, EXC_BP, EXC_TR = 8, 9, 13


class Trap:
    """Handlers of the ``trap`` family (scripts/gen_decode.py ``FAMILY_OF``)."""

    def _op_syscall(self, op):
        """SYSCALL (UM p.525): the System Call exception."""
        self._exception(EXC_SYS)

    def _op_break(self, op):
        """BREAK (UM p.401): the Breakpoint exception."""
        self._exception(EXC_BP)

    # -- register traps: rs against rt, 64 bits ------------------------------------------

    def _op_tge(self, op):
        """TGE rs, rt (UM p.528): trap when rs >= rt, signed."""
        gpr = self.gpr
        if s64(gpr[(op >> 21) & 31]) >= s64(gpr[(op >> 16) & 31]):
            self._exception(EXC_TR)

    def _op_tgeu(self, op):
        """TGEU rs, rt (UM p.531): trap when rs >= rt, unsigned."""
        gpr = self.gpr
        if gpr[(op >> 21) & 31] >= gpr[(op >> 16) & 31]:
            self._exception(EXC_TR)

    def _op_tlt(self, op):
        """TLT rs, rt (UM p.536): trap when rs < rt, signed."""
        gpr = self.gpr
        if s64(gpr[(op >> 21) & 31]) < s64(gpr[(op >> 16) & 31]):
            self._exception(EXC_TR)

    def _op_tltu(self, op):
        """TLTU rs, rt (UM p.539): trap when rs < rt, unsigned."""
        gpr = self.gpr
        if gpr[(op >> 21) & 31] < gpr[(op >> 16) & 31]:
            self._exception(EXC_TR)

    def _op_teq(self, op):
        """TEQ rs, rt (UM p.526): trap when rs == rt."""
        gpr = self.gpr
        if gpr[(op >> 21) & 31] == gpr[(op >> 16) & 31]:
            self._exception(EXC_TR)

    def _op_tne(self, op):
        """TNE rs, rt (UM p.540): trap when rs != rt."""
        gpr = self.gpr
        if gpr[(op >> 21) & 31] != gpr[(op >> 16) & 31]:
            self._exception(EXC_TR)

    # -- immediate traps: rs against the sign-extended immediate -------------------------

    def _op_tgei(self, op):
        """TGEI rs, immediate (UM p.529): signed."""
        if s64(self.gpr[(op >> 21) & 31]) >= s64(sext16(op)):
            self._exception(EXC_TR)

    def _op_tgeiu(self, op):
        """TGEIU rs, immediate (UM p.530): the immediate sign-extended, compared unsigned."""
        if self.gpr[(op >> 21) & 31] >= sext16(op):
            self._exception(EXC_TR)

    def _op_tlti(self, op):
        """TLTI rs, immediate (UM p.537): signed."""
        if s64(self.gpr[(op >> 21) & 31]) < s64(sext16(op)):
            self._exception(EXC_TR)

    def _op_tltiu(self, op):
        """TLTIU rs, immediate (UM p.538): the immediate sign-extended, compared unsigned."""
        if self.gpr[(op >> 21) & 31] < sext16(op):
            self._exception(EXC_TR)

    def _op_teqi(self, op):
        """TEQI rs, immediate (UM p.527)."""
        if self.gpr[(op >> 21) & 31] == sext16(op):
            self._exception(EXC_TR)

    def _op_tnei(self, op):
        """TNEI rs, immediate (UM p.541)."""
        if self.gpr[(op >> 21) & 31] != sext16(op):
            self._exception(EXC_TR)
