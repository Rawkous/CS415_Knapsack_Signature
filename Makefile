CXX      := g++
CXXFLAGS := -std=c++17 -Wall -Wextra -pedantic -I./src

TARGET := p3

SOURCES := \
	src/main.cpp \
	src/common/KnapsackInput.cpp \
	src/dp/DynamicPrograms.cpp \
	src/dp/HashTable.cpp \
	src/dp/HashFunctions.cpp \
	src/greedy/GreedyAlgos.cpp \
	src/greedy/Sort.cpp \
	src/greedy/MaxHeap.cpp \
	src/signature/SignatureTask.cpp \
	src/signature/PlannerMethods.cpp

OBJECTS := $(SOURCES:.cpp=.o)

.PHONY: all run clean

all: $(TARGET)

$(TARGET): $(OBJECTS)
	$(CXX) $(CXXFLAGS) $(OBJECTS) -o $@

%.o: %.cpp
	$(CXX) $(CXXFLAGS) -c $< -o $@

run: $(TARGET)
	./$(TARGET) 1

clean:
	$(RM) $(TARGET) $(OBJECTS)
