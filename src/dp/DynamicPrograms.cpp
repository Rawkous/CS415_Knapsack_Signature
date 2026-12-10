#include <algorithm>
#include <cstddef>
#include <vector>

#include "dp/DynamicPrograms.h"
#include "dp/HashTable.h"

using namespace std;

// Universal table for MFKnapsack. F[i][j] is the maximum value of a
// feasible subset of the first i items with capacity j.
using Table = vector<vector<int>>;

// If F(i, j) differs from F(i - 1, j), then item i is in the optimal subset.
static void MFBacktrack(const KnapsackInput& input, int i, int j,
                        const Table& table, vector<int>& subset,
                        size_t& basicOps) {
    if (i == 0 || j == 0) {
        return;
    }

    ++basicOps;
    if (table[i][j] != table[i - 1][j]) {
        MFBacktrack(input, i - 1, j - input.w(i), table, subset, basicOps);
        subset.push_back(i);
    } else {
        MFBacktrack(input, i - 1, j, table, subset, basicOps);
    }
}

Result traditionalDynamicProgramming(const KnapsackInput& input) {
    const int n = input.n();
    const int W = input.W();
    Table table(n + 1, vector<int>(W + 1, 0));

    Result result;
    for (int i = 1; i <= n; ++i) {
        for (int j = 1; j <= W; ++j) {
            ++result.basicOps;
            if (j < input.w(i)) {
                table[i][j] = table[i - 1][j];
            } else {
                table[i][j] = max(
                    table[i - 1][j],
                    input.v(i) + table[i - 1][j - input.w(i)]);
            }
        }
    }

    result.value = table[n][W];
    MFBacktrack(input, n, W, table, result.subset, result.basicOps);
    return result;
}

/*
Knapsack helper function
F represents the table of values for the knapsack problem, where F[i][j] is the maximum value.
*/
static int MFKnapsackHelper(const KnapsackInput& input, int i, int j,
                            Table& table, size_t& basicOps) {
    if (table[i][j] < 0) {
        ++basicOps;
        int value;
        if (j < input.w(i)) {
            value = MFKnapsackHelper(input, i - 1, j, table, basicOps);
        } else {
            value = max(
                MFKnapsackHelper(input, i - 1, j, table, basicOps),
                input.v(i) + MFKnapsackHelper(
                    input, i - 1, j - input.w(i), table, basicOps));
        }
        table[i][j] = value;
    }
    return table[i][j];
}

/*
The MFKnapsack(i, j), called initially as MFKnapsack(n, W).
Input: A nonnegative integer i indicating the number of the first items being considered and a  nonnegative integer j indicating the knapsack capacity
Output: The value of an optimal feasible subset of the first i items
Note: We will be using global variable input arrays Weights[1..n], Values[1..n],
and table F[0..n, 0..W] whose entries are initialized with -1s except for row 0 and column 0 initialized with 0s.
if F[i, j] < 0
    if j < Weights[i]
        value <- MFKnapsack(i - 1, j)
    else
        value <- max(MFKnapsack(i - 1, j),
            Values[i] + MFKnapsack(i - 1, j - Weights[i]))
       F[i, j] <- value
return F[i, j]

*/
Result MFKnapsack(const KnapsackInput& input) {
    const int n = input.n();
    const int W = input.W();
    Table table(n + 1, vector<int>(W + 1, -1));
    for (int j = 0; j <= W; ++j) {
        table[0][j] = 0;
    }
    for (int i = 0; i <= n; ++i) {
        table[i][0] = 0;
    }

    Result result;
    result.value = MFKnapsackHelper(input, n, W, table, result.basicOps);
    MFBacktrack(input, n, W, table, result.subset, result.basicOps);
    return result;
}

static int hashedMFKnapsack(const KnapsackInput& input, int i, int j,
                            HashTable& memo) {
    if (i == 0 || j == 0) {
        return 0;
    }

    int value;
    if (memo.find(i, j, value)) {
        return value;
    }

    const int weight = input.w(i);
    value = hashedMFKnapsack(input, i - 1, j, memo);
    if (j >= weight) {
        const int take = input.v(i) + hashedMFKnapsack(
            input, i - 1, j - weight, memo);
        value = std::max(value, take);
    }
    memo.insert(i, j, value);
    return value;
}

Result hashedMemoryFunctionDynamicProgramming(
    const KnapsackInput& input, HashFunction hash, int k) {
    const int n = input.n();
    const int W = input.W();
    if (n == 0 || W == 0) {
        return {};
    }

    const HashContext context{n, W, k};
    HashTable memo(hash, context);
    Result result;
    result.value = hashedMFKnapsack(input, n, W, memo);

    int j = W;
    for (int i = n; i > 0 && j > 0; --i) {
        const int current = hashedMFKnapsack(input, i, j, memo);
        const int skip = hashedMFKnapsack(input, i - 1, j, memo);
        if (current > skip) {
            result.subset.push_back(i);
            j -= input.w(i);
        }
    }
    std::reverse(result.subset.begin(), result.subset.end());
    // Includes chain lookups during both the solve and subset recovery.
    result.basicOps = memo.comparisons();
    result.spaceTaken = memo.entryCount();
    return result;
}

Result hashedMemoryFunctionDynamicProgramming(const KnapsackInput& input) {
    // The tested limit for p08 is about 2.6% of its n * W states.
    const long long maxBuckets = 4000037;
    const long long states = 1LL * input.n() * input.W();
    const int k = static_cast<int>(std::min(states, maxBuckets));
    return hashedMemoryFunctionDynamicProgramming(input, vanillaHash, k);
}
