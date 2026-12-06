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
