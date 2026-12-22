/* Run on an isolated single-display desktop, e.g. Wine inside Xvfb.
   Link with packaging/desktop.c and the same Win32 libraries as the player. */
#define WIN32_LEAN_AND_MEAN
#define UNICODE
#include <windows.h>
#include <assert.h>
#include <stdio.h>

int covered(HWND surface, const RECT *monitor);

static RECT screen;
static HWND surface;
static int failures;

static HWND window(LPCWSTR name, DWORD style, DWORD ex, HWND parent) {
    WNDCLASSW wc = {0};
    wc.lpfnWndProc = DefWindowProcW;
    wc.hInstance = GetModuleHandleW(NULL);
    wc.lpszClassName = name;
    RegisterClassW(&wc);
    HWND h = CreateWindowExW(ex, name, L"Coverage test", style, 0, 0,
                             screen.right, screen.bottom, parent, NULL, wc.hInstance, NULL);
    assert(h);
    return h;
}

static void focus(HWND h) {
    ShowWindow(h, SW_SHOW);
    SetForegroundWindow(h);
    assert(GetForegroundWindow() == h);
}

static void expect(const char *scenario, int hidden) {
    int got = covered(surface, &screen);
    printf("%s  %s\n", got == hidden ? "ok" : "FAIL", scenario);
    if (got != hidden) ++failures;
}

int main(void) {
    assert(GetSystemMetrics(SM_CMONITORS) == 1);
    screen.right = GetSystemMetrics(SM_CXSCREEN);
    screen.bottom = GetSystemMetrics(SM_CYSCREEN);
    HWND desktop = window(L"WorkerW", WS_POPUP, 0, NULL);
    surface = window(L"TestWallpaper", WS_CHILD | WS_VISIBLE, 0, desktop);
    HWND small = window(L"SmallApp", WS_OVERLAPPEDWINDOW, 0, NULL);
    MoveWindow(small, 20, 20, 320, 240, FALSE);
    focus(desktop);
    expect("focused desktop", 0);
    HWND ghost = window(L"Overlay", WS_POPUP, WS_EX_LAYERED, NULL);
    assert(SetLayeredWindowAttributes(ghost, 0, 0, LWA_ALPHA));
    ShowWindow(ghost, SW_SHOWNOACTIVATE);
    expect("invisible fullscreen overlay with the desktop focused", 0);
    focus(small);
    expect("invisible fullscreen overlay behind a small app", 0);
    DestroyWindow(ghost);
    DWORD styles[] = {WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW, WS_EX_TRANSPARENT};
    const char *labels[] = {"no-activate overlay", "tool window", "click-through overlay"};
    for (int i = 0; i < 3; ++i) {
        HWND overlay = window(L"Overlay", WS_POPUP, styles[i], NULL);
        ShowWindow(overlay, SW_SHOWNOACTIVATE);
        expect(labels[i], 0);
        DestroyWindow(overlay);
    }
    HWND app = window(L"Game", WS_POPUP, 0, NULL);
    focus(app);
    expect("foreground borderless fullscreen app", 1);
    focus(small);
    expect("visible fullscreen app after a smaller window takes focus", 1);
    focus(desktop);
    expect("fullscreen window behind the desktop", 0);
    DestroyWindow(app);
    app = window(L"App", WS_OVERLAPPEDWINDOW, 0, NULL);
    ShowWindow(app, SW_MAXIMIZE);
    assert(IsZoomed(app));
    expect("maximized app", 1);
    focus(small);
    expect("maximized app after focus moves to a smaller window", 1);
    ShowWindow(app, SW_MINIMIZE);
    expect("minimized app", 0);
    DestroyWindow(app);
    DestroyWindow(small);
    DestroyWindow(desktop);
    return failures != 0;
}
