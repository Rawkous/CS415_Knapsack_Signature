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
        return {"value": worth, "subset": subset, "ops": len(weights), "space": None, "buckets": None,
                "aux_bytes": 12 * len(weights)}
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
        self.assertEqual([costs[k]["cents"] for k in ("small", "large", "semi")], [36333, 48556, 66985])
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
        self.assertEqual(sum(len(t["methods"]) for t in loading["trucks"]), 15)
        travel = service.travel(body)["travel"]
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
        self.assertTrue(travel["comparisons"]["lowest_cost"]["available"])


class TravelTests(Fixture):
    def test_candidate_retries(self):
        sc = self.scenario(1400)
        result = wd.plan_method(sc, "2a", solve=first_fit(cap_for={20411: 16000}))
        self.assertEqual(result["status"], "found")
        self.assertGreaterEqual(result["search"]["attempts"], 2)
        self.assertEqual(sum(result["search"]["rejected"].values()), result["search"]["attempts"] - 1)
        self.assertEqual(result["search"]["accepted"], {"small": 0, "large": 0, "semi": 2})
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
        self.assertEqual(search["lower_bound_mix"], {"small": 1, "large": 0, "semi": 1})
        self.assertEqual(result["plan"]["cost_cents"], search["lower_bound_cents"])
        self.assertIn("No cheaper truck mix exists", result["status_detail"])
        # The claim itself, checked without the planner: every cheaper mix lacks the payload.
        cost = {k: sc.cost_cents(k) for k in ("small", "large", "semi")}
        for js in range(12):
            for jl in range(8):
                for jt in range(4):
                    if js * cost["small"] + jl * cost["large"] + jt * cost["semi"] < search["lower_bound_cents"]:
                        self.assertLess(4536 * js + 7711 * jl + 20411 * jt, sc.shipment_kg)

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


class ServiceTests(Fixture):
    def test_cache_and_stale_scenarios(self):
        solve = first_fit()
        service = wd.PlannerService(catalog=self.catalog, solve=solve)
        sc = service.shipment({"cases": 300, "miles": 50})["scenario"]
        body = {"scenario_id": sc["id"], "cases": 300, "miles": 50}
        service.loading(body)
        calls = len(solve.calls)
        self.assertEqual(calls, 15)
        service.loading(body)                                   # cached
        self.assertEqual(len(solve.calls), calls)
        far = service.shipment({"cases": 300, "miles": 80})["scenario"]
        service.loading({"scenario_id": far["id"], "cases": 300, "miles": 80})   # same pool: reused
        self.assertEqual(len(solve.calls), calls)
        with self.assertRaises(wd.PlannerError) as caught:
            service.travel({"scenario_id": sc["id"], "cases": 300, "miles": 80})
        self.assertEqual((caught.exception.code, caught.exception.status), ("stale_scenario", 409))


class HttpTests(Fixture):
    def setUp(self):
        super().setUp()
        import wine_web
        handler = wine_web.make_handler(lambda: b"<!doctype html><title>t</title>", {},
                                        wd.PlannerService(catalog=self.catalog, solve=first_fit()))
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

    def test_api(self):
        status, setup = self.call("/api/planner/setup")
        self.assertEqual(status, 200)
        self.assertTrue(setup["catalog"]["ready"])
        self.assertEqual(setup["config"]["defaults"], {"cases": 1400, "miles": 100})
        status, body = self.call("/api/planner/shipment", {"cases": "0", "miles": "100"})
        self.assertEqual((status, body["error"]["code"], body["error"]["field"]), (400, "invalid_cases", "cases"))
        status, body = self.call("/api/planner/shipment", raw=b"{not json")
        self.assertEqual((status, body["error"]["code"]), (400, "bad_json"))
        status, body = self.call("/api/planner/nothing", {})
        self.assertEqual(status, 404)
        status, body = self.call("/api/planner/shipment", {"cases": 1400, "miles": 100})
        self.assertEqual(status, 200)
        sc = body["scenario"]
        self.assertEqual((sc["still_cases"], sc["sparkling_cases"]), (1120, 280))
        self.assertEqual(sc["shipment_kg"], sum(o["kg"] for o in sc["orders"]))
        self.assertTrue(sc["formats"])
        self.assertTrue(sc["late_pool"] > 0)
        self.assertEqual([c["cents"] for c in sc["costs"]], [36333, 48556, 66985])
        request = {"scenario_id": sc["id"], "cases": 1400, "miles": 100}
        status, body = self.call("/api/planner/loading", request)
        self.assertEqual((status, body["loading"]["scenario_id"]), (200, sc["id"]))
        self.assertIn("value_j", body["loading"]["objective"]["text"])
        status, body = self.call("/api/planner/travel", request)
        self.assertEqual(status, 200)
        self.assertEqual(len(body["travel"]["methods"]), 5)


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
