# CS415 Knapsack Signature Project

This project will compare traditional dynamic programming, memory-function dynamic
programming, hashed/space-efficient dynamic programming, and two greedy approaches.

## Layout

```text
data/       Input instances and generated data sets
output/     Saved runs for p00-p08
graphs/     Graph scripts and report images
src/        Common input/result code, DP, greedy, and signature-task code
```

The algorithm files are currently templates. The executable already parses a
problem number or prefix, loads `p##_c.txt`, `p##_w.txt`, and `p##_v.txt`, runs
the task handlers, and prints the required report shape.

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

## Wine logistics planner

The interactive signature workflow is independent of the graded executable:

```sh
make
./p3
```

The local webpage uses the same signature evaluator and solver evidence:

```sh
python3 signature/wine_web.py
```

Before the first web run, create the SQL cache if it is not already present. For the offline presentation fixture, use:

```sh
python3 signature/wine_pipeline.py demo
```

The network-backed `all` pipeline remains available when API access is working.

Open `http://127.0.0.1:8000`. The page is a fixed, lightweight calculation visualizer: it uses the read-only SQL cache, runs the four configured truck/weight scenarios, shows the best generated plan and textual route calculations, compares value/basic operations/reported space, and can export the best eligible manifest. It has no personal route editor or map. Use `python3 signature/wine_web.py --check` to run the same benchmark without starting the server. Stop the local server with Ctrl+C.

With no argument, `./p3` prints `Entering wine logistics signature functionality.` and enters the wine planner. Project functionality accepts a case number/prefix and invokes the existing solver; the prior direct form, `./p3 1`, remains supported. Within the signature menu, choose Monday for the committed `p20`/`p21` comparison, or choose the box-versus-semi comparison. When `signature/wine.sqlite` exists, the planner asks whether to use it or the offline six-order demonstration. Results are written to `output/wine_monday_plans.json` or `output/wine_plans.json`; charts and chart-ready CSV files are written under `graphs/`; an eligible dispatch selection is written to `output/wine_manifest.json`.

The terminal truck comparison still evaluates solver results with the shared route evaluator. The webpage is intentionally narrower: the solver chooses between box truck and semi for the current parameters, and the browser displays generated-plan routes without a personal draft route. Truck plans rank by estimated revenue after the route's fuel and driver costs; Monday retains its delivery-adjusted value basis.

Truck and trip assumptions are in `signature/truck_profiles.json`. The default comparison uses 120 round-trip miles and $4/gallon diesel. The planner uses only Python's standard library, including a dependency-free PNG exporter. End-of-input and Ctrl+C return cleanly to the shell.

The planner is AI-assisted integration work around the student's existing solver: input adaptation, terminal presentation, logistics cost modeling, validation, JSON manifests, and chart exports. The student should disclose that integration in the signature presentation according to the course AI policy.
