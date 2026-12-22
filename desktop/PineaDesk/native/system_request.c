/* Wait for the supervised desktop without keeping a second Python VM alive. */
#define _GNU_SOURCE
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>
#include <signal.h>
#include <errno.h>
#include <stddef.h>

static volatile sig_atomic_t pipefd = -1;
static void leave(int s) {
    (void)s;
    int saved = errno;
    if (pipefd >= 0) {
        ssize_t sent = write(pipefd, "X", 1);
        (void)sent;
    }
    errno = saved;
}
int main(void) {
    struct sockaddr_un a = {.sun_family = AF_UNIX, .sun_path = "/run/pineadesk/session.sock"};
    int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (fd < 0 || connect(fd, (struct sockaddr *)&a, sizeof(a)) < 0) {
        execl("/usr/local/bin/python3", "/usr/local/bin/python3", "-I", "-B",
              "/maixapp/apps/pinea_desk/main.py", "--direct", (char *)NULL);
        return 1;
    }
    struct ucred u;
    socklen_t n = sizeof(u);
    if (getsockopt(fd, SOL_SOCKET, SO_PEERCRED, &u, &n) < 0 || u.uid != 0)
        return 1;
    signal(SIGPIPE, SIG_IGN);
    pipefd = fd;
    signal(SIGINT, leave);
    signal(SIGTERM, leave);
    char b;
    ssize_t r;
    do {
        r = read(fd, &b, 1);
    } while (r < 0 && errno == EINTR);
    pipefd = -1;
    close(fd);
    return r == 1 && b == 'K' ? 0 : 1;
}
