#!/usr/bin/env python3
"""Biweekly winery dispatch: the knapsack where selection actually pays.

Every two weeks a truck leaves with a limited payload. Pending wholesale orders have
varied product formats (from Montgomery County warehouse open data), California bottle
prices (Hugging Face catalog already in the project), and a Must-Arrive-By day. Leaving
an order that is due this run costs 3% of its wholesale revenue — the publicly reported
Walmart OTIF chargeback rate.

The knapsack chooses which orders go on this truck:

    value_j  = wholesale revenue_j + late penalty avoided_j
    weight_j = packed kilograms of the order's format
    maximize sum value_j x_j  s.t.  sum weight_j x_j <= truck payload

p20–p24 are left untouched (the original graded cases). This module writes p25–p28 and
can simulate a season of biweekly runs for the cost-case page.

    python3 signature/wine_biweekly.py fetch     # MoCo formats into wine.sqlite
    python3 signature/wine_biweekly.py orders    # build biweekly order groups
    python3 signature/wine_biweekly.py export    # write data/p25..p28
    python3 signature/wine_biweekly.py season    # 26 runs, print exact vs greedy
    python3 signature/wine_biweekly.py all

Only the Python standard library is used.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import sqlite3
import sys
from collections import Counter
from pathlib import Path

import wine_formats as fmt
from wine_numbers import percent_text
from wine_formats import BIWEEK_DAYS, FORMATS, LATE_RATE, kg_for, load_share
from wine_pipeline import (COST_PER_KM, DATA_DIR, DB_PATH, FALLBACK_KM, WHOLESALE_SHARE,
                           wine_category)

ROOT = Path(__file__).resolve().parent.parent

# (problem, description, group, n orders, unit, capacity, truck label)
# Capacities match the existing trucks. Demand is generated to exceed capacity so the
# knapsack has to leave orders behind.
# n is a lower bound on order count; generation keeps adding until demand is about
# target_fill × capacity so the truck cannot take every order.
BIWEEK_SCENARIOS = [
    (25, "Biweekly run, 26 ft truck, mixed formats", "biweek_small", 80, "kg", 4536,
     "small box", 2.0),
    (26, "Biweekly run, CDL truck, mixed formats", "biweek_cdl", 110, "kg", 7711,
     "large box", 2.0),
    (27, "Biweekly rush, 26 ft truck, many due now", "biweek_rush", 100, "kg", 4536,
     "small box", 2.4),
    (28, "Biweekly gift & draft mix, 26 ft truck", "biweek_mix", 70, "kg", 4536,
     "small box", 2.1),
]

# Units per order, by format. One "unit" is one sellable package (case, keg, box, pack).
UNITS = {
    "half_case": (2, 6),
    "bottle_case": (2, 8),
    "magnum_case": (1, 4),
    "double_magnum": (2, 8),
    "jeroboam": (2, 6),
    "bag_in_box": (1, 4),
    "gift_pack": (2, 10),
    "sixth_keg": (1, 3),
}

SEED = 415
SCHEMA_EXTRA = """
CREATE TABLE IF NOT EXISTS biweek_orders (
    grp TEXT NOT NULL,
    item INTEGER NOT NULL,
    wine_id INTEGER NOT NULL,
    format_key TEXT NOT NULL,
    units INTEGER NOT NULL,
    bottles REAL NOT NULL,
    kg INTEGER NOT NULL,
    due_day INTEGER NOT NULL,
    route_km REAL NOT NULL,
    revenue INTEGER NOT NULL,
    late INTEGER NOT NULL,
    value INTEGER NOT NULL,
    PRIMARY KEY (grp, item)
);
"""


def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.executescript(SCHEMA_EXTRA)
    return conn


def wines_priced(conn):
    rows = conn.execute("SELECT id, variety, price FROM wines ORDER BY id").fetchall()
    if not rows:
        sys.exit("No wines in the database. Run: python3 signature/wine_pipeline.py fetch")
    return rows


def distances(conn):
    kms = [k for (k,) in conn.execute("SELECT route_km FROM distances ORDER BY id")]
    return kms or [FALLBACK_KM]


def order_value(price, bottles, km, due_day, rush=False):
    """Wholesale revenue, late penalty if due this run, and the knapsack value.

    Delivery cost is NOT subtracted here: on a shared truck the dispatch is paid once,
    so the selection problem is revenue + avoided late charge. (p20–p24 still subtract
    per-order delivery because those cases model one truck choosing among differently
    routed orders.)
    """
    revenue = round(bottles * price * WHOLESALE_SHARE)
    # Rush scenario: more orders are due in the first few days of the window.
    due = due_day
    late = round(LATE_RATE * revenue) if due < BIWEEK_DAYS else 0
    if revenue <= 0:
        return None
    return revenue, late, revenue + late


def pick_format(rng, share, force=None):
    if force:
        return force
    keys, weights = zip(*[(k, share[k]) for k in FORMATS if share.get(k, 0) > 0])
    return rng.choices(keys, weights)[0]


def generate_group(grp, n, wines, kms, share, seed, rush=False, force_formats=None,
                   capacity=None, target_fill=2.0):
    """Pending orders for one biweekly pool; at least n orders and about target_fill × capacity kg."""
    rng = random.Random(seed + sum(ord(c) for c in grp))
    orders = []
    target_kg = int(capacity * target_fill) if capacity else None
    attempts = 0
    while attempts < max(n, 1) * 80:
        attempts += 1
        if len(orders) >= n and (target_kg is None or sum(o[5] for o in orders) >= target_kg):
            break
        wine_id, variety, price = rng.choice(wines)
        category = wine_category(variety)
        force = None
        if force_formats:
            force = rng.choice(force_formats)
        key = pick_format(rng, share, force)
        lo, hi = UNITS[key]
        units = rng.randint(lo, hi)
        bottles = FORMATS[key].bottles * units
        kg = kg_for(FORMATS[key], category) * units
        if rush:
            # Half the pool is due in the next 3 days.
            due_day = rng.randint(0, 2) if rng.random() < 0.5 else rng.randint(3, BIWEEK_DAYS - 1)
        else:
            due_day = rng.randint(0, BIWEEK_DAYS + 6)  # some due after this run
        km = rng.choice(kms)
        priced = order_value(price, bottles, km, due_day, rush)
        if priced is None:
            continue
        revenue, late, value = priced
        orders.append((len(orders) + 1, wine_id, key, units, bottles, kg, due_day, km,
                       revenue, late, value))
    return orders


def make_orders(seed=SEED):
    conn = connect()
    wines = wines_priced(conn)
    kms = distances(conn)
    share = load_share()
    conn.execute("DELETE FROM biweek_orders")
    for num, title, grp, n, unit, capacity, truck, fill in BIWEEK_SCENARIOS:
        force = None
        rush = grp == "biweek_rush"
        if grp == "biweek_mix":
            force = ["gift_pack", "sixth_keg", "magnum_case", "bottle_case", "bag_in_box"]
        orders = generate_group(grp, n, wines, kms, share, seed, rush=rush, force_formats=force,
                                capacity=capacity, target_fill=fill)
        conn.executemany(
            "INSERT INTO biweek_orders VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [(grp, *row) for row in orders])
        demand = sum(o[5] for o in orders)  # kg
        due_now = sum(1 for o in orders if o[6] < BIWEEK_DAYS)
        print(f"{grp}: {len(orders)} orders, {demand:,} kg demanded vs {capacity:,} kg "
              f"{truck} ({demand / capacity:.2f}×); {due_now} due this run; late pool "
              f"${sum(o[9] for o in orders if o[6] < BIWEEK_DAYS):,}")
    conn.commit()
    print(f"biweek_orders: {len(BIWEEK_SCENARIOS)} groups (seed {seed})")


def export():
    conn = connect()
    DATA_DIR.mkdir(exist_ok=True)
    for num, title, grp, n, unit, capacity, truck, fill in BIWEEK_SCENARIOS:
        rows = conn.execute(
            "SELECT kg, value FROM biweek_orders WHERE grp = ? ORDER BY item", (grp,)).fetchall()
        if not rows:
            sys.exit("No biweekly orders. Run: python3 signature/wine_biweekly.py orders")
        prefix = DATA_DIR / f"p{num:02d}"
        Path(f"{prefix}_c.txt").write_text(f"{capacity}\n")
        Path(f"{prefix}_w.txt").write_text("".join(f"{w}\n" for w, _ in rows))
        Path(f"{prefix}_v.txt").write_text("".join(f"{v}\n" for _, v in rows))
        demand = sum(w for w, _ in rows)
        print(f"p{num:02d}: {title}: W = {capacity} {unit}, n = {len(rows)}, "
              f"{demand} {unit} ordered ({demand / capacity:.2f}× capacity)")


def skip_greedy(weights, values, capacity):
    """Density order, skip misfits (control)."""
    order = sorted(range(len(weights)),
                   key=lambda i: (-values[i] / weights[i], -values[i], i))
    load = value = 0
    subset = []
    for i in order:
        if load + weights[i] <= capacity:
            load += weights[i]
            value += values[i]
            subset.append(i + 1)
    return value, subset, load


def graded_greedy(weights, values, capacity):
    """Stop at first misfit, as ./p3 2a does on the graded rule."""
    order = sorted(range(len(weights)),
                   key=lambda i: (-values[i] / weights[i], -values[i], i))
    load = value = 0
    subset = []
    for i in order:
        if load + weights[i] <= capacity:
            load += weights[i]
            value += values[i]
            subset.append(i + 1)
        else:
            break
    return value, subset, load


def season(runs=26, capacity=4536, orders_per_run=80, seed=SEED, solve=None, target_fill=2.0):
    """A year of biweekly trucks: exact (1b) vs graded greedy vs skip-greedy.

    Uses the real solver when available; otherwise a pure-Python DP for the report.
    """
    conn = read_only()
    wines = wines_priced(conn)
    kms = distances(conn)
    conn.close()
    share = load_share()
    results = []
    for week in range(runs):
        orders = generate_group(f"season{week}", orders_per_run, wines, kms, share,
                                seed + week * 17, rush=(week % 5 == 0),
                                capacity=capacity, target_fill=target_fill)
        weights = [o[5] for o in orders]
        values = [o[10] for o in orders]
        if solve is not None:
            exact = solve("1b", weights, values, capacity, planner=False)["value"]
            g_val = solve("2a", weights, values, capacity, planner=False)["value"]
        else:
            exact = _dp(weights, values, capacity)
            g_val, _, _ = graded_greedy(weights, values, capacity)
        s_val, _, _ = skip_greedy(weights, values, capacity)
        results.append({
            "week": week + 1, "n": len(orders), "demand_kg": sum(weights),
            "exact": exact, "greedy": g_val, "skip": s_val,
            "lost": exact - g_val, "skip_lost": exact - s_val,
            "due_late_pool": sum(o[9] for o in orders if o[6] < BIWEEK_DAYS),
        })
    total_exact = sum(r["exact"] for r in results)
    total_lost = sum(r["lost"] for r in results)
    total_skip = sum(r["skip_lost"] for r in results)
    print(f"\nSeason: {runs} biweekly runs, {capacity:,} kg truck, {orders_per_run} orders/run")
    print(f"  Optimal load total     ${total_exact:,}")
    print(f"  Left by graded greedy  ${total_lost:,} "
          f"({percent_text(total_lost, total_exact, 2)} of optimal)")
    print(f"  Left by skip greedy    ${total_skip:,} "
          f"({percent_text(total_skip, total_exact, 2)} of optimal)")
    print(f"  Runs where exact > graded greedy: "
          f"{sum(1 for r in results if r['lost'] > 0)} of {runs}")
    return {"runs": results, "total_exact": total_exact, "total_lost": total_lost,
            "total_skip_lost": total_skip, "capacity": capacity, "orders_per_run": orders_per_run,
            "seed": seed, "target_fill": target_fill, "solver": "./p3" if solve else "python",
            "fingerprint": season_fingerprint(wines, kms, share)}


def season_fingerprint(wines, kms, share):
    """What a saved season depends on: catalog, distances, format mix and the order rule."""
    from wine_dispatch_config import GENERATOR_VERSION
    blob = json.dumps([wines, kms, sorted(share.items()), GENERATOR_VERSION, LATE_RATE,
                       BIWEEK_DAYS, UNITS], default=str)
    return hashlib.sha256(blob.encode()).hexdigest()[:16]


def read_only():
    return sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)


def current_season_fingerprint():
    conn = read_only()
    try:
        return season_fingerprint(wines_priced(conn), distances(conn), load_share())
    finally:
        conn.close()


SEASON_FILE = ROOT / "output" / "biweekly_season.json"


def save_season(result, path=SEASON_FILE):
    from datetime import date
    Path(path).parent.mkdir(exist_ok=True)
    Path(path).write_text(json.dumps({"version": 1, "generated": date.today().isoformat(), **result},
                                     indent=1))
    print(f"Wrote {Path(path).relative_to(ROOT)}")


def _dp(weights, values, capacity):
    """Classic 0/1 DP for when ./p3 is not passed in."""
    n = len(weights)
    # rolling array
    best = [0] * (capacity + 1)
    for i in range(n):
        w, v = weights[i], values[i]
        for cap in range(capacity, w - 1, -1):
            cand = best[cap - w] + v
            if cand > best[cap]:
                best[cap] = cand
    return best[capacity]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("step", choices=["fetch", "orders", "export", "season", "all"])
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--runs", type=int, default=26)
    parser.add_argument("--python", action="store_true",
                        help="season: solve with the Python DP instead of ./p3 (no file written)")
    args = parser.parse_args(argv)

    if args.step in ("fetch", "all"):
        fmt.fetch()
    if args.step in ("orders", "all"):
        make_orders(args.seed)
    if args.step in ("export", "all"):
        export()
    if args.step == "season":
        if args.python:
            season(runs=args.runs, seed=args.seed)
        else:
            from wine_signature import run_method
            save_season(season(runs=args.runs, seed=args.seed, solve=run_method))


if __name__ == "__main__":
    main()
