# The marks on the temple console (switch 'temple'). Dot-sourced by helper.ps1 after marketwin.ps1, whose CT-Window and CT-Marks draw them.
# A picture of the console copied by the user (P2Stash, *-temple.png) goes to the server; its answer comes back as temple.json (TempleFile) and is drawn over the console, clicks go through.
# While something is up the console's title is looked for on the screen (Temple-Seen): gone from the screen = the marks are gone at once, without asking the server, and an answer that comes later is not shown.
# Its window is left out of every screen capture, so the next picture shows the board and not our numbers. No input is sent to the game and its memory is not read.
$TCON = @{ pics = @(); waitAt = $null; data = $null; miss = 0; mtime = [DateTime]::MinValue; rect = $null; gamePid = [uint32]0; opened = 0; closed = $null
           layer = $null; hwnd = [IntPtr]::Zero; canvas = $null; zoom = $null; hidden = $false; shown = 0 }      # pics: names copied since the console was last seen to close
$TconForget = 5      # looks (0.2 s each) without the title until all is forgotten. The marks hide at the first one: the game's own pointer over the title must not cost them
$TconWait = 60       # seconds

function Temple-Init {
  $TCON.mtime = if (Test-Path -LiteralPath $P.temple) { [IO.File]::GetLastWriteTimeUtc($P.temple) } else { [DateTime]::MinValue }      # what an earlier run left is not shown
  $x = CT-Window 'poe2-helper temple' 0x20      # TRANSPARENT: clicks go through
  $TCON.layer = $x[0]; $TCON.hwnd = $x[1]
  $TCON.hidden = [P2Win]::SetWindowDisplayAffinity($TCON.hwnd, 0x11)      # EXCLUDEFROMCAPTURE
  $TCON.canvas = New-Object System.Windows.Controls.Canvas; $TCON.canvas.IsHitTestVisible = $false
  $TCON.zoom = New-Object System.Windows.Media.ScaleTransform; $TCON.canvas.RenderTransform = $TCON.zoom
  $box = New-Object System.Windows.Controls.Grid; [void]$box.Children.Add($TCON.canvas); $TCON.layer.Content = $box
  [System.Windows.Documents.TextElement]::SetFontFamily($TCON.layer, (New-Object System.Windows.Media.FontFamily('Malgun Gothic, Segoe UI')))
}

function Temple-Took([string]$name) {
  # a picture of the console was sent. What is up stays until the answer comes
  if (-not $SW.temple) { return }
  $TCON.pics += $name; $TCON.waitAt = [DateTime]::UtcNow; $TCON.miss = 0
  if (-not $G.temple) { $TCON.opened++; $G.temple = $true; Render }      # the notes at the lower left lie over the room cards
  Temple-Draw; Write-State
}

function Temple-Seen {
  # is the console on the screen: $true, $false, or $null while the game is not in front. Uses no state of the marks, so whoever wants to know whether it is open can ask
  $hw = [P2Win]::Fg(); if ($hw -eq [IntPtr]::Zero) { return $null }
  $fgPid = [P2Win]::PidOf($hw)
  if ($fgPid -ne $TCON.gamePid) {
    try { if ((Get-Process -Id ([int]$fgPid) -ErrorAction Stop).ProcessName -ne $GameProcess) { return $null } } catch { return $null }
    $TCON.gamePid = $fgPid
  }
  $rc = [P2Win]::Rect($hw); if ($null -eq $rc) { return $null }
  $TCON.rect = $rc
  return $STASH.eye.OnScreen('temple', $rc[0], $rc[1], $rc[2] - $rc[0], $rc[3] - $rc[1])
}

function Temple-Close([string]$why) {
  $TCON.pics = @(); $TCON.waitAt = $null; $TCON.data = $null; $TCON.closed = $why; $TCON.canvas.Children.Clear(); Temple-Hide
  $STASH.eye.Forget(); $G.temple = $false; Render; Write-State
}

function Temple-Hide { if ($TCON.layer.IsVisible) { $TCON.layer.Hide() } }

function Temple-Tick {
  if (-not $G.temple) { return }
  if (-not $SW.temple) { Temple-Close 'switch'; return }
  if (-not (Game-Up)) { Temple-Close 'game'; return }
  Temple-Load
  if ($TCON.waitAt -and ([DateTime]::UtcNow - $TCON.waitAt).TotalSeconds -ge $TconWait) { $TCON.waitAt = $null; Temple-Draw }
  $seen = Temple-Seen
  if ($null -eq $seen) { Temple-Hide; return }
  if (-not $seen) { Temple-Hide; if (++$TCON.miss -ge $TconForget) { Temple-Close 'title' }; return }
  $TCON.miss = 0
  if ($G.ovHidden -or -not $TCON.canvas.Children.Count) { Temple-Hide; return }
  Temple-Place
  if (-not $TCON.layer.IsVisible) { $TCON.shown++ }
  CT-Show $TCON.layer $TCON.hwnd
}

function Temple-Load {
  if (-not (Test-Path -LiteralPath $P.temple)) { return }
  $mt = [IO.File]::GetLastWriteTimeUtc($P.temple); if ($mt -eq $TCON.mtime) { return }
  $d = Wire-Read 'TempleFile' $P.temple; if ($null -eq $d) { return }      # being replaced; next tick
  $TCON.mtime = $mt
  if ($d -is [bool]) { $TCON.waitAt = $null; $TCON.data = @{ marks = @(); say = $DtoOld }; Temple-Draw; return }
  if ($TCON.pics -notcontains [string]$d.pic) { return }      # of a console that is closed by now
  if ([string]$d.pic -eq $TCON.pics[-1]) { $TCON.waitAt = $null }
  if ($d.view -or $d.say) { $TCON.data = if ($d.view) { $d.view } else { @{ marks = @(); say = [string]$d.say } } }      # neither: a card was in the hand, what is up stays
  Temple-Draw; Write-State
}

function Temple-Draw {
  $d = $TCON.data; $cv = $TCON.canvas; $cv.Children.Clear()
  if ($d) { [void](CT-Marks $cv $d) }
  $say = @(if ($d.say) { [string]$d.say } elseif ($d) { $d.lines | ForEach-Object { [string]$_ } }) + @(if ($TCON.waitAt) { $(if ($d) { '새 그림을 셈하는 중' } else { '셈하는 중' }) })
  if (-not $say.Count) { return }
  $sp = New-Object System.Windows.Controls.StackPanel
  [void]$sp.Children.Add((MW-Tb $(if ($d.title) { [string]$d.title } else { '사원 배치' }) $MwC.accent 14 'Bold'))
  foreach ($l in $say) { $tb = MW-Tb $l $(if ($d.say -and $l -eq $d.say) { $MwC.warn } else { $MwC.text }) 14; $tb.Margin = New-Object System.Windows.Thickness 0, 1, 0, 0; [void]$sp.Children.Add($tb) }
  $bd = New-Object System.Windows.Controls.Border
  $bd.Background = $CtC.shade; $bd.CornerRadius = New-Object System.Windows.CornerRadius 4; $bd.Padding = New-Object System.Windows.Thickness 10, 5, 12, 7; $bd.Child = $sp
  $bd.MaxWidth = 400
  $at = if ($d.at) { @([double]$d.at[0], [double]$d.at[1]) } else { @(370.0, 62.0) }
  [System.Windows.Controls.Canvas]::SetLeft($bd, $at[0]); [System.Windows.Controls.Canvas]::SetTop($bd, $at[1]); [void]$cv.Children.Add($bd)
}

function Temple-Place {
  # the canvas counts in pixels of a game 1080 high
  $rc = $TCON.rect; $z = 1.0; $src = [System.Windows.PresentationSource]::FromVisual($TCON.layer)
  if ($src -and $src.CompositionTarget) { $z = $src.CompositionTarget.TransformFromDevice.M11 }
  $TCON.zoom.ScaleX = $TCON.zoom.ScaleY = $z * ($rc[3] - $rc[1]) / 1080.0
  $TCON.layer.Left = $rc[0] * $z; $TCON.layer.Top = $rc[1] * $z; $TCON.layer.Width = ($rc[2] - $rc[0]) * $z; $TCON.layer.Height = ($rc[3] - $rc[1]) * $z
}

function Temple-State {
  # live: how like its saved title each part of the screen was at the last look
  return @{ on = $G.temple; visible = [bool]$TCON.layer.IsVisible; shown = $TCON.shown; opened = $TCON.opened; closed = $TCON.closed; waiting = [bool]$TCON.waitAt; pics = @($TCON.pics).Count; marks = @($TCON.data.marks).Count
            live = @($STASH.eye.Live | ForEach-Object { [Math]::Round($_, 3) }); live_ms = [Math]::Round($STASH.eye.LiveMs, 1); out_of_captures = $TCON.hidden; click_through = (([P2Win]::GetWindowLong($TCON.hwnd, -20) -band 0x20) -ne 0) }
}
