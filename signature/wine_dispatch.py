#!/usr/bin/env python3
"""Wine dispatch planner (signature extension): one biweekly shipment, three steps.

  1. Shipment definition  N case-equivalents and a one-way distance D become whole orders
                          with mixed product formats (MoCo warehouse sizes) and due days
                          inside a two-week window. Late orders cost 3% of wholesale.
  2. Loading comparison   each method loads each truck once by dollars: maximize
                          sum(value_j x_j) within the payload, where value is wholesale
                          revenue plus the late penalty avoided. That is the knapsack that
                          chooses which orders go when the truck cannot take them all.
  3. Efficient travel     every order must ship. Each method packs trucks by kilograms so
                          the cheapest truck mix still fits, and tries dispatch-count
                          candidates from the cheapest up.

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
    "note": "Step 3 packs by kilograms so the cheapest truck mix that can hold the shipment still fits.",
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
                   "(Js, Jl, Jt) examined, one per candidate sort comparison, one per order examined "
                   "when a trip's orders leave the pool and one per remaining-capacity check."),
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


def dispatch_cost(vehicle, miles):
    """The modeled cost of one round trip, with its parts.

    round_trip = 2D; fuel = round_trip * $5 / MPG; labor = round_trip * hourly / mph;
    vehicle = round_trip * $/mile; cost = fixed + fuel + labor + vehicle. The parts stay exact
    and only the total is rounded to the cent, once; every plan total sums these cents.
    """
    round_trip = 2 * Fraction(Decimal(miles))
    fuel = round_trip * cfg.FUEL_PER_GALLON / vehicle.mpg
    labor = round_trip * vehicle.driver_per_hour / vehicle.mph
    expense = round_trip * vehicle.vehicle_per_mile
    total = vehicle.fixed_per_dispatch + fuel + labor + expense
    return {
        "vehicle": vehicle.key, "name": vehicle.name, "short": vehicle.short,
        "payload_kg": vehicle.payload_kg, "round_trip_miles": float(round_trip),
        "fixed_cents": round_cents(vehicle.fixed_per_dispatch), "fuel_cents": round_cents(fuel),
        "labor_cents": round_cents(labor), "vehicle_cents": round_cents(expense),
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
    return {
        "method": method, "order_ids": [o.id for o in chosen], "orders": len(chosen),
        "cases": sum(o.cases for o in chosen), "loaded_kg": kg, "loaded_value": value,
        "ops": raw["ops"], "native_space": native, "space_unit": SPACE_UNITS[method],
        "buckets": raw.get("buckets"), "aux_bytes": raw["aux_bytes"], "by": by,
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
    """Step 2: all five methods load each truck once from the full, original shipment (15 runs)."""
    trucks = []
    for vehicle in cfg.VEHICLES:
        rows = []
        for method in cfg.METHODS:
            row = {"method": method, "name": METHOD_NAMES[method], "ops_unit": OPS_UNITS[method]}
            try:
                load = solve_load(method, scenario.orders, vehicle.payload_kg, solve, limits,
                                  by="dollars")
                row.update(load, status="ok",
                           utilization=round(100 * load["loaded_kg"] / vehicle.payload_kg, 2))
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
        self.calls = self.solver_ops = self.overhead = 0
        self.peak = self.peak_solver = 0
        self.candidates = 0
        self.attempts = 0
        self.rejected = Counter()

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
        bytes_ = cfg.PLANNER_BYTES
        planner = (bytes_["per_order"] * len(self.scenario.orders) + bytes_["per_pool_order"] * len(pool)
                   + bytes_["per_candidate"] * self.candidates + bytes_["per_trip"] * trips_so_far)
        self.peak = max(self.peak, load["aux_bytes"] + planner)
        self.peak_solver = max(self.peak_solver, load["aux_bytes"])
        return load

    def trip(self, vehicle, load):
        return {"vehicle": vehicle.key, "order_ids": load["order_ids"], "orders": load["orders"],
                "cases": load["cases"], "kg": load["loaded_kg"], "payload_kg": vehicle.payload_kg,
                "utilization": round(100 * load["loaded_kg"] / vehicle.payload_kg, 2),
                "cost_cents": self.scenario.cost_cents(vehicle.key), "ops": load["ops"],
                "aux_bytes": load["aux_bytes"]}

    def remove(self, pool, load):
        self.overhead += len(pool)  # one step per order examined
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
            trips.append(self.trip(small, load))
            pool = self.remove(pool, load)
        return trips

    def ship(self, counts):
        """Load one candidate: semis, then large boxes, then small boxes, from the full shipment.

        Returns (trips, None) for a complete allocation, or (trips, reason) for a rejection.
        """
        trucks = [cfg.VEHICLE[key] for key in cfg.DISPATCH_ORDER for _ in range(counts[key])]
        pool, trips = list(self.scenario.orders), []
        remaining_kg = self.scenario.shipment_kg
        capacity_left = sum(truck.payload_kg for truck in trucks)
        for truck in trucks:
            if not pool:
                return trips, "unused dispatch"
            self.overhead += 1  # can the dispatches left still hold what is left?
            if remaining_kg > capacity_left:
                return trips, "remaining orders exceed the remaining payload"
            load = self.load(pool, truck, len(trips))
            if not load["order_ids"]:
                return trips, "no progress"
            trips.append(self.trip(truck, load))
            pool = self.remove(pool, load)
            remaining_kg -= load["loaded_kg"]
            capacity_left -= truck.payload_kg
        if pool:
            return trips, "orders left after the last dispatch"
        return trips, None

    def enumerate(self, budget):
        """Every (Js, Jl, Jt) with Ji <= floor(B / cost_i) passing both filters, sorted."""
        cost = {key: self.scenario.cost_cents(key) for key in ("small", "large", "semi")}
        payload = {key: cfg.VEHICLE[key].payload_kg for key in cost}
        bound = {key: budget // cost[key] for key in cost}
        found = []
        examined = 0
        for jt in range(bound["semi"] + 1):
            for jl in range(bound["large"] + 1):
                for js in range(bound["small"] + 1):
                    examined += 1
                    if examined > self.limits["max_enumerated"]:
                        self.overhead += examined
                        raise LimitReached(f"more than {self.limits['max_enumerated']:,} combinations")
                    total = js * cost["small"] + jl * cost["large"] + jt * cost["semi"]
                    if total > budget:
                        break  # a larger Js only costs more
                    if js * payload["small"] + jl * payload["large"] + jt * payload["semi"] >= \
                            self.scenario.shipment_kg:
                        found.append((total, js + jl + jt, js, jl, jt))
        self.overhead += examined

        def compare(a, b):
            self.overhead += 1
            return (a > b) - (a < b)
        found.sort(key=cmp_to_key(compare))
        self.candidates = len(found)
        return examined, found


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
            "solver_ops": sum(trip["ops"] for trip in trips), "trips": trips}


STATUS_LABELS = {
    "found": "Best strategy found",
    "baseline": "Best strategy found: the small-box baseline",
    "limit": "Stopped by a resource limit: showing the small-box baseline",
    "error": "No plan: the method failed",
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
    if status == "limit":
        text = (f"The search stopped at {result['limit']}, so the plan shown is the method's verified "
                f"small-box baseline, not a searched mix.")
        return f"{text} {cheapest}" if result["proven_cheapest"] else text
    rank, tried = search["accepted_rank"], search["attempts"]
    if status == "baseline" and rank == 1:
        return f"The small-box baseline is the first-ranked candidate, so it is the lowest possible cost. {cheapest}"
    if status == "baseline":
        text = (f"All {tried} candidates ranked ahead of the small-box baseline were rejected, so the plan "
                f"is the baseline (candidate #{rank}).")
    elif rank == 1:
        return f"The first of {search['candidates']} ranked candidates loaded every order. {cheapest}"
    else:
        text = (f"Candidate #{rank} of {search['candidates']} loaded every order after {tried - 1} "
                f"higher-ranked candidate{'s were' if tried > 2 else ' was'} rejected.")
    if result["proven_cheapest"]:
        return f"{text} It costs the same as the first-ranked candidate. {cheapest}"
    return text


def plan_method(scenario, method, solve=run_method, limits=cfg.LIMITS, clock=time.monotonic):
    """Step 3 for one method, from the full original shipment."""
    run = MethodRun(scenario, method, solve, limits, clock)
    result = {"method": method, "name": METHOD_NAMES[method], "ops_unit": OPS_UNITS[method],
              "status": "error", "error": None, "limit": None, "plan": None, "baseline": None,
              "search": None}
    baseline = None
    try:
        baseline_trips = run.baseline()
        verify_plan(scenario, baseline_trips)
        baseline = plan_record(scenario, baseline_trips)
        result["baseline"] = {"counts": baseline["counts"], "dispatches": baseline["dispatches"],
                              "cost_cents": baseline["cost_cents"]}
        baseline_key = (baseline["counts"]["small"], 0, 0)

        examined, candidates = run.enumerate(baseline["cost_cents"])
        # The baseline's own counts always pass both filters, so the list is never empty.
        lower, _, ls, ll, lt = candidates[0]
        search = {"examined": examined, "candidates": len(candidates), "attempts": 0,
                  "rejected": {}, "accepted_rank": None, "accepted": None,
                  "lower_bound_cents": lower, "lower_bound_mix": {"small": ls, "large": ll, "semi": lt}}
        result["search"] = search
        for rank, (total, _, js, jl, jt) in enumerate(candidates, 1):
            if (js, jl, jt) == baseline_key:
                # Loading the baseline's own counts repeats the baseline exactly; reuse it.
                plan, status = baseline, "baseline"
            else:
                if run.attempts >= limits["max_attempts"]:
                    raise LimitReached(f"{run.attempts:,} candidate attempts (limit {limits['max_attempts']:,})")
                run.attempts += 1
                trips, reason = run.ship({"small": js, "large": jl, "semi": jt})
                if reason:
                    run.rejected[reason] += 1
                    continue
                verify_plan(scenario, trips)
                plan, status = plan_record(scenario, trips), "found"
                if plan["cost_cents"] != total:
                    raise PlannerError("verification_failed", "The accepted plan's cost differs from its "
                                       "candidate's cost.", status=500)
            search.update(accepted_rank=rank, accepted={"small": js, "large": jl, "semi": jt})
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
    result["accounting"] = {
        "solver_calls": run.calls, "solver_ops_all": run.solver_ops,
        "solver_ops_plan": result["plan"]["solver_ops"] if result["plan"] else None,
        "overhead_ops": run.overhead, "end_to_end_ops": run.solver_ops + run.overhead,
        "peak_bytes": run.peak, "peak_solver_bytes": run.peak_solver,
        "elapsed_ms": round(1000 * (clock() - run.started)),
    }
    return result


def reduction(lower, higher):
    """100 * (1 - lower / higher), or None when there is nothing to compare against."""
    if higher is None or lower is None or higher <= 0:
        return None
    return round(100 * (1 - lower / higher), 2)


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
                f"No. Exact and greedy loading both ship this shipment for {dollars(exact['cost_cents'])}. "
                f"The truck mix sets the cost here, not the loading method."))
        elif difference > 0:
            effect.update(outcome="exact_cheaper", text=(
                f"Yes. Exact loading ships it for {dollars(exact['cost_cents'])}; greedy loading could not fit "
                f"that truck mix and pays {dollars(greedy['cost_cents'])}, {dollars(difference)} more."))
        else:
            effect.update(outcome="greedy_cheaper", text=(
                f"Yes, and against the exact methods. Greedy loading ships it for {dollars(greedy['cost_cents'])}; "
                f"filling each truck as full as possible left a remainder that needed a dearer mix, "
                f"{dollars(exact['cost_cents'])}, {dollars(-difference)} more."))
    return effect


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
            "efficiency_pct": round(100 * best / cost, 2) if cost else None,
            "difference_cents": cost - best,
            "saving_vs_baseline_cents": base - cost,
            "reduction_vs_baseline_pct": reduction(cost, base),
            "reduction_if_best_pct": reduction(best, cost),
        }
    rows = [{"method": r["method"], "cost": r["plan"]["cost_cents"],
             "ops": r["accounting"]["end_to_end_ops"], "peak": r["accounting"]["peak_bytes"]}
            for r in valid]
    comparisons = {
        "lowest_cost": ties(rows, "cost", min), "fewest_ops": ties(rows, "ops", min),
        "least_space": ties(rows, "peak", min),
        "fallback": [r["method"] for r in valid if r["status"] in ("baseline", "limit")],
        "limit": [r["method"] for r in valid if r["status"] == "limit"],
        "unavailable": [r["method"] for r in results if not r["plan"]],
        "proven_cheapest": [r["method"] for r in results if r["proven_cheapest"]],
    }
    # Every method's first-ranked candidate is the same mix (see is_proven_cheapest).
    bound = next((r["search"] for r in results if r["search"]), None)
    return {"scenario_id": scenario.id, "best_found_cents": best, "methods": results,
            "comparisons": comparisons, "loader_effect": loader_effect(results), "accounting": ACCOUNTING,
            "lower_bound_cents": bound["lower_bound_cents"] if bound else None,
            "lower_bound_mix": bound["lower_bound_mix"] if bound else None,
            "candidate_order": ("modeled cost, then fewer dispatches, then (Js, Jl, Jt) "
                                "ascending; trucks load semis first, then large boxes, then small boxes"),
            "note": ("Each plan is the first complete allocation its method's sequential loading "
                     "found, which proves the plan is feasible. The first-ranked candidate is the "
                     "cheapest truck mix with enough combined payload, so a plan that costs the same "
                     "is the lowest possible cost. A plan that costs more is the best that method "
                     "found, not a proven optimum.")}


# --------------------------------------------------------------------------- web service


def public_config():
    vehicles = [{"key": v.key, "name": v.name, "short": v.short, "payload_kg": v.payload_kg,
                 "mpg": float(v.mpg), "driver_per_hour": float(v.driver_per_hour), "mph": float(v.mph),
                 "vehicle_per_mile": float(v.vehicle_per_mile), "fixed_per_dispatch": float(v.fixed_per_dispatch)}
                for v in cfg.VEHICLES]
    return {"seed": cfg.SEED, "sparkling_share": float(cfg.SPARKLING_SHARE), "kg_per_case": cfg.KG_PER_CASE,
            "order_cases": list(cfg.ORDER_CASES), "categories": list(cfg.CATEGORIES),
            "fuel_per_gallon": float(cfg.FUEL_PER_GALLON), "vehicles": vehicles,
            "dispatch_order": list(cfg.DISPATCH_ORDER),
            "methods": [{"id": m, "name": METHOD_NAMES[m], "ops_unit": OPS_UNITS[m],
                         "space_unit": SPACE_UNITS[m]} for m in cfg.METHODS],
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

    print("\nStep 2: one truck from the full shipment (maximize loaded kg)")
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
        counts = ", ".join(f"{p['counts'][k]} {cfg.VEHICLE[k].short.lower()}" for k in ("semi", "large", "small"))
        proven = " (lowest possible cost)" if r["proven_cheapest"] else ""
        print(f"  {r['method']}  {dollars(p['cost_cents']):>11}  {counts:<34} {r['status_label']}{proven}")
        print(f"       baseline {dollars(r['baseline']['cost_cents'])} ({r['baseline']['dispatches']} small), "
              f"tried {r['search']['attempts']} of {r['search']['candidates']} candidates, "
              f"{a['solver_calls']} solver calls, ops {a['end_to_end_ops']:,} end to end "
              f"({a['solver_ops_plan']:,} for the plan), peak {a['peak_bytes']:,} bytes")
    best = travel["comparisons"]["lowest_cost"]
    if travel["lower_bound_cents"] is not None:
        mix = travel["lower_bound_mix"]
        mix = " + ".join(f"{mix[k]} {cfg.VEHICLE[k].short.lower()}" for k in ("semi", "large", "small") if mix[k])
        print(f"\n  Cost floor: {dollars(travel['lower_bound_cents'])} ({mix}), the cheapest truck mix whose "
              f"combined payload covers {scenario.shipment_kg:,} kg.")
    if best["available"]:
        proven = travel["comparisons"]["proven_cheapest"]
        print(f"  Lowest modeled cost: {dollars(best['value'])} by {', '.join(best['methods'])}"
              + (", the lowest possible cost." if proven else ".") + " " + travel["note"])
    print(f"\n  Did the loading method change the cost? {travel['loader_effect']['text']}")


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
