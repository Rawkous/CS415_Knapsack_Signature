#!/usr/bin/env python3
"""Winery truck-loading data pipeline for the signature task (Idea 2).

    Public API  ->  SQLite (signature/wine.sqlite)  ->  data/pNN_{c,w,v}.txt  ->  ./p3 NN

Steps (run all with `python3 signature/wine_pipeline.py all`):
  fetch   Pull California wine prices from the Hugging Face datasets API
          (WineEnthusiast "Wine Reviews", GroNLP/ik-nlp-22_winemag) into the `wines` table.
          Also copies straight-line delivery distances (route_km) from WineLedger's geo cache
          into the `distances` table, if that database is found.
  orders  Generate pending orders for each scenario into the `orders` table.
  export  Write each scenario as a p3 input (pNN_c.txt, pNN_w.txt, pNN_v.txt) under data/.

Real figures: bottle prices (API), distances (WineLedger), packed case weight about 16 kg still /
21 kg sparkling, truck payload 4,536 kg (26 ft non-CDL, 10,000 lb) or 7,711 kg (CDL, 17,000 lb).
Assumptions: order sizes, wholesale share of retail (2/3), delivery cost ($2.50 per km, round trip).

Only the Python standard library is used. ./p3 never touches the network or the database.
"""
import argparse
import json
import random
import sqlite3
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "signature" / "wine.sqlite"
DATA_DIR = ROOT / "data"
GEO_CACHE = Path.home() / "WineLedger" / "data" / "geo_cache.sqlite"

API_URL = "https://datasets-server.huggingface.co/filter"
DATASET = "GroNLP/ik-nlp-22_winemag"
WHERE = "\"province\"='California' AND \"price\" IS NOT NULL"
PAGE_SIZE = 100  # API maximum per request

WHOLESALE_SHARE = 2 / 3
COST_PER_KM = 2.50
FALLBACK_KM = 15.0  # used only when no WineLedger distances are available
KG_PER_CASE = {"still": 16, "sparkling": 21}

SMALL_ORDERS = ([1, 2, 3, 5, 6, 8, 10, 12, 15, 20, 25, 30, 40],
                [10, 10, 9, 9, 8, 7, 7, 6, 5, 4, 3, 2, 1])
BULK_ORDERS = ([20, 25, 30, 40, 50, 56], [3, 3, 3, 2, 2, 2])

# (problem number, description, orders group, number of orders, capacity unit, capacity, order sizes)
# p20 and p21 share one group of orders so the cases-vs-kg comparison uses identical orders.
SCENARIOS = [
    (20, "Monday run, 26 ft truck, by case count", "monday", 45, "cases", 280, SMALL_ORDERS),
    (21, "Monday run, 26 ft truck, by weight", "monday", 45, "kg", 4536, SMALL_ORDERS),
    (22, "Busy week, 26 ft truck, by weight", "week", 120, "kg", 4536, SMALL_ORDERS),
    (23, "Busy week, CDL truck, by weight", "cdl", 200, "kg", 7711, SMALL_ORDERS),
    (24, "Bulk restaurant orders, 26 ft truck, by weight", "bulk", 25, "kg", 4536, BULK_ORDERS),
]

# Biweekly cases p25-p28 live in wine_biweekly.py (mixed formats + late costs). They are
# exported to data/ the same way and show up on the web page next to p20-p24.

SCHEMA = """
CREATE TABLE IF NOT EXISTS wines (
    id INTEGER PRIMARY KEY,          -- row index in the source dataset
    variety TEXT NOT NULL,
    price REAL NOT NULL,             -- retail bottle price, USD
    points INTEGER
);
CREATE TABLE IF NOT EXISTS distances (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    region_code TEXT,
    route_km REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS orders (
    grp TEXT NOT NULL,               -- orders group (shared by scenarios that use the same orders)
    item INTEGER NOT NULL,           -- 1..n, the knapsack item number
    wine_id INTEGER NOT NULL REFERENCES wines(id),
    cases INTEGER NOT NULL,
    kg INTEGER NOT NULL,
    route_km REAL NOT NULL,
    value INTEGER NOT NULL,          -- whole dollars: revenue minus delivery cost
    PRIMARY KEY (grp, item)
);
"""


def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.executescript(SCHEMA)
    return conn


def api_page(offset):
    query = urllib.parse.urlencode({
        "dataset": DATASET, "config": "default", "split": "train",
        "where": WHERE, "offset": offset, "length": PAGE_SIZE,
    })
    request = urllib.request.Request(f"{API_URL}?{query}", headers={"User-Agent": "cs415-knapsack"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.load(response)
        except OSError:
            if attempt == 2:
                raise
            time.sleep(2 * (attempt + 1))


def api_wines(pages):
    """(wine rows, wines available): California wines sampled evenly from the API.

    Each wine row is (id, variety, price, points). Nothing is stored here, so the
    database step and the live API data source share the same fetch.
    """
    total = api_page(0)["num_rows_total"]
    step = max(PAGE_SIZE, total // pages)
    wines = []
    for offset in range(0, total, step)[:pages]:
        rows = [r["row"] for r in api_page(offset)["rows"]]
        wines += [(r["index"], r["variety"], r["price"], r["points"]) for r in rows]
    return wines, total


def ledger_distances():
    """(region code, km) rows from WineLedger's geo cache, or [] when it is not installed."""
    if not GEO_CACHE.exists():
        return []
    geo = sqlite3.connect(f"file:{GEO_CACHE}?mode=ro", uri=True)
    try:
        payloads = [json.loads(p) for (p,) in geo.execute("SELECT payload FROM geo_cache")]
    finally:
        geo.close()
    return [(p.get("region_code"), p["route_km"]) for p in payloads if p.get("route_km")]


def fetch(pages, refresh):
    conn = connect()
    if not refresh and conn.execute("SELECT COUNT(*) FROM wines").fetchone()[0]:
        print("wines: already fetched (use --refresh to fetch again)")
    else:
        conn.execute("DELETE FROM wines")
        wines, total = api_wines(pages)
        conn.executemany(
            "INSERT OR REPLACE INTO wines (id, variety, price, points) VALUES (?, ?, ?, ?)", wines)
        conn.commit()
        count = conn.execute("SELECT COUNT(*) FROM wines").fetchone()[0]
        print(f"wines: {count} California wines from {pages} API pages ({total} available)")

    conn.execute("DELETE FROM distances")
    rows = ledger_distances()
    if rows:
        conn.executemany("INSERT INTO distances (region_code, route_km) VALUES (?, ?)", rows)
        print(f"distances: {len(rows)} route_km values from {GEO_CACHE}")
    else:
        print(f"distances: {GEO_CACHE} not found, every order uses {FALLBACK_KM} km")
    conn.commit()


def wine_category(variety):
    """'sparkling' or 'still', from the variety name the catalog stores."""
    return "sparkling" if "Sparkling" in variety or "Champagne" in variety else "still"


def generate_orders(wines, kms, seed):
    """Pending orders for every orders group, as {group: [order row, ...]}.

    wines are (id, variety, price) rows and kms the delivery distances to draw from.
    Each order row is (item, wine_id, cases, kg, km, value). The same wines, distances
    and seed always give the same orders, whichever data source asks for them.
    """
    kms = list(kms) or [FALLBACK_KM]
    rng = random.Random(seed)
    groups = {}
    for _, _, grp, n, _, _, (sizes, weights) in SCENARIOS:
        if grp in groups:
            continue
        orders = groups[grp] = []
        while len(orders) < n:
            wine_id, variety, price = rng.choice(wines)
            cases = rng.choices(sizes, weights)[0]
            km = rng.choice(kms)
            value = round(cases * 12 * price * WHOLESALE_SHARE - 2 * km * COST_PER_KM)
            if value <= 0:
                continue  # an order that loses money is never worth carrying
            kind = wine_category(variety)
            orders.append((len(orders) + 1, wine_id, cases, cases * KG_PER_CASE[kind], km, value))
    return groups


def make_orders(seed):
    conn = connect()
    wines = conn.execute("SELECT id, variety, price FROM wines ORDER BY id").fetchall()
    if not wines:
        sys.exit("No wines in the database. Run the fetch step first.")
    kms = [k for (k,) in conn.execute("SELECT route_km FROM distances ORDER BY id")]
    groups = generate_orders(wines, kms, seed)

    conn.execute("DELETE FROM orders")
    for grp, orders in groups.items():
        conn.executemany("INSERT INTO orders VALUES (?, ?, ?, ?, ?, ?, ?)",
                         [(grp, *order) for order in orders])
    conn.commit()
    print(f"orders: {len(groups)} order groups generated (seed {seed})")


def export():
    conn = connect()
    DATA_DIR.mkdir(exist_ok=True)
    for num, description, grp, _, unit, capacity, _ in SCENARIOS:
        column = "cases" if unit == "cases" else "kg"
        rows = conn.execute(f"SELECT {column}, value FROM orders WHERE grp = ? ORDER BY item",
                            (grp,)).fetchall()
        if not rows:
            sys.exit("No orders in the database. Run the orders step first.")
        prefix = DATA_DIR / f"p{num:02d}"
        Path(f"{prefix}_c.txt").write_text(f"{capacity}\n")
        Path(f"{prefix}_w.txt").write_text("".join(f"{w}\n" for w, _ in rows))
        Path(f"{prefix}_v.txt").write_text("".join(f"{v}\n" for _, v in rows))
        demand = sum(w for w, _ in rows)
        print(f"p{num:02d}: {description}: W = {capacity} {unit}, n = {len(rows)}, "
              f"{demand} {unit} ordered")


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("step", choices=["fetch", "orders", "export", "all"])
    parser.add_argument("--pages", type=int, default=30, help="API pages of 100 wines to fetch")
    parser.add_argument("--refresh", action="store_true", help="fetch wines again")
    parser.add_argument("--seed", type=int, default=415, help="random seed for orders")
    args = parser.parse_args()

    if args.step in ("fetch", "all"):
        fetch(args.pages, args.refresh)
    if args.step in ("orders", "all"):
        make_orders(args.seed)
    if args.step in ("export", "all"):
        export()


if __name__ == "__main__":
    main()
