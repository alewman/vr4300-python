# SPDX-License-Identifier: MIT
"""The pipeline's time (rung 5): the interlocks of UM 4.6 as stall rules.

Decision 2: instruction-level semantics, with the pipeline's stalls computed from the
decode row and a small pipeline state rather than stage by stage. ``step()`` (cpu.py)
asks this mixin, once per instruction, what the instruction costs beyond its one PCycle;
handlers hold no timing (docs/handler-subset.md, "Timing"). Every rule names its evidence;
the judge is nemu64-test 9a8b9f7's ``timing`` build (thelemmy/lemmy-64, MIT; tier 3: its
author's expectations from runs on consoles, which we have not seen) through n64-python's
board, and the rules are restated in tests/test_pipeline.py. docs/timing.md has the
account.

**The multiply/divide unit (MCI, UM 4.6.4; Table 3-12).** The integer multiply and divide
instructions stall the **whole pipeline** for their latency, not only a later MFHI/MFLO:
UM p.76 ("the VR4300 stalls the entire pipeline"), and TEST ROM nemu64-test ``timing``
``HiLoInterlockTiming`` ("MULT; 4 NOPs; MFLO" 10 cycles: nothing runs in the shadow) and
``SingleInstructionCPUTiming`` (MULT 5, DMULT 8, DIV 37, DDIV 69 PCycles in all). MFHI and
MFLO then never wait.

**The load interlock (LDI, UM 4.6.5).** An instruction right after a load that needs the
loaded register stalls one PCycle (UM 4.3, 4.6.5, Figure 4-16). On the VR4300 of the N64
the check is **imprecise**: it compares the loaded register with the raw rs and rt fields
of the next instruction's word, whether or not the instruction reads them (decision 4;
n64brew VR4300, OBSERVED; TEST ROM nemu64-test ``CPURegisterDependency``: "Oddly, even
output registers cause a data dependency": LB $A2; ADDI $A2, $T0 stalls, LUI $A2 stalls,
SLL with rs = $A2 stalls; SYNC stalls on rs and rt but not rd; REGIMM's rt field, which
holds the operation, still counts). Which fields count, by the instruction's class
(TEST ROM, same test):

- every SPECIAL and REGIMM row, the primary I-type rows, the loads and stores: rs and rt;
- J and JAL: none ("JAL does not stall if the previous instruction just loaded $31");
- COP0 rows: rs and rt as raw fields, so MTC0 (rs field 00100) always meets a load of $4
  and DMTC0 (00101) a load of $5 ("MTC0 always has a dependency on $4");
- COP1 rows (MTC1, MFC1, CFC1, CTC1, DMTC1, DMFC1, the BC1 and computational rows): rt
  only ("MTC1 doesn't have the weird behavior that MTC0 has": LB $A0; MTC1 does not stall,
  and CFC1's rs field 00010 does not meet a load of $2);
- LWC1, SWC1, LDC1, SDC1: rs only (their rt names an FPU register).

The instructions that set it: the GPR loads (LB, LBU, LH, LHU, LW, LWU, LD, LWL, LWR, LDL,
LDR, LL, LLD) and the CP0 reads MFC0 and DMFC0 ("Reads from COP0 create a data
dependency"); not MFHI/MFLO, not MFC1/DMFC1/CFC1 ("Reads from COP1 don't"), and not a load
into r0 ("Loading into R0 doesn't cause a data dependency"). TEST ROM, same test.

**CP0 writes, ERET, CACHE.** MTC0 and DMTC0 take 2 PCycles (TEST ROM
``SingleInstructionCPUTiming``: "Writes need 2 cycles"); the reads take one; the cause is
not stated. ERET takes 2 (FITTED: ``Exceptions`` Roundtrip, 15 against JustFire's 5 with
the handler's own instructions counted). CACHE takes 6 (TEST ROM ``CPURegisterDependency``,
D Index_Load_Tag; the other operations HYPOTHESIS, decision 55).

**Exceptions** (UM 4.7: "the pipeline stalls for 2 PCycles" and the instructions behind
are aborted). The handler's first instruction starts 3 PCycles after the excepting
instruction's own for Syscall, Breakpoint, Reserved Instruction and Coprocessor Unusable,
4 for the others (TEST ROM ``Exceptions``: 5 and 6 to the handler's MFC0 of Count, which
the ROM counts too). An FPU operation that traps first runs its own time. Interrupts, NMI
and resets: no cost (HYPOTHESIS, decision 56).

**The FPU** (UM Table 7-14; TEST ROM ``COP1Instructions32``, ``COP1Instructions64``,
``COP1RegisterDependency``). Each operation takes its count (``FPU_CYCLES``), or 2 in a
"trivial" case decided by its operands (``fpu_cycles``); an FPU operation whose raw fs or
ft field names the previous FPU operation's fd waits one PCycle (the "FPU interlock";
MTC1 and DMTC1 never set it). docs/timing.md has the table.

**A likely branch not taken** still spends the PCycle of the slot it nullifies (TEST ROM
``LikelyBranchCycleCount``: "Likely branch has to count the skipped instruction"; UM 4.2:
the slot's instruction is fetched and then discarded).

**Count.** A write to Count also sets the phase of its divide-by-two (decision 52):
Count advances every second PClock counted from the write, so the first increment comes
two PClocks after it (TEST ROM ``HalfCycleExactCalibration``: "Writing to COUNT should set
cycles precisely, eliminating any half-cycles that might be present"; the four reads two
NOPs after the MTC0 differ by 1, 0, 1). The write also swallows the first two of those
increments (decision 62): the value written reads back through the next three instructions
and the first increment is seen five PClocks after the write's start (TEST ROM nemu64-test
``CountHazards``: MTC0, then four MFC0 read the value three times, then the value + 1;
libdragon ``test_ticks``: an MFC0 right after the MTC0 reads the value). ``count_phase``
holds both: the phase (0-3 half-PClocks) in bits 1-0, the increments still to swallow
above them.
"""

from __future__ import annotations

from ._decode import all_forms

#: The extra PCycles of the multicycle integer instructions: Table 3-12's latencies less
#: the one PCycle every instruction takes (TEST ROM: nemu64-test ``SingleInstructionCPUTiming``
#: MULT 5, DMULT 8, DIV 37, DDIV 69; DOC: UM Table 3-12, p.76).
MULTICYCLE = {
    "MULT": 4, "MULTU": 4, "DMULT": 7, "DMULTU": 7,
    "DIV": 36, "DIVU": 36, "DDIV": 68, "DDIVU": 68,
    "MTC0": 1, "DMTC0": 1, "ERET": 1, "CACHE": 5,
}  # fmt: skip

#: Syscall, Breakpoint, Reserved Instruction, Coprocessor Unusable: the exceptions whose
#: entry costs 3 PCycles after the instruction's own (TEST ROM: nemu64-test timing
#: ``Exceptions``, BREAK, SYSCALL, a reserved word, the COP1 and COP2 unusable rows: 5 in
#: all); every other instruction exception costs 4 (Ov, Tr, AdEL/AdES, FPE: 6), after the
#: FPU operation's own time for an FPE (``COP1Instructions32``: an operation's cycles + 5).
EXCEPTION_RF = (8, 9, 10, 11)

#: The instructions whose rt the load interlock watches (module notes).
LOAD_PRODUCERS = frozenset("LB LBU LH LHU LW LWU LD LWL LWR LDL LDR LL LLD MFC0 DMFC0".split())

#: Which raw fields of the next word the load interlock compares (module notes).
FIELDS_RS_RT, FIELDS_RS, FIELDS_RT, FIELDS_NONE = 3, 1, 2, 0


#: The FPU's PCycles per operation, (S, D), and the "trivial" case's (module notes, "The
#: FPU"): DOC UM Table 7-14 for the counts; TEST ROM nemu64-test timing
#: ``COP1Instructions32``/``64`` for every count and the trivial cases.
FPU_CYCLES = {
    "ADD": (3, 3), "SUB": (3, 3), "MUL": (5, 8), "DIV": (29, 58), "SQRT": (29, 58),
    "ROUND": (5, 5), "TRUNC": (5, 5), "CEIL": (5, 5), "FLOOR": (5, 5),
}  # fmt: skip
FPU_TRIVIAL = 2
CAUSE_E = 1 << 17  # FCR31 Cause.E, unimplemented operation (UM Figure 7-4)


def _float_class(bits: int, fmt: int) -> tuple[int, int, int]:
    """(biased exponent, fraction, the exponent's all-ones value) of an S (0) or D (1)
    pattern."""
    if fmt:
        return (bits >> 52) & 0x7FF, bits & ((1 << 52) - 1), 0x7FF
    return (bits >> 23) & 0xFF, bits & 0x7FFFFF, 0xFF


def _special(bits: int, fmt: int) -> bool:
    """Zero, a denormal, an infinity or a NaN."""
    exponent, _, top = _float_class(bits, fmt)
    return exponent == 0 or exponent == top


def fpu_cycles(mnemonic: str, a: int, b: int, cause: int) -> int:
    """PCycles of the FPU operation ``mnemonic`` (``ADD.S``, ``CVT.W.D``...) on the source
    patterns ``a`` (fs) and ``b`` (ft), with ``cause`` the Cause field it left in FCR31.
    TEST ROM: nemu64-test 9a8b9f7 timing ``COP1Instructions32``, ``COP1Instructions64``
    (their comments quoted in docs/timing.md); DOC: UM Table 7-14 for the normal counts."""
    parts = mnemonic.split(".")
    op, fmt = parts[0], parts[-1]
    if op in ("ADD", "SUB", "MUL", "DIV", "SQRT"):
        f = 1 if fmt == "D" else 0
        if op == "SQRT":
            # trivial: a negative input, zero, an infinity, a NaN (and a denormal)
            trivial = _special(a, f) or (a >> (63 if f else 31)) & 1
        else:
            trivial = _special(a, f) or _special(b, f)
            if op == "MUL" and not trivial:
                # ... and any power of two: either fraction zero
                trivial = not _float_class(a, f)[1] or not _float_class(b, f)[1]
        return FPU_TRIVIAL if trivial else FPU_CYCLES[op][f]
    if op in ("ROUND", "TRUNC", "CEIL", "FLOOR") or (op == "CVT" and parts[1] in ("W", "L")):
        f = 1 if fmt == "D" else 0
        if cause & CAUSE_E:
            # the unimplemented operation: NaN, denormal and infinity are trivial; W also an
            # exponent of 32 or more (|x| >= 2^32: "exponent >= 0b10011111" for S); L any
            # value too large to fit
            exponent, _, top = _float_class(a, f)
            if exponent == 0 or exponent == top or parts[1] == "L":
                return FPU_TRIVIAL
            if exponent >= (1023 if f else 127) + 32:
                return FPU_TRIVIAL
        return 5
    if op == "CVT":
        to, frm = parts[1], fmt
        if frm in ("W", "L"):
            # zero is trivial; a long too large to convert (E) is trivial
            value = a & (0xFFFFFFFF if frm == "W" else (1 << 64) - 1)
            return FPU_TRIVIAL if value == 0 or cause & CAUSE_E else 5
        if to == "S" and frm == "D":
            return 2  # CVT.S.D: always 2
        return 1  # CVT.D.S: always 1
    return 1  # ABS, NEG, MOV, the compares


def _fields(form) -> int:
    if form.mnemonic in ("J", "JAL"):
        return FIELDS_NONE
    if form.mnemonic[:3] in ("LWC", "SWC", "LDC", "SDC"):
        return FIELDS_RS
    if form.table.startswith("cop1"):
        return FIELDS_RT
    return FIELDS_RS_RT


#: The FPU kinds of a decode row: not an FPU operation; an operation whose time
#: ``fpu_cycles`` gives; an S/D operation in the W or L format, which the FPU starts as a
#: trivial case and then finds unimplemented (TEST ROM ``Exceptions``: "If an instruction is
#: .S and .D (e.g. ADD, MUL, CVT.W) but used with W or L instead, it is 7 cycles": the
#: trivial case's 2 and the exception's entry).
FPU_NONE, FPU_TIMED, FPU_WRONG_FORMAT = 0, 1, 2


def _fpu_kind(form) -> int:
    if form.table not in ("cop1_s", "cop1_d", "cop1_w", "cop1_l") or not form.mnemonic:
        return FPU_NONE
    if form.handler == "_fpu_unimplemented":
        return FPU_WRONG_FORMAT if form.table in ("cop1_w", "cop1_l") else FPU_NONE
    return FPU_TIMED


def timing_table() -> dict:
    """For every decode row: (extra half-PClocks, the fields the load interlock compares,
    whether it sets the load interlock's register, its FPU kind)."""
    table = {}
    for form in all_forms():
        kind = _fpu_kind(form)
        extra = (
            2 * (FPU_TRIVIAL - 1)
            if kind == FPU_WRONG_FORMAT
            else 2 * MULTICYCLE.get(form.mnemonic, 0)
        )
        table[form] = (extra, _fields(form), form.mnemonic in LOAD_PRODUCERS, kind)
    return table


class Pipeline:
    """The stall state between instructions (a mixin of ``VR4300``)."""

    def _pipeline_power_on(self) -> None:
        self.load_dest = 0  # the GPR the previous instruction loaded (0: none)
        self.fpu_dest = -1  # the fd the previous FPU operation wrote (-1: none)
        self.count_phase = 0  # Count's divide-by-two phase, half-PClocks (module notes)
        self.ip7_due = 0  # when a Count/Compare match's IP7 rises (cp0.py; 0: none)
        self._timing = timing_table()

    def _exception_cost(self) -> int:
        """The half-PClocks an instruction's exception adds to the instruction's own PCycle
        before the handler's first instruction runs (module notes, "Exceptions")."""
        if self.exc_code in EXCEPTION_RF:
            return 2 * 3
        return 2 * 4

    def _interlock(self, form, op: int) -> int:
        """The half-PClocks the load interlock, or the FPU's, stalls ``op`` (module notes)."""
        if self.fpu_dest >= 0 and self._timing[form][3] == FPU_TIMED:
            dest = self.fpu_dest
            if (op >> 11) & 31 == dest or (op >> 16) & 31 == dest:
                return 2
        dest = self.load_dest
        if not dest:
            return 0
        fields = self._timing[form][1]
        if fields & FIELDS_RS and (op >> 21) & 31 == dest:
            return 2
        if fields & FIELDS_RT and (op >> 16) & 31 == dest:
            return 2
        return 0


__all__ = ["LOAD_PRODUCERS", "MULTICYCLE", "Pipeline", "timing_table"]
