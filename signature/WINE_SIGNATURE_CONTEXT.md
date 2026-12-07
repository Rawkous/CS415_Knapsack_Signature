# CS415 Wine Logistics Signature Project Context

This document explains the current wine logistics signature functionality and its logical pipeline. It is intended to be given to another AI or collaborator for design refinement.

## Purpose

The signature layer adds a logistics interpretation around the existing CS415 0/1 knapsack solver. The five existing C++ algorithms remain the source of truth:

- 1a: traditional dynamic programming
- 1b: memory-function dynamic programming
- 1c: hashed dynamic programming
- 2a: sort-based greedy
- 2b: heap-based greedy

The signature layer prepares wine-order data, invokes the solver, maps selected item positions back to whole orders, checks truck eligibility, calculates transportation costs, recommends a plan, and exports results. It does not reimplement the algorithms.

## Launch behavior

Build and launch the signature mode from the project root:

    make
    ./p3

When no argument is supplied, src/main.cpp prints:

    Entering wine logistics signature functionality.

It launches:

    python3 signature/wine_planner.py --signature

The original project solver remains available:

    ./p3 1
    ./p3 p20

The main signature implementation is signature/wine_planner.py.

## Current signature menu

    CS415 Wine Load Planner

    1. Monday capacity comparison
    2. Box truck versus semi
    0. Back to the functionality menu

## Complete logical pipeline

    ./p3
      -> C++ launcher
      -> Python wine planner
      -> Select comparison type
      -> Load or create backlog
      -> Normalize orders
      -> Build solver scenarios
      -> Write temporary knapsack files
      -> Invoke existing C++ solver
      -> Parse five method results
      -> Validate returned subsets
      -> Reconstruct loaded and deferred orders
      -> Calculate totals, eligibility, and costs
      -> Recommend an eligible plan
      -> Display summary and detail menus
      -> Save JSON, manifest, PNG, and CSV outputs

## Common order model

Every source is normalized into records shaped like:

    {
      "order_id": "demo-01",
      "cases": 120,
      "packed_kg": 1920,
      "value_usd": 10000,
      "destination": "optional"
    }

The solver receives only numeric weights, values, and capacity. The planner preserves the original one-based item position so a returned subset such as {1, 4, 6} maps back to the correct orders.

## Monday data flow

Monday reads:

    data/p20_c.txt
    data/p20_w.txt
    data/p20_v.txt
    data/p21_c.txt
    data/p21_w.txt
    data/p21_v.txt

p20 and p21 represent the same ordered backlog in different active units:

| Scenario | Active solver weight | Capacity |
|---|---|---:|
| p20 | Cases | 280 cases |
| p21 | Packed kilograms | 4,536 kg |

The adapter:

1. Reads both capacities.
2. Reads both weight vectors.
3. Reads both value vectors.
4. Confirms all vectors have equal lengths.
5. Confirms ordered values match between p20 and p21.
6. Uses original one-based positions as order IDs.
7. Creates one shared list containing cases, kilograms, and values.

Monday uses the value basis delivery_adjusted. Its values already include the modeled delivery adjustment, so the Monday view does not apply another trip charge.

Monday results are saved to output/wine_monday_plans.json.

## Box-versus-semi data flow

The planner loads signature/truck_profiles.json and then tries to read signature/wine.sqlite in read-only mode.

When the cache is available, Monday orders are read in item order and joined to wines by wine_id. Wholesale value is calculated as:

    cases x 12 bottles x wine price x (2/3 wholesale share)

If the cache is missing or unusable, the planner uses signature/wine_demo.csv.

The offline fixture contains six records:

| Order | Cases | Packed kg | Value |
|---|---:|---:|---:|
| demo-01 | 120 | 1,920 | $10,000 |
| demo-02 | 100 | 2,100 | $8,800 |
| demo-03 | 80 | 1,280 | $7,300 |
| demo-04 | 70 | 1,470 | $6,300 |
| demo-05 | 65 | 1,040 | $5,000 |
| demo-06 | 55 | 880 | $4,300 |

The user supplies round-trip mileage; the default is 120 miles.

## Generated truck scenarios

The same backlog and values are evaluated four ways:

| Case | Truck | Solver weight | Active capacity |
|---|---|---|---:|
| p25 | Box truck | Cases | 280 cases |
| p26 | Box truck | Packed kilograms | 4,536 kg |
| p27 | Semi | Cases | 600 cases |
| p28 | Semi | Packed kilograms | 10,000 kg |

For every scenario, the planner writes temporary files in the normal solver format:

    <scenario>_c.txt
    <scenario>_w.txt
    <scenario>_v.txt

All scenarios use the same orders and values. Only the active weight vector and capacity change.

## Truck and trip assumptions

The current defaults are in signature/truck_profiles.json:

    Box truck: 280 cases, 4,536 kg, 8 MPG, $0.75 driver cost/mile
    Semi:      600 cases, 10,000 kg, 6 MPG, $0.90 driver cost/mile
    Diesel:    $4/gallon, 120 round-trip miles

The equations are:

    gallons = round-trip miles / MPG
    fuel cost = gallons x fuel price
    driver cost = round-trip miles x driver rate
    trip cost = fuel cost + driver cost
    after-trip revenue = loaded revenue - trip cost

Costs are rounded to cents.

## Solver integration

The planner locates p3, p3.exe, or p3 on the system path. It invokes the resolved executable using an absolute path and a temporary working directory.

Solver output is parsed by method ID:

    (1a), (1b), (1c), (2a), (2b)

The parser reads:

- Optimal value
- Optimal subset
- Total Basic Ops
- Space Taken, when present

Empty subsets are supported.

## Candidate reconstruction and validation

For every scenario and method, the planner:

1. Reads returned one-based indices.
2. Rejects duplicate indices.
3. Rejects out-of-range indices.
4. Maps indices back to orders.
5. Recomputes selected value.
6. Rejects a solver-value mismatch.
7. Calculates loaded cases and kilograms.
8. Creates deferred IDs from the remaining backlog.
9. Checks both truck limits.

A candidate is eligible only when it has at least one selected order, selected cases are within the case limit, and selected kilograms are within the payload limit. Ineligible candidates remain available for comparison and show their overage.

## Recommendation stage

The result view filters to eligible candidates and currently ranks them by:

1. Highest solver value.
2. Method 1a as a tie-breaker.
3. Stable candidate ID order.

It displays a recommendation before the detailed submenu, for example:

    Backlog size: 6. Recommended: p26-1a

A likely refinement is to rank costed truck plans by estimated_revenue_after_trip_usd rather than raw loaded value. That would make the recommendation represent net modeled revenue.

## Result submenu

After a comparison, the current menu is:

    1. Inspect a plan's loaded and deferred orders
    2. Compare all five methods for one truck and capacity mode
    3. Export an eligible plan as a dispatch manifest
    4. Generate comparison chart files
    0. Back to the main menu

Plan inspection displays the truck, scenario, algorithm, totals, limits, mileage, gallons, fuel cost, driver cost, trip cost, and estimated after-trip revenue. It then prints separate loaded and deferred order tables containing order ID, cases, packed kilograms, value, and destination when available.

Algorithm comparison filters to one scenario, allowing all five methods to be compared under the same truck and active capacity.

Manifest export only offers eligible candidates. Before writing, it verifies that loaded and deferred orders cover the backlog exactly once.

## Saved outputs

Monday results:

    output/wine_monday_plans.json

Truck results:

    output/wine_plans.json

Dispatch manifest:

    output/wine_manifest.json

Monday chart:

    graphs/wine_capacity.png
    graphs/wine_capacity.csv

Truck chart:

    graphs/wine_trip_comparison.png
    graphs/wine_trip_comparison.csv

The result JSON preserves the backlog, source, value basis, order records, assumptions, every candidate, loaded and deferred IDs, capacity checks, solver statistics, and cost fields.

## File map

| File | Responsibility |
|---|---|
| src/main.cpp | Normal solver behavior and signature launch with no argument |
| signature/wine_planner.py | Menus, adapters, solver calls, validation, costs, recommendations, exports |
| signature/truck_profiles.json | Truck and trip defaults |
| signature/wine_demo.csv | Offline six-order fixture |
| signature/wine_pipeline.py | Existing database and committed wine-data generation pipeline |
| output/wine_monday_plans.json | Monday result data after a run |
| output/wine_plans.json | Truck-comparison result data after a run |
| output/wine_manifest.json | Selected dispatch manifest |
| graphs/ | Generated chart and CSV files |

## Where to make changes

| Desired change | Main location |
|---|---|
| Startup behavior | src/main.cpp and run_signature_functionality() |
| Signature home menu | run_signature_functionality() |
| Data-source selection | cache_orders() and run_signature_functionality() |
| Demo orders | signature/wine_demo.csv |
| Truck assumptions | signature/truck_profiles.json |
| Scenario definitions | Scenario lists in run_signature_functionality() |
| Solver parsing | parse_solver() |
| Subset validation | candidates() |
| Recommendation rule | run_view() |
| Summary table | print_table() |
| Order detail display | detail() |
| Manifest contents | export_manifest() |
| Charts | charts() |
| Saved JSON structure | save_results() |

## Recommended future user flow

A more user-oriented signature home could be:

    Entering wine logistics signature functionality.

    1. Plan Monday's load
    2. Compare box truck and semi
    3. Review saved results
    4. Review assumptions
    0. Exit

After choosing a comparison, show the operational answer first:

    Data source: offline demonstration
    Value basis: wholesale revenue
    Trip: 120 round-trip miles

    Recommended plan: Box truck, payload mode, method 1a
    Reason: highest eligible estimated revenue after trip cost

    1. Inspect recommendation
    2. Compare all algorithms
    3. View rejected plans
    4. Export dispatch manifest
    5. Generate charts
    0. Back

This gives the user the decision first while keeping algorithm evidence available.

## Refinement decisions for another AI

Preserve these invariants:

1. Do not change the five C++ algorithms unless explicitly requested.
2. Do not break original ./p3 N behavior.
3. Preserve one-based solver positions when mapping back to orders.
4. Keep all five methods, including ineligible results.
5. Keep loaded and deferred orders as an exact backlog partition.
6. Apply trip cost once per candidate trip.
7. Do not apply a second trip charge to Monday delivery-adjusted values.
8. Keep the planner usable without SQLite, network access, or plotting packages.
9. Report missing builds and inputs with corrective commands or paths.
10. Keep exports complete enough for a future local webpage.

Key choices still open:

- Should the planner ask the user to choose SQLite versus demo, or select automatically?
- Should recommendation rank by raw value or after-trip revenue?
- Should candidates be grouped by truck and capacity mode?
- Should the user see a guided workflow or a dashboard?
- Should assumptions be editable from the terminal?
- How much algorithm detail should be shown to a dispatcher versus a CS415 evaluator?

## Dispatch-logic additions implemented

The companion dispatch specification adds a shared route-and-cost evaluator and a live draft workflow.

- `signature/truck_profiles.json` now contains the box/semi profiles plus winery `W`, stops `A/B/C`, and the symmetric mileage matrix.
- `signature/wine_demo.csv` explicitly assigns the six fixture orders to stops A, A, B, C, B, and C.
- The SQLite adapter assigns cached orders to A, B, and C cyclically in original item order, starting with A.
- Every solver subset and every user draft uses the same route evaluator.
- Routes visit each unique loaded stop once, return to the winery, minimize mileage, and use lexicographic stop order for ties.
- Costs use rounded fuel and driver cents, with after-trip revenue as the truck-comparison score.
- The result JSON preserves all twenty method records, evaluated loads, distinct ranked generated plans, and the best solver-generated plan.
- The truck result view now includes a draft workflow where users can add/remove whole orders, switch trucks, inspect a solver plan, compare draft versus reference, copy a reference plan into the draft, and export an eligible draft.
- Adding an order that would exceed either cap is rejected without changing the draft. Switching trucks carries the selected IDs and recalculates both overages.
- Manifests now include route stops, individual legs, remaining capacity, cost details, deferred IDs, assumptions, and solver provenance when applicable.

The current implementation still has these presentation choices available for future refinement: grouping the table more clearly by truck, exposing route assumptions in a dedicated menu, and deciding whether the signature home should be a dashboard or a guided workflow.

