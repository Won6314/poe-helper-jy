# Perfect Strike (완벽한 타격) key-hold timing cue overlay + audio chime (Windows side).
# Dot-sourced by helper.ps1. Pure read-only GetAsyncKeyState polling + in-memory WAV SoundPlayer.
# Does NOT touch the game process, its memory, or inject any input.
#
# Keybinds (default):
#   Right Click (0x02): Stampede (Set 2)
#   W (0x57): Leap Slam (Set 2)
#   E (0x45): Infernal Cry (Set 1)
#   R (0x52): Perfect Strike (Set 1/2, hold -> timing bar + chime)
#   T (0x54): War Banner (Set 1/2, activates Banner ON speed for banner_dur_ms)
#   X (0x58): Manual Weapon Swap (toggles Set 1 <-> Set 2)
#
# Calibration hotkeys (only while PoE2 is foreground):
#   Alt+Up / Alt+Down : +25ms / -25ms on current mode (Set1/2 x Banner ON/OFF), auto-saved to pstimer.json
#   Alt+Shift+R       : toggle timer ON/OFF
#   Alt+Shift+T       : cancel Banner ON timer early (e.g. if T failed due to low Glory)

if (-not ('P2PsTimer' -as [type])) {
  Add-Type -TypeDefinition @'
using System;
using System.IO;
using System.Runtime.InteropServices;

public class P2PsTimer : IDisposable {
  [DllImport("user32.dll")] static extern short GetAsyncKeyState(int vKey);
  [DllImport("winmm.dll", SetLastError=true)] static extern bool PlaySound(IntPtr pszSound, IntPtr hmod, uint fdwSound);
  private const uint SND_SYNC      = 0x0000;
  private const uint SND_ASYNC     = 0x0001;
  private const uint SND_NODEFAULT = 0x0002;
  private const uint SND_MEMORY    = 0x0004;

  // Bit indices (configurable VK codes loaded from pstimer.json "keys")
  public const int B_SET2  = 1 << 0; // Set 2 skill keys (default: Right Click 0x02, W 0x57)
  public const int B_SET1  = 1 << 2; // Set 1 skill keys (default: E 0x45)
  public const int B_HOLD  = 1 << 3; // Hold skill key (default: R 0x52)
  public const int B_BAN   = 1 << 4; // Banner skill key (default: T 0x54)
  public const int B_CTRL  = 1 << 5; // 0x11
  public const int B_ALT   = 1 << 6; // 0x12
  public const int B_SHIFT = 1 << 7; // 0x10
  public const int B_UP    = 1 << 8; // Calibrate +25ms (default: Up 0x26)
  public const int B_DOWN  = 1 << 9; // Calibrate -25ms (default: Down 0x28)
  public const int B_SWAP  = 1 << 10; // Manual Weapon Swap (default: X 0x58)
  public const int B_SFX   = 1 << 11; // Cycle SFX pack with Alt+Shift+S (default: S 0x53)

  public int VkHold = 0x52, VkBanner = 0x54, VkSwap = 0x58, VkSfx = 0x53, VkUp = 0x26, VkDown = 0x28;
  public int[] VkSet1 = new int[] { 0x45 };
  public int[] VkSet2 = new int[] { 0x02, 0x57 };

  private int _prev = 0;
  private GCHandle[] _pins = new GCHandle[5];
  private IntPtr[] _ptrs = new IntPtr[5];
  private bool _disposed = false;
  public int PlayOk = 0;
  public int PlayFail = 0;

  public P2PsTimer() {
    // 3 warm percussive rising ticks (25% / 50% / 75%) + 4th crystalline bell chime (100%)
    byte[][] bufs = new byte[][] {
      MakeTick(587.33, 75, 0.58),  // 0: beat 1 (D5 wood/marimba tap)
      MakeTick(739.99, 75, 0.68),  // 1: beat 2 (F#5)
      MakeTick(880.00, 80, 0.78),  // 2: beat 3 (A5)
      MakeBell(1174.66, 240, 0.92), // 3: beat 4 (D6 crystalline steel-bell chime)
      MakeTick(783.99, 55, 0.48),  // 4: calibration tap
    };
    for (int i = 0; i < bufs.Length; i++) {
      _pins[i] = GCHandle.Alloc(bufs[i], GCHandleType.Pinned);
      _ptrs[i] = _pins[i].AddrOfPinnedObject();
    }
  }

  private static byte[] PackWav(short[] samples, int sr) {
    int n = samples.Length;
    byte[] buf = new byte[44 + n * 2];
    using (var bw = new BinaryWriter(new MemoryStream(buf))) {
      bw.Write(new char[] { 'R','I','F','F' });
      bw.Write(36 + n * 2);
      bw.Write(new char[] { 'W','A','V','E','f','m','t',' ' });
      bw.Write(16);
      bw.Write((short)1);  // PCM
      bw.Write((short)1);  // mono
      bw.Write(sr);
      bw.Write(sr * 2);
      bw.Write((short)2);
      bw.Write((short)16);
      bw.Write(new char[] { 'd','a','t','a' });
      bw.Write(n * 2);
      for (int i = 0; i < n; i++) bw.Write(samples[i]);
    }
    return buf;
  }

  private static byte[] MakeTick(double f, int ms, double vol) {
    int sr = 44100;
    int n = (sr * ms) / 1000;
    int att = (sr * 2) / 1000;
    int tail = (sr * 8) / 1000;
    short[] smp = new short[n];
    for (int i = 0; i < n; i++) {
      double t = (double)i / sr;
      double a = (i < att) ? ((double)i / att) : 1.0;
      if (i > n - tail) a *= (double)(n - i) / tail;
      // Percussive exponential decay: warm fundamental + quick 2nd harmonic + crisp mallet transient
      double s = 0.72 * Math.Sin(2.0 * Math.PI * f * t) * Math.Exp(-t * 48.0)
               + 0.22 * Math.Sin(2.0 * Math.PI * (f * 2.0) * t) * Math.Exp(-t * 115.0)
               + 0.14 * Math.Sin(2.0 * Math.PI * (f * 3.15) * t) * Math.Exp(-t * 360.0);
      smp[i] = (short)(Math.Max(-1.0, Math.Min(1.0, s * vol * a)) * 32760.0);
    }
    return PackWav(smp, sr);
  }

  private static byte[] MakeBell(double f, int ms, double vol) {
    int sr = 44100;
    int n = (sr * ms) / 1000;
    int att = (sr * 2) / 1000;
    int tail = (sr * 18) / 1000;
    short[] smp = new short[n];
    for (int i = 0; i < n; i++) {
      double t = (double)i / sr;
      double a = (i < att) ? ((double)i / att) : 1.0;
      if (i > n - tail) a *= (double)(n - i) / tail;
      // Crystalline parry/bell ping: octave body + fundamental + bright fifth + octave shimmer + metallic strike
      double s = 0.20 * Math.Sin(2.0 * Math.PI * (f * 0.5) * t) * Math.Exp(-t * 18.0)
               + 0.52 * Math.Sin(2.0 * Math.PI * f * t) * Math.Exp(-t * 13.0)
               + 0.30 * Math.Sin(2.0 * Math.PI * (f * 1.5) * t) * Math.Exp(-t * 20.0)
               + 0.16 * Math.Sin(2.0 * Math.PI * (f * 2.0) * t) * Math.Exp(-t * 32.0)
               + 0.10 * Math.Sin(2.0 * Math.PI * (f * 2.756) * t) * Math.Exp(-t * 68.0);
      smp[i] = (short)(Math.Max(-1.0, Math.Min(1.0, s * vol * a)) * 32760.0);
    }
    return PackWav(smp, sr);
  }

  public bool LoadWav(int idx, string path) {
    if (_disposed || idx < 0 || idx >= _pins.Length) return false;
    if (!File.Exists(path)) return false;
    try {
      byte[] data = File.ReadAllBytes(path);
      if (data.Length < 44) return false;
      PlaySound(IntPtr.Zero, IntPtr.Zero, 0);
      if (_pins[idx].IsAllocated) _pins[idx].Free();
      _pins[idx] = GCHandle.Alloc(data, GCHandleType.Pinned);
      _ptrs[idx] = _pins[idx].AddrOfPinnedObject();
      return true;
    } catch { return false; }
  }

  private void PlayIdx(int idx) {
    if (_disposed || idx < 0 || idx >= _ptrs.Length || _ptrs[idx] == IntPtr.Zero) return;
    bool ok = PlaySound(_ptrs[idx], IntPtr.Zero, SND_MEMORY | SND_ASYNC | SND_NODEFAULT);
    if (ok) PlayOk++; else PlayFail++;
  }

  public void PlayBeat(int b) {
    if (b >= 1 && b <= 4) PlayIdx(b - 1);
  }
  public void PlayCal() { PlayIdx(4); }

  public void Dispose() {
    if (_disposed) return;
    _disposed = true;
    try { PlaySound(IntPtr.Zero, IntPtr.Zero, 0); } catch { }
    for (int i = 0; i < _pins.Length; i++) {
      if (_pins[i].IsAllocated) _pins[i].Free();
      _ptrs[i] = IntPtr.Zero;
    }
  }

  public void ResetKeys() { _prev = 0; }

  // Returns [curMask, downEdgeMask, upEdgeMask]
  public int[] Poll() {
    int cur = 0;
    if (VkSet2 != null) foreach (int vk in VkSet2) if (vk > 0 && (GetAsyncKeyState(vk) & 0x8000) != 0) { cur |= B_SET2; break; }
    if (VkSet1 != null) foreach (int vk in VkSet1) if (vk > 0 && (GetAsyncKeyState(vk) & 0x8000) != 0) { cur |= B_SET1; break; }
    if (VkHold > 0 && (GetAsyncKeyState(VkHold) & 0x8000) != 0) cur |= B_HOLD;
    if (VkBanner > 0 && (GetAsyncKeyState(VkBanner) & 0x8000) != 0) cur |= B_BAN;
    if ((GetAsyncKeyState(0x11) & 0x8000) != 0) cur |= B_CTRL;
    if ((GetAsyncKeyState(0x12) & 0x8000) != 0) cur |= B_ALT;
    if ((GetAsyncKeyState(0x10) & 0x8000) != 0) cur |= B_SHIFT;
    if (VkUp > 0 && (GetAsyncKeyState(VkUp) & 0x8000) != 0) cur |= B_UP;
    if (VkDown > 0 && (GetAsyncKeyState(VkDown) & 0x8000) != 0) cur |= B_DOWN;
    if (VkSwap > 0 && (GetAsyncKeyState(VkSwap) & 0x8000) != 0) cur |= B_SWAP;
    if (VkSfx > 0 && (GetAsyncKeyState(VkSfx) & 0x8000) != 0) cur |= B_SFX;
    int down = cur & (~_prev);
    int up   = (~cur) & _prev;
    _prev = cur;
    return new int[] { cur, down, up };
  }
}
'@
}

$PST = @{
  cfgPath      = (Join-Path $Dir 'pstimer.json')
  sfxDir       = (Join-Path $Dir 'sfx')
  capDir       = (Join-Path $Dir 'pscal')
  capLog       = (Join-Path (Join-Path $Dir 'pscal') 'log.jsonl')
  sfxPacks     = @('argon', 'taiko', 'metro', 'count')
  sfxNames     = @{ argon = 'osu! 히트사운드'; taiko = '태고 (동·동·동·딱)'; metro = 'osu! 메트로놈'; count = 'osu! 카운트다운' }
  sfxLoaded    = 0
  cfg          = @{
    enabled       = $false
    sound         = $false
    sfx_pack      = 'argon'
    capture       = $false
    banner_dur_ms = 13530
    window_ms     = 735
    win_ratio     = 0.275
    lead_ms       = 0
    s1_off_ms     = 2340
    s1_on_ms      = 1880
    s2_off_ms     = 2610
    s2_on_ms      = 2085
    y_ratio       = 0.57
    keys          = @{
      hold      = 0x52
      banner    = 0x54
      swap      = 0x58
      set1      = @(0x45)
      set2      = @(0x02, 0x57)
      sfx_cycle = 0x53
      cal_up    = 0x26
      cal_down  = 0x28
    }
  }
  native       = $null
  timer        = $null
  win          = $null
  hwnd         = [IntPtr]::Zero
  lbl          = $null
  track        = $null
  zone         = $null
  fill         = $null
  marker       = $null
  ticks        = @()
  activeSet    = 1
  bannerUntil  = [DateTime]::MinValue
  holding      = $false
  holdStart    = [DateTime]::MinValue
  holdTarget   = 2732
  holdSet      = 1
  holdModeKey  = 's1_off_ms'
  holdModeName = ''
  beatStep     = 0
  flashUntil   = [DateTime]::MinValue
  gamePid      = 0
  pidCheckedAt = [DateTime]::MinValue
  fgOk         = $false
  lastRect     = $null
  count        = 0
  tickCount    = 0
  capSeq       = 0
  pendingCaps  = (New-Object System.Collections.ArrayList)
}

function PsTimer-Snap([string]$outPath, [int[]]$rc) {
  if ($null -eq $rc) { return $false }
  $gw = $rc[2] - $rc[0]; $gh = $rc[3] - $rc[1]
  if ($gw -le 100 -or $gh -le 100) { return $false }
  $cw = [math]::Min($gw, [math]::Max(480, [int]($gw * 0.45)))
  $ch = [math]::Min($gh, [math]::Max(150, [int]($gh * 0.18)))
  $bmp = $null; $gfx = $null
  try {
    $bmp = New-Object System.Drawing.Bitmap $cw, $ch
    $gfx = [System.Drawing.Graphics]::FromImage($bmp)
    $gfx.CopyFromScreen($rc[0], $rc[1], 0, 0, $bmp.Size)
    $bmp.Save($outPath, [System.Drawing.Imaging.ImageFormat]::Png)
    return $true
  } catch {
    $G.lastError = 'pstimer-snap: ' + $_.Exception.Message
    return $false
  } finally {
    if ($null -ne $gfx) { $gfx.Dispose() }
    if ($null -ne $bmp) { $bmp.Dispose() }
  }
}

function PsTimer-LoadSfx([string]$pack) {
  if ($null -eq $PST.native) { return }
  $loaded = 0
  for ($i = 1; $i -le 4; $i++) {
    $fp = Join-Path $PST.sfxDir ('{0}_{1}.wav' -f $pack, $i)
    if ($PST.native.LoadWav($i - 1, $fp)) { $loaded++ }
  }
  $PST.sfxLoaded = $loaded
}

function PsTimer-ApplyKeys {
  if ($null -eq $PST.native) { return }
  $k = $PST.cfg.keys
  if ($null -eq $k) { return }
  if ($null -ne $k.hold)      { $PST.native.VkHold   = [int]$k.hold }
  if ($null -ne $k.banner)    { $PST.native.VkBanner = [int]$k.banner }
  if ($null -ne $k.swap)      { $PST.native.VkSwap   = [int]$k.swap }
  if ($null -ne $k.sfx_cycle) { $PST.native.VkSfx    = [int]$k.sfx_cycle }
  if ($null -ne $k.cal_up)    { $PST.native.VkUp     = [int]$k.cal_up }
  if ($null -ne $k.cal_down)  { $PST.native.VkDown   = [int]$k.cal_down }
  if ($null -ne $k.set1)      { $PST.native.VkSet1   = [int[]]@($k.set1 | ForEach-Object { [int]$_ }) }
  if ($null -ne $k.set2)      { $PST.native.VkSet2   = [int[]]@($k.set2 | ForEach-Object { [int]$_ }) }
}

function PsTimer-LoadCfg {
  if (-not (Test-Path -LiteralPath $PST.cfgPath)) { return }
  try {
    $j = [IO.File]::ReadAllText($PST.cfgPath, $utf8) | ConvertFrom-Json
    foreach ($k in @('enabled','sound','sfx_pack','capture','banner_dur_ms','window_ms','win_ratio','lead_ms','s1_off_ms','s1_on_ms','s2_off_ms','s2_on_ms','y_ratio')) {
      if ($null -ne $j.$k) { $PST.cfg[$k] = $j.$k }
    }
    if ($null -ne $j.keys) {
      foreach ($kn in @('hold','banner','swap','set1','set2','sfx_cycle','cal_up','cal_down')) {
        if ($null -ne $j.keys.$kn) { $PST.cfg.keys[$kn] = $j.keys.$kn }
      }
    }
  } catch { $G.lastError = 'pstimer-load: ' + $_.Exception.Message }
}

function PsTimer-SaveCfg {
  try {
    [IO.File]::WriteAllText($PST.cfgPath, ($PST.cfg | ConvertTo-Json -Compress -Depth 4), $utf8)
  } catch { $G.lastError = 'pstimer-save: ' + $_.Exception.Message }
}

function PsTimer-Set([string]$key, [bool]$on) {
  # 'enabled' and 'sound': the window's switches and Alt+Shift+R
  $PST.cfg[$key] = $on
  if ($key -eq 'enabled') { $PST.holding = $false; if (-not $on) { PsTimer-Hide } }
  PsTimer-SaveCfg
}
function PsTimer-Hide { if ($null -ne $PST.win -and $PST.win.IsVisible) { $PST.win.Hide() } }
function PsTimer-Show {
  if ($G.ovHidden) { return }                                        # "hide all" (helper.ps1)
  if (-not $PST.win.IsVisible) { $PST.win.Show() }
  [void][P2Win]::SetWindowPos($PST.hwnd, [IntPtr](-1), 0, 0, 0, 0, 0x0013) # TOPMOST | NOMOVE | NOSIZE | NOACTIVATE
}

function PsTimer-ModeInfo {
  $now = [DateTime]::UtcNow
  $banOn = ($now -lt $PST.bannerUntil)
  if ($PST.activeSet -eq 2) {
    if ($banOn) { return @('s2_on_ms',  '세트2 · 깃발ON',  [int]$PST.cfg.s2_on_ms,  $true) }
    else        { return @('s2_off_ms', '세트2 · 깃발OFF', [int]$PST.cfg.s2_off_ms, $false) }
  } else {
    if ($banOn) { return @('s1_on_ms',  '세트1 · 깃발ON',  [int]$PST.cfg.s1_on_ms,  $true) }
    else        { return @('s1_off_ms', '세트1 · 깃발OFF', [int]$PST.cfg.s1_off_ms, $false) }
  }
}

function PsTimer-BuildWin {
  $w = New-Object System.Windows.Window
  $w.WindowStyle = 'None'; $w.Title = 'poe2-helper timer'      # the map engine leaves windows of this name out
  $w.AllowsTransparency = $true
  $w.Background = [System.Windows.Media.Brushes]::Transparent
  $w.Topmost = $true
  $w.ShowInTaskbar = $false
  $w.ShowActivated = $false
  $w.ResizeMode = 'NoResize'
  $w.IsHitTestVisible = $false
  $w.Width = 260
  $w.Height = 46

  $bd = New-Object System.Windows.Controls.Border
  $bd.Background = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.Color]::FromArgb(195, 16, 18, 22))
  $bd.BorderBrush = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.Color]::FromArgb(180, 90, 95, 110))
  $bd.BorderThickness = New-Object System.Windows.Thickness(1)
  $bd.CornerRadius = New-Object System.Windows.CornerRadius(5)
  $bd.Padding = New-Object System.Windows.Thickness(8, 4, 8, 6)

  $sp = New-Object System.Windows.Controls.StackPanel
  $lbl = New-Object System.Windows.Controls.TextBlock
  $lbl.FontFamily = New-Object System.Windows.Media.FontFamily('Malgun Gothic')
  $lbl.FontSize = 11.5
  $lbl.FontWeight = 'SemiBold'
  $lbl.Foreground = [System.Windows.Media.Brushes]::White
  $lbl.HorizontalAlignment = 'Center'
  $lbl.Margin = New-Object System.Windows.Thickness(0, 0, 0, 4)

  $track = New-Object System.Windows.Controls.Canvas
  $track.Width = 240
  $track.Height = 12
  $track.Background = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.Color]::FromArgb(220, 34, 38, 46))

  $zone = New-Object System.Windows.Shapes.Rectangle
  $zone.Height = 12
  $zone.Fill = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.Color]::FromArgb(165, 52, 211, 153))

  $fill = New-Object System.Windows.Shapes.Rectangle
  $fill.Height = 12
  $fill.Width = 0
  $fill.Fill = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.Color]::FromArgb(220, 250, 204, 21))

  $marker = New-Object System.Windows.Shapes.Rectangle
  $marker.Height = 12
  $marker.Width = 2
  $marker.Fill = [System.Windows.Media.Brushes]::White

  [void]$track.Children.Add($zone)
  [void]$track.Children.Add($fill)
  $tks = @()
  for ($i = 0; $i -lt 3; $i++) {
    $tk = New-Object System.Windows.Shapes.Rectangle
    $tk.Height = 12
    $tk.Width = 1
    $tk.Fill = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.Color]::FromArgb(140, 220, 225, 235))
    [void]$track.Children.Add($tk)
    $tks += $tk
  }
  [void]$track.Children.Add($marker)
  [void]$sp.Children.Add($lbl)
  [void]$sp.Children.Add($track)
  $bd.Child = $sp
  $w.Content = $bd

  $h = New-Object System.Windows.Interop.WindowInteropHelper($w)
  [void]$h.EnsureHandle()
  $ex = [P2Win]::GetWindowLong($h.Handle, -20)
  [void][P2Win]::SetWindowLong($h.Handle, -20, ($ex -bor 0x80 -bor 0x20 -bor 0x08000000)) # TOOLWINDOW | TRANSPARENT | NOACTIVATE

  $PST.win = $w
  $PST.hwnd = $h.Handle
  $PST.lbl = $lbl
  $PST.track = $track
  $PST.zone = $zone
  $PST.fill = $fill
  $PST.marker = $marker
  $PST.ticks = $tks
}

function PsTimer-Place {
  $rc = $PST.lastRect
  if ($null -eq $rc) { return }
  $scale = 1.0
  try {
    $src = [System.Windows.PresentationSource]::FromVisual($PST.win)
    if ($null -ne $src -and $null -ne $src.CompositionTarget) { $scale = $src.CompositionTarget.TransformToDevice.M11 }
  } catch { }
  if ($scale -le 0) { $scale = 1.0 }
  $gw = ($rc[2] - $rc[0]) / $scale
  $gh = ($rc[3] - $rc[1]) / $scale
  $gx = $rc[0] / $scale
  $gy = $rc[1] / $scale
  $PST.win.Left = [math]::Round($gx + ($gw - $PST.win.Width) / 2.0)
  $PST.win.Top  = [math]::Round($gy + $gh * [double]$PST.cfg.y_ratio)
}

function PsTimer-ShowBanner([string]$text, [System.Windows.Media.Color]$color, [int]$durMs) {
  PsTimer-Place
  $PST.lbl.Text = $text
  $PST.lbl.Foreground = New-Object System.Windows.Media.SolidColorBrush($color)
  $PST.zone.Width = 0
  $PST.fill.Width = 0
  foreach ($tk in $PST.ticks) { [System.Windows.Controls.Canvas]::SetLeft($tk, -10) }
  [System.Windows.Controls.Canvas]::SetLeft($PST.marker, -10)
  PsTimer-Show
  $PST.flashUntil = [DateTime]::UtcNow.AddMilliseconds($durMs)
}

function PsTimer-ModeWin([int]$targetMs) {
  $r = [double]$PST.cfg.win_ratio
  if ($r -gt 0.05) { return [int][math]::Round($targetMs * $r) }
  return [int]$PST.cfg.window_ms
}

function PsTimer-UpdateBar([double]$elapsedMs, [int]$targetMs, [int]$winMs, [string]$modeName, [bool]$banOn) {
  $maxMs = [double]($targetMs + [math]::Max(450, [int]($winMs * 0.75)))
  $tw = [double]$PST.track.Width
  $zStart = [math]::Max(0.0, ($targetMs - $winMs / 2.0) / $maxMs) * $tw
  $zWidth = ([double]$winMs / $maxMs) * $tw
  [System.Windows.Controls.Canvas]::SetLeft($PST.zone, $zStart)
  $PST.zone.Width = [math]::Min($tw - $zStart, $zWidth)
  for ($i = 0; $i -lt $PST.ticks.Count; $i++) {
    $bx = (($targetMs * ($i + 1) * 0.25) / $maxMs) * $tw
    [System.Windows.Controls.Canvas]::SetLeft($PST.ticks[$i], $bx)
  }

  $pct = [math]::Max(0.0, [math]::Min(1.0, $elapsedMs / $maxMs))
  $px = $pct * $tw
  $PST.fill.Width = $px
  [System.Windows.Controls.Canvas]::SetLeft($PST.marker, [math]::Max(0.0, $px - 1.0))

  $diff = $elapsedMs - $targetMs
  $inZone = ([math]::Abs($diff) -le ($winMs / 2.0))
  if ($inZone) {
    $PST.fill.Fill = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.Color]::FromArgb(245, 74, 222, 128))
  } elseif ($diff -gt ($winMs / 2.0)) {
    $PST.fill.Fill = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.Color]::FromArgb(230, 248, 113, 113))
  } else {
    $PST.fill.Fill = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.Color]::FromArgb(225, 250, 204, 21))
  }

  $remSec = [math]::Max(0.0, ($targetMs - $elapsedMs) / 1000.0)
  $PST.lbl.Foreground = if ($banOn) { New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.Color]::FromRgb(255, 215, 100)) } else { [System.Windows.Media.Brushes]::White }
  $PST.lbl.Text = ('완타 [{0}]  {1:0.00}s / {2:0.00}s' -f $modeName, ($elapsedMs / 1000.0), ($targetMs / 1000.0))
}

function PsTimer-Tick {
  $PST.tickCount++
  $now = [DateTime]::UtcNow

  # Flush any scheduled post-release buff bar captures
  if ($PST.pendingCaps.Count -gt 0) {
    for ($ci = $PST.pendingCaps.Count - 1; $ci -ge 0; $ci--) {
      $item = $PST.pendingCaps[$ci]
      if ($now -ge $item.due) {
        [void](PsTimer-Snap $item.path $item.rc)
        $PST.pendingCaps.RemoveAt($ci)
      }
    }
  }

  # Refresh PoE2 PID once per second
  if (($now - $PST.pidCheckedAt).TotalMilliseconds -ge 1000) {
    $PST.pidCheckedAt = $now
    $p = Get-Process -Name $GameProcess -ErrorAction SilentlyContinue | Select-Object -First 1
    $PST.gamePid = if ($null -ne $p) { [uint32]$p.Id } else { 0 }
  }

  $fg = [P2Win]::Fg()
  $fgPid = if ($fg -ne [IntPtr]::Zero) { [P2Win]::PidOf($fg) } else { 0 }
  $isGame = ($PST.gamePid -ne 0 -and $fgPid -eq $PST.gamePid)

  if (-not $isGame) {
    if ($PST.fgOk) {
      $PST.fgOk = $false
      $PST.holding = $false
      $PST.native.ResetKeys()
      if ($PST.win.IsVisible) { $PST.win.Hide() }
    }
    return
  }
  if (-not $PST.fgOk) {
    $PST.fgOk = $true
    $PST.native.ResetKeys()
  }
  $PST.lastRect = [P2Win]::Rect($fg)

  $st = $PST.native.Poll()
  $cur  = $st[0]
  $down = $st[1]
  $up   = $st[2]

  $altDown   = (($cur -band [P2PsTimer]::B_ALT)   -ne 0)
  $ctrlDown  = (($cur -band [P2PsTimer]::B_CTRL)  -ne 0)
  $shiftDown = (($cur -band [P2PsTimer]::B_SHIFT) -ne 0)

  # Alt+Shift+S: cycle rhythm-game SFX pack live
  if ($altDown -and $shiftDown -and (($down -band [P2PsTimer]::B_SFX) -ne 0)) {
    $packs = $PST.sfxPacks
    $curIdx = [Array]::IndexOf($packs, [string]$PST.cfg.sfx_pack)
    $nxt = $packs[($curIdx + 1) % $packs.Count]
    $PST.cfg.sfx_pack = $nxt
    PsTimer-LoadSfx $nxt
    PsTimer-SaveCfg
    $nm = if ($PST.sfxNames.ContainsKey($nxt)) { $PST.sfxNames[$nxt] } else { $nxt }
    if ($PST.cfg.sound) { $PST.native.PlayBeat(4) }
    PsTimer-ShowBanner ('사운드: {0}' -f $nm) ([System.Windows.Media.Color]::FromRgb(150, 220, 255)) 1600
    return
  }

  # Alt+Shift+R: toggle enabled
  if ($altDown -and $shiftDown -and (($down -band [P2PsTimer]::B_HOLD) -ne 0)) {
    PsTimer-Set 'enabled' (-not [bool]$PST.cfg.enabled)
    $msg = if ($PST.cfg.enabled) { '완타 타이머: ON' } else { '완타 타이머: OFF' }
    $col = if ($PST.cfg.enabled) { [System.Windows.Media.Color]::FromRgb(110, 231, 183) } else { [System.Windows.Media.Color]::FromRgb(248, 113, 113) }
    if ($PST.cfg.sound) { $PST.native.PlayCal() }
    PsTimer-ShowBanner $msg $col 1400
    return
  }

  # Alt+Shift+T: cancel Banner ON timer early
  if ($altDown -and $shiftDown -and (($down -band [P2PsTimer]::B_BAN) -ne 0)) {
    $PST.bannerUntil = [DateTime]::MinValue
    if ($PST.cfg.sound) { $PST.native.PlayCal() }
    PsTimer-ShowBanner '깃발 타이머 해제 (OFF)' ([System.Windows.Media.Color]::FromRgb(150, 220, 255)) 1200
    return
  }

  # Alt+Up / Alt+Down: calibrate current mode by +/-25ms
  if ($altDown -and (-not $ctrlDown) -and (($down -band ([P2PsTimer]::B_UP -bor [P2PsTimer]::B_DOWN)) -ne 0)) {
    $delta = if (($down -band [P2PsTimer]::B_UP) -ne 0) { 25 } else { -25 }
    $mi = PsTimer-ModeInfo
    $mKey = $mi[0]; $mName = $mi[1]
    $nv = [math]::Max(400, [math]::Min(5000, ([int]$PST.cfg[$mKey]) + $delta))
    $PST.cfg[$mKey] = $nv
    PsTimer-SaveCfg
    if ($PST.cfg.sound) { $PST.native.PlayCal() }
    $sign = if ($delta -gt 0) { '+' } else { '' }
    PsTimer-ShowBanner ('보정 [{0}]: {1}ms ({2}{3})' -f $mName, $nv, $sign, $delta) ([System.Windows.Media.Color]::FromRgb(150, 220, 255)) 1500
    return
  }

  if (-not [bool]$PST.cfg.enabled) {
    if ($PST.win.IsVisible -and ($now -ge $PST.flashUntil)) { $PST.win.Hide() }
    return
  }

  # Track weapon set & banner on plain skill presses (ignore Ctrl/Alt combos)
  if ((-not $ctrlDown) -and (-not $altDown)) {
    if (($down -band [P2PsTimer]::B_SET2) -ne 0) {
      $PST.activeSet = 2
    }
    if (($down -band [P2PsTimer]::B_SET1) -ne 0) {
      $PST.activeSet = 1
    }
    if (($down -band [P2PsTimer]::B_SWAP) -ne 0) {
      $PST.activeSet = if ($PST.activeSet -eq 1) { 2 } else { 1 }
    }
    if (($down -band [P2PsTimer]::B_BAN) -ne 0) {
      $PST.bannerUntil = $now.AddMilliseconds([int]$PST.cfg.banner_dur_ms)
    }

    # Hold key pressed -> start Perfect Strike hold timer
    if (($down -band [P2PsTimer]::B_HOLD) -ne 0) {
      $mi = PsTimer-ModeInfo
      $PST.holding = $true
      $PST.holdStart = $now
      $PST.holdSet = $PST.activeSet
      $PST.holdModeKey = $mi[0]
      $PST.holdModeName = $mi[1]
      $PST.holdTarget = $mi[2]
      $PST.beatStep = 0
      $PST.count++
      PsTimer-Place
      PsTimer-UpdateBar 0.0 $PST.holdTarget (PsTimer-ModeWin $PST.holdTarget) $PST.holdModeName $mi[3]
      PsTimer-Show
    }
  }

  if ($PST.holding) {
    $elapsed = ($now - $PST.holdStart).TotalMilliseconds
    $target  = [int]$PST.holdTarget
    $winMs   = PsTimer-ModeWin $target
    $leadMs  = [int]$PST.cfg.lead_ms
    $banOn   = ($PST.holdModeKey -like '*_on_ms')

    # 4-beat rhythm cue: 1(25%) -> 2(50%) -> 3(75%) -> 4(100% release chime!)
    if ([bool]$PST.cfg.sound) {
      $tRel = $target - $leadMs
      if (($PST.beatStep -lt 1) -and ($elapsed -ge ($tRel * 0.25))) {
        $PST.beatStep = 1; $PST.native.PlayBeat(1)
      } elseif (($PST.beatStep -lt 2) -and ($elapsed -ge ($tRel * 0.50))) {
        $PST.beatStep = 2; $PST.native.PlayBeat(2)
      } elseif (($PST.beatStep -lt 3) -and ($elapsed -ge ($tRel * 0.75))) {
        $PST.beatStep = 3; $PST.native.PlayBeat(3)
      } elseif (($PST.beatStep -lt 4) -and ($elapsed -ge $tRel)) {
        $PST.beatStep = 4; $PST.native.PlayBeat(4)
      }
    }

    # Hold key released or timed out (6000ms safety cap so calibration can test long holds)
    $rStillHeld = (($cur -band [P2PsTimer]::B_HOLD) -ne 0)
    if ((-not $rStillHeld) -or (($up -band [P2PsTimer]::B_HOLD) -ne 0) -or ($elapsed -ge 6000)) {
      $PST.holding = $false
      $elInt = [int][math]::Round($elapsed)
      $diff = $elInt - $target
      if ([bool]$PST.cfg.capture -and $elInt -ge 250) {
        try {
          if (-not (Test-Path -LiteralPath $PST.capDir)) { [void](New-Item -ItemType Directory -Force -Path $PST.capDir) }
          $PST.capSeq++
          $banTag = if ($banOn) { 'on' } else { 'off' }
          $stem = ('{0:yyyyMMdd-HHmmss}-{1:D3}-s{2}-{3}-{4}ms' -f (Get-Date), $PST.capSeq, $PST.holdSet, $banTag, $elInt)
          $preName  = $stem + '-pre.png'
          $postName = $stem + '-post.png'
          $prePath  = Join-Path $PST.capDir $preName
          $postPath = Join-Path $PST.capDir $postName
          $rcNow = $PST.lastRect
          [void](PsTimer-Snap $prePath $rcNow)
          [void]$PST.pendingCaps.Add(@{ due = $now.AddMilliseconds(700); path = $postPath; rc = $rcNow })
          $row = [ordered]@{
            ts = (Get-Date).ToString('o'); seq = $PST.capSeq; set = $PST.holdSet; banner = $banOn
            elapsed_ms = $elInt; target_ms = $target; pre = $preName; post = $postName
          } | ConvertTo-Json -Compress
          [IO.File]::AppendAllText($PST.capLog, $row + "`n", $utf8)
        } catch { $G.lastError = 'pstimer-cap: ' + $_.Exception.Message }
        $inW = ([math]::Abs($diff) -le ($winMs / 2.0))
        $tag = if ($inW) { 'OK' } elseif ($diff -lt 0) { '빠름' } else { '늦음' }
        $col = if ($inW) { [System.Windows.Media.Color]::FromRgb(74, 222, 128) } elseif ($diff -lt 0) { [System.Windows.Media.Color]::FromRgb(251, 191, 36) } else { [System.Windows.Media.Color]::FromRgb(248, 113, 113) }
        $PST.lbl.Foreground = New-Object System.Windows.Media.SolidColorBrush ($col)
        $sign = if ($diff -ge 0) { '+' } else { '' }
        $PST.lbl.Text = ('#{0} {1}ms ({2}{3} {4})' -f $PST.capSeq, $elInt, $sign, $diff, $tag)
        $PST.flashUntil = $now.AddMilliseconds(900)
      } elseif ([math]::Abs($diff) -le ($winMs / 2.0)) {
        $sign = if ($diff -ge 0) { '+' } else { '' }
        $PST.lbl.Foreground = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.Color]::FromRgb(74, 222, 128))
        $PST.lbl.Text = ('PERFECT! ({0}{1}ms)' -f $sign, $diff)
        $PST.fill.Fill = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.Color]::FromArgb(255, 74, 222, 128))
        $PST.flashUntil = $now.AddMilliseconds(420)
      } elseif ($diff -lt 0) {
        $PST.lbl.Foreground = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.Color]::FromRgb(251, 191, 36))
        $PST.lbl.Text = ('빠름 ({0}ms)  [Alt+↓ 단축]' -f $diff)
        $PST.flashUntil = $now.AddMilliseconds(420)
      } else {
        $PST.lbl.Foreground = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.Color]::FromRgb(248, 113, 113))
        $PST.lbl.Text = ('늦음 (+{0}ms)  [Alt+↑ 연장]' -f $diff)
        $PST.flashUntil = $now.AddMilliseconds(420)
      }
    } else {
      PsTimer-UpdateBar $elapsed $target $winMs $PST.holdModeName $banOn
    }
  } elseif ($PST.win.IsVisible -and ($now -ge $PST.flashUntil)) {
    $PST.win.Hide()
  }
}

function PsTimer-State {
  return @{
    enabled   = [bool]$PST.cfg.enabled
    sound     = [bool]$PST.cfg.sound
    set       = $PST.activeSet
    banner    = ([DateTime]::UtcNow -lt $PST.bannerUntil)
    s1_off    = [int]$PST.cfg.s1_off_ms
    s1_on     = [int]$PST.cfg.s1_on_ms
    s2_off    = [int]$PST.cfg.s2_off_ms
    s2_on     = [int]$PST.cfg.s2_on_ms
    count     = $PST.count
    ticks     = $PST.tickCount
    fg_ok     = [bool]$PST.fgOk
    play_ok   = if ($null -ne $PST.native) { [int]$PST.native.PlayOk } else { 0 }
    play_fail = if ($null -ne $PST.native) { [int]$PST.native.PlayFail } else { 0 }
    capture    = [bool]$PST.cfg.capture
    cap_seq    = $PST.capSeq
    sfx_pack   = [string]$PST.cfg.sfx_pack
    sfx_loaded = $PST.sfxLoaded
  }
}

function PsTimer-Init {
  PsTimer-LoadCfg
  $PST.native = New-Object P2PsTimer
  PsTimer-ApplyKeys
  PsTimer-LoadSfx ([string]$PST.cfg.sfx_pack)
  PsTimer-BuildWin
  $t = New-Object System.Windows.Threading.DispatcherTimer
  $t.Interval = [TimeSpan]::FromMilliseconds(15)
  $t.Add_Tick({ try { PsTimer-Tick } catch { $G.lastError = 'pstimer: ' + $_.Exception.Message } })
  $PST.timer = $t
  $t.Start()
}

function PsTimer-Dispose {
  try { if ($null -ne $PST.timer) { $PST.timer.Stop() } } catch { }
  try { if ($null -ne $PST.win) { $PST.win.Close() } } catch { }
  try { if ($null -ne $PST.native) { $PST.native.Dispose() } } catch { }
}
