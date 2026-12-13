# SPDX-License-Identifier: MIT
"""CP0 behind the primitives: the registers' writable bits and side effects, the TLB,
address translation, exception entry, interrupts, NMI and soft reset (rung 2).

Not a handler module (docs/handler-subset.md): the handlers reach CP0 only through the
primitives ``_cp0_read``, ``_cp0_write``, ``_tlb_read``, ``_tlb_write`` and ``_tlb_probe``,
and the step (cpu.py) calls the rest. Sources, strongest first where they meet (the charter's
order): nemu64-test's COP0 and TLB tests (``reference/src/nemu64-test``, MIT, tier 3: its
author's expectations from runs on real units, which we have not seen); krom's
CPUTest/CP0 and CPUTest/Exceptions pictures (Unlicense, tier 3: the author's expected
screens); the NEC VR4300 User's Manual (UM, tier 2, page cited); MAME 0.285 as a detector
(tier 5, never a judge). Each fact is tagged where it is used. docs/cp0-tlb.md is the
register-by-register account.

Model: instruction level (decision 2). A CP0 write takes effect for the next instruction
and an exception is charged no cycles beyond its instruction (rung 2's decisions taken in
advance); the hazards of UM chapter 19 are rung 6's.
"""

from __future__ import annotations

from ._bits import M32, M64, sext32

# -- register numbers (UM Table 1-2, p.46; DOC) ------------------------------------------
INDEX, RANDOM, ENTRYLO0, ENTRYLO1, CONTEXT, PAGEMASK, WIRED = 0, 1, 2, 3, 4, 5, 6
BADVADDR, COUNT, ENTRYHI, COMPARE, STATUS, CAUSE, EPC, PRID = 8, 9, 10, 11, 12, 13, 14, 15
CONFIG, LLADDR, WATCHLO, WATCHHI, XCONTEXT = 16, 17, 18, 19, 20
PERR, CACHEERR, TAGLO, TAGHI, ERROREPC = 26, 27, 28, 29, 30
#: Registers 7, 21-25 and 31 are reserved; a read gives the last value written to any CP0
#: register (TEST ROM: nemu64-test cop0 ``UnusedRegisters*``, three tests).
RESERVED = (7, 21, 22, 23, 24, 25, 31)
#: Half-PClocks from the start of an instruction that writes Count to the first moment its
#: divide-by-two may advance it (rung 5, decision 52; the phase modulo 4 from nemu64-test
#: timing ``HalfCycleExactCalibration`` and the measurement harness that relies on it).
COUNT_PHASE_AFTER_WRITE = 2
#: The increments of that divide-by-two that a write to Count swallows: the written value
#: holds through the next three instructions after a 2-PCycle MTC0 and the first increment
#: is seen five PClocks after the write's start (decision 62; TEST ROM: nemu64-test 9a8b9f7
#: cop0 ``CountHazards``, MTC0 then four MFC0 read the value, the value, the value, the
#: value + 1; libdragon e356bf3 ``test_ticks``, an MFC0 right after the MTC0 reads the value
#: written; the mechanism, a write landing late in the MTC0's pipeline, HYPOTHESIS).
COUNT_HOLD_AFTER_WRITE = 2
#: Half-PClocks between Count reaching Compare and IP7 being visible in Cause: one PClock
#: (rung 5, decision 53; FITTED to nemu64-test cop0 ``CompareInterruptSignalling2``, whose
#: loop counts (offset - 2) / 3 iterations: an MFC0 of Cause in the PCycle in which Count
#: reaches Compare does not yet see IP7; any lag from 1 to 12 half-PClocks fits; UM 6.3.4
#: gives no timing).
IP7_LAG = 2

# -- Status (UM Figures 6-5, 6-6, p.166-167; DOC) ------------------------------------------
IE, EXL, ERL = 1 << 0, 1 << 1, 1 << 2
UX, SX, KX = 1 << 5, 1 << 6, 1 << 7
SR, TS, BEV, RP = 1 << 20, 1 << 21, 1 << 22, 1 << 27

# -- Cause (UM Figure 6-7, p.171; DOC) -----------------------------------------------------
BD = 1 << 31
IP7 = 1 << 15  # the timer
IP_PINS = 0x7C00  # IP6-IP2: Int4-Int0
IP_SOFT = 0x0300  # IP1-IP0: written by software

#: ExcCode values (UM Table 6-2, p.172; DOC).
EXC_INT, EXC_MOD, EXC_TLBL, EXC_TLBS, EXC_ADEL, EXC_ADES = 0, 1, 2, 3, 4, 5
EXC_CPU, EXC_WATCH = 11, 23

#: The vectors (UM 6.4.2, Tables 6-3 and 6-4, p.181; DOC). With BEV set the base is
#: 0xBFC00200 (the table; the text's "0x8000 0180 in 32-bit mode" for BEV = 1 is read as a
#: misprint of the table's base plus 0x180).
BASE_NORMAL, BASE_BOOT = 0xFFFFFFFF80000000, 0xFFFFFFFFBFC00200
RESET_VECTOR = 0xFFFFFFFFBFC00000
REFILL, XREFILL, GENERAL = 0x000, 0x080, 0x180

#: What a write keeps of each register: (writable bits, bits the register holds at all).
#: A register absent here is written as is (EPC, ErrorEPC: TEST ROM, nemu64-test
#: ``ExceptPCNoMasking`` and ``ErrorEPCNoMasking``, all 64 bits through MTC0 too).
WRITABLE = {
    INDEX: 0x8000003F,  # TEST ROM: nemu64-test IndexMasking (P bit writable)
    RANDOM: 0,  # read-only (UM 5.4.2; TEST ROM: RandomMasking)
    ENTRYLO0: 0x3FFFFFFF,  # TEST ROM: tlb EntryLo0Masking(64)
    ENTRYLO1: 0x3FFFFFFF,
    CONTEXT: 0xFFFFFFFFFF800000,  # PTEBase only; BadVPN2 read-only (TEST ROM: ContextMasking)
    PAGEMASK: 0x01FFE000,  # TEST ROM: PageMaskMasking
    WIRED: 0x3F,  # TEST ROM: WiredMasking
    BADVADDR: 0,  # read-only (UM 6.3.2; TEST ROM: BadVAddrReadOnly)
    COUNT: M32,  # 32 bits (TEST ROM: cop0 Count)
    ENTRYHI: 0xC00000FFFFFFE0FF,  # R, VPN2 39-13, ASID (TEST ROM: EntryHiMasking)
    COMPARE: M32,
    STATUS: 0xFF57FFFF,  # bits 23, 21 (TS, read-only) and 19 not writable; 32 bits
    # (DOC: Figure 6-6; TEST ROM: StatusMasking, StatusIs32Bit)
    CAUSE: IP_SOFT,  # only IP1-IP0 (UM 6.3.6, p.171; TEST ROM: krom COP0Cause)
    PRID: 0,  # read-only (TEST ROM: ProcessorRevisionIdMasking)
    CONFIG: 0x0F00800F,  # EP, BE, K0/CU (DOC: Figure 5-16; TEST ROM: ConfigMasking)
    LLADDR: M32,  # TEST ROM: LLAddrIs32Bit
    WATCHLO: 0xFFFFFFFB,  # PAddr0 31-3, R, W (DOC: Figure 6-9)
    WATCHHI: 0xF,  # PAddr1 (DOC: Figure 6-9)
    XCONTEXT: 0xFFFFFFFE00000000,  # PTEBase only (TEST ROM: XContextMasking)
    PERR: 0xFF,  # TEST ROM: PErrMasking
    CACHEERR: 0,  # always 0 (TEST ROM: CacheErrMasking)
    TAGLO: M32,  # TEST ROM: TagLoMasking (all 32 bits read back; the UM names fewer)
    TAGHI: 0,  # always 0 (TEST ROM: TagHiMasking)
}


def stored_pagemask(value: int) -> int:
    """The mask a TLB entry keeps from PageMask: each pair of bits (14-13, 16-15, ... 24-23)
    becomes 11 when its upper bit is set and 00 otherwise (TEST ROM: nemu64-test tlb
    ``TLBWriteReadPageMask``; UM Table 5-7 lists only the 11/00 pairs and calls other
    values undefined)."""
    mask = 0
    for pair in range(6):
        if value & (1 << (14 + 2 * pair)):
            mask |= 3 << (13 + 2 * pair)
    return mask


class CP0:
    """CP0 and the memory-management unit of the VR4300 (a mixin of ``VR4300``)."""

    # -- the primitives the handlers call (docs/handler-subset.md) ----------------------

    def _cp0_read(self, number: int) -> int:
        """CP0 register ``number`` as stored (32-bit registers zero-extended: DMFC0 of
        Count gives its 32 bits zero-extended, TEST ROM: nemu64-test cop0 Count). MFC0
        sign-extends bits 31-0 (_system.py)."""
        if number in RESERVED:
            return self.cp0_latch
        return self.cp0[number]

    def _cp0_write(self, number: int, value: int) -> None:
        """Write CP0 register ``number``: its writable bits, then its side effects. Every
        write also loads the latch that the reserved registers read back (TEST ROM)."""
        cp0 = self.cp0
        value &= M64
        self.cp0_latch = value
        if number in RESERVED:
            return
        mask = WRITABLE.get(number, M64)
        cp0[number] = (cp0[number] & ~mask & M64) | (value & mask)
        if number == WIRED:
            # UM 5.4.2: writing Wired sets Random to its upper bound (31). The instruction
            # after the MTC0 still reads Random's old sequence, the second after it reads
            # 31 and each later one a step further: the reset lands two instructions after
            # the MTC0 (TEST ROM: nemu64-test 9a8b9f7 cop0 ``RandomDecrement``: MTC0 Wired,
            # two NOPs, then MFC0 Random reads one step after 31; ``RandomMasking``;
            # ``RandomReadEarly``, a CP0-hazard row: MFC0 right after the MTC0 reads the
            # old sequence, one instruction later 31). step() counts it down (cpu.py).
            self.random_reset = 2
        elif number == COMPARE:
            cp0[CAUSE] &= ~IP7  # UM 6.3.4: a write to Compare clears the timer interrupt
            self.ip7_due = 0  # ... and one still on its way (HYPOTHESIS, rung 5)
        elif number == COUNT:
            # A write to Count also sets the phase of its divide-by-two: the next increment
            # comes one PCycle into the writing instruction, then every two PCycles (TEST
            # ROM: nemu64-test 9a8b9f7 timing ``HalfCycleExactCalibration``, reads two NOPs
            # after the MTC0 differ by 1, 0, 1; decision 52), and the write swallows the
            # first COUNT_HOLD_AFTER_WRITE of them (TEST ROM: nemu64-test ``CountHazards``,
            # libdragon ``test_ticks``; decision 62). count_phase keeps both: the phase in
            # bits 1-0, the increments still to swallow above them.
            phase = (self.time + COUNT_PHASE_AFTER_WRITE) & 3
            self.count_phase = phase | COUNT_HOLD_AFTER_WRITE << 2

    def _tlb_read(self, index: int) -> None:
        """TLBR (UM p.533): the entry at ``index`` into PageMask, EntryHi, EntryLo0/1. The
        G bit reads back in both EntryLo registers; EntryHi's VPN2 bits under the mask read
        as 0 (TEST ROM: nemu64-test tlb ``TLBWriteReadBackEntry``)."""
        mask, hi, lo0, lo1, g = self.tlb[5 * index : 5 * index + 5]
        cp0 = self.cp0
        cp0[PAGEMASK], cp0[ENTRYHI] = mask, hi
        cp0[ENTRYLO0], cp0[ENTRYLO1] = lo0 | g, lo1 | g

    def _tlb_write(self, index: int) -> None:
        """TLBWI/TLBWR (UM p.534-535): PageMask, EntryHi and EntryLo0/1 into the entry at
        ``index``. The entry keeps the PFN (bits 25-6), C, D and V of each EntryLo, G as
        the AND of both (UM Figure 5-10), the mask in pairs, and EntryHi without the VPN2
        bits under the mask (TEST ROM: ``TLBWriteReadBackEntry``, ``TLBWriteReadPageMask``)."""
        cp0 = self.cp0
        mask = stored_pagemask(cp0[PAGEMASK])
        g = cp0[ENTRYLO0] & cp0[ENTRYLO1] & 1
        self.tlb[5 * index : 5 * index + 5] = [
            mask,
            cp0[ENTRYHI] & ~mask & M64,
            cp0[ENTRYLO0] & 0x03FFFFFE,
            cp0[ENTRYLO1] & 0x03FFFFFE,
            g,
        ]

    def _tlb_probe(self) -> None:
        """TLBP (UM p.532): the index of the entry that matches EntryHi (R, VPN2 under
        the entry's mask, and the ASID unless the entry is global), else Index = P alone
        (TEST ROM: nemu64-test tlb ``TLBPMatch``: 0x80000000 on a miss)."""
        hi = self.cp0[ENTRYHI]
        found = self._tlb_match(hi, hi & 0xFF, 0xC00000FFFFFFE000)
        self.cp0[INDEX] = 0x80000000 if found < 0 else found

    # -- the TLB -------------------------------------------------------------------------

    def _tlb_match(self, vaddr: int, asid: int, compared: int) -> int:
        """The first entry that maps ``vaddr`` (the bits in ``compared``, less each entry's
        mask) for ``asid``, or -1. Two matching entries (UM Status.TS, "TLB shutdown") are
        not modelled: the lowest index wins (HYPOTHESIS, U7)."""
        tlb = self.tlb
        for base in range(0, 160, 5):
            if not (vaddr ^ tlb[base + 1]) & compared & ~tlb[base]:
                if tlb[base + 4] or (tlb[base + 1] & 0xFF) == asid:
                    return base // 5
        return -1

    def _mapped(self, vaddr: int, store: int, wide: int) -> int:
        """A mapped address through the TLB (UM 5.4.10, Figure 5-19): the physical address,
        or -1 with TLB Miss (refill), TLB Invalid or TLB Modification raised. In 32-bit
        mode bits 31-13 are compared; in 64-bit mode R (63-62) and bits 39-13 (UM p.156)."""
        cp0 = self.cp0
        compared = 0xC00000FFFFFFE000 if wide else 0xFFFFE000
        index = self._tlb_match(vaddr, cp0[ENTRYHI] & 0xFF, compared)
        if index < 0:
            self._tlb_exception(EXC_TLBS if store else EXC_TLBL, vaddr, 1)
            return -1
        mask, _hi, lo0, lo1, _g = self.tlb[5 * index : 5 * index + 5]
        offset = (mask | 0x1FFF) >> 1
        lo = lo1 if vaddr & (offset + 1) else lo0
        if not lo & 2:  # V clear: TLB Invalid
            self._tlb_exception(EXC_TLBS if store else EXC_TLBL, vaddr, 0)
            return -1
        if store and not lo & 4:  # D clear: TLB Modification
            self._tlb_exception(EXC_MOD, vaddr, 0)
            return -1
        self.xlat_cached = 1 if (lo >> 3) & 7 != 2 else 0  # C (UM Table 5-6)
        return (((lo >> 6) << 12) & ~offset | (vaddr & offset)) & M32

    def _tlb_exception(self, code: int, vaddr: int, refill: int) -> None:
        """Raise a TLB exception: BadVAddr, Context's and XContext's BadVPN2 (and R), and
        EntryHi's R and VPN2 take the failing address; EntryHi's ASID stays (UM 6.4.8)."""
        if self.exc_code >= 0:
            return
        self.exc_code = code
        self.exc_refill = refill
        self._bad_address(vaddr)
        cp0 = self.cp0
        cp0[ENTRYHI] = (vaddr & 0xC00000FFFFFFE000) | (cp0[ENTRYHI] & 0xFF)

    def _address_error(self, store: int, vaddr: int) -> None:
        """Raise Address Error (AdEL for a fetch or load, AdES for a store): BadVAddr takes
        the address (UM 6.4.7), and so do Context's and XContext's BadVPN2 (TEST ROM:
        krom's ExceptionUnaligned pictures, Context 0x00400000 for 0x80000001; nemu64-test
        address_error_exception, Context and XContext "from_virtual_address"; the UM calls
        them undefined). EntryHi's R and VPN2 take it too, as for a TLB exception, ASID
        kept (TEST ROM: nemu64-test 9a8b9f7 tlb64 "LW TLB Miss or Address Exception (64
        bit addressing mode)", the address-error rows; era3-28, decision 42; in 32-bit mode
        by analogy, HYPOTHESIS: no judge reads EntryHi there)."""
        if self.exc_code >= 0:
            return
        self.exc_code = EXC_ADES if store else EXC_ADEL
        self._bad_address(vaddr)
        cp0 = self.cp0
        cp0[ENTRYHI] = (vaddr & 0xC00000FFFFFFE000) | (cp0[ENTRYHI] & 0xFF)

    def _bad_address(self, vaddr: int) -> None:
        cp0 = self.cp0
        cp0[BADVADDR] = vaddr
        cp0[CONTEXT] = (cp0[CONTEXT] & 0xFFFFFFFFFF800000) | ((vaddr >> 9) & 0x7FFFF0)
        cp0[XCONTEXT] = (
            (cp0[XCONTEXT] & 0xFFFFFFFE00000000)
            | ((vaddr >> 62) << 31)
            | ((vaddr >> 9) & 0x7FFFFFF0)
        )

    # -- translation (UM 5.2, Tables 5-1 to 5-4) ------------------------------------------

    def _translate(self, vaddr: int, store: int = 0) -> int:
        """The physical address of ``vaddr``, or -1 with an exception raised. The kernel's
        unmapped kseg0 and kseg1 (and their 64-bit ckseg0/ckseg1) first; the rest by mode.

        Each translation also leaves its cache attribute in ``xlat_cached`` (1: through
        the caches, 0: uncached; rung 4), as the TLB hands the C bits to the cache
        controller: kseg0 and ckseg0 by Config.K0, kseg1 and ckseg1 uncached, a mapped
        page by its entry's C, xkphys by address bits 61-59; C or K0 = 010 is uncached,
        every other value cached (UM Table 5-6, Figure 5-16, Table 5-5; DOC); kuseg under
        ERL is "a 2 GB area that cannot be cached" (UM p.136; DOC)."""
        status = self.cp0[STATUS]
        if 0xFFFFFFFF80000000 <= vaddr < 0xFFFFFFFFC0000000 and (
            not status & 0x18 or status & (EXL | ERL)
        ):
            self.xlat_cached = self._kseg_cached(vaddr)
            return vaddr & 0x1FFFFFFF  # kseg0/kseg1: physical = virtual - base (DOC)
        return self._translate_mode(vaddr, store, status)

    def _kseg_cached(self, vaddr: int) -> int:
        """kseg0 (ckseg0) cached unless Config.K0 is 010; kseg1 (ckseg1) never (DOC)."""
        return 1 if vaddr & 0x20000000 == 0 and self.cp0[CONFIG] & 7 != 2 else 0

    def _translate_mode(self, vaddr: int, store: int, status: int) -> int:
        kernel = not status & 0x18 or status & (EXL | ERL)
        if kernel:
            wide = status & KX
        elif status & 0x18 == 0x08:
            wide = status & SX
        else:
            wide = status & UX
        if not wide:
            # 32-bit mode: an address that is not the sign extension of its bits 31-0
            # raises Address Error, BadVAddr all 64 bits of it (TEST ROM: nemu64-test
            # 9a8b9f7 address_error_exception "LW/SW with address not sign extended":
            # 0x00000000_80xxxxxx in 32-bit kernel mode gives AdEL/AdES; found by
            # n64-python's run, era3-28. Until then this core used bits 31-0 alone.)
            if vaddr != sext32(vaddr):
                self._address_error(store, vaddr)
                return -1
            top = (vaddr >> 29) & 7
            if top < 4:  # kuseg / suseg / useg
                if kernel and status & ERL:
                    self.xlat_cached = 0
                    return vaddr & 0x7FFFFFFF  # ERL: unmapped (UM p.136, VR4400 compatibility)
                return self._mapped(vaddr, store, 0)
            if kernel:
                if top < 6:
                    self.xlat_cached = self._kseg_cached(vaddr)
                    return vaddr & 0x1FFFFFFF  # kseg0, kseg1
                return self._mapped(vaddr, store, 0)  # ksseg, kseg3
            if top == 6 and status & 0x18 == 0x08:
                return self._mapped(vaddr, store, 0)  # sseg
            self._address_error(store, vaddr)
            return -1
        region = vaddr >> 62
        low = vaddr & 0x3FFFFFFFFFFFFFFF
        if region == 0 and low < 1 << 40:  # xkuseg / xsuseg / xuseg
            if kernel and status & ERL and vaddr < 1 << 31:
                self.xlat_cached = 0
                return vaddr  # ERL: unmapped (UM p.139)
            return self._mapped(vaddr, store, 1)
        if kernel or status & 0x18 == 0x08:
            if region == 1 and low < 1 << 40:  # xksseg / xsseg
                return self._mapped(vaddr, store, 1)
            if vaddr >= 0xFFFFFFFFC0000000 and (kernel or vaddr < 0xFFFFFFFFE0000000):
                return self._mapped(vaddr, store, 1)  # cksseg, ckseg3 / csseg
        if kernel:
            if region == 2 and not (vaddr >> 32) & 0x7FFFFFF:  # xkphys (UM p.139)
                self.xlat_cached = 1 if (vaddr >> 59) & 7 != 2 else 0  # Table 5-5
                return vaddr & M32
            if vaddr >= 0xFFFFFFFF80000000:
                self.xlat_cached = self._kseg_cached(vaddr)
                return vaddr & 0x1FFFFFFF  # ckseg0, ckseg1
            if region == 3 and low < 0xFF80000000:  # xkseg
                return self._mapped(vaddr, store, 1)
        self._address_error(store, vaddr)
        return -1

    def _watch(self, paddr: int, store: int) -> bool:
        """The Watch exception (UM 6.4.17): a load (R) or store (W) to the physical
        doubleword WatchLo names, not while EXL is set ("postponed": read as not raised,
        HYPOTHESIS). True when it was raised; the access is then not made."""
        watch = self.cp0[WATCHLO]
        if watch & (1 if store else 2) and not (paddr ^ watch) & 0xFFFFFFF8:
            if not self.cp0[STATUS] & EXL and self.exc_code < 0:
                self.exc_code = EXC_WATCH
                return True
        return False

    # -- exception entry (UM 6.4, Figure 6-14 (a)) ----------------------------------------

    def _enter_exception(self, pc: int, in_slot: bool) -> None:
        """Take the exception ``exc_code`` raised by the instruction at ``pc`` (or the
        interrupt before it). EPC and Cause.BD are written only when EXL was clear (UM
        Figure 6-14: "EXL=1? Yes" skips them); Cause.CE holds the coprocessor of a
        Coprocessor Unusable exception and 0 for every other (TEST ROM: krom's Syscall and
        TLB pictures show CE cleared from the boot's 3); a TLB miss with EXL clear goes to
        the refill vector, +0x080 when the current mode addresses 64 bits (KX, SX or UX:
        UM 6.4.8, Table 6-3; TEST ROM: krom's TLB pictures, KX = 1 -> 0x80000080)."""
        cp0 = self.cp0
        code = self.exc_code
        self.exc_code = -1
        status = cp0[STATUS]
        cause = cp0[CAUSE] & ~(0x3000007C | BD) & M32
        offset = GENERAL
        if status & EXL:
            # BD kept with EPC (UM Figure 6-14; TEST ROM: krom's TLBReadMissNestedDelay
            # shows Cause 0x80000008 in the nested handler; MAME 0.285 clears it)
            cause |= cp0[CAUSE] & BD
        else:
            if in_slot:
                cp0[EPC] = (pc - 4) & M64
                cause |= BD
            else:
                cp0[EPC] = pc
            if self.exc_refill:
                kernel = not status & 0x18 or status & ERL
                ksu = status & 0x18
                wide = status & (KX if kernel else SX if ksu == 0x08 else UX)
                offset = XREFILL if wide else REFILL
        cp0[CAUSE] = cause | (self.exc_ce << 28) | (code << 2)
        cp0[STATUS] = status | EXL
        self.pc = (BASE_BOOT if status & BEV else BASE_NORMAL) + offset
        self.exc_refill = self.exc_ce = 0

    def _enter_error(self, pc: int, in_slot: bool, soft_reset: bool) -> None:
        """NMI and Soft Reset (UM 6.4.5-6.4.6): ErrorEPC takes the PC (the branch's when
        the instruction is in a delay slot, no BD; for Soft Reset only when ERL was
        clear), TS cleared (and RP on Soft Reset), ERL, SR and BEV set, the PC to the
        reset vector; every other register kept."""
        cp0 = self.cp0
        status = cp0[STATUS]
        if not (soft_reset and status & ERL):
            cp0[ERROREPC] = (pc - 4) & M64 if in_slot else pc
        status &= ~(TS | (RP if soft_reset else 0))
        cp0[STATUS] = status | ERL | SR | BEV
        self.pc = RESET_VECTOR
        self.delay_target = -1

    # -- what the board drives ------------------------------------------------------------

    def set_interrupt_pins(self, level: int) -> None:
        """The levels of the Int4-Int0 pins (bit n = Int n), shown in Cause.IP6-IP2 (UM
        6.3.6: IP6-IP2 latch the pins each cycle; level-sensitive, UM 6.4.18). On the N64
        the MI drives Int0 (n64brew, OBSERVED; board). The interrupt is taken at the next
        instruction boundary when Status allows it."""
        cause = self.cp0[CAUSE]
        self.cp0[CAUSE] = (cause & ~IP_PINS) | ((level & 0x1F) << 10)

    def nmi(self) -> None:
        """The NMI pin's falling edge (UM 6.4.6): taken at the next instruction boundary,
        whatever Status says. On the N64 the PIF raises it on the reset button (board)."""
        self.nmi_pending = 1

    # -- the timer -----------------------------------------------------------------------

    def _tick_count(self, ticks: int, start: int = -1) -> None:
        """Count advances ``ticks``; reaching Compare sets IP7 (UM 6.3.3-6.3.4). Given the
        step's ``start`` (rung 5), IP7 rises ``IP7_LAG`` half-PClocks after the increment
        that reached Compare, which may fall in a later step (``ip7_due``, the time it is
        due; 0: none); without it (a host bringing Count to a value) at once."""
        cp0 = self.cp0
        count = cp0[COUNT]
        cp0[COUNT] = (count + ticks) & M32
        due = self.ip7_due
        if due and due <= self.time:
            cp0[CAUSE] |= IP7
            self.ip7_due = 0
        before = (cp0[COMPARE] - count - 1) & M32  # increments before the matching one
        if before < ticks:
            if start < 0:
                cp0[CAUSE] |= IP7
                return
            # Count's increments come at the times t with (t - count_phase) % 4 == 0 (the
            # swallowed ones already skipped by the step: cpu.py)
            first = start + 1 + ((self.count_phase - start - 1) & 3)
            due = first + 4 * before + IP7_LAG
            if due <= self.time:
                cp0[CAUSE] |= IP7
            else:
                self.ip7_due = due


__all__ = ["CP0", "stored_pagemask"]
