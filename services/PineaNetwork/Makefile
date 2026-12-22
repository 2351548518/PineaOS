CXXFLAGS=-std=c++17 -Os -Wall -Wextra -D_FORTIFY_SOURCE=2 -fstack-protector-strong
LDLIBS=-lcurl
LDFLAGS=-Wl,-z,relro,-z,now -s
all: pinea-network pinea-avahi-watch
pinea-avahi-watch: src/avahi_watch.c
	$(CC) -std=gnu11 -Os -Wall -Wextra -D_FORTIFY_SOURCE=2 -fstack-protector-strong $< $(LDFLAGS) -o $@
pinea-network: src/monitor.cpp
	$(CXX) $(CXXFLAGS) $< $(LDFLAGS) $(LDLIBS) -o $@
check: tests/monitor_test.cpp src/monitor.cpp pinea-avahi-watch
	./pinea-avahi-watch --check
	sh -n system/pinea-idle
	$(CXX) $(CXXFLAGS) -Wno-unused-function $< $(LDLIBS) -o monitor-test
	./monitor-test
.PHONY: all check
