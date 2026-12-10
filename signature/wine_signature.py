#!/usr/bin/env python3
"""Signature task: which knapsack algorithm should a winery dispatcher run?

Each winery truck-loading case p20-p24 (built by wine_pipeline.py) is a 0/1 knapsack:
orders are items, the truck's payload is the capacity. For every case this runs ./p3,
collects value, basic operations and memory for 1a, 1b, 1c, 2a and 2b, and ranks the
methods: optimal value first, then least memory in bytes, then fewest basic operations.
Memory decides before operations because each method counts a different kind of step
(1c counts hash-chain comparisons), while bytes compare directly.

    python3 signature/wine_signature.py            menu (./p3 with no argument opens it too)
    python3 signature/wine_signature.py --report   print every case, write output/ and graphs/
    python3 signature/wine_signature.py --sweep    1c at several bucket counts and three hashes,
                                                   on p08 and p21-p23 (about 3 minutes, p08 is big)
    python3 signature/wine_signature.py --sources  solve p21 from files, SQLite and the live API
    python3 signature/wine_signature.py --web      open the wine truck planner page (same as wine_web.py)

Add --source files|sqlite|api to --report to change where the cases come from
(see wine_sources.py). The default is the committed data/pNN files, labelled with wine
variety and delivery distance when signature/wine.sqlite describes the same orders.
Whatever the source, the case is handed to the unchanged ./p3 as three integer files.
"""
import csv
import json
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from wine_numbers import percent, percent_text
from wine_pipeline import SCENARIOS
from wine_sources import (ApiSource, FileSource, SourceUnavailable, SqliteSource, default_source,
                          scenario_for, source_argument)

ROOT = Path(__file__).resolve().parent.parent
OUTPUT = ROOT / "output"
GRAPHS = ROOT / "graphs"

METHODS = {
    "1a": "Traditional DP",
    "1b": "Memory-function DP",
    "1c": "Hashed DP",
    "2a": "Sort-based greedy",
    "2b": "Heap-based greedy",
}

# The hash functions ./p3 --sweep compares, in the order it prints them.
HASHES = {
    "vanilla": "Vanilla",
    "bit-concat": "Bit concatenation",
    "project": "Project (multiplicative)",
}
K_KINDS = {"prime": "prime k", "pow2": "power-of-two k"}
GRADED_MAX_BUCKETS = 4000037             # 1c's graded k = n*W, capped here (DynamicPrograms.cpp)
SWEEP_COURSE_CASE = "p08"                  # the largest course case
SWEEP_WINE_CASES = ("p21", "p22", "p23")   # the kg cases, where the table is large


class SolverError(Exception):
    """./p3 gave no usable answer: missing binary, crash, timeout or unexpected output."""


def find_solver():
    # A project folder shared with WSL can hold both builds: `p3` (Linux) and `p3.exe` (Windows).
    # Try this platform's own build first so neither one shadows the other.
    for name in (("p3.exe", "p3") if os.name == "nt" else ("p3", "p3.exe")):
        path = ROOT / name
        if path.exists() and os.access(path, os.X_OK):
            return path
    return None


def _wsl_path(path):
    path = Path(path).resolve()
    return "/mnt/" + path.drive[0].lower() + path.as_posix()[2:]


def solver_command(path, *args):
    """argv for ./p3. On Windows a Linux ELF is started through WSL."""
    path = Path(path)
    if os.name == "nt":
        try:
            head = path.read_bytes()[:4]
        except OSError:
            head = b""
        if head == b"\x7fELF":
            return ["wsl", "-e", _wsl_path(path), *args]
    return [str(path), *args]


def solver():
    path = find_solver()
    if path is None:
        sys.exit("./p3 was not found. Build it from the project folder with: make")
    return path


def run_method(method, weights, values, capacity, planner=True, timeout=60):
    """One existing method on one instance: `./p3 <case> --planner-method M` (or --method M).

    Used by the dispatch planner, which needs one method at a time. The instance is written
    as the usual three integer files in its own temporary folder. Every failure is raised as
    SolverError so a caller (such as the web server) can report it and keep running.
    Returns {value, subset, ops, space, buckets, aux_bytes}; subset holds local 1-based items.
    """
    if method not in METHODS:
        raise SolverError(f"unknown method {method!r}")
    path = find_solver()
    if path is None:
        raise SolverError("./p3 was not found. Build it from the project folder with: make")
    flag = "--planner-method" if planner else "--method"
    with tempfile.TemporaryDirectory(prefix="wine-dispatch-") as folder:
        base = Path(folder) / "ptrip"
        Path(f"{base}_c.txt").write_text(f"{int(capacity)}\n")
        Path(f"{base}_w.txt").write_text("".join(f"{int(w)}\n" for w in weights))
        Path(f"{base}_v.txt").write_text("".join(f"{int(v)}\n" for v in values))
        try:
            out = subprocess.run(solver_command(path, "ptrip", flag, method), cwd=folder,
                                 capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired as error:
            raise SolverError(f"{method} did not finish within {timeout} s") from error
        except OSError as error:
            raise SolverError(f"could not start ./p3: {error}") from error
    if out.returncode:
        detail = out.stderr.strip() or f"exit status {out.returncode}"
        raise SolverError(f"./p3 {flag} {method} failed: {detail}")
    return parse_method(out.stdout, method)


def parse_method(text, method):
    """The fields of one `--method`/`--planner-method` block, or SolverError."""
    def field(pattern, required=True):
        found = re.search(pattern, text, re.M)
        if not found and required:
            raise SolverError(f"./p3 printed no '{pattern}' line for {method}")
        return found.group(1) if found else None

    tag = re.escape(f"({method})")
    subset = field(rf"^{tag}[^\n]* Optimal subset: \{{([^}}]*)\}}\s*$")
    buckets = field(r"^\(1c\) Buckets: (\d+)\s*$", required=False)
    space = field(rf"^{tag}[^\n]* Space Taken: (\d+)\s*$", required=False)
    return {
        "value": int(field(rf"^{tag}[^\n]* Optimal value: (-?\d+)\s*$")),
        "subset": [int(x) for x in re.findall(r"-?\d+", subset)],
        "ops": int(field(rf"^{tag}[^\n]* Total Basic Ops: (\d+)\s*$")),
        "space": int(space) if space is not None else None,
        "buckets": int(buckets) if buckets is not None else None,
        "aux_bytes": int(field(rf"^{tag} Auxiliary bytes \(estimated\): (\d+)\s*$")),
    }


def run_solver(case, *flags, timeout=120):
    """Run the unchanged ./p3 on a case from any source and return what it printed.

    The case is written as the three integer files ./p3 always reads, in a temporary
    folder, so the solver cannot tell a file case from a database or API case.
    """
    with tempfile.TemporaryDirectory(prefix="wine-p3-") as folder:
        base = Path(folder) / case.prefix
        Path(f"{base}_c.txt").write_text(f"{case.capacity}\n")
        Path(f"{base}_w.txt").write_text("".join(f"{w}\n" for w in case.weights))
        Path(f"{base}_v.txt").write_text("".join(f"{v}\n" for v in case.values))
        out = subprocess.run(solver_command(solver(), case.prefix, *flags), cwd=folder,
                             capture_output=True, text=True, timeout=timeout)
    if out.returncode:
        sys.exit(f"./p3 {' '.join([case.prefix, *flags])} failed: {out.stderr.strip()}")
    return out.stdout


def run_p3(case):
    text = run_solver(case)
    results = {}
    for method in METHODS:
        block = re.search(rf"\({method}\)(.*?)(?=\n\s*\n|\Z)", text, re.S)
        if not block:
            sys.exit(f"./p3 {case.prefix} printed no ({method}) results")
        text_block = block.group(0)
        subset = re.search(r"subset:\s*\{([^}]*)\}", text_block).group(1)
        space = re.search(r"Space Taken:\s*(\d+)", text_block)
        results[method] = {
            "value": int(re.search(r"value:\s*(-?\d+)", text_block).group(1)),
            "subset": [int(x) for x in re.findall(r"\d+", subset)],
            "ops": int(re.search(r"Basic Ops:\s*(\d+)", text_block).group(1)),
            "space": int(space.group(1)) if space else None,
        }
    return results


def run_sweep(case):
    """./p3 --sweep on one case: 1c at several bucket counts k with every hash function."""
    text = run_solver(case, "--sweep", timeout=3600)

    def number(pattern):
        found = re.search(pattern, text)
        if not found:
            sys.exit(f"./p3 {case.prefix} --sweep printed no match for: {pattern}")
        return int(found.group(1))

    rows = [{"kind": kind, "hash": name, "k": int(k), "load": float(load),
             "comparisons": int(comparisons), "bytes": int(size), "pct_table": float(pct)}
            for kind, name, k, load, comparisons, size, pct in re.findall(
                r"^(prime|pow2)\s+(\S+)\s+(\d+)\s+([\d.]+)\s+(\d+)\s+(\d+)\s+([\d.]+)\s*$", text, re.M)]
    if not rows:
        sys.exit(f"./p3 {case.prefix} --sweep printed no sweep rows")
    return {
        "id": case.prefix, "title": case.title, "n": case.n, "capacity": case.capacity,
        "states": number(r"States stored by 1c = (\d+)"),
        "table_cells": number(r"Full table \(1a, 1b\) = (\d+) cells"),
        "table_bytes": number(r"cells = (\d+) bytes"),
        "entry_bytes": number(r"Bytes per entry = (\d+)"),
        "bucket_bytes": number(r"bytes per bucket = (\d+)"),
        "rows": rows,
    }


def sweep_cases(cases):
    """Sweeps for several cases at once, as {case id: sweep}. Each one is its own ./p3 process."""
    cases = list(cases)
    with ThreadPoolExecutor(max_workers=max(1, len(cases))) as pool:
        return {case.prefix: sweep for case, sweep in zip(cases, pool.map(run_sweep, cases))}


def load_cases(source=None):
    """Every wine case from one data source."""
    source = source or default_source()
    try:
        return source.cases()
    except SourceUnavailable as error:
        sys.exit(f"Cannot load the wine cases from {source.label}: {error}")


def memory(method, result, n, W):
    """Memory used by each method, in the unit the spec reports for it."""
    if method in ("1a", "1b"):
        return (n + 1) * (W + 1), "table cells"
    if method == "1c":
        return result["space"], "hash entries"
    return n, "items"


def tuned_row(sweep):
    """The sweep run with a prime k closest to one bucket per stored state (load 1)."""
    return min((row for row in sweep["rows"] if row["kind"] == "prime"),
               key=lambda row: abs(row["load"] - 1.0))


def memory_bytes(method, n, W, sweep):
    """Bytes each DP method needs, from the sizes ./p3 --sweep reports; None for greedy.

    1c is counted with its buckets, at the tuned k (about one bucket per stored state).
    """
    if method in ("1a", "1b"):
        return sweep["table_bytes"]
    if method == "1c":
        return tuned_row(sweep)["bytes"]
    return None


def analyse(case, sweep=None, results=None):
    """One case ranked. Pass its sweep and ./p3 results when they were already run."""
    weights, values, W, n = case.weights, case.values, case.capacity, case.n
    results = results or run_p3(case)
    sweep = sweep or run_sweep(case)
    best = results["1a"]["value"]

    methods = []
    for method, r in results.items():
        mem, mem_unit = memory(method, r, n, W)
        methods.append({
            "method": method, "name": METHODS[method], "value": r["value"],
            "lost": best - r["value"], "lost_pct": percent(best - r["value"], best, 2),
            "optimal": r["value"] == best, "ops": r["ops"], "memory": mem,
            "memory_unit": mem_unit, "bytes": memory_bytes(method, n, W, sweep),
            "subset": r["subset"], "load": sum(weights[i - 1] for i in r["subset"]),
        })
    # Bytes before ops: the op counters count different steps, bytes compare directly.
    # Greedy keeps only its n items, less than any DP, so it ranks as 0 bytes on a value tie.
    methods.sort(key=lambda m: (m["lost"], m["bytes"] or 0, m["ops"]))
    for rank, m in enumerate(methods, 1):
        m["rank"] = rank

    winner = methods[0]
    greedy = min((m for m in methods if not m["method"].startswith("1")), key=lambda m: m["ops"])
    chosen, greedy_chosen = set(winner["subset"]), set(greedy["subset"])
    orders = []
    for i, (w, v) in enumerate(zip(weights, values), 1):
        order = {"item": i, "weight": w, "value": v, "loaded": i in chosen,
                 "greedy_loaded": i in greedy_chosen}
        if case.details:
            order.update(case.details[i - 1])
        orders.append(order)

    return {
        "id": case.prefix, "title": case.title, "unit": case.unit, "capacity": W, "n": n,
        "demand": sum(weights), "optimal_value": best, "methods": methods,
        "winner": winner["method"], "greedy": greedy["method"],
        "full_table": (n + 1) * (W + 1), "orders": orders,
        "table_bytes": sweep["table_bytes"], "tuned_k": tuned_row(sweep)["k"],
        "graded_k": min(n * W, GRADED_MAX_BUCKETS),
        "graded_1c_bytes": min(n * W, GRADED_MAX_BUCKETS) * sweep["bucket_bytes"]
                           + sweep["states"] * sweep["entry_bytes"],
        "labelled": case.details is not None, "source": case.origin,
    }


def light_sweep(case, results):
    """A one-row stand-in for ./p3 --sweep, used for the biweekly cases to keep startup short."""
    n, W = case.n, case.capacity
    cells = (n + 1) * (W + 1)
    states = results["1c"]["space"] or cells
    entry_b, bucket_b, cell_b = 24, 8, 4
    k = max(1, states)
    bytes_ = states * entry_b + k * bucket_b
    return {
        "id": case.prefix, "title": case.title, "n": n, "capacity": W, "light": True,
        "states": states, "table_cells": cells, "table_bytes": cells * cell_b,
        "entry_bytes": entry_b, "bucket_bytes": bucket_b,
        "rows": [{"kind": "prime", "hash": "vanilla", "k": k, "load": 1.0,
                  "comparisons": results["1c"]["ops"], "bytes": bytes_,
                  "pct_table": percent(bytes_, max(1, cells * cell_b), 2)}],
    }


def analyse_all(source=None, cases=None):
    """Every case analysed; the 1c sweeps run in the background while ./p3 solves each case.

    Full ./p3 --sweep stays on the graded p20–p24 cases. Biweekly p25–p28 get a light
    stand-in built from the graded 1c run so the page still has memory figures.
    """
    cases = list(cases if cases is not None else load_cases(source))
    graded = [c for c in cases if int(c.prefix[1:]) <= 24]
    with ThreadPoolExecutor(max_workers=1) as pool:
        sweeping = pool.submit(sweep_cases, graded)
        runs = [(case, run_p3(case)) for case in cases]
        sweeps = sweeping.result()
    for case, run in runs:
        if case.prefix not in sweeps:
            sweeps[case.prefix] = light_sweep(case, run)
    return [analyse(case, sweeps[case.prefix], run) for case, run in runs], sweeps


def money(x):
    return f"${x:,.0f}"


def print_case(case):
    unit = case["unit"]
    print(f"\n{case['id']}  {case['title']}")
    print(f"     {case['n']} orders, {case['demand']:,} {unit} ordered, truck holds "
          f"{case['capacity']:,} {unit} ({percent_text(case['capacity'], case['demand'], 0)} of demand)")
    print(f"     loaded from {case['source']}\n")
    print(f"  {'Rank':<5}{'Method':<24}{'Value':>10}{'Lost':>16}{'Basic ops':>12}  Memory")
    for m in case["methods"]:
        lost = "optimal" if m["optimal"] else f"{money(m['lost'])} ({m['lost_pct']}%)"
        print(f"  {m['rank']:<5}{m['method'] + ' ' + m['name']:<24}{money(m['value']):>10}"
              f"{lost:>16}{m['ops']:>12,}  "
              + (f"{m['bytes']:,} bytes ({m['memory']:,} {m['memory_unit']})" if m["bytes"]
                 else f"{m['memory']:,} {m['memory_unit']}"))

    by = {m["method"]: m for m in case["methods"]}
    win, greedy, table = by[case["winner"]], by[case["greedy"]], by["1a"]
    hashed, kept = by["1c"], by["1b"]
    if win["method"] == "1c":
        why = (f"{win['bytes']:,} bytes, {percent_text(win['bytes'], case['table_bytes'], 0)} of the full "
               f"table, with {case['tuned_k']:,} buckets")
    else:
        why = (f"hashing would take {hashed['bytes'] / kept['bytes']:.1f}x the memory, and 1b counts "
               f"{table['ops'] / kept['ops']:.1f}x fewer ops than 1a in the same table")
    print(f"\n  Winner: {win['method']} {win['name']}, optimal; {why}.")
    print(f"  Fewest ops: {greedy['method']} {greedy['name']} loses {money(greedy['lost'])} "
          f"({greedy['lost_pct']}%) but counts {win['ops'] / greedy['ops']:.0f}x fewer ops "
          f"than the winner.")
    print("  Note: ops are each method's own counter (1c counts hash-chain comparisons); "
          "1b and 1c solve the same states, so memory decides between them.")
    loaded = [o for o in case["orders"] if o["loaded"]]
    print(f"  Truck: {len(loaded)} of {case['n']} orders loaded, {win['load']:,} / "
          f"{case['capacity']:,} {unit} ({percent_text(win['load'], case['capacity'], 1)} full), "
          f"{case['n'] - len(loaded)} left at the dock.")


def sweep_lines(sweep, kind):
    """One line per bucket count k of this kind: its load, memory and comparisons per hash."""
    lines = {}
    for row in sweep["rows"]:
        if row["kind"] == kind:
            line = lines.setdefault(row["k"], {"k": row["k"], "load": row["load"],
                                               "pct_table": row["pct_table"]})
            line[row["hash"]] = row["comparisons"]
    return sorted(lines.values(), key=lambda line: -line["k"])


def worst_ratios(sweep, kind):
    """For each hash, its worst case against the best hash at the same k."""
    lines = sweep_lines(sweep, kind)
    return {name: max(line[name] / max(1, min(line[h] for h in HASHES)) for line in lines)
            for name in HASHES}


def print_sweep(sweep):
    print(f"\n{sweep['id']}  1c bucket-count sweep: n = {sweep['n']}, W = {sweep['capacity']:,}")
    print(f"     {sweep['states']:,} states stored (1b computes the same ones); "
          f"full table {sweep['table_cells']:,} cells")
    for kind, title in K_KINDS.items():
        print(f"\n  {title:<16}{'k':>11}{'load':>7}" + "".join(f"{h:>13}" for h in HASHES)
              + "   memory vs full table")
        for line in sweep_lines(sweep, kind):
            print(f"  {'':<16}{line['k']:>11,}{line['load']:>7.2f}"
                  + "".join(f"{line[h]:>13,}" for h in HASHES) + f"   {percent_text(line['pct_table'], 100, 0)}")
        ratios = worst_ratios(sweep, kind)
        print("  worst case against the best hash at the same k: "
              + ", ".join(f"{name} {ratio:.1f}x" for name, ratio in ratios.items()))
    shares = [row["pct_table"] for row in sweep["rows"]]
    verdict = ("smaller than the full table at every k" if max(shares) < 100 else
               "larger than the full table at every k" if min(shares) >= 100 else
               "smaller than the full table only for the smaller k")
    print(f"\n  Memory: {percent_text(min(shares), 100, 0)} to {percent_text(max(shares), 100, 0)} of the full table, {verdict} "
          f"({sweep['entry_bytes']} bytes per stored state, {sweep['bucket_bytes']} per bucket, "
          f"4 per table cell).")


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
                          percent(h["memory"], c["full_table"], 2)])
    written = [OUTPUT / "signature_results.json", GRAPHS / "ops_by_case.csv",
               GRAPHS / "greedy_loss.csv", GRAPHS / "hashed_dp_space.csv"]
    return written + draw_charts(cases)


def write_sweep(sweeps):
    OUTPUT.mkdir(exist_ok=True)
    GRAPHS.mkdir(exist_ok=True)
    (OUTPUT / "hash_sweep.json").write_text(json.dumps(sweeps, indent=1))
    with (GRAPHS / "hash_sweep.csv").open("w", newline="") as f:
        out = csv.writer(f)
        out.writerow(["case", "n", "W", "states_stored", "full_table_cells", "k_kind", "hash", "k",
                      "load", "comparisons", "bytes", "percent_of_table_bytes"])
        for s in sweeps:
            for row in s["rows"]:
                out.writerow([s["id"], s["n"], s["capacity"], s["states"], s["table_cells"],
                              row["kind"], row["hash"], row["k"], row["load"], row["comparisons"],
                              row["bytes"], row["pct_table"]])
    return [OUTPUT / "hash_sweep.json", GRAPHS / "hash_sweep.csv"] + draw_sweep_chart(sweeps)


def pyplot():
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        print("matplotlib is not installed, so only the CSV files were written for graphs/.")
        return None
    return plt


def draw_charts(cases):
    plt = pyplot()
    if plt is None:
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
                vals.append(100 * h["memory"] / c["full_table"])
                texts.append(percent_text(h["memory"], c["full_table"], 1))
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


def draw_sweep_chart(sweeps):
    """1c k vs ops: one row per case, prime k on the left and power-of-two k on the right."""
    plt = pyplot()
    if plt is None:
        return []

    colors = dict(zip(HASHES, ("#257de0", "#f47230", "#2a9d5c")))
    fig, axes = plt.subplots(len(sweeps), 2, figsize=(9, 2.7 * len(sweeps) + 0.6), squeeze=False)
    for row, sweep in enumerate(sweeps):
        counts = [r["comparisons"] for r in sweep["rows"]] + [sweep["states"]]
        low, high = min(counts) / 1.6, max(counts) * 1.6
        for col, (kind, title) in enumerate(K_KINDS.items()):
            ax = axes[row][col]
            lines = sweep_lines(sweep, kind)
            for name, label in HASHES.items():
                ax.plot([line["k"] for line in lines], [line[name] for line in lines],
                        marker="o", markersize=3.5, linewidth=1.5, color=colors[name], label=label)
            ax.axhline(sweep["states"], color="#888888", linestyle="--", linewidth=1,
                       label="states stored (what 1b counts)")
            ax.set_xscale("log")
            ax.set_yscale("log")
            ax.set_ylim(low, high)
            ax.set_title(f"{sweep['id']}, {title}", loc="left", fontsize=10)
            ax.spines[["top", "right"]].set_visible(False)
            ax.grid(color="#e6e6e6")
            ax.set_axisbelow(True)
            ax.tick_params(labelsize=8)
            if col == 0:
                ax.set_ylabel("key comparisons", fontsize=9)
            if row == len(sweeps) - 1:
                ax.set_xlabel("buckets k (log scale)", fontsize=9)
    handles, labels = axes[0][0].get_legend_handles_labels()
    height = fig.get_figheight()
    fig.suptitle("1c hashed DP: key comparisons against the number of buckets k", x=0.02,
                 y=1 - 0.12 / height, ha="left", va="top", fontsize=12)
    fig.legend(handles, labels, loc="upper left", bbox_to_anchor=(0.012, 1 - 0.42 / height),
               ncol=4, frameon=False, fontsize=8)
    fig.tight_layout(rect=(0, 0, 1, 1 - 0.75 / height))
    path = GRAPHS / "hash_sweep.png"
    fig.savefig(path, dpi=150)
    plt.close(fig)
    return [path]


def report(source=None):
    cases, _ = analyse_all(source)
    for case in cases:
        print_case(case)
    print("\nWrote:")
    for path in write_report(cases):
        print(f"  {path.relative_to(ROOT)}")


def sweep_report(source=None):
    """The k-sweep on the largest course case and the kg wine cases, with its CSV, JSON and graph."""
    source = source or default_source()
    try:
        cases = [FileSource().read(SWEEP_COURSE_CASE, "Largest course case")]
        cases += [source.load(scenario_for(prefix)) for prefix in SWEEP_WINE_CASES]
    except SourceUnavailable as error:
        sys.exit(f"Cannot load the sweep cases: {error}")
    names = ", ".join(case.prefix for case in cases)
    print(f"Running ./p3 --sweep on {names}. {SWEEP_COURSE_CASE} is large, so this takes "
          "about 3 minutes ...", flush=True)
    by_id = sweep_cases(cases)
    sweeps = [by_id[case.prefix] for case in cases]
    for sweep in sweeps:
        print_sweep(sweep)
    print("\nWrote:")
    for path in write_sweep(sweeps):
        print(f"  {path.relative_to(ROOT)}")


def api_pages():
    if "--pages" not in sys.argv:
        return 2
    try:
        return max(1, int(sys.argv[sys.argv.index("--pages") + 1]))
    except (IndexError, ValueError):
        sys.exit("--pages needs a number, for example: --pages 30")


def compare_sources(prefixes=("p21",), pages=2):
    """Solve the same cases from every data source with the same ./p3 (Idea 2, part 3)."""
    sources = [FileSource(), SqliteSource(), ApiSource(pages=pages)]
    print("One solver, three data sources. Each case is loaded through the DataSource")
    print("interface and handed to the same ./p3.\n")
    print(f"  {'Case':<6}{'Source':<8}{'n':>5}{'W':>8}{'Optimal':>11}{'Greedy':>11}  Loaded from")
    for prefix in prefixes:
        scenario = scenario_for(prefix)
        seen = {}
        for source in sources:
            try:
                case = source.load(scenario)
            except SourceUnavailable as error:
                print(f"  {prefix:<6}{source.name:<8}unavailable: {error}")
                continue
            results = run_p3(case)
            seen[source.name] = (case.capacity, case.weights, case.values)
            print(f"  {prefix:<6}{source.name:<8}{case.n:>5}{case.capacity:>8,}"
                  f"{money(results['1a']['value']):>11}{money(results['2a']['value']):>11}"
                  f"  {case.origin}")
        for other in ("sqlite", "api"):
            if "files" in seen and other in seen:
                same = seen["files"] == seen[other]
                print(f"  {prefix}: files and {other} hold "
                      f"{'the same orders' if same else 'different orders'}.")
        print()
    print(f"The API source fetched {pages} page(s) of wines live. With --pages 30 it rebuilds the")
    print("same orders as the database; with fewer pages it is a fresh sample. ./p3 never changed.")


def menu(source=None):
    print("Wine dispatch: which knapsack algorithm should load the truck?")
    extra = len(SCENARIOS)
    while True:
        print()
        for index, (num, title, *_) in enumerate(SCENARIOS, 1):
            print(f"  {index}. p{num:02d}  {title}")
        print(f"  {extra + 1}. All cases, and write output/ and graphs/")
        print(f"  {extra + 2}. Open the wine truck planner web page")
        print(f"  {extra + 3}. 1c bucket-count sweep on p08 and p21-p23 (about 3 minutes)")
        print(f"  {extra + 4}. Same case from files, SQLite and the live API")
        print("  0. Quit")
        try:
            choice = input("Choice: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if choice == "0":
            return
        if choice.isdigit() and 1 <= int(choice) <= extra:
            source = source or default_source()
            try:
                print_case(analyse(source.load(SCENARIOS[int(choice) - 1])))
            except SourceUnavailable as error:
                print(f"Cannot load that case from {source.label}: {error}")
        elif choice == str(extra + 1):
            report(source)
        elif choice == str(extra + 2):
            import wine_web
            wine_web.serve()
            return
        elif choice == str(extra + 3):
            sweep_report(source)
        elif choice == str(extra + 4):
            compare_sources()
        else:
            print("Please choose one of the numbers above.")


def main():
    source = source_argument()
    if "--report" in sys.argv:
        report(source)
    elif "--sweep" in sys.argv:
        sweep_report(source)
    elif "--sources" in sys.argv:
        compare_sources([f"p{s[0]:02d}" for s in SCENARIOS] if "--all" in sys.argv else ("p21",),
                        api_pages())
    elif "--web" in sys.argv:
        import wine_web
        wine_web.serve()
    else:
        menu(source)


if __name__ == "__main__":
    main()
