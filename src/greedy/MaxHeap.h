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

    bool empty() const { return n_ == 0; }
    std::size_t size() const { return n_; }
    HeapItem deleteMax();

    std::size_t basicOps() const { return basicOps_; }

private:
    void heapBottomUp();
    void siftDown(std::size_t k);
    bool lessThan(const HeapItem& a, const HeapItem& b);

    std::vector<HeapItem> Heap_;
    std::size_t n_;
    std::size_t basicOps_ = 0;
};

#endif
