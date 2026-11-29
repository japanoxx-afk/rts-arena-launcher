"""Detach long-lived children from PyInstaller's temporary extraction directory."""
import ctypes
import os
import subprocess
import sys
import threading

_launch_lock = threading.Lock()


def independent_environment(environment=None):
    env = dict(os.environ if environment is None else environment)
    env['PYINSTALLER_RESET_ENVIRONMENT'] = '1'
    return env


def independent_popen(args, **kwargs):
    kwargs['env'] = independent_environment(kwargs.get('env'))
    return subprocess.Popen(args, **kwargs)


def external_popen(args, **kwargs):
    # Windows children inherit SetDllDirectory, which PyInstaller points into
    # _MEIPASS. Reset it for CreateProcess and restore the exact previous value.
    if os.name != 'nt' or not getattr(sys, 'frozen', False):
        return subprocess.Popen(args, **kwargs)
    with _launch_lock:
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.GetDllDirectoryW.argtypes = [ctypes.c_uint32, ctypes.c_wchar_p]
        kernel.SetDllDirectoryW.argtypes = [ctypes.c_wchar_p]
        buffer = ctypes.create_unicode_buffer(32768)
        length = kernel.GetDllDirectoryW(len(buffer), buffer)
        if length >= len(buffer):
            raise OSError('DLL 검색 경로를 읽을 수 없습니다.')
        if not kernel.SetDllDirectoryW(None):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            return subprocess.Popen(args, **kwargs)
        finally:
            kernel.SetDllDirectoryW(buffer.value if length else None)
