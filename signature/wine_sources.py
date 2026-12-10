#!/usr/bin/env python3
"""Where a truck-loading case comes from (signature task, Idea 2 part 3).

The solver only ever sees a Case: a capacity, a list of weights and a list of values.
A DataSource is anything that can produce one, and the rest of the signature code
depends on that interface alone:

    FileSource     the committed data/pNN_c/w/v.txt files (what ./p3 is graded on)
    SqliteSource   the orders table in signature/wine.sqlite
    ApiSource      wines fetched live from the Hugging Face datasets API

Swapping the source never touches the algorithms. wine_signature.py turns every Case
into the same three integer files and runs the same ./p3 on them, so a winery could
plug in its own order system by writing one more DataSource.

    python3 signature/wine_signature.py --sources     solve p21 from every source and compare
    python3 signature/wine_signature.py --report --source sqlite

Only the Python standard library is used.
"""
import sqlite3
import sys
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path

from wine_pipeline import (DATA_DIR, DB_PATH, SCENARIOS, api_wines, generate_orders,
                           ledger_distances, wine_category)


class SourceUnavailable(Exception):
    """The source cannot provide the case right now (missing file, database or network)."""


CATALOG_SETUP_COMMAND = "python3 signature/wine_pipeline.py fetch"


class CatalogUnavailable(SourceUnavailable):
    """The dispatch planner's wine catalog cannot be read (missing database, table or wines)."""

    def __init__(self, message, code="catalog_missing"):
        super().__init__(message)
        self.code = code


class WineCatalog:
    """Read-only view of the `wines` table, for the dispatch planner (wine_dispatch.py).

    The planner generates its own orders on demand from these rows. It never reads or
    writes the `orders` table, which holds the benchmark cases p20-p24 (SqliteSource).
    `python3 signature/wine_pipeline.py fetch` builds the table; nothing here writes.
    """

    def __init__(self, path=DB_PATH):
        self.path = Path(path)

    def wines(self):
        """[(id, variety, price)] in ascending id order, or raise CatalogUnavailable.

        price is the retail bottle price in USD from the catalog (used for wholesale
        revenue and late penalties in the biweekly planner).
        """
        if not self.path.exists():
            raise CatalogUnavailable(f"{self.path.name} was not found in {self.path.parent}")
        try:
            conn = sqlite3.connect(f"{self.path.resolve().as_uri()}?mode=ro", uri=True)
            try:
                rows = conn.execute("SELECT id, variety, price FROM wines ORDER BY id").fetchall()
            finally:
                conn.close()
        except sqlite3.Error as error:
            raise CatalogUnavailable(f"cannot read the wines table in {self.path.name}: {error}",
                                     code="catalog_unreadable") from error
        rows = [(int(wine_id), str(variety), float(price or 0))
                for wine_id, variety, price in rows if variety]
        if not rows:
            raise CatalogUnavailable(f"the wines table in {self.path.name} is empty", code="catalog_empty")
        return rows

    def status(self):
        """What the planner's setup screen shows: ready or not, and how to fix it."""
        base = {"path": f"signature/{self.path.name}", "command": CATALOG_SETUP_COMMAND}
        try:
            rows = self.wines()
        except CatalogUnavailable as error:
            return {**base, "ready": False, "code": error.code, "message": str(error)}
        counts = {"still": 0, "sparkling": 0}
        for _, variety, _price in rows:
            counts[wine_category(variety)] += 1
        return {**base, "ready": True, "wines": len(rows), **counts}


@dataclass(frozen=True)
class Case:
    """One knapsack instance, plus what is known about each order."""
    prefix: str          # p21: the name the solver's input files get
    title: str
    unit: str            # what the weights are measured in: kg or cases
    capacity: int
    weights: tuple
    values: tuple
    origin: str          # where the numbers came from, for display
    details: tuple = None  # per order {cases, kg, km, variety, price}, when the source knows

    @property
    def n(self):
        return len(self.weights)


def scenario_for(prefix):
    for scenario in SCENARIOS:
        if f"p{scenario[0]:02d}" == prefix:
            return scenario
    raise SourceUnavailable(f"{prefix} is not one of the wine cases")


def order_case(scenario, orders, wines, origin):
    """Build the Case for one scenario from order rows (item, wine_id, cases, kg, km, value).

    wines maps wine id to (variety, price). Shared by every source that knows the orders.
    """
    num, title, _, _, unit, capacity, _ = scenario
    weight = 2 if unit == "cases" else 3  # the cases column or the kg column
    return Case(
        prefix=f"p{num:02d}", title=title, unit=unit, capacity=capacity,
        weights=tuple(order[weight] for order in orders),
        values=tuple(order[5] for order in orders),
        origin=origin,
        details=tuple({"cases": cases, "kg": kg, "km": round(km, 1),
                       "variety": wines[wine_id][0], "price": wines[wine_id][1]}
                      for _, wine_id, cases, kg, km, _ in orders))


class DataSource(ABC):
    """Anything that can hand the solver a truck-loading case."""

    name = ""    # the word used to pick this source on the command line
    label = ""   # how the source is described to a reader

    @abstractmethod
    def load(self, scenario):
        """The Case for one entry of wine_pipeline.SCENARIOS, or raise SourceUnavailable."""

    def cases(self):
        return [self.load(scenario) for scenario in SCENARIOS]


def biweek_file_cases(directory=DATA_DIR):
    """p25–p28 when wine_biweekly.py has exported them into data/."""
    try:
        from wine_biweekly import BIWEEK_SCENARIOS
    except ImportError:
        return []
    source = FileSource(directory)
    cases = []
    for num, title, _grp, _n, unit, _capacity, _truck, _fill in BIWEEK_SCENARIOS:
        prefix = f"p{num:02d}"
        try:
            cases.append(source.read(prefix, title, unit))
        except SourceUnavailable:
            pass
    return cases


class FileSource(DataSource):
    """The pNN_c.txt, pNN_w.txt and pNN_v.txt files: exactly what ./p3 reads when graded.

    Files hold only numbers. Pass another source as `labels` and its order details are
    attached whenever it describes the very same weights and values.
    """

    name, label = "files", "the committed data/ files"

    def __init__(self, directory=DATA_DIR, labels=None):
        self.directory = Path(directory)
        self.labels = labels

    def read(self, prefix, title="", unit="units"):
        """Any case by prefix, including the course cases p00-p08."""
        try:
            numbers = [[int(x) for x in (self.directory / f"{prefix}_{part}.txt").read_text().split()]
                       for part in "cwv"]
        except (OSError, ValueError) as error:
            raise SourceUnavailable(f"cannot read {prefix} from {self.directory}: {error}") from error
        capacity, weights, values = numbers
        if len(capacity) != 1 or len(weights) != len(values):
            raise SourceUnavailable(f"{prefix} files in {self.directory} do not form one case")
        return Case(prefix, title, unit, capacity[0], tuple(weights), tuple(values),
                    origin=f"files {self.directory.name}/{prefix}_c/w/v.txt")

    def load(self, scenario):
        num, title, _, _, unit, _, _ = scenario
        case = self.read(f"p{num:02d}", title, unit)
        if self.labels is None:
            return case
        try:
            labelled = self.labels.load(scenario)
        except SourceUnavailable:
            return case
        if (labelled.weights, labelled.values) != (case.weights, case.values):
            return case
        return Case(case.prefix, case.title, case.unit, case.capacity, case.weights, case.values,
                    origin=f"{case.origin}, order labels from {self.labels.label}",
                    details=labelled.details)

    def cases(self):
        """Graded p20–p24, then the biweekly p25–p28 files when present."""
        return [self.load(scenario) for scenario in SCENARIOS] + biweek_file_cases(self.directory)


class SqliteSource(DataSource):
    """The orders table that wine_pipeline.py builds: numbers and order details together."""

    name, label = "sqlite", "signature/wine.sqlite"

    def __init__(self, path=DB_PATH):
        self.path = Path(path)

    def load(self, scenario):
        if not self.path.exists():
            raise SourceUnavailable(f"{self.path} does not exist; run wine_pipeline.py all")
        group = scenario[2]
        try:
            conn = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True)
            try:
                orders = conn.execute(
                    "SELECT item, wine_id, cases, kg, route_km, value FROM orders "
                    "WHERE grp = ? ORDER BY item", (group,)).fetchall()
                wines = {wine_id: (variety, price) for wine_id, variety, price in conn.execute(
                    "SELECT id, variety, price FROM wines WHERE id IN "
                    "(SELECT wine_id FROM orders WHERE grp = ?)", (group,))}
            finally:
                conn.close()
        except sqlite3.Error as error:
            raise SourceUnavailable(f"cannot read orders from {self.path}: {error}") from error
        if not orders:
            raise SourceUnavailable(f"{self.path} has no '{group}' orders; run wine_pipeline.py orders")
        return order_case(scenario, orders, wines, origin=f"database {self.path.name}, orders table")


class ApiSource(DataSource):
    """Wines fetched live from the Hugging Face datasets API; orders generated in memory.

    Nothing is written to disk. The wines are fetched once per ApiSource and reused for
    every case. With the pipeline's defaults (30 pages, seed 415) and the same WineLedger
    distances, this produces the same orders as the database.
    """

    name, label = "api", "the Hugging Face datasets API (live)"

    def __init__(self, pages=2, seed=415):
        self.pages, self.seed = pages, seed
        self._groups = self._wines = None

    def _fetch(self):
        if self._groups is None:
            try:
                rows, _ = api_wines(self.pages)
            except (OSError, KeyError, ValueError) as error:
                raise SourceUnavailable(f"the wine API did not answer: {error}") from error
            if not rows:
                raise SourceUnavailable("the wine API returned no wines")
            # Sorted by id and without duplicates, as the database would hand them over.
            wines = sorted({wine_id: (wine_id, variety, price) for wine_id, variety, price, _ in rows}.values())
            kms = [km for _, km in ledger_distances()]
            self._wines = {wine_id: (variety, price) for wine_id, variety, price in wines}
            self._groups = generate_orders(wines, kms, self.seed)
        return self._groups, self._wines

    def load(self, scenario):
        groups, wines = self._fetch()
        return order_case(scenario, groups[scenario[2]], wines,
                          origin=f"live API, {len(wines)} wines from {self.pages} pages, seed {self.seed}")


def default_source():
    """What the report and web page use: the graded files, labelled from the database if it matches."""
    return FileSource(labels=SqliteSource())


SOURCES = {
    "files": default_source,
    "sqlite": SqliteSource,
    "api": ApiSource,
}


def source_named(name):
    if name not in SOURCES:
        sys.exit(f"Unknown source '{name}'. Choose one of: {', '.join(SOURCES)}.")
    return SOURCES[name]()


def source_argument(argv=None):
    """The DataSource picked with --source NAME, or the default one."""
    argv = sys.argv if argv is None else argv
    if "--source" not in argv:
        return default_source()
    position = argv.index("--source") + 1
    if position >= len(argv):
        sys.exit(f"--source needs a name: {', '.join(SOURCES)}.")
    return source_named(argv[position])

