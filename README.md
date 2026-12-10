# CS415 Project 04: Knapsack (Signature Project)

- Seth Shaw
- Axel Martinez

make          # builds ./p3   
make clean    

./p3 1        # or ./p3 p01

Saved output for p00–p08 is in `output/p00.txt` … `output/p08.txt`.

## 1c hash experiment

```sh
./p3 8 --sweep    # 1c across bucket counts k with the vanilla, bit-concatenation and project hashes
```

## Signature project: wine truck planner

Needs Python 3.8 or newer (standard library only) as well as `make` and `g++`.

```sh
make web-setup    # builds ./p3, builds the wine catalog (network, first time only) and scans
                  # the edge cases (about five minutes the first time, seconds after that)
make web          # serves the planner at http://127.0.0.1:8000 (Ctrl+C to stop)
make web WEB_PORT=8765 PYTHON=/path/to/python3    # optional port and interpreter
```



