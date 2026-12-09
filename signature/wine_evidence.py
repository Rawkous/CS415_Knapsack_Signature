#!/usr/bin/env python3
"""The cost case (signature extension): is the exact knapsack worth running for this winery?

Two measured questions, both answered with the project's own ./p3:

  1. One truck, more orders than room (benchmark cases p20-p24, dollar values).
     How much more is the optimal load worth than the greedy load, and how long does the
     exact solver call take? The graded greedy stops at the first order that does not fit,
     so a second greedy that skips that order and keeps going is included as a control.
  2. Every order ships (the dispatch planner's step 3, kilograms).
     Does the loading method change the delivery bill? The trip sweep plans every shipment
     size at several distances three ways: exact loading (1b), greedy loading (2a) and a
     control with no algorithm (first-fit in shipment order). Each plan is compared with the
     cost floor, the cheapest truck mix whose combined payload covers the shipment.

    python3 signature/wine_evidence.py            print the cost case
    python3 signature/wine_evidence.py --sweep    run the trip sweep (about 25 minutes) and
                                                  write output/trip_sweep.json
    python3 signature/wine_evidence.py --sweep --step 25 --out output/trip_sweep_quick.json

Every sentence the web page shows about cost is built here from the numbers, so it changes
when the numbers do. Written with AI assistance as part of the signature extension (see README).
"""
import argparse
import json
import os
import statistics
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from functools import cmp_to_key
from pathlib import Path

import wine_dispatch as wd
import wine_dispatch_config as cfg
from wine_pipeline import wine_category
from wine_signature import OUTPUT, SolverError, run_method
from wine_sources import CatalogUnavailable, WineCatalog

SWEEP_FILE = OUTPUT / "trip_sweep.json"
SWEEP_VERSION = 1
SWEEP_MILES = ("10", "100", "1000")
SWEEP_COMMAND = "python3 signature/wine_evidence.py --sweep"
SEASON_FILE = OUTPUT / "biweekly_season.json"
SEASON_COMMAND = "python3 signature/wine_biweekly.py season"
TIMING_RUNS = 5

# The three ways a truck is loaded in the trip sweep. 1a, 1b and 1c return the same load, and so do
# 2a and 2b, so one of each is swept and all five are re-run on a sample (see verify_classes).
LOADERS = {
    "exact": {"method": "1b", "label": "Exact DP",
              "note": "1b Memory-function DP fills each truck as full as the orders allow"},
    "greedy": {"method": "2a", "label": "Greedy",
               "note": "2a with the planner rule: heaviest order first, skip one that does not fit"},
    "control": {"method": None, "label": "No algorithm",
                "note": "first-fit: orders in shipment order, each onto the truck if it still fits"},
}
CONTROL_RUNS_AS = "2a"   # plan_method wants a method id; the control only borrows the label
GREEDY_METHODS = tuple(m for m in cfg.METHODS if m not in cfg.EXACT_METHODS)

# Payload left in the cheapest truck mix after the whole shipment, in kg: [from, to).
SLACK_BANDS = ((0, 25), (25, 50), (50, 100), (100, 150), (150, 250), (250, 500), (500, None))


def usd(dollars):
    return f"${dollars:,.0f}"


def share(part, whole, digits=2):
    return f"{100 * part / whole:.{digits}f}%" if whole else "n/a"


def count(n, word):
    return f"{n:,} {word}{'' if n == 1 else 's'}"


def join_words(items):
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def median_ms(method, weights, values, capacity, planner, runs=TIMING_RUNS, solve=run_method):
    """Median wall-clock milliseconds of one solver call, process start included."""
    times = []
    for _ in range(runs):
        started = time.perf_counter()
        solve(method, weights, values, capacity, planner=planner)
        times.append(1000 * (time.perf_counter() - started))
    return round(statistics.median(times), 1)


# --------------------------------------------------------------------------- 1. one truck


def density_order(weights, values):
    """Item numbers by value per unit of weight, highest first, the lower number on ties."""
    def compare(a, b):
        cross = values[b - 1] * weights[a - 1] - values[a - 1] * weights[b - 1]
        return (cross > 0) - (cross < 0) or a - b
    return sorted(range(1, len(weights) + 1), key=cmp_to_key(compare))


def skip_greedy(weights, values, capacity):
    """Control greedy: the graded greedy's order, but an order that does not fit is skipped.

    The graded 2a and 2b stop at the first misfit, as the assignment asks. This one keeps going,
    so comparing against it shows how much of greedy's loss is that stopping rule.
    """
    left, value, subset = capacity, 0, []
    for item in density_order(weights, values):
        if weights[item - 1] <= left:
            left -= weights[item - 1]
            value += values[item - 1]
            subset.append(item)
    return {"value": value, "subset": sorted(subset), "load": capacity - left}


def revenue_evidence(cases, runs=TIMING_RUNS, solve=run_method):
    """Question 1 from the analysed benchmark cases (wine_signature.analyse). runs=0 skips timing."""
    rows = []
    for c in cases:
        by = {m["method"]: m for m in c["methods"]}
        exact, greedy = by[c["winner"]], by[c["greedy"]]
        weights = [o["weight"] for o in c["orders"]]
        values = [o["value"] for o in c["orders"]]
        skip = skip_greedy(weights, values, c["capacity"])
        best = c["optimal_value"]
        if skip["value"] > best or greedy["value"] > best:
            raise ValueError(f"{c['id']}: a greedy load is worth more than the optimal one")
        row = {
            "id": c["id"], "title": c["title"], "n": c["n"], "capacity": c["capacity"], "unit": c["unit"],
            "demand": c["demand"], "optimal_value": best,
            "exact_method": exact["method"], "exact_name": exact["name"], "exact_ops": exact["ops"],
            "greedy_method": greedy["method"], "greedy_name": greedy["name"], "greedy_ops": greedy["ops"],
            "greedy_value": greedy["value"], "lost": best - greedy["value"],
            "lost_pct": round(100 * (best - greedy["value"]) / best, 2),
            "skip_value": skip["value"], "skip_lost": best - skip["value"],
            "skip_lost_pct": round(100 * (best - skip["value"]) / best, 2),
            "exact_ms": None, "greedy_ms": None,
        }
        if runs:
            row["exact_ms"] = median_ms(exact["method"], weights, values, c["capacity"], False, runs, solve)
            row["greedy_ms"] = median_ms(greedy["method"], weights, values, c["capacity"], False, runs, solve)
        rows.append(row)
    optimal = sum(r["optimal_value"] for r in rows)
    lost, skip_lost = sum(r["lost"] for r in rows), sum(r["skip_lost"] for r in rows)
    timed = [r for r in rows if r["exact_ms"] is not None]
    return {
        "cases": rows,
        "total": {
            "trucks": len(rows), "optimal_value": optimal,
            "lost": lost, "lost_pct": round(100 * lost / optimal, 2) if optimal else None,
            "ahead": sum(1 for r in rows if r["lost"] > 0),
            "skip_lost": skip_lost, "skip_lost_pct": round(100 * skip_lost / optimal, 2) if optimal else None,
            "skip_ahead": sum(1 for r in rows if r["skip_lost"] > 0),
            "slowest_exact_ms": max((r["exact_ms"] for r in timed), default=None),
            "slowest_greedy_ms": max((r["greedy_ms"] for r in timed), default=None),
        },
        "timing_runs": runs,
    }


# --------------------------------------------------------------------------- 2. trip sweep


def first_fit(method, weights, values, capacity, timeout=None, planner=True):
    """The control loader: no sorting and no DP. Orders in shipment order, each one if it fits."""
    subset, used = [], 0
    for item, weight in enumerate(weights, 1):
        if used + weight <= capacity:
            subset.append(item)
            used += weight
    return {"value": used, "subset": subset, "ops": len(weights), "space": None, "buckets": None,
            "aux_bytes": 12 * len(weights)}


class Memo:
    """Solve each (method, orders, payload) once. Planner values equal the weights, so they add nothing."""

    def __init__(self, solve):
        self.solve, self.lock, self.results = solve, threading.Lock(), {}

    def __call__(self, method, weights, values, capacity, timeout=60, planner=True):
        key = (method, tuple(weights), capacity, planner)
        with self.lock:
            found = self.results.get(key)
        if found is None:
            found = self.solve(method, weights, values, capacity, timeout=timeout, planner=planner)
            with self.lock:
                self.results[key] = found
        return found


def catalog_fingerprint(wines):
    return wd.digest([list(row) for row in wines])[:16]


def model_id():
    """Everything besides the catalog that decides a sweep's numbers: trucks, prices, order rule."""
    return "model-" + wd.digest(wd.vehicle_config(), str(cfg.FUEL_PER_GALLON), cfg.SEED,
                                str(cfg.SPARKLING_SHARE), cfg.KG_PER_CASE, cfg.ORDER_CASES,
                                cfg.GENERATOR_VERSION, cfg.DISPATCH_ORDER)[:12]


def mix_payload(mix):
    return sum(cfg.VEHICLE[key].payload_kg * mix[key] for key in mix)


def sweep_size(cases, miles, wines, solve):
    """One shipment size at every distance, loaded all three ways.

    Returns the size's row, its floor mix per distance, the scenarios where a loader left the
    floor, and the counted work of the exact and greedy loaders.
    """
    memo = Memo(solve)   # distances share the order pool, so they share most solver calls
    row, mixes, exceptions, work = None, [], [], Counter()
    for distance in miles:
        scenario = wd.build_scenario(cases, distance, wines)
        if row is None:
            row = [cases, scenario.shipment_kg, len(scenario.orders)]
        plans = {}
        for name, loader in LOADERS.items():
            if loader["method"] is None:
                plans[name] = wd.plan_method(scenario, CONTROL_RUNS_AS, solve=first_fit)
            else:
                plans[name] = wd.plan_method(scenario, loader["method"], solve=memo)
                work[name + "_ops"] += plans[name]["accounting"]["end_to_end_ops"]
                work[name + "_calls"] += plans[name]["accounting"]["solver_calls"]
        search = next((p["search"] for p in plans.values() if p["search"]), None)
        floor = search["lower_bound_cents"] if search else None
        mix = search["lower_bound_mix"] if search else None
        slack = mix_payload(mix) - scenario.shipment_kg if mix else None
        row += [floor, slack]
        mixes.append(mix)
        loaders = {}
        for name, plan in plans.items():
            if plan["plan"]:
                loaders[name] = {"cost_cents": plan["plan"]["cost_cents"], "counts": plan["plan"]["counts"],
                                 "status": plan["status"]}
            else:
                loaders[name] = {"cost_cents": None, "counts": None, "status": "error", "error": plan["error"]}
        if any(l["cost_cents"] != floor or l["status"] in ("limit", "error") for l in loaders.values()):
            exceptions.append({"cases": cases, "miles": distance, "kg": scenario.shipment_kg,
                               "floor_cents": floor, "floor_mix": mix, "slack_kg": slack, "loaders": loaders})
    return row, mixes, exceptions, work


def verify_classes(pairs, wines, solve, workers):
    """Run all five methods where it matters: do 1a, 1b, 1c agree on cost, and do 2a and 2b?

    The sweep itself runs one exact and one greedy method. This re-plans the given
    (cases, miles) scenarios with every method and reports any scenario where a class splits.
    """
    by_size = {}
    for cases, distance in pairs:
        by_size.setdefault(cases, []).append(distance)

    def check(cases):
        memo, found = Memo(solve), []
        for distance in by_size[cases]:
            scenario = wd.build_scenario(cases, distance, wines)
            costs = {}
            for method in cfg.METHODS:
                plan = wd.plan_method(scenario, method, solve=memo)["plan"]
                costs[method] = plan["cost_cents"] if plan else None
            if len({costs[m] for m in cfg.EXACT_METHODS}) > 1 or len({costs[m] for m in GREEDY_METHODS}) > 1:
                found.append({"cases": cases, "miles": distance, "costs": costs})
        return found

    with ThreadPoolExecutor(max_workers=workers) as pool:
        disagreements = [d for found in pool.map(check, sorted(by_size)) for d in found]
    return {"scenarios": len(pairs), "methods": list(cfg.METHODS), "agree": not disagreements,
            "disagreements": disagreements}


def run_trip_sweep(sizes, miles=SWEEP_MILES, wines=None, solve=run_method, workers=None,
                   verify_every=250, timing_runs=TIMING_RUNS, progress=None):
    """Plan every size at every distance with each loader. Returns the sweep record that is saved."""
    sizes = sorted(set(sizes))
    miles = [wd.parse_miles(m) for m in miles]
    wines = WineCatalog().wines() if wines is None else wines
    workers = workers or os.cpu_count() or 4
    started = time.monotonic()

    rows, exceptions, work = [], [], Counter()
    steps = {distance: [] for distance in miles}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = pool.map(lambda cases: sweep_size(cases, miles, wines, solve), sizes)
        for done, (row, mixes, odd, counted) in enumerate(results, 1):
            rows.append(row)
            exceptions += odd
            work.update(counted)
            for i, distance in enumerate(miles):
                floor, mix = row[3 + 2 * i], mixes[i]
                if mix and (not steps[distance] or steps[distance][-1][1] != floor):
                    steps[distance].append([row[0], floor, mix["small"], mix["large"], mix["semi"]])
            if progress and (done % 100 == 0 or done == len(sizes)):
                progress(f"  {done:,} of {len(sizes):,} sizes, {time.monotonic() - started:,.0f} s, "
                         f"{count(len(exceptions), 'shipment')} off the lowest cost so far")

    # All five methods on every scenario where a loader left the floor, plus a regular sample.
    pairs = {(e["cases"], e["miles"]) for e in exceptions}
    if verify_every:
        pairs |= {(cases, distance) for cases in sizes[::verify_every] for distance in miles}
    if progress and pairs:
        progress(f"  re-planning {len(pairs)} scenarios with all five methods")
    verify = verify_classes(sorted(pairs), wines, solve, workers) if pairs else None

    # One solver call on the largest truck load of the sweep, timed on a quiet machine.
    timing = None
    if timing_runs:
        orders = wd.build_scenario(sizes[-1], miles[0], wines).orders
        weights, payload = [o.kg for o in orders], cfg.VEHICLE["semi"].payload_kg
        timing = {"cases": sizes[-1], "orders": len(orders), "payload_kg": payload, "runs": timing_runs,
                  "exact_ms": median_ms(LOADERS["exact"]["method"], weights, weights, payload, True, timing_runs, solve),
                  "greedy_ms": median_ms(LOADERS["greedy"]["method"], weights, weights, payload, True, timing_runs, solve)}

    counts = Counter(wine_category(row[1]) for row in wines)
    return {
        "version": SWEEP_VERSION, "generated": date.today().isoformat(), "model": model_id(),
        "catalog": {"fingerprint": catalog_fingerprint(wines), "wines": len(wines),
                    "still": counts["still"], "sparkling": counts["sparkling"]},
        "miles": miles,
        "loaders": {name: loader["method"] or "first-fit in shipment order" for name, loader in LOADERS.items()},
        "columns": ["cases", "kg", "orders"] + [f"{field}@{d}mi" for d in miles for field in ("floor_cents", "slack_kg")],
        "rows": rows, "exceptions": exceptions, "steps": steps, "verify": verify, "timing": timing,
        "work": {"elapsed_s": round(time.monotonic() - started), "workers": workers,
                 **{name: {"ops": work[name + "_ops"], "solver_calls": work[name + "_calls"]}
                    for name in ("exact", "greedy")}},
    }


def load_sweep(path=SWEEP_FILE):
    """The saved trip sweep, or None when it has not been run (or is from another format)."""
    try:
        sweep = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None
    return sweep if isinstance(sweep, dict) and sweep.get("version") == SWEEP_VERSION else None


def sweep_is_current(sweep, wines):
    """True when the sweep was made from this catalog and this model configuration."""
    return sweep["model"] == model_id() and sweep["catalog"]["fingerprint"] == catalog_fingerprint(wines)


def scenarios_of(sweep):
    """Every swept scenario. A loader missing from the exceptions paid exactly the floor."""
    odd = {(e["cases"], e["miles"]): e for e in sweep["exceptions"]}
    for row in sweep["rows"]:
        cases, kg, orders = row[:3]
        for i, distance in enumerate(sweep["miles"]):
            floor, slack = row[3 + 2 * i], row[4 + 2 * i]
            detail = odd.get((cases, distance))
            costs = {name: detail["loaders"][name]["cost_cents"] if detail else floor for name in LOADERS}
            yield {"cases": cases, "kg": kg, "orders": orders, "miles": distance, "floor": floor,
                   "slack": slack, "costs": costs, "detail": detail}


def head_to_head(scenarios, a, b):
    """How loader a did against loader b over the scenarios both completed."""
    cheaper = [s for s in scenarios if s["costs"][a] < s["costs"][b]]
    dearer = [s for s in scenarios if s["costs"][a] > s["costs"][b]]
    saved = sum(s["costs"][b] - s["costs"][a] for s in cheaper)
    lost = sum(s["costs"][a] - s["costs"][b] for s in dearer)
    gaps = [s["costs"][b] - s["costs"][a] for s in cheaper]
    return {"cheaper": len(cheaper), "dearer": len(dearer), "same": len(scenarios) - len(cheaper) - len(dearer),
            "saved_cents": saved, "lost_cents": lost, "net_cents": saved - lost,
            "sizes_cheaper": len({s["cases"] for s in cheaper}), "sizes_dearer": len({s["cases"] for s in dearer}),
            "smallest_gap_cents": min(gaps, default=None), "largest_gap_cents": max(gaps, default=None)}


def summarize_trips(sweep):
    """Question 2 from a saved sweep: what each loader paid against the floor, and where they differ."""
    everything = list(scenarios_of(sweep))
    scenarios = [s for s in everything if s["floor"] is not None and all(c is not None for c in s["costs"].values())]
    sizes = [row[0] for row in sweep["rows"]]

    loaders = {}
    for name, loader in LOADERS.items():
        above = [s["costs"][name] - s["floor"] for s in scenarios if s["costs"][name] != s["floor"]]
        loaders[name] = {
            "label": loader["label"], "method": loader["method"], "note": loader["note"],
            "at_floor": len(scenarios) - len(above), "above": len(above), "above_cents": sum(above),
            "total_cents": sum(s["costs"][name] for s in scenarios),
        }

    bands = []
    for low, high in SLACK_BANDS:
        inside = [s for s in scenarios if s["slack"] >= low and (high is None or s["slack"] < high)]
        bands.append({"from": low, "to": high, "scenarios": len(inside),
                      "above": {name: sum(1 for s in inside if s["costs"][name] != s["floor"]) for name in LOADERS}})

    # How little room was left wherever exact and greedy disagreed, and how common that little room is.
    split = [s for s in scenarios if s["costs"]["exact"] != s["costs"]["greedy"]]
    tight = None
    if split:
        limit = max(s["slack"] for s in split)
        tight = {"slack_kg": limit, "scenarios": sum(1 for s in scenarios if s["slack"] <= limit),
                 "differ": len(split)}

    by_miles = []
    for distance in sweep["miles"]:
        at = [s for s in scenarios if s["miles"] == distance]
        by_miles.append({"miles": distance, "scenarios": len(at), "floor_cents": sum(s["floor"] for s in at),
                         **{name + "_above_cents": sum(s["costs"][name] - s["floor"] for s in at) for name in LOADERS},
                         **{name + "_above": sum(1 for s in at if s["costs"][name] != s["floor"]) for name in LOADERS}})

    grouped = {}
    for e in sweep["exceptions"]:
        group = grouped.setdefault(e["cases"], {"cases": e["cases"], "kg": e["kg"], "rows": []})
        group["rows"].append({
            "miles": e["miles"], "floor_cents": e["floor_cents"], "floor_mix": e["floor_mix"],
            "slack_kg": e["slack_kg"],
            "loaders": {name: {"cost_cents": l["cost_cents"], "counts": l["counts"], "status": l["status"],
                               "extra_cents": (l["cost_cents"] - e["floor_cents"]
                                               if l["cost_cents"] is not None and e["floor_cents"] is not None else None)}
                        for name, l in e["loaders"].items()}})

    return {
        "generated": sweep["generated"], "catalog": sweep["catalog"], "miles": sweep["miles"],
        "scenarios": len(scenarios), "failed": len(everything) - len(scenarios),
        "limited": sum(1 for e in sweep["exceptions"] for l in e["loaders"].values() if l["status"] == "limit"),
        "sizes": len(sizes), "size_from": min(sizes), "size_to": max(sizes),
        "largest_orders": max(row[2] for row in sweep["rows"]),
        "floor_total_cents": sum(s["floor"] for s in scenarios),
        "loaders": loaders,
        "exact_vs_greedy": head_to_head(scenarios, "exact", "greedy"),
        "exact_vs_control": head_to_head(scenarios, "exact", "control"),
        "greedy_vs_control": head_to_head(scenarios, "greedy", "control"),
        "bands": bands, "tight": tight, "by_miles": by_miles, "steps": sweep["steps"],
        "exceptions": [grouped[cases] for cases in sorted(grouped)],
        "verify": sweep["verify"], "timing": sweep["timing"], "work": sweep["work"],
    }


# --------------------------------------------------------------------------- the verdict


def loading_answer(revenue):
    t = revenue["total"]
    if not t["trucks"]:
        return None
    if t["lost"] == 0:
        answer = (f"Not on these trucks. Greedy matched the optimal load on all {t['trucks']}, so the exact "
                  f"method earned nothing extra here.")
    else:
        answer = (f"Yes. Across the {t['trucks']} benchmark trucks the optimal load is worth {usd(t['lost'])} more "
                  f"than the project's greedy load ({t['lost_pct']}% of {usd(t['optimal_value'])}), and it is ahead "
                  f"on {t['ahead']} of {t['trucks']}.")
    if t["lost"] == 0:
        detail = "No load is worth more than the optimal one, so greedy can only tie it, and on these trucks it did."
    elif t["skip_lost"] == 0:
        detail = ("That gap comes from the graded greedy stopping at the first order that does not fit. A greedy "
                  "that skips that order and keeps going matches the optimal load on every truck.")
    else:
        detail = (f"Part of that gap is the graded greedy stopping at the first order that does not fit. Against a "
                  f"greedy that skips that order and keeps going, the optimal load is still worth "
                  f"{usd(t['skip_lost'])} more ({t['skip_lost_pct']}%) and is ahead on {t['skip_ahead']} of "
                  f"{t['trucks']} trucks. It can never be behind: no load is worth more than the optimal one.")
    return {"question": "When a truck cannot take every order, does the optimal load earn more?",
            "answer": answer, "detail": detail}


def trips_answers(trips):
    """Two answers from the sweep: what exact loading saved, and whether the trips need it at all."""
    duel, n = trips["exact_vs_greedy"], trips["scenarios"]
    exact, greedy, control = (trips["loaders"][name] for name in ("exact", "greedy", "control"))
    span = (f"{count(n, 'shipment')} ({trips['size_from']:,} to {trips['size_to']:,} cases at "
            f"{join_words([f'{Decimal(d):,}' for d in trips['miles']])} miles)")

    differ = duel["cheaper"] + duel["dearer"]
    often = "Rarely" if differ * 20 < n else "Sometimes" if differ * 2 < n else "Often"
    if duel["cheaper"] and not duel["dearer"]:
        answer = (f"{often}, and only in exact loading's favor. Over {span}, exact and greedy loading paid the same "
                  f"in {duel['same']:,}. Greedy paid more in {duel['cheaper']:,} ({share(duel['cheaper'], n)}), "
                  f"{wd.dollars(duel['saved_cents'])} in total, and exact loading never paid more.")
    elif duel["cheaper"] or duel["dearer"]:
        net = duel["net_cents"]
        answer = (f"{often}, and in both directions. Over {span}, exact and greedy loading paid the same in "
                  f"{duel['same']:,}. Exact was cheaper in {duel['cheaper']:,} "
                  f"({wd.dollars(duel['saved_cents'])}) and dearer in {duel['dearer']:,} "
                  f"({wd.dollars(duel['lost_cents'])}), a net "
                  f"{'saving' if net >= 0 else 'loss'} of {wd.dollars(abs(net))} for exact loading.")
    else:
        answer = (f"No. Over {span}, exact and greedy loading paid exactly the same every time.")
    if exact["above"] == 0:
        detail = (f"Exact loading shipped at the lowest possible cost in every one of them: its bill equals the "
                  f"cheapest truck mix that can hold the shipment. Greedy's total is "
                  f"{wd.dollars(greedy['above_cents'])} above that and the no-algorithm control's is "
                  f"{wd.dollars(control['above_cents'])} above it, on {wd.dollars(trips['floor_total_cents'])} "
                  f"of deliveries.")
    else:
        detail = (f"Against the lowest possible cost, exact loading paid {wd.dollars(exact['above_cents'])} more in "
                  f"{exact['above']:,} shipments, greedy {wd.dollars(greedy['above_cents'])} in {greedy['above']:,} "
                  f"and the no-algorithm control {wd.dollars(control['above_cents'])} in {control['above']:,}, on "
                  f"{wd.dollars(trips['floor_total_cents'])} of deliveries.")
    saved = {"question": "When every order has to ship, does the loading method change the delivery bill?",
             "answer": answer, "detail": detail}

    tight = trips["tight"]
    if tight is None:
        need = {"answer": ("Not in this sweep. The number and size of trucks set the cost, and any loader filled "
                           "them: the knapsack changed nothing on the trips."),
                "detail": (f"The no-algorithm control reached the lowest possible cost in "
                           f"{control['at_floor']:,} of {n:,} shipments.")}
    else:
        detail = (f"Even with no algorithm at all, loading orders as they come reached the lowest possible cost in "
                  f"{control['at_floor']:,} of {n:,} shipments ({share(control['at_floor'], n, 1)}).")
        if control["at_floor"] * 2 > n:
            detail += " So most of these shipments did not need a knapsack."
        if exact["above"] == 0:
            detail += " Exact loading is the one that did not miss on the tight ones."
        need = {"answer": (f"Only for tight shipments. The truck mix sets the cost, and exact and greedy loading "
                           f"never differed when the cheapest mix had more than {tight['slack_kg']:,} kg of payload "
                           f"to spare. At or below that margin they differed in {tight['differ']:,} of "
                           f"{tight['scenarios']:,} shipments."),
                "detail": detail}
    need["question"] = "Do the delivery trips need the knapsack at all?"
    return saved, need


def compute_answer(revenue, trips):
    t = revenue["total"]
    parts = []
    if t["slowest_exact_ms"] is not None:
        parts.append(f"The slowest exact solver call on the benchmark trucks took {t['slowest_exact_ms']:,.0f} ms on "
                     f"this machine, against {t['slowest_greedy_ms']:,.0f} ms for greedy; both include starting "
                     f"the program.")
    timing = trips and trips["timing"]
    if timing:
        parts.append(f"On the largest truck load of the trip sweep ({timing['orders']} orders onto a "
                     f"{timing['payload_kg']:,} kg semi) the exact call took {timing['exact_ms']:,.0f} ms and greedy "
                     f"{timing['greedy_ms']:,.0f} ms.")
    if not parts:
        return None
    work = trips and trips["work"]
    slowest = max(ms for ms in (t["slowest_exact_ms"], timing and timing["exact_ms"]) if ms)
    per_truck = "a fraction of a second" if slowest < 1000 else f"at most {slowest / 1000:,.1f} seconds"
    detail = (f"Greedy does far less counted work, and that is real. At this scale it comes to {per_truck} per "
              f"truck.")
    if work and work["greedy"]["ops"]:
        detail = (f"Greedy does far less counted work: over the whole trip sweep it counted "
                  f"{work['greedy']['ops']:,} basic operations against {work['exact']['ops']:,} for exact loading, "
                  f"about {work['exact']['ops'] / work['greedy']['ops']:,.0f} times fewer. That saving is real, but "
                  f"at this scale it comes to {per_truck} per truck.")
    return {"question": "What does the exact method cost in computing?", "answer": " ".join(parts), "detail": detail}


def cards(revenue, trips):
    """The three headline figures: dollars on the truck, dollars on the road, time at the keyboard."""
    t = revenue["total"]
    load = {"label": "Loading a full truck", "big": f"+{usd(t['lost'])}" if t["lost"] else "No gain",
            "note": (f"Optimal over the project's greedy on {count(t['trucks'], 'benchmark truck')} "
                     f"({t['lost_pct']}%). +{usd(t['skip_lost'])} over a greedy that skips an order that "
                     f"does not fit.")}
    if trips:
        duel = trips["exact_vs_greedy"]
        if not duel["cheaper"] and not duel["dearer"]:
            big = "Same bill"
        elif not duel["dearer"]:
            big = f"{wd.dollars(duel['saved_cents'])} less"
        else:
            big = f"{wd.dollars(abs(duel['net_cents']))} {'less' if duel['net_cents'] >= 0 else 'more'}"
        road = {"label": "Shipping every order", "big": big,
                "note": (f"Exact against greedy loading over {count(trips['scenarios'], 'shipment')}: the same "
                         f"bill in {duel['same']:,}, lower in {duel['cheaper']:,}, higher in {duel['dearer']:,}.")}
    else:
        road = {"label": "Shipping every order", "big": "Not measured yet",
                "note": f"Run the trip sweep once: {SWEEP_COMMAND}"}
    timing = trips and trips["timing"]
    if timing and timing["exact_ms"] > (t["slowest_exact_ms"] or 0):
        compute = {"label": "Extra computing", "big": f"{timing['exact_ms']:,.0f} ms",
                   "note": (f"Slowest exact solver call measured: {timing['orders']} orders onto a semi, program "
                            f"start included. Greedy took {timing['greedy_ms']:,.0f} ms.")}
    elif t["slowest_exact_ms"] is not None:
        compute = {"label": "Extra computing", "big": f"{t['slowest_exact_ms']:,.0f} ms",
                   "note": (f"Slowest exact solver call on the benchmark trucks, program start included. Greedy "
                            f"took {t['slowest_greedy_ms']:,.0f} ms.")}
    else:
        compute = {"label": "Extra computing", "big": "Not timed", "note": "Solver calls were not timed in this run."}
    return [load, road, compute]


def sweep_line(trips):
    """One sentence of sweep context for the planner's step 3."""
    duel = trips["exact_vs_greedy"]
    return (f"In the trip sweep, exact and greedy loading paid the same in {duel['same']:,} of "
            f"{trips['scenarios']:,} shipments; exact was cheaper in {duel['cheaper']:,} and dearer in "
            f"{duel['dearer']:,}.")


def verdict(revenue, trips):
    """The page's conclusion, written from the numbers: a headline and one answer per question."""
    answers = [loading_answer(revenue)]
    lost = revenue["total"]["lost"]
    duel = trips["exact_vs_greedy"] if trips else None
    if trips:
        answers += trips_answers(trips)
    if duel and duel["dearer"]:
        headline = ("The exact method earned more on the trucks, but it did not always ship cheaper." if lost else
                    "The exact method did not always ship cheaper than greedy.")
        summary = (f"On the trips it was cheaper than greedy in {count(duel['cheaper'], 'shipment')} and dearer in "
                   f"{duel['dearer']:,}." + (f" On the benchmark trucks it was ahead by {usd(lost)}." if lost else ""))
    elif lost or (duel and duel["cheaper"]):
        headline = ("In every test, the exact method cost the same as greedy or less. It never cost more." if trips
                    else "On the benchmark trucks the optimal load is worth more than the greedy load.")
        where = (["choosing which orders go on a truck that cannot take them all"] if lost else []) + \
                (["packing a shipment that only just fits its cheapest truck mix"] if duel and duel["cheaper"] else [])
        summary = f"It pays where space is short: {' and '.join(where)}."
        if duel and not duel["cheaper"]:
            summary += " On the delivery trips the two cost the same in every shipment measured."
        elif duel and not lost:
            summary += " On the benchmark trucks greedy matched the optimal load."
        elif duel:
            summary += " Everywhere else the two tie."
    else:
        headline = ("In these tests the exact method and greedy cost the same." if trips else
                    "On the benchmark trucks greedy matched the optimal load.")
        summary = ("Neither the benchmark trucks nor the trip sweep found a case where the choice changed the money."
                   if trips else "")
    if not trips:
        summary = (summary + " The trip sweep has not been run, so the delivery trips are not part of this "
                             "conclusion yet.").strip()
    answers.append(compute_answer(revenue, trips))
    return {"headline": headline, "summary": summary, "cards": cards(revenue, trips),
            "answers": [a for a in answers if a], "limits": limits(revenue, trips),
            "sweep_line": sweep_line(trips) if trips else None}


def limits(revenue, trips):
    """What the evidence does not show, stated next to the conclusion."""
    notes = [
        "The dollars are modeled. Bottle prices are real; order sizes, the wholesale share, delivery cost per km "
        "and every truck figure are simulation parameters, not quotes.",
        "The benchmark greedy is the assignment's: best value per unit of weight first, stopping at the first order "
        "that does not fit. The skip-and-continue greedy is a control computed in Python (wine_evidence.py), not "
        "one of the five graded methods.",
    ]
    if trips:
        notes += [
            f"The sweep covers every shipment size from {trips['size_from']:,} to {trips['size_to']:,} cases once per "
            f"distance. That is a census of sizes, not a forecast: a real winery ships some sizes far more often "
            f"than others, so the share of shipments where the loader matters will differ.",
            "Each size has one generated order pool (seed 42). Other pools would move the tight cases to other "
            "sizes.",
            "Filling one truck exactly is not a guarantee for several trucks. Exact loading reached the lowest "
            "possible cost in every shipment measured here; nothing proves it always will.",
        ]
    if trips and trips["verify"]:
        v = trips["verify"]
        notes.append(
            f"The sweep runs 1b for exact loading and 2a for greedy. All five methods were re-run on "
            f"{count(v['scenarios'], 'scenario')} (every one where a loader missed the lowest cost, plus a regular "
            f"sample): " + ("1a, 1b and 1c agreed on cost in all of them, and so did 2a and 2b." if v["agree"] else
                            f"the methods of a class disagreed in {len(v['disagreements'])} of them, so read "
                            f"'exact' and 'greedy' as 1b and 2a only."))
    return notes


def load_season(path=SEASON_FILE):
    """The saved biweekly season (wine_biweekly.py season), summarised for the page, or None."""
    try:
        saved = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(saved, dict) or saved.get("version") != 1 or not saved.get("runs"):
        return None
    runs, total = saved["runs"], saved["total_exact"]
    try:
        from wine_biweekly import current_season_fingerprint
        current = saved.get("fingerprint") == current_season_fingerprint()
    except Exception:
        current = None   # no catalog here to compare with
    return {
        "generated": saved["generated"], "current": current, "capacity": saved["capacity"],
        "orders_per_run": saved["orders_per_run"], "solver": saved.get("solver", "python"),
        "runs": [{k: r[k] for k in ("week", "n", "demand_kg", "exact", "greedy", "skip", "lost",
                                    "skip_lost", "due_late_pool")} for r in runs],
        "total_exact": total, "total_lost": saved["total_lost"],
        "total_skip_lost": saved["total_skip_lost"],
        "lost_pct": share(saved["total_lost"], total), "skip_lost_pct": share(saved["total_skip_lost"], total),
        "ahead": sum(1 for r in runs if r["lost"] > 0),
        "skip_ahead": sum(1 for r in runs if r["skip_lost"] > 0),
        "worst": max(runs, key=lambda r: r["lost"])["week"],
    }


def order_weight_range(catalog=None, sizes=range(100, 3001, 100)):
    """Lightest and heaviest order the generator makes, measured over a spread of shipment sizes.

    Formats vary the packed kg a lot (a few half-bottles to a keg), so this is measured rather
    than worked out from cases × kg per case. Falls back to that rule without a catalog.
    """
    try:
        wines = (catalog or WineCatalog()).wines()
        weights = [o.kg for n in sizes for o in wd.generate_orders(n, wines)]
        return [min(weights), max(weights)]
    except (CatalogUnavailable, wd.PlannerError, ValueError):
        low, high = cfg.ORDER_CASES
        return [low * min(cfg.KG_PER_CASE.values()), high * max(cfg.KG_PER_CASE.values())]


def build_evidence(cases, runs=TIMING_RUNS, sweep_path=SWEEP_FILE, catalog=None, solve=run_method):
    """Everything the cost-case view shows, from the analysed benchmark cases and the saved sweep."""
    revenue = revenue_evidence(cases, runs, solve)
    sweep = load_sweep(sweep_path)
    trips = summarize_trips(sweep) if sweep else None
    if trips:
        try:
            trips["current"] = sweep_is_current(sweep, (catalog or WineCatalog()).wines())
        except CatalogUnavailable:
            trips["current"] = None   # no catalog here to compare with
    order_kg = order_weight_range(catalog)
    return {"revenue": revenue, "trips": trips, "verdict": verdict(revenue, trips),
            "sweep_command": SWEEP_COMMAND, "model": {"order_kg": order_kg},
            "season": load_season(), "season_command": SEASON_COMMAND}


# --------------------------------------------------------------------------- command line


def print_evidence(evidence):
    v, revenue, trips = evidence["verdict"], evidence["revenue"], evidence["trips"]
    print(f"\n{v['headline']}\n{v['summary']}")

    print("\n1. One truck, more orders than room (p20-p24, dollars)\n")
    print(f"  {'Case':<6}{'Optimal':>10}{'Greedy':>10}{'Left':>9}{'Skip greedy':>13}{'Left':>9}"
          f"{'Exact call':>13}{'Greedy call':>13}")
    for r in revenue["cases"]:
        ms = (f"{r['exact_ms']:>10.0f} ms{r['greedy_ms']:>10.0f} ms" if r["exact_ms"] is not None
              else f"{'not timed':>13}{'':>13}")
        print(f"  {r['id']:<6}{usd(r['optimal_value']):>10}{usd(r['greedy_value']):>10}{usd(r['lost']):>9}"
              f"{usd(r['skip_value']):>13}{usd(r['skip_lost']):>9}{ms}")
    t = revenue["total"]
    print(f"  {'total':<6}{usd(t['optimal_value']):>10}{'':>10}{usd(t['lost']):>9}{'':>13}{usd(t['skip_lost']):>9}")

    print("\n2. Every order ships (dispatch planner step 3, kilograms)\n")
    if not trips:
        print(f"  The trip sweep has not been run. Run it once with: {evidence['sweep_command']}")
    else:
        print(f"  {trips['scenarios']:,} shipments: {trips['size_from']:,} to {trips['size_to']:,} cases at "
              f"{', '.join(trips['miles'])} miles (run {trips['generated']})\n")
        print(f"  {'Loader':<16}{'At the lowest cost':>20}{'Paid more in':>14}{'Extra paid':>14}{'Total':>18}")
        for loader in trips["loaders"].values():
            print(f"  {loader['label']:<16}{loader['at_floor']:>20,}{loader['above']:>14,}"
                  f"{wd.dollars(loader['above_cents']):>14}{wd.dollars(loader['total_cents']):>18}")
        print(f"\n  {'Payload to spare':<20}{'Shipments':>10}{'Exact off':>11}{'Greedy off':>12}{'Control off':>13}")
        for band in trips["bands"]:
            label = f"{band['from']}+ kg" if band["to"] is None else f"{band['from']}-{band['to']} kg"
            print(f"  {label:<20}{band['scenarios']:>10,}{band['above']['exact']:>11,}"
                  f"{band['above']['greedy']:>12,}{band['above']['control']:>13,}")
        if trips["current"] is False:
            print("\n  Note: this sweep was made with another catalog or model configuration. Run it again.")

    season = evidence.get("season")
    print("\n3. A season of biweekly trucks (26 runs, the dollar-valued knapsack with late penalties)\n")
    if not season:
        print(f"  Not run yet. Run it once with: {evidence['season_command']}")
    else:
        print(f"  {len(season['runs'])} runs, {season['capacity']:,} kg truck, {season['orders_per_run']}+ orders "
              f"each (run {season['generated']}, solved with {season['solver']})")
        print(f"  Optimal loads total        {usd(season['total_exact'])}")
        print(f"  Left by the project greedy {usd(season['total_lost'])} ({season['lost_pct']}), "
              f"ahead in {season['ahead']} of {len(season['runs'])} runs")
        print(f"  Left by a skipping greedy  {usd(season['total_skip_lost'])} ({season['skip_lost_pct']})")
        if season["current"] is False:
            print(f"  Note: made with another catalog or format mix. Run again: {evidence['season_command']}")

    print()
    for a in v["answers"]:
        print(f"  {a['question']}\n    {a['answer']}\n    {a['detail']}\n")
    print("  What this does not show:")
    for note in v["limits"]:
        print(f"    - {note}")


def main(argv=None):
    parser = argparse.ArgumentParser(description="The cost case: is the exact knapsack worth running?")
    parser.add_argument("--sweep", action="store_true", help="run the trip sweep and write its JSON file")
    parser.add_argument("--from", dest="start", type=int, default=1, help="smallest shipment, in cases")
    parser.add_argument("--to", type=int, default=cfg.LIMITS["max_cases"], help="largest shipment, in cases")
    parser.add_argument("--step", type=int, default=1, help="cases between shipment sizes")
    parser.add_argument("--miles", default=",".join(SWEEP_MILES), help="one-way distances, comma separated")
    parser.add_argument("--out", default=str(SWEEP_FILE), help="where --sweep writes its results")
    parser.add_argument("--no-timing", action="store_true", help="skip the solver timings")
    args = parser.parse_args(argv)

    if args.sweep:
        if args.start < 1 or args.to < args.start or args.step < 1:
            sys.exit("--from, --to and --step must describe at least one shipment size.")
        try:
            wines = WineCatalog().wines()
        except CatalogUnavailable as error:
            sys.exit(f"The trip sweep needs the wine catalog: {error}.\n"
                     f"Build it once with: {WineCatalog().status()['command']}")
        sizes = range(args.start, args.to + 1, args.step)
        miles = [m for m in args.miles.split(",") if m.strip()]
        print(f"Trip sweep: {len(sizes):,} shipment sizes at {len(miles)} distances, three loaders each. "
              f"The full sweep takes about 25 minutes ...", flush=True)
        try:
            sweep = run_trip_sweep(sizes, miles, wines, timing_runs=0 if args.no_timing else TIMING_RUNS,
                                   progress=lambda text: print(text, flush=True))
        except (wd.PlannerError, SolverError) as error:
            sys.exit(f"The trip sweep stopped: {error}")
        out = Path(args.out)
        out.parent.mkdir(exist_ok=True)
        out.write_text(json.dumps(sweep, separators=(",", ":")))
        print(f"Wrote {out}")

    from wine_signature import analyse_all
    cases, _ = analyse_all()
    print_evidence(build_evidence(cases, runs=0 if args.no_timing else TIMING_RUNS,
                                  sweep_path=Path(args.out)))


if __name__ == "__main__":
    main()
