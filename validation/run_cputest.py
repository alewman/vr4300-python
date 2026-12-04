#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Run validation/compare_regs.py over every ROM of krom's CPUTest/CPU folder (rung 1's
gate, docs/status.md), a few at a time, and print one line per ROM.

    nice taskset -c 0-19,21-31 python3 validation/run_cputest.py --live --jobs 4
    nice taskset -c 0-19,21-31 python3 validation/run_cputest.py            # replay recordings

``--live`` runs MAME (MAME_ROMPATH) and records each compared trace to
``tests/mame_traces/regs/<ROM>.zst`` (ignored); without it the recordings are replayed.
Each run has its own timeout. Exit 0 when every ROM passes.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CPUTEST = ROOT / "reference" / "src" / "krom-n64" / "CPUTest" / "CPU"
RECORDINGS = ROOT / "tests" / "mame_traces" / "regs"
PYPY = Path.home() / ".local" / "bin" / "pypy3.11"


def roms() -> list[Path]:
    return sorted(CPUTEST.rglob("*.N64"))


def one(
    rom: Path, live: bool, timeout: int, python: str, extra: list[str]
) -> tuple[Path, int, str]:
    record = RECORDINGS / f"{rom.stem}.zst"
    if live:
        source = ["--live", "--record", str(record), "--work", str(RECORDINGS / f"work-{rom.stem}")]
    else:
        source = ["--trace", str(record)]
    command = [python, str(ROOT / "validation" / "compare_regs.py"), str(rom), *source, *extra]
    env = {**os.environ, "PYPY_GC_NURSERY": "1M"}
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, timeout=timeout, env=env, check=False
        )
    except subprocess.TimeoutExpired:
        return rom, 124, "timeout"
    return rom, result.returncode, result.stdout + result.stderr[-2000:]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--timeout", type=int, default=3600, help="seconds per ROM")
    parser.add_argument("--only", nargs="*", help="ROM stems to run (default: all)")
    parser.add_argument("--python", default=str(PYPY) if PYPY.exists() else sys.executable)
    parser.add_argument("extra", nargs="*", help="passed to compare_regs.py (after --)")
    args = parser.parse_args()
    RECORDINGS.mkdir(parents=True, exist_ok=True)
    chosen = [r for r in roms() if not args.only or r.stem in args.only]
    failed = 0
    with ThreadPoolExecutor(args.jobs) as pool:
        jobs = [
            pool.submit(one, r, args.live, args.timeout, args.python, args.extra) for r in chosen
        ]
        for job in jobs:
            rom, code, output = job.result()
            failed += code != 0
            summary = [line for line in output.splitlines() if line.startswith("lockstep")]
            print(
                f"{'PASS' if code == 0 else 'FAIL'} {rom.stem:14} {summary[-1] if summary else ''}",
                flush=True,
            )
            (RECORDINGS / f"{rom.stem}.out").write_text(output, encoding="utf-8")
    print(f"{len(chosen) - failed} / {len(chosen)} ROMs pass")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
