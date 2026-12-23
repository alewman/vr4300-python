# SPDX-License-Identifier: MIT
"""FPU (CP1) handlers (rung 3): the moves, loads and stores, CFC1/CTC1, the branches, and
every computational, conversion and compare instruction of UM chapter 17, over the
integer soft-float of ``_softfloat.py``.

**Registers** (UM 7.2.1-7.2.2, Figure 7-1; DOC). ``fpr`` holds 32 registers of 64 bits.
With Status.FR = 1 each number names one of them. With FR = 0 the R4000 pairing holds
for the CPU's view (the loads, stores and moves): a 32-bit access to an even number is
the low half of that register, to an odd number the **high half of the even register
below it**, and a 64-bit access ignores bit 0 of the number (UM 7.2.1: "FGR0 low-order,
FGR1 high-order"; LDC1 p.590 "ft and ft+1"). TEST ROM: krom's COP1FullMode picture (LWC1
f1 in half mode lands in f0's upper word, LDC1 f5 in f4) and nemu64-test
``full_vs_half_mode`` (MIT, pin 9a8b9f7). The computational instructions with FR = 0
ignore bit 0 of **fs only** (ft and fd are used as numbered): the manual calls an odd
number undefined there (UM 7.5.3: "an odd-numbered register cannot be specified");
nemu64-test ``UpperBitsOf32BitOperationHalf``, ``ComparisonInHalfModeWithOddRegisters``
and n64brew COP1 > Full Mode vs Half Mode (OBSERVED) say fs. Provisional (decision 21).

**32-bit results.** An S or W result written to fd clears its upper 32 bits; LWC1 and
MTC1 keep them; MOV.S copies all 64 (TEST ROM: nemu64-test
``UpperBitsOf32BitOperationFull``). Provisional (decision 22).

**FCR31.** Every computational and conversion instruction but MOV, and every compare,
replaces the Cause field; the Flag bits accumulate unless the exception is taken; the
exception is taken when a Cause bit meets its Enable bit, or on E (``_softfloat.settle``,
``traps``). When it is taken the destination is not written (UM 8.2.2-8.2.7: "the
Destination register is not modified"). CTC1 to FCR31 writes the bits that exist and
takes the exception at once if the new Cause bits ask for it (UM 7.2.4: "When both Cause
and Enable bits are set by the CTC1 instruction, an exception also occurs"; nemu64-test
``FireExceptionViaCTC1``: EPC is the CTC1).

**The Coprocessor Unusable exception** when Status.CU1 = 0 is ``cpu.gate``'s (rung 2).

Every handler keeps to docs/handler-subset.md (checked by tests/test_handler_subset.py).
"""

from ._bits import M32, M64, sext16, sext32
from ._softfloat import (
    FCR31_C,
    FCR31_MASK,
    FMT_D,
    FMT_S,
    RMI,
    RN,
    RP,
    RZ,
    absolute,
    add,
    compare,
    convert_float,
    convert_from_int,
    convert_to_int,
    div,
    mul,
    negate,
    settle,
    sqrt,
    sub,
    traps,
)

#: Cause.ExcCode of the Floating-Point exception (UM Table 6-2, p.172; DOC).
EXC_FPE = 15
#: FCR31 Cause bit E, Unimplemented Operation (UM Figure 7-3, p.212; DOC).
FCR31_CAUSE_E = 1 << 17
#: FCR31 Cause bits 17-12 (E V Z O U I).
FCR31_CAUSE = 0x3F << 12
#: The upper word of a 64-bit register.
HIGH = 0xFFFFFFFF00000000


def address(base, op):
    """The base register's value plus the sign-extended offset (LWC1 p.592)."""
    return (base + sext16(op)) & M64


def branch_target(next_pc, op):
    """BC1F/BC1T's target: the delay slot's address plus the offset x 4 (UM p.561), the
    slot being the instruction that follows in execution order (_branch.py, decision 63)."""
    return (next_pc + (sext16(op) << 2)) & M64


class Fpu:
    """Handlers of the ``fpu`` family (scripts/gen_decode.py ``FAMILY_OF``)."""

    # -- shared methods (linted as handlers are) -----------------------------------------

    def _fs(self, op):
        """The fs field as a register number: bit 0 ignored with FR = 0 (decision 21)."""
        fs = (op >> 11) & 31
        if self._fr():
            return fs
        return fs & 30

    def _fgr_read32(self, n):
        """A 32-bit CPU-side read of FGR ``n`` (LWC1's and MFC1's view, FR pairing)."""
        if self._fr():
            return self.fpr[n] & M32
        if n & 1:
            return self.fpr[n & 30] >> 32
        return self.fpr[n] & M32

    def _fgr_write32(self, n, value):
        """A 32-bit CPU-side write of FGR ``n``: the other half of the register is kept."""
        fpr = self.fpr
        if self._fr():
            fpr[n] = (fpr[n] & HIGH) | (value & M32)
        elif n & 1:
            fpr[n & 30] = (fpr[n & 30] & M32) | ((value & M32) << 32)
        else:
            fpr[n] = (fpr[n] & HIGH) | (value & M32)

    def _fgr64(self, n):
        """The register a 64-bit access to number ``n`` names (bit 0 ignored with FR = 0)."""
        if self._fr():
            return n
        return n & 30

    def _fpu_store(self, fd, value, cause):
        """End an operation: FCR31 settled (``settle``), then the Floating-Point exception
        or the result written to fd."""
        fcr31 = settle(self.fcr31, cause)
        self.fcr31 = fcr31
        if traps(fcr31):
            self._exception(EXC_FPE)
        else:
            self.fpr[fd] = value

    # -- unimplemented cells ---------------------------------------------------------

    def _fpu_unimplemented(self, op):
        """A COP1 cell that raises the Unimplemented Operation exception.

        Figure 17-3's gamma cells "cause unimplemented operation exceptions in all current
        implementations" (UM p.614; DOC), and a (format, function) pair the instruction's
        page does not list (ADD.W, CVT.S.S: docs/decode.md, C7; UM 8.2.7: "a format whose
        operation is invalid is used (e.g., CVT.S.S)"). The Cause field becomes E alone,
        the exception cannot be masked (UM 8.2.7, p.243; DOC).
        """
        self.fcr31 = (self.fcr31 & ~FCR31_CAUSE) | FCR31_CAUSE_E
        self._exception(EXC_FPE)

    # -- loads, stores, moves (UM 7.5.1; no FCR31 change, no FP exception) -----------

    def _op_lwc1(self, op):
        """LWC1 ft, offset(base) (UM p.592): a word into FGR ft (FR pairing)."""
        self._fgr_write32((op >> 16) & 31, self._read32(address(self.gpr[(op >> 21) & 31], op)))

    def _op_swc1(self, op):
        """SWC1 ft, offset(base) (UM p.607): FGR ft's word to memory."""
        self._write32(address(self.gpr[(op >> 21) & 31], op), self._fgr_read32((op >> 16) & 31))

    def _op_ldc1(self, op):
        """LDC1 ft, offset(base) (UM p.590): a doubleword into FPR ft."""
        value = self._read64(address(self.gpr[(op >> 21) & 31], op))
        self.fpr[self._fgr64((op >> 16) & 31)] = value

    def _op_sdc1(self, op):
        """SDC1 ft, offset(base) (UM p.603): FPR ft to memory."""
        self._write64(
            address(self.gpr[(op >> 21) & 31], op), self.fpr[self._fgr64((op >> 16) & 31)]
        )

    def _op_mfc1(self, op):
        """MFC1 rt, fs (UM p.594): FGR fs's word, sign-extended."""
        self.gpr[(op >> 16) & 31] = sext32(self._fgr_read32((op >> 11) & 31))

    def _op_mtc1(self, op):
        """MTC1 rt, fs (UM p.596): rt's low word into FGR fs."""
        self._fgr_write32((op >> 11) & 31, self.gpr[(op >> 16) & 31])

    def _op_dmfc1(self, op):
        """DMFC1 rt, fs (UM p.582): all 64 bits of FPR fs."""
        self.gpr[(op >> 16) & 31] = self.fpr[self._fgr64((op >> 11) & 31)]

    def _op_dmtc1(self, op):
        """DMTC1 rt, fs (UM p.584): all 64 bits of rt into FPR fs."""
        self.fpr[self._fgr64((op >> 11) & 31)] = self.gpr[(op >> 16) & 31]

    def _op_cfc1(self, op):
        """CFC1 rt, fs (UM p.571): FCR0 or FCR31, sign-extended. FCR1-FCR30 are reserved
        (UM Table 7-1); they read 0 here (HYPOTHESIS: nemu64-test notes FCR1 "returns
        random garbage" and tests none of them)."""
        fs = (op >> 11) & 31
        value = 0
        if fs == 0:
            value = self.fcr0
        elif fs == 31:
            value = self.fcr31
        self.gpr[(op >> 16) & 31] = sext32(value)

    def _op_ctc1(self, op):
        """CTC1 rt, fs (UM p.572): FCR31 takes rt's bits that exist (``FCR31_MASK``); a
        write to FCR0 or a reserved number is ignored (TEST ROM: nemu64-test
        ``CFC1CTC1_0``). The new Cause bits raise the exception at once (module text)."""
        if (op >> 11) & 31 == 31:
            fcr31 = self.gpr[(op >> 16) & 31] & FCR31_MASK
            self.fcr31 = fcr31
            if traps(fcr31):
                self._exception(EXC_FPE)

    # -- branches (UM p.561-564) ---------------------------------------------------------

    def _op_bc1f(self, op):
        """BC1F offset (UM p.561): branch when FCR31.C is 0."""
        if not self.fcr31 & FCR31_C:
            self.delay_target = branch_target(self.next_pc, op)
        else:  # not taken: the next instruction is still the delay slot (BD, EPC)
            self.delay_target = (self.next_pc + 4) & M64

    def _op_bc1t(self, op):
        """BC1T offset (UM p.563): branch when FCR31.C is 1."""
        if self.fcr31 & FCR31_C:
            self.delay_target = branch_target(self.next_pc, op)
        else:  # not taken: the next instruction is still the delay slot (BD, EPC)
            self.delay_target = (self.next_pc + 4) & M64

    def _op_bc1fl(self, op):
        """BC1FL offset (UM p.562): as BC1F; the delay slot is nullified when not taken."""
        if not self.fcr31 & FCR31_C:
            self.delay_target = branch_target(self.next_pc, op)
        else:
            self.nullify = 1

    def _op_bc1tl(self, op):
        """BC1TL offset (UM p.564): as BC1T; the delay slot is nullified when not taken."""
        if self.fcr31 & FCR31_C:
            self.delay_target = branch_target(self.next_pc, op)
        else:
            self.nullify = 1

    # -- arithmetic (UM 7.5.3) -----------------------------------------------------------

    def _op_add_s(self, op):
        """ADD.S fd, fs, ft (UM p.560)."""
        fpr = self.fpr
        value, cause = add(fpr[self._fs(op)] & M32, fpr[(op >> 16) & 31] & M32, FMT_S, self.fcr31)
        self._fpu_store((op >> 6) & 31, value, cause)

    def _op_add_d(self, op):
        """ADD.D fd, fs, ft (UM p.560)."""
        fpr = self.fpr
        value, cause = add(fpr[self._fs(op)], fpr[(op >> 16) & 31], FMT_D, self.fcr31)
        self._fpu_store((op >> 6) & 31, value, cause)

    def _op_sub_s(self, op):
        """SUB.S fd, fs, ft (UM p.606)."""
        fpr = self.fpr
        value, cause = sub(fpr[self._fs(op)] & M32, fpr[(op >> 16) & 31] & M32, FMT_S, self.fcr31)
        self._fpu_store((op >> 6) & 31, value, cause)

    def _op_sub_d(self, op):
        """SUB.D fd, fs, ft (UM p.606)."""
        fpr = self.fpr
        value, cause = sub(fpr[self._fs(op)], fpr[(op >> 16) & 31], FMT_D, self.fcr31)
        self._fpu_store((op >> 6) & 31, value, cause)

    def _op_mul_s(self, op):
        """MUL.S fd, fs, ft (UM p.597)."""
        fpr = self.fpr
        value, cause = mul(fpr[self._fs(op)] & M32, fpr[(op >> 16) & 31] & M32, FMT_S, self.fcr31)
        self._fpu_store((op >> 6) & 31, value, cause)

    def _op_mul_d(self, op):
        """MUL.D fd, fs, ft (UM p.597)."""
        fpr = self.fpr
        value, cause = mul(fpr[self._fs(op)], fpr[(op >> 16) & 31], FMT_D, self.fcr31)
        self._fpu_store((op >> 6) & 31, value, cause)

    def _op_div_s(self, op):
        """DIV.S fd, fs, ft (UM p.581)."""
        fpr = self.fpr
        value, cause = div(fpr[self._fs(op)] & M32, fpr[(op >> 16) & 31] & M32, FMT_S, self.fcr31)
        self._fpu_store((op >> 6) & 31, value, cause)

    def _op_div_d(self, op):
        """DIV.D fd, fs, ft (UM p.581)."""
        fpr = self.fpr
        value, cause = div(fpr[self._fs(op)], fpr[(op >> 16) & 31], FMT_D, self.fcr31)
        self._fpu_store((op >> 6) & 31, value, cause)

    def _op_sqrt_s(self, op):
        """SQRT.S fd, fs (UM p.605)."""
        value, cause = sqrt(self.fpr[self._fs(op)] & M32, FMT_S, self.fcr31)
        self._fpu_store((op >> 6) & 31, value, cause)

    def _op_sqrt_d(self, op):
        """SQRT.D fd, fs (UM p.605)."""
        value, cause = sqrt(self.fpr[self._fs(op)], FMT_D, self.fcr31)
        self._fpu_store((op >> 6) & 31, value, cause)

    def _op_abs_s(self, op):
        """ABS.S fd, fs (UM p.559)."""
        value, cause = absolute(self.fpr[self._fs(op)] & M32, FMT_S)
        self._fpu_store((op >> 6) & 31, value, cause)

    def _op_abs_d(self, op):
        """ABS.D fd, fs (UM p.559)."""
        value, cause = absolute(self.fpr[self._fs(op)], FMT_D)
        self._fpu_store((op >> 6) & 31, value, cause)

    def _op_neg_s(self, op):
        """NEG.S fd, fs (UM p.598)."""
        value, cause = negate(self.fpr[self._fs(op)] & M32, FMT_S)
        self._fpu_store((op >> 6) & 31, value, cause)

    def _op_neg_d(self, op):
        """NEG.D fd, fs (UM p.598)."""
        value, cause = negate(self.fpr[self._fs(op)], FMT_D)
        self._fpu_store((op >> 6) & 31, value, cause)

    def _op_mov_s(self, op):
        """MOV.S fd, fs (UM p.595): a copy; FCR31 untouched, no exception for any operand
        (UM 7.2.4, 8.2.7 "Caution"). All 64 bits (decision 22)."""
        fpr = self.fpr
        fpr[(op >> 6) & 31] = fpr[self._fs(op)]

    def _op_mov_d(self, op):
        """MOV.D fd, fs (UM p.595)."""
        fpr = self.fpr
        fpr[(op >> 6) & 31] = fpr[self._fs(op)]

    # -- conversions (UM 7.5.2) ----------------------------------------------------------

    def _op_cvt_s_d(self, op):
        """CVT.S.D fd, fs (UM p.577)."""
        value, cause = convert_float(self.fpr[self._fs(op)], FMT_D, FMT_S, self.fcr31)
        self._fpu_store((op >> 6) & 31, value, cause)

    def _op_cvt_s_w(self, op):
        """CVT.S.W fd, fs (UM p.577)."""
        value, cause = convert_from_int(self.fpr[self._fs(op)] & M32, 0, FMT_S, self.fcr31)
        self._fpu_store((op >> 6) & 31, value, cause)

    def _op_cvt_s_l(self, op):
        """CVT.S.L fd, fs (UM p.577)."""
        value, cause = convert_from_int(self.fpr[self._fs(op)], 1, FMT_S, self.fcr31)
        self._fpu_store((op >> 6) & 31, value, cause)

    def _op_cvt_d_s(self, op):
        """CVT.D.S fd, fs (UM p.573)."""
        value, cause = convert_float(self.fpr[self._fs(op)] & M32, FMT_S, FMT_D, self.fcr31)
        self._fpu_store((op >> 6) & 31, value, cause)

    def _op_cvt_d_w(self, op):
        """CVT.D.W fd, fs (UM p.573)."""
        value, cause = convert_from_int(self.fpr[self._fs(op)] & M32, 0, FMT_D, self.fcr31)
        self._fpu_store((op >> 6) & 31, value, cause)

    def _op_cvt_d_l(self, op):
        """CVT.D.L fd, fs (UM p.573)."""
        value, cause = convert_from_int(self.fpr[self._fs(op)], 1, FMT_D, self.fcr31)
        self._fpu_store((op >> 6) & 31, value, cause)

    def _op_cvt_w_s(self, op):
        """CVT.W.S fd, fs (UM p.579): rounded per FCR31.RM."""
        fcr31 = self.fcr31
        value, cause = convert_to_int(self.fpr[self._fs(op)] & M32, FMT_S, 0, fcr31 & 3)
        self._fpu_store((op >> 6) & 31, value, cause)

    def _op_cvt_w_d(self, op):
        """CVT.W.D fd, fs (UM p.579)."""
        fcr31 = self.fcr31
        value, cause = convert_to_int(self.fpr[self._fs(op)], FMT_D, 0, fcr31 & 3)
        self._fpu_store((op >> 6) & 31, value, cause)

    def _op_cvt_l_s(self, op):
        """CVT.L.S fd, fs (UM p.575)."""
        fcr31 = self.fcr31
        value, cause = convert_to_int(self.fpr[self._fs(op)] & M32, FMT_S, 1, fcr31 & 3)
        self._fpu_store((op >> 6) & 31, value, cause)

    def _op_cvt_l_d(self, op):
        """CVT.L.D fd, fs (UM p.575)."""
        fcr31 = self.fcr31
        value, cause = convert_to_int(self.fpr[self._fs(op)], FMT_D, 1, fcr31 & 3)
        self._fpu_store((op >> 6) & 31, value, cause)

    def _op_round_w_s(self, op):
        """ROUND.W.S fd, fs (UM p.601): to nearest, whatever FCR31.RM says."""
        value, cause = convert_to_int(self.fpr[self._fs(op)] & M32, FMT_S, 0, RN)
        self._fpu_store((op >> 6) & 31, value, cause)

    def _op_round_w_d(self, op):
        """ROUND.W.D fd, fs (UM p.601)."""
        value, cause = convert_to_int(self.fpr[self._fs(op)], FMT_D, 0, RN)
        self._fpu_store((op >> 6) & 31, value, cause)

    def _op_round_l_s(self, op):
        """ROUND.L.S fd, fs (UM p.599)."""
        value, cause = convert_to_int(self.fpr[self._fs(op)] & M32, FMT_S, 1, RN)
        self._fpu_store((op >> 6) & 31, value, cause)

    def _op_round_l_d(self, op):
        """ROUND.L.D fd, fs (UM p.599)."""
        value, cause = convert_to_int(self.fpr[self._fs(op)], FMT_D, 1, RN)
        self._fpu_store((op >> 6) & 31, value, cause)

    def _op_trunc_w_s(self, op):
        """TRUNC.W.S fd, fs (UM p.612): toward zero."""
        value, cause = convert_to_int(self.fpr[self._fs(op)] & M32, FMT_S, 0, RZ)
        self._fpu_store((op >> 6) & 31, value, cause)

    def _op_trunc_w_d(self, op):
        """TRUNC.W.D fd, fs (UM p.612)."""
        value, cause = convert_to_int(self.fpr[self._fs(op)], FMT_D, 0, RZ)
        self._fpu_store((op >> 6) & 31, value, cause)

    def _op_trunc_l_s(self, op):
        """TRUNC.L.S fd, fs (UM p.609)."""
        value, cause = convert_to_int(self.fpr[self._fs(op)] & M32, FMT_S, 1, RZ)
        self._fpu_store((op >> 6) & 31, value, cause)

    def _op_trunc_l_d(self, op):
        """TRUNC.L.D fd, fs (UM p.609)."""
        value, cause = convert_to_int(self.fpr[self._fs(op)], FMT_D, 1, RZ)
        self._fpu_store((op >> 6) & 31, value, cause)

    def _op_ceil_w_s(self, op):
        """CEIL.W.S fd, fs (UM p.569): toward plus infinity."""
        value, cause = convert_to_int(self.fpr[self._fs(op)] & M32, FMT_S, 0, RP)
        self._fpu_store((op >> 6) & 31, value, cause)

    def _op_ceil_w_d(self, op):
        """CEIL.W.D fd, fs (UM p.569)."""
        value, cause = convert_to_int(self.fpr[self._fs(op)], FMT_D, 0, RP)
        self._fpu_store((op >> 6) & 31, value, cause)

    def _op_ceil_l_s(self, op):
        """CEIL.L.S fd, fs (UM p.567)."""
        value, cause = convert_to_int(self.fpr[self._fs(op)] & M32, FMT_S, 1, RP)
        self._fpu_store((op >> 6) & 31, value, cause)

    def _op_ceil_l_d(self, op):
        """CEIL.L.D fd, fs (UM p.567)."""
        value, cause = convert_to_int(self.fpr[self._fs(op)], FMT_D, 1, RP)
        self._fpu_store((op >> 6) & 31, value, cause)

    def _op_floor_w_s(self, op):
        """FLOOR.W.S fd, fs (UM p.588): toward minus infinity."""
        value, cause = convert_to_int(self.fpr[self._fs(op)] & M32, FMT_S, 0, RMI)
        self._fpu_store((op >> 6) & 31, value, cause)

    def _op_floor_w_d(self, op):
        """FLOOR.W.D fd, fs (UM p.588)."""
        value, cause = convert_to_int(self.fpr[self._fs(op)], FMT_D, 0, RMI)
        self._fpu_store((op >> 6) & 31, value, cause)

    def _op_floor_l_s(self, op):
        """FLOOR.L.S fd, fs (UM p.586)."""
        value, cause = convert_to_int(self.fpr[self._fs(op)] & M32, FMT_S, 1, RMI)
        self._fpu_store((op >> 6) & 31, value, cause)

    def _op_floor_l_d(self, op):
        """FLOOR.L.D fd, fs (UM p.586)."""
        value, cause = convert_to_int(self.fpr[self._fs(op)], FMT_D, 1, RMI)
        self._fpu_store((op >> 6) & 31, value, cause)

    # -- compare (UM 7.5.4, p.565) -----------------------------------------------------

    def _op_c_s(self, op):
        """C.cond.S fs, ft (UM p.565): the condition is the function's low four bits; the
        result goes to FCR31.C unless the exception is taken (C is then kept)."""
        fpr = self.fpr
        result, cause = compare(fpr[self._fs(op)] & M32, fpr[(op >> 16) & 31] & M32, FMT_S, op & 15)
        fcr31 = settle(self.fcr31, cause)
        if traps(fcr31):
            self.fcr31 = fcr31
            self._exception(EXC_FPE)
        elif result:
            self.fcr31 = fcr31 | FCR31_C
        else:
            self.fcr31 = fcr31 & ~FCR31_C

    def _op_c_d(self, op):
        """C.cond.D fs, ft (UM p.565)."""
        fpr = self.fpr
        result, cause = compare(fpr[self._fs(op)], fpr[(op >> 16) & 31], FMT_D, op & 15)
        fcr31 = settle(self.fcr31, cause)
        if traps(fcr31):
            self.fcr31 = fcr31
            self._exception(EXC_FPE)
        elif result:
            self.fcr31 = fcr31 | FCR31_C
        else:
            self.fcr31 = fcr31 & ~FCR31_C
