"""Process lifetime helpers for Vishnu root: nothing outlives the launcher (stdlib only; Windows, macOS, Linux).

* :func:`kill_on_exit` puts this process in a Windows job object with KILL_ON_JOB_CLOSE. Every child (and
  grandchild, e.g. the real python behind a .venv shim) joins the job, so when Vishnu ends for any reason,
  including a closed console or a hard kill, Windows kills the whole tree. macOS and Linux have no job objects:
  there every worker watches its parent (:func:`parent_gone`) and stops when Vishnu disappears.
* :func:`kill_tree` kills a process and all its descendants (``taskkill /T /F`` on Windows; ``ps`` tree walk
  plus process groups on macOS / Linux).
* :func:`port_owner` / :func:`busy_ports` name the PID holding a loopback port before the stack binds it.
* :func:`write_stackfile` / :func:`stop_stack` back ``python -m sanjeevani stop``.
"""
from __future__ import annotations

import json
import os
import re
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

from . import contract as C

IS_WIN = os.name == "nt"
_NO_WINDOW = 0x08000000 if IS_WIN else 0  # CREATE_NO_WINDOW for helper commands
_job_handle = None


def kill_on_exit() -> bool:
    """Make every process started from here die with this one. Returns True when active."""
    global _job_handle
    if _job_handle is not None:
        return True
    if not IS_WIN:
        return False
    import ctypes
    from ctypes import wintypes

    class IO_COUNTERS(ctypes.Structure):
        _fields_ = [(n, ctypes.c_ulonglong) for n in ("ReadOperationCount", "WriteOperationCount",
                                                      "OtherOperationCount", "ReadTransferCount",
                                                      "WriteTransferCount", "OtherTransferCount")]

    class BASIC(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]

    class EXTENDED(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", BASIC), ("IoInfo", IO_COUNTERS),
                    ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateJobObjectW.restype = wintypes.HANDLE
    k32.CreateJobObjectW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
    k32.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
    k32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    k32.GetCurrentProcess.restype = wintypes.HANDLE
    job = k32.CreateJobObjectW(None, None)  # handle is not inheritable: only this process holds it
    if not job:
        return False
    info = EXTENDED()
    info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    ok = k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))  # ExtendedLimitInformation
    ok = ok and k32.AssignProcessToJobObject(job, k32.GetCurrentProcess())
    if not ok:
        k32.CloseHandle(job)
        return False
    _job_handle = job
    return True


def popen_flags() -> dict:
    """Popen kwargs for a supervised child: its own group so a console Ctrl+C reaches only Vishnu."""
    if IS_WIN:
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


def alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if IS_WIN:
        import ctypes
        k32 = ctypes.WinDLL("kernel32")
        h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        k32.GetExitCodeProcess(h, ctypes.byref(code))
        k32.CloseHandle(h)
        return code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


SUPERVISOR_ENV = "SANJEEVANI_SUPERVISOR_PID"


def parent_gone() -> bool:
    """POSIX only: True when the Vishnu that started this worker has died (the worker was re-parented).

    Windows needs no check: the job object from :func:`kill_on_exit` already kills orphans.
    """
    want = os.environ.get(SUPERVISOR_ENV, "")
    if IS_WIN or not want.isdigit():
        return False
    # ppid alone is not enough: an interpreter shim (pyenv, framework Python, a wrapper script) sits between
    # Vishnu and the worker, so the direct parent differs even while Vishnu is healthy.
    return os.getppid() != int(want) and not alive(int(want))


def _ppid_table() -> dict[int, int]:
    """pid -> parent pid for every process (POSIX ``ps``, works on macOS and Linux)."""
    try:
        out = subprocess.run(["ps", "-A", "-o", "pid=", "-o", "ppid="], capture_output=True, text=True,
                             timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        return {}
    table = {}
    for line in out.splitlines():
        f = line.split()
        if len(f) == 2 and f[0].isdigit() and f[1].isdigit():
            table[int(f[0])] = int(f[1])
    return table


def descendants(pid: int) -> list[int]:
    """Every live descendant of ``pid`` (POSIX), children before grandchildren."""
    kids: dict[int, list[int]] = {}
    for p, pp in _ppid_table().items():
        kids.setdefault(pp, []).append(p)
    out, todo = [], list(kids.get(pid, []))
    while todo:
        p = todo.pop(0)
        if p not in out and p != pid:
            out.append(p)
            todo.extend(kids.get(p, []))
    return out


def _sigkill(pid: int) -> None:
    try:
        os.kill(pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def kill_tree(pid: int) -> None:
    """Kill ``pid`` and every descendant, without waiting for them to shut down cleanly."""
    if not alive(pid):
        return
    if IS_WIN:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True,
                       creationflags=_NO_WINDOW)
        return
    own_group = os.getpgrp()
    for _ in range(3):  # a dying parent may still fork: walk again until nothing is left
        tree = [pid] + descendants(pid)
        groups = set()
        for p in tree:
            try:
                g = os.getpgid(p)
            except (ProcessLookupError, PermissionError):
                continue
            # Only whole groups a process of this tree leads (children started with start_new_session):
            # never the group of the shell or of this process.
            if g == p and g != own_group:
                groups.add(g)
        for g in groups:
            try:
                os.killpg(g, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
        for p in tree:
            _sigkill(p)
        if not any(alive(p) and not _zombie(p) for p in descendants(pid)):
            break


def _zombie(pid: int) -> bool:
    try:
        out = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True,
                             timeout=5).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return False
    return out.startswith("Z") or not out


def ask_stop(popen: subprocess.Popen) -> None:
    """Ask a supervised child (started with :func:`popen_flags`) to stop cleanly."""
    try:
        if IS_WIN:
            popen.send_signal(signal.CTRL_BREAK_EVENT)
        else:
            os.killpg(popen.pid, signal.SIGTERM)
    except (OSError, ValueError):
        pass


# --------------------------------------------------------------------------- ports
def port_free(port: int, host: str = C.HOST) -> bool:
    """True when ``host:port`` can be bound the way zmq and http.server bind it.

    On macOS / Linux both set SO_REUSEADDR (so a port in TIME_WAIT after a stop is free again); on Windows
    SO_REUSEADDR would let two listeners share a port, so neither sets it there and neither do we.
    """
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if not IS_WIN:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind((host, port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def port_owner(port: int) -> int | None:
    """PID listening on TCP ``port`` (any local address), or None if unknown."""
    try:
        if IS_WIN:
            out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True,
                                 creationflags=_NO_WINDOW).stdout
            for line in out.splitlines():
                f = line.split()
                if len(f) >= 5 and f[3] == "LISTENING" and f[1].rsplit(":", 1)[-1] == str(port):
                    return int(f[4])
        else:
            out = subprocess.run(["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-t"], capture_output=True,
                                 text=True).stdout.split()
            return int(out[0]) if out else None
    except (OSError, ValueError):
        pass
    return None


def describe(pid: int) -> str:
    """Short 'PID 1234 (python.exe ...)' label for error messages."""
    cmd = cmdlines([pid]).get(pid, "")
    return f"PID {pid}" + (f" ({cmd[:160]})" if cmd else "")


def busy_ports(ports: list[int]) -> list[tuple[int, int | None]]:
    return [(p, port_owner(p)) for p in ports if not port_free(p)]


def stack_ports(port_base: int = C.PORT_BASE, web_port: int | None = None) -> list[int]:
    ports = [port_base + i for i in range(4)]
    return ports + ([web_port] if web_port else [])


# --------------------------------------------------------------------------- process listing
def cmdlines(pids: list[int] | None = None) -> dict[int, str]:
    """Command lines of python processes (or of ``pids``). Best effort: {} if the OS will not say."""
    if IS_WIN:
        flt = " or ".join(f"ProcessId={p}" for p in pids) if pids else "Name like 'python%'"
        ps = (f"Get-CimInstance Win32_Process -Filter \"{flt}\" | "
              "Select-Object ProcessId,ParentProcessId,CommandLine | ConvertTo-Json -Compress")
        try:
            out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                                 capture_output=True, text=True, timeout=30, creationflags=_NO_WINDOW).stdout
            rows = json.loads(out) if out.strip() else []
        except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
            return {}
        rows = [rows] if isinstance(rows, dict) else rows
        return {int(r["ProcessId"]): r.get("CommandLine") or "" for r in rows}
    out: dict[int, str] = {}
    if not Path("/proc/self/cmdline").exists():  # macOS (and BSDs): no procfs, ask ps
        try:
            res = subprocess.run(["ps", "-A", "-ww", "-o", "pid=", "-o", "command="], capture_output=True,
                                 text=True, timeout=30, errors="replace").stdout
        except (OSError, subprocess.TimeoutExpired):
            return {}
        for line in res.splitlines():
            f = line.strip().split(None, 1)
            if not f or not f[0].isdigit():
                continue
            pid = int(f[0])
            if pids and pid not in pids:
                continue
            out[pid] = f[1].strip() if len(f) > 1 else ""
        return out
    for d in Path("/proc").glob("[0-9]*"):
        pid = int(d.name)
        if pids and pid not in pids:
            continue
        try:
            out[pid] = (d / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace").strip()
        except OSError:
            pass
    return out


_STACK_RE = re.compile(r"(?:^|\s)-m\s+sanjeevani(?:\.[\w.]+)?(?:\s|$)")
_STOP_RE = re.compile(r"(?:^|\s)-m\s+sanjeevani\s+stop(?:\s|$)")


def is_stack_process(cmd: str) -> bool:
    """True for ``python -m sanjeevani[.module] ...`` (a launcher or a worker), not for ``... sanjeevani stop``."""
    return bool(_STACK_RE.search(cmd)) and not _STOP_RE.search(cmd)


# --------------------------------------------------------------------------- stack file
def data_root() -> Path:
    return Path(os.environ.get("SANJEEVANI_DATA", "data"))


def stackfile(port_base: int = C.PORT_BASE) -> Path:
    return data_root() / f"stack-{port_base}.json"


def write_stackfile(info: dict, port_base: int = C.PORT_BASE) -> None:
    path = stackfile(port_base)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(info, indent=1))
    os.replace(tmp, path)


def stop_stack(port_base: int = C.PORT_BASE, web_port: int = C.SANJAYA_HTTP[1], every: bool = False,
               out=sys.stdout) -> int:
    """Kill the SANJEEVANI stack on ``port_base`` (or every SANJEEVANI process with ``every``).

    Targets: the PIDs in the stack file, the owners of the bus and web ports whose command line is a
    SANJEEVANI module, and with ``every`` any ``python -m sanjeevani...`` process. Never this process or
    its parents. Returns the number of processes killed.
    """
    me = {os.getpid(), os.getppid()}
    targets: dict[int, str] = {}
    sf = stackfile(port_base)
    if sf.exists():
        try:
            info = json.loads(sf.read_text())
            for pid in info.get("pids", []):
                targets[int(pid)] = "stack file"
        except (OSError, ValueError):
            pass
    owners = {o: p for p, o in ((p, port_owner(p)) for p in stack_ports(port_base, web_port)) if o}
    lines = cmdlines()
    extra = [p for p in set(owners) | set(targets) if p not in lines]
    if extra:
        lines.update(cmdlines(extra))
    for pid in [p for p in targets if not is_stack_process(lines.get(p, ""))]:
        del targets[pid]  # stale stack file: that PID is now some other program
    for pid, port in owners.items():
        if is_stack_process(lines.get(pid, "")):
            targets[pid] = f"holds port {port}"
        else:
            print(f"port {port} is held by {describe(pid)}, not a SANJEEVANI process; left alone", file=out)
    if every:
        for pid, cmd in lines.items():
            if is_stack_process(cmd):
                targets.setdefault(pid, "sanjeevani process")
    n = 0
    for pid, why in sorted(targets.items()):
        if pid in me or not alive(pid):
            continue
        kill_tree(pid)
        n += 1
        print(f"killed PID {pid} ({why})", file=out)
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and any(alive(p) for p in targets if p not in me):
        time.sleep(0.1)
    sf.unlink(missing_ok=True)
    if every:
        for f in data_root().glob("stack-*.json"):
            f.unlink(missing_ok=True)
    print(f"stopped {n} process(es)" if n else "no SANJEEVANI stack running", file=out)
    return n
