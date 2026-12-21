#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <wchar.h>
#include <stdlib.h>

/* Locate the bundled interpreter relative to this EXE. Preserve the working
 * directory and the CLI's stdio handles, including when run by an MCP host. */
int wmain(int argc, wchar_t **argv) {
    wchar_t root[32768], run[32768], script[32768];
    DWORD n = GetModuleFileNameW(NULL, root, 32768);
    if (!n || n > 32690) return 1;
    *wcsrchr(root, L'\\') = 0;
    swprintf(run, 32768, L"%ls\\runtime\\bin\\python.exe", root);
    swprintf(script, 32768, L"%ls\\atmos", root);
    /* Keep Windows' original escaping of the arguments after the executable. */
    wchar_t *rest = GetCommandLineW();
    int quoted = 0;
    for (; *rest; ++rest) {
        if (*rest == L'"') quoted = !quoted;
        if (!quoted && (*rest == L' ' || *rest == L'\t')) break;
    }
    wchar_t *line = calloc(32768, sizeof(wchar_t));
    if (!line || swprintf(line, 32768, L"\"%ls\" -I -X utf8 -B \"%ls\"%ls", run, script, rest) < 0)
        return 1;
    STARTUPINFOW startup = {sizeof(startup)};
    PROCESS_INFORMATION child;
    DWORD flags = 0;
#ifdef ATMOS_GUI
    flags = CREATE_NO_WINDOW;
#endif
    if (!CreateProcessW(run, line, NULL, NULL, TRUE, flags, NULL, NULL, &startup, &child)) {
        MessageBoxW(NULL, L"Could not start Atmos. Extract the complete download, including the runtime folder.", L"Atmos", MB_ICONERROR);
        return 1;
    }
    CloseHandle(child.hThread);
    WaitForSingleObject(child.hProcess, INFINITE);
    DWORD code = 1;
    GetExitCodeProcess(child.hProcess, &code);
    CloseHandle(child.hProcess);
    free(line);
    return (int)code;
}
