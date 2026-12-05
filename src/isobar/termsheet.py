"""Term-sheet and quote models with validation.

The models are pydantic v2 classes. The JSON Schema in data/termsheet.schema.json
is generated from them by `isobar schema`.
"""

from __future__ import annotations

import datetime as dt
from enum import Enum
from itertools import pairwise
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from isobar.calendars import BusinessDayConvention
from isobar.dates import date_to_days
from isobar.daycount import DayCount, parse_day_count

ALLOWED_FREQUENCIES = (1, 2, 4, 6, 12)


class CouponType(str, Enum):
    """How the coupon rate is specified."""

    FIXED = "fixed"
    ZERO = "zero"
    STEP_UP = "step_up"


class StubRule(str, Enum):
    """Whether an irregular period is shorter or longer than a regular one."""

    SHORT = "short"
    LONG = "long"


class Direction(str, Enum):
    """Direction in which regular coupon dates are generated."""

    BACKWARD = "backward"  # from maturity, so any stub is at the start
    FORWARD = "forward"  # from issue, so any stub is at the end


class CouponStep(BaseModel):
    """A coupon rate that applies to accrual periods starting on or after from_date."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    from_date: dt.date
    rate: float = Field(ge=0.0, le=1.0)


class Amortization(BaseModel):
    """Principal repaid on a coupon date, as a fraction of the original face value."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    date: dt.date
    fraction: float = Field(gt=0.0, lt=1.0)


class OptionExercise(BaseModel):
    """A call or put date and the exercise price in percent of outstanding face value."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    date: dt.date
    price: float = Field(gt=0.0, le=1000.0)


class TermSheet(BaseModel):
    """Contractual description of one bond. All conventions are fields."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    id: str = ""
    face: float = Field(default=100.0, gt=0.0)
    coupon_type: CouponType = CouponType.FIXED
    coupon_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    coupon_steps: list[CouponStep] = Field(default_factory=list)
    frequency: int = 2
    day_count: DayCount
    bdc: BusinessDayConvention = BusinessDayConvention.MODIFIED_FOLLOWING
    calendar: str = "weekends"
    issue_date: dt.date
    maturity_date: dt.date
    first_coupon_date: dt.date | None = None
    next_to_last_date: dt.date | None = None
    stub: StubRule = StubRule.SHORT
    direction: Direction = Direction.BACKWARD
    end_of_month: bool = False
    accrual_adjusted: bool = False
    ex_coupon_days: int = Field(default=0, ge=0, le=60)
    settlement_lag: int = Field(default=0, ge=0, le=10)
    redemption: float = Field(default=100.0, gt=0.0, le=1000.0)
    amortization: list[Amortization] = Field(default_factory=list)
    calls: list[OptionExercise] = Field(default_factory=list)
    puts: list[OptionExercise] = Field(default_factory=list)

    @field_validator("day_count", mode="before")
    @classmethod
    def _parse_day_count(cls, v: Any) -> Any:
        if isinstance(v, str):
            try:
                return parse_day_count(v)
            except ValueError as exc:
                raise ValueError(str(exc)) from exc
        return v

    @field_validator("bdc", mode="before")
    @classmethod
    def _parse_bdc(cls, v: Any) -> Any:
        if isinstance(v, str):
            return v.strip().lower().replace(" ", "_").replace("-", "_")
        return v

    @field_validator("frequency")
    @classmethod
    def _check_frequency(cls, v: int) -> int:
        if v not in ALLOWED_FREQUENCIES:
            raise ValueError(f"frequency must be one of {ALLOWED_FREQUENCIES}, got {v}")
        return v

    @model_validator(mode="after")
    def _check_consistency(self) -> TermSheet:
        if self.maturity_date <= self.issue_date:
            raise ValueError("maturity_date must be after issue_date")
        if self.day_count is DayCount.ACT_ACT_ICMA:
            if self.accrual_adjusted:
                raise ValueError("ACT/ACT ICMA cannot be combined with accrual_adjusted")
            if self.coupon_type is CouponType.ZERO:
                raise ValueError(
                    "ACT/ACT ICMA needs coupon periods, so it cannot be used for zero-coupon bonds"
                )
        self._check_coupon_fields()
        self._check_dates_in_range()
        self._check_amortization()
        return self

    def _check_coupon_fields(self) -> None:
        if self.coupon_type is CouponType.ZERO:
            if self.coupon_rate != 0.0 or self.coupon_steps:
                raise ValueError("zero-coupon bonds cannot have a coupon rate or steps")
            if self.amortization or self.calls or self.puts or self.ex_coupon_days:
                raise ValueError("zero-coupon bonds cannot have amortization, options or ex-coupon days")
        elif self.coupon_type is CouponType.FIXED:
            if self.coupon_steps:
                raise ValueError("fixed bonds cannot have coupon_steps, use coupon_type step_up")
        else:
            if not self.coupon_steps:
                raise ValueError("step_up bonds need at least one coupon step")
            dates = [s.from_date for s in self.coupon_steps]
            if any(b <= a for a, b in pairwise(dates)):
                raise ValueError("coupon_steps must have strictly increasing from_date")

    def _check_dates_in_range(self) -> None:
        for name in ("first_coupon_date", "next_to_last_date"):
            d = getattr(self, name)
            if d is not None and not (self.issue_date < d < self.maturity_date):
                raise ValueError(f"{name} must be strictly between issue_date and maturity_date")
        if (
            self.first_coupon_date is not None
            and self.next_to_last_date is not None
            and self.first_coupon_date > self.next_to_last_date
        ):
            raise ValueError("first_coupon_date must not be after next_to_last_date")
        for label, items in (("calls", self.calls), ("puts", self.puts)):
            ds = [x.date for x in items]
            if any(b <= a for a, b in pairwise(ds)):
                raise ValueError(f"{label} must have strictly increasing dates")
            if any(not (self.issue_date < d < self.maturity_date) for d in ds):
                raise ValueError(f"{label} dates must be between issue_date and maturity_date")

    def _check_amortization(self) -> None:
        ds = [a.date for a in self.amortization]
        if any(b <= a for a, b in pairwise(ds)):
            raise ValueError("amortization must have strictly increasing dates")
        if any(not (self.issue_date < d < self.maturity_date) for d in ds):
            raise ValueError("amortization dates must be between issue_date and maturity_date")
        if sum(a.fraction for a in self.amortization) >= 1.0:
            raise ValueError("amortization fractions must sum to less than 1")


class Quote(BaseModel):
    """Market input for one bond: a settlement (or trade) date and exactly one price quantity."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True, allow_inf_nan=False)

    settlement_date: dt.date | None = None
    trade_date: dt.date | None = None
    yield_: float | None = Field(default=None, alias="yield", gt=-1.0, lt=10.0)
    clean_price: float | None = Field(default=None, gt=0.0)
    dirty_price: float | None = Field(default=None, gt=0.0)
    spread: float | None = Field(default=None, gt=-1.0, lt=10.0)

    @model_validator(mode="after")
    def _check_one_quantity(self) -> Quote:
        given = [
            n
            for n, v in (
                ("yield", self.yield_),
                ("clean_price", self.clean_price),
                ("dirty_price", self.dirty_price),
                ("spread", self.spread),
            )
            if v is not None
        ]
        if len(given) != 1:
            raise ValueError(
                f"exactly one of yield, clean_price, dirty_price, spread is required, got {given or 'none'}"
            )
        if (self.settlement_date is None) == (self.trade_date is None):
            raise ValueError("exactly one of settlement_date and trade_date is required")
        return self

    @property
    def settlement_day(self) -> int:
        """Settlement date as a day number. Raises if the quote has a trade date instead."""
        if self.settlement_date is None:
            raise ValueError("the quote has a trade date, not a settlement date")
        return date_to_days(self.settlement_date)

    @property
    def kind(self) -> str:
        """Name of the supplied price quantity."""
        if self.yield_ is not None:
            return "yield"
        if self.clean_price is not None:
            return "clean_price"
        if self.dirty_price is not None:
            return "dirty_price"
        return "spread"


class PricingRequest(BaseModel):
    """A term sheet together with the market input to price it against."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    termsheet: TermSheet
    quote: Quote


QUOTE_FIELDS = frozenset({"settlement_date", "trade_date", "yield", "clean_price", "dirty_price", "spread"})
