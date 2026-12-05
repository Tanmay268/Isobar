"""Forward-mode automatic differentiation with second-order jets.

A Jet holds a value together with its first and second derivative with respect
to one scalar input (the yield or the spread). The arrays are elementwise, so a
Jet can carry a whole batch. The pricing kernel runs on Jets to produce price,
duration and convexity in one pass, without finite-difference bumping.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from isobar import detmath

F64 = NDArray[np.float64]
Scalar = float | F64


@dataclass
class Jet:
    """Value, first derivative and optional second derivative."""

    v: F64
    d1: F64
    d2: F64 | None = None

    @staticmethod
    def variable(x: F64, order: int = 2) -> Jet:
        """The independent variable: derivative 1, second derivative 0."""
        return Jet(x, np.ones_like(x), np.zeros_like(x) if order >= 2 else None)

    @property
    def order(self) -> int:
        return 1 if self.d2 is None else 2

    def __add__(self, other: Jet | Scalar) -> Jet:
        if isinstance(other, Jet):
            d2 = None if self.d2 is None or other.d2 is None else self.d2 + other.d2
            return Jet(self.v + other.v, self.d1 + other.d1, d2)
        return Jet(self.v + other, self.d1, self.d2)

    __radd__ = __add__

    def __neg__(self) -> Jet:
        return Jet(-self.v, -self.d1, None if self.d2 is None else -self.d2)

    def __sub__(self, other: Jet | Scalar) -> Jet:
        if isinstance(other, Jet):
            return self + (-other)
        return Jet(self.v - other, self.d1, self.d2)

    def __mul__(self, other: Jet | Scalar) -> Jet:
        if isinstance(other, Jet):
            d1 = self.d1 * other.v + self.v * other.d1
            d2 = None
            if self.d2 is not None and other.d2 is not None:
                d2 = self.d2 * other.v + 2.0 * (self.d1 * other.d1) + self.v * other.d2
            return Jet(self.v * other.v, d1, d2)
        return Jet(self.v * other, self.d1 * other, None if self.d2 is None else self.d2 * other)

    __rmul__ = __mul__

    def __truediv__(self, other: Scalar) -> Jet:
        return Jet(self.v / other, self.d1 / other, None if self.d2 is None else self.d2 / other)


def exp(a: Jet) -> Jet:
    """exp of a Jet using the deterministic exp."""
    e = detmath.exp(a.v)
    d1 = e * a.d1
    d2 = None if a.d2 is None else e * (a.d1 * a.d1 + a.d2)
    return Jet(e, d1, d2)


def log1p(a: Jet) -> Jet:
    """log1p of a Jet using the deterministic log1p."""
    denom = 1.0 + a.v
    v = detmath.log1p(a.v)
    d1 = a.d1 / denom
    d2 = None if a.d2 is None else a.d2 / denom - (a.d1 * a.d1) / (denom * denom)
    return Jet(v, d1, d2)
