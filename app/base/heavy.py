"""무거운 계산의 CPU와 메모리를 한 묶음(systemd slice)으로 묶는다. 같은 컴퓨터에 다른 서버가 함께 돌 수 있다.
여러 대화가 동시에 돌려도 묶음 하나를 나눠 쓰므로 합쳐서 한도를 넘지 않는다. systemd가 없는 PC에서는 우선순위만 낮춘다.
윈도우 안의 우분투(WSL)에서는 한도를 낮추고, 쓸 코어도 못 박는다. 윈도우에서는 가장 낮은 우선순위로 코어의 절반에서만 돈다."""
from __future__ import annotations
import os, shutil, subprocess, sys

from . import files, host
from .host import WSL

_HEAVY = files._blank()["heavy"]
SLICE = _HEAVY["slice"]
MAX_CPUS, MAX_MEMORY_GB, WORKER_CAP = _HEAVY["max_cpus"], _HEAVY["max_memory_gb"], _HEAVY["worker_cap"]


def limits(cores: int, memory_gb: float, wsl: bool) -> tuple[int, int]:
    return (max(1, min(MAX_CPUS, cores // 2)), max(1, min(MAX_MEMORY_GB, int(memory_gb * 3 / 4)))) if wsl else (min(MAX_CPUS, cores), MAX_MEMORY_GB)


LIMIT, MEMORY_GB = limits(os.cpu_count() or 1, host.memory_gb() * (2 / 3 if host.WINDOWS else 1), WSL or host.WINDOWS)      # 윈도우는 PC 메모리의 절반까지
CPUS = min(WORKER_CAP, LIMIT)            # 한 계산이 띄울 일꾼의 수


def _inside() -> bool:
    try:
        with open("/proc/self/cgroup") as f:
            return f"/{SLICE}/" in f.read().strip() + "/"
    except OSError:
        return False


def heavy(argv: list[str]) -> list[str]:
    """이 명령을 묶음 안에서 띄우는 명령"""
    if host.WINDOWS or _inside():        # 윈도우는 띄워진 쪽이 enter_heavy로 스스로 물러선다
        return list(argv)
    if WSL:                              # systemd의 한도가 안 먹어도 지켜지게
        argv = ["taskset", "-c", f"0-{LIMIT - 1}", *argv]
    if shutil.which("systemd-run"):
        subprocess.run(["systemctl", "--user", "start", SLICE], capture_output=True)
        r = subprocess.run(["systemctl", "--user", "set-property", "--runtime", SLICE, f"CPUQuota={LIMIT * 100}%", f"MemoryMax={MEMORY_GB}G", "MemorySwapMax=0", "CPUWeight=1"], capture_output=True)
        if not r.returncode:
            return ["systemd-run", "--user", "--scope", "--quiet", "--collect", f"--slice={SLICE}", "--nice=19", "--", *argv]
    return ["nice", "-n", "19", *argv]


def enter_heavy() -> None:
    """지금 프로그램을 묶음 안에서 처음부터 다시 시작한다(프로세스 번호는 그대로). 이미 안이면 아무것도 안 한다"""
    if host.WINDOWS:
        return host.step_back(LIMIT)
    if _inside() or os.nice(0) >= 19:
        return
    go = heavy([sys.executable, *sys.orig_argv[1:]])
    sys.stdout.flush()
    sys.stderr.flush()
    os.execvp(go[0], go)
