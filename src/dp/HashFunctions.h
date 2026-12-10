#ifndef HASH_FUNCTIONS_H
#define HASH_FUNCTIONS_H

#include <cstddef>

struct HashContext {
    int n = 0;
    int W = 0;
    int k = 0;
};

using HashFunction = std::size_t (*)(int i, int j, const HashContext& context);
int bitLength(int value);

std::size_t vanillaHash(int i, int j, const HashContext& context);
std::size_t bitConcatenationHash(int i, int j, const HashContext& context);
std::size_t projectHash(int i, int j, const HashContext& context);

#endif
