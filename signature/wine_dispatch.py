#!/usr/bin/env python3
"""Wine dispatch planner (signature extension): one biweekly shipment.

  Shipment definition  N case-equivalents and a one-way distance D become whole orders
                       with mixed product formats (MoCo warehouse sizes) and due days
                       inside a two-week window. Late orders cost 3% of wholesale.
  Loading comparison   (terminal only) each method loads each vehicle once by dollars:
                       maximize sum(value_j x_j) within the payload, where value is wholesale
                       revenue plus the late penalty avoided. That is the knapsack that
                       chooses which orders go when the vehicle cannot take them all.
  Travel plan          every order (cargo group) must ship. Each truck mix is ranked by its
                       modeled round-trip cost; each method then tests the mixes from the
                       cheapest up, loading one truck at a time with a knapsack call whose
                       value equals weight, and keeps the first mix that ships everything.
                       A plan is proven cheapest when it costs the lower bound: the cheapest
                       mix whose combined payload covers the shipment. The web page's plan
                       step shows the dispatch plan first, then the model, the cost equation,
                       the candidate ranking, every knapsack handoff and the method comparison.

Every model number comes from wine_dispatch_config.py. The C++ methods run unchanged
through `./p3 <case> --planner-method M` (wine_signature.run_method); the checks and the
arithmetic live here, and the web page (wine_web.py) only sends inputs and draws results.

    python3 signature/wine_dispatch.py --cases 1400 --miles 100
    python3 signature/wine_dispatch.py --cases 1400 --miles 100 --json output/dispatch.json

Written with AI assistance as part of the signature extension (see README).
"""
import argparse
import hashlib
import json
import math
import random
import re
import sys
import threading
import time
from collections import Counter, OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import asdict, dataclass
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from functools import cmp_to_key
from pathlib import Path

import wine_dispatch_config as cfg
import wine_formats as formats
from wine_numbers import percent
from wine_pipeline import wine_category
from wine_signature import METHODS as METHOD_NAMES
from wine_signature import SolverError, run_method
from wine_sources import CatalogUnavailable, WineCatalog

# Step 2 chooses orders by dollars. Step 3 packs the accepted plan by kilograms.
OBJECTIVE = {
    "text": "maximize sum(value_j * x_j)",
    "constraint": "sum(weight_j * x_j) <= truck_payload_kg",
    "domain": "x_j in {0, 1}",
    "note": ("Each item is one whole order. Its weight is packed kg; its value is wholesale "
             "revenue plus the late penalty avoided when the order is due this biweekly run."),
}
PACK_OBJECTIVE = {
    "text": "maximize sum(weight_j * x_j)",
    "constraint": "sum(weight_j * x_j) <= truck_payload_kg",
    "domain": "x_j in {0, 1}",
    "note": ("In the travel plan each group's knapsack value equals its weight, so a call packs the "
             "greatest weight it can into the one truck it is given."),
}

# What each method's own counter counts and what its native space figure measures.
OPS_UNITS = {
    "1a": "table cells filled + backtrack steps",
    "1b": "states computed + backtrack steps",
    "1c": "hash-chain key comparisons (solve + recovery)",
    "2a": "merge-sort comparisons + fit checks + listing pass",
    "2b": "heap comparisons + lightest-order scan + fit checks + listing pass",
}
SPACE_UNITS = {"1a": "table cells", "1b": "table cells", "1c": "hash entries",
               "2a": "items", "2b": "items"}
# What "table cells used" means for each method, one solver call at a time.
CELL_UNITS = {
    "1a": "every cell of the n x W table is filled",
    "1b": "only the cells the memory function needed (its counter minus the backtrack steps)",
    "1c": "hash-table entries stored, one per state needed",
    "2a": "no table: greedy keeps a sorted list of the n orders",
    "2b": "no table: greedy keeps a heap of the n orders",
}

ACCOUNTING = {
    "ops": ("Each method's own Total Basic Ops counter as ./p3 prints it, the measure Task 3 "
            "compares. The counters count different kinds of step (1c counts hash-chain key "
            "comparisons), so read the operation ranking with the units shown."),
    "space": ("Estimated auxiliary bytes from this build's type sizes: 4 per table cell for 1a and "
              "1b; 24 per stored state plus 8 per bucket for 1c (k = n*W, capped at 4,000,037); "
              "12 per item copy for 2a and 2b. Allocator overhead is not included. Native figures "
              "(cells, entries, items) stay visible beside the bytes."),
    "solver_only": "Operations of the solver calls that built the accepted plan's trips.",
    "end_to_end": ("Every solver call the method made in step 3 (small-box baseline, rejected "
                   "candidates and the accepted plan) plus the planner's own steps: one per "
                   "truck mix examined, one per candidate sort comparison, one per order examined "
                   "when a trip's orders leave the pool and one per remaining-capacity check."),
    "phases": ("End-to-end = baseline + candidate tests + planner steps. The baseline is the "
               "method's own small-box plan, which sets the budget B for the candidate list. "
               "Candidate tests are the rejected mixes plus the accepted one. When the accepted "
               "mix is the baseline's own, its calls are the baseline's and are counted once."),
    "memory": ("The largest single call's estimated auxiliary bytes plus the planner's own state at that "
               "moment: 4 bytes per table cell for 1a and 1b, 24 per stored state plus 8 per bucket for 1c "
               "(k = n*W buckets, capped at 4,000,037), 12 per item copy for 2a and 2b. Allocator overhead "
               "is not included."),
    "runtime": ("Measured wall-clock time of the method's whole planning run, including starting "
                "./p3 once per call. The five methods run at the same time, so it is a rough, "
                "machine-dependent figure, kept apart from the operation counts."),
    "peak": ("Largest single solver call's auxiliary bytes plus the planner's own state at that "
             "moment (4 bytes per order assignment, 4 per order still in the pool, 12 per "
             "candidate, 4 per trip). Solver calls run one after another, so this is the most "
             "auxiliary memory active at once."),
    "shared": ("Generating the shipment (step 1) is shared by all methods and is not attributed "
               "to any of them. Each method builds its own baseline and candidate list, so that "
               "work is attributed to the method."),
}


class PlannerError(Exception):
    """A problem the user can act on: bad input, missing catalog data, a limit, a failed check."""

    def __init__(self, code, message, field=None, status=400, hint=None):
        super().__init__(message)
        self.code, self.field, self.status, self.hint = code, field, status, hint

    def as_dict(self):
        return {"code": self.code, "message": str(self), "field": self.field, "hint": self.hint}


# --------------------------------------------------------------------------- step 1


@dataclass(frozen=True)
class Order:
    id: str          # stable shipment ID, WD-0001 ...
    index: int       # 1-based position in the shipment
    wine_id: int
    variety: str
    category: str    # still or sparkling
    cases: int       # bottle-equivalent cases (12 × 750 ml), for the N accounting
    kg: int
    format_key: str = "bottle_case"
    units: int = 1
    bottles: float = 12.0
    due_day: int = 0
    price: float = 0.0
    revenue: int = 0
    late: int = 0
    value: int = 0   # revenue + late; what step 2 maximises


@dataclass(frozen=True)
class Scenario:
    id: str
    pool_id: str     # the order pool alone: same N and catalog give the same pool at any D
    cases: int
    miles: str       # one-way distance D, canonical decimal text
    orders: tuple
    still_cases: int
    sparkling_cases: int
    shipment_kg: int
    costs: dict      # vehicle key -> cost breakdown
    catalog: dict
    late_pool: int = 0
    due_this_run: int = 0

    def cost_cents(self, key):
        return self.costs[key]["cents"]

    def public(self):
        mix = {c: {"cases": sum(o.cases for o in self.orders if o.category == c),
                   "orders": sum(1 for o in self.orders if o.category == c),
                   "kg": sum(o.kg for o in self.orders if o.category == c)} for c in cfg.CATEGORIES}
        formats_mix = Counter(o.format_key for o in self.orders)
        return {
            "id": self.id, "pool_id": self.pool_id, "cases": self.cases, "miles": self.miles,
            "seed": cfg.SEED, "shipment_kg": self.shipment_kg, "still_cases": self.still_cases,
            "sparkling_cases": self.sparkling_cases, "order_count": len(self.orders), "mix": mix,
            "formats": dict(formats_mix), "late_pool": self.late_pool,
            "due_this_run": self.due_this_run, "biweek_days": formats.BIWEEK_DAYS,
            "late_rate": formats.LATE_RATE,
            "orders": [asdict(o) for o in self.orders],
            "costs": [self.costs[v.key] for v in cfg.VEHICLES], "catalog": self.catalog,
        }


def parse_cases(raw):
    """N: a positive whole number of cases within the configured limit."""
    limit = cfg.LIMITS["max_cases"]
    value = None
    if isinstance(raw, bool):
        value = None
    elif isinstance(raw, int):
        value = raw
    elif isinstance(raw, float) and math.isfinite(raw) and raw.is_integer():
        value = int(raw)
    elif isinstance(raw, str) and re.fullmatch(r"\+?\d+", raw.strip()):
        value = int(raw.strip())
    if value is None:
        raise PlannerError("invalid_cases", "Enter the number of cases as a whole number, such as 1400.",
                           field="cases")
    if value < 1:
        raise PlannerError("invalid_cases", "Ship at least 1 case.", field="cases")
    if value > limit:
        raise PlannerError("cases_limit", f"This planner accepts up to {limit:,} cases per shipment "
                           f"(asked for {value:,}). Split a larger shipment into several runs.",
                           field="cases")
    return value


def parse_miles(raw):
    """D: a positive, finite one-way distance in miles within the configured limit."""
    limit = cfg.LIMITS["max_miles"]
    text = None
    if isinstance(raw, bool):
        text = None
    elif isinstance(raw, int):
        text = str(raw)
    elif isinstance(raw, float):
        text = repr(raw)
    elif isinstance(raw, str):
        text = raw.strip()
    try:
        value = Decimal(text) if text else None
    except InvalidOperation:
        value = None
    if value is None or not value.is_finite():
        raise PlannerError("invalid_miles", "Enter the one-way distance in miles as a number, such as 100.",
                           field="miles")
    if value <= 0:
        raise PlannerError("invalid_miles", "The one-way distance must be more than 0 miles.", field="miles")
    if value > limit:
        raise PlannerError("miles_limit", f"This planner accepts one-way distances up to {limit:,} miles.",
                           field="miles")
    if value.as_tuple().exponent < -3:
        raise PlannerError("invalid_miles", "Give the distance to at most 3 decimal places.", field="miles")
    return format(value.normalize(), "f")


def round_cents(amount):
    """Dollars (a nonnegative Fraction) to whole cents, rounding half a cent up."""
    return math.floor(amount * 100 + Fraction(1, 2))


def split_cents(total_cents, parts):
    """Whole-cent parts that add up to exactly total_cents (largest remainder).

    Each part is first rounded down; the cents still missing go one each to the parts with the
    largest leftover fraction (ties in the order given). Every part stays within one cent of its
    exact value, and a row or column of parts always sums to the dispatch cost it explains.
    """
    exact = {key: Fraction(value) * 100 for key, value in parts.items()}
    cents = {key: math.floor(value) for key, value in exact.items()}
    missing = total_cents - sum(cents.values())
    order = sorted(exact, key=lambda key: -(exact[key] - cents[key]))
    if not 0 <= missing <= len(order):
        raise PlannerError("verification_failed", "A dispatch cost does not match its parts.", status=500)
    for key in order[:missing]:
        cents[key] += 1
    return cents


def dispatch_cost(vehicle, miles):
    """The modeled cost of one round trip, with its parts.

    round_trip = 2D; fuel = round_trip * $5 / MPG; labor = round_trip * hourly / mph;
    vehicle = round_trip * $/mile; cost = fixed + fuel + labor + vehicle. Only the total is rounded
    to the cent, once; every plan total sums these cents. The parts shown are that total split into
    whole cents (split_cents), so they add up to it exactly.
    """
    round_trip = 2 * Fraction(Decimal(miles))
    fuel = round_trip * cfg.FUEL_PER_GALLON / vehicle.mpg
    labor = round_trip * vehicle.driver_per_hour / vehicle.mph
    expense = round_trip * vehicle.vehicle_per_mile
    total = vehicle.fixed_per_dispatch + fuel + labor + expense
    return {
        "vehicle": vehicle.key, "name": vehicle.name, "short": vehicle.short,
        "payload_kg": vehicle.payload_kg, "round_trip_miles": float(round_trip),
        **split_cents(round_cents(total), {"fixed_cents": vehicle.fixed_per_dispatch, "fuel_cents": fuel,
                                           "labor_cents": labor, "vehicle_cents": expense}),
        "cents": round_cents(total),
        "inputs": {"mpg": float(vehicle.mpg), "driver_per_hour": float(vehicle.driver_per_hour),
                   "mph": float(vehicle.mph), "vehicle_per_mile": float(vehicle.vehicle_per_mile),
                   "fixed_per_dispatch": float(vehicle.fixed_per_dispatch),
                   "fuel_per_gallon": float(cfg.FUEL_PER_GALLON)},
    }


def split_cases(cases):
    sparkling = math.floor(cases * cfg.SPARKLING_SHARE)
    return cases - sparkling, sparkling


def _wine_row(row):
    """Accept (id, variety) or (id, variety, price); default price $20 when the fixture omits it."""
    if len(row) >= 3:
        return int(row[0]), str(row[1]), float(row[2])
    return int(row[0]), str(row[1]), 20.0


def generate_orders(cases, wines, seed=cfg.SEED):
    """Whole orders for N case-equivalents, with mixed formats and biweekly due days.

    N is measured in standard 12×750 ml cases. Each order draws a product format from the
    MoCo warehouse share, converts that volume into packed kilograms, prices it from the
    wine's bottle price, and gets a due day in the two-week window. Value = wholesale
    revenue + late penalty (3% when due this run).
    """
    still, sparkling = split_cases(cases)
    by_category = {category: [] for category in cfg.CATEGORIES}
    for row in wines:
        wine_id, variety, price = _wine_row(row)
        by_category[wine_category(variety)].append((wine_id, variety, price))
    wanted = {"still": still, "sparkling": sparkling}
    missing = [c for c in cfg.CATEGORIES if wanted[c] > 0 and not by_category[c]]
    if missing:
        category = missing[0]
        rule = ("a variety containing 'Sparkling' or 'Champagne'" if category == "sparkling"
                else "any other variety")
        raise PlannerError(
            "missing_category",
            f"The catalog has no {category} wines ({rule}), but this shipment needs "
            f"{wanted[category]:,} {category} cases.", field="cases", status=409,
            hint=("Rebuild the catalog with more pages, for example: "
                  "python3 signature/wine_pipeline.py fetch --refresh --pages 30"))

    rng = random.Random(seed)
    share = formats.load_share()
    keys = [k for k, w in share.items() if w > 0]
    weights = [share[k] for k in keys]
    low, high = cfg.ORDER_CASES
    orders = []
    for category in cfg.CATEGORIES:
        remaining = wanted[category]
        while remaining > 0:
            size = min(rng.randint(low, high), remaining)  # case-equivalents of volume
            wine_id, variety, price = rng.choice(by_category[category])
            key = rng.choices(keys, weights)[0]
            fmt = formats.FORMATS[key]
            # Convert case-equivalents into whole units of this format (at least one).
            bottles_wanted = size * 12
            units = max(1, round(bottles_wanted / fmt.bottles))
            bottles = fmt.bottles * units
            cases_eq = max(1, round(bottles / 12))
            # Keep the category total close to N: last order may shrink.
            if cases_eq > remaining:
                units = max(1, int(remaining * 12 / fmt.bottles))
                bottles = fmt.bottles * units
                cases_eq = max(1, min(remaining, round(bottles / 12)))
            kg = formats.kg_for(fmt, category) * units
            due_day = rng.randint(0, formats.BIWEEK_DAYS + 6)
            revenue = round(bottles * price * float(cfg.WHOLESALE_SHARE))
            late = round(formats.LATE_RATE * revenue) if due_day < formats.BIWEEK_DAYS else 0
            if revenue <= 0:
                continue
            index = len(orders) + 1
            orders.append(Order(
                f"WD-{index:04d}", index, wine_id, variety, category, cases_eq, kg,
                format_key=key, units=units, bottles=bottles, due_day=due_day,
                price=price, revenue=revenue, late=late, value=revenue + late))
            remaining -= cases_eq
    return orders


def digest(*parts):
    text = json.dumps(parts, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(text.encode()).hexdigest()


def vehicle_config():
    return [[v.key, v.payload_kg, str(v.mpg), str(v.driver_per_hour), str(v.mph),
             str(v.vehicle_per_mile), str(v.fixed_per_dispatch)] for v in cfg.VEHICLES]


def build_scenario(cases, miles, wines):
    """Step 1: validate N and D, generate and check the orders, and freeze the scenario."""
    cases, miles = parse_cases(cases), parse_miles(miles)
    orders = generate_orders(cases, wines)
    still, sparkling = split_cases(cases)
    shipment_kg = sum(o.kg for o in orders)

    # Case-equivalents still track N; packed kg follows the formats, so it is no longer
    # still*16 + sparkling*21.
    checks = [
        (sum(o.cases for o in orders) == cases, "order cases do not sum to N"),
        (sum(o.cases for o in orders if o.category == "sparkling") == sparkling, "sparkling cases differ"),
        (all(o.cases >= 1 and o.kg >= 1 and o.value >= o.revenue >= 0 for o in orders),
         "an order has a bad case count, weight or value"),
        (len({o.id for o in orders}) == len(orders), "order IDs are not unique"),
    ]
    for ok, message in checks:
        if not ok:
            raise PlannerError("generation_failed", f"Generated orders failed a check: {message}.", status=500)

    fingerprint = digest([list(row) for row in wines])[:16]
    generation = {"seed": cfg.SEED, "share": str(cfg.SPARKLING_SHARE), "kg": cfg.KG_PER_CASE,
                  "sizes": cfg.ORDER_CASES, "version": cfg.GENERATOR_VERSION,
                  "formats": formats.load_share(), "late_rate": formats.LATE_RATE}
    pool_id = "pool-" + digest(cases, fingerprint, generation)[:12]
    scenario_id = "sc-" + digest(pool_id, miles, vehicle_config(), str(cfg.FUEL_PER_GALLON))[:12]
    counts = Counter(wine_category(_wine_row(row)[1]) for row in wines)
    return Scenario(
        id=scenario_id, pool_id=pool_id, cases=cases, miles=miles, orders=tuple(orders),
        still_cases=still, sparkling_cases=sparkling, shipment_kg=shipment_kg,
        costs={v.key: dispatch_cost(v, miles) for v in cfg.VEHICLES},
        catalog={"fingerprint": fingerprint, "wines": len(wines), "still": counts["still"],
                 "sparkling": counts["sparkling"]},
        late_pool=sum(o.late for o in orders),
        due_this_run=sum(1 for o in orders if o.due_day < formats.BIWEEK_DAYS))


# --------------------------------------------------------------------------- one load


def backtrack_steps(subset, weights, capacity):
    """Steps the shared subset recovery takes for this answer (1a and 1b both run it).

    Recovery walks i = n down to 1 and stops once the capacity left reaches 0, one counted step
    per row; it takes item i exactly when i is in the returned subset. So the subset alone gives
    the number of steps, without the table.
    """
    taken, left, steps = set(subset), capacity, 0
    for i in range(len(weights), 0, -1):
        if left == 0:
            break
        steps += 1
        if i in taken:
            left -= weights[i - 1]
    return steps


def table_cells(method, weights, capacity, raw, subset):
    """(cells used, cells reserved) by one solver call.

    1a fills all n*W cells of its (n+1)(W+1) table. 1b reserves the same table but fills only the
    states its memory function reaches: its printed counter counts one per state plus one per
    backtrack step, so the states are the counter minus backtrack_steps. 1c stores one hash entry
    per state (./p3 prints it as Space Taken). Greedy builds no table.
    """
    n = len(weights)
    full = (n + 1) * (capacity + 1)
    if method == "1a":
        return n * capacity, full
    if method == "1b":
        cells = raw["ops"] - backtrack_steps(subset, weights, capacity)
        if not 0 < cells <= n * capacity:
            raise PlannerError("verification_failed", f"1b reported {raw['ops']:,} basic operations, which does not "
                               f"match one per table cell filled plus one per backtrack step ({cells:,} cells "
                               f"for a {n} x {capacity:,} table).", status=500)
        return cells, full
    if method == "1c":
        entries = raw.get("space") or 0
        return entries, entries
    return 0, 0


def solve_load(method, offered, capacity, solve=run_method, limits=cfg.LIMITS, by="dollars"):
    """One method loads one truck from `offered` (orders in stable shipment order).

    by='dollars' (step 2): value is each order's revenue + late penalty.
    by='kg' (step 3): value equals weight, so packing maximises fill for the cheap truck mix.
    """
    n = len(offered)
    if method in cfg.EXACT_METHODS and (n + 1) * (capacity + 1) > limits["max_table_cells"]:
        raise PlannerError("resource_limit", f"{method} would need a {(n + 1) * (capacity + 1):,}-cell "
                           f"table, over the {limits['max_table_cells']:,}-cell limit.", status=413)
    weights = [o.kg for o in offered]
    values = weights if by == "kg" else [max(1, o.value) for o in offered]
    raw = solve(method, weights, values, capacity, timeout=limits["solver_timeout_s"],
                planner=(by == "kg"))

    subset = raw.get("subset")
    if not isinstance(subset, list) or not all(isinstance(i, int) and not isinstance(i, bool)
                                               for i in subset):
        raise SolverError(f"{method} returned a malformed subset")
    if any(i < 1 or i > n for i in subset):
        raise SolverError(f"{method} returned an item outside 1..{n}")
    if len(set(subset)) != len(subset):
        raise SolverError(f"{method} returned an item twice")
    chosen = [offered[i - 1] for i in sorted(subset)]
    kg = sum(o.kg for o in chosen)
    value = sum(o.kg if by == "kg" else o.value for o in chosen)
    if kg > capacity:
        raise SolverError(f"{method} loaded {kg:,} kg onto a {capacity:,} kg truck")
    if raw.get("value") != value:
        raise SolverError(f"{method} reported {raw.get('value')} but the chosen orders total {value}")
    for key in ("ops", "aux_bytes"):
        if not isinstance(raw.get(key), int) or raw[key] < 0:
            raise SolverError(f"{method} returned no {key} figure")
    native = {"1a": (n + 1) * (capacity + 1), "1b": (n + 1) * (capacity + 1),
              "1c": raw.get("space"), "2a": n, "2b": n}[method]
    cells_used, cells_reserved = table_cells(method, weights, capacity, raw, subset)
    return {
        "method": method, "order_ids": [o.id for o in chosen], "orders": len(chosen),
        "cases": sum(o.cases for o in chosen), "loaded_kg": kg, "loaded_value": value,
        "ops": raw["ops"], "native_space": native, "space_unit": SPACE_UNITS[method],
        "buckets": raw.get("buckets"), "aux_bytes": raw["aux_bytes"], "by": by,
        "cells_used": cells_used, "cells_reserved": cells_reserved,
    }


def ties(rows, key, best):
    """The best value of `key` among rows and every row that reaches it."""
    if not rows:
        return {"value": None, "methods": [], "available": False}
    value = best(row[key] for row in rows)
    return {"value": value, "methods": [row["method"] for row in rows if row[key] == value],
            "available": True}


# --------------------------------------------------------------------------- step 2


def loading_comparison(scenario, solve=run_method, limits=cfg.LIMITS):
    """Step 2: all five methods load each truck once from the full, original shipment (one run per method per vehicle)."""
    trucks = []
    for vehicle in cfg.VEHICLES:
        rows = []
        for method in cfg.METHODS:
            row = {"method": method, "name": METHOD_NAMES[method], "ops_unit": OPS_UNITS[method]}
            try:
                load = solve_load(method, scenario.orders, vehicle.payload_kg, solve, limits,
                                  by="dollars")
                row.update(load, status="ok",
                           utilization=percent(load["loaded_kg"], vehicle.payload_kg, 2))
            except (SolverError, PlannerError) as error:
                row.update(status="error", error=str(error))
            rows.append(row)
        ok = [row for row in rows if row["status"] == "ok"]
        exact = [row for row in ok if row["method"] in cfg.EXACT_METHODS]
        exact_vals = sorted({row["loaded_value"] for row in exact})
        exact_check = {"ok": len(exact_vals) <= 1, "loaded_value": exact_vals,
                       "loaded_kg": sorted({row["loaded_kg"] for row in exact}),
                       "complete": len(exact) == len(cfg.EXACT_METHODS)}
        if not exact_check["ok"]:
            exact_check["message"] = ("The exact methods disagree on the best load: "
                                      + ", ".join(f"{r['method']} ${r['loaded_value']:,}" for r in exact))
        trucks.append({
            "vehicle": vehicle.key, "name": vehicle.name, "short": vehicle.short,
            "payload_kg": vehicle.payload_kg, "offered_orders": len(scenario.orders),
            "offered_kg": scenario.shipment_kg,
            "offered_value": sum(o.value for o in scenario.orders),
            "methods": rows,
            "best_load": ties(ok, "loaded_value", max), "fewest_ops": ties(ok, "ops", min),
            "least_space": ties(ok, "aux_bytes", min), "exact_check": exact_check,
            "errors": [row["method"] for row in rows if row["status"] == "error"],
        })
    return {"scenario_id": scenario.id, "pool_id": scenario.pool_id, "objective": OBJECTIVE,
            "trucks": trucks, "accounting": ACCOUNTING}


# --------------------------------------------------------------------------- step 3


class LimitReached(Exception):
    """A step-3 resource limit stopped the search."""


class MethodRun:
    """One method's step-3 run, with its solver work, planner overhead and peak space."""

    def __init__(self, scenario, method, solve, limits, clock):
        self.scenario, self.method, self.solve, self.limits, self.clock = scenario, method, solve, limits, clock
        self.started = clock()
        self.calls = self.solver_ops = 0
        self.peak = self.peak_solver = 0
        self.cells = self.peak_cells = 0   # table cells used over all calls; most reserved by one call
        self.candidates = 0
        self.attempts = 0
        self.rejected = Counter()
        # Solver calls and operations per phase: "baseline" (the small-box plan) or "candidates"
        # (testing truck mixes). The planner's own steps are counted by kind.
        self.phase = "baseline"
        self.work = {"baseline": Counter(), "candidates": Counter()}
        self.steps = Counter()

    @property
    def overhead(self):
        """The planner's own steps, all kinds together."""
        return sum(self.steps.values())

    def step(self, kind, count=1):
        self.steps[kind] += count

    def check_budget(self):
        if self.calls >= self.limits["max_solver_calls"]:
            raise LimitReached(f"{self.calls:,} solver calls (limit {self.limits['max_solver_calls']:,})")
        if self.clock() - self.started > self.limits["method_time_s"]:
            raise LimitReached(f"{self.limits['method_time_s']} s of planning")

    def load(self, pool, vehicle, trips_so_far):
        self.check_budget()
        try:
            load = solve_load(self.method, pool, vehicle.payload_kg, self.solve, self.limits,
                              by="kg")
        except PlannerError as error:
            if error.code == "resource_limit":
                raise LimitReached(str(error)) from error
            raise
        self.calls += 1
        self.solver_ops += load["ops"]
        self.work[self.phase].update(calls=1, ops=load["ops"])
        self.cells += load["cells_used"]
        self.peak_cells = max(self.peak_cells, load["cells_reserved"])
        bytes_ = cfg.PLANNER_BYTES
        planner = (bytes_["per_order"] * len(self.scenario.orders) + bytes_["per_pool_order"] * len(pool)
                   + bytes_["per_candidate"] * self.candidates + bytes_["per_trip"] * trips_so_far)
        self.peak = max(self.peak, load["aux_bytes"] + planner)
        self.peak_solver = max(self.peak_solver, load["aux_bytes"])
        return load

    def trip(self, vehicle, load, pool):
        """One truck's knapsack handoff: what the call was offered (`pool`), what it packed, what is left."""
        offered_kg = sum(order.kg for order in pool)
        return {"vehicle": vehicle.key, "order_ids": load["order_ids"], "orders": load["orders"],
                "cases": load["cases"], "kg": load["loaded_kg"], "payload_kg": vehicle.payload_kg,
                "utilization": percent(load["loaded_kg"], vehicle.payload_kg, 2),
                "cost_cents": self.scenario.cost_cents(vehicle.key), "ops": load["ops"],
                "aux_bytes": load["aux_bytes"], "cells_used": load["cells_used"],
                "cells_reserved": load["cells_reserved"],
                "offered_orders": len(pool), "offered_kg": offered_kg,
                "left_orders": len(pool) - load["orders"], "left_kg": offered_kg - load["loaded_kg"]}

    def remove(self, pool, load):
        self.step("pool_scan", len(pool))  # one step per order examined
        chosen = set(load["order_ids"])
        return [order for order in pool if order.id not in chosen]

    def baseline(self):
        """Small box trucks one after another until every order has shipped."""
        small = cfg.VEHICLE["small"]
        pool, trips = list(self.scenario.orders), []
        while pool:
            load = self.load(pool, small, len(trips))
            if not load["order_ids"]:
                raise PlannerError("no_progress", f"{self.method} loaded nothing onto a small box truck "
                                   f"with {len(pool)} orders waiting, so no baseline exists.", status=500)
            trips.append(self.trip(small, load, pool))
            pool = self.remove(pool, load)
        return trips

    def fill(self, counts):
        """Load a truck mix in dispatch order and keep going whatever happens.

        Unlike ship() nothing is rejected: every truck is loaded from what is still waiting, and
        the orders nobody took are returned. The edge-case view uses this to show a method on
        another method's trucks. Returns (trips, orders left over).
        """
        pool, trips = list(self.scenario.orders), []
        for truck in dispatch_list(counts):
            if not pool:
                break
            load = self.load(pool, truck, len(trips))
            trips.append(self.trip(truck, load, pool))
            pool = self.remove(pool, load)
        return trips, pool

    def ship(self, counts):
        """Load one candidate largest vehicle first (DISPATCH_ORDER), from the full shipment.

        Returns (trips, None) for a complete allocation, or (trips, reason) for a rejection.
        """
        trucks = dispatch_list(counts)
        pool, trips = list(self.scenario.orders), []
        remaining_kg = self.scenario.shipment_kg
        capacity_left = sum(truck.payload_kg for truck in trucks)
        for truck in trucks:
            if not pool:
                return trips, "unused dispatch"
            self.step("capacity_check")  # can the dispatches left still hold what is left?
            if remaining_kg > capacity_left:
                return trips, "remaining orders exceed the remaining payload"
            load = self.load(pool, truck, len(trips))
            if not load["order_ids"]:
                return trips, "no progress"
            trips.append(self.trip(truck, load, pool))
            pool = self.remove(pool, load)
            remaining_kg -= load["loaded_kg"]
            capacity_left -= truck.payload_kg
        if pool:
            return trips, "orders left after the last dispatch"
        return trips, None

    def enumerate(self, budget):
        """Every vehicle-count mix with J_i <= floor(B / cost_i) passing both filters, sorted.

        One loop per vehicle type, the largest outermost (DISPATCH_ORDER). A loop stops as soon
        as the mix so far costs more than B, because adding vehicles only costs more. Each
        candidate is (cost, dispatches, counts in VEHICLE_KEYS order); see mix_of().
        """
        keys = cfg.DISPATCH_ORDER
        cost = {key: self.scenario.cost_cents(key) for key in keys}
        payload = {key: cfg.VEHICLE[key].payload_kg for key in keys}
        bound = {key: budget // cost[key] for key in keys}
        need, limit = self.scenario.shipment_kg, self.limits["max_enumerated"]
        found, counts = [], {}
        examined = 0

        def walk(level, spent, held):
            nonlocal examined
            key, last = keys[level], level == len(keys) - 1
            for j in range(bound[key] + 1):
                if last:
                    examined += 1
                    if examined > limit:
                        raise LimitReached(f"more than {limit:,} combinations")
                total = spent + j * cost[key]
                if total > budget:
                    break
                counts[key] = j
                carried = held + j * payload[key]
                if not last:
                    walk(level + 1, total, carried)
                elif carried >= need:
                    found.append(candidate(counts, total))

        try:
            walk(0, 0, 0)
        finally:
            self.step("mix_examined", examined)

        def compare(a, b):
            self.step("sort_comparison")
            return (a > b) - (a < b)
        found.sort(key=cmp_to_key(compare))
        self.candidates = len(found)
        return examined, found


def dispatch_list(counts):
    """The vehicles of a mix in the order they are loaded: largest first (DISPATCH_ORDER)."""
    return [cfg.VEHICLE[key] for key in cfg.DISPATCH_ORDER for _ in range(counts.get(key, 0))]


def candidate(counts, total):
    """A mix as the planner ranks it: cost, then fewer dispatches, then counts (VEHICLE_KEYS order)."""
    row = tuple(counts.get(key, 0) for key in cfg.VEHICLE_KEYS)
    return (total, sum(row)) + row


def mix_of(row):
    """The {vehicle: count} mix of a candidate tuple."""
    return dict(zip(cfg.VEHICLE_KEYS, row[2:]))


def mix_payload(counts):
    """Combined payload of a mix, in kg."""
    return sum(cfg.VEHICLE[key].payload_kg * n for key, n in counts.items())


def mix_words(counts):
    """'1 semi + 2 cargo vans', largest vehicle first."""
    parts = []
    for key in cfg.DISPATCH_ORDER:
        n = counts.get(key, 0)
        if n:
            word = cfg.VEHICLE[key].short.lower()
            if n != 1:
                word += "es" if word.endswith("x") else "s"
            parts.append(f"{n} {word}")
    return " + ".join(parts) or "no vehicle"


def cheapest_mix(shipment_kg, costs):
    """The first-ranked candidate without loading anything: the cheapest mix whose combined payload
    covers the shipment (ties: fewer dispatches, then counts). It is the cost floor of every plan.

    No vehicle type is ever needed more than ceil(kg / payload) times (one fewer still covers the
    shipment and costs less), and given the other counts the smallest vehicle is best at the
    fewest that covers the rest, so this short search finds the same mix as plan_method's list.
    """
    keys = cfg.DISPATCH_ORDER
    *outer, inner = keys
    bound = {key: -(-shipment_kg // cfg.VEHICLE[key].payload_kg) for key in keys}
    best, counts = None, {}

    def walk(level, spent, held):
        nonlocal best
        if level == len(outer):
            rest = max(0, shipment_kg - held)
            counts[inner] = -(-rest // cfg.VEHICLE[inner].payload_kg)
            row = candidate(counts, spent + counts[inner] * costs[inner])
            if best is None or row < best:
                best = row
            return
        key = outer[level]
        for j in range(bound[key] + 1):
            counts[key] = j
            walk(level + 1, spent + j * costs[key], held + j * cfg.VEHICLE[key].payload_kg)

    walk(0, 0, 0)
    return best


def verify_plan(scenario, trips):
    """Every order ships exactly once, every trip fits, and the totals add up."""
    by_id = {order.id: order for order in scenario.orders}
    shipped = Counter(order_id for trip in trips for order_id in trip["order_ids"])
    problems = []
    if set(shipped) != set(by_id):
        problems.append(f"{len(set(by_id) - set(shipped))} orders not shipped, "
                        f"{len(set(shipped) - set(by_id))} unknown orders shipped")
    if any(count != 1 for count in shipped.values()):
        problems.append("an order shipped more than once")
    for number, trip in enumerate(trips, 1):
        kg = sum(by_id[i].kg for i in trip["order_ids"] if i in by_id)
        if kg != trip["kg"] or kg > cfg.VEHICLE[trip["vehicle"]].payload_kg:
            problems.append(f"trip {number} carries {kg:,} kg on a "
                            f"{cfg.VEHICLE[trip['vehicle']].payload_kg:,} kg truck")
        if trip["cost_cents"] != scenario.cost_cents(trip["vehicle"]):
            problems.append(f"trip {number} is charged the wrong cost")
    if sum(trip["cases"] for trip in trips) != scenario.cases:
        problems.append("delivered cases differ from N")
    if sum(trip["kg"] for trip in trips) != scenario.shipment_kg:
        problems.append("delivered kg differ from the shipment weight")
    if problems:
        raise PlannerError("verification_failed", "The plan failed verification: " + "; ".join(problems) + ".",
                           status=500)


def plan_record(scenario, trips):
    counts = {v.key: sum(1 for trip in trips if trip["vehicle"] == v.key) for v in cfg.VEHICLES}
    cost = sum(trip["cost_cents"] for trip in trips)
    expected = sum(counts[key] * scenario.cost_cents(key) for key in counts)
    if cost != expected:
        raise PlannerError("verification_failed", "The plan's cost is not the sum of its dispatches.", status=500)
    return {"counts": counts, "dispatches": len(trips), "cost_cents": cost,
            "cases": sum(trip["cases"] for trip in trips), "kg": sum(trip["kg"] for trip in trips),
            "solver_ops": sum(trip["ops"] for trip in trips),
            "cells_used": sum(trip["cells_used"] for trip in trips), "trips": trips}


STATUS_LABELS = {
    "found": "Cheapest plan this method found",
    "baseline": "Cheapest plan this method found: its small-box baseline",
    "limit": "Stopped by a resource limit: showing the small-box baseline",
    "error": "No plan: the method failed",
}

# The planner's own counted steps (end-to-end operations), with what each one is.
PLANNER_STEPS = {
    "mix_examined": "truck mix examined while listing candidates",
    "sort_comparison": "comparison while sorting the candidates by cost",
    "pool_scan": "group examined when a truck's groups leave the waiting pool",
    "capacity_check": "check that the trucks left can still hold the weight left",
}

def is_proven_cheapest(result):
    """True when the plan costs exactly the lower bound, so no plan in the model can cost less.

    The first-ranked candidate is the cheapest truck mix whose combined payload covers the
    shipment. Every method's list starts with that same mix, because the method's own baseline
    is on its list and costs at least as much. A cheaper mix would carry less than the shipment
    weighs, so a plan at that cost is the lowest possible, whichever method loaded it.
    """
    search, plan = result["search"], result["plan"]
    return bool(plan and search and search.get("lower_bound_cents") is not None
                and plan["cost_cents"] == search["lower_bound_cents"])


def status_detail(result, scenario):
    """One or two sentences on how the method's search ended."""
    search, status = result["search"], result["status"]
    if status == "error":
        return result["error"]
    cheapest = (f"No cheaper truck mix exists: every mix that costs less has less combined payload "
                f"than the shipment's {scenario.shipment_kg:,} kg.")
    above = ""
    if result["plan"] and search and not result["proven_cheapest"]:
        gap = result["plan"]["cost_cents"] - search["lower_bound_cents"]
        above = (f" It costs {dollars(gap)} more than the lower bound, so it is the cheapest plan this "
                 f"method found, not a proven optimum.")
    if status == "limit":
        text = (f"The search stopped at {result['limit']}, so the plan shown is the method's verified "
                f"small-box baseline, not a searched mix.")
        return f"{text} {cheapest}" if result["proven_cheapest"] else text + above
    rank, tried = search["accepted_rank"], search["attempts"]
    if status == "baseline" and rank == 1:
        return (f"The small-box baseline is the first-ranked candidate, so it reaches the cost lower bound, "
                f"the lowest possible cost in this model. {cheapest}")
    if status == "baseline":
        text = (f"All {tried} candidates ranked ahead of the small-box baseline were rejected, so the plan "
                f"is the baseline (candidate #{rank}).")
    elif rank == 1:
        return (f"The first of {search['candidates']} ranked candidates, the lower-bound mix, loaded every "
                f"order. {cheapest}")
    else:
        text = (f"Candidate #{rank} of {search['candidates']} loaded every order after {tried - 1} "
                f"higher-ranked candidate{'s were' if tried > 2 else ' was'} rejected.")
    if result["proven_cheapest"]:
        return f"{text} It costs the same as the first-ranked candidate. {cheapest}"
    return text + above


def plan_method(scenario, method, solve=run_method, limits=cfg.LIMITS, clock=time.monotonic):
    """Step 3 for one method, from the full original shipment."""
    run = MethodRun(scenario, method, solve, limits, clock)
    result = {"method": method, "name": METHOD_NAMES[method], "ops_unit": OPS_UNITS[method],
              "status": "error", "error": None, "limit": None, "plan": None, "baseline": None,
              "search": None}
    baseline = None
    accepted_work = Counter()   # solver calls and ops of the accepted candidate's test
    try:
        baseline_trips = run.baseline()
        verify_plan(scenario, baseline_trips)
        baseline = plan_record(scenario, baseline_trips)
        result["baseline"] = {"counts": baseline["counts"], "dispatches": baseline["dispatches"],
                              "cost_cents": baseline["cost_cents"]}

        run.phase = "candidates"
        examined, candidates = run.enumerate(baseline["cost_cents"])
        # The baseline's own counts always pass both filters, so the list is never empty.
        search = {"examined": examined, "candidates": len(candidates), "attempts": 0,
                  "rejected": {}, "accepted_rank": None, "accepted": None,
                  "lower_bound_cents": candidates[0][0], "lower_bound_mix": mix_of(candidates[0])}
        result["search"] = search
        for rank, row in enumerate(candidates, 1):
            total, counts = row[0], mix_of(row)
            if counts == baseline["counts"]:
                # Loading the baseline's own counts repeats the baseline exactly; reuse it.
                plan, status = baseline, "baseline"
            else:
                if run.attempts >= limits["max_attempts"]:
                    raise LimitReached(f"{run.attempts:,} candidate attempts (limit {limits['max_attempts']:,})")
                run.attempts += 1
                before = Counter(run.work["candidates"])
                trips, reason = run.ship(counts)
                spent = run.work["candidates"] - before
                if reason:
                    run.rejected[reason] += 1
                    continue
                verify_plan(scenario, trips)
                plan, status = plan_record(scenario, trips), "found"
                if plan["cost_cents"] != total:
                    raise PlannerError("verification_failed", "The accepted plan's cost differs from its "
                                       "candidate's cost.", status=500)
                accepted_work = spent
            search.update(accepted_rank=rank, accepted=counts, accepted_cents=total)
            result.update(plan=plan, status=status)
            break
    except LimitReached as reason:
        result["limit"] = str(reason)
        if baseline is not None:
            result.update(plan=baseline, status="limit")
        else:
            result.update(status="error", error=f"Stopped by a resource limit ({reason}) before the "
                                                f"small-box baseline was complete.")
    except (SolverError, PlannerError) as error:
        result.update(status="error", error=str(error), plan=None)

    if result["search"] is not None:
        result["search"].update(attempts=run.attempts, rejected=dict(run.rejected))
    result["proven_cheapest"] = is_proven_cheapest(result)
    result["status_label"] = STATUS_LABELS[result["status"]]
    result["status_detail"] = status_detail(result, scenario)
    baseline_work, candidate_work = run.work["baseline"], run.work["candidates"]
    result["accounting"] = {
        "solver_calls": run.calls, "solver_ops_all": run.solver_ops,
        "solver_ops_plan": result["plan"]["solver_ops"] if result["plan"] else None,
        "overhead_ops": run.overhead, "end_to_end_ops": run.solver_ops + run.overhead,
        # The same total by phase: baseline + candidate tests (rejected + accepted) + planner steps.
        "baseline_calls": baseline_work["calls"], "baseline_ops": baseline_work["ops"],
        "candidate_calls": candidate_work["calls"], "candidate_ops": candidate_work["ops"],
        "rejected_calls": candidate_work["calls"] - accepted_work["calls"],
        "rejected_ops": candidate_work["ops"] - accepted_work["ops"],
        "planner_steps": {kind: run.steps[kind] for kind in PLANNER_STEPS},
        "plan_is_baseline": result["status"] in ("baseline", "limit"),
        "cells_all": run.cells, "cells_plan": result["plan"]["cells_used"] if result["plan"] else None,
        "peak_cells_reserved": run.peak_cells,
        "peak_bytes": run.peak, "peak_solver_bytes": run.peak_solver,
        "elapsed_ms": round(1000 * (clock() - run.started)),
    }
    return result


def reduction(lower, higher):
    """100 * (1 - lower / higher), or None when there is nothing to compare against."""
    if higher is None or lower is None or higher <= 0:
        return None
    return percent(higher - lower, higher, 2)


def loader_effect(results):
    """Did the loading method change this shipment's cost? Exact (1a, 1b, 1c) against greedy (2a, 2b).

    Each side is its cheapest complete plan. The sentence is built here so the page only draws it.
    """
    def side(methods):
        rows = [r for r in results if r["method"] in methods and r["plan"]]
        if not rows:
            return None
        cost = min(r["plan"]["cost_cents"] for r in rows)
        return {"cost_cents": cost, "methods": [r["method"] for r in rows if r["plan"]["cost_cents"] == cost],
                "agree": len({r["plan"]["cost_cents"] for r in rows}) == 1}

    exact = side(cfg.EXACT_METHODS)
    greedy = side(tuple(m for m in cfg.METHODS if m not in cfg.EXACT_METHODS))
    effect = {"exact": exact, "greedy": greedy, "difference_cents": None, "outcome": "unavailable",
              "text": "One side returned no complete plan, so the loading methods cannot be compared here."}
    if exact and greedy:
        difference = greedy["cost_cents"] - exact["cost_cents"]
        effect["difference_cents"] = difference
        if difference == 0:
            effect.update(outcome="same", text=(
                f"No. DP loading (1a, 1b, 1c) and greedy loading (2a, 2b) both ship this shipment for "
                f"{dollars(exact['cost_cents'])}. The truck mix sets the cost here, not the loading method."))
        elif difference > 0:
            effect.update(outcome="exact_cheaper", text=(
                f"Yes. DP loading ships it for {dollars(exact['cost_cents'])}; greedy loading could not fit "
                f"that truck mix and pays {dollars(greedy['cost_cents'])}, {dollars(difference)} more."))
        else:
            effect.update(outcome="greedy_cheaper", text=(
                f"Yes, and against the DP methods. Greedy loading ships it for {dollars(greedy['cost_cents'])}; "
                f"filling each truck as full as possible left a remainder that needed a dearer mix, "
                f"{dollars(exact['cost_cents'])}, {dollars(-difference)} more."))
    return effect


def trip_key(plan):
    """The loads of a plan: which groups ride on which truck, in dispatch order."""
    return tuple((trip["vehicle"], tuple(sorted(trip["order_ids"]))) for trip in plan["trips"])


def load_patterns(results):
    """Group the methods whose plans put the same groups on the same trucks, and say what differs.

    Returns {"patterns": [...], "same_cost": bool, "outcome", "text"}. outcome is "identical" (one
    pattern), "same_cost" (different loads, one cost) or "cost_differs".
    """
    patterns = {}
    for r in results:
        if not r["plan"]:
            continue
        key = trip_key(r["plan"])
        if key not in patterns:
            plan = r["plan"]
            patterns[key] = {"methods": [], "cost_cents": plan["cost_cents"], "counts": plan["counts"],
                             "words": mix_words(plan["counts"]), "dispatches": plan["dispatches"],
                             "loads": [{"vehicle": t["vehicle"], "kg": t["kg"], "payload_kg": t["payload_kg"],
                                        "orders": t["orders"]} for t in plan["trips"]]}
        patterns[key]["methods"].append(r["method"])
    rows = sorted(patterns.values(), key=lambda p: (p["cost_cents"], cfg.METHODS.index(p["methods"][0])))
    names = lambda p: ", ".join(p["methods"])   # noqa: E731
    loads = lambda p: " + ".join(f"{cfg.VEHICLE[l['vehicle']].short.lower()} {l['kg']:,} kg"   # noqa: E731
                                 for l in p["loads"])
    if not rows:
        return {"patterns": [], "same_cost": None, "outcome": "unavailable", "text": "No method returned a plan."}
    if len(rows) == 1:
        text = (f"All methods with a plan put the same groups on the same trucks: {rows[0]['words']}, "
                f"{dollars(rows[0]['cost_cents'])}.")
        return {"patterns": rows, "same_cost": True, "outcome": "identical", "text": text}
    costs = {p["cost_cents"] for p in rows}
    detail = "; ".join(f"{names(p)}: {loads(p)}" for p in rows)
    if len(costs) == 1:
        mixes = {tuple(sorted(p["counts"].items())) for p in rows}
        trucks = (f"the same trucks ({rows[0]['words']})" if len(mixes) == 1
                  else "different trucks that cost the same")
        text = (f"Same cost, different loads. Every plan costs {dollars(rows[0]['cost_cents'])} with {trucks}, "
                f"but the groups are packed differently ({detail}). The packing difference fits inside the "
                f"spare payload, so it does not change the dispatch cost.")
        return {"patterns": rows, "same_cost": True, "outcome": "same_cost", "text": text}
    best = rows[0]
    worse = [p for p in rows if p["cost_cents"] > best["cost_cents"]]
    parts = [f"{names(p)} send {p['words']} for {dollars(p['cost_cents'])}, "
             f"{dollars(p['cost_cents'] - best['cost_cents'])} more" for p in worse]
    text = (f"The packing changed the trucks and the cost. {names(best)} ship everything on {best['words']} "
            f"for {dollars(best['cost_cents'])}; " + "; ".join(parts) + f". Loads: {detail}.")
    return {"patterns": rows, "same_cost": False, "outcome": "cost_differs", "text": text}


RANKING = ("Lowest delivery cost first (the modeled cost of every dispatch). Among plans that cost the "
           "same, the one that packs its trucks fullest ranks higher (the heaviest first truck, then second, "
           "and so on). Then the fewest solver basic operations spent loading the plan's trucks, then the "
           "fewest table cells those calls filled. Each method counts its own kind of step, so the "
           "operation tie-break compares counters with different units.")


def fill_key(result):
    """Fuller trucks first: each truck's packed kg in loading order, negated so that a smaller key is fuller."""
    return tuple(-trip["kg"] for trip in result["plan"]["trips"])


def rank_key(result):
    """Best first: expense, then the fullest loads, then the plan's basic operations and table cells, then task order."""
    a = result["accounting"]
    return (result["plan"]["cost_cents"], fill_key(result), a["solver_ops_plan"], a["cells_plan"],
            cfg.METHODS.index(result["method"]))


def expenses(scenario, plan):
    """The expected expense of a plan, per vehicle type, with the fixed, fuel, labor and vehicle parts.

    Each dispatch's cost is rounded to the cent once (dispatch_cost) and split into whole-cent
    parts that add up to it exactly, so every row and column of the table sums to its total.
    """
    rows = []
    for key in cfg.DISPATCH_ORDER:
        count = plan["counts"].get(key, 0)
        if not count:
            continue
        c = scenario.costs[key]
        rows.append({"vehicle": key, "name": c["name"], "short": c["short"], "count": count,
                     "payload_kg": c["payload_kg"], "per_dispatch_cents": c["cents"],
                     **{f"{part}_cents": count * c[f"{part}_cents"] for part in ("fixed", "fuel", "labor", "vehicle")},
                     "subtotal_cents": count * c["cents"]})
    total = sum(row["subtotal_cents"] for row in rows)
    return {"rows": rows, "total_cents": total, "per_case_cents": round(total / scenario.cases, 2),
            "round_trip_miles": scenario.costs[cfg.VEHICLE_KEYS[0]]["round_trip_miles"],
            "dispatches": plan["dispatches"]}


def best_method(scenario, ranked):
    """The top-ranked method, why it ranks first, and its plan's expected expense."""
    if not ranked:
        return None
    top, a = ranked[0], ranked[0]["accounting"]
    cost = top["plan"]["cost_cents"]
    tied = [r for r in ranked[1:] if r["plan"]["cost_cents"] == cost]
    if tied:
        others = ("every other algorithm" if len(tied) == len(ranked) - 1 and len(tied) > 1
                  else ", ".join(r["method"] for r in tied))
        emptier = [r["method"] for r in tied if fill_key(r) != fill_key(top)]
        why = f"It ties {others} for the lowest delivery cost, {dollars(cost)}"
        if emptier:
            why += f", packs its trucks fuller than {', '.join(emptier)}"
        why += (f", and of the plans with the same loads it uses the fewest solver operations to load the "
                f"trucks ({a['solver_ops_plan']:,} by its own counter)" if len(emptier) < len(tied) else
                f", and loads the trucks with {a['solver_ops_plan']:,} solver operations by its own counter")
        why += (" and no DP table." if not a["cells_plan"] else f" and {a['cells_plan']:,} table cells.")
    elif len(ranked) > 1:
        gap = ranked[1]["plan"]["cost_cents"] - cost
        why = (f"It has the lowest delivery cost, {dollars(cost)}: {dollars(gap)} less than "
               f"{ranked[1]['method']}, the next best.")
    else:
        why = f"It is the only method with a complete plan, at {dollars(cost)}."
    if top["proven_cheapest"]:
        why += " The plan reaches the cost lower bound, so no plan in this model costs less."
    return {"method": top["method"], "name": top["name"], "why": why,
            "expenses": expenses(scenario, top["plan"])}


def travel_planner(scenario, solve=run_method, limits=cfg.LIMITS, clock=time.monotonic, workers=5):
    """Step 3: every method plans the whole shipment on its own; then the plans are compared."""
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        results = list(pool.map(lambda m: plan_method(scenario, m, solve, limits, clock), cfg.METHODS))

    valid = [r for r in results if r["plan"]]
    best = min((r["plan"]["cost_cents"] for r in valid), default=None)
    for r in results:
        if not r["plan"]:
            r["metrics"] = None
            continue
        cost, base = r["plan"]["cost_cents"], r["baseline"]["cost_cents"]
        r["metrics"] = {
            "cost_per_case_cents": round(cost / scenario.cases, 4),
            "efficiency_pct": percent(best, cost, 2),
            "difference_cents": cost - best,
            "saving_vs_baseline_cents": base - cost,
            "reduction_vs_baseline_pct": reduction(cost, base),
            "reduction_if_best_pct": reduction(best, cost),
        }
    rows = [{"method": r["method"], "cost": r["plan"]["cost_cents"],
             "ops": r["accounting"]["end_to_end_ops"], "peak": r["accounting"]["peak_bytes"],
             "solver_ops": r["accounting"]["solver_ops_all"], "cells": r["accounting"]["cells_all"]}
            for r in valid]
    ranked = sorted(valid, key=rank_key)
    for rank, r in enumerate(ranked, 1):
        r["rank"] = rank
    comparisons = {
        "lowest_cost": ties(rows, "cost", min), "fewest_ops": ties(rows, "ops", min),
        "least_space": ties(rows, "peak", min),
        "fewest_solver_ops": ties(rows, "solver_ops", min), "fewest_cells": ties(rows, "cells", min),
        "fallback": [r["method"] for r in valid if r["status"] in ("baseline", "limit")],
        "limit": [r["method"] for r in valid if r["status"] == "limit"],
        "unavailable": [r["method"] for r in results if not r["plan"]],
        "proven_cheapest": [r["method"] for r in results if r["proven_cheapest"]],
    }
    # Every method's first-ranked candidate is the same mix (see is_proven_cheapest).
    bound = next((r["search"] for r in results if r["search"]), None)
    lower = None
    if bound:
        mix = bound["lower_bound_mix"]
        lower = {"cents": bound["lower_bound_cents"], "mix": mix, "words": mix_words(mix),
                 "payload_kg": mix_payload(mix), "spare_kg": mix_payload(mix) - scenario.shipment_kg,
                 "dispatches": sum(mix.values())}
    return {"scenario_id": scenario.id, "best_found_cents": best, "methods": results,
            "best": best_method(scenario, ranked), "ranking": RANKING,
            "comparisons": comparisons, "loader_effect": loader_effect(results), "accounting": ACCOUNTING,
            "lower_bound_cents": bound["lower_bound_cents"] if bound else None,
            "lower_bound_mix": bound["lower_bound_mix"] if bound else None,
            "lower_bound": lower,
            "loads": load_patterns(results), "planner_steps": PLANNER_STEPS,
            "candidate_order": ("modeled cost, then fewer dispatches, then the vehicle counts ascending "
                                "(vans, small, large, semis); vehicles load largest first: semis, large "
                                "boxes, small boxes, then cargo vans"),
            "note": ("A single DP call finds the heaviest load that fits the one truck it is given. Loading "
                     "trucks one after another that way proves a plan is feasible, not that it is the "
                     "cheapest. A plan is proven cheapest when its cost reaches the lower bound: the cost "
                     "of the cheapest truck mix whose combined payload covers the shipment, which no plan "
                     "can beat. A plan above the bound is the cheapest that method found.")}


# --------------------------------------------------------------------------- web service


def public_config():
    vehicles = [{"key": v.key, "name": v.name, "short": v.short, "payload_kg": v.payload_kg,
                 "mpg": float(v.mpg), "driver_per_hour": float(v.driver_per_hour), "mph": float(v.mph),
                 "vehicle_per_mile": float(v.vehicle_per_mile), "fixed_per_dispatch": float(v.fixed_per_dispatch)}
                for v in cfg.VEHICLES]
    return {"seed": cfg.SEED, "sparkling_share": float(cfg.SPARKLING_SHARE), "kg_per_case": cfg.KG_PER_CASE,
            "order_cases": list(cfg.ORDER_CASES), "categories": list(cfg.CATEGORIES),
            "fuel_per_gallon": float(cfg.FUEL_PER_GALLON), "vehicles": vehicles,
            "dispatch_order": list(cfg.DISPATCH_ORDER), "ranking": RANKING,
            "methods": [{"id": m, "name": METHOD_NAMES[m], "ops_unit": OPS_UNITS[m],
                         "space_unit": SPACE_UNITS[m], "cell_unit": CELL_UNITS[m]}
                        for m in cfg.METHODS],
            "edge_scan": {k: v for k, v in cfg.EDGE_SCAN.items() if k != "workers"},
            "limits": cfg.LIMITS, "defaults": {"cases": cfg.DEFAULT_CASES, "miles": cfg.DEFAULT_MILES},
            "objective": OBJECTIVE, "pack_objective": PACK_OBJECTIVE, "accounting": ACCOUNTING,
            "biweek_days": formats.BIWEEK_DAYS, "late_rate": formats.LATE_RATE,
            "formats": [{"key": f.key, "label": f.label, "ml": f.ml, "bottles": f.bottles,
                         "kg_still": f.kg_still} for f in formats.FORMATS.values()],
            "format_share": formats.load_share()}


class PlannerService:
    """Scenarios and stage results for the web server, safe to call from several threads.

    A scenario is rebuilt from its inputs whenever it is not cached, and must reproduce the ID
    the page sent. Step-2 results depend only on the order pool, so every distance reuses them.
    """

    def __init__(self, catalog=None, solve=run_method, limits=cfg.LIMITS, keep=16):
        self.catalog = catalog or WineCatalog()
        self.solve, self.limits, self.keep = solve, limits, keep
        self.lock = threading.Lock()
        self.scenarios = OrderedDict()
        self.results = OrderedDict()

    def setup(self):
        return {"catalog": self.catalog.status(), "config": public_config()}

    def scenario(self, payload):
        if not isinstance(payload, dict):
            raise PlannerError("bad_request", "Send the shipment inputs as a JSON object.")
        try:
            wines = self.catalog.wines()
        except CatalogUnavailable as error:
            raise PlannerError(error.code, f"The planner needs the wine catalog: {error}.", status=503,
                               hint=f"Build it once with: {self.catalog.status()['command']}") from error
        scenario = build_scenario(payload.get("cases"), payload.get("miles"), wines)
        wanted = payload.get("scenario_id")
        if wanted and wanted != scenario.id:
            raise PlannerError("stale_scenario", "These results belong to another shipment. Generate the "
                               "shipment again.", status=409)
        with self.lock:
            self.scenarios[scenario.id] = scenario
            self.scenarios.move_to_end(scenario.id)
            while len(self.scenarios) > self.keep:
                self.scenarios.popitem(last=False)
        return scenario

    def once(self, key, compute):
        """Compute a stage result once per key, even when two requests ask at the same time."""
        with self.lock:
            future = self.results.get(key)
            owner = future is None
            if owner:
                future = self.results[key] = Future()
            self.results.move_to_end(key)
            while len(self.results) > 4 * self.keep:
                self.results.popitem(last=False)
        if owner:
            try:
                future.set_result(compute())
            except BaseException as error:
                with self.lock:
                    self.results.pop(key, None)
                future.set_exception(error)
        return future.result()

    def shipment(self, payload):
        return {"scenario": self.scenario(payload).public()}

    def loading(self, payload):
        scenario = self.scenario(payload)
        result = self.once(("loading", scenario.pool_id),
                           lambda: loading_comparison(scenario, self.solve, self.limits))
        return {"loading": {**result, "scenario_id": scenario.id}}

    def travel(self, payload):
        scenario = self.scenario(payload)
        result = self.once(("travel", scenario.id),
                           lambda: travel_planner(scenario, self.solve, self.limits))
        return {"travel": result}

    def plan(self, payload):
        """The web page's one planning request: the shipment and every method's plan for it."""
        scenario = self.scenario(payload)
        result = self.once(("travel", scenario.id),
                           lambda: travel_planner(scenario, self.solve, self.limits))
        return {"scenario": scenario.public(), "travel": result}


# --------------------------------------------------------------------------- command line


def dollars(cents):
    return f"${cents / 100:,.2f}"


def print_all(scenario, loading, travel):
    print(f"Scenario {scenario.id} (pool {scenario.pool_id}), seed {cfg.SEED}")
    print(f"  {scenario.cases:,} cases: {scenario.still_cases:,} still + {scenario.sparkling_cases:,} sparkling "
          f"in {len(scenario.orders)} orders, {scenario.shipment_kg:,} kg, D = {scenario.miles} miles one way")
    for v in cfg.VEHICLES:
        c = scenario.costs[v.key]
        print(f"  {v.name:<26}{v.payload_kg:>7,} kg  {dollars(c['cents']):>10} per dispatch "
              f"(fixed {dollars(c['fixed_cents'])}, fuel {dollars(c['fuel_cents'])}, labor "
              f"{dollars(c['labor_cents'])}, vehicle {dollars(c['vehicle_cents'])})")

    print("\nStep 2: one truck from the full shipment (maximize loaded value: revenue + late penalty avoided)")
    for truck in loading["trucks"]:
        print(f"\n  {truck['name']}, payload {truck['payload_kg']:,} kg")
        for row in truck["methods"]:
            if row["status"] != "ok":
                print(f"    {row['method']}  error: {row['error']}")
                continue
            print(f"    {row['method']}  {row['orders']:>4} orders {row['cases']:>6,} cases "
                  f"{row['loaded_kg']:>8,} kg {row['utilization']:>7.2f}%  ops {row['ops']:>12,}  "
                  f"{row['aux_bytes']:>12,} bytes")
        print(f"    best load {truck['best_load']['value']:,} kg by {', '.join(truck['best_load']['methods'])}; "
              f"exact methods agree: {truck['exact_check']['ok']}")

    print("\nStep 3: ship everything at the lowest modeled cost each method finds")
    for r in travel["methods"]:
        a = r["accounting"]
        if not r["plan"]:
            print(f"  {r['method']}  {r['status_label']}: {r['error']}")
            continue
        p = r["plan"]
        counts = ", ".join(f"{p['counts'][k]} {cfg.VEHICLE[k].short.lower()}" for k in cfg.DISPATCH_ORDER)
        proven = " (lowest possible cost)" if r["proven_cheapest"] else ""
        print(f"  {r['method']}  {dollars(p['cost_cents']):>11}  {counts:<34} {r['status_label']}{proven}")
        print(f"       baseline {dollars(r['baseline']['cost_cents'])} ({r['baseline']['dispatches']} small), "
              f"tried {r['search']['attempts']} of {r['search']['candidates']} candidates, "
              f"{a['solver_calls']} solver calls, peak {a['peak_bytes']:,} bytes")
        print(f"       ops end to end {a['end_to_end_ops']:,} = baseline {a['baseline_ops']:,} + candidate tests "
              f"{a['candidate_ops']:,} + planner steps {a['overhead_ops']:,}; accepted plan "
              f"{a['solver_ops_plan']:,} ({r['ops_unit']})")
    best = travel["comparisons"]["lowest_cost"]
    if travel["lower_bound"]:
        lower = travel["lower_bound"]
        print(f"\n  Cost lower bound: {dollars(lower['cents'])} ({lower['words']}, {lower['payload_kg']:,} kg), the "
              f"cheapest truck mix whose combined payload covers {scenario.shipment_kg:,} kg.")
    if best["available"]:
        proven = travel["comparisons"]["proven_cheapest"]
        print(f"  Lowest modeled cost: {dollars(best['value'])} by {', '.join(best['methods'])}"
              + (", which reaches the lower bound." if proven else ".") + " " + travel["note"])
    print(f"\n  Loads: {travel['loads']['text']}")
    print(f"  Did the loading method change the cost? {travel['loader_effect']['text']}")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Wine dispatch planner: all three steps for one shipment.")
    parser.add_argument("--cases", default=cfg.DEFAULT_CASES, help="cases to ship, N")
    parser.add_argument("--miles", default=cfg.DEFAULT_MILES, help="one-way distance in miles, D")
    parser.add_argument("--catalog", help="wine catalog SQLite file (default signature/wine.sqlite)")
    parser.add_argument("--json", help="also write every result to this JSON file")
    args = parser.parse_args(argv)
    catalog = WineCatalog(args.catalog) if args.catalog else WineCatalog()
    try:
        scenario = build_scenario(args.cases, args.miles, catalog.wines())
    except CatalogUnavailable as error:
        sys.exit(f"The planner needs the wine catalog: {error}.\nBuild it once with: "
                 f"{catalog.status()['command']}")
    except PlannerError as error:
        sys.exit(f"{error}" + (f"\n{error.hint}" if error.hint else ""))
    loading = loading_comparison(scenario)
    travel = travel_planner(scenario)
    print_all(scenario, loading, travel)
    if args.json:
        Path(args.json).write_text(json.dumps({"scenario": scenario.public(), "loading": loading,
                                               "travel": travel}, indent=1))
        print(f"\nWrote {args.json}")


if __name__ == "__main__":
    main()
