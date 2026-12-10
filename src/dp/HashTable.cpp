#include "dp/HashTable.h"

HashTable::HashTable(HashFunction hash, const HashContext& context)
    : hashFunction(hash), context(context) {
    if (this->context.k <= 0) {
        this->context.k = 1;
    }
    bucketCountValue = this->context.k;
    buckets = new Node*[bucketCountValue]{};
}

HashTable::~HashTable() {
    for (std::size_t bucket = 0; bucket < bucketCountValue; ++bucket) {
        Node* node = buckets[bucket];
        while (node) {
            Node* next = node->next;
            delete node;
            node = next;
        }
    }
    delete[] buckets;
}

bool HashTable::find(int i, int j, int& value) {
    const std::size_t bucket = hashFunction(i, j, context);
    for (const Node* node = buckets[bucket]; node; node = node->next) {
        ++comparisonCount;
        if (node->i == i && node->j == j) {
            value = node->value;
            return true;
        }
    }
    return false;
}

void HashTable::insert(int i, int j, int value) {
    const std::size_t bucket = hashFunction(i, j, context);
    buckets[bucket] = new Node{i, j, value, buckets[bucket]};
    ++entryCountValue;
}
