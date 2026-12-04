# SPDX-License-Identifier: MIT
"""System handlers: the figure's reserved cells, SYNC (rung 0); CACHE, CP0 and COP2 later.

Every handler keeps to docs/handler-subset.md (checked by tests/test_handler_subset.py).
"""

#: Cause.ExcCode values (UM Table 6-2, p.172; DOC).
EXC_RI = 10


class System:
    """Handlers of the ``system`` family (scripts/gen_decode.py ``FAMILY_OF``)."""

    def _reserved(self, op):
        """A reserved cell of Figure 16-1 or 17-3 (``*``, gamma, xi): Reserved Instruction.

        UM Figure 16-1 key (p.545): "*" and gamma "cause a reserved instruction exception";
        xi "cause a reserved instruction exception on only VR4300 processors" (CP0 function
        10h). Figure 17-3's asterisk (COP1 BC rt 4-31) is the same (p.614). DOC.
        """
        self._exception(EXC_RI)

    def _phi(self, op):
        """A phi cell of the CP0 Function table: "invalid but do not cause reserved
        instruction exceptions in VR4300 operation" (UM Figure 16-1 key, p.545; DOC).

        Nothing happens. HYPOTHESIS that nothing at all happens (no CP0 side effect): the
        manual says only that no exception is raised; nemu64-test's COP0 tests are the
        judge (rung 2).
        """

    def _op_sync(self, op):
        """SYNC (UM p.524): "executed as a NOP on the VR4300" (DOC). Its stype bits are not
        looked at."""
