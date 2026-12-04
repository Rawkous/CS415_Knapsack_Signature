#include "common/KnapsackInput.h"
#include "common/Result.h"
#include "dp/DynamicPrograms.h"
#include "greedy/GreedyAlgos.h"
#include "signature/SignatureTask.h"

#include <cstdlib>
#include <iomanip>
#include <iostream>
#include <sstream>
#include <string>

namespace {
std::string normalizePrefix(const std::string& argument) {
    if (argument.size() >= 2 && argument[0] == 'p') return argument;
    const int number = std::atoi(argument.c_str());
    std::ostringstream prefix;
    prefix << 'p' << std::setw(2) << std::setfill('0') << number;
    return prefix.str();
}

void printSubset(const std::vector<int>& subset) {
    std::cout << "{";
    for (std::size_t i = 0; i < subset.size(); ++i) {
        if (i != 0) std::cout << ", ";
        std::cout << subset[i];
    }
    std::cout << "}";
}

void printResult(const std::string& label, const Result& result, bool printSpace = false) {
    std::cout << label << " Optimal value: " << result.value << '\n';
    std::cout << label << " Optimal subset: ";
    printSubset(result.subset);
    std::cout << '\n';
    std::cout << label << " Total Basic Ops: " << result.basicOps << '\n';
    if (printSpace) std::cout << label << " Space Taken: " << result.spaceTaken << '\n';
}

int runTasks(const KnapsackInput& input) {
    const Result traditional = traditionalDynamicProgramming(input);
    const Result memoryFunction = memoryFunctionDynamicProgramming(input);
    const Result hashedMemoryFunction = hashedMemoryFunctionDynamicProgramming(input);
    const Result sortGreedy = sortBasedGreedy(input);
    const Result heapGreedy = heapBasedGreedy(input);

    printResult("(1a) Traditional Dynamic Programming", traditional);
    std::cout << '\n';
    printResult("(1b) Memory-function Dynamic Programming", memoryFunction);
    std::cout << '\n';
    printResult("(1c) Space-efficient Dynamic Programming", hashedMemoryFunction, true);
    std::cout << '\n';
    printResult("(2a) Greedy Approach", sortGreedy);
    std::cout << '\n';
    printResult("(2b) Heap-based Greedy Approach", heapGreedy);
    return 0;
}
}

int main(int argc, char* argv[]) {
    if (argc != 2) {
        std::cerr << "Usage: " << argv[0] << " <problem number or prefix>\n";
        return 1;
    }

    const std::string prefix = normalizePrefix(argv[1]);
    KnapsackInput input;
    const bool loaded = input.load(prefix);

    std::cout << "File containing the capacity, weights, and values are: "
              << prefix << "_c.txt, " << prefix << "_w.txt, and " << prefix << "_v.txt\n\n";
    if (!loaded) {
        std::cerr << "Unable to load " << prefix
                  << "_{c,w,v}.txt from data/ or the current directory.\n";
        return 1;
    }

    std::cout << "Knapsack capacity = " << input.capacity
              << ". Total number of items = " << input.itemCount() << "\n\n";
    return runTasks(input);
}
