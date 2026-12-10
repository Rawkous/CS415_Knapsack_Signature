#ifndef GREEDY_ALGOS_H
#define GREEDY_ALGOS_H

#include "common/KnapsackInput.h"
#include "common/Result.h"


Result sortBasedGreedy(const KnapsackInput& input);
Result heapBasedGreedy(const KnapsackInput& input);

#endif
