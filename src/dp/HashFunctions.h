#ifndef HASH_FUNCTIONS_H
#define HASH_FUNCTIONS_H

#include <cstddef>

// Everything a hash function may need beyond the (i, j) key itself.
// n = number of items, W = knapsack capacity, k = number of buckets in the table.
struct HashContext {
    int n = 0;
    int W = 0;
    int k = 0;
};

// Every hash maps the DP cell (i, j) to a bucket index in [0, k).
// The common signature lets HashTable take any of them, including the
// signature-task hash, without changes.
using HashFunction = std::size_t (*)(int i, int j, const HashContext& context);

// Number of bits needed to represent value (bitLength(0) == 1).
int bitLength(int value);

std::size_t vanillaHash(int i, int j, const HashContext& context);
std::size_t bitConcatenationHash(int i, int j, const HashContext& context);
std::size_t projectHash(int i, int j, const HashContext& context);

#endif
