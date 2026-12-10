"""Tests for the wine dispatch planner (signature extension).

    python3 -m unittest discover -s signature/tests -v      from the project folder

The planner tests read FIXTURE catalogs built in a temporary folder (rows named "FIXTURE ..."),
never signature/wine.sqlite. Tests marked "needs ./p3" run the real solver and are skipped when
it has not been built (make). Control-flow cases (retries, no progress, limits) use a stand-in
solver so they can force each situation.
"""
import json
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

SIGNATURE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SIGNATURE))

import wine_dispatch as wd  # noqa: E402
import wine_dispatch_config as cfg  # noqa: E402
from wine_pipeline import SCHEMA  # noqa: E402
from wine_signature import ROOT, SolverError, find_solver, run_method, solver_command  # noqa: E402
from wine_sources import WineCatalog  # noqa: E402

HAS_P3 = find_solver() is not None
needs_p3 = unittest.skipUnless(HAS_P3, "needs ./p3 (run make first)")

# Clearly fake catalog rows for automated tests only.
FIXTURE_WINES = [
    (1, "FIXTURE Cabernet Sauvignon"), (2, "FIXTURE Chardonnay"), (3, "FIXTURE Sparkling Blend"),
    (4, "FIXTURE Pinot Noir"), (5, "FIXTURE Champagne Blend"), (6, "FIXTURE Zinfandel"),
]
STILL_ONLY = [row for row in FIXTURE_WINES if "Sparkling" not in row[1] and "Champagne" not in row[1]]


def fixture_catalog(folder, rows=FIXTURE_WINES, name="fixture_wine_catalog.sqlite"):
    path = Path(folder) / name
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA)
    conn.executemany("INSERT INTO wines (id, variety, price, points) VALUES (?, ?, 20.0, 90)", rows)
    conn.commit()
    conn.close()
    return WineCatalog(path)


def stand_in_ops(method, weights, capacity, subset):
    """A counter shaped like ./p3's: 1a counts n*W cells plus the backtrack steps, 1b one cell per
    item (a stand-in figure) plus the backtrack steps, the others one per item."""
    steps = wd.backtrack_steps(subset, weights, capacity)
    if method == "1a":
        return len(weights) * capacity + steps
    if method == "1b":
        return len(weights) + steps
    return len(weights)


def first_fit(cap_for=None, empty_for=()):
    """Stand-in solver: takes orders in the order given while they fit.

    Respects the values the planner passes (dollars in step 2, kg in step 3).
    cap_for maps a truck payload to a lower fill limit; empty_for lists payloads it loads nothing onto.
    """
    calls = []

    def solve(method, weights, values, capacity, timeout=None, planner=True):
        calls.append((method, len(weights), capacity))
        limit = (cap_for or {}).get(capacity, capacity)
        subset, used, worth = [], 0, 0
        if capacity not in empty_for:
            for i, (w, v) in enumerate(zip(weights, values), 1):
                if used + w <= limit:
                    subset.append(i)
                    used += w
                    worth += v
        return {"value": worth, "subset": subset, "ops": stand_in_ops(method, weights, capacity, subset),
                "space": len(weights) if method == "1c" else None, "buckets": None, "aux_bytes": 12 * len(weights)}
    solve.calls = calls
    return solve


def order(index, kg, category="still", value=None):
    cases = max(1, kg // cfg.KG_PER_CASE[category])
    worth = value if value is not None else kg
    return wd.Order(f"WD-{index:04d}", index, 1, "FIXTURE", category, cases, kg,
                    value=worth, revenue=worth, late=0)


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.catalog = fixture_catalog(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def scenario(self, cases=1400, miles=100):
        return wd.build_scenario(cases, miles, self.catalog.wines())


class InputTests(unittest.TestCase):
    def test_invalid_cases(self):
        for bad in (0, -1, 1.5, "abc", "", "1e3", True, None, [], cfg.LIMITS["max_cases"] + 1):
            with self.subTest(bad=bad), self.assertRaises(wd.PlannerError) as caught:
                wd.parse_cases(bad)
            self.assertEqual(caught.exception.field, "cases")

    def test_valid_cases(self):
        self.assertEqual(wd.parse_cases("1400"), 1400)
        self.assertEqual(wd.parse_cases(1400.0), 1400)
        self.assertEqual(wd.parse_cases(" 7 "), 7)

    def test_invalid_miles(self):
        for bad in (0, -5, "nan", float("nan"), float("inf"), "Infinity", "abc", "", None, False,
                    cfg.LIMITS["max_miles"] + 1, "1.2345"):
            with self.subTest(bad=bad), self.assertRaises(wd.PlannerError) as caught:
                wd.parse_miles(bad)
            self.assertEqual(caught.exception.field, "miles")

    def test_valid_miles_are_canonical(self):
        self.assertEqual(wd.parse_miles("100.0"), "100")
        self.assertEqual(wd.parse_miles(100), "100")
        self.assertEqual(wd.parse_miles(12.5), "12.5")
        self.assertEqual(wd.parse_miles("1e2"), "100")


class CostTests(unittest.TestCase):
    def test_costs_at_100_miles(self):
        costs = {v.key: wd.dispatch_cost(v, "100") for v in cfg.VEHICLES}
        self.assertEqual([costs[k]["cents"] for k in ("van", "small", "large", "semi")], [25361, 36333, 48556, 66985])
        van = costs["van"]   # 30 + 200 x $5 / 16 mpg + 200 x $25/h / 45 mph + 200 x $0.25
        self.assertEqual((van["fixed_cents"], van["fuel_cents"], van["labor_cents"], van["vehicle_cents"]),
                         (3000, 6250, 11111, 5000))
        small = costs["small"]
        self.assertEqual((small["fixed_cents"], small["fuel_cents"], small["labor_cents"], small["vehicle_cents"]),
                         (5000, 10000, 13333, 8000))
        self.assertEqual(small["round_trip_miles"], 200)

    def test_round_half_cent_up(self):
        from fractions import Fraction
        self.assertEqual(wd.round_cents(Fraction(1, 200)), 1)   # $0.005 -> 1 cent
        self.assertEqual(wd.round_cents(Fraction(1, 300)), 0)


class GenerationTests(Fixture):
    def test_1400_cases(self):
        sc = self.scenario(1400)
        self.assertEqual((sc.still_cases, sc.sparkling_cases), (1120, 280))
        self.assertEqual(sum(o.cases for o in sc.orders), 1400)
        self.assertEqual(sum(o.kg for o in sc.orders), sc.shipment_kg)
        self.assertEqual(sum(o.cases for o in sc.orders if o.category == "sparkling"), 280)
        # Mixed formats: packed kg is no longer still*16 + sparkling*21.
        self.assertNotEqual(sc.shipment_kg, 1120 * 16 + 280 * 21)
        self.assertTrue(any(o.format_key != "bottle_case" for o in sc.orders))
        self.assertTrue(sc.late_pool > 0)
        self.assertTrue(all(o.value >= o.revenue for o in sc.orders))

    def test_order_sizes_and_small_final_order(self):
        sc = self.scenario(7)  # 6 still + 1 sparkling: the sparkling order is a 1-case remainder
        self.assertEqual(sc.sparkling_cases, 1)
        sparkling = [o for o in sc.orders if o.category == "sparkling"]
        self.assertEqual([o.cases for o in sparkling], [1])
        big = self.scenario(1400)
        for category in cfg.CATEGORIES:
            sizes = [o.cases for o in big.orders if o.category == category]
            self.assertTrue(all(5 <= s <= 30 for s in sizes[:-1]), category)
            self.assertTrue(1 <= sizes[-1] <= 30)

    def test_deterministic_and_frozen(self):
        a, b = self.scenario(900, 100), self.scenario(900, 100)
        self.assertEqual(a.orders, b.orders)
        self.assertEqual(a.id, b.id)
        farther = self.scenario(900, 250)
        self.assertEqual(farther.orders, a.orders)       # distance never changes the orders
        self.assertEqual(farther.pool_id, a.pool_id)
        self.assertNotEqual(farther.id, a.id)            # but it changes the costs, so the scenario
        self.assertNotEqual(self.scenario(901).pool_id, a.pool_id)
        self.assertEqual([o.id for o in a.orders], [f"WD-{i:04d}" for i in range(1, len(a.orders) + 1)])

    def test_missing_category(self):
        with tempfile.TemporaryDirectory() as folder:
            still = fixture_catalog(folder, STILL_ONLY)
            with self.assertRaises(wd.PlannerError) as caught:
                wd.build_scenario(10, 100, still.wines())   # needs 2 sparkling cases
            self.assertEqual(caught.exception.code, "missing_category")
            self.assertIn("sparkling", str(caught.exception))
            sc = wd.build_scenario(4, 100, still.wines())   # floor(0.8) = 0 sparkling: fine
            self.assertEqual(sc.sparkling_cases, 0)

    def test_missing_and_empty_catalog(self):
        missing = WineCatalog(Path(self.tmp.name) / "nope.sqlite")
        status = missing.status()
        self.assertFalse(status["ready"])
        self.assertEqual(status["code"], "catalog_missing")
        self.assertIn("wine_pipeline.py fetch", status["command"])
        with self.assertRaises(wd.PlannerError) as caught:
            wd.PlannerService(catalog=missing, solve=first_fit()).shipment({"cases": 10, "miles": 5})
        self.assertEqual((caught.exception.code, caught.exception.status), ("catalog_missing", 503))
        empty = fixture_catalog(self.tmp.name, [], name="empty.sqlite")
        self.assertEqual(empty.status()["code"], "catalog_empty")


class LoadValidationTests(unittest.TestCase):
    def test_maps_local_items_back_to_order_ids(self):
        offered = [order(3, 160), order(5, 320), order(8, 480)]   # what is left after removals
        load = wd.solve_load("2a", offered, 700, solve=lambda *a, **k: {
            "value": 640, "subset": [1, 3], "ops": 1, "aux_bytes": 1})
        self.assertEqual(load["order_ids"], ["WD-0003", "WD-0008"])
        self.assertEqual(load["loaded_kg"], 640)

    def test_rejects_bad_solver_results(self):
        offered = [order(1, 160), order(2, 320)]
        bad = [{"value": 160, "subset": [3]}, {"value": 320, "subset": [1, 1]},
               {"value": 480, "subset": [1, 2]}, {"value": 999, "subset": [1]}, {"value": 160, "subset": "1"}]
        for raw in bad:
            with self.subTest(raw=raw), self.assertRaises(SolverError):
                wd.solve_load("1a", offered, 400, solve=lambda *a, raw=raw, **k: {"ops": 1, "aux_bytes": 1, **raw})


@needs_p3
class SolverTests(Fixture):
    def test_illustrative_example(self):
        weights = [600, 500, 500, 300]
        for method in ("2a", "2b"):
            got = run_method(method, weights, weights, 1000)
            self.assertEqual((got["value"], got["subset"]), (900, [1, 4]), method)
        for method in cfg.EXACT_METHODS:
            got = run_method(method, weights, weights, 1000)
            self.assertEqual((got["value"], got["subset"]), (1000, [2, 3]), method)

    def test_graded_greedy_rule_is_unchanged(self):
        weights = [600, 500, 500, 300]
        got = run_method("2a", weights, weights, 1000, planner=False)
        self.assertEqual((got["value"], got["subset"]), (600, [1]))   # stops at the first misfit

    def test_greedy_ties_take_lower_ids(self):
        for method in ("2a", "2b"):
            got = run_method(method, [100] * 7, [100] * 7, 350)
            self.assertEqual(got["subset"], [1, 2, 3], method)
            got = run_method(method, [80, 160, 160, 80], [80, 160, 160, 80], 330)
            self.assertEqual(got["subset"], [2, 3], method)

    def test_exact_truck_capacity(self):
        offered = [order(1, 2016), order(2, 2520, "sparkling")]   # 2016 + 2520 = 4536
        for method in cfg.METHODS:
            load = wd.solve_load(method, offered, 4536)
            self.assertEqual(load["loaded_kg"], 4536, method)

    def test_identical_dp_objectives_and_loads(self):
        loading = wd.loading_comparison(self.scenario(1400))
        for truck in loading["trucks"]:
            exact = [r for r in truck["methods"] if r["method"] in cfg.EXACT_METHODS]
            self.assertTrue(truck["exact_check"]["ok"])
            self.assertEqual(len({r["loaded_kg"] for r in exact}), 1)
            self.assertEqual(len({tuple(r["order_ids"]) for r in exact}), 1)   # same tie rule, same orders
            self.assertTrue(all(r["status"] == "ok" for r in truck["methods"]))
            self.assertTrue(all(r["loaded_kg"] <= truck["payload_kg"] for r in truck["methods"]))

    def test_end_to_end(self):
        service = wd.PlannerService(catalog=self.catalog)
        sc = service.shipment({"cases": 1400, "miles": 100})["scenario"]
        body = {"scenario_id": sc["id"], "cases": sc["cases"], "miles": sc["miles"]}
        loading = service.loading(body)["loading"]
        self.assertEqual(sum(len(t["methods"]) for t in loading["trucks"]), 5 * len(cfg.VEHICLES))
        planned = service.plan({"cases": 1400, "miles": 100})
        self.assertEqual(planned["scenario"]["id"], sc["id"])
        travel = planned["travel"]
        orders = {o["id"] for o in sc["orders"]}
        for r in travel["methods"]:
            self.assertIn(r["status"], ("found", "baseline"), r["error"])
            plan = r["plan"]
            shipped = [i for trip in plan["trips"] for i in trip["order_ids"]]
            self.assertEqual(sorted(shipped), sorted(orders))   # exactly once
            self.assertEqual(plan["cases"], 1400)
            self.assertEqual(plan["cost_cents"], sum(t["cost_cents"] for t in plan["trips"]))
            self.assertLessEqual(plan["cost_cents"], r["baseline"]["cost_cents"])
            self.assertGreaterEqual(r["accounting"]["end_to_end_ops"], r["accounting"]["solver_ops_plan"])
            self.assertEqual(r["plan"]["cells_used"], sum(t["cells_used"] for t in plan["trips"]))
        self.assertTrue(travel["comparisons"]["lowest_cost"]["available"])
        best = travel["best"]
        self.assertEqual(best["method"], min(travel["methods"], key=wd.rank_key)["method"])
        self.assertEqual(best["expenses"]["total_cents"], travel["comparisons"]["lowest_cost"]["value"])

    def test_table_cells(self):
        """1a fills n*W cells; 1b's derived cell count equals the entries 1c stores for the same load."""
        orders = self.scenario(1400).orders
        weights = [o.kg for o in orders]
        for capacity in (1588, 4536):
            loads = {m: wd.solve_load(m, orders, capacity, by="kg") for m in cfg.METHODS}
            subset = [i for i, o in enumerate(orders, 1) if o.id in set(loads["1a"]["order_ids"])]
            steps = wd.backtrack_steps(subset, weights, capacity)
            self.assertEqual(loads["1a"]["ops"], len(orders) * capacity + steps)   # every cell + recovery
            self.assertEqual(loads["1a"]["cells_used"], len(orders) * capacity)
            self.assertEqual(loads["1b"]["cells_used"], loads["1c"]["cells_used"])
            self.assertLess(loads["1b"]["cells_used"], loads["1a"]["cells_used"])
            self.assertEqual(loads["1b"]["cells_reserved"], (len(orders) + 1) * (capacity + 1))
            self.assertEqual((loads["2a"]["cells_used"], loads["2b"]["cells_used"]), (0, 0))


class TravelTests(Fixture):
    def test_candidate_retries(self):
        sc = self.scenario(1400)
        result = wd.plan_method(sc, "2a", solve=first_fit(cap_for={20411: 16000}))
        self.assertEqual(result["status"], "found")
        self.assertGreaterEqual(result["search"]["attempts"], 2)
        self.assertEqual(sum(result["search"]["rejected"].values()), result["search"]["attempts"] - 1)
        self.assertEqual(result["search"]["accepted"], {"van": 0, "small": 0, "large": 0, "semi": 2})
        self.assertEqual(result["plan"]["counts"]["semi"], 2)
        # Above the floor (1 semi + 1 small), so the plan is only the best this method found.
        self.assertFalse(result["proven_cheapest"])
        self.assertGreater(result["plan"]["cost_cents"], result["search"]["lower_bound_cents"])
        self.assertNotIn("No cheaper truck mix", result["status_detail"])

    def test_first_candidate_is_the_lowest_possible_cost(self):
        sc = self.scenario(1400)
        result = wd.plan_method(sc, "2a", solve=first_fit())
        search = result["search"]
        self.assertEqual((result["status"], search["accepted_rank"]), ("found", 1))
        self.assertTrue(result["proven_cheapest"])
        self.assertEqual(search["lower_bound_mix"], {"van": 0, "small": 1, "large": 0, "semi": 1})
        self.assertEqual(result["plan"]["cost_cents"], search["lower_bound_cents"])
        self.assertIn("No cheaper truck mix exists", result["status_detail"])
        # The claim itself, checked without the planner: every cheaper mix lacks the payload.
        cost = {k: sc.cost_cents(k) for k in cfg.VEHICLE_KEYS}
        for jv in range(20):
            for js in range(12):
                for jl in range(8):
                    for jt in range(4):
                        if (jv * cost["van"] + js * cost["small"] + jl * cost["large"] + jt * cost["semi"]
                                < search["lower_bound_cents"]):
                            self.assertLess(1588 * jv + 4536 * js + 7711 * jl + 20411 * jt, sc.shipment_kg)

    def test_cheapest_mix_is_the_planners_floor(self):
        for cases in (5, 90, 400, 1400, 2400, 3000):
            for miles in ("10", "100", "1000"):
                sc = self.scenario(cases, miles)
                result = wd.plan_method(sc, "2a", solve=first_fit())
                floor = wd.cheapest_mix(sc.shipment_kg, {k: sc.cost_cents(k) for k in cfg.VEHICLE_KEYS})
                self.assertEqual((floor[0], wd.mix_of(floor)),
                                 (result["search"]["lower_bound_cents"], result["search"]["lower_bound_mix"]),
                                 (cases, miles))

    def test_vans_are_dispatched_last(self):
        sc = self.scenario(1400)
        run = wd.MethodRun(sc, "2a", first_fit(), cfg.LIMITS, __import__("time").monotonic)
        trips, left = run.fill({"van": 2, "small": 1, "semi": 1})
        self.assertEqual([t["vehicle"] for t in trips], ["semi", "small", "van", "van"][:len(trips)])
        self.assertEqual(sum(t["kg"] for t in trips) + sum(o.kg for o in left), sc.shipment_kg)
        self.assertEqual(wd.mix_words({"van": 2, "small": 1, "semi": 1}), "1 semi + 1 small box + 2 cargo vans")

    def test_baseline_ranked_first_is_the_lowest_possible_cost(self):
        result = wd.plan_method(self.scenario(100), "1a", solve=first_fit())
        self.assertEqual((result["status"], result["search"]["accepted_rank"]), ("baseline", 1))
        self.assertTrue(result["proven_cheapest"])
        self.assertIn("lowest possible cost", result["status_detail"])

    def test_no_progress_is_rejected(self):
        sc = self.scenario(1400)
        result = wd.plan_method(sc, "2a", solve=first_fit(empty_for={20411}))
        self.assertIn("no progress", result["search"]["rejected"])
        self.assertIn(result["status"], ("found", "baseline"))
        self.assertEqual(result["plan"]["counts"]["semi"], 0)

    def test_no_baseline_is_an_error(self):
        result = wd.plan_method(self.scenario(100), "1a", solve=first_fit(empty_for={4536}))
        self.assertEqual(result["status"], "error")
        self.assertIn("loaded nothing", result["error"])
        self.assertIsNone(result["plan"])

    def test_limit_falls_back_to_baseline(self):
        limits = {**cfg.LIMITS, "max_attempts": 0}
        result = wd.plan_method(self.scenario(1400), "2b", solve=first_fit(), limits=limits)
        self.assertEqual(result["status"], "limit")
        self.assertIn("candidate attempts", result["limit"])
        self.assertEqual(result["plan"]["counts"]["small"], result["baseline"]["dispatches"])
        self.assertEqual(result["plan"]["cost_cents"], result["baseline"]["cost_cents"])
        self.assertFalse(result["proven_cheapest"])

    def test_limit_before_baseline(self):
        limits = {**cfg.LIMITS, "max_solver_calls": 2}
        result = wd.plan_method(self.scenario(1400), "2b", solve=first_fit(), limits=limits)
        self.assertEqual(result["status"], "error")
        self.assertIn("before the small-box baseline", result["error"])

    def test_unused_dispatch_and_exact_once(self):
        sc = self.scenario(1400)
        run = wd.MethodRun(sc, "2a", first_fit(), cfg.LIMITS, __import__("time").monotonic)
        trips, reason = run.ship({"small": 0, "large": 0, "semi": 3})
        self.assertEqual(reason, "unused dispatch")
        trips, reason = run.ship({"small": 1, "large": 0, "semi": 1})
        self.assertIsNone(reason)
        wd.verify_plan(sc, trips)
        doubled = [dict(trips[0]), dict(trips[1], order_ids=trips[1]["order_ids"] + trips[0]["order_ids"][:1])]
        with self.assertRaises(wd.PlannerError):
            wd.verify_plan(sc, doubled)

    def test_comparisons_and_metrics(self):
        travel = wd.travel_planner(self.scenario(1400), solve=first_fit())
        best = travel["best_found_cents"]
        for r in travel["methods"]:
            m = r["metrics"]
            self.assertEqual(m["difference_cents"], r["plan"]["cost_cents"] - best)
            self.assertAlmostEqual(m["efficiency_pct"], round(100 * best / r["plan"]["cost_cents"], 2))
        self.assertEqual(sorted(travel["comparisons"]["lowest_cost"]["methods"]), list(cfg.METHODS))
        self.assertEqual(sorted(travel["comparisons"]["proven_cheapest"]), list(cfg.METHODS))
        self.assertEqual(travel["lower_bound_cents"], best)
        self.assertIsNone(wd.reduction(5, 0))

    def test_best_method_and_its_expenses(self):
        sc = self.scenario(1400)
        travel = wd.travel_planner(sc, solve=first_fit())
        ranks = sorted(r["rank"] for r in travel["methods"])
        self.assertEqual(ranks, [1, 2, 3, 4, 5])
        best = travel["best"]
        top = next(r for r in travel["methods"] if r["rank"] == 1)
        self.assertEqual(best["method"], top["method"])
        self.assertIn("every other algorithm", best["why"])   # the stand-in ties every method on cost
        e = best["expenses"]
        self.assertEqual(e["total_cents"], top["plan"]["cost_cents"])
        self.assertEqual(sum(row["subtotal_cents"] for row in e["rows"]), e["total_cents"])
        for row in e["rows"]:
            parts = sum(row[f"{p}_cents"] for p in ("fixed", "fuel", "labor", "vehicle"))
            self.assertLessEqual(abs(parts - row["subtotal_cents"]), 2 * row["count"])   # parts round separately
        self.assertEqual(sum(row["count"] for row in e["rows"]), top["plan"]["dispatches"])


class ServiceTests(Fixture):
    def test_cache_and_stale_scenarios(self):
        solve = first_fit()
        service = wd.PlannerService(catalog=self.catalog, solve=solve)
        sc = service.shipment({"cases": 300, "miles": 50})["scenario"]
        body = {"scenario_id": sc["id"], "cases": 300, "miles": 50}
        service.loading(body)
        calls = len(solve.calls)
        self.assertEqual(calls, 5 * len(cfg.VEHICLES))
        service.loading(body)                                   # cached
        self.assertEqual(len(solve.calls), calls)
        far = service.shipment({"cases": 300, "miles": 80})["scenario"]
        service.loading({"scenario_id": far["id"], "cases": 300, "miles": 80})   # same pool: reused
        self.assertEqual(len(solve.calls), calls)
        with self.assertRaises(wd.PlannerError) as caught:
            service.travel({"scenario_id": sc["id"], "cases": 300, "miles": 80})
        self.assertEqual((caught.exception.code, caught.exception.status), ("stale_scenario", 409))


def split_solver(short_kg):
    """Stand-in: exact methods fill in order while orders fit; greedy ones stop short_kg below the payload."""
    exact = first_fit()
    greedy = first_fit(cap_for={v.payload_kg: v.payload_kg - short_kg for v in cfg.VEHICLES})

    def solve(method, *args, **kwargs):
        return (greedy if method.startswith("2") else exact)(method, *args, **kwargs)
    return solve


class EdgeTests(Fixture):
    SETTINGS = {**cfg.EDGE_SCAN, "cases": (1, 150), "workers": 2}

    def test_mix_change(self):
        import wine_edges as we
        self.assertEqual(we.mix_change({"semi": 2}, {"semi": 2, "van": 1}), ("added", "van", None))
        self.assertEqual(we.mix_change({"semi": 1, "small": 1}, {"semi": 1, "large": 1}), ("swapped", "large", "small"))
        self.assertEqual(we.mix_change({"semi": 2}, {"semi": 1, "large": 2}), ("changed", None, None))

    def test_scan_finds_the_spills(self):
        import wine_edges as we
        short = 300
        record = we.scan("100", self.catalog.wines(), solve=split_solver(short), settings=self.SETTINGS, progress=None)
        _, _, rows = we.screen("100", self.catalog.wines(), self.SETTINGS)
        # Every floor here is one vehicle, which the exact stand-in always fills; greedy stops short_kg early.
        self.assertTrue(all(sum(r["mix"].values()) == 1 for r in rows))
        want = sorted(r["cases"] for r in rows if r["spare_kg"] < short)
        self.assertTrue(want, "the fixture should have some tight shipments")
        self.assertEqual(sorted(e["cases"] for e in record["edges"]), want)
        self.assertEqual((record["dp_edges"], record["greedy_edges"]), (len(want), 0))
        for e in record["edges"]:
            self.assertEqual(e["winner"], "exact")
            self.assertEqual(e["traces"]["exact"]["left_orders"], 0)
            self.assertGreater(e["traces"]["greedy"]["left_kg"], 0)
            self.assertEqual(len(e["methods"]), 5)
            self.assertGreater(e["difference_cents"], 0)
            self.assertEqual(e["difference_cents"], e["greedy_cost_cents"] - e["exact_cost_cents"])
            self.assertIn(e["extra"]["kind"] if e["extra"] else "changed", ("added", "swapped", "changed"))
        self.assertEqual(record["greedy_extra_cents"], sum(e["difference_cents"] for e in record["edges"]))
        # The default scan loads every size; none is skipped by a spare-payload shortcut.
        self.assertIsNone(self.SETTINGS["spare_kg"])
        self.assertEqual((record["checked"], record["scanned"], record["spare_kg"]), (len(rows), len(rows), None))

    def test_cache(self):
        from wine_edges import EdgeCache
        path = Path(self.tmp.name) / "edges.json"
        cache = EdgeCache(catalog=self.catalog, path=path, solve=split_solver(300), settings=self.SETTINGS)
        first = cache.get("100")
        self.assertFalse(first["cached"])
        again = cache.get("100.0")   # the same distance, written differently
        self.assertTrue(again["cached"])
        self.assertEqual(again["edges"], json.loads(json.dumps(first["edges"])))
        other = EdgeCache(catalog=self.catalog, path=path, solve=split_solver(300),
                          settings={**self.SETTINGS, "spare_kg": 500})
        self.assertFalse(other.get("100")["cached"])   # other settings, other fingerprint: scanned again
        with self.assertRaises(wd.PlannerError):
            cache.get("-3")


class RankingTests(unittest.TestCase):
    """Equal-cost plans: the fuller loads rank first, then the fewest operations loading the plan's trucks."""

    @staticmethod
    def result(method, cost, kgs, ops, cells=0):
        return {"method": method, "plan": {"cost_cents": cost, "trips": [{"kg": k} for k in kgs]},
                "accounting": {"solver_ops_plan": ops, "cells_plan": cells}}

    def test_fuller_loads_beat_fewer_operations(self):
        dp = self.result("1b", 103318, [20411, 3685], 956692, 956585)
        greedy = self.result("2a", 103318, [20391, 3705], 844)
        cheaper = self.result("2b", 100000, [20000, 3000], 900)
        order = [r["method"] for r in sorted([greedy, dp, cheaper], key=wd.rank_key)]
        self.assertEqual(order, ["2b", "1b", "2a"])   # cost first, then the fuller first truck

    def test_same_loads_go_to_fewer_operations_then_cells(self):
        a = self.result("1a", 500, [10, 5], 300, 90)
        b = self.result("1b", 500, [10, 5], 200, 60)
        c = self.result("1c", 500, [10, 5], 200, 50)
        self.assertEqual([r["method"] for r in sorted([a, b, c], key=wd.rank_key)], ["1c", "1b", "1a"])


class PresetTests(unittest.TestCase):
    """The input step's edge-case buttons, picked from saved scans."""

    VAN = {"kind": "added", "vehicle": "van", "short": "Cargo van"}
    SWAP = {"kind": "swapped", "vehicle": "large", "short": "Large box",
            "replaced": {"vehicle": "small", "short": "Small box"}}

    @staticmethod
    def edge(cases, extra, cents, words="2 small boxes"):
        return {"cases": cases, "winner": "exact", "floor": {"words": words}, "extra": extra,
                "difference_cents": cents}

    def scan(self, *edges, **overrides):
        return {"edges": list(edges), "range": [1, 3000], "spare_kg": None, "failures": [], "both_failed": 0,
                "checked": 3000, "scanned": 3000, **overrides}

    def test_fill_and_distance_presets(self):
        import wine_edges as we
        scans = {
            "10": self.scan(self.edge(529, None, 1476), self.edge(530, None, 1476),
                            self.edge(1446, self.SWAP, 4373, "1 semi + 1 small box")),
            "100": self.scan(self.edge(1446, self.SWAP, 12223, "1 semi + 1 small box"),
                             self.edge(2358, self.VAN, 25361, "2 semis")),
        }
        p = we.presets(scans, miles=100)
        # At 100 mi: the added truck first, then the swap.
        self.assertEqual([(x["cases"], x["miles"]) for x in p["fill"]], [(2358, "100"), (1446, "100")])
        self.assertEqual(p["fill"][0]["text"], "greedy adds a cargo van, +$253.61")
        self.assertEqual(p["fill"][1]["text"], "greedy swaps a small box for a large box, +$122.23")
        # 1,446 behaves the same at both distances, so it is no distance example; 530 repeats 529.
        self.assertEqual([g["cases"] for g in p["distance"]], [2358, 529])
        self.assertEqual(p["distance"][1]["options"], [{"miles": "10", "text": "greedy uses another truck mix, +$14.76"},
                                                       {"miles": "100", "text": "same cost"}])

    def test_incomplete_scans_claim_no_same_cost(self):
        import wine_edges as we
        scans = {"10": self.scan(self.edge(529, None, 1476)), "100": self.scan(spare_kg=500)}
        self.assertEqual(we.presets(scans, miles=10)["distance"], [])
        self.assertEqual(we.presets({}), {"fill": [], "distance": []})


class HttpTests(Fixture):
    def setUp(self):
        super().setUp()
        import wine_web
        from wine_edges import EdgeCache
        solve = first_fit()
        planner = wd.PlannerService(catalog=self.catalog, solve=solve)
        edges = EdgeCache(catalog=self.catalog, path=Path(self.tmp.name) / "edges.json", solve=solve,
                          settings={**cfg.EDGE_SCAN, "cases": (1, 40), "workers": 2})
        handler = wine_web.make_handler(wine_web.render, {}, planner, edges)
        self.server = wine_web.Server(("127.0.0.1", 0), handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        super().tearDown()

    def call(self, path, body=None, raw=None):
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        request = urllib.request.Request(self.base + path, data=data,
                                         headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as error:
            with error:
                return error.code, json.loads(error.read())

    def test_page(self):
        with urllib.request.urlopen(self.base + "/", timeout=30) as response:
            page = response.read().decode()
        self.assertEqual(response.status, 200)
        for needle in ("Wine truck planner", "/api/planner/plan", 'id="presets"', "Delivery results"):
            self.assertIn(needle, page)
        for gone in ("/api/planner/edges", 'id="step-edges"'):
            self.assertNotIn(gone, page)

    def test_api(self):
        status, setup = self.call("/api/planner/setup")
        self.assertEqual(status, 200)
        self.assertTrue(setup["catalog"]["ready"])
        self.assertEqual(setup["config"]["defaults"], {"cases": 1400, "miles": 100})
        self.assertEqual([v["key"] for v in setup["config"]["vehicles"]], list(cfg.VEHICLE_KEYS))
        self.assertEqual(setup["presets"], {"fill": [], "distance": []})   # nothing scanned yet
        status, body = self.call("/api/planner/plan", {"cases": "0", "miles": "100"})
        self.assertEqual((status, body["error"]["code"], body["error"]["field"]), (400, "invalid_cases", "cases"))
        status, body = self.call("/api/planner/plan", raw=b"{not json")
        self.assertEqual((status, body["error"]["code"]), (400, "bad_json"))
        for gone in ("/api/planner/nothing", "/api/planner/shipment", "/api/planner/loading", "/api/planner/edges"):
            status, body = self.call(gone, {})
            self.assertEqual(status, 404, gone)
        status, body = self.call("/api/planner/plan", {"cases": 1400, "miles": 100})
        self.assertEqual(status, 200)
        sc, travel = body["scenario"], body["travel"]
        self.assertEqual((sc["still_cases"], sc["sparkling_cases"]), (1120, 280))
        self.assertEqual(sc["shipment_kg"], sum(o["kg"] for o in sc["orders"]))
        self.assertEqual([c["cents"] for c in sc["costs"]], [25361, 36333, 48556, 66985])
        self.assertEqual(len(travel["methods"]), 5)
        self.assertEqual(travel["best"]["expenses"]["total_cents"], travel["comparisons"]["lowest_cost"]["value"])


@needs_p3
class GradedOutputTests(unittest.TestCase):
    """The graded ./p3 N output keeps the assignment's sample values and subsets."""

    def run_case(self, number):
        out = subprocess.run(solver_command(find_solver(), str(number)), cwd=ROOT, capture_output=True, text=True,
                             timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr)
        return out.stdout

    def test_samples(self):
        expected = {
            1: ["(1a) Traditional Dynamic Programming Optimal value: 309",
                "(1c) Space-efficient Dynamic Programming Optimal subset: {1, 2, 3, 4, 6}",
                "(2a) Greedy Approach Optimal value: 266",
                "(2b) Heap-based Greedy Approach Optimal subset: {1, 2, 3, 4}"],
            7: ["(1b) Memory-function Dynamic Programming Optimal value: 1458",
                "(1a) Traditional Dynamic Programming Optimal subset: {1, 3, 5, 7, 8, 9, 14, 15}",
                "(2b) Heap-based Greedy Approach Optimal value: 1302",
                "(2a) Greedy Approach Optimal subset: {1, 3, 7, 8, 9, 14, 15}"],
        }
        for number, lines in expected.items():
            text = self.run_case(number)
            self.assertIn(f"p{number:02d}_c.txt, p{number:02d}_w.txt, and p{number:02d}_v.txt", text)
            for line in lines:
                self.assertIn(line, text)
            self.assertNotIn("Auxiliary bytes", text)   # the planner's extra lines stay out of graded output


if __name__ == "__main__":
    unittest.main()
