CXX ?= g++
CXXFLAGS += -std=c++17 -O2 -Wall -Wextra -Werror -fstack-protector-strong -D_FORTIFY_SOURCE=2
GIO = $(shell pkg-config --cflags --libs gio-2.0)
SOURCES = src/bt.cpp $(wildcard src/*.hpp)

.PHONY: all test
all: build/pinea-bt

build/pinea-bt: $(SOURCES)
	mkdir -p build
	$(CXX) $(CXXFLAGS) -o $@ src/bt.cpp $(GIO)

build/mock_bt: tests/mock_bt.cpp $(SOURCES)
	mkdir -p build
	$(CXX) $(CXXFLAGS) -Isrc -o $@ tests/mock_bt.cpp $(GIO)

test: build/pinea-bt
	./build/pinea-bt --test
	node --test tests/send.test.cjs
