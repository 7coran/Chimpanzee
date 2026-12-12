// Reel Studio launcher: runs first-time setup if needed, then starts the app without a console.
#include <windows.h>
#include <shlobj.h>
#include <stdio.h>
#include <string.h>
#include <wchar.h>

#define BIG 2048

static void msg(const wchar_t *m) { MessageBoxW(NULL, m, L"Reel Studio", MB_OK | MB_ICONERROR); }

static BOOL read_small(const wchar_t *path, char *buf, int n) {
    HANDLE h = CreateFileW(path, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, 0, NULL);
    if (h == INVALID_HANDLE_VALUE) return FALSE;
    DWORD got = 0;
    ReadFile(h, buf, n - 1, &got, NULL);
    CloseHandle(h);
    buf[got] = 0;
    while (got > 0 && (buf[got - 1] == '\r' || buf[got - 1] == '\n' || buf[got - 1] == ' ')) buf[--got] = 0;
    return TRUE;
}

static BOOL exists(const wchar_t *p) { return GetFileAttributesW(p) != INVALID_FILE_ATTRIBUTES; }

int WINAPI wWinMain(HINSTANCE hi, HINSTANCE hp, PWSTR args, int show) {
    wchar_t dir[BIG], app[BIG], local[MAX_PATH], core[BIG], pyw[BIG], marker[BIG], want[BIG], cmd[BIG * 2];
    GetModuleFileNameW(NULL, dir, BIG);
    wchar_t *slash = wcsrchr(dir, L'\\');
    if (slash) *slash = 0;
    swprintf(app, BIG, L"%ls\\app", dir);
    if (!exists(app)) {
        msg(L"The 'app' folder is missing. Extract the whole zip, then run Reel Studio.exe from that folder.");
        return 1;
    }
    if (FAILED(SHGetFolderPathW(NULL, CSIDL_LOCAL_APPDATA, NULL, 0, local))) {
        msg(L"Couldn't find your AppData folder.");
        return 1;
    }
    swprintf(core, BIG, L"%ls\\Reel Studio\\core", local);
    swprintf(pyw, BIG, L"%ls\\Scripts\\pythonw.exe", core);
    swprintf(marker, BIG, L"%ls\\reelstudio-core.txt", core);
    swprintf(want, BIG, L"%ls\\core-version.txt", app);
    char have_v[256] = {0}, want_v[256] = {0};
    BOOL ready = exists(pyw) && read_small(marker, have_v, 256) && read_small(want, want_v, 256) &&
                 strcmp(have_v, want_v) == 0;
    if (!ready) {
        swprintf(cmd, BIG * 2, L"cmd.exe /c \"\"%ls\\setup.bat\"\"", app);
        STARTUPINFOW si = {sizeof(si)};
        PROCESS_INFORMATION pi;
        if (!CreateProcessW(NULL, cmd, NULL, NULL, FALSE, CREATE_NEW_CONSOLE, NULL, app, &si, &pi)) {
            msg(L"Couldn't start the first-time setup.");
            return 1;
        }
        WaitForSingleObject(pi.hProcess, INFINITE);
        DWORD code = 1;
        GetExitCodeProcess(pi.hProcess, &code);
        CloseHandle(pi.hProcess);
        CloseHandle(pi.hThread);
        if (code != 0 || !exists(pyw)) return 1;  // setup.bat already explained what went wrong
    }
    swprintf(cmd, BIG * 2, L"\"%ls\" \"%ls\\run.pyw\"", pyw, app);
    STARTUPINFOW si2 = {sizeof(si2)};
    PROCESS_INFORMATION pi2;
    if (!CreateProcessW(pyw, cmd, NULL, NULL, FALSE, 0, NULL, app, &si2, &pi2)) {
        msg(L"Couldn't start Reel Studio. Try 'Troubleshoot (console).bat' to see what's wrong.");
        return 1;
    }
    CloseHandle(pi2.hProcess);
    CloseHandle(pi2.hThread);
    return 0;
}
