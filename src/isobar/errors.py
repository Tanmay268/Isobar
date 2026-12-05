"""Exception types raised by Isobar."""

from __future__ import annotations


class IsobarError(Exception):
    """Base class for all errors raised by the engine."""


class InputError(IsobarError):
    """Invalid user input. Carries the row (1-based, or 0 if unknown) and the field name."""

    def __init__(self, message: str, row: int = 0, field: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.row = row
        self.field = field

    def __str__(self) -> str:
        where = []
        if self.row:
            where.append(f"row {self.row}")
        if self.field:
            where.append(f"field {self.field!r}")
        prefix = ", ".join(where)
        return f"{prefix}: {self.message}" if prefix else self.message


class ScheduleError(IsobarError):
    """The term sheet is valid but cannot produce a consistent cash-flow schedule."""


class PricingError(IsobarError):
    """A pricing or solving request could not be completed."""
