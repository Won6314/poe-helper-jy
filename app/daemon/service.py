"""켜고 끄기(리눅스는 user systemd, 윈도우는 작업 스케줄러)와 상태. 코드 사본에서는 켜고 끄지 않는다."""
from __future__ import annotations

import hashlib
import json
import os
import pathlib
import subprocess
import sys
import time

from app import base
from app.base import ToolError
from app.contracts import ToolStatus

ROOT = pathlib.Path(__file__).resolve().parents[2]
UNIT = "poe2-helper.service"
INSTALLED = pathlib.Path.home() / ".config/systemd/user" / UNIT
INSIDE = ("daemon", "pc", "live", "content")       # 데몬 안에서 바로 부르는 것. 나머지는 부르는 사슬을 따라간다



def unit_text() -> str:
    return (pathlib.Path(__file__).parent / "systemd" / UNIT).read_text().replace("@ROOT@", str(ROOT))


def code_hash() -> str:
    """데몬이 읽어 둔 파일들의 해시. 디스크의 것과 다르면 다시 켜야 새 코드로 돈다."""
    calls = {m["이름"]: m["부르는모듈"] for m in json.loads((ROOT / "docs/tools.json").read_text()).get("모듈", [])}
    names, todo = {"base", "daemon"}, [m for m in INSIDE if m != "daemon"]
    while todo:
        m = todo.pop()
        if m not in names:
            names.add(m)
            todo += calls.get(m, [])
    h = hashlib.sha1((ROOT / "app/contracts.py").read_bytes())
    for m in sorted(names):
        for f in sorted((ROOT / "app" / m).rglob("*.py")):
            h.update(str(f.relative_to(ROOT)).encode() + f.read_bytes())
    return h.hexdigest()[:12]


TASK = "poe2-daemon"      # 윈도우의 작업 스케줄러에 올리는 이름. 로그인하면 창 없이 뜬다


def _task(ps: str) -> str:
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", "$ProgressPreference='SilentlyContinue'; $ErrorActionPreference='Stop'; [Console]::OutputEncoding=[Text.Encoding]::UTF8; " + ps], capture_output=True, **base.host.quiet())
    if r.returncode:
        raise ToolError("outside", "작업 스케줄러: " + r.stderr.decode("utf-8", "replace").strip()[-300:])
    return r.stdout.decode("utf-8", "replace").strip()


def _task_install() -> None:
    q = lambda s: "'" + str(s).replace("'", "''") + "'"
    _task(f"$u=[Security.Principal.WindowsIdentity]::GetCurrent().Name; $a=New-ScheduledTaskAction -Execute {q(pathlib.Path(sys.executable).with_name('pythonw.exe'))} -Argument '-X utf8 -m app.daemon' -WorkingDirectory {q(ROOT)}; "
          "$s=New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -RestartCount 5 -RestartInterval (New-TimeSpan -Minutes 1); "
          f"Register-ScheduledTask -TaskName {q(TASK)} -Action $a -Trigger (New-ScheduledTaskTrigger -AtLogOn -User $u) -Principal (New-ScheduledTaskPrincipal -UserId $u -LogonType Interactive) -Settings $s -Force | Out-Null")


def _task_stop() -> None:
    try:
        base.ask("stop", {}, {}, 5)
        end = time.monotonic() + 10
        while time.monotonic() < end:
            time.sleep(0.2)
            base.ask("health", {}, {}, 5)
    except ToolError as e:
        if e.code == "not_set":      # 꺼졌다
            return
    _task(f"Stop-ScheduledTask -TaskName '{TASK}'")


def _ctl(*args: str) -> str:
    r = subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True)
    if r.returncode:
        raise ToolError("outside", f"systemctl {args[0]} 실패: {(r.stderr or r.stdout).strip()[-300:]}")
    return r.stdout.strip()


def _ours() -> None:
    if base.is_copy():
        raise ToolError("bad_input", "코드 사본에서는 데몬을 켜고 끄지 않는다. 합친 뒤 원래 폴더에서 한다")
    if base.host.WINDOWS:
        if _task(f"[bool](Get-ScheduledTask -TaskName '{TASK}' -ErrorAction SilentlyContinue)") != "True":
            raise ToolError("not_set", "데몬이 깔리지 않았다", fix="poe daemon install")
        return
    if not INSTALLED.exists() or INSTALLED.read_text() != unit_text():      # 옛 데몬의 이름이 같다. 그것을 새것으로 알고 켜지 않는다
        raise ToolError("not_set", "새 데몬이 깔리지 않았다", fix="poe daemon install")


def start() -> ToolStatus:
    _ours()
    _task(f"Start-ScheduledTask -TaskName '{TASK}'") if base.host.WINDOWS else _ctl("start", UNIT)
    return ToolStatus("daemon", True, "켰다", None)


def stop() -> ToolStatus:
    _ours()
    _task_stop() if base.host.WINDOWS else _ctl("stop", UNIT)
    return ToolStatus("daemon", True, "껐다", None)


def restart() -> ToolStatus:
    _ours()
    if base.host.WINDOWS:
        _task_stop()
        _task(f"Start-ScheduledTask -TaskName '{TASK}'")
    else:
        _ctl("restart", UNIT)
    return ToolStatus("daemon", True, "다시 켰다", None)


def install() -> ToolStatus:
    if base.is_copy():
        raise ToolError("bad_input", "코드 사본에서는 데몬을 깔지 않는다")
    if base.host.WINDOWS:
        _task_install()
        return ToolStatus("daemon", True, "깔았다. 윈도우에 로그인하면 저절로 뜬다", "poe daemon start")
    INSTALLED.parent.mkdir(parents=True, exist_ok=True)
    base.write(str(INSTALLED), unit_text())
    _ctl("daemon-reload")
    _ctl("enable", UNIT)
    return ToolStatus("daemon", True, "깔았다. 도는 것은 다시 켜야 바뀐다", "poe daemon restart")


def health() -> ToolStatus:
    try:
        d = base.ask("health", {}, {}, 5)
    except ToolError as e:
        return ToolStatus("daemon", False, e.say, "poe daemon start")
    if d["code"] != code_hash():
        return ToolStatus("daemon", False, "데몬 다시 켜기 전: 창과 읽기가 옛 코드", "poe daemon restart")
    return ToolStatus("daemon", True, " · ".join(f"{k} {v}" for k, v in d["lines"].items()), None)
