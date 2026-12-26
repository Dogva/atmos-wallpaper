/* A tiny test desktop for isolated Wine displays without Explorer. Never run
 * this fixture in a real desktop session or bundle it with the app.
 * With "classic recovery" or "raised recovery", pause the player after
 * apply. Wait for "wallpaper recovered" before resuming and stopping. */
#define WIN32_LEAN_AND_MEAN
#define UNICODE
#include <windows.h>
#include <stdio.h>
#include <string.h>

static HWND make(LPCWSTR name, HWND parent, int size, int color) {
    WNDCLASSW wc = {0};
    wc.hInstance = GetModuleHandleW(NULL);
    wc.lpfnWndProc = DefWindowProcW;
    wc.lpszClassName = name;
    wc.hbrBackground = GetSysColorBrush(color);
    if (!RegisterClassW(&wc) && GetLastError() != ERROR_CLASS_ALREADY_EXISTS) return NULL;
    return CreateWindowExW(0, name, name, WS_VISIBLE | (parent ? WS_CHILD : WS_POPUP),
        0, 0, size, size, parent, NULL, wc.hInstance, NULL);
}

int main(int argc, char *argv[]) {
    int recovery = argc == 3 && !strcmp(argv[2], "recovery");
    if ((argc != 2 && !recovery) || !GetProcAddress(GetModuleHandleW(L"ntdll.dll"), "wine_get_version")) return 2;
    int raised = strcmp(argv[1], "raised") == 0;
    int extent = max(GetSystemMetrics(SM_CXVIRTUALSCREEN), GetSystemMetrics(SM_CYVIRTUALSCREEN));
    HWND worker = raised ? NULL : make(L"WorkerW", NULL, extent, COLOR_WINDOWFRAME);
    HWND prog = make(L"Progman", NULL, raised ? extent : 80, COLOR_WINDOW);
    HWND icon_parent = raised ? prog : make(L"WorkerW", NULL, 80, COLOR_WINDOW);
    HWND icons = make(L"SHELLDLL_DefView", icon_parent, 80, COLOR_HIGHLIGHT);
    if (raised) worker = make(L"WorkerW", prog, extent, COLOR_WINDOWFRAME);
    if (!prog || !icons || !worker) return 3;
    /* Use a real shell registration inside this isolated Wine desktop.
       Production code must reject lookalikes that only match by class. */
    BOOL (WINAPI *set_shell)(HWND) =
        (void *)GetProcAddress(GetModuleHandleW(L"user32"), "SetShellWindow");
    if (!set_shell || GetShellWindow() || !set_shell(prog)) return 3;
    /* Wine's separate tray starts behind our simulated desktop. Model the
       normal Explorer order before launching the player on this test display. */
    HWND tray = FindWindowW(L"Shell_TrayWnd", NULL);
    if (tray) SetWindowPos(tray, HWND_TOPMOST, 0, 0, 0, 0,
                           SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_ASYNCWINDOWPOS);
    int left = GetSystemMetrics(SM_XVIRTUALSCREEN);
    int top = GetSystemMetrics(SM_YVIRTUALSCREEN);
    SetWindowPos(icon_parent, HWND_TOP, left, top, 0, 0, SWP_NOSIZE | SWP_NOACTIVATE);
    SetWindowPos(worker, raised ? HWND_BOTTOM : icon_parent, raised ? 0 : left, raised ? 0 : top,
                 0, 0, SWP_NOSIZE | SWP_NOACTIVATE);
    SetWindowPos(icons, HWND_TOP, 0,0,0,0, SWP_NOSIZE | SWP_NOACTIVATE);
    SetForegroundWindow(icon_parent);
    puts("ready");
    fflush(stdout);
    int seen = 0, disturb = -1;
    HWND bar = NULL;
    UINT flags = SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE;
    for (int i=0; i<600; ++i) {
        MSG msg;
        while (PeekMessageW(&msg,NULL,0,0,PM_REMOVE)) {
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
        HWND child = FindWindowExW(raised ? prog : worker, NULL, L"AtmosLiveWallpaper", NULL);
        if (recovery && disturb >= 0 && i >= disturb && !bar) {
            bar = make(L"Shell_SecondaryTrayWnd", NULL, extent, COLOR_WINDOW);
            if (!bar) return 6;
            SetWindowLongPtrW(bar, GWL_EXSTYLE, WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE);
            MoveWindow(bar, left, top + GetSystemMetrics(SM_CYSCREEN) - 40, extent, 40, TRUE);
        }
        if (bar && recovery) {
            // Wine can raise a newly created window again after its first
            // paint. Hold this simulated fault until the player withdraws.
            if (!SetWindowPos(bar, HWND_BOTTOM, 0,0,0,0, flags)) return 6;
            if (i > disturb + 20) return 7;
            if (!child || !IsWindowVisible(child)) {
                puts("unsafe wallpaper withdrawn");
                if (!SetWindowPos(bar, HWND_TOP, 0,0,0,0, flags)) return 6;
                seen = recovery = 0;
            }
        } else if (child && IsWindowVisible(child)) {
            HWND above = GetWindow(worker,GW_HWNDPREV);
            while (above && above != icon_parent) above = GetWindow(above,GW_HWNDPREV);
            if (!IsWindowVisible(icons) || (raised && GetWindow(child,GW_HWNDPREV) != icons)
                || (!raised && !above)) {
                puts("incorrect icon order");
                return 4;
            }
            if (!seen) {
                if (recovery) disturb = i + 15;
                if (bar) {
                    POINT point = {left + 200, top + GetSystemMetrics(SM_CYSCREEN) - 20};
                    if (WindowFromPoint(point) != bar) return 8;
                }
                puts(bar ? "wallpaper recovered" : "wallpaper below icons");
                fflush(stdout);
                seen = 1;
            }
        } else if (seen) {
            puts("wallpaper detached");
            return 0;
        }
        Sleep(100);
    }
    return 5;
}
