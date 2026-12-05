# SPDX-License-Identifier: MIT
"""The FPU's arithmetic as pure integer functions: the soft-float of rung 3.

Every function takes and returns integers only: register bit patterns (32 bits for S and
W, 64 for D and L), FCR31, and a *cause* word (FCR31's Cause bits 17-12 in place: E V Z O
U I). No host float touches a result, so a cached interpreter or a Rust transcription
reproduces every bit. The functions keep to the handler subset (docs/handler-subset.md):
no loops, no division operator, no float; the wide division and the square root are
restoring algorithms written out step by step, as ``_bits.udivmod64`` is. The method (one
exact value, rounded once in the mode FCR31.RM names) is the family's, from sh4-python's
``fpu.py`` (MIT, ours; read for its shape only: a different chip and manual, no code
shared). docs/fpu.md has the account.

Sources, tier and tag on each rule:

- UM chapter 7 (formats, Figure 7-2's FCR31, Table 7-2's flush values), chapter 8
  (Table 8-1's default results, Table 8-2's internal results, 8.2.7's unimplemented
  operation list), chapter 17 (each instruction's page). Tier 2, DOC.
- n64brew COP1 > Special Cases (tier 3, facts only; OBSERVED by its authors on hardware)
  and nemu64-test ``src/tests/cop1`` (lemmy-64, MIT, pin 9a8b9f7; its author's hardware
  runs, TEST ROM, tier 3; run by era3-28), where the manual is silent or says less:

  * **NaNs on the VR4300.** A NaN whose fraction MSB is set is *signalling*, clear is
    *quiet* (UM 7.3, p.218; n64brew: "reversed compared to IEEE 754-2008"). The FPU's own
    qNaN is 0x7FBFFFFF / 0x7FF7FFFF_FFFFFFFF (n64brew; nemu64-test ``NAN``).
  * **Source operands** (every computational and conversion instruction but MOV): a
    denormal or a quiet NaN raises the unimplemented operation exception (UM 8.2.7, Table
    8-2: "Denormalized source", "Q-NaN": E); otherwise a signalling NaN gives Invalid
    Operation and the default qNaN (UM 8.2.3; Table 8-2). Conversions to an integer
    format raise E for every NaN, an infinity and a result outside the format (UM 8.2.7
    "Restrictions"; nemu64-test cvt.w/cvt.l vectors).
  * **Results** are rounded once with an unbounded exponent; overflow sets O and I (UM
    Table 8-2 note *1: the VR4300 always sets both) and gives Table 8-1's default; a
    non-zero result whose rounded magnitude is below 2^Emin underflows (UM 8.2.6: MIPS
    detects after rounding): with FS = 1 and the U and I enables clear it is flushed to
    Table 7-2's value with U and I set, otherwise E (UM 8.2.6, 8.2.7; nemu64-test DIV.S
    "f32::MIN_POSITIVE / 2" rows).
  * **CVT.[S,D].L** takes integers in -2^55 .. 2^55-1 only, else E (UM 7.5.2: "bits
    63:55 ... must be all zeroes or ones"). **CVT.L and the .L roundings** give E for a
    result outside -(2^53-1) .. 2^53-1 (TEST ROM: nemu64-test ``CVT.L`` rows: 2^53 and
    -2^53 both E; the manual names no range for this direction).
"""

from ._bits import M32, M64, _udiv_byte

#: Formats (Figure 17-3's fmt field, as the handlers pass them).
FMT_S = 0
FMT_D = 1

#: FCR31 fields (UM Figure 7-2, p.211; DOC).
RM_MASK = 0x3
FLAGS_SHIFT = 2  # Flag bits 6-2: V Z O U I
ENABLES_SHIFT = 7  # Enable bits 11-7: V Z O U I
CAUSE_SHIFT = 12  # Cause bits 17-12: E V Z O U I
CAUSE_MASK = 0x3F << 12
CAUSE_I = 1 << 12
CAUSE_U = 1 << 13
CAUSE_O = 1 << 14
CAUSE_Z = 1 << 15
CAUSE_V = 1 << 16
CAUSE_E = 1 << 17
ENABLE_U = 1 << 8
ENABLE_I = 1 << 7
FCR31_C = 1 << 23
FCR31_FS = 1 << 24
#: The bits of FCR31 that exist (UM Figure 7-2: bits 31-25 and 22-18 read 0); TEST ROM:
#: nemu64-test ``CFC1CTC1_31`` writes all ones and reads back 0x0183FFFF.
FCR31_MASK = 0x0183FFFF

#: Rounding modes (UM Table 7-3, p.215; DOC).
RN = 0
RZ = 1
RP = 2
RMI = 3  # "RM" in the manual (toward minus infinity); RM_MASK is the field

#: Operand classes.
ZERO = 0
DENORM = 1
NORMAL = 2
INF = 3
QNAN = 4
SNAN = 5

#: The FPU's own quiet NaNs (n64brew COP1 > Special Cases, OBSERVED; nemu64-test).
QNAN_S = 0x7FBFFFFF
QNAN_D = 0x7FF7FFFFFFFFFFFF


# -- formats ----------------------------------------------------------------------------


def frac_bits(fmt):
    """Fraction width (UM Table 7-5: 23 or 52 stored bits)."""
    return 52 if fmt else 23


def exp_mask(fmt):
    return 0x7FF if fmt else 0xFF


def bias(fmt):
    """Exponent bias (UM Table 7-5: +127, +1023)."""
    return 1023 if fmt else 127


def sign_bit(fmt):
    return 63 if fmt else 31


def classify(x, fmt):
    """The class of bit pattern ``x``: ZERO, DENORM, NORMAL, INF, QNAN or SNAN (UM Table
    7-4; the NaN kinds by the fraction's MSB, UM 7.3 p.218)."""
    f = frac_bits(fmt)
    e = (x >> f) & exp_mask(fmt)
    frac = x & ((1 << f) - 1)
    if e == 0:
        return ZERO if frac == 0 else DENORM
    if e == exp_mask(fmt):
        if frac == 0:
            return INF
        return SNAN if (frac >> (f - 1)) & 1 else QNAN
    return NORMAL


def is_nan(kind):
    return kind == QNAN or kind == SNAN


def sign_of(x, fmt):
    return (x >> sign_bit(fmt)) & 1


def significand(x, fmt):
    """A normal number's significand with its hidden bit (24 or 53 bits)."""
    f = frac_bits(fmt)
    return (x & ((1 << f) - 1)) | (1 << f)


def exponent(x, fmt):
    """A normal number's exponent such that ``x = significand * 2^exponent``."""
    f = frac_bits(fmt)
    return ((x >> f) & exp_mask(fmt)) - bias(fmt) - f


def pack(sign, biased, frac, fmt):
    return (sign << sign_bit(fmt)) | (biased << frac_bits(fmt)) | frac


def zero(sign, fmt):
    return sign << sign_bit(fmt)


def infinity(sign, fmt):
    return pack(sign, exp_mask(fmt), 0, fmt)


def max_normal(sign, fmt):
    return pack(sign, exp_mask(fmt) - 1, (1 << frac_bits(fmt)) - 1, fmt)


def min_normal(sign, fmt):
    return pack(sign, 1, 0, fmt)


def default_nan(fmt):
    return QNAN_D if fmt else QNAN_S


# -- integer helpers --------------------------------------------------------------------


def bitlen(x):
    """The number of bits of ``0 <= x < 2^4096`` (a binary search written out)."""
    n = 0
    if x >> 2048:
        x >>= 2048
        n += 2048
    if x >> 1024:
        x >>= 1024
        n += 1024
    if x >> 512:
        x >>= 512
        n += 512
    if x >> 256:
        x >>= 256
        n += 256
    if x >> 128:
        x >>= 128
        n += 128
    if x >> 64:
        x >>= 64
        n += 64
    if x >> 32:
        x >>= 32
        n += 32
    if x >> 16:
        x >>= 16
        n += 16
    if x >> 8:
        x >>= 8
        n += 8
    if x >> 4:
        x >>= 4
        n += 4
    if x >> 2:
        x >>= 2
        n += 2
    if x >> 1:
        x >>= 1
        n += 1
    return n + x


def wide_divmod(n, d):
    """(quotient, remainder) of ``n`` by ``d > 0`` when the quotient fits 64 bits
    (``n < d << 64``): 64 restoring steps (``_bits._udiv_byte``), no mask."""
    r, q = _udiv_byte(n, 0, d, 56)
    r, q = _udiv_byte(r, q, d, 48)
    r, q = _udiv_byte(r, q, d, 40)
    r, q = _udiv_byte(r, q, d, 32)
    r, q = _udiv_byte(r, q, d, 24)
    r, q = _udiv_byte(r, q, d, 16)
    r, q = _udiv_byte(r, q, d, 8)
    r, q = _udiv_byte(r, q, d, 0)
    return q, r


def _sqrt_step(x, q, i):
    t = q | (1 << i)
    if t * t <= x:
        return t
    return q


def _sqrt_byte(x, q, i):
    """Root bits i+7 down to i."""
    q = _sqrt_step(x, q, i + 7)
    q = _sqrt_step(x, q, i + 6)
    q = _sqrt_step(x, q, i + 5)
    q = _sqrt_step(x, q, i + 4)
    q = _sqrt_step(x, q, i + 3)
    q = _sqrt_step(x, q, i + 2)
    q = _sqrt_step(x, q, i + 1)
    return _sqrt_step(x, q, i)


def isqrt(x):
    """floor(sqrt(x)) for ``0 <= x < 2^192`` (96 digit-by-digit steps)."""
    q = _sqrt_byte(x, 0, 88)
    q = _sqrt_byte(x, q, 80)
    q = _sqrt_byte(x, q, 72)
    q = _sqrt_byte(x, q, 64)
    q = _sqrt_byte(x, q, 56)
    q = _sqrt_byte(x, q, 48)
    q = _sqrt_byte(x, q, 40)
    q = _sqrt_byte(x, q, 32)
    q = _sqrt_byte(x, q, 24)
    q = _sqrt_byte(x, q, 16)
    q = _sqrt_byte(x, q, 8)
    return _sqrt_byte(x, q, 0)


def round_up(mode, sign, lsb, guard, sticky):
    """Whether the magnitude is rounded up (UM Table 7-3): RN to nearest, ties to even;
    RZ never; RP when inexact and positive; RM when inexact and negative."""
    if mode == RN:
        return guard and (sticky or lsb)
    if mode == RZ:
        return False
    if mode == RP:
        return (guard or sticky) and not sign
    return (guard or sticky) and sign


# -- the rounding of every computed result ----------------------------------------------


def round_pack(sign, sig, exp, sticky, fmt, fcr31, mode):
    """Round ``(-1)^sign * (sig + s) * 2^exp`` to ``fmt`` in ``mode``; ``s`` is a fraction
    in (0, 1) when ``sticky`` (bits below ``sig`` were not all zero), else 0. ``sig > 0``.
    Returns (bit pattern, cause).

    The rounding uses an unbounded exponent (UM 8.2.5-8.2.6); then overflow (O and I, UM
    Table 8-2 note *1; the default of Table 8-1 for the mode), underflow (a rounded
    magnitude below 2^Emin: with FS = 1 and the U and I enables clear, Table 7-2's flush
    value with U and I; otherwise the unimplemented operation, UM 8.2.6 and 8.2.7), or
    the rounded number with I when inexact. The VR4300 never produces a denormal
    (n64brew COP1 > Special Cases, OBSERVED; UM 8.2.7: "the result is a denormalized
    number" raises E).
    """
    p = frac_bits(fmt) + 1
    width = bitlen(sig)
    if width < p + 2:
        # Make room for a guard bit below the result's LSB (exact: the bits are zero).
        sig <<= p + 2 - width
        exp -= p + 2 - width
        width = p + 2
    shift = width - p
    mant = sig >> shift
    guard = (sig >> (shift - 1)) & 1
    rest = sig & ((1 << (shift - 1)) - 1)
    exp += shift
    inexact = guard or rest or sticky
    if round_up(mode, sign, mant & 1, guard, rest or sticky):
        mant += 1
        if mant >> p:
            mant >>= 1
            exp += 1
    unbiased = exp + p - 1
    if unbiased > bias(fmt):
        if mode == RN or (mode == RP and not sign) or (mode == RMI and sign):
            return infinity(sign, fmt), CAUSE_O | CAUSE_I
        return max_normal(sign, fmt), CAUSE_O | CAUSE_I
    if unbiased < 1 - bias(fmt):
        if fcr31 & FCR31_FS and not fcr31 & (ENABLE_U | ENABLE_I):
            # Table 7-2 (UM p.213): the flushed result per rounding mode.
            if (mode == RP and not sign) or (mode == RMI and sign):
                return min_normal(sign, fmt), CAUSE_U | CAUSE_I
            return zero(sign, fmt), CAUSE_U | CAUSE_I
        return 0, CAUSE_E
    value = pack(sign, unbiased + bias(fmt), mant & ((1 << (p - 1)) - 1), fmt)
    return value, CAUSE_I if inexact else 0


# -- source operands --------------------------------------------------------------------


def source_check(a, b, fmt):
    """The cause the source operands raise before an operation, 0 if none (UM 8.2.7, Table
    8-2): a denormal or a quiet NaN in either raises E; otherwise a signalling NaN raises
    V. ``b`` is ``a`` for a one-operand instruction."""
    ka = classify(a, fmt)
    kb = classify(b, fmt)
    if ka == DENORM or kb == DENORM or ka == QNAN or kb == QNAN:
        return CAUSE_E
    if ka == SNAN or kb == SNAN:
        return CAUSE_V
    return 0


def invalid(fmt):
    """Invalid Operation's default: the FPU's qNaN (UM Table 8-1; n64brew's pattern)."""
    return default_nan(fmt), CAUSE_V


# -- arithmetic -------------------------------------------------------------------------


def add(a, b, fmt, fcr31):
    """ADD.fmt (UM p.560): (result, cause)."""
    cause = source_check(a, b, fmt)
    if cause == CAUSE_E:
        return 0, cause
    if cause == CAUSE_V:
        return invalid(fmt)
    mode = fcr31 & RM_MASK
    ka = classify(a, fmt)
    kb = classify(b, fmt)
    sa = sign_of(a, fmt)
    sb = sign_of(b, fmt)
    if ka == INF or kb == INF:
        if ka == INF and kb == INF and sa != sb:
            return invalid(fmt)  # (+inf) + (-inf): UM 8.2.3
        return (a if ka == INF else b), 0
    if ka == ZERO and kb == ZERO:
        if sa == sb:
            return a, 0
        return zero(1 if mode == RMI else 0, fmt), 0  # IEEE 754 6.3: +0, or -0 in RM
    if ka == ZERO:
        return b, 0
    if kb == ZERO:
        return a, 0
    ea = exponent(a, fmt)
    eb = exponent(b, fmt)
    e = ea if ea < eb else eb
    ma = significand(a, fmt) << (ea - e)
    mb = significand(b, fmt) << (eb - e)
    total = (mb if sb == 0 else -mb) + (ma if sa == 0 else -ma)
    if total == 0:
        return zero(1 if mode == RMI else 0, fmt), 0  # x - x: +0, or -0 in RM
    if total < 0:
        return round_pack(1, -total, e, 0, fmt, fcr31, mode)
    return round_pack(0, total, e, 0, fmt, fcr31, mode)


def sub(a, b, fmt, fcr31):
    """SUB.fmt (UM p.606): a + (-b); the source checks see b as it is."""
    cause = source_check(a, b, fmt)
    if cause == CAUSE_E:
        return 0, cause
    if cause == CAUSE_V:
        return invalid(fmt)
    return add(a, b ^ (1 << sign_bit(fmt)), fmt, fcr31)


def mul(a, b, fmt, fcr31):
    """MUL.fmt (UM p.597)."""
    cause = source_check(a, b, fmt)
    if cause == CAUSE_E:
        return 0, cause
    if cause == CAUSE_V:
        return invalid(fmt)
    ka = classify(a, fmt)
    kb = classify(b, fmt)
    sign = sign_of(a, fmt) ^ sign_of(b, fmt)
    if ka == INF or kb == INF:
        if ka == ZERO or kb == ZERO:
            return invalid(fmt)  # 0 x inf: UM 8.2.3
        return infinity(sign, fmt), 0
    if ka == ZERO or kb == ZERO:
        return zero(sign, fmt), 0
    product = significand(a, fmt) * significand(b, fmt)
    return round_pack(
        sign, product, exponent(a, fmt) + exponent(b, fmt), 0, fmt, fcr31, fcr31 & RM_MASK
    )


def div(a, b, fmt, fcr31):
    """DIV.fmt (UM p.581): fs / ft."""
    cause = source_check(a, b, fmt)
    if cause == CAUSE_E:
        return 0, cause
    if cause == CAUSE_V:
        return invalid(fmt)
    ka = classify(a, fmt)
    kb = classify(b, fmt)
    sign = sign_of(a, fmt) ^ sign_of(b, fmt)
    if ka == INF:
        if kb == INF:
            return invalid(fmt)  # inf / inf: UM 8.2.3
        return infinity(sign, fmt), 0
    if kb == INF:
        return zero(sign, fmt), 0
    if kb == ZERO:
        if ka == ZERO:
            return invalid(fmt)  # 0 / 0: UM 8.2.3
        return infinity(sign, fmt), CAUSE_Z  # UM 8.2.4: a properly signed infinity
    if ka == ZERO:
        return zero(sign, fmt), 0
    k = frac_bits(fmt) + 4
    q, r = wide_divmod(significand(a, fmt) << k, significand(b, fmt))
    return round_pack(
        sign, q, exponent(a, fmt) - exponent(b, fmt) - k, r != 0, fmt, fcr31, fcr31 & RM_MASK
    )


def sqrt(a, fmt, fcr31):
    """SQRT.fmt (UM p.605): the positive square root; a negative operand (not -0) is an
    invalid operation (UM 8.2.3); sqrt(-0) is -0 (IEEE 754 6.3)."""
    cause = source_check(a, a, fmt)
    if cause == CAUSE_E:
        return 0, cause
    if cause == CAUSE_V:
        return invalid(fmt)
    kind = classify(a, fmt)
    if kind == ZERO:
        return a, 0
    if sign_of(a, fmt):
        return invalid(fmt)
    if kind == INF:
        return a, 0
    m = significand(a, fmt)
    e = exponent(a, fmt)
    if e & 1:
        m <<= 1
        e -= 1
    t = frac_bits(fmt) + 4  # the root then has p + 2 or more bits
    x = m << (2 * t)
    q = isqrt(x)
    return round_pack(0, q, (e >> 1) - t, q * q != x, fmt, fcr31, fcr31 & RM_MASK)


def absolute(a, fmt):
    """ABS.fmt (UM p.559): an arithmetic operation (UM 8.2.3), so a signalling NaN is
    invalid and a quiet NaN or a denormal raises E; otherwise the sign cleared, exact."""
    cause = source_check(a, a, fmt)
    if cause == CAUSE_E:
        return 0, cause
    if cause == CAUSE_V:
        return invalid(fmt)
    return a & ~(1 << sign_bit(fmt)), 0


def negate(a, fmt):
    """NEG.fmt (UM p.598): as ABS, the sign inverted."""
    cause = source_check(a, a, fmt)
    if cause == CAUSE_E:
        return 0, cause
    if cause == CAUSE_V:
        return invalid(fmt)
    return a ^ (1 << sign_bit(fmt)), 0


# -- conversions ------------------------------------------------------------------------


def convert_float(a, src, dst, fcr31):
    """CVT.S.D and CVT.D.S (UM p.577, p.573): an infinity converts (TEST ROM: nemu64-test
    ``CVT.S.fmt`` "f64::INFINITY" row), a signalling NaN is invalid, a quiet NaN or a
    denormal raises E, a zero keeps its sign; else rounded per FCR31.RM."""
    cause = source_check(a, a, src)
    if cause == CAUSE_E:
        return 0, cause
    if cause == CAUSE_V:
        return invalid(dst)
    kind = classify(a, src)
    sign = sign_of(a, src)
    if kind == ZERO:
        return zero(sign, dst), 0
    if kind == INF:
        return infinity(sign, dst), 0
    return round_pack(sign, significand(a, src), exponent(a, src), 0, dst, fcr31, fcr31 & RM_MASK)


def convert_from_int(a, wide, dst, fcr31):
    """CVT.S.W, CVT.S.L, CVT.D.W, CVT.D.L (UM p.577, p.573): the integer in ``a`` (32 bits,
    or 64 with ``wide``) rounded per FCR31.RM. A long outside -2^55 .. 2^55-1 raises E (UM
    7.5.2, p.224: bits 63:55 must be all zeroes or ones)."""
    if wide:
        top = (a >> 55) & 0x1FF
        if top != 0 and top != 0x1FF:
            return 0, CAUSE_E
        negative = (a >> 63) & 1
        magnitude = ((-a) & M64) if negative else a & M64
    else:
        negative = (a >> 31) & 1
        magnitude = ((-a) & M32) if negative else a & M32
    if magnitude == 0:
        return 0, 0
    return round_pack(negative, magnitude, 0, 0, dst, fcr31, fcr31 & RM_MASK)


def convert_to_int(a, src, wide, mode):
    """CVT.W/L.fmt (``mode`` = FCR31.RM) and ROUND/TRUNC/CEIL/FLOOR.W/L.fmt (``mode`` RN,
    RZ, RP, RM): (result, cause), the result 32 or 64 bits wide.

    E for every NaN, an infinity, a denormal and a rounded result outside the format (UM
    8.2.7 "Restrictions": E, not V, on the VR4300; W's range is -2^31 .. 2^31-1, L's
    -(2^53-1) .. 2^53-1, TEST ROM nemu64-test). I when inexact (UM 8.2.2)."""
    kind = classify(a, src)
    if kind == DENORM or kind == INF or kind == QNAN or kind == SNAN:
        return 0, CAUSE_E
    if kind == ZERO:
        return 0, 0
    sign = sign_of(a, src)
    m = significand(a, src)
    e = exponent(a, src)
    if e >= 0:
        n = m << e
        guard = 0
        rest = 0
    else:
        n = m >> -e
        guard = (m >> (-e - 1)) & 1
        rest = m & ((1 << (-e - 1)) - 1)
    if round_up(mode, sign, n & 1, guard, rest):
        n += 1
    limit = 0x1FFFFFFFFFFFFF if wide else 0x7FFFFFFF + sign
    if n > limit:
        return 0, CAUSE_E
    if sign:
        n = -n
    cause = CAUSE_I if guard or rest else 0
    return (n & M64 if wide else n & M32), cause


# -- compare ----------------------------------------------------------------------------


def order_key(x, fmt):
    """An integer that orders non-NaN patterns as their values (+0 and -0 equal)."""
    magnitude = x & ((1 << sign_bit(fmt)) - 1)
    return -magnitude if sign_of(x, fmt) else magnitude


def compare(a, b, fmt, cond):
    """C.cond.fmt (UM p.565): (condition, cause). ``cond`` is the function's low four bits:
    bit 0 unordered, bit 1 equal, bit 2 less than, bit 3 "signal when unordered" (UM
    p.566's Operation: ``condition <- (cond2 and less) or (cond1 and equal) or (cond0 and
    unordered)``, ``if cond3 then signal InvalidOperationException``). A signalling NaN
    raises V whatever the condition (UM 8.2.3: "Compare ... when the operand is S-NaN");
    a quiet NaN only with bit 3 (TEST ROM: krom's FPUCompare pictures, C.EQ.S and C.LT.S
    against 0x7FBFFFFF: FCR31 0 and 0x00010040).
    Denormals are compared as values (UM 8.2.7: "except compare instruction")."""
    ka = classify(a, fmt)
    kb = classify(b, fmt)
    if is_nan(ka) or is_nan(kb):
        cause = CAUSE_V if cond & 8 or ka == SNAN or kb == SNAN else 0
        return (cond & 1) != 0, cause
    x = order_key(a, fmt)
    y = order_key(b, fmt)
    result = ((cond & 2) != 0 and x == y) or ((cond & 4) != 0 and x < y)
    return result, 0


# -- FCR31 after an operation -----------------------------------------------------------


def settle(fcr31, cause):
    """FCR31 after an operation that raised ``cause``: the Cause field replaced (UM 7.2.4:
    "the most recently executed floating-point instruction"; n64brew: every operation but
    MOV clears the others), and the Flag bits of V Z O U I accumulating **unless the
    exception is taken** (UM 7.2.4: "If the floating-point operation exception occurs,
    the operation result is not stored, and only the Cause bit is influenced")."""
    fcr31 = (fcr31 & ~CAUSE_MASK) | cause
    if traps(fcr31):
        return fcr31
    return fcr31 | ((cause >> (CAUSE_SHIFT - FLAGS_SHIFT)) & 0x7C)


def traps(fcr31):
    """True when FCR31's Cause bits raise the Floating-Point exception: E, or any of V Z
    O U I with its Enable bit set (UM 7.2.4 "Enable Bits"; 8.2.7: E cannot be masked)."""
    enabled = ((fcr31 >> ENABLES_SHIFT) & 0x1F) | 0x20
    return ((fcr31 >> CAUSE_SHIFT) & enabled) != 0
