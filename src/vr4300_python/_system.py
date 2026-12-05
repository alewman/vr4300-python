# SPDX-License-Identifier: MIT
"""System handlers: the figure's reserved cells, SYNC (rung 0); the CP0 moves and ERET
(rung 1); CFC0/CTC0 and the TLB operations (rung 2); CACHE without caches; COP2 later.

MFC0/MTC0 and DMFC0/DMTC0 reach CP0 through the primitives ``_cp0_read`` and
``_cp0_write``, the TLB operations through ``_tlb_read``, ``_tlb_write`` and
``_tlb_probe`` (cp0.py, rung 2): each register's writable bits and side effects (Count,
Compare, Random, Wired, Cause.IP, the reserved registers' latch) live there, not here.
The hazards (UM chapter 19) are rung 6's.

Every handler keeps to docs/handler-subset.md (checked by tests/test_handler_subset.py).
"""

from ._bits import sext32

#: Cause.ExcCode values (UM Table 6-2, p.172; DOC).
EXC_RI = 10
#: CP0 register numbers (UM Table 1-2, p.46; DOC).
CP0_INDEX, CP0_RANDOM, CP0_STATUS, CP0_EPC, CP0_ERROREPC = 0, 1, 12, 14, 30
#: Status.EXL and Status.ERL (UM Figure 6-5, p.165; DOC).
STATUS_EXL, STATUS_ERL = 1 << 1, 1 << 2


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

    def _op_cache(self, op):
        """CACHE op, offset(base) (UM p.402): an operation on the instruction or data cache
        line that the op field names. The caches are rung 4's; until they exist the core
        reaches kseg0 uncached (cpu.py ``_translate``), so no line is ever held and every
        cache operation has nothing to act on: no effect here, and no address is
        translated (so a mapped address raises nothing yet). HYPOTHESIS for a core
        without caches, provisional until rung 4 (the N64-Cache-Emulation-Tests and
        nemu64-test's ``cache`` group judge it then). Needed now because every IPL3
        initialises the caches with CACHE (DOC: n64brew PIF-NUS > Console startup,
        "Power On: Invalidate VR4300 ICache & DCache"); found by n64-python M1 booting a
        6102 cartridge (era3-12). The coprocessor check (CP0 usable or Kernel mode,
        mark delta) is done by ``gate`` before this runs."""

    # -- CP0 moves (a register file at rung 1) -------------------------------------------

    def _op_mfc0(self, op):
        """MFC0 rt, rd (UM p.469): bits 31-0 of CP0 register rd, sign-extended."""
        self.gpr[(op >> 16) & 31] = sext32(self._cp0_read((op >> 11) & 31))

    def _op_dmfc0(self, op):
        """DMFC0 rt, rd (UM p.419): all 64 bits of CP0 register rd."""
        self.gpr[(op >> 16) & 31] = self._cp0_read((op >> 11) & 31)

    def _op_mtc0(self, op):
        """MTC0 rt, rd (UM p.474: "bits 31-0 of rt"). On the VR4300 all 64 bits of rt
        reach a 64-bit register, as DMTC0 (TEST ROM: nemu64-test cop0
        ``ContextMixedBitWriting``, ``XContextMaskingMixed``, ``ExceptPCNoMasking``: an
        MTC0 of a value that is not sign-extended reads back whole); a 32-bit register
        keeps its low 32 bits (cp0.py)."""
        self._cp0_write((op >> 11) & 31, self.gpr[(op >> 16) & 31])

    def _op_dmtc0(self, op):
        """DMTC0 rt, rd (UM p.420): all 64 bits of rt to CP0 register rd."""
        self._cp0_write((op >> 11) & 31, self.gpr[(op >> 16) & 31])

    def _op_cfc0(self, op):
        """CFC0 rt, rd (UM p.406: "not valid for CP0"). No effect and no exception (TEST
        ROM: nemu64-test exception_instructions ``COP0_RECOGNISED_RS``: CFC0 and CTC0
        "simply do nothing"); rt keeps its value (HYPOTHESIS: the test reads no rt)."""

    def _op_ctc0(self, op):
        """CTC0 rt, rd (UM p.408: "not valid for CP0"). No effect, no exception (as CFC0)."""

    # -- the TLB operations (UM 5.4.11, p.158; pages 532-535) ---------------------------

    def _op_tlbr(self, op):
        """TLBR (UM p.533): the entry Index names (bits 4-0; bit 5 ignored, UM 5.4.1)
        into PageMask, EntryHi, EntryLo0 and EntryLo1."""
        self._tlb_read(self._cp0_read(CP0_INDEX) & 31)

    def _op_tlbwi(self, op):
        """TLBWI (UM p.534): PageMask, EntryHi, EntryLo0/1 into the entry Index names."""
        self._tlb_write(self._cp0_read(CP0_INDEX) & 31)

    def _op_tlbwr(self, op):
        """TLBWR (UM p.535): ... into the entry Random names (bits 4-0, UM 5.4.2)."""
        self._tlb_write(self._cp0_read(CP0_RANDOM) & 31)

    def _op_tlbp(self, op):
        """TLBP (UM p.532): Index takes the entry that matches EntryHi, or P alone."""
        self._tlb_probe()

    def _op_eret(self, op):
        """ERET (UM p.434): back to ErrorEPC (clearing Status.ERL) when ERL is set, else
        to EPC (clearing EXL); no delay slot ("ERET does not execute the next
        instruction"); the LLbit is cleared."""
        status = self._cp0_read(CP0_STATUS)
        if status & STATUS_ERL:
            self.return_target = self._cp0_read(CP0_ERROREPC)
            self._cp0_write(CP0_STATUS, status & ~STATUS_ERL)
        else:
            self.return_target = self._cp0_read(CP0_EPC)
            self._cp0_write(CP0_STATUS, status & ~STATUS_EXL)
        self.ll_bit = 0
