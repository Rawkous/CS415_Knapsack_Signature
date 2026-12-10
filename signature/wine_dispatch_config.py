"""Shared model parameters for the wine dispatch planner (signature extension).

Every number the planner uses is defined here once. The backend (wine_dispatch.py), the
edge-case scan (wine_edges.py), the web page (wine_web.py, through /api/planner/setup) and the
tests read this file.

The vehicle figures are simulation parameters for the model, not quotes.

What the planner does with them:
  Shipment            a biweekly pool of whole orders with mixed product formats and due days.
  Loading comparison  (terminal only) each method loads each vehicle once by dollars (wholesale
                      revenue plus the late penalty avoided if the order is due this run). That
                      is the knapsack that chooses which orders go when capacity is short.
  Travel plan         every order must ship; each method packs vehicles by kilograms so the
                      cheapest vehicle mix still fits. Money here is only the modeled dispatch
                      cost. This is the web page's results step.
  Edge cases          the shipment sizes at one distance where one method fills the cheapest
                      mix and another, loading the same vehicles in the same order, cannot.
"""
from dataclasses import dataclass
from fractions import Fraction

from wine_formats import BIWEEK_DAYS, LATE_RATE  # noqa: F401 — re-exported for the planner


@dataclass(frozen=True)
class Vehicle:
    key: str                     # van, small, large or semi
    name: str
    short: str
    payload_kg: int
    mpg: Fraction
    driver_per_hour: Fraction    # $ per driver hour
    mph: Fraction                # average speed
    vehicle_per_mile: Fraction   # $ per mile, excluding fuel and labor
    fixed_per_dispatch: Fraction  # $ per dispatch


# Smallest first. The cargo van is the cheapest dispatch but carries about a third of a small
# box truck (3,500 lb), so it only pays off for a remainder that would otherwise need a whole
# box truck: the spill a greedy packing can leave behind.
VEHICLES = (
    Vehicle("van", "High-roof cargo van", "Cargo van", 1588,
            Fraction(16), Fraction(25), Fraction(45), Fraction("0.25"), Fraction(30)),
    Vehicle("small", "Small non-CDL box truck", "Small box", 4536,
            Fraction(10), Fraction(30), Fraction(45), Fraction("0.40"), Fraction(50)),
    Vehicle("large", "Large CDL box truck", "Large box", 7711,
            Fraction(8), Fraction(35), Fraction(45), Fraction("0.60"), Fraction(85)),
    Vehicle("semi", "Semi with 32-ft dry van", "Semi", 20411,
            Fraction("6.5"), Fraction(45), Fraction(45), Fraction("0.83"), Fraction(150)),
)
VEHICLE = {vehicle.key: vehicle for vehicle in VEHICLES}
VEHICLE_KEYS = tuple(vehicle.key for vehicle in VEHICLES)

FUEL_PER_GALLON = Fraction(5)  # $ per gallon of diesel

# The planner dispatches each candidate's vehicles largest first: semis, large boxes, small
# boxes, then cargo vans. A van therefore always takes what the bigger trucks left behind.
DISPATCH_ORDER = ("semi", "large", "small", "van")

# Edge-case scan (wine_edges.py; the web page's edge-case buttons come from it): every shipment size at one distance is loaded onto its
# cheapest truck mix by exact DP and by greedy, then planned in full where only one of them fits.
# spare_kg None checks every size (about a minute per distance). A number skips sizes whose
# cheapest mix has more spare payload than that: faster, but a shortcut rather than a check, so
# the scan record then counts how many sizes it did not load. Tests use it to stay quick.
EDGE_SCAN = {
    "cases": (1, 3000),       # shipment sizes scanned, inclusive
    "spare_kg": None,         # None: load every size; a number: skip mixes with more spare kg
    "exact": "1b",            # the exact method the screen loads with (fewest table cells of 1a/1b)
    "greedy": "2a",           # the greedy method the screen loads with
    "workers": 8,             # ./p3 calls run in parallel during the scan
    "precompute_miles": ("1", "10", "100", "1000"),  # distances `make web-setup` scans ahead of time
}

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
    "max_enumerated": 250_000,     # (Jv, Js, Jl, Jt) combinations examined per method
    "max_attempts": 400,           # candidates loaded per method before falling back
    "max_solver_calls": 4000,      # ./p3 calls per method in step 3
    "method_time_s": 180,          # wall-clock safety net per method in step 3
}

# Estimated bytes the planner itself keeps while a method runs (step 3 peak space), in the
# same C-style units as the solver estimates: a 4-byte trip assignment per order, a 4-byte
# index per order still in the pool, 4 bytes per vehicle count in a candidate (Jv, Js, Jl, Jt)
# and 4 per trip.
PLANNER_BYTES = {"per_order": 4, "per_pool_order": 4, "per_candidate": 4 * len(VEHICLES), "per_trip": 4}
