/* Offline RGB888 compositor. cc -O2 -std=c11 tiles.c -o tiles29 -lz
 * Arguments: sky.rgbz sky-key page.rgbz page-key. Stdout: one 640x480 frame.
 * Expected cache keys come from the trusted registry/style snapshot, never
 * from the artwork. Keys invalidate stale assets, not proof of authenticity.
 */
#define _POSIX_C_SOURCE 200809L
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <zlib.h>
#include <sys/stat.h>
#include <fcntl.h>
#ifdef _WIN32
#include <io.h>
#else
#include <unistd.h>
#endif

enum { W = 640, H = 480, FIRST = 122, LAST = 387, RGB = W * H * 3, LIMIT = 1024 * 1024 };
static uint8_t frame[RGB];

static int layer(const char *path, const char *key, int page) {
    if (strlen(key) != 64 || strspn(key, "0123456789abcdef") != 64)
        return 0;
#ifdef _WIN32
    FILE *fp = fopen(path, "rb");
    if (!fp)
        return 0;
    struct _stat st;
    int bad = _fstat(_fileno(fp), &st) || (st.st_mode & _S_IFMT) != _S_IFREG;
#else
    int fd = open(path, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC);
    if (fd < 0)
        return 0;
    FILE *fp = fdopen(fd, "rb");
    if (!fp) {
        close(fd);
        return 0;
    }
    struct stat st;
    int bad = fstat(fd, &st) || !S_ISREG(st.st_mode);
#endif
    unsigned char digest[64];
    if (bad || st.st_size <= 64 || st.st_size >= LIMIT || fread(digest, 1, 64, fp) != 64 ||
        memcmp(digest, key, 64)) {
        fclose(fp);
        return 0;
    }
    uint8_t in[16384], icons[W * 4], extra;
    z_stream z = {0};
    if (inflateInit(&z) != Z_OK) {
        fclose(fp);
        return 0;
    }
    size_t read = 64;
    int ok = 0, rc = Z_OK;
    for (int y = page ? FIRST : 0; y <= H; y++) {
        int overlay = page && y < LAST;
        z.next_out = y == H ? &extra : overlay ? icons : frame + y * W * 3;
        z.avail_out = y == H ? 1 : overlay ? W * 4 : W * 3;
        while (z.avail_out && rc != Z_STREAM_END) {
            if (!z.avail_in) {
                z.next_in = in;
                z.avail_in = (uInt)fread(in, 1, sizeof in, fp);
                read += z.avail_in;
                if (!z.avail_in || read >= LIMIT)
                    goto done;
            }
            rc = inflate(&z, Z_NO_FLUSH);
            if (rc != Z_OK && rc != Z_STREAM_END)
                goto done;
        }
        if (y == H) {
            ok = z.avail_out == 1 && rc == Z_STREAM_END && !z.avail_in && read == (size_t)st.st_size &&
                 fgetc(fp) == EOF && !ferror(fp);
            break;
        }
        if (z.avail_out)
            goto done;
        if (overlay) {
            uint8_t *d = frame + y * W * 3;
            for (int x = 0; x < W; x++, d += 3) {
                const uint8_t *p = icons + x * 4;
                unsigned a = p[3];
                if (a == 255)
                    memcpy(d, p, 3);
                else if (a)
                    for (int c = 0; c < 3; c++)
                        d[c] = (p[c] * a + d[c] * (255 - a) + 127) / 255;
            }
        }
    }
done:
    inflateEnd(&z);
    fclose(fp);
    return ok;
}

int main(int argc, char **argv) {
    if (argc != 5)
        return 64;
    if (!layer(argv[1], argv[2], 0))
        return 2;
    if (!layer(argv[3], argv[4], 1))
        return 3;
#ifdef _WIN32
    if (_setmode(_fileno(stdout), _O_BINARY) == -1)
        return 4;
#endif
    return fwrite(frame, 1, RGB, stdout) == RGB && !fflush(stdout) ? 0 : 4;
}
