# SPDX-License-Identifier: MIT
"""System handlers: the figure's reserved cells, SYNC (rung 0); the CP0 moves and ERET
(rung 1); CFC0/CTC0 and the TLB operations (rung 2); CACHE without caches; the COP2
moves on their latch and COP2's reserved rows (n64-python's nemu64-test run, 2026-12-07).

MFC0/MTC0 and DMFC0/DMTC0 reach CP0 through the primitives ``_cp0_read`` and
``_cp0_write``, the TLB operations through ``_tlb_read``, ``_tlb_write`` and
``_tlb_probe`` (cp0.py, rung 2): each register's writable bits and side effects (Count,
Compare, Random, Wired, Cause.IP, the reserved registers' latch) live there, not here.
The hazards (UM chapter 19) are rung 6's.

Every handler keeps to docs/handler-subset.md (checked by tests/test_handler_subset.py).
"""

from ._bits import M64, sext32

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
        if (op >> 26) == 0x12:
            # A reserved row of the COP2 tables (DCFC2, DCTC2, ...) with CU2 set: Cause.CE
            # = 2 (TEST ROM: nemu64-test cop_unusable, DCFC2/DCTC2; HYPOTHESIS for the
            # rows it does not run). COP3's opcode is a primary-table cell: CE = 0 (TEST
            # ROM: its COP3 rows).
            self._cop_reserved(2)
        else:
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

    # -- BC0: a condition branch on a coprocessor condition the VR4300 never raises ------
    #
    # "BC0 (rs=8), a coprocessor-condition branch that is never taken" (TEST ROM comment:
    # nemu64-test 9a8b9f7 exception_instructions/reserved.rs COP0_RECOGNISED_RS; its test
    # asserts only that BC0F with offset 0 raises nothing). Read as: no branch is taken,
    # whichever sense; BC0FL and BC0TL then nullify their slot as any likely branch not
    # taken does. HYPOTHESIS for the sense (a BC0T never taken means the condition reads
    # false, which would make BC0F always taken; the comment says never taken for BC0, and
    # no judge we hold tells them apart). Decision 20, era3-28.

    def _op_bc0f(self, op):
        """BC0F offset (UM p.377): never taken (block comment); the slot is a delay slot."""
        self.delay_target = (self.pc + 8) & M64

    def _op_bc0t(self, op):
        """BC0T offset (UM p.381): never taken (block comment); the slot is a delay slot."""
        self.delay_target = (self.pc + 8) & M64

    def _op_bc0fl(self, op):
        """BC0FL offset (UM p.379): never taken, so the delay slot is nullified."""
        self.nullify = 1

    def _op_bc0tl(self, op):
        """BC0TL offset (UM p.384): never taken, so the delay slot is nullified."""
        self.nullify = 1

    # -- COP2: no coprocessor on the N64, but its moves exist ------------------------------
    #
    # With CU2 set, MFC2, DMFC2, CFC2, MTC2, DMTC2 and CTC2 raise nothing and move through
    # one 64-bit latch, whatever register they name (TEST ROM: nemu64-test 9a8b9f7
    # cop_unusable, "COP2Usable (...)" and "MFC2/MTC2/DMFC2/DMTC2": after MTC2 or DMTC2 of
    # 0x0123456789ABCDEF to any register, MFC2 of any register reads 0xFFFFFFFF89ABCDEF and
    # DMFC2 0x0123456789ABCDEF, so MTC2 also latches all 64 bits). CFC2 and CTC2 on the
    # same latch as MFC2 and MTC2: HYPOTHESIS (the ROM checks only that they raise
    # nothing). LWC2/LDC2/SWC2/SDC2 and BC2 stay unbuilt (the ROM's LWC2 test is "poorly
    # understood" and not in its base build).

    def _op_mfc2(self, op):
        """MFC2 rt, rd (UM p.470): the latch's low word, sign-extended (TEST ROM)."""
        self.gpr[(op >> 16) & 31] = sext32(self.cop2_latch & 0xFFFFFFFF)

    def _op_dmfc2(self, op):
        """DMFC2 rt, rd (UM Figure 16-1 only): all 64 bits of the latch (TEST ROM)."""
        self.gpr[(op >> 16) & 31] = self.cop2_latch

    def _op_cfc2(self, op):
        """CFC2 rt, rd (UM p.406): as MFC2 (HYPOTHESIS; no exception: TEST ROM)."""
        self.gpr[(op >> 16) & 31] = sext32(self.cop2_latch & 0xFFFFFFFF)

    def _op_mtc2(self, op):
        """MTC2 rt, rd (UM p.475): all 64 bits of rt into the latch (TEST ROM)."""
        self.cop2_latch = self.gpr[(op >> 16) & 31]

    def _op_dmtc2(self, op):
        """DMTC2 rt, rd (UM Figure 16-1 only): all 64 bits of rt into the latch (TEST ROM)."""
        self.cop2_latch = self.gpr[(op >> 16) & 31]

    def _op_ctc2(self, op):
        """CTC2 rt, rd (UM p.408): as MTC2 (HYPOTHESIS; no exception: TEST ROM)."""
        self.cop2_latch = self.gpr[(op >> 16) & 31]

    def _op_cop2(self, op):
        """COP2 cofun (UM p.407) with CU2 set: no coprocessor answers, Reserved Instruction
        with Cause.CE = 2 (TEST ROM: nemu64-test cop_unusable's notes, "Illegal COP2
        instructions (while enabled) fire RI, with cop-index = 2"; OBSERVED there, no
        computational COP2 row is in its base build)."""
        self._cop_reserved(2)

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
