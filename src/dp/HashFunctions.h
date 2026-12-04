#ifndef HASH_FUNCTIONS_H
#define HASH_FUNCTIONS_H

#include <cstddef>

std::size_t vanillaHash(int key, std::size_t bucketCount);
std::size_t bitConcatenationHash(int key, std::size_t bucketCount);
std::size_t projectHash(int key, std::size_t bucketCount);

#endif
