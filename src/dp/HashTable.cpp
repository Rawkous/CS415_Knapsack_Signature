#include "dp/HashTable.h"

HashTable::HashTable(HashFunction hash, const HashContext& context)
    : hash_(hash), context_(context) {
    if (context_.k <= 0) context_.k = 1;
    bucketCount_ = context_.k;
    buckets_ = new Node*[bucketCount_]{};
}

HashTable::~HashTable() {
    for (std::size_t bucket = 0; bucket < bucketCount_; ++bucket) {
        Node* node = buckets_[bucket];
        while (node) {
            Node* next = node->next;
            delete node;
            node = next;
        }
    }
    delete[] buckets_;
}

bool HashTable::find(int i, int j, int& value) {
    const std::size_t bucket = hash_(i, j, context_);
    for (const Node* node = buckets_[bucket]; node; node = node->next) {
        ++comparisons_;
        if (node->i == i && node->j == j) {
            value = node->value;
            return true;
        }
    }
    return false;
}

void HashTable::insert(int i, int j, int value) {
    const std::size_t bucket = hash_(i, j, context_);
    buckets_[bucket] = new Node{i, j, value, buckets_[bucket]};
    ++entryCount_;
}
