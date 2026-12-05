#include "dp/HashFunctions.h"

int bitLength(int value) {
    int bits = 1;
    while (value >>= 1) ++bits;
    return bits;
}

std::size_t vanillaHash(int i, int j, const HashContext& context) {
    if (context.k <= 0) return 0;

    const long long key = (i - 1LL) * context.W + j;
    long long bucket = key % context.k;
    if (bucket < 0) bucket += context.k;
    return bucket;
}

std::size_t bitConcatenationHash(int i, int j, const HashContext& context) {
    if (context.k <= 0) return 0;

    const int iBits = context.n == 0 ? 0 : bitLength(context.n);
    const int jBits = context.W == 0 ? 0 : bitLength(context.W);

    unsigned long long key = 1;
    key = (key << iBits) | i;
    key = (key << jBits) | j;
    return key % context.k;
}

// TODO: signature-task hash.
std::size_t projectHash(int, int, const HashContext&) { return 0; }
