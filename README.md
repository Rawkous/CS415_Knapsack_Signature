# CS415 Knapsack Signature Project

This project will compare traditional dynamic programming, memory-function dynamic
programming, hashed/space-efficient dynamic programming, and two greedy approaches.

## Layout

```text
data/       Input instances and generated data sets
output/     Saved runs for p00-p08, the 1c sweep and the trip sweep
graphs/     Graph scripts and report images
signature/  Wine data pipeline, data sources, signature report, dispatch planner, cost case, web page, images, tests
src/        Common input/result code, DP, greedy, and signature-task code (1c sweep, planner methods)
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

`./p3 N` is the graded run and reads only the three input files. These extras leave it
untouched:

- `./p3 N --sweep` runs the 1c experiment described below.
- `./p3` with no argument opens the signature menu.
- `./p3 N --method M` runs only method `M` (`1a`, `1b`, `1c`, `2a` or `2b`) on case N, with the
  graded rules.
- `./p3 N --planner-method M` does the same with the dispatch planner's greedy rule (see
  [Wine dispatch planner](#wine-dispatch-planner)).

Both single-method modes also print an estimated auxiliary-bytes line.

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
python3 signature/wine_web.py                # page at http://127.0.0.1:8000; these cases are under #benchmarks (#p20-#p24)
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

## Biweekly model: formats, deadlines and late cost

The graded cases p20–p24 stay as they were (one still/sparkling case size, leave-on-the-dock
as lost revenue). The project also has a biweekly model that matches how a winery would
actually use a knapsack:

1. **Mixed formats** from Montgomery County, MD warehouse open data (SODA API, no key):
   half-bottle cases, standard 750 ml cases, magnums, 3 L / 5 L, bag-in-box, gift packs and
   sixth-barrel kegs. Packed kilograms follow industry figures. California bottle prices stay
   on the Hugging Face catalog already in the project.
2. **Deadlines.** Each order has a Must-Arrive-By day inside a 14-day window. Leaving an
   order that is due this run costs **3% of its wholesale revenue** — the publicly reported
   Walmart OTIF chargeback rate.
3. **Biweekly truck.** Demand is generated at about 2× the truck's payload so the knapsack
   has to leave orders behind. Value = wholesale revenue + late penalty avoided.

```sh
python3 signature/wine_biweekly.py fetch    # MoCo formats into signature/wine.sqlite
python3 signature/wine_biweekly.py all      # orders + data/p25..p28
python3 signature/wine_biweekly.py season   # 26 biweekly runs, exact vs greedy -> output/biweekly_season.json
```

`season` solves every run with our own `./p3` (1b for optimal, 2a for the project greedy, via
`--method`) and saves `output/biweekly_season.json`; `--python` uses a Python DP instead and
saves nothing. The cost-case page shows the saved season as its third part ("A year of
biweekly trucks"): the season totals, what each greedy left on the dock, and every run. The
file records a fingerprint of the catalog, distances, format mix and order rule, so the page
says when it is out of date; without the file the page shows the command to run.

The dispatch planner uses the same logic: step 2 loads each truck by dollars (with late
cost); step 3, where every order must ship, packs by kilograms so the cheap truck mix still
fits.

## Cost case: is the optimal algorithm worth running?

The web page opens on this view (`#verdict`). It asks whether the exact methods (1a, 1b, 1c)
cost less overall than greedy (2a, 2b), in the two places the project spends money, and
answers from measurements made with our own `./p3`. `signature/wine_evidence.py` builds
every number and every sentence of the conclusion, so the wording follows the data.

```sh
make
python3 signature/wine_web.py                # the cost case is the opening view
python3 signature/wine_evidence.py           # the same tables and answers in the terminal
python3 signature/wine_evidence.py --sweep   # re-run the trip sweep, about 25 minutes; needs the wine catalog
```

**1. One truck, more orders than room (p20–p28).** The knapsack chooses which orders go.
The page compares the optimal load with the project's greedy, and with a control greedy that
skips an order that does not fit and keeps going (computed in Python; it is not one of the
five graded methods).

| | Optimal is worth more by | Share of the optimal value | Trucks where optimal is ahead |
|---|---:|---:|---:|
| Against the project's greedy (stops at the first misfit) | $10,274 | 0.76% | 9 of 9 |
| Against a greedy that skips and continues | $3,620 | 0.27% | 7 of 9 |

**2. Every order ships (the dispatch planner's step 3).** Nothing is left behind, so the
only money is the trucks sent. The trip sweep plans every shipment size from 1 to 3,000
cases at 10, 100 and 1,000 miles (9,000 shipments) with three loaders: exact (1b), greedy
(2a, planner rule) and a no-algorithm control that loads orders in shipment order. Each
bill is compared with the lowest possible cost, the cheapest truck mix whose payload covers
the shipment.

| Loader | At the lowest possible cost | Paid more in | Extra paid |
|---|---:|---:|---:|
| Exact DP | 9,000 | 0 | $0.00 |
| Greedy | 8,980 | 20 | $7,162.12 |
| No algorithm | 8,961 | 39 | $16,866.55 |

What the committed run (`output/trip_sweep.json`) shows:

- The exact method never cost more than greedy, on the benchmark trucks or on the trips.
- **The trips mostly do not need the knapsack.** The truck mix sets the bill. Exact and
  greedy loading paid the same in 8,980 of 9,000 shipments, and the 20 differences come to
  $7,162.12 on $31.0 million of deliveries (0.02%).
- The loader matters only when the shipment almost fills its cheapest truck mix. Every
  shipment where greedy paid more had at most 58 kg of payload to spare, about the weight
  of a small order (orders weigh about 16 to 720 kg). Exact loading was the only loader
  that reached the lowest possible cost every time.
- The exact method's extra computing is small at this scale: the slowest call measured,
  179 orders onto a semi, took about 0.14 s, against about 0.005 s for greedy.

**3. A year of biweekly trucks.** `python3 signature/wine_biweekly.py season` runs 26
biweekly trucks (4,536 kg, at least 80 orders each, mixed formats and the 3% late penalty)
with our `./p3` 1b and 2a. In the committed run the optimal loads total $3,353,166; the
project greedy leaves $16,220 on the dock (0.48%, behind in 22 of 26 runs) and a greedy that
skips misfits leaves $2,422 (0.07%).

The numbers above are from the runs committed on 2026-12-08 (`output/trip_sweep.json`,
`output/biweekly_season.json`), made with this machine's wine catalog.

Limits, which the page also lists: the dollars are modeled; the sweep is a census of
shipment sizes with one order pool per size, not a forecast of a real winery's shipments;
and exact loading reaching the floor in every measured shipment is a measurement, not a
proof. The sweep uses 1b and 2a; all five methods were re-run on the 103 scenarios that
matter (every miss plus a regular sample) and agreed within their class.

The sweep file is tied to the wine catalog and the model configuration. If either changes,
the page says the sweep is out of date; without the file it shows part 1 only, with the
command above. Timing the solver for part 1 adds a few seconds to the page's start (about
25 seconds in all). The planner's step 3 also answers the same question for the shipment on
screen ("Did the loading method change the cost here?").

## Wine dispatch planner

The planner (`#planner`) has three steps. It ships a whole wine shipment from the winery.
The project's five methods load the trucks. Every model number lives in
`signature/wine_dispatch_config.py`, and all checks and arithmetic run in Python
(`signature/wine_dispatch.py`). The page only sends the inputs and draws the results.

```sh
python3 signature/wine_pipeline.py fetch     # once: builds signature/wine.sqlite (the wine catalog)
make
python3 signature/wine_web.py                # planner at http://127.0.0.1:8000/#planner/shipment
python3 signature/wine_dispatch.py --cases 1400 --miles 100            # the same three steps in the terminal
python3 signature/wine_dispatch.py --cases 1400 --miles 100 --json output/dispatch.json
```

The catalog file is not committed. Without it the planner shows a setup notice with the
`fetch` command. The benchmark cases still work, because they read only `data/`.

**1. Shipment.**

- Inputs: N, the number of cases (1 to 3,000), and D, the one-way distance in miles (up to
  3,000, at most 3 decimals).
- Case types: N counts standard-case equivalents (12 × 750 ml). 20% of them (rounded down)
  are sparkling, the rest still wine.
- Orders: the cases are split into whole orders of 5 to 30 case-equivalents (seed 42). Each
  order is a wine of the right category from the catalog, in one product format drawn from
  the Montgomery County warehouse sales mix (standard case, magnum, 3 L, 5 L, bag-in-box,
  gift pack, half-bottles, sixth keg). Packed kg depends on the format, so orders weigh
  about 16 to 720 kg.
- Due days: each order gets a Must-Arrive-By day; one due within this 14-day run and left
  behind costs 3% of its wholesale revenue. Value = wholesale revenue + that late penalty.
- The page's step 1 shows the format mix, the orders due this run, the late-penalty pool and
  every order's format, due day, revenue and value.
- Cost: every dispatch is a round trip of 2D miles:

```text
dispatch_cost = fixed + fuel + labor + vehicle_expense
fuel = 2D x $5 / MPG    labor = 2D x driver $/h / mph    vehicle_expense = 2D x $/mile
```

Each dispatch's cost is rounded half-up to cents once. Plan totals are sums of those cents.

| Truck | Payload | MPG | Driver | Speed | Vehicle | Fixed |
|---|---:|---:|---:|---:|---:|---:|
| Small box | 4,536 kg | 10 | $30/h | 45 mph | $0.40/mi | $50 |
| Large box | 7,711 kg | 8 | $35/h | 45 mph | $0.60/mi | $85 |
| Semi | 20,411 kg | 6.5 | $45/h | 45 mph | $0.83/mi | $150 |

**2. Loading comparison.**

- What runs: every method loads every truck once from the full shipment, which is 15 runs of
  `./p3 ptrip --method M` (the graded rules).
- Problem: maximize the sum of `value_j * x_j` with the total `kg_j * x_j` at most the payload.
  Each item is one whole order; its value is wholesale revenue plus the late penalty avoided.
- Checks: Python verifies each returned subset (IDs, no repeats, the payload, and that the
  reported value equals the chosen orders' total). It also checks that 1a, 1b and 1c reach
  the same load.
- Display: the page ranks the methods by best load, fewest operations and least memory.

**3. Efficient travel.** Each method plans on its own:

1. **Baseline.** Small box trucks are loaded one after another until every order has
   shipped. Their total cost is B.
2. **Candidates.** The planner enumerates every (Js, Jl, Jt), the numbers of small, large
   and semi dispatches, with Ji ≤ floor(B / cost_i). A candidate is kept if
   `4536·Js + 7711·Jl + 20411·Jt ≥ shipment kg` and its cost is ≤ B. The kept candidates
   are sorted by cost, then by fewer dispatches, then by (Js, Jl, Jt).
3. **Loading.** For each candidate, the planner starts again from the full shipment. It
   dispatches the semis first, then the large trucks, then the small ones, and the method
   loads each truck from the orders still waiting. A candidate is rejected if orders are
   left over, if a dispatch is unused or if a truck makes no progress.
4. **Result.** The first candidate that ships everything is the method's *best strategy
   found*. That proves the plan is feasible.
5. **Lowest possible cost.** The first-ranked candidate is the cheapest mix whose combined
   payload covers the shipment, and it is the same mix for every method. A cheaper mix
   can't carry the shipment, so that mix's cost is a floor no plan can beat. A plan that
   costs exactly the floor is marked **lowest possible cost**. A plan above the floor is
   only the best that method found, not a proven optimum.

If no cheaper mix works, the result is the baseline. Resource limits apply to every method:

| Limit | Value |
|---|---:|
| Attempts | 400 |
| Solver calls | 4,000 |
| Time per method | 180 s |
| Enumerated (Js, Jl, Jt) | 250,000 |
| DP table cells | 20,000,000 |

If a method hits a limit after B is known, it falls back to the baseline and is marked
"resource limit".

The planner rule for 2a and 2b: when value = weight, every ratio v/w is 1, so the graded
ratio order would be all ties. Under `--planner-method`, 2a and 2b keep the student's
MergeSort and MaxHeap, with their counters. They order the orders by descending weight,
then by ascending order number. An order that does not fit is skipped, and loading
continues with the next one. 2b also stops as soon as the remaining payload is smaller
than the lightest order. 1a, 1b and 1c run unchanged. The graded `./p3 N` run keeps the
assignment's stop-at-first-misfit rule.

How to read the numbers:

- **Operations, solver only.** The counters (as `./p3` prints them) of the solver calls
  that built the accepted plan.
- **Operations, end to end.** Every solver call in step 3 (the baseline, rejected
  candidates and the plan) plus the planner's own steps. That is one step per candidate
  examined, one per sort comparison, one per order examined when a trip's orders leave the
  pool, and one per capacity check. The counters measure different kinds of step, so each
  is shown with its unit.
- **Peak memory.** The estimated auxiliary bytes of the largest single solver call plus the
  planner's own state at that moment. The solver figures are 4 B per table cell for 1a
  and 1b, 24 B per stored state plus 8 B per bucket for 1c, and 12 B per item copy for 2a
  and 2b. The native figures (cells, entries, items) are shown beside the bytes.
- **Shipment generation (step 1).** It is shared by all methods and is not counted against
  any of them.

Results are cached per scenario. The scenario ID is a hash of the order pool, D, the
vehicles and the fuel price. Step 2 depends only on the pool, so changing D reuses it.
If the form no longer matches the shipment on screen, steps 2 and 3 stay locked until the
shipment is generated again. A response for an older scenario is ignored.

JSON API used by the page (all POST bodies are `{"cases": "...", "miles": "...", "scenario_id": "..."}`):

| Endpoint | Returns |
|---|---|
| `GET /api/planner/setup` | catalog status and the public model configuration |
| `POST /api/planner/shipment` | `{"scenario": ...}` |
| `POST /api/planner/loading` | `{"loading": ...}`, the 15 loads and their rankings |
| `POST /api/planner/travel` | `{"travel": ...}`, each method's plan and the comparisons |

Errors come back as `{"error": {"code", "message", "field", "hint"}}`:

| Status | Meaning |
|---:|---|
| 400 | Bad input |
| 409 | A stale scenario or a missing wine category |
| 413 | Over a resource limit |
| 503 | The catalog is missing |
| 500 | A solver or verification failure |

Tests (standard library only; the solver tests need a built `p3`):

```sh
python3 -m unittest discover -s signature/tests -v
python3 signature/wine_web.py --check --source files   # benchmark winners, the cost case and one planner run, no server
```

`signature/tests/test_wine_evidence.py` covers the cost case, including sweeps whose numbers
do not favor the exact method, so the page cannot claim more than was measured.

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
The three landscape pictures are AI-generated illustrations, not photographs.

The wine dispatch planner was also written with AI assistance (Claude):

- `src/signature/PlannerMethods.h` and `.cpp`.
- The `--method` and `--planner-method` options in `src/main.cpp`, and their line in the
  `Makefile`.
- `signature/wine_dispatch.py` and `signature/wine_dispatch_config.py`.
- The catalog, single-method and category helpers added to `wine_sources.py`,
  `wine_signature.py` and `wine_pipeline.py`.
- The planner view and JSON API in `signature/wine_web.py`.
- `signature/tests/test_wine_dispatch.py`.

So was the cost case (Claude): `signature/wine_evidence.py`, the trip sweep it writes to
`output/trip_sweep.json`, `signature/tests/test_wine_evidence.py`, the `loader_effect`
summary in `wine_dispatch.py` and the cost-case view in `wine_web.py`. Its skip-and-continue
greedy and first-fit loader are Python controls for comparison only.

So was the biweekly model (Claude): `signature/wine_formats.py` (Montgomery County warehouse
formats), `signature/wine_biweekly.py` (p25–p28, season runs), the dollar-valued loading
step and late-penalty fields in `wine_dispatch.py` / `wine_dispatch_config.py`, and the
matching test and README updates.

The planner calls our own 1a, 1b and 1c solvers unchanged. For 2a and 2b it reuses our
own MergeSort, MaxHeap and their operation counters. The planner's selection loops
around them follow the same counting convention as the graded greedy methods. No core
solver, recurrence, hash table, sort or heap was modified. All of this is disclosed per
the course AI policy.
