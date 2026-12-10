#ifndef DYNAMIC_PROGRAMS_H
#define DYNAMIC_PROGRAMS_H

#include "common/KnapsackInput.h"
#include "common/Result.h"
#include "dp/HashFunctions.h"

Result traditionalDynamicProgramming(const KnapsackInput& input);
Result MFKnapsack(const KnapsackInput& input);
Result hashedMemoryFunctionDynamicProgramming(const KnapsackInput& input);
// Use the same solver with a different hash or bucket count for comparisons.
Result hashedMemoryFunctionDynamicProgramming(
    const KnapsackInput& input, HashFunction hash, int k);

#endif  // DYNAMIC_PROGRAMS_H
