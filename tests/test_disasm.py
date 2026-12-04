# SPDX-License-Identifier: MIT
"""The disassembler's text, on lines MAME 0.285 printed (OBSERVED, tier 5: the krom CPUADD
trace and the dasm probe, docs/disassembler.md), and the full comparisons when the
recordings are present (rung 0)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from vr4300_python.disasm import disassemble

ROOT = Path(__file__).resolve().parents[1]
TRACES = ROOT / "tests" / "mame_traces"

# (word, address, MAME's text): the CPUADD trace's forms, then the probe's.
SAMPLES = [
    (0x34080008, 0x80001004, "li        $t0,0x0008"),
    (0xAC8807FC, 0x80001008, "sw        $t0,0x7fc($a0)"),
    (0x3C04A440, 0x8000100C, "lui       $a0,0xa440"),
    (0x35080243, 0x80001014, "ori       $t0,$t0,0x0243"),
    (0xAC880000, 0x80001018, "sw        $t0,0($a0)"),
    (0x1485FFFE, 0x800010B0, "bne       $a0,$a1,0x800010ac"),
    (0x20840004, 0x800010B4, "addi      $a0,$a0,4"),
    (0x80CB0000, 0x800010DC, "lb        $t3,0($a2)"),
    (0x000B5A00, 0x800010E4, "sll       $t3,$t3,8"),
    (0x01655820, 0x800010E8, "add       $t3,$t3,$a1"),
    (0x1520FFFB, 0x800010FC, "bnez      $t1,0x800010ec"),
    (0x2129FFFF, 0x80001100, "addi      $t1,$t1,-1"),
    (0x2084B020, 0x80001114, "addi      $a0,$a0,-0x4fe0"),
    (0x000B6102, 0x800013E8, "srl       $t4,$t3,4"),
    (0x318C000F, 0x800013EC, "andi      $t4,$t4,0x000f"),
    (0x1DA00003, 0x800013F4, "bgtz      $t5,0x80001404"),
    (0x08000502, 0x800013FC, "j         0x80001408"),
    (0x00000000, 0x80001400, "nop"),
    (0x1109001D, 0x80001810, "beq       $t0,$t1,0x80001888"),
    # the probe (every cell of the decode table)
    (0x42000001, 0x80380078, "tlbr"),
    (0x43FFFFC1, 0x8038007C, "cop0      0x1ffffc1"),
    (0x42000018, 0x803806F0, "eret"),
    (0x42000010, 0x803804B4, "cop0      0x0000010"),  # xi: MAME prints rfe, see below
    (0x10000000, 0x80380120, "b         0x80380124"),
    (0x14000000, 0x80380168, "bnez      $0,0x8038016c"),
    (0x50000000, 0x803805A0, "beqzl     $0,0x803805a4"),
    (0x04110000, 0x80381398, "bal       0x8038139c"),
    (0x24000000, 0x80380288, "li        $0,0"),
    (0x24A965F8, 0x80380294, "addiu     $t1,$a1,0x65f8"),
    (0x27D18FDB, 0x80380298, "addiu     $s1,$fp,-0x7025"),
    (0x2408000A, 0x80384094, "li        $t0,0xa"),
    (0x24080009, 0x80384084, "li        $t0,9"),
    (0x34000000, 0x803803A8, "li        $0,0x0000"),
    (0x00000009, 0x803802A0, "jalr      $0,$0"),
    (0x02F38089, 0x803802B0, "jalr      $s7,$s0"),
    (0x03FFFFC9, 0x803802A4, "jalr      $ra"),
    (0x000F7721, 0x80380970, "move      $t6,$t7"),
    (0x03FFFFE1, 0x80380964, "addu      $ra,$ra,$ra"),
    (0x001E1462, 0x803809B8, "neg       $v0,$fp"),
    (0x001BD667, 0x80380B20, "not       $k0,$k1"),
    (0x03FFFFCC, 0x8038037C, "syscall"),
    (0x01CCD7F0, 0x80380DA0, "tge       $t6,$t4"),
    (0x0000003C, 0x803810F8, "dsll      $0,$0,32"),
    (0x028AFD3C, 0x80381104, "dsll      $ra,$t2,52"),
    (0xBE9D39F9, 0x80380D4C, "cache     Unknown 29,$s4(0x39f9)"),
    (0xBC950010, 0x80383F54, "cache     Hit_WB_Invalid_D,$a0(0x10)"),
    (0x40086000, 0x80383FE0, "mfc0      $t0,SR"),
    (0x40A88800, 0x8038400C, "dmtc0     $t0,LLAddr"),
    (0x4451A5B4, 0x803804D0, "cfc1      $s1,ccr20"),
    (0x45000000, 0x80381E00, "bc1f      0x80381e04,0"),
    (0x45036BFB, 0x80381E58, "bc1tl     0x8039ce48,0"),
    (0x461EBAF0, 0x80382B88, "c.f.s     f23,f30,2"),
    (0x46142420, 0x80382A08, "cvt.s.s   f16,f4"),
    (0x46000000, 0x80000000, "add.s     f0,f0,f0"),
    (0xC7FFFFFF, 0x80000000, "lwc1      f31,-1($ra)"),
    (0xCBFFFFFF, 0x80000000, "lwc2      cpr31,-1($ra)"),
    (0x480A3DD5, 0x80382108, "mfc2      $t2,cpr7"),
    (0x4A1ED702, 0x80382288, "cop2      0x01ed702"),
    (0x49000000, 0x803821C0, "bc2f      0x803821c4"),
    (0x00000005, 0x80000000, ".word     0x00000005 /*invalid*/"),
    (0x46000010, 0x80000000, "cop1      0x0000010"),
]


@pytest.mark.parametrize("word,address,text", SAMPLES, ids=[f"{s[0]:08x}" for s in SAMPLES])
def test_matches_mame_text(word, address, text):
    assert disassemble(word, address) == text


@pytest.mark.parametrize("word,ours,mame", [
    (0x42000010, "cop0      0x0000010", "rfe"),  # CP0 function 10h: xi, RI on the VR4300
    (0x0000000A, ".word     0x0000000a /*invalid*/", "movz      $0,$0,$0"),  # MIPS IV
    (0x45040000, ".word     0x45040000 /*invalid*/", "bc1f      0x80000004,1"),  # br rt 04h: *
    (0x41020000, "bc0fl     0x80000004", ".word     0x41020000 /*invalid*/"),  # MAME lacks it
])  # fmt: skip
def test_known_differences_stay_ours(word, ours, mame):
    # Where MAME's MIPS core and the VR4300's figure disagree, the text is the VR4300's;
    # scripts/compare_disasm.py counts these as known classes.
    assert disassemble(word, 0x80000000) == ours != mame


def _compare():
    spec = importlib.util.spec_from_file_location(
        "compare_disasm", ROOT / "scripts" / "compare_disasm.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_every_trace_line_matches_mame():
    traces = sorted(TRACES.glob("*/T.trace"))
    if not traces:
        pytest.skip("no MAME trace (scripts/mame_trace.py --opcode --no-regs)")
    module = _compare()
    for path in traces:
        lines, matched, _pairs, _words, classes = module.compare_trace(path, 0)
        assert lines and not [c for c in classes if c.startswith("bug")], (path, dict(classes))


def test_every_probe_word_matches_mame_or_a_known_class():
    probe = TRACES / "dasm-probe"
    if not (probe / "dasm.txt").exists():
        pytest.skip("no probe (scripts/mame_dasm_probe.py)")
    total, matched, classes = _compare().compare_probe(probe, 0)
    assert total and not [c for c in classes if c.startswith("bug")], dict(classes)
