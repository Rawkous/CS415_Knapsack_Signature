#include <algorithm>
#include <cstddef>
#include <vector>

#include "dp/DynamicPrograms.h"

using namespace std;

// Universal table for MFKnapsack. F[i][j] is the maximum value of a
// feasible subset of the first i items with capacity j.
using Table = vector<vector<int>>;

// If F(i, j) differs from F(i - 1, j), then item i is in the optimal subset.
static void MFBacktrack(const KnapsackInput& input, int i, int j, const Table& F, vector<int>& subset, size_t& basicOps) {
    if (i == 0 || j == 0) {
        return;
    }

    ++basicOps;
    if (F[i][j] != F[i - 1][j]) {
        MFBacktrack(input, i - 1, j - input.w(i), F, subset, basicOps);
        subset.push_back(i);
    } else {
        MFBacktrack(input, i - 1, j, F, subset, basicOps);
    }
}

Result traditionalDynamicProgramming(const KnapsackInput& input) {
    const int n = input.n();
    const int W = input.W();
    Table F(n + 1, vector<int>(W + 1, 0));

    Result result;
    for (int i = 1; i <= n; ++i) {
        for (int j = 1; j <= W; ++j) {
            ++result.basicOps;
            if (j < input.w(i)) {
                F[i][j] = F[i - 1][j];
            } else {
                F[i][j] = max(F[i - 1][j], input.v(i) + F[i - 1][j - input.w(i)]);
            }
        }
    }

    result.value = F[n][W];
    MFBacktrack(input, n, W, F, result.subset, result.basicOps);
    return result;
}

/*
Knapsack helper function
F represents the table of values for the knapsack problem, where F[i][j] is the maximum value.
*/
static int MFKnapsackHelper(const KnapsackInput& input, int i, int j, Table& F, size_t& basicOps) {
    if (F[i][j] < 0) {
        ++basicOps;
        int value;
        if (j < input.w(i)) {
            value = MFKnapsackHelper(input, i - 1, j, F, basicOps);
        } else {
            value = max(MFKnapsackHelper(input, i - 1, j, F, basicOps),
                        input.v(i) + MFKnapsackHelper(input, i - 1, j - input.w(i), F, basicOps));
        }
        F[i][j] = value;
    }
    return F[i][j];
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
    Table F(n + 1, vector<int>(W + 1, -1));
    for (int j = 0; j <= W; ++j) F[0][j] = 0;
    for (int i = 0; i <= n; ++i) F[i][0] = 0;

    Result result;
    result.value = MFKnapsackHelper(input, n, W, F, result.basicOps);
    MFBacktrack(input, n, W, F, result.subset, result.basicOps);
    return result;
}

Result hashedMemoryFunctionDynamicProgramming(const KnapsackInput& input) {
    // From input: n = input.n(), W = input.W(), w(i) = input.w(i), v(i) = input.v(i)
    // (items are 1..n).
    // TODO: Implement 1c. Use HashTable::find (one chain walk) for
    // "get F(i, j) if present", and insert only on a miss.
    return {};
}
