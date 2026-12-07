# CS415 Wine Logistics Project Scope and Handoff Context

This file is a working handoff document for the next implementation phase. It summarizes the existing project, the signature functionality, the observed behavior, the requirements gathered from the wine-dispatch documents, and the open decisions that should be resolved before making more changes.

## 1. Existing CS415 project

This repository is a CS415 0/1 knapsack project.

The original project is a C++ command-line solver built with:

    make

The original direct interface is:

    ./p3 1
    ./p3 p20

The executable reads:

    data/pNN_c.txt
    data/pNN_w.txt
    data/pNN_v.txt

The original solver produces five method sections:

- 1a: Traditional Dynamic Programming
- 1b: Memory-function Dynamic Programming
- 1c: Hashed or space-efficient Dynamic Programming
- 2a: Sort-based Greedy
- 2b: Heap-based Greedy

Each method reports:

- Optimal value
- Optimal subset
- Total Basic Ops
- Space Taken for method 1c

The existing C++ algorithms, datasets, output labels, and operation counters are assignment functionality and should not be replaced unless explicitly requested.

## 2. Current launch behavior

Running without an argument:

    ./p3

prints:

    Entering wine logistics signature functionality.

It launches:

    python3 signature/wine_planner.py --signature

Running with an argument preserves the original project mode:

    ./p3 1
    ./p3 p20

The signature planner can also be launched directly:

    python3 signature/wine_planner.py
    python3 signature/wine_planner.py --signature

Primary files:

- src/main.cpp
- signature/wine_planner.py
- signature/truck_profiles.json
- signature/wine_demo.csv
- signature/wine_pipeline.py

## 3. Signature project purpose

The signature project interprets knapsack solutions as wine delivery decisions.

The planner should allow a user to:

1. Load one ordered wine backlog.
2. Compare truck capacities.
3. Run all five existing solver methods.
4. Identify which whole orders are loaded or deferred.
5. Check both case and payload limits.
6. Estimate route and transportation cost.
7. Compare solver-generated plans.
8. Build and evaluate a user draft.
9. Export an eligible dispatch manifest.
10. Save complete evidence for later charts or a local webpage.

The planner must not split orders. Each order is either entirely loaded or entirely deferred.

## 4. Current top-level signature menu

The current signature menu is:

    CS415 Wine Load Planner

    1. Monday capacity comparison
    2. Box truck versus semi
    0. Back to the functionality menu

### Option 1: Monday capacity comparison

The Monday flow reads:

    data/p20_c.txt
    data/p20_w.txt
    data/p20_v.txt
    data/p21_c.txt
    data/p21_w.txt
    data/p21_v.txt

p20 and p21 represent the same 45-order backlog:

- p20 uses cases as the active solver weight.
- p21 uses packed kilograms as the active solver weight.

The adapter verifies:

- Equal vector lengths.
- Matching ordered value vectors.
- Original one-based item positions.

Monday uses:

    value_basis = delivery_adjusted

The Monday values already include the original delivery adjustment. A second trip charge should not be applied to the Monday comparison.

Monday results are saved to:

    output/wine_monday_plans.json

### Option 2: Box truck versus semi

When the SQLite cache exists, the planner asks the user to choose:

1. Offline six-order demonstration.
2. Read-only wine.sqlite Monday cache.
0. Back.

If the cache is absent or unusable, the planner uses:

    signature/wine_demo.csv

The cache wholesale value is calculated as:

    cases x 12 bottles x wine price x (2/3 wholesale share)

The truck comparison asks for round-trip road mileage. The default is 120 miles.

## 5. Common order model

All data sources are normalized into records shaped like:

    {
      "order_id": "demo-01",
      "cases": 120,
      "packed_kg": 1920,
      "value_usd": 10000,
      "stop_id": "A",
      "destination": "optional"
    }

The order list is the shared source for:

- The user draft.
- Every solver scenario.
- Deferred-order calculations.
- Manifest exports.
- Plan comparisons.

The solver position is the one-based position in this ordered list.

## 6. Truck scenarios

The truck comparison creates four scenarios:

| Scenario | Truck | Active solver weight | Capacity |
|---|---|---|---:|
| p25 | Box truck | Cases | 280 cases |
| p26 | Box truck | Packed kilograms | 4,536 kg |
| p27 | Semi | Cases | 600 cases |
| p28 | Semi | Packed kilograms | 10,000 kg |

Each scenario gets temporary solver files:

    pNN_c.txt
    pNN_w.txt
    pNN_v.txt

The values and order list stay the same across all four scenarios. Only the active weight vector and capacity change.

The planner invokes the solver once per scenario and captures all five methods. A successful truck benchmark has:

    4 scenarios x 5 methods = 20 method records

## 7. Truck profiles and routing

The truck profiles are stored in:

    signature/truck_profiles.json

Current truck assumptions:

| Truck | Case limit | Payload limit | MPG | Driver rate |
|---|---:|---:|---:|---:|
| Box truck | 280 | 4,536 kg | 8 | USD 0.75/mile |
| Semi | 600 | 10,000 kg | 6 | USD 0.90/mile |

Fuel:

    Diesel at USD 4.00/gallon

The route model uses:

- Winery ID: W
- Delivery stops: A, B, C
- A symmetric distance matrix
- At most three unique stops in the demo model

The demo assignments are:

| Order | Stop |
|---|---|
| demo-01 | A |
| demo-02 | A |
| demo-03 | B |
| demo-04 | C |
| demo-05 | B |
| demo-06 | C |

The route evaluator:

1. Collects unique stops from loaded orders.
2. Enumerates possible visit sequences.
3. Adds the winery at the beginning and end.
4. Selects the shortest route.
5. Uses lexicographically earliest stop order to break mileage ties.
6. Preserves the individual route legs.

Multiple orders at one stop count as multiple orders but only one stop visit.

## 8. Cost calculations

For each costed load:

    gallons = miles / MPG
    fuel cost = gallons x fuel price
    driver cost = miles x driver rate
    trip cost = fuel cost + driver cost
    after-trip revenue = loaded wholesale revenue - trip cost

Fuel and driver costs are rounded to cents using half-up rounding. Trip cost is the sum of the rounded fuel and driver costs.

The route and cost evaluator is shared by:

- Every mapped solver subset.
- The live user draft.
- Manifest export.

This prevents solver plans and user drafts from being evaluated under different rules.

## 9. Candidate validation

For every solver method, the planner validates:

1. Returned indices are integers.
2. Indices are one-based.
3. Indices are within the backlog range.
4. No index appears twice.
5. The selected value equals the solver-reported value.
6. The active solver weight fits the active solver capacity.
7. Loaded and deferred orders form a complete partition.

A mapped plan is dispatch-eligible only if:

- It loads at least one order.
- Cases are within the truck case limit.
- Packed kilograms are within the truck payload limit.

An ineligible result is not discarded. It remains available as solver evidence and reports its overage.

## 10. Solver evidence

Each method record preserves:

- Candidate ID
- Scenario
- Truck
- Active unit
- Active capacity
- Method ID
- Method name
- Method guarantee
- Solver indices
- Solver value
- Basic operations
- Space taken when present
- Loaded IDs
- Deferred IDs
- Cases
- Kilograms
- Capacity checks
- Route
- Fuel cost
- Driver cost
- Trip cost
- Estimated revenue after trip

Method explanations:

- 1a: exact active-limit result using a full table.
- 1b: exact result with needed states computed in a full allocated table.
- 1c: exact result with computed states stored in a hash table.
- 2a: greedy ordering by value per active weight.
- 2b: the same greedy rule through a max-heap.

For an algorithm comparison, the greedy value gap is calculated against method 1a for the same scenario.

## 11. Distinct solver-plan ranking

Different scenario/method pairs may produce the same loaded-order set.

The planner groups those records by:

    truck ID + canonical selected-order set

The grouped plan retains all method/scenario provenance.

Eligible generated plans are ranked by:

- Monday: modeled delivery-adjusted value.
- Costed truck comparison: estimated revenue after trip cost.

Ties use stable truck and order IDs. Equal scores share a rank.

The saved result keeps:

- All individual method records.
- Distinct ranked plans.
- The best solver-generated plan.

## 12. Live draft functionality

The truck comparison includes a user-built draft.

The draft starts empty while the best eligible generated plan is held as the comparison reference.

The user can:

1. Add an order.
2. Remove an order.
3. Switch trucks.
4. Inspect a generated solver plan.
5. Compare the draft with the inspected reference.
6. Copy the inspected plan into the draft.
7. Export an eligible draft manifest.
8. Generate comparison charts.
9. Return.

When adding an order:

- The tentative load is evaluated first.
- If either cap would be exceeded, the addition is rejected.
- The prior draft remains unchanged.
- The user is shown both case and kilogram overages.

When removing an order:

- The order is removed if present.
- The draft is recalculated.

When switching trucks:

- Selected order IDs are carried over.
- The truck profile changes.
- Cases, kilograms, route, costs, eligibility, and ranking are recalculated.
- An over-limit draft remains visible so the user can trim it.

## 13. Draft comparison

The draft can be compared against one inspected solver plan.

The comparison shows:

- Draft loaded IDs.
- Reference loaded IDs.
- Draft and reference deferred IDs.
- Loaded cases.
- Loaded kilograms.
- Revenue.
- Route.
- Fuel cost.
- Driver cost.
- Trip cost.
- Estimated after-trip revenue.
- Draft-minus-reference score difference.

The draft is ranked alongside generated plans when it is eligible. The best generated plan remains visible as a benchmark.

## 14. Observed Monday run

The observed run produced:

    Backlog size: 45
    Source: committed data/p20 and data/p21
    Value basis: delivery_adjusted

Best exact Monday result:

- Method: p20-1a
- Loaded orders: 32
- Deferred orders: 13
- Cases: 280 of 280
- Packed kilograms: 4,505 of 4,536
- Modeled value: USD 101,388
- Eligibility: eligible

The observed method rows were:

| Scenario/method | Loaded | Cases | Packed kg | Value | Result |
|---|---:|---:|---:|---:|---|
| p20 exact 1a | 32 | 280 | 4,505 | USD 101,388 | Eligible |
| p20 exact 1b | 32 | 280 | 4,505 | USD 101,388 | Eligible |
| p20 exact 1c | 32 | 280 | 4,505 | USD 101,388 | Eligible |
| p20 greedy 2a | 31 | 275 | 4,400 | USD 100,547 | Eligible |
| p20 greedy 2b | 31 | 275 | 4,400 | USD 100,547 | Eligible |
| p21 exact 1a | 31 | 283 | 4,528 | USD 101,805 | Over 3 cases |
| p21 exact 1b | 31 | 283 | 4,528 | USD 101,805 | Over 3 cases |
| p21 exact 1c | 31 | 283 | 4,528 | USD 101,805 | Over 3 cases |
| p21 greedy 2a | 31 | 275 | 4,400 | USD 100,547 | Eligible |
| p21 greedy 2b | 31 | 275 | 4,400 | USD 100,547 | Eligible |

## 15. Observed interaction issue

In the observed run, the user selected:

    Choice: 2

from the result submenu. That correctly selected the algorithm-comparison action. The planner then asked:

    Candidate ID:

The user entered:

    2

The planner treated that as a candidate ID, not as another menu option, and reported:

    Unknown choice.

Valid IDs at that prompt were values such as:

    p20-1a
    p20-2a
    p21-1a
    p21-2a

This is technically consistent with the existing code but not ideal user experience. The next refinement should replace raw candidate-ID entry with a numbered scenario or candidate selection screen.

Recommended replacement:

    Select a scenario for algorithm comparison:

    1. p20 - box truck by cases
    2. p21 - box truck by kilograms
    0. Back

Then show the five methods for the selected scenario.

## 16. Observed Ctrl+C behavior

The first Ctrl+C returned from the result submenu to the signature menu.

The second Ctrl+C interrupted the outer process and caused the C++ wrapper to print:

    Unable to launch the signature planner.

The calculation itself had not failed. The interrupt status propagated through the Python child process to the C++ system call.

Desired future behavior:

- One Ctrl+C should cleanly exit the current workflow.
- The C++ wrapper should not report a launch failure when the user intentionally interrupts.
- End-of-input should behave similarly to a clean back or exit action.

## 17. Output files

Monday results:

    output/wine_monday_plans.json

Truck results:

    output/wine_plans.json

Confirmed manifest:

    output/wine_manifest.json

Charts:

    graphs/wine_capacity.png
    graphs/wine_capacity.csv
    graphs/wine_trip_comparison.png
    graphs/wine_trip_comparison.csv

The saved results should be complete enough for a future local webpage.

## 18. Important implementation invariants

Any future AI or developer must preserve:

1. Original ./p3 N behavior.
2. Existing C++ algorithm behavior.
3. Existing solver output labels.
4. One-based item positions.
5. Whole-order loading.
6. One shared backlog for all scenarios and the draft.
7. All five method records.
8. Ineligible method results as evidence.
9. Exact loaded/deferred partition.
10. Independent case and payload caps.
11. Monday delivery-adjusted values without a second trip charge.
12. One trip cost per evaluated route.
13. Read-only SQLite access.
14. Offline demonstration fallback.
15. Standard-library terminal operation.
16. Complete result and manifest exports.

## 19. Main files to change next

| Goal | File or function |
|---|---|
| Improve opening menu | signature/wine_planner.py, run_signature_functionality |
| Replace raw ID prompts | choose_candidate and result_loop |
| Improve Ctrl+C behavior | src/main.cpp and Python main/menus |
| Change draft workflow | draft_loop |
| Change recommendation | rank_plans and print_draft_rank |
| Change cost assumptions | signature/truck_profiles.json |
| Change route model | signature/truck_profiles.json and route |
| Change demo backlog | signature/wine_demo.csv |
| Change saved result format | save_results and export_manifest |
| Change charts | charts and chart_png |
| Build browser workflow | signature/wine_web.py |
| Preserve project launcher | src/main.cpp |

## 20. Instructions for the next AI

The next implementation request should specify:

- Which menu or workflow should change.
- Whether the request applies to Monday, the truck comparison, the draft, or all views.
- Whether the solver evidence format should remain unchanged.
- Whether a change affects ranking, cost, route, or only presentation.
- Whether generated JSON and manifest schemas may change.
- Whether direct ./p3 N compatibility must remain intact.

Suggested next instruction format:

    Update the wine signature workflow so that:

    1. ...
    2. ...
    3. ...

    Preserve:
    - ...

## 21. Local webpage implementation

The local browser entry point is:

    python3 signature/wine_web.py

It serves the page at:

    http://127.0.0.1:8000

The webpage uses the same Python evaluator, route model, solver benchmark, ranking, and manifest export as the terminal planner. It uses the read-only SQL cache as its only webpage backlog source. It is intentionally a fixed calculation visualizer: it does not expose a personal draft route, manual order editor, map, or parameter editor. Instead, it exposes a same-origin JSON API for:

- Creating a demo or cache run.
- Starting the fixed four-scenario benchmark.
- Reading the best generated plan and ranked eligible plans.
- Reading all method evidence for the current benchmark.
- Exporting the best eligible generated plan.
- Generating charts.

The browser layout contains a best-plan summary, SQL backlog summary, textual route legs and costs, algorithm recommendation cards, rankings, order lists, and a solver-results panel. Solver work runs in a background thread. The server binds to 127.0.0.1 and shuts down cleanly with Ctrl+C. Use `python3 signature/wine_web.py --check` for a terminal benchmark check.
    - ...

    Change:
    - ...

    Verify:
    - ...
    - ...


