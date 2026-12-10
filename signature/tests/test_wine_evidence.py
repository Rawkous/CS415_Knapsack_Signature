"""Tests for the cost case (signature extension): wine_evidence.py and the planner's loader_effect.

    python3 -m unittest discover -s signature/tests -v      from the project folder

Like the planner tests, these read FIXTURE catalogs and never signature/wine.sqlite or
output/trip_sweep.json. Sweeps run on stand-in solvers written here (an exact subset-sum and a
heaviest-first greedy), so they need no ./p3. Tests marked "needs ./p3" run the real solver.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

SIGNATURE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SIGNATURE))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import wine_dispatch as wd  # noqa: E402
import wine_dispatch_config as cfg  # noqa: E402
import wine_evidence as we  # noqa: E402
from test_wine_dispatch import FIXTURE_WINES, STILL_ONLY, fixture_catalog, needs_p3, order, stand_in_ops  # noqa: E402


def exact_fill(weights, capacity):
    """Largest subset sum within capacity, taking an item only when the sum needs it (as 1a does)."""
    mask = (1 << (capacity + 1)) - 1
    reach = [1]
    for w in weights:
        reach.append((reach[-1] | (reach[-1] << w)) & mask)
    left, subset = reach[-1].bit_length() - 1, []
    for i in range(len(weights), 0, -1):
        if not (reach[i - 1] >> left) & 1:
            subset.append(i)
            left -= weights[i - 1]
    return sorted(subset)


def heaviest_first(weights, capacity):
    """The planner greedy: heaviest order first, lower number on ties, skip one that does not fit."""
    subset, left = [], capacity
    for i in sorted(range(1, len(weights) + 1), key=lambda i: (-weights[i - 1], i)):
        if weights[i - 1] <= left:
            subset.append(i)
            left -= weights[i - 1]
    return sorted(subset)


def stand_in(method, weights, values, capacity, timeout=None, planner=True):
    """Stand-in for ./p3: exact for 1a, 1b, 1c and heaviest-first for 2a, 2b.

    When values equal weights (step 3 packing) this maximises fill. When they differ
    (step 2 dollars) the subset is still chosen by weight-fit heuristics and the reported
    value is the sum of the values the planner passed.
    """
    subset = exact_fill(weights, capacity) if method in cfg.EXACT_METHODS else heaviest_first(weights, capacity)
    return {"value": sum(values[i - 1] for i in subset), "subset": subset,
            "ops": stand_in_ops(method, weights, capacity, subset),
            "space": len(weights) if method == "1c" else None, "buckets": None, "aux_bytes": 12 * len(weights)}


# Two small trucks hold 2 x 4,536 = 9,072 kg and these six orders weigh exactly that. Splitting
# them is possible (1814 + 1814 + 908 and 2268 + 1361 + 907), but heaviest-first puts 2268 + 1814
# on the first truck and nothing else fits its last 454 kg.
TIGHT_KG = (2268, 1814, 1814, 1361, 907, 908)


def tight_scenario(miles="1"):
    """The tight shipment at a short distance, where two small trucks are the cheapest mix."""
    orders = tuple(order(i, kg) for i, kg in enumerate(TIGHT_KG, 1))
    return wd.Scenario(id="sc-tight", pool_id="pool-tight", cases=sum(o.cases for o in orders), miles=miles,
                       orders=orders, still_cases=sum(o.cases for o in orders), sparkling_cases=0,
                       shipment_kg=sum(TIGHT_KG), costs={v.key: wd.dispatch_cost(v, miles) for v in cfg.VEHICLES},
                       catalog={})


def analysed(case_id, capacity, items, greedy_value, optimal_value):
    """The fields of a wine_signature.analyse result that the cost case reads."""
    methods = [{"method": "1b", "name": "Memory-function DP", "value": optimal_value, "ops": 100},
               {"method": "2a", "name": "Sort-based greedy", "value": greedy_value, "ops": 10}]
    return {"id": case_id, "title": "FIXTURE truck", "n": len(items), "capacity": capacity, "unit": "kg",
            "demand": sum(w for w, _ in items), "optimal_value": optimal_value, "methods": methods,
            "winner": "1b", "greedy": "2a",
            "orders": [{"item": i, "weight": w, "value": v} for i, (w, v) in enumerate(items, 1)]}


def sweep_record(rows, exceptions=(), miles=("100",)):
    """A saved sweep, built by hand. rows are [cases, kg, orders, floor, slack, ...]."""
    return {"version": we.SWEEP_VERSION, "generated": "2000-01-01", "model": we.model_id(),
            "catalog": {"fingerprint": "fixture", "wines": 6, "still": 4, "sparkling": 2},
            "miles": list(miles), "rows": rows, "exceptions": list(exceptions),
            "steps": {m: [] for m in miles}, "verify": None, "timing": None,
            "work": {"elapsed_s": 1, "workers": 1, "exact": {"ops": 1000, "solver_calls": 10},
                     "greedy": {"ops": 10, "solver_calls": 10}}}


def off_floor(cases, floor, slack, exact=0, greedy=0, control=0, miles="100"):
    """One exception: each loader's extra cents above the floor."""
    def loader(extra):
        return {"cost_cents": floor + extra, "counts": {"small": 1, "large": 0, "semi": 0}, "status": "found"}
    return {"cases": cases, "miles": miles, "kg": 1000, "floor_cents": floor,
            "floor_mix": {"small": 1, "large": 0, "semi": 0}, "slack_kg": slack,
            "loaders": {"exact": loader(exact), "greedy": loader(greedy), "control": loader(control)}}


class SkipGreedyTests(unittest.TestCase):
    ITEMS = [(5, 10), (4, 6), (3, 3), (2, 1)]   # (weight, value), already in value-per-weight order

    def test_skips_a_misfit_and_keeps_going(self):
        weights, values = zip(*self.ITEMS)
        got = we.skip_greedy(weights, values, 7)
        self.assertEqual((got["value"], got["subset"], got["load"]), (11, [1, 4], 7))   # the graded greedy stops at 10

    def test_ties_take_the_lower_item(self):
        self.assertEqual(we.density_order([2, 2, 1], [4, 4, 2]), [1, 2, 3])
        self.assertEqual(we.skip_greedy([2, 2, 1], [4, 4, 2], 3)["subset"], [1, 3])


class RevenueTests(unittest.TestCase):
    def test_totals_and_both_greedies(self):
        cases = [analysed("p90", 7, SkipGreedyTests.ITEMS, greedy_value=10, optimal_value=13),
                 analysed("p91", 9, [(5, 10), (4, 6)], greedy_value=16, optimal_value=16)]
        revenue = we.revenue_evidence(cases, runs=0)
        first, second = revenue["cases"]
        self.assertEqual((first["lost"], first["skip_value"], first["skip_lost"]), (3, 11, 2))
        self.assertEqual((second["lost"], second["skip_lost"]), (0, 0))
        self.assertIsNone(first["exact_ms"])
        total = revenue["total"]
        self.assertEqual((total["trucks"], total["optimal_value"], total["lost"], total["skip_lost"]), (2, 29, 3, 2))
        self.assertEqual((total["ahead"], total["skip_ahead"]), (1, 1))
        self.assertIsNone(total["slowest_exact_ms"])

    def test_timing_uses_the_graded_rule(self):
        calls = []

        def solve(method, weights, values, capacity, planner=True, timeout=None):
            calls.append((method, planner))
        revenue = we.revenue_evidence([analysed("p90", 7, SkipGreedyTests.ITEMS, 10, 13)], runs=2, solve=solve)
        self.assertEqual(calls, [("1b", False)] * 2 + [("2a", False)] * 2)
        self.assertIsNotNone(revenue["total"]["slowest_exact_ms"])

    def test_a_greedy_above_optimal_is_refused(self):
        with self.assertRaises(ValueError):
            we.revenue_evidence([analysed("p90", 7, SkipGreedyTests.ITEMS, greedy_value=14, optimal_value=13)], runs=0)


class StandInTests(unittest.TestCase):
    def test_exact_fill_and_heaviest_first(self):
        self.assertEqual(sum(TIGHT_KG[i - 1] for i in exact_fill(list(TIGHT_KG), 4536)), 4536)
        self.assertEqual(heaviest_first(list(TIGHT_KG), 4536), [1, 2])
        self.assertEqual(exact_fill([600, 500, 500, 300], 1000), [2, 3])     # as ./p3 does (see test_wine_dispatch)
        self.assertEqual(heaviest_first([600, 500, 500, 300], 1000), [1, 4])


class TightShipmentTests(unittest.TestCase):
    """The effect the sweep measures, in six orders: only an exact fill ships at the cheapest mix."""

    def check(self, solve):
        sc = tight_scenario()
        two_small = 2 * sc.cost_cents("small")
        for method in cfg.EXACT_METHODS:
            r = wd.plan_method(sc, method, solve=solve)
            self.assertEqual((r["plan"]["counts"], r["plan"]["cost_cents"]),
                             ({"van": 0, "small": 2, "large": 0, "semi": 0}, two_small), method)
            self.assertTrue(r["proven_cheapest"], method)
        for method in we.GREEDY_METHODS:
            r = wd.plan_method(sc, method, solve=solve)
            self.assertGreater(r["plan"]["cost_cents"], two_small, method)
            self.assertEqual(r["search"]["lower_bound_cents"], two_small, method)
            self.assertFalse(r["proven_cheapest"], method)
        effect = wd.travel_planner(sc, solve=solve)["loader_effect"]
        self.assertEqual(effect["outcome"], "exact_cheaper")
        self.assertEqual(effect["exact"]["cost_cents"], two_small)
        self.assertGreater(effect["difference_cents"], 0)
        self.assertIn("Yes.", effect["text"])

    def test_with_stand_in_solvers(self):
        self.check(stand_in)

    @needs_p3
    def test_with_the_real_solver(self):
        self.check(wd.run_method)

    def test_no_algorithm_control_also_misses(self):
        sc = tight_scenario()
        r = wd.plan_method(sc, we.CONTROL_RUNS_AS, solve=we.first_fit)
        self.assertGreater(r["plan"]["cost_cents"], 2 * sc.cost_cents("small"))

    def test_with_room_to_spare_every_loader_agrees(self):
        sc = tight_scenario(miles="100")   # at 100 miles one semi is the cheapest mix and holds everything
        effect = wd.travel_planner(sc, solve=stand_in)["loader_effect"]
        self.assertEqual((effect["outcome"], effect["difference_cents"]), ("same", 0))
        self.assertIn("No.", effect["text"])


class LoaderEffectTests(unittest.TestCase):
    @staticmethod
    def results(costs):
        return [{"method": m, "plan": None if c is None else {"cost_cents": c}} for m, c in costs.items()]

    def test_greedy_cheaper_is_reported_as_such(self):
        effect = wd.loader_effect(self.results({"1a": 900, "1b": 900, "1c": 900, "2a": 700, "2b": 700}))
        self.assertEqual((effect["outcome"], effect["difference_cents"]), ("greedy_cheaper", -200))
        self.assertIn("$2.00 more", effect["text"])

    def test_each_side_is_its_cheapest_plan(self):
        effect = wd.loader_effect(self.results({"1a": 900, "1b": 800, "1c": None, "2a": 800, "2b": 950}))
        self.assertEqual((effect["outcome"], effect["exact"]["methods"], effect["exact"]["agree"]), ("same", ["1b"], False))

    def test_a_missing_side_is_unavailable(self):
        effect = wd.loader_effect(self.results({"1a": 900, "1b": 900, "1c": 900, "2a": None, "2b": None}))
        self.assertEqual((effect["outcome"], effect["difference_cents"], effect["greedy"]), ("unavailable", None, None))


class SweepTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.wines = fixture_catalog(self.tmp.name).wines()

    def tearDown(self):
        self.tmp.cleanup()

    def sweep(self, sizes=range(260, 300, 4), miles=("10", "100"), **options):
        options = {"workers": 2, "timing_runs": 0, "verify_every": 5, **options}
        return we.run_trip_sweep(sizes, miles, self.wines, solve=stand_in, **options)

    def test_record_shape_and_summary_add_up(self):
        sweep = self.sweep()
        self.assertEqual([row[0] for row in sweep["rows"]], list(range(260, 300, 4)))
        self.assertTrue(all(len(row) == 3 + 2 * 2 for row in sweep["rows"]))
        self.assertEqual(sweep["miles"], ["10", "100"])
        self.assertEqual(sweep["model"], we.model_id())
        self.assertTrue(sweep["verify"]["agree"])   # the stand-ins are one solver per class
        for distance in sweep["miles"]:
            starts = [step[0] for step in sweep["steps"][distance]]
            self.assertEqual(starts, sorted(starts))
            self.assertEqual(starts[0], 260)

        trips = we.summarize_trips(json.loads(json.dumps(sweep)))   # as it comes back from the file
        n = trips["scenarios"]
        self.assertEqual((n, trips["sizes"], trips["failed"]), (20, 10, 0))
        for loader in trips["loaders"].values():
            self.assertEqual(loader["at_floor"] + loader["above"], n)
            self.assertEqual(loader["total_cents"], trips["floor_total_cents"] + loader["above_cents"])
        self.assertEqual(sum(band["scenarios"] for band in trips["bands"]), n)
        self.assertEqual(sum(row["scenarios"] for row in trips["by_miles"]), n)
        duel = trips["exact_vs_greedy"]
        self.assertEqual(duel["cheaper"] + duel["same"] + duel["dearer"], n)
        self.assertEqual(trips["loaders"]["greedy"]["above_cents"] - trips["loaders"]["exact"]["above_cents"],
                         duel["saved_cents"] - duel["lost_cents"])
        self.assertEqual(sum(len(group["rows"]) for group in trips["exceptions"]), len(sweep["exceptions"]))

    def test_the_floor_is_the_cheapest_mix_with_enough_payload(self):
        # With only standard cases, 266 cases weigh 4,521 kg (one small) and 267 weigh 4,537 kg (one large).
        import wine_formats as formats
        real_share = formats.load_share
        formats.load_share = lambda: {k: (1.0 if k == "bottle_case" else 0.0) for k in formats.FORMATS}
        try:
            sweep = self.sweep(sizes=[266, 267], miles=("10",), verify_every=0)
        finally:
            formats.load_share = real_share
        small, large = (wd.dispatch_cost(cfg.VEHICLE[key], "10")["cents"] for key in ("small", "large"))
        row_a, row_b = sweep["rows"]
        self.assertEqual((row_a[1], row_a[3], row_a[4]), (4521, small, 15))
        self.assertEqual((row_b[1], row_b[3], row_b[4]), (4537, large, 7711 - 4537))   # one large beats two small
        self.assertEqual(sweep["steps"]["10"], [[266, small, 1, 0, 0], [267, large, 0, 1, 0]])
        self.assertEqual(sweep["exceptions"], [])   # with room to spare every loader ships at the floor

    def test_verify_reports_a_split_class(self):
        def split(method, weights, values, capacity, timeout=None, planner=True):
            if method == "1c" and capacity == cfg.VEHICLE["semi"].payload_kg:   # 1c loads nothing onto a semi
                return {"value": 0, "subset": [], "ops": 1, "space": None, "buckets": None, "aux_bytes": 1}
            return stand_in(method, weights, values, capacity)
        verify = we.verify_classes([(1400, "100")], self.wines, split, workers=1)
        self.assertFalse(verify["agree"])
        self.assertEqual([(d["cases"], d["miles"]) for d in verify["disagreements"]], [(1400, "100")])
        costs = verify["disagreements"][0]["costs"]
        self.assertEqual(costs["1a"], costs["1b"])
        self.assertNotEqual(costs["1c"], costs["1b"])

    def test_saved_sweep_round_trip_and_staleness(self):
        sweep = self.sweep(sizes=[100, 200], miles=("10",), verify_every=0)
        path = Path(self.tmp.name) / "trip_sweep.json"
        path.write_text(json.dumps(sweep))
        self.assertEqual(we.load_sweep(path), json.loads(json.dumps(sweep)))
        self.assertTrue(we.sweep_is_current(sweep, self.wines))
        self.assertFalse(we.sweep_is_current(sweep, STILL_ONLY))
        self.assertFalse(we.sweep_is_current({**sweep, "model": "model-other"}, self.wines))

    def test_missing_or_foreign_sweep_files_are_ignored(self):
        folder = Path(self.tmp.name)
        self.assertIsNone(we.load_sweep(folder / "nope.json"))
        (folder / "bad.json").write_text("{not json")
        self.assertIsNone(we.load_sweep(folder / "bad.json"))
        (folder / "old.json").write_text(json.dumps({"version": we.SWEEP_VERSION + 1, "rows": []}))
        self.assertIsNone(we.load_sweep(folder / "old.json"))


class VerdictTests(unittest.TestCase):
    """The sentences follow the numbers, including numbers that do not favor the exact method."""

    ROWS = [[100, 1600, 8, 5000, 2000], [200, 3200, 15, 5000, 40], [300, 4500, 22, 5000, 30], [400, 4520, 30, 5000, 16]]

    def setUp(self):
        self.revenue = we.revenue_evidence([analysed("p90", 7, SkipGreedyTests.ITEMS, 10, 13)], runs=0)

    def trips(self, *exceptions):
        return we.summarize_trips(sweep_record(self.ROWS, exceptions))

    def test_exact_never_dearer(self):
        trips = self.trips(off_floor(300, 5000, 30, greedy=700, control=700), off_floor(400, 5000, 16, control=900))
        self.assertEqual(trips["tight"], {"slack_kg": 30, "scenarios": 2, "differ": 1})
        self.assertEqual(trips["exact_vs_greedy"]["saved_cents"], 700)
        self.assertEqual(trips["bands"][0]["above"], {"exact": 0, "greedy": 0, "control": 1})   # 16 kg to spare
        self.assertEqual(trips["bands"][1]["above"], {"exact": 0, "greedy": 1, "control": 1})   # 30 and 40 kg
        v = we.verdict(self.revenue, trips)
        self.assertIn("never cost more", v["headline"])
        saved, need = v["answers"][1], v["answers"][2]
        self.assertIn("exact loading never paid more", saved["answer"])
        self.assertIn("$7.00", saved["answer"])
        self.assertIn("more than 30 kg", need["answer"])
        self.assertEqual(v["cards"][1]["big"], "$7.00 less")

    def test_how_often_follows_the_share(self):
        one = off_floor(300, 5000, 30, greedy=700)
        self.assertTrue(we.verdict(self.revenue, self.trips(one))["answers"][1]["answer"].startswith("Sometimes,"))
        roomy = [[1000 + i, 16000, 80, 9000, 2000] for i in range(40)]            # 1 of 44 shipments differs
        rare = we.summarize_trips(sweep_record(self.ROWS + roomy, [one]))
        self.assertTrue(we.verdict(self.revenue, rare)["answers"][1]["answer"].startswith("Rarely,"))
        self.assertIn("did not need a knapsack", we.verdict(self.revenue, rare)["answers"][2]["detail"])
        most = self.trips(*(off_floor(cases, 5000, slack, greedy=900, control=900)
                            for cases, slack in ((200, 40), (300, 30), (400, 16))))
        answers = we.verdict(self.revenue, most)["answers"]
        self.assertTrue(answers[1]["answer"].startswith("Often,"))
        self.assertNotIn("did not need a knapsack", answers[2]["detail"])        # the control met the floor in 1 of 4

    def test_greedy_sometimes_cheaper_is_not_hidden(self):
        trips = self.trips(off_floor(300, 5000, 30, greedy=700), off_floor(400, 5000, 16, exact=900))
        v = we.verdict(self.revenue, trips)
        self.assertNotIn("never cost more", v["headline"])
        self.assertIn("did not always ship cheaper", v["headline"])
        saved = v["answers"][1]
        self.assertIn("both directions", saved["answer"])
        self.assertIn("dearer in 1", saved["answer"])
        self.assertIn("net loss of $2.00", saved["answer"])
        self.assertNotIn("in every one of them", saved["detail"])
        self.assertEqual(v["cards"][1]["big"], "$2.00 more")
        self.assertNotIn("did not miss", v["answers"][2]["detail"])

    def test_no_difference_anywhere(self):
        trips = self.trips()
        self.assertIsNone(trips["tight"])
        v = we.verdict(self.revenue, trips)
        self.assertTrue(v["answers"][1]["answer"].startswith("No."))
        self.assertIn("changed nothing on the trips", v["answers"][2]["answer"])
        self.assertEqual(v["cards"][1]["big"], "Same bill")
        self.assertIn("never cost more", v["headline"])   # still ahead on the benchmark truck

    def test_nothing_gained_anywhere(self):
        revenue = we.revenue_evidence([analysed("p91", 9, [(5, 10), (4, 6)], 16, 16)], runs=0)
        v = we.verdict(revenue, self.trips())
        self.assertEqual(v["headline"], "In these tests the exact method and greedy cost the same.")
        self.assertTrue(v["answers"][0]["answer"].startswith("Not on these trucks."))
        self.assertEqual(v["cards"][0]["big"], "No gain")

    def test_without_a_sweep_the_trips_are_left_out(self):
        v = we.verdict(self.revenue, None)
        self.assertIn("has not been run", v["summary"])
        self.assertEqual(len(v["answers"]), 1)           # loading only: no trips, and nothing was timed
        self.assertEqual(v["cards"][1]["big"], "Not measured yet")
        self.assertIsNone(v["sweep_line"])

    def test_unfinished_shipments_are_counted_apart(self):
        failed = off_floor(400, 5000, 16)
        failed["loaders"]["greedy"] = {"cost_cents": None, "counts": None, "status": "error", "error": "FIXTURE"}
        trips = self.trips(failed)
        self.assertEqual((trips["scenarios"], trips["failed"]), (3, 1))

    def test_build_evidence_without_a_sweep_file(self):
        with tempfile.TemporaryDirectory() as folder:
            evidence = we.build_evidence([analysed("p90", 7, SkipGreedyTests.ITEMS, 10, 13)], runs=0,
                                         sweep_path=Path(folder) / "none.json")
        self.assertIsNone(evidence["trips"])
        low, high = evidence["model"]["order_kg"]
        self.assertTrue(0 < low < high)   # measured from the generator when a catalog is present
        self.assertIn("--sweep", evidence["sweep_command"])

    def test_build_evidence_marks_a_sweep_from_another_catalog(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "trip_sweep.json"
            path.write_text(json.dumps(sweep_record(self.ROWS)))
            evidence = we.build_evidence([analysed("p90", 7, SkipGreedyTests.ITEMS, 10, 13)], runs=0,
                                         sweep_path=path, catalog=fixture_catalog(folder, FIXTURE_WINES))
        self.assertIs(evidence["trips"]["current"], False)

    # The cost case is no longer drawn by the web page (stripped down to the truck planner); its
    # tables and answers are printed by `python3 signature/wine_evidence.py`.


class OrderWeightTests(unittest.TestCase):
    def test_range_is_measured_from_the_generator(self):
        # The range is the lightest and heaviest order the generator really made, not the
        # cases x kg-per-case formula (whether a half-bottle order turns up depends on the seed).
        sizes = (100, 1000, 1400)
        with tempfile.TemporaryDirectory() as folder:
            catalog = fixture_catalog(folder)
            low, high = we.order_weight_range(catalog, sizes=sizes)
            weights = [o.kg for n in sizes for o in wd.generate_orders(n, catalog.wines())]
        self.assertEqual([low, high], [min(weights), max(weights)])
        self.assertGreater(high, low)

    def test_formula_only_without_a_catalog(self):
        from wine_sources import WineCatalog
        with tempfile.TemporaryDirectory() as folder:
            missing = WineCatalog(Path(folder) / "none.sqlite")
            low, high = we.order_weight_range(missing, sizes=(100,))
        self.assertEqual([low, high], [cfg.ORDER_CASES[0] * min(cfg.KG_PER_CASE.values()),
                                       cfg.ORDER_CASES[1] * max(cfg.KG_PER_CASE.values())])


class SeasonTests(unittest.TestCase):
    """The saved biweekly season (wine_biweekly.py season) as the cost-case page reads it."""

    def write(self, data):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "season.json"
        path.write_text(json.dumps(data))
        return path

    def test_missing_or_foreign_file_is_none(self):
        self.assertIsNone(we.load_season(Path(tempfile.gettempdir()) / "no-such-season.json"))
        self.assertIsNone(we.load_season(self.write({"version": 99, "runs": [{}]})))

    def test_summary_counts_and_shares(self):
        runs = [{"week": w, "n": 80, "demand_kg": 9000, "exact": 1000, "greedy": 1000 - lost,
                 "skip": 1000 - skip, "lost": lost, "skip_lost": skip, "due_late_pool": 5}
                for w, lost, skip in ((1, 0, 0), (2, 30, 10), (3, 50, 0))]
        season = we.load_season(self.write({
            "version": 1, "generated": "2026-12-08", "capacity": 4536, "orders_per_run": 80,
            "runs": runs, "total_exact": 3000, "total_lost": 80, "total_skip_lost": 10,
            "fingerprint": "not-this-catalog"}))
        self.assertEqual((season["ahead"], season["skip_ahead"], season["worst"]), (2, 1, 3))
        self.assertEqual((season["lost_pct"], season["skip_lost_pct"]), ("2.67%", "0.33%"))
        self.assertIn(season["current"], (False, None))   # never claims to match another catalog


if __name__ == "__main__":
    unittest.main()
