/*
 * Starter of NovaCompte.app: runs launcher/mac_launcher.py inside this very process.
 *
 * With a script that calls the Python program, macOS would name the application "Python" in the
 * Dock, the menus and its questions. Python is therefore loaded as a library.
 *
 * Isolated configuration: the PYTHON* variables and the libraries of the user are ignored, and no
 * folder is added to the search path: mac_launcher.py adds the one of the application itself. Nothing
 * is written next to the code (write_bytecode): any new file would break the signature of the application.
 */
#include <Python.h>
#include <limits.h>
#include <mach-o/dyld.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* End with the message of Python when one of its steps failed. */
static void check(PyStatus status) {
    if (PyStatus_Exception(status)) Py_ExitStatusException(status);
}

/* Set one path of the configuration to <resources>/<relative>. */
static void set_path(PyConfig *config, wchar_t **field, const char *resources, const char *relative) {
    char path[PATH_MAX];
    if (snprintf(path, sizeof path, "%s/%s", resources, relative) >= (int)sizeof path) exit(1);
    check(PyConfig_SetBytesString(config, field, path));
}

int main(int argc, char **argv) {
    char given[PATH_MAX], resources[PATH_MAX + 16];
    uint32_t size = sizeof given;
    if (_NSGetExecutablePath(given, &size) != 0 || realpath(given, resources) == NULL) return 1;
    /* <app>/Contents/MacOS/NovaCompte: two steps up, then Resources. */
    for (int step = 0; step < 2; step++) {
        char *slash = strrchr(resources, '/');
        if (slash == NULL) return 1;
        *slash = '\0';
    }
    if (strlcat(resources, "/Resources", sizeof resources) >= sizeof resources) return 1;

    PyPreConfig preconfig;
    PyPreConfig_InitIsolatedConfig(&preconfig);
    preconfig.utf8_mode = 1; /* an application opened from the Dock has no language settings */
    check(Py_PreInitialize(&preconfig));

    PyConfig config;
    PyConfig_InitIsolatedConfig(&config);
    config.write_bytecode = 0;
    check(PyConfig_SetBytesArgv(&config, argc, argv));
    set_path(&config, &config.home, resources, "python");
    set_path(&config, &config.executable, resources, "python/bin/python3");
    set_path(&config, &config.run_filename, resources, "launcher/mac_launcher.py");
    check(Py_InitializeFromConfig(&config));
    PyConfig_Clear(&config);
    return Py_RunMain();
}
