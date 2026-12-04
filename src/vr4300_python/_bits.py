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


def sext35(value):
    """Bits 34-0 of ``value``, sign-extended to 64 bits (unsigned result): how the N64's
    MULT and DIV read their second operand (docs/decisions.md, decision 4; _muldiv.py)."""
    value &= 0x7FFFFFFFF
    return (value | 0xFFFFFFF800000000) if value & 0x400000000 else value


# -- division without '/', '//' or '%' (docs/handler-subset.md) ------------------------
#
# Restoring division, one quotient bit per step from bit 63 down: the divisor shifted
# left by i is subtracted from the remainder when it fits. The steps are written out
# (eight calls of eight steps) because the subset has no loops; a code generator may map
# ``udivmod64`` to its target's own unsigned 64-bit divide. Checked against Python's
# ``divmod`` in tests/test_bits.py.


def _udiv_step(r, q, d, i):
    t = d << i
    if t <= r:
        return r - t, q | (1 << i)
    return r, q


def _udiv_byte(r, q, d, i):
    """Quotient bits i+7 down to i."""
    r, q = _udiv_step(r, q, d, i + 7)
    r, q = _udiv_step(r, q, d, i + 6)
    r, q = _udiv_step(r, q, d, i + 5)
    r, q = _udiv_step(r, q, d, i + 4)
    r, q = _udiv_step(r, q, d, i + 3)
    r, q = _udiv_step(r, q, d, i + 2)
    r, q = _udiv_step(r, q, d, i + 1)
    r, q = _udiv_step(r, q, d, i)
    return r, q


def udivmod64(n, d):
    """(quotient, remainder) of unsigned 64-bit ``n`` by unsigned 64-bit ``d`` (d > 0)."""
    r, q = _udiv_byte(n & M64, 0, d & M64, 56)
    r, q = _udiv_byte(r, q, d & M64, 48)
    r, q = _udiv_byte(r, q, d & M64, 40)
    r, q = _udiv_byte(r, q, d & M64, 32)
    r, q = _udiv_byte(r, q, d & M64, 24)
    r, q = _udiv_byte(r, q, d & M64, 16)
    r, q = _udiv_byte(r, q, d & M64, 8)
    r, q = _udiv_byte(r, q, d & M64, 0)
    return q, r


def sdivmod64(n, d):
    """(quotient, remainder) of signed 64-bit ``n`` by signed 64-bit ``d`` (d != 0), both
    given and returned as unsigned 64-bit patterns. The quotient is truncated toward zero
    and the remainder takes the dividend's sign (UM DDIV p.413: "the quotient ... LO, the
    remainder ... HI", C semantics); -2^63 / -1 gives -2^63 remainder 0 (the 64-bit
    pattern of 2^63)."""
    negative_n = (n >> 63) & 1
    negative_d = (d >> 63) & 1
    q, r = udivmod64((-n) & M64 if negative_n else n, (-d) & M64 if negative_d else d)
    if negative_n != negative_d:
        q = (-q) & M64
    if negative_n:
        r = (-r) & M64
    return q, r
