# Passive tree guide (switch 'tree' of the window's first tab): the [다음 특성] lines of the overlay and the marks on the tree (treeov_gpu.exe), both or none.
# Whether the tree screen is open is read from the name plate on screen (tree_banner.cs, Plate); no key is read. $G.treeOpen drives the lines (helper.ps1 V2-Live).
# treeov_gpu.exe runs only while the screen is open: it is started here, looks for the place until it finds it, and ends by itself when the screen closes.
# What happened and why goes to tree_log.jsonl (TreeLog); the server reads it with "poe pc treelog".

$TREE_OV = @{
  libDir   = (Join-Path $Dir 'dcomp_lib')
  exePath  = (Join-Path (Join-Path $Dir 'dcomp_lib') 'treeov_gpu.exe')
  dataPath = (Join-Path $Dir 'tree_overlay.json')
  plate    = $null
  on       = $false
  proc     = $null
  retryAt  = [DateTime]::MinValue
  gamePid  = [uint32]0
  miss     = 0
  ms       = $null
  score    = $null
  opened   = 0
  openedAt = $null
}
Add-Type -ReferencedAssemblies System.Drawing -Path (Join-Path $TREE_OV.libDir 'tree_banner.cs')
[TreeLog]::Open($Dir, 'helper')
$TREE_OV.plate = [Plate]::Tree($TREE_OV.libDir)

function TreeOv-Read {
  # $true / $false = tree screen open or not, $null = the game is not in front (keep what we knew)
  $hw = [P2Win]::Fg()
  if ($hw -eq [IntPtr]::Zero) { return $null }
  $fgPid = [P2Win]::PidOf($hw)
  if ($fgPid -ne $TREE_OV.gamePid) {
    try { if ((Get-Process -Id ([int]$fgPid) -ErrorAction Stop).ProcessName -ne $GameProcess) { return $null } } catch { return $null }
    $TREE_OV.gamePid = $fgPid
  }
  $rc = [P2Win]::Rect($hw)
  if ($null -eq $rc) { return $null }
  $t0 = [Diagnostics.Stopwatch]::StartNew()
  $TREE_OV.score = [Math]::Round($TREE_OV.plate.ScoreScreen($rc[0], $rc[1], $rc[2] - $rc[0], $rc[3] - $rc[1]), 3)
  $TREE_OV.ms = [Math]::Round($t0.Elapsed.TotalMilliseconds, 1)
  return ($TREE_OV.score -ge [Plate]::TreeOpen)
}

function TreeOv-Tick {
  if (-not $SW.tree) { return }
  $open = TreeOv-Read
  if ($null -eq $open) { return }
  if ($open) { $TREE_OV.miss = 0 } else { $TREE_OV.miss++; if ($TREE_OV.miss -lt 2) { return } }
  if ($open -ne $G.treeOpen) {
    $G.treeOpen = $open
    if ($open) { $TREE_OV.opened++; $TREE_OV.openedAt = (Get-Date).ToString('o') }
    [TreeLog]::Write($(if ($open) { 'open' } else { 'close' }), 'score', [double]$TREE_OV.score)
    Render; Write-State
  }
  if ($open -and $TREE_OV.on) { TreeOv-Run }
}

function TreeOv-Run {
  # keeps the marks program running while the screen is open. After a failed end it waits 3 s
  if ($null -ne $TREE_OV.proc) {
    if (-not $TREE_OV.proc.HasExited) { return }
    $code = [int]$TREE_OV.proc.ExitCode; $TREE_OV.proc = $null
    if ($code -ne 0) {
      [TreeLog]::Write('exit', 'code', $code); $G.lastError = 'treeov_gpu exit ' + $code
      $TREE_OV.retryAt = [DateTime]::UtcNow.AddSeconds(3)
    }
  }
  if ([DateTime]::UtcNow -lt $TREE_OV.retryAt) { return }
  $psi = New-Object System.Diagnostics.ProcessStartInfo
  $psi.FileName = $TREE_OV.exePath
  $psi.Arguments = ('"{0}" "{1}"' -f $TREE_OV.dataPath, $GameProcess)
  $psi.WorkingDirectory = $TREE_OV.libDir
  $psi.UseShellExecute = $false
  $TREE_OV.retryAt = [DateTime]::UtcNow.AddSeconds(3)          # stays when Start throws
  $TREE_OV.proc = [System.Diagnostics.Process]::Start($psi)
  $TREE_OV.retryAt = [DateTime]::MinValue
}

function TreeOv-Stop {
  Get-Process -Name 'treeov_gpu' -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
  $TREE_OV.proc = $null
}

function TreeOv-Switch([string]$why) {
  # after the switch or "hide all" changed; $why goes to the record
  if (-not $SW.tree) { $G.treeOpen = $false }
  $on = [bool]($SW.tree -and -not $G.ovHidden)
  if ($on -eq $TREE_OV.on) { return }
  $TREE_OV.on = $on
  [TreeLog]::Write($(if ($on) { 'on' } else { 'off' }), 'why', $why)
  if (-not $on) { TreeOv-Stop }
}

function TreeOv-State {
  return @{ open = $G.treeOpen; score = $TREE_OV.score; ms = $TREE_OV.ms; opened = $TREE_OV.opened; opened_at = $TREE_OV.openedAt
            markers = [bool]($null -ne $TREE_OV.proc -and -not $TREE_OV.proc.HasExited); log_err = [TreeLog]::Error }
}

TreeOv-Stop          # one left behind by an earlier helper
TreeOv-Switch 'start'
