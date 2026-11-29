// What the two front ends (hkfront.c, hkrec.c) need from the system, on Linux and on Windows (MSVC): loading the
// libretro core, making folders, and a pipe that ffmpeg reads the video from.
#pragma once
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <direct.h>
#define mkdir(path, mode) _mkdir(path)
#define strtok_r strtok_s
// (a full path: the core's own folder is searched for the DLLs it needs)
static void *lib_open(const char *path) { return (void *)LoadLibraryExA(path, NULL, LOAD_WITH_ALTERED_SEARCH_PATH); }
static void *lib_sym(void *lib, const char *name) { return (void *)GetProcAddress((HMODULE)lib, name); }
static const char *lib_error(void) {
    static char msg[48]; snprintf(msg, sizeof msg, "Windows error %lu", GetLastError()); return msg;
}
// binary, or the raw frames get \r\n translation; and cmd /c drops the outermost quotes of a command that starts with
// one (a quoted ffmpeg path), so the whole command gets a pair of its own
static FILE *pipe_to(const char *cmd) {
    size_t n = strlen(cmd) + 3; char *full = malloc(n);
    snprintf(full, n, "\"%s\"", cmd);
    FILE *f = _popen(full, "wb"); free(full); return f;
}
#define pipe_close _pclose
#else
#include <dlfcn.h>
#include <sys/stat.h>
static void *lib_open(const char *path) { return dlopen(path, RTLD_NOW | RTLD_LOCAL); }
static void *lib_sym(void *lib, const char *name) { return dlsym(lib, name); }
static const char *lib_error(void) { return dlerror(); }
static FILE *pipe_to(const char *cmd) { return popen(cmd, "w"); }
#define pipe_close pclose
#endif
