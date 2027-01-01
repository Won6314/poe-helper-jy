"""게임 PC의 프로그램: 깔기, 되돌리기, 상태, 파일 가져오기, 로그 찾기, 창을 그림으로 받기."""
from __future__ import annotations
import base64
import hashlib
import io
import json
import os
import re
import sys
import threading
import urllib.request
import zipfile
from contextlib import suppress
from dataclasses import replace
from datetime import datetime, timedelta

from app import base
from app.base import ToolError, dto
from app.contracts import PcStatus
from app.pc import demo, link, screen, shapes
from app.pc.link import WIN, q
from app.pc.shapes import ContentFile, PcStateFile

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json"), encoding="utf-8") as _f:
    _PC_CFG = json.load(_f)

SCRIPTS = ("helper.ps1", "marketwin.ps1", "isle.ps1", "temple.ps1", "pstimer.ps1", "treeov.ps1", "dto.ps1", "wire.ps1")
ISLE = ("isle_engine.py", "isle_edit.html")      # 대탐험의 지도 엔진과 편집 창. 탐험 담당이 만들고, windows/에 있으면 함께 놓는다
WARM_SEC = _PC_CFG["warm_sec"]
TREE_SRC = ("treeov_gpu.cs", "tree_banner.cs", "tree_banner_1.png", "tree_banner_2.png", "rune_title.png")     # dcomp_lib에 두고 게임 PC에서 컴파일한다
BASE_SETTINGS = dict(_PC_CFG["base_settings"])


def _python() -> str:
    return base.config().pc["python"]


def _settings(pc: dict) -> dict:
    cfg = base.config()
    return {**BASE_SETTINGS, "game_process": pc.get("game_process") or cfg.pc["game_process"],
            "market_url_prefix": cfg.kakao["site"].rstrip("/") + "/",
            "isle_python": pc.get("python") or cfg.pc["python"],
            "isle_port": int(pc.get("isle_port") or cfg.pc["isle_port"]),
            "expedition_area_prefix": pc.get("expedition_area_prefix") or cfg.pc["expedition_area_prefix"]}
TABS = {"컨텐츠": "home", "장비": "market", "최근 판정": "judge", "재산": "wealth"}
DEATH_FILE = re.compile(r"\d{8}-\d{6}-(\d+\.png|(before|after)-\d+\.jpg)")
STASH_FILE = re.compile(r"[0-9]{8}-[0-9]{6}-[0-9]{3}(-temple)?\.png")
TITLES = ("stash-title.json", "temple-title.json")      # 창고와 사원 콘솔을 알아보는 자료(windows/). check.py가 견본에서 뽑는다
TRACE = "poe2-load"      # poe pc load가 켜는 추적의 이름


# ---- 보낼 파일 ----

def dto_ps1() -> str:
    return "# app/pc/shapes.py에서 뽑은 것. 손으로 고치지 않는다: python -m app.pc.check write\n" + dto.ps1_text([*shapes.OUT.values(), *shapes.IN.values()])


def _icons(paths: dict[str, str]) -> dict[str, dict[str, str]]:
    """지도 아이콘의 견본. 지도 엔진과 표시 따라가기가 읽는다"""
    out = {}
    for k, p in sorted(paths.items()):
        with open(p, "rb") as f:
            out[k] = base64.b64encode(f.read()).decode()
    return {"expedition": out}


def programs() -> tuple[str, ...]:
    """도우미 폴더에 앞의 판을 남기며 바꿔 넣는 것"""
    return SCRIPTS + tuple(n for n in ISLE if os.path.exists(os.path.join(WIN, n)))


def package(icons: dict[str, str]) -> tuple[dict[str, bytes], str]:
    """(도우미 폴더에 넣을 파일, 그 해시). PowerShell 5.1은 BOM 없는 .ps1을 ANSI로 읽으므로 붙인다"""
    out, mine = {}, programs()
    for n in mine + TREE_SRC:
        with open(os.path.join(WIN, n), "rb") as f:
            raw = f.read()
        out[n if n in mine else "dcomp_lib\\new\\" + n] = b"\xef\xbb\xbf" + raw.removeprefix(b"\xef\xbb\xbf") if n.endswith((".ps1", ".cs")) else raw
    out["content-icons.json"] = json.dumps(_icons(icons),ensure_ascii=False).encode()
    for n in TITLES:
        with open(os.path.join(WIN, n), "rb") as f:
            out[n] = f.read()
    h = hashlib.sha1()
    for n in sorted(out):
        h.update(n.encode() + b"\0" + out[n])
    return out, h.hexdigest()[:12]


# ---- 상태 ----

def status() -> PcStatus:
    pc = link.conf()
    try:
        d = link.run_json(f"""
$s={q(pc['dir'] + chr(92) + 'overlay.state.json')}; $i={q((pc.get('filter_dir') or '') + chr(92) + 'poe2_production_Config.ini')}
$g=Get-Process -Name {q(pc['game_process'])} -ErrorAction SilentlyContinue | Select-Object -First 1
@{{state=$(if (Test-Path -LiteralPath $s) {{ [IO.File]::ReadAllText($s) }}); game=[bool]$g
   filter=$(if (Test-Path -LiteralPath $i) {{ [string](Select-String -LiteralPath $i -Encoding UTF8 -Pattern '^item_filter_loaded_successfully=(.*)' | Select-Object -First 1 | ForEach-Object {{ $_.Matches[0].Groups[1].Value }}) }})}} | ConvertTo-Json -Compress
""", 60)
    except ToolError as e:
        if e.code != "outside":
            raise
        return PcStatus(base.now(), False, None, None, {}, None, e.say)
    try:
        s = dto.load(PcStateFile, d["state"]) if d["state"] else None
        err = s.last_error if s else "창이 한 번도 돌지 않았다: poe pc install"
    except ToolError:
        s, err = None, "창이 옛 판이다: poe pc install"
    return PcStatus(base.now(), True, d["game"], (s and s.installed) or None, s.switches if s else {}, d["filter"] or None, err)


# ---- 깔기 ----

def _start(pc: dict) -> str:
    return f"""
$user=[Security.Principal.WindowsIdentity]::GetCurrent().Name
$a=New-ScheduledTaskAction -Execute 'powershell.exe' -Argument ('-NoProfile -STA -WindowStyle Hidden -ExecutionPolicy Bypass -File "' + "$d\\helper.ps1" + '"')
$pr=New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Highest
$se=New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName {q(pc['task'])} -Action $a -Trigger (New-ScheduledTaskTrigger -AtLogOn -User $user) -Principal $pr -Settings $se -Force | Out-Null
Start-ScheduledTask -TaskName {q(pc['task'])}
Start-Sleep -Seconds 4
@{{ok=$true}} | ConvertTo-Json -Compress
"""


STOP = """
if (Get-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue) { Stop-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue }
Start-Sleep -Milliseconds 800
Get-Process -Name 'treeov_gpu' -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
"""


# 트리 표시(treeov_gpu.cs)가 쓰는 라이브러리: 파일 → (NuGet 꾸러미의 판, 그 안의 폴더, sha256). 이 파일들로 컴파일하고 돌려 보았다. 판을 바꾸면 게임 PC에서 다시 본다
NUGET = "https://api.nuget.org/v3-flatcontainer"
LIBRARIES = {
    "Microsoft.Bcl.HashCode": ("1.1.1", "net461", "76b1260ce747a317e9b514433b89a81b038411fcabddc6f9c7dbabb0742d8b81"),
    "SharpGen.Runtime": ("2.0.0-beta.13", "net461", "65cfbd75ee9421844b58c15014e83a4cf1e2f18126a297a73d8f4ee9daa269a5"),
    "SharpGen.Runtime.COM": ("2.0.0-beta.13", "net461", "993739822080fd8e0597f7d1c05a75c26a944b20539e221d0d8aea8f539b26cf"),
    "System.Buffers": ("4.5.1", "net461", "accccfbe45d9f08ffeed9916e37b33e98c65be012cfff6e7fa7b67210ce1fefb"),
    "System.Memory": ("4.5.5", "net461", "bf3fb84664f4097f1a8a9bc71a51dcf8cf1a905d4080a4d290da1730866e856f"),
    "System.Numerics.Vectors": ("4.5.0", "netstandard2.0", "17924e5dc87e0d6229d2dd0bcfc1fdfabd820901b13a68baa89fcb80c4d1a67f"),
    "System.Runtime.CompilerServices.Unsafe": ("6.0.0", "net461", "37768488e8ef45729bc7d9a2677633c6450042975bb96516e186da6cb9cd0dcf"),
    "Vortice.DXGI": ("2.4.2", "netstandard2.0", "8696dcfc767f1459430b8eae992dc19ea082381eecbacc746274ab788c7558bd"),
    "Vortice.Direct2D1": ("2.4.2", "netstandard2.0", "f87d5eb8a9bf202b63453b4240726fa39573771830212ecfc59b4f84ff13dfa8"),
    "Vortice.Direct3D11": ("2.4.2", "netstandard2.0", "3d63daa15ab084e18000a87b641f1d978163b428b1fb285767c66e327aeae3d0"),
    "Vortice.DirectComposition": ("2.4.2", "netstandard2.0", "f5a7c3527706a60edb4483b4c3149f405639a5c3aa78e14e6c71f4a2e8c36ff5"),
    "Vortice.DirectX": ("2.4.2", "netstandard2.0", "b1fb2528c1cd1f981e997287eff74d4ea75828637bd5b20393d19a7461b6c682"),
    "Vortice.Mathematics": ("1.4.25", "netstandard2.0", "0991938bf81512da3530ab26b860393a714d2cb74e897af258b4f9bb82bee7b2"),
}


def _lost() -> list[str]:
    return [n for n in LIBRARIES if not os.path.exists(os.path.join(WIN, "dcomp_lib", n + ".dll"))]


def fetch_libraries() -> str:
    """없는 라이브러리를 NuGet에서 받는다(setup.sh, setup.ps1). 받은 것이 정한 파일과 한 바이트라도 다르면 쓰지 않는다"""
    lost = _lost()
    os.makedirs(os.path.join(WIN, "dcomp_lib"), exist_ok=True)
    for name in lost:
        version, folder, want = LIBRARIES[name]
        url = f"{NUGET}/{name.lower()}/{version}/{name.lower()}.{version}.nupkg"
        try:
            with urllib.request.urlopen(url, timeout=60) as r:
                data = zipfile.ZipFile(io.BytesIO(r.read())).read(f"lib/{folder}/{name}.dll")
        except (OSError, KeyError, zipfile.BadZipFile) as e:
            raise ToolError("outside", f"{name} {version}을 못 받았다: {e}", f"잠시 뒤 {base.host.SETUP}을(를) 다시 돌린다") from None
        if hashlib.sha256(data).hexdigest() != want:
            raise ToolError("outside", f"{url}의 파일이 정한 것과 다르다. 쓰지 않았다")
        path = os.path.join(WIN, "dcomp_lib", name + ".dll")
        with open(path + ".tmp", "wb") as f:
            f.write(data)
        os.replace(path + ".tmp", path)
    return f"라이브러리 {len(LIBRARIES)}개, 새로 받은 것 {len(lost)}개"


def _libraries(d: str) -> None:
    """트리 표시의 라이브러리와 타이머 소리. 게임 PC에 없는 것만 보낸다"""
    if lost := _lost():
        raise ToolError("not_set", f"트리 표시의 라이브러리가 없다: {', '.join(lost)}", f"{base.home(base.host.SETUP)}를 돌리면 받는다")
    mine = {f"{sub}\\{n}": os.path.join(WIN, sub, n) for sub in ("dcomp_lib", "sfx") if os.path.isdir(os.path.join(WIN, sub)) for n in os.listdir(os.path.join(WIN, sub))}      # 소리는 올린 저장소에 없다. 없으면 내장 소리로 돈다
    have = link.run_json(f"""
$d={q(d)}; foreach ($n in 'dcomp_lib\\new','sfx') {{ New-Item -ItemType Directory -Force -Path "$d\\$n" | Out-Null }}
@{{have=@(foreach ($n in 'dcomp_lib','sfx') {{ Get-ChildItem -LiteralPath "$d\\$n" -File | ForEach-Object {{ "$n\\" + $_.Name }} }})}} | ConvertTo-Json -Compress
""")["have"]
    for n, path in mine.items():
        if n not in have:
            with open(path, "rb") as f:
                link.put(d + "\\" + n, f.read())


def install(icons: dict[str, str]) -> PcStatus:
    """icons: 대탐험 아이콘의 종류 → 견본 그림의 자리(ExpeditionRules.icons).
모두 *.new로 올려 문법을 보고 트리 표시를 컴파일한 뒤에만 바꿔 넣는다. 그 전에 막히면 돌던 것은 그대로다. 앞의 판은 *.prev로 남는다"""
    pc = link.conf()
    if link.raised("pc", "install"):
        return status()
    d = pc["dir"]
    files, sha = package(icons)
    _libraries(d)
    if link.here():      # 지도 엔진도 도우미의 파이썬으로 돈다(isle.ps1)
        link.put(d + "\\python.txt", sys.executable.encode("utf-8"))
    for n, data in files.items():
        link.put(d + "\\" + (n + ".new" if n in programs() else n), data)
    names = ",".join(q(n) for n in programs())
    r = link.run_json(f"""
$d={q(d)}; $errs=@()
foreach ($n in @({names}) -like '*.ps1') {{
  $t=$null; $e=$null
  [void][System.Management.Automation.Language.Parser]::ParseFile("$d\\$n.new", [ref]$t, [ref]$e)
  foreach ($x in @($e)) {{ if ($x) {{ $errs += ($n + ':' + $x.Extent.StartLineNumber + ': ' + $x.Message) }} }}
}}
$l="$d\\dcomp_lib"; $new="$l\\treeov_gpu.new.exe"; Remove-Item -LiteralPath $new -Force -ErrorAction SilentlyContinue
$refs=@('Vortice.DirectComposition','Vortice.Direct2D1','Vortice.Direct3D11','Vortice.DXGI','Vortice.DirectX','Vortice.Mathematics','SharpGen.Runtime','SharpGen.Runtime.COM','System.Numerics.Vectors','System.Memory') | ForEach-Object {{ "/r:$l\\$_.dll" }}
$out=& "$env:WINDIR\\Microsoft.NET\\Framework64\\v4.0.30319\\csc.exe" /nologo /platform:x64 /optimize+ /target:winexe "/out:$new" @refs /r:System.Drawing.dll /r:System.Web.Extensions.dll /r:netstandard.dll "$l\\new\\treeov_gpu.cs" "$l\\new\\tree_banner.cs"
if (-not (Test-Path -LiteralPath $new)) {{ $errs += @($out | Where-Object {{ $_ -match 'error ' }} | Select-Object -First 8 | ForEach-Object {{ [string]$_ }}) + 'treeov_gpu: 컴파일하지 못함' }}
if ($errs.Count) {{ foreach ($n in @({names})) {{ Remove-Item -LiteralPath "$d\\$n.new" -Force -ErrorAction SilentlyContinue }} }}
@{{errors=@($errs)}} | ConvertTo-Json -Compress
""", 150)
    if r.get("errors") != []:      # 답을 못 읽어도 통과로 보지 않는다
        base.log("pc", "install_failed", error=str(r.get("errors"))[:300])
        raise ToolError("outside", f"새 창에 틀린 곳이 있어 깔지 않았다. 돌던 창은 그대로다: {r.get('errors')}")
    link.run_json(f"""
$d={q(d)}; $task={q(pc['task'])}
{STOP}
[IO.File]::WriteAllText("$d\\installed.txt.new", {q(sha)})
foreach ($n in @({names},'installed.txt')) {{
  if (Test-Path -LiteralPath "$d\\$n") {{ Copy-Item -LiteralPath "$d\\$n" -Destination "$d\\$n.prev" -Force }} elseif (Test-Path -LiteralPath "$d\\$n.prev") {{ Remove-Item -LiteralPath "$d\\$n.prev" -Force }}
  Move-Item -LiteralPath "$d\\$n.new" -Destination "$d\\$n" -Force
}}
$l="$d\\dcomp_lib"
foreach ($n in 'treeov_gpu.exe','tree_banner.cs') {{ if (Test-Path -LiteralPath "$l\\$n") {{ Copy-Item -LiteralPath "$l\\$n" -Destination "$l\\$($n -replace '\\.', '.prev.')" -Force }} }}
Move-Item -LiteralPath "$l\\treeov_gpu.new.exe" -Destination "$l\\treeov_gpu.exe" -Force
Get-ChildItem -LiteralPath "$l\\new" | Move-Item -Destination $l -Force
Remove-Item -LiteralPath "$l\\new" -Force
$def={q(json.dumps(_settings(pc)))} | ConvertFrom-Json; $sp="$d\\settings.json"
$s= if (Test-Path -LiteralPath $sp) {{ [IO.File]::ReadAllText($sp) | ConvertFrom-Json }} else {{ New-Object PSObject }}
$sync = @('game_process','market_url_prefix','isle_python','isle_port','expedition_area_prefix')
foreach ($p in $def.PSObject.Properties) {{ if (($sync -contains $p.Name) -or -not ($s.PSObject.Properties.Name -contains $p.Name)) {{ $s | Add-Member -NotePropertyName $p.Name -NotePropertyValue $p.Value -Force }} }}
[IO.File]::WriteAllText($sp, ($s | ConvertTo-Json -Compress -Depth 4))
{_start(pc)}""", 120)
    base.log("pc", "installed", version=sha)
    screen.resend()      # 새 창이 읽는 모양은 새 파일이라야 한다
    bad = _warm(d) if ISLE[0] in programs() else None
    s = status()
    return replace(s, last_error=" / ".join(x for x in (bad, s.last_error) if x)) if bad else s


def warm_ps(python: str, engine: str) -> str:
    """창 없이 돌리고 {why: 까닭 또는 null}을 찍는다"""
    return f"""
$i=New-Object Diagnostics.ProcessStartInfo {q(python)}, {q(f'"{engine}" --warm')}
$i.UseShellExecute=$false; $i.CreateNoWindow=$true; $i.RedirectStandardError=$true; $i.StandardErrorEncoding=[Text.Encoding]::UTF8; $i.EnvironmentVariables['PYTHONIOENCODING']='utf-8'
$why=$null
try {{
  $p=[Diagnostics.Process]::Start($i); $e=$p.StandardError.ReadToEndAsync()
  if (-not $p.WaitForExit({WARM_SEC * 1000})) {{ $p.Kill(); $why='{WARM_SEC}초 안에 끝나지 않았다' }}
  elseif ($p.ExitCode) {{ $why=[string](@($e.Result.Trim() -split "`n")[-1]).Trim(); if (-not $why) {{ $why="끝난 번호 $($p.ExitCode)" }} }}
}} catch {{ $why=$_.Exception.Message }}
@{{why=$why}} | ConvertTo-Json -Compress
"""


def _warm(d: str) -> str | None:
    """지도 엔진의 셈을 기계말로 바꿔 둔다. 놓을 때마다 파일의 시각이 바뀌어 앞의 것이 못 쓰게 되므로 늘 한다. 못 했으면 까닭(엔진이 처음 켜질 때 스스로 다시 한다)"""
    try:
        why = link.run_json(warm_ps(sys.executable if link.here() else _python(), d + "\\" + ISLE[0]), WARM_SEC + 30).get("why")
    except ToolError as e:
        why = e.say
    if why:
        base.log("pc", "warm_failed", error=why[:300])
        return f"깔기는 됐지만 지도 엔진을 미리 준비하지 못했다: {why[:200]}"
    return None


def rollback() -> PcStatus:
    pc = link.conf()
    if link.raised("pc", "rollback"):
        return status()
    names = ",".join(q(n) for n in programs() + ("installed.txt",))
    link.run_json(f"""
$d={q(pc['dir'])}; $task={q(pc['task'])}; $l="$d\\dcomp_lib"
if (-not (Test-Path -LiteralPath "$d\\helper.ps1.prev")) {{ throw 'no earlier version' }}
{STOP}
foreach ($n in @({names})) {{ if (Test-Path -LiteralPath "$d\\$n.prev") {{ Copy-Item -LiteralPath "$d\\$n.prev" -Destination "$d\\$n" -Force }} elseif (Test-Path -LiteralPath "$d\\$n") {{ Remove-Item -LiteralPath "$d\\$n" -Force }} }}
foreach ($n in 'treeov_gpu.exe','tree_banner.cs') {{ $o="$l\\$($n -replace '\\.', '.prev.')"; if (Test-Path -LiteralPath $o) {{ Copy-Item -LiteralPath $o -Destination "$l\\$n" -Force }} }}
{_start(pc)}""", 120)
    base.log("pc", "rolled_back")
    return status()


# ---- 파일 ----

def put_filter(name: str, text: str) -> bool:
    folder = link.conf().get("filter_dir")
    if not folder:
        raise ToolError("not_set", "필터 폴더가 없다", fix="helper-settings/config.json의 pc에 filter_dir를 적는다")
    if not re.fullmatch(r"[\w.-]+\.filter", name):
        raise ToolError("bad_input", f"필터 파일의 이름이 아니다: {name}")
    link.put(folder + "\\" + name, text.encode("utf-8"))
    return True


def fetch_stash(name: str) -> str:
    """게임 PC가 stash\\에 둔 창고나 사원 콘솔의 화면을 가져온 자리. 게임 PC의 것은 지운다. 지우기는 기다리지 않는다: 1초쯤 걸리고, 못 지워도 게임 PC가 최근 몇 개만 남긴다"""
    if not STASH_FILE.fullmatch(name):
        raise ToolError("bad_input", f"창고 화면의 이름이 아니다: {name[:80]}")
    path, to = f"{link.conf()['dir']}\\stash\\{name}", base.var("screen", "stash", name)
    link.get(path, to)
    threading.Thread(target=_drop, args=(path,), name="pc-stash", daemon=True).start()
    return to


def _drop(path: str) -> None:
    try:
        link.run(f"Remove-Item -LiteralPath {q(path)} -Force", 40)
    except ToolError as e:
        base.log("pc", "stash_left", error=e.say[:300])


def deaths_ps(d: str, keys: list[str], wait: list[str], wait_s: float) -> str:
    """keys의 index.jsonl 줄과 그림의 이름|크기를 찍는다. wait의 것이 모두 적힐 때까지 wait_s초 안에서 기다리고, 스위치가 꺼져 있으면 기다리지 않는다"""
    return f"""
$d={q(d)}; $i="$d/deathcap/index.jsonl"; $end=[DateTime]::UtcNow.AddSeconds({wait_s}); $keys=@({",".join(map(q, keys))}); $wait=@({",".join(map(q, wait))})
$on=[bool]([IO.File]::ReadAllText("$d/overlay.state.json") | ConvertFrom-Json).switches.deathcap
while ($true) {{
  $text=''; if (Test-Path -LiteralPath $i) {{ $fs=[IO.File]::Open($i, 'Open', 'Read', 'ReadWrite,Delete'); try {{ $text=(New-Object IO.StreamReader $fs).ReadToEnd() }} finally {{ $fs.Close() }} }}
  if (-not $on -or [DateTime]::UtcNow -ge $end -or -not @($wait | Where-Object {{ -not $text.Contains('"ts_log":"' + $_ + '"') }}).Count) {{ break }}
  Start-Sleep -Milliseconds 500
}}
@{{on=$on; rows=@(foreach ($x in $text -split "`n") {{ if (@($keys | Where-Object {{ $x.Contains('"' + $_ + '"') }}).Count) {{ $x }} }})
   files=@(if (Test-Path -LiteralPath "$d/deathcap") {{ Get-ChildItem -LiteralPath "$d/deathcap" -File | Where-Object {{ $_.Name.Length -gt 15 -and $keys -contains $_.Name.Substring(0, 15) }} | ForEach-Object {{ $_.Name + '|' + $_.Length }} }})}} | ConvertTo-Json -Compress
"""


def _death_why(row: dict | None, off: bool) -> str | None:
    if row is None:
        return "캡처가 꺼져 있음" if off else "찍기를 마쳤다는 기록이 게임 PC에 없음"
    if row["err"] == "stale":
        return "게임 PC가 사망 줄을 늦게 읽어 찍지 않음"
    return ", ".join([*([f"{row['skipped']}장을 건너뜀(게임이 앞에 없었거나 저장이 밀림)"] if row["skipped"] else []), *([f"오류: {row['err']}"] if row["err"] else [])]) or None


def fetch_deaths(keys: list[str], wait_s: float = 0, over: tuple[str, ...] = ()) -> dict[str, tuple[bool, tuple[str, ...], str | None]]:
    """사망 → (다 찍혔나, 가져온 그림, 덜 찍힌 까닭). 게임 PC가 저장을 마친 것만 가져온다. over = 마쳤다는 줄이 없어도 더 찍히지 않을 만큼 지난 것"""
    d = link.conf()["dir"]
    r = link.run_json(deaths_ps(d, keys, [k for k in keys if k not in over], wait_s), wait_s + 60)
    rows = {x["ts_log"]: x for x in map(json.loads, r["rows"]) if x.get("done")}
    sizes: dict[str, dict[str, int]] = {k: {} for k in keys}
    for name, _, size in (x.partition("|") for x in r["files"]):
        if DEATH_FILE.fullmatch(name):
            sizes[name[:15]][name] = int(size)
    out = {}
    for k in keys:
        off = not r["on"] and not sizes[k]
        if k not in rows and not off and k not in over:
            out[k] = (False, (), None)
            continue
        here = {n: base.var("screen", "deaths", n) for n in sizes[k]}
        if not all(os.path.exists(p) and os.path.getsize(p) == sizes[k][n] for n, p in here.items()):
            for kind in sorted({os.path.splitext(n)[1] for n in here}):
                link.get_all(f"{d}\\deathcap\\{k}-*{kind}", base.var("screen", "deaths"))
        out[k] = (True, tuple(here.values()), _death_why(rows.get(k), off))
    return out


STOP_TRACE = f"""
$etl="$env:TEMP\\{TRACE}.etl"
function Trace {{ $ErrorActionPreference='Continue'; $null=& logman.exe @args 2>&1; return $LASTEXITCODE }}
function Trace-End {{ [void](Trace stop {TRACE} -ets); if (Test-Path -LiteralPath $etl) {{ Remove-Item -LiteralPath $etl -Force }} }}
Trace-End
"""


def load_ps(d: str, game: str, sec: int) -> str:
    """프레임은 게임이 화면에 낼 때 윈도우가 내는 사건(DXGI Present 42, 겹판이면 55)의 간격(µs)이다"""
    return STOP_TRACE + f"""
$g=Get-Process -Name {q(game)} -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $g) {{ '{{"game": false}}'; exit 0 }}
$dbg="{d}\\helper.debug.json"; $me=([IO.File]::ReadAllText($dbg) | ConvertFrom-Json).pid
function Cpu($id) {{ $x=Get-Process -Id $id -ErrorAction SilentlyContinue; if ($x) {{ $x.CPU }} }}
$why=$null; $gwhy=$null; $gaps=@(); $all=@(); $mine=@(); $at=New-Object 'System.Collections.Generic.List[long]'
try {{
  if (-not ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {{ $why='ssh 계정이 관리자가 아니다' }}
  else {{ $rc=Trace start {TRACE} -p '{{CA11C036-0102-4A2D-A6AD-F03CFED5D3C9}}' '0x2' '0x5' -o $etl -ets; if ($rc) {{ $why="logman이 추적을 못 켰다($rc)" }} }}
  $w=[Diagnostics.Stopwatch]::StartNew(); $g0=Cpu $g.Id; $m0=Cpu $me
  while ($w.Elapsed.TotalSeconds -lt {sec} - 2) {{
    try {{
      $a=@{{}}; $b=@{{}}
      foreach ($x in Get-CimInstance -Query "select Name,UtilizationPercentage from Win32_PerfFormattedData_GPUPerformanceCounters_GPUEngine where Name like '%engtype_3D'") {{
        $k=$x.Name -replace '^pid_\\d+_', ''; $a[$k]+=[double]$x.UtilizationPercentage; if ($x.Name.StartsWith("pid_$($g.Id)_")) {{ $b[$k]+=[double]$x.UtilizationPercentage }}
      }}
      $all+=[double]($a.Values | Measure-Object -Maximum).Maximum; $mine+=[double]($b.Values | Measure-Object -Maximum).Maximum
    }} catch {{ $gwhy=$_.Exception.Message; break }}
    Start-Sleep -Milliseconds 1500
  }}
  $left={sec} * 1000 - $w.ElapsedMilliseconds; if ($left -gt 0) {{ Start-Sleep -Milliseconds $left }}
  $took=$w.Elapsed.TotalSeconds; $g1=Cpu $g.Id; $m1=Cpu $me
  if (-not $why) {{
    [void](Trace stop {TRACE} -ets)
    $rd=New-Object System.Diagnostics.Eventing.Reader.EventLogReader $etl, ([System.Diagnostics.Eventing.Reader.PathType]::FilePath)
    try {{ while ($ev=$rd.ReadEvent()) {{ if ($ev.ProcessId -eq $g.Id -and ($ev.Id -eq 42 -or $ev.Id -eq 55)) {{ $at.Add($ev.TimeCreated.Ticks) }}; $ev.Dispose() }} }} finally {{ $rd.Dispose() }}
    $at.Sort(); $gaps=@(for ($i=1; $i -lt $at.Count; $i++) {{ [int](($at[$i] - $at[$i - 1]) / 10) }})
    if ($gaps.Count -lt 2) {{ $why='게임이 낸 DXGI Present가 없다(Vulkan이거나 화면이 멈춤)' }}
  }}
}} catch {{ $why=$_.Exception.Message }} finally {{ Trace-End }}
$s=[IO.File]::ReadAllText($dbg) | ConvertFrom-Json
@{{game=$true; sec=$took; cores=[Environment]::ProcessorCount; gaps=$gaps; why=$why; gpu=$all; gpu_game=$mine; gpu_why=$gwhy
   cpu_game=$(if ($null -ne $g0 -and $null -ne $g1) {{ $g1 - $g0 }}); cpu_me=$(if ($null -ne $m0 -and $null -ne $m1) {{ $m1 - $m0 }})
   dc=$s.deathcap; dc_at=[IO.File]::GetLastWriteTime($dbg).ToString('HH:mm:ss')}} | ConvertTo-Json -Compress -Depth 5
"""


def load_text(r: dict) -> list[str]:
    gaps = sorted(r["gaps"], reverse=True)
    mean = lambda x: sum(x) / len(x)
    cpu = lambda sec: "못 잼" if sec is None else f"{100 * sec / r['sec'] / r['cores']:.1f}%"
    dc = r["dc"] or {}
    took = lambda k: f"{dc[k]['n']}장, 평균 {dc[k]['avg']}ms, 최대 {dc[k]['max']}ms"
    return [f"{r['sec']:.0f}초 동안 잼",
            "프레임: " + (f"못 잼({r['why']})" if r["why"] else f"평균 초당 {1e6 / mean(gaps):.1f}장, 느린 1%는 초당 {1e6 / mean(gaps[:max(1, len(gaps) // 100)]):.1f}장 ({len(gaps) + 1}장)"),
            f"CPU(컴퓨터 전체가 100%): 게임 {cpu(r['cpu_game'])}, 도우미 {cpu(r['cpu_me'])}",
            "GPU 3D: " + (f"전체 {mean(r['gpu']):.0f}%, 게임 {mean(r['gpu_game']):.0f}%" if r["gpu"] else f"못 잼({r['gpu_why'] or '값이 없다'})"),
            f"사망 찍기({r['dc_at']}의 상태, 도우미를 켠 뒤 모두): " + (f"{'도는 중' if dc['running'] else '쉼'}, 버퍼 {dc['frames']}장 · 전 {took('before_ms')} · 후 {took('after_ms')}" + (f" · 오류 {dc['eye_err']}" if dc["eye_err"] else "")
                                                                       if "before_ms" in dc else "깔린 도우미가 옛 판이다")]


def load(sec: int) -> list[str]:
    """게임 PC가 얼마나 바쁜가"""
    if not 5 <= sec <= 120:
        raise ToolError("bad_input", f"5초에서 120초까지 잰다: {sec}")
    pc = link.conf()
    try:
        r = link.run_json(load_ps(pc["dir"], pc["game_process"], sec), sec + 90)
    except BaseException:      # 도중에 끊기면 게임 PC에 추적이 남는다
        with suppress(ToolError):
            link.run(STOP_TRACE, 40)
        raise
    if not r["game"]:
        raise ToolError("not_found", "게임이 꺼져 있다")
    return load_text(r)


def search_log(pattern: str, context: int, since_min: int | None) -> list[str]:
    d = link.run_json(f"""
$m=@(Select-String -LiteralPath {q(link.conf()['log'])} -Encoding UTF8 -Pattern {q(pattern)} -Context {int(context)},{int(context)} | Select-Object -Last 200)
@{{hits=@(foreach ($x in $m) {{ ,@($x.Line, (@($x.Context.PreContext) + $x.Line + @($x.Context.PostContext) -join "`n")) }})}} | ConvertTo-Json -Compress -Depth 4
""", 180)
    cut = (datetime.now(screen.KST) - timedelta(minutes=since_min)).strftime("%Y/%m/%d %H:%M:%S") if since_min else ""
    out: list[str] = []
    for line, block in d["hits"]:
        if line[:19] >= cut:
            out += (["--"] if out and context else []) + block.split("\n")
    return out


# ---- 창을 그림으로 ----

def preview(tab: str) -> str:
    """깔려 있는 창이 지금 것을 어떻게 그리는지. tab = 컨텐츠, 장비, 최근 판정, 재산, 장비 칸(helmet …), 견본 단계(확인 …). 떠 있는 창은 건드리지 않는다"""
    slot, d = TABS.get(tab, tab), link.conf()["dir"]
    if slot in demo.stages():
        p, slot = demo.stage(slot), "content"
        data = dto.plain(ContentFile(1, "demo", None, p))
    elif slot == "wealth":
        view = screen.outgoing("wealth.json", screen.load())
        if view is None:
            raise ToolError("not_found", "아직 읽은 창고가 없다")
        data = dto.plain(view)
    elif slot in (*TABS.values(), *screen.SLOTS):
        data = dto.plain(screen.window_view(screen.load()))
    else:
        raise ToolError("not_found", f"그런 탭이 없다: {tab}. 쓸 수 있는 것: {', '.join([*TABS, *screen.SLOTS, *demo.stages()])}")
    link.put(d + "\\shot.json", json.dumps(data, ensure_ascii=False).encode())
    r = link.run_json(link.script("shot.ps1", DIR=q(d), DATA=q(d + "\\shot.json"), SLOT=q(slot), WIDTH="780"))
    if r.get("err"):
        raise ToolError("outside", f"창을 그리다 막혔다: {r['err']}")
    to = base.var("screen", f"preview-{tab}.{'jpg' if slot == 'content' else 'png'}")
    with open(to, "wb") as f:
        f.write(base64.b64decode(r["png"]))
    return to
