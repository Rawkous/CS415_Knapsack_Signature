#ifndef RESULT_H
#define RESULT_H

#include <cstddef>
#include <vector>

struct Result {
    int value = 0;
    std::vector<int> subset;
    std::size_t basicOps = 0;
    std::size_t spaceTaken = 0;
};

#endif
