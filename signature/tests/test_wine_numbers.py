"""Every number the planner shows is direct: no false 100% / 0%, parts that add up, checked derivations.

    python3 -m unittest discover -s signature/tests -v

Written with AI assistance as part of the signature extension (see README).
"""
import re
import sys
import unittest
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import wine_dispatch as wd  # noqa: E402
import wine_dispatch_config as cfg  # noqa: E402
from wine_numbers import percent, percent_text  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent.parent


class PercentTests(unittest.TestCase):
    def test_never_a_false_full_or_empty(self):
        self.assertEqual(percent(20403, 20411), 99.9)          # 99.96% is not a full semi
        self.assertEqual(percent_text(20403, 20411), "99.9%")
        self.assertEqual(percent(20411, 20411), 100.0)
        self.assertEqual(percent(4, 1_000_000, 2), 0.01)        # a $4 loss is not "no loss"
        self.assertEqual(percent_text(4, 1_000_000, 2), "<0.01%")
        self.assertEqual(percent(0, 50), 0.0)
        self.assertEqual(percent_text(0, 50), "0.0%")
        self.assertIsNone(percent(3, 0))
        self.assertEqual(percent_text(3, 0), "n/a")

    def test_ordinary_values_round_half_up(self):
        self.assertEqual(percent(1, 8), 12.5)
        self.assertEqual(percent(1, 3, 2), 33.33)
        self.assertEqual(percent(2, 3, 0), 67.0)
        self.assertEqual(percent(1, 400, 1), 0.3)               # 0.25 rounds half up
        self.assertEqual(percent(-1, 8), -12.5)

    def test_every_near_full_load_stays_below_100(self):
        for payload in (1588, 4536, 7711, 20411):
            for free in range(0, 30):
                shown = percent(payload - free, payload, 2)
                self.assertEqual(shown == 100.0, free == 0, (payload, free, shown))

    def test_no_plain_rounding_of_percentages_left(self):
        # Percentages in the signature scripts go through wine_numbers (or pctText on the page).
        pattern = re.compile(r"round\(100 \*|100 \* [^\n]*:\.\d+f\}%")
        for path in (ROOT / "signature").glob("wine_*.py"):
            if path.name == "wine_numbers.py":
                continue
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                self.assertNotRegex(line, pattern, f"{path.name}:{number}")
        page = (ROOT / "signature" / "wine_web.py").read_text(encoding="utf-8")
        self.assertNotIn("100 * used / payload).toFixed", page)


class ExpenseTests(unittest.TestCase):
    PARTS = ("fixed_cents", "fuel_cents", "labor_cents", "vehicle_cents")

    def test_parts_add_up_to_each_dispatch(self):
        for vehicle in cfg.VEHICLES:
            for miles in ("0", "1", "7.5", "33.333", "100", "999.999", "3000"):
                cost = wd.dispatch_cost(vehicle, miles)
                self.assertEqual(sum(cost[p] for p in self.PARTS), cost["cents"], (vehicle.key, miles))

    def test_each_part_is_within_a_cent_of_its_exact_value(self):
        trip = 2 * Fraction("33.333")
        for vehicle in cfg.VEHICLES:
            cost = wd.dispatch_cost(vehicle, "33.333")
            exact = {"fixed_cents": vehicle.fixed_per_dispatch, "fuel_cents": trip * cfg.FUEL_PER_GALLON / vehicle.mpg,
                     "labor_cents": trip * vehicle.driver_per_hour / vehicle.mph,
                     "vehicle_cents": trip * vehicle.vehicle_per_mile}
            for part, dollars in exact.items():
                self.assertLess(abs(cost[part] - dollars * 100), 1, (vehicle.key, part))

    def test_split_cents(self):
        self.assertEqual(wd.split_cents(100, {"a": Fraction("0.333"), "b": Fraction("0.333"), "c": Fraction("0.334")}),
                         {"a": 33, "b": 33, "c": 34})
        with self.assertRaises(wd.PlannerError):
            wd.split_cents(500, {"a": Fraction(1)})


class CellTests(unittest.TestCase):
    def test_1b_cells_are_checked_not_clamped(self):
        weights = [600, 500, 500, 300]
        # Counter = cells filled + backtrack steps. Recovery checks rows 4, 3 and 2, then the capacity left
        # is 0, so 3 steps. A counter too small to hold the steps is an error, not "0 cells".
        steps = wd.backtrack_steps([2, 3], weights, 1000)
        self.assertEqual(steps, 3)
        self.assertEqual(wd.table_cells("1b", weights, 1000, {"ops": 13 + steps}, [2, 3]), (13, 5 * 1001))
        for bad in (steps, steps - 1, 4 * 1000 + steps + 1):
            with self.assertRaises(wd.PlannerError):
                wd.table_cells("1b", weights, 1000, {"ops": bad}, [2, 3])
        self.assertEqual(wd.table_cells("1a", weights, 1000, {"ops": 4003}, [2, 3]), (4000, 5 * 1001))
        self.assertEqual(wd.table_cells("1c", weights, 1000, {"space": 13}, [2, 3]), (13, 13))
        self.assertEqual(wd.table_cells("2a", weights, 1000, {}, [1, 4]), (0, 0))


if __name__ == "__main__":
    unittest.main()
