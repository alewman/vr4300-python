#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Generate src/vr4300_python/_decode.py, the VR4300 decode table, from the manual's figures.

Input: ``data/um-opcode-figures.txt``, a hand transcription of UM Figure 16-1 "VR4300
Opcode Bit Encoding" (pages 544-545) and Figure 17-3 "Bit Encoding for FPU Instructions"
(pages 613-614), one line per figure row with its printed page, plus the formats each FPU
function accepts (chapter 17, one page each). NEC VR4300 User's Manual U10504EJ7V0UMJ1:
facts only, cited by page (tier 2, DOC). No emulator's tables were read.

This script adds, for each cell of the figures:

- the concrete mnemonic (``MFC0`` from the COPz figure's ``MF`` under COP0, ``ADD.S`` from
  the FPU function ``ADD`` under format S, ``C.EQ.D``, ``CVT.S.W``);
- the handler name and the module (family) that holds it;
- the page of the instruction's own description in chapter 16 or 17 (``PAGES`` below,
  read from the manual's page headers 2026-12-04).

    python scripts/gen_decode.py            # rewrite src/vr4300_python/_decode.py
    python scripts/gen_decode.py --check    # exit 1 if the file is stale

tests/test_decode.py regenerates the text and compares it with the file, so the table
cannot drift from the transcription.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "um-opcode-figures.txt"
TARGET = ROOT / "src" / "vr4300_python" / "_decode.py"

#: Figure marks (data file key): the reserved kinds, and the marks on valid words.
RESERVED = {"*": "*", "g": "g", "f": "f", "x": "x"}
MARKS = {"e", "d", "c", "h"}

#: Each instruction's own page in UM chapter 16 (CPU) or 17 (FPU), from the page headers.
#: The coprocessor forms of chapter 16 are written with z (``MFCz``) except where a page
#: exists for the coprocessor itself (``MFC0``, ``DMFC0``, ``MTC0``, ``DMTC0``; chapter 17's
#: ``MFC1``...). 0: no page describes it (DMFC2 and DMTC2: the figure only).
PAGES = {
    "ADD": 371, "ADDI": 372, "ADDIU": 373, "ADDU": 374, "AND": 375, "ANDI": 376,
    "BCzF": 377, "BCzFL": 379, "BCzT": 381, "BCzTL": 384,
    "BEQ": 385, "BEQL": 386, "BGEZ": 387, "BGEZAL": 388, "BGEZALL": 389, "BGEZL": 390,
    "BGTZ": 391, "BGTZL": 392, "BLEZ": 393, "BLEZL": 394, "BLTZ": 395, "BLTZAL": 396,
    "BLTZALL": 397, "BLTZL": 398, "BNE": 399, "BNEL": 400, "BREAK": 401, "CACHE": 402,
    "CFCz": 406, "COPz": 407, "CTCz": 408, "DADD": 409, "DADDI": 410, "DADDIU": 411,
    "DADDU": 412, "DDIV": 413, "DDIVU": 414, "DIV": 415, "DIVU": 417, "DMFC0": 419,
    "DMTC0": 420, "DMULT": 421, "DMULTU": 422, "DSLL": 423, "DSLLV": 424, "DSLL32": 425,
    "DSRA": 426, "DSRAV": 427, "DSRA32": 428, "DSRL": 429, "DSRLV": 430, "DSRL32": 431,
    "DSUB": 432, "DSUBU": 433, "ERET": 434, "J": 435, "JAL": 436, "JALR": 437, "JR": 438,
    "LB": 439, "LBU": 440, "LD": 441, "LDCz": 442, "LDL": 444, "LDR": 447, "LH": 450,
    "LHU": 451, "LL": 452, "LLD": 454, "LUI": 457, "LW": 458, "LWCz": 459, "LWL": 461,
    "LWR": 464, "LWU": 467, "MFC0": 469, "MFCz": 470, "MFHI": 472, "MFLO": 473,
    "MTC0": 474, "MTCz": 475, "MTHI": 477, "MTLO": 478, "MULT": 479, "MULTU": 481,
    "NOR": 483, "OR": 484, "ORI": 485, "SB": 486, "SC": 487, "SCD": 489, "SD": 491,
    "SDCz": 493, "SDL": 495, "SDR": 498, "SH": 501, "SLL": 503, "SLLV": 504, "SLT": 505,
    "SLTI": 506, "SLTIU": 507, "SLTU": 508, "SRA": 509, "SRAV": 510, "SRL": 511,
    "SRLV": 512, "SUB": 513, "SUBU": 514, "SW": 515, "SWCz": 516, "SWL": 518, "SWR": 521,
    "SYNC": 524, "SYSCALL": 525, "TEQ": 526, "TEQI": 527, "TGE": 528, "TGEI": 529,
    "TGEIU": 530, "TGEU": 531, "TLBP": 532, "TLBR": 533, "TLBWI": 534, "TLBWR": 535,
    "TLT": 536, "TLTI": 537, "TLTIU": 538, "TLTU": 539, "TNE": 540, "TNEI": 541,
    "XOR": 542, "XORI": 543,
    # chapter 17 (FPU): the moves, branches, loads and stores; the computational
    # instructions' pages are on their "formats" lines in the data file.
    "BC1F": 561, "BC1FL": 562, "BC1T": 563, "BC1TL": 564, "CFC1": 571, "CTC1": 572,
    "DMFC1": 582, "DMTC1": 584, "LDC1": 590, "LWC1": 592, "MFC1": 594, "MTC1": 596,
    "SDC1": 603, "SWC1": 607,
}  # fmt: skip

#: Which module holds each CPU mnemonic's handler (one family per module, isa.md).
FAMILY_OF = {
    "arith": "ADD ADDU ADDI ADDIU SUB SUBU DADD DADDU DADDI DADDIU DSUB DSUBU SLT SLTU SLTI "
             "SLTIU LUI",
    "logic": "AND ANDI OR ORI XOR XORI NOR",
    "shift": "SLL SRL SRA SLLV SRLV SRAV DSLL DSRL DSRA DSLLV DSRLV DSRAV DSLL32 DSRL32 DSRA32",
    "muldiv": "MFHI MTHI MFLO MTLO MULT MULTU DIV DIVU DMULT DMULTU DDIV DDIVU",
    "branch": "J JAL JR JALR BEQ BNE BLEZ BGTZ BEQL BNEL BLEZL BGTZL BLTZ BGEZ BLTZL BGEZL "
              "BLTZAL BGEZAL BLTZALL BGEZALL",
    "trap": "TGE TGEU TLT TLTU TEQ TNE TGEI TGEIU TLTI TLTIU TEQI TNEI SYSCALL BREAK",
    "loadstore": "LB LH LWL LW LBU LHU LWR LWU SB SH SWL SW SDL SDR SWR LL LLD SC SCD LD SD "
                 "LDL LDR",
    "system": "CACHE SYNC LWC2 SWC2 LDC2 SDC2",
    "fpu": "LWC1 SWC1 LDC1 SDC1",
}  # fmt: skip
FAMILY = {m: family for family, names in FAMILY_OF.items() for m in names.split()}

#: The figure's mark on a reserved cell -> (handler, what the figure says it does).
RESERVED_HANDLER = {
    "*": "_reserved",  # 16-1 and 17-3: reserved instruction exception
    "g": "_reserved",  # 16-1: reserved instruction exception
    "x": "_reserved",  # 16-1: reserved instruction exception on the VR4300
    "f": "_phi",  # 16-1: invalid, no exception
}
#: 17-3's gamma, and a (format, function) pair chapter 17 does not list: the FPU's
#: unimplemented operation exception (Figure 17-3 key; the pair: provisional, see
#: docs/decode.md).
FPU_UNIMPLEMENTED = "_fpu_unimplemented"

FMTS = {16: "S", 17: "D", 20: "W", 21: "L"}


class Cell(NamedTuple):
    word: str  # the figure's word, without its mark ("" for a reserved or blank cell)
    mark: str  # "", one of RESERVED or MARKS, or "-" (a blank cell of 17-3's Opcode table)
    page: int  # the figure's printed page


class Form(NamedTuple):
    mnemonic: str
    table: str
    key: int
    handler: str
    family: str
    marks: str
    figure: str
    page: int


def parse(text: str) -> tuple[dict[str, list[Cell]], dict[str, tuple[tuple[str, ...], int]]]:
    """The figure tables (64 or 32 cells each, in field order) and the FPU format lists."""
    tables: dict[str, list[Cell]] = {}
    figures: dict[str, str] = {}
    formats: dict[str, tuple[tuple[str, ...], int]] = {}
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.split("#", 1)[0].split()
        if not line:
            continue
        if line[0] == "table":
            name, figure = line[1], line[4]
            tables[name] = []
            figures[name] = figure
            continue
        if line[0] == "formats":
            formats[line[1]] = (tuple(line[2].split(",")), int(line[3][1:]))
            continue
        name, row, *cells, page = line
        if name not in tables or len(cells) != 8 or not page.startswith("p"):
            raise ValueError(f"line {number}: {raw!r}")
        if int(row) * 8 != len(tables[name]):
            raise ValueError(f"line {number}: row {row} out of order")
        for cell in cells:
            if cell in RESERVED or cell == "-":
                tables[name].append(Cell("", cell, int(page[1:])))
            elif ":" in cell:
                word, mark = cell.split(":")
                if mark not in MARKS:
                    raise ValueError(f"line {number}: mark {mark!r}")
                tables[name].append(Cell(word, mark, int(page[1:])))
            else:
                tables[name].append(Cell(cell, "", int(page[1:])))
    return tables, formats


def _figure(name: str, cell: Cell) -> str:
    return f"{'17-3' if name.startswith('fpu') else '16-1'} p.{cell.page}"


def _reserved(table: str, key: int, cell: Cell, figure: str) -> Form:
    if figure.startswith("17-3") and cell.mark == "g":
        handler, family = FPU_UNIMPLEMENTED, "fpu"
    elif table == "cop1_rt":
        # BC1 with rt 4-31: the figure's asterisk says Reserved Instruction (p.614), but
        # with CU1 set the console raises the FPU's unimplemented operation (TEST ROM:
        # nemu64-test 9a8b9f7 exception_instructions/reserved.rs, "the BC1 reserved branch
        # conditions" among "Reserved COP1 encodings raise FPE (unimplemented)"; found by
        # n64-python's run, era3-28, decision 38).
        handler, family = FPU_UNIMPLEMENTED, "fpu"
    else:
        handler = RESERVED_HANDLER[cell.mark]
        family = "system"
    return Form("", table, key, handler, family, cell.mark, figure, 0)


def _cpu(table: str, key: int, cell: Cell, figure: str) -> Form:
    word = cell.word
    family = FAMILY[word]
    return Form(word, table, key, "_op_" + word.lower(), family, cell.mark, figure, PAGES[word])


def _cop_rs(z: int, word: str) -> tuple[str, int]:
    """COPz rs words (MF, DMF, CF, MT, DMT, CT) as instructions, and their page."""
    mnemonic = f"{word}C{z}"
    for key in (mnemonic, f"{word}Cz"):
        if key in PAGES:
            return mnemonic, PAGES[key]
    return mnemonic, 0


def forms(tables: dict[str, list[Cell]], formats) -> dict[str, list[Form]]:
    """Every cell of every table the decoder uses, as a Form, in field order."""
    out: dict[str, list[Form]] = {}
    for name in ("primary", "special", "regimm"):
        rows = []
        for key, cell in enumerate(tables[name]):
            figure = _figure(name, cell)
            if not cell.word:
                rows.append(_reserved(name, key, cell, figure))
            elif cell.word in ("SPECIAL", "REGIMM") or cell.word.startswith("COP"):
                rows.append(Form(cell.word, name, key, "", "decode", "", figure, 0))
            elif cell.word[:3] in ("LWC", "SWC", "LDC", "SDC"):
                page = PAGES.get(cell.word, PAGES[cell.word[:3] + "z"])
                rows.append(
                    Form(
                        cell.word,
                        name,
                        key,
                        "_op_" + cell.word.lower(),
                        FAMILY[cell.word],
                        cell.mark,
                        figure,
                        page,
                    )
                )
            else:
                rows.append(_cpu(name, key, cell, figure))
        out[name] = rows
    # The coprocessors. COP0 and COP2 follow Figure 16-1's COPz tables; COP1 follows
    # Figure 17-3's own (sub, br), which differ in marks (eta for epsilon; 17-3 gamma is
    # the FPU's unimplemented operation, not RI): docs/decode.md, C6.
    for z in (0, 1, 2):
        rs_table, rt_table = ("fpu_sub", "fpu_br") if z == 1 else ("copz_rs", "copz_rt")
        family = {0: "system", 1: "fpu", 2: "system"}[z]
        rs_rows = []
        for key, cell in enumerate(tables[rs_table]):
            figure = _figure(rs_table, cell)
            table = f"cop{z}_rs"
            if not cell.word:
                rs_rows.append(_reserved(table, key, cell, figure))
            elif cell.word == "BC":
                rs_rows.append(Form(f"BC{z}", table, key, "", "decode", "", figure, 0))
            elif cell.word == "CO" or (z == 1 and cell.word in FMTS.values()):
                rs_rows.append(
                    Form(
                        cell.word if z == 1 else f"COP{z}",
                        table,
                        key,
                        "_op_cop2" if z == 2 else "",
                        "decode" if z != 2 else family,
                        cell.mark,
                        figure,
                        PAGES["COPz"] if z == 2 else 0,
                    )
                )
            else:
                mnemonic, page = _cop_rs(z, cell.word)
                rs_rows.append(
                    Form(
                        mnemonic,
                        table,
                        key,
                        "_op_" + mnemonic.lower(),
                        family,
                        cell.mark,
                        figure,
                        page,
                    )
                )
        out[f"cop{z}_rs"] = rs_rows
        rt_rows = []
        for key, cell in enumerate(tables[rt_table]):
            figure = _figure(rt_table, cell)
            table = f"cop{z}_rt"
            if not cell.word:
                rt_rows.append(_reserved(table, key, cell, figure))
                continue
            mnemonic = f"BC{z}{cell.word[2:]}"  # BCF -> BC0F, BCTL -> BC1TL
            page = PAGES.get(mnemonic, PAGES["BCz" + cell.word[2:]])
            rt_rows.append(
                Form(
                    mnemonic, table, key, "_op_" + mnemonic.lower(), family, cell.mark, figure, page
                )
            )
        out[f"cop{z}_rt"] = rt_rows
    cp0 = []
    for key, cell in enumerate(tables["cp0_function"]):
        figure = _figure("cp0_function", cell)
        if not cell.word:
            cp0.append(_reserved("cp0_function", key, cell, figure))
        else:
            cp0.append(
                Form(
                    cell.word,
                    "cp0_function",
                    key,
                    "_op_" + cell.word.lower(),
                    "system",
                    cell.mark,
                    figure,
                    PAGES[cell.word],
                )
            )
    out["cp0_function"] = cp0
    for fmt_code, fmt in FMTS.items():
        table = f"cop1_{fmt.lower()}"
        rows = []
        for key, cell in enumerate(tables["fpu_function"]):
            figure = _figure("fpu_function", cell)
            if not cell.word:
                rows.append(_reserved(table, key, cell, figure))
                continue
            function = "C" if cell.word.startswith("C.") else cell.word
            valid, page = formats[function]
            if function == "C":
                mnemonic = f"{cell.word}.{fmt}"
                handler = f"_op_c_{fmt.lower()}"
            else:
                mnemonic = f"{cell.word}.{fmt}"
                handler = "_op_" + mnemonic.lower().replace(".", "_")
            marks = cell.mark
            if fmt == "L":  # 17-3 marks the L format itself with eta
                marks = "h"
            if fmt not in valid:
                rows.append(
                    Form(mnemonic, table, key, FPU_UNIMPLEMENTED, "fpu", "fmt", figure, page)
                )
            else:
                rows.append(Form(mnemonic, table, key, handler, "fpu", marks, figure, page))
        out[table] = rows
    return out


def check_consistency(tables: dict[str, list[Cell]]) -> list[str]:
    """Figure 17-3's Opcode table names the same cells as Figure 16-1's."""
    problems = []
    for key, (fpu, cpu) in enumerate(zip(tables["fpu_opcode"], tables["primary"], strict=True)):
        if fpu.mark != "-" and fpu.word != cpu.word:
            problems.append(f"opcode {key:#04x}: 17-3 {fpu.word}, 16-1 {cpu.word}")
    for name, size in (
        ("primary", 64),
        ("special", 64),
        ("regimm", 32),
        ("copz_rs", 32),
        ("copz_rt", 32),
        ("cp0_function", 64),
        ("fpu_sub", 32),
        ("fpu_br", 32),
        ("fpu_function", 64),
    ):
        if len(tables[name]) != size:
            problems.append(f"{name}: {len(tables[name])} cells, expected {size}")
    for key, cell in enumerate(tables["copz_rs"][16:], 16):
        if cell.word != "CO":
            problems.append(f"copz_rs {key}: rows 2-3 are CO")
    return problems


def render() -> str:
    tables, formats = parse(DATA.read_text(encoding="utf-8"))
    problems = check_consistency(tables)
    if problems:
        raise ValueError("; ".join(problems))
    built = forms(tables, formats)
    out = [
        "# SPDX-License-Identifier: MIT",
        '"""The VR4300 decode table: every cell of the manual\'s opcode figures, as a Form.',
        "",
        "Generated by ``scripts/gen_decode.py`` from ``data/um-opcode-figures.txt``, a hand",
        "transcription of UM Figure 16-1 (pp. 544-545) and Figure 17-3 (pp. 613-614), NEC",
        "U10504EJ7V0UMJ1 (tier 2, DOC); do not edit by hand. tests/test_decode.py regenerates it.",
        "",
        "Each table holds one Form per value of its field, in field order:",
        "",
        "- ``PRIMARY`` (bits 31-26), ``SPECIAL`` (bits 5-0 under SPECIAL), ``REGIMM`` (rt, bits",
        "  20-16, under REGIMM);",
        "- ``COP_RS[z]`` (rs, bits 25-21, under COPz), ``COP_RT[z]`` (rt under rs = BC);",
        "- ``CP0_FUNCTION`` (bits 5-0 under COP0 with bit 25 set);",
        "- ``COP1_FMT[fmt]`` (bits 5-0 under COP1, rs = fmt 16 S, 17 D, 20 W, 21 L).",
        "",
        'A Form\'s ``handler`` is the method that runs it; ``""`` marks a cell that selects',
        "another table (SPECIAL, REGIMM, COPz, BC, CO, a format). ``marks`` holds the",
        "figure's mark: ``*``, ``g`` (gamma), ``x`` (xi): reserved, the handler is",
        "``_reserved`` (reserved instruction exception), except Figure 17-3's ``g``, which is",
        '``_fpu_unimplemented``; ``f`` (phi): ``_phi``, "invalid but do not cause reserved',
        'instruction exceptions"; ``e`` (epsilon): reserved instruction in 32-bit User or',
        "Supervisor mode; ``h`` (eta): unimplemented operation in 32-bit User or Supervisor",
        "mode; ``d`` (delta: CACHE, CP0 must be usable) and ``c`` (chi: ERET, valid on the",
        "VR4000 series, which the VR4300 is); ``fmt``: a format the instruction's page does",
        "not list (unimplemented operation, provisional: docs/decode.md). ``figure`` cites",
        "the figure and page the cell was read from, ``page`` the instruction's own page",
        "(chapter 16 or 17; 0 when no page describes it).",
        '"""',
        "",
        "from typing import NamedTuple",
        "",
        "",
        "class Form(NamedTuple):",
        "    mnemonic: str",
        "    table: str",
        "    key: int",
        "    handler: str",
        "    family: str",
        "    marks: str",
        "    figure: str",
        "    page: int",
        "",
        "",
    ]

    def emit(name: str, rows: list[Form]) -> None:
        out.append(f"{name}: tuple[Form, ...] = (")
        for f in rows:
            out.append(
                f'    Form("{f.mnemonic}", "{f.table}", 0x{f.key:02X}, "{f.handler}", '
                f'"{f.family}", "{f.marks}", "{f.figure}", {f.page}),'
            )
        out.append(")")
        out.append("")

    emit("PRIMARY", built["primary"])
    emit("SPECIAL", built["special"])
    emit("REGIMM", built["regimm"])
    for z in (0, 1, 2):
        emit(f"_COP{z}_RS", built[f"cop{z}_rs"])
        emit(f"_COP{z}_RT", built[f"cop{z}_rt"])
    emit("CP0_FUNCTION", built["cp0_function"])
    for fmt in FMTS.values():
        emit(f"_COP1_{fmt}", built[f"cop1_{fmt.lower()}"])
    out += [
        "#: COPz rs and rt tables by coprocessor number (COP3 is a reserved primary opcode).",
        "COP_RS: tuple[tuple[Form, ...], ...] = (_COP0_RS, _COP1_RS, _COP2_RS)",
        "COP_RT: tuple[tuple[Form, ...], ...] = (_COP0_RT, _COP1_RT, _COP2_RT)",
        "#: The FPU function table under each format code (Table 17-4).",
        "COP1_FMT: dict[int, tuple[Form, ...]] = {"
        + ", ".join(f"{code}: _COP1_{fmt}" for code, fmt in FMTS.items())
        + "}",
        "",
        "",
        "def decode(op: int) -> Form:",
        '    """The Form of the 32-bit instruction word ``op`` (Figure 16-1, then 17-3)."""',
        "    form = PRIMARY[op >> 26]",
        "    if form.handler:",
        "        return form",
        '    if form.mnemonic == "SPECIAL":',
        "        return SPECIAL[op & 0x3F]",
        '    if form.mnemonic == "REGIMM":',
        "        return REGIMM[(op >> 16) & 0x1F]",
        "    z = (op >> 26) & 3  # COP0, COP1, COP2",
        "    form = COP_RS[z][(op >> 21) & 0x1F]",
        "    if form.handler:",
        "        return form",
        '    if form.mnemonic.startswith("BC"):',
        "        return COP_RT[z][(op >> 16) & 0x1F]",
        "    if z == 0:",
        "        return CP0_FUNCTION[op & 0x3F]",
        "    return COP1_FMT[(op >> 21) & 0x1F][op & 0x3F]",
        "",
        "",
        "def all_forms() -> tuple[Form, ...]:",
        '    """Every Form of every table, once each (tables in decode order)."""',
        "    tables = (PRIMARY, SPECIAL, REGIMM, *COP_RS, *COP_RT, CP0_FUNCTION, *COP1_FMT.values())",
        "    return tuple(form for table in tables for form in table)",
        "",
    ]
    return "\n".join(out)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="exit 1 if _decode.py is stale")
    args = parser.parse_args()
    text = render()
    if args.check:
        if TARGET.read_text(encoding="utf-8") != text:
            print(f"{TARGET} is stale: run scripts/gen_decode.py", file=sys.stderr)
            return 1
        print("decode table up to date")
        return 0
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_text(text, encoding="utf-8")
    count = len(re.findall(r"^    Form\(", text, flags=re.M))
    print(f"wrote {TARGET} ({count} cells)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
