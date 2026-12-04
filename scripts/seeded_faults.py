#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Rung 0's gate proves it can fail: one-line faults, each run through pytest, each caught.

Each fault copies ``src/`` to a fresh scratch directory (fresh timestamps, the 2026-11-13
lesson), changes one line, and runs the test suite against the copy (``VR4300_SRC``). A
fault the suite does not catch is printed as a blind spot and the script exits 1. The
handler lint's own seeded faults are in tests/test_handler_subset.py.

    python scripts/seeded_faults.py            # all faults
    python scripts/seeded_faults.py --list

Rung 1: ``--lockstep ROM...`` runs each rung-1 fault (the ones after ``RUNG1``) through
validation/compare_regs.py instead, replaying each ROM's recording
(``tests/mame_traces/regs/<ROM>.zst``); a fault is caught when any replay fails.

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
    ("cpu.py", "        self.gpr[0] = 0  #", "        pass  #", "r0 hardwired to zero"),
    (
        "cpu.py",
        "block_read(paddr, 2, LOAD)",
        "block_read(paddr, 4, LOAD)",
        "an uncached doubleword is a 2-word block",
    ),
    ("bus.py", "{1.5: 3, 2: 4", "{1.5: 2, 2: 4", "SClock to half-PClock at 1:1.5"),
    ("_system.py", "        self._exception(EXC_RI)", "        pass", "reserved cells raise RI"),
    ("_fpu.py", "FCR31_CAUSE_E = 1 << 17", "FCR31_CAUSE_E = 1 << 16", "the E cause bit"),
    # rung 1 (era3-05): the four the brief names, and a few more (from index RUNG1)
    (
        "cpu.py",
        "        elif target >= 0:\n            self.pc = target\n",
        "        elif self.delay_target >= 0:\n            self.pc = self.delay_target\n"
        "            self.delay_target = -1\n",
        "a taken branch's delay slot skipped",
    ),
    (
        "cpu.py",
        "self.pc = (pc + 8) & M64  # a likely",
        "self.pc = (pc + 4) & M64  # a likely",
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
        "return (pc + 4 + (sext16(op) << 2)) & M64",
        "return (pc + (sext16(op) << 2)) & M64",
        "branch target from the branch, not its slot",
    ),
]

#: The first rung-1 fault.
RUNG1 = 16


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
        result = subprocess.run(
            [python, "-m", "pytest", "-x", "-q", "-p", "no:cacheprovider", str(ROOT / "tests")],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        return result.returncode != 0


def _replay(stem: str, python: str, env: dict) -> bool:
    """True when the lockstep over ``stem``'s recording fails under the mutant."""
    rom = next((ROOT / "reference" / "src" / "krom-n64" / "CPUTest").rglob(f"{stem}.N64"))
    record = ROOT / "tests" / "mame_traces" / "regs" / f"{stem}.zst"
    # --resync: classified differences from MAME pass; an unclassified one fails the run.
    command = [python, str(ROOT / "validation" / "compare_regs.py"), str(rom), "--resync"]
    result = subprocess.run(
        [*command, "--trace", str(record)], env=env, capture_output=True, text=True, check=False
    )
    return result.returncode != 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--python", default=sys.executable, help="the interpreter with pytest")
    parser.add_argument("--lockstep", nargs="+", metavar="ROM", help="rung-1 faults by replay")
    args = parser.parse_args()
    if args.list:
        for name, _old, _new, why in FAULTS:
            print(f"{name:12} {why}")
        return 0
    missed = 0
    faults = FAULTS[RUNG1:] if args.lockstep else FAULTS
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
