"""
Windows Job Objects: a group of processes that Windows kills together.

Every process started by a process in a job joins that job too. With "kill on close",
Windows kills the whole group as soon as the last handle to the job is closed, which
also happens when the process holding it dies, however it dies. That is how
Corruption Studio guarantees no Minecraft is ever left running on its own:

  * the window puts each worker in a job of its own (Job), and can end the worker and
    its game together with terminate();
  * the worker puts itself in a job too (contain_self), so if the worker is killed in
    any way, Windows ends its game with it.
"""
import ctypes
from ctypes import wintypes

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
_k32.CreateJobObjectW.restype = wintypes.HANDLE
_k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
_k32.SetInformationJobObject.restype = wintypes.BOOL
_k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
_k32.AssignProcessToJobObject.restype = wintypes.BOOL
_k32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
_k32.TerminateJobObject.restype = wintypes.BOOL
_k32.CloseHandle.argtypes = [wintypes.HANDLE]
_k32.CloseHandle.restype = wintypes.BOOL
_k32.GetCurrentProcess.restype = wintypes.HANDLE

_EXTENDED_LIMIT_INFORMATION = 9
_KILL_ON_JOB_CLOSE = 0x2000


class _IO_COUNTERS(ctypes.Structure):
    _fields_ = [(n, ctypes.c_ulonglong) for n in (
        "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
        "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]


class _BASIC_LIMITS(ctypes.Structure):
    _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD)]


class _EXTENDED_LIMITS(ctypes.Structure):
    _fields_ = [("BasicLimitInformation", _BASIC_LIMITS), ("IoInfo", _IO_COUNTERS),
                ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]


class Job:
    """A kill-on-close job. Raises OSError if Windows refuses to make one."""

    def __init__(self):
        self.handle = _k32.CreateJobObjectW(None, None)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        info = _EXTENDED_LIMITS()
        info.BasicLimitInformation.LimitFlags = _KILL_ON_JOB_CLOSE
        if not _k32.SetInformationJobObject(self.handle, _EXTENDED_LIMIT_INFORMATION,
                                            ctypes.byref(info), ctypes.sizeof(info)):
            err = ctypes.get_last_error()
            self.close()
            raise ctypes.WinError(err)

    def assign(self, process_handle):
        """process_handle: a raw handle, e.g. int(popen._handle)."""
        if not _k32.AssignProcessToJobObject(self.handle, wintypes.HANDLE(int(process_handle))):
            raise ctypes.WinError(ctypes.get_last_error())

    def terminate(self, exit_code=1):
        """End every process in the job right now."""
        if self.handle:
            _k32.TerminateJobObject(self.handle, exit_code)

    def close(self):
        """Close the job; with kill-on-close this ends anything still in it."""
        if self.handle:
            _k32.CloseHandle(self.handle)
            self.handle = None


_own_job = None


def contain_self():
    """Put the calling process in a kill-on-close job that only it holds, so everything
    it starts dies with it. Returns None on success, or the reason it failed."""
    global _own_job
    if _own_job is not None:
        return None
    try:
        job = Job()
        job.assign(_k32.GetCurrentProcess())
    except OSError as e:
        return str(e)
    _own_job = job          # never closed: the handle closes when this process ends
    return None
