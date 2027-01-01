# The map engine of the expedition (isle_engine.py, a program of its own on this PC). Dot-sourced by marketwin.ps1.
# [시작] of a content with engine = $true starts it for the island the game log names, [끝내기] ends it. It reads the screen and opens its edit window by itself.
# This side only: shows what it says in the small window, draws its marks over the game (clicks go through), passes its questions (/ask) to the server and the server's answers (/plans) back,
# and the key Ctrl+Shift+` goes between its edit window and the marks.
# P2Engine: the process and its HTTP, on one thread of its own, so nothing here waits for it. P2Isle adds the picture of the marks.
Add-Type -ReferencedAssemblies System.Windows.Forms -TypeDefinition @'
using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Net;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;
public class P2Engine {
  public int Port = 47831; public double Late = 0.5;                 // Late: seconds after which a measured shift is too old to draw by
  readonly object _lock = new object(); string _exe, _want, _run, _asked; Process _p; readonly List<string> _err = new List<string>();
  readonly Stopwatch _clock = Stopwatch.StartNew(); long _born, _nextLook, _nextAsk;
  public volatile bool Up, Tracking, Hide = true, Shown; public volatile string View, State, Look, Fault, Error; public double At, Sx, Sy;
  public readonly ConcurrentQueue<string> Asks = new ConcurrentQueue<string>(); readonly ConcurrentQueue<string[]> _posts = new ConcurrentQueue<string[]>();

  public void Begin() {
    ServicePointManager.Expect100Continue = false;
    var t = new Thread(() => { while (true) { try { Turn(); } catch (Exception e) { Error = e.Message; Thread.Sleep(500); } } });
    t.IsBackground = true; t.Priority = ThreadPriority.BelowNormal; t.SetApartmentState(ApartmentState.STA); t.Name = "isle"; t.Start();
  }
  public void Open(string exe, string args) { lock (_lock) { _exe = exe; _want = args; } }
  public void Quit() { lock (_lock) _want = null; }
  public bool Running { get { return _run != null; } }
  public void Post(string path, string body) { _posts.Enqueue(new string[] { path, body }); }
  public void Toggle() { Allow(); Post("/view", View == "edit" ? "{\"view\": \"look\"}" : "{\"view\": \"edit\"}"); }
  protected virtual void Allow() { }                                 // lets the engine bring its window to the front
  protected virtual bool InFront() { return true; }
  protected virtual void Draw(bool on) { Shown = on; }
  protected virtual void Pump() { }

  void Turn() {
    string want, exe; lock (_lock) { want = _want; exe = _exe; }
    if (want != _run) { Draw(false); Stop(); if (want != null) Launch(exe, want); _run = want; }
    if (_p == null) { Pump(); Thread.Sleep(100); return; }
    if (_p.HasExited) { Fault = Reason(); _p.Dispose(); _p = null; Up = false; Draw(false); return; }
    long a = _clock.ElapsedMilliseconds; string s = Http("/state", null, 300);
    if (!string.IsNullOrEmpty(s)) { Read(s); Up = true; Fault = Text(s, "error"); }
    else if (!Up && a - _born > 20000) Fault = "20초 동안 답하지 않습니다";
    bool look = View == "look" || View == "plan";
    if (Up && look && a >= _nextLook) { _nextLook = a + 250; string l = Http("/look", null, 1000); if (!string.IsNullOrEmpty(l) && l != Look) Look = l; }
    Draw(Up && look && Tracking && !Hide && Unix() - At <= Late && InFront());
    if (Up && a >= _nextAsk) { _nextAsk = a + 500; Ask(Http("/ask", null, 1000)); }
    string[] one; while (Up && _posts.TryPeek(out one) && Http(one[0], one[1], 2000) != null) _posts.TryDequeue(out one);
    Pump(); Thread.Sleep((int)Math.Max(1, 33 - (_clock.ElapsedMilliseconds - a)));
  }
  void Ask(string s) {                                              // a new one? The numbers begin again when the engine does
    if (string.IsNullOrEmpty(s) || s.Trim() == "null") return;
    string key = Raw(s, "seed") + "/" + Raw(s, "id"); if (key == _asked) return; _asked = key; Asks.Enqueue(s);
  }
  void Launch(string exe, string args) {
    Up = Tracking = false; View = State = Look = Fault = null; _asked = null; _born = _clock.ElapsedMilliseconds; string s; while (Asks.TryDequeue(out s)) { } string[] q; while (_posts.TryDequeue(out q)) { }
    lock (_err) _err.Clear();
    var i = new ProcessStartInfo(exe, args) { UseShellExecute = false, CreateNoWindow = true, RedirectStandardError = true, StandardErrorEncoding = Encoding.UTF8 }; i.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";
    try {
      _p = new Process { StartInfo = i }; _p.ErrorDataReceived += (o, e) => { if (!string.IsNullOrEmpty(e.Data)) lock (_err) { _err.Add(e.Data.Trim()); if (_err.Count > 40) _err.RemoveAt(0); } };
      _p.Start(); _p.BeginErrorReadLine();
    } catch (Exception e) { Fault = "켜지 못했습니다: " + e.Message; _p = null; }
  }
  void Stop() {                                                     // asks, waits while it saves the map, then ends it
    if (_p == null) return;
    try { if (!_p.HasExited) { Http("/quit", "{}", 1000); if (!_p.WaitForExit(8000)) { _p.Kill(); _p.WaitForExit(1000); } } } catch (InvalidOperationException) { } catch (System.ComponentModel.Win32Exception e) { Error = e.Message; }
    _p.Dispose(); _p = null; Up = Tracking = false; View = State = Look = Fault = null;
  }
  public void Kill() { Process p = _p; try { if (p != null && !p.HasExited) p.Kill(); } catch (Exception) { } }      // the helper itself is ending
  string Reason() {
    _p.WaitForExit(); int code = _p.ExitCode; lock (_err) { string t = _err.Count > 0 ? _err[_err.Count - 1] : "까닭을 남기지 않았습니다"; return "꺼졌습니다(" + code + "): " + (t.Length > 200 ? t.Substring(0, 200) : t); }
  }

  string Http(string path, string body, int ms) {                   // -> the answer, "" when it was refused, null when nobody answered
    try {
      var r = (HttpWebRequest)WebRequest.Create("http://127.0.0.1:" + Port + path); r.Proxy = null; r.Timeout = ms; r.ReadWriteTimeout = ms;
      if (body != null) { byte[] b = Encoding.UTF8.GetBytes(body); r.Method = "POST"; r.ContentType = "application/json"; r.ContentLength = b.Length; using (Stream o = r.GetRequestStream()) o.Write(b, 0, b.Length); }
      using (WebResponse a = r.GetResponse()) using (var t = new StreamReader(a.GetResponseStream(), Encoding.UTF8)) return t.ReadToEnd();
    } catch (WebException e) { if (e.Response == null) return null; Error = path + ": " + e.Message; e.Response.Close(); return ""; } catch (IOException) { return null; }
  }
  void Read(string s) {
    State = s; View = Text(s, "view"); Tracking = Raw(s, "tracking") == "true"; double at; if (Num(Raw(s, "at"), out at)) At = at;
    Match m = Regex.Match(s, "\"shift\"\\s*:\\s*\\[\\s*([^,\\s]+)\\s*,\\s*([^\\]\\s]+)\\s*\\]"); double x, y; if (m.Success && Num(m.Groups[1].Value, out x) && Num(m.Groups[2].Value, out y)) { Sx = x; Sy = y; } else Tracking = false;
  }
  static bool Num(string s, out double v) { return double.TryParse(s, NumberStyles.Float, CultureInfo.InvariantCulture, out v); }
  static string Raw(string s, string name) { Match m = Regex.Match(s, "\"" + name + "\"\\s*:\\s*([^,}\\s]+)"); return m.Success ? m.Groups[1].Value : null; }
  public static string Text(string s, string name) { Match m = Regex.Match(s ?? "", "\"" + name + "\"\\s*:\\s*\"((?:[^\"\\\\]|\\\\.)*)\""); return m.Success ? Regex.Unescape(m.Groups[1].Value) : null; }
  static double Unix() { return (DateTime.UtcNow - new DateTime(1970, 1, 1)).TotalSeconds; }
}
public class P2Isle : P2Engine {
  class Pane : NativeWindow { public Pane() { CreateHandle(new CreateParams { Caption = "poe2-helper isle marks", X = 0, Y = 0, Width = 1, Height = 1, Style = unchecked((int)0x80000000), ExStyle = 0x20 | 0x80000 | 0x80 | 0x08000000 | 0x8 }); } }      // TRANSPARENT: every click goes through
  readonly object _pic = new object(); Pane _pane; byte[] _px; int _w, _h, _x, _y, _left, _top, _atX, _atY; double _k = 1; bool _new; IntPtr _scr, _dc, _dib, _old; public volatile uint GamePid;
  public void Place(int left, int top, double k) { lock (_pic) { _left = left; _top = top; _k = k; } }
  public void Marks(byte[] px, int w, int h, int x, int y) { lock (_pic) { _px = px; _w = w; _h = h; _x = x; _y = y; _new = true; } }      // Pbgra32, and its place in the map times k
  protected override void Allow() { AllowSetForegroundWindow(-1); }
  protected override bool InFront() { uint p; GetWindowThreadProcessId(GetForegroundWindow(), out p); return p != 0 && p == GamePid; }
  protected override void Pump() { Application.DoEvents(); }
  protected override void Draw(bool on) {
    lock (_pic) {
      if (_px == null) on = false;
      if (!on) { if (Shown) ShowWindow(_pane.Handle, 0); Shown = false; return; }
      if (_pane == null) { _pane = new Pane(); _scr = GetDC(IntPtr.Zero); _dc = CreateCompatibleDC(_scr); }
      int x = _left + _x + (int)Math.Round(Sx * _k), y = _top + _y + (int)Math.Round(Sy * _k);
      if (_new) {
        if (_dib != IntPtr.Zero) { SelectObject(_dc, _old); DeleteObject(_dib); }
        var bi = new BITMAPINFO { biSize = 40, biWidth = _w, biHeight = -_h, biPlanes = 1, biBitCount = 32 }; IntPtr bits; _dib = CreateDIBSection(_dc, ref bi, 0, out bits, IntPtr.Zero, 0); _old = SelectObject(_dc, _dib); Marshal.Copy(_px, 0, bits, _px.Length); GdiFlush();
      }
      bool ok = true;
      if (_new || !Shown) {
        var dst = new POINT { X = x, Y = y }; var src = new POINT(); var size = new POINT { X = _w, Y = _h }; var bl = new BLEND { Alpha = 255, Format = 1 };
        ok = UpdateLayeredWindow(_pane.Handle, _scr, ref dst, ref size, _dc, ref src, 0, ref bl, 2); SetWindowPos(_pane.Handle, new IntPtr(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010 | 0x0040);      // NOSIZE | NOMOVE | NOACTIVATE | SHOWWINDOW
      } else if (x != _atX || y != _atY) ok = SetWindowPos(_pane.Handle, IntPtr.Zero, x, y, 0, 0, 0x0001 | 0x0004 | 0x0010);
      if (!ok) Error = "marks window error " + Marshal.GetLastWin32Error();
      _new = false; _atX = x; _atY = y; Shown = true;
    }
  }
  [StructLayout(LayoutKind.Sequential)] struct BITMAPINFO { public int biSize, biWidth, biHeight; public short biPlanes, biBitCount; public int biCompression, biSizeImage, biXPels, biYPels, biClrUsed, biClrImportant, colors; }
  [StructLayout(LayoutKind.Sequential)] struct POINT { public int X, Y; }
  [StructLayout(LayoutKind.Sequential, Pack = 1)] struct BLEND { public byte Op, Flags, Alpha, Format; }
  [DllImport("user32.dll")] static extern bool AllowSetForegroundWindow(int pid);
  [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
  [DllImport("user32.dll")] static extern IntPtr GetDC(IntPtr h);
  [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr h, int how);
  [DllImport("user32.dll", SetLastError = true)] static extern bool SetWindowPos(IntPtr h, IntPtr after, int x, int y, int cx, int cy, uint f);
  [DllImport("user32.dll", SetLastError = true)] static extern bool UpdateLayeredWindow(IntPtr h, IntPtr scr, ref POINT dst, ref POINT size, IntPtr dc, ref POINT src, int key, ref BLEND b, int flags);
  [DllImport("gdi32.dll")] static extern IntPtr CreateCompatibleDC(IntPtr dc);
  [DllImport("gdi32.dll")] static extern IntPtr CreateDIBSection(IntPtr dc, ref BITMAPINFO bi, uint use, out IntPtr bits, IntPtr sec, uint off);
  [DllImport("gdi32.dll")] static extern IntPtr SelectObject(IntPtr dc, IntPtr o);
  [DllImport("gdi32.dll")] static extern bool DeleteObject(IntPtr o);
  [DllImport("gdi32.dll")] static extern bool GdiFlush();
}
'@
$ISLE = @{ eng = $null; on = $false; python = 'C:\ProgramData\anaconda3\python.exe'; program = (Join-Path $Dir 'isle_engine.py'); plans = (Join-Path $Dir 'isle.json')
           port = 47831; areaPrefix = 'ExpeditionLogBook_'
           seed = $null; why = ''; logOff = [int64]-1; logAt = [DateTime]::MinValue; area = $null; areaSeed = $null
           ask = $null; askNo = 0; askAt = $null; plansAt = [DateTime]::MinValue; look = $null; lookK = 0.0; keyOk = $false; keySeen = 0
           more = '' }      # more: only the check gives the engine more to start with (a recording)

if ($S -and $S.isle_python) { $ISLE.python = [string]$S.isle_python }
if ($S -and $S.isle_port) { $ISLE.port = [int]$S.isle_port }
if ($S -and $S.expedition_area_prefix) { $ISLE.areaPrefix = [string]$S.expedition_area_prefix }
$IslePy = Join-Path $Dir 'python.txt'      # written when the helper itself runs on this PC: its own Python
if (Test-Path -LiteralPath $IslePy) { $ISLE.python = [IO.File]::ReadAllText($IslePy).Trim() }

function Isle-Init { $ISLE.eng = New-Object P2Isle; $ISLE.eng.Port = [int]$ISLE.port; $ISLE.eng.Begin() }

function Isle-Open {
  $ISLE.on = $true; $ISLE.seed = $null; $ISLE.why = ''; $ISLE.ask = $null; $ISLE.askAt = $null; $ISLE.look = $null; $ISLE.logAt = [DateTime]::MinValue
  $ISLE.plansAt = [DateTime]::MinValue      # the engine asks its unanswered question again under the same number, and the answer may be here already
  $ISLE.keySeen = $clip.EditHits; $ISLE.keyOk = $clip.RegKey(3, 0x4006, 0xC0)      # Ctrl+Shift+` (NOREPEAT | SHIFT | CONTROL), only while the engine is wanted
}

function Isle-Close {
  if (-not $ISLE.on) { return }
  $ISLE.on = $false; $clip.UnregKey(3); $ISLE.eng.Hide = $true; $ISLE.eng.Quit()
}

function Isle-Area {
  # the last area the game log names -> $ISLE.area, $ISLE.areaSeed. The end of the log first, then only what is new
  $fs = [IO.File]::Open($DC.log, 'Open', 'Read', 'ReadWrite,Delete')
  try {
    if ($ISLE.logOff -lt 0 -or $fs.Length -lt $ISLE.logOff) { $ISLE.logOff = [Math]::Max([int64]0, $fs.Length - 8MB) }
    $n = [int][Math]::Min($fs.Length - $ISLE.logOff, 8MB); if ($n -le 0) { return }
    [void]$fs.Seek($ISLE.logOff, 'Begin'); $buf = New-Object byte[] $n; $got = 0
    while ($got -lt $n) { $r = $fs.Read($buf, $got, $n - $got); if ($r -le 0) { break }; $got += $r }
  } finally { $fs.Close() }
  $end = [Array]::LastIndexOf($buf, [byte]10, [Math]::Max(0, $got - 1)); if ($end -lt 0) { return }
  $ISLE.logOff += $end + 1
  $m = [regex]::Matches($utf8.GetString($buf, 0, $end + 1), 'Generating level \d+ area "([^"]+)" with seed (\d+)')
  if ($m.Count) { $ISLE.area = $m[$m.Count - 1].Groups[1].Value; $ISLE.areaSeed = $m[$m.Count - 1].Groups[2].Value }
}

function Isle-Start {
  # starts the engine as soon as it is known which island this is
  if ($ISLE.seed -or ([DateTime]::UtcNow - $ISLE.logAt).TotalSeconds -lt 1) { return }
  $ISLE.logAt = [DateTime]::UtcNow
  if (-not (Test-Path -LiteralPath $ISLE.program)) { $ISLE.why = '지도 엔진이 깔려 있지 않습니다 (poe pc install)'; return }
  if (-not $DC.log -or -not (Test-Path -LiteralPath $DC.log)) { $ISLE.why = '게임 로그의 자리를 몰라 섬을 알 수 없습니다'; return }
  Isle-Area
  if ($ISLE.area -notlike ($ISLE.areaPrefix + '*')) { $ISLE.why = '섬에 들어가면 지도 엔진을 켭니다.'; return }
  $ISLE.seed = $ISLE.areaSeed; $ISLE.why = ''
  $ISLE.eng.Open($ISLE.python, ('"{0}" --seed {1} --parent {2} --port {3}{4}' -f $ISLE.program, $ISLE.seed, $PID, $ISLE.eng.Port, $ISLE.more))
}

function Isle-Tick {
  # also while the game is not in front: then the edit window is
  if (-not $ISLE.on) { return }
  Isle-Start
  if ($clip.EditHits -ne $ISLE.keySeen) { $ISLE.keySeen = $clip.EditHits; if ($ISLE.eng.Up) { $ISLE.eng.Toggle() } }
  $raw = $null
  while ($ISLE.eng.Asks.TryDequeue([ref]$raw)) {
    $q = Read-Dto 'IsleAsk' $raw
    $ISLE.askNo = $q.id; $ISLE.ask = MW-AppendReq 'isle' $null $raw; $ISLE.askAt = [DateTime]::UtcNow
  }
  Isle-Plans
}

function Isle-Plans {
  if (-not $ISLE.ask) { return }
  if (Test-Path -LiteralPath $ISLE.plans) {
    $mt = [IO.File]::GetLastWriteTimeUtc($ISLE.plans)
    if ($mt -ne $ISLE.plansAt) {
      $f = Wire-Read 'IsleFile' $ISLE.plans
      if ($null -ne $f) { $ISLE.plansAt = $mt; if ($f -isnot [bool] -and $f.id -eq $ISLE.askNo) { $ISLE.askAt = $null; $ISLE.eng.Post('/plans', [string]$f.plans) } }      # one for an earlier question is dropped
    }
  }
  if ($ISLE.askAt -and ([DateTime]::UtcNow - $ISLE.askAt).TotalSeconds -ge 30) {
    $ISLE.askAt = $null; $ISLE.eng.Post('/plans', ([ordered]@{ id = $ISLE.askNo; done = 0; plans = @(); error = '서버가 30초 동안 답하지 않습니다' } | ConvertTo-Json -Compress))
  }
}

function Isle-Look {
  # draws the marks anew when they or the size of the game changed
  $l = $ISLE.eng.Look; if ($l -eq $ISLE.look -and $CT.k -eq $ISLE.lookK) { return }
  $ISLE.look = $l; $ISLE.lookK = $CT.k; $p = if ($l) { CT-Picture ($l | ConvertFrom-Json) $CT.k }
  if ($p) { $ISLE.eng.Marks($p.px, $p.w, $p.h, $p.x, $p.y) } else { $ISLE.eng.Marks($null, 0, 0, 0, 0) }
}

function Isle-Say {
  # -> the engine's line in the small window: @(text, is it bad)
  $e = $ISLE.eng
  if ($ISLE.why) { return @($ISLE.why, ($ISLE.why -notlike '섬에*')) }
  if ($e.Fault -like '*준비하는 중*' -or $e.Fault -like '지도를 못 찾았습니다*') { return @($e.Fault, $false) }      # it is well: making itself ready, or no map is on the screen yet
  if ($e.Fault) { return @(('지도 엔진: ' + $e.Fault), $true) }
  if (-not $e.Up) { return @('지도 엔진을 켜는 중입니다.', $false) }
  $s = $e.State | ConvertFrom-Json; $t = '지도 {0:0}%' -f (100 * [double]$s.known)
  if (-not $s.full -and $s.left) { $t += ', 남은 쪽: ' + $s.left }
  return @(($t + "`n" + $(if ($ISLE.keyOk) { 'Ctrl+Shift+백틱: 편집 창과 겹쳐 보기' } else { 'Ctrl+Shift+백틱을 다른 프로그램이 쓰고 있습니다' })), $false)
}

function Isle-State {
  $e = $ISLE.eng; return @{ on = $ISLE.on; seed = $ISLE.seed; why = $ISLE.why; up = $e.Up; view = $e.View; tracking = $e.Tracking; shown = $e.Shown; fault = $e.Fault; error = $e.Error; ask = $ISLE.ask; key_ok = $ISLE.keyOk }
}
