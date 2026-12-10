#ifndef KNAPSACK_INPUT_H
#define KNAPSACK_INPUT_H

#include <cstddef>
#include <string>
#include <vector>

struct KnapsackInput {
    int capacity = 0;
    std::vector<int> weights;     // 0-indexed storage: weights[0] is item 1
    std::vector<int> values;      // 0-indexed storage: values[0] is item 1
    std::string prefix;
    std::string sourceDirectory;  // where the files were found: "data/" or "./"

    bool load(const std::string& inputPrefix);
    std::size_t itemCount() const;

    // Pseudocode-style accessors. Items are numbered 1..n, as in the textbook.
    int n() const { return static_cast<int>(itemCount()); }  // number of items
    int W() const { return capacity; }                       // knapsack capacity
    int w(int i) const { return weights[i - 1]; }             // weight of item i, 1 <= i <= n
    int v(int i) const { return values[i - 1]; }              // value of item i, 1 <= i <= n
};

#endif
