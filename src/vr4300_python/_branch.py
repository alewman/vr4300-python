# SPDX-License-Identifier: MIT
"""Branch and jump handlers (rung 1).

UM chapter 16 (tier 2, DOC) and UM 4.2: every jump and branch has one delay slot, the
instruction after it, which runs before the target. A handler that takes its branch
writes ``delay_target`` (the address the delay slot leads to); ``step()`` moves the PC
there after the next instruction. A conditional branch that is not taken (and not a
likely form) writes the fall-through address, ``next_pc + 4`` (PC + 8 outside a delay
slot), so the next instruction is still a
delay slot: an exception there sets Cause.BD and EPC points at the branch (UM 6.3.6,
p.170, DOC; TEST ROM: nemu64-test 9a8b9f7 address_error_exception "Unaligned LW
exception (delay slot)", an LW after a BNE that is never taken: Cause 0x80000010, EPC
at the BNE; found by n64-python's nemu64-test run, 2026-12-07). The "likely" forms (BEQL, BNEL, BLEZL, BGTZL, BLTZL,
BGEZL, BLTZALL, BGEZALL) **nullify** the delay slot when not taken (BEQL p.386: "If the
conditional branch is not taken, the instruction in the branch delay slot is nullified"):
the handler writes ``nullify`` and ``step()`` skips the slot.

A branch target is the delay slot's address plus the 16-bit offset shifted left two and
sign-extended (BEQ p.385); a J/JAL target replaces bits 27-0 of the delay slot's address
(J p.435). The link forms write the address after the delay slot (PC + 8) to r31 (or rd
for JALR) whether or not they branch (BLTZAL p.396: "unconditionally"). More exactly they
write ``next_pc + 4``, the address after the instruction that follows them in execution
order: PC + 8 normally, but a link instruction in the delay slot of a taken jump or branch
links to that jump's target + 4 (TEST ROM: nemu64-test 9a8b9f7 jumps, "JAL: Within delay
slot of J" (RA = target + 4), "... of JALR", "JALR: Within delay slot of JALR", "BGEZAL:
Within delay slot of J, but not taken"; found by n64-python's run, era3-28, decision 39). JALR reads rs
before it writes rd (the target is the old value when rs == rd: the manual's Operation,
p.437, reads ``temp <- GPR[rs]`` first).

**A branch in a taken jump's or branch's delay slot** (decision 63). The manual leaves it
undefined (UM 16.3: it "cannot be used in a delay slot; however, if they are used, the
error is not detected and the results of such an operation are undefined"). One rule covers
every form here: the branch counts from ``next_pc``, the instruction that follows it in
execution order, which is then the outer jump's target.

- Taken: that address plus the offset (TEST ROM: nemu64-test 9a8b9f7's ``cycle`` build,
  "BGEZAL: Within delay slot of J" and "... of BEQ", "BEQ: Within delay slot of J" and "...
  of JR": the offset is added to the outer jump's target). The instruction at the outer
  target runs first, as this branch's slot.
- Not taken: nothing is redirected; the outer target runs, then the instruction after it
  (HYPOTHESIS: the pipeline's fetch goes on from the address it is at. nemu64-test's "BEQ:
  Within delay slot of J, but not taken" agrees but cannot tell: NOPs lead from the wrong
  path to the same place).
- Likely, not taken: the instruction at the outer target is the one nullified; the next is
  the outer target + 4 (HYPOTHESIS, the same reasoning).
- A jump (J, JAL, JR, JALR) in the slot is taken in the same way (HYPOTHESIS; no test
  tells it from a jump that is ignored). nemu64-test's source reads its own "J: Within
  delay slot of another J" as "It is ignored", but its targets follow one another, so both
  readings run the same instructions; "JAL: Within delay slot of J" shows the JAL in the
  slot does execute, its link counted from the outer target (decision 63 for the choice).
- J and JAL take bits 63-28 from ``next_pc`` too (HYPOTHESIS: it differs from the address
  after the jump only when the outer jump leaves the 256 MiB region).
- An exception in the instruction at the outer target, now this branch's slot, sets BD and
  EPC = its address - 4 (cp0.py), which is not this branch's address: HYPOTHESIS, no judge.

Every handler keeps to docs/handler-subset.md (checked by tests/test_handler_subset.py).
"""

from ._bits import M64, s64, sext16


def branch_target(next_pc, op):
    """A conditional branch's target: the address of the instruction that follows it in
    execution order (its delay slot) + the sign-extended offset x 4."""
    return (next_pc + (sext16(op) << 2)) & M64


class Branch:
    """Handlers of the ``branch`` family (scripts/gen_decode.py ``FAMILY_OF``)."""

    # -- jumps ---------------------------------------------------------------------------

    def _op_j(self, op):
        """J target (UM p.435)."""
        self.delay_target = (self.next_pc & 0xFFFFFFFFF0000000) | ((op & 0x03FFFFFF) << 2)

    def _op_jal(self, op):
        """JAL target (UM p.436): r31 gets the address after the delay slot."""
        self.gpr[31] = (self.next_pc + 4) & M64
        self.delay_target = (self.next_pc & 0xFFFFFFFFF0000000) | ((op & 0x03FFFFFF) << 2)

    def _op_jr(self, op):
        """JR rs (UM p.438). A misaligned target raises Address Error at the fetch (rung 2)."""
        self.delay_target = self.gpr[(op >> 21) & 31]

    def _op_jalr(self, op):
        """JALR rd, rs (UM p.437): rs read before rd is written."""
        gpr = self.gpr
        target = gpr[(op >> 21) & 31]
        gpr[(op >> 11) & 31] = (self.next_pc + 4) & M64
        self.delay_target = target

    # -- conditional branches ------------------------------------------------------------

    def _op_beq(self, op):
        """BEQ rs, rt, offset (UM p.385): all 64 bits compared."""
        gpr = self.gpr
        if gpr[(op >> 21) & 31] == gpr[(op >> 16) & 31]:
            self.delay_target = branch_target(self.next_pc, op)
        else:  # not taken: the next instruction is still the delay slot (BD, EPC)
            self.delay_target = (self.next_pc + 4) & M64

    def _op_bne(self, op):
        """BNE rs, rt, offset (UM p.399)."""
        gpr = self.gpr
        if gpr[(op >> 21) & 31] != gpr[(op >> 16) & 31]:
            self.delay_target = branch_target(self.next_pc, op)
        else:  # not taken: the next instruction is still the delay slot (BD, EPC)
            self.delay_target = (self.next_pc + 4) & M64

    def _op_blez(self, op):
        """BLEZ rs, offset (UM p.393): signed 64-bit rs <= 0."""
        if s64(self.gpr[(op >> 21) & 31]) <= 0:
            self.delay_target = branch_target(self.next_pc, op)
        else:  # not taken: the next instruction is still the delay slot (BD, EPC)
            self.delay_target = (self.next_pc + 4) & M64

    def _op_bgtz(self, op):
        """BGTZ rs, offset (UM p.391): signed 64-bit rs > 0."""
        if s64(self.gpr[(op >> 21) & 31]) > 0:
            self.delay_target = branch_target(self.next_pc, op)
        else:  # not taken: the next instruction is still the delay slot (BD, EPC)
            self.delay_target = (self.next_pc + 4) & M64

    def _op_bltz(self, op):
        """BLTZ rs, offset (UM p.395): rs < 0 (bit 63 set)."""
        if self.gpr[(op >> 21) & 31] >> 63:
            self.delay_target = branch_target(self.next_pc, op)
        else:  # not taken: the next instruction is still the delay slot (BD, EPC)
            self.delay_target = (self.next_pc + 4) & M64

    def _op_bgez(self, op):
        """BGEZ rs, offset (UM p.387): rs >= 0 (bit 63 clear)."""
        if not self.gpr[(op >> 21) & 31] >> 63:
            self.delay_target = branch_target(self.next_pc, op)
        else:  # not taken: the next instruction is still the delay slot (BD, EPC)
            self.delay_target = (self.next_pc + 4) & M64

    def _op_bltzal(self, op):
        """BLTZAL rs, offset (UM p.396): r31 written whether or not the branch is taken."""
        gpr = self.gpr
        taken = gpr[(op >> 21) & 31] >> 63
        gpr[31] = (self.next_pc + 4) & M64
        if taken:
            self.delay_target = branch_target(self.next_pc, op)
        else:  # not taken: the next instruction is still the delay slot (BD, EPC)
            self.delay_target = (self.next_pc + 4) & M64

    def _op_bgezal(self, op):
        """BGEZAL rs, offset (UM p.388): r31 written whether or not the branch is taken."""
        gpr = self.gpr
        taken = not gpr[(op >> 21) & 31] >> 63
        gpr[31] = (self.next_pc + 4) & M64
        if taken:
            self.delay_target = branch_target(self.next_pc, op)
        else:  # not taken: the next instruction is still the delay slot (BD, EPC)
            self.delay_target = (self.next_pc + 4) & M64

    # -- likely branches: the delay slot is nullified when not taken ---------------------

    def _op_beql(self, op):
        """BEQL rs, rt, offset (UM p.386)."""
        gpr = self.gpr
        if gpr[(op >> 21) & 31] == gpr[(op >> 16) & 31]:
            self.delay_target = branch_target(self.next_pc, op)
        else:
            self.nullify = 1

    def _op_bnel(self, op):
        """BNEL rs, rt, offset (UM p.400)."""
        gpr = self.gpr
        if gpr[(op >> 21) & 31] != gpr[(op >> 16) & 31]:
            self.delay_target = branch_target(self.next_pc, op)
        else:
            self.nullify = 1

    def _op_blezl(self, op):
        """BLEZL rs, offset (UM p.394)."""
        if s64(self.gpr[(op >> 21) & 31]) <= 0:
            self.delay_target = branch_target(self.next_pc, op)
        else:
            self.nullify = 1

    def _op_bgtzl(self, op):
        """BGTZL rs, offset (UM p.392)."""
        if s64(self.gpr[(op >> 21) & 31]) > 0:
            self.delay_target = branch_target(self.next_pc, op)
        else:
            self.nullify = 1

    def _op_bltzl(self, op):
        """BLTZL rs, offset (UM p.398)."""
        if self.gpr[(op >> 21) & 31] >> 63:
            self.delay_target = branch_target(self.next_pc, op)
        else:
            self.nullify = 1

    def _op_bgezl(self, op):
        """BGEZL rs, offset (UM p.390)."""
        if not self.gpr[(op >> 21) & 31] >> 63:
            self.delay_target = branch_target(self.next_pc, op)
        else:
            self.nullify = 1

    def _op_bltzall(self, op):
        """BLTZALL rs, offset (UM p.397): r31 written unconditionally."""
        gpr = self.gpr
        taken = gpr[(op >> 21) & 31] >> 63
        gpr[31] = (self.next_pc + 4) & M64
        if taken:
            self.delay_target = branch_target(self.next_pc, op)
        else:
            self.nullify = 1

    def _op_bgezall(self, op):
        """BGEZALL rs, offset (UM p.389): r31 written unconditionally."""
        gpr = self.gpr
        taken = not gpr[(op >> 21) & 31] >> 63
        gpr[31] = (self.next_pc + 4) & M64
        if taken:
            self.delay_target = branch_target(self.next_pc, op)
        else:
            self.nullify = 1
