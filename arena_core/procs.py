"""실행 중인 프로세스 확인 — Windows API 를 직접 부른다 (Toolhelp 스냅샷).

개별 런처 코드는 '게임이 켜져 있나' 를 볼 때마다 숨긴 PowerShell·tasklist 를 띄웠다
(`powershell -Command Get-CimInstance Win32_Process …`). 백신은 서명 없는 프로그램이 숨긴 PowerShell 로
프로세스 목록을 읽는 것을 악성 행위로 의심하므로, 통합런처는 그 확인을 이 모듈로 대신한다 (다른 프로그램을 띄우지 않는다).
"""
import ctypes
import os
from ctypes import wintypes

TH32CS_SNAPPROCESS = 0x00000002
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
WINDOWS = os.name == "nt"


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD), ("szExeFile", wintypes.WCHAR * 260)]


def _snapshot() -> list:
    """[(pid, 실행 파일 이름)]"""
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    k32.Process32FirstW.argtypes = k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snap or snap == wintypes.HANDLE(-1).value:
        raise OSError(ctypes.get_last_error(), "프로세스 목록을 읽을 수 없습니다")
    out = []
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(entry)
        more = k32.Process32FirstW(snap, ctypes.byref(entry))
        while more:
            out.append((int(entry.th32ProcessID), entry.szExeFile))
            more = k32.Process32NextW(snap, ctypes.byref(entry))
    finally:
        k32.CloseHandle(snap)
    return out


def _path(pid: int) -> str:
    """실행 파일 전체 경로 (권한이 없어 못 읽으면 빈 값)."""
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                               ctypes.POINTER(wintypes.DWORD)]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(32768)
        size = wintypes.DWORD(len(buf))
        return buf.value if k32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)) else ""
    finally:
        k32.CloseHandle(handle)


def running(names, lister=None) -> list:
    """이름(대소문자 무시)이 names 에 있는 프로세스 [(pid, 이름)]. Windows 가 아니면 빈 목록."""
    if lister is None:
        if not WINDOWS:
            return []
        lister = _snapshot
    want = {n.lower() for n in names}
    return [(pid, name) for pid, name in lister() if name.lower() in want]


def running_in(names, folder, lister=None, path_of=None) -> list:
    """그 폴더의 실행 파일로 떠 있는 프로세스 (경로를 못 읽은 것도 포함 — 원본 PowerShell 확인과 같은 기준)."""
    path_of = path_of or _path
    want = os.path.normcase(os.path.abspath(str(folder)))
    out = []
    for pid, name in running(names, lister):
        path = path_of(pid)
        if not path or os.path.normcase(os.path.dirname(os.path.abspath(path))) == want:
            out.append((pid, name))
    return out


def terminate(pid: int, wait_ms: int = 3000) -> bool:
    """프로세스 하나를 끝낸다 (사용자가 '끝내고 시작' 을 고른, 남아 있는 게임 프로세스용 — taskkill 을 띄우지 않고 Windows API 로).
    끝났으면 True."""
    if not WINDOWS:
        return False
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = k32.OpenProcess(0x0001 | 0x00100000, False, int(pid))         # PROCESS_TERMINATE | SYNCHRONIZE
    if not handle:
        return False
    try:
        if not k32.TerminateProcess(handle, 1):
            return False
        return k32.WaitForSingleObject(handle, wait_ms) == 0
    finally:
        k32.CloseHandle(handle)
