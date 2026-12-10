CXX      := g++
CXXFLAGS := -std=c++17 -Wall -Wextra -pedantic -I./src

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

# Native Windows make (mingw32-make) runs recipes with cmd.exe when it is started from PowerShell
# or cmd, and with sh from Git Bash. Pin cmd.exe so every Windows shell behaves the same. MSYS2,
# Cygwin, WSL, Linux and macOS make use sh.
ifneq ($(filter %mingw32 Windows32,$(MAKE_HOST)),)
  WINDOWS := 1
else ifeq ($(MAKE_HOST)$(OS),Windows_NT)
  WINDOWS := 1
endif

ifdef WINDOWS
  SHELL   := cmd.exe
  EXE     := .exe
  winpath  = $(subst /,\,$(1))
  MKDIR    = if not exist "$(call winpath,$(1))" mkdir "$(call winpath,$(1))"
  RMDIR    = if exist "$(call winpath,$(1))" rmdir /s /q "$(call winpath,$(1))"
  RMFILES  = del /q $(call winpath,$(1)) 2>nul
  RUN      = .\$(1)
  FIND_PY  = signature\find_python.cmd "$(PYTHON)"
else
  MKDIR    = mkdir -p "$(1)"
  RMDIR    = rm -rf "$(1)"
  RMFILES  = rm -f $(1)
  RUN      = ./$(1)
  FIND_PY  = sh signature/find_python.sh "$(PYTHON)"
endif

TARGET := p3$(EXE)

# Object files go under build/<platform>/, so a folder shared by Windows and WSL can hold both
# builds (p3.exe and p3) without one linking the other's objects.
BUILD   := build/$(or $(MAKE_HOST),$(if $(WINDOWS),windows,unix))
OBJECTS := $(SOURCES:%.cpp=$(BUILD)/%.o)

.PHONY: all run clean

all: $(TARGET)

$(TARGET): $(OBJECTS)
	$(CXX) $(CXXFLAGS) $(OBJECTS) -o $@

$(BUILD)/%.o: %.cpp
	@$(call MKDIR,$(@D))
	$(CXX) $(CXXFLAGS) -c $< -o $@

ifdef WINDOWS
.PHONY: p3
p3: $(TARGET)
endif

run: $(TARGET)
	$(call RUN,$(TARGET)) 1

# Also removes object files left in src/ by older versions of this Makefile.
clean:
	-$(call RMDIR,$(BUILD))
	-$(call RMFILES,$(TARGET) $(SOURCES:.cpp=.o))

# ---------------------------------------------------------------------------
# Signature web app (the wine truck planner). Separate from the graded build above.
# Run these from this folder (the one holding this Makefile):
#   make web-setup   build ./p3, check the solver, build the wine catalog if it is missing
#                    (network, once) and scan the edge cases ahead of time. Safe to run again:
#                    finished steps are skipped.
#   make web         web-setup, then serve the page (Ctrl+C to stop).
# On Windows from PowerShell or cmd, use mingw32-make. Choose the interpreter with
# PYTHON=/path/to/python3 and the port with WEB_PORT=8765.

PYTHON   ?=
WEB_PORT ?=

# The first Python 3.8+ found (see signature/find_python.*). Evaluated only by the web targets.
PY = $(shell $(FIND_PY))
NO_PYTHON = No Python 3.8+ found. Install Python 3, or pass PYTHON=/path/to/python3

.PHONY: web-setup web

web-setup: $(TARGET)
	$(if $(PY),,$(error $(NO_PYTHON)))
	@"$(PY)" signature/web_setup.py

web: web-setup
	@"$(PY)" signature/wine_web.py $(if $(WEB_PORT),--port $(WEB_PORT))
