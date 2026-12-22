/* Pineacam text plugins. Lua 5.3 C ABI; the board ships the runtime only.
 * Input: decimal byte length + LF, Lua source, UTF-8 text. Output: text.
 * No package loader, file, binary chunk, debug, coroutine, or OS library. */
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/prctl.h>
#include <sys/syscall.h>
#include <grp.h>
#include <linux/seccomp.h>
#include <linux/filter.h>
#include <linux/audit.h>
typedef struct lua_State State;
typedef struct lua_Debug Debug;
typedef int (*Fun)(State *);
typedef void *(*Alloc)(void *, void *, size_t, size_t);
extern State *lua_newstate(Alloc, void *);
extern int luaopen_base(State *), luaopen_table(State *), luaopen_math(State *), luaopen_utf8(State *),
    luaopen_string(State *);
extern void luaL_requiref(State *, const char *, Fun, int);
extern int luaL_loadbufferx(State *, const char *, size_t, const char *, const char *);
extern void lua_settop(State *, int), lua_pushnil(State *), lua_setglobal(State *, const char *);
extern int lua_getglobal(State *, const char *);
extern void lua_setfield(State *, int, const char *);
extern const char *lua_pushlstring(State *, const char *, size_t);
extern int lua_pcallk(State *, int, int, int, intptr_t, int (*)(State *, int, intptr_t));
extern int lua_type(State *, int);
extern const char *lua_tolstring(State *, int, size_t *);
extern void lua_sethook(State *, void (*)(State *, Debug *), int, int);

static size_t total;
static void *limited(void *ctx, void *p, size_t was, size_t n) {
    (void)ctx;
    if (!p)
        was = 0;
    if (!n) {
        free(p);
        total -= was;
        return NULL;
    }
    if (n > 3145728 || total - was + n > 3145728)
        return NULL;
    void *result = realloc(p, n);
    if (result)
        total = total - was + n;
    return result;
}
static int budget = 1500;
static void deadline(State *l, Debug *d) {
    (void)l;
    (void)d;
    if (--budget <= 0)
        _exit(14);
}
static void cap(int what, rlim_t n) {
    struct rlimit r = {n, n};
    if (setrlimit(what, &r))
        _exit(12);
}
#define ALLOW(n) BPF_JUMP(BPF_JMP|BPF_JEQ|BPF_K,__NR_##n,0,1), BPF_STMT(BPF_RET|BPF_K,SECCOMP_RET_ALLOW)
static void isolate(void) {
    if (geteuid() == 0 &&
        (setgroups(0, NULL) || setresgid(65534, 65534, 65534) || setresuid(65534, 65534, 65534)))
        _exit(12);
    if (!getuid() || !geteuid() || !getegid())
        _exit(12);
    if (prctl(PR_SET_DUMPABLE, 0) || prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0))
        _exit(12);
    cap(RLIMIT_CORE, 0);
    cap(RLIMIT_CPU, 1);
    cap(RLIMIT_AS, 24 * 1024 * 1024);
    cap(RLIMIT_NOFILE, 3);
    cap(RLIMIT_FSIZE, 0);
    struct sock_filter filter[] = {
        BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, arch)),
        BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, AUDIT_ARCH_AARCH64, 1, 0),
        BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_KILL_PROCESS),
        BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, nr)),
        ALLOW(exit),
        ALLOW(exit_group),
        ALLOW(brk),
        ALLOW(munmap),
        ALLOW(mremap),
        ALLOW(madvise),
        ALLOW(clock_gettime),
        ALLOW(rt_sigreturn),
        ALLOW(futex),
        BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, __NR_mmap, 0, 4),
        BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, args[2])),
        BPF_JUMP(BPF_JMP | BPF_JSET | BPF_K, 4, 0, 1),
        BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_KILL_PROCESS),
        BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ALLOW),
        BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, __NR_write, 0, 3),
        BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, args[0])),
        BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, 1, 0, 1),
        BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ALLOW),
        BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_KILL_PROCESS),
    };
    struct sock_fprog prog = {.len = sizeof(filter) / sizeof(filter[0]), .filter = filter};
    if (prctl(PR_SET_SECCOMP, SECCOMP_MODE_FILTER, &prog))
        _exit(12);
}
int main(void) {
    char size[12], src[7168], data[8193];
    if (!fgets(size, sizeof(size), stdin))
        return 11;
    size_t digits = strspn(size, "0123456789");
    if (!digits || digits > 4 || size[digits] != 10 || size[digits + 1])
        return 11;
    size_t n = strtoul(size, NULL, 10);
    if (!n || n > sizeof(src) || fread(src, 1, n, stdin) != n)
        return 11;
    size_t m = fread(data, 1, sizeof(data), stdin);
    if (ferror(stdin) || m >= sizeof(data))
        return 11;
    close(0);
    close(2);
    State *l = lua_newstate(limited, NULL);
    if (!l)
        return 12;
    const char *names[] = {"_G", "math", "table", "string", "utf8"};
    Fun libs[] = {luaopen_base, luaopen_math, luaopen_table, luaopen_string, luaopen_utf8};
    for (int i = 0; i < 5; i++) {
        luaL_requiref(l, names[i], libs[i], 1);
        lua_settop(l, 0);
    }
    const char *drop[] = {
        "collectgarbage", "dofile",       "load",   "loadfile", "print",    "pcall", "xpcall",
        "setmetatable",   "getmetatable", "rawset", "rawget",   "rawequal", "_G",    NULL};
    for (int i = 0; drop[i]; i++) {
        lua_pushnil(l);
        lua_setglobal(l, drop[i]);
    }
    lua_getglobal(l, "string");
    lua_pushnil(l);
    lua_setfield(l, -2, "dump");
    lua_settop(l, 0);
    lua_pushlstring(l, data, m);
    lua_setglobal(l, "input");
    lua_sethook(l, deadline, 8, 1000);
    isolate();
    if (luaL_loadbufferx(l, src, n, "plugin", "t"))
        _exit(13);
    if (lua_pcallk(l, 0, 1, 0, 0, NULL))
        _exit(15);
    size_t k = 0;
    if (lua_type(l, 1) != 4)
        _exit(16);
    const char *r = lua_tolstring(l, 1, &k);
    if (!r || !k || k > 8192)
        _exit(16);
    while (k) {
        ssize_t z = write(1, r, k);
        if (z <= 0)
            _exit(17);
        r += z;
        k -= z;
    }
    _exit(0);
}
