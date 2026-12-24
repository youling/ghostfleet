"""Windows Job Object for one stdin-gated child. No process lookup on recovery."""
import ctypes as c
from ctypes import wintypes as w
import time

kernel = c.WinDLL("kernel32", use_last_error=True)


def api(name, *args, returns=w.BOOL):
    fn = getattr(kernel, name)
    fn.argtypes, fn.restype = args, returns
    return fn


create = api("CreateJobObjectW", w.LPVOID, w.LPCWSTR, returns=w.HANDLE)
configure = api("SetInformationJobObject", w.HANDLE, c.c_int, w.LPVOID, w.DWORD)
assign = api("AssignProcessToJobObject", w.HANDLE, w.HANDLE)
query = api("QueryInformationJobObject", w.HANDLE, c.c_int, w.LPVOID, w.DWORD, w.LPVOID)
terminate = api("TerminateJobObject", w.HANDLE, w.UINT)
close = api("CloseHandle", w.HANDLE)


class ExtendedLimits(c.Structure):
    # JOBOBJECT_EXTENDED_LIMIT_INFORMATION, Windows x64.
    _fields_ = [("times", c.c_int64 * 2), ("flags", w.DWORD), ("padding", w.DWORD),
                ("remaining_basic", c.c_uint64 * 5), ("io", c.c_uint64 * 6),
                ("memory", c.c_uint64 * 4)]


class Accounting(c.Structure):
    _fields_ = [("times", c.c_int64 * 4), ("faults", w.DWORD), ("total", w.DWORD),
                ("active", w.DWORD), ("terminated", w.DWORD)]


def check(ok):
    if not ok:
        raise c.WinError(c.get_last_error())


class Tree:
    def __enter__(self):
        if c.sizeof(c.c_void_p) != 8:
            raise RuntimeError("Windows x64 required")
        self.handle = create(None, None)
        check(self.handle)
        limits = ExtendedLimits(flags=0x2000)  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not configure(self.handle, 9, c.byref(limits), c.sizeof(limits)):
            error = c.WinError(c.get_last_error())
            close(self.handle)
            raise error
        return self

    def attach(self, child):
        # CPython owns the original process handle. Never reopen a recycled PID.
        check(assign(self.handle, int(child._handle)))

    def active(self):
        info = Accounting()
        check(query(self.handle, 1, c.byref(info), c.sizeof(info), None))
        return info.active

    def stop(self):
        check(terminate(self.handle, 125))
        limit = time.monotonic() + 5
        while self.active():
            if time.monotonic() >= limit:
                raise TimeoutError("tree not confirmed empty")
            time.sleep(0.025)

    def __exit__(self, *args):
        close(self.handle)
