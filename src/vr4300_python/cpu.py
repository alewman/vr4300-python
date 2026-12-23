# SPDX-License-Identifier: MIT
"""The VR4300: registers, the step, the bus methods the handlers use, and snapshots.

Rung 0 (docs/status.md): the register file and its snapshot, reset as UM 6.4.4 says, the
decode and dispatch, the checks the figure's marks ask for, and the bus methods over the
SysAD protocol (``bus.py``). Rung 1: the integer handlers (``_arith.py`` ...
``_loadstore.py``), the LLAddr primitive, partial stores and ERET's return. Rung 2: CP0's
registers, the TLB and translation, exception entry, interrupts, NMI and soft reset
(``cp0.py``), and the step that takes them. Rung 3: the FPU (``_fpu.py`` over the
integer soft-float ``_softfloat.py``). Rung 4: the I-cache, the D-cache, the write buffer
and the CACHE instruction (``cache.py``), reached from the bus methods below. Rung 5:
the pipeline's time (``pipeline.py``). Where the step meets something later it raises
``NotImplementedError`` naming the rung, rather than guess.

Time is counted in half-PClocks (decision 1). Every instruction costs one PCycle (two
half-PClocks) plus what its fetch and data access cost: nothing more on a cache hit, a
miss's stall (UM Tables 11-1, 11-2), an uncached read's bus time, and a stall when the
write buffer is full or must drain before a read (cache.py); and, from rung 5, the
interlocks and latencies of UM 4.6 as stall rules (pipeline.py: the load and FPU
interlocks, the multicycle instructions, the FPU's times, a nullified slot's PCycle, an
exception's entry).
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
from .bus import FETCH, LOAD, STORE, SysAD, drive, sclocks_to_half_pclocks
from .cache import Caches
from .cp0 import CP0
from .pipeline import FPU_TIMED, Pipeline, fpu_cycles
from .state import ChipState

#: Cause.ExcCode values (UM Table 6-2, p.172; DOC).
EXC_INT, EXC_ADEL, EXC_ADES, EXC_RI, EXC_CPU, EXC_FPE = 0, 4, 5, 10, 11, 15

#: CP0 register numbers (UM Table 1-2, p.46).
CP0_RANDOM, CP0_WIRED, CP0_STATUS, CP0_CAUSE = 1, 6, 12, 13
CP0_PRID, CP0_CONFIG, CP0_LLADDR, CP0_WATCHLO = 15, 16, 17, 18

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


class VR4300(
    Arith, Logic, Shift, MulDiv, Branch, Trap, LoadStore, System, Fpu, CP0, Caches, Pipeline
):
    """The NEC VR4300 as the N64 uses it: big-endian, a SysAD bus, half-PClock time.

    ``bus`` answers the core's SysAD requests (``bus.SysAD``); ``ratio`` is the
    MasterClock:PClock ratio (1.5 on the N64); ``prid`` the PRId value (a revision row).
    The board drives the interrupt pins (``set_interrupt_pins``), NMI (``nmi``) and the
    resets (``reset``): cp0.py.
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
        self.next_pc = 0
        self.ll_bit = 0
        self.cp0 = [0] * 32
        self.cp0_latch = 0
        self.tlb = [0] * 160
        self.nmi_pending = 0
        self.fpr = [0] * 32
        self.fcr0 = FCR0_N64
        self.fcr31 = 0
        self.cop2_latch = 0
        self.exc_code = -1
        self.exc_refill = 0
        self.exc_ce = 0
        self.random_reset = 0
        self.xlat_cached = 0
        self.time = 0
        self._caches_power_on()
        self._pipeline_power_on()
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
        reset vector. The undefined registers (and the TLB) are set to 0 here: HYPOTHESIS,
        no judge sees them on a cold boot (krom's pictures show the state a launcher left,
        validation.md). ``cold=False`` is the Soft Reset exception (UM 6.4.5): at once,
        every register kept but ErrorEPC (when ERL was clear) and Status's TS, RP, ERL, SR
        and BEV (cp0.py ``_enter_error``). Neither reset touches the caches (UM 11.4,
        p.283: "Neither a cold reset nor a soft reset makes the state of a cache invalid";
        cache.py)."""
        if not cold:
            self._enter_error(self.pc, self.delay_target >= 0, True)
            self.nmi_pending = 0
            return
        self.gpr[:] = [0] * 32
        self.hi = self.lo = 0
        self.delay_target = -1
        self.ll_bit = 0
        self.cp0[:] = [0] * 32
        self.cp0[CP0_STATUS] = STATUS_ERL | STATUS_BEV
        self.cp0[CP0_CONFIG] = (CONFIG_EC[self.ratio] << 28) | CONFIG_FIXED | CONFIG_BE
        self.cp0[CP0_RANDOM] = 31
        self.random_reset = 0
        self.cp0[CP0_PRID] = self.prid
        self.cp0_latch = 0
        self.tlb[:] = [0] * 160
        self.nmi_pending = 0
        self.fpr[:] = [0] * 32
        self.fcr31 = 0
        self.cop2_latch = 0  # HYPOTHESIS: its power-on value is unknown (no judge reads it)
        self.exc_code = -1
        self.exc_refill = self.exc_ce = 0
        self.load_dest = 0
        self.fpu_dest = -1
        self.count_phase = 0  # HYPOTHESIS: no judge sees Count's phase before a write to it
        self.ip7_due = 0
        self.pc = RESET_VECTOR

    def snapshot(self) -> ChipState:
        return ChipState(
            gpr=tuple(self.gpr), hi=self.hi, lo=self.lo, pc=self.pc,
            delay_target=self.delay_target, ll_bit=self.ll_bit, cp0=tuple(self.cp0),
            cp0_latch=self.cp0_latch, tlb=tuple(self.tlb), nmi_pending=self.nmi_pending,
            fpr=tuple(self.fpr), fcr0=self.fcr0, fcr31=self.fcr31,
            cop2_latch=self.cop2_latch, exc_code=self.exc_code, random_reset=self.random_reset,
            icache_ptag=tuple(self.icache_ptag), icache_valid=tuple(self.icache_valid),
            icache_data=tuple(self.icache_data), dcache_ptag=tuple(self.dcache_ptag),
            dcache_valid=tuple(self.dcache_valid), dcache_dirty=tuple(self.dcache_dirty),
            dcache_data=tuple(self.dcache_data), write_buffer=tuple(self.write_buffer),
            load_dest=self.load_dest, fpu_dest=self.fpu_dest, count_phase=self.count_phase,
            ip7_due=self.ip7_due,
            time=self.time,
        )  # fmt: skip

    def restore(self, state: ChipState) -> None:
        """Load ``state``; the chip then continues as the one it was taken from."""
        self.gpr[:] = state.gpr
        self.hi, self.lo, self.pc = state.hi, state.lo, state.pc
        self.delay_target, self.ll_bit = state.delay_target, state.ll_bit
        self.cp0[:] = state.cp0
        self.cp0_latch = state.cp0_latch
        self.tlb[:] = state.tlb
        self.nmi_pending = state.nmi_pending
        self.fpr[:] = state.fpr
        self.fcr0, self.fcr31 = state.fcr0, state.fcr31
        self.cop2_latch = state.cop2_latch
        self.random_reset = state.random_reset
        self.icache_ptag[:], self.icache_valid[:] = state.icache_ptag, state.icache_valid
        self.icache_data[:] = state.icache_data
        self.dcache_ptag[:], self.dcache_valid[:] = state.dcache_ptag, state.dcache_valid
        self.dcache_dirty[:], self.dcache_data[:] = state.dcache_dirty, bytes(state.dcache_data)
        self.write_buffer[:] = state.write_buffer
        self.load_dest, self.count_phase = state.load_dest, state.count_phase
        self.ip7_due, self.fpu_dest = state.ip7_due, state.fpu_dest
        self.exc_code, self.time = state.exc_code, state.time

    # -- the step ----------------------------------------------------------------------

    def step(self) -> None:
        """Run one instruction: at its boundary an NMI or an enabled interrupt is taken
        instead (UM 6.4.6, 6.4.18); else fetch, decode, the marks' checks, the handler,
        then an exception it raised (cp0.py) or the PC (the delay slot of a taken branch,
        or a likely branch's nullified slot); then the clocks: Random steps (TEST ROM:
        nemu64-test cop0 ``RandomDecrement``, once per instruction, from 31 down to Wired),
        and goes to 31 at the end of the instruction after an MTC0 to Wired (cp0.py
        ``random_reset``); Count advances one every two PClocks (UM 6.3.3)."""
        pc = self.pc
        target = self.delay_target
        cp0 = self.cp0
        status = cp0[CP0_STATUS]
        if self.nmi_pending:
            self.nmi_pending = 0
            self._enter_error(pc, target >= 0, False)
            return
        if cp0[CP0_CAUSE] & status & 0xFF00 and status & 7 == STATUS_IE:
            # Interrupt Enable: IE set, EXL and ERL clear, the IP bit's IM set (UM p.168).
            # The instruction at pc does not run; EPC points at it. No time is charged.
            self.exc_code = EXC_INT
            self.delay_target = -1
            self._enter_exception(pc, target >= 0)
            return
        start = self.time
        # the address of the instruction after this one in execution order (what a link, a
        # branch and a fall-through count from: _branch.py; TEST ROM, decisions 39 and 63)
        self.next_pc = target if target >= 0 else (pc + 4) & M64
        self.delay_target = -1
        self.nullify = 0
        self.return_target = -1
        op = self._fetch(pc)
        gpr = self.gpr
        rt = (op >> 16) & 31
        kept, ll_bit = gpr[rt], self.ll_bit
        fpr = self.fpr
        fpr_even, fpr_odd = fpr[rt & 30], fpr[rt | 1]
        extra = producer = fpu = 0
        form = None
        if self.exc_code < 0:
            form = decode(op)
            code, z = gate(form, status)
            if code >= 0:
                self.exc_ce = z if code == EXC_CPU else 0
                self._exception(code)
            else:
                handler = self._handlers.get(form.handler)
                if handler is None:
                    raise NotImplementedError(
                        f"{form.mnemonic or form.marks} ({form.handler}): "
                        "its handler comes with a later rung"
                    )
                # the load interlock stalls the instruction in EX, before its data access
                # (UM 4.6.5; pipeline.py)
                self.time += self._interlock(form, op)
                extra, _, producer, fpu = self._timing[form]
                if fpu == FPU_TIMED:
                    # the FPU's time depends on its operands (pipeline.py): read them first,
                    # fd may be one of them
                    fs_bits, ft_bits = fpr[self._fs(op)], fpr[rt]
                    handler(op)
                    extra = 2 * (fpu_cycles(form.mnemonic, fs_bits, ft_bits, self.fcr31) - 1)
                else:
                    handler(op)
        self.load_dest = 0
        self.fpu_dest = -1
        if self.exc_code >= 0:
            # An instruction that raises an exception completes no register write: a load
            # that raises Address Error (or a TLB exception) leaves rt as it was (UM 6.4:
            # the instruction "caused the exception" and is restarted at EPC). The handlers
            # run to their end (docs/handler-subset.md), so the step puts rt back; rt is
            # the only register an excepting instruction writes (loads, SC, LWL/LWR, and
            # the FPU register of LWC1/LDC1; an FPU operation that traps writes nothing,
            # _fpu.py). LL's
            # LLbit is put back too (HYPOTHESIS: no judge we hold reads it after a fault).
            gpr[rt] = kept
            self.ll_bit = ll_bit
            gpr[0] = 0
            # LWC1/LDC1 load into an FPU register named by rt (both halves of its FR = 0
            # pair, cp. _fpu.py); a faulting one leaves it as it was, as a GPR load does.
            fpr[rt & 30], fpr[rt | 1] = fpr_even, fpr_odd
            if fpu:
                self.time += extra  # an FPU operation runs its time before it traps
            self.time += self._exception_cost()  # the aborted pipeline (pipeline.py)
            self._enter_exception(pc, target >= 0)
        else:
            gpr[0] = 0  # r0 is hardwired to zero (UM 3.1): writes to it are discarded
            # the multicycle instructions stall the whole pipeline (pipeline.py)
            self.time += extra
            if producer:
                self.load_dest = rt  # 0 for a load into r0: no interlock (pipeline.py)
            elif fpu == FPU_TIMED and form.mnemonic[:2] != "C.":
                self.fpu_dest = (op >> 6) & 31  # fd: the FPU's interlock (pipeline.py)
            if self.return_target >= 0:
                self.pc = self.return_target  # ERET: at once, no delay slot (UM p.434)
            elif self.nullify:
                # a likely branch not taken skips its delay slot: the instruction after it
                # in execution order (pc + 4, or an enclosing jump's target: decision 63)
                self.pc = (self.next_pc + 4) & M64
                self.time += 2  # ... and still spends its PCycle (pipeline.py)
            elif target >= 0:
                self.pc = target
            else:
                self.pc = (pc + 4) & M64
        self.time += 2
        random = cp0[CP0_RANDOM]
        random = 31 if random == cp0[CP0_WIRED] else (random - 1) & 63
        if self.random_reset:
            self.random_reset -= 1
            if not self.random_reset:
                random = 31
        cp0[CP0_RANDOM] = random
        # Count advances every second PClock from its phase (pipeline.py); IP7 rises
        # IP7_LAG half-PClocks after Count reaches Compare (cp0.py). The first increments
        # after a write to Count are swallowed (count_phase's bits above 1-0, decision 62):
        # the step's first ones, so the rest start that many divide-by-two periods later
        phase = self.count_phase
        ticks = ((self.time - phase) >> 2) - ((start - phase) >> 2)
        if ticks and phase > 3:
            held = phase >> 2
            if held > ticks:
                held = ticks
            ticks -= held
            start += 4 * held
            self.count_phase = phase - 4 * held
        if ticks or self.ip7_due:
            self._tick_count(ticks, start)

    def _exception(self, code: int) -> None:
        """Raise exception ``code`` from a handler or a bus method; step() takes it after
        the handler returns (the handler runs to its end, docs/handler-subset.md). The
        first raised wins: UM 6.4.3's order is the order the step checks in (fetch, the
        marks' checks, the handler's own, its data access)."""
        if self.exc_code < 0:
            self.exc_code = code

    def _cop_reserved(self, z: int) -> None:
        """Reserved Instruction raised by coprocessor ``z``'s instruction, with Cause.CE =
        ``z``: nemu64-test 9a8b9f7 ``cop_unusable`` ("Illegal COP2 instructions (while
        enabled) fire RI, with cop-index = 2"; DCFC2 and DCTC2 with CU2 set; TEST ROM).
        A control primitive for the system family (docs/handler-subset.md)."""
        if self.exc_code < 0:
            self.exc_code = EXC_RI
            self.exc_ce = z

    def _fr(self) -> int:
        """Status.FR (bit 26: UM 6.3.5, Figure 6-5; DOC): 1 when the FPU has 32 registers
        of 64 bits, 0 for the R4000 pairing (_fpu.py). A read-only view of CP0 for the FPU
        family (docs/handler-subset.md)."""
        return (self.cp0[CP0_STATUS] >> 26) & 1

    def _set_lladdr(self, vaddr: int) -> None:
        """LL/LLD: LLAddr takes bits 31-4 of the physical address (LL p.452; the
        ``>> 4`` is tier 3: nemu64-test ll_sc.rs, krom's LL_LLD_SC_SCD). No data access;
        nothing when the load raised an exception."""
        if self.exc_code < 0:
            paddr = self._translate(vaddr & M64)
            if paddr >= 0:
                self.cp0[CP0_LLADDR] = paddr >> 4

    # -- the bus -----------------------------------------------------------------------

    def _half_pclocks(self, sclocks: int) -> int:
        return sclocks_to_half_pclocks(sclocks, self.ratio)

    def _charge(self, sclocks: int) -> None:
        self.time += sclocks_to_half_pclocks(sclocks, self.ratio)

    def _fetch(self, vaddr: int) -> int:
        """The instruction word at ``vaddr``, or 0 with Address Error (a misaligned PC,
        AdEL with BadVAddr = PC: UM 6.4.7) or a TLB exception raised. A cached address
        is fetched through the I-cache (cache.py); an uncached one is a single read, after
        the write buffer has drained."""
        if vaddr & 3:
            self._address_error(0, vaddr)
            return 0
        paddr = self._translate(vaddr)
        if paddr < 0:
            return 0
        if self.xlat_cached:
            return self._icache_fetch(vaddr, paddr)
        return self._uncached_read(paddr, 4, FETCH)

    def _read(self, vaddr: int, size: int) -> int:
        vaddr &= M64
        if vaddr & (size - 1):
            self._address_error(0, vaddr)
            return 0
        paddr = self._translate(vaddr)
        if paddr < 0 or (self.cp0[CP0_WATCHLO] & 3 and self._watch(paddr, 0)):
            return 0
        if self.xlat_cached:
            return self._dcache_read(vaddr, paddr, size)
        return self._uncached_read(paddr, size, LOAD)

    def _write(self, vaddr: int, size: int, value: int) -> None:
        vaddr &= M64
        if vaddr & (size - 1):
            self._address_error(1, vaddr)
            return
        paddr = self._translate(vaddr, 1)
        if paddr < 0 or (self.cp0[CP0_WATCHLO] & 3 and self._watch(paddr, 1)):
            return
        if self.xlat_cached:
            self._dcache_write(vaddr, paddr, size, value)
            return
        if size == 8:
            sclocks = self.bus.block_write(paddr, ((value >> 32) & M32, value & M32), STORE)
        else:
            sclocks = self.bus.write(
                paddr, size, value & ((1 << (8 * size)) - 1), STORE, drive(value, paddr, size)
            )
        self._buffered(sclocks)  # an uncached store goes through the write buffer

    # The bus methods a handler may call (docs/handler-subset.md): one data access each,
    # zero-extended reads, writes masked to their width. A misaligned address raises
    # Address Error (AdEL/AdES), a mapped one may raise a TLB exception, and neither makes
    # an access; the read gives 0 (and the step keeps rt as it was).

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

    def _write_part(self, vaddr: int, size: int, value: int, ending: int = 0) -> None:
        """SWL/SWR/SDL/SDR: store the low ``size`` bytes of ``value`` at ``vaddr``, a run
        that stays inside one aligned doubleword (the handler guarantees it); with
        ``ending`` set (SWR, SDR) the run is the ``size`` bytes that end at ``vaddr``. The
        instruction's own address is the one translated, so a TLB exception's BadVAddr
        is it, not the run's start (TEST ROM: nemu64-test 9a8b9f7 tlb "Store misaligned
        after 4k page, expect TLBS": SWR at page + 1, BadVAddr page + 1; era3-28). One
        data access; no Address Error for alignment (a TLB exception may be raised). A run
        inside one word is one single write of 1-4 bytes (UM Table 12-9); a run across
        both words of the doubleword is two single writes, high word first: HYPOTHESIS
        (UM chapter 12 names no 5-7 byte transfer). On a cached address the run is written
        into its D-cache line (rung 4: a doubleword never crosses a 16-byte line)."""
        vaddr &= M64
        paddr = self._translate(vaddr, 1)
        if paddr < 0:
            return
        if ending:
            paddr -= size - 1  # the run's first byte, in the same word or doubleword
            vaddr -= size - 1
        if self.cp0[CP0_WATCHLO] & 3 and self._watch(paddr, 1):
            return
        if self.xlat_cached:
            self._dcache_write(vaddr, paddr, size, value)
            return
        first = 4 - (paddr & 3)
        bus = self.bus
        if size > first:
            rest = size - first
            high = value >> (8 * rest)
            sclocks = bus.write(
                paddr, first, high & ((1 << (8 * first)) - 1), STORE, drive(high, paddr, first)
            )
            sclocks += bus.write(
                paddr + first, rest, value & ((1 << (8 * rest)) - 1), STORE,
                drive(value, paddr + first, rest),
            )  # fmt: skip
        else:
            sclocks = bus.write(
                paddr, size, value & ((1 << (8 * size)) - 1), STORE, drive(value, paddr, size)
            )
        self._buffered(sclocks)

    def _cache_op(self, op: int, vaddr: int) -> None:
        """CACHE's access (UM p.402-405): operation ``op`` (the instruction's bits 20-16)
        on the cache line of ``vaddr``. The address is translated as a load (UM p.405:
        "AddressTranslation (vAddr, DATA)"; TLB Miss and TLB Invalid may be raised, never
        TLB Modification: UM p.403) and must be word-aligned, else Address Error (AdEL)
        with BadVAddr the address (TEST ROM: nemu64-test 9a8b9f7 address_error_exception
        ``UnalignedCacheData``, ``UnalignedCacheInstruction``: aligned to 8 or 4 bytes no
        exception, to 2 bytes AdEL, Cause 0x10). No Watch exception (HYPOTHESIS: UM
        6.4.17 names loads and stores). One data access (its DC stage). cache.py does
        the operation."""
        vaddr &= M64
        if vaddr & 3:
            self._address_error(0, vaddr)
            return
        paddr = self._translate(vaddr)
        if paddr < 0:
            return
        self._cache_operation(op, vaddr, paddr)

    # -- conveniences for tests and hosts ----------------------------------------------

    def set_pc(self, address: int) -> None:
        """Jump to a 32-bit address (sign-extended, as 32-bit mode keeps it)."""
        self.pc = sext32(address)


__all__ = ["VR4300", "gate"]
