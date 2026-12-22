/* The player owns the notification icon. The editor can release its previews
 * and exit on Close, and playback continues while the tray menu is open. */
#define WIN32_LEAN_AND_MEAN
#define UNICODE
#include <windows.h>
#include <shellapi.h>
#include <wtsapi32.h>

#define API __declspec(dllexport)
#define TRAY_EVENT (WM_APP + 10)
enum { OPEN = 1, PAUSE_ALL, RESUME_ALL, QUIT };
static const WCHAR editor_tag[] = L"Atmos.Editor.Window";
static volatile LONG command, paused, suspended;
static PVOID volatile tray_window;
static HPOWERNOTIFY display_notification;
enum { LOCKED = 1, SCREEN_OFF = 2 };
static NOTIFYICONDATAW icon;
static UINT taskbar_created;
static const WCHAR *executable;

static BOOL CALLBACK find_editor(HWND window, LPARAM param) {
    DWORD pid = 0;
    GetWindowThreadProcessId(window, &pid);
    if (param == 0) {
        WCHAR title[32];
        /* Studio's first frame can run before Windows shows the window.
           Mark it now so a concurrent update launch can find it immediately. */
        if (pid != GetCurrentProcessId()) return TRUE;
        GetWindowTextW(window, title, ARRAYSIZE(title));
        if (lstrcmpW(title, L"Atmos")) return TRUE;
        SetPropW(window, editor_tag, (HANDLE)(ULONG_PTR)pid);
    } else {
        if ((DWORD)(ULONG_PTR)GetPropW(window, editor_tag) != pid) return TRUE;
        *(HWND *)param = window;
    }
    return FALSE;
}

API void mark_editor(void) {
    EnumWindows(find_editor, 0);
}

static HWND current_editor(void) {
    HWND editor = NULL;
    EnumWindows(find_editor, (LPARAM)&editor);
    return editor;
}

API int focus_editor(void) {
    HWND editor = current_editor();
    if (!editor) return 0;
    if (IsIconic(editor)) ShowWindowAsync(editor, SW_RESTORE);
    SetForegroundWindow(GetLastActivePopup(editor));
    return 1;
}

static void action(int choice) {
    if (!choice) return;
    if (choice == OPEN) {
        if (focus_editor()) return;
        static ULONGLONG last_open;
        ULONGLONG now = GetTickCount64();
        if (!last_open || now - last_open > 2000) {
            last_open = now;
            ShellExecuteW(NULL, L"open", executable, NULL, NULL, SW_SHOWNORMAL);
        }
        return;
    }
    if (choice == QUIT) {
        HWND editor = current_editor();
        if (editor) PostMessageW(editor, WM_CLOSE, 0, 0);
    }
    InterlockedExchange(&command, choice);
}

static void menu(HWND owner) {
    HMENU popup = CreatePopupMenu();
    if (!popup) return;
    AppendMenuW(popup, MF_STRING, OPEN, L"Open Atmos");
    SetMenuDefaultItem(popup, OPEN, FALSE);
    AppendMenuW(popup, MF_SEPARATOR, 0, NULL);
    if (paused) AppendMenuW(popup, MF_STRING, RESUME_ALL, L"Resume wallpapers");
    else AppendMenuW(popup, MF_STRING, PAUSE_ALL, L"Pause wallpapers");
    AppendMenuW(popup, MF_STRING, QUIT, L"Quit Atmos");
    POINT point;
    GetCursorPos(&point);
    SetForegroundWindow(owner);
    int selected = TrackPopupMenu(popup, TPM_RIGHTBUTTON | TPM_RETURNCMD | TPM_NONOTIFY,
                                  point.x, point.y, 0, owner, NULL);
    DestroyMenu(popup);
    PostMessageW(owner, WM_NULL, 0, 0);
    action(selected);
}

static LRESULT CALLBACK handle_tray(HWND window, UINT msg, WPARAM wp, LPARAM lp) {
    if (taskbar_created && msg == taskbar_created) {
        Shell_NotifyIconW(NIM_ADD, &icon);
        return 0;
    }
    switch (msg) {
        case TRAY_EVENT:
            if (lp == WM_LBUTTONUP || lp == NIN_SELECT || lp == NIN_KEYSELECT) action(OPEN);
            if (lp == WM_RBUTTONUP || lp == WM_CONTEXTMENU) menu(window);
            return 0;
        case WM_WTSSESSION_CHANGE:
            if (wp == WTS_SESSION_LOCK) InterlockedOr(&suspended, LOCKED);
            if (wp == WTS_SESSION_UNLOCK) InterlockedAnd(&suspended, ~LOCKED);
            return 0;
        case WM_POWERBROADCAST:
            if (wp == PBT_POWERSETTINGCHANGE && lp) {
                POWERBROADCAST_SETTING *setting = (POWERBROADCAST_SETTING *)lp;
                if (IsEqualGUID(&setting->PowerSetting, &GUID_SESSION_DISPLAY_STATUS)
                        && setting->DataLength == sizeof(DWORD)) {
                    DWORD state;
                    memcpy(&state, setting->Data, sizeof(state));
                    if (state == PowerMonitorOff) InterlockedOr(&suspended, SCREEN_OFF);
                    else InterlockedAnd(&suspended, ~SCREEN_OFF);
                }
            }
            return TRUE;
        case WM_CLOSE:
            EndMenu();
            DestroyWindow(window);
            return 0;
        case WM_DESTROY:
            InterlockedExchangePointer(&tray_window, NULL);
            if (display_notification) UnregisterPowerSettingNotification(display_notification);
            WTSUnRegisterSessionNotification(window);
            Shell_NotifyIconW(NIM_DELETE, &icon);
            PostQuitMessage(0);
            return 0;
    }
    return DefWindowProcW(window, msg, wp, lp);
}

/* Called on a dedicated thread with its own Win32 message queue. */
API int tray_main(const WCHAR *path) {
    executable = path;
    WNDCLASSW wc = {0};
    wc.lpfnWndProc = handle_tray;
    wc.lpszClassName = L"AtmosPlaybackTray";
    wc.hInstance = GetModuleHandleW(NULL);
    if (!RegisterClassW(&wc)) return 0;
    taskbar_created = RegisterWindowMessageW(L"TaskbarCreated");
    HWND owner = CreateWindowExW(WS_EX_TOOLWINDOW, wc.lpszClassName, L"Atmos playback",
        WS_POPUP, 0,0,0,0,NULL,NULL,wc.hInstance,NULL);
    if (!owner) return 0;
    icon.cbSize = sizeof(icon);
    icon.hWnd = owner;
    icon.uID = 1;
    icon.uFlags = NIF_ICON | NIF_MESSAGE | NIF_TIP;
    icon.uCallbackMessage = TRAY_EVENT;
    HICON small = NULL;
    ExtractIconExW(path, 0, NULL, &small, 1);
    icon.hIcon = small ? small : LoadIconW(NULL, IDI_APPLICATION);
    lstrcpyW(icon.szTip, L"Atmos - Live wallpapers");
    BOOL added = Shell_NotifyIconW(NIM_ADD, &icon);
    WTSRegisterSessionNotification(owner, NOTIFY_FOR_THIS_SESSION);
    display_notification = RegisterPowerSettingNotification(
        owner, &GUID_SESSION_DISPLAY_STATUS, DEVICE_NOTIFY_WINDOW_HANDLE);
    InterlockedExchangePointer(&tray_window, owner);
    MSG msg;
    while (GetMessageW(&msg, NULL, 0, 0) > 0) {
        TranslateMessage(&msg);
        DispatchMessageW(&msg);
    }
    if (small) DestroyIcon(small);
    return added;
}

API int tray_command(int is_paused) {
    InterlockedExchange(&paused, is_paused);
    return InterlockedExchange(&command, 0);
}

API void tray_stop(void) {
    HWND owner = InterlockedCompareExchangePointer(&tray_window, NULL, NULL);
    if (owner) PostMessageW(owner, WM_CLOSE, 0, 0);
}

API int display_suspended(void) {
    return InterlockedCompareExchange(&suspended, 0, 0) != 0;
}

API int on_battery(void) {
    SYSTEM_POWER_STATUS power;
    return GetSystemPowerStatus(&power) && power.ACLineStatus == 0;
}
