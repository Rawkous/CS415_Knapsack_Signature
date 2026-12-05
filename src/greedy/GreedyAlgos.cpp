#include "greedy/GreedyAlgos.h"

#include "greedy/Sort.h"
#include "greedy/MaxHeap.h"

#include <vector>

/*
n ← input.n()
W ← input.W()
result ← empty Result

1. Build the item list (item numbers 1..n)
items ← empty list of HeapItem
for i ← 1 to n:
    add { item = i, value = input.v(i), weight = input.w(i) } to items

2. Sort by v/w, highest first
sorter ← MergeSort
sorter.sort(items)
result.basicOps ← sorter.basicOps()

3. Take items in that order; stop at the first one that doesn't fit
remaining ← W
taken[1..n] ← false
for each x in items (in sorted order):
    result.basicOps ← result.basicOps + 1        // one comparison: does x fit?
    if x.weight > remaining:
        stop                                     // spec: stop right after the first misfit
    taken[x.item] ← true
    remaining ← remaining − x.weight
    result.value ← result.value + x.value

4. List the chosen items in increasing order
for i ← 1 to n:
    result.basicOps ← result.basicOps + 1
    if taken[i]:
        add i to result.subset

return result*/
Result sortBasedGreedy(const KnapsackInput& input) {
    // From input: n = input.n(), W = input.W(), w(i) = input.w(i), v(i) = input.v(i)
    // (items are 1..n).
    // TODO: Implement 2a.
    return {};
}



/*
n ← input.n()
W ← input.W()
result ← empty Result

1. Build the item list (item numbers 1..n)
items ← empty list of HeapItem
for i ← 1 to n:
    add { item = i, value = input.v(i), weight = input.w(i) } to items

2. Build a max-heap of the items bottom-up, using v/w as the key
heap ← MaxHeap(items)                            // constructor runs heapBottomUp

3. Take items in order of highest v/w with deleteMax(); stop at the first one that doesn't fit
remaining ← W
taken[1..n] ← false
while not heap.empty():
    x ← heap.deleteMax()
    result.basicOps ← result.basicOps + 1        // one comparison: does x fit?
    if x.weight > remaining:
        stop                                     // spec: stop right after the first misfit
    taken[x.item] ← true
    remaining ← remaining − x.weight
    result.value ← result.value + x.value
result.basicOps ← result.basicOps + heap.basicOps()   // build + every deleteMax

4. List the chosen items in increasing order
for i ← 1 to n:
    result.basicOps ← result.basicOps + 1
    if taken[i]:
        add i to result.subset

return result*/
Result heapBasedGreedy(const KnapsackInput& input) {
    // From input: n = input.n(), W = input.W(), w(i) = input.w(i), v(i) = input.v(i)
    // (items are 1..n).
    // TODO: Implement 2b.
    return {};
}
