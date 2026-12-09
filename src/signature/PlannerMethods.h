#ifndef PLANNER_METHODS_H
#define PLANNER_METHODS_H

#include "common/KnapsackInput.h"
#include "common/Result.h"

#include <cstddef>
#include <string>

// Signature extension (wine dispatch planner). Nothing here changes the graded
// `./p3 N` run: these entry points are reached only through the opt-in flags
//   ./p3 <case> --method <1a|1b|1c|2a|2b>          one graded method, unchanged
//   ./p3 <case> --planner-method <1a|1b|1c|2a|2b>  one method under the planner rule
//
// The planner loads trucks by kilograms (value = weight), so every value/weight
// ratio ties. Under the planner rule 1a, 1b and 1c run unchanged; 2a and 2b keep
// the graded MergeSort and MaxHeap (and their counters) but order orders by
// descending weight, then ascending item number, and skip an order that does
// not fit instead of stopping there.

// 2a under the planner rule: MergeSort by (weight desc, item asc), one pass that
// skips misfits, then the subset listing pass.
Result plannerSortGreedy(const KnapsackInput& input);

// 2b under the planner rule: bottom-up MaxHeap on the same key, deleteMax until
// the heap is empty or nothing left can fit, then the subset listing pass.
Result plannerHeapGreedy(const KnapsackInput& input);

// Estimated auxiliary bytes the method allocates, from this build's type sizes.
// Allocator bookkeeping and container headers are not included.
std::size_t estimatedAuxiliaryBytes(const std::string& method, const KnapsackInput& input,
                                    const Result& result);

// Runs one method on an already loaded case and prints its block. Returns the
// process exit status (0 on success).
int runSingleMethod(const KnapsackInput& input, const std::string& method, bool plannerRule);

#endif
