# Project overview

## Problem

The Yubi Engineering Campus Challenge, Problem 1, asks for a deterministic, high-throughput bond pricing engine. The engine must handle market data, term-sheet conventions, day-count fractions, cash-flow schedules and price elasticity.

Bond pricing errors rarely come from the discounting formula. They come from conventions: which day count applies, how a coupon date that falls on a holiday is moved, how a short first coupon accrues, and what happens when a trade settles inside an ex-coupon window. A pricing engine therefore needs a precise model of these conventions and a way to show that its numbers are correct.

## Target users

- Engineers who need to price large batches of fixed-income instruments from term sheets and market data.
- Reviewers who need evidence that a computed price is correct and reproducible.

## Solution

Isobar takes a term sheet and a market snapshot (a quoted yield, a quoted price, or a discount curve) and returns a price receipt. A receipt contains:

- clean price, accrued interest, dirty price and yield
- the dated cash-flow schedule
- modified duration, convexity, DV01 and price-yield elasticity
- an error bound for the computed price
- a SHA-256 hash of the input and output

The engine is written in Python 3.12 and NumPy. It runs as a command-line tool for single bonds and for batches.

## Objectives

1. Compute prices that match an independent reference implementation (QuantLib) to 1e-9 on supported conventions.
2. Produce bit-identical output for the same input, regardless of worker count, batch composition or operating system.
3. State a numerical error bound with every price and verify the bound against an arbitrary-precision reference.
4. Price at least several hundred thousand bonds per second per core once schedules are compiled. The measured figure is recorded in `bench/results.md`.

## Scope

Implemented scope is listed in `REQUIREMENTS.md`. The engine covers fixed-rate, zero-coupon, step-up and amortizing bonds, short and long stubs, callable and puttable bonds, and a statistical estimate of demand elasticity.

Out of scope: floating-rate instruments, derivatives, portfolio management, order handling, any web service or database, and live market data feeds.

## Interpretation of "price elasticity of demand"

The challenge text does not define this term. Isobar reports three quantities and labels each one:

| Quantity | Type | Meaning |
|---|---|---|
| Price-yield elasticity | Exact | (dP/dy) * (y/P), derived from the pricing function |
| Duration, convexity, DV01 | Exact | First and second price sensitivities to yield |
| Demand elasticity | Estimated | d ln(Q) / d ln(P) from quote and trade samples, with a bootstrap confidence interval |

If the challenge organizers provide a specific definition, it replaces this interpretation.

## Related documents

- `REQUIREMENTS.md` for requirement IDs and status.
- `ARCHITECTURE.md` and `SYSTEM_DESIGN.md` for structure and data flow.
- `DECISIONS.md` for design choices and rejected alternatives.
