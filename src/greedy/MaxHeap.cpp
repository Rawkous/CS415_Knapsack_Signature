#include "greedy/MaxHeap.h"

#include <stdexcept>

/*HeapBottomUP(H[1..n])
// Constructs a heap from elements of a given array the bottom-up algorithm
// Input: An array H[1..n] of orderable items
// Output: A heap H[1..n]
for i <- [n/2] down to 1 do
k <- i; v <- H[k]
heap <- false
while not heap and 2 * k <= n do
j <- 2 * k
if j < n // there are two children
if H[j] < H[j + 1] j <- j + 1
if v >= H[j]
heap <- true
else H[k] <- H[j]; k <- j
H[k] <- v  
*/
bool MaxHeap::lessThan(const HeapItem& a, const HeapItem& b) {
    
    basicOps_++;
    // static_cast to long long to avoid integer overflow when multiplying value and weight
    long long valueA = static_cast<long long>(a.value) * b.weight;
    long long valueB = static_cast<long long>(b.value) * a.weight;
    
    // true if the ratio of a is smaller.
    return valueA < valueB;
}

void MaxHeap::siftDown(std::size_t k) {
    HeapItem v = Heap_[k];
    bool heap = false;

    while (!heap && 2 * k <= n_) {
        std::size_t j = 2 * k;
        if (j < n_) { // there are two children
            ++basicOps_;
            if (lessThan(Heap_[j], Heap_[j + 1])) {
                ++basicOps_;
                j = j + 1;
            }
        }
        ++basicOps_;
        if (!lessThan(v, Heap_[j])) {
            heap = true;
        } else {
            Heap_[k] = Heap_[j];
            k = j;
        }
    }
}


void MaxHeap::heapBottomUp() {  
    // iterate from the last non-leaf node down to the root node
    for (size_t i = n_ / 2; i >= 1; --i) {
        siftDown(i);
    }
}

MaxHeap::MaxHeap(const std::vector<HeapItem>& items) {
    // Heap is arr of size of items + 1
    Heap_.resize(items.size() + 1);
    n_ = items.size();
    // Copy items to Heap_ starting from index 1
    for (size_t i = 1; i <= n_; ++i) {
        Heap_[i] = items[i - 1];
    }
    heapBottomUp();
}

HeapItem MaxHeap::deleteMax() {
    if (empty()) {
        throw std::runtime_error("Heap is empty");
    }
    HeapItem maxItem = Heap_[1];
    Heap_[1] = Heap_[n_];
    --n_;
    siftDown(1);
    return maxItem;
}
