#include <algorithm>
#include <cstddef>
#include <vector>

#include "dp/DynamicPrograms.h"

Result traditionalDynamicProgramming(const KnapsackInput& input) {
    // From input: n = input.n(), W = input.W(), w(i) = input.w(i), v(i) = input.v(i)
    // (items are 1..n).
    const int n = static_cast<int>(input.itemCount());
    const int W = input.capacity;
    const std::size_t cols = static_cast<std::size_t>(W) + 1;
    std::vector<int> table(static_cast<std::size_t>(n + 1) * cols, 0);

    Result result;
    for (int i = 1; i <= n; ++i) {
        const std::size_t row = static_cast<std::size_t>(i) * cols;
        const std::size_t previousRow = row - cols;
        const int weight = input.weights[static_cast<std::size_t>(i - 1)];
        const int value = input.values[static_cast<std::size_t>(i - 1)];

        for (int j = 1; j <= W; ++j) {
            ++result.basicOps;
            if (j < weight) {
                table[row + static_cast<std::size_t>(j)] =
                    table[previousRow + static_cast<std::size_t>(j)];
            } else {
                table[row + static_cast<std::size_t>(j)] = std::max(
                    table[previousRow + static_cast<std::size_t>(j)],
                    value + table[previousRow + static_cast<std::size_t>(j - weight)]);
            }
        }
    }

    result.value = table[static_cast<std::size_t>(n) * cols + static_cast<std::size_t>(W)];
    int j = W;
    for (int i = n; i >= 1; --i) {
        ++result.basicOps;
        const std::size_t row = static_cast<std::size_t>(i) * cols;
        const std::size_t previousRow = row - cols;
        if (table[row + static_cast<std::size_t>(j)] >
            table[previousRow + static_cast<std::size_t>(j)]) {
            result.subset.push_back(i);
            j -= input.weights[static_cast<std::size_t>(i - 1)];
        }
    }
    std::reverse(result.subset.begin(), result.subset.end());
    return result;
}
/*
// F is the (n+1) x (W+1) table stored as one flat vector:
// cell (i, j) lives at F[i * (W + 1) + j].*/
static int MFKnapsackHelper(const KnapsackInput& input, int i, int j, std::vector<std::vector<int>>& F, std::size_t& basicOps) {
    
    const std::size_t cols = static_cast<std::size_t>(input.W()) + 1;
        const std::size_t cell = i * cols + j;
    
        if (F[cell] < 0) {                      // not computed yet
            ++basicOps;                              // one basic op per computed cell
            int value;
            if (j < input.w(i)) {
                value = MF(i - 1, j, input, F, basicOps);
            } else {
                value = std::max(MF(i - 1, j, input, F, ops),
                                 input.v(i) + MF(i - 1, j - input.w(i), input, F, basicOps));
            }
            F[cell] = value;
        }
        return F[cell];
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
    // From input: n = input.n(), W = input.W(), w(i) = input.w(i), v(i) = input.v(i)
    // (items are 1..n).
   
    const int n = input.n();
    const int W = input.W();
    const std::size_t cols = static_cast<std::size_t>(W) + 1;

    // Table F[0..n][0..W]: -1 everywhere, then row 0 and column 0 set to 0.
    std::vector<int> F((n + 1) * cols, -1);
    for (int j = 0; j <= W; ++j) F[j] = 0;          // row 0
    for (int i = 0; i <= n; ++i) F[i * cols] = 0;   // column 0

    Result result;
    result.value = MF(n, W, input, F, result.basicOps);

    // Backtrack: if F(i, j) differs from F(i-1, j), item i is in the subset.
    int j = W;
    for (int i = n; i >= 1; --i) {
        ++result.basicOps;                  // one basic op per backtrack step
        if (F[i * cols + j] != F[(i - 1) * cols + j]) {
            result.subset.push_back(i);
            j -= input.w(i);
        }
    }
    std::reverse(result.subset.begin(), result.subset.end());  // print as {1, 2, ...}
    return result;
}

Result hashedMemoryFunctionDynamicProgramming(const KnapsackInput& input) {
    // From input: n = input.n(), W = input.W(), w(i) = input.w(i), v(i) = input.v(i)
    // (items are 1..n).
    // TODO: Implement 1c. Use HashTable::find (one chain walk) for
    // "get F(i, j) if present", and insert only on a miss.
    return {};
}
