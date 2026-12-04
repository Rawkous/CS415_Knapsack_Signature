#ifndef KNAPSACK_INPUT_H
#define KNAPSACK_INPUT_H

#include <string>
#include <vector>

struct KnapsackInput {
    int capacity = 0;
    std::vector<int> weights;
    std::vector<int> values;
    std::string prefix;

    bool load(const std::string& inputPrefix);
    std::size_t itemCount() const;
};

#endif
