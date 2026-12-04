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
}

bool KnapsackInput::load(const std::string& inputPrefix) {
    prefix = inputPrefix;
    weights.clear();
    values.clear();

    std::ifstream capacityFile("data/" + inputPrefix + "_c.txt");
    const bool capacityLoaded = static_cast<bool>(capacityFile) &&
                                static_cast<bool>(capacityFile >> capacity);
    const bool weightsLoaded = readValues("data/" + inputPrefix + "_w.txt", weights);
    const bool valuesLoaded = readValues("data/" + inputPrefix + "_v.txt", values);
    return capacityLoaded && weightsLoaded && valuesLoaded;
}

std::size_t KnapsackInput::itemCount() const {
    return weights.size() < values.size() ? weights.size() : values.size();
}
