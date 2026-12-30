"""함수를 새 프로세스로 부르기(fresh, spawn)와 떠 있는 데몬에 묻기(ask).

새 프로세스: python -m app.base.call <모듈> <함수>. 표준 입력은 {"args": […], "kwargs": {…}},
답은 한 줄 {"ok": 값, "as": 타입의 글} 이나 {"error": {"code", "say", "fix", "until"}}. 데몬의 소켓도 답이 같다(pack, pack_error).
타입의 글이 답에 있어 부르는 쪽은 그 모듈을 불러오지 않는다(데몬 안에 옛 코드가 남지 않는다).
"""
from __future__ import annotations
import importlib, inspect, json, os, signal, socket, subprocess, sys, tempfile, time, traceback, typing, uuid
from typing import Any

from . import dto
from .errors import ToolError
from .files import ROOT, home, is_copy, log
from .heavy import MEMORY_GB

ENV = ("POE_VAR", "POE_SETTINGS", "POE_MARKET")


# ---- 답의 글 ----

def _type_of(x) -> str:
    if isinstance(x, (list, tuple)):
        kinds = {_type_of(v) for v in x}
        return f"list[{kinds.pop()}]" if len(kinds) == 1 else "Any"
    return type(x).__name__ if dto.is_dto(type(x)) else "Any"


def pack(x: Any, tp: Any = None) -> str:
    """답 하나 → 한 줄. tp는 함수의 서명에 적힌 타입이고, 없으면 값을 보고 정한다"""
    return dto.dump({"ok": x, "as": _type_of(x) if tp is None else dto.spell(tp)})


def _no_memory(where: str, sure: bool = True) -> ToolError:
    return ToolError("outside", f"{where}: 메모리가 모자라 멈췄다" + ("" if sure else "(운영체제가 끊은 것으로 보아 그렇게 본다)") + f". 무거운 계산은 모두 합쳐 {MEMORY_GB}GB까지 쓴다",
                     "다른 무거운 계산이 돌고 있으면 끝난 뒤 다시 부른다. 그래도 같으면 묻는 것을 좁힌다. 제작 목표면 낱말을 줄이거나 수치를 올린다")


def pack_error(e: BaseException, where: str) -> str:
    if not isinstance(e, ToolError):
        log("base", "bug", where=where, error=f"{type(e).__name__}: {e}"[:300], trace="".join(traceback.format_exception(e))[-3000:])
        e = _no_memory(where) if isinstance(e, MemoryError) or "bad_alloc" in str(e) else ToolError("bug", f"{where}가 멈췄다: {type(e).__name__}: {e}")
    return dto.dump({"error": {"code": e.code, "say": e.say, "fix": e.fix, "until": e.until}})


def unpack(line: str) -> Any:
    x = json.loads(line)
    if "error" in x:
        raise ToolError(**x["error"])
    return dto.build(dto.named(x["as"]), x["ok"])


# ---- 새 프로세스 ----

class Stopped(ToolError):
    """함수가 틀린 것이 아니라 프로세스가 밖에서 끊겼다(데몬 끄기)"""


class Job:
    """띄워 둔 함수 하나"""

    def __init__(self, module: str, func: str, args, kwargs, env: dict[str, str] | None):
        self.what, self.id = f"{module}.{func}", uuid.uuid4().hex
        self._out, self._killed = tempfile.TemporaryFile(), False
        full = {**os.environ, **(env or {})}
        full |= {"POE_JOB": "/".join(filter(None, (os.environ.get("POE_JOB"), self.id))), "PYTHONPATH": ROOT}
        with tempfile.TemporaryFile() as asked:
            asked.write(dto.dump({"args": args, "kwargs": kwargs}).encode())
            asked.seek(0)
            self._p = subprocess.Popen([sys.executable, "-m", "app.base.call", module, func], stdin=asked, stdout=self._out, cwd=ROOT, env=full, start_new_session=True)

    def done(self) -> bool:
        return self._p.poll() is not None

    def result(self, timeout_s: float | None = None) -> Any:
        """없으면 기다린다. kill로 끝냈거나 timeout_s가 지나면 busy"""
        try:
            self._p.wait(timeout_s)
        except subprocess.TimeoutExpired:
            self.kill()
            raise ToolError("busy", f"{self.what}가 {timeout_s:g}초 안에 안 끝났다") from None
        if self._killed:
            raise ToolError("busy", f"{self.what}를 도중에 끝냈다")
        self._out.seek(0)
        text = self._out.read().decode()
        if not text and self._p.returncode in (-signal.SIGKILL, -signal.SIGABRT):       # 운영체제가 끊었거나, C++의 갈래 안에서 메모리를 못 얻었다
            raise _no_memory(self.what, sure=False)
        if not text and self._p.returncode == -signal.SIGTERM:      # 데몬이 꺼지면 systemd가 띄운 것까지 함께 끊는다
            raise Stopped("busy", f"{self.what}를 밖에서 끊었다")
        if not text:
            raise ToolError("bug", f"{self.what}가 답 없이 끝났다(코드 {self._p.returncode})")
        return unpack(text)

    def kill(self) -> None:
        """그 프로세스와 그것이 띄운 것까지. 물려받은 POE_JOB으로 찾으므로 안에서 다시 띄운 fresh도 끝난다.
        이미 답하고 끝났으면 뒤에 남긴 것만 끝내고, 그 답은 result()가 그대로 준다.
        여럿이 함께 쓰려고 켜 두는 것(엔진)은 띄울 때 환경에서 POE_JOB을 뺀다"""
        self._killed = self._killed or not self.done()
        for _ in range(40):
            left = _of(self.id)
            for pid in left:
                try:
                    os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            if self._p.poll() is not None and not left:
                return
            time.sleep(0.05)


def _of(job: str) -> list[int]:
    """환경의 POE_JOB에 이 번호가 든 프로세스. 끝난 것(좀비)은 환경이 비어 안 나온다"""
    out = []
    for pid in filter(str.isdigit, os.listdir("/proc")):
        try:
            with open(f"/proc/{pid}/environ", "rb") as f:
                env = f.read()
        except OSError:
            continue
        if any(e.startswith(b"POE_JOB=") and job.encode() in e for e in env.split(b"\0")):
            out.append(int(pid))
    return out


def spawn(module: str, func: str, *args, env: dict[str, str] | None = None, **kwargs) -> Job:
    """env는 띄우는 프로세스의 환경에 더한다. 함수에는 넘기지 않는다"""
    return Job(module, func, args, kwargs, env)


def fresh(module: str, func: str, *args, timeout_s: float = 120, env: dict[str, str] | None = None, **kwargs) -> Any:
    return Job(module, func, args, kwargs, env).result(timeout_s)


def child(module: str, func: str) -> str:
    where = f"{module}.{func}"
    try:
        f = getattr(importlib.import_module("app." + module), func)
        asked, hints, sig = json.load(sys.stdin), typing.get_type_hints(f), inspect.signature(f)
        try:
            got = sig.bind(*asked["args"], **asked["kwargs"])
        except TypeError as e:
            raise ToolError("bad_input", f"{where}: {e}") from None
        for name, x in got.arguments.items():
            kind, tp = sig.parameters[name].kind, hints.get(name, Any)
            got.arguments[name] = (tuple(dto.build(tp, v, name) for v in x) if kind is inspect.Parameter.VAR_POSITIONAL
                                   else {k: dto.build(tp, v, k) for k, v in x.items()} if kind is inspect.Parameter.VAR_KEYWORD else dto.build(tp, x, name))
        return pack(f(*got.args, **got.kwargs), hints.get("return"))
    except Exception as e:
        return pack_error(e, where)


# ---- 데몬 ----

def ask(cmd: str, args: dict[str, Any], env: dict[str, str], timeout_s: float) -> Any:
    if cmd not in ("judge", "health") or set(env) - set(ENV):
        raise ToolError("bad_input", f"데몬은 judge와 health만, 환경은 {', '.join(ENV)}만 받는다")
    if is_copy():
        raise ToolError("not_set", "코드 사본에서는 떠 있는 데몬에 묻지 않는다", fix=f"{home()}에서 부른다")
    end, got = time.monotonic() + timeout_s, b""
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(timeout_s)
        try:
            s.connect(home("helper", "helper-autosave", "daemon.sock"))
            s.sendall((dto.dump({"cmd": cmd, "args": args, "env": env}) + "\n").encode())
            while not got.endswith(b"\n"):
                s.settimeout(max(0.01, end - time.monotonic()))
                more = s.recv(1 << 16)
                if not more:
                    raise ToolError("outside", "데몬이 답하다 끊겼다")
                got += more
        except (FileNotFoundError, ConnectionRefusedError):
            raise ToolError("not_set", "데몬이 꺼져 있다", fix="poe daemon start") from None
        except TimeoutError:
            raise ToolError("busy", f"데몬이 {timeout_s:g}초 안에 답하지 않았다") from None
    return unpack(got.decode())
