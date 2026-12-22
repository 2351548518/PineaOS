CXX ?= g++
CXXFLAGS ?= -std=c++17 -Os -Wall -Wextra -Wpedantic -fstack-protector-strong -D_FORTIFY_SOURCE=2
AX_HEADERS ?= ../build/ax/include
SERVICE_HEADERS = store.hpp actions.hpp agent/queue.hpp agent/recover51.hpp
AGENT_HEADERS = $(wildcard agent/runtime/*.hpp) agent/run.hpp agent/local.hpp agent/loop.hpp agent/model.hpp agent/admission.hpp agent/sandbox/lua.hpp \
	agent/context.hpp agent/context51.hpp agent/checkpoint51.hpp agent/mcp51.hpp agent/screen51.hpp agent/navigation53.hpp \
	agent/program53.hpp agent/transport.hpp agent/map_network.hpp agent/sandbox/tools.hpp agent/foreground.hpp agent/session.hpp \
	agent/media/stages.hpp agent/media/arithmetic_check.hpp agent/media/reason.hpp agent/media/o5.hpp agent/media/coordinate.hpp \
	agent/sandbox/commands.hpp agent/sandbox/workspace.hpp agent/sandbox/program.hpp agent/sandbox/process.hpp

.PHONY: all
all: minicpm-go go-agent go-terminal goctl libgoaudio.so libgo_voice52.so go-plugin node-guard libobserve.so libpreview.so runner50

libgo_voice52.so: voice52/bridge.cpp
	$(CXX) $(CXXFLAGS) -O3 -fno-exceptions -fno-rtti -fPIC -shared -o $@ $< -Wl,-z,relro,-z,now -s

runner50: agent/sandbox/runner.cpp
	$(CXX) $(CXXFLAGS) -o $@ $< -lcjson -Wl,-z,relro,-z,now -s

go-agent: agent/main.cpp $(AGENT_HEADERS) $(SERVICE_HEADERS)
	$(CXX) $(CXXFLAGS) -pthread -o $@ $< -lcurl -lcjson -lsqlite3 -lcrypto -Wl,-z,relro,-z,now -s

go-terminal: terminal/main.cpp terminal/arithmetic.hpp terminal/formats.hpp terminal/text.hpp
	$(CXX) $(CXXFLAGS) -o $@ $< -lsqlite3 -lcjson -lcrypto -Wl,-z,relro,-z,now -s

goctl: cli/main.cpp
	$(CXX) $(CXXFLAGS) -o $@ $< -lcurl -lcjson -Wl,-z,relro,-z,now -s

libpreview.so: preview.cpp
	$(CXX) $(CXXFLAGS) -O3 -fPIC -shared -o $@ $< -Wl,-z,relro,-z,now -s

node-guard: node_guard.c
	$(CC) -Os -Wall -Wextra -fstack-protector-strong -D_FORTIFY_SOURCE=2 -o $@ $< -Wl,-z,relro,-z,now -s

libobserve.so: observe.c
	$(CC) -Os -Wall -Wextra -I$(AX_HEADERS) -fPIC -shared -o $@ $< -L/opt/lib -lax_vo -lax_sys -Wl,-rpath,/opt/lib,-z,relro,-z,now -s

go-plugin: plugin.c
	$(CC) -std=c11 -Os -Wall -Wextra -fstack-protector-strong -D_FORTIFY_SOURCE=2 -o $@ $< -Wl,-l:liblua5.3.so.0,-z,relro,-z,now -s

libgoaudio.so: goaudio.cpp
	$(CXX) $(CXXFLAGS) -fPIC -shared -o $@ $< -lasound -lspeexdsp -lpthread -Wl,-z,relro,-z,now -s

minicpm-go: main.cpp $(SERVICE_HEADERS) budget27.hpp ../build/libruntime.a
	$(CXX) $(CXXFLAGS) -o $@ main.cpp ../build/libruntime.a -ldl -lpthread -lm -Wl,-z,relro,-z,now -lcjson -lsqlite3 -s
