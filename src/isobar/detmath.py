"""Deterministic elementary functions.

`exp` and `log1p` are built only from IEEE-754 operations that are exactly
rounded on every platform: addition, subtraction, multiplication, division,
`rint`, `frexp` and `ldexp`. Each NumPy ufunc call is a separate pass, so a
multiply and an add can never be fused into one FMA instruction. The results
are therefore bit-identical on any machine (see docs/DECISIONS.md, D-03).

Accuracy is measured against mpmath in tests/unit/test_detmath.py. The error
bounds used by `certify.py` rely on those measurements.
"""

from __future__ import annotations

import math

import numpy as np
from numpy.typing import ArrayLike, NDArray

F64 = NDArray[np.float64]

# ln(2) split into a high part with trailing zero bits, so k * LN2_HI is exact
# for |k| < 2**11, and a low correction.
LN2_HI = 6.93147180369123816490e-01
LN2_LO = 1.90821492927058770002e-10
INV_LN2 = 1.44269504088896338700e00

EXP_MIN_ARG = -745.0
EXP_MAX_ARG = 709.0

# Taylor coefficients 1/n! for n = 0..13, rounded to double precision.
_EXP_COEFFS = tuple(1.0 / math.factorial(n) for n in range(14))

# atanh series coefficients 1/(2k+1) for k = 0..12.
_ATANH_COEFFS = tuple(1.0 / (2 * k + 1) for k in range(13))

_SQRT_HALF = 0.70710678118654752440


_BLOCK = 32768  # elements per pass; sized so the scratch buffers stay in the L2 cache


def exp(x: ArrayLike) -> F64:
    """Return e**x for each element. Arguments are clipped to [-745, 709].

    The work is done in blocks with in-place operations to limit memory traffic.
    Every element goes through the same sequence of exactly rounded operations,
    so the result does not depend on the block size or on the element position.
    """
    xx = np.asarray(x, dtype=np.float64)
    flat = xx.reshape(-1)
    out = np.empty_like(flat)
    n = flat.size
    block = min(_BLOCK, max(n, 1))
    a_buf = np.empty(block)
    k_buf = np.empty(block)
    t_buf = np.empty(block)
    p_buf = np.empty(block)
    ki_buf = np.empty(block, dtype=np.int32)
    for start in range(0, n, block):
        chunk = flat[start : start + block]
        m = chunk.size
        a, k, t, p = a_buf[:m], k_buf[:m], t_buf[:m], p_buf[:m]
        np.clip(chunk, EXP_MIN_ARG, EXP_MAX_ARG, out=a)
        np.multiply(a, INV_LN2, out=k)
        np.rint(k, out=k)
        np.multiply(k, LN2_HI, out=t)
        np.subtract(a, t, out=a)
        np.multiply(k, LN2_LO, out=t)
        np.subtract(a, t, out=a)  # a now holds the reduced argument r
        p.fill(_EXP_COEFFS[13])
        for c in _EXP_COEFFS[12::-1]:
            np.multiply(p, a, out=p)
            np.add(p, c, out=p)
        ki = ki_buf[:m]
        ki[...] = k
        np.ldexp(p, ki, out=out[start : start + m])
    result: F64 = out.reshape(xx.shape)
    return result


def log(u: ArrayLike) -> F64:
    """Return the natural logarithm of each positive element."""
    uu = np.asarray(u, dtype=np.float64)
    m, e = np.frexp(uu)
    small = m < _SQRT_HALF
    m = np.where(small, m * 2.0, m)
    e = np.where(small, e - 1, e).astype(np.float64)
    s = (m - 1.0) / (m + 1.0)
    s2 = s * s
    poly = np.full_like(s2, _ATANH_COEFFS[12])
    for k in range(11, -1, -1):
        poly = poly * s2
        poly = poly + _ATANH_COEFFS[k]
    series = (s + s) * poly
    result: F64 = (e * LN2_HI + series) + e * LN2_LO
    return result


def log1p(z: ArrayLike) -> F64:
    """Return ln(1 + z) for each element with z > -1."""
    zz = np.asarray(z, dtype=np.float64)
    u = 1.0 + zz
    d = u - 1.0
    # For u == 1 the correction factor z / (u - 1) is undefined and ln(1 + z) = z to working
    # precision. Otherwise ln(1 + z) = ln(u) * z / (u - 1) (Goldberg's formulation).
    safe = np.where(d == 0.0, 1.0, d)
    factor = np.where(d == 0.0, 1.0, zz / safe)
    lg = log(np.where(d == 0.0, 1.0, u))
    result: F64 = np.where(d == 0.0, zz, lg * factor)
    return result
