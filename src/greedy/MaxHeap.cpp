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
    ++operationCount;
    // static_cast to long long to avoid integer overflow when multiplying value and weight
    const long long valueA = static_cast<long long>(a.value) * b.weight;
    const long long valueB = static_cast<long long>(b.value) * a.weight;

    // true if the ratio of a is smaller.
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
    // iterate from the last non-leaf node down to the root node
    for (std::size_t i = itemCount / 2; i > 0; --i) {
        siftDown(i);
    }
}

MaxHeap::MaxHeap(const std::vector<HeapItem>& items) {
    // Heap is arr of size of items + 1
    heap.resize(items.size() + 1);
    itemCount = items.size();
    // Copy items to Heap_ starting from index 1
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
