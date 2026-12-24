#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Rung 0's gate proves it can fail: one-line faults, each run through pytest, each caught.

Each fault copies ``src/`` to a fresh scratch directory (fresh timestamps, the 2026-11-13
lesson), changes one line, and runs the test suite against the copy (``VR4300_SRC``). A
fault the suite does not catch is printed as a blind spot and the script exits 1. The
handler lint's own seeded faults are in tests/test_handler_subset.py.

    python scripts/seeded_faults.py            # all faults
    python scripts/seeded_faults.py --list

Rung 1: ``--lockstep ROM...`` runs each rung-1 and rung-2 fault (the ones after ``RUNG1``)
through validation/compare_regs.py instead, replaying each ROM's recording
(``tests/mame_traces/regs/<ROM>.zst``, ``regs-rung2/`` for the CP0 and Exceptions
programs, ``regs-rung3/`` for the CP1 programs); a fault is caught when any replay fails.

    python scripts/seeded_faults.py --lockstep CPUADD CPUDADDU LL_LLD_SC_SCD --python pypy3
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

#: (file under src/vr4300_python, text to find (once), replacement, what it breaks)
FAULTS = [
    (
        "_decode.py",
        'Form("ADD", "special", 0x20,',
        'Form("ADDU", "special", 0x20,',
        "a decode cell no longer the figure's",
    ),
    (
        "_decode.py",
        '    if form.mnemonic.startswith("BC"):\n        return COP_RT[z]',
        '    if form.mnemonic.startswith("XX"):\n        return COP_RT[z]',
        "COPz BC no longer selects the rt table",
    ),
    ("disasm.py", "if value < 10 else", "if value <= 10 else", "MAME's decimal/hex switch"),
    ("disasm.py", "{mnemonic:<10}", "{mnemonic:<9}", "MAME's mnemonic column"),
    ("disasm.py", 'f"{R[rs]},{R[rd]}"', 'f"{R[rd]},{R[rs]}"', "MAME's JALR operand order"),
    ("disasm.py", '"Compare", "SR",', '"Compare", "Status",', "a CP0 register name"),
    ("disasm.py", '"Fill_I", "Hit_WB_Invalid_D"', '"Fill_I", "Hit_WB_Inv_D"', "a CACHE op name"),
    ("cpu.py", "not (z == 0 and kernel)", "not (z == 1 and kernel)", "CP0 usable in Kernel mode"),
    (
        "cpu.py",
        '(EXC_RI if "e" in form.marks else EXC_FPE)',
        "(EXC_RI)",
        "eta raises the unimplemented operation, not RI",
    ),
    ("cpu.py", "STATUS_ERL | STATUS_BEV", "STATUS_ERL", "cold reset sets BEV"),
    (
        "cpu.py",
        "state.delay_target, state.ll_bit",
        "state.delay_target, 0",
        "a snapshot field not restored",
    ),
    (
        "cpu.py",
        "            gpr[0] = 0  # r0 is",
        "            pass  # r0 is",
        "r0 hardwired to zero",
    ),
    (
        "cache.py",
        "block_read(paddr, 2, kind)",
        "block_read(paddr, 4, kind)",
        "an uncached doubleword is a 2-word block",
    ),
    ("bus.py", "{1.5: 3, 2: 4", "{1.5: 2, 2: 4", "SClock to half-PClock at 1:1.5"),
    ("_system.py", "        self._exception(EXC_RI)", "        pass", "reserved cells raise RI"),
    ("_fpu.py", "FCR31_CAUSE_E = 1 << 17", "FCR31_CAUSE_E = 1 << 16", "the E cause bit"),
    # rung 1 (era3-05): the four the brief names, and a few more (from index RUNG1)
    (
        "cpu.py",
        "            elif target >= 0:\n                self.pc = target\n",
        "            elif self.delay_target >= 0:\n                self.pc = self.delay_target\n"
        "                self.delay_target = -1\n",
        "a taken branch's delay slot skipped",
    ),
    (
        "cpu.py",
        "                self.pc = (self.next_pc + 4) & M64\n",
        "                self.pc = self.next_pc\n",
        "a likely branch not taken runs its delay slot",
    ),
    (
        "_arith.py",
        "(gpr[(op >> 21) & 31] + gpr[(op >> 16) & 31]) & M64",
        "(gpr[(op >> 21) & 31] + gpr[(op >> 16) & 31]) & 0xFFFFFFFF",
        "DADDU without the 64-bit carry",
    ),
    (
        "_shift.py",
        "sext32(gpr[(op >> 16) & 31] >> ((op >> 6) & 31))",
        "sext32(sext32(gpr[(op >> 16) & 31]) >> ((op >> 6) & 31))",
        "SRA as the manual says, not as the N64 does",
    ),
    (
        "_muldiv.py",
        "s64(sext35(gpr[(op >> 16) & 31]))",
        "s64(sext32(gpr[(op >> 16) & 31]))",
        "MULT's rt read from bit 31, not bit 34",
    ),
    (
        "_loadstore.py",
        "        self.ll_bit = 1\n\n    def _op_lld",
        "        self.ll_bit = 0\n\n    def _op_lld",
        "LL not setting the LLbit",
    ),
    ("_system.py", "        self.ll_bit = 0", "        pass", "ERET keeping the LLbit"),
    (
        "_branch.py",
        "return (next_pc + (sext16(op) << 2)) & M64",
        "return (next_pc - 4 + (sext16(op) << 2)) & M64",
        "branch target from the branch, not its slot",
    ),
    # rung 2 (era3-26): the six the brief names, then more (from index RUNG2)
    (
        "cp0.py",
        "                cp0[EPC] = (pc - 4) & M64\n                cause |= BD\n",
        "                cp0[EPC] = (pc - 4) & M64\n",
        "Cause.BD not set in a delay slot",
    ),
    (
        "cpu.py",
        "status & 7 == STATUS_IE:",
        "status & 5 == STATUS_IE:",
        "EXL not blocking interrupts",
    ),
    (
        "cpu.py",
        "31 if random == cp0[CP0_WIRED] else",
        "31 if random == 0 else",
        "Random not skipping the Wired entries",
    ),
    (
        "cp0.py",
        "offset = XREFILL if wide else REFILL",
        "offset = GENERAL",
        "a TLB refill taken at the general vector",
    ),
    (
        "cpu.py",
        "            gpr[rt] = kept\n",
        "            pass\n",
        "an address-error load writing rt",
    ),
    (
        "cp0.py",
        "cp0[CAUSE] &= ~IP7  # UM 6.3.4",
        "pass  # UM 6.3.4",
        "a Compare write not clearing IP7",
    ),
    (
        "cp0.py",
        "        if status & EXL:\n",
        "        if False:\n",
        "EPC overwritten by an exception taken with EXL set",
    ),
    (
        "cp0.py",
        "& ~(0x3000007C | BD) & M32",
        "& ~(0x0000007C | BD) & M32",
        "Cause.CE kept on an exception other than CpU",
    ),
    (
        "cp0.py",
        "if tlb[base + 4] or (tlb[base + 1] & 0xFF) == asid:",
        "if (tlb[base + 1] & 0xFF) == asid:",
        "the global bit ignored",
    ),
    (
        "cp0.py",
        "offset = XREFILL if wide else REFILL",
        "offset = REFILL",
        "the XTLB refill vector never used",
    ),
    (
        "_system.py",
        "self._cp0_write((op >> 11) & 31, self.gpr[(op >> 16) & 31])\n\n    def _op_dmtc0",
        "self._cp0_write((op >> 11) & 31, sext32(self.gpr[(op >> 16) & 31]))\n\n    def _op_dmtc0",
        "MTC0 moving only 32 bits",
    ),
    (
        "cp0.py",
        "self.cp0[CAUSE] = (cause & ~IP_PINS) | ((level & 0x1F) << 10)",
        "self.cp0[CAUSE] = (cause & ~IP_PINS) | ((level & 0x1F) << 11)",
        "Int0 shown in IP3, not IP2",
    ),
    (
        "cp0.py",
        "EXC_ADES if store else EXC_ADEL\n        self._bad_address(vaddr)\n",
        "EXC_ADES if store else EXC_ADEL\n        self.cp0[BADVADDR] = vaddr\n",
        "an address error leaving Context as it was",
    ),
    (
        "cp0.py",
        "            cp0[ERROREPC] = (pc - 4) & M64 if in_slot else pc",
        "            cp0[ERROREPC] = pc",
        "NMI in a delay slot: ErrorEPC not the branch",
    ),
    # rung 3 (era3-27): the five the brief names, then more (from index RUNG3)
    (
        "_fpu.py",
        "fpr[n & 30] = (fpr[n & 30] & M32) | ((value & M32) << 32)",
        "fpr[n & 30] = (fpr[n & 30] & HIGH) | (value & M32)",
        "FR = 0 pairing reversed (an odd register written to the low word)",
    ),
    (
        "_softfloat.py",
        "    if mode == RP:\n",
        "    if mode == -1:\n",
        "a rounding mode ignored (RP rounds as RM)",
    ),
    (
        "_softfloat.py",
        "    return fcr31 | ((cause >> (CAUSE_SHIFT - FLAGS_SHIFT)) & 0x7C)",
        "    return (fcr31 & ~0x7C) | ((cause >> (CAUSE_SHIFT - FLAGS_SHIFT)) & 0x7C)",
        "FCR31's flags not sticky",
    ),
    (
        "cpu.py",
        "if z >= 0 and not (status >> (STATUS_CU_SHIFT + z)) & 1 and not (z == 0 and kernel):",
        "if z >= 0 and z != 1 and not (status >> (STATUS_CU_SHIFT + z)) & 1 and not (z == 0 and kernel):",
        "Status.CU1 unchecked",
    ),
    (
        "_softfloat.py",
        "    if ka == DENORM or kb == DENORM or ka == QNAN or kb == QNAN:",
        "    if ka == QNAN or kb == QNAN:",
        "a denormal source not trapping",
    ),
    ("_fpu.py", "        return fs & 30", "        return fs", "FR = 0: fs's bit 0 not ignored"),
    (
        "_softfloat.py",
        "        return SNAN if (frac >> (f - 1)) & 1 else QNAN",
        "        return QNAN if (frac >> (f - 1)) & 1 else SNAN",
        "the NaN kinds as IEEE 754-2008 has them (fraction MSB set = quiet)",
    ),
    (
        "_softfloat.py",
        "    fcr31 = (fcr31 & ~CAUSE_MASK) | cause",
        "    fcr31 = fcr31 | cause",
        "the Cause field not replaced",
    ),
    # era3-28 (n64-python's nemu64-test run): one fault per rule it settled
    (
        "bus.py",
        "    return (source << (8 * (4 - (paddr & 3) - size))) & 0xFFFFFFFF",
        "    return (source & ((1 << (8 * size)) - 1)) << (8 * (4 - (paddr & 3) - size))",
        "a single write's other lanes driven as zeros",
    ),
    (
        "_branch.py",
        "        if gpr[(op >> 21) & 31] != gpr[(op >> 16) & 31]:\n"
        "            self.delay_target = branch_target(self.next_pc, op)\n"
        "        else:  # not taken: the next instruction is still the delay slot (BD, EPC)\n"
        "            self.delay_target = (self.next_pc + 4) & M64\n",
        "        if gpr[(op >> 21) & 31] != gpr[(op >> 16) & 31]:\n"
        "            self.delay_target = branch_target(self.next_pc, op)\n",
        "a not-taken BNE's slot not a delay slot",
    ),
    (
        "cp0.py",
        "            if vaddr != sext32(vaddr):\n"
        "                self._address_error(store, vaddr)\n"
        "                return -1\n",
        "            vaddr = sext32(vaddr)\n",
        "a wide address in 32-bit mode taken as its bits 31-0",
    ),
    (
        "_system.py",
        'all 64 bits of rt into the latch (TEST ROM)."""\n'
        "        self.cop2_latch = self.gpr[(op >> 16) & 31]\n\n    def _op_dmtc2",
        'all 64 bits of rt into the latch (TEST ROM)."""\n'
        "        self.cop2_latch = self.gpr[(op >> 16) & 31] & 0xFFFFFFFF\n\n    def _op_dmtc2",
        "MTC2 latching only 32 bits",
    ),
    (
        "cpu.py",
        "self.next_pc = target if target >= 0 else (pc + 4) & M64",
        "self.next_pc = (pc + 4) & M64",
        "a link in a delay slot linking to its own PC + 8",
    ),
    (
        "_loadstore.py",
        "            gpr[rt] = (gpr[rt] & ~(M32 >> shift) & M64) | (word >> shift)",
        "            gpr[rt] = sext32((gpr[rt] & ~(M32 >> shift) & M32) | (word >> shift))",
        "a partial LWR sign-extending",
    ),
    (
        "cp0.py",
        "EXC_ADES if store else EXC_ADEL\n        self._bad_address(vaddr)\n        cp0 = self.cp0\n"
        "        cp0[ENTRYHI] = (vaddr & 0xC00000FFFFFFE000) | (cp0[ENTRYHI] & 0xFF)\n",
        "EXC_ADES if store else EXC_ADEL\n        self._bad_address(vaddr)\n",
        "an address error leaving EntryHi",
    ),
    (
        "_loadstore.py",
        "self._write_part(vaddr, (vaddr & 3) + 1, gpr[(op >> 16) & 31], 1)",
        "self._write_part(vaddr & 0xFFFFFFFFFFFFFFFC, (vaddr & 3) + 1, gpr[(op >> 16) & 31])",
        "SWR translating the word's start",
    ),
    # rung 4 (the caches, the write buffer, CACHE, Random after Wired): from index RUNG4
    (
        "cp0.py",
        "vaddr & 0x20000000 == 0 and self.cp0[CONFIG] & 7 != 2 else 0",
        "vaddr & 0x20000000 == 0 else 0",
        "kseg0 cached whatever Config.K0 says",
    ),
    (
        "cp0.py",
        "self.xlat_cached = 1 if (lo >> 3) & 7 != 2 else 0  # C",
        "self.xlat_cached = 1  # C",
        "a mapped page's C ignored",
    ),
    (
        "cache.py",
        "        index = (vaddr >> 5) & 511\n        if not self.icache_valid[index]",
        "        index = (vaddr >> 5) & 255\n        if not self.icache_valid[index]",
        "the I-cache indexed by VA[12:5], 8 KB",
    ),
    (
        "cache.py",
        "        if store:\n            self.dcache_dirty[index] = 1\n",
        "        if 0:\n            self.dcache_dirty[index] = 1\n",
        "a store not marking its line dirty",
    ),
    (
        "cache.py",
        "        self.dcache_valid[index] = 1\n        self.dcache_dirty[index] = 0\n        if victim",
        "        self.dcache_valid[index] = 1\n        if victim",
        "a fill leaving the dirty bit",
    ),
    (
        "cache.py",
        "((index << 4) & 0xFF0)",
        "((index << 4) & 0x1FF0)",
        "a write-back address taking VA12 from the index",
    ),
    (
        "cache.py",
        "        time += -time % HALF_PCLOCKS_PER_SCLOCK[self.ratio]  # to the next SClock edge\n"
        "        self.time = time\n        data, sclocks",
        "        time += 0\n        self.time = time\n        data, sclocks",
        "a miss not synchronised to SClock",
    ),
    (
        "cache.py",
        "                self.icache_valid[index] = 0\n                self.icache_ptag[index] = ptag\n",
        "                self.icache_valid[index] = 0\n",
        "I Index_Invalidate leaving the tag",
    ),
    (
        "cache.py",
        "                    self.dcache_valid[index] = 0\n                    self.dcache_ptag[index] = ptag\n",
        "                    self.dcache_valid[index] = 0\n",
        "D Index_Write_Back_Invalidate leaving a valid line's tag",
    ),
    (
        "cache.py",
        "                state = PSTATE_VALID_D if valid else 0",
        "                state = PSTATE_VALID_D if self.dcache_dirty[index] else 0",
        "D Index_Load_Tag showing the dirty bit",
    ),
    (
        "cache.py",
        "                self.dcache_valid[index] = (taglo >> 7) & 1\n",
        "                self.dcache_valid[index] = (taglo >> 7) & 1\n"
        "                self.dcache_dirty[index] = (taglo >> 6) & 1\n",
        "D Index_Store_Tag writing the dirty bit",
    ),
    (
        "cache.py",
        "                    self.dcache_dirty[index] = 0\n                    self.dcache_ptag[index] = ptag\n",
        "                    self.dcache_dirty[index] = 1\n                    self.dcache_ptag[index] = ptag\n",
        "Create_Dirty_Exclusive making the line dirty, as the manual says",
    ),
    (
        "cache.py",
        "                if hit:\n                    self.dcache_valid[index] = 0\n            elif operation == 5",
        "                if hit:\n                    self.dcache_valid[index] = 0\n"
        "                    self.dcache_dirty[index] = 0\n            elif operation == 5",
        "D Hit_Invalidate clearing the dirty bit",
    ),
    (
        "cache.py",
        "                if hit and self.dcache_dirty[index]:\n"
        "                    self._dcache_write_back(index)\n"
        "                    self.dcache_dirty[index] = 0\n",
        "                if hit and self.dcache_dirty[index]:\n"
        "                    self._dcache_write_back(index)\n",
        "D Hit_Write_Back leaving the line dirty",
    ),
    (
        "cpu.py",
        "        if vaddr & 3:\n            self._address_error(0, vaddr)\n            return\n"
        "        paddr = self._translate(vaddr)\n        if paddr < 0:\n            return\n"
        "        self._cache_operation",
        "        paddr = self._translate(vaddr)\n        if paddr < 0:\n            return\n"
        "        self._cache_operation",
        "CACHE at a misaligned address raising nothing",
    ),
    (
        "cpu.py",
        "        self._buffered(sclocks)  # an uncached store goes through the write buffer",
        "        self._charge(sclocks)  # an uncached store goes through the write buffer",
        "an uncached store stalling the pipeline",
    ),
    (
        "cache.py",
        "WRITE_BUFFER_ENTRIES = 4",
        "WRITE_BUFFER_ENTRIES = 5",
        "a five-entry write buffer",
    ),
    (
        "cache.py",
        '``LoadMiss*``)."""\n        self._bus_idle()\n',
        '``LoadMiss*``)."""\n',
        "an uncached load not waiting for the write buffer",
    ),
    (
        "cp0.py",
        "            self.random_reset = 2\n",
        "            cp0[RANDOM] = 31\n",
        "Random set to 31 by the MTC0 to Wired itself (rungs 2-3's reading)",
    ),
    (
        "cp0.py",
        "            self.random_reset = 2\n",
        "            self.random_reset = 3\n",
        "Random's reset landing one instruction late",
    ),
    # rung 5 (the pipeline's time: pipeline.py, the step, Count and Compare): from RUNG5
    ("pipeline.py", '"MULT": 4, "MULTU": 4,', '"MULT": 3, "MULTU": 4,', "MULT one PCycle short"),
    ("pipeline.py", '"DIV": 36, "DIVU": 36,', '"DIV": 0, "DIVU": 36,', "DIV not stalling"),
    ("pipeline.py", '"MTC0": 1, "DMTC0": 1,', '"MTC0": 0, "DMTC0": 1,', "MTC0 in one PCycle"),
    (
        "pipeline.py",
        '    if form.mnemonic in ("J", "JAL"):\n        return FIELDS_NONE\n',
        "",
        "J and JAL meeting the load interlock",
    ),
    (
        "pipeline.py",
        '    if form.table.startswith("cop1"):\n        return FIELDS_RT\n',
        "",
        "the COP1 moves compared on rs as MTC0 is",
    ),
    (
        "pipeline.py",
        '"LB LBU LH LHU LW LWU LD LWL LWR LDL LDR LL LLD MFC0 DMFC0"',
        '"LB LBU LH LHU LW LWU LD LWL LWR LDL LDR LL LLD"',
        "MFC0 not setting the load interlock",
    ),
    (
        "pipeline.py",
        "        if fields & FIELDS_RT and (op >> 16) & 31 == dest:\n            return 2\n",
        "",
        "the load interlock ignoring rt (a precise reading of rs only)",
    ),
    (
        "pipeline.py",
        "        if not dest:\n            return 0\n",
        "        if dest < 0:\n            return 0\n",
        "a load into r0 interlocking",
    ),
    (
        "cpu.py",
        "                self.time += 2  # ... and still spends its PCycle (pipeline.py)\n",
        "",
        "a likely branch's nullified slot taking no time",
    ),
    (
        "pipeline.py",
        "            return 2 * 3\n",
        "            return 2 * 4\n",
        "BREAK and SYSCALL entering as late as an overflow",
    ),  # fmt: skip
    (
        "cp0.py",
        "            self.count_phase = phase | COUNT_HOLD_AFTER_WRITE << 2\n",
        "            pass\n",
        "a write to Count leaving its phase",
    ),
    (
        "cp0.py",
        "COUNT_HOLD_AFTER_WRITE = 2\n",
        "COUNT_HOLD_AFTER_WRITE = 0\n",
        "a write to Count swallowing no increment (decision 62's fault: the read after it +1)",
    ),
    ("cp0.py", "IP7_LAG = 2\n", "IP7_LAG = 0\n", "IP7 seen in the PCycle Count reaches Compare"),
    (
        "cp0.py",
        "            self.ip7_due = 0  # ... and one still on its way (HYPOTHESIS, rung 5)\n",
        "",
        "a write to Compare not cancelling an IP7 on its way",
    ),
    (
        "pipeline.py",
        "trivial = not _float_class(a, f)[1] or not _float_class(b, f)[1]",
        "trivial = False",
        "MUL's power of two not trivial",
    ),
    ("pipeline.py", '"SQRT": (29, 58)', '"SQRT": (29, 29)', "SQRT.D as fast as SQRT.S"),
    (
        "pipeline.py",
        "            return 2  # CVT.S.D: always 2\n",
        "            return 1  # CVT.S.D: always 2\n",
        "CVT.S.D in one PCycle",
    ),
    (
        "pipeline.py",
        "            if (op >> 11) & 31 == dest or (op >> 16) & 31 == dest:\n",
        "            if (op >> 11) & 31 == dest:\n",
        "the FPU interlock ignoring the ft field",
    ),
    (
        "cpu.py",
        "                self.fpu_dest = (op >> 6) & 31  # fd: the FPU's interlock (pipeline.py)\n",
        "                pass\n",
        "no FPU interlock",
    ),
    (
        "cpu.py",
        "            if fpu:\n"
        "                self.time += extra  # an FPU operation runs its time before it traps\n",
        "",
        "a trapping FPU operation skipping its own time",
    ),
    (
        "cpu.py",
        "        self.load_dest, self.count_phase = state.load_dest, state.count_phase\n",
        "        self.count_phase = state.count_phase\n",
        "a restore losing the load interlock's register",
    ),
    (
        "cache.py",
        "        self.time += self._half_pclocks(sclocks) + MISS_AFTER\n        return value\n",
        "        self.time += self._half_pclocks(sclocks)\n        return value\n",
        "an uncached read without the miss's last transfer (decision 61)",
    ),
    # a branch in a taken jump's delay slot (decision 63): from index SLOTS
    (
        "_branch.py",
        "        if gpr[(op >> 21) & 31] == gpr[(op >> 16) & 31]:\n"
        "            self.delay_target = branch_target(self.next_pc, op)\n"
        "        else:  # not taken: the next instruction is still the delay slot (BD, EPC)\n"
        "            self.delay_target = (self.next_pc + 4) & M64\n",
        "        if gpr[(op >> 21) & 31] == gpr[(op >> 16) & 31]:\n"
        "            self.delay_target = branch_target(self.next_pc, op)\n"
        "        else:  # not taken: the next instruction is still the delay slot (BD, EPC)\n"
        "            self.delay_target = (self.pc + 8) & M64\n",
        "a BEQ not taken in a jump's slot ending the jump after one instruction",
    ),
    (
        "_branch.py",
        "        if not self.gpr[(op >> 21) & 31] >> 63:\n"
        "            self.delay_target = branch_target(self.next_pc, op)\n"
        "        else:  #",
        "        if not self.gpr[(op >> 21) & 31] >> 63:\n"
        "            self.delay_target = branch_target(self.pc + 4, op)\n"
        "        else:  #",
        "a taken BGEZ in a jump's slot counting from its own address",
    ),
    (
        "cpu.py",
        "                self.pc = (self.next_pc + 4) & M64\n",
        "                self.pc = (pc + 8) & M64\n",
        "a likely branch not taken in a jump's slot dropping the jump",
    ),
    (
        "_fpu.py",
        "        if self.fcr31 & FCR31_C:\n"
        "            self.delay_target = branch_target(self.next_pc, op)\n"
        "        else:  # not taken: the next instruction is still the delay slot (BD, EPC)\n"
        "            self.delay_target = (self.next_pc + 4) & M64\n",
        "        if self.fcr31 & FCR31_C:\n"
        "            self.delay_target = branch_target(self.next_pc, op)\n"
        "        else:  # not taken: the next instruction is still the delay slot (BD, EPC)\n"
        "            self.delay_target = (self.pc + 8) & M64\n",
        "a BC1T not taken in a jump's slot ending the jump",
    ),
    (
        "_branch.py",
        '        """J target (UM p.435)."""\n'
        "        self.delay_target = (self.next_pc & 0xFFFFFFFFF0000000)",
        '        """J target (UM p.435)."""\n'
        "        self.delay_target = ((self.pc + 4) & 0xFFFFFFFFF0000000)",
        "a J in a jump's slot taking its region from its own address",
    ),
    (
        "_branch.py",
        "        self.gpr[31] = (self.next_pc + 4) & M64\n"
        "        self.delay_target = (self.next_pc & 0xFFFFFFFFF0000000)",
        "        self.gpr[31] = (self.next_pc + 4) & M64\n"
        "        self.delay_target = ((self.pc + 4) & 0xFFFFFFFFF0000000)",
        "a JAL in a jump's slot taking its region from its own address",
    ),
]

#: The first rung-1 fault, the first rung-2 fault, the first rung-3 fault, the first
#: era3-28 fault (nemu64-test's rules), the first rung-4 fault, the first rung-5 fault,
#: the first of decision 63's.
SLOTS = 96
RUNG1 = 16
RUNG2 = 24
RUNG3 = 38
NEMU64 = 46
RUNG4 = 54
RUNG5 = 74


#: Seconds one gate run may take on one mutant (the whole suite takes about 30-60 s on a
#: loaded machine); past it the run is killed and the fault counts as caught.
GATE_LIMIT = 900


def run(fault: tuple[str, str, str, str], python: str, lockstep: list[str] | None = None) -> bool:
    """True when the suite (or, with ``lockstep``, a replayed lockstep) catches ``fault``."""
    name, old, new, _why = fault
    with tempfile.TemporaryDirectory(prefix="vr4300-fault-") as scratch:
        copy = Path(scratch) / "src"
        shutil.copytree(ROOT / "src", copy)
        path = copy / "vr4300_python" / name
        text = path.read_text(encoding="utf-8")
        if text.count(old) != 1:
            raise SystemExit(f"{name}: {old!r} found {text.count(old)} times")
        path.write_text(text.replace(old, new), encoding="utf-8")
        env = {**os.environ, "VR4300_SRC": str(copy), "PYTHONDONTWRITEBYTECODE": "1"}
        if lockstep:
            return any(_replay(stem, python, env) for stem in lockstep)
        try:
            result = subprocess.run(
                [python, "-m", "pytest", "-x", "-q", "-p", "no:cacheprovider", str(ROOT / "tests")],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
                check=False,
                timeout=GATE_LIMIT,
            )
        except subprocess.TimeoutExpired:
            return True  # a hang is a catch
        return result.returncode != 0


def _replay(stem: str, python: str, env: dict) -> bool:
    """True when the lockstep over ``stem``'s recording fails under the mutant (rung 2's
    programs, in CP0/ and Exceptions/, replay with ``--rung2``)."""
    tests = ROOT / "reference" / "src" / "krom-n64" / "CPUTest"
    rom = next(p for p in tests.rglob(f"{stem}.*") if p.suffix in (".N64", ".n64"))
    folder = rom.relative_to(tests).parts[0]
    rung2 = folder in ("CP0", "Exceptions")
    recordings = {"CPU": "regs", "CP1": "regs-rung3"}.get(folder, "regs-rung2")
    record = ROOT / "tests" / "mame_traces" / recordings / f"{stem}.zst"
    # --resync: classified differences from MAME pass; an unclassified one fails the run.
    command = [python, str(ROOT / "validation" / "compare_regs.py"), str(rom), "--resync"]
    if folder == "CP1":
        command.append("--rung3")
    if rung2:
        command.append("--rung2")
        command += ["--iterations", "1"] if stem == "COP0Register" else []
    try:
        result = subprocess.run(
            [*command, "--trace", str(record)],
            env=env,
            capture_output=True,
            text=True,
            check=False,
            timeout=GATE_LIMIT,
        )
    except subprocess.TimeoutExpired:
        return True  # a hang is a catch (and fails a clean run, as it should)
    return result.returncode != 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--python", default=sys.executable, help="the interpreter with pytest")
    parser.add_argument("--lockstep", nargs="+", metavar="ROM", help="rung-1 faults by replay")
    parser.add_argument("--rung2-only", action="store_true", help="only rung 2's faults")
    parser.add_argument("--rung3-only", action="store_true", help="only rung 3's faults")
    parser.add_argument("--nemu64-only", action="store_true", help="only era3-28's faults")
    parser.add_argument("--rung4-only", action="store_true", help="only rung 4's faults")
    parser.add_argument("--rung5-only", action="store_true", help="only rung 5's faults")
    parser.add_argument("--slots-only", action="store_true", help="only decision 63's faults")
    args = parser.parse_args()
    if args.list:
        for name, _old, _new, why in FAULTS:
            print(f"{name:12} {why}")
        return 0
    missed = 0
    faults = FAULTS[RUNG1:] if args.lockstep else FAULTS
    if args.rung2_only:
        faults = FAULTS[RUNG2:RUNG3]
    if args.rung3_only:
        faults = FAULTS[RUNG3:NEMU64]
    if args.nemu64_only:
        faults = FAULTS[NEMU64:RUNG4]
    if args.rung4_only:
        faults = FAULTS[RUNG4:RUNG5]
    if args.rung5_only:
        faults = FAULTS[RUNG5:SLOTS]
    if args.slots_only:
        faults = FAULTS[SLOTS:]
    if args.lockstep:
        clean = {**os.environ, "VR4300_SRC": str(ROOT / "src")}
        failing = [stem for stem in args.lockstep if _replay(stem, args.python, clean)]
        if failing:
            raise SystemExit(f"the unchanged core already fails the lockstep on {failing}")
    for fault in faults:
        caught = run(fault, args.python, args.lockstep)
        missed += not caught
        print(f"{'caught' if caught else 'MISSED'}  {fault[0]:12} {fault[3]}", flush=True)
    print(f"seeded faults: {len(faults) - missed} / {len(faults)} caught")
    return 0 if missed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
