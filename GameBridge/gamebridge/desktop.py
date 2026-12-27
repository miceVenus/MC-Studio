"""Give a local Windows test client its own non-interactive desktop."""
from __future__ import annotations

import atexit
import ctypes as ct
import os
import subprocess
import uuid
from ctypes import wintypes as wt


def launch(java, cwd, argfile, env=None):
    import msvcrt

    class Start(ct.Structure):
        _fields_ = ([("cb", wt.DWORD), ("reserved", wt.LPWSTR), ("desktop", wt.LPWSTR), ("title", wt.LPWSTR)]
                    + [(n, wt.DWORD) for n in ("x", "y", "cx", "cy", "cols", "rows", "fill", "flags")]
                    + [("show", wt.WORD), ("size", wt.WORD), ("reserved2", wt.LPVOID),
                       ("stdin", wt.HANDLE), ("stdout", wt.HANDLE), ("stderr", wt.HANDLE)])

    class Process(ct.Structure):
        _fields_ = [("process",wt.HANDLE),("thread",wt.HANDLE),("pid",wt.DWORD),("tid",wt.DWORD)]

    user=ct.WinDLL("user32", use_last_error=True)
    kernel=ct.WinDLL("kernel32", use_last_error=True)
    user.CreateDesktopW.argtypes=[wt.LPCWSTR,wt.LPCWSTR,wt.LPVOID,wt.DWORD,wt.DWORD,wt.LPVOID]
    user.CreateDesktopW.restype=wt.HANDLE
    user.CloseDesktop.argtypes=[wt.HANDLE]
    kernel.CloseHandle.argtypes=[wt.HANDLE]
    kernel.CreateProcessW.argtypes=[wt.LPCWSTR,wt.LPWSTR,wt.LPVOID,wt.LPVOID,wt.BOOL,wt.DWORD,
                                    wt.LPVOID,wt.LPCWSTR,ct.POINTER(Start),ct.POINTER(Process)]
    kernel.CreateProcessW.restype=wt.BOOL
    unique = "GameBridge_" + uuid.uuid4().hex
    handle = user.CreateDesktopW(unique,None,None,0,0x01ff,None)
    if not handle:
        raise ct.WinError(ct.get_last_error())
    keep=False
    try:
        with open(os.devnull,"rb") as inp, (cwd / "stdout.log").open("wb") as out:
            start=Start()
            start.cb=ct.sizeof(Start)
            start.desktop=unique
            start.flags=0x101
            start.stdin=msvcrt.get_osfhandle(inp.fileno())
            start.stdout=start.stderr=msvcrt.get_osfhandle(out.fileno())
            os.set_handle_inheritable(start.stdin,True)
            os.set_handle_inheritable(start.stdout,True)
            process=Process()
            argv=ct.create_unicode_buffer(subprocess.list2cmdline([str(java),"@"+str(argfile)]))
            block=None
            if env is not None:
                values=sorted(env.items(),key=lambda item:item[0].casefold())
                block=ct.create_unicode_buffer("".join(f"{k}={v}\0" for k,v in values))
            if not kernel.CreateProcessW(str(java),argv,None,None,True,0x08000400,block,str(cwd),
                                         ct.byref(start),ct.byref(process)):
                raise ct.WinError(ct.get_last_error())
            kernel.CloseHandle(process.thread)
            # Windows attaches the Java process to its desktop asynchronously.
            # Closing the last handle here can end the process before main().
            atexit.register(user.CloseDesktop,handle)
            atexit.register(kernel.CloseHandle,process.process)
            keep=True
            return process.pid
    finally:
        if not keep:
            user.CloseDesktop(handle)
