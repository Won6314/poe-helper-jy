"""무거운 계산의 CPU와 메모리를 한 묶음(systemd slice)으로 묶는다. 같은 컴퓨터에 다른 서버가 함께 돌 수 있다.
여러 대화가 동시에 돌려도 묶음 하나를 나눠 쓰므로 합쳐서 한도를 넘지 않는다. systemd가 없는 PC에서는 우선순위만 낮춘다.
윈도우 안의 우분투(WSL)에서는 한도를 낮추고, 쓸 코어도 못 박는다. 윈도우에서는 가장 낮은 우선순위로 코어의 절반에서만 돈다."""
from __future__ import annotations
import os, shutil, subprocess, sys

from . import host
from .host import WSL

SLICE = "poe2heavy.slice"


def limits(cores: int, memory_gb: float, wsl: bool) -> tuple[int, int]:
    """(모두 합친 CPU 한도, 메모리 한도 GB).
    CPU 28(사용자 12-29): 우선순위를 낮춰도 도커로 도는 다른 서버에는 양보하지 않으므로, 코어가 64개인 컴퓨터에서 절반을 넘기지 않게 정했다.
    WSL과 윈도우는 코어의 절반: 게임이 같은 PC에서 돌고, 우분투 안에서 낮춘 우선순위는 윈도우의 게임에 양보하지 않는다.
    메모리는 우분투가 받은 것(기본은 PC의 절반)의 4분의 3: 다 쓰면 운영체제가 아무 프로그램이나 끊는다"""
    return (max(1, min(28, cores // 2)), max(1, min(32, int(memory_gb * 3 / 4)))) if wsl else (min(28, cores), 32)


LIMIT, MEMORY_GB = limits(os.cpu_count() or 1, host.memory_gb() * (2 / 3 if host.WINDOWS else 1), WSL or host.WINDOWS)      # 윈도우는 PC 메모리의 절반까지
CPUS = min(8, LIMIT)                     # 한 계산이 띄울 일꾼의 수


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
