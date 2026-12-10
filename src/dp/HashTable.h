#ifndef HASH_TABLE_H
#define HASH_TABLE_H

#include "dp/HashFunctions.h"

#include <cstddef>

// Open hashing: k buckets, each the head of a singly linked list of nodes
// keyed by the DP cell (i, j).
class HashTable {
public:
    HashTable(HashFunction hash, const HashContext& context);
    ~HashTable();

    HashTable(const HashTable&) = delete;
    HashTable& operator=(const HashTable&) = delete;

    // One chain walk: if (i, j) is present, copy its value into `value` and
    // return true; otherwise return false. Use this in the memory function
    // instead of a contains-then-get pair, which would walk the chain twice.
    bool find(int i, int j, int& value);

    // Prepend a new node for (i, j). The memory function only inserts after a
    // miss, so no duplicate check is needed.
    void insert(int i, int j, int value);

    // Key comparisons made while walking chains (for basic-op counting).
    std::size_t comparisons() const { return comparisonCount; }
    // Nodes currently stored (for "Space Taken").
    std::size_t entryCount() const { return entryCountValue; }
    std::size_t bucketCount() const { return bucketCountValue; }

    // Bytes one stored entry and one bucket occupy, for memory comparisons.
    // Allocator bookkeeping per entry is not included.
    static std::size_t entryBytes() { return sizeof(Node); }
    static std::size_t bucketBytes() { return sizeof(Node*); }

private:
    struct Node {
        int i;
        int j;
        int value;
        Node* next;
    };

    HashFunction hashFunction;
    HashContext context;
    std::size_t bucketCountValue;
    Node** buckets;
    std::size_t comparisonCount = 0;
    std::size_t entryCountValue = 0;
};

#endif
