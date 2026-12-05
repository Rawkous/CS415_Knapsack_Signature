#include "greedy/Sort.h"

/*Mergesort(A[0..n-1])
// Sorts array A[0..n-1] by recursive mergesort
// Input: An array A[0..n-1] of orderable elements
// Output: Array A[0..n-1] sorted in nonincreasing order of v/w
if n > 1
copy A[0..floor(n/2)-1] to B[0..floor(n/2)-1]
copy A[floor(n/2)..n-1] to C[0..ceil(n/2)-1]
Mergesort(B[0..floor(n/2)-1])
Mergesort(C[0..ceil(n/2)-1])
Merge(B, C, A)
*/

/*Merge(B[0..p-1], C[0..q-1], A[0..p+q-1])
// Merges two sorted arrays into one sorted array
// Input: Arrays B[0..p-1] and C[0..q-1] both sorted in nonincreasing order of v/w
// Output: Sorted array A[0..p+q-1] of the elements of B and C
i <- 0; j <- 0; k <- 0
while i < p and j < q do
if not lessThan(B[i], C[j])   // B[i] ratio >= C[j] ratio
A[k] <- B[i]; i <- i + 1
else A[k] <- C[j]; j <- j + 1
k <- k + 1
if i = p
copy C[j..q-1] to A[k..p+q-1]
else copy B[i..p-1] to A[k..p+q-1]
*/

bool MergeSort::lessThan(const HeapItem& a, const HeapItem& b) {
    basicOps_++;
    // static_cast to long long to avoid integer overflow when multiplying value and weight
    long long valueA = static_cast<long long>(a.value) * b.weight;
    long long valueB = static_cast<long long>(b.value) * a.weight;
    
    // true if the ratio of a is smaller.
    return valueA < valueB;
}



void MergeSort::sort(std::vector<HeapItem>& items) {
    mergeSort(items);
}

void MergeSort::mergeSort(std::vector<HeapItem>& A) {
    // set the size of the array
    size_t n = A.size();

    // base case: if array has 1 or fewer elements, it is already sorted
    if (n > 1) {
        // divide and conquer: split the array into two halves
        std::vector<HeapItem> B(A.begin(), A.begin() + n / 2);
        std::vector<HeapItem> C(A.begin() + n / 2, A.end());

        // recursively sort the two halves
        mergeSort(B);
        mergeSort(C);
        merge(B, C, A);
    }
}

void MergeSort::merge(const std::vector<HeapItem>& B, const std::vector<HeapItem>& C, std::vector<HeapItem>& A) {
    size_t i = 0, j = 0, k =  0;

    while (i < B.size() && j < C.size()) {
        if (!lessThan(B[i], C[j])) { // B[i] ratio >= C[j] ratio
            A[k] = B[i];
            ++i;
        } else {
            A[k] = C[j];
            ++j;
        }
        ++k;
    }
    // Copy any remaining elements from either B or C
    while (i < B.size()) {
        A[k++] = B[i++];
    }
    while (j < C.size()) {
        A[k++] = C[j++];
    }
}

