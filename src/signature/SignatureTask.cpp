#include "signature/SignatureTask.h"

#include "common/Result.h"
#include "dp/DynamicPrograms.h"
#include "dp/HashFunctions.h"
#include "dp/HashTable.h"

#include <cstddef>
#include <iomanip>
#include <iostream>

namespace {

struct NamedHash {
    const char* name;
    HashFunction hash;
};

const NamedHash HASHES[] = {
    {"vanilla", vanillaHash},
    {"bit-concat", bitConcatenationHash},
    {"project", projectHash},
};

// Stored states per bucket. Below 1 the table is roomy; above 1 chains must form.
const double LOADS[] = {0.5, 1, 2, 4, 8, 16};

bool isPrime(long long value) {
    if (value < 2) return false;
    for (long long d = 2; d * d <= value; ++d) {
        if (value % d == 0) return false;
    }
    return true;
}

// The usual advice for a mod-k hash: a prime number of buckets.
long long primeAtLeast(long long value) {
    if (value < 2) return 2;
    while (!isPrime(value)) ++value;
    return value;
}

// What many real hash tables use instead: the closest power of two.
long long nearestPowerOfTwo(long long value) {
    long long power = 1;
    while (power * 2 <= value) power *= 2;
    return (value - power < power * 2 - value) ? power : power * 2;
}

}  // namespace

// Signature task, 1c experiment: how small can the hash table get, and how
// much does the hash function matter?
//
// The memory function stores the same states whatever k and hash are used, so
// each run below does identical DP work. What changes is the chain length, and
// with it the key comparisons (1c's basic operation) and the bucket memory.
int runSignatureTask(const KnapsackInput& input) {
    const int n = input.n();
    const int W = input.W();

    const Result reference = hashedMemoryFunctionDynamicProgramming(input);
    const std::size_t states = reference.spaceTaken;
    if (states == 0) {
        std::cout << "Signature task: nothing to sweep (no items or no capacity).\n";
        return 0;
    }

    const std::size_t tableCells = (static_cast<std::size_t>(n) + 1) * (static_cast<std::size_t>(W) + 1);
    const std::size_t tableBytes = tableCells * sizeof(int);
    const std::size_t entryBytes = states * HashTable::entryBytes();

    std::cout << "Signature task: 1c bucket-count sweep for " << input.prefix << '\n'
              << "Items n = " << n << ", capacity W = " << W << '\n'
              << "Optimal value = " << reference.value << '\n'
              << "Full table (1a, 1b) = " << tableCells << " cells = " << tableBytes << " bytes\n"
              << "States stored by 1c = " << states << " = " << entryBytes << " bytes of entries\n"
              << "Bytes per entry = " << HashTable::entryBytes()
              << ", bytes per bucket = " << HashTable::bucketBytes() << "\n\n";

    std::cout << std::left << std::setw(7) << "k-kind" << std::setw(12) << "hash" << std::right
              << std::setw(11) << "k" << std::setw(8) << "load" << std::setw(14) << "comparisons"
              << std::setw(13) << "bytes" << std::setw(10) << "%table" << '\n';

    bool allAgree = true;
    for (const double load : LOADS) {
        const long long target = static_cast<long long>(static_cast<double>(states) / load + 0.5);
        const struct { const char* kind; long long k; } choices[] = {
            {"prime", primeAtLeast(target)},
            {"pow2", nearestPowerOfTwo(target < 1 ? 1 : target)},
        };
        for (const auto& choice : choices) {
            const int k = static_cast<int>(choice.k);
            for (const NamedHash& named : HASHES) {
                const Result run = hashedMemoryFunctionDynamicProgramming(input, named.hash, k);
                if (run.value != reference.value || run.subset != reference.subset) allAgree = false;

                const std::size_t bytes =
                    static_cast<std::size_t>(k) * HashTable::bucketBytes() + entryBytes;
                std::cout << std::left << std::setw(7) << choice.kind << std::setw(12) << named.name
                          << std::right << std::setw(11) << k
                          << std::setw(8) << std::fixed << std::setprecision(2)
                          << static_cast<double>(states) / k
                          << std::setw(14) << run.basicOps << std::setw(13) << bytes
                          << std::setw(10) << std::setprecision(1)
                          << 100.0 * static_cast<double>(bytes) / static_cast<double>(tableBytes)
                          << '\n';
            }
        }
    }

    if (!allAgree) {
        std::cerr << "Signature task: a run returned a different answer than the reference.\n";
        return 1;
    }
    std::cout << "\nEvery run returned the same optimal value and subset.\n";
    return 0;
}
