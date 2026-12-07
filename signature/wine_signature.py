#!/usr/bin/env python3
"""Signature task: which knapsack algorithm should a winery dispatcher run?

Each winery truck-loading case p20-p24 (built by wine_pipeline.py) is a 0/1 knapsack:
orders are items, the truck's payload is the capacity. For every case this runs ./p3,
collects value, basic operations and memory for 1a, 1b, 1c, 2a and 2b, and ranks the
methods: optimal value first, then fewest basic operations, then least memory.

    python3 signature/wine_signature.py           menu (./p3 with no argument opens it too)
    python3 signature/wine_signature.py --report  print every case, write output/ and graphs/
    python3 signature/wine_signature.py --web     open the results page (same as wine_web.py)

Only the committed data/pNN files and ./p3 are required. When signature/wine.sqlite exists
and matches those files, orders are labelled with their wine variety and delivery distance.
"""
import csv
import json
import os
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

from wine_pipeline import DB_PATH, SCENARIOS

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
OUTPUT = ROOT / "output"
GRAPHS = ROOT / "graphs"

METHODS = {
    "1a": "Traditional DP",
    "1b": "Memory-function DP",
    "1c": "Hashed DP",
    "2a": "Sort-based greedy",
    "2b": "Heap-based greedy",
}


def read_numbers(path):
    return [int(x) for x in path.read_text().split()]


def solver():
    for name in ("p3", "p3.exe"):
        path = ROOT / name
        if path.exists() and os.access(path, os.X_OK):
            return path
    sys.exit("./p3 was not found. Build it from the project folder with: make")


def run_p3(prefix):
    out = subprocess.run([str(solver()), prefix], cwd=ROOT, capture_output=True, text=True,
                         timeout=120)
    if out.returncode:
        sys.exit(f"./p3 {prefix} failed: {out.stderr.strip()}")
    results = {}
    for method in METHODS:
        block = re.search(rf"\({method}\)(.*?)(?=\n\s*\n|\Z)", out.stdout, re.S)
        if not block:
            sys.exit(f"./p3 {prefix} printed no ({method}) results")
        text = block.group(0)
        subset = re.search(r"subset:\s*\{([^}]*)\}", text).group(1)
        space = re.search(r"Space Taken:\s*(\d+)", text)
        results[method] = {
            "value": int(re.search(r"value:\s*(-?\d+)", text).group(1)),
            "subset": [int(x) for x in re.findall(r"\d+", subset)],
            "ops": int(re.search(r"Basic Ops:\s*(\d+)", text).group(1)),
            "space": int(space.group(1)) if space else None,
        }
    return results


def order_details(group, weights, values):
    """Wine variety, cases and distance per order, if wine.sqlite matches the data files."""
    if not DB_PATH.exists():
        return None
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    try:
        rows = conn.execute(
            "SELECT o.cases, o.kg, o.value, o.route_km, w.variety, w.price "
            "FROM orders o JOIN wines w ON w.id = o.wine_id WHERE o.grp = ? ORDER BY o.item",
            (group,)).fetchall()
    except sqlite3.Error:
        return None
    finally:
        conn.close()
    if [r[2] for r in rows] != values or not (
            [r[0] for r in rows] == weights or [r[1] for r in rows] == weights):
        return None
    return [{"cases": c, "kg": kg, "km": round(km, 1), "variety": variety, "price": price}
            for c, kg, _, km, variety, price in rows]


def memory(method, result, n, W):
    """Memory used by each method, in the unit the spec reports for it."""
    if method in ("1a", "1b"):
        return (n + 1) * (W + 1), "table cells"
    if method == "1c":
        return result["space"], "hash entries"
    return n, "items"


def analyse(scenario):
    num, title, group, _, unit, *_ = scenario
    prefix = f"p{num:02d}"
    weights = read_numbers(DATA / f"{prefix}_w.txt")
    values = read_numbers(DATA / f"{prefix}_v.txt")
    W = read_numbers(DATA / f"{prefix}_c.txt")[0]
    n = len(weights)
    results = run_p3(prefix)
    best = results["1a"]["value"]

    methods = []
    for method, r in results.items():
        mem, mem_unit = memory(method, r, n, W)
        methods.append({
            "method": method, "name": METHODS[method], "value": r["value"],
            "lost": best - r["value"], "lost_pct": round(100 * (best - r["value"]) / best, 2),
            "optimal": r["value"] == best, "ops": r["ops"], "memory": mem,
            "memory_unit": mem_unit, "subset": r["subset"],
            "load": sum(weights[i - 1] for i in r["subset"]),
        })
    methods.sort(key=lambda m: (m["lost"], m["ops"], m["memory"]))
    for rank, m in enumerate(methods, 1):
        m["rank"] = rank

    winner = methods[0]
    greedy = min((m for m in methods if not m["method"].startswith("1")), key=lambda m: m["ops"])
    details = order_details(group, weights, values)
    chosen, greedy_chosen = set(winner["subset"]), set(greedy["subset"])
    orders = []
    for i, (w, v) in enumerate(zip(weights, values), 1):
        order = {"item": i, "weight": w, "value": v, "loaded": i in chosen,
                 "greedy_loaded": i in greedy_chosen}
        if details:
            order.update(details[i - 1])
        orders.append(order)

    return {
        "id": prefix, "title": title, "unit": unit, "capacity": W, "n": n,
        "demand": sum(weights), "optimal_value": best, "methods": methods,
        "winner": winner["method"], "greedy": greedy["method"],
        "full_table": (n + 1) * (W + 1), "orders": orders,
        "labelled": details is not None,
    }


def analyse_all():
    return [analyse(scenario) for scenario in SCENARIOS]


def money(x):
    return f"${x:,.0f}"


def print_case(case):
    unit = case["unit"]
    print(f"\n{case['id']}  {case['title']}")
    print(f"     {case['n']} orders, {case['demand']:,} {unit} ordered, truck holds "
          f"{case['capacity']:,} {unit} ({100 * case['capacity'] / case['demand']:.0f}% of demand)\n")
    print(f"  {'Rank':<5}{'Method':<24}{'Value':>10}{'Lost':>16}{'Basic ops':>12}  Memory")
    for m in case["methods"]:
        lost = "optimal" if m["optimal"] else f"{money(m['lost'])} ({m['lost_pct']}%)"
        print(f"  {m['rank']:<5}{m['method'] + ' ' + m['name']:<24}{money(m['value']):>10}"
              f"{lost:>16}{m['ops']:>12,}  {m['memory']:,} {m['memory_unit']}")

    by = {m["method"]: m for m in case["methods"]}
    win, greedy, table = by[case["winner"]], by[case["greedy"]], by["1a"]
    print(f"\n  Winner: {win['method']} {win['name']}, optimal with "
          f"{table['ops'] / win['ops']:.1f}x fewer counted basic ops than the full table.")
    print(f"  Fewest ops: {greedy['method']} {greedy['name']} loses {money(greedy['lost'])} "
          f"({greedy['lost_pct']}%) but counts {win['ops'] / greedy['ops']:.0f}x fewer ops "
          f"than the winner.")
    print("  Note: ops are each method's own counter (1c counts hash-chain comparisons); "
          "1b and 1c solve the same states.")
    loaded = [o for o in case["orders"] if o["loaded"]]
    print(f"  Truck: {len(loaded)} of {case['n']} orders loaded, {win['load']:,} / "
          f"{case['capacity']:,} {unit} ({100 * win['load'] / case['capacity']:.1f}% full), "
          f"{case['n'] - len(loaded)} left at the dock.")


def write_report(cases):
    OUTPUT.mkdir(exist_ok=True)
    GRAPHS.mkdir(exist_ok=True)
    (OUTPUT / "signature_results.json").write_text(json.dumps(cases, indent=1))

    with (GRAPHS / "ops_by_case.csv").open("w", newline="") as f:
        out = csv.writer(f)
        out.writerow(["case", "n", "W"] + list(METHODS))
        for c in cases:
            ops = {m["method"]: m["ops"] for m in c["methods"]}
            out.writerow([c["id"], c["n"], c["capacity"]] + [ops[k] for k in METHODS])
    with (GRAPHS / "greedy_loss.csv").open("w", newline="") as f:
        out = csv.writer(f)
        out.writerow(["case", "optimal_value", "greedy_value", "lost_usd", "lost_pct"])
        for c in cases:
            g = next(m for m in c["methods"] if m["method"] == c["greedy"])
            out.writerow([c["id"], c["optimal_value"], g["value"], g["lost"], g["lost_pct"]])
    with (GRAPHS / "hashed_dp_space.csv").open("w", newline="") as f:
        out = csv.writer(f)
        out.writerow(["case", "full_table_cells", "hash_entries", "percent_of_table"])
        for c in cases:
            h = next(m for m in c["methods"] if m["method"] == "1c")
            out.writerow([c["id"], c["full_table"], h["memory"],
                          round(100 * h["memory"] / c["full_table"], 2)])
    written = [OUTPUT / "signature_results.json", GRAPHS / "ops_by_case.csv",
               GRAPHS / "greedy_loss.csv", GRAPHS / "hashed_dp_space.csv"]
    return written + draw_charts(cases)


def draw_charts(cases):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        print("matplotlib is not installed, so only the CSV files were written for graphs/.")
        return []

    blue, orange, grid = "#257de0", "#f47230", "#e6e6e6"
    labels = [c["id"] for c in cases]

    def style(ax, title):
        ax.set_title(title, loc="left", fontsize=12)
        ax.spines[["top", "right"]].set_visible(False)
        ax.grid(axis="x", color=grid)
        ax.set_axisbelow(True)

    files = []
    offsets = dict(zip(METHODS, (-0.3, -0.15, 0, 0.15, 0.3)))
    fig, ax = plt.subplots(figsize=(8, 5))
    for row, c in enumerate(cases):
        for m in c["methods"]:
            exact = m["method"].startswith("1")
            y = row + offsets[m["method"]]
            ax.scatter(m["ops"], y, s=60, color=blue if exact else orange,
                       edgecolor="white", linewidth=1.5, zorder=3)
            ax.annotate(m["method"], (m["ops"], y), xytext=(7, 0), textcoords="offset points",
                        va="center", fontsize=7)
    ax.set_xscale("log")
    ax.set_yticks(range(len(cases)), labels)
    ax.invert_yaxis()
    ax.set_xlabel("basic operations (log scale)")
    ax.scatter([], [], color=blue, label="exact DP (1a, 1b, 1c)")
    ax.scatter([], [], color=orange, label="greedy (2a, 2b)")
    ax.legend(frameon=False, loc="lower right", fontsize=8)
    style(ax, "Work per algorithm on each wine case")
    fig.tight_layout()
    files.append(GRAPHS / "ops_by_case.png")
    fig.savefig(files[-1], dpi=150)

    for name, title, key, fmt in (
            ("greedy_loss", "Dollars greedy leaves on the dock", "lost", "${:,.0f}  ({:.2f}%)"),
            ("hashed_dp_space", "States the hashed DP stored, as % of the full DP table", "pct",
             "{:.1f}%")):
        fig, ax = plt.subplots(figsize=(8, 3))
        vals, texts = [], []
        for c in cases:
            if key == "lost":
                g = next(m for m in c["methods"] if m["method"] == c["greedy"])
                vals.append(g["lost"])
                texts.append(fmt.format(g["lost"], g["lost_pct"]))
            else:
                h = next(m for m in c["methods"] if m["method"] == "1c")
                pct = 100 * h["memory"] / c["full_table"]
                vals.append(pct)
                texts.append(fmt.format(pct))
        bars = ax.barh(labels, vals, color=orange if key == "lost" else blue, height=0.55)
        ax.bar_label(bars, texts, padding=4, fontsize=8)
        ax.invert_yaxis()
        ax.set_xlim(0, max(vals) * 1.3)
        if key == "lost":
            ax.xaxis.set_major_formatter(lambda x, _: f"${x:,.0f}")
        style(ax, title)
        fig.tight_layout()
        files.append(GRAPHS / f"{name}.png")
        fig.savefig(files[-1], dpi=150)
    plt.close("all")
    return files


def report():
    cases = analyse_all()
    for case in cases:
        print_case(case)
    print("\nWrote:")
    for path in write_report(cases):
        print(f"  {path.relative_to(ROOT)}")


def menu():
    print("Wine dispatch: which knapsack algorithm should load the truck?")
    while True:
        print()
        for index, (num, title, *_) in enumerate(SCENARIOS, 1):
            print(f"  {index}. p{num:02d}  {title}")
        print(f"  {len(SCENARIOS) + 1}. All cases, and write output/ and graphs/")
        print(f"  {len(SCENARIOS) + 2}. Open the results web page")
        print("  0. Quit")
        try:
            choice = input("Choice: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if choice == "0":
            return
        if choice.isdigit() and 1 <= int(choice) <= len(SCENARIOS):
            print_case(analyse(SCENARIOS[int(choice) - 1]))
        elif choice == str(len(SCENARIOS) + 1):
            report()
        elif choice == str(len(SCENARIOS) + 2):
            import wine_web
            wine_web.serve()
            return
        else:
            print("Please choose one of the numbers above.")


def main():
    if "--report" in sys.argv:
        report()
    elif "--web" in sys.argv:
        import wine_web
        wine_web.serve()
    else:
        menu()


if __name__ == "__main__":
    main()
