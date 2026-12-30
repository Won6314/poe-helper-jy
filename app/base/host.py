"""운영체제마다 다른 것은 여기에만 둔다: 파일 잠금, 프로그램끼리 묻는 소켓, 프로세스 띄우기와 끝내기, 우선순위와 메모리 한도.
다른 파일은 fcntl, resource, /proc, AF_UNIX, os.kill을 직접 쓰지 않는다. base 안의 다른 파일을 부르지 않으므로 어디서든 먼저 불러도 된다.
윈도우의 것은 ctypes로 Kernel32를 부른다."""
from __future__ import annotations
import importlib, os, secrets, signal, socket, subprocess, sys, time

WINDOWS = os.name == "nt"
SETUP = "setup.ps1" if WINDOWS else "setup.sh"      # 처음 까는 스크립트
WSL = not WINDOWS and "microsoft" in os.uname().release.lower()

if WINDOWS:
    os.environ.setdefault("PYTHONUTF8", "1")      # 띄우는 파이썬도 글을 UTF-8로 읽고 쓰게

    import ctypes
    from ctypes import wintypes as W

    K = ctypes.WinDLL("kernel32", use_last_error=True)
    HERE = W.HANDLE(-1)      # GetCurrentProcess()

    class _Overlapped(ctypes.Structure):
        _fields_ = [("a", ctypes.c_void_p), ("b", ctypes.c_void_p), ("low", W.DWORD), ("high", W.DWORD), ("event", W.HANDLE)]

    class _Memory(ctypes.Structure):
        _fields_ = [("size", W.DWORD), ("load", W.DWORD)] + [(n, ctypes.c_ulonglong) for n in ("total", "free", "page", "page_free", "virtual", "virtual_free", "more")]

    class _Limits(ctypes.Structure):      # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
        _fields_ = [("t1", ctypes.c_longlong), ("t2", ctypes.c_longlong), ("flags", W.DWORD), ("low", ctypes.c_size_t), ("high", ctypes.c_size_t), ("count", W.DWORD), ("affinity", ctypes.c_size_t),
                    ("priority", W.DWORD), ("scheduling", W.DWORD), ("io", ctypes.c_ulonglong * 6), ("process_memory", ctypes.c_size_t), ("job_memory", ctypes.c_size_t), ("peak1", ctypes.c_size_t), ("peak2", ctypes.c_size_t)]

    class _Count(ctypes.Structure):       # JOBOBJECT_BASIC_ACCOUNTING_INFORMATION
        _fields_ = [("times", ctypes.c_longlong * 4), ("faults", W.DWORD), ("total", W.DWORD), ("active", W.DWORD), ("ended", W.DWORD)]

    for _name, _back, *_given in (
            ("LockFileEx", W.BOOL, W.HANDLE, W.DWORD, W.DWORD, W.DWORD, W.DWORD, ctypes.POINTER(_Overlapped)), ("UnlockFileEx", W.BOOL, W.HANDLE, W.DWORD, W.DWORD, W.DWORD, ctypes.POINTER(_Overlapped)),
            ("OpenProcess", W.HANDLE, W.DWORD, W.BOOL, W.DWORD), ("CloseHandle", W.BOOL, W.HANDLE), ("GetExitCodeProcess", W.BOOL, W.HANDLE, W.LPDWORD), ("TerminateProcess", W.BOOL, W.HANDLE, W.UINT),
            ("CreateJobObjectW", W.HANDLE, ctypes.c_void_p, W.LPCWSTR), ("AssignProcessToJobObject", W.BOOL, W.HANDLE, W.HANDLE), ("TerminateJobObject", W.BOOL, W.HANDLE, W.UINT),
            ("SetInformationJobObject", W.BOOL, W.HANDLE, ctypes.c_int, ctypes.c_void_p, W.DWORD), ("QueryInformationJobObject", W.BOOL, W.HANDLE, ctypes.c_int, ctypes.c_void_p, W.DWORD, ctypes.c_void_p), ("SetPriorityClass", W.BOOL, W.HANDLE, W.DWORD), ("GetPriorityClass", W.DWORD, W.HANDLE),
            ("SetProcessAffinityMask", W.BOOL, W.HANDLE, ctypes.c_size_t), ("GlobalMemoryStatusEx", W.BOOL, ctypes.POINTER(_Memory))):
        _f = getattr(K, _name)
        _f.restype, _f.argtypes = _back, _given

    def _ok(x):
        if not x:
            raise ctypes.WinError(ctypes.get_last_error())
        return x
else:
    import fcntl, resource


# ---- 파일 ----

def _far():
    """잠그는 자리. 윈도우의 잠금은 그 구간을 읽고 쓰는 것까지 막으므로 파일이 닿지 않는 먼 곳을 잠근다"""
    return _Overlapped(low=0, high=0x7FFFFFF0)


def lock(f, wait: bool = True) -> None:
    """열어 둔 파일을 쥔다. 기다리지 않을 때 남이 쥐고 있으면 BlockingIOError. 닫거나 프로세스가 끝나면 풀린다"""
    if not WINDOWS:
        fcntl.flock(f, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        return
    import msvcrt
    if not K.LockFileEx(msvcrt.get_osfhandle(f.fileno()), 2 | (0 if wait else 1), 0, 1, 0, _far()):
        e = ctypes.get_last_error()
        raise BlockingIOError(e, "남이 쥐고 있다") if e == 33 else ctypes.WinError(e)


def unlock(f) -> None:
    """닫기 전에 푼다. 윈도우는 닫힌 뒤에 조금 늦게 풀릴 수 있다"""
    if not WINDOWS:
        fcntl.flock(f, fcntl.LOCK_UN)
        return
    import msvcrt
    K.UnlockFileEx(msvcrt.get_osfhandle(f.fileno()), 0, 1, 0, _far())


def replace(src: str, dst: str) -> None:
    """파일을 바꿔 넣는다. 윈도우는 남이 읽는 중인 파일을 못 바꾸므로 2초까지 다시 해 본다"""
    end = time.monotonic() + 2
    while True:
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if not WINDOWS or time.monotonic() > end:
                raise
            time.sleep(0.02)




def font(*linux: str) -> str | None:
    """그림에 한글과 숫자를 적을 글꼴의 자리. linux는 리눅스에서 찾아볼 차례. 없으면 None"""
    return next((p for p in ([os.path.join(os.environ.get("WINDIR", "C:\\Windows"), "Fonts", n) for n in ("malgunbd.ttf", "arialbd.ttf")] if WINDOWS else linux) if os.path.exists(p)), None)


# ---- 프로그램끼리 묻기 ----

class Listener:
    """path에서 기다린다. 윈도우의 파이썬에는 유닉스 소켓이 없어 이 PC 안의 포트를 쓰고, path에는 포트와 그것을 아는 쪽만 이을 수 있는 열쇠를 적는다"""

    def __init__(self, path: str):
        self.path, tmp = path, f"{path}.{os.getpid()}"
        if WINDOWS:
            self.s, self.key = socket.socket(), secrets.token_hex(16)
            self.s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            self.s.bind(("127.0.0.1", 0))
            self.s.listen(64)
            with open(tmp, "w", encoding="ascii") as f:
                f.write(f"{self.s.getsockname()[1]} {self.key}")
        else:
            self.s = socket.socket(socket.AF_UNIX)
            self.s.bind(tmp)
            os.chmod(tmp, 0o600)
            self.s.listen(64)
        replace(tmp, path)
        self.mark = self._mark()

    def _mark(self):
        try:
            s = os.stat(self.path)
            return s.st_ino, s.st_mtime_ns
        except FileNotFoundError:
            return None

    def mine(self) -> bool:
        """path가 아직 내 것인가. 지워졌거나 남이 바꿔 넣었으면 거짓"""
        return self.mark == self._mark()

    def settimeout(self, sec: float | None) -> None:
        self.s.settimeout(sec)

    def accept(self) -> socket.socket:
        while True:
            c, _ = self.s.accept()
            c.settimeout(None)
            if not WINDOWS:
                return c
            c.settimeout(5)
            try:
                if secrets.compare_digest(self._read(c), self.key.encode()):
                    c.settimeout(None)
                    return c
            except OSError:
                pass
            c.close()

    @staticmethod
    def _read(c):
        got = b""
        while len(got) < 32 and (more := c.recv(32 - len(got))):
            got += more
        return got

    def close(self) -> None:
        mine = self.mine()
        self.s.close()
        if mine:
            os.unlink(self.path)


def connect(path: str, timeout_s: float | None = None) -> socket.socket:
    """path에서 기다리는 것에 잇는다. 없으면 FileNotFoundError, 꺼졌으면 ConnectionRefusedError"""
    if not WINDOWS:
        c = socket.socket(socket.AF_UNIX)
        try:
            c.settimeout(timeout_s)
            c.connect(path)
            return c
        except BaseException:
            c.close()
            raise
    with open(path, encoding="ascii") as f:
        port, key = f.read().split()
    c = socket.create_connection(("127.0.0.1", int(port)), timeout_s)
    c.sendall(key.encode())
    return c


# ---- 프로세스 ----

def apart() -> dict:
    """부른 쪽이 끝나도 남게 띄울 때 Popen에 더할 것"""
    return dict(creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP | 0x01000000) if WINDOWS else dict(start_new_session=True)      # 0x01000000: CREATE_BREAKAWAY_FROM_JOB


def launch(argv: list[str], **kw) -> subprocess.Popen:
    """부른 쪽이 끝나도 남게 띄운다. 부른 쪽이 묶여 있어 떼어 낼 수 없는 곳(GitHub의 윈도우, AI 앱)에서는 그 묶음 안에서라도 띄운다"""
    if not WINDOWS:
        return subprocess.Popen(argv, **apart(), **kw)
    try:
        return subprocess.Popen(argv, **apart(), **kw)
    except PermissionError:
        return subprocess.Popen(argv, creationflags=apart()["creationflags"] & ~0x01000000, **kw)


def quiet() -> dict:
    """검은 창이 뜨지 않게 띄울 때 Popen에 더할 것"""
    return dict(creationflags=subprocess.CREATE_NO_WINDOW) if WINDOWS else {}


def python(venv: str) -> str:
    """가상 환경의 파이썬"""
    return os.path.join(venv, "Scripts", "python.exe") if WINDOWS else os.path.join(venv, "bin", "python")


def alive(pid: int) -> bool:
    if not WINDOWS:
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False
    h = K.OpenProcess(0x1000, False, pid)      # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    code = W.DWORD()
    K.GetExitCodeProcess(h, code)
    K.CloseHandle(h)
    return code.value == 259                   # STILL_ACTIVE


def stop(pid: int, group: bool = False) -> None:
    """프로세스를 끝낸다. group이면 apart()로 띄운 것이 띄운 것까지. 이미 끝났으면 아무 일도 없다"""
    if not WINDOWS:
        try:
            (os.killpg if group else os.kill)(pid, signal.SIGTERM if group else signal.SIGKILL)
        except ProcessLookupError:
            pass
        return
    if group:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True, **quiet())
        return
    h = K.OpenProcess(1, False, pid)
    if h:
        K.TerminateProcess(h, 1)
        K.CloseHandle(h)


def admin() -> bool:
    """윈도우의 관리자 권한으로 돌고 있는가. 관리자 계정이어도 허락 창을 거치지 않았으면 거짓"""
    return WINDOWS and bool(ctypes.WinDLL("shell32").IsUserAnAdmin())


def parent(pid: int) -> int | None:
    """그것을 띄운 프로세스. 모르면 None"""
    try:
        with open(f"/proc/{pid}/stat") as f:
            return int(f.read().rsplit(")", 1)[1].split()[1])
    except OSError:
        return None


class Family:
    """띄운 프로세스와 그것이 띄운 것 모두를 한 번에 끝낸다.
    리눅스는 물려받은 환경의 표시(POE_JOB)로 찾는다. 윈도우는 Job Object로 묶는다. 어느 쪽이든 apart()로, 표시 없이 띄운 것(엔진)은 남는다"""

    def __init__(self, p: subprocess.Popen, mark: str):
        self.p, self.mark = p, mark
        if WINDOWS:
            self.job = _ok(K.CreateJobObjectW(None, None))
            _limit(self.job, 0x800)            # BREAKAWAY_OK
            K.AssignProcessToJobObject(self.job, W.HANDLE(int(p._handle)))      # 벌써 끝났으면 안 되고, 그때는 끝낼 것도 없다

    def end(self) -> None:
        if WINDOWS:
            K.TerminateJobObject(self.job, 1)
            self.p.wait(10)
            return
        for _ in range(40):
            left = self.left()
            for pid in left:
                stop(pid)
            if self.p.poll() is not None and not left:
                return
            time.sleep(0.05)

    def left(self) -> list[int]:
        """아직 도는 것. 리눅스는 환경의 POE_JOB에 이 표시가 든 프로세스(끝난 좀비는 환경이 비어 안 나온다), 윈도우는 수만 안다"""
        if WINDOWS:
            x = _Count()
            _ok(K.QueryInformationJobObject(self.job, 1, ctypes.byref(x), ctypes.sizeof(x), None))
            return list(range(x.active))
        out = []
        for pid in filter(str.isdigit, os.listdir("/proc")):
            try:
                with open(f"/proc/{pid}/environ", "rb") as f:
                    env = f.read()
            except OSError:
                continue
            if any(e.startswith(b"POE_JOB=") and self.mark.encode() in e for e in env.split(b"\0")):
                out.append(int(pid))
        return out

    def __del__(self):
        if WINDOWS and getattr(self, "job", None):
            K.CloseHandle(self.job)


def _carry(module, name, value):
    setattr(importlib.import_module(module), name, value)


def crew(n: int, module: str, name: str, **kw):
    """나란히 셈할 프로세스 n개(multiprocessing.Pool). 모듈의 전역 name에 채워 둔 것을 그대로 본다: 리눅스는 갈라지며 물려받고, 가르지 못하는 윈도우는 뜰 때 한 번 건네받는다(그만큼 뜨는 데 더 걸린다)"""
    import multiprocessing
    if not WINDOWS:
        return multiprocessing.get_context("fork").Pool(n, **kw)
    return multiprocessing.get_context("spawn").Pool(n, _carry, (module, name, getattr(sys.modules[module], name)), **kw)


def cut_off(code: int | None) -> bool:
    """데몬이 꺼질 때 systemd가 띄운 것까지 함께 끊은 것인가"""
    return not WINDOWS and code == -signal.SIGTERM


def out_of_memory(code: int | None) -> bool:
    """운영체제가 끊었거나, C++의 갈래 안에서 메모리를 못 얻어 끝난 것으로 보이는가"""
    return code in (0xC0000017, 0xC0000409) if WINDOWS else code in (-signal.SIGKILL, -signal.SIGABRT)


# ---- 우선순위와 한도 ----

def memory_gb() -> float:
    """이 컴퓨터의 메모리"""
    if not WINDOWS:
        return os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / 2**30
    m = _Memory(size=ctypes.sizeof(_Memory))
    _ok(K.GlobalMemoryStatusEx(m))
    return m.total / 2**30


def _limit(job, flags, memory=0):
    _ok(K.SetInformationJobObject(job, 9, ctypes.byref(_Limits(flags=flags, process_memory=memory)), ctypes.sizeof(_Limits)))


def limit_memory(most: int) -> None:
    """이 프로세스가 쓸 메모리(바이트)의 한도. 넘으면 MemoryError"""
    if not WINDOWS:
        resource.setrlimit(resource.RLIMIT_AS, (most, most))
        return
    job = _ok(K.CreateJobObjectW(None, None))      # 닫지 않는다. 프로세스가 끝나면 함께 없어진다
    _limit(job, 0x100 | 0x800, most)               # PROCESS_MEMORY, BREAKAWAY_OK
    _ok(K.AssignProcessToJobObject(job, HERE))


def step_back(cores: int) -> None:
    """윈도우에서만: 지금 프로그램을 가장 낮은 우선순위로, 앞의 코어 cores개에서만 돌게 한다. 띄우는 것도 물려받는다"""
    if WINDOWS and K.GetPriorityClass(HERE) != 0x40:
        K.SetPriorityClass(HERE, 0x40)             # IDLE_PRIORITY_CLASS
        K.SetProcessAffinityMask(HERE, (1 << min(cores, 63)) - 1)


if __name__ == "__main__":
    print("윈도우" if WINDOWS else "리눅스", sys.version.split()[0], f"메모리 {memory_gb():.0f}GB")
