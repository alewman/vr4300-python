# SPDX-License-Identifier: MIT
"""Load and store handlers: aligned, unaligned (left/right), and linked (rung 1).

UM chapter 16 (tier 2, DOC). The N64 runs big-endian (BigEndianCPU = 1, the BE pin), so
the byte at the lowest address is the most significant. An address is the base register
plus the sign-extended 16-bit offset, 64 bits wide.

- **Aligned loads and stores** go through the bus methods, which raise Address Error
  (AdEL/AdES) on a misaligned address and make no access (docs/handler-subset.md).
  Loads sign-extend (LB, LH, LW, LL) or zero-extend (LBU, LHU, LWU).
- **LWL/LWR/LDL/LDR** read the aligned word or doubleword that holds the addressed byte
  (one access, docs/handler-subset.md) and merge the bytes the manual's tables give into
  rt (LWL p.463, LWR p.466, LDL p.446, LDR p.449). They never raise Address Error for
  alignment. LWL, and LWR when it loads the whole word, sign-extend the merged word from
  bit 31 as the 64-bit Operation says. LWR's table marks the upper half "not affected (in
  32-bit mode)" where bit 31 is not loaded (p.466): this core keeps bits 63-32 there
  (TEST ROM: nemu64-test rdram "LWR"; decision 40, era3-28; until then it sign-extended,
  a HYPOTHESIS).
- **SWL/SWR/SDL/SDR** store only the bytes the manual's tables name: a run of 1-4 (or
  1-8) contiguous bytes inside the aligned word (doubleword), through ``_write_part``
  (one access). How an uncached partial doubleword crosses SysAD is HYPOTHESIS (two
  single writes when it spans both words, cpu.py); the caches (rung 4) change it.
- **LL/LLD** set the LLbit and load CP0 LLAddr with the physical address (LL p.452: "the
  specified physical address of the memory is stored to the LLAddr register"); LLAddr
  holds bits 31-4 of it (``_set_lladdr``: nemu64-test ll_sc.rs expects ``paddr >> 4``,
  and krom's LL_LLD_SC_SCD prints 0x3C0 for its line at 0x3C00; tier 3). **SC/SCD** store
  only while the LLbit is set and write it to rt (SC p.487); they gate on the LLbit alone,
  never on LLAddr (nemu64-test ``SCIgnoresLLAddr``, tier 3). The LLbit is cleared by ERET
  (_system.py) and, on the VR4300, by nothing else this core models: a successful SC
  leaves it set (HYPOTHESIS: the manual's Operation does not clear it).

A load that raises Address Error still writes rt with the bus method's 0 here: the
exception is taken by rung 2, which must keep rt unchanged then (an open item of rung 2).

Every handler keeps to docs/handler-subset.md (checked by tests/test_handler_subset.py).
"""

from ._bits import M32, M64, sext8, sext16, sext32

#: Cause.ExcCode of Address Error on a store (UM Table 6-2, p.172; DOC).
EXC_ADES = 5


def address(base, op):
    """The base register's value plus the sign-extended offset (every load and store,
    e.g. LB p.439)."""
    return (base + sext16(op)) & M64


class LoadStore:
    """Handlers of the ``loadstore`` family (scripts/gen_decode.py ``FAMILY_OF``)."""

    # -- aligned loads -------------------------------------------------------------------

    def _op_lb(self, op):
        """LB rt, offset(base) (UM p.439): a byte, sign-extended."""
        gpr = self.gpr
        gpr[(op >> 16) & 31] = sext8(self._read8(address(gpr[(op >> 21) & 31], op)))

    def _op_lbu(self, op):
        """LBU rt, offset(base) (UM p.440): a byte, zero-extended."""
        gpr = self.gpr
        gpr[(op >> 16) & 31] = self._read8(address(gpr[(op >> 21) & 31], op))

    def _op_lh(self, op):
        """LH rt, offset(base) (UM p.450): a halfword, sign-extended."""
        gpr = self.gpr
        gpr[(op >> 16) & 31] = sext16(self._read16(address(gpr[(op >> 21) & 31], op)))

    def _op_lhu(self, op):
        """LHU rt, offset(base) (UM p.451): a halfword, zero-extended."""
        gpr = self.gpr
        gpr[(op >> 16) & 31] = self._read16(address(gpr[(op >> 21) & 31], op))

    def _op_lw(self, op):
        """LW rt, offset(base) (UM p.458): a word, sign-extended."""
        gpr = self.gpr
        gpr[(op >> 16) & 31] = sext32(self._read32(address(gpr[(op >> 21) & 31], op)))

    def _op_lwu(self, op):
        """LWU rt, offset(base) (UM p.467): a word, zero-extended."""
        gpr = self.gpr
        gpr[(op >> 16) & 31] = self._read32(address(gpr[(op >> 21) & 31], op))

    def _op_ld(self, op):
        """LD rt, offset(base) (UM p.441): a doubleword."""
        gpr = self.gpr
        gpr[(op >> 16) & 31] = self._read64(address(gpr[(op >> 21) & 31], op))

    # -- aligned stores ------------------------------------------------------------------

    def _op_sb(self, op):
        """SB rt, offset(base) (UM p.486): bits 7-0 of rt."""
        gpr = self.gpr
        self._write8(address(gpr[(op >> 21) & 31], op), gpr[(op >> 16) & 31])

    def _op_sh(self, op):
        """SH rt, offset(base) (UM p.501): bits 15-0 of rt."""
        gpr = self.gpr
        self._write16(address(gpr[(op >> 21) & 31], op), gpr[(op >> 16) & 31])

    def _op_sw(self, op):
        """SW rt, offset(base) (UM p.515): bits 31-0 of rt."""
        gpr = self.gpr
        self._write32(address(gpr[(op >> 21) & 31], op), gpr[(op >> 16) & 31])

    def _op_sd(self, op):
        """SD rt, offset(base) (UM p.491): all of rt."""
        gpr = self.gpr
        self._write64(address(gpr[(op >> 21) & 31], op), gpr[(op >> 16) & 31])

    # -- unaligned loads: merge the aligned word's bytes into rt --------------------------

    def _op_lwl(self, op):
        """LWL rt, offset(base) (UM p.461): the bytes from the address to the word's end
        go to the high-order end of rt's bits 31-0; the rest is kept (table p.463)."""
        gpr = self.gpr
        rt = (op >> 16) & 31
        vaddr = address(gpr[(op >> 21) & 31], op)
        shift = (vaddr & 3) << 3
        word = self._read32(vaddr & 0xFFFFFFFFFFFFFFFC)
        gpr[rt] = sext32((word << shift) | (gpr[rt] & ((1 << shift) - 1)))

    def _op_lwr(self, op):
        """LWR rt, offset(base) (UM p.464): the bytes from the word's start to the address
        go to the low-order end of rt's bits 31-0; the rest is kept (table p.466)."""
        gpr = self.gpr
        rt = (op >> 16) & 31
        vaddr = address(gpr[(op >> 21) & 31], op)
        shift = (3 - (vaddr & 3)) << 3
        word = self._read32(vaddr & 0xFFFFFFFFFFFFFFFC)
        if shift:
            # Part of a word: bits 63-32 of rt are not affected, as the table says (p.466;
            # TEST ROM: nemu64-test 9a8b9f7 rdram "LWR" offsets 0-2 keep 0xFEDCBA98 above;
            # decision 40, era3-28. It was a HYPOTHESIS that they were sign-extended.)
            gpr[rt] = (gpr[rt] & ~(M32 >> shift) & M64) | (word >> shift)
        else:
            gpr[rt] = sext32(word)  # the whole word: sign-extended (TEST ROM: offset 3)

    def _op_ldl(self, op):
        """LDL rt, offset(base) (UM p.444): as LWL on the aligned doubleword (table
        p.446)."""
        gpr = self.gpr
        rt = (op >> 16) & 31
        vaddr = address(gpr[(op >> 21) & 31], op)
        shift = (vaddr & 7) << 3
        dword = self._read64(vaddr & 0xFFFFFFFFFFFFFFF8)
        gpr[rt] = ((dword << shift) | (gpr[rt] & ((1 << shift) - 1))) & M64

    def _op_ldr(self, op):
        """LDR rt, offset(base) (UM p.447): as LWR on the aligned doubleword (table
        p.449)."""
        gpr = self.gpr
        rt = (op >> 16) & 31
        vaddr = address(gpr[(op >> 21) & 31], op)
        shift = (7 - (vaddr & 7)) << 3
        dword = self._read64(vaddr & 0xFFFFFFFFFFFFFFF8)
        gpr[rt] = (gpr[rt] & ~(M64 >> shift) & M64) | (dword >> shift)

    # -- unaligned stores: only the named bytes ------------------------------------------

    def _op_swl(self, op):
        """SWL rt, offset(base) (UM p.518): the high-order bytes of rt's bits 31-0, from
        the address to the end of its word."""
        gpr = self.gpr
        vaddr = address(gpr[(op >> 21) & 31], op)
        shift = (vaddr & 3) << 3
        self._write_part(vaddr, 4 - (vaddr & 3), (gpr[(op >> 16) & 31] & M32) >> shift)

    def _op_swr(self, op):
        """SWR rt, offset(base) (UM p.521): the low-order bytes of rt, from the word's
        start to the address."""
        gpr = self.gpr
        vaddr = address(gpr[(op >> 21) & 31], op)
        self._write_part(vaddr, (vaddr & 3) + 1, gpr[(op >> 16) & 31], 1)

    def _op_sdl(self, op):
        """SDL rt, offset(base) (UM p.495): as SWL on the aligned doubleword."""
        gpr = self.gpr
        vaddr = address(gpr[(op >> 21) & 31], op)
        shift = (vaddr & 7) << 3
        self._write_part(vaddr, 8 - (vaddr & 7), gpr[(op >> 16) & 31] >> shift)

    def _op_sdr(self, op):
        """SDR rt, offset(base) (UM p.498): as SWR on the aligned doubleword."""
        gpr = self.gpr
        vaddr = address(gpr[(op >> 21) & 31], op)
        self._write_part(vaddr, (vaddr & 7) + 1, gpr[(op >> 16) & 31], 1)

    # -- linked loads and conditional stores ---------------------------------------------

    def _op_ll(self, op):
        """LL rt, offset(base) (UM p.452): LW, and the LLbit set, LLAddr loaded."""
        gpr = self.gpr
        vaddr = address(gpr[(op >> 21) & 31], op)
        gpr[(op >> 16) & 31] = sext32(self._read32(vaddr))
        self._set_lladdr(vaddr)
        self.ll_bit = 1

    def _op_lld(self, op):
        """LLD rt, offset(base) (UM p.454): LD, and the LLbit set, LLAddr loaded."""
        gpr = self.gpr
        vaddr = address(gpr[(op >> 21) & 31], op)
        gpr[(op >> 16) & 31] = self._read64(vaddr)
        self._set_lladdr(vaddr)
        self.ll_bit = 1

    def _op_sc(self, op):
        """SC rt, offset(base) (UM p.487): SW only while the LLbit is set; rt = LLbit.
        A misaligned address raises Address Error even when the store fails ("the
        exception takes precedence")."""
        gpr = self.gpr
        rt = (op >> 16) & 31
        vaddr = address(gpr[(op >> 21) & 31], op)
        if self.ll_bit:
            self._write32(vaddr, gpr[rt])
        elif vaddr & 3:
            self._exception(EXC_ADES)
        gpr[rt] = self.ll_bit

    def _op_scd(self, op):
        """SCD rt, offset(base) (UM p.489): SD only while the LLbit is set; rt = LLbit."""
        gpr = self.gpr
        rt = (op >> 16) & 31
        vaddr = address(gpr[(op >> 21) & 31], op)
        if self.ll_bit:
            self._write64(vaddr, gpr[rt])
        elif vaddr & 7:
            self._exception(EXC_ADES)
        gpr[rt] = self.ll_bit
