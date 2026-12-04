# SPDX-License-Identifier: MIT
"""FPU (CP1) handlers: the unimplemented-operation cells (rung 0); the FPU itself is rung 3.

Every handler keeps to docs/handler-subset.md (checked by tests/test_handler_subset.py).
"""

#: Cause.ExcCode of the Floating-Point exception (UM Table 6-2, p.172; DOC).
EXC_FPE = 15
#: FCR31 Cause bit E, Unimplemented Operation (UM Figure 7-3, p.212; DOC).
FCR31_CAUSE_E = 1 << 17
#: FCR31 Cause bits 17-12 (E V Z O U I): an FPU instruction clears them before it sets its
#: own (UM 7.2.4; to be read in full at rung 3).
FCR31_CAUSE = 0x3F << 12


class Fpu:
    """Handlers of the ``fpu`` family (scripts/gen_decode.py ``FAMILY_OF``)."""

    def _fpu_unimplemented(self, op):
        """A COP1 cell that raises the Unimplemented Operation exception.

        Figure 17-3's gamma cells "cause unimplemented operation exceptions in all current
        implementations" (UM p.614; DOC), and, provisionally, a (format, function) pair the
        instruction's page does not list (ADD.W, CVT.S.S: docs/decode.md, C7). The E cause
        bit is set and the exception cannot be masked (UM 8.2.7, p.243; DOC). The other
        cause bits are cleared first: HYPOTHESIS, the rule for every FPU instruction, read
        in full at rung 3 and judged by nemu64-test ``cop1``.
        """
        self.fcr31 = (self.fcr31 & ~FCR31_CAUSE) | FCR31_CAUSE_E
        self._exception(EXC_FPE)
