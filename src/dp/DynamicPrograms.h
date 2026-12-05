#ifndef DYNAMIC_PROGRAMS_H
#define DYNAMIC_PROGRAMS_H

#include "common/KnapsackInput.h"
#include "common/Result.h"

Result traditionalDynamicProgramming(const KnapsackInput& input);
Result MFKnapsack(const KnapsackInput& input);
Result hashedMemoryFunctionDynamicProgramming(const KnapsackInput& input);

#endif  // DYNAMIC_PROGRAMS_H
