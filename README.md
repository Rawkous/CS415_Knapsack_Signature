# CS415 Knapsack Signature Project

This project will compare traditional dynamic programming, memory-function dynamic
programming, hashed/space-efficient dynamic programming, and two greedy approaches.

## Layout

```text
data/       Input instances and generated data sets
output/     Saved runs for p00-p08
graphs/     Graph scripts and report images
signature/  Wine data pipeline, signature report, results web page and its images
src/        Common input/result code, DP, greedy, and signature-task code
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
each case: optimal value first, then fewest basic operations, then least memory
(1a/1b: the full (n+1)(W+1) table, 1c: reported hash entries, greedy: n items).

```sh
make
./p3                                         # menu: pick a case, all cases, or the web page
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
where the two disagree. Only `./p3` and the committed `data/` files are needed; if
`signature/wine.sqlite` matches them, orders are labelled with their wine and
delivery distance.

How to read the ranking: basic operations are each algorithm's own counter as printed
by `./p3`, not a running time. 1b and 1c solve the same subproblems; 1c counts the key
comparisons in its hash chains, so the gap between them is a counting difference. The
1c memory figure is its stored entries and does not include the bucket array.

The page's three Sonoma County pictures live in `signature/images/`. To use your own
photos, replace the files and keep the names (`sonoma-hero.jpg`, `sonoma-grapes.jpg`,
`sonoma-road.jpg`). Without them the page still works on plain panels.

The signature scripts were written with AI assistance (Claude) around our own C++
solver, and the three landscape pictures are AI-generated illustrations, not
photographs. Both are disclosed per the course AI policy.
