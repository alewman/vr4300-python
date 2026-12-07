# SPDX-License-Identifier: MIT
"""A disassembler whose text follows MAME 0.285's debugger for its VR4300 (rung 0).

Decoding is ours (``_decode.py``, from the manual's figures); only the text follows MAME, so
a MAME trace can be compared with our decode line by line. The conventions were read from
MAME's output only, never its source (OBSERVED, tier 5: the krom CPUADD trace and the
``dasm`` probe over every cell of the decode table, docs/disassembler.md):

- the mnemonic in lower case, padded to ten columns; no operands, no padding;
- GPRs by ABI name with ``$`` (``$0`` for r0, ``$fp`` for r30); FPRs ``f0``-``f31``; COP0
  registers by MAME's names (``SR``, ``Count``, ``cpr21``); COP1 and COP2 control
  registers ``ccr0``-``ccr31``; COP2 data registers ``cpr0``-``cpr31``;
- a signed 16-bit immediate or offset in decimal below 10 and ``0x`` hexadecimal from 10,
  ``-`` before negative ones; ANDI/ORI/XORI/LUI immediates ``0x%04x``; shift amounts in
  decimal (the +32 forms print as ``dsll`` with 32 added); branch and jump targets
  ``0x%08x``;
- MAME's pseudo-instructions: ``nop``, ``move`` (ADDU or OR with rs = 0), ``neg``/``negu``
  (SUB/SUBU with rs = 0), ``not`` (NOR with rs = 0), ``li`` (ADDIU or ORI with rs = 0),
  ``b`` (BEQ $0,$0), ``bal`` (BGEZAL $0), ``beqz``/``bnez``/``beqzl``/``bnezl`` (rt = 0);
  JALR prints ``rs,rd``, or only rs when rd = 31; SYSCALL, BREAK and the traps print no
  code;
- CACHE as ``cache <MAME's name for the op>,$base(offset)``; C.cond as ``fs,ft,cc`` and
  BC1F/BC1T as ``target,cc`` with the condition-code bits MIPS IV later gave those fields;
- a reserved encoding as ``.word 0x%08x /*invalid*/``; a coprocessor operation with no name
  as ``copN 0x%07x`` (its low 25 bits); TLBR, TLBWI, TLBWR, TLBP and ERET by name only
  when bits 24-6 are clear, otherwise as ``cop0``.

Where MAME names an encoding the VR4300 reserves (MAME's core also serves MIPS IV parts:
``movz``, ``pref``, ``rfe``...), our text is the VR4300's (``.word``/``cop1``) and the
comparison counts it as a known difference class (scripts/compare_disasm.py).

    >>> disassemble(0x3C04A440, 0x8000100C)
    'lui       $a0,0xa440'
"""

from __future__ import annotations

from ._decode import Form, decode

REGISTERS = ("$0", "$at", "$v0", "$v1", "$a0", "$a1", "$a2", "$a3",
             "$t0", "$t1", "$t2", "$t3", "$t4", "$t5", "$t6", "$t7",
             "$s0", "$s1", "$s2", "$s3", "$s4", "$s5", "$s6", "$s7",
             "$t8", "$t9", "$k0", "$k1", "$gp", "$sp", "$fp", "$ra")  # fmt: skip

#: MAME's names for the COP0 registers (OBSERVED: the dasm probe's MFC0 and DMTC0 lines).
COP0_NAMES = ("Index", "Random", "EntryLo0", "EntryLo1", "Context", "PageMask", "Wired",
              "Error", "BadVAddr", "Count", "EntryHi", "Compare", "SR", "Cause", "EPC",
              "PRId", "Config", "LLAddr", "WatchLo", "WatchHi", "XContext", "cpr21", "cpr22",
              "cpr23", "cpr24", "cpr25", "ECC", "CacheError", "TagLo", "TagHi", "ErrorEPC",
              "cpr31")  # fmt: skip

#: MAME's names for the CACHE op field (bits 20-16; OBSERVED, every op probed). They name
#: R4000 operations, secondary caches included, which the VR4300 does not have (UM p.402).
CACHE_OPS = ("Index_Invalid_I", "Index_WB_Invalid_D", "Index_Invalid_SI",
             "Index_WB_Invalid_SD", "Index_Load_Tag_I", "Index_Load_Tag_D",
             "Index_Load_Tag_SI", "Index_Load_Tag_SD", "Index_Store_Tag_I",
             "Index_Store_Tag_D", "Index_Store_Tag_SI", "Index_Store_Tag_SD", "Unknown 12",
             "Create_Dirty_Excl_D", "Unknown 14", "Create_Dirty_Excl_SD", "Hit_Invalid_I",
             "Hit_Invalid_D", "Hit_Invalid_SI", "Hit_Invalid_SD", "Fill_I", "Hit_WB_Invalid_D",
             "Unknown 22", "Hit_WB_Invalid_SD", "Hit_WB_I", "Hit_WB_D", "Unknown 26",
             "Hit_WB_SD", "Unknown 28", "Unknown 29", "Hit_Set_Virtual_SI",
             "Hit_Set_Virtual_SD")  # fmt: skip

#: Operand syntax of each CPU mnemonic, as MAME prints it.
SYNTAX = {
    **dict.fromkeys(("SLL", "SRL", "SRA", "DSLL", "DSRL", "DSRA"), "rd,rt,sa"),
    **dict.fromkeys(("DSLL32", "DSRL32", "DSRA32"), "rd,rt,sa32"),
    **dict.fromkeys(("SLLV", "SRLV", "SRAV", "DSLLV", "DSRLV", "DSRAV"), "rd,rt,rs"),
    "JR": "rs", "MFHI": "rd", "MFLO": "rd", "MTHI": "rs", "MTLO": "rs",
    **dict.fromkeys(("SYSCALL", "BREAK", "SYNC", "TLBR", "TLBWI", "TLBWR", "TLBP", "ERET"), ""),
    **dict.fromkeys(("MULT", "MULTU", "DIV", "DIVU", "DMULT", "DMULTU", "DDIV", "DDIVU",
                     "TGE", "TGEU", "TLT", "TLTU", "TEQ", "TNE"), "rs,rt"),
    **dict.fromkeys(("ADD", "ADDU", "SUB", "SUBU", "AND", "OR", "XOR", "NOR", "SLT", "SLTU",
                     "DADD", "DADDU", "DSUB", "DSUBU"), "rd,rs,rt"),
    **dict.fromkeys(("ADDI", "ADDIU", "SLTI", "SLTIU", "DADDI", "DADDIU"), "rt,rs,simm"),
    **dict.fromkeys(("ANDI", "ORI", "XORI"), "rt,rs,uimm"),
    "LUI": "rt,uimm",
    **dict.fromkeys(("J", "JAL"), "jump"),
    **dict.fromkeys(("BEQ", "BNE", "BEQL", "BNEL"), "rs,rt,branch"),
    **dict.fromkeys(("BLEZ", "BGTZ", "BLEZL", "BGTZL", "BLTZ", "BGEZ", "BLTZL", "BGEZL",
                     "BLTZAL", "BGEZAL", "BLTZALL", "BGEZALL"), "rs,branch"),
    **dict.fromkeys(("TGEI", "TGEIU", "TLTI", "TLTIU", "TEQI", "TNEI"), "rs,simm"),
    **dict.fromkeys(("LB", "LH", "LWL", "LW", "LBU", "LHU", "LWR", "LWU", "SB", "SH", "SWL",
                     "SW", "SDL", "SDR", "SWR", "LL", "LLD", "SC", "SCD", "LD", "SD", "LDL",
                     "LDR"), "rt,offset(rs)"),
    **dict.fromkeys(("LWC1", "LDC1", "SWC1", "SDC1"), "ft,offset(rs)"),
    **dict.fromkeys(("LWC2", "LDC2", "SWC2", "SDC2"), "cpr_rt,offset(rs)"),
    "CACHE": "cache",
}  # fmt: skip

#: FPU operations with three registers; the other computational ones take fd,fs.
FPU_THREE = ("ADD", "SUB", "MUL", "DIV")


def _signed(value: int) -> str:
    sign = "-" if value < 0 else ""
    value = abs(value)
    return f"{sign}{value}" if value < 10 else f"{sign}0x{value:x}"


def _line(mnemonic: str, operands: str = "") -> str:
    return f"{mnemonic:<10}{operands}" if operands else mnemonic


def disassemble(op: int, pc: int) -> str:
    """The instruction word ``op`` at address ``pc`` as MAME would print it."""
    form = decode(op)
    if form.table == "cp0_function":
        return _coprocessor(op, pc, form)
    if form.handler in ("_reserved", "") or form.marks == "*":  # BC1 rt 4-31: decision 38
        return _line(".word", f"0x{op:08x} /*invalid*/")
    if form.table.startswith("cop") or form.table == "cp0_function":
        return _coprocessor(op, pc, form)
    return _cpu(op, pc, form)


def _cpu(op: int, pc: int, form: Form) -> str:
    rs, rt, rd = (op >> 21) & 31, (op >> 16) & 31, (op >> 11) & 31
    sa = (op >> 6) & 31
    imm = op & 0xFFFF
    simm = imm - 0x10000 if imm & 0x8000 else imm
    branch = f"0x{(pc + 4 + (simm << 2)) & 0xFFFFFFFF:08x}"
    R = REGISTERS
    name = form.mnemonic
    # MAME's pseudo-instructions (OBSERVED).
    if op == 0:
        return "nop"
    if name in ("ADDU", "OR") and rs == 0:
        return _line("move", f"{R[rd]},{R[rt]}")
    if name in ("SUB", "SUBU") and rs == 0:
        return _line("neg" if name == "SUB" else "negu", f"{R[rd]},{R[rt]}")
    if name == "NOR" and rs == 0:
        return _line("not", f"{R[rd]},{R[rt]}")
    if name == "ADDIU" and rs == 0:
        return _line("li", f"{R[rt]},{_signed(simm)}")
    if name == "ORI" and rs == 0:
        return _line("li", f"{R[rt]},0x{imm:04x}")
    if name == "BEQ" and rs == 0 and rt == 0:
        return _line("b", branch)
    if name in ("BEQ", "BNE", "BEQL", "BNEL") and rt == 0:
        pseudo = {"BEQ": "beqz", "BNE": "bnez", "BEQL": "beqzl", "BNEL": "bnezl"}[name]
        return _line(pseudo, f"{R[rs]},{branch}")
    if name == "BGEZAL" and rs == 0:
        return _line("bal", branch)
    if name == "JALR":  # MAME prints rs first, then rd unless it is $ra
        return _line("jalr", R[rs] if rd == 31 else f"{R[rs]},{R[rd]}")
    if name in ("DSLL32", "DSRL32", "DSRA32"):
        return _line(name[:-2].lower(), f"{R[rd]},{R[rt]},{sa + 32}")
    syntax = SYNTAX[name]
    fields = {
        "rs": R[rs],
        "rt": R[rt],
        "rd": R[rd],
        "sa": str(sa),
        "simm": _signed(simm),
        "uimm": f"0x{imm:04x}",
        "branch": branch,
        "ft": f"f{rt}",
        "cpr_rt": f"cpr{rt}",
        "offset(rs)": f"{_signed(simm)}({R[rs]})",
        "jump": f"0x{((pc + 4) & 0xF0000000) | ((op & 0x03FFFFFF) << 2):08x}",
        "cache": f"{CACHE_OPS[rt]},{R[rs]}({_signed(simm)})",
    }
    operands = ",".join(fields[part] for part in _parts(syntax)) if syntax else ""
    return _line(name.lower(), operands)


def _parts(syntax: str) -> list[str]:
    # "rt,offset(rs)" splits into "rt" and "offset(rs)"; the others at each comma.
    return syntax.split(",")


def _coprocessor(op: int, pc: int, form: Form) -> str:
    rt, rd = (op >> 16) & 31, (op >> 11) & 31
    fs, ft, fd = rd, rt, (op >> 6) & 31
    imm = op & 0xFFFF
    simm = imm - 0x10000 if imm & 0x8000 else imm
    branch = f"0x{(pc + 4 + (simm << 2)) & 0xFFFFFFFF:08x}"
    z = (op >> 26) & 3
    name = form.mnemonic
    R = REGISTERS
    if form.table == "cp0_function":
        # MAME names TLBR..ERET only with bits 24-6 clear (as the instruction pages draw
        # them); the figure decodes on the function field alone (docs/disassembler.md).
        if form.handler == "_phi" or form.marks == "x" or (op >> 6) & 0x7FFFF:
            return _line("cop0", f"0x{op & 0x01FFFFFF:07x}")
        return name.lower()
    if name == f"COP{z}":
        return _line(f"cop{z}", f"0x{op & 0x01FFFFFF:07x}")
    if name[:-1] in ("MFC", "DMFC", "MTC", "DMTC"):
        register = (COP0_NAMES[rd], f"f{rd}", f"cpr{rd}")[z]
        return _line(name.lower(), f"{R[rt]},{register}")
    if name[:-1] in ("CFC", "CTC"):
        return _line(name.lower(), f"{R[rt]},ccr{rd}")
    if name.startswith("BC"):
        if z == 1:  # MAME adds the condition-code field (bits 20-18): 0 for every VR4300 form
            return _line(name.lower(), f"{branch},{(op >> 18) & 7}")
        return _line(name.lower(), branch)
    # COP1 computational forms; a function the figure reserves under a valid format
    # prints as a plain coprocessor operation.
    if not name:
        return _line("cop1", f"0x{op & 0x01FFFFFF:07x}")
    if name.startswith("C."):
        return _line(name.lower(), f"f{fs},f{ft},{(op >> 8) & 7}")
    if name.split(".")[0] in FPU_THREE:
        return _line(name.lower(), f"f{fd},f{fs},f{ft}")
    return _line(name.lower(), f"f{fd},f{fs}")


__all__ = ["CACHE_OPS", "COP0_NAMES", "REGISTERS", "disassemble"]
