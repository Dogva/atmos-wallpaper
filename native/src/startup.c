#define WIN32_LEAN_AND_MEAN
#define COBJMACROS
#include <windows.h>
#include <sddl.h>
#include <initguid.h>
#include <taskschd.h>

/* Scope both the task name and the logon trigger to the current user. */
int drift_user_sid(WCHAR *out, int capacity) {
    HANDLE token;
    if (!OpenProcessToken(GetCurrentProcess(), TOKEN_QUERY, &token)) return 0;
    struct { TOKEN_USER user; BYTE storage[SECURITY_MAX_SID_SIZE]; } info;
    DWORD size;
    BOOL ok = GetTokenInformation(token, TokenUser, &info, sizeof(info), &size);
    CloseHandle(token);
    LPWSTR sid = NULL;
    if (!ok || !ConvertSidToStringSidW(info.user.User.Sid, &sid)) return 0;
    int len = lstrlenW(sid);
    if (len < capacity) lstrcpyW(out, sid);
    LocalFree(sid);
    return len < capacity ? len : 0;
}

/* Query returns the scheduler's XML as a BSTR. For deletion, compare that
 * exact snapshot again so a replaced or edited task is never removed. */
HRESULT drift_task(const WCHAR *name, const WCHAR *create, const WCHAR *remove, BSTR *found) {
    HRESULT init = CoInitializeEx(NULL, COINIT_APARTMENTTHREADED);
    if (FAILED(init) && init != RPC_E_CHANGED_MODE) return init;
    ITaskService *service = NULL;
    ITaskFolder *folder = NULL;
    IRegisteredTask *task = NULL;
    VARIANT empty = {0};
    BSTR root = SysAllocString(L"\\"), id = SysAllocString(name), xml = NULL;
    HRESULT hr = E_OUTOFMEMORY;
    if (!root || !id) goto done;
    hr = CoCreateInstance(&CLSID_TaskScheduler, NULL, CLSCTX_INPROC_SERVER,
                          &IID_ITaskService, (void **)&service);
    if (FAILED(hr)) goto done;
    hr = ITaskService_Connect(service, empty, empty, empty, empty);
    if (FAILED(hr)) goto done;
    hr = ITaskService_GetFolder(service, root, &folder);
    if (FAILED(hr)) goto done;
    if (create) {
        xml = SysAllocString(create);
        if (!xml) { hr = E_OUTOFMEMORY; goto done; }
        hr = ITaskFolder_RegisterTask(folder, id, xml, TASK_CREATE, empty, empty,
                                      TASK_LOGON_INTERACTIVE_TOKEN, empty, &task);
        /* Return the definition from the new registration, not our input. */
        if (SUCCEEDED(hr) && task) hr = IRegisteredTask_get_Xml(task, found);
    } else {
        hr = ITaskFolder_GetTask(folder, id, &task);
        if (hr == HRESULT_FROM_WIN32(ERROR_FILE_NOT_FOUND)) { hr = S_FALSE; goto done; }
        if (FAILED(hr)) goto done;
        hr = IRegisteredTask_get_Xml(task, &xml);
        if (FAILED(hr)) goto done;
        if (!xml) { hr = E_FAIL; goto done; }
        if (remove) {
            hr = wcscmp(remove, xml) ? HRESULT_FROM_WIN32(ERROR_REVISION_MISMATCH)
                                    : ITaskFolder_DeleteTask(folder, id, 0);
        } else {
            *found = xml;
            xml = NULL;
        }
    }
done:
    SysFreeString(xml);
    SysFreeString(root);
    SysFreeString(id);
    if (task) IRegisteredTask_Release(task);
    if (folder) ITaskFolder_Release(folder);
    if (service) ITaskService_Release(service);
    if (SUCCEEDED(init)) CoUninitialize();
    return hr;
}
