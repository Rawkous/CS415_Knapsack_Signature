#ifndef SORT_H
#define SORT_H

#include <cstddef>
#include <vector>

#include "greedy/MaxHeap.h"

class MergeSort {
public:
    void sort(std::vector<HeapItem>& items);

    std::size_t basicOps() const { return operationCount; }

private:
    void mergeSort(std::vector<HeapItem>& items);
    void merge(const std::vector<HeapItem>& left,
               const std::vector<HeapItem>& right,
               std::vector<HeapItem>& items);
    bool lessThan(const HeapItem& a, const HeapItem& b);

    std::size_t operationCount = 0;
};

#endif
