#include "dp/HashFunctions.h"

int bitLength(int value) {
    int bits = 1;
    while (value >>= 1) {
        ++bits;
    }
    return bits;
}

std::size_t vanillaHash(int i, int j, const HashContext& context) {
    if (context.k <= 0) {
        return 0;
    }

    const long long key = (i - 1LL) * context.W + j;
    long long bucket = key % context.k;
    if (bucket < 0) {
        bucket += context.k;
    }
    return bucket;
}

std::size_t bitConcatenationHash(int i, int j, const HashContext& context) {
    if (context.k <= 0) {
        return 0;
    }

    const int iBits = context.n == 0 ? 0 : bitLength(context.n);
    const int jBits = context.W == 0 ? 0 : bitLength(context.W);

    unsigned long long key = 1;
    key = (key << iBits) | i;
    key = (key << jBits) | j;
    return key % context.k;
}

// Signature-task hash: multiplicative (Fibonacci) hashing.
//
// Wine orders are whole cases, so the capacities j the memory function visits
// sit on a regular grid, and the two hashes above keep that pattern when they
// take the cell number mod k. Here the cell number is first multiplied by
// 2^64 / golden ratio, which spreads nearby and evenly spaced cells across the
// whole 64-bit range; the high bits are then reduced mod k.
std::size_t projectHash(int i, int j, const HashContext& context) {
    if (context.k <= 0) {
        return 0;
    }

    // Same unique cell number as vanillaHash: row-major position of (i, j).
    const unsigned long long row = static_cast<unsigned long long>(i - 1);
    const unsigned long long capacity =
        static_cast<unsigned long long>(context.W);
    const unsigned long long key = row * capacity + j;
    const unsigned long long mixed = key * 11400714819323198485ULL;
    return (mixed >> 24) % context.k;
}
