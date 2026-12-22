/* Short lived ARM64 plugin process. No setuid bit. Called by the root UI only. */
#define _GNU_SOURCE
#include <stdlib.h>
#include <unistd.h>
#include <stddef.h>
#include <errno.h>
#include <signal.h>
#include <sched.h>
#include <grp.h>
#include <sys/resource.h>
#include <sys/prctl.h>
#include <sys/syscall.h>
#include <linux/seccomp.h>
#include <linux/filter.h>
#include <linux/audit.h>

static void limit(int kind, rlim_t size) {
    struct rlimit n = {size, size};
    if (setrlimit(kind, &n))
        _exit(12);
}
#define OK(n) BPF_JUMP(BPF_JMP|BPF_JEQ|BPF_K,__NR_##n,0,1), BPF_STMT(BPF_RET|BPF_K,SECCOMP_RET_ALLOW)
static void restrict_plugin(void) {
    struct sock_filter rules[] = {
        BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, arch)),
        BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, AUDIT_ARCH_AARCH64, 1, 0),
        BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_KILL_PROCESS),
        BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, nr)), OK(execve), OK(exit),
        OK(exit_group), OK(brk), OK(mmap), OK(mprotect), OK(mremap), OK(madvise), OK(munmap), OK(futex),
        OK(getrandom), OK(clock_gettime), OK(gettimeofday), OK(clock_getres), OK(nanosleep),
        OK(clock_nanosleep), OK(sched_getaffinity), OK(sched_yield), OK(getrusage), OK(rt_sigaction),
        OK(rt_sigprocmask), OK(rt_sigreturn), OK(sigaltstack), OK(set_tid_address), OK(set_robust_list),
        OK(restart_syscall), OK(getpid), OK(gettid), OK(getppid), OK(getuid), OK(geteuid), OK(getgid),
        OK(getegid), OK(getgroups), OK(prlimit64), OK(getrlimit), OK(uname), OK(sysinfo), OK(getcwd),
        OK(dup), OK(dup3), OK(pipe2), OK(eventfd2), OK(epoll_create1), OK(epoll_ctl), OK(epoll_pwait),
        OK(ppoll), OK(read), OK(readv), OK(write), OK(writev), OK(close), OK(readlinkat),
        OK(getdents64), OK(openat), OK(newfstatat), OK(fstat), OK(faccessat), OK(lseek), OK(pread64),
        OK(fcntl), OK(ioctl), OK(statfs), OK(fstatfs),
#ifdef __NR_statx
        OK(statx),
#endif
#ifdef __NR_rseq
        OK(rseq),
#endif
        /* Permit V8 worker threads, never fork or spawn a new process. */
        BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, __NR_clone, 0, 3),
        BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, args[0])),
        BPF_JUMP(BPF_JMP | BPF_JSET | BPF_K, CLONE_THREAD, 0, 1),
        BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ALLOW),
        BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ERRNO | ENOSYS)};
    struct sock_fprog filter = {sizeof(rules) / sizeof(rules[0]), rules};
    if (prctl(PR_SET_SECCOMP, SECCOMP_MODE_FILTER, &filter))
        _exit(12);
}

int main(void) {
    if (geteuid() != 0 || chroot(".") || chdir("/") || setgroups(0, NULL) ||
        setresgid(65534, 65534, 65534) || setresuid(65534, 65534, 65534) ||
        prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) || prctl(PR_SET_PDEATHSIG, SIGKILL))
        return 12;
    limit(RLIMIT_CORE, 0);
    limit(RLIMIT_CPU, 3);
    limit(RLIMIT_DATA, 96 * 1024 * 1024);
    limit(RLIMIT_NOFILE, 40);
    limit(RLIMIT_NPROC, 32);
    limit(RLIMIT_FSIZE, 0);
    alarm(6);
    char *args[] = {"/node",
                    "--permission",
                    "--allow-fs-read=/",
                    "--no-addons",
                    "--jitless",
                    "--no-warnings",
                    "--max-old-space-size=18",
                    "--max-semi-space-size=1",
                    "--v8-pool-size=1",
                    "/node_host.mjs",
                    NULL};
    char *env[] = {"HOME=/data",         "DSH_HOME=/data",       "TZ=UTC",
                   "MALLOC_ARENA_MAX=1", "UV_THREADPOOL_SIZE=1", NULL};
    restrict_plugin();
    execve("/node", args, env);
    return 13;
}
