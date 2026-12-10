#!/usr/bin/env python3
"""Edge cases for the truck planner: shipments where one algorithm edges out another.

    python3 signature/wine_edges.py --miles 100           scan one distance (cached)
    python3 signature/wine_edges.py --miles 100 --fresh   scan again even if the cache matches

For one one-way distance D the scan looks at every shipment size N in EDGE_SCAN["cases"]:

  1. Floor, no solver. Generate N's orders and find the cheapest truck mix whose combined
     payload covers them: the cost floor every plan in the planner starts from. By default every
     size goes on to step 2; a numeric EDGE_SCAN["spare_kg"] skips floors with more spare payload
     (a shortcut the tests use; the record then counts what was skipped).
  2. Check. Each shipment is loaded onto its floor mix, largest vehicle first, once by
     the exact method (1b) and once by greedy (2a), with ./p3. When one of them ships every order
     and the other leaves orders behind, the shipment is an edge case.
  3. Plan. Each edge case is planned in full by all five methods, exactly as on the results page,
     and the losing method's load on the floor trucks is kept, so the page can show what it left
     on the dock and which vehicle it had to add.

Results go to output/edge_cases.json, keyed by distance and tied to a fingerprint of the
catalog, the order rule, the fleet and these scan settings, so a changed model rescans.

Written with AI assistance as part of the signature extension (see README).
"""
import argparse
import json
import sys
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path

import wine_dispatch as wd
import wine_dispatch_config as cfg
import wine_formats as formats
from wine_signature import ROOT, run_method
from wine_sources import CatalogUnavailable, WineCatalog

CACHE = ROOT / "output" / "edge_cases.json"
SCAN_VERSION = 2   # bump when the scan or its record changes


def fingerprint(wines, settings=cfg.EDGE_SCAN):
    """What a saved scan depends on: catalog, order rule, fleet, fuel and the scan settings."""
    scan = {k: v for k, v in settings.items() if k not in ("workers", "precompute_miles")}
    generation = {"seed": cfg.SEED, "share": str(cfg.SPARKLING_SHARE), "sizes": cfg.ORDER_CASES,
                  "version": cfg.GENERATOR_VERSION, "formats": formats.load_share(),
                  "late_rate": formats.LATE_RATE}
    return wd.digest([list(row) for row in wines], generation, wd.vehicle_config(),
                     str(cfg.FUEL_PER_GALLON), cfg.DISPATCH_ORDER, scan, SCAN_VERSION)[:16]


# Shipment weights do not depend on the distance, so one pass serves every distance scanned.
_WEIGHTS = {}
_WEIGHTS_LOCK = threading.Lock()


def shipment_weights(wines, cases):
    """{N: total kg} for every N in the range, generated once per catalog."""
    key = (wd.digest([list(row) for row in wines])[:16], tuple(cases))
    with _WEIGHTS_LOCK:
        if key not in _WEIGHTS:
            low, high = cases
            _WEIGHTS[key] = {n: sum(o.kg for o in wd.generate_orders(n, wines)) for n in range(low, high + 1)}
        return _WEIGHTS[key]


def payload_of(counts):
    return wd.mix_payload(counts)


def screen(miles, wines, settings=cfg.EDGE_SCAN):
    """Every N with its floor mix and spare payload; the tight ones are checked further."""
    miles = wd.parse_miles(miles)
    costs = {v.key: wd.dispatch_cost(v, miles)["cents"] for v in cfg.VEHICLES}
    rows = []
    for n, kg in shipment_weights(wines, settings["cases"]).items():
        floor = wd.cheapest_mix(kg, costs)
        mix = wd.mix_of(floor)
        rows.append({"cases": n, "kg": kg, "mix": mix, "cost_cents": floor[0], "spare_kg": payload_of(mix) - kg})
    return miles, costs, rows


def trace(run, counts):
    """A method's loads on a mix, in dispatch order, with whatever it could not place."""
    trips, left = run.fill(counts)
    return {"method": run.method, "trips": [slim_trip(t) for t in trips], "left_ids": [o.id for o in left],
            "left_kg": sum(o.kg for o in left), "left_orders": len(left),
            "ops": sum(t["ops"] for t in trips), "cells": sum(t["cells_used"] for t in trips)}


def slim_trip(trip):
    return {key: trip[key] for key in ("vehicle", "order_ids", "orders", "kg", "payload_kg", "utilization",
                                       "cost_cents", "ops", "cells_used")}


def check(scenario, mix, settings, solve, limits):
    """Load the floor mix with the exact and the greedy method. Returns both traces."""
    out = {}
    for side in ("greedy", "exact"):   # greedy first: it is the quick one
        run = wd.MethodRun(scenario, settings[side], solve, limits, time.monotonic)
        out[side] = trace(run, mix)
    return out


def mix_change(winner_counts, loser_counts):
    """How the loser's mix differs from the winner's.

    ("added", vehicle, None): the same vehicles plus one more.
    ("swapped", vehicle, replaced): one of the winner's vehicles traded for another type.
    ("changed", None, None): anything else.
    """
    diff = {key: loser_counts.get(key, 0) - winner_counts.get(key, 0) for key in cfg.VEHICLE_KEYS}
    up = [key for key, d in diff.items() if d > 0]
    down = [key for key, d in diff.items() if d < 0]
    if not down and len(up) == 1 and diff[up[0]] == 1:
        return "added", up[0], None
    if len(up) == 1 and len(down) == 1 and diff[up[0]] == 1 and diff[down[0]] == -1:
        return "swapped", up[0], down[0]
    return "changed", None, None


def summarize_method(r):
    """What the page needs from one method's full plan."""
    a = r["accounting"]
    plan = r["plan"]
    return {"method": r["method"], "name": r["name"], "status": r["status"], "rank": r.get("rank"),
            "proven_cheapest": r["proven_cheapest"],
            "cost_cents": plan["cost_cents"] if plan else None,
            "counts": plan["counts"] if plan else None, "mix": wd.mix_words(plan["counts"]) if plan else None,
            "dispatches": plan["dispatches"] if plan else None,
            "trips": [slim_trip(t) for t in plan["trips"]] if plan else [],
            "solver_ops_all": a["solver_ops_all"], "solver_ops_plan": a["solver_ops_plan"],
            "cells_all": a["cells_all"], "cells_plan": a["cells_plan"], "solver_calls": a["solver_calls"],
            "error": r.get("error")}


def edge_record(scenario, row, traces, travel):
    """One edge case, ready for the page."""
    methods = [summarize_method(r) for r in travel["methods"]]
    exact_side = [m for m in methods if m["method"] in cfg.EXACT_METHODS and m["cost_cents"] is not None]
    greedy_side = [m for m in methods if m["method"] not in cfg.EXACT_METHODS and m["cost_cents"] is not None]
    exact_cost = min((m["cost_cents"] for m in exact_side), default=None)
    greedy_cost = min((m["cost_cents"] for m in greedy_side), default=None)
    winner = "exact" if not traces["exact"]["left_orders"] else "greedy"
    loser = "greedy" if winner == "exact" else "exact"
    pick = lambda side: next(m for m in methods if m["method"] == cfg.EDGE_SCAN[side])  # noqa: E731
    win_plan, lose_plan = pick(winner), pick(loser)
    kind, vehicle, replaced = (mix_change(win_plan["counts"], lose_plan["counts"])
                               if win_plan["counts"] and lose_plan["counts"] else ("changed", None, None))
    extra = None
    if vehicle:
        extra = {"kind": kind, "vehicle": vehicle, "name": cfg.VEHICLE[vehicle].name,
                 "short": cfg.VEHICLE[vehicle].short, "cost_cents": scenario.cost_cents(vehicle),
                 "payload_kg": cfg.VEHICLE[vehicle].payload_kg}
        if replaced:
            extra["replaced"] = {"vehicle": replaced, "short": cfg.VEHICLE[replaced].short,
                                 "cost_cents": scenario.cost_cents(replaced)}
        if kind == "added" and vehicle == "van":
            # The spill fits a van, so it would fit any bigger vehicle; the small box is the next cheapest.
            extra["instead"] = {"vehicle": "small", "short": cfg.VEHICLE["small"].short,
                                "cost_cents": scenario.cost_cents("small"),
                                "saved_cents": scenario.cost_cents("small") - scenario.cost_cents("van")}
    best = travel["best"]
    return {
        "cases": scenario.cases, "orders": len(scenario.orders), "shipment_kg": scenario.shipment_kg,
        "miles": scenario.miles, "scenario_id": scenario.id,
        "floor": {"mix": row["mix"], "words": wd.mix_words(row["mix"]), "cost_cents": row["cost_cents"],
                  "spare_kg": row["spare_kg"], "payload_kg": payload_of(row["mix"])},
        "winner": winner, "winner_method": cfg.EDGE_SCAN[winner], "loser_method": cfg.EDGE_SCAN[loser],
        "traces": traces, "extra": extra,
        "exact_cost_cents": exact_cost, "greedy_cost_cents": greedy_cost,
        "difference_cents": (greedy_cost - exact_cost) if exact_cost is not None and greedy_cost is not None else None,
        "best_method": best["method"] if best else None,
        "methods": methods,
        "order_info": {o.id: [o.kg, o.category] for o in scenario.orders},
    }


def scan(miles, wines, solve=run_method, limits=cfg.LIMITS, settings=cfg.EDGE_SCAN, progress=print):
    """Steps 1-3 for one distance. Returns the scan record (see module docstring)."""
    started = time.monotonic()
    say = progress or (lambda *_: None)
    miles, costs, rows = screen(miles, wines, settings)
    limit = settings.get("spare_kg")
    tight = rows if limit is None else [row for row in rows if row["spare_kg"] <= limit]
    say(f"edges at {miles} mi: loading {len(tight):,} of {len(rows):,} shipment sizes onto their cheapest mix"
        + ("" if limit is None else f" (those with at most {limit:,} kg spare)") + " ...")

    def look(row):
        scenario = wd.build_scenario(row["cases"], miles, wines)
        return row, scenario, check(scenario, row["mix"], settings, solve, limits)

    found, both_fail, failures = [], 0, []
    with ThreadPoolExecutor(max_workers=max(1, settings["workers"])) as pool:
        futures = [pool.submit(look, row) for row in tight]
        for future in futures:
            try:
                row, scenario, traces = future.result()
            except (wd.PlannerError, wd.SolverError) as error:
                failures.append(str(error))
                continue
            exact_ok, greedy_ok = not traces["exact"]["left_orders"], not traces["greedy"]["left_orders"]
            if exact_ok != greedy_ok:
                found.append((row, scenario, traces))
            elif not exact_ok:
                both_fail += 1
    say(f"edges at {miles} mi: {len(found)} edge case(s); planning each with all five methods ...")

    edges = []
    for row, scenario, traces in found:
        travel = wd.travel_planner(scenario, solve, limits)
        edges.append(edge_record(scenario, row, traces, travel))

    dp_edges = [e for e in edges if e["winner"] == "exact"]
    greedy_edges = [e for e in edges if e["winner"] == "greedy"]
    paid = [e["difference_cents"] for e in dp_edges if e["difference_cents"] is not None]
    return {
        "miles": miles, "scanned": len(rows), "range": list(settings["cases"]), "spare_kg": limit,
        "checked": len(tight), "both_filled": len(tight) - len(found) - both_fail - len(failures),
        "both_failed": both_fail, "failures": failures[:5],
        "exact_method": settings["exact"], "greedy_method": settings["greedy"],
        "costs": {key: costs[key] for key in cfg.VEHICLE_KEYS},
        "edges": edges, "dp_edges": len(dp_edges), "greedy_edges": len(greedy_edges),
        "greedy_extra_cents": sum(paid), "largest_spare_in_edge": max((e["floor"]["spare_kg"] for e in edges), default=None),
        "extra_vans": sum(1 for e in dp_edges if e["extra"] and e["extra"]["kind"] == "added"
                          and e["extra"]["vehicle"] == "van"),
        "added": sum(1 for e in dp_edges if e["extra"] and e["extra"]["kind"] == "added"),
        "swapped": sum(1 for e in dp_edges if e["extra"] and e["extra"]["kind"] == "swapped"),
        "seconds": round(time.monotonic() - started, 1),
    }


class EdgeCache:
    """Scans per distance: in memory, on disk (output/edge_cases.json), computed once per key."""

    def __init__(self, catalog=None, path=CACHE, solve=run_method, limits=cfg.LIMITS, settings=cfg.EDGE_SCAN):
        self.catalog = catalog or WineCatalog()
        self.path, self.solve, self.limits, self.settings = Path(path), solve, limits, settings
        self.lock = threading.Lock()
        self.pending = {}
        self.buttons = {}

    def _read(self):
        try:
            return json.loads(self.path.read_text())
        except (OSError, ValueError):
            return {}

    def _write(self, mark, miles, record):
        with self.lock:
            saved = self._read()
            if saved.get("fingerprint") != mark:
                saved = {"fingerprint": mark, "scans": {}}
            saved["scans"][miles] = record
            try:
                self.path.parent.mkdir(exist_ok=True)
                self.path.write_text(json.dumps(saved, separators=(",", ":")))
            except OSError:
                pass   # a read-only folder only costs a rescan next time

    def get(self, miles, fresh=False, progress=None):
        try:
            wines = self.catalog.wines()
        except CatalogUnavailable as error:
            raise wd.PlannerError(error.code, f"The edge-case scan needs the wine catalog: {error}.", status=503,
                                  hint=f"Build it once with: {self.catalog.status()['command']}") from error
        miles = wd.parse_miles(miles)
        mark = fingerprint(wines, self.settings)
        if not fresh:
            saved = self._read()
            if saved.get("fingerprint") == mark and miles in saved.get("scans", {}):
                return {**saved["scans"][miles], "cached": True}
        key = (mark, miles)
        with self.lock:
            future = self.pending.get(key)
            owner = future is None
            if owner:
                future = self.pending[key] = Future()
        if owner:
            try:
                record = scan(miles, wines, self.solve, self.limits, self.settings, progress)
                self._write(mark, miles, record)
                future.set_result(record)
            except BaseException as error:
                future.set_exception(error)
            finally:
                with self.lock:
                    self.pending.pop(key, None)
        return {**future.result(), "cached": False}

    def saved(self):
        """The scans already saved for this catalog and these settings, by distance. Never scans."""
        try:
            wines = self.catalog.wines()
        except CatalogUnavailable:
            return {}
        saved = self._read()
        return saved.get("scans", {}) if saved.get("fingerprint") == fingerprint(wines, self.settings) else {}

    def presets(self, miles=cfg.DEFAULT_MILES):
        """The edge-case buttons from the saved scans, each distance pair narrowed to the whole miles where
        its outcome flips (see narrow_distance). Worked out once per catalog and set of saved scans."""
        scans = self.saved()
        try:
            wines = self.catalog.wines()
        except CatalogUnavailable:
            return presets(scans, miles)
        key = (fingerprint(wines, self.settings), str(miles), tuple(sorted(scans)))
        with self.lock:
            if key in self.buttons:
                return self.buttons[key]
        found = presets(scans, miles)
        found["distance"] = narrow_distance(
            found["distance"], lambda cases, at: outcome_at(cases, at, wines, self.solve, self.limits))
        with self.lock:
            self.buttons[key] = found
        return found


# ------------------------------------------------------------------ quick-input presets
# The input step offers a few edge cases as buttons that fill in N and D. They are read from the
# saved scans, so they always match this catalog; with no saved scan there are no buttons.
PRESET_LIMIT = 3


def preset_words(extra):
    """What greedy's own plan does instead of the lower-bound mix, for a button."""
    if not extra:
        return "uses another truck mix"
    if extra["kind"] == "added":
        return f"adds a {extra['short'].lower()}"
    return f"swaps a {extra['replaced']['short'].lower()} for a {extra['short'].lower()}"


def _change(edge):
    """A comparable label for what greedy changed: added/swapped which vehicle, or another mix."""
    x = edge["extra"]
    return (x["kind"], x["vehicle"], (x.get("replaced") or {}).get("vehicle")) if x else ("mix",)


def _edge_text(edge):
    return f"greedy {preset_words(edge['extra'])}, +{wd.dollars(edge['difference_cents'])}"


def _dp_edges(record):
    """Sizes where DP fills the lower-bound mix and greedy cannot, by case count."""
    return {e["cases"]: e for e in record["edges"] if e["winner"] == "exact"}


def _first_of_runs(items, signature):
    """Keep the first of each run of consecutive case counts that share a signature (1,446 and 1,447 alike)."""
    kept, last = [], None
    for cases, item in sorted(items, key=lambda pair: pair[0]):
        sig = signature(item)
        if not (last and last[0] == cases - 1 and last[1] == sig):
            kept.append((cases, item))
        last = (cases, sig)
    return kept


def presets(scans, miles=cfg.DEFAULT_MILES, limit=PRESET_LIMIT):
    """Edge-case buttons for the input step, from saved scans.

    fill:     sizes at distance `miles` (else the shortest saved one) where greedy cannot fill the
              lower-bound mix and its own plan brings another truck: added trucks first, then swaps,
              then the largest extra cost.
    distance: sizes whose outcome changes between two neighboring saved distances: greedy brings
              a different truck at each, or greedy costs more at one and the same at the other.
              "Same cost" is claimed only from a complete scan (every size loaded, none failed, none
              left unfilled by both), where a size that is not an edge case had both methods fill
              the lower-bound mix.
    """
    by_miles = {wd.parse_miles(m): record for m, record in scans.items()}
    order = sorted(by_miles, key=float)
    home = wd.parse_miles(miles)
    pick = home if home in by_miles else (order[0] if order else None)
    fill = []
    if pick:
        runs = _first_of_runs(_dp_edges(by_miles[pick]).items(), lambda e: (e["floor"]["words"], _change(e)))
        runs.sort(key=lambda pair: ({"added": 0, "swapped": 1}.get(_change(pair[1])[0], 2),
                                    -pair[1]["difference_cents"], pair[0]))
        fill = [{"cases": cases, "miles": pick, "text": _edge_text(e)} for cases, e in runs[:limit]]

    complete = [m for m in order if by_miles[m].get("spare_kg") is None and not by_miles[m].get("failures")
                and not by_miles[m].get("both_failed") and by_miles[m]["checked"] == by_miles[m]["scanned"]]
    found = []
    for near, far in zip(complete, complete[1:]):
        a_all, b_all = _dp_edges(by_miles[near]), _dp_edges(by_miles[far])
        lo = max(by_miles[near]["range"][0], by_miles[far]["range"][0])
        hi = min(by_miles[near]["range"][1], by_miles[far]["range"][1])
        rows = []
        for cases in sorted(set(a_all) | set(b_all)):
            a, b = a_all.get(cases), b_all.get(cases)
            if not lo <= cases <= hi or (a and b and _change(a) == _change(b)):
                continue
            rows.append((cases, (near, far, a, b)))
        for cases, (n, f, a, b) in _first_of_runs(
                rows, lambda r: (bool(r[2]), r[2] and _change(r[2]), bool(r[3]), r[3] and _change(r[3]))):
            gap = max(e["difference_cents"] for e in (a, b) if e)
            found.append({"cases": cases, "kind": "truck" if a and b else "gap", "pair": (n, f), "gap": gap,
                          "options": [{"miles": m, "text": _edge_text(e) if e else "same cost"}
                                      for m, e in ((n, a), (f, b))]})
    # Different trucks first, then one gap per pair of distances, then the largest gaps; no size twice.
    found.sort(key=lambda r: (r["kind"] != "truck", -r["gap"], r["cases"]))
    distance, pairs, sizes = [], set(), set()
    for spread in (True, False):
        for r in found:
            if len(distance) < limit and r["cases"] not in sizes and (not spread or r["kind"] == "truck"
                                                                      or r["pair"] not in pairs):
                distance.append(r)
                sizes.add(r["cases"])
                if r["kind"] == "gap":
                    pairs.add(r["pair"])
    return {"fill": fill,
            "distance": [{"cases": r["cases"], "options": r["options"]} for r in distance]}


def outcome_at(cases, miles, wines, solve=run_method, limits=cfg.LIMITS):
    """What a distance button shows for N cases at D miles: greedy's extra cost over DP, as button text,
    and a signature that changes when the cost gap appears or vanishes or either side's trucks change."""
    travel = wd.travel_planner(wd.build_scenario(cases, str(miles), wines), solve, limits)
    by = {r["method"]: r for r in travel["methods"] if r.get("plan")}
    exact = [by[m]["plan"]["cost_cents"] for m in by if m in cfg.EXACT_METHODS]
    greedy = [by[m]["plan"]["cost_cents"] for m in by if m not in cfg.EXACT_METHODS]
    e, g = by.get(cfg.EDGE_SCAN["exact"]), by.get(cfg.EDGE_SCAN["greedy"])
    if not exact or not greedy or not e or not g:
        return None
    gap = min(greedy) - min(exact)
    ec, gc = e["plan"]["counts"], g["plan"]["counts"]
    if gap > 0:
        kind, vehicle, replaced = mix_change(ec, gc)
        extra = vehicle and {"kind": kind, "vehicle": vehicle, "short": cfg.VEHICLE[vehicle].short,
                             "replaced": replaced and {"short": cfg.VEHICLE[replaced].short}}
        text = f"greedy {preset_words(extra)}, +{wd.dollars(gap)}"
    else:
        text = "same cost"
    return {"text": text, "sig": (gap > 0, tuple(sorted(gc.items())), tuple(sorted(ec.items())))}


def narrow_distance(groups, outcome):
    """Move each distance pair to the two neighboring whole miles where its outcome flips.

    The saved scans only cover a few distances (1, 10, 100, 1,000 mi), so a pair such as 10 mi (greedy
    +$24.56) and 100 mi (same cost) brackets the change without locating it. A bisection over whole miles
    finds the last mile with the near outcome and the first mile with another. A pair is left as it was
    when either end is not a whole number, a plan fails, or its two ends now agree.
    """
    narrowed = []
    for group in groups:
        try:
            near, far = (float(o["miles"]) for o in group["options"])
            if near != int(near) or far != int(far) or far - near < 2:
                raise ValueError
            seen = {}
            look = lambda at: seen.setdefault(at, outcome(group["cases"], at))  # noqa: E731
            lo, hi = int(near), int(far)
            start, end = look(lo), look(hi)
            if not start or not end or start["sig"] == end["sig"]:
                raise ValueError
            while hi - lo > 1:
                mid = (lo + hi) // 2
                at_mid = look(mid)
                if not at_mid:
                    raise ValueError
                lo, hi = (mid, hi) if at_mid["sig"] == start["sig"] else (lo, mid)
            group = {**group, "options": [{"miles": str(lo), "text": look(lo)["text"]},
                                          {"miles": str(hi), "text": look(hi)["text"]}]}
        except (ValueError, wd.PlannerError, wd.SolverError):
            pass
        narrowed.append(group)
    return narrowed


def change_words(extra):
    """'added a cargo van', 'swapped a cargo van for a small box' or 'switched to another mix'."""
    if not extra:
        return "switched to another mix"
    if extra["kind"] == "added":
        return f"added a {extra['short'].lower()}"
    return f"swapped a {extra['replaced']['short'].lower()} for a {extra['short'].lower()}"


def main(argv=None):
    parser = argparse.ArgumentParser(description="Scan shipment sizes for planner edge cases at one distance.")
    parser.add_argument("--miles", action="append", help="one-way distance D (repeatable); default: the "
                        "distances in EDGE_SCAN['precompute_miles']")
    parser.add_argument("--fresh", action="store_true", help="scan again even when the cache matches")
    args = parser.parse_args(argv)
    cache = EdgeCache()
    for miles in args.miles or cfg.EDGE_SCAN["precompute_miles"]:
        try:
            record = cache.get(miles, fresh=args.fresh, progress=lambda text: print(text, flush=True))
        except wd.PlannerError as error:
            sys.exit(f"{error}" + (f"\n{error.hint}" if error.hint else ""))
        state = "cached" if record["cached"] else f"scanned in {record['seconds']} s"
        print(f"{record['miles']} mi ({state}): {record['scanned']:,} shipments, {record['checked']:,} checked, "
              f"{record['dp_edges']} where exact DP filled the cheapest mix and greedy could not, "
              f"{record['greedy_edges']} the other way round; greedy paid {wd.dollars(record['greedy_extra_cents'])} more.")
        for e in record["edges"]:
            loser = "greedy" if e["winner"] == "exact" else "exact"
            print(f"  N = {e['cases']:>5,}: cheapest mix {e['floor']['words']} ({e['floor']['spare_kg']} kg spare); "
                  f"{e['loser_method']} left {e['traces'][loser]['left_kg']} kg and {change_words(e['extra'])}: "
                  f"{wd.dollars(abs(e['difference_cents'] or 0))} more")
    print(f"Saved to {CACHE.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
