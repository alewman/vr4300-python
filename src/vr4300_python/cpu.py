# SPDX-License-Identifier: MIT
"""The VR4300: registers, the step, the bus methods the handlers use, and snapshots.

Rung 0 (docs/status.md): the register file and its snapshot, reset as UM 6.4.4 says, the
decode and dispatch, the checks the figure's marks ask for, and the bus methods over the
SysAD protocol (``bus.py``) for the unmapped segments. Rung 1: the integer handlers
(``_arith.py`` ... ``_loadstore.py``), CP0 as a register file (``_cp0_read``,
``_cp0_write``), the LLAddr primitive, partial stores and ERET's return. Not yet:
exception entry and the TLB (rung 2), the FPU (rung 3), the caches and write buffer (rung
4), stall timing (rung 5). Where the step meets one of those it raises
``NotImplementedError`` naming the rung, rather than guess.

Time is counted in half-PClocks (decision 1). Every instruction costs one PCycle (two
half-PClocks) plus its bus requests' time: the base of the pipeline's model, with no
stalls yet (rung 5).
"""

from __future__ import annotations

from ._bits import M32, M64, sext32
from ._arith import Arith
from ._branch import Branch
from ._decode import Form, all_forms, decode
from ._fpu import Fpu
from ._loadstore import LoadStore
from ._logic import Logic
from ._muldiv import MulDiv
from ._shift import Shift
from ._system import System
from ._trap import Trap
from .bus import FETCH, LOAD, STORE, SysAD, sclocks_to_half_pclocks
from .state import ChipState

#: Cause.ExcCode values (UM Table 6-2, p.172; DOC).
EXC_ADEL, EXC_ADES, EXC_RI, EXC_CPU, EXC_FPE = 4, 5, 10, 11, 15

#: CP0 register numbers (UM Table 1-2, p.46).
CP0_RANDOM, CP0_STATUS, CP0_PRID, CP0_CONFIG, CP0_LLADDR = 1, 12, 15, 16, 17

# Status register fields (UM 6.3.5, Figures 6-5 and 6-6, p.165-166; DOC).
STATUS_IE, STATUS_EXL, STATUS_ERL = 1 << 0, 1 << 1, 1 << 2
STATUS_KSU_SHIFT = 3  # 2 bits: 00 kernel, 01 supervisor, 10 user
STATUS_UX, STATUS_SX, STATUS_KX = 1 << 5, 1 << 6, 1 << 7
STATUS_SR, STATUS_TS, STATUS_BEV = 1 << 20, 1 << 21, 1 << 22
STATUS_RP = 1 << 27
STATUS_CU_SHIFT = 28  # CU0-CU3, bits 28-31

#: The reset vector (UM 6.4.4, p.183): 0xBFC00000 in 32-bit mode, as a 64-bit address.
RESET_VECTOR = 0xFFFFFFFFBFC00000

#: Config.EC for each MasterClock:PClock ratio of the VR4300 (UM Figure 5-16, p.152; DOC).
#: 1:1.5 is the 100 MHz part's 111b, 1:4 the 133 MHz part's 110b.
CONFIG_EC = {1.5: 0b111, 2: 0b000, 3: 0b001, 4: 0b110}
#: Config bits 23-16 and 14-4 read as fixed patterns (UM Figure 5-16: 00000110b and
#: 11001000110b); BE is bit 15.
CONFIG_FIXED = (0b00000110 << 16) | (0b11001000110 << 4)
CONFIG_BE = 1 << 15

#: PRId and FCR0 of retail N64 units: PRId 0x0B22 on later units (0x0B10 on early ones),
#: FCR0 0x0B00 (n64brew: VR4300 > Revision Identifiers, pinned revision; OBSERVED by the
#: wiki's authors on retail units, tier 3). A machine-row parameter.
PRID_LATE, PRID_EARLY, FCR0_N64 = 0x0B22, 0x0B10, 0x0B00

KSEG0, KSEG1, KSEG2 = 0xFFFFFFFF80000000, 0xFFFFFFFFA0000000, 0xFFFFFFFFC0000000


def gate(form: Form, status: int) -> tuple[int, int]:
    """The exception the figure's marks and the coprocessor usability raise before
    ``form`` runs, as (ExcCode, coprocessor number), or (-1, 0) when it runs.

    - a coprocessor instruction (COPz, LWCz/SWCz/LDCz/SDCz, and CACHE's delta: "valid
      only ... with CP0 enabled") needs Status.CUz set; CP0 is also usable in Kernel mode
      (UM 6.3.5, CU: "CP0 is always usable when in Kernel mode"; CACHE p.402). DOC.
    - epsilon: reserved instruction in 32-bit User or Supervisor mode (Figure 16-1 key).
    - eta: unimplemented operation in 32-bit User or Supervisor mode (Figure 17-3 key),
      after the coprocessor check. DOC; the order of the checks is HYPOTHESIS (RF-stage
      exceptions CPU before RSVD, UM Figure 4-12 / cp0-tlb.md).
    """
    ksu = (status >> STATUS_KSU_SHIFT) & 3
    kernel = ksu == 0 or status & (STATUS_EXL | STATUS_ERL)
    z = _coprocessor(form)
    if z >= 0 and not (status >> (STATUS_CU_SHIFT + z)) & 1 and not (z == 0 and kernel):
        return EXC_CPU, z
    if "e" in form.marks or "h" in form.marks:
        wide = status & (STATUS_SX if ksu == 1 else STATUS_UX)
        if not kernel and not wide:
            return (EXC_RI if "e" in form.marks else EXC_FPE), 0
    return -1, 0


def _coprocessor(form: Form) -> int:
    if form.table.startswith("cop"):
        return int(form.table[3])
    if form.table == "cp0_function" or form.mnemonic == "CACHE":
        return 0
    if form.mnemonic[:3] in ("LWC", "SWC", "LDC", "SDC"):
        return int(form.mnemonic[3])
    return -1


class VR4300(Arith, Logic, Shift, MulDiv, Branch, Trap, LoadStore, System, Fpu):
    """The NEC VR4300 as the N64 uses it: big-endian, a SysAD bus, half-PClock time.

    ``bus`` answers the core's SysAD requests (``bus.SysAD``); ``ratio`` is the
    MasterClock:PClock ratio (1.5 on the N64); ``prid`` the PRId value (a revision row).
    """

    def __init__(self, bus: SysAD, *, ratio: float = 1.5, prid: int = PRID_LATE) -> None:
        self.bus = bus
        self.ratio = ratio
        self.prid = prid
        self.gpr = [0] * 32
        self.hi = self.lo = 0
        self.pc = 0
        self.delay_target = -1
        self.nullify = 0
        self.return_target = -1
        self.ll_bit = 0
        self.cp0 = [0] * 32
        self.fpr = [0] * 32
        self.fcr0 = FCR0_N64
        self.fcr31 = 0
        self.exc_code = -1
        self.time = 0
        self._handlers = {
            name: getattr(self, name)
            for name in {form.handler for form in all_forms() if form.handler}
            if hasattr(self, name)
        }
        self.reset(cold=True)

    # -- reset, snapshots --------------------------------------------------------------

    def reset(self, *, cold: bool = True) -> None:
        """The Cold Reset exception (UM 6.4.4, p.183; DOC): "the contents of all registers
        in the CPU are undefined" except Status (TS, SR, RP cleared; ERL, BEV set), Config
        (EP cleared; BE set; EC from the DivMode pins) and Random (31); the PC goes to the
        reset vector. The undefined registers are set to 0 here: HYPOTHESIS, no judge can
        see them (the PIF ROM's IPL1 writes what it uses). Soft reset (``cold=False``,
        UM 6.4.5: SR set, the rest as it was) is rung 2's."""
        if not cold:
            raise NotImplementedError("soft reset and NMI: rung 2")
        self.gpr[:] = [0] * 32
        self.hi = self.lo = 0
        self.delay_target = -1
        self.ll_bit = 0
        self.cp0[:] = [0] * 32
        self.cp0[CP0_STATUS] = STATUS_ERL | STATUS_BEV
        self.cp0[CP0_CONFIG] = (CONFIG_EC[self.ratio] << 28) | CONFIG_FIXED | CONFIG_BE
        self.cp0[CP0_RANDOM] = 31
        self.cp0[CP0_PRID] = self.prid
        self.fpr[:] = [0] * 32
        self.fcr31 = 0
        self.exc_code = -1
        self.pc = RESET_VECTOR

    def snapshot(self) -> ChipState:
        return ChipState(
            gpr=tuple(self.gpr), hi=self.hi, lo=self.lo, pc=self.pc,
            delay_target=self.delay_target, ll_bit=self.ll_bit, cp0=tuple(self.cp0),
            fpr=tuple(self.fpr), fcr0=self.fcr0, fcr31=self.fcr31, exc_code=self.exc_code,
            time=self.time,
        )  # fmt: skip

    def restore(self, state: ChipState) -> None:
        """Load ``state``; the chip then continues as the one it was taken from."""
        self.gpr[:] = state.gpr
        self.hi, self.lo, self.pc = state.hi, state.lo, state.pc
        self.delay_target, self.ll_bit = state.delay_target, state.ll_bit
        self.cp0[:] = state.cp0
        self.fpr[:] = state.fpr
        self.fcr0, self.fcr31 = state.fcr0, state.fcr31
        self.exc_code, self.time = state.exc_code, state.time

    # -- the step ----------------------------------------------------------------------

    def step(self) -> None:
        """Run one instruction: fetch, decode, the marks' checks, the handler, then the
        PC (the delay slot of a taken branch, or a likely branch's nullified slot)."""
        pc = self.pc
        op = self._fetch(pc)
        form = decode(op)
        target = self.delay_target
        self.delay_target = -1
        self.nullify = 0
        self.return_target = -1
        code, _z = gate(form, self.cp0[CP0_STATUS])
        if code >= 0:
            self._exception(code)
        else:
            handler = self._handlers.get(form.handler)
            if handler is None:
                raise NotImplementedError(
                    f"{form.mnemonic or form.marks} ({form.handler}): "
                    "its handler comes with a later rung"
                )
            handler(op)
        self.gpr[0] = 0  # r0 is hardwired to zero (UM 3.1): writes to it are discarded
        if self.exc_code >= 0:
            self._take_exception()
        if self.return_target >= 0:
            self.pc = self.return_target  # ERET: at once, no delay slot (UM p.434)
        elif self.nullify:
            self.pc = (pc + 8) & M64  # a likely branch not taken skips its delay slot
        elif target >= 0:
            self.pc = target
        else:
            self.pc = (pc + 4) & M64
        self.time += 2

    def _exception(self, code: int) -> None:
        """Raise exception ``code`` from a handler or a bus method; step() takes it after
        the handler returns (the handler runs to its end, docs/handler-subset.md)."""
        if self.exc_code < 0:
            self.exc_code = code

    def _take_exception(self) -> None:
        raise NotImplementedError(f"exception entry (ExcCode {self.exc_code}): rung 2")

    # -- CP0 as the handlers reach it (docs/handler-subset.md) --------------------------

    def _cp0_read(self, number: int) -> int:
        """CP0 register ``number`` as stored. Rung 1: a register file; rung 2 adds what
        a read does (Count, Random, the reserved-register latch, U16)."""
        return self.cp0[number]

    def _cp0_write(self, number: int, value: int) -> None:
        """Write CP0 register ``number``. Rung 1: a register file with no writable-bit
        masks or side effects (Compare clearing IP7, Status.KSU...): rung 2's."""
        self.cp0[number] = value & M64

    def _set_lladdr(self, vaddr: int) -> None:
        """LL/LLD: LLAddr takes bits 31-4 of the physical address (LL p.452; the
        ``>> 4`` is tier 3: nemu64-test ll_sc.rs, krom's LL_LLD_SC_SCD). No data access."""
        self.cp0[CP0_LLADDR] = self._translate(vaddr & M64) >> 4

    # -- addresses and the bus ---------------------------------------------------------

    def _translate(self, vaddr: int) -> int:
        """The physical address of ``vaddr`` in the unmapped kernel segments, kseg0 and
        kseg1 (UM 5.2.4, Kernel mode; DOC): physical = virtual - base. In 32-bit mode addresses are
        sign-extended 64-bit values (start-here.md). The mapped segments and xkphys come
        with the TLB (rung 2); kseg0's cache attribute (Config.K0) with the caches (rung 4):
        until then kseg0 is reached uncached."""
        if KSEG0 <= vaddr < KSEG2:
            return vaddr & 0x1FFFFFFF
        raise NotImplementedError(f"address {vaddr:#018x} is mapped (TLB: rung 2)")

    def _charge(self, sclocks: int) -> None:
        self.time += sclocks_to_half_pclocks(sclocks, self.ratio)

    def _fetch(self, vaddr: int) -> int:
        if vaddr & 3:
            raise NotImplementedError("instruction address error: rung 2")
        value, sclocks = self.bus.read(self._translate(vaddr), 4, FETCH)
        self._charge(sclocks)
        return value

    def _read(self, vaddr: int, size: int) -> int:
        vaddr &= M64
        if vaddr & (size - 1):
            self._exception(EXC_ADEL)
            return 0
        paddr = self._translate(vaddr)
        if size == 8:  # an uncached doubleword is a 2-word block (UM Table 12-5)
            (high, low), sclocks = self.bus.block_read(paddr, 2, LOAD)
            value = (high << 32) | low
        else:
            value, sclocks = self.bus.read(paddr, size, LOAD)
        self._charge(sclocks)
        return value

    def _write(self, vaddr: int, size: int, value: int) -> None:
        vaddr &= M64
        if vaddr & (size - 1):
            self._exception(EXC_ADES)
            return
        paddr = self._translate(vaddr)
        if size == 8:
            sclocks = self.bus.block_write(paddr, ((value >> 32) & M32, value & M32), STORE)
        else:
            sclocks = self.bus.write(paddr, size, value & ((1 << (8 * size)) - 1), STORE)
        self._charge(sclocks)

    # The bus methods a handler may call (docs/handler-subset.md): one data access each,
    # zero-extended reads, writes masked to their width. A misaligned address raises
    # Address Error (AdEL/AdES) and makes no access; the read gives 0.

    def _read8(self, vaddr: int) -> int:
        return self._read(vaddr, 1)

    def _read16(self, vaddr: int) -> int:
        return self._read(vaddr, 2)

    def _read32(self, vaddr: int) -> int:
        return self._read(vaddr, 4)

    def _read64(self, vaddr: int) -> int:
        return self._read(vaddr, 8)

    def _write8(self, vaddr: int, value: int) -> None:
        self._write(vaddr, 1, value)

    def _write16(self, vaddr: int, value: int) -> None:
        self._write(vaddr, 2, value)

    def _write32(self, vaddr: int, value: int) -> None:
        self._write(vaddr, 4, value)

    def _write64(self, vaddr: int, value: int) -> None:
        self._write(vaddr, 8, value)

    def _write_part(self, vaddr: int, size: int, value: int) -> None:
        """SWL/SWR/SDL/SDR: store the low ``size`` bytes of ``value`` at ``vaddr``, a run
        that stays inside one aligned doubleword (the handler guarantees it). One data
        access; no Address Error for alignment. A run inside one word is one single
        write of 1-4 bytes (UM Table 12-9); a run across both words of the doubleword is
        two single writes, high word first: HYPOTHESIS (UM chapter 12 names no 5-7 byte
        transfer; the D-cache, rung 4, takes these stores on cached addresses)."""
        vaddr &= M64
        paddr = self._translate(vaddr)
        first = 4 - (paddr & 3)
        if size > first:
            rest = size - first
            sclocks = self.bus.write(
                paddr, first, (value >> (8 * rest)) & ((1 << (8 * first)) - 1), STORE
            )
            sclocks += self.bus.write(paddr + first, rest, value & ((1 << (8 * rest)) - 1), STORE)
        else:
            sclocks = self.bus.write(paddr, size, value & ((1 << (8 * size)) - 1), STORE)
        self._charge(sclocks)

    # -- conveniences for tests and hosts ----------------------------------------------

    def set_pc(self, address: int) -> None:
        """Jump to a 32-bit address (sign-extended, as 32-bit mode keeps it)."""
        self.pc = sext32(address)


__all__ = ["VR4300", "gate"]
