#include "greedy/MaxHeap.h"

#include <stdexcept>


bool MaxHeap::lessThan(const HeapItem& a, const HeapItem& b) {
    ++operationCount;
    const long long valueA = static_cast<long long>(a.value) * b.weight;
    const long long valueB = static_cast<long long>(b.value) * a.weight;

    
    return valueA < valueB;
}

void MaxHeap::siftDown(std::size_t index) {
    HeapItem item = heap[index];
    bool isHeap = false;

    while (!isHeap && 2 * index <= itemCount) {
        std::size_t child = 2 * index;
        if (child < itemCount) { // there are two children
            if (lessThan(heap[child], heap[child + 1])) {
                ++child;
            }
        }
        if (!lessThan(item, heap[child])) {
            isHeap = true;
        } else {
            heap[index] = heap[child];
            index = child;
        }
    }
    heap[index] = item;
}

void MaxHeap::heapBottomUp() {  
    for (std::size_t i = itemCount / 2; i > 0; --i) {
        siftDown(i);
    }
}

MaxHeap::MaxHeap(const std::vector<HeapItem>& items) {
    heap.resize(items.size() + 1);
    itemCount = items.size();
    for (std::size_t i = 1; i <= itemCount; ++i) {
        heap[i] = items[i - 1];
    }
    heapBottomUp();
}

HeapItem MaxHeap::deleteMax() {
    if (empty()) {
        throw std::runtime_error("Heap is empty");
    }
    const HeapItem maxItem = heap[1];
    heap[1] = heap[itemCount];
    --itemCount;
    siftDown(1);
    return maxItem;
}
