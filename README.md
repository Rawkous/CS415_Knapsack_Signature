# CS415 Knapsack Signature Project

This project will compare traditional dynamic programming, memory-function dynamic
programming, hashed/space-efficient dynamic programming, and two greedy approaches.

## Layout

```text
data/       Input instances and generated data sets
output/     Saved runs for p00-p08, the 1c sweep and the trip sweep
graphs/     Graph scripts and report images
signature/  Wine data pipeline, data sources, signature report, dispatch planner, edge-case scan, cost case, web page, images, tests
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

Run `make` in this folder, the one that holds the `Makefile`. On Linux, macOS and WSL it is
`make`; on Windows from PowerShell or cmd it is `mingw32-make` (MSYS2 UCRT64 g++), which builds
`p3.exe`. Object files go under `build/<platform>/`, so one folder can hold the Windows and the
WSL build side by side.

`./p3 N` is the graded run and reads only the three input files. These extras leave it
untouched:

- `./p3 N --sweep` runs the 1c experiment described below.
- `./p3` with no argument opens the signature menu.
- `./p3 N --method M` runs only method `M` (`1a`, `1b`, `1c`, `2a` or `2b`) on case N, with the
  graded rules.
- `./p3 N --planner-method M` does the same with the dispatch planner's greedy rule (see
  [Wine dispatch planner](#wine-dispatch-planner)).

Both single-method modes also print an estimated auxiliary-bytes line.

## Web app: wine truck planner (signature demo)

The signature task's demonstration is one web page: ship N cases of wine D miles, let all five
methods plan the vehicles, and see which one is cheapest, how much work it did and how many
table cells it used.

```sh
cd CS415_Knapsack_Signature-signature0.4   # the folder that holds the Makefile
make web-setup              # check Python, build ./p3, build the wine catalog, pre-scan the edge cases
make web                    # web-setup, then serve http://127.0.0.1:8000 (Ctrl+C to stop)
make web WEB_PORT=8765      # another port
make web PYTHON=/path/to/python3
```

On Windows from PowerShell or cmd, type `mingw32-make` instead of `make`
(`mingw32-make web-setup`, `mingw32-make web`). In WSL, `make web` serves a page that the
Windows browser opens at the same address.

`make web-setup` is the separate setup command. It checks for Python 3.8 or newer (standard
library only), builds `./p3`, runs a small solver check, builds `signature/wine.sqlite` if it
is missing, and scans the edge cases at 1, 10, 100 and 1,000 miles into `output/edge_cases.json`.
It takes about five minutes the first time (each distance's scan loads all 3,000 shipment
sizes) and a few seconds after that, because every finished part is skipped. Its solver check
also confirms that 1b's table-cell figure (below) still matches the states 1c stores. To find Python, `signature/find_python.sh` (Linux, macOS, WSL) or
`signature/find_python.cmd` (Windows) tries `PYTHON=` if given, then every `python3`, `python`
and `py` on PATH, and skips the Windows Store stubs that only open the Store. If none works,
pass `PYTHON=`. The catalog comes from the
Hugging Face datasets API, which sometimes answers 503; web-setup then says so, and you can
run it again later or copy `signature/wine.sqlite` from another checkout.
`python3 signature/web_setup.py --no-edges` skips the edge scan.

The page has two steps:

1. **Shipment.** N, the number of cases (1 to 3,000), and D, the one-way distance in miles.
   Edge-case buttons fill in both fields (then press *Plan the shipment*), in two groups:
   - **Truck filling:** sizes at 100 miles where greedy cannot fill the cheapest truck mix
     and its own plan brings another truck (adds one, or swaps one for a bigger one).
   - **Distance:** one size at two neighboring scanned distances where the outcome changes:
     greedy brings a different truck at each, or costs more at one and the same at the other.

   The buttons are read from the saved edge-case scans, so they match this catalog; with no
   saved scan there are none. The fleet panel shows the four vehicles and their cost figures.
2. **Dispatch plan.** All five methods plan the delivery (see
   [Wine dispatch planner](#wine-dispatch-planner)). The page leads with the best dispatch:
   - **Two panels when DP and greedy load the trucks differently:** *best dispatch for
     filling trucks fully* (the top-ranked plan, normally a DP method) and *best dispatch for
     filling trucks with the fewest operations* (the greedy plan with the lowest cost, then
     the fewest operations), which may cost more.
   - **One panel, *DP and greedy optimal*, when they load the trucks the same.**

   Each panel shows the algorithm with its operations and table cells, the trucks drawn with
   their cargo groups, and a table: truck, cases, fill %, packed / payload kg, and round-trip
   cost at D. Below, the **delivery results**: one table for the DP methods (1a, 1b, 1c) and
   one for greedy (2a, 2b), each with the algorithm, its trucks, the operations and table
   cells spent loading the plan's trucks, and the delivery cost. Click a column heading to
   sort a table by operations or by table cells (ties go to the other one).

   The operations and table cells on this page count only the calls that loaded the plan's
   trucks. The small-box baseline and the truck mixes that were tried and rejected are left
   out; the JSON still reports them.

**Table cells used**, per `./p3` call, from the counters the solvers already print:

| Method | Table cells used |
|---|---|
| 1a | n·W: every cell of the table is filled |
| 1b | only the cells the memory function filled: its operation counter minus the backtrack steps |
| 1c | the hash-table entries stored (its Space Taken line) |
| 2a, 2b | none: greedy keeps the n orders sorted or in a heap |

The dispatch-plan page adds these up over the calls that loaded the plan's trucks. The JSON
also sums them over every call a method made while planning (the small-box baseline, the
vehicle mixes it could not fill, and the plan) and gives the largest single table. 1b's figure is derived, so it is checked three ways: the planner stops with a
verification error if it ever comes out below 1 or above n·W (instead of showing a made-up
number), `make web-setup` confirms it equals 1c's entry count on a known instance, and on the
graded cases p00–p08 and p20–p28 it equals 1c's Space Taken every time.

**No false 100%.** Every percentage the planner and the signature scripts show goes through
`signature/wine_numbers.py` (the page uses the same rule): it shows 100% only when a truck is
exactly full and 0% only when a share is exactly zero. 20,403 of 20,411 kg is shown as 99.9%
with "8 kg free", and a loss of $4 on $1,000,000 as "<0.01%", never as "0.00%". The expected
expense breakdown (JSON and terminal) splits each dispatch's cost (rounded to the cent once) into whole-cent parts that
add up to it exactly, so every row and column of the table sums to its total.

**Edge-case scan** (`signature/wine_edges.py`). For each N the scan builds the same shipment
the dispatch-plan page would, and finds its cheapest vehicle mix (the cost lower bound). Every
size is then loaded with 1b and 2a on that mix, largest vehicle first; none is skipped.
Where one method fills the mix and the other does not, all five methods plan the shipment in
full. Results are cached in `output/edge_cases.json` by catalog and distance. A distance that
was not pre-scanned takes about a minute the first time. (`EDGE_SCAN["spare_kg"]` in the
config can be set to a number to skip sizes with more spare payload than that; the tests use
it to stay quick, and the record then counts how many sizes were skipped.) The page's
edge-case buttons come from these saved scans (`presets` in `wine_edges.py`). A "same cost"
button is offered only from a complete scan (every size loaded, none failed and none that
neither method could fill), where a size that is not an edge case had both methods fill the
cheapest mix.

```sh
python3 signature/wine_edges.py --miles 250      # one distance in the terminal (--miles repeats)
python3 signature/wine_edges.py --fresh          # rescan 1, 10, 100 and 1,000 miles even when cached
```

What the committed scan shows (made 2026-12-09 with this machine's wine catalog):

| D | Shipments checked | Exact DP edges out greedy | Greedy edges out exact DP | Greedy's extra cost | Cargo van added |
|---:|---:|---:|---:|---:|---:|
| 10 mi | 3,000 of 3,000 | 15 | 0 | $408.57 | 1 |
| 100 mi | 3,000 of 3,000 | 6 | 0 | $827.23 | 1 |
| 1,000 mi | 3,000 of 3,000 | 6 | 0 | $6,832.23 | 1 |

- Greedy never edged out exact DP, and exact DP filled the cheapest mix in every one of the
  9,000 shipments. Every edge case had at most 47 kg of spare payload on its cheapest mix.
- **2,358 cases**: 1b fills the two semis. 2a, loading the same two semis in the same order,
  leaves 80 kg, so its plan adds a cargo van ($253.61 at 100 miles). Without the van that
  remainder would need a small box truck, $109.72 more.
- **2,448 to 2,450 cases**: the cheapest mix itself includes a cargo van. 1b fills it, and 2a
  has to send a small box truck in its place.
- **1,446 and 1,447 cases**: 2a has to swap a small box truck for a large one.
- At 10 miles smaller shipments show up too. At 529 and 530 cases 2a's plan replaces two
  small box trucks with a large box and a van, and at 544 cases it replaces a large box and
  a van with a semi.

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
```

`--report` writes `output/signature_results.json` and, under `graphs/`, CSV files
plus three charts (PNG needs matplotlib): basic operations per method per case,
dollars greedy loses, and the states 1c stored as a share of the full table. Only `./p3`
and the committed `data/` files are needed; if `signature/wine.sqlite` matches them, orders
are labelled with their wine and delivery distance. These benchmark cases are terminal-only
now: the web page is the truck planner above.

How to read the ranking: basic operations are each algorithm's own counter as printed
by `./p3`, not a running time. 1b and 1c solve the same subproblems; 1c counts the key
comparisons in its hash chains, so the gap between them is a counting difference. That
is why memory, not the counters, decides between the exact methods. The graded run's
k = n·W buckets would make 1c larger than the table on every case.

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
saves nothing. `python3 signature/wine_evidence.py` prints the saved season as its third
part: the season totals, what each greedy left on the dock, and every run. The file records
a fingerprint of the catalog, distances, format mix and order rule, so the script says when
it is out of date; without the file it prints the command to run.

The dispatch planner uses the same logic: its loading comparison (terminal only) loads each
vehicle by dollars (with late cost); its travel plan, where every order must ship, packs by
kilograms so the cheap vehicle mix still fits.

## Cost case: is the optimal algorithm worth running?

This was the web page's opening view; it now runs in the terminal. It asks whether the exact
methods (1a, 1b, 1c) cost less overall than greedy (2a, 2b), in the two places the project
spends money, and answers from measurements made with our own `./p3`. `signature/wine_evidence.py` builds
every number and every sentence of the conclusion, so the wording follows the data.

```sh
make
python3 signature/wine_evidence.py           # the tables and answers below
python3 signature/wine_evidence.py --sweep   # re-run the trip sweep, about 25 minutes; needs the wine catalog
```

**1. One truck, more orders than room (p20–p28).** The knapsack chooses which orders go.
It compares the optimal load with the project's greedy, and with a control greedy that
skips an order that does not fit and keeps going (computed in Python; it is not one of the
five graded methods).

| | Optimal is worth more by | Share of the optimal value | Trucks where optimal is ahead |
|---|---:|---:|---:|
| Against the project's greedy (stops at the first misfit) | $10,274 | 0.76% | 9 of 9 |
| Against a greedy that skips and continues | $3,620 | 0.27% | 7 of 9 |

**2. Every order ships (the dispatch planner's travel plan).** Nothing is left behind, so the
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
`output/biweekly_season.json`), made with this machine's wine catalog. The trip sweep used
three vehicles (small box, large box, semi), before the cargo van was added, so
`wine_evidence.py` now marks it out of date. The edge-case scan (`wine_edges.py`) answers the
same question with all four vehicles, in seconds instead of 25 minutes.

Limits: the dollars are modeled; the sweep is a census of
shipment sizes with one order pool per size, not a forecast of a real winery's shipments;
and exact loading reaching the floor in every measured shipment is a measurement, not a
proof. The sweep uses 1b and 2a; all five methods were re-run on the 103 scenarios that
matter (every miss plus a regular sample) and agreed within their class.

The sweep file is tied to the wine catalog and the model configuration. If either changes,
`wine_evidence.py` says the sweep is out of date; without the file it shows part 1 only, with
the command above. The web app's dispatch-plan page answers the same question for the shipment on
screen, in the summary line of its algorithm comparison (step 5).

## Wine dispatch planner

The model behind the web app. It ships a whole wine shipment from the winery, and the
project's five methods load the vehicles. Every model number lives in
`signature/wine_dispatch_config.py`, and all checks and arithmetic run in Python
(`signature/wine_dispatch.py`). The page only sends the inputs and draws the results.

```sh
make web-setup                                                         # once: ./p3 and the wine catalog
python3 signature/wine_dispatch.py --cases 1400 --miles 100            # shipment, loading comparison and travel plan in the terminal
python3 signature/wine_dispatch.py --cases 1400 --miles 100 --json output/dispatch.json
```

The catalog file (`signature/wine.sqlite`) is not committed. `make web-setup` builds it, or
`python3 signature/wine_pipeline.py fetch`. Without it the page shows a setup notice with
the command. The benchmark cases still work, because they read only `data/`.

**Shipment.**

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
- Cost: every dispatch is a round trip of 2D miles:

```text
dispatch_cost = fixed + fuel + labor + vehicle_expense
fuel = 2D x $5 / MPG    labor = 2D x driver $/h / mph    vehicle_expense = 2D x $/mile
```

Each dispatch's cost is rounded half-up to cents once. Plan totals are sums of those cents.
The dispatch-plan page's cost section (step 2) shows each vehicle's per-dispatch cost split
into these four parts, and the plan's total.

| Vehicle | Payload | MPG | Driver | Speed | Vehicle | Fixed |
|---|---:|---:|---:|---:|---:|---:|
| Cargo van (high roof) | 1,588 kg | 16 | $25/h | 45 mph | $0.25/mi | $30 |
| Small box | 4,536 kg | 10 | $30/h | 45 mph | $0.40/mi | $50 |
| Large box | 7,711 kg | 8 | $35/h | 45 mph | $0.60/mi | $85 |
| Semi | 20,411 kg | 6.5 | $45/h | 45 mph | $0.83/mi | $150 |

The cargo van is the cheapest dispatch but carries about a third of a small box truck
(3,500 lb). It pays off only for a remainder that would otherwise need a whole box truck,
which is the spill a greedy packing can leave behind. The figures are model parameters, not
quotes.

**Loading comparison (terminal only).**

- What runs: every method loads every vehicle once from the full shipment, which is 20 runs
  of `./p3 ptrip --method M` (the graded rules).
- Problem: maximize the sum of `value_j * x_j` with the total `kg_j * x_j` at most the payload.
  Each item is one whole order; its value is wholesale revenue plus the late penalty avoided.
- Checks: Python verifies each returned subset (IDs, no repeats, the payload, and that the
  reported value equals the chosen orders' total). It also checks that 1a, 1b and 1c reach
  the same load.

**Travel plan (the web page's dispatch-plan step).** Every dispatch costs `dispatch_cost`
above. Each truck-loading call is a 0/1 knapsack with value = weight, so it packs the
greatest weight it can into that one truck. Each method plans on its own:

1. **Baseline.** Small box trucks are loaded one after another until every order has
   shipped. Their total cost is B.
2. **Candidates.** The planner enumerates every (Jv, Js, Jl, Jt), the numbers of van, small,
   large and semi dispatches, with Ji ≤ floor(B / cost_i). A candidate is kept if
   `1588·Jv + 4536·Js + 7711·Jl + 20411·Jt ≥ shipment kg` and its cost is ≤ B. The kept
   candidates are sorted by cost, then by fewer dispatches, then by (Jv, Js, Jl, Jt).
3. **Loading.** For each candidate, the planner starts again from the full shipment. It
   dispatches the semis first, then the large trucks, then the small ones, then the vans,
   and the method loads each vehicle from the orders still waiting. A candidate is rejected
   if orders are left over, if a dispatch is unused or if a vehicle makes no progress.
4. **Result.** The first candidate that ships everything is the method's *best strategy
   found*. That proves the plan is feasible.
5. **Cost lower bound.** The first-ranked candidate is the cheapest mix whose combined
   payload covers the shipment, and it is the same mix for every method. A cheaper mix
   can't carry the shipment, so that mix's cost is a lower bound no plan can beat. A plan
   that costs exactly the lower bound is marked **lower bound reached**: no plan in this
   model costs less. A plan above it is only the cheapest plan that method found, not a
   proven optimum. A single DP call finds the best fill for one truck; filling the trucks
   one after another does not by itself prove the whole plan is cheapest.

The best algorithm on the dispatch-plan page is the one with the lowest delivery cost. Among
plans that cost the same, the one that packs its trucks fullest ranks higher (the heaviest
first truck, then the second, and so on), so a DP plan that fills a truck completely ranks
above a greedy plan at the same cost. Then come the fewest basic operations spent loading the
plan's trucks, then the fewest table cells those calls filled.

If no cheaper mix works, the result is the baseline. Resource limits apply to every method:

| Limit | Value |
|---|---:|
| Attempts | 400 |
| Solver calls | 4,000 |
| Time per method | 180 s |
| Enumerated (Jv, Js, Jl, Jt) | 250,000 |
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

- **Basic operations.** Each method's own counter, as `./p3` prints it, the measure Task 3
  compares. The page shows the accepted plan's calls only. The JSON splits them by phase: the
  accepted plan's calls, the baseline's calls,
  the calls that tested rejected mixes, and the planner's own steps (one per truck mix
  examined, sort comparison, group scanned while removing loaded groups, and capacity
  check), which are counted the same way for every method. End-to-end = baseline +
  candidate tests + planner steps; when the kept mix is the baseline's own, its calls count
  once. The counters measure different kinds of step (1c counts hash-chain key
  comparisons), so each is shown with its unit.
- **Measured time** (terminal and JSON). Wall-clock time per method, including starting `./p3` once per call.
  The five methods run at the same time, so it is a separate, rough metric, not the
  operation count.
- **Table cells.** See [the table above](#web-app-wine-truck-planner-signature-demo).
- **Peak memory** (terminal and JSON). The estimated auxiliary bytes of the largest single
  solver call plus the planner's own state at that moment: 4 B per table cell for 1a and 1b,
  24 B per stored state plus 8 B per bucket for 1c, and 12 B per item copy for 2a and 2b.
- **Shipment generation.** It is shared by all methods and is not counted against any of
  them.

Results are cached per scenario. The scenario ID is a hash of the order pool, D, the
vehicles and the fuel price.

JSON API used by the page:

| Endpoint | Body | Returns |
|---|---|---|
| `GET /api/planner/setup` | | catalog status, the public model configuration and the edge-case buttons (`presets`) |
| `POST /api/planner/plan` | `{"cases": "...", "miles": "..."}` | `{"scenario": ..., "travel": ...}`: the shipment, each method's plan, the best method and its expenses |

Errors come back as `{"error": {"code", "message", "field", "hint"}}`:

| Status | Meaning |
|---:|---|
| 400 | Bad input |
| 409 | A missing wine category |
| 413 | Over a resource limit |
| 503 | The catalog is missing |
| 500 | A solver or verification failure |

Tests (standard library only; the solver tests need a built `p3`):

```sh
python3 -m unittest discover -s signature/tests -v
python3 signature/wine_web.py --check        # plan the default shipment and scan its edge cases, no server
```

`signature/tests/test_wine_evidence.py` covers the cost case, including sweeps whose numbers
do not favor the exact method, so the script cannot claim more than was measured.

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
`graphs/hash_sweep.png`.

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
python3 signature/wine_signature.py --report --source sqlite
```

The pattern lives in Python on purpose: `./p3` must stay file-only for grading, so the
database and the network stay outside the C++ program. Files and SQLite give identical
cases and results. The API source with the default 2 pages is a fresh 200-wine sample, so
its orders differ; with `--pages 30` (a few minutes of fetching) it reproduces the
committed cases exactly.

## Pictures and AI use

The page's header picture is `signature/images/sonoma-road.jpg`. To use your own photo,
replace the file and keep the name. Without it the page still works on a plain panel. The
folder's other two pictures (`sonoma-hero.jpg`, `sonoma-grapes.jpg`) were used by the earlier
version of the page.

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
- The planner view and JSON API in `signature/wine_web.py` (since rewritten, see below).
- `signature/tests/test_wine_dispatch.py`.

So was the cost case (Claude): `signature/wine_evidence.py`, the trip sweep it writes to
`output/trip_sweep.json`, `signature/tests/test_wine_evidence.py`, the `loader_effect`
summary in `wine_dispatch.py` and the cost-case view in `wine_web.py` (since removed from the
page). Its skip-and-continue greedy and first-fit loader are Python controls for comparison
only.

So was the biweekly model (Claude): `signature/wine_formats.py` (Montgomery County warehouse
formats), `signature/wine_biweekly.py` (p25–p28, season runs), the dollar-valued loading
step and late-penalty fields in `wine_dispatch.py` / `wine_dispatch_config.py`, and the
matching test and README updates.

So was the stripped-down truck planner web app (Claude, 2026-12-09):

- `signature/wine_web.py`, rewritten as the three-step page (shipment, results, edge cases)
  with its `plan` and `edges` endpoints; the old benchmark, cost-case and loading views were
  removed from the page.
- `signature/wine_edges.py`, the edge-case scan and its cache `output/edge_cases.json`.
- `signature/web_setup.py`, `signature/find_python.sh` and `signature/find_python.cmd`, the
  `web-setup` and `web` targets in the `Makefile`, and its per-platform build folders (so
  `mingw32-make` works from PowerShell and `make` works in WSL on the same folder).
- The cargo van in `wine_dispatch_config.py`. In `wine_dispatch.py`: the four-vehicle
  candidate enumeration, the table-cell accounting, the best-method ranking, the expected
  expense breakdown and the `fill` helper the scan uses.
- The `--web` option and menu entry in `wine_signature.py` now open this page.
- Test updates in `signature/tests/test_wine_dispatch.py` and `test_wine_evidence.py`, and
  this README section.
- The audit pass: `signature/wine_numbers.py` (percentages that never show a false 100% or
  0%) and its use in `wine_signature.py`, `wine_evidence.py`, `wine_biweekly.py`,
  `wine_dispatch.py` and the page; whole-cent expense parts (`split_cents`); the 1b cell
  check in `wine_dispatch.py` and `web_setup.py`; the exhaustive edge scan; stand-in test
  solvers whose counters have the same shape as `./p3`'s; the rewritten order-weight test;
  and `signature/tests/test_wine_numbers.py`.

So was the presentation pass on the planner (Claude, 2026-12-09):

- `signature/wine_web.py`: the page reduced to two steps. The shipment step with edge-case
  quick-input buttons, and the dispatch plan with the best-dispatch panel or panels and the
  DP and greedy delivery tables, sortable by operations or table cells. The edge-case step
  and its `/api/planner/edges` endpoint were removed; the setup response carries the buttons.
- `signature/wine_dispatch.py`: the ranking (equal-cost plans: fuller loads first, then the
  plan's operations and table cells; `fill_key`), the per-call handoff fields on each trip,
  `load_patterns`, the per-phase operation split (baseline, candidate tests, rejected mixes,
  planner steps by kind), the lower-bound summary, and the reworded status, ranking and
  accounting text.
- `signature/wine_edges.py`: `EdgeCache.saved` and `presets` (the edge-case buttons, read
  from the saved scans); `payload_of` reuses `mix_payload`. In `wine_dispatch_config.py`,
  1 mile was added to the distances `make web-setup` scans.
- Tests for the ranking, the presets, the page and the setup response in
  `signature/tests/test_wine_dispatch.py`.
- This README's web-app and travel-plan sections.

That pass changed only Python and the page. It did not touch the C++ solvers, their
recurrences, the hash table, the sort, the heap or any operation counter. The planner-step
count was already tallied in Python around the solver calls; the pass only splits it by
kind and splits the solver counts by phase, without changing any total.

The table-cell figures reuse what the solvers already report. 1a's is n·W, 1c's is its Space
Taken entry count, and 1b's is derived in Python as its printed operation count minus the
backtrack steps, using the counter placement we chose for 1b (one per cell filled plus one
per backtrack step). A test checks that this equals 1c's entry count on the same load.

The planner calls our own 1a, 1b and 1c solvers unchanged. For 2a and 2b it reuses our
own MergeSort, MaxHeap and their operation counters. The planner's selection loops
around them follow the same counting convention as the graded greedy methods. No core
solver, recurrence, hash table, sort or heap was modified. All of this is disclosed per
the course AI policy.
