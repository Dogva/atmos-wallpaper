/* Win32 presentation for the portable player. Each monitor has an independent child
 * window. Only reposition, paint or destroy our own windows. Never cover the icon host. */
#define WIN32_LEAN_AND_MEAN
#define UNICODE
#define COBJMACROS
#include <windows.h>
#include <dwmapi.h>
#include <shlobj.h>
#include <stdint.h>
#include <wchar.h>
#define API __declspec(dllexport)
#include <stdlib.h>

/* pump flags: repaint, display change, foreground change, desktop order. */
static int invalid;
static volatile LONG player_thread;
static HWINEVENTHOOK foreground_hook, desktop_hook, reorder_hook;
static HANDLE frame_timer;
static ULONGLONG next_check;
static const WCHAR classname[] = L"AtmosLiveWallpaper";

typedef struct Host {
    HWND shell, parent, icons;
    DWORD pid;
    const RECT *area;
} Host;

static BOOL is_class(HWND window, LPCWSTR expected) {
    WCHAR name[64];
    return GetClassNameW(window, name, ARRAYSIZE(name)) && !lstrcmpW(name, expected);
}

static DWORD window_pid(HWND window) {
    DWORD pid = 0;
    if (window) GetWindowThreadProcessId(window, &pid);
    return pid;
}

static BOOL icon_host(HWND top, const Host *host) {
    return (top == host->shell || is_class(top, L"WorkerW")) && window_pid(top) == host->pid;
}

static BOOL contains_screen(HWND window, const RECT *area) {
    RECT client;
    POINT corner = {0, 0};
    if (!GetClientRect(window, &client) || !ClientToScreen(window, &corner)) return FALSE;
    OffsetRect(&client, corner.x, corner.y);
    return client.left <= area->left && client.top <= area->top &&
           client.right >= area->right && client.bottom >= area->bottom;
}

/* EnumWindows visits top-level windows front to back. A traditional
   WorkerW is only eligible after we have seen Explorer's icon view. */
static BOOL CALLBACK find_host(HWND top, LPARAM data) {
    Host *found = (Host *)data;
    if (!icon_host(top, found) || !IsWindowVisible(top) ||
        (GetWindowLongPtrW(top, GWL_EXSTYLE) & WS_EX_TOPMOST)) return TRUE;
    HWND view = FindWindowExW(top, NULL, L"SHELLDLL_DefView", NULL);
    if (view) {
        if (window_pid(view) != found->pid) return TRUE;
        found->icons = view;
        if (top == found->shell && contains_screen(top, found->area) &&
            window_pid(FindWindowExW(top, NULL, L"WorkerW", NULL)) == found->pid) {
            found->parent = top;
            return FALSE;
        }
    } else if (found->icons && top != found->shell && contains_screen(top, found->area)) {
        found->parent = top;
        return FALSE;
    }
    return TRUE;
}

static void locate(Host *host) {
    host->parent = host->icons = NULL;
    EnumWindows(find_host, (LPARAM)host);
}

/* Explorer can rebuild or raise its desktop while we are starting. A child
   inherits that position even when it cannot activate. Never move Explorer
   or another app to fix this. Withdraw our own child and allow a later retry. */
static BOOL safe_host(const Host *host, const RECT *rect) {
    HWND parent = host->parent, top = GetParent(host->icons);
    if (!host->pid || GetShellWindow() != host->shell || !is_class(host->shell, L"Progman") ||
        window_pid(host->shell) != host->pid || window_pid(parent) != host->pid ||
        window_pid(host->icons) != host->pid || !is_class(host->icons, L"SHELLDLL_DefView") ||
        !icon_host(top, host) || GetAncestor(parent, GA_ROOT) != parent ||
        !IsWindowVisible(parent) || IsIconic(parent) || !contains_screen(parent, rect) ||
        (GetWindowLongPtrW(parent, GWL_EXSTYLE) & WS_EX_TOPMOST)) return FALSE;
    if (parent == host->shell) {
        if (top != parent ||
            window_pid(FindWindowExW(parent, NULL, L"WorkerW", NULL)) != host->pid) return FALSE;
    } else if (!is_class(parent, L"WorkerW") ||
               FindWindowExW(parent, NULL, L"SHELLDLL_DefView", NULL)) return FALSE;

    /* The desktop is normally last. Bound the walk in case the order changes
       while we inspect it. Check the taskbar even when it is a tool window. */
    HWND below = parent;
    for (unsigned i = 0; i < 512; ++i) {
        below = GetWindow(below, GW_HWNDNEXT);
        if (!below) return TRUE;
        if (below == top || below == parent) return FALSE;
        if (!IsWindowVisible(below) || IsIconic(below)) continue;
        RECT r, overlap;
        if (!GetWindowRect(below, &r) || !IntersectRect(&overlap, rect, &r)) continue;
        if (is_class(below, L"Shell_TrayWnd") || is_class(below, L"Shell_SecondaryTrayWnd"))
            return FALSE;
        if (icon_host(below, host)) continue;
        if (GetWindowLongPtrW(below, GWL_EXSTYLE) &
            (WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)) continue;
        DWORD cloaked = 0;
        if (SUCCEEDED(DwmGetWindowAttribute(below, DWMWA_CLOAKED, &cloaked, sizeof(cloaked)))
            && cloaked) continue;
        return FALSE;
    }
    return FALSE;
}

static LRESULT CALLBACK handler(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp) {
    switch (msg) {
        case WM_WINDOWPOSCHANGING:
            ((WINDOWPOS *)lp)->flags |= SWP_NOACTIVATE | SWP_NOOWNERZORDER;
            break;
        case WM_ERASEBKGND: return 1;
        case WM_NCHITTEST: return HTTRANSPARENT;
        case WM_MOUSEACTIVATE: return MA_NOACTIVATE;
        case WM_PAINT: {
            PAINTSTRUCT paint;
            BeginPaint(hwnd, &paint);
            EndPaint(hwnd, &paint);
            invalid |= 1;
            return 0;
        }
        case WM_STYLECHANGED:
        case WM_WINDOWPOSCHANGED:
        case WM_NCDESTROY:
            invalid |= 8;
            break;
        case WM_DISPLAYCHANGE: invalid |= 2; return 0;
    }
    return DefWindowProcW(hwnd, msg, wp, lp);
}

typedef struct Display {
    RECT rect;
    int number, primary;
    WCHAR device[128];
} Display;

typedef struct List {
    Display *items;
    int count, limit;
} List;

static BOOL CALLBACK monitor(HMONITOR id, HDC dc, LPRECT rect, LPARAM data) {
    List *list = (List *)data;
    MONITORINFOEXW info = {sizeof(info)};
    if (!GetMonitorInfoW(id, (MONITORINFO *)&info)) return TRUE;
    Display *out = &list->items[list->count++];
    out->rect = info.rcMonitor;
    out->primary = !!(info.dwFlags & MONITORINFOF_PRIMARY);
    /* GDI names normally end in DISPLAY1, DISPLAY2, etc. The device path is
       more stable than the GDI number when a cable is moved or reconnected. */
    WCHAR *digits = info.szDevice + lstrlenW(info.szDevice);
    while (digits > info.szDevice && digits[-1] >= L'0' && digits[-1] <= L'9') --digits;
    out->number = _wtoi(digits);
    /* A dock can leave inactive devices ahead of the current panel. A cloned
       desktop with several active targets has no single physical owner. */
    lstrcpynW(out->device, info.szDevice, ARRAYSIZE(out->device));
    BOOL found = FALSE;
    for (DWORD i = 0; ; ++i) {
        DISPLAY_DEVICEW target = {sizeof(target)};
        if (!EnumDisplayDevicesW(info.szDevice, i, &target, EDD_GET_DEVICE_INTERFACE_NAME)) break;
        if (!(target.StateFlags & DISPLAY_DEVICE_ACTIVE)) continue;
        if (found) {
            lstrcpynW(out->device, info.szDevice, ARRAYSIZE(out->device));
            break;
        }
        found = TRUE;
        if (target.DeviceID[0])
            lstrcpynW(out->device, target.DeviceID, ARRAYSIZE(out->device));
    }
    return list->count < list->limit;
}

API int displays(Display *items, int limit) {
    if (limit < 1) return 0;
    DPI_AWARENESS_CONTEXT before = SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    List list = {items, 0, limit};
    EnumDisplayMonitors(NULL, NULL, monitor, (LPARAM)&list);
    if (before) SetThreadDpiAwarenessContext(before);
    return list.count;
}

static BOOL ours(HWND surface) {
    return surface && GetWindowThreadProcessId(surface, NULL) == GetCurrentThreadId() &&
           is_class(surface, classname);
}

API void detach(HWND surface) {
    if (ours(surface)) DestroyWindow(surface);
}

/* Once the relationship breaks, retire this window for good. Hiding it first
 * is important even for a paused scene or when Explorer isn't ready yet. */
static int retire(HWND surface) {
    SetWindowLongPtrW(surface, GWLP_USERDATA, 0);
    ShowWindow(surface, SW_HIDE);
    return 0;
}

/* GWLP_USERDATA holds the original parent, the extra slot holds the icon view.
   A reused handle or an orphaned child must never become a desktop-sized popup. */
API int alive(HWND surface) {
    if (!ours(surface)) return 0;
    HWND parent = (HWND)GetWindowLongPtrW(surface, GWLP_USERDATA);
    DWORD style = (DWORD)GetWindowLongPtrW(surface, GWL_STYLE);
    DWORD ex = (DWORD)GetWindowLongPtrW(surface, GWL_EXSTYLE);
    const DWORD required = WS_EX_NOACTIVATE | WS_EX_LAYERED | WS_EX_TRANSPARENT;
    if (parent && GetParent(surface) == parent &&
        (style & (WS_CHILD | WS_DISABLED | WS_POPUP)) == (WS_CHILD | WS_DISABLED) &&
        (ex & (required | WS_EX_TOPMOST)) == required) return 1;
    return retire(surface);
}

API int check_desktop(HWND surface, const RECT *rect) {
    if (!alive(surface)) return 0;
    HWND shell = GetShellWindow();
    Host host = {shell, GetParent(surface), (HWND)GetWindowLongPtrW(surface, 0), window_pid(shell), rect};
    RECT actual;
    if (GetWindowRect(surface, &actual) && EqualRect(&actual, rect) && safe_host(&host, rect)) {
        if (host.parent != shell) return 1;
        /* Raised desktops must keep all our children strictly between
           the icon view and the wallpaper worker, even after a reorder. */
        HWND worker = FindWindowExW(shell, NULL, L"WorkerW", NULL);
        BOOL icons = FALSE, wallpaper = FALSE;
        HWND child = GetWindow(shell, GW_CHILD);
        for (int i = 0; child && i < 1024; ++i, child = GetWindow(child, GW_HWNDNEXT)) {
            if (child == host.icons) icons = TRUE;
            if (child == surface) wallpaper = icons;
            if (child == worker) {
                if (wallpaper) return 1;
                break;
            }
        }
    }
    return retire(surface);
}

API HWND prepare_wallpaper(const RECT *rect) {
    SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    HWND program = GetShellWindow();
    Host host = {program, NULL, NULL, window_pid(program), rect};
    if (!host.pid || !is_class(program, L"Progman")) return NULL;
    locate(&host);
    if (!host.parent) {
        /* Ask Explorer for its wallpaper surface, then inspect the resulting
         * window hierarchy instead of guessing the OS version. */
        SendMessageTimeoutW(program, 0x052C, 0xD, 0, SMTO_ABORTIFHUNG, 1000, NULL);
        SendMessageTimeoutW(program, 0x052C, 0xD, 1, SMTO_ABORTIFHUNG, 1000, NULL);
        locate(&host);
    }
    if (!host.parent) {
        SendMessageTimeoutW(program, 0x052C, 0, 0, SMTO_ABORTIFHUNG, 1000, NULL);
        locate(&host);
    }
    if (!host.parent || !safe_host(&host, rect)) return NULL;
    WNDCLASSW wc = {0};
    wc.cbWndExtra = sizeof(HWND);
    wc.hInstance = GetModuleHandleW(NULL);
    wc.lpfnWndProc = handler;
    wc.lpszClassName = classname;
    if (!RegisterClassW(&wc) && GetLastError() != ERROR_CLASS_ALREADY_EXISTS) return 0;
    POINT origin = {rect->left, rect->top};
    if (!ScreenToClient(host.parent, &origin)) return NULL;
    DWORD style = WS_EX_NOACTIVATE | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_LAYERED;
    HWND surface = CreateWindowExW(style, classname, L"Atmos wallpaper", WS_CHILD | WS_CLIPSIBLINGS | WS_DISABLED,
        origin.x, origin.y, rect->right - rect->left, rect->bottom - rect->top,
        host.parent, NULL, wc.hInstance, NULL);
    if (!surface) return NULL;
    SetWindowLongPtrW(surface, GWLP_USERDATA, (LONG_PTR)host.parent);
    SetWindowLongPtrW(surface, 0, (LONG_PTR)host.icons);
    UINT flags = SWP_NOACTIVATE | SWP_NOOWNERZORDER | SWP_NOMOVE | SWP_NOSIZE;
    if (!SetLayeredWindowAttributes(surface, 0, 255, LWA_ALPHA) ||
        !SetWindowPos(surface, host.parent == program ? host.icons : HWND_BOTTOM, 0, 0, 0, 0, flags) ||
        !check_desktop(surface, rect)) {
        detach(surface);
        return NULL;
    }
    return surface;
}

API int reveal_wallpaper(HWND surface, const RECT *rect) {
    UINT flags = SWP_NOACTIVATE | SWP_NOOWNERZORDER | SWP_NOMOVE | SWP_NOSIZE |
                 SWP_NOZORDER | SWP_SHOWWINDOW;
    if (!check_desktop(surface, rect) || !SetWindowPos(surface, NULL, 0, 0, 0, 0, flags) ||
        !check_desktop(surface, rect)) return 0;
    invalid |= 1;
    return 1;
}

/* The classic player uses a single attachment call. */
API HWND attach(const RECT *rect) {
    HWND surface = prepare_wallpaper(rect);
    if (surface && !reveal_wallpaper(surface, rect)) {
        detach(surface);
        return NULL;
    }
    return surface;
}

/* The player sleeps on its message queue, including while paused.
 * The tray and pipe threads only post notifications, never render. */
static void CALLBACK desktop_changed(HWINEVENTHOOK hook, DWORD event, HWND hwnd,
                                     LONG object, LONG child, DWORD thread, DWORD time) {
    if (event == EVENT_SYSTEM_FOREGROUND) invalid |= 4;
    if (event == EVENT_SYSTEM_DESKTOPSWITCH) invalid |= 2;
    if (event == EVENT_OBJECT_REORDER && (object == OBJID_WINDOW || object == OBJID_CLIENT) &&
        (!hwnd || hwnd == GetDesktopWindow() || is_class(hwnd, L"Progman") ||
         is_class(hwnd, L"WorkerW") || is_class(hwnd, L"Shell_TrayWnd") ||
         is_class(hwnd, L"Shell_SecondaryTrayWnd")))
        invalid |= 8;
}

API void watch_desktop(void) {
    MSG msg;
    PeekMessageW(&msg, NULL, 0, 0, PM_NOREMOVE);
    InterlockedExchange(&player_thread, GetCurrentThreadId());
    frame_timer = CreateWaitableTimerExW(NULL, NULL, CREATE_WAITABLE_TIMER_HIGH_RESOLUTION,
                                         TIMER_MODIFY_STATE | SYNCHRONIZE);
    foreground_hook = SetWinEventHook(EVENT_SYSTEM_FOREGROUND, EVENT_SYSTEM_FOREGROUND,
        NULL, desktop_changed, 0, 0, WINEVENT_OUTOFCONTEXT);
    desktop_hook = SetWinEventHook(EVENT_SYSTEM_DESKTOPSWITCH, EVENT_SYSTEM_DESKTOPSWITCH,
        NULL, desktop_changed, 0, 0, WINEVENT_OUTOFCONTEXT);
    reorder_hook = SetWinEventHook(EVENT_OBJECT_REORDER, EVENT_OBJECT_REORDER,
        NULL, desktop_changed, 0, 0, WINEVENT_OUTOFCONTEXT);
}

API void unwatch_desktop(void) {
    InterlockedExchange(&player_thread, 0);
    if (foreground_hook) UnhookWinEvent(foreground_hook);
    if (desktop_hook) UnhookWinEvent(desktop_hook);
    if (reorder_hook) UnhookWinEvent(reorder_hook);
    if (frame_timer) CloseHandle(frame_timer);
}

/* An ordinary command only needs to interrupt the wait. Avoid walking
   every desktop window just to answer a status request. */
API void wake_player(int flags) {
    DWORD id = InterlockedCompareExchange(&player_thread, 0, 0);
    if (id) PostThreadMessageW(id, WM_APP + 1, flags, 0);
}

/* Use a one-shot timer for short frame deadlines without changing the system
 * timer resolution. Idle, paused and slow scenes use an ordinary message wait.
 * The message queue interrupts either wait on IPC, tray and desktop events. */
API void wait_for_work(long long us) {
    if (us <= 0) return;
    /* Stills and paused wallpapers need a fallback for missed shell events. */
    if (us >= 50000) {
        ULONGLONG now = GetTickCount64();
        if (now >= next_check) return;
        long long remaining = (long long)(next_check - now) * 1000;
        if (us > remaining) us = remaining;
    }
    LARGE_INTEGER due;
    due.QuadPart = -us * 10; /* relative, in 100 ns units */
    BOOL precise = us < 50000 && frame_timer &&
        SetWaitableTimer(frame_timer, &due, 0, NULL, NULL, FALSE);
    DWORD timeout = (DWORD)((us + 999) / 1000);
    if (MsgWaitForMultipleObjectsEx(precise ? 1 : 0, &frame_timer, precise ? INFINITE : timeout,
                                    QS_ALLINPUT, MWMO_INPUTAVAILABLE) == WAIT_FAILED)
        Sleep(timeout);
}

API int pump(void) {
    MSG msg;
    while (PeekMessageW(&msg, NULL, 0, 0, PM_REMOVE)) {
        if (!msg.hwnd && msg.message == WM_DISPLAYCHANGE) invalid |= 2;
        if (!msg.hwnd && msg.message == WM_APP + 1) invalid |= (int)msg.wParam;
        TranslateMessage(&msg);
        DispatchMessageW(&msg);
    }
    ULONGLONG now = GetTickCount64();
    if (now >= next_check) {
        invalid |= 8;
        next_check = now + 500;
    }
    int state = invalid;
    invalid = 0;
    return state;
}

typedef struct Coverage {
    const RECT *rect;
    RECT work;
    HWND shell, parent, foreground;
    int visibility;
} Coverage;

static BOOL desktop_window(HWND window, HWND shell) {
    if (!window) return FALSE;
    if (window == shell || window == GetDesktopWindow()) return TRUE;
    WCHAR name[128] = {0};
    GetClassNameW(window, name, ARRAYSIZE(name));
    return !lstrcmpW(name, L"WorkerW") || !lstrcmpW(name, L"Progman") ||
           !lstrcmpW(name, L"SHELLDLL_DefView");
}

static BOOL contains_rect(const RECT *r, const RECT *area) {
    return r->left <= area->left && r->top <= area->top &&
           r->right >= area->right && r->bottom >= area->bottom;
}

static HWND window_at_center(const RECT *work) {
    POINT center = {(work->left + work->right) / 2, (work->top + work->bottom) / 2};
    return GetAncestor(WindowFromPoint(center), GA_ROOT);
}

/* WS_VISIBLE also applies to transparent and non-interactive desktop helpers.
   Only count layered windows when we can establish that they are opaque. */
static BOOL overlay(HWND window, LONG_PTR ex) {
    if (ex & (WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)) return TRUE;
    if (ex & WS_EX_LAYERED) {
        BYTE alpha;
        DWORD flags;
        if (!GetLayeredWindowAttributes(window, NULL, &alpha, &flags) ||
            (flags & LWA_COLORKEY) || !(flags & LWA_ALPHA) || alpha != 255) return TRUE;
    }
    return FALSE;
}

static BOOL CALLBACK covers_display(HWND current, LPARAM data) {
    Coverage *check = (Coverage *)data;
    if (current == check->shell || current == check->parent ||
        !IsWindowVisible(current) || IsIconic(current)) return TRUE;
    RECT r;
    if (!GetWindowRect(current, &r)) return TRUE;
    BOOL maximized = IsZoomed(current) && contains_rect(&r, &check->work);
    BOOL full = maximized || contains_rect(&r, check->rect);
    RECT overlap;
    if (!full && (current != check->foreground || !IntersectRect(&overlap, &r, check->rect)))
        return TRUE;
    LONG_PTR ex = GetWindowLongPtrW(current, GWL_EXSTYLE);
    if (desktop_window(current, check->shell) || overlay(current, ex)) return TRUE;
    /* A borderless game on another display can lose focus. For an ambiguous
       background popup, require a hit on that display before pausing it. */
    if (current != check->foreground && !maximized && !(ex & WS_EX_APPWINDOW) &&
        !(GetWindowLongPtrW(current, GWL_STYLE) & WS_CAPTION) &&
        window_at_center(&check->work) != current) return TRUE;
    DWORD cloaked = 0;
    if (SUCCEEDED(DwmGetWindowAttribute(current, DWMWA_CLOAKED, &cloaked, sizeof(cloaked)))
        && cloaked) return TRUE;
    check->visibility = full ? 2 : 1;
    return !full;
}

/* Clear, partly covered by the active app, or fully covered. */
API int desktop_visibility(HWND surface, const RECT *m) {
    Coverage check = {m, *m, GetShellWindow(), GetParent(surface), GetForegroundWindow(), 0};
    MONITORINFO info = {sizeof(info)};
    if (GetMonitorInfoW(MonitorFromRect(m, MONITOR_DEFAULTTONULL), &info))
        check.work = info.rcWork;
    if (desktop_window(check.foreground, check.shell)) {
        /* Show Desktop can leave windows marked visible behind Explorer.
           With multiple screens the desktop can have focus while another
           display is genuinely covered. Check that display independently. */
        if (GetSystemMetrics(SM_CMONITORS) == 1) return 0;
        HWND top = window_at_center(&check.work);
        if (top == check.parent || desktop_window(top, check.shell)) return 0;
    }
    EnumWindows(covers_display, (LPARAM)&check);
    return check.visibility;
}

API int covered(HWND surface, const RECT *m) {
    return desktop_visibility(surface, m) == 2;
}

API int present_scaled(HWND surface, int width, int height, const void *bgrx, const int *dest) {
    if (!alive(surface)) return 0;
    BITMAPINFO info = {0};
    info.bmiHeader.biSize = sizeof(BITMAPINFOHEADER);
    info.bmiHeader.biWidth = width;
    info.bmiHeader.biHeight = -height;
    info.bmiHeader.biPlanes = 1;
    info.bmiHeader.biBitCount = 32;
    info.bmiHeader.biCompression = BI_RGB;
    HDC screen = GetDC(surface);
    if (!screen) return 0;
    int x = dest[0], y = dest[1], w = dest[2], h = dest[3];
    RECT client;
    if (GetClientRect(surface, &client)) {
        if (x) PatBlt(screen, 0, 0, x, client.bottom, BLACKNESS);
        if (y) PatBlt(screen, x, 0, w, y, BLACKNESS);
        if (x+w < client.right) PatBlt(screen, x+w, 0, client.right-x-w, client.bottom, BLACKNESS);
        if (y+h < client.bottom) PatBlt(screen, x, y+h, w, client.bottom-y-h, BLACKNESS);
    }
    int lines = (width == w && height == h)
        ? SetDIBitsToDevice(screen, x,y,w,h, 0,0,0,height,bgrx,&info,DIB_RGB_COLORS)
        : StretchDIBits(screen, x,y,w,h, 0,0,width,height,bgrx,&info,DIB_RGB_COLORS,SRCCOPY);
    ReleaseDC(surface,screen);
    return lines > 0;
}

API int present(HWND surface, int width, int height, const void *bgrx) {
    const int dest[] = {0, 0, width, height};
    return present_scaled(surface, width, height, bgrx, dest);
}

/* Use the shell folders, including when Desktop is redirected. The startup
 * link is opt-in and belongs to this user and this exact installation. */
enum LinkAction { CREATE_DESKTOP, REFRESH_DESKTOP, CHECK_STARTUP, ENABLE_STARTUP, DISABLE_STARTUP };

static int update_link(const WCHAR *exe, const WCHAR *icon, enum LinkAction action,
                       const WCHAR *suffix) {
    BOOL startup = action >= CHECK_STARTUP;
    int folder = startup ? CSIDL_STARTUP : CSIDL_DESKTOPDIRECTORY;
    if (action == ENABLE_STARTUP) folder |= CSIDL_FLAG_CREATE;
    WCHAR path[MAX_PATH];
    if (FAILED(SHGetFolderPathW(NULL, folder, NULL, SHGFP_TYPE_CURRENT, path)) ||
        lstrlenW(path) + lstrlenW(suffix) >= MAX_PATH) return 0;
    lstrcatW(path, suffix);
    DWORD attributes = GetFileAttributesW(path);
    BOOL exists = attributes != INVALID_FILE_ATTRIBUTES;
    if (!exists) {
        if (GetLastError() != ERROR_FILE_NOT_FOUND) return 0;
        if (action == CHECK_STARTUP || action == REFRESH_DESKTOP) return 0;
        if (action == DISABLE_STARTUP) return 1;
    }
    if (exists && (attributes & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT))) return 2;
    HRESULT initialized = CoInitializeEx(NULL, COINIT_APARTMENTTHREADED);
    if (FAILED(initialized) && initialized != RPC_E_CHANGED_MODE) return 0;
    IShellLinkW *link = NULL;
    IPersistFile *file = NULL;
    int result = 0;
    if (FAILED(CoCreateInstance(&CLSID_ShellLink, NULL, CLSCTX_INPROC_SERVER,
                                &IID_IShellLinkW, (void **)&link))) goto finish;
    if (FAILED(IShellLinkW_QueryInterface(link, &IID_IPersistFile, (void **)&file))) goto finish;
    if (exists) {
        WCHAR target[MAX_PATH] = {0}, args[1024] = {0};
        if (FAILED(IPersistFile_Load(file, path, STGM_READ)) ||
            FAILED(IShellLinkW_GetPath(link, target, ARRAYSIZE(target), NULL, SLGP_RAWPATH)) ||
            FAILED(IShellLinkW_GetArguments(link, args, ARRAYSIZE(args)))) goto finish;
        /* Preserve itch's launch command if this is the WP Engine shortcut. */
        const WCHAR *base = wcsrchr(target, L'\\');
        BOOL itch = !startup && base && !lstrcmpiW(base+1, L"itch.exe") &&
                    (wcsstr(args,L"itch://games/5623226") || wcsstr(args,L"itch://launch/5623226"));
        if ((!itch && lstrcmpiW(target, exe)) || (startup && lstrcmpW(args, L"--startup"))) {
            result = 2;
            goto finish;
        }
        if (action == CHECK_STARTUP) { result = 1; goto finish; }
        if (action == DISABLE_STARTUP) {
            if (DeleteFileW(path)) {
                SHChangeNotify(SHCNE_DELETE, SHCNF_PATHW, path, NULL);
                result = 1;
            }
            goto finish;
        }
        if (action == REFRESH_DESKTOP) {
            WCHAR previous[MAX_PATH] = {0};
            int index = -1;
            if (SUCCEEDED(IShellLinkW_GetIconLocation(link,previous,ARRAYSIZE(previous),&index)) &&
                !lstrcmpiW(previous,icon) && index == 0) {
                result = 1;
                goto finish;
            }
        }
    } else {
        if (FAILED(IShellLinkW_SetPath(link, exe))) goto finish;
        if (startup && FAILED(IShellLinkW_SetArguments(link, L"--startup"))) goto finish;
    }
    if (FAILED(IShellLinkW_SetIconLocation(link, icon, 0)) ||
        FAILED(IPersistFile_Save(file, path, TRUE))) goto finish;
    SHChangeNotify(exists ? SHCNE_UPDATEITEM : SHCNE_CREATE, SHCNF_PATHW, path, NULL);
    result = 1;
finish:
    if (file) IPersistFile_Release(file);
    if (link) IShellLinkW_Release(link);
    if (SUCCEEDED(initialized)) CoUninitialize();
    return result;
}

API int drift_link(const WCHAR *exe, const WCHAR *icon, int action) {
    if (action < CREATE_DESKTOP || action > DISABLE_STARTUP) return 0;
    if (action == REFRESH_DESKTOP) update_link(exe, icon, action, L"\\WP Engine.lnk");
    return update_link(exe, icon, action,
                       action >= CHECK_STARTUP ? L"\\Atmos Wallpaper.lnk" : L"\\Atmos.lnk");
}

/* Classic editor entry point. */
API int shortcut(const WCHAR *exe) {
    return drift_link(exe, exe, CREATE_DESKTOP);
}

/* Briefly label every screen in physical pixels, even at mixed DPI. */
static LRESULT CALLBACK indicator(HWND window, UINT msg, WPARAM wp, LPARAM lp) {
    if (msg == WM_NCHITTEST) return HTTRANSPARENT;
    if (msg == WM_TIMER) {
        DestroyWindow(window);
        return 0;
    }
    if (msg == WM_PAINT) {
        PAINTSTRUCT paint;
        HDC dc = BeginPaint(window, &paint);
        RECT r;
        WCHAR text[12];
        GetClientRect(window, &r);
        GetWindowTextW(window, text, ARRAYSIZE(text));
        SetDCBrushColor(dc, RGB(17, 32, 34));
        FillRect(dc, &r, GetStockObject(DC_BRUSH));
        SetBkMode(dc, TRANSPARENT);
        SetTextColor(dc, RGB(111, 239, 211));
        HFONT font = CreateFontW(-78,0,0,0,FW_BOLD,0,0,0,DEFAULT_CHARSET,0,0,ANTIALIASED_QUALITY,
                                  DEFAULT_PITCH,L"Segoe UI");
        HGDIOBJ old = SelectObject(dc, font);
        DrawTextW(dc, text, -1, &r, DT_CENTER | DT_VCENTER | DT_SINGLELINE);
        SelectObject(dc, old);
        DeleteObject(font);
        EndPaint(window, &paint);
        return 0;
    }
    return DefWindowProcW(window, msg, wp, lp);
}

API void identify_display(const RECT *rect, int number) {
    WNDCLASSW wc = {0};
    wc.hInstance = GetModuleHandleW(NULL);
    wc.lpfnWndProc = indicator;
    wc.lpszClassName = L"AtmosMonitorNumber";
    if (!RegisterClassW(&wc) && GetLastError() != ERROR_CLASS_ALREADY_EXISTS) return;
    DPI_AWARENESS_CONTEXT before = SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    WCHAR text[12];
    _itow(number, text, 10);
    HWND window = CreateWindowExW(WS_EX_TOOLWINDOW | WS_EX_TOPMOST | WS_EX_NOACTIVATE,
        wc.lpszClassName, text, WS_POPUP, rect->left + 40, rect->top + 40, 154, 112,
        NULL, NULL, wc.hInstance, NULL);
    if (window) {
        if (SetTimer(window, 1, 2500, NULL)) ShowWindow(window, SW_SHOWNOACTIVATE);
        else DestroyWindow(window);
    }
    if (before) SetThreadDpiAwarenessContext(before);
}
