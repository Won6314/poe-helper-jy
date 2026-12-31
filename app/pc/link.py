"""게임 PC와의 연결(ssh). 이 파일 밖에서는 게임 PC에 닿지 않는다.

PowerShell은 -EncodedCommand로 넘기고, 큰 것은 명령에 싣지 않고 표준 입력이나 scp로 보낸다.
POE_PC_DIR을 주면 보낼 파일을 게임 PC 대신 그 폴더에 쓴다(확인용). 코드 사본에서는 그것 말고는 게임 PC에 닿지 않는다."""
from __future__ import annotations
import base64
import glob
import gzip
import json
import os
import re
import shutil
import subprocess
import sys
import time

from app import base
from app.base import ToolError

WIN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "windows")
PRE = "$ProgressPreference='SilentlyContinue'; $ErrorActionPreference='Stop'; [Console]::OutputEncoding=[Text.Encoding]::UTF8\n"
SSH = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=20", "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=3"]
STDIN_MAX = 60_000      # 윈도우 ssh의 PowerShell은 표준 입력이 64KB를 넘으면 멈춘다


def q(s: object) -> str:
    return "'" + str(s).replace("'", "''") + "'"


def local_dir() -> str | None:
    return os.environ.get("POE_PC_DIR")


def conf() -> dict:
    """기계 설정의 pc 덩어리. 사본이거나 주소가 없으면 not_set"""
    if base.is_copy():
        raise ToolError("not_set", "코드 사본에서는 게임 PC에 보내거나 읽지 않는다", fix="원래 폴더에서 부른다")
    pc = base.config().pc
    if base.host.WINDOWS and not pc.get("host"):      # 도우미가 게임하는 윈도우에서 돈다. ssh 없이 이 PC의 PowerShell과 파일을 바로 쓴다
        if not pc.get("dir"):
            raise ToolError("not_set", "도우미의 창을 깔 폴더가 없다", fix="helper-settings/config.json의 pc에 dir를 적는다")
        return pc
    if not pc.get("host"):
        raise ToolError("not_set", "게임 PC 주소가 없다", fix="helper-settings/config.json의 pc에 host를 적는다")
    return pc


def here() -> bool:
    """게임 PC가 이 컴퓨터인가"""
    return base.host.WINDOWS and not conf().get("host")


def _cmd(ps: str) -> list[str]:
    enc = base64.b64encode((PRE + ps).encode("utf-16-le")).decode()
    if here():
        return ["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", enc]
    return ["ssh", *SSH, conf()["host"], "powershell -NoProfile -NonInteractive -EncodedCommand " + enc]


def _call(cmd: list[str], timeout_s: float, stdin: bytes | None = None) -> str:
    try:
        p = subprocess.run(cmd, input=stdin, capture_output=True, timeout=timeout_s, **base.host.quiet())
    except subprocess.TimeoutExpired:
        raise ToolError("outside", f"게임 PC가 {timeout_s:.0f}초 안에 답하지 않았다")
    if p.returncode:
        raise ToolError("outside", f"게임 PC: {p.stderr.decode('utf-8', 'replace').strip()[-400:]} (rc {p.returncode})")
    return p.stdout.decode("utf-8", "replace")


def run(ps: str, timeout_s: float = 90, stdin: bytes | None = None) -> str:
    return _call(_cmd(ps), timeout_s, stdin)


def run_json(ps: str, timeout_s: float = 90) -> dict:
    out = run(ps, timeout_s)
    try:
        return json.loads(out[out.index("{"):])
    except ValueError:
        raise ToolError("outside", "게임 PC의 답을 읽지 못했다: " + out.strip()[-200:])


def raised(*args: str) -> bool:
    """이 PC에 창을 까는 명령(poe args)은 관리자 권한이 있어야 한다. 없으면 허락 창을 띄워 그 권한으로 다시 부르고, 끝나면 참. 이미 있거나 다른 PC에 깔면 거짓"""
    if not here() or base.host.admin():
        return False
    if os.environ.get("POE_RAISED"):
        raise ToolError("outside", "허락 창을 거쳤는데도 관리자 권한이 없다. 게임하는 윈도우 계정이 관리자여야 한다")
    said = base.var("screen", "raised.txt")
    line = f'/s /c "set POE_RAISED=1&& "{sys.executable}" -X utf8 "{os.path.join(base.ROOT, "poe")}" {" ".join(args)} > "{said}" 2>&1"'
    code = run(f"try {{ (Start-Process -FilePath $env:ComSpec -Verb RunAs -Wait -PassThru -WindowStyle Hidden -ArgumentList {q(line)}).ExitCode }} catch {{ 'no' }}", 900).strip()
    if code == "no":
        raise ToolError("outside", "윈도우의 허락 창에서 '예'를 누르지 않아 바꾸지 않았다", fix="다시 부르고 허락 창에서 '예'를 누른다")
    if code != "0":
        with open(said, encoding="utf-8", errors="replace") as f:
            raise ToolError("outside", f.read().strip()[-600:] or f"관리자 권한으로 부른 명령이 {code}(으)로 끝났다")
    return True


def _scp(src: str, dst: str, timeout_s: float = 120) -> None:
    _call(["scp", "-q", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20", src, dst], timeout_s)


def _remote(path: str) -> str:
    return f"{conf()['host']}:{path.replace(chr(92), '/')}"


def put(path: str, data: bytes) -> None:
    """게임 PC의 파일 하나를 바꿔 넣는다(확인용 폴더와 이 PC면 바로). 프로세스마다 다른 임시 파일에 쓰므로 반쯤 쓴 파일이 읽히지 않는다"""
    folder = local_dir()
    if folder or here():
        to = os.path.join(folder, path.split("\\")[-1]) if folder else path
        os.makedirs(os.path.dirname(to), exist_ok=True)
        tmp = f"{to}.{os.getpid()}.tmp"
        with open(tmp, "wb") as f:
            f.write(data)
        base.host.replace(tmp, to)
        return
    swap = ("for ($i = 0; $i -lt 8; $i++) { try { if (Test-Path -LiteralPath $d) { [IO.File]::Replace($t, $d, [NullString]::Value) } else { [IO.File]::Move($t, $d) }; break } "
            "catch { if ($i -eq 7) { throw }; Start-Sleep -Milliseconds 120 } }")
    end = "finally { if (Test-Path -LiteralPath $t) { Remove-Item -LiteralPath $t -Force -ErrorAction SilentlyContinue } }; (Get-Item -LiteralPath $d).Length"
    packed = gzip.compress(data, 6)
    if len(packed) <= STDIN_MAX:
        got = run(f"$d={q(path)}; $t=$d+'.'+$PID+'.tmp'\ntry {{ $gz=New-Object IO.Compression.GZipStream([Console]::OpenStandardInput(),[IO.Compression.CompressionMode]::Decompress); $fs=[IO.File]::Create($t); "
                  f"try {{ $gz.CopyTo($fs) }} finally {{ $fs.Close(); $gz.Close() }}; {swap} }} {end}", 30, packed)
    else:
        name = f"{os.getpid()}-{time.time_ns()}.tmp"
        src = base.var("screen", name)
        try:
            with open(src, "wb") as f:
                f.write(data)
            _scp(src, _remote(f"{path}.{name}"))
        finally:
            if os.path.exists(src):
                os.remove(src)
        got = run(f"$d={q(path)}; $t={q(path + '.' + name)}\ntry {{ {swap} }} {end}")
    if int(got.strip().splitlines()[-1]) != len(data):
        raise ToolError("outside", f"게임 PC에 쓴 크기가 다르다: {path}")


def put_file(path: str, data: bytes) -> None:
    """도우미 폴더의 파일 하나"""
    put(path if local_dir() else conf()["dir"] + "\\" + path, data)


def get(path: str, to: str) -> None:
    os.makedirs(os.path.dirname(to), exist_ok=True)
    try:
        shutil.copyfile(path, to + ".part") if here() else _scp(_remote(path), to + ".part")
        base.host.replace(to + ".part", to)
    finally:
        if os.path.exists(to + ".part"):
            os.remove(to + ".part")


def get_all(pattern: str, folder: str) -> None:
    """이름이 pattern(*)에 맞는 파일 모두를 한 번에"""
    os.makedirs(folder, exist_ok=True)
    if here():
        for p in glob.glob(pattern):
            shutil.copy(p, folder)
        return
    _scp(_remote(pattern), folder, 600)


def script(name: str, **vals: str) -> str:
    """windows/의 PowerShell 글에서 __이름__을 채운다"""
    with open(os.path.join(WIN, name), encoding="utf-8") as f:
        s = f.read()
    for k, v in vals.items():
        s = s.replace(f"__{k}__", v)
    return s


def reader(**vals: str) -> str:
    """windows/reader.ps1에서 주석을 뺀 것. 통째로 명령 줄에 싣는데 윈도우 ssh의 명령 줄은 8191자까지다"""
    return re.sub(r"(?m)^#.*\n", "", script("reader.ps1", **vals))


def follow(log_offset: int, prefilter: str):
    """게임 로그(prefilter에 맞는 줄), clip.jsonl, req.jsonl, stash.jsonl의 새 줄을 dict로 흘린다. 끊기면 끝난다. 모양은 windows/reader.ps1"""
    pc = conf()
    ps = reader(GAME=q(pc["game_process"]), LOG=q(pc["log"]), LOGOFF=str(int(log_offset)), CLIP=q(pc["dir"] + "\\clip.jsonl"),
                REQ=q(pc["dir"] + "\\req.jsonl"), STASH=q(pc["dir"] + "\\stash.jsonl"), PREFILTER=q(prefilter))
    p = subprocess.Popen(_cmd(ps), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, **base.host.quiet())
    try:
        for raw in p.stdout:
            line = raw.decode("utf-8", "replace").strip()
            if line.startswith("{"):
                try:
                    yield json.loads(line)
                except ValueError:
                    continue
    finally:
        p.kill()
        p.wait()
