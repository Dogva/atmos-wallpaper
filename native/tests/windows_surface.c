/* Run only under Wine on an isolated display. Link with packaging/desktop.c. */
#define WIN32_LEAN_AND_MEAN
#define UNICODE
#include <windows.h>
#include <assert.h>
#include <stdio.h>
#include <string.h>

HWND prepare_wallpaper(const RECT *rect);
int reveal_wallpaper(HWND surface, const RECT *rect);
int check_desktop(HWND surface, const RECT *rect);
HWND attach(const RECT *rect);
void detach(HWND surface);
int desktop_visibility(HWND surface, const RECT *rect);
int alive(HWND surface);

static RECT screen;
static HWND make(LPCWSTR name, HWND parent, DWORD ex) {
    WNDCLASSW wc = {0};
    wc.hInstance = GetModuleHandleW(NULL);
    wc.lpszClassName = name;
    wc.lpfnWndProc = DefWindowProcW;
    RegisterClassW(&wc);
    HWND window = CreateWindowExW(ex, name, name, WS_VISIBLE | (parent ? WS_CHILD : WS_POPUP),
        0, 0, screen.right, screen.bottom, parent, NULL, wc.hInstance, NULL);
    assert(window);
    return window;
}

static void order(HWND window, HWND after) {
    assert(SetWindowPos(window, after, 0, 0, 0, 0,
                         SWP_NOACTIVATE | SWP_NOOWNERZORDER | SWP_NOMOVE | SWP_NOSIZE));
}

int main(int argc, char **argv) {
    if (argc != 2 || !GetProcAddress(GetModuleHandleW(L"ntdll"), "wine_get_version") ||
        GetShellWindow()) return 2;
    /* Give the fixture its own desktop before Wine starts its shell. The
       fake Explorer and the player must agree on DPI for SetParent. */
    HDESK desk = CreateDesktopW(L"AtmosFixture", NULL, NULL, 0, GENERIC_ALL, NULL);
    assert(desk && SetThreadDesktop(desk));
    assert(SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2));
    const int raised = !strcmp(argv[1], "raised");
    BOOL (WINAPI *set_shell)(HWND) =
        (void *)GetProcAddress(GetModuleHandleW(L"user32"), "SetShellWindow");
    screen.right = GetSystemMetrics(SM_CXSCREEN);
    screen.bottom = GetSystemMetrics(SM_CYSCREEN);
    HWND shell = make(L"Progman", NULL, 0);
    HWND icon_parent = raised ? shell : make(L"WorkerW", NULL, 0);
    HWND icons = make(L"SHELLDLL_DefView", icon_parent, 0);
    HWND worker = make(L"WorkerW", raised ? shell : NULL, 0);
    HWND host = raised ? shell : worker;
    order(worker, HWND_BOTTOM);
    assert(!attach(&screen)); /* names alone do not identify Explorer */
    assert(set_shell && set_shell(shell));
    order(worker, raised ? HWND_BOTTOM : icon_parent);
    HWND taskbar = make(L"Shell_SecondaryTrayWnd", NULL, WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE);
    MoveWindow(taskbar, 0, screen.bottom - 40, screen.right, 40, TRUE);
    HWND app = make(L"OrdinaryApp", NULL, 0);
    MoveWindow(app, 10, 10, 320, 200, TRUE);
    SetForegroundWindow(app);
    /* A smaller WorkerW can be an unrelated desktop helper. */
    if (!raised) {
        MoveWindow(worker, 0, 0, 80, 80, TRUE);
        assert(!prepare_wallpaper(&screen));
        MoveWindow(worker, 0, 0, screen.right, screen.bottom, TRUE);
    }
    HWND wallpaper = prepare_wallpaper(&screen);
    assert(wallpaper && !IsWindowVisible(wallpaper));
    assert(reveal_wallpaper(wallpaper, &screen));
    assert(GetParent(wallpaper) == host && !IsWindowEnabled(wallpaper));
    assert(GetForegroundWindow() == app);
    assert(check_desktop(wallpaper, &screen));
    assert(WindowFromPoint((POINT){25, 25}) == app);
    assert(WindowFromPoint((POINT){80, screen.bottom - 15}) == taskbar);

    assert(desktop_visibility(wallpaper, &screen) == 1);
    MoveWindow(app, 0, 0, screen.right, screen.bottom, TRUE);
    assert(desktop_visibility(wallpaper, &screen) == 2);
    MoveWindow(app, 10, 10, 320, 200, TRUE);
    if (raised) {
        HWND second = attach(&screen);
        assert(second && check_desktop(wallpaper, &screen));
        order(worker, icons);
        assert(!check_desktop(wallpaper, &screen) && !IsWindowVisible(wallpaper));
        order(worker, HWND_BOTTOM);
        assert(!alive(wallpaper)); /* an unsafe child must stay retired */
        detach(second);
        detach(wallpaper);
        wallpaper = attach(&screen);
        assert(wallpaper);
    }

    order(host, HWND_TOPMOST);
    assert(!check_desktop(wallpaper, &screen) && !IsWindowVisible(wallpaper));
    detach(wallpaper);
    assert(!attach(&screen));
    order(host, HWND_NOTOPMOST);
    order(host, raised ? HWND_BOTTOM : icon_parent);
    wallpaper = attach(&screen);
    assert(wallpaper);
    /* Even a non-topmost host above the taskbar or an application is unsafe. */
    order(taskbar, HWND_BOTTOM);
    assert(!check_desktop(wallpaper, &screen) && !IsWindowVisible(wallpaper));
    detach(wallpaper);
    assert(!attach(&screen));
    order(taskbar, HWND_TOP);
    HWND primary = make(L"Shell_TrayWnd", NULL, WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE);
    order(primary, HWND_BOTTOM);
    assert(!attach(&screen));
    DestroyWindow(primary);
    order(app, HWND_BOTTOM);
    assert(!attach(&screen));
    order(app, HWND_TOP);

    wallpaper = prepare_wallpaper(&screen);
    assert(wallpaper);
    DestroyWindow(icons);
    assert(!reveal_wallpaper(wallpaper, &screen) && !IsWindowVisible(wallpaper));
    detach(wallpaper);
    icons = make(L"SHELLDLL_DefView", icon_parent, 0);
    order(icons, HWND_TOP);
    wallpaper = attach(&screen);
    assert(wallpaper);
    assert(SetParent(wallpaper, app) == host);
    assert(!check_desktop(wallpaper, &screen) && !IsWindowVisible(wallpaper));
    detach(wallpaper);
    detach(app);
    assert(IsWindow(app) && IsWindow(taskbar) && IsWindow(icons));
    puts("Desktop ordering, input and shell replacement checks passed");
    return 0;
}
