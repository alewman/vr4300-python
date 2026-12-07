# SPDX-License-Identifier: MIT
"""Rung 0: the decode table is the manual's figures, generated, complete and exact.

Every cell of UM Figure 16-1 (pp. 544-545) and Figure 17-3 (pp. 613-614), as transcribed in
``data/um-opcode-figures.txt``, decodes to its own row whatever the instruction's other
bits are; reserved cells raise what the figure's key says; the handlers that exist live in
their family's module and cite their page.
"""

from __future__ import annotations

import ast
import importlib.util
import random
from pathlib import Path

import pytest

from vr4300_python import _decode
from vr4300_python._decode import (
    COP1_FMT, COP_RS, COP_RT, CP0_FUNCTION, PRIMARY, REGIMM, SPECIAL, all_forms, decode,
)  # fmt: skip
from vr4300_python.cpu import EXC_CPU, EXC_FPE, EXC_RI, VR4300, gate

ROOT = Path(__file__).resolve().parents[1]
SRC = Path(_decode.__file__).resolve().parent


def _generator():
    spec = importlib.util.spec_from_file_location("gen_decode", ROOT / "scripts" / "gen_decode.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


GEN = _generator()
TABLES, FORMATS = GEN.parse(GEN.DATA.read_text(encoding="utf-8"))


def test_the_committed_table_is_the_generated_one():
    assert (SRC / "_decode.py").read_text(encoding="utf-8") == GEN.render()


def test_the_transcription_is_whole_and_consistent():
    # Every figure table has its 64 or 32 cells, every row a page, and Figure 17-3's
    # Opcode table names the same cells as Figure 16-1's (pp. 544, 613).
    assert GEN.check_consistency(TABLES) == []
    pages = {cell.page for table in TABLES.values() for cell in table}
    assert pages == {544, 545, 613, 614}
    assert len(FORMATS) == 21  # every computational function of Table 17-5 but C's 16 conds


# -- every cell decodes to its own row ------------------------------------------------


def _cells():
    """(table, key, fixed bits, mask of the bits the decoder looks at, the Form)."""
    out = []
    top, rs_, rt_, fn = 0x3F << 26, 0x1F << 21, 0x1F << 16, 0x3F
    for key in range(64):
        out.append(("primary", key, key << 26, top, PRIMARY[key]))
        out.append(("special", key, key, top | fn, SPECIAL[key]))
        out.append(
            (
                "cp0_function",
                key,
                (0x10 << 26) | (1 << 25) | key,
                top | (1 << 25) | fn,
                CP0_FUNCTION[key],
            )
        )
    for key in range(32):
        out.append(("regimm", key, (1 << 26) | (key << 16), top | rt_, REGIMM[key]))
    for z in range(3):
        for key in range(32):
            fixed = ((0x10 + z) << 26) | (key << 21)
            out.append((f"cop{z}_rs", key, fixed, top | rs_, COP_RS[z][key]))
            out.append(
                (
                    f"cop{z}_rt",
                    key,
                    ((0x10 + z) << 26) | (8 << 21) | (key << 16),
                    top | rs_ | rt_,
                    COP_RT[z][key],
                )
            )
    for code, table in COP1_FMT.items():
        for key in range(64):
            out.append(
                (table[0].table, key, (0x11 << 26) | (code << 21) | key, top | rs_ | fn, table[key])
            )
    return out


CELLS = _cells()


@pytest.mark.parametrize(
    "table,key,fixed,mask,form", CELLS, ids=[f"{c[0]}-{c[1]:02x}" for c in CELLS]
)
def test_every_cell_decodes_to_its_row(table, key, fixed, mask, form):
    rng = random.Random(f"{table}{key}")
    free = ~mask & 0xFFFFFFFF  # for CP0 functions: bits 24-6, under CO (bit 25)
    for bits in (0, free, *(rng.getrandbits(32) & free for _ in range(8))):
        decoded = decode(fixed | bits)
        if form.handler:  # a cell that runs: the word decodes to it
            assert decoded is form, (hex(fixed | bits), decoded, form)
        else:  # a cell that selects a further table: the word decodes inside that table
            assert decoded.table != table or decoded.key != key


def test_the_tables_hold_every_slot():
    assert len(PRIMARY) == len(SPECIAL) == len(CP0_FUNCTION) == 64
    assert len(REGIMM) == 32
    assert all(len(t) == 32 for t in COP_RS) and all(len(t) == 32 for t in COP_RT)
    assert sorted(COP1_FMT) == [16, 17, 20, 21] and all(len(t) == 64 for t in COP1_FMT.values())
    assert len(all_forms()) == 64 * 3 + 32 * 7 + 64 * 4


def _count(table, handler):
    return sum(f.handler == handler for f in table)


def test_reserved_cells_raise_what_the_key_says():
    # Figure 16-1: asterisks and gammas are RI, xi is RI (CP0 function 10h), phi is not.
    # Counted by hand from the figure (p.544): primary 13h, 1Ch-1Fh, 33h, 3Bh; SPECIAL
    # 01h 05h, 0Ah 0Bh 0Eh, 15h, 28h 29h, 35h 37h, 39h 3Dh; REGIMM 04h-07h, 0Dh 0Fh,
    # 14h-17h, 18h-1Fh.
    assert _count(PRIMARY, "_reserved") == 7
    assert _count(SPECIAL, "_reserved") == 12
    assert _count(REGIMM, "_reserved") == 18
    for z in (0, 2):  # COPz rs gammas: 03h, 07h, 09h-0Fh; COPz rt gammas: 04h-1Fh
        assert _count(COP_RS[z], "_reserved") == 9
        assert _count(COP_RT[z], "_reserved") == 28
    assert CP0_FUNCTION[0x10].handler == "_reserved" and CP0_FUNCTION[0x10].marks == "x"
    assert _count(CP0_FUNCTION, "_phi") == 64 - 6  # all but TLBR TLBWI TLBWR TLBP ERET xi
    # Figure 17-3: the rs gammas (03h, 07h, 09h-0Fh, 12h, 13h, 16h-1Fh) are the FPU's
    # unimplemented operation; the br asterisks (04h-1Fh) say RI, but the console raises
    # the unimplemented operation there too (TEST ROM: nemu64-test, decision 38).
    assert _count(COP_RS[1], "_fpu_unimplemented") == 9 + 12
    assert _count(COP_RT[1], "_fpu_unimplemented") == 28
    for table in COP1_FMT.values():
        gammas = sum(f.marks == "g" for f in table)
        assert gammas == 64 - 16 - 4 - 16  # function rows 2, 3, 5 and 4's four gammas
        assert all(f.handler == "_fpu_unimplemented" for f in table if f.marks in ("g", "fmt"))


def test_formats_follow_each_instructions_page():
    # e.g. CVT.S is valid from D, W, L (UM p.577), not from S; C.cond only S and D (p.565).
    s, d, w, long_ = (COP1_FMT[code] for code in (16, 17, 20, 21))
    assert s[0x20].marks == "fmt" and d[0x20].handler == "_op_cvt_s_d"
    assert w[0x20].handler == "_op_cvt_s_w" and long_[0x20].handler == "_op_cvt_s_l"
    assert w[0x30].marks == "fmt" and s[0x32].handler == "_op_c_s" and d[0x3F].handler == "_op_c_d"
    assert long_[0x21].marks == "h"  # the L format carries eta (Figure 17-3)
    assert w[0x00].mnemonic == "ADD.W" and w[0x00].handler == "_fpu_unimplemented"


def test_named_rows_and_pages():
    assert PRIMARY[0x2F].mnemonic == "CACHE" and PRIMARY[0x2F].marks == "d"
    assert PRIMARY[0x2F].page == 402
    assert SPECIAL[0x0F].mnemonic == "SYNC" and SPECIAL[0x0F].page == 524
    assert CP0_FUNCTION[0x18].mnemonic == "ERET" and CP0_FUNCTION[0x18].marks == "c"
    assert COP_RS[0][1].mnemonic == "DMFC0" and COP_RS[0][1].marks == "e"
    assert COP_RS[1][1].mnemonic == "DMFC1" and COP_RS[1][1].marks == "h"
    assert COP_RT[0][3].mnemonic == "BC0TL" and COP_RT[1][2].mnemonic == "BC1FL"
    assert decode(0x46220005).mnemonic == "ABS.D"
    assert decode(0x46800020).mnemonic == "CVT.S.W"
    assert decode(0x4A123456).handler == "_op_cop2"
    # every executable form cites its figure and, unless it is a figure-only cell, a page
    for form in all_forms():
        assert form.figure.split()[0] in ("16-1", "17-3")
        if form.handler not in ("", "_reserved", "_phi", "_fpu_unimplemented"):
            assert form.page or form.mnemonic in ("DMFC2", "DMTC2"), form


# -- the marks' checks before a handler runs -------------------------------------------

KERNEL32, USER32, USER64 = 0x00000000, 0x00000010, 0x00000030  # KSU, UX (UM 6.3.5)
CU1 = 1 << 29


@pytest.mark.parametrize("word,status,expected", [
    (0x0000002D, KERNEL32, -1),          # DADDU: epsilon, Kernel mode: runs
    (0x0000002D, USER32, EXC_RI),        # ... 32-bit User mode: RI
    (0x0000002D, USER64, -1),            # ... 64-bit User mode (UX): runs
    (0x40086000, USER64, EXC_CPU),       # MFC0 in User mode, CU0 clear
    (0x40086000, KERNEL32, -1),          # ... Kernel mode: CP0 always usable
    (0xBC800010, USER64 | (1 << 28), -1),  # CACHE with CU0 in User mode
    (0x44080000, KERNEL32, EXC_CPU),     # MFC1 with CU1 clear, even in Kernel mode
    (0x44080000, KERNEL32 | CU1, -1),
    (0x44280000, USER32 | CU1, EXC_FPE),  # DMFC1: eta in 32-bit User mode
    (0x46A00020, USER32 | CU1, EXC_FPE),  # CVT.S.L: the L format is eta
    (0x46A00020, USER64 | CU1, -1),
])  # fmt: skip
def test_gate(word, status, expected):
    assert gate(decode(word), status)[0] == expected


# -- the handlers that exist: their family's module, their page ------------------------


def _handlers() -> dict[str, tuple[str, str]]:
    found: dict[str, tuple[str, str]] = {}
    for path in sorted(SRC.glob("_*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.FunctionDef) and (
                node.name.startswith("_op_") or node.name in GEN_HANDLERS
            ):
                assert node.name not in found, f"{node.name} defined twice"
                found[node.name] = (path.name, ast.get_docstring(node) or "")
    return found


GEN_HANDLERS = {"_reserved", "_phi", "_fpu_unimplemented"}
HANDLERS = _handlers()
FORMS_BY_HANDLER: dict[str, list] = {}
for _form in all_forms():
    if _form.handler:
        FORMS_BY_HANDLER.setdefault(_form.handler, []).append(_form)


@pytest.mark.parametrize("name", sorted(HANDLERS))
def test_handler_lives_in_its_family_and_cites_its_page(name):
    module, doc = HANDLERS[name]
    forms = FORMS_BY_HANDLER[name]
    assert {f"_{form.family}.py" for form in forms} == {module}
    for form in forms:
        cited = f"p.{form.page}" if form.page else form.figure.split()[0]
        assert cited in doc or f"p.{form.figure.split('p.')[1]}" in doc, (name, cited)


def test_no_handler_outside_the_table():
    assert set(HANDLERS) <= set(FORMS_BY_HANDLER)


def test_every_handler_name_is_dispatchable_or_pending():
    # Rung 0 builds the reserved, phi and unimplemented cells and SYNC; the others come
    # with their rungs. The step raises NotImplementedError for those, never guesses.
    core = VR4300.__new__(VR4300)
    built = {name for name in FORMS_BY_HANDLER if hasattr(core, name)}
    assert built == set(HANDLERS)
    assert {"_reserved", "_phi", "_fpu_unimplemented", "_op_sync"} <= built
