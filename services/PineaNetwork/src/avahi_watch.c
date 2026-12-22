// Preserve the firmware's IPv4-change hook without shell polling or logging IPs.
#include <arpa/inet.h>
#include <errno.h>
#include <ifaddrs.h>
#include <linux/rtnetlink.h>
#include <net/if.h>
#include <poll.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

struct ipv4 {
    char dev[IFNAMSIZ];
    uint32_t address, mask;
};
struct snapshot {
    struct ipv4 rows[128];
    size_t count;
};

static int compare(const void *a, const void *b) {
    return memcmp(a, b, sizeof(struct ipv4));
}
static int read_addrs(struct snapshot *out) {
    struct ifaddrs *list;
    memset(out, 0, sizeof(*out));
    if (getifaddrs(&list))
        return -1;
    for (struct ifaddrs *p = list; p; p = p->ifa_next) {
        if (!p->ifa_addr || p->ifa_addr->sa_family != AF_INET || !p->ifa_netmask)
            continue;
        if (out->count >= 128 || strlen(p->ifa_name) >= IFNAMSIZ) {
            freeifaddrs(list);
            return -1;
        }
        struct ipv4 *row = &out->rows[out->count++];
        strcpy(row->dev, p->ifa_name);
        row->address = ((struct sockaddr_in *)p->ifa_addr)->sin_addr.s_addr;
        row->mask = ((struct sockaddr_in *)p->ifa_netmask)->sin_addr.s_addr;
    }
    freeifaddrs(list);
    qsort(out->rows, out->count, sizeof(struct ipv4), compare);
    return 0;
}
static int differs(const struct snapshot *a, const struct snapshot *b) {
    return a->count != b->count || memcmp(a->rows, b->rows, a->count * sizeof(struct ipv4)) != 0;
}
static int notify(void) {
    pid_t child = fork();
    if (!child) {
        execl("/bin/systemctl", "systemctl", "try-restart", "avahi-daemon.service", (char *)0);
        _exit(127);
    }
    if (child < 0)
        return -1;
    int status;
    while (waitpid(child, &status, 0) < 0)
        if (errno != EINTR)
            return -1;
    return WIFEXITED(status) && WEXITSTATUS(status) == 0 ? 0 : -1;
}
int main(int argc, char **argv) {
    int check = argc == 2 && !strcmp(argv[1], "--check");
    if (argc != 1 && !check)
        return 2;
    int fd = socket(AF_NETLINK, SOCK_RAW | SOCK_CLOEXEC | SOCK_NONBLOCK, NETLINK_ROUTE);
    struct sockaddr_nl addr = {.nl_family = AF_NETLINK, .nl_groups = RTMGRP_IPV4_IFADDR};
    if (fd < 0 || bind(fd, (struct sockaddr *)&addr, sizeof(addr)))
        return 3;
    struct snapshot last, current;
    if (read_addrs(&last))
        return 4;
    if (check) {
        if (read_addrs(&current) || differs(&current, &last))
            return 5;
        if (!current.count)
            return 6;
        current.rows[0].mask ^= 1;
        if (!differs(&last, &current))
            return 7;
        current = last;
        current.count--;
        return differs(&last, &current) ? 0 : 8;
    }
    // Starting the monitor must not disturb an existing mDNS session.
    struct pollfd p = {.fd = fd, .events = POLLIN};
    int delay = 180000;
    for (;;) {
        int result = poll(&p, 1, delay);
        if (result < 0) {
            if (errno == EINTR)
                continue;
            return 9;
        }
        if (p.revents & (POLLHUP | POLLNVAL))
            return 10;
        if (result > 0) {
            char bytes[8192];
            // Netlink drops can be reconciled by a fresh getifaddrs snapshot.
            for (int i = 0; i < 64; i++) {
                if (recv(fd, bytes, sizeof(bytes), 0) > 0)
                    continue;
                if (errno != ENOBUFS && errno != EAGAIN && errno != EINTR)
                    return 11;
                break;
            }
            delay = 1200;
            continue;
        }
        delay = 180000;
        if (read_addrs(&current)) {
            delay = 5000;
            continue;
        }
        if (differs(&current, &last)) {
            if (notify()) {
                delay = 15000;
                continue;
            }
            last = current;
            // Limit restart frequency on a flapping link.
            struct timespec ts = {.tv_sec = 4};
            while (nanosleep(&ts, &ts) && errno == EINTR) {
            }
        }
    }
}
