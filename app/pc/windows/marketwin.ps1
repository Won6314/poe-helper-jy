# poe2-helper window (Ctrl+`). Dot-sourced by helper.ps1: same process, same STA thread and dispatcher.
# - First tab [컨텐츠] (HW-): start a content (its small window is CT-), the last copied item, and the switches of everything shown over the game ($SW, helper.ps1).
#   The other tabs show market.json written by the server.
# - A non-activating, topmost-while-shown tool window.
# - Never activates itself: toggling uses Show() with ShowActivated=false (SW_SHOWNA) and SetWindowPos(TOPMOST, NOACTIVATE) only.
#   New data only redraws the content; it never shows, raises or focuses the window.
# - [Gear & advice] tab (12-19): a 5x4 paper doll of the 15 equipped slots (badge = Sonnet status, none before a diagnosis),
#   and a detail panel for the clicked slot: equipped item, craft card and Sonnet "recommended change".
#   [Sonnet diagnosis] (kind=advisor_run) appends req.jsonl; the server answers in market.json (done).
# - Recent judgement: one "full list" button per search query, opened in the default browser (URL prefix checked).
# - No login, cookies, purchases or chat sending. Names are prefixed mw* because PowerShell names are
#   case-insensitive and helper.ps1 already uses $P, $S, $G, $win, ...
$MwPath = @{ market = Join-Path $Dir 'market.json'; req = Join-Path $Dir 'req.jsonl'; req1 = Join-Path $Dir 'req.1.jsonl' }
$MW = @{ visible = $false; hotkey = 'Ctrl+`'; hotkeyOk = $false; tray = $false; shownId = $null; lastOpenAt = $null
         mtime = [DateTime]::MinValue; data = $null; flash = (New-Object System.Collections.ArrayList)
         dirtyPos = $false; posAt = [DateTime]::MinValue
         urlPrefix = 'https://poe.kakaogames.com/trade2/search/poe2/'; pos = @{ x = 40; y = 120; w = 1380; h = 840 }; noRespSec = 90
         tabs = @{}; tab = 'home'; homeSig = ''; lookAgain = [DateTime]::MinValue; prices = $null
         selected = $null; tiles = @{}
         advAt = [DateTime]::MinValue; advPending = $null; advMsg = $null; advBtn = $null; advSent = 0; advCooldownSec = 60
         paperBox = $null; detail = $null }
$MwDefaultPos = @{ x = 40; y = 120; w = 1380; h = 840 }
$MwMin = @{ w = 1240; h = 740 }
$MwStatus = @{ good = '양호'; upgrade = '개선'; fix = '주의' }
# paper doll cells: slot -> row, column, row span (5 columns x 4 rows; row 3 = flasks and charms)
$MwCell = @{ weapon1 = @(0, 0, 2); helmet = @(0, 2, 1); amulet = @(0, 3, 1); weapon2 = @(0, 4, 2)
             ring1 = @(1, 1, 1); body = @(1, 2, 1); ring2 = @(1, 3, 1)
             gloves = @(2, 0, 1); belt = @(2, 2, 1); boots = @(2, 4, 1)
             flask1 = @(3, 0, 1); flask2 = @(3, 1, 1); charm1 = @(3, 2, 1); charm2 = @(3, 3, 1); charm3 = @(3, 4, 1) }
$MwTileW = 108

function MW-Brush([byte]$a, [byte]$r, [byte]$g, [byte]$b) {
  return New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.Color]::FromArgb($a, $r, $g, $b))
}
$MwC = @{
  bg = (MW-Brush 236 22 24 28); head = (MW-Brush 255 40 44 52); text = [System.Windows.Media.Brushes]::White
  dim = (MW-Brush 255 170 176 186); good = (MW-Brush 255 120 220 140); bad = (MW-Brush 255 255 140 120)
  warn = (MW-Brush 255 255 210 90); accent = (MW-Brush 255 150 220 255); line = (MW-Brush 255 60 64 72)
  tile = (MW-Brush 255 32 35 41); tileSel = (MW-Brush 255 44 52 64)
  bgGood = (MW-Brush 255 40 96 56); bgUpgrade = (MW-Brush 255 36 82 120); bgFix = (MW-Brush 255 128 52 40)
}

# ---- settings (settings.json keys market_hotkey, market_win, market_url_prefix; other keys are helper.ps1's) ----
function MW-ReadSettings {
  if (-not (Test-Path -LiteralPath $P.settings)) { return }
  try {
    $j = [IO.File]::ReadAllText($P.settings, $utf8) | ConvertFrom-Json
    if ($j.market_hotkey) { $MW.hotkey = [string]$j.market_hotkey }
    if ($j.market_url_prefix) { $MW.urlPrefix = [string]$j.market_url_prefix }
    if ($j.market_win) {
      foreach ($k in @('x', 'y', 'w', 'h')) { if ($null -ne $j.market_win.$k) { $MW.pos[$k] = [double]$j.market_win.$k } }
      if (@('home', 'market', 'judge') -contains $j.market_win.tab) { $MW.tab = [string]$j.market_win.tab }      # the tab last looked at (user, 12-27)
    }
  } catch { $G.lastError = 'mw-settings: ' + $_.Exception.Message }
  # a size saved by the old (smaller) table window grows to the paper doll minimum; clamp inside screen work area
  $wa = [System.Windows.SystemParameters]::WorkArea
  $maxW = [Math]::Max(900, [Math]::Floor($wa.Width - 40))
  $maxH = [Math]::Max(600, [Math]::Floor($wa.Height - 40))
  if ($MW.pos.w -lt $MwMin.w) { $MW.pos.w = [Math]::Min($MwDefaultPos.w, $maxW) }
  if ($MW.pos.h -lt $MwMin.h) { $MW.pos.h = [Math]::Min($MwDefaultPos.h, $maxH) }
  if ($MW.pos.w -gt $maxW) { $MW.pos.w = $maxW }
  if ($MW.pos.h -gt $maxH) { $MW.pos.h = $maxH }
}

function MW-SavePos {
  try {
    Settings-Put 'market_win' ([ordered]@{ x = [Math]::Round($mwWin.Left); y = [Math]::Round($mwWin.Top); w = [Math]::Round($mwWin.Width); h = [Math]::Round($mwWin.Height); tab = $MW.tab })
  } catch { $G.lastError = 'mw-savepos: ' + $_.Exception.Message }
}

# ---- hotkey "Ctrl+`" -> (mods, vk) ----
function MW-ParseHotkey([string]$spec) {
  $mods = 0x4000   # MOD_NOREPEAT
  $vk = 0
  foreach ($part in ($spec -split '\+')) {
    $t = $part.Trim().ToUpperInvariant()
    if ($t -eq 'CTRL' -or $t -eq 'CONTROL') { $mods = $mods -bor 0x2 }
    elseif ($t -eq 'ALT') { $mods = $mods -bor 0x1 }
    elseif ($t -eq 'SHIFT') { $mods = $mods -bor 0x4 }
    elseif ($t -eq 'WIN') { $mods = $mods -bor 0x8 }
    elseif ($t -match '^F([1-9]|1[0-2])$') { $vk = 0x70 + [int]$Matches[1] - 1 }
    elseif ($t -eq '`' -or $t -eq 'BACKTICK' -or $t -eq 'OEM3') { $vk = 0xC0 }   # VK_OEM_3 (key left of 1)
    elseif ($t -match '^[A-Z0-9]$') { $vk = [int][char]$t }
  }
  return @($mods, $vk)
}

# ---- window ----
function MW-Build {
  # -> everything inside the window, for the window itself and for a picture of it (shot.ps1)
  $outer = New-Object System.Windows.Controls.Border
  $outer.Background = $MwC.bg
  $outer.CornerRadius = New-Object System.Windows.CornerRadius 6
  $dock = New-Object System.Windows.Controls.DockPanel
  $outer.Child = $dock

  # header (drag to move) + close
  $hdr = New-Object System.Windows.Controls.DockPanel
  $hdr.Background = $MwC.head
  $close = New-Object System.Windows.Controls.Button
  $close.Content = '닫기'; $close.Margin = New-Object System.Windows.Thickness 6, 4, 6, 4; $close.Padding = New-Object System.Windows.Thickness 8, 1, 8, 1
  $close.Focusable = $false
  $close.Add_Click({ try { MW-Hide } catch { $G.lastError = 'mw-close: ' + $_.Exception.Message } })
  [System.Windows.Controls.DockPanel]::SetDock($close, 'Right')
  [void]$hdr.Children.Add($close)
  $script:mwTitle = New-Object System.Windows.Controls.TextBlock
  $mwTitle.Foreground = $MwC.text; $mwTitle.Margin = New-Object System.Windows.Thickness 10, 6, 6, 6; $mwTitle.TextWrapping = 'Wrap'
  $mwTitle.Text = 'PoE2 도우미 — 서버에서 받을 때까지 기다리는 중'
  [void]$hdr.Children.Add($mwTitle)
  $hdr.Add_MouseLeftButtonDown({ try { $mwWin.DragMove() } catch { } })
  [System.Windows.Controls.DockPanel]::SetDock($hdr, 'Top')
  [void]$dock.Children.Add($hdr)

  # tab strip (plain non-focusable buttons, not a TabControl, so focus behaves like the other buttons)
  $strip = New-Object System.Windows.Controls.StackPanel
  $strip.Orientation = 'Horizontal'; $strip.Margin = New-Object System.Windows.Thickness 10, 6, 10, 0
  foreach ($t in @(@('home', '컨텐츠', '컨텐츠 시작과 화면 표시 켜고 끄기'), @('market', '장비·추천', '장비 15칸·칸별 약점·강화·Sonnet 추천 변경'),
                   @('judge', '최근 판정', '마지막으로 복사한 아이템의 판정과 검색 링크'))) {
    $b = MW-Btn $t[1] $true $t[0] $t[2]
    $b.Margin = New-Object System.Windows.Thickness 0, 0, 4, 0; $b.FontSize = 14; $b.Padding = New-Object System.Windows.Thickness 14, 3, 14, 4
    $b.Add_Click({ param($s, $e) try { MW-SetTab ([string]$s.Tag) } catch { $G.lastError = 'mw-tab: ' + $_.Exception.Message } })
    [void]$strip.Children.Add($b)
    $sp = New-Object System.Windows.Controls.StackPanel; $sp.Margin = New-Object System.Windows.Thickness 10, 6, 14, 14
    [void]$sp.Children.Add((MW-Tb '서버가 정보를 아직 보내지 않았습니다.' $MwC.dim 12))
    $MW.tabs[$t[0]] = @{ btn = $b; body = $sp }
  }
  $script:mwBody = $MW.tabs.market.body
  [System.Windows.Controls.DockPanel]::SetDock($strip, 'Top')
  [void]$dock.Children.Add($strip)

  $script:mwSv = New-Object System.Windows.Controls.ScrollViewer
  $mwSv.VerticalScrollBarVisibility = 'Auto'; $mwSv.HorizontalScrollBarVisibility = 'Disabled'; $mwSv.Focusable = $false
  [void]$dock.Children.Add($mwSv)
  MW-SetTab $MW.tab
  return $outer
}

function MW-Init {
  MW-ReadSettings
  $script:mwWin = New-Object System.Windows.Window
  $mwWin.WindowStyle = 'None'
  $mwWin.AllowsTransparency = $true
  $mwWin.Background = [System.Windows.Media.Brushes]::Transparent
  $mwWin.ShowInTaskbar = $false
  $mwWin.ShowActivated = $false
  $mwWin.Topmost = $true
  $mwWin.ResizeMode = 'CanResizeWithGrip'
  $mwWin.Title = 'poe2-helper market'
  $mwWin.MinWidth = $MwMin.w; $mwWin.MinHeight = $MwMin.h
  $mwWin.Left = $MW.pos.x; $mwWin.Top = $MW.pos.y; $mwWin.Width = $MW.pos.w; $mwWin.Height = $MW.pos.h
  $mwWin.FontFamily = New-Object System.Windows.Media.FontFamily('Malgun Gothic, Segoe UI')
  $mwWin.FontSize = 13
  CT-Init
  $mwWin.Content = MW-Build

  $script:mwHwnd = (New-Object System.Windows.Interop.WindowInteropHelper($mwWin)).EnsureHandle()
  # WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW: clicks work, focus stays with the game (no WS_EX_TRANSPARENT: we need clicks)
  $exs = [P2Win]::GetWindowLong($mwHwnd, -20)
  [void][P2Win]::SetWindowLong($mwHwnd, -20, ($exs -bor 0x80 -bor 0x08000000))
  $mwWin.Add_LocationChanged({ $MW.dirtyPos = $true; $MW.posAt = [DateTime]::UtcNow })
  $mwWin.Add_SizeChanged({ $MW.dirtyPos = $true; $MW.posAt = [DateTime]::UtcNow })

  # global hotkey on the existing message-only window
  $hk = MW-ParseHotkey $MW.hotkey
  if ($hk[1] -ne 0) { $MW.hotkeyOk = $clip.RegHotkey([uint32]$hk[0], [uint32]$hk[1]) }
  $G.hotkeySeen = $clip.HotkeyHits

  # tray icon
  try {
    $script:mwTray = New-Object System.Windows.Forms.NotifyIcon
    $mwTray.Icon = [System.Drawing.SystemIcons]::Information
    $mwTray.Text = 'PoE2 도우미 창 (' + $MW.hotkey + ')'
    $menu = New-Object System.Windows.Forms.ContextMenuStrip
    $i1 = $menu.Items.Add('도우미 창 열기/닫기'); $i1.Add_Click({ try { MW-Toggle } catch { $G.lastError = 'mw-tray: ' + $_.Exception.Message } })
    $i2 = $menu.Items.Add('창 위치 초기화'); $i2.Add_Click({ try { MW-ResetPos } catch { $G.lastError = 'mw-tray: ' + $_.Exception.Message } })
    $i3 = $menu.Items.Add('오버레이 다시 그리기'); $i3.Add_Click({ try { $G.v2sig = $null; $G.lastMtime = [DateTime]::MinValue; $G.lastId = $null } catch { } })
    $mwTray.ContextMenuStrip = $menu
    $mwTray.Add_MouseClick({ param($src, $ev) if ($ev.Button -eq [System.Windows.Forms.MouseButtons]::Left) { try { MW-Toggle } catch { $G.lastError = 'mw-tray: ' + $_.Exception.Message } } })
    $mwTray.Visible = $true
    $MW.tray = $true
  } catch { $G.lastError = 'mw-tray: ' + $_.Exception.Message }
}

function MW-Show {
  if (-not $mwWin.IsVisible) { if ($MW.tab -eq 'home') { HW-Render }; $mwWin.Show() }          # ShowActivated=false -> SW_SHOWNA, never Activate()
  # HWND_TOPMOST, SWP_NOSIZE|SWP_NOMOVE|SWP_NOACTIVATE (same flags as the overlay)
  [void][P2Win]::SetWindowPos($mwHwnd, [IntPtr](-1), 0, 0, 0, 0, 0x0001 -bor 0x0002 -bor 0x0010)
  $MW.visible = $true
}
function MW-Hide { if ($mwWin.IsVisible) { $mwWin.Hide() }; $MW.visible = $false }
function MW-Toggle {
  # the key: prices on and off while the rune list is on screen, this window everywhere else
  if (Ocr-PinsVisible) { Ocr-PinsHide; Write-State; return }
  $was = $mwWin.IsVisible
  if (MW-Prices) { return }
  if ($was) { MW-Hide } else { MW-Show; $MW.lookAgain = [DateTime]::UtcNow.AddMilliseconds(500) }
  Write-State
}
function MW-Prices {
  # -> $true when the rune list is on screen and its prices went up (this window then makes room)
  $rc = Ocr-TitleSeen
  if (-not $rc) { return $false }
  $was = $mwWin.IsVisible
  if ($was) { MW-Hide; Start-Sleep -Milliseconds 60 }        # until the screen is drawn without it
  if (Ocr-PinScan $rc) { return $true }
  if ($was) { MW-Show }
  return $false
}
function MW-ResetPos {
  $mwWin.Left = $MwDefaultPos.x; $mwWin.Top = $MwDefaultPos.y; $mwWin.Width = $MwDefaultPos.w; $mwWin.Height = $MwDefaultPos.h
  MW-SavePos
}
function MW-Dispose { try { $ISLE.eng.Kill() } catch { }; try { if ($mwTray) { $mwTray.Visible = $false; $mwTray.Dispose() } } catch { } }

function MW-State {
  return @{ visible = [bool]$mwWin.IsVisible; hotkey = $MW.hotkey; hotkey_ok = [bool]$MW.hotkeyOk; tray = [bool]$MW.tray
            shown_id = $MW.shownId; last_open_at = $MW.lastOpenAt
            tab = $MW.tab
            selected = $MW.selected; advisor_sent = $MW.advSent }
}

# ---- ticks ----
function MW-FastTick {
  # hotkey toggle (WM_HOTKEY counted by P2Clip)
  $hits = $clip.HotkeyHits
  $now = [DateTime]::UtcNow
  if ($hits -ne $G.hotkeySeen) { $G.hotkeySeen = $hits; MW-Toggle }
  elseif ($mwWin.IsVisible -and $now -lt $MW.lookAgain) { [void](MW-Prices) }      # the list was still opening when the key was pressed
  if ($mwWin.IsVisible -and $MW.tab -eq 'home' -and (HW-Sig) -ne $MW.homeSig) { HW-Render }
  # flash messages expire
  for ($i = $MW.flash.Count - 1; $i -ge 0; $i--) {
    $f = $MW.flash[$i]
    if ($f.until -lt $now) { $f.tb.Text = ''; $MW.flash.RemoveAt($i) }
  }
  # Sonnet diagnosis: no answer within 90 s -> give the button back
  if ($MW.advPending -and ($now - $MW.advPending.sentAt).TotalSeconds -ge $MW.noRespSec) {
    $MW.advPending = $null; $MW.advMsg = @{ text = '서버 응답 없음(연결 확인)'; until = $now.AddSeconds(10) }
    if ($MW.data) { MW-RenderBody $MW.data }
  }
  # [Sonnet diagnosis] is disabled locally for 60 s after a press
  if ($MW.advBtn -and -not $MW.advBtn.IsEnabled -and -not $MW.advPending -and ($now - $MW.advAt).TotalSeconds -ge $MW.advCooldownSec) { $MW.advBtn.IsEnabled = $true }
  CT-Guard { CT-Tick }
  # save position 1 s after the last move/resize
  if ($MW.dirtyPos -and ($now - $MW.posAt).TotalSeconds -ge 1) { $MW.dirtyPos = $false; MW-SavePos }
}

function MW-FileTick {
  if (-not (Test-Path -LiteralPath $MwPath.market)) { return }
  $mt = [IO.File]::GetLastWriteTimeUtc($MwPath.market)
  if ($mt -eq $MW.mtime) { return }
  $d = Wire-Read 'WindowView' $MwPath.market; if ($null -eq $d) { return }                           # being replaced; next tick
  $MW.mtime = $mt
  if ($d -is [bool] -or $d.id -eq $MW.shownId) { return }
  $MW.data = $d; $MW.prices = Ocr-Prices $d.rune_prices
  MW-ApplyAnswers $d
  MW-Render $d
  $MW.shownId = [string]$d.id
  Write-State
}

function MW-Answer($d, [string]$id) {
  if (-not $d.done -or -not $id) { return $null }
  $pp = $d.done.PSObject.Properties[$id]
  if ($pp) { return $pp.Value }
  return $null
}

function MW-ApplyAnswers($d) {
  # the answer (done) of [Sonnet diagnosis]
  if ($MW.advPending) {
    $ans = MW-Answer $d ($MW.advPending.id)
    if ($ans) { $MW.advPending = $null; $MW.advMsg = @{ text = [string]$ans.msg; until = [DateTime]::UtcNow.AddSeconds(8) } }
  }
}

# ---- drawing helpers ----
function MW-Tb([string]$text, $brush, [double]$size = 0, [string]$weight = '') {
  $tb = New-Object System.Windows.Controls.TextBlock
  $tb.Text = $text
  if ($brush) { $tb.Foreground = $brush } else { $tb.Foreground = $MwC.text }
  if ($size -gt 0) { $tb.FontSize = $size }
  if ($weight) { $tb.FontWeight = $weight }
  $tb.TextWrapping = 'Wrap'
  $tb.VerticalAlignment = 'Center'
  return $tb
}

function MW-Line([string]$text, $brush, [double]$size = 0) {
  # one line, cut with an ellipsis; the full text is the tooltip
  $tb = MW-Tb $text $brush $size
  $tb.TextWrapping = 'NoWrap'; $tb.TextTrimming = 'CharacterEllipsis'
  if ($text) { $tb.ToolTip = $text }
  return $tb
}

function MW-Ago([string]$iso) {
  if (-not $iso) { return '' }
  try {
    $t = [DateTimeOffset]::Parse($iso)
    $m = ([DateTimeOffset]::Now - $t).TotalMinutes
    if ($m -lt 1) { return '방금' } elseif ($m -lt 60) { return ('{0}분 전' -f [int]$m) } elseif ($m -lt 2880) { return ('{0}시간 전' -f [int]($m / 60)) }
    return ('{0}일 전' -f [int]($m / 1440))
  } catch { return '' }
}

function MW-Btn([string]$label, [bool]$enabled, $tag, [string]$tip) {
  $b = New-Object System.Windows.Controls.Button
  $b.Content = $label; $b.IsEnabled = $enabled; $b.Tag = $tag; $b.Focusable = $false
  $b.Margin = New-Object System.Windows.Thickness 4, 0, 0, 0; $b.Padding = New-Object System.Windows.Thickness 8, 1, 8, 1
  if ($tip) { $b.ToolTip = $tip; [System.Windows.Controls.ToolTipService]::SetShowOnDisabled($b, $true) }
  return $b
}

function MW-Section([string]$text) {
  $tb = MW-Tb $text $MwC.accent 12 'SemiBold'
  $tb.Margin = New-Object System.Windows.Thickness 0, 10, 0, 2
  return $tb
}

function MW-Badge([string]$status) {
  $bd = New-Object System.Windows.Controls.Border
  $bd.CornerRadius = New-Object System.Windows.CornerRadius 3
  $bd.Padding = New-Object System.Windows.Thickness 5, 0, 5, 1
  $bd.VerticalAlignment = 'Center'
  $bg = $MwC.bgGood
  if ($status -eq 'upgrade') { $bg = $MwC.bgUpgrade } elseif ($status -eq 'fix') { $bg = $MwC.bgFix }
  $bd.Background = $bg
  $lab = $MwStatus[$status]; if (-not $lab) { $lab = $status; $bd.Visibility = 'Collapsed' }
  $bd.Child = (MW-Tb $lab $MwC.text 11 'SemiBold')
  return $bd
}

function MW-FlashTb($msg) {
  # a status text that clears itself (MW.flash) when $msg = @{ text; until } is still current
  $tb = MW-Tb '' $MwC.accent 11
  $tb.Margin = New-Object System.Windows.Thickness 8, 0, 0, 0
  if ($msg -and $msg.until -gt [DateTime]::UtcNow) { $tb.Text = [string]$msg.text; [void]$MW.flash.Add(@{ tb = $tb; until = $msg.until }) }
  return $tb
}

# ---- data lookups (market.json: header, paper[15], judge, advice, rune_prices, done) ----
function MW-Paper($d, [string]$slot) { foreach ($p in @($d.paper)) { if ($null -ne $p -and [string]$p.slot -eq $slot) { return $p } }; return $null }

function MW-AdvSlot($d, [string]$slot) {
  if ($null -eq $d.advice -or $null -eq $d.advice.slots) { return $null }
  $pp = $d.advice.slots.PSObject.Properties[$slot]
  if ($pp) { return $pp.Value }
  return $null
}

function MW-GearName($p) { return (@($p.name, $p.base) | Where-Object { $_ } | Select-Object -Unique) -join ' · ' }

function MW-SlotStatus($p, $d) {
  # badge: what Sonnet said of the slot, '' when it said nothing
  $a = MW-AdvSlot $d ([string]$p.slot)
  if ($a -and $a.status) { return [string]$a.status }
  return ''
}

function MW-SlotLine($p, $d) {
  $a = MW-AdvSlot $d ([string]$p.slot)
  if ($a -and $a.gap) { return [string]$a.gap }
  return ''
}

function MW-CurSlot($d) {
  # selected slot; default = Sonnet's first priority -> helmet
  if ($MW.selected -and (MW-Paper $d $MW.selected)) { return $MW.selected }
  $cands = @()
  if ($d.advice) { $cands += @($d.advice.priorities) }
  foreach ($c in $cands) { if ($c -and (MW-Paper $d ([string]$c))) { return [string]$c } }
  return 'helmet'
}

# ---- drawing ----
function MW-Render($d) {
  $mwTitle.Text = ('PoE2 도우미 — {0}   [{1}]' -f $(if ($d.header.game_on) { '게임 켜짐' } else { '게임 꺼짐' }), $d.header.hotkey)
  HW-Render
  MW-RenderBody $d
  MW-RenderJudge $d
}

function MW-RenderBody($d) {
  $mwBody.Children.Clear()
  $MW.tiles = @{}
  [void]$mwBody.Children.Add((MW-RenderTop $d))
  if (-not @($d.paper).Count) {
    [void]$mwBody.Children.Add((MW-Tb '서버가 장비 정보를 아직 보내지 않음' $MwC.dim 12))
    return
  }
  $main = New-Object System.Windows.Controls.Grid
  $main.Margin = New-Object System.Windows.Thickness 0, 8, 0, 0
  $c0 = New-Object System.Windows.Controls.ColumnDefinition; $c0.Width = [System.Windows.GridLength]::Auto
  $c1 = New-Object System.Windows.Controls.ColumnDefinition; $c1.Width = New-Object System.Windows.GridLength(1, [System.Windows.GridUnitType]::Star)
  [void]$main.ColumnDefinitions.Add($c0); [void]$main.ColumnDefinitions.Add($c1)
  $MW.paperBox = New-Object System.Windows.Controls.StackPanel
  $MW.paperBox.VerticalAlignment = 'Top'
  $MW.detail = New-Object System.Windows.Controls.StackPanel
  $MW.detail.Margin = New-Object System.Windows.Thickness 14, 0, 0, 0
  MW-Cell $main $MW.paperBox 0
  MW-Cell $main $MW.detail 1
  [void]$mwBody.Children.Add($main)
  MW-RenderPaper $d
  MW-RenderDetail $d
}

function MW-RenderTop($d) {
  $h = $d.header
  $box = New-Object System.Windows.Controls.StackPanel
  if ($h.character) {
    $res = (@($h.res) | ForEach-Object { if ($null -eq $_) { '?' } else { [string][Math]::Round($_) } }) -join '/'
    [void]$box.Children.Add((MW-Tb ('{0} · {1} 받음 · 저항 화/냉/번/카 {2}' -f $h.character, (MW-Ago ([string]$h.taken_at)), $res) $MwC.dim 12))
  }
  $wn = @($h.warnings | Where-Object { $_ })
  if ($wn.Count) { [void]$box.Children.Add((MW-Tb ('점검: ' + ($wn -join ', ')) $MwC.warn 12)) }
  $a = $d.advice
  $line = New-Object System.Windows.Controls.DockPanel
  $line.Margin = New-Object System.Windows.Thickness 0, 4, 0, 0
  $now = [DateTime]::UtcNow
  $can = (-not $MW.advPending) -and (($now - $MW.advAt).TotalSeconds -ge $MW.advCooldownSec)
  $ab = MW-Btn 'Sonnet 진단' $can $null 'Sonnet에게 장비 15칸 종합 진단을 한 번 요청합니다(10~60초). 누른 뒤 60초는 다시 못 누름'
  $ab.Add_Click({ try { MW-AdvisorRun $this } catch { $G.lastError = 'mw-advisor: ' + $_.Exception.Message } })
  $MW.advBtn = $ab
  [System.Windows.Controls.DockPanel]::SetDock($ab, 'Right'); [void]$line.Children.Add($ab)
  $af = MW-FlashTb ($MW.advMsg)
  if ($MW.advPending) { $af.Text = '전송 중…' }
  $ab.Resources['flash'] = $af
  [System.Windows.Controls.DockPanel]::SetDock($af, 'Right'); [void]$line.Children.Add($af)
  if ($null -eq $a -or -not $a.at) {
    $txt = 'Sonnet 진단 없음 — [Sonnet 진단]을 누르면 칸마다 추천 변경이 채워집니다'
    $brush = $MwC.dim
  } else {
    $txt = ('Sonnet 진단({0}): {1}' -f (MW-Ago ([string]$a.at)), $a.overall)
    $brush = $MwC.text
  }
  [void]$line.Children.Add((MW-Tb $txt $brush 13))
  [void]$box.Children.Add($line)
  $sub = @()
  if ($a -and @($a.priorities).Count -gt 0 -and $a.priorities[0]) {
    $names = @($a.priorities | ForEach-Object { $pp = MW-Paper $d ([string]$_); if ($pp) { [string]$pp.ko } else { [string]$_ } })
    $sub += ('우선: ' + ($names -join ' → '))
  }
  if ($sub.Count -gt 0) { [void]$box.Children.Add((MW-Tb ($sub -join ' · ') $MwC.dim 12)) }
  if ($a -and $a.error) {
    [void]$box.Children.Add((MW-Tb ('마지막 진단 실패({0}): {1}' -f (MW-Ago ([string]$a.tried_at)), $a.error) $MwC.warn 12))
  }
  return $box
}

function MW-RenderPaper($d) {
  $box = $MW.paperBox
  $box.Children.Clear()
  $g = New-Object System.Windows.Controls.Grid
  for ($i = 0; $i -lt 5; $i++) {
    $cd = New-Object System.Windows.Controls.ColumnDefinition; $cd.Width = New-Object System.Windows.GridLength $MwTileW
    [void]$g.ColumnDefinitions.Add($cd)
  }
  for ($i = 0; $i -lt 4; $i++) {
    $rd = New-Object System.Windows.Controls.RowDefinition; $rd.Height = [System.Windows.GridLength]::Auto
    [void]$g.RowDefinitions.Add($rd)
  }
  foreach ($p in @($d.paper)) {
    if ($null -eq $p) { continue }
    $cell = $MwCell[[string]$p.slot]
    if (-not $cell) { continue }
    $t = MW-Tile $p $d
    [System.Windows.Controls.Grid]::SetRowSpan($t, [int]$cell[2])
    MW-Cell $g $t ([int]$cell[1]) ([int]$cell[0])
  }
  [void]$box.Children.Add($g)
  MW-MarkTiles $d
}

function MW-Tile($p, $d) {
  $slot = [string]$p.slot
  $b = New-Object System.Windows.Controls.Border
  $b.Background = $MwC.tile; $b.BorderBrush = $MwC.line; $b.BorderThickness = New-Object System.Windows.Thickness 1
  $b.CornerRadius = New-Object System.Windows.CornerRadius 4
  $b.Margin = New-Object System.Windows.Thickness 3; $b.Padding = New-Object System.Windows.Thickness 6, 4, 6, 5
  $b.Tag = $slot; $b.Cursor = [System.Windows.Input.Cursors]::Hand
  $sp = New-Object System.Windows.Controls.StackPanel
  $top = New-Object System.Windows.Controls.DockPanel
  $badge = MW-Badge (MW-SlotStatus $p $d)
  [System.Windows.Controls.DockPanel]::SetDock($badge, 'Right'); [void]$top.Children.Add($badge)
  [void]$top.Children.Add((MW-Line ([string]$p.ko) $MwC.dim 11))
  [void]$sp.Children.Add($top)
  $name = '(빈 칸)'; $tip = ''
  if ($p.name) { $name = [string]$p.name; $tip = MW-GearName $p }
  $nt = MW-Line $name $MwC.text 12; $nt.FontWeight = 'SemiBold'; $nt.Margin = New-Object System.Windows.Thickness 0, 2, 0, 0
  if ($tip) { $nt.ToolTip = $tip }
  [void]$sp.Children.Add($nt)
  $ln = MW-SlotLine $p $d
  if ($ln) { [void]$sp.Children.Add((MW-Line $ln $MwC.dim 11)) }
  $b.Child = $sp
  $b.Add_MouseLeftButtonUp({ try { MW-Select ([string]$this.Tag) } catch { $G.lastError = 'mw-tile: ' + $_.Exception.Message } })
  $MW.tiles[$slot] = $b
  return $b
}

function MW-MarkTiles($d) {
  $cur = MW-CurSlot $d
  foreach ($k in @($MW.tiles.Keys)) {
    $t = $MW.tiles[$k]
    if ($k -eq $cur) { $t.BorderBrush = $MwC.accent; $t.Background = $MwC.tileSel; $t.BorderThickness = New-Object System.Windows.Thickness 2 }
    else { $t.BorderBrush = $MwC.line; $t.Background = $MwC.tile; $t.BorderThickness = New-Object System.Windows.Thickness 1 }
  }
}

function MW-Select([string]$slot) {
  # tile click: only the selection and the detail panel change (no request to the server)
  $MW.selected = $slot
  if (-not $MW.data) { return }
  MW-MarkTiles $MW.data
  MW-RenderDetail $MW.data
}

function MW-RenderDetail($d) {
  $box = $MW.detail
  if ($null -eq $box) { return }
  $box.Children.Clear()
  $slot = MW-CurSlot $d
  $p = MW-Paper $d $slot
  if ($null -eq $p) { [void]$box.Children.Add((MW-Tb '칸 정보 없음' $MwC.dim 12)); return }
  $title = New-Object System.Windows.Controls.DockPanel
  $bd = MW-Badge (MW-SlotStatus $p $d)
  [System.Windows.Controls.DockPanel]::SetDock($bd, 'Right'); [void]$title.Children.Add($bd)
  [void]$title.Children.Add((MW-Tb ('{0} ({1})' -f $p.ko, $slot) $MwC.text 15 'SemiBold'))
  [void]$box.Children.Add($title)

  # 1) equipped
  [void]$box.Children.Add((MW-Section '현재 장착'))
  if ($p.name) {
    [void]$box.Children.Add((MW-Tb ('{0}  ({1})' -f (MW-GearName $p), $p.rarity) $MwC.text 13))
    foreach ($m in @($p.lines)) { if ($m) { [void]$box.Children.Add((MW-Tb ('· ' + [string]$m) $MwC.dim 12)) } }
  } else { [void]$box.Children.Add((MW-Tb '(빈 칸)' $MwC.dim 12)) }
  if ($p.card) { [void]$box.Children.Add((MW-Section '제작')); [void]$box.Children.Add((MW-PlanCard $p.card.title $p.card.lines)) }

  # 2) Sonnet recommended change
  [void]$box.Children.Add((MW-Section '추천 변경 (Sonnet)'))
  $a = MW-AdvSlot $d $slot
  if ($a -and ($a.status -or $a.recommend)) {
    $l1 = New-Object System.Windows.Controls.StackPanel; $l1.Orientation = 'Horizontal'
    if ($a.status) { [void]$l1.Children.Add((MW-Badge ([string]$a.status))) }
    $gt = MW-Tb (' ' + [string]$a.gap) $MwC.text 13; [void]$l1.Children.Add($gt)
    [void]$box.Children.Add($l1)
    if ($a.recommend) { [void]$box.Children.Add((MW-Tb ([string]$a.recommend) $MwC.text 13)) }
    $tm = @($a.target | Where-Object { $_ })
    if ($tm.Count -gt 0) { [void]$box.Children.Add((MW-Tb ('목표 옵션: ' + ($tm -join ', ')) $MwC.accent 12)) }
  } elseif ($d.advice -and $d.advice.at) {
    [void]$box.Children.Add((MW-Tb '이 칸은 진단 없음' $MwC.dim 12))
  } else {
    [void]$box.Children.Add((MW-Tb 'Sonnet 진단 없음 — 위 [Sonnet 진단]' $MwC.dim 12))
  }
}

function MW-ListButtons($sl) {
  # full result list per query (8th plan): one button per search query, opened on the trade site
  $qs = @($sl.links | Where-Object { $null -ne $_ -and $_.url })
  if ($qs.Count -eq 0) { return $null }
  $wp = New-Object System.Windows.Controls.WrapPanel
  $wp.Margin = New-Object System.Windows.Thickness 0, 3, 0, 0
  $lf = MW-Tb '' $MwC.accent 11; $lf.Margin = New-Object System.Windows.Thickness 6, 0, 2, 0
  foreach ($q in $qs) {
    $lab = '전체 목록: ' + [string]$q.label; if ($null -ne $q.total) { $lab += ' ' + [string]$q.total }
    $tip = '검색한 조건 그대로 거래소 결과 페이지를 엽니다 — 사이트에서 필터를 바꿔 다시 검색할 수 있습니다(로그인 필요). ' + (MW-Ago ([string]$sl.at)) + ' 조건'
    $lb = MW-Btn $lab $true @{ trade_url = [string]$q.url } $tip
    $lb.Margin = New-Object System.Windows.Thickness 0, 2, 4, 2
    $lb.Resources['flash'] = $lf
    $lb.Add_Click({ try { MW-OpenTrade $this } catch { $G.lastError = 'mw-list: ' + $_.Exception.Message } })
    [void]$wp.Children.Add($lb)
  }
  [void]$wp.Children.Add($lf)
  return $wp
}

function MW-ModRow($l) {
  # one affix line: side | tier | name | value | tag (second line of a hybrid affix has empty side and tier)
  $g = New-Object System.Windows.Controls.Grid
  $g.Margin = New-Object System.Windows.Thickness 0, 1, 0, 1
  foreach ($w in @(38, 48)) { $cd = New-Object System.Windows.Controls.ColumnDefinition; $cd.Width = New-Object System.Windows.GridLength $w; [void]$g.ColumnDefinitions.Add($cd) }
  $cd = New-Object System.Windows.Controls.ColumnDefinition; $cd.Width = New-Object System.Windows.GridLength(1, [System.Windows.GridUnitType]::Star); [void]$g.ColumnDefinitions.Add($cd)
  foreach ($w in @(84, 40)) { $cd = New-Object System.Windows.Controls.ColumnDefinition; $cd.Width = New-Object System.Windows.GridLength $w; [void]$g.ColumnDefinitions.Add($cd) }
  $fg = @($MwC.dim, $MwC.accent, $MwC.text, $MwC.text, $MwC.dim)
  $v = @($(if ($l.side) { @{ P = '접두'; S = '접미' }[[string]$l.side] }), $l.tier, $l.text, $l.value, $l.tag)
  for ($i = 0; $i -lt 5; $i++) {
    $tb = MW-Tb ([string]$v[$i]) $fg[$i] 12
    if ($i -eq 3) { $tb.TextAlignment = 'Right'; $tb.Margin = New-Object System.Windows.Thickness 0, 0, 8, 0 }
    MW-Cell $g $tb $i
  }
  return $g
}

function MW-PlanCard([string]$title, $lines) {
  # craft plan: title + typed lines (head = group, path = numbered plan, row = outcome of that plan, note = the rest)
  $card = New-Object System.Windows.Controls.Border
  $card.Background = (MW-Brush 255 28 31 37)
  $card.BorderBrush = $MwC.line
  $card.BorderThickness = New-Object System.Windows.Thickness 1
  $card.CornerRadius = New-Object System.Windows.CornerRadius 6
  $card.Padding = New-Object System.Windows.Thickness 12, 9, 12, 9
  $card.Margin = New-Object System.Windows.Thickness 0, 2, 0, 6
  $sp = New-Object System.Windows.Controls.StackPanel
  $card.Child = $sp
  if ($title) { [void]$sp.Children.Add((MW-Tb $title $MwC.text 13 'SemiBold')) }
  foreach ($l in @($lines | Where-Object { $null -ne $_ })) {
    $k = [string]$l.kind
    if ($k -eq 'mod') { $tb = MW-ModRow $l }
    elseif ($k -eq 'head') { $tb = MW-Tb ([string]$l.text) $MwC.accent 12 'SemiBold'; $tb.Margin = New-Object System.Windows.Thickness 0, 10, 0, 2 }
    elseif ($k -eq 'path') { $tb = MW-Tb ([string]$l.text) $MwC.text 13 'SemiBold'; $tb.Margin = New-Object System.Windows.Thickness 0, 6, 0, 1 }
    elseif ($k -eq 'row') { $tb = MW-Tb ([string]$l.text) $MwC.text 12; $tb.Margin = New-Object System.Windows.Thickness 18, 1, 0, 1 }
    else { $tb = MW-Tb ([string]$l.text) $MwC.dim 12; $tb.Margin = New-Object System.Windows.Thickness 0, 2, 0, 0 }
    [void]$sp.Children.Add($tb)
  }
  return $card
}

function MW-RenderJudge($d) {
  $box = $MW.tabs.judge.body
  $box.Children.Clear(); $box.Width = 900; $box.HorizontalAlignment = 'Left'
  $sl = $d.judge
  if (-not $sl) { [void]$box.Children.Add((MW-Tb '아직 복사한 아이템이 없습니다.' $MwC.dim 13)); return }
  [void]$box.Children.Add((MW-Tb ('{0}  ·  {1}' -f $sl.title, (MW-Ago ([string]$sl.at))) $MwC.text 15 'SemiBold'))
  $tiles = @($sl.tiles | Where-Object { $null -ne $_ })
  if ($tiles.Count -gt 0) {
    $tg = New-Object System.Windows.Controls.Grid
    $tg.Margin = New-Object System.Windows.Thickness 0, 6, 0, 8
    for ($i = 0; $i -lt $tiles.Count; $i++) {
      $cd = New-Object System.Windows.Controls.ColumnDefinition
      $cd.Width = New-Object System.Windows.GridLength(1, [System.Windows.GridUnitType]::Star)
      [void]$tg.ColumnDefinitions.Add($cd)
      $t = $tiles[$i]
      $tone = [string]$t.tone
      $fg = if ($tone -eq 'good') { $MwC.good } elseif ($tone -eq 'bad') { $MwC.bad } elseif ($tone -eq 'accent') { $MwC.accent } elseif ($tone -eq 'dim') { $MwC.dim } else { $MwC.text }
      $bg = if ($tone -eq 'good') { MW-Brush 255 26 46 36 } else { MW-Brush 255 32 36 44 }
      $bd = New-Object System.Windows.Controls.Border
      $bd.Background = $bg; $bd.BorderBrush = $MwC.line; $bd.BorderThickness = New-Object System.Windows.Thickness 1
      $bd.CornerRadius = New-Object System.Windows.CornerRadius 5
      $bd.Padding = New-Object System.Windows.Thickness 10, 7, 10, 7
      $bd.Margin = New-Object System.Windows.Thickness 0, 0, ($(if ($i -lt $tiles.Count - 1) { 6 } else { 0 })), 0
      $tsp = New-Object System.Windows.Controls.StackPanel
      [void]$tsp.Children.Add((MW-Tb ([string]$t.k) $MwC.dim 11))
      [void]$tsp.Children.Add((MW-Tb ([string]$t.v) $fg 14 'SemiBold'))
      if ($t.sub) { [void]$tsp.Children.Add((MW-Tb ([string]$t.sub) $MwC.text 12)) }
      $bd.Child = $tsp
      [System.Windows.Controls.Grid]::SetColumn($bd, $i)
      [void]$tg.Children.Add($bd)
    }
    [void]$box.Children.Add($tg)
    foreach ($l in @($sl.extra | Where-Object { $_ })) { $tb = MW-Tb ([string]$l) $MwC.text 13; $tb.Margin = New-Object System.Windows.Thickness 2, 0, 0, 8; [void]$box.Children.Add($tb) }
  } else { foreach ($l in @($sl.lines)) { [void]$box.Children.Add((MW-Tb ([string]$l) $MwC.text 13)) } }
  $lists = MW-ListButtons $sl
  if ($lists) { [void]$box.Children.Add($lists) }
  if (@($sl.card).Count) { [void]$box.Children.Add((MW-Section '제작 길')); [void]$box.Children.Add((MW-PlanCard '' $sl.card)) }
}

function MW-Cell($g, $el, [int]$col, [int]$row = 0) {
  [System.Windows.Controls.Grid]::SetColumn($el, $col); [System.Windows.Controls.Grid]::SetRow($el, $row)
  [void]$g.Children.Add($el)
}

function MW-Flash($btn, [string]$text, [int]$sec = 3) {
  $fl = $btn.Resources['flash']
  if (-not $fl) { return }
  $fl.Text = $text
  [void]$MW.flash.Add(@{ tb = $fl; until = [DateTime]::UtcNow.AddSeconds($sec) })
}

# ---- buttons ----
function MW-OpenTrade($btn) {
  $url = [string]$btn.Tag.trade_url
  if (-not $url.StartsWith($MW.urlPrefix) -or $url -notmatch '^[\x21-\x7e]+$') {
    $G.lastError = 'mw-open: URL 거부 ' + $url.Substring(0, [Math]::Min(80, $url.Length))
    MW-Flash $btn '열지 않음(주소 확인 실패)'
    return
  }
  Start-Process $url
  $MW.lastOpenAt = (Get-Date).ToString('o')
  MW-Flash $btn '브라우저에서 필터를 확인하세요(로그인 필요)' 6
}

function MW-AdvisorRun($btn) {
  # [Sonnet diagnosis]: one request, then the button stays disabled for 60 s (the server also refuses within 60 s)
  if ($MW.advPending -or ([DateTime]::UtcNow - $MW.advAt).TotalSeconds -lt $MW.advCooldownSec) { return }
  $id = MW-AppendReq 'advisor_run'
  $MW.advSent++
  $MW.advAt = [DateTime]::UtcNow
  $MW.advPending = @{ id = $id; sentAt = [DateTime]::UtcNow }
  $btn.IsEnabled = $false
  $fl = $btn.Resources['flash']; if ($fl) { $fl.Text = '전송 중…' }
}

function MW-AppendReq([string]$kind, $press, [string]$ask) {
  # one JSON line to req.jsonl (rotated past 2 MB); the server reads it through the reader stream. $press: what was done in the small content window. $ask: the map engine's question, JSON as it came. -> request id
  $id = '{0}-{1}' -f [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds(), (Get-Random -Maximum 99999)
  if ($press) { $press.id = $id; $press.content = $CT.id; $press.run = $CT.run; $press.cancel = [bool]$press.cancel; $press = New-Dto 'PanelPress' $press }
  $line = (New-Dto 'PcRequest' @{ id = $id; ts = (Get-Date).ToString('yyyy-MM-ddTHH:mm:ss.fffzzz'); kind = $kind; press = $press }) | ConvertTo-Json -Compress -Depth 6
  if ($ask) { $line = $line.Replace('"ask":null', '"ask":' + ($ask -replace '[\r\n]+', ' ')) }
  if ((Test-Path -LiteralPath $MwPath.req) -and ((Get-Item -LiteralPath $MwPath.req).Length -gt 2MB)) {
    if (Test-Path -LiteralPath $MwPath.req1) { Remove-Item -LiteralPath $MwPath.req1 -Force }
    Move-Item -LiteralPath $MwPath.req -Destination $MwPath.req1
  }
  [IO.File]::AppendAllText($MwPath.req, $line + "`n", $utf8)
  return $id
}

# ---- tabs ----
function MW-SetTab([string]$tab) {
  if ($MW.tab -ne $tab) { $MW.tab = $tab; $MW.dirtyPos = $true; $MW.posAt = [DateTime]::UtcNow }      # saved with the window's place
  if ($tab -eq 'home') { HW-Render }
  $mwSv.Content = $MW.tabs[$tab].body
  $mwSv.ScrollToTop()
  foreach ($k in $MW.tabs.Keys) { $MW.tabs[$k].btn.FontWeight = $(if ($k -eq $tab) { 'Bold' } else { 'Normal' }) }
}

# ---- first tab: contents at the left, switches at the right ----
$HwSwitch = @(
  @{ id = 'tree'; name = '패시브 노드 안내'; text = '패시브 화면을 열 때마다 보입니다.' }
  @{ id = 'judge'; name = '아이템 복사 판정'; text = '복사하면 시세와 끼울지를 보여 줍니다.' }
  @{ id = 'info'; name = '짧은 알림'; text = '처리 결과를 20초쯤 띄웁니다.' }
  @{ id = 'timer'; name = '완벽한 타격 타이머' }
  @{ id = 'sound'; name = '타이머 소리'; under = $true }
  @{ id = 'deathcap'; name = '사망 화면 캡처' })

function HW-Copied {
  # the last copied item in one line, or $null
  if (-not $MW.data) { return $null }
  $sl = $MW.data.judge
  if (-not $sl) { return $null }
  return (@($sl.title, (MW-Ago ([string]$sl.at)), $(if (@($sl.tiles).Count) { $sl.tiles[0].v } elseif (@($sl.lines).Count) { $sl.lines[0] })) | Where-Object { $_ }) -join ' · '
}

function HW-Sig { return (@($HwSwitch | ForEach-Object { SW-On $_.id }) + @($CT.run, $G.ovHidden, $G.stale.Count, (HW-Copied))) -join '|' }      # drawn again when this changes

function HW-Render {
  $box = $MW.tabs.home.body
  $box.Children.Clear()
  $MW.homeSig = HW-Sig
  if ($G.stale.Count) { [void]$box.Children.Add((MW-Tb $DtoOld $MwC.bad 15 'SemiBold')) }
  $g = New-Object System.Windows.Controls.Grid
  foreach ($w in @(3, 2)) { $cd = New-Object System.Windows.Controls.ColumnDefinition; $cd.Width = New-Object System.Windows.GridLength($w, [System.Windows.GridUnitType]::Star); [void]$g.ColumnDefinitions.Add($cd) }
  $left = New-Object System.Windows.Controls.StackPanel; $left.Margin = New-Object System.Windows.Thickness 0, 4, 20, 0
  $right = New-Object System.Windows.Controls.StackPanel; $right.Margin = New-Object System.Windows.Thickness 0, 4, 0, 0
  MW-Cell $g $left 0; MW-Cell $g $right 1
  [void]$box.Children.Add($g)

  foreach ($c in $CtList) { [void]$left.Children.Add((HW-Content $c)) }
  $n = MW-Tb '룬형태 조합 시세는 판이 열려 있을 때 같은 키(Ctrl+백틱)로 켜고 끕니다.' $MwC.dim 13
  $n.Margin = New-Object System.Windows.Thickness 4, 8, 0, 18; [void]$left.Children.Add($n)
  $row = New-Object System.Windows.Controls.DockPanel
  $txt = HW-Copied
  if ($txt) {
    $b = HW-Button '자세히' $CtC.btn 14 { param($s, $e) CT-Guard { MW-SetTab 'judge' } }
    [System.Windows.Controls.DockPanel]::SetDock($b, 'Right'); [void]$row.Children.Add($b)
  } else { $txt = '아직 복사한 아이템이 없습니다.' }
  $sp = New-Object System.Windows.Controls.StackPanel; $sp.VerticalAlignment = 'Center'
  [void]$sp.Children.Add((MW-Tb '마지막으로 복사한 아이템' $MwC.dim 12)); [void]$sp.Children.Add((MW-Tb $txt $MwC.text 15 'SemiBold'))
  [void]$row.Children.Add($sp)
  [void]$left.Children.Add((HW-Card $row))

  foreach ($o in $HwSwitch) { [void]$right.Children.Add((HW-Switch $o (SW-On $o.id))) }
  $b = HW-Button $(if ($G.ovHidden) { '화면 표시 다시 보이기 (Alt+백틱)' } else { '화면 표시 모두 숨기기 (Alt+백틱)' }) $(if ($G.ovHidden) { $CtC.hit } else { $CtC.btn }) 14 { param($s, $e) CT-Guard { Hide-All (-not $G.ovHidden) } }
  $b.Margin = New-Object System.Windows.Thickness 0, 12, 0, 0; [void]$right.Children.Add($b)
}

function HW-Card($child) {
  $bd = New-Object System.Windows.Controls.Border
  $bd.Background = $MwC.tile; $bd.BorderBrush = $MwC.line; $bd.BorderThickness = New-Object System.Windows.Thickness 1
  $bd.CornerRadius = New-Object System.Windows.CornerRadius 6; $bd.Padding = New-Object System.Windows.Thickness 18, 14, 16, 14; $bd.Margin = New-Object System.Windows.Thickness 0, 0, 0, 10
  $bd.Child = $child
  return $bd
}

function HW-Button([string]$text, $bg, [double]$size, [scriptblock]$do) {
  # acts when the mouse button is let go, so the game does not get half a click when the window goes away
  $b = CT-Button $text $null $bg $null
  $b.Child.FontSize = $size; $b.Child.TextAlignment = 'Center'; $b.Padding = New-Object System.Windows.Thickness ($size * 1.4), ($size * 0.5), ($size * 1.4), ($size * 0.6)
  $b.Margin = New-Object System.Windows.Thickness 14, 0, 0, 0; $b.VerticalAlignment = 'Center'
  if ($do) { $b.Cursor = [System.Windows.Input.Cursors]::Hand; $b.Add_MouseLeftButtonUp($do) }
  return $b
}

function HW-Content($c) {
  $row = New-Object System.Windows.Controls.DockPanel
  if ($c.soon) { $b = HW-Button '준비 중' $CtC.btn 18 $null; $row.Opacity = 0.5 }
  elseif ($CT.run) { $b = HW-Button '끝내기' $CtC.hit 18 { param($s, $e) CT-Guard { CT-End } } }
  else { $b = HW-Button '시작' $CtC.main 18 { param($s, $e) CT-Guard { CT-Start $s.Tag } } }
  $b.Tag = $c.id
  [System.Windows.Controls.DockPanel]::SetDock($b, 'Right'); [void]$row.Children.Add($b)
  $sp = New-Object System.Windows.Controls.StackPanel; $sp.VerticalAlignment = 'Center'
  [void]$sp.Children.Add((MW-Tb $c.name $MwC.text 22 'Bold'))
  $t = MW-Tb $c.text $MwC.dim 14; $t.Margin = New-Object System.Windows.Thickness 0, 4, 0, 0; [void]$sp.Children.Add($t)
  [void]$row.Children.Add($sp)
  return (HW-Card $row)
}

function HW-Switch($o, [bool]$on) {
  $row = New-Object System.Windows.Controls.DockPanel
  $track = New-Object System.Windows.Controls.Border
  $track.Width = 46; $track.Height = 24; $track.CornerRadius = New-Object System.Windows.CornerRadius 12; $track.VerticalAlignment = 'Center'
  $track.Background = $(if ($on) { MW-Brush 255 46 150 90 } else { MW-Brush 255 84 90 100 })
  $dot = New-Object System.Windows.Shapes.Ellipse; $dot.Width = 18; $dot.Height = 18; $dot.Fill = $MwC.text; $dot.Margin = New-Object System.Windows.Thickness 3, 0, 3, 0
  $dot.HorizontalAlignment = $(if ($on) { 'Right' } else { 'Left' }); $track.Child = $dot
  $say = MW-Tb $(if ($on) { '켬' } else { '끔' }) $(if ($on) { $MwC.good } else { $MwC.dim }) 13; $say.Margin = New-Object System.Windows.Thickness 10, 0, 8, 0
  [System.Windows.Controls.DockPanel]::SetDock($track, 'Right'); [void]$row.Children.Add($track)
  [System.Windows.Controls.DockPanel]::SetDock($say, 'Right'); [void]$row.Children.Add($say)
  $sp = New-Object System.Windows.Controls.StackPanel; $sp.VerticalAlignment = 'Center'
  [void]$sp.Children.Add((MW-Tb $o.name $MwC.text 15 'SemiBold'))
  if ($o.text) { [void]$sp.Children.Add((MW-Tb $o.text $MwC.dim 12)) }
  [void]$row.Children.Add($sp)
  $bd = HW-Card $row
  $bd.Padding = New-Object System.Windows.Thickness 14, 8, 12, 9; $bd.Margin = New-Object System.Windows.Thickness $(if ($o.under) { 26 } else { 0 }), 0, 0, 6
  $bd.Tag = $o.id; $bd.Cursor = [System.Windows.Input.Cursors]::Hand
  $bd.Add_MouseLeftButtonUp({ param($s, $e) CT-Guard { SW-Set $s.Tag (-not (SW-On $s.Tag)); HW-Render } })
  return $bd
}

# ==== small content window (CT-) ====
# [시작] in the first tab hides this window and shows a small one at the top left of the game at once, then tells the server (req.jsonl kind=content).
# the server answers with content.json: text, progress, buttons, a list to choose from, marks to draw over the map (app/pc/screen.py panel).
# Every opening has its own number (run); an answer with another number is late and is dropped. Only a demo (run demo-*) may open the window from the server.
# Two windows: the panel (takes clicks, never focus) and a click-through layer for marks that stand still (with anchors P2Eye shows them).
# No window that takes the mouse is ever laid over the game (user 2026-12-27: one lay over the buttons and could not be left). While a point is asked for (CT.pick) a small ring goes with the
# pointer and takes the one left click; [취소], Esc, a right click or 10 s cancel, and over our own windows the ring is gone. Nothing is sent to the game.
# The expedition is read by a program of its own (isle.ps1); for it the eye below stays shut.
# Places in content.json are for a 1080 high game window and scale with its height.
# The eye (P2Eye): reads the game screen on a thread of its own below normal priority. No hook, no input, nothing sent to the game.
# While the payload has anchors (icons on the map and where they were), it finds how far the map has moved and moves one picture of all marks
#   with it. Icons are compared with their pictures (17 px at 1080), clear parts and parts under our own marks and panel left out. At least 5 icons and
#   half of those seen must agree within 2 px, else the frame does not count; two such frames in a row hide the marks and the whole view is searched.
# Places are kept in game window pixels; k = window height / 1080. CT-Check plays saved screens through the same code.
$CtCc = New-Object System.CodeDom.Compiler.CompilerParameters
$CtCc.CompilerOptions = '/optimize+ /unsafe'; $CtCc.ReferencedAssemblies.AddRange(@('System.dll', 'System.Core.dll', 'System.Windows.Forms.dll', 'System.Drawing.dll')); $CtCc.GenerateInMemory = $true
Add-Type -CompilerParameters $CtCc -TypeDefinition @'
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Windows.Forms;

// one icon picture as a weighted list of its pixels
unsafe class P2Stamp {
  readonly int[] _x, _y, _o; readonly float[] _w, _b, _g, _r; readonly float _sw, _power;
  public P2Stamp(float[] rgba, int n, int stride) {
    var at = new List<int>(); float sum = 0, sw = 0;
    var w = new float[n * n];
    for (int i = 0; i < w.Length; i++) { float a = rgba[i * 4 + 3]; w[i] = a * a < 0.25f ? 0 : a * a; if (w[i] > 0) { at.Add(i); sw += w[i]; sum += w[i] * (rgba[i * 4] + rgba[i * 4 + 1] + rgba[i * 4 + 2]); } }
    int c = at.Count; _x = new int[c]; _y = new int[c]; _o = new int[c]; _w = new float[c]; _b = new float[c]; _g = new float[c]; _r = new float[c]; _sw = sw; float mean = sum / (sw * 3);
    for (int j = 0; j < c; j++) {
      int i = at[j]; _x[j] = i % n - n / 2; _y[j] = i / n - n / 2; _o[j] = _y[j] * stride + _x[j] * 4; _w[j] = w[i];
      float r = rgba[i * 4] - mean, g = rgba[i * 4 + 1] - mean, b = rgba[i * 4 + 2] - mean; _power += w[i] * (r * r + g * g + b * b); _r[j] = r * w[i]; _g[j] = g * w[i]; _b[j] = b * w[i];
    }
  }
  public float Score(byte* c) {
    float s = 0, q = 0, m = 0;
    for (int i = 0; i < _o.Length; i++) { byte* p = c + _o[i]; float b = p[0], g = p[1], r = p[2]; s += _w[i] * (b + g + r); q += _w[i] * (b * b + g * g + r * r); m += _b[i] * b + _g[i] * g + _r[i] * r; }
    return m / (float)Math.Sqrt(Math.Max(q - s * s / (_sw * 3), 1) * _power);
  }
  // the same without the covered pixels; -2 when less than 60 % is left. cover: side x side bytes, (cx, cy) = the icon's middle in it
  public float Score(byte* c, byte[] cover, int side, int cx, int cy) {
    float s = 0, q = 0, m = 0, w = 0, t = 0, tt = 0;
    for (int i = 0; i < _o.Length; i++) {
      if (cover[(cy + _y[i]) * side + cx + _x[i]] != 0) continue;
      byte* p = c + _o[i]; float b = p[0], g = p[1], r = p[2], v = _w[i]; w += v; s += v * (b + g + r); q += v * (b * b + g * g + r * r); m += _b[i] * b + _g[i] * g + _r[i] * r;
      t += _b[i] + _g[i] + _r[i]; tt += (_b[i] * _b[i] + _g[i] * _g[i] + _r[i] * _r[i]) / v;
    }
    if (w < 0.6f * _sw) return -2;
    return (m - s * t / (w * 3)) / (float)Math.Sqrt(Math.Max(q - s * s / (w * 3), 1) * Math.Max(tt - t * t / (w * 3), 1));
  }
}

public unsafe class P2Eye {
  class Icon { public P2Stamp Full, Half; }
  class Anchor { public string Name; public double X, Y; public Icon Icon; }
  class Ink { public byte[] A; public int W, H, X, Y; public long Until; }        // our marks as they are, or just were, on the screen
  struct Hit { public double X, Y; public float S; public string Name; }
  public const double L = 215, T = 12, W = 1330, H = 900;       // the looked-at part of the game window at 1080: without the fixed words and buttons
  const float Floor = 0.6f;
  readonly Dictionary<string, byte[]> _png = new Dictionary<string, byte[]>(); readonly Dictionary<string, Icon> _icons = new Dictionary<string, Icon>();
  readonly object _lock = new object(); readonly List<string> _log = new List<string>(); readonly Stopwatch _clock = Stopwatch.StartNew();
  double _k = 1; int _left, _top; public Rectangle View; Rectangle _panel;
  public volatile bool Open, Hide; public volatile uint GamePid;      // Hide: the small window is not on screen now, so neither are the marks

  int S(double v) { return (int)Math.Round(v * _k); }
  public void AddIcon(string name, byte[] png) { _png[name] = png; }
  public int Icons { get { return _png.Count; } }
  public void Place(int left, int top, int height) {
    lock (_lock) {
      double k = height / 1080.0; bool same = k == _k && View.Width > 0; _left = left; _top = top; if (same) return;
      _k = k; View = new Rectangle(S(L), S(T), S(W), S(H)); _icons.Clear(); _found = false; _known = false;
      foreach (Anchor a in _anchors) a.Icon = Get(a.Name);
    }
  }
  public void Panel(int w, int h) { if (w != _panel.Width || h != _panel.Height) _panel = new Rectangle(0, 0, w, h); }
  void Say(string s) { if (_log.Count >= 60) _log.RemoveAt(20); _log.Add(DateTime.Now.ToString("HH:mm:ss.f ") + s); }
  public string[] Log() { lock (_lock) return _log.ToArray(); }

  Icon Get(string name) {
    Icon ic; byte[] png; if (_icons.TryGetValue(name, out ic)) return ic; if (!_png.TryGetValue(name, out png)) return null;
    int n = S(17) | 1; var full = new float[n * n * 4];
    using (var src = new Bitmap(new MemoryStream(png))) using (var im = new Bitmap(n, n, PixelFormat.Format32bppArgb)) {
      using (Graphics g = Graphics.FromImage(im)) using (var at = new ImageAttributes()) {
        g.CompositingMode = CompositingMode.SourceCopy; g.InterpolationMode = InterpolationMode.HighQualityBicubic; g.PixelOffsetMode = PixelOffsetMode.HighQuality; at.SetWrapMode(WrapMode.TileFlipXY);
        g.DrawImage(src, new Rectangle(0, 0, n, n), 0, 0, src.Width, src.Height, GraphicsUnit.Pixel, at);
      }
      for (int i = 0; i < n * n; i++) { Color c = src.Width == n && src.Height == n ? src.GetPixel(i % n, i / n) : im.GetPixel(i % n, i / n); full[i * 4] = c.R; full[i * 4 + 1] = c.G; full[i * 4 + 2] = c.B; full[i * 4 + 3] = c.A / 255f; }
    }
    int m = (n / 4) * 2 + 1; var half = new float[m * m * 4];                     // half size, between the two ways an icon can lie on the half grid
    for (int y = 0; y < m; y++) for (int x = 0; x < m; x++) {
      float a = 0, r = 0, g = 0, b = 0, all = 0;
      for (int j = -1; j <= 1; j++) for (int i = -1; i <= 1; i++) {
        int fx = (x - m / 2) * 2 + i + n / 2, fy = (y - m / 2) * 2 + j + n / 2; float q = (2 - Math.Abs(i)) * (2 - Math.Abs(j)); all += q; if (fx < 0 || fy < 0 || fx >= n || fy >= n) continue;
        int o = (fy * n + fx) * 4; float v = q * full[o + 3]; a += v; r += v * full[o]; g += v * full[o + 1]; b += v * full[o + 2];
      }
      int h = (y * m + x) * 4; if (a > 0) { half[h] = r / a; half[h + 1] = g / a; half[h + 2] = b / a; half[h + 3] = a / all; }
    }
    ic = new Icon { Full = new P2Stamp(full, n, View.Width * 4), Half = new P2Stamp(half, m, View.Width / 2 * 4) }; _icons[name] = ic; return ic;
  }

  // ---- how far the map has moved ----
  List<Anchor> _anchors = new List<Anchor>(); string _key = "";
  double _sx, _sy, _vx, _vy; bool _found, _known; int _fails; long _lostAt, _tryAt; string _why = "";
  readonly List<Ink> _inks = new List<Ink>(); Ink _on;
  public int Frames, Missed, Losses, Searches; public double SearchMax, FindMax, WorkMs, WorkMax, GrabMs, GrabMax; public string Why;
  public bool Following { get { return _anchors.Count > 0; } }
  public bool Found { get { return _found; } }
  public double[] Shift { get { return _found && _fails == 0 ? new double[] { Math.Round(_sx / _k, 1), Math.Round(_sy / _k, 1) } : null; } }

  // anchors: icon names and places at 1080 as on the picture the marks were made for. The same anchors again keep the place
  public void Marks(string[] names, double[] xs, double[] ys, byte[] pic, int w, int h, int x, int y) {
    byte[] ink = pic == null ? null : Wider(pic, w, h);
    lock (_lock) {
      var key = new StringBuilder(); var list = new List<Anchor>();
      for (int i = 0; i < names.Length; i++) { key.Append(names[i] + xs[i] + "," + ys[i] + ";"); list.Add(new Anchor { Name = names[i], X = xs[i], Y = ys[i], Icon = Get(names[i]) }); }
      if (key.ToString() != _key) {
        _key = key.ToString(); _anchors = list; _found = false; _known = false; _fails = 0; _lostAt = _clock.ElapsedMilliseconds; _tryAt = 0; var no = new List<string>();
        foreach (Anchor a in list) if (a.Icon == null && !no.Contains(a.Name)) no.Add(a.Name);
        if (list.Count > 0) Say("anchors " + list.Count + (no.Count > 0 ? ", no picture for " + string.Join(" ", no.ToArray()) : "")); if (list.Count == 0) Why = null;
      }
      _pic = pic; _pw = w; _ph = h; _px0 = x; _py0 = y; _newPic = true; _ink = ink;
    }
    _wake.Set();
  }

  // where our marks are, 2 px wider: along the rows, then along the columns
  static byte[] Wider(byte[] pic, int w, int h) {
    var a = new byte[w * h]; var b = new byte[w * h]; var done = new int[w];      // done: up to where it is filled
    for (int j = 0; j < h; j++) { int o = j * w, end = 0; for (int i = 0; i < w; i++) if (pic[(o + i) * 4 + 3] != 0) { for (int u = Math.Max(end, i - 2); u < Math.Min(w, i + 3); u++) a[o + u] = 1; end = i + 3; } }
    for (int j = 0; j < h; j++) for (int i = 0; i < w; i++) if (a[j * w + i] != 0) { for (int v = Math.Max(done[i], j - 2); v < Math.Min(h, j + 3); v++) b[v * w + i] = 1; done[i] = j + 3; }
    return b;
  }

  // marks and panel in the square of this side around (x, y) of the view -> null when there is nothing
  byte[] Cover(int x, int y, int side) {
    int x0 = x - side / 2 + View.X, y0 = y - side / 2 + View.Y; byte[] c = null;
    if (_panel.Width > 0 && _panel.IntersectsWith(new Rectangle(x0, y0, side, side))) { c = new byte[side * side]; for (int j = Math.Max(0, -y0); j < side && y0 + j < _panel.Height; j++) for (int i = Math.Max(0, -x0); i < side && x0 + i < _panel.Width; i++) c[j * side + i] = 1; }
    foreach (Ink k in _inks) {
      if (x0 >= k.X + k.W || y0 >= k.Y + k.H || x0 + side <= k.X || y0 + side <= k.Y) continue;
      for (int j = Math.Max(0, k.Y - y0); j < side && y0 + j < k.Y + k.H; j++) for (int i = Math.Max(0, k.X - x0); i < side && x0 + i < k.X + k.W; i++) if (k.A[(y0 + j - k.Y) * k.W + x0 + i - k.X] != 0) { if (c == null) c = new byte[side * side]; c[j * side + i] = 1; }
    }
    return c;
  }

  static bool Vote(List<double[]> d, out double x, out double y, out int n) {
    x = y = 0; n = 0; int best = -1;
    for (int i = 0; i < d.Count; i++) { int c = 0; foreach (double[] e in d) if (Math.Abs(e[0] - d[i][0]) <= 2 && Math.Abs(e[1] - d[i][1]) <= 2) c++; if (c > n) { n = c; best = i; } }
    if (best < 0) return false;
    foreach (double[] e in d) if (Math.Abs(e[0] - d[best][0]) <= 2 && Math.Abs(e[1] - d[best][1]) <= 2) { x += e[0]; y += e[1]; }
    x /= n; y /= n; return true;
  }

  // the anchors to look for at this shift: with room for the wide look around them, the nearest to the middle first; near the edges only when there are few
  List<Anchor> Seen(double sx, double sy) { List<Anchor> a = Seen(sx, sy, S(34)); return a.Count >= 8 ? a : Seen(sx, sy, S(4)); }
  List<Anchor> Seen(double sx, double sy, int r) {
    int e = r + S(17) / 2 + 2; var a = new List<Anchor>(); double cx = View.X + View.Width / 2, cy = View.Y + View.Height / 2;
    foreach (Anchor k in _anchors) { double x = k.X * _k + sx - View.X, y = k.Y * _k + sy - View.Y; if (k.Icon != null && x > e && y > e && x < View.Width - e && y < View.Height - e) a.Add(k); }
    a.Sort((p, q) => (Math.Abs(p.X * _k + sx - cx) + Math.Abs(p.Y * _k + sy - cy)).CompareTo(Math.Abs(q.X * _k + sx - cx) + Math.Abs(q.Y * _k + sy - cy)));
    if (a.Count > 16) a.RemoveRange(16, a.Count - 16); return a;
  }

  // looks at each known place only, r around where it should be
  bool Near(byte* px, double sx, double sy, int r, out double x, out double y) {
    int st = View.Width * 4, rim = S(17) / 2 + 2, side = 2 * (r + rim) + 1, step = r > 8 ? 2 : 1; var d = new List<double[]>(); var seen = Seen(sx, sy); int hid = 0, room = r + rim;
    foreach (Anchor a in seen) {
      int ax = (int)Math.Round(a.X * _k + sx) - View.X, ay = (int)Math.Round(a.Y * _k + sy) - View.Y, bx = 0, by = 0; if (ax < room || ay < room || ax >= View.Width - room || ay >= View.Height - room) continue; float top = -3; byte[] c = Cover(ax, ay, side); P2Stamp f = a.Icon.Full;
      for (int j = -r; j <= r; j += step) for (int i = -r; i <= r; i += step) { byte* p = px + (ay + j) * st + (ax + i) * 4; float s = c == null ? f.Score(p) : f.Score(p, c, side, r + rim + i, r + rim + j); if (s > top) { top = s; bx = i; by = j; } }
      if (step == 2) { int qx = bx, qy = by; for (int j = Math.Max(-r, qy - 1); j <= Math.Min(r, qy + 1); j++) for (int i = Math.Max(-r, qx - 1); i <= Math.Min(r, qx + 1); i++) { byte* p = px + (ay + j) * st + (ax + i) * 4; float s = c == null ? f.Score(p) : f.Score(p, c, side, r + rim + i, r + rim + j); if (s > top) { top = s; bx = i; by = j; } } }
      if (top == -2) hid++; else if (top >= Floor) d.Add(new double[] { ax + bx + View.X - a.X * _k, ay + by + View.Y - a.Y * _k });
    }
    int n; Vote(d, out x, out y, out n); _why = "seen " + seen.Count + ", under marks " + hid + ", alike " + d.Count + ", agree " + n;
    return n >= 5 && n >= 0.5 * d.Count && (r > 8 || (Math.Abs(x - sx) < r - 0.5 && Math.Abs(y - sy) < r - 0.5));      // at the edge of the small look the best may lie outside
  }

  // the whole view: icons at half size first, then their exact places, then the shift most of them agree on
  bool Everywhere(byte* px, out double x, out double y) {
    int w = View.Width / 2, h = View.Height / 2, st = View.Width * 4; var half = new byte[w * h * 4]; var hits = new List<Hit>(); var kinds = new Dictionary<string, int>(); x = y = 0;
    fixed (byte* q = half) {
      for (int j = 0; j < h; j++) { byte* a = px + 2 * j * st, b = a + st, o = q + j * w * 4; for (int i = 0; i < w; i++, a += 8, b += 8, o += 4) { o[0] = (byte)((a[0] + a[4] + b[0] + b[4]) >> 2); o[1] = (byte)((a[1] + a[5] + b[1] + b[5]) >> 2); o[2] = (byte)((a[2] + a[6] + b[2] + b[6]) >> 2); } }
      foreach (Anchor a in _anchors) if (a.Icon != null) { int c; kinds.TryGetValue(a.Name, out c); kinds[a.Name] = c + 1; }
      var names = new List<string>(kinds.Keys); names.Sort((a, b) => kinds[b].CompareTo(kinds[a])); int few = 0, many = 0; while (few < names.Count && many < 20) many += kinds[names[few++]]; names.RemoveRange(few, names.Count - few);
      int e = S(17) / 4 + 2, f = S(17) / 2 + 4; var sc = new float[w * h];
      foreach (string name in names) {
        Icon ic = _icons[name]; for (int j = e; j < h - e; j++) for (int i = e; i < w - e; i++) sc[j * w + i] = ic.Half.Score(q + (j * w + i) * 4);
        var top = new List<Hit>();
        for (int j = e + 2; j < h - e - 2; j++) for (int i = e + 2; i < w - e - 2; i++) {
          float s = sc[j * w + i]; if (s < 0.4f) continue; bool peak = true; for (int v = -2; v <= 2 && peak; v++) for (int u = -2; u <= 2; u++) if (sc[(j + v) * w + i + u] > s) { peak = false; break; }
          if (peak) top.Add(new Hit { X = 2 * i, Y = 2 * j, S = s });
        }
        top.Sort((a, b) => b.S.CompareTo(a.S)); if (top.Count > 150) top.RemoveRange(150, top.Count - 150);
        foreach (Hit t in top) {
          int tx = (int)t.X, ty = (int)t.Y, bx = 0, by = 0; float best = -3; if (tx < f || ty < f || tx >= View.Width - f || ty >= View.Height - f) continue;
          for (int j = -2; j <= 3; j++) for (int i = -2; i <= 3; i++) { float s = ic.Full.Score(px + (ty + j) * st + (tx + i) * 4); if (s > best) { best = s; bx = tx + i; by = ty + j; } }
          if (best >= Floor) hits.Add(new Hit { X = bx + View.X, Y = by + View.Y, S = best, Name = name });
        }
      }
    }
    var d = new List<double[]>(); foreach (Hit t in hits) foreach (Anchor a in _anchors) if (a.Name == t.Name) d.Add(new double[] { t.X - a.X * _k, t.Y - a.Y * _k });
    int n; Vote(d, out x, out y, out n); _why = "whole view: " + hits.Count + " icons, agree " + n; return n >= 5;
  }

  // one picture of the view -> is the place known on it. The part of it that Part gave is enough. Time is given, so saved screens can be played through the same code
  public bool Step(byte[] px, long now) {
    lock (_lock) fixed (byte* p = px) {
      Frames++; _inks.RemoveAll(k => k != _on && now > k.Until); double x = 0, y = 0; bool ok = false;
      if (_found) {
        double gx = _fails == 0 ? _sx + _vx : _sx, gy = _fails == 0 ? _sy + _vy : _sy;
        ok = Near(p, gx, gy, S(4), out x, out y) || Near(p, _sx, _sy, S(34), out x, out y);
        if (ok) { _vx = _fails == 0 ? x - _sx : 0; _vy = _fails == 0 ? y - _sy : 0; }
      } else if (now >= _tryAt) {
        long t0 = _clock.ElapsedMilliseconds; Searches++;
        ok = _known && Near(p, _sx, _sy, S(34), out x, out y);
        if (!ok && Everywhere(p, out x, out y)) { double x2, y2; ok = Near(p, x, y, S(4), out x2, out y2); x = x2; y = y2; }
        t0 = _clock.ElapsedMilliseconds - t0; SearchMax = Math.Max(SearchMax, t0); _tryAt = now + t0 + (now - _lostAt < 5000 ? 150 : 700);
        if (ok) { FindMax = Math.Max(FindMax, now - _lostAt); _vx = _vy = 0; Say("found after " + (now - _lostAt) + " ms, moved " + (x / _k).ToString("0") + "," + (y / _k).ToString("0") + " (" + _why + ")"); }
      }
      if (ok) { _sx = x; _sy = y; _found = _known = true; _fails = 0; Why = null; return true; }
      Missed++; Why = _why;
      if (_found) { if (_fails++ == 0) _lostAt = now; if (_fails >= 2) { _found = false; _tryAt = 0; Losses++; Say("lost at " + (_sx / _k).ToString("0") + "," + (_sy / _k).ToString("0") + " (" + _why + ")"); } }
      return false;
    }
  }

  // ---- the picture of the marks ----
  byte[] _pic, _ink; int _pw, _ph, _px0, _py0, _atX, _atY; bool _newPic, _shown;
  // where the picture belongs now: whole pixels, and it stays while the map moves less than 0.6 px
  bool Where(long now) {
    bool on = _found && _pic != null; int x = _px0 + _atX, y = _py0 + _atY;
    if (on) { if (!_shown || Math.Abs(_sx - _atX) > 0.6) _atX = (int)Math.Round(_sx); if (!_shown || Math.Abs(_sy - _atY) > 0.6) _atY = (int)Math.Round(_sy); }
    if (on && _shown && !_newPic && x == _px0 + _atX && y == _py0 + _atY) return false; if (!on && !_shown) return false;
    if (_on != null) _on.Until = now + 50; _on = null; _shown = on;
    if (on) { _on = new Ink { A = _ink, W = _pw, H = _ph, X = _px0 + _atX, Y = _py0 + _atY }; _inks.Add(_on); }
    return true;
  }
  public int[] Shown { get { return _shown ? new int[] { _atX, _atY } : null; } }
  // the marks on a saved screen, at the place the last Step gave (check only)
  public int[] PaintOn(Bitmap scene, long now) {
    lock (_lock) {
      Where(now); _newPic = false; if (!_shown) return null;
      using (var b = new Bitmap(_pw, _ph, PixelFormat.Format32bppPArgb)) {
        BitmapData d = b.LockBits(new Rectangle(0, 0, _pw, _ph), ImageLockMode.WriteOnly, PixelFormat.Format32bppPArgb); Marshal.Copy(_pic, 0, d.Scan0, _pic.Length); b.UnlockBits(d);
        using (Graphics g = Graphics.FromImage(scene)) g.DrawImage(b, new Rectangle(_px0 + _atX, _py0 + _atY, _pw, _ph));
      }
      return new int[] { _atX, _atY };
    }
  }
  public byte[] Cut(Bitmap b) {                                 // the looked-at part of a saved screen
    var px = new byte[View.Width * View.Height * 4]; BitmapData d = b.LockBits(View, ImageLockMode.ReadOnly, PixelFormat.Format32bppRgb);
    try { for (int y = 0; y < View.Height; y++) Marshal.Copy(new IntPtr(d.Scan0.ToInt64() + (long)y * d.Stride), px, y * View.Width * 4, View.Width * 4); } finally { b.UnlockBits(d); } return px;
  }

  // ---- live: following ----
  class Pane : NativeWindow { public Pane() { CreateHandle(new CreateParams { Caption = "poe2-helper content follow", X = 0, Y = 0, Width = 1, Height = 1, Style = unchecked((int)0x80000000), ExStyle = 0x20 | 0x80000 | 0x80 | 0x08000000 | 0x8 }); } }
  class Eyes : IDisposable {                                    // copies the screen into bytes
    readonly IntPtr _scr = GetDC(IntPtr.Zero), _dc, _dib, _old, _bits; public readonly byte[] Px; readonly int _w;
    public Eyes(int w, int h) { _w = w; Px = new byte[w * h * 4]; _dc = CreateCompatibleDC(_scr); var bi = Info(w, h); _dib = CreateDIBSection(_dc, ref bi, 0, out _bits, IntPtr.Zero, 0); _old = SelectObject(_dc, _dib); }
    public void Look(int left, int top, Rectangle r) {          // r: the part of the picture that is wanted
      if (!BitBlt(_dc, r.X, r.Y, r.Width, r.Height, _scr, left + r.X, top + r.Y, 0x00CC0020)) throw new Exception("BitBlt error " + Marshal.GetLastWin32Error()); GdiFlush();
      for (int y = r.Y; y < r.Bottom; y++) Marshal.Copy(new IntPtr(_bits.ToInt64() + ((long)y * _w + r.X) * 4), Px, (y * _w + r.X) * 4, r.Width * 4);
    }
    public void Dispose() { SelectObject(_dc, _old); DeleteObject(_dib); DeleteDC(_dc); ReleaseDC(IntPtr.Zero, _scr); }
  }
  readonly AutoResetEvent _wake = new AutoResetEvent(false); public string Error; public double CpuMs, OnMs;
  public void Start() { Run(Follow, "follow"); }
  void Run(Action<int> f, string name) {
    var t = new Thread(() => { while (true) { try { f(0); } catch (Exception e) { Error = name + ": " + e.Message; lock (_lock) Say("error " + Error); } Thread.Sleep(3000); } });
    t.IsBackground = true; t.Priority = ThreadPriority.BelowNormal; t.SetApartmentState(ApartmentState.STA); t.Name = "content-" + name; t.Start();
  }
  public byte[][] Saved;                                        // saved pictures of the view, 30 a second, instead of the screen (check only)
  void Look(Eyes e, Rectangle part) { if (Saved == null) e.Look(_left + View.X, _top + View.Y, part); else Buffer.BlockCopy(Saved[(int)(_clock.ElapsedMilliseconds / 33 % Saved.Length)], 0, e.Px, 0, e.Px.Length); }
  public bool InFront() { if (Saved != null) return true; uint p; GetWindowThreadProcessId(GetForegroundWindow(), out p); return p != 0 && p == GamePid; }
  Rectangle Part() {                                            // what this frame needs: around the icons in use, or everything
    lock (_lock) {
      if (!_found) return new Rectangle(0, 0, View.Width, View.Height);
      int e = S(34) + S(17) / 2 + 3 + (int)Math.Max(Math.Abs(_vx), Math.Abs(_vy)) + 1, x0 = View.Width, y0 = View.Height, x1 = 0, y1 = 0;
      foreach (Anchor a in Seen(_sx, _sy)) { int x = (int)(a.X * _k + _sx) - View.X, y = (int)(a.Y * _k + _sy) - View.Y; x0 = Math.Min(x0, x - e); x1 = Math.Max(x1, x + e); y0 = Math.Min(y0, y - e); y1 = Math.Max(y1, y + e); }
      return x1 <= x0 ? new Rectangle(0, 0, View.Width, View.Height) : Rectangle.Intersect(new Rectangle(0, 0, View.Width, View.Height), Rectangle.FromLTRB(x0, y0, x1, y1));
    }
  }
  void Follow(int _) {
    var pane = new Pane(); Eyes eyes = null; Rectangle size = Rectangle.Empty; IntPtr scr = GetDC(IntPtr.Zero), dc = CreateCompatibleDC(scr), dib = IntPtr.Zero, old = IntPtr.Zero; long moved = 0; double cpu0 = Cpu();
    try {
      while (true) {
        bool go = Open && !Hide && Following && View.Width > 0 && InFront(); long a = _clock.ElapsedMilliseconds;
        if (go) {
          if (eyes == null || size != View) { if (eyes != null) eyes.Dispose(); size = View; eyes = new Eyes(size.Width, size.Height); }
          var w = Stopwatch.StartNew(); double sx = _sx, sy = _sy; bool skip; lock (_lock) skip = !_found && a < _tryAt;
          if (!skip) {
            bool was; string key; Rectangle part; lock (_lock) { was = _found; key = _key; part = Part(); }
            Look(eyes, part); double b = w.Elapsed.TotalMilliseconds; lock (_lock) if (was == _found && key == _key && size == View) Step(eyes.Px, a); double c = w.Elapsed.TotalMilliseconds - b;
            GrabMs += b; GrabMax = Math.Max(GrabMax, b); if (was) { WorkMs += c; WorkMax = Math.Max(WorkMax, c); Tracked++; }
          }
          if (Math.Abs(_sx - sx) > 0.6 || Math.Abs(_sy - sy) > 0.6 || _fails > 0) moved = a;
        } else lock (_lock) { if (_found) { _found = false; _lostAt = a; } _tryAt = 0; }
        lock (_lock) {
          if (_newPic && _pic != null && _found) {
            if (dib != IntPtr.Zero) { SelectObject(dc, old); DeleteObject(dib); }
            var bi = Info(_pw, _ph); IntPtr bits; dib = CreateDIBSection(dc, ref bi, 0, out bits, IntPtr.Zero, 0); old = SelectObject(dc, dib); Marshal.Copy(_pic, 0, bits, _pic.Length); GdiFlush();
          }
          bool first = !_shown;
          if (Where(a)) {
            var dst = new POINT { X = _left + _px0 + _atX, Y = _top + _py0 + _atY }; var src = new POINT(); var sz = new POINT { X = _pw, Y = _ph }; var bl = new BLEND { Alpha = (byte)(_shown ? 255 : 0), Format = 1 }; bool ok;
            if (!_shown) ok = ShowWindow(pane.Handle, 0) || true;
            else if (first || _newPic) { ok = UpdateLayeredWindow(pane.Handle, scr, ref dst, ref sz, dc, ref src, 0, ref bl, 2); SetWindowPos(pane.Handle, new IntPtr(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010 | 0x0040); }
            else ok = SetWindowPos(pane.Handle, IntPtr.Zero, dst.X, dst.Y, 0, 0, 0x0001 | 0x0004 | 0x0010);
            if (!ok) Error = "marks window error " + Marshal.GetLastWin32Error(); if (_shown) _newPic = false;
          }
        }
        Application.DoEvents(); double cpu = Cpu();
        if (go) { CpuMs += cpu - cpu0; }
        cpu0 = cpu;
        if (!go) _wake.WaitOne(Open && Following ? 100 : 500); else if (a - moved < 400) Thread.Sleep(DwmFlush() == 0 ? 0 : 7); else Thread.Sleep(25);
        if (go) OnMs += _clock.ElapsedMilliseconds - a;
      }
    } finally { pane.DestroyHandle(); if (eyes != null) eyes.Dispose(); if (dib != IntPtr.Zero) { SelectObject(dc, old); DeleteObject(dib); } DeleteDC(dc); ReleaseDC(IntPtr.Zero, scr); _shown = false; _newPic = true; }
  }
  public int Tracked;
  public void Forget() { lock (_lock) { Frames = Missed = Losses = Searches = Tracked = 0; SearchMax = FindMax = WorkMs = WorkMax = GrabMs = GrabMax = CpuMs = OnMs = 0; Error = null; _log.Clear(); } }
  static double Cpu() { long a, b, k, u; GetThreadTimes(GetCurrentThread(), out a, out b, out k, out u); return (k + u) / 10000.0; }

  static BITMAPINFO Info(int w, int h) { return new BITMAPINFO { biSize = 40, biWidth = w, biHeight = -h, biPlanes = 1, biBitCount = 32 }; }
  [StructLayout(LayoutKind.Sequential)] struct BITMAPINFO { public int biSize, biWidth, biHeight; public short biPlanes, biBitCount; public int biCompression, biSizeImage, biXPels, biYPels, biClrUsed, biClrImportant, colors; }
  [StructLayout(LayoutKind.Sequential)] struct POINT { public int X, Y; }
  [StructLayout(LayoutKind.Sequential, Pack = 1)] struct BLEND { public byte Op, Flags, Alpha, Format; }
  [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
  [DllImport("user32.dll")] static extern IntPtr GetDC(IntPtr h);
  [DllImport("user32.dll")] static extern int ReleaseDC(IntPtr h, IntPtr dc);
  [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr h, int how);
  [DllImport("user32.dll", SetLastError = true)] static extern bool SetWindowPos(IntPtr h, IntPtr after, int x, int y, int cx, int cy, uint f);
  [DllImport("dwmapi.dll")] static extern int DwmFlush();
  [DllImport("kernel32.dll")] static extern IntPtr GetCurrentThread();
  [DllImport("kernel32.dll")] static extern bool GetThreadTimes(IntPtr t, out long created, out long ended, out long kernel, out long user);
  [DllImport("user32.dll", SetLastError = true)] static extern bool UpdateLayeredWindow(IntPtr h, IntPtr scr, ref POINT dst, ref POINT size, IntPtr dc, ref POINT src, int key, ref BLEND b, int flags);
  [DllImport("gdi32.dll")] static extern IntPtr CreateCompatibleDC(IntPtr dc);
  [DllImport("gdi32.dll")] static extern IntPtr CreateDIBSection(IntPtr dc, ref BITMAPINFO bi, uint use, out IntPtr bits, IntPtr sec, uint off);
  [DllImport("gdi32.dll")] static extern IntPtr SelectObject(IntPtr dc, IntPtr o);
  [DllImport("gdi32.dll")] static extern bool DeleteObject(IntPtr o);
  [DllImport("gdi32.dll")] static extern bool DeleteDC(IntPtr dc);
  [DllImport("gdi32.dll")] static extern bool GdiFlush();
  [DllImport("gdi32.dll", SetLastError = true)] static extern bool BitBlt(IntPtr dc, int x, int y, int w, int h, IntPtr src, int sx, int sy, uint op);
}
'@
$CtList = @(
  @{ id = 'expedition'; name = '대탐험'; text = '지도를 읽고 폭약 놓을 자리를 번호로 보여 줍니다.'; engine = $true }      # engine: isle.ps1 reads the map, so the eye here stays shut
  @{ id = 'temple'; name = '바알 사원'; text = '카드 놓을 자리 추천'; soon = $true })      # soon: shown, cannot be started
$CT = @{ run = $null; closed = $null; id = $null; data = $null; sent = $null; note = ''; fold = $false; pick = $null; picked = $null
         mtime = [DateTime]::MinValue; rect = $null; gamePid = [uint32]0; k = 1.0; spin = $null; pickTb = $null; turn = 0; boxes = @()
         eye = $null; markSig = $null; eyeSig = ''; lastEye = $null
         isleTb = $null; aim = $null; aimHwnd = [IntPtr]::Zero; aimHalf = 24; mover = $null; escSeen = 0
         win = $null; hwnd = [IntPtr]::Zero; layer = $null; layerHwnd = [IntPtr]::Zero; grid = $null; canvas = $null }
$CtPath = Join-Path $Dir 'content.json'
$CtIcons = Join-Path $Dir 'content-icons.json'      # {content id: {icon name: png as base64}}, put there by install
$CtC = @{ btn = (MW-Brush 255 58 64 76); main = (MW-Brush 255 36 100 150); hit = (MW-Brush 255 190 130 10); on = (MW-Brush 255 44 74 104); shade = (MW-Brush 205 16 18 22) }
$CtTone = @{ good = $MwC.good; bad = $MwC.bad; dim = $MwC.dim }

function CT-Button([string]$text, $id, $bg, [scriptblock]$do) {
  # drawn as a Border: it reacts on the press itself, so the pressed look is there at once
  $b = New-Object System.Windows.Controls.Border
  $b.Background = $bg; $b.Tag = $id; $b.CornerRadius = New-Object System.Windows.CornerRadius 3
  $b.Padding = New-Object System.Windows.Thickness 9, 3, 9, 4; $b.Margin = New-Object System.Windows.Thickness 0, 5, 5, 0
  $b.Child = (MW-Tb $text $MwC.text 12.5 'SemiBold')
  if ($do) { $b.Add_MouseLeftButtonDown($do) }
  return $b
}

function CT-Panel($d) {
  # -> the whole panel for one payload
  $sent = $CT.sent
  $out = New-Object System.Windows.Controls.Border
  $out.Background = $MwC.bg; $out.CornerRadius = New-Object System.Windows.CornerRadius 5; $out.Width = 272
  $out.BorderBrush = $MwC.line; $out.BorderThickness = New-Object System.Windows.Thickness 1
  [System.Windows.Documents.TextElement]::SetFontFamily($out, (New-Object System.Windows.Media.FontFamily('Malgun Gothic, Segoe UI')))
  $sp = New-Object System.Windows.Controls.StackPanel; $out.Child = $sp

  $head = New-Object System.Windows.Controls.DockPanel; $head.Background = $MwC.head; [void]$sp.Children.Add($head)
  foreach ($h in @(@{ t = '끝내기'; f = { CT-Guard { CT-End } } }, @{ t = $(if ($CT.fold) { '펴기' } else { '접기' }); f = { CT-Guard { $CT.fold = -not $CT.fold; CT-Draw } } })) {
    $b = CT-Button $h.t $null $CtC.btn $h.f
    $b.Padding = New-Object System.Windows.Thickness 7, 1, 7, 2; $b.Margin = New-Object System.Windows.Thickness 0, 4, 4, 4
    [System.Windows.Controls.DockPanel]::SetDock($b, 'Right'); [void]$head.Children.Add($b)
  }
  $CT.spin = MW-Tb '' $MwC.accent 13; $CT.spin.Margin = New-Object System.Windows.Thickness 6, 0, 0, 0
  $t = MW-Tb ([string]$d.title) $MwC.text 14 'Bold'; $t.Margin = New-Object System.Windows.Thickness 9, 0, 0, 1
  $row = New-Object System.Windows.Controls.StackPanel; $row.Orientation = 'Horizontal'
  [void]$row.Children.Add($t); [void]$row.Children.Add($CT.spin); [void]$head.Children.Add($row)
  $CT.pickTb = $null; $CT.isleTb = $null
  CT-Turn $d
  if ($CT.fold) { return $out }

  $body = New-Object System.Windows.Controls.StackPanel; $body.Margin = New-Object System.Windows.Thickness 10, 5, 8, 9; [void]$sp.Children.Add($body)
  foreach ($l in @($d.lines | Where-Object { $_ })) {
    $c = $CtTone[[string]$l.tone]; if (-not $c) { $c = $MwC.text }
    $tb = if ($l.tone -eq 'strong') { MW-Tb ([string]$l.text) $c 15 'Bold' } else { MW-Tb ([string]$l.text) $c 13 }
    $tb.Margin = New-Object System.Windows.Thickness 0, 1, 0, 1; [void]$body.Children.Add($tb)
  }
  if ($null -ne $d.progress) {
    $bar = New-Object System.Windows.Controls.Grid; $bar.Height = 7; $bar.Background = $MwC.line; $bar.Margin = New-Object System.Windows.Thickness 0, 6, 0, 2
    $fill = New-Object System.Windows.Controls.Border; $fill.Background = $MwC.accent; $fill.HorizontalAlignment = 'Left'
    $fill.Width = 252 * [Math]::Max(0, [Math]::Min(100, [double]$d.progress)) / 100
    [void]$bar.Children.Add($fill); [void]$body.Children.Add($bar)
  }
  foreach ($o in @($d.choices | Where-Object { $_ })) {
    $hit = ($sent -and $sent.btn -eq [string]$o.id)
    $b = CT-Button '' ([string]$o.id) $(if ($hit) { $CtC.hit } elseif ($o.on) { $CtC.on } else { $MwC.tile }) { param($s, $e) CT-Guard { CT-Press $s.Tag } }
    $g = New-Object System.Windows.Controls.DockPanel; $b.Child = $g; $b.Margin = New-Object System.Windows.Thickness 0, 3, 0, 0
    $a = MW-Tb $(if ($hit) { '보냄' } elseif ($o.on) { [string][char]0x25CF + ' ' + $o.text } else { [string]$o.text }) $MwC.text 13.5 'Bold'; $a.Width = 74
    [void]$g.Children.Add($a); [void]$g.Children.Add((MW-Tb ([string]$o.note) $MwC.dim 12)); [void]$body.Children.Add($b)
  }
  $bs = New-Object System.Windows.Controls.WrapPanel
  foreach ($o in @($d.buttons | Where-Object { $_ })) {
    $hit = ($sent -and $sent.btn -eq [string]$o.id)
    $b = CT-Button ([string]$o.text) ([string]$o.id) $(if ($hit) { $CtC.hit } elseif ($o.main) { $CtC.main } else { $CtC.btn }) { param($s, $e) CT-Guard { CT-Press $s.Tag } }
    if ($sent -and -not $hit) { $b.Opacity = 0.45 }
    [void]$bs.Children.Add($b)
  }
  if ($bs.Children.Count) { [void]$body.Children.Add($bs) }
  if ($CT.pick) { $CT.pickTb = MW-Tb '' $MwC.warn 13 'SemiBold'; $CT.pickTb.Margin = New-Object System.Windows.Thickness 0, 6, 0, 0; [void]$body.Children.Add($CT.pickTb); [void]$body.Children.Add((CT-Button '취소 (Esc)' $null $CtC.btn { CT-Guard { if ($CT.pick) { CT-PickDone $null } } })) }
  if ($ISLE.on) { $CT.isleTb = MW-Tb '' $MwC.dim 12; $CT.isleTb.Margin = New-Object System.Windows.Thickness 0, 6, 0, 0; [void]$body.Children.Add($CT.isleTb) }
  CT-Turn $d
  if ($CT.note) { $n = MW-Tb $CT.note $MwC.warn 12; $n.Margin = New-Object System.Windows.Thickness 0, 6, 0, 0; [void]$body.Children.Add($n) }
  return $out
}

function CT-Turn($d) {
  # the parts that move by themselves: the turning mark and the seconds left to point
  if ($CT.spin) { $CT.spin.Text = if ($CT.sent -or $d.busy) { [string]([char[]](0x25D0, 0x25D3, 0x25D1, 0x25D2))[$CT.turn % 4] } else { '' } }
  if ($CT.pickTb -and $CT.pick) { $CT.pickTb.Text = '{0} ({1}초)' -f $CT.pick.text, [int][Math]::Max(0, [Math]::Ceiling(($CT.pick.until - [DateTime]::UtcNow).TotalSeconds)) }
  if ($CT.isleTb) { $say = Isle-Say; $CT.isleTb.Text = $say[0]; $CT.isleTb.Foreground = $(if ($say[1]) { $MwC.bad } else { $MwC.dim }) }
}

function CT-Marks($cv, $d) {
  # draws the marks; -> their boxes @(x, y, w, h) at 1080 height, so that a reader of the screen can leave them out
  # images come first, below the rest, and their boxes have a fifth value: only their drawn pixels cover the screen
  $cv.Children.Clear(); $boxes = New-Object System.Collections.ArrayList
  $put = { param($el, [double]$x, [double]$y, [bool]$mid)
    $el.Measure((New-Object System.Windows.Size([double]::PositiveInfinity, [double]::PositiveInfinity)))
    $w = $el.DesiredSize.Width; $h = $el.DesiredSize.Height; if ($mid) { $x -= $w / 2; $y -= $h / 2 }
    [System.Windows.Controls.Canvas]::SetLeft($el, $x); [System.Windows.Controls.Canvas]::SetTop($el, $y); [void]$cv.Children.Add($el)
    [void]$boxes.Add(@([int][Math]::Floor($x), [int][Math]::Floor($y), [int][Math]::Ceiling($w + 1), [int][Math]::Ceiling($h + 1)))
  }
  foreach ($m in @($d.marks | Where-Object { $_.kind -eq 'image' }) + @($d.marks | Where-Object { $_ -and $_.kind -ne 'image' })) {
    if ($m.kind -eq 'image') {
      $im = New-Object System.Windows.Media.Imaging.BitmapImage; $im.BeginInit(); $im.CacheOption = 'OnLoad'; $im.StreamSource = New-Object IO.MemoryStream (, [Convert]::FromBase64String($m.png)); $im.EndInit()
      $el = New-Object System.Windows.Controls.Image; $el.Source = $im; $el.Stretch = 'Fill'; $el.Width = [double]$m.w; $el.Height = [double]$m.h
      [System.Windows.Controls.Canvas]::SetLeft($el, [double]$m.x); [System.Windows.Controls.Canvas]::SetTop($el, [double]$m.y); [void]$cv.Children.Add($el)
      [void]$boxes.Add(@([int][Math]::Floor($m.x), [int][Math]::Floor($m.y), [int][Math]::Ceiling($m.w + 1), [int][Math]::Ceiling($m.h + 1), 'image'))
      continue
    }
    $col = (New-Object System.Windows.Media.BrushConverter).ConvertFromString($(if ($m.color) { [string]$m.color } else { '#ffe000' }))
    if ($m.kind -eq 'line') {
      $pts = New-Object System.Windows.Media.PointCollection
      foreach ($q in $m.points) { $pts.Add((New-Object System.Windows.Point([double]$q[0], [double]$q[1]))) }
      foreach ($pen in @(@(6, $CtC.shade), @(3, $col))) {
        $pl = New-Object System.Windows.Shapes.Polyline; $pl.Points = $pts; $pl.StrokeThickness = $pen[0]; $pl.Stroke = $pen[1]; $pl.StrokeLineJoin = 'Round'; [void]$cv.Children.Add($pl)
      }
      for ($i = 1; $i -lt $pts.Count; $i++) {
        $a = $pts[$i - 1]; $b = $pts[$i]
        [void]$boxes.Add(@([int]([Math]::Min($a.X, $b.X) - 3), [int]([Math]::Min($a.Y, $b.Y) - 3), [int]([Math]::Abs($a.X - $b.X) + 6), [int]([Math]::Abs($a.Y - $b.Y) + 6)))
      }
      continue
    }
    $bd = New-Object System.Windows.Controls.Border
    if ($m.kind -eq 'num') {
      $bd.Width = 24; $bd.Height = 24; $bd.CornerRadius = New-Object System.Windows.CornerRadius 12; $bd.Background = $col; $bd.BorderBrush = $CtC.shade; $bd.BorderThickness = New-Object System.Windows.Thickness 2
      $tb = MW-Tb ([string]$m.n) ([System.Windows.Media.Brushes]::Black) 13 'Bold'; $tb.HorizontalAlignment = 'Center'; $bd.Child = $tb
    } elseif ($m.kind -eq 'dot') {
      $bd.Width = 14; $bd.Height = 14; $bd.CornerRadius = New-Object System.Windows.CornerRadius 7; $bd.Background = $col; $bd.BorderBrush = $CtC.shade; $bd.BorderThickness = New-Object System.Windows.Thickness 2
    } else {
      $bd.Background = $CtC.shade; $bd.CornerRadius = New-Object System.Windows.CornerRadius 3; $bd.Padding = New-Object System.Windows.Thickness 5, 0, 5, 1; $bd.Child = (MW-Tb ([string]$m.text) $col 13 'SemiBold')
    }
    & $put $bd ([double]$m.x) ([double]$m.y) ($m.kind -ne 'text')
  }
  return ,$boxes
}

function CT-Guard([scriptblock]$do) { try { & $do } catch { $G.lastError = 'content: L' + $_.InvocationInfo.ScriptLineNumber + ' ' + $_.Exception.Message } }

function CT-Window([string]$title, [int]$exStyle) {
  $w = New-Object System.Windows.Window
  $w.WindowStyle = 'None'; $w.AllowsTransparency = $true; $w.Background = [System.Windows.Media.Brushes]::Transparent; $w.Topmost = $true
  $w.ShowInTaskbar = $false; $w.ShowActivated = $false; $w.Focusable = $false; $w.ResizeMode = 'NoResize'; $w.Title = $title
  $h = (New-Object System.Windows.Interop.WindowInteropHelper($w)).EnsureHandle()
  [void][P2Win]::SetWindowLong($h, -20, ([P2Win]::GetWindowLong($h, -20) -bor 0x80 -bor 0x08000000 -bor $exStyle))      # TOOLWINDOW | NOACTIVATE
  return @($w, $h)
}

function CT-Init {
  $CT.eye = New-Object P2Eye; $CT.eye.Start()
  $CT.mtime = [IO.File]::GetLastWriteTimeUtc($CtPath)      # what an earlier run left is not shown
  $x = CT-Window 'poe2-helper content' 0
  $CT.win = $x[0]; $CT.hwnd = $x[1]; $CT.win.SizeToContent = 'WidthAndHeight'
  $x = CT-Window 'poe2-helper content marks' 0x20           # TRANSPARENT: clicks go through
  $CT.layer = $x[0]; $CT.layerHwnd = $x[1]
  $CT.grid = New-Object System.Windows.Controls.Grid
  $CT.canvas = New-Object System.Windows.Controls.Canvas; $CT.canvas.IsHitTestVisible = $false
  [void]$CT.grid.Children.Add($CT.canvas); $CT.layer.Content = $CT.grid
  $CT.zoom = New-Object System.Windows.Media.ScaleTransform; $CT.canvas.RenderTransform = $CT.zoom
  # the only other window that takes the mouse: a ring of 48 under the pointer while a point is asked for (CT-Aim)
  $x = CT-Window 'poe2-helper content aim' 0
  $CT.aim = $x[0]; $CT.aimHwnd = $x[1]; $CT.aim.Width = 48; $CT.aim.Height = 48
  $ring = New-Object System.Windows.Shapes.Ellipse; $ring.Stroke = $MwC.warn; $ring.StrokeThickness = 2; $ring.Fill = (MW-Brush 1 0 0 0); $CT.aim.Content = $ring      # a wholly clear pixel gets no click
  # the press is kept until the button is let go, so the game does not get half a click
  $CT.aim.Add_MouseLeftButtonDown({ CT-Guard { if ($CT.pick -and -not $CT.pick.at) { $c = CT-Mouse; $m = $CT.eye.Shift; $CT.pick.at = @([int](($c.X - $CT.rect[0]) / $CT.k), [int](($c.Y - $CT.rect[1]) / $CT.k)); $CT.pick.shift = $(if ($CT.markSig -and $m) { $m }) } } })
  $CT.aim.Add_MouseLeftButtonUp({ CT-Guard { if ($CT.pick -and $CT.pick.at) { CT-PickDone $CT.pick.at } } })
  $CT.aim.Add_MouseRightButtonUp({ CT-Guard { if ($CT.pick) { CT-PickDone $null } } })
  $CT.mover = New-Object System.Windows.Threading.DispatcherTimer "Render"; $CT.mover.Interval = [TimeSpan]::FromMilliseconds(15)
  $CT.mover.Add_Tick({ try { CT-Aim } catch { $G.lastError = 'content-aim: ' + $_.Exception.Message; CT-PickStop } })      # whatever goes wrong, the ring does not stay
  Isle-Init
}

function CT-Start([string]$id) {
  $c = $CtList | Where-Object { $_.id -eq $id } | Select-Object -First 1
  MW-Hide
  if ($G.ovHidden) { Hide-All $false }
  CT-Open ([string][DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()) $c
  $CT.data = @{ title = $c.name; lines = @(@{ text = '준비 중' }) }
  $CT.sent = @{ id = (MW-AppendReq 'content' @{ op = 'start' }); at = [DateTime]::UtcNow; btn = $null; start = $true }
  CT-Draw; CT-Tick
}

function CT-Open([string]$run, $c) {
  $CT.run = $run; $CT.id = $c.id; $CT.fold = $false; $CT.sent = $null; $CT.note = ''; $CT.picked = $null; $CT.rect = $null
  CT-Icons $CT.eye $c.id; $CT.eye.Forget(); $CT.eye.Open = -not $c.engine
  if ($c.engine -and $run -notlike 'demo-*') { Isle-Open }
}

function CT-Icons($eye, [string]$id) {
  if ($eye.Icons -or -not (Test-Path -LiteralPath $CtIcons)) { return }
  $all = ([IO.File]::ReadAllText($CtIcons, $utf8) | ConvertFrom-Json).$id
  if ($all) { foreach ($i in $all.PSObject.Properties) { $eye.AddIcon($i.Name, [Convert]::FromBase64String($i.Value)) } }
}

function CT-End { [void](MW-AppendReq 'content' @{ op = 'end' }); CT-Close }

function CT-Close {
  CT-PickStop; Isle-Close
  $CT.eye.Open = $false; CT-Follow $null
  if ($CT.eye.Frames) { $CT.lastEye = CT-Eye; $CT.lastEye.run = $CT.run }      # kept in helper.debug.json
  $CT.closed = $CT.run; $CT.run = $null; $CT.sent = $null; $CT.data = $null; $CT.boxes = @(); $CT.canvas.Children.Clear()
  CT-Hide; Write-State
}

function CT-Hide { $CT.eye.Hide = $true; $ISLE.eng.Hide = $true; foreach ($w in @($CT.win, $CT.layer)) { if ($w.IsVisible) { $w.Hide() } } }

function CT-Show($w, $h) {
  if (-not $w.IsVisible) { $w.Show(); [void][P2Win]::SetWindowPos($h, [IntPtr](-1), 0, 0, 0, 0, 0x0001 -bor 0x0002 -bor 0x0010) }      # NOSIZE | NOMOVE | NOACTIVATE
}

function CT-Load {
  $mt = [IO.File]::GetLastWriteTimeUtc($CtPath)
  if ($mt -eq $CT.mtime) { return }
  $f = Wire-Read 'ContentFile' $CtPath; if ($null -eq $f) { return }      # being replaced; next tick
  $CT.mtime = $mt
  if ($f -is [bool]) { if ($CT.run) { $CT.note = $DtoOld; CT-Draw }; return }
  $run = [string]$f.run; $d = $f.panel; $ack = $f.ack
  if (-not $d) { if ($CT.run -and $run -eq $CT.run) { CT-Close }; return }
  if ($run -ne $CT.run) {
    if ($run -notlike 'demo-*' -or $run -eq $CT.closed) { return }
    CT-PickStop; Isle-Close; MW-Hide; CT-Open $run $CtList[0]
  }
  if ($CT.sent -and ($CT.sent.start -or (CT-Handled $ack $CT.sent.id))) { $CT.sent = $null }
  $CT.data = $d; $CT.note = ''
  if (-not $d.pick) { CT-PickStop; $CT.picked = $null }
  elseif (-not $CT.pick -and (-not $CT.picked -or (CT-Handled $ack $CT.picked))) { CT-PickStart $d.pick }      # a payload made before the last point was handled does not ask again
  CT-Draw
}

function CT-Draw {
  $CT.win.Content = CT-Panel $CT.data
  if (@($CT.data.anchors | Where-Object { $_ }).Count) { $CT.canvas.Children.Clear() } else { $CT.boxes = CT-Marks $CT.canvas $CT.data }
  CT-Place
  if ($CT.win.IsVisible) { $CT.win.UpdateLayout(); Write-State }
}

function CT-Picture($d, [double]$k) {
  # all marks as one picture: @{ px (Pbgra32); w; h; x; y (place in the game window, pixels); boxes (at 1080) }, or $null without marks
  $cv = New-Object System.Windows.Controls.Canvas; $boxes = CT-Marks $cv $d; if (-not $boxes.Count) { return $null }
  $x0 = 4000; $y0 = 3000; $x1 = -2000; $y1 = -1500      # nothing further out than this is drawn
  foreach ($b in $boxes) { $x0 = [Math]::Min($x0, $b[0]); $y0 = [Math]::Min($y0, $b[1]); $x1 = [Math]::Max($x1, $b[0] + $b[2]); $y1 = [Math]::Max($y1, $b[1] + $b[3]) }
  $x0 = [Math]::Max(-2000, $x0 - 3); $y0 = [Math]::Max(-1500, $y0 - 3); $x1 = [Math]::Min(4000, $x1 + 3); $y1 = [Math]::Min(3000, $y1 + 3); if ($x1 -le $x0 -or $y1 -le $y0) { return $null }
  $px = [int][Math]::Round($x0 * $k); $py = [int][Math]::Round($y0 * $k); $w = [int][Math]::Ceiling(($x1 - $x0) * $k); $h = [int][Math]::Ceiling(($y1 - $y0) * $k)
  [System.Windows.Documents.TextElement]::SetFontFamily($cv, (New-Object System.Windows.Media.FontFamily('Malgun Gothic, Segoe UI')))
  $cv.RenderTransform = New-Object System.Windows.Media.MatrixTransform $k, 0, 0, $k, (-$px), (-$py)
  $size = New-Object System.Windows.Size 10, 10; $cv.Measure($size); $cv.Arrange((New-Object System.Windows.Rect $size)); $cv.UpdateLayout()
  $r = New-Object System.Windows.Media.Imaging.RenderTargetBitmap $w, $h, 96, 96, ([System.Windows.Media.PixelFormats]::Pbgra32); $r.Render($cv)
  $a = New-Object byte[] ($w * $h * 4); $r.CopyPixels($a, $w * 4, 0)
  return @{ px = $a; w = $w; h = $h; x = $px; y = $py; boxes = $boxes }
}

function CT-Follow($d) {
  # hands the marks and their anchors to the eye. Drawn again only when they changed
  $as = @($d.anchors | Where-Object { $_ })
  if (-not $as.Count) { if ($CT.markSig) { $CT.markSig = $null; $CT.eye.Marks(@(), @(), @(), $null, 0, 0, 0, 0) }; return }
  $sig = [string]$CT.k + ($d.marks | ConvertTo-Json -Depth 5 -Compress) + ($as | ConvertTo-Json -Depth 3 -Compress)
  if ($sig -eq $CT.markSig) { return }
  $CT.markSig = $sig; CT-Hand $CT.eye $as (CT-Picture $d $CT.k)
}

function CT-Hand($eye, $as, $p) {
  $CT.boxes = if ($p) { $p.boxes } else { @() }; if (-not $p) { $p = @{ px = $null; w = 0; h = 0; x = 0; y = 0 } }
  $eye.Marks([string[]]@($as | ForEach-Object { [string]$_.icon }), [double[]]@($as | ForEach-Object { [double]$_.x }), [double[]]@($as | ForEach-Object { [double]$_.y }), $p.px, $p.w, $p.h, $p.x, $p.y)
}

function CT-Place {
  $rc = $CT.rect; if (-not $rc) { return }
  $s = 1.0; $src = [System.Windows.PresentationSource]::FromVisual($CT.layer)
  if ($src -and $src.CompositionTarget) { $s = $src.CompositionTarget.TransformFromDevice.M11 }
  $CT.k = ($rc[3] - $rc[1]) / 1080.0; $z = $CT.k * $s
  $CT.win.Content.LayoutTransform = New-Object System.Windows.Media.ScaleTransform $z, $z
  $CT.win.Left = $rc[0] * $s; $CT.win.Top = $rc[1] * $s
  $CT.zoom.ScaleX = $z; $CT.zoom.ScaleY = $z
  $CT.layer.Left = $rc[0] * $s; $CT.layer.Top = $rc[1] * $s; $CT.layer.Width = ($rc[2] - $rc[0]) * $s; $CT.layer.Height = ($rc[3] - $rc[1]) * $s
  $CT.aimHalf = [int](24 / $s); $ISLE.eng.Place($rc[0], $rc[1], $CT.k)
  $CT.eye.Place($rc[0], $rc[1], $rc[3] - $rc[1]); CT-Follow $CT.data
}

function CT-Game {
  # the game window's rectangle while the game is in front, else $null
  $hw = [P2Win]::Fg(); if ($hw -eq [IntPtr]::Zero) { return $null }
  $fg = [P2Win]::PidOf($hw)
  if ($fg -ne $CT.gamePid) {
    try { if ((Get-Process -Id ([int]$fg) -ErrorAction Stop).ProcessName -ne $GameProcess) { return $null } } catch { return $null }
    $CT.gamePid = $fg; $CT.eye.GamePid = $fg; $ISLE.eng.GamePid = $fg
  }
  return [P2Win]::Rect($hw)
}

function CT-Tick {
  CT-Load
  if (-not $CT.run) { return }
  if (-not (Game-Up) -and $CT.run -notlike 'demo-*') { CT-End; return }
  CT-Guard { Isle-Tick }
  $rc = if ($G.ovHidden) { $null } else { CT-Game }
  if (-not $rc -or $rc[3] - $rc[1] -le 0) { if ($CT.pick) { CT-PickDone $null }; if ($CT.win.IsVisible) { CT-Hide; Write-State }; return }
  if ("$rc" -ne "$($CT.rect)") { $CT.rect = $rc; CT-Place }
  $new = -not $CT.win.IsVisible; $under = $CT.layer.IsVisible
  if ($CT.canvas.Children.Count) { CT-Show $CT.layer $CT.layerHwnd } elseif ($CT.layer.IsVisible) { $CT.layer.Hide() }
  CT-Show $CT.win $CT.hwnd; $CT.eye.Hide = $false
  if ($ISLE.on) { $ISLE.eng.Hide = $false; CT-Guard { Isle-Look } }
  if ($CT.layer.IsVisible -and -not $under) { [void][P2Win]::SetWindowPos($CT.hwnd, [IntPtr](-1), 0, 0, 0, 0, 0x0001 -bor 0x0002 -bor 0x0010) }      # the panel stays above the marks
  $CT.turn++; CT-Turn $CT.data
  if ($CT.sent -and ([DateTime]::UtcNow - $CT.sent.at).TotalSeconds -ge 20) { $CT.sent = $null; $CT.note = '20초 동안 답이 없습니다. 다시 눌러 주세요.'; CT-Draw }
  if ($CT.pick -and [DateTime]::UtcNow -ge $CT.pick.until) { CT-PickDone $CT.pick.at }
  if ($new) { $CT.win.UpdateLayout(); Write-State }
  if ($CT.run) { $CT.eye.Panel([int][Math]::Ceiling($CT.win.Content.ActualWidth * $CT.k), [int][Math]::Ceiling($CT.win.Content.ActualHeight * $CT.k)) }
  $sig = '{0}{1}' -f ($null -ne $CT.eye.Shown), $CT.eye.Error
  if ($sig -ne $CT.eyeSig) { $CT.eyeSig = $sig; Write-State }
}

function CT-Press([string]$id) {
  if ($CT.sent) { return }
  CT-PickStop
  CT-Send @{ button = $id }
}

function CT-Send($button) {
  $CT.note = ''
  $button.op = 'press'; $CT.sent = @{ id = (MW-AppendReq 'content' $button); at = [DateTime]::UtcNow; btn = $button.button }
  CT-Draw
}

# ---- one point on the map ----
function CT-PickStart($p) {
  $CT.pick = @{ id = [string]$p.id; text = [string]$p.text; until = [DateTime]::UtcNow.AddSeconds(10); at = $null }
  $CT.fold = $false
  $CT.escSeen = $clip.EscHits; [void]$clip.RegKey(4, 0x4000, 0x1B)      # Esc is ours only until the point is given or not
  $CT.mover.Start()
}

function CT-PickStop {
  if (-not $CT.pick) { return }
  $CT.pick = $null; $clip.UnregKey(4); $CT.mover.Stop(); if ($CT.aim.IsVisible) { $CT.aim.Hide() }
}

function CT-Mouse { return [System.Windows.Forms.Cursor]::Position }

function CT-Aim {
  # keeps the ring under the pointer. Over (or near) our own windows and outside the game there is no ring, so nothing of ours is ever covered by it
  if (-not $CT.pick) { return }
  if ($clip.EscHits -ne $CT.escSeen) { CT-PickDone $null; return }
  $c = CT-Mouse; $rc = $CT.rect; $h = $CT.aimHalf
  $over = $rc -and $CT.win.IsVisible -and $c.X -lt $rc[0] + $CT.win.Content.ActualWidth * $CT.k + $h -and $c.Y -lt $rc[1] + $CT.win.Content.ActualHeight * $CT.k + $h
  if (-not $rc -or $over -or $mwWin.IsVisible -or $c.X -lt $rc[0] -or $c.X -ge $rc[2] -or $c.Y -lt $rc[1] -or $c.Y -ge $rc[3]) { if ($CT.aim.IsVisible) { $CT.aim.Hide() }; return }
  if (-not $CT.aim.IsVisible) { $CT.aim.Show() }
  [void][P2Win]::SetWindowPos($CT.aimHwnd, [IntPtr](-1), ($c.X - $h), ($c.Y - $h), 0, 0, 0x0001 -bor 0x0010)      # NOSIZE | NOACTIVATE
}

function CT-PickDone($at) {
  # with anchors the answer is a place on the picture the marks were made for: what the map has moved since is taken off. shift = $null: not known, x and y are the screen's
  $id = $CT.pick.id; $m = $CT.pick.shift; $follow = [bool]$CT.markSig; CT-PickStop
  $b = @{ button = $id }
  if (-not $at) { $b.cancel = $true } elseif (-not $follow) { $b.x = $at[0]; $b.y = $at[1] }
  else { $b.x = $at[0]; $b.y = $at[1]; $b.shift = $m; if ($m) { $b.x = [int]($at[0] - $m[0]); $b.y = [int]($at[1] - $m[1]) } }
  CT-Send $b
  $CT.picked = $CT.sent.id
}

function CT-Handled($ack, [string]$id) { return [bool]$ack -and [long]([string]$ack).Split('-')[0] -ge [long]$id.Split('-')[0] }      # the ids begin with their time

function CT-Eye {
  # what following did since the window was opened. Pairs of ms are mean and most
  $e = $CT.eye; $avg = { param($sum, $n, $most) , @([Math]::Round($sum / [Math]::Max(1, $n), 1), [Math]::Round($most, 1)) }
  return @{ follow = @{ on = $e.Following; found = ($null -ne $e.Shift); shift = $e.Shift; why = $e.Why; frames = $e.Frames; missed = $e.Missed; lost = $e.Losses; searches = $e.Searches; icons = $e.Icons
                        grab_ms = (& $avg $e.GrabMs ($e.Frames) $e.GrabMax); follow_ms = (& $avg $e.WorkMs $e.Tracked $e.WorkMax); search_ms = [int]$e.SearchMax; find_ms = [int]$e.FindMax
                        seconds = [int]($e.OnMs / 1000); cpu_core_pct = [Math]::Round(100 * $e.CpuMs / [Math]::Max(1, $e.OnMs), 1) }
            error = $e.Error; log = @($e.Log()) }
}

function CT-Check([string]$folder, $d, [bool]$draw) {
  # plays the saved 1920x1080 screens of a folder, in the order of their names and 16 ms apart, through the following above; $d = a payload with anchors and marks.
  # $draw: the marks and the panel are on every screen where they would have been. No window is shown. -> one line per screen: name, x, y (or null), ms, why
  $eye = New-Object P2Eye; $eye.Place(0, 0, 1080); CT-Icons $eye 'expedition'; $p = CT-Picture $d 1.0; CT-Hand $eye $d.anchors $p; $n = 0; $last = $null
  $rows = foreach ($f in @(Get-ChildItem -LiteralPath $folder -Filter 'f*.jpg' | Sort-Object Name)) {
    $b = New-Object System.Drawing.Bitmap $f.FullName; $now = 16 * $n++ + 200
    if ($draw) { [void]$eye.PaintOn($b, $now); $g = [System.Drawing.Graphics]::FromImage($b); $g.FillRectangle([System.Drawing.Brushes]::Black, 0, 0, 274, 220); $g.Dispose(); $eye.Panel(274, 220) }
    if ($n -eq 120) { $m = New-Object IO.MemoryStream; $b.Save($m, [System.Drawing.Imaging.ImageFormat]::Jpeg); $last = [Convert]::ToBase64String($m.ToArray()) }
    $px = $eye.Cut($b); $b.Dispose(); $w = [Diagnostics.Stopwatch]::StartNew(); $ok = $eye.Step($px, $now); $s = $eye.Shift
    '{0} {1} {2} {3:0.00} {4}' -f $f.BaseName, $(if ($ok) { $s[0] } else { 'null' }), $(if ($ok) { $s[1] } else { 'null' }), $w.Elapsed.TotalMilliseconds, $eye.Why
  }
  return @{ rows = @($rows); log = @($eye.Log()); missed = $eye.Missed; lost = $eye.Losses; icons = $eye.Icons; picture = $last; size = @($p.w, $p.h) }
}

. (Join-Path $Dir 'isle.ps1')

function CT-State {
  # panel and marks: rectangles @(x, y, w, h) in game window pixels, empty while not on screen
  $k = $CT.k; $on = [bool]$CT.win.IsVisible; $at = @(0, 0); $marks = $on
  if ($CT.markSig) { $at = $CT.eye.Shown; $marks = $on -and $at; if (-not $at) { $at = @(0, 0) } }
  return @{ eye = (CT-Eye); run = $CT.run; content = $CT.id; visible = $on; fold = $CT.fold; waiting = [bool]$CT.sent; picking = [bool]$CT.pick; isle = (Isle-State); click_through = (([P2Win]::GetWindowLong($CT.layerHwnd, -20) -band 0x20) -ne 0)
            panel = @(if ($on) { @(0, 0, [int][Math]::Ceiling($CT.win.Content.ActualWidth * $k), [int][Math]::Ceiling($CT.win.Content.ActualHeight * $k)) })
            marks = @(if ($marks) { foreach ($b in $CT.boxes) { if ($b.Count -eq 4) { , @([int]($b[0] * $k + $at[0]), [int]($b[1] * $k + $at[1]), [int]($b[2] * $k), [int]($b[3] * $k)) } } }) }
}
