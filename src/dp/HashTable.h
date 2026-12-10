#ifndef HASH_TABLE_H
#define HASH_TABLE_H

#include "dp/HashFunctions.h"

#include <cstddef>


class HashTable {
public:
    HashTable(HashFunction hash, const HashContext& context);
    ~HashTable();

    HashTable(const HashTable&) = delete;
    HashTable& operator=(const HashTable&) = delete;


    bool find(int i, int j, int& value);
    void insert(int i, int j, int value);


    std::size_t comparisons() const { return comparisonCount; }
    std::size_t entryCount() const { return entryCountValue; }
    std::size_t bucketCount() const { return bucketCountValue; }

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
