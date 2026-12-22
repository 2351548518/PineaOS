/* Isolated desktop owner. CPython supplies the ABI required by MaixPy and
   Pillow. Cython modules are linked in and imported before any path lookup.
   No user-controlled script name, -c command or import target is accepted. */
#define PY_SSIZE_T_CLEAN
#include <Python.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include <sys/stat.h>
#include <fcntl.h>
#include <time.h>
#include "event_loop.h"
#include "raster.h"

#define APPDIR "/maixapp/apps/pinea_desk"
#define ENTRY APPDIR "/main.py"
#define PYEXE "/usr/local/bin/python3.13"

/* The compiled UI adapter supplies hardware events and page surfaces.
   No Python objects are retained in the navigation state itself. */
typedef struct {
    PyObject *input, *draw;
    int fd;
} Bridge27;
static int sample27(void *opaque, Point27 *point) {
    Bridge27 *b = opaque;
    PyObject *sample = PyObject_CallNoArgs(b->input);
    if (!sample)
        return -1;
    int rc = 1;
    if (sample == Py_None)
        rc = 0;
    else if (sample == Py_False)
        rc = 2;
    else if (!PyArg_ParseTuple(sample, "iii", &point->flags, &point->x, &point->y))
        rc = -1;
    Py_DECREF(sample);
    if (rc == 1) {
        struct timespec t;
        if (clock_gettime(CLOCK_MONOTONIC, &t)) {
            PyErr_SetFromErrno(PyExc_OSError);
            return -1;
        }
        point->now = t.tv_sec + t.tv_nsec * 1e-9;
    }
    return rc;
}
static int render27(void *opaque, const Event27 *s, int down) {
    Bridge27 *b = opaque;
    PyObject *ans = PyObject_CallFunction(b->draw, "iiiiiidd", s->mask, down, s->x, s->y, s->dx, s->dy,
                                          s->now, s->elapsed);
    if (!ans)
        return -1;
    Py_DECREF(ans);
    return 0;
}
static void report27(void *opaque, const uint64_t *c) {
    Bridge27 *b = opaque;
    if (b->fd < 0)
        return;
    uint64_t data[] = {27, (uint64_t)getpid(), c[0], c[1], c[2], c[3], c[4]};
    if (pwrite(b->fd, data, sizeof(data), 0) != (ssize_t)sizeof(data)) {
        close(b->fd);
        b->fd = -1;
    }
}
static PyObject *pump27(PyObject *self, PyObject *args) {
    Bridge27 b = {.fd = -1};
    if (!PyArg_ParseTuple(args, "OO", &b.input, &b.draw))
        return NULL;
    int dir = open("/run/pineadesk", O_NOFOLLOW | O_DIRECTORY | O_CLOEXEC | O_RDONLY);
    struct stat st;
    if (dir >= 0) {
        if (!fstat(dir, &st) && !st.st_uid && !(st.st_mode & 0077)) {
            int fd =
                openat(dir, "loop27", O_WRONLY | O_NOFOLLOW | O_CREAT | O_CLOEXEC | O_NONBLOCK, 0600);
            if (fd >= 0) {
                if (!fstat(fd, &st) && S_ISREG(st.st_mode) && !st.st_uid && st.st_nlink == 1 &&
                    !(st.st_mode & 0077))
                    b.fd = fd;
                else
                    close(fd);
            }
        }
        close(dir);
    }
    Driver27 driver = {&b, sample27, render27, report27};
    int rc = loop27(&driver);
    if (b.fd >= 0)
        close(b.fd);
    if (rc < 0)
        return NULL;
    Py_RETURN_NONE;
}
/* Each source is immutable and remains owned by the argument tuple. Only the
   new frame leaves the call. No sensor buffer is retained between calls. */
static PyObject *compose_panel29(PyObject *self, PyObject *args) {
    PyObject *base, *tile, *mask;
    if (!PyArg_ParseTuple(args, "SSS:panel29", &base, &tile, &mask))
        return NULL;
    if (PyBytes_GET_SIZE(base) != SCREEN29 || PyBytes_GET_SIZE(tile) != TILE29 ||
        PyBytes_GET_SIZE(mask) != MASK29) {
        PyErr_SetString(PyExc_ValueError, "Invalid panel geometry");
        return NULL;
    }
    PyObject *out = PyBytes_FromStringAndSize(NULL, SCREEN29);
    if (out)
        panel29((uint8_t *)PyBytes_AS_STRING(out), (const uint8_t *)PyBytes_AS_STRING(base),
                (const uint8_t *)PyBytes_AS_STRING(tile), (const uint8_t *)PyBytes_AS_STRING(mask));
    return out;
}
static PyObject *compose_live(PyObject *base, PyObject *tile, PyObject *mask, PyObject *pet,
                              PyObject *text) {
    if (PyBytes_GET_SIZE(base) != SCREEN29 ||
        (PyBytes_GET_SIZE(tile) != TILE29 && PyBytes_GET_SIZE(tile) != 0) ||
        (text && PyBytes_GET_SIZE(text) != TEXT36 && PyBytes_GET_SIZE(text) != 0) ||
        PyBytes_GET_SIZE(mask) != MASK29 || PyBytes_GET_SIZE(pet) != PET35) {
        PyErr_SetString(PyExc_ValueError, "Invalid video panel geometry");
        return NULL;
    }
    PyObject *out = PyBytes_FromStringAndSize(NULL, SCREEN29);
    if (out)
        panel36((uint8_t *)PyBytes_AS_STRING(out), (const uint8_t *)PyBytes_AS_STRING(base),
                PyBytes_GET_SIZE(tile) ? (const uint8_t *)PyBytes_AS_STRING(tile) : NULL,
                (const uint8_t *)PyBytes_AS_STRING(mask), (const uint8_t *)PyBytes_AS_STRING(pet),
                text && PyBytes_GET_SIZE(text) ? (const uint8_t *)PyBytes_AS_STRING(text) : NULL);
    return out;
}
static PyObject *compose_panel35(PyObject *self, PyObject *args) {
    PyObject *base, *tile, *mask, *pet;
    if (!PyArg_ParseTuple(args, "SSSS:panel35", &base, &tile, &mask, &pet))
        return NULL;
    return compose_live(base, tile, mask, pet, NULL);
}
static PyObject *compose_panel36(PyObject *self, PyObject *args) {
    PyObject *base, *tile, *mask, *pet, *text;
    if (!PyArg_ParseTuple(args, "SSSSS:panel36", &base, &tile, &mask, &pet, &text))
        return NULL;
    return compose_live(base, tile, mask, pet, text);
}
/* Patch the small meter into the new frame before handing it to Python.
   Keep panel36 and its immutable template unchanged for older interfaces. */
static PyObject *compose_panel44(PyObject *self, PyObject *args) {
    PyObject *base, *tile, *mask, *pet, *text, *meter;
    if (!PyArg_ParseTuple(args, "SSSSSS:panel44", &base, &tile, &mask, &pet, &text, &meter))
        return NULL;
    enum { X = 392, Y = 132, W = 210, H = 102 };
    Py_ssize_t n = PyBytes_GET_SIZE(meter);
    if (n && n != W * H * 3) {
        PyErr_SetString(PyExc_ValueError, "Invalid microphone meter geometry");
        return NULL;
    }
    PyObject *out = compose_live(base, tile, mask, pet, text);
    if (out && n) {
        char *dest = PyBytes_AS_STRING(out) + (Y * 640 + X) * 3;
        const char *src = PyBytes_AS_STRING(meter);
        for (int y = 0; y < H; y++)
            memcpy(dest + y * 640 * 3, src + y * W * 3, W * 3);
    }
    return out;
}
static PyObject *compose_waiting29(PyObject *self, PyObject *args) {
    PyObject *base;
    double seconds;
    if (!PyArg_ParseTuple(args, "Sd:waiting29", &base, &seconds))
        return NULL;
    if (PyBytes_GET_SIZE(base) != SCREEN29 || !isfinite(seconds)) {
        PyErr_SetString(PyExc_ValueError, "Invalid opening frame or time");
        return NULL;
    }
    if (seconds <= 0)
        return Py_NewRef(base);
    PyObject *out = PyBytes_FromStringAndSize(NULL, SCREEN29);
    if (out)
        waiting29((uint8_t *)PyBytes_AS_STRING(out), (const uint8_t *)PyBytes_AS_STRING(base), seconds);
    return out;
}
static PyMethodDef loopMethods[] = {{"run", pump27, METH_VARARGS, NULL},
                                    {"panel29", compose_panel29, METH_VARARGS, NULL},
                                    {"panel35", compose_panel35, METH_VARARGS, NULL},
                                    {"panel36", compose_panel36, METH_VARARGS, NULL},
                                    {"panel44", compose_panel44, METH_VARARGS, NULL},
                                    {"waiting29", compose_waiting29, METH_VARARGS, NULL},
                                    {NULL, NULL, 0, NULL}};
static struct PyModuleDef loopModule = {PyModuleDef_HEAD_INIT, "_pinealoop27", NULL, -1, loopMethods};
static PyObject *load27(void) {
    return PyModule_Create(&loopModule);
}

#define PINEA_MODULE(name) PyMODINIT_FUNC PyInit_##name(void);
/*PINEA_MODULES*/
#undef PINEA_MODULE
#define PINEA_MODULE(name) { #name, PyInit_##name },
static struct _inittab desk[] = {
    /*PINEA_MODULES*/
    {NULL, NULL}};
#undef PINEA_MODULE

static int check(void) {
    const char *exe = PyUnicode_AsUTF8(PySys_GetObject("executable"));
    if (!exe || strcmp(exe, PYEXE))
        return 2;
    unsigned count = 0;
    for (struct _inittab *d = desk; d->name; ++d) {
        PyObject *m = PyImport_ImportModule(d->name);
        if (!m)
            return 3;
        PyObject *spec = PyModule_GetDef(m) ? PyObject_GetAttrString(m, "__spec__") : NULL;
        PyObject *origin = spec ? PyObject_GetAttrString(spec, "origin") : NULL;
        PyObject *path = PyObject_GetAttrString(m, "__file__");
        char expected[256];
        snprintf(expected, sizeof(expected), APPDIR "/%s.py", d->name);
        int ok = origin && path && PyUnicode_Check(origin) && PyUnicode_Check(path) &&
                 PyUnicode_CompareWithASCIIString(origin, "built-in") == 0 &&
                 PyUnicode_CompareWithASCIIString(path, expected) == 0;
        Py_XDECREF(origin);
        Py_XDECREF(path);
        Py_XDECREF(spec);
        Py_DECREF(m);
        if (!ok) {
            fprintf(stderr, "Module identity mismatch: %s\n", d->name);
            return 4;
        }
        ++count;
    }
    /* Exercise the embedded Cython renderer on synthetic data before an
       upgrade. No desktop session, camera, microphone or service is opened. */
    if (PyRun_SimpleString(
            "import buddy_ui as u, _pinealoop27 as k\n"
            "assert u._panel36 is k.panel36 and u._panel44 is k.panel44\n"
            "def sample(text):\n"
            "    return u.detail(4,'live','','speaking',{},False,'',bytes(192*144*3),packed=True,caption=text)\n"
            "a,b=sample(''),sample('Pinea 36')\n"
            "i,j=259*1920,360*1920\n"
            "assert len(a)==len(b)==480*1920 and a[:i]==b[:i] and a[i:j]!=b[i:j] and a[j:]==b[j:]\n"
            "assert a==sample('')\n"
            "args=(4,'live','','speaking',{},False,'',bytes(192*144*3))\n"
            "for meter in [(71,7),(0,2),(-1,0)]:\n"
            "    packed=u.detail(*args,packed=True,caption='Pinea 44',mic=meter)\n"
            "    assert packed==u.detail(*args,caption='Pinea 44',mic=meter).tobytes()\n"
            "u._clear_call()\n") != 0)
        return 9;
    printf("frontend21: %u built-in modules, isolated CPython %d.%d, %s\n", count, PY_MAJOR_VERSION,
           PY_MINOR_VERSION, exe);
    return 0;
}

static int desktop(void) {
    PyObject *m = PyImport_ImportModule("main");
    if (!m)
        return 5;
    PyObject *run = PyObject_GetAttrString(m, "run");
    Py_DECREF(m);
    if (!run)
        return 6;
    PyObject *result = PyObject_CallNoArgs(run);
    Py_DECREF(run);
    if (!result)
        return 7;
    Py_DECREF(result);
    return 0;
}

int main(int argc, char **argv) {
    int checking = argc == 2 && strcmp(argv[1], "--check") == 0;
    if (!checking &&
        (argc != 3 || strcmp(argv[1], ENTRY) || strcmp(argv[2], "--session") || getuid() != 0))
        return 64;
    if (PyImport_ExtendInittab(desk) < 0 || PyImport_AppendInittab("_pinealoop27", load27) < 0)
        return 65;
    PyConfig c;
    PyConfig_InitIsolatedConfig(&c);
    c.parse_argv = 0;
    c.write_bytecode = 0;
    c.install_signal_handlers = 1;
    char *args[] = {ENTRY, checking ? "--check" : "--session", NULL};
    PyStatus s = PyConfig_SetBytesArgv(&c, 2, args);
    if (!PyStatus_Exception(s))
        s = PyConfig_SetBytesString(&c, &c.program_name, PYEXE);
    if (!PyStatus_Exception(s))
        s = PyConfig_SetBytesString(&c, &c.executable, PYEXE);
    if (!PyStatus_Exception(s))
        s = Py_InitializeFromConfig(&c);
    PyConfig_Clear(&c);
    if (PyStatus_Exception(s))
        Py_ExitStatusException(s);
    int rc = checking ? check() : desktop();
    if (PyErr_Occurred()) {
        if (PyErr_ExceptionMatches(PyExc_KeyboardInterrupt)) {
            PyErr_Clear();
            rc = 130;
        } else {
            PyErr_Print();
            if (!rc)
                rc = 8;
        }
    }
    if (Py_FinalizeEx() < 0 && !rc)
        rc = 120;
    return rc;
}
