#include "common/KnapsackInput.h"
#include "common/Result.h"
#include "dp/DynamicPrograms.h"
#include "greedy/GreedyAlgos.h"
#include "signature/PlannerMethods.h"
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
    const Result memoryFunction = MFKnapsack(input);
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

int runProjectCase(const std::string& argument) {
    const std::string prefix = normalizePrefix(argument);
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

// Signature experiment on one case: 1c across bucket counts and hash functions.
int runSweepCase(const std::string& argument) {
    const std::string prefix = normalizePrefix(argument);
    KnapsackInput input;
    if (!input.load(prefix)) {
        std::cerr << "Unable to load " << prefix
                  << "_{c,w,v}.txt from data/ or the current directory.\n";
        return 1;
    }
    return runSignatureTask(input);
}

// Signature dispatch planner: one method at a time (opt-in; the graded run is unchanged).
int runOneMethod(const std::string& argument, const std::string& method, bool plannerRule) {
    const std::string prefix = normalizePrefix(argument);
    KnapsackInput input;
    if (!input.load(prefix)) {
        std::cerr << "Unable to load " << prefix
                  << "_{c,w,v}.txt from data/ or the current directory.\n";
        return 1;
    }
    return runSingleMethod(input, method, plannerRule);
}

int runSignaturePlanner() {
    std::cout << "Entering wine logistics signature functionality.\n" << std::flush;
    // The terminal planner remains standard-library Python so it can evolve
    // independently of the graded C++ algorithms.
    const int status = std::system("python3 signature/wine_signature.py");
    if (status != 0) {
        std::cerr << "Unable to launch the signature planner. Run manually with: "
                  << "python3 signature/wine_signature.py\n";
    }
    return status;
}
}

int main(int argc, char* argv[]) {
    if (argc == 1) return runSignaturePlanner();
    if (argc == 2) return runProjectCase(argv[1]);
    if (argc == 3 && std::string(argv[2]) == "--sweep") return runSweepCase(argv[1]);
    if (argc == 4 && std::string(argv[2]) == "--method") return runOneMethod(argv[1], argv[3], false);
    if (argc == 4 && std::string(argv[2]) == "--planner-method") return runOneMethod(argv[1], argv[3], true);
    std::cerr << "Usage: " << argv[0] << " [problem number or prefix] [--sweep | --method M | --planner-method M]\n";
    return 1;
}
