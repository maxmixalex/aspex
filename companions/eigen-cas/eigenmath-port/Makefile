CXX ?= g++
CPPFLAGS = -Iinclude -Isrc -DLINUX
CXXFLAGS = -std=c++11 -Os -fno-strict-aliasing -fno-exceptions -fno-rtti -ffunction-sections -fdata-sections -fstack-usage -Wall -Wextra -Wno-write-strings -Wno-unused-parameter -Wno-sign-compare
SOURCES = $(wildcard src/*.cpp) port.cpp
BUILD ?= build
OBJECTS = $(patsubst %.cpp,$(BUILD)/%.o,$(SOURCES))
all: $(BUILD)/eigen-cas
$(BUILD)/eigen-cas: $(OBJECTS) $(BUILD)/host_main.o
	$(CXX) $(CXXFLAGS) $^ -Wl,--gc-sections -lm -o $@
$(BUILD)/contract: $(OBJECTS) $(BUILD)/contract.o
	$(CXX) $(CXXFLAGS) $^ -Wl,--gc-sections -lm -o $@
$(BUILD)/%.o: %.cpp
	@mkdir -p $(@D)
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) -c $< -o $@
clean:
	rm -rf build
.PHONY: all clean
