#ifndef MAX_HEAP_H
#define MAX_HEAP_H

#include <cstddef>
#include <vector>

struct HeapItem {
    int item;
    int value;
    int weight;
};

class MaxHeap {
public:
    explicit MaxHeap(const std::vector<HeapItem>& items);

    bool empty() const { return itemCount == 0; }
    std::size_t size() const { return itemCount; }
    HeapItem deleteMax();

    std::size_t basicOps() const { return operationCount; }

private:
    void heapBottomUp();
    void siftDown(std::size_t k);
    bool lessThan(const HeapItem& a, const HeapItem& b);

    std::vector<HeapItem> heap;
    std::size_t itemCount;
    std::size_t operationCount = 0;
};

#endif
