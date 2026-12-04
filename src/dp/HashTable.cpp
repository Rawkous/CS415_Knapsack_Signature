#include "dp/HashTable.h"

HashTable::HashTable(HashFunction hash, const HashContext& context)
    : hash_(hash),
      context_(context),
      bucketCount_(context.k > 0 ? static_cast<std::size_t>(context.k) : 1),
      buckets_(new Node*[bucketCount_]()) {}

HashTable::~HashTable() {
    // TODO: walk every chain and delete its nodes.
    delete[] buckets_;
}

bool HashTable::find(int, int, int&) {
    // TODO: hash (i, j) to a bucket, walk its chain counting each key
    // comparison in comparisons_, and copy out the value on a match.
    return false;
}

void HashTable::insert(int, int, int) {
    // TODO: hash (i, j) to a bucket, prepend a new Node, increment entryCount_.
}
