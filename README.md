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
problem number or prefix, loads `data/p##_c.txt`, `data/p##_w.txt`, and
`data/p##_v.txt`, runs the task handlers, and prints the required report shape.

## Build and run

```sh
make
./p3 1
```

The argument may also be a full prefix, such as `./p3 p01`.
