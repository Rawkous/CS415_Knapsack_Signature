# CS415 Knapsack Signature Project

This project will compare traditional dynamic programming, memory-function dynamic
programming, hashed/space-efficient dynamic programming, and two greedy approaches.

## Layout

```text
data/       Input instances and generated data sets
output/     Saved runs for p00-p08
graphs/     Graph scripts and report images
signature/  Wine data pipeline, data sources, signature report, results web page and its images
src/        Common input/result code, DP, greedy, and signature-task code (the 1c sweep)
```

All five algorithms (1a, 1b, 1c, 2a, 2b) are implemented. The executable parses a
problem number or prefix, loads `p##_c.txt`, `p##_w.txt`, and `p##_v.txt`, runs
every algorithm, and prints the required report shape.

## Where to put input files

For a problem such as `p09`, the program looks for `p09_c.txt`, `p09_w.txt`,
and `p09_v.txt` in this order:

1. `data/` under the directory you run `./p3` from
2. the directory you run `./p3` from

So you can either put new instances in `data/` or drop them next to the `p3`
binary and run it from that directory.

## Build and run

```sh
make
./p3 1
```

The argument may also be a full prefix, such as `./p3 p01`.

`./p3 N` is the graded run and reads only the three input files. Two extras leave it
untouched: `./p3 N --sweep` runs the 1c experiment described below, and `./p3` with no
argument opens the signature menu.

## Signature task: winery truck-loading data

`signature/wine_pipeline.py` builds real-world knapsack instances: which pending
wine orders should go on one delivery truck to earn the most.

```text
Hugging Face datasets API  ->  signature/wine.sqlite  ->  data/p20..p24  ->  ./p3 20
```

```sh
python3 signature/wine_pipeline.py all
```

Steps: `fetch` (wine prices from the API, distances from WineLedger's geo cache),
`orders` (generate pending orders), `export` (write `pNN_c/w/v.txt`). Each step can
be run on its own. It needs only the Python standard library and network access for
`fetch`. `./p3` itself never uses the network or the database, and the exported
files in `data/` are committed so the cases run without the pipeline.

| Case | Scenario | W | n |
|---|---|---|---|
| p20 | Monday run, 26 ft truck, by case count | 280 cases | 45 |
| p21 | The same orders, by weight | 4,536 kg | 45 |
| p22 | Busy week, 26 ft truck | 4,536 kg | 120 |
| p23 | Busy week, CDL truck | 7,711 kg | 200 |
| p24 | Bulk restaurant orders | 4,536 kg | 25 |

Real figures: California bottle prices (WineEnthusiast Wine Reviews), straight-line
delivery distances (WineLedger), packed case weight (about 16 kg still, 21 kg
sparkling) and truck payloads. Assumed: order sizes, a 2/3 wholesale share of
retail price, and $2.50 per km round trip.

## Signature results: which algorithm should load the truck?

`signature/wine_signature.py` runs `./p3` on p20–p24 and ranks the five methods in
each case: optimal value first, then least memory in bytes, then fewest basic operations.
Memory is 4 bytes per cell of the full (n+1)(W+1) table for 1a and 1b, and for 1c its stored
entries plus buckets at about one bucket per entry (24 and 8 bytes, as `./p3 --sweep`
reports); greedy keeps only its n items. On the committed data that makes 1b the winner on
p20 and p23, where hashing would need 5.1x and 2.9x the table's memory, and 1c the winner
on p21, p22 and p24.

```sh
make
./p3                                         # menu: a case, all cases, the web page, the sweep, the sources
python3 signature/wine_signature.py --report # every case, writes output/ and graphs/
python3 signature/wine_web.py                # results page at http://127.0.0.1:8000
python3 signature/wine_web.py --port 8765    # same page on a port you choose
```

If port 8000 is busy and no `--port` is given, the page uses the next free port and
prints the address.

`--report` writes `output/signature_results.json` and, under `graphs/`, CSV files
plus three charts (PNG needs matplotlib): basic operations per method per case,
dollars greedy loses, and the states 1c stored as a share of the full table. The web
page shows the same numbers per case: the ranking, each truck drawn with one block
per order for optimal versus greedy, the orders left on the dock, and the orders
where the two disagree, plus the 1c bucket-count sweep for that case (this adds about
10 seconds when the page starts). Only `./p3` and the committed `data/` files are needed; if
`signature/wine.sqlite` matches them, orders are labelled with their wine and
delivery distance.

How to read the ranking: basic operations are each algorithm's own counter as printed
by `./p3`, not a running time. 1b and 1c solve the same subproblems; 1c counts the key
comparisons in its hash chains, so the gap between them is a counting difference. That
is why memory, not the counters, decides between the exact methods. The graded run's
k = n·W buckets would make 1c larger than the table on every case; the page shows that
figure under the ranking.

## 1c experiment: bucket count k and hash function

The graded 1c run uses the vanilla hash with k = n·W buckets (capped at 4,000,037), about
one bucket per table cell. The sweep asks how small the hash table can get, and whether
the hash function matters:

```sh
./p3 21 --sweep                              # one case, plain table
python3 signature/wine_signature.py --sweep  # p08 and p21-p23, about 3 minutes (p08 is large)
```

For each case it runs 1c with three hash functions (`src/dp/HashFunctions.cpp`): vanilla,
bit concatenation, and our project hash, which multiplies the cell number by a large odd
constant (Fibonacci hashing). k goes from 2 buckets per stored state down to 1 bucket per
16 states, once with prime k and once with the nearest power of two. Every run must return
the same optimal value and subset as the graded run, or the sweep fails. The script writes
`output/hash_sweep.json`, `graphs/hash_sweep.csv` and the "1c k vs ops" graph
`graphs/hash_sweep.png`. The web page shows the same sweep for whichever wine case is open.

What the committed run shows:

- Fewer buckets means longer chains: comparisons grow roughly in proportion as k shrinks.
- With a prime k the hash function hardly matters. Each hash stays within 1.7x of the
  best one at the same k, on every case.
- With a power-of-two k it matters on the kg wine cases p21 and p22. Bit concatenation
  needs up to 6x (p21) and 10.5x (p22) the comparisons of the best hash and vanilla up to
  about 3x, while the project hash is the best or tied at every k. Nearly all of those
  order weights are multiples of 16 kg (the weight of a still case), which is the likely
  reason the simpler hashes crowd into few buckets.
- The project hash is not better everywhere. On p08, whose weights share no such pattern,
  it is the worst of the three for large k (up to 3.2x the best), and on p23 it trails by
  up to 1.5x.
- Memory: a stored state costs 24 bytes and a bucket 8, against 4 bytes per table cell.
  The hash table is smaller than the full table on p08 (28-48%) and p21 (49-80%), about
  the same or smaller on p22 (63-109%), and larger at every k on p23 (224-367%), where 1c
  has to store over a third of the table.

## One solver, three data sources

`signature/wine_sources.py` is the design-pattern part of the signature task. The solver
only ever sees a `Case` (capacity, weights, values). A `DataSource` is anything that can
produce one:

| Source | Class | Reads |
|---|---|---|
| `files` | `FileSource` | the committed `data/pNN_c/w/v.txt` files (the default) |
| `sqlite` | `SqliteSource` | the `orders` table in `signature/wine.sqlite` |
| `api` | `ApiSource` | wines fetched live from the Hugging Face API, orders built in memory |

`wine_signature.py` depends on that interface only. It writes every `Case` out as the same
three integer files in a temporary folder and runs the same `./p3` on them, so no
algorithm changes when the source does, and a winery could plug in its own order system
by writing one more `DataSource`.

```sh
python3 signature/wine_signature.py --sources              # p21 from all three, side by side
python3 signature/wine_signature.py --sources --all --pages 30   # every case; API rebuilds the database's orders
python3 signature/wine_signature.py --report --source sqlite     # --source also works with --web and wine_web.py
```

The pattern lives in Python on purpose: `./p3` must stay file-only for grading, so the
database and the network stay outside the C++ program. Files and SQLite give identical
cases and results. The API source with the default 2 pages is a fresh 200-wine sample, so
its orders differ; with `--pages 30` (a few minutes of fetching) it reproduces the
committed cases exactly.

## Pictures and AI use

The page's three Sonoma County pictures live in `signature/images/`. To use your own
photos, replace the files and keep the names (`sonoma-hero.jpg`, `sonoma-grapes.jpg`,
`sonoma-road.jpg`). Without them the page still works on plain panels.

AI assistance (Claude) was used for the signature scripts in `signature/`, and for the
sweep code added around our own C++ solver: `src/signature/SignatureTask.cpp`, the
project hash in `src/dp/HashFunctions.cpp`, and the `--sweep` option in `src/main.cpp`.
The three landscape pictures are AI-generated illustrations, not photographs. All of
this is disclosed per the course AI policy.
