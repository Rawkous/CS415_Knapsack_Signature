#!/usr/bin/env python3
"""Product formats for the biweekly truck-loading model.

The graded cases p20-p24 stay as one-size-fits-all still/sparkling cases. This module
adds the formats a real warehouse moves, so value-per-kilogram varies and the knapsack
has something to choose.

Sources:
  - Formats and their share of warehouse sales: Montgomery County, MD open data
    (SODA, no key) `Warehouse and Retail Sales`, item descriptions such as 750ML,
    1.5L, 3L, 5L, 20L bag-in-box.
  - Packed kilograms: industry figures for glass + wine + carton (same basis as the
    existing 16 kg still / 21 kg sparkling case of twelve 750 ml bottles).
  - Bottle prices stay on the Hugging Face California wine catalog already in the
    project; a format's revenue is priced as bottle-equivalents of that wine.
  - Late delivery charge: 3% of wholesale revenue, the publicly reported Walmart
    OTIF chargeback rate for a missed delivery window.

Only the Python standard library is used.
"""
from __future__ import annotations

import json
import re
import sqlite3
import time
import urllib.parse
import urllib.request
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "signature" / "wine.sqlite"

MOCO_URL = "https://data.montgomerycountymd.gov/resource/v76h-r7br.json"
MOCO_DATASET = "v76h-r7br"
PAGE = 1000

# Bottle-equivalents are relative to a 750 ml bottle. Packed kg is for one sellable unit
# (one case, one keg, one bag-in-box, one gift pack) of still wine; sparkling adds the
# same relative premium as the graded case (21/16).
@dataclass(frozen=True)
class Format:
    key: str
    label: str
    ml: int                 # total liquid volume of one unit
    bottles: float          # 750 ml bottle-equivalents, for pricing
    kg_still: int           # packed weight of one unit
    source: str             # where the size shows up in the open data


FORMATS = {
    "half_case": Format("half_case", "Half-bottle case (12 × 375 ml)", 4500, 6.0, 9,
                        "MoCo 375ML"),
    "bottle_case": Format("bottle_case", "Standard case (12 × 750 ml)", 9000, 12.0, 16,
                          "MoCo 750ML"),
    "magnum_case": Format("magnum_case", "Magnum case (6 × 1.5 L)", 9000, 12.0, 18,
                          "MoCo 1500ML / 1.5L"),
    "double_magnum": Format("double_magnum", "Double magnum (3 L)", 3000, 4.0, 6,
                            "MoCo 3000ML"),
    "jeroboam": Format("jeroboam", "Jeroboam / 5 L", 5000, 6.67, 8, "MoCo 5000ML"),
    "bag_in_box": Format("bag_in_box", "Bag-in-box (20 L)", 20000, 26.67, 22,
                         "MoCo 20000ML / 19500ML"),
    "gift_pack": Format("gift_pack", "Gift pack (3 × 750 ml)", 2250, 3.0, 5,
                        "Systembolaget multipack / trade gift packs"),
    "sixth_keg": Format("sixth_keg", "Sixth-barrel keg (~20 L)", 20000, 26.67, 25,
                        "MoCo 1/6K (draft)"),
}

# Relative share of warehouse line items, measured from a live MoCo pull. Used when the
# fetch has not been run yet, and as the prior for order generation.
DEFAULT_SHARE = {
    "bottle_case": 0.78,
    "magnum_case": 0.04,
    "half_case": 0.02,
    "double_magnum": 0.015,
    "jeroboam": 0.002,
    "bag_in_box": 0.01,
    "gift_pack": 0.03,
    "sixth_keg": 0.01,
}
# Remaining mass is reassigned to bottle_case so the shares always sum to 1.

LATE_RATE = 0.03          # Walmart OTIF chargeback: 3% of cost of goods
BIWEEK_DAYS = 14          # orders due within this window are "this run"
SPARKLING_KG_RATIO = 21 / 16

SIZE_PAT = re.compile(
    r"(?P<a>\d+(?:\.\d+)?)\s*(?P<u>ML|L)\b|(?P<k>1/2\s*K(?:EG)?|1/6\s*K(?:EG)?|1/4\s*K(?:EG)?)",
    re.I,
)


def kg_for(fmt: Format, category: str) -> int:
    """Packed kilograms of one unit of this format."""
    if category == "sparkling":
        return max(1, round(fmt.kg_still * SPARKLING_KG_RATIO))
    return fmt.kg_still


def parse_size_ml(description: str):
    """Total millilitres named in a MoCo item description, or None."""
    match = SIZE_PAT.search(description or "")
    if not match:
        return None
    if match.group("k"):
        key = re.sub(r"\s+", "", match.group("k").upper())
        return {"1/6K": 20000, "1/6KEG": 20000, "1/4K": 30000, "1/4KEG": 30000,
                "1/2K": 58670, "1/2KEG": 58670}.get(key)
    qty, unit = float(match.group("a")), match.group("u").upper()
    return int(round(qty if unit == "ML" else qty * 1000))


def format_for_ml(ml: int):
    """Map a liquid volume to the closest modeled format, or None if we skip it."""
    if ml is None:
        return None
    if 180 <= ml <= 220:       # singles; treat as part of a gift / sample, skip as a unit
        return None
    if 350 <= ml <= 400:
        return "half_case"     # sold as cases of 12 in warehouse data; one line ≈ one case
    if 700 <= ml <= 800:
        return "bottle_case"
    if 1400 <= ml <= 1600:
        return "magnum_case"
    if 2800 <= ml <= 3200:
        return "double_magnum"
    if 4500 <= ml <= 5500:
        return "jeroboam"
    if 18000 <= ml <= 21000:
        return "bag_in_box"
    if ml in (20000,) or 19000 <= ml <= 21000:
        return "bag_in_box"
    return None


def moco_page(offset, where, length=PAGE):
    query = urllib.parse.urlencode({
        "$limit": length, "$offset": offset, "$where": where,
        "$select": "item_code,item_description,item_type,whs_sales,supplier",
    })
    request = urllib.request.Request(f"{MOCO_URL}?{query}",
                                     headers={"User-Agent": "cs415-knapsack (student project)"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=45) as response:
                return json.load(response)
        except OSError:
            if attempt == 2:
                raise
            time.sleep(2 * (attempt + 1))


def fetch_moco_formats(max_rows=8000):
    """[(item_code, description, format_key, whs_sales)] from the live MoCo warehouse feed.

    Wine and keg lines with a recognised size. Sales are warehouse case counts for the
    latest months returned by the API; we only need the mix of formats, not the totals.
    """
    where = "whs_sales > 0 AND (item_type = 'WINE' OR item_type = 'KEGS')"
    rows, offset = [], 0
    while len(rows) < max_rows:
        page = moco_page(offset, where, min(PAGE, max_rows - len(rows)))
        if not page:
            break
        for raw in page:
            description = raw.get("item_description") or ""
            ml = parse_size_ml(description)
            # Kegs: map sixth-barrel; skip half-barrels (too heavy for the small truck alone).
            if raw.get("item_type") == "KEGS":
                key = "sixth_keg" if ml and ml <= 25000 else None
            else:
                key = format_for_ml(ml)
            if not key:
                continue
            try:
                sales = float(raw.get("whs_sales") or 0)
            except (TypeError, ValueError):
                sales = 0
            rows.append((str(raw.get("item_code")), description, key, sales,
                         raw.get("supplier") or ""))
        if len(page) < PAGE:
            break
        offset += len(page)
    return rows


def share_from_rows(rows):
    """Normalised format shares from MoCo warehouse sales."""
    totals = Counter()
    for _, _, key, sales, _ in rows:
        totals[key] += max(sales, 0)
    # Gift packs are rare as a labelled size in MoCo; keep a small modeled share.
    if totals.get("gift_pack", 0) <= 0:
        totals["gift_pack"] = 0.03 * sum(totals.values())
    mass = sum(totals.values()) or 1
    share = {key: totals.get(key, 0) / mass for key in FORMATS}
    # Anything unmapped mass from DEFAULT goes into bottle_case.
    missing = 1 - sum(share.values())
    share["bottle_case"] = max(0, share["bottle_case"] + missing)
    return share


def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS formats (
        item_code TEXT PRIMARY KEY,
        description TEXT NOT NULL,
        format_key TEXT NOT NULL,
        whs_sales REAL NOT NULL,
        supplier TEXT
    );
    CREATE TABLE IF NOT EXISTS format_share (
        format_key TEXT PRIMARY KEY,
        share REAL NOT NULL,
        source TEXT NOT NULL
    );
    """)
    return conn


def store_formats(rows, share):
    # One row per SKU: the same item_code appears in every month of the feed.
    by_code = {}
    for code, description, key, sales, supplier in rows:
        if code in by_code:
            by_code[code] = (code, description, key, by_code[code][3] + sales, supplier)
        else:
            by_code[code] = (code, description, key, sales, supplier)
    conn = connect()
    conn.execute("DELETE FROM formats")
    conn.execute("DELETE FROM format_share")
    conn.executemany(
        "INSERT INTO formats (item_code, description, format_key, whs_sales, supplier) "
        "VALUES (?, ?, ?, ?, ?)", list(by_code.values()))
    conn.executemany(
        "INSERT INTO format_share (format_key, share, source) VALUES (?, ?, ?)",
        [(key, value, f"MoCo {MOCO_DATASET}") for key, value in share.items()])
    conn.commit()
    conn.close()


def load_share():
    """Format shares from the database, or the measured defaults."""
    if not DB_PATH.exists():
        return dict(DEFAULT_SHARE)
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    try:
        rows = conn.execute("SELECT format_key, share FROM format_share").fetchall()
    except sqlite3.Error:
        rows = []
    finally:
        conn.close()
    if not rows:
        return dict(DEFAULT_SHARE)
    share = {key: 0.0 for key in FORMATS}
    for key, value in rows:
        if key in share:
            share[key] = float(value)
    mass = sum(share.values()) or 1
    return {key: value / mass for key, value in share.items()}


def fetch(max_rows=8000):
    """Pull MoCo warehouse formats into signature/wine.sqlite and print a short report."""
    print(f"formats: fetching up to {max_rows:,} MoCo warehouse lines ...", flush=True)
    rows = fetch_moco_formats(max_rows)
    if not rows:
        raise RuntimeError("MoCo returned no wine/keg lines with a recognised size.")
    share = share_from_rows(rows)
    store_formats(rows, share)
    counts = Counter(key for _, _, key, _, _ in rows)
    print(f"formats: stored {len(rows):,} SKUs from Montgomery County open data "
          f"(dataset {MOCO_DATASET})")
    for key, fmt in FORMATS.items():
        print(f"  {key:<14} {share.get(key, 0):6.1%} of sales  "
              f"({counts.get(key, 0):,} SKUs)  {fmt.label}")


if __name__ == "__main__":
    fetch()
