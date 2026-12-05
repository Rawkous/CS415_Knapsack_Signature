#ifndef SORT_H
#define SORT_H

#include <cstddef>
#include <vector>

#include "greedy/MaxHeap.h"

class MergeSort {
public:
    void sort(std::vector<HeapItem>& items);

    std::size_t basicOps() const { return basicOps_; }

private:
    void mergeSort(std::vector<HeapItem>& A);
    void merge(const std::vector<HeapItem>& B, const std::vector<HeapItem>& C, std::vector<HeapItem>& A);
    bool lessThan(const HeapItem& a, const HeapItem& b);

    std::size_t basicOps_ = 0;
};

#endif
