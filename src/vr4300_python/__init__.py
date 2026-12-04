# SPDX-License-Identifier: MIT
"""vr4300_python: a readable, pure-Python NEC VR4300 core (the Nintendo 64's CPU).

Rung 0: the decode table generated from the manual's figures, the register file and its
snapshot, the SysAD request protocol, a disassembler in MAME's text and the handler lint.
"""

from ._decode import Form, decode
from .bus import RamSysAD, SysAD
from .cpu import VR4300
from .disasm import disassemble
from .state import ChipState

__all__ = ["ChipState", "Form", "RamSysAD", "SysAD", "VR4300", "decode", "disassemble"]
