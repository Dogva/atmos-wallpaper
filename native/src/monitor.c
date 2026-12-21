#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <setupapi.h>

/* Read only the EDID of this exact monitor interface. A lookup by model or
 * by the order of devices would mix up two displays of the same make. */
int monitor_edid(const WCHAR *path, BYTE *base) {
    HDEVINFO set = SetupDiCreateDeviceInfoList(NULL, NULL);
    if (set == INVALID_HANDLE_VALUE) return 0;
    SP_DEVICE_INTERFACE_DATA iface = {sizeof(iface)};
    SP_DEVINFO_DATA device = {sizeof(device)};
    int ok = 0;
    if (SetupDiOpenDeviceInterfaceW(set, path, 0, &iface)) {
        /* A size-only query also returns the device that owns the interface. */
        DWORD needed;
        SetupDiGetDeviceInterfaceDetailW(set, &iface, NULL, 0, &needed, &device);
        if (GetLastError() == ERROR_INSUFFICIENT_BUFFER) {
            HKEY key = SetupDiOpenDevRegKey(set, &device, DICS_FLAG_GLOBAL, 0,
                                            DIREG_DEV, KEY_QUERY_VALUE);
            if (key != INVALID_HANDLE_VALUE) {
                BYTE edid[128 * 256]; /* base block and up to 255 extensions */
                DWORD size = sizeof(edid), type;
                if (RegQueryValueExW(key, L"EDID", NULL, &type, edid, &size) == ERROR_SUCCESS
                    && type == REG_BINARY && size >= 128) {
                    memcpy(base, edid, 128);
                    ok = 1;
                }
                RegCloseKey(key);
            }
        }
    }
    SetupDiDestroyDeviceInfoList(set);
    return ok;
}
