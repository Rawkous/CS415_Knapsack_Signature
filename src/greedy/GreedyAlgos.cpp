#include "greedy/GreedyAlgos.h"

#include "greedy/Sort.h"
#include "greedy/MaxHeap.h"

#include <vector>


Result sortBasedGreedy(const KnapsackInput& input) {
    const int n = input.n();
    Result result;

    std::vector<HeapItem> items;
    items.reserve(n);
    for (int i = 1; i <= n; ++i) {
        items.push_back({i, input.v(i), input.w(i)});
    }

    MergeSort sorter;
    sorter.sort(items);
    result.basicOps = sorter.basicOps();

    int remaining = input.W();
    std::vector<bool> taken(n + 1, false);
    for (const HeapItem& candidate : items) {
        ++result.basicOps;
        if (candidate.weight > remaining) {
            break;
        }
        taken[candidate.item] = true;
        remaining -= candidate.weight;
        result.value += candidate.value;
    }

    for (int i = 1; i <= n; ++i) {
        ++result.basicOps;
        if (taken[i]) {
            result.subset.push_back(i);
        }
    }
    return result;
}


Result heapBasedGreedy(const KnapsackInput& input) {
    const int n = input.n();
    Result result;

    std::vector<HeapItem> items;
    items.reserve(n);
    for (int i = 1; i <= n; ++i) {
        items.push_back({i, input.v(i), input.w(i)});
    }

    MaxHeap heap(items);

    int remaining = input.W();
    std::vector<bool> taken(n + 1, false);
    while (!heap.empty()) {
        const HeapItem candidate = heap.deleteMax();
        ++result.basicOps;
        if (candidate.weight > remaining) {
            break;
        }
        taken[candidate.item] = true;
        remaining -= candidate.weight;
        result.value += candidate.value;
    }
    result.basicOps += heap.basicOps();

    for (int i = 1; i <= n; ++i) {
        ++result.basicOps;
        if (taken[i]) {
            result.subset.push_back(i);
        }
    }
    return result;
}
