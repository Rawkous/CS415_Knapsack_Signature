#include "greedy/Sort.h"



bool MergeSort::lessThan(const HeapItem& a, const HeapItem& b) {
    ++operationCount;
    const long long valueA = static_cast<long long>(a.value) * b.weight;
    const long long valueB = static_cast<long long>(b.value) * a.weight;

    return valueA < valueB;
}



void MergeSort::sort(std::vector<HeapItem>& items) {
    mergeSort(items);
}

void MergeSort::mergeSort(std::vector<HeapItem>& items) {
    const std::size_t itemCount = items.size();

    if (itemCount > 1) {
        
        std::vector<HeapItem> left(items.begin(),
        items.begin() + itemCount / 2);

        std::vector<HeapItem> right(items.begin() 
        + itemCount / 2, items.end());

        mergeSort(left);
        mergeSort(right);
        merge(left, right, items);
    }
}

void MergeSort::merge(const std::vector<HeapItem>& left,
const std::vector<HeapItem>& right, std::vector<HeapItem>& items) {
    
    std::size_t leftIndex = 0;
    std::size_t rightIndex = 0;
    std::size_t itemIndex = 0;

    while (leftIndex < left.size() && rightIndex < right.size()) {
        if (!lessThan(left[leftIndex], right[rightIndex])) {
            items[itemIndex] = left[leftIndex];
            ++leftIndex;
        } else {
            items[itemIndex] = right[rightIndex];
            ++rightIndex;
        }
        ++itemIndex;
    }
    while (leftIndex < left.size()) {
        items[itemIndex] = left[leftIndex];
        ++itemIndex;
        ++leftIndex;
    }
    while (rightIndex < right.size()) {
        items[itemIndex] = right[rightIndex];
        ++itemIndex;
        ++rightIndex;
    }
}

