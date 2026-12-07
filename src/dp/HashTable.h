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
    std::size_t comparisons() const { return comparisons_; }
    // Nodes currently stored (for "Space Taken").
    std::size_t entryCount() const { return entryCount_; }
    std::size_t bucketCount() const { return bucketCount_; }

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

    HashFunction hash_;
    HashContext context_;
    std::size_t bucketCount_;
    Node** buckets_;
    std::size_t comparisons_ = 0;
    std::size_t entryCount_ = 0;
};

#endif
