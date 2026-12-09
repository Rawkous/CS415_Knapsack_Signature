"""Shared model parameters for the wine dispatch planner (signature extension).

Every number the planner uses is defined here once. The backend (wine_dispatch.py),
the web page (wine_web.py, through /api/planner/setup) and the tests read this file.

The truck figures are simulation parameters for the model, not quotes.

Logic of the three steps:
  1. Shipment — a biweekly pool of whole orders with mixed product formats and due days.
  2. Loading comparison — each method loads each truck by dollars (wholesale revenue plus
     the late penalty avoided if the order is due this run). That is the knapsack that
     chooses which orders go when capacity is short.
  3. Efficient travel — every order must ship; each method packs trucks by kilograms so
     the cheap truck mix still fits. Money here is only the modeled dispatch cost.
"""
from dataclasses import dataclass
from fractions import Fraction

from wine_formats import BIWEEK_DAYS, LATE_RATE  # noqa: F401 — re-exported for the planner


@dataclass(frozen=True)
class Vehicle:
    key: str                     # small, large or semi
    name: str
    short: str
    payload_kg: int
    mpg: Fraction
    driver_per_hour: Fraction    # $ per driver hour
    mph: Fraction                # average speed
    vehicle_per_mile: Fraction   # $ per mile, excluding fuel and labor
    fixed_per_dispatch: Fraction  # $ per dispatch


VEHICLES = (
    Vehicle("small", "Small non-CDL box truck", "Small box", 4536,
            Fraction(10), Fraction(30), Fraction(45), Fraction("0.40"), Fraction(50)),
    Vehicle("large", "Large CDL box truck", "Large box", 7711,
            Fraction(8), Fraction(35), Fraction(45), Fraction("0.60"), Fraction(85)),
    Vehicle("semi", "Semi with 32-ft dry van", "Semi", 20411,
            Fraction("6.5"), Fraction(45), Fraction(45), Fraction("0.83"), Fraction(150)),
)
VEHICLE = {vehicle.key: vehicle for vehicle in VEHICLES}

FUEL_PER_GALLON = Fraction(5)  # $ per gallon of diesel

# Step 3 dispatches each candidate's trucks in this order: semis, then large boxes, then small boxes.
DISPATCH_ORDER = ("semi", "large", "small")

# Order generation (step 1). N is bottle-equivalent cases (12 × 750 ml); formats then
# turn that volume into packed kilograms, so a magnum case and a gift pack of the same
# wine do not weigh the same per dollar.
SEED = 42
SPARKLING_SHARE = Fraction(1, 5)          # sparkling_cases = floor(0.20 * N)
CATEGORIES = ("still", "sparkling")       # generated in this order
KG_PER_CASE = {"still": 16, "sparkling": 21}  # standard 12×750 ml case; other formats scale
ORDER_CASES = (5, 30)                     # whole case-equivalents per order; last may be smaller
WHOLESALE_SHARE = Fraction(2, 3)          # same assumption as wine_pipeline.py
GENERATOR_VERSION = 2                     # bump when the generation rule changes

METHODS = ("1a", "1b", "1c", "2a", "2b")
EXACT_METHODS = ("1a", "1b", "1c")

DEFAULT_CASES = 1400
DEFAULT_MILES = 100

LIMITS = {
    "max_cases": 3000,             # largest shipment N accepted
    "max_miles": 3000,             # longest one-way distance D accepted
    "solver_timeout_s": 60,        # one ./p3 call
    "max_table_cells": 20_000_000,  # (n + 1)(W + 1) for one DP call
    "max_enumerated": 250_000,     # (Js, Jl, Jt) combinations examined per method
    "max_attempts": 400,           # candidates loaded per method before falling back
    "max_solver_calls": 4000,      # ./p3 calls per method in step 3
    "method_time_s": 180,          # wall-clock safety net per method in step 3
}

# Estimated bytes the planner itself keeps while a method runs (step 3 peak space), in the
# same C-style units as the solver estimates: a 4-byte trip assignment per order, a 4-byte
# index per order still in the pool, 12 bytes per candidate (Js, Jl, Jt) and 4 per trip.
PLANNER_BYTES = {"per_order": 4, "per_pool_order": 4, "per_candidate": 12, "per_trip": 4}
