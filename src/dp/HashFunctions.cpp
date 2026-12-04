#include "dp/HashFunctions.h"

int bitLength(int value) {
    int bits = 1;
    while (value >>= 1) ++bits;
    return bits;
}

// TODO: combine i and j per the spec's vanilla hash, then reduce mod context.k.
std::size_t vanillaHash(int, int, const HashContext&) { return 0; }

// TODO: concatenate the bits of i (bitLength(context.n) bits) and j
// (bitLength(context.W) bits), then reduce mod context.k.
std::size_t bitConcatenationHash(int, int, const HashContext&) { return 0; }

// TODO: signature-task hash.
std::size_t projectHash(int, int, const HashContext&) { return 0; }
