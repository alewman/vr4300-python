# SPDX-License-Identifier: MIT
"""Arithmetic handlers: add, subtract, set-on-less-than, LUI (rung 1).

UM chapter 16, one page per instruction (tier 2, DOC). Registers hold unsigned 64-bit
integers; a 32-bit result is sign-extended to 64 bits before it is stored (UM 3.1). The
trapping forms (ADD, ADDI, SUB, DADD, DADDI, DSUB) raise Integer Overflow (ExcCode 12) and
leave the destination unchanged (each page: "The contents of destination register rd is
not modified when an integer overflow exception occurs").

The 32-bit forms take their operands from bits 31-0 of the registers. The manual says "in
64-bit mode, the operands must be sign-extended, 32-bit values" and leaves other inputs
undefined; using bits 31-0 is HYPOTHESIS for inputs that are not sign-extended (the
overflow rule "carries out of bits 30 and 31 differ" looks at bits 31-0 only). Judge:
nemu64-test ``arithmetic`` (built at era3-12).

Every handler keeps to docs/handler-subset.md (checked by tests/test_handler_subset.py).
"""

from ._bits import M64, s32, s64, sext16, sext32

#: Cause.ExcCode of Integer Overflow (UM Table 6-2, p.172; DOC).
EXC_OV = 12
#: The signed ranges a result must stay inside.
MIN32, MAX32 = -0x80000000, 0x7FFFFFFF
MIN64, MAX64 = -0x8000000000000000, 0x7FFFFFFFFFFFFFFF


class Arith:
    """Handlers of the ``arith`` family (scripts/gen_decode.py ``FAMILY_OF``)."""

    # -- 32-bit add and subtract ---------------------------------------------------------

    def _op_add(self, op):
        """ADD rd, rs, rt (UM p.371): 32-bit sum, Integer Overflow on signed overflow."""
        gpr = self.gpr
        total = s32(gpr[(op >> 21) & 31]) + s32(gpr[(op >> 16) & 31])
        if total < MIN32 or total > MAX32:
            self._exception(EXC_OV)
        else:
            gpr[(op >> 11) & 31] = sext32(total)

    def _op_addu(self, op):
        """ADDU rd, rs, rt (UM p.374): 32-bit sum, no overflow trap."""
        gpr = self.gpr
        gpr[(op >> 11) & 31] = sext32(gpr[(op >> 21) & 31] + gpr[(op >> 16) & 31])

    def _op_addi(self, op):
        """ADDI rt, rs, immediate (UM p.372): the sign-extended immediate added, with
        Integer Overflow."""
        gpr = self.gpr
        total = s32(gpr[(op >> 21) & 31]) + s64(sext16(op))
        if total < MIN32 or total > MAX32:
            self._exception(EXC_OV)
        else:
            gpr[(op >> 16) & 31] = sext32(total)

    def _op_addiu(self, op):
        """ADDIU rt, rs, immediate (UM p.373): as ADDI without the overflow trap."""
        gpr = self.gpr
        gpr[(op >> 16) & 31] = sext32(gpr[(op >> 21) & 31] + sext16(op))

    def _op_sub(self, op):
        """SUB rd, rs, rt (UM p.513): 32-bit difference, Integer Overflow on signed
        overflow."""
        gpr = self.gpr
        total = s32(gpr[(op >> 21) & 31]) - s32(gpr[(op >> 16) & 31])
        if total < MIN32 or total > MAX32:
            self._exception(EXC_OV)
        else:
            gpr[(op >> 11) & 31] = sext32(total)

    def _op_subu(self, op):
        """SUBU rd, rs, rt (UM p.514): 32-bit difference, no overflow trap."""
        gpr = self.gpr
        gpr[(op >> 11) & 31] = sext32(gpr[(op >> 21) & 31] - gpr[(op >> 16) & 31])

    # -- 64-bit add and subtract ---------------------------------------------------------

    def _op_dadd(self, op):
        """DADD rd, rs, rt (UM p.409): 64-bit sum, Integer Overflow when the carries out of
        bits 62 and 63 differ."""
        gpr = self.gpr
        total = s64(gpr[(op >> 21) & 31]) + s64(gpr[(op >> 16) & 31])
        if total < MIN64 or total > MAX64:
            self._exception(EXC_OV)
        else:
            gpr[(op >> 11) & 31] = total & M64

    def _op_daddu(self, op):
        """DADDU rd, rs, rt (UM p.412): 64-bit sum, no overflow trap."""
        gpr = self.gpr
        gpr[(op >> 11) & 31] = (gpr[(op >> 21) & 31] + gpr[(op >> 16) & 31]) & M64

    def _op_daddi(self, op):
        """DADDI rt, rs, immediate (UM p.410): 64-bit sum with the sign-extended immediate,
        Integer Overflow."""
        gpr = self.gpr
        total = s64(gpr[(op >> 21) & 31]) + s64(sext16(op))
        if total < MIN64 or total > MAX64:
            self._exception(EXC_OV)
        else:
            gpr[(op >> 16) & 31] = total & M64

    def _op_daddiu(self, op):
        """DADDIU rt, rs, immediate (UM p.411): as DADDI without the overflow trap."""
        gpr = self.gpr
        gpr[(op >> 16) & 31] = (gpr[(op >> 21) & 31] + sext16(op)) & M64

    def _op_dsub(self, op):
        """DSUB rd, rs, rt (UM p.432): 64-bit difference, Integer Overflow."""
        gpr = self.gpr
        total = s64(gpr[(op >> 21) & 31]) - s64(gpr[(op >> 16) & 31])
        if total < MIN64 or total > MAX64:
            self._exception(EXC_OV)
        else:
            gpr[(op >> 11) & 31] = total & M64

    def _op_dsubu(self, op):
        """DSUBU rd, rs, rt (UM p.433): 64-bit difference, no overflow trap."""
        gpr = self.gpr
        gpr[(op >> 11) & 31] = (gpr[(op >> 21) & 31] - gpr[(op >> 16) & 31]) & M64

    # -- set on less than, LUI -----------------------------------------------------------

    def _op_slt(self, op):
        """SLT rd, rs, rt (UM p.505): 1 when rs < rt as signed 64-bit integers."""
        gpr = self.gpr
        gpr[(op >> 11) & 31] = int(s64(gpr[(op >> 21) & 31]) < s64(gpr[(op >> 16) & 31]))

    def _op_sltu(self, op):
        """SLTU rd, rs, rt (UM p.508): 1 when rs < rt as unsigned 64-bit integers."""
        gpr = self.gpr
        gpr[(op >> 11) & 31] = int(gpr[(op >> 21) & 31] < gpr[(op >> 16) & 31])

    def _op_slti(self, op):
        """SLTI rt, rs, immediate (UM p.506): 1 when rs < the sign-extended immediate,
        signed."""
        gpr = self.gpr
        gpr[(op >> 16) & 31] = int(s64(gpr[(op >> 21) & 31]) < s64(sext16(op)))

    def _op_sltiu(self, op):
        """SLTIU rt, rs, immediate (UM p.507): the immediate is sign-extended, then both
        are compared as unsigned 64-bit integers."""
        gpr = self.gpr
        gpr[(op >> 16) & 31] = int(gpr[(op >> 21) & 31] < sext16(op))

    def _op_lui(self, op):
        """LUI rt, immediate (UM p.457): the immediate in bits 31-16, sign-extended."""
        self.gpr[(op >> 16) & 31] = sext32((op & 0xFFFF) << 16)
