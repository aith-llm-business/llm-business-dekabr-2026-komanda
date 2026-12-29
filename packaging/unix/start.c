/* Точка входа Finder. Путь к переносимой среде вычисляется из расположения .app. */
#include <limits.h>
#include <mach-o/dyld.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

int main(int argc, char **argv) {
    char executable[PATH_MAX], path[PATH_MAX];
    uint32_t length = sizeof(executable);
    if (_NSGetExecutablePath(executable, &length) || !realpath(executable, path)) return 1;
    char *end = strrchr(path, '/');
    if (!end) return 1;
    *end = 0;
    if (chdir(path) || chdir("../Resources/app")) return 1;
    unsetenv("TCL_LIBRARY");
    unsetenv("TK_LIBRARY");
    unsetenv("PYTHONPATH");
    unsetenv("PYTHONHOME");
    setenv("PATH", "/usr/bin:/bin:/usr/sbin:/sbin", 1);
    char **args = calloc((size_t)argc + 7, sizeof(char *));
    if (!args) return 1;
    args[0] = "./runtime/bin/python3";
    args[1] = "-I";
    args[2] = "-B";
    args[3] = "-X";
    args[4] = "utf8";
    args[5] = "launcher.py";
    for (int i = 1; i < argc; ++i) args[5+i] = argv[i];
    execv(args[0], args);
    perror("Sverka");
    return 1;
}
