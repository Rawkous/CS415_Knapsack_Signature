#ifndef DYNAMIC_PROGRAMS_H
#define DYNAMIC_PROGRAMS_H

#include "common/KnapsackInput.h"
#include "common/Result.h"

Result traditionalDynamicProgramming(const KnapsackInput& input);
Result MFKnapsack(const KnapsackInput& input);
Result hashedMemoryFunctionDynamicProgramming(const KnapsackInput& input);


// Helper memory function for MFKnapsack.
static int MFKnapsackHelper(const KnapsackInput& input, int i, int j, std::vector<std::vector<int>>& Table, std::size_t& basicOps);
#endif

