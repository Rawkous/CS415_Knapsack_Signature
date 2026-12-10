#!/usr/bin/env python3
"""Get everything the web page needs ready. `make web-setup` runs this after building ./p3.

    python3 signature/web_setup.py              every step below
    python3 signature/web_setup.py --no-edges   skip the edge-case scan

  1. Python      3.8 or newer with sqlite3. Only the standard library is used: nothing to install.
  2. Solver      ./p3 is built and solves a tiny known instance correctly with all five methods.
  3. Catalog     signature/wine.sqlite holds the wine catalog. If it does not, it is fetched once
                 from the Hugging Face datasets API (needs the network).
  4. Edge cases  the distances in EDGE_SCAN["precompute_miles"] are scanned into
                 output/edge_cases.json. The page's edge-case buttons are picked from these
                 saved scans; other distances can be scanned with wine_edges.py --miles.

Every step that is already done is skipped, so running it again is quick. On a failure it says
what to do and exits with status 1.

Written with AI assistance as part of the signature extension (see README).
"""
import sys

if sys.version_info < (3, 8):
    sys.exit("web-setup: Python 3.8 or newer is needed (this is %d.%d)." % sys.version_info[:2])

import subprocess  # noqa: E402
import time  # noqa: E402
from pathlib import Path  # noqa: E402

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))


def say(step, text):
    print(f"web-setup: {step:<10} {text}", flush=True)


def fail(step, text):
    print(f"web-setup: {step:<10} FAILED. {text}", file=sys.stderr, flush=True)
    sys.exit(1)


def check_python():
    try:
        import sqlite3
    except ImportError:
        fail("python", "This Python has no sqlite3 module. Install a full CPython 3 build.")
    say("python", f"{sys.version.split()[0]} with SQLite {sqlite3.sqlite_version} ({sys.executable})")


def check_solver():
    from wine_signature import SolverError, find_solver, run_method
    path = find_solver()
    if path is None:
        fail("solver", "./p3 was not found. Build it from the project folder with: make")
    # Weights 600, 500, 500, 300 into 1,000 kg: exact fills it (items 2 and 3), the planner's greedy
    # takes the heaviest first and stops at 900 (items 1 and 4).
    weights, want = [600, 500, 500, 300], {"exact": (1000, [2, 3]), "greedy": (900, [1, 4])}
    runs = {}
    for method in ("1a", "1b", "1c", "2a", "2b"):
        try:
            got = runs[method] = run_method(method, weights, weights, 1000)
        except SolverError as error:
            fail("solver", f"{path.name} {method}: {error}. Rebuild with: make clean && make")
        expected = want["greedy" if method.startswith("2") else "exact"]
        if (got["value"], got["subset"]) != expected:
            fail("solver", f"{path.name} {method} returned {got['value']} {got['subset']}, expected {expected}.")
    say("solver", f"{path.name} answers a known instance correctly with 1a, 1b, 1c, 2a and 2b")
    # The page's "table cells used" for 1b is its counter minus the backtrack steps. That holds only
    # while 1b counts one per cell filled plus one per backtrack step; 1c stores exactly those cells.
    from wine_dispatch import backtrack_steps
    cells_1b = runs["1b"]["ops"] - backtrack_steps(runs["1b"]["subset"], weights, 1000)
    if cells_1b != runs["1c"]["space"]:
        fail("solver", f"1b's table cells ({cells_1b}) no longer match the states 1c stores ({runs['1c']['space']}): "
                       "the 1b counter changed, so the page's 1b cell count would be wrong.")
    say("solver", f"1b's table cells (counter minus backtrack steps) match 1c's stored states ({cells_1b})")


def check_catalog():
    from wine_sources import CATALOG_SETUP_COMMAND, WineCatalog
    status = WineCatalog().status()
    if status["ready"]:
        say("catalog", f"{status['path']}: {status['wines']:,} wines ({status['sparkling']} sparkling)")
        return
    say("catalog", f"not ready ({status['message']}); fetching it from the Hugging Face datasets API ...")
    started = time.monotonic()
    code = subprocess.call([sys.executable, str(HERE / "wine_pipeline.py"), "fetch", "--refresh"], cwd=ROOT)
    status = WineCatalog().status()
    if code or not status["ready"]:
        fail("catalog", "The wine catalog could not be fetched. The Hugging Face API is sometimes busy "
                        "(HTTP 503) for a few minutes: run `make web-setup` again. If you have "
                        "signature/wine.sqlite from another copy of this project, copy it in instead. "
                        f"The catalog step alone is: {CATALOG_SETUP_COMMAND}")
    say("catalog", f"fetched {status['wines']:,} wines in {time.monotonic() - started:.0f} s")


def scan_edges():
    import wine_dispatch_config as cfg
    from wine_dispatch import PlannerError
    from wine_edges import CACHE, EdgeCache
    cache = EdgeCache()
    for miles in cfg.EDGE_SCAN["precompute_miles"]:
        try:
            record = cache.get(miles, progress=lambda text: say("edges", text))
        except PlannerError as error:
            fail("edges", f"{error}")
        state = "already scanned" if record["cached"] else f"scanned in {record['seconds']} s"
        say("edges", f"{record['miles']} mi: {len(record['edges'])} edge case(s), {state}")
    say("edges", f"saved in {CACHE.relative_to(ROOT)}")


def main():
    check_python()
    check_solver()
    check_catalog()
    if "--no-edges" not in sys.argv:
        scan_edges()
    make = "mingw32-make" if sys.platform == "win32" else "make"
    print(f"web-setup: ready. Start the page with `{make} web` "
          "(or: python3 signature/wine_web.py) and open http://127.0.0.1:8000", flush=True)


if __name__ == "__main__":
    main()
