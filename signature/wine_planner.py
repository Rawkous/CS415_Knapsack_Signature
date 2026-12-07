#!/usr/bin/env python3
"""Interactive CS415 wine dispatch planner."""
from __future__ import annotations
import csv
import itertools
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
OUT = ROOT / "output"
GRAPHS = ROOT / "graphs"
CONFIG = ROOT / "signature" / "truck_profiles.json"
METHODS = {"1a": "traditional DP", "1b": "memory-function DP", "1c": "hashed DP",
           "2a": "sort-based greedy", "2b": "heap-based greedy"}
GUARANTEES = {
    "1a": "exact active-limit result; full table baseline",
    "1b": "exact active-limit result; needed states in full table",
    "1c": "exact active-limit result; computed states in hash table",
    "2a": "greedy value-per-active-weight ordering",
    "2b": "same greedy rule through a max-heap",
}
STOPS = ("A", "B", "C")


def money(value):
    return float(Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def load_config():
    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    for key, profile in config["profiles"].items():
        if profile["mpg"] <= 0:
            raise ValueError(f"{key} must have positive MPG")
        if any(profile[field] < 0 for field in ("case_limit", "payload_limit_kg", "driver_usd_per_mile")):
            raise ValueError(f"{key} has a negative profile value")
    if config["fuel_price_usd_per_gallon"] < 0 or config["default_round_trip_miles"] < 0:
        raise ValueError("fuel price and mileage must be nonnegative")
    return config


def make_order(order_id, cases, kg, value, stop_id=None, destination=None):
    item = {"order_id": str(order_id), "cases": int(cases),
            "packed_kg": int(kg), "value_usd": int(value)}
    if stop_id:
        item["stop_id"] = str(stop_id)
    if destination:
        item["destination"] = str(destination)
    return item


def fixture_orders():
    rows = []
    with (ROOT / "signature" / "wine_demo.csv").open(newline="", encoding="utf-8") as stream:
        for row in csv.DictReader(stream):
            stop = row.get("stop_id") or STOPS[len(rows) % 3]
            rows.append(make_order(row["order_id"], row["cases"], row["packed_kg"],
                                   row["value_usd"], stop, row.get("destination")))
    return rows


def vector(path):
    return [int(value) for value in path.read_text(encoding="utf-8").split()]


def monday_orders():
    c20, c21 = vector(DATA / "p20_c.txt")[0], vector(DATA / "p21_c.txt")[0]
    w20, w21 = vector(DATA / "p20_w.txt"), vector(DATA / "p21_w.txt")
    v20, v21 = vector(DATA / "p20_v.txt"), vector(DATA / "p21_v.txt")
    if not (len(w20) == len(w21) == len(v20) == len(v21)) or v20 != v21:
        raise ValueError("p20 and p21 vectors are not aligned; regenerate the committed inputs")
    return {"backlog_id": "monday", "source": "committed data/p20 and data/p21",
            "value_basis": "delivery_adjusted",
            "orders": [make_order(i, a, b, v, STOPS[(i - 1) % 3])
                       for i, (a, b, v) in enumerate(zip(w20, w21, v20), 1)],
            "capacities": {"cases": c20, "kg": c21}}


def cache_orders():
    import sqlite3
    db = ROOT / "signature" / "wine.sqlite"
    if not db.exists():
        return None
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        rows = con.execute("SELECT o.item,o.cases,o.kg,w.price "
                           "FROM orders o JOIN wines w ON w.id=o.wine_id "
                           "WHERE o.grp='monday' ORDER BY o.item").fetchall()
        con.close()
    except Exception:
        return None
    if not rows:
        return None
    return {"backlog_id": "monday_cache", "source": str(db),
            "value_basis": "wholesale_revenue",
            "orders": [make_order(item, cases, kg, round(cases * 12 * price * (2 / 3)),
                                  STOPS[(i - 1) % 3])
                       for i, (item, cases, kg, price) in enumerate(rows, 1)]}


def choose_backlog():
    if (ROOT / "signature" / "wine.sqlite").exists():
        print("\nChoose the truck-comparison backlog:")
        print("1. Offline six-order demonstration")
        print("2. Read-only wine.sqlite Monday cache")
        print("0. Back")
        try:
            choice = input("Choice: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return None
        if choice == "0":
            return None
        if choice == "2":
            cached = cache_orders()
            if cached:
                return cached
            print("Cache is unavailable or incomplete; using the offline demonstration.")
        elif choice != "1":
            print("Please choose 0, 1, or 2.")
            return None
    return {"backlog_id": "demo",
            "source": "offline six-order demonstration; demo assumptions",
            "value_basis": "wholesale_revenue", "orders": fixture_orders()}


def solver_path():
    for name in ("p3", "p3.exe"):
        path = ROOT / name
        if path.exists() and os.access(path, os.X_OK):
            return path
    found = shutil.which("p3")
    return Path(found) if found else None


def parse_solver(text):
    parsed = {}
    for method in METHODS:
        block = re.search(rf"\({method}\).*?(?=\n\s*\n|\Z)", text, re.I | re.S)
        if not block:
            raise ValueError(f"solver output is missing method ({method})")
        section = block.group(0)
        value = re.search(r"Optimal value:\s*(-?\d+)", section, re.I)
        subset = re.search(r"Optimal subset:\s*\{([^}]*)\}", section, re.I)
        ops = re.search(r"Total Basic Ops:\s*(\d+)", section, re.I)
        space = re.search(r"Space Taken:\s*(\d+)", section, re.I)
        if not (value and subset and ops):
            raise ValueError(f"malformed solver output for ({method})")
        parsed[method] = {"solver_value_usd": int(value.group(1)),
                          "indices": [int(x) for x in re.findall(r"\d+", subset.group(1))],
                          "basic_ops": int(ops.group(1))}
        if space:
            parsed[method]["space_taken"] = int(space.group(1))
    return parsed


def run_solver(prefix, cwd):
    binary = solver_path()
    if not binary:
        raise FileNotFoundError("solver p3 was not found. Build it from the project root with: make")
    try:
        process = subprocess.run([str(binary), prefix], cwd=cwd, text=True,
                                 capture_output=True, check=False, timeout=60)
    except OSError as exc:
        raise RuntimeError(f"could not run solver {binary}: {exc}. Build it with: make") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"solver timed out for {prefix} after 60 seconds") from exc
    if process.returncode:
        raise RuntimeError(f"solver failed for {prefix}: {process.stderr.strip() or process.returncode}")
    return parse_solver(process.stdout)


def write_input(directory, prefix, weights, values, capacity):
    (directory / f"{prefix}_c.txt").write_text(f"{capacity}\n", encoding="utf-8")
    (directory / f"{prefix}_w.txt").write_text("\n".join(map(str, weights)) + "\n", encoding="utf-8")
    (directory / f"{prefix}_v.txt").write_text("\n".join(map(str, values)) + "\n", encoding="utf-8")


def route(orders, routing):
    stops = sorted({item.get("stop_id") for item in orders if item.get("stop_id")})
    if not stops:
        return {"stops": [], "legs": [], "miles": 0}
    matrix, winery = routing["distance_miles"], routing["winery_id"]

    def distance(left, right):
        if left in matrix and right in matrix[left]:
            return int(matrix[left][right])
        if right in matrix and left in matrix[right]:
            return int(matrix[right][left])
        raise ValueError(f"missing route distance between {left} and {right}")

    best = None
    for sequence in itertools.permutations(stops):
        points = (winery,) + sequence + (winery,)
        legs = [{"from": points[i], "to": points[i + 1],
                 "miles": distance(points[i], points[i + 1])}
                for i in range(len(points) - 1)]
        total = sum(leg["miles"] for leg in legs)
        key = (total, tuple(sequence))
        if best is None or key < best[0]:
            best = (key, list(sequence), legs)
    return {"stops": best[1], "legs": best[2], "miles": best[0][0]}


def evaluate(backlog, selected_ids, truck_id, profiles, trip, routing, cost_enabled=True):
    wanted = set(selected_ids)
    loaded = [item for item in backlog["orders"] if item["order_id"] in wanted]
    deferred = [item for item in backlog["orders"] if item["order_id"] not in wanted]
    profile = profiles[truck_id]
    cases = sum(item["cases"] for item in loaded)
    kg = sum(item["packed_kg"] for item in loaded)
    revenue = sum(item["value_usd"] for item in loaded)
    path = route(loaded, routing) if cost_enabled else {"stops": [], "legs": [], "miles": 0}
    miles = path["miles"]
    gallons = miles / profile["mpg"] if miles else 0
    fuel = money(Decimal(str(gallons)) * Decimal(str(trip["fuel_price_usd_per_gallon"])))
    driver = money(Decimal(str(miles)) * Decimal(str(profile["driver_usd_per_mile"])))
    trip_cost = money(Decimal(str(fuel)) + Decimal(str(driver)))
    over_cases = max(0, cases - profile["case_limit"])
    over_kg = max(0, kg - profile["payload_limit_kg"])
    return {
        "truck_id": truck_id, "truck": profile["name"],
        "loaded_orders": loaded, "deferred_orders": deferred,
        "loaded_order_ids": [x["order_id"] for x in loaded],
        "deferred_order_ids": [x["order_id"] for x in deferred],
        "loaded_cases": cases, "loaded_kg": kg,
        "loaded_wholesale_revenue_usd": revenue,
        "case_limit": profile["case_limit"], "payload_limit_kg": profile["payload_limit_kg"],
        "remaining_cases": max(0, profile["case_limit"] - cases),
        "remaining_kg": max(0, profile["payload_limit_kg"] - kg),
        "overage_cases": over_cases, "overage_kg": over_kg,
        "cases_fit": over_cases == 0, "payload_fit": over_kg == 0,
        "eligible": bool(loaded) and over_cases == 0 and over_kg == 0,
        "route": path, "round_trip_miles": miles, "estimated_gallons": gallons,
        "fuel_cost_usd": fuel, "driver_cost_usd": driver, "trip_cost_usd": trip_cost,
        "estimated_revenue_after_trip_usd": money(Decimal(str(revenue)) - Decimal(str(trip_cost))),
    }


def candidate(backlog, scenario, method, result, profiles, trip, routing, cost_enabled):
    orders = backlog["orders"]
    indices = result["indices"]
    if len(indices) != len(set(indices)) or any(i < 1 or i > len(orders) for i in indices):
        raise ValueError(f"invalid subset for {scenario['id']} ({method})")
    selected = [orders[i - 1]["order_id"] for i in indices]
    active_weight = sum(
        orders[i - 1]["cases"] if scenario["unit"] == "cases"
        else orders[i - 1]["packed_kg"] for i in indices
    )
    if active_weight > scenario["capacity"]:
        raise ValueError(f"solver subset exceeds active capacity for {scenario['id']} ({method})")
    value = sum(orders[i - 1]["value_usd"] for i in indices)
    if value != result["solver_value_usd"]:
        raise ValueError(f"solver value mismatch for {scenario['id']} ({method})")
    measured = evaluate(backlog, selected, scenario["truck_id"], profiles, trip, routing, cost_enabled)
    item = dict(measured)
    item.update({
        "candidate_id": f"{scenario['id']}-{method}", "scenario": scenario["id"],
        "active_unit": scenario["unit"], "active_limit": scenario["capacity"],
        "method": method, "method_name": METHODS[method],
        "method_guarantee": GUARANTEES[method], "solver_indices": indices,
        "solver_value_usd": result["solver_value_usd"],
        "applicable_value_usd": result["solver_value_usd"],
        "basic_ops": result["basic_ops"], "space_taken": result.get("space_taken"),
    })
    return item


def scenarios(profiles, backlog=None, monday=False):
    if monday:
        return [{"id": "p20", "truck_id": "box", "unit": "cases",
                 "capacity": backlog["capacities"]["cases"]},
                {"id": "p21", "truck_id": "box", "unit": "kg",
                 "capacity": backlog["capacities"]["kg"]}]
    return [{"id": "p25", "truck_id": "box", "unit": "cases",
             "capacity": profiles["box"]["case_limit"]},
            {"id": "p26", "truck_id": "box", "unit": "kg",
             "capacity": profiles["box"]["payload_limit_kg"]},
            {"id": "p27", "truck_id": "semi", "unit": "cases",
             "capacity": profiles["semi"]["case_limit"]},
            {"id": "p28", "truck_id": "semi", "unit": "kg",
             "capacity": profiles["semi"]["payload_limit_kg"]}]


def benchmark(backlog, profiles, trip, routing, monday=False):
    specs = scenarios(profiles, backlog, monday)
    values = [item["value_usd"] for item in backlog["orders"]]
    results = []
    with tempfile.TemporaryDirectory(prefix="wine_knapsack_") as temporary:
        directory = Path(temporary)
        for spec in specs:
            weights = [item["cases"] if spec["unit"] == "cases" else item["packed_kg"]
                       for item in backlog["orders"]]
            if monday:
                try:
                    parsed = run_solver(spec["id"][1:], ROOT)
                except (RuntimeError, ValueError) as exc:
                    raise RuntimeError(f"benchmark error in {spec['id']}: {exc}") from exc
            else:
                write_input(directory, spec["id"], weights, values, spec["capacity"])
                try:
                    parsed = run_solver(spec["id"], directory)
                except (RuntimeError, ValueError) as exc:
                    raise RuntimeError(f"benchmark error in {spec['id']}: {exc}") from exc
            for method, result in parsed.items():
                results.append(candidate(backlog, spec, method, result, profiles,
                                         trip, routing, not monday))
    return specs, results


def identity(truck_id, ids):
    return truck_id + ":" + ",".join(sorted(ids))


def rank_plans(candidates, backlog, profiles, trip, routing, monday=False):
    grouped = {}
    for item in candidates:
        if not item["eligible"]:
            continue
        key = identity(item["truck_id"], item["loaded_order_ids"])
        if key not in grouped:
            grouped[key] = dict(evaluate(backlog, item["loaded_order_ids"], item["truck_id"],
                                         profiles, trip, routing, not monday))
            grouped[key].update({"plan_id": key, "provenance": []})
        grouped[key]["provenance"].append(item["candidate_id"])
    plans = list(grouped.values())
    for plan in plans:
        plan["score_usd"] = (plan["loaded_wholesale_revenue_usd"] if monday
                             else plan["estimated_revenue_after_trip_usd"])
    plans.sort(key=lambda x: (-x["score_usd"], x["truck_id"], tuple(x["loaded_order_ids"])))
    prior, rank = None, 0
    for position, plan in enumerate(plans, 1):
        if plan["score_usd"] != prior:
            prior, rank = plan["score_usd"], position
        plan["rank"] = rank
    return plans


def assumptions(config, trip, specs):
    return {"profiles": config["profiles"], "trip": trip, "routing": config["routing"],
            "scenarios": specs}


def save_results(path, backlog, candidates, plans, best, assumptions_data):
    OUT.mkdir(exist_ok=True)
    path.write_text(json.dumps({
        "backlog_id": backlog["backlog_id"], "source": backlog["source"],
        "value_basis": backlog["value_basis"], "orders": backlog["orders"],
        "assumptions": assumptions_data, "candidates": candidates,
        "ranked_plans": plans, "best_solver_plan": best,
    }, indent=2), encoding="utf-8")


def status(item):
    return "ELIGIBLE" if item["eligible"] else f"over {item['overage_cases']} cases/{item['overage_kg']} kg"


def print_candidates(candidates):
    group = None
    for item in candidates:
        key = (item["truck"], item["scenario"], item["active_unit"], item["active_limit"])
        if key != group:
            group = key
            print(f"\n{item['truck']} | {item['scenario']} | {item['active_unit']} limit {item['active_limit']}")
            print("ID          Method     Loaded Deferred Cases/limit kg/limit Value       Status")
        print(f"{item['candidate_id']:<11} {item['method']:<10} "
              f"{len(item['loaded_order_ids']):>6} {len(item['deferred_order_ids']):>8} "
              f"{item['loaded_cases']:>4}/{item['case_limit']:<4} "
              f"{item['loaded_kg']:>5}/{item['payload_limit_kg']:<5} "
              f"USD {item['applicable_value_usd']:>9,.0f} {status(item)}")


def print_ranked_plans(plans):
    print("\nDistinct eligible solver plans ranked by modeled score:")
    if not plans:
        print("None of the evaluated solver loads fits both caps.")
        return
    print("Rank Plan ID                    Truck       Orders  Score       Provenance")
    for plan in plans[:10]:
        print(f"{plan['rank']:>4} {plan['plan_id']:<26} {plan['truck']:<11} "
              f"{len(plan['loaded_order_ids']):>6} USD {plan['score_usd']:>9,.2f} "
              f"{', '.join(plan['provenance'])}")
    if len(plans) > 10:
        print(f"... {len(plans) - 10} additional ranked plans remain in the saved JSON.")


def print_route(path):
    if not path["legs"]:
        print("Route: none")
        return
    points = [path["legs"][0]["from"]] + [leg["to"] for leg in path["legs"]]
    print(f"Route: {' -> '.join(points)} ({path['miles']} miles)")
    print("Legs: " + ", ".join(f"{leg['from']}->{leg['to']} {leg['miles']} mi"
                              for leg in path["legs"]))


def print_evaluation(label, item):
    print(f"\n{label}: {item['truck']} | {len(item['loaded_order_ids'])} orders")
    print(f"Cases {item['loaded_cases']}/{item['case_limit']} "
          f"(remaining {item['remaining_cases']}, over {item['overage_cases']}); "
          f"kg {item['loaded_kg']}/{item['payload_limit_kg']} "
          f"(remaining {item['remaining_kg']}, over {item['overage_kg']})")
    print(f"Wholesale revenue USD {item['loaded_wholesale_revenue_usd']:,.2f}; "
          f"miles {item['round_trip_miles']}; gallons {item['estimated_gallons']:.2f}; "
          f"fuel USD {item['fuel_cost_usd']:.2f}; driver USD {item['driver_cost_usd']:.2f}; "
          f"trip USD {item['trip_cost_usd']:.2f}; after trip USD "
          f"{item['estimated_revenue_after_trip_usd']:,.2f}")
    print_route(item["route"])


def print_orders(backlog, loaded, deferred):
    by_id = {item["order_id"]: item for item in backlog["orders"]}
    for label, ids in (("Loaded", loaded), ("Deferred", deferred)):
        print(f"\n{label} orders:")
        print("Order ID       Cases       kg     Value  Stop  Destination")
        for key in ids:
            item = by_id[key]
            print(f"{key:<14} {item['cases']:>5} {item['packed_kg']:>9} "
                  f"USD {item['value_usd']:>7,.0f}  {item.get('stop_id', ''):<4} "
                  f"{item.get('destination', '')}")


def detail(item, backlog):
    print(f"\n{item['candidate_id']} | {item['truck']} | {item['method_name']}")
    print(f"Guarantee: {item['method_guarantee']}")
    print(f"Solver value USD {item['solver_value_usd']:,.2f}; basic operations "
          f"{item['basic_ops']}; space taken {item.get('space_taken', 'not reported')}")
    print_evaluation("Evaluated load", item)
    print_orders(backlog, item["loaded_order_ids"], item["deferred_order_ids"])


def algorithm_view(candidates, scenario_id):
    rows = [item for item in candidates if item["scenario"] == scenario_id]
    exact = next((item for item in rows if item["method"] == "1a"), None)
    baseline = exact["solver_value_usd"] if exact else 0
    print(f"\nAlgorithm evidence for {scenario_id}:")
    print("Method Value       Gap vs 1a Basic ops Loaded cases/kg Eligibility")
    for item in rows:
        print(f"{item['method']:<6} USD {item['solver_value_usd']:>9,.0f} "
              f"USD {baseline - item['solver_value_usd']:>8,.0f} "
              f"{item['basic_ops']:>9} {item['loaded_cases']:>5}/{item['loaded_kg']:<5} "
              f"{status(item)}")
    for item in rows:
        print(f"{item['method']}: {item['method_guarantee']}")


def chart_png(path, rows, fields):
    width, height = 1000, 450
    pixels = bytearray([255, 255, 255] * width * height)

    def rectangle(left, top, right, bottom, color):
        left, right = max(0, left), min(width, right)
        for y in range(max(0, top), min(height, bottom)):
            start, end = (y * width + left) * 3, (y * width + right) * 3
            pixels[start:end] = bytes(color) * max(0, right - left)

    rectangle(45, 25, 50, height - 35, (35, 35, 35))
    rectangle(45, height - 35, width - 20, height - 30, (35, 35, 35))
    maximum = max([float(row[field]) for row in rows for field in fields] + [1.0])
    group_width = max(8, (width - 85) // max(1, len(rows)))
    bar_width = max(2, group_width // (len(fields) + 1))
    colors = [(47, 111, 191), (58, 150, 80), (220, 140, 40), (170, 70, 150)]
    for index, row in enumerate(rows):
        base = 60 + index * group_width
        for field_index, field in enumerate(fields):
            top = int((height - 40) - (height - 85) * float(row[field]) / maximum)
            rectangle(base + field_index * bar_width, top,
                      base + (field_index + 1) * bar_width - 1, height - 35,
                      colors[field_index % len(colors)])
    raw = b"".join(b"\0" + bytes(pixels[y * width * 3:(y + 1) * width * 3])
                   for y in range(height))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)

    path.write_bytes(b"\x89PNG\r\n\x1a\n" +
                     chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) +
                     chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def charts(candidates, monday=False):
    GRAPHS.mkdir(exist_ok=True)
    if monday:
        rows = [{"candidate_id": x["candidate_id"],
                 "capacity_percent": money(100 * (x["loaded_cases"] if x["active_unit"] == "cases"
                                                    else x["loaded_kg"]) / x["active_limit"])}
                for x in candidates]
        fields, name = ["capacity_percent"], "wine_capacity"
    else:
        rows = [{"candidate_id": x["candidate_id"],
                 "loaded_revenue": x["loaded_wholesale_revenue_usd"],
                 "after_trip_revenue": x["estimated_revenue_after_trip_usd"],
                 "fuel_cost": x["fuel_cost_usd"], "driver_cost": x["driver_cost_usd"]}
                for x in candidates]
        fields, name = ["loaded_revenue", "after_trip_revenue", "fuel_cost", "driver_cost"], "wine_trip_comparison"
    csv_path = GRAPHS / f"{name}.csv"
    csv_path.write_text("candidate_id," + ",".join(fields) + "\n" +
                        "\n".join(row["candidate_id"] + "," + ",".join(str(row[field]) for field in fields)
                                   for row in rows) + "\n", encoding="utf-8")
    png_path = GRAPHS / f"{name}.png"
    chart_png(png_path, rows, fields)
    return png_path, csv_path


def print_draft_rank(draft, plans, monday=False):
    if not draft["eligible"]:
        print("Draft ranking: unavailable until both truck caps fit.")
        return
    draft_score = (draft["loaded_wholesale_revenue_usd"] if monday
                   else draft["estimated_revenue_after_trip_usd"])
    entries = [(plan["plan_id"], plan["score_usd"]) for plan in plans]
    entries.append(("DRAFT", draft_score))
    entries.sort(key=lambda item: (-item[1], item[0]))
    position = next(index for index, item in enumerate(entries, 1) if item[0] == "DRAFT")
    tied = [item for item in entries if item[1] == draft_score]
    shared_rank = next(index for index, item in enumerate(entries, 1) if item[1] == draft_score)
    print(f"Draft rank: {shared_rank} (shared by {len(tied)} plan(s)); "
          f"best generated rank remains {plans[0]['rank'] if plans else 'none'}.")


def choose_candidate(items, prompt="Candidate ID: "):
    lookup = {item["candidate_id"]: item for item in items}
    while True:
        try:
            value = input(prompt).strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return None
        if value == "0":
            return None
        if value in lookup:
            return lookup[value]
        print("Unknown choice. Enter a listed candidate ID or 0 to return.")


def export_manifest(backlog, item, assumptions_data, provenance=None):
    if not item["eligible"]:
        print("This plan is ineligible; both case and payload caps must pass.")
        return
    loaded, deferred = item["loaded_order_ids"], item["deferred_order_ids"]
    all_ids = {x["order_id"] for x in backlog["orders"]}
    if set(loaded) | set(deferred) != all_ids or set(loaded) & set(deferred):
        raise ValueError("manifest order lists do not partition the backlog")
    by_id = {x["order_id"]: x for x in backlog["orders"]}
    payload = {
        "backlog_id": backlog["backlog_id"], "source": backlog["source"],
        "value_basis": backlog["value_basis"], "truck_id": item["truck_id"],
        "truck": item["truck"],
        "limits": {"case_limit": item["case_limit"], "payload_limit_kg": item["payload_limit_kg"]},
        "selected_orders": [by_id[key] for key in loaded],
        "deferred_order_ids": deferred,
        "totals": {"cases": item["loaded_cases"], "packed_kg": item["loaded_kg"],
                   "wholesale_revenue_usd": item["loaded_wholesale_revenue_usd"]},
        "remaining_capacity": {"cases": item["remaining_cases"], "packed_kg": item["remaining_kg"]},
        "route": item["route"],
        "cost_basis": {"round_trip_miles": item["round_trip_miles"],
                       "estimated_gallons": item["estimated_gallons"],
                       "fuel_cost_usd": item["fuel_cost_usd"],
                       "driver_cost_usd": item["driver_cost_usd"],
                       "trip_cost_usd": item["trip_cost_usd"],
                       "estimated_revenue_after_trip_usd": item["estimated_revenue_after_trip_usd"]},
        "assumptions": assumptions_data,
    }
    if provenance:
        payload["solver_provenance"] = provenance
    OUT.mkdir(exist_ok=True)
    path = OUT / "wine_manifest.json"
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Saved manifest: {path}")


def draft_loop(backlog, candidates, plans, profiles, trip, routing, assumptions_data, monday=False):
    reference = None
    if plans:
        reference = next((x for x in candidates if x["candidate_id"] == plans[0]["provenance"][0]), None)
    truck_id = reference["truck_id"] if reference else "box"
    selected = []
    while True:
        draft = evaluate(backlog, selected, truck_id, profiles, trip, routing, not monday)
        print_evaluation("Current draft", draft)
        print_draft_rank(draft, plans, monday)
        if reference:
            print(f"Reference plan: {reference['candidate_id']} ({reference['method_name']})")
        print("\n1. Add an order\n2. Remove an order\n3. Switch truck")
        print("4. Inspect a generated solver plan\n5. Compare draft with inspected plan")
        print("6. Use inspected plan as the draft\n7. Export an eligible draft manifest")
        print("8. Generate comparison chart files\n0. Back")
        try:
            choice = input("Choice: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if choice == "0":
            return
        if choice == "1":
            key = input("Order ID to add (0 to cancel): ").strip()
            if key == "0":
                continue
            if key not in {x["order_id"] for x in backlog["orders"]} or key in selected:
                print("That order is unavailable or already loaded.")
                continue
            tentative = evaluate(backlog, selected + [key], truck_id, profiles, trip, routing, not monday)
            if tentative["overage_cases"] or tentative["overage_kg"]:
                print(f"Addition rejected; overage would be {tentative['overage_cases']} cases and {tentative['overage_kg']} kg.")
            else:
                selected.append(key)
        elif choice == "2":
            key = input("Order ID to remove (0 to cancel): ").strip()
            if key in selected:
                selected.remove(key)
            elif key != "0":
                print("That order is not in the draft.")
        elif choice == "3":
            print("1. Box truck\n2. Semi\n0. Cancel")
            truck = input("Truck: ").strip()
            if truck in ("1", "2"):
                truck_id = "box" if truck == "1" else "semi"
            elif truck != "0":
                print("Please choose 0, 1, or 2.")
        elif choice == "4":
            chosen = choose_candidate(candidates)
            if chosen:
                reference = chosen
                detail(chosen, backlog)
        elif choice == "5":
            if not reference:
                print("No generated plan is being inspected.")
                continue
            comparison = evaluate(backlog, reference["loaded_order_ids"], reference["truck_id"],
                                  profiles, trip, routing, not monday)
            print_evaluation("Draft", draft)
            print_evaluation("Inspected reference", comparison)
            difference = draft["estimated_revenue_after_trip_usd"] - comparison["estimated_revenue_after_trip_usd"]
            print(f"Draft minus reference after-trip score: USD {difference:,.2f}")
            print("Draft loaded: " + ", ".join(draft["loaded_order_ids"]))
            print("Reference loaded: " + ", ".join(reference["loaded_order_ids"]))
        elif choice == "6":
            if reference:
                selected = list(reference["loaded_order_ids"])
                truck_id = reference["truck_id"]
            else:
                print("No generated plan is being inspected.")
        elif choice == "7":
            provenance = reference["candidate_id"] if reference and truck_id == reference["truck_id"] and set(selected) == set(reference["loaded_order_ids"]) else None
            export_manifest(backlog, draft, assumptions_data, provenance)
        elif choice == "8":
            path, csv_path = charts(candidates, monday)
            print(f"Generated {path} and {csv_path}.")
        else:
            print("Please choose 0 through 8.")


def result_loop(backlog, candidates, plans, profiles, trip, routing, assumptions_data, filename, monday=False):
    best = plans[0] if plans else None
    print(f"\nBacklog size: {len(backlog['orders'])}")
    print(f"Source: {backlog['source']}")
    print(f"Value basis: {backlog['value_basis']}")
    if best:
        print(f"Best solver-generated plan: rank {best['rank']} {best['plan_id']}")
        print(f"Score USD {best['score_usd']:,.2f}; cases {'pass' if best['cases_fit'] else 'fail'}; "
              f"payload {'pass' if best['payload_fit'] else 'fail'}; route {best['round_trip_miles']} miles.")
    else:
        print("No evaluated solver load fits both truck caps.")
    print_ranked_plans(plans)
    print_candidates(candidates)
    OUT.mkdir(exist_ok=True)
    save_results(OUT / filename, backlog, candidates, plans, best, assumptions_data)
    while True:
        print("\n1. Inspect a plan's loaded and deferred orders")
        print("2. Compare all five methods for one truck and capacity mode")
        if not monday:
            print("3. Build and evaluate a dispatch draft")
            print("4. Export an eligible generated plan")
            print("5. Generate comparison chart files")
        else:
            print("3. Export an eligible plan")
            print("4. Generate comparison chart files")
        print("0. Back to the main menu")
        try:
            choice = input("Choice: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if choice == "0":
            return
        if choice == "1":
            chosen = choose_candidate(candidates)
            if chosen:
                detail(chosen, backlog)
        elif choice == "2":
            chosen = choose_candidate(candidates)
            if chosen:
                algorithm_view(candidates, chosen["scenario"])
        elif not monday and choice == "3":
            draft_loop(backlog, candidates, plans, profiles, trip, routing, assumptions_data)
        elif (not monday and choice == "4") or (monday and choice == "3"):
            chosen = choose_candidate([x for x in candidates if x["eligible"]], "Eligible candidate ID: ")
            if chosen:
                evaluated = evaluate(backlog, chosen["loaded_order_ids"], chosen["truck_id"],
                                     profiles, trip, routing, not monday)
                export_manifest(backlog, evaluated, assumptions_data, chosen["candidate_id"])
        elif (not monday and choice == "5") or (monday and choice == "4"):
            path, csv_path = charts(candidates, monday)
            print(f"Generated {path} and {csv_path}.")
        else:
            print("Please choose a listed option.")


def run_monday():
    config = load_config()
    backlog = monday_orders()
    trip = {"round_trip_miles": 0, "fuel_price_usd_per_gallon": config["fuel_price_usd_per_gallon"]}
    specs, candidates = benchmark(backlog, config["profiles"], trip, config["routing"], True)
    assumptions_data = assumptions(config, trip, specs)
    plans = rank_plans(candidates, backlog, config["profiles"], trip, config["routing"], True)
    result_loop(backlog, candidates, plans, config["profiles"], trip, config["routing"],
                assumptions_data, "wine_monday_plans.json", True)


def run_trucks():
    config = load_config()
    backlog = choose_backlog()
    if not backlog:
        return
    value = input(f"Round-trip road miles [{config['default_round_trip_miles']}]: ").strip()
    try:
        miles = float(value or config["default_round_trip_miles"])
        if miles < 0:
            raise ValueError
    except ValueError:
        print("Mileage must be a nonnegative number.")
        return
    trip = {"round_trip_miles": miles, "fuel_price_usd_per_gallon": config["fuel_price_usd_per_gallon"]}
    specs, candidates = benchmark(backlog, config["profiles"], trip, config["routing"])
    assumptions_data = assumptions(config, trip, specs)
    plans = rank_plans(candidates, backlog, config["profiles"], trip, config["routing"])
    result_loop(backlog, candidates, plans, config["profiles"], trip, config["routing"],
                assumptions_data, "wine_plans.json")


def run_signature_functionality():
    while True:
        print("\nCS415 Wine Load Planner\n\n1. Monday capacity comparison")
        print("2. Box truck versus semi\n0. Back to the functionality menu")
        try:
            choice = input("Choice: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        try:
            if choice == "0":
                return
            if choice == "1":
                run_monday()
            elif choice == "2":
                run_trucks()
            else:
                print("Please choose 0, 1, or 2.")
        except (FileNotFoundError, RuntimeError, ValueError) as exc:
            print(f"Comparison failed: {exc}")


def main():
    if len(sys.argv) == 1 or (len(sys.argv) == 2 and sys.argv[1] == "--signature"):
        run_signature_functionality()
        return 0
    if len(sys.argv) != 2 or sys.argv[1] != "--signature":
        print("Usage: python3 signature/wine_planner.py [--signature]")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

