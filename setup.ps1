# 윈도우에서 받은 저장소를 쓸 수 있게 만든다. 하는 일은 setup.sh와 같다: PoB 엔진, 라이브러리, 빈 설정, 게임 자료.
#   powershell -ExecutionPolicy Bypass -File setup.ps1
# 이 폴더 안에만 만든다. 관리자 권한이 필요 없고, 다시 돌려도 된다. 있는 것은 건너뛰고 설정과 유저세팅은 덮지 않는다.
$ErrorActionPreference = 'Stop'; $ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = New-Object Text.UTF8Encoding $false
$env:PYTHONUTF8 = '1'
Set-Location -LiteralPath $PSScriptRoot
$did = @(); $failed = @()

# 두 함수에 인자 이름을 두면 PowerShell이 git의 -e 따위를 그 인자로 읽는다
function Run { $exe, $more = $args; & $exe @more; if ($LASTEXITCODE) { throw "$exe 이(가) $LASTEXITCODE(으)로 끝났다" } }      # 프로그램이 실패해도 PowerShell은 멈추지 않는다
function Quiet { $exe, $more = $args; $ErrorActionPreference = 'Continue'; & $exe @more 2>$null | Out-Null; return $LASTEXITCODE -eq 0 }      # 되는지만 본다. PowerShell 5는 프로그램이 오류 쪽에 쓴 글에도 멈춘다
function Step([string]$name, [string]$lost, [scriptblock]$do) {
  Write-Host "── $name"; $at = Get-Date
  try { & $do; $script:did += $name } catch { Write-Host "   $($_.Exception.Message)"; $script:failed += "$name. 못 쓰는 것: $lost" }
  Write-Host ("   {0:0}초" -f ((Get-Date) - $at).TotalSeconds)
}

# ---- 프로그램 ----
$lack = @()
if (-not (Get-Command git -ErrorAction SilentlyContinue)) { $lack += 'git (winget install --id Git.Git --scope user)' }
$base = $null
foreach ($c in @(@('py', '-3'), @('python'))) {
  if (-not (Get-Command $c[0] -ErrorAction SilentlyContinue)) { continue }
  $more = @($c | Select-Object -Skip 1)
  try { $got = & $c[0] @more -c "import struct, sys; print(sys.executable if sys.version_info >= (3, 12) and struct.calcsize('P') == 8 else '')" 2>$null } catch { $got = $null }      # 스토어로 보내는 가짜 python은 글을 안 낸다
  if ($got) { $base = [string]$got; break }
}
if (-not $base) { $lack += '64비트 파이썬 3.12 이상 (winget install --id Python.Python.3.13 --scope user)' }
if ($lack.Count) { Write-Host "없는 것:"; $lack | ForEach-Object { Write-Host "  $_" }; Write-Host "깐 뒤 창을 새로 열고 다시 돌린다"; exit 1 }
Write-Host "── 프로그램: $(& $base --version), $(git --version)"
if (-not (Get-Command node -ErrorAction SilentlyContinue)) { Write-Host '   없어도 돈다: node. 바알 사원(poe temple)만 안 된다' }
$sac = (Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\CI\Policy' -ErrorAction SilentlyContinue).VerifiedAndReputablePolicyState
if ($sac -eq 1) { Write-Host '   주의: 윈도우의 Smart App Control이 켜져 있다. 서명이 없는 라이브러리를 막아 아래가 안 될 수 있다. 끄는 것은 사용자가 정한다(다시 켜기 어렵다)' }

$pob = Join-Path $PSScriptRoot 'pob-engine\next'; $py = "$pob\v\Scripts\python.exe"

Step '라이브러리' '모든 명령' {
  New-Item -ItemType Directory -Force -Path $pob | Out-Null
  if (-not (Test-Path -LiteralPath $py)) { Run $base -m venv "$pob\v" }
  Run $py -m pip install -q --disable-pip-version-check numpy scipy pillow zstandard numba lupa==2.9
  Run $py -c 'import numpy, scipy, PIL, zstandard, numba, lupa.luajit21'
}
if ($failed.Count) { Write-Host "안 됨   $($failed[0])"; exit 1 }

Step 'PoB 엔진' '캐릭터를 재는 모든 명령' {
  $want = & $py -c 'from app import base; print(base.POB_VERSION)'
  if (-not (Quiet git -C "$pob\repo" rev-parse -q --verify HEAD)) {
    if (Test-Path -LiteralPath "$pob\repo") { Remove-Item -LiteralPath "$pob\repo" -Recurse -Force }      # 받다가 끊긴 것
    Run git clone -q --filter=blob:none --no-checkout -c core.longpaths=true -c core.autocrlf=false https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2.git "$pob\repo"
  }
  $head = [IO.File]::ReadAllText("$pob\repo\.git\HEAD")
  if (-not $head.StartsWith($want)) {
    if (-not (Quiet git -C "$pob\repo" cat-file -e "$want^{commit}")) { Run git -C "$pob\repo" fetch -q origin }
    Run git -C "$pob\repo" checkout -q --detach $want
  }
  if ((Test-Path -LiteralPath "$pob\run\.built") -and (Get-Item -LiteralPath "$pob\run\.built").LastWriteTime -gt (Get-Item -LiteralPath 'app\engine\build.py').LastWriteTime -and $head.StartsWith($want)) { Write-Host '   이미 있다' }
  else { Run $py -m app.engine.build; [IO.File]::WriteAllText("$pob\run\.built", '') }
}
Step '로그인 도구' 'poe account login과 그것이 있어야 하는 것(poe refresh, 매물 찾기)' {
  New-Item -ItemType Directory -Force -Path 'pob-engine\account' | Out-Null
  $said = & $py app\account\worker.py probe $pob none (Join-Path $PSScriptRoot 'pob-engine\account')
  if ("$said" -notmatch '^\{"ok"') { throw "$said" }
}
Step '제작 풀이' '제작 계산(poe craft)' { Run $py -c 'from app.craft import numbers; numbers.library()' }
Step '화면 라이브러리' 'poe pc install' { Run $py -c 'from app.pc import device; print(\"  \", device.fetch_libraries())' }
Step '설정' '거의 모든 명령' {
  $to = 'helper\helper-settings'; New-Item -ItemType Directory -Force -Path $to | Out-Null
  foreach ($p in @(@('app\base\config-blank.json', "$to\config.json"), @('app\setting\blank.json', "$to\setting-내빌드.json"))) {
    if (Test-Path -LiteralPath $p[1]) { Write-Host "   이미 있다: $($p[1])" } else { Copy-Item -LiteralPath $p[0] -Destination $p[1]; Write-Host "   만들었다: $($p[1])" }
  }
}
Step '게임 자료' '한국어 이름, 옵션, 매물, 제작, 트리. 다시 받기는 .\poe.cmd data refresh 전부' {
  if ("$(& $py poe status gamedata)" -match '^괜찮음') { Write-Host '   이미 있다' } else { Run $py poe data refresh 전부 }
}
Step '엔진 확인' '캐릭터를 재는 모든 명령' { Run $py -W ignore::RuntimeWarning -m app.engine.check 빈빌드 }

Write-Host ''
$did | ForEach-Object { Write-Host "됨      $_" }
$failed | ForEach-Object { Write-Host "안 됨   $_" }
if ($failed.Count) { Write-Host '까닭은 위에 있다. 고친 뒤 다시 돌리면 안 된 것만 한다'; exit 1 }
