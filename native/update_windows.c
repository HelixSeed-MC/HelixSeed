// Run from the temporary sibling of the installation so no app files stay locked.
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <wchar.h>

static int move_folder(const wchar_t *from, const wchar_t *to) {
    for (int i = 0; i < 60; ++i) {
        if (MoveFileW(from, to)) return 1;
        Sleep(250); // Allow the scanner and Electron subprocesses to exit.
    }
    return 0;
}

static int launch(const wchar_t *exe, const wchar_t *dir) {
    STARTUPINFOW startup = { .cb = sizeof(startup) };
    PROCESS_INFORMATION process;
    if (!CreateProcessW(exe, NULL, NULL, NULL, FALSE, 0, NULL, dir, &startup, &process))
        return 0;
    CloseHandle(process.hThread);
    DWORD code = 0;
    if (WaitForSingleObject(process.hProcess, 5000) == WAIT_OBJECT_0)
        GetExitCodeProcess(process.hProcess, &code);
    CloseHandle(process.hProcess);
    return code == 0;
}

int wmain(int argc, wchar_t **argv) {
    if (argc != 4) return 1;
    const wchar_t *install = argv[2], *stage = argv[3];
    HANDLE parent = OpenProcess(SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION,
                                FALSE, wcstoul(argv[1], NULL, 10));
    wchar_t current[32768], exe[32768];
    DWORD size = ARRAYSIZE(current);
    if (!parent || wcslen(install) + 16 >= ARRAYSIZE(exe) ||
        !QueryFullProcessImageNameW(parent, 0, current, &size)) return 1;
    wcscpy(exe, install);
    wcscat(exe, L"\\HelixSeed.exe");
    if (_wcsicmp(current, exe) != 0 || GetFileAttributesW(stage) == INVALID_FILE_ATTRIBUTES)
        return 1;

    DWORD written;
    if (!WriteFile(GetStdHandle(STD_OUTPUT_HANDLE), "READY", 5, &written, NULL) ||
        written != 5 || WaitForSingleObject(parent, 60000) != WAIT_OBJECT_0) return 1;
    CloseHandle(parent);

    // Keep the entire old installation, including any files saved beside the app.
    if (move_folder(install, L"previous")) {
        if (move_folder(stage, install)) {
            if (launch(exe, install)) return 0;
            if (!move_folder(install, stage)) goto recovery;
        }
        if (!move_folder(L"previous", install)) goto recovery;
    }
    if (launch(exe, install)) {
        MessageBoxW(NULL, L"Could not apply the update. The previous version has been reopened.",
                    L"HelixSeed", MB_ICONWARNING);
        return 1;
    }
recovery:
    MessageBoxW(NULL, L"Could not restart HelixSeed. Check the previous folder in the update directory.",
                L"HelixSeed", MB_ICONERROR);
    return 1;
}
