#ifndef SIGNATURE_TASK_H
#define SIGNATURE_TASK_H

#include "common/KnapsackInput.h"

// Runs 1c at several bucket counts k with each hash function and prints one
// row per run. Returns 0 when every run agrees with the reference answer.
int runSignatureTask(const KnapsackInput& input);

#endif
