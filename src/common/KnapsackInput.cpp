#include "common/KnapsackInput.h"

#include <fstream>

namespace {
bool readValues(const std::string& path, std::vector<int>& values) {
    std::ifstream input(path);
    if (!input) return false;
    int value = 0;
    while (input >> value) values.push_back(value);
    return true;
}

bool loadFrom(KnapsackInput& input, const std::string& directory) {
    input.weights.clear();
    input.values.clear();
    const std::string base = directory + input.prefix;

    std::ifstream capacityFile(base + "_c.txt");
    const bool capacityLoaded = static_cast<bool>(capacityFile) &&
                                static_cast<bool>(capacityFile >> input.capacity);
    const bool weightsLoaded = readValues(base + "_w.txt", input.weights);
    const bool valuesLoaded = readValues(base + "_v.txt", input.values);
    return capacityLoaded && weightsLoaded && valuesLoaded;
}
}

// Looks in data/ first, then falls back to the current directory so the
// files can sit next to the binary.
bool KnapsackInput::load(const std::string& inputPrefix) {
    prefix = inputPrefix;
    for (const char* directory : {"data/", ""}) {
        if (loadFrom(*this, directory)) {
            sourceDirectory = *directory ? directory : "./";
            return true;
        }
    }
    return false;
}

std::size_t KnapsackInput::itemCount() const {
    return weights.size() < values.size() ? weights.size() : values.size();
}
