# SPDX-License-Identifier: MIT
"""Pure helpers on integers, shared by the handler modules (docs/handler-subset.md).

Registers hold unsigned integers: GPRs, HI, LO and FPRs in 0..2^64-1. These helpers give
the signed views and the sign extensions the manual's pseudo-code writes as
``(x_31)^32 || x_31..0`` (UM Table 16-1). They see no chip state and call nothing but each
other, so the handler lint accepts them as pure.
"""

M8 = 0xFF
M16 = 0xFFFF
M32 = 0xFFFFFFFF
M64 = 0xFFFFFFFFFFFFFFFF


def sext8(value):
    """Bits 7-0 of ``value``, sign-extended to 64 bits (unsigned result)."""
    value &= M8
    return (value | 0xFFFFFFFFFFFFFF00) if value & 0x80 else value


def sext16(value):
    """Bits 15-0 of ``value``, sign-extended to 64 bits (unsigned result)."""
    value &= M16
    return (value | 0xFFFFFFFFFFFF0000) if value & 0x8000 else value


def sext32(value):
    """Bits 31-0 of ``value``, sign-extended to 64 bits: every 32-bit result (UM 3.1)."""
    value &= M32
    return (value | 0xFFFFFFFF00000000) if value & 0x80000000 else value


def s32(value):
    """Bits 31-0 of ``value`` as a signed integer."""
    value &= M32
    return value - 0x100000000 if value & 0x80000000 else value


def s64(value):
    """``value`` (64 bits) as a signed integer."""
    value &= M64
    return value - 0x10000000000000000 if value & 0x8000000000000000 else value
