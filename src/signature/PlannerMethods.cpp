#include "signature/PlannerMethods.h"

#include "dp/DynamicPrograms.h"
#include "dp/HashTable.h"
#include "greedy/GreedyAlgos.h"
#include "greedy/MaxHeap.h"
#include "greedy/Sort.h"

#include <algorithm>
#include <climits>
#include <iostream>
#include <stdexcept>
#include <vector>

// Signature extension, written with AI assistance (see README "Pictures and AI use").
// It calls the student's solvers and data structures; it does not modify them.

namespace {

// Same bucket cap as the graded 1c run in DynamicPrograms.cpp: k = min(n * W, this).
const long long GRADED_MAX_BUCKETS = 4000037;

// The planner priority as one integer key: heavier first, then the lower item number.
//   key(i) = w_i * (n + 1) + (n + 1 - i)
// The tie part is in [1, n], so it never reaches the next weight. Each planner HeapItem
// carries value = key and weight = 1, so the graded comparators, which order by
// value/weight, order by key. The real weight is read back from the input by item number.
std::vector<HeapItem> priorityItems(const KnapsackInput& input) {
    const long long n = input.n();
    std::vector<HeapItem> items;
    items.reserve(static_cast<std::size_t>(n));
    for (int i = 1; i <= input.n(); ++i) {
        if (input.w(i) <= 0) throw std::runtime_error("planner orders need a positive weight");
        const long long key = static_cast<long long>(input.w(i)) * (n + 1) + (n + 1 - i);
        if (key > INT_MAX) throw std::runtime_error("order weights too large for the planner key");
        items.push_back({i, static_cast<int>(key), 1});
    }
    return items;
}

void listTaken(const std::vector<bool>& taken, Result& result) {
    for (std::size_t i = 1; i < taken.size(); ++i) {
        ++result.basicOps;
        if (taken[i]) result.subset.push_back(static_cast<int>(i));
    }
}

const char* methodLabel(const std::string& method, bool plannerRule) {
    if (method == "1a") return "(1a) Traditional Dynamic Programming";
    if (method == "1b") return "(1b) Memory-function Dynamic Programming";
    if (method == "1c") return "(1c) Space-efficient Dynamic Programming";
    if (method == "2a") return plannerRule ? "(2a) Greedy Approach, planner rule" : "(2a) Greedy Approach";
    if (method == "2b") return plannerRule ? "(2b) Heap-based Greedy Approach, planner rule"
                                           : "(2b) Heap-based Greedy Approach";
    return nullptr;
}

long long gradedBucketCount(const KnapsackInput& input) {
    const long long states = 1LL * input.n() * input.W();
    return std::max(1LL, std::min(states, GRADED_MAX_BUCKETS));
}

}  // namespace

Result plannerSortGreedy(const KnapsackInput& input) {
    const int n = input.n();
    std::vector<HeapItem> items = priorityItems(input);

    MergeSort sorter;
    sorter.sort(items);
    Result result;
    result.basicOps = sorter.basicOps();

    int remaining = input.W();
    std::vector<bool> taken(n + 1, false);
    for (const HeapItem& candidate : items) {
        ++result.basicOps;  // one comparison: does this order fit?
        const int weight = input.w(candidate.item);
        if (weight > remaining) continue;  // planner rule: skip it and keep going
        taken[candidate.item] = true;
        remaining -= weight;
        result.value += input.v(candidate.item);
    }
    listTaken(taken, result);
    return result;
}

Result plannerHeapGreedy(const KnapsackInput& input) {
    const int n = input.n();
    std::vector<HeapItem> items = priorityItems(input);
    Result result;

    // The lightest order, so deleteMax can stop once nothing left can fit.
    int lightest = INT_MAX;
    for (int i = 1; i <= n; ++i) {
        ++result.basicOps;
        if (input.w(i) < lightest) lightest = input.w(i);
    }

    MaxHeap heap(items);
    int remaining = input.W();
    std::vector<bool> taken(n + 1, false);
    while (!heap.empty() && remaining >= lightest) {
        const HeapItem candidate = heap.deleteMax();
        ++result.basicOps;  // one comparison: does this order fit?
        const int weight = input.w(candidate.item);
        if (weight > remaining) continue;  // planner rule: skip it and keep going
        taken[candidate.item] = true;
        remaining -= weight;
        result.value += input.v(candidate.item);
    }
    result.basicOps += heap.basicOps();  // build + every deleteMax
    listTaken(taken, result);
    return result;
}

std::size_t estimatedAuxiliaryBytes(const std::string& method, const KnapsackInput& input,
                                    const Result& result) {
    const std::size_t n = static_cast<std::size_t>(input.n());
    const std::size_t W = static_cast<std::size_t>(input.W());
    const std::size_t takenBytes = (n + 1 + 7) / 8;  // vector<bool> taken[0..n]
    if (method == "1a" || method == "1b") return (n + 1) * (W + 1) * sizeof(int);
    if (method == "1c") {
        if (n == 0 || W == 0) return 0;  // the solver returns before allocating a table
        return result.spaceTaken * HashTable::entryBytes() +
               static_cast<std::size_t>(gradedBucketCount(input)) * HashTable::bucketBytes();
    }
    // Item list, plus MergeSort's copies along one recursion path (n + n/2 + ... < 2n).
    if (method == "2a") return 3 * n * sizeof(HeapItem) + takenBytes;
    // Item list, plus the heap array H[0..n].
    if (method == "2b") return (2 * n + 1) * sizeof(HeapItem) + takenBytes;
    return 0;
}

int runSingleMethod(const KnapsackInput& input, const std::string& method, bool plannerRule) {
    const char* label = methodLabel(method, plannerRule);
    if (!label) {
        std::cerr << "Unknown method '" << method << "'. Use 1a, 1b, 1c, 2a or 2b.\n";
        return 2;
    }

    Result result;
    try {
        if (method == "1a") result = traditionalDynamicProgramming(input);
        else if (method == "1b") result = MFKnapsack(input);
        else if (method == "1c") result = hashedMemoryFunctionDynamicProgramming(input);
        else if (method == "2a") result = plannerRule ? plannerSortGreedy(input) : sortBasedGreedy(input);
        else result = plannerRule ? plannerHeapGreedy(input) : heapBasedGreedy(input);
    } catch (const std::exception& error) {
        std::cerr << "Method " << method << " failed: " << error.what() << '\n';
        return 1;
    }

    std::cout << "Single method " << method << (plannerRule ? " (planner rule)" : "") << " on "
              << input.prefix << ": capacity = " << input.capacity
              << ", items = " << input.itemCount() << "\n\n";
    std::cout << label << " Optimal value: " << result.value << '\n';
    std::cout << label << " Optimal subset: {";
    for (std::size_t i = 0; i < result.subset.size(); ++i) {
        if (i != 0) std::cout << ", ";
        std::cout << result.subset[i];
    }
    std::cout << "}\n";
    std::cout << label << " Total Basic Ops: " << result.basicOps << '\n';
    if (method == "1c") {
        std::cout << label << " Space Taken: " << result.spaceTaken << '\n';
        std::cout << "(1c) Buckets: " << (input.n() == 0 || input.W() == 0 ? 0 : gradedBucketCount(input))
                  << '\n';
    }
    std::cout << '(' << method << ") Auxiliary bytes (estimated): "
              << estimatedAuxiliaryBytes(method, input, result) << '\n';
    return 0;
}
