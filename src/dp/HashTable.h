#ifndef HASH_TABLE_H
#define HASH_TABLE_H

#include <cstddef>
#include <utility>
#include <vector>

template <typename Key, typename Value>
class HashTable {
public:
    explicit HashTable(std::size_t bucketCount = 101) : buckets_(bucketCount) {}

    // TODO: Implement open hashing with separate chaining.
    bool contains(const Key&) const { return false; }
    void insert(const Key&, const Value&) {}

private:
    std::vector<std::vector<std::pair<Key, Value>>> buckets_;
};

#endif
