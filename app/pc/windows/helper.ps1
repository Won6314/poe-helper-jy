# poe2-helper (Windows side). Runs in the user's logon session via scheduled task "poe2-helper".
# 1) Overlay: always-on-top, click-through, semi-transparent window that shows overlay.json written by the server.
# 2) Clipboard watcher: when the clipboard changes while the game window is in front and the text has a
#    "--------" separator line (game item text), append {ts, text} to clip.jsonl. Everything else is dropped in memory.
#    A picture of the stash screen or of the temple console, copied while the game runs, is saved in stash\ with one line in stash.jsonl (P2Stash, Stash-*; the temple's name ends in -temple.png); any other picture is dropped in memory.
# 3) Market window (5th plan, marketwin.ps1 dot-sourced): non-activating tool window (paper doll, judgement links, craft cards),
#    open-in-browser (user's default browser; login stays with the user), button requests via req.jsonl.
#    Toggle: global hotkey (settings market_hotkey, default Ctrl+`) or tray icon. Never activates itself.
# 4) Death capture (2026-12-18 plan): tails the game log here (this user session can read the screen; ssh sessions cannot).
#    When a line matches the pattern the server sends in deathcap.json (my character's death line, whole raw line, group ts), the last seconds before it
#    and the time until revive_pattern are kept as deathcap\<YYYYMMDD-HHMMSS>-before-<ms>.jpg and -after-<ms>.jpg (P2Death; ms from the moment the line was read),
#    then one line goes to deathcap\index.jsonl. Only while the game is the foreground window. the server pulls the files with scp.
#    No pattern of its own: deathcap.json missing or the switch off -> nothing is read or captured.
# 5) Prices beside the rows of the '룬형태 조합' list (Ocr-*) and the passive tree guide (treeov.ps1).
# What is shown is decided by the switches ($SW) of the window's first tab.
# Does not touch the game process, its memory, or input. No network of its own (the browser is opened by the user's click).
# -Check <saved screens> [-Turn degrees] [-Lines ocr_last.json] [-Out picture]: only runs the price reading on files and prints it (Ocr-Check); the running helper is not touched.
# -Check a.png,b.png -Closed game.png [-Out folder]: plays a scrolling list made of those screens (Ocr-CheckRoll).
param([string]$Check, [double]$Turn = 0, [string]$Closed, [string]$Out, [string]$Lines, [switch]$Keep)
$ErrorActionPreference = 'Stop'
$Dir = Split-Path -Parent $MyInvocation.MyCommand.Path
$P = @{
  overlay  = Join-Path $Dir 'overlay.json'
  state    = Join-Path $Dir 'overlay.state.json'
  debug    = Join-Path $Dir 'helper.debug.json'
  settings = Join-Path $Dir 'settings.json'
  clip     = Join-Path $Dir 'clip.jsonl'
  clip1    = Join-Path $Dir 'clip.1.jsonl'
  dc       = Join-Path $Dir 'deathcap.json'
  dcDir    = Join-Path $Dir 'deathcap'
  dcIndex  = Join-Path (Join-Path $Dir 'deathcap') 'index.jsonl'
  stash    = Join-Path $Dir 'stash.jsonl'
  stashDir = Join-Path $Dir 'stash'
  stashTitle = Join-Path $Dir 'stash-title.json'
  templeTitle = Join-Path $Dir 'temple-title.json'
  temple   = Join-Path $Dir 'temple.json'
}
$GameProcess = 'PathOfExile_KG'
$ClipMaxBytes = 1MB

if (-not $Check) {
  $created = $false
  $mutex = New-Object System.Threading.Mutex($true, 'Local\poe2-helper-overlay', [ref]$created)
  if (-not $created) { exit 0 }
}

Add-Type -AssemblyName PresentationFramework, PresentationCore, WindowsBase, System.Windows.Forms, System.Drawing
Add-Type -ReferencedAssemblies System.Windows.Forms -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.Windows.Forms;
using System.Collections.Concurrent;
public class P2Clip : NativeWindow {
  [DllImport("user32.dll")] static extern bool AddClipboardFormatListener(IntPtr h);
  [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
  [DllImport("user32.dll", SetLastError=true)] static extern bool RegisterHotKey(IntPtr h, int id, uint mods, uint vk);
  [DllImport("user32.dll")] static extern bool UnregisterHotKey(IntPtr h, int id);
  public ConcurrentQueue<uint> Q = new ConcurrentQueue<uint>();
  public bool Listening;
  public int HotkeyHits;
  public int OverlayHits;
  public bool RegHotkey(uint mods, uint vk) { UnregisterHotKey(Handle, 1); return RegisterHotKey(Handle, 1, mods, vk); }
  public bool RegHotkey2(uint mods, uint vk) { UnregisterHotKey(Handle, 2); return RegisterHotKey(Handle, 2, mods, vk); }
  public int EditHits, EscHits;      // keys held only for a while: id 3 Ctrl+Shift+` (isle.ps1), id 4 Esc (marketwin.ps1 CT-PickStart)
  public bool RegKey(int id, uint mods, uint vk) { UnregisterHotKey(Handle, id); return RegisterHotKey(Handle, id, mods, vk); }
  public void UnregKey(int id) { UnregisterHotKey(Handle, id); }
  public P2Clip() {
    CreateParams cp = new CreateParams();
    cp.Parent = new IntPtr(-3); // HWND_MESSAGE
    CreateHandle(cp);
    Listening = AddClipboardFormatListener(Handle);
  }
  protected override void WndProc(ref Message m) {
    if (m.Msg == 0x031D) { // WM_CLIPBOARDUPDATE: remember which process owned the foreground window at that moment
      uint pid; GetWindowThreadProcessId(GetForegroundWindow(), out pid); Q.Enqueue(pid);
    }
    if (m.Msg == 0x0312) { switch (m.WParam.ToInt32()) { case 2: OverlayHits++; break; case 3: EditHits++; break; case 4: EscHits++; break; default: HotkeyHits++; break; } } // WM_HOTKEY id 1 market/ocr, id 2 overlay on/off
    base.WndProc(ref m);
  }
}
public static class P2Win {
  [DllImport("user32.dll")] public static extern int GetWindowLong(IntPtr h, int i);
  [DllImport("user32.dll")] public static extern int SetWindowLong(IntPtr h, int i, int v);
  [DllImport("user32.dll")] public static extern bool SetWindowPos(IntPtr h, IntPtr after, int x, int y, int cx, int cy, uint f);
  [DllImport("user32.dll")] public static extern bool SetWindowDisplayAffinity(IntPtr h, uint how);
  [StructLayout(LayoutKind.Sequential)] public struct RECT { public int Left; public int Top; public int Right; public int Bottom; }
  [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
  [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr h, out RECT r);
  [DllImport("user32.dll")] public static extern short GetAsyncKeyState(int vk);
  public static IntPtr Fg() { return GetForegroundWindow(); }
  public static uint PidOf(IntPtr h) { uint p; GetWindowThreadProcessId(h, out p); return p; }
  public static int[] Rect(IntPtr h) { RECT r; if (!GetWindowRect(h, out r)) { return null; } return new int[] { r.Left, r.Top, r.Right, r.Bottom }; }
  public static double Sim(string a, string b) {
    if (string.IsNullOrEmpty(a) || string.IsNullOrEmpty(b)) return 0.0;
    int la = a.Length, lb = b.Length;
    int mx = la > lb ? la : lb;
    int[] prev = new int[lb + 1], cur = new int[lb + 1];
    for (int j = 0; j <= lb; j++) prev[j] = j;
    for (int i = 1; i <= la; i++) {
      cur[0] = i;
      for (int j = 1; j <= lb; j++) {
        int cost = a[i - 1] == b[j - 1] ? 0 : 1;
        int d = prev[j] + 1;
        int ins = cur[j - 1] + 1;
        int sub = prev[j - 1] + cost;
        cur[j] = d < ins ? (d < sub ? d : sub) : (ins < sub ? ins : sub);
      }
      int[] tmp = prev; prev = cur; cur = tmp;
    }
    return 1.0 - ((double)prev[lb] / mx);
  }
}
'@

# ---- the '룬형태 조합' list as one long sheet (P2List) ----
# Prices are kept at their place on the whole list. Each frame of the list on screen is compared with what was seen before to find how far the
# list moved; the price sheet is drawn once and only its visible part is moved (UpdateLayeredWindow), so nothing is read or drawn again on the way back.
# Runs on its own thread, only while prices are shown. It looks at the screen, the mouse buttons and the cursor place: no hook, no wheel, no keyboard,
# nothing sent to the game. Reading text stays in PowerShell (Ocr-ListTick): NextRead hands out one new row at a time, Put takes the answer.
# Numbers are for a 1080 high window (measured on real screens 12-26/27) and scale with the height.
Add-Type -ReferencedAssemblies System.Windows.Forms, System.Drawing -TypeDefinition @'
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Drawing.Text;
using System.Runtime.InteropServices;
using System.Threading;
using System.Windows.Forms;
public class P2Row {
  public int Id, E, Qty, Tries;                 // E: bottom edge of the row on the sheet
  public string Ko, Raw, Text, Drawn = "";
  public double Ex, Match = 1;
  public bool Special, Read, Busy, Bad;         // Bad: the screen shows something else there now (a tooltip, another list)
  public long BadSince, NextTry;
  public float[] Snap;
}
public class P2Read { public int Id, Gen, X; public Bitmap Bmp; }      // X: left side of the picture in the window
public class P2List {
  const int NB = 27, CAP = 8192;
  readonly double _k; readonly int _left, _top;
  public readonly Rectangle Reg, Bar;           // looked-at part and scroll bar, in window pixels
  readonly int _vy, _vh, _bx, _bw, _mx, _mw, _lx, _sw; readonly Rectangle _title;
  readonly float[] _sheet = new float[CAP * NB]; readonly bool[] _have = new bool[CAP];
  int _lo = CAP / 2, _hi = CAP / 2;             // seen part of the sheet
  float[] _cur, _prev, _mar; int[] _tl, _tref; byte[] _px;
  int _nextId = 1, _fails, _noTitle, _still; bool _lost, _ever; long _lostAt, _t0 = -1, _now;
  readonly object _lock = new object();
  readonly List<P2Row> _rows = new List<P2Row>(); readonly List<string> _log = new List<string>();
  public int Off = CAP / 2, Gen; public volatile bool Alive; public string Why;
  public int Frames, Moves, Reads, Resets, MaxStep, Hidden; public double CapMs, CapMax, TrackMs, TrackMax, ShowMs, ShowMax, ReadMs, Score, Second, Votes;
  public byte[] LostPx, Spare;                  // the last picture that did not fit; a buffer free for the next picture

  int S(double v) { return (int)Math.Round(v * _k); }
  public P2List(int left, int top, int height) {
    _k = height / 1080.0; _left = left; _top = top;
    Reg = new Rectangle(S(86), S(110), S(460), S(580)); Bar = new Rectangle(S(546), S(150), S(22), S(541));
    _vy = S(155) - Reg.Y; _vh = S(531); _bw = Math.Max(1, S(16)); _bx = S(88) - Reg.X; _mx = S(537) - Reg.X; _mw = Math.Max(1, S(4));
    _title = new Rectangle(S(251) - Reg.X, S(112) - Reg.Y, S(78), S(38));
    _lx = S(568); _sw = S(360);
  }
  public static byte[] Grab(Bitmap b, Rectangle r) {
    var px = new byte[r.Width * r.Height * 4];
    BitmapData d = b.LockBits(r, ImageLockMode.ReadOnly, PixelFormat.Format32bppArgb);
    try { for (int y = 0; y < r.Height; y++) Marshal.Copy(new IntPtr(d.Scan0.ToInt64() + (long)y * d.Stride), px, y * r.Width * 4, r.Width * 4); } finally { b.UnlockBits(d); }
    return px;
  }
  public const int Zero = CAP / 2;              // where the top line of the first picture lies on the sheet
  public Bitmap LostPicture() {
    if (LostPx == null) return null; var b = new Bitmap(Reg.Width, Reg.Height, PixelFormat.Format32bppRgb);
    BitmapData d = b.LockBits(new Rectangle(0, 0, b.Width, b.Height), ImageLockMode.WriteOnly, PixelFormat.Format32bppRgb);
    Marshal.Copy(LostPx, 0, d.Scan0, LostPx.Length); b.UnlockBits(d); return b;
  }
  void Say(string s) { if (_log.Count < 80) _log.Add((_now - _t0) + "ms " + s); }
  public string[] Log() { lock (_lock) return _log.ToArray(); }
  public P2Row[] Rows() { lock (_lock) { _rows.Sort((a, b) => a.E.CompareTo(b.E)); return _rows.ToArray(); } }
  public int ScreenY(P2Row r) { return r.E - S(18) - Off + _vy + Reg.Y; }      // middle of the row's text in the window

  // one frame -> per line of the list: NB steps of brightness from one 16 px column to the next (a covered or lit part spoils only itself),
  // brightness at the right margin; the title
  void Parse() {
    int st = Reg.Width * 4; _prev = _cur; _cur = new float[_vh * NB]; _mar = new float[_vh]; _tl = new int[_title.Width * _title.Height];
    for (int y = 0; y < _vh; y++) {
      int o = (y + _vy) * st; float before = 0;
      for (int b = 0; b <= NB; b++) {
        int s = 0, p = o + (_bx + b * _bw) * 4;
        for (int x = 0; x < _bw; x++, p += 4) s += _px[p] + 2 * _px[p + 1] + _px[p + 2];
        float v = s / (4f * _bw); if (b > 0) _cur[y * NB + b - 1] = Math.Max(-40f, Math.Min(40f, v - before)); before = v;
      }
      int m = 0; for (int x = 0; x < _mw; x++) { int p = o + (_mx + x) * 4; m += _px[p] + 2 * _px[p + 1] + _px[p + 2]; }
      _mar[y] = m / (4f * _mw);
    }
    for (int y = 0; y < _title.Height; y++) for (int x = 0; x < _title.Width; x++) {
      int p = (y + _title.Y) * st + (x + _title.X) * 4; _tl[y * _title.Width + x] = (_px[p] + 2 * _px[p + 1] + _px[p + 2]) / 4;
    }
  }
  bool TitleThere() { int n = 0; for (int i = 0; i < _tl.Length; i++) if (Math.Abs(_tl[i] - _tref[i]) <= 14) n++; return n >= _tl.Length * 0.6; }

  // bottom edges of rows in this frame: a sharp drop to the dark line under the row, then the shadow getting lighter
  List<int> Edges() {
    var e = new List<int>(); int q = Math.Max(3, S(4));
    for (int y = 2; y + q < _vh; y++) {
      float v = _mar[y];
      if (v > 100 || (_mar[y - 1] - v < 30 && _mar[y - 2] - v < 40) || _mar[y + q] - v < 22 || _mar[y + q] > 145) continue;
      e.Add(y); y += S(20);
    }
    return e;
  }

  // for a look before anything is opened: how many neighbouring row edges lie one row apart (47 high, 85 with two lines of runes).
  // part: a picture of some of the window, its corner at left, top
  public int RowPairs(Bitmap part, int left, int top) {
    byte[] p = Grab(part, new Rectangle(Reg.X + _mx - left, Reg.Y + _vy - top, _mw, _vh)); _mar = new float[_vh];
    for (int y = 0; y < _vh; y++) { int m = 0; for (int i = y * _mw * 4, x = 0; x < _mw; x++, i += 4) m += p[i] + 2 * p[i + 1] + p[i + 2]; _mar[y] = m / (4f * _mw); }
    List<int> e = Edges(); EdgeCount = e.Count; int n = 0;
    for (int i = 1; i < e.Count; i++) { int d = e[i] - e[i - 1]; if (Math.Abs(d - S(47)) <= S(3) || Math.Abs(d - S(85)) <= S(4)) n++; }
    return n;
  }
  public int EdgeCount;

  // saves a picture without holding the window up; the picture is given away
  static readonly object _file = new object();
  public static void SaveLater(Bitmap b, string[] paths) {
    ThreadPool.QueueUserWorkItem(q => { lock (_file) { try { foreach (string f in paths) b.Save(f, ImageFormat.Png); } catch { } finally { b.Dispose(); } } });
  }

  double Fit(int off, int step, out int n) {
    double ab = 0, aa = 0, bb = 0; n = 0;
    for (int y = 0; y < _vh; y += step) {
      int s = y + off; if (s < 0 || s >= CAP || !_have[s]) continue;
      n += step; int a = y * NB, b = s * NB; float x1 = 0, x2 = 0, x3 = 0;
      for (int i = 0; i < NB; i++) { float u = _cur[a + i], w = _sheet[b + i]; x1 += u * w; x2 += u * u; x3 += w * w; }
      ab += x1; aa += x2; bb += x3;
    }
    return aa < 1 || bb < 1 ? -1 : ab / Math.Sqrt(aa * bb);
  }
  // share of the patches with something on them that look the same at this place (a tooltip over part of the list spoils only its patches)
  double Vote(int off, out int n) {
    int m = 0, bh = Math.Max(4, S(16)); n = 0;
    for (int y = 0; y + bh <= _vh; y += bh) for (int c = 0; c < NB; c += 9) {
      double ab = 0, aa = 0, bb = 0; bool all = true;
      for (int l = 0; l < bh && all; l++) {
        int s = y + l + off; if (s < 0 || s >= CAP || !_have[s]) { all = false; break; }
        for (int i = c; i < c + 9; i++) { float u = _cur[(y + l) * NB + i], w = _sheet[s * NB + i]; ab += u * w; aa += u * u; bb += w * w; }
      }
      if (!all || Math.Max(aa, bb) < bh * 9 * 60) continue;
      n++; if (ab >= 0.8 * Math.Sqrt(aa * bb)) m++;
    }
    return n == 0 ? 0 : (double)m / n;
  }
  bool Search(int from, int to, out int best) {
    int need = S(90), n; best = Off; double top = -2; var sc = new double[Math.Max(0, to - from + 1)];
    for (int i = 0; i < sc.Length; i++) { sc[i] = Fit(from + i, 4, out n); if (n < need) sc[i] = -2; if (sc[i] > top) { top = sc[i]; best = from + i; } }
    if (top <= 0) return false;
    Second = -1; for (int i = 0; i < sc.Length; i++) if (Math.Abs(from + i - best) > S(8) && sc[i] > Second) Second = sc[i];
    int c = best; Score = -2;
    for (int o = c - 3; o <= c + 3; o++) { double v = Fit(o, 1, out n); if (v > Score) { Score = v; best = o; } }
    Votes = Vote(best, out n);
    return n >= 4 && ((Votes >= 0.6 && Score - Second >= 0.04) || (Votes >= 0.35 && Score - Second >= 0.15));
  }
  bool Track() {
    int n, b; double s = Fit(Off, 2, out n);
    if (n >= S(90) && s >= 0.97 && s >= Fit(Off - 1, 2, out n) && s >= Fit(Off + 1, 2, out n)) { Score = s; Second = -1; Votes = 1; return true; }
    bool ok = Search(Off - S(130), Off + S(130), out b) && Score >= 0.95;
    if (!ok) ok = Search(_lo + S(90) - _vh, _hi - S(90), out b);
    if (!ok) return false;
    if (b != Off) { Moves++; MaxStep = Math.Max(MaxStep, Math.Abs(b - Off)); Off = b; }
    return true;
  }

  void Restart(string why) {
    Gen++; if (why != null) { Resets++; Say("restart: " + why); }
    _rows.Clear(); Array.Clear(_have, 0, CAP); Off = _lo = _hi = CAP / 2; _tref = _tl; _lost = false; _fails = _still = _noTitle = 0; _wipe = true;
    Learn();
  }
  void Learn() {
    for (int y = 0; y < _vh; y++) {
      int s = y + Off; if (s < 0 || s >= CAP || _have[s]) continue;
      Array.Copy(_cur, y * NB, _sheet, s * NB, NB); _have[s] = true; if (s < _lo) _lo = s; if (s + 1 > _hi) _hi = s + 1;
    }
    foreach (int y in Edges()) {
      int e = y + Off; if (y < S(34) || _rows.Exists(r => Math.Abs(r.E - e) <= S(12))) continue;
      _rows.Add(new P2Row { Id = _nextId++, E = e });
    }
    foreach (P2Row r in _rows) {
      double ab = 0, aa = 0, bb = 0; int n = 0;
      for (int l = r.E - S(34); l < r.E - 1; l++) {
        int y = l - Off; if (y < 0 || y >= _vh || l < 0 || l >= CAP || !_have[l]) continue;
        n++; for (int i = 0; i < NB; i++) { float u = _cur[y * NB + i], w = _sheet[l * NB + i]; ab += u * w; aa += u * u; bb += w * w; }
      }
      bool bad = false; if (n >= S(10)) { r.Match = ab / Math.Sqrt(Math.Max(1, aa) * Math.Max(1, bb)); bad = r.Match < 0.75; }
      if (bad && !r.Bad) { r.BadSince = _now; Hidden++; }
      r.Bad = bad;
    }
  }

  // true while the list is followed. Time is given, so a saved scene can be played through the same code.
  public bool Feed(byte[] px, long now) {
    lock (_lock) {
      _now = now; Frames++; bool first = _t0 < 0; if (first) { _t0 = now; Alive = true; }
      bool same = !first && memcmp(px, _px, new UIntPtr((uint)px.Length)) == 0;
      if (same) Spare = px; else { Spare = _px; _px = px; Parse(); }
      if (first) { Restart(null); return true; }
      if (same && !_lost && _fails == 0) { Learn(); return true; }
      if (Track()) {
        if (_lost) Say("found again, moved " + (Off - CAP / 2) + ", fit " + Score.ToString("0.00"));
        _fails = _noTitle = _still = 0; _lost = false; _ever = true; Learn(); return true;
      }
      if (_fails++ == 0) _lostAt = now;
      if (_fails == 2) { _lost = true; LostPx = (byte[])_px.Clone(); Say("lost: fit " + Score.ToString("0.00") + " next " + Second.ToString("0.00") + " same " + Votes.ToString("0.00") + " title " + TitleThere()); }
      _still = same || Alike() ? _still + 1 : 0;
      if (!_ever) {                               // the first picture was taken while the book was still opening
        if (_still >= 2 && Edges().Count > 0) { _ever = true; Restart("book had not settled"); return true; }
        if (now - _t0 > 1500) End("not settled");
        return false;
      }
      if (!TitleThere()) { if (++_noTitle >= 3) End("panel closed"); return false; }
      _noTitle = 0;
      if (_lost && _still >= 2) { Restart("another list"); return true; }
      if (now - _lostAt > 3000) End("lost for 3 s");
      return false;
    }
  }
  bool Alike() {
    if (_prev == null) return false; double d = 0, a = 1; for (int i = 0; i < _cur.Length; i++) { double e = _cur[i] - _prev[i]; d += e * e; a += _cur[i] * _cur[i]; }
    return d < a * 0.01;
  }
  public void End(string why) { if (Alive) { Why = why; Say("end: " + why); Alive = false; } }

  // ---- rows to read ----
  public P2Read NextRead() {
    lock (_lock) {
      if (!Alive || _lost || _fails > 0) return null;
      foreach (P2Row r in _rows) {
        int y = r.E - Off; if (r.Busy || y < S(34) || y > _vh || _now < r.NextTry) continue;
        bool want = !r.Read || (r.Ko == null && (r.Bad || r.Tries < 2)) || (r.Ko != null && r.Bad && _now - r.BadSince > 400);
        if (!want) continue;
        r.Busy = true; r.Snap = new float[S(34) * NB]; Array.Copy(_cur, (y - S(34)) * NB, r.Snap, 0, Math.Min(r.Snap.Length, (_vh - y + S(34)) * NB));
        int w = S(290), h = S(34), x0 = S(543) - Reg.X - w, y0 = y - h + _vy; Reads++;
        var one = new Bitmap(w, h, PixelFormat.Format32bppRgb); BitmapData d = one.LockBits(new Rectangle(0, 0, w, h), ImageLockMode.WriteOnly, PixelFormat.Format32bppRgb);
        for (int l = 0; l < h; l++) Marshal.Copy(_px, ((y0 + l) * Reg.Width + x0) * 4, new IntPtr(d.Scan0.ToInt64() + (long)l * d.Stride), w * 4);
        one.UnlockBits(d);
        var two = new Bitmap(w * 2, h * 2, PixelFormat.Format32bppRgb);
        using (Graphics g = Graphics.FromImage(two)) { g.InterpolationMode = InterpolationMode.HighQualityBicubic; g.PixelOffsetMode = PixelOffsetMode.HighQuality; g.DrawImage(one, new Rectangle(0, 0, w * 2, h * 2)); }
        one.Dispose();
        return new P2Read { Id = r.Id, Gen = Gen, X = x0 + Reg.X, Bmp = two };
      }
      return null;
    }
  }
  public void Put(int gen, int id, string raw, string ko, int qty, double ex, string text, bool special, double ms) {
    lock (_lock) {
      ReadMs += ms; P2Row r = _rows.Find(q => q.Id == id); if (gen != Gen || r == null) return;
      r.Busy = false;
      if (r.Ko != null) {                         // looked again because the screen shows something else there
        if (string.IsNullOrEmpty(ko)) { r.NextTry = _now + 1000; return; }
        if (r.Ko != ko || r.Qty != qty) { Say("row " + r.Ko + " x" + r.Qty + " now reads " + ko + " x" + qty); Restart("another list"); return; }
      }
      Fill(r, raw, ko, qty, ex, text, special);
    }
  }
  void Fill(P2Row r, string raw, string ko, int qty, double ex, string text, bool special) {
    r.Read = true; r.Tries++; r.Raw = raw; r.Ko = string.IsNullOrEmpty(ko) ? null : ko; r.Qty = qty; r.Ex = ex; r.Text = text; r.Special = special; r.NextTry = _now + 300;
    if (r.Snap == null) return;
    for (int l = 0; l < S(34); l++) { int s = r.E - S(34) + l; if (s >= 0 && s < CAP && _have[s]) Array.Copy(r.Snap, l * NB, _sheet, s * NB, NB); }
    r.Snap = null; r.Bad = false;
  }
  // rows read from the first whole picture; y = middle of the text in the window. -> did a row lie there
  public bool Seed(double y, string raw, string ko, int qty, double ex, string text, bool special) {
    lock (_lock) {
      P2Row r = _rows.Find(q => Math.Abs(ScreenY(q) - y) <= S(10)); if (r == null) return false;
      Fill(r, raw, ko, qty, ex, text, special); return true;
    }
  }

  // ---- the price sheet ----
  IntPtr _dc, _dib, _old; Graphics _g; Bitmap _bmp; bool _wipe;
  Font _f1, _f2, _f3;
  void SheetOpen() {
    var bi = new BITMAPINFO { biSize = 40, biWidth = _sw, biHeight = -CAP, biPlanes = 1, biBitCount = 32 }; IntPtr bits;
    _dc = CreateCompatibleDC(IntPtr.Zero); _dib = CreateDIBSection(_dc, ref bi, 0, out bits, IntPtr.Zero, 0); _old = SelectObject(_dc, _dib);
    _bmp = new Bitmap(_sw, CAP, _sw * 4, PixelFormat.Format32bppPArgb, bits); _g = Graphics.FromImage(_bmp);
    _g.SmoothingMode = SmoothingMode.AntiAlias; _g.TextRenderingHint = TextRenderingHint.AntiAliasGridFit;
    _f1 = new Font("Malgun Gothic", (float)(14 * _k), FontStyle.Bold, GraphicsUnit.Pixel); _f2 = new Font("Malgun Gothic", (float)(13 * _k), FontStyle.Bold, GraphicsUnit.Pixel); _f3 = new Font("Malgun Gothic", (float)(12 * _k), FontStyle.Regular, GraphicsUnit.Pixel);
  }
  void SheetClose() {
    if (_g == null) return;
    _g.Dispose(); _bmp.Dispose(); SelectObject(_dc, _old); DeleteObject(_dib); DeleteDC(_dc); _f1.Dispose(); _f2.Dispose(); _f3.Dispose(); _g = null;
  }
  // draws only the labels whose words changed (new row, new rank, covered). -> anything drawn
  bool Paint() {
    bool any = false;
    if (_wipe) { _g.Clear(Color.Transparent); _wipe = false; any = true; }
    var byEx = _rows.FindAll(r => r.Ex > 0); byEx.Sort((a, b) => a.Ex != b.Ex ? b.Ex.CompareTo(a.Ex) : a.E.CompareTo(b.E));
    foreach (P2Row r in _rows) {
      int rank = r.Ex > 0 ? byEx.IndexOf(r) + 1 : 0;
      string t = !r.Read || r.Bad ? "" : rank == 1 ? "\u2605 1\uC704 " + r.Text : rank == 2 || rank == 3 ? rank + "\uC704 " + r.Text : r.Text;
      if (t == r.Drawn) continue;
      r.Drawn = t; any = true; int cy = r.E - S(18), hh = S(12);
      _g.SetClip(new Rectangle(0, cy - hh, _sw, 2 * hh)); _g.Clear(Color.Transparent);
      if (t != "") {
        Font f = rank == 1 ? _f1 : rank == 2 || rank == 3 || (rank == 0 && r.Special) ? _f2 : _f3;
        Color bg = rank == 1 ? Color.FromArgb(235, 190, 130, 10) : rank == 2 || rank == 3 ? Color.FromArgb(220, 28, 68, 108) : rank == 0 && r.Special ? Color.FromArgb(220, 96, 36, 128) : Color.FromArgb(195, 22, 24, 28);
        Color fg = rank == 1 ? Color.White : rank == 2 || rank == 3 ? Color.FromArgb(170, 230, 255) : rank == 0 && r.Special ? Color.FromArgb(240, 200, 255) : Color.FromArgb(185, 190, 200);
        SizeF z = _g.MeasureString(t, f, 2000, StringFormat.GenericTypographic); float w = Math.Min(_sw - 1, z.Width + S(12)), h = z.Height + S(2), y = cy - h / 2, c = S(8);
        using (var p = new GraphicsPath()) using (var b1 = new SolidBrush(bg)) using (var b2 = new SolidBrush(fg)) {
          p.AddArc(0, y, c, c, 180, 90); p.AddArc(w - c, y, c, c, 270, 90); p.AddArc(w - c, y + h - c, c, c, 0, 90); p.AddArc(0, y + h - c, c, c, 90, 90); p.CloseFigure();
          _g.FillPath(b1, p); _g.DrawString(t, f, b2, S(6), y + S(1), StringFormat.GenericTypographic);
        }
      }
      _g.ResetClip();
    }
    return any;
  }
  // the saved scene with the prices on it, drawn by the same code (check only)
  public void PaintOn(Bitmap scene) {
    lock (_lock) {
      if (_g == null) SheetOpen(); Paint(); _g.Flush();
      if (Alive && !_lost && _fails == 0) using (Graphics g = Graphics.FromImage(scene)) g.DrawImage(_bmp, new Rectangle(_lx, _vy + Reg.Y, _sw, _vh), new Rectangle(0, Off, _sw, _vh), GraphicsUnit.Pixel);
    }
  }
  public void PaintClose() { SheetClose(); }

  // ---- live ----
  class Pane : NativeWindow { public Pane(int x, int y, int w, int h) { var c = new CreateParams { Caption = "poe2-helper-ocr-pins", X = x, Y = y, Width = w, Height = h, Style = unchecked((int)0x80000000), ExStyle = 0x20 | 0x80000 | 0x80 | 0x08000000 | 0x8 }; CreateHandle(c); } }
  public void Start(IntPtr game) { var t = new Thread(() => { try { Loop(game); } catch (Exception e) { End("error: " + e.Message); } }); t.IsBackground = true; t.SetApartmentState(ApartmentState.STA); t.Start(); }
  public bool ClickEnds(int x, int y) { return !Bar.Contains(x - _left, y - _top); }      // dragging the list's own scroll bar is scrolling
  static readonly int[] Buttons = { 1, 2, 4, 5, 6 };                                       // mouse only: left, right, middle, side 1, side 2
  void Loop(IntPtr game) {
    var held = new bool[Buttons.Length]; for (int i = 0; i < held.Length; i++) held[i] = (GetAsyncKeyState(Buttons[i]) & 0x8000) != 0;
    var w = Stopwatch.StartNew(); long t0 = _now, moved = 0; int away = 0, shownOff = -1; bool shown = false, told = false, told2 = false; var pane = new Pane(_left + _lx, _top + _vy + Reg.Y, _sw, _vh);
    IntPtr scr = GetDC(IntPtr.Zero), dc = CreateCompatibleDC(scr), bits; var bi = new BITMAPINFO { biSize = 40, biWidth = Reg.Width, biHeight = -Reg.Height, biPlanes = 1, biBitCount = 32 };
    IntPtr dib = CreateDIBSection(dc, ref bi, 0, out bits, IntPtr.Zero, 0), old = SelectObject(dc, dib);
    try {
      lock (_lock) SheetOpen();
      while (Alive) {
        for (int i = 0; i < held.Length && Alive; i++) {
          int s = GetAsyncKeyState(Buttons[i]);
          if (held[i]) { if ((s & 0x8000) == 0) held[i] = false; continue; }
          if ((s & 0x8001) == 0) continue;
          POINT c; GetCursorPos(out c); if (i > 0 || ClickEnds(c.X, c.Y)) End("click"); else held[i] = true;
        }
        if (!Alive) break;
        if (GetForegroundWindow() != game) { if (++away >= 3) { End("game not in front"); break; } } else away = 0;
        double a = w.Elapsed.TotalMilliseconds;
        if (!BitBlt(dc, 0, 0, Reg.Width, Reg.Height, scr, _left + Reg.X, _top + Reg.Y, 0x00CC0020) && !told) { told = true; lock (_lock) Say("BitBlt error " + Marshal.GetLastWin32Error()); } GdiFlush();
        byte[] px = Spare ?? new byte[Reg.Width * Reg.Height * 4]; Spare = null; Marshal.Copy(bits, px, 0, px.Length);
        double b = w.Elapsed.TotalMilliseconds; int off = Off;
        Feed(px, t0 + (long)b);
        double d = w.Elapsed.TotalMilliseconds; CapMs += b - a; CapMax = Math.Max(CapMax, b - a); TrackMs += d - b; TrackMax = Math.Max(TrackMax, d - b);
        lock (_lock) {
          bool on = Alive && !_lost, drawn = on && Paint();
          if (off != Off || _fails > 0) moved = (long)d;
          if (drawn || on != shown || (on && shownOff != Off)) {
            _g.Flush(); GdiFlush();
            var dst = new POINT { X = _left + _lx, Y = _top + _vy + Reg.Y }; var src = new POINT { X = 0, Y = Math.Max(0, Math.Min(CAP - _vh, Off)) }; var sz = new POINT { X = _sw, Y = _vh };
            var bl = new BLEND { Alpha = (byte)(on ? 255 : 0), Format = 1 };
            if (!UpdateLayeredWindow(pane.Handle, scr, ref dst, ref sz, _dc, ref src, 0, ref bl, 2) && !told2) { told2 = true; Say("UpdateLayeredWindow error " + Marshal.GetLastWin32Error()); }
            if (on && !shown) SetWindowPos(pane.Handle, new IntPtr(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010 | 0x0040);
            shown = on; shownOff = Off; double u = w.Elapsed.TotalMilliseconds - a; if (off != Off) { ShowMs += u; ShowMax = Math.Max(ShowMax, u); }
          }
        }
        Application.DoEvents();
        if (w.ElapsedMilliseconds - moved < 400) { DwmFlush(); Thread.Sleep(0); } else Thread.Sleep(15);      // moving: once per screen refresh
      }
    } finally {
      pane.DestroyHandle(); SelectObject(dc, old); DeleteObject(dib); DeleteDC(dc); ReleaseDC(IntPtr.Zero, scr); lock (_lock) SheetClose();
    }
  }
  [StructLayout(LayoutKind.Sequential)] struct BITMAPINFO { public int biSize, biWidth, biHeight; public short biPlanes, biBitCount; public int biCompression, biSizeImage, biXPels, biYPels, biClrUsed, biClrImportant, colors; }
  [StructLayout(LayoutKind.Sequential)] struct POINT { public int X, Y; }
  [StructLayout(LayoutKind.Sequential, Pack = 1)] struct BLEND { public byte Op, Flags, Alpha, Format; }
  [DllImport("msvcrt.dll", CallingConvention = CallingConvention.Cdecl)] static extern int memcmp(byte[] a, byte[] b, UIntPtr n);
  [DllImport("user32.dll")] static extern short GetAsyncKeyState(int vk);
  [DllImport("user32.dll")] static extern bool GetCursorPos(out POINT p);
  [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")] static extern IntPtr GetDC(IntPtr h);
  [DllImport("user32.dll")] static extern int ReleaseDC(IntPtr h, IntPtr dc);
  [DllImport("user32.dll")] static extern bool SetWindowPos(IntPtr h, IntPtr after, int x, int y, int cx, int cy, uint f);
  [DllImport("dwmapi.dll")] static extern int DwmFlush();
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

# ---- pictures around my death (P2Death) ----
# Its own BelowNormal thread looks at the game window (BitBlt of the screen, only while the game is in front). While the switch is on it keeps the last seconds as
# half-size raw pictures in buffers that are used round and round; after a death it takes full-size ones until told to stop or the steps run out.
# A second BelowNormal thread writes the JPGs. PowerShell (DC-*) only turns it on and off, tells it of a death or a revival, and takes what is finished from Done.
Add-Type -ReferencedAssemblies System.Drawing -TypeDefinition @'
using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Imaging;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;
public class P2Shot { public int[] Px; public int W, H; public long At = long.MinValue; public bool Busy; }      // Busy: waits to be written, not to be drawn over
public class P2Dead { public string Key, End, Err; public int Before, After, Skipped, W, H, Left; public long T0; }      // Left: pictures not written yet
public class P2Took { public int N; public double Sum, Max; public void Add(double ms) { N++; Sum += ms; Max = Math.Max(Max, ms); } public double Avg { get { return N == 0 ? 0 : Sum / N; } } }
public class P2Death {
  const int LATE = 1000;                        // the death line is read up to this much late
  const int FULL = 3;                           // full-size pictures that may wait to be written
  class Job { public P2Shot S; public P2Dead D; public string Name; public bool Before; }
  readonly object _lock = new object(); readonly Stopwatch _w = Stopwatch.StartNew(); readonly Queue<Job> _jobs = new Queue<Job>();
  readonly string _game, _dir;
  int _every, _keep, _count; int[] _until = new int[0], _step = new int[0];
  P2Shot[] _ring, _full; int _next; P2Dead _d; long _dueBefore, _dueAfter; bool _started;
  protected int[] Px; protected int W, H;       // what Look read last
  public readonly ConcurrentQueue<P2Dead> Done = new ConcurrentQueue<P2Dead>();
  public readonly P2Took BeforeMs = new P2Took(), AfterMs = new P2Took();
  public bool On { get; private set; }
  public string Error;
  public P2Death(string game, string dir) { _game = game; _dir = dir; }
  public bool Busy { get { lock (_lock) return _d != null || _jobs.Count > 0; } }
  public int Frames { get { lock (_lock) return _ring == null ? 0 : Array.FindAll(_ring, s => s.At != long.MinValue).Length; } }

  public void Set(int beforeMs, int everyMs, int[] until, int[] step) {
    lock (_lock) {
      _every = everyMs; _keep = beforeMs + LATE; _count = beforeMs > 0 ? (_keep + everyMs - 1) / everyMs + 1 : 0; _until = until; _step = step; _ring = null;
      Monitor.PulseAll(_lock);
    }
  }
  public void Turn(bool on) {
    lock (_lock) {
      if (on == On) return;
      On = on; if (!on) Close("switch");
      if (!_started) { _started = true; Run(Watch); Run(Write); }
      Monitor.PulseAll(_lock);
    }
  }
  static void Run(ThreadStart f) { var t = new Thread(f); t.IsBackground = true; t.Priority = ThreadPriority.BelowNormal; t.Start(); }
  public void Died(string key) {
    lock (_lock) {
      Close("new_death"); Directory.CreateDirectory(_dir);
      long now = _w.ElapsedMilliseconds; _d = new P2Dead { Key = key, T0 = now }; _full = new P2Shot[FULL]; for (int i = 0; i < FULL; i++) _full[i] = new P2Shot();
      if (_ring != null) foreach (P2Shot s in _ring) if (!s.Busy && s.At != long.MinValue && now - s.At <= _keep) Give(s, true, now - s.At);
      _dueAfter = now; Monitor.PulseAll(_lock);
    }
  }
  public void Revived() { lock (_lock) Close("revive"); }

  // these with _lock held
  void Close(string end) { if (_d == null) return; P2Dead d = _d; _d = null; _full = null; d.End = end; if (d.Left == 0) Done.Enqueue(d); }
  void Give(P2Shot s, bool before, long ms) {
    s.Busy = true; _d.Left++; _jobs.Enqueue(new Job { S = s, D = _d, Before = before, Name = _d.Key + (before ? "-before-" : "-after-") + ms.ToString("00000") + ".jpg" }); Monitor.PulseAll(_lock);
  }
  int Step(long ms) { for (int i = 0; i < _until.Length; i++) if (ms < _until[i]) return _step[i]; return 0; }
  static long Next(long due, int step, long now) { return now - due < step ? due + step : now + step; }      // late ones are not made up for

  // ---- the watching thread ----
  void Watch() {
    while (true) {
      bool before, after; P2Dead d; P2Shot s = null; long now;
      lock (_lock) {
        if (!On) { _ring = null; Px = null; Free(); Monitor.Wait(_lock); continue; }
        now = _w.ElapsedMilliseconds;
        if (_d != null && Step(now - _d.T0) == 0) Close("limit");
        d = _d; if (_ring == null) { _ring = new P2Shot[_count]; for (int i = 0; i < _count; i++) _ring[i] = new P2Shot(); _next = 0; }
        before = _count > 0 && now >= _dueBefore; after = d != null && now >= _dueAfter;
        if (!before && !after) {
          long due = Math.Min(_count > 0 ? _dueBefore : long.MaxValue, d != null ? _dueAfter : long.MaxValue);
          if (due == long.MaxValue) Monitor.Wait(_lock); else Monitor.Wait(_lock, (int)(due - now));
          continue;
        }
        if (before) { _dueBefore = Next(_dueBefore, _every, now); s = _ring[_next]; if (s.Busy) s = null; else { s.At = long.MinValue; _next = (_next + 1) % _count; } }
        if (after) _dueAfter = Next(_dueAfter, Step(now - d.T0), now);
      }
      bool seen = false; double a = _w.Elapsed.TotalMilliseconds, b = a;
      try {
        IntPtr h = s != null || after ? Front() : IntPtr.Zero;
        if (h != IntPtr.Zero) { Look(h); b = _w.Elapsed.TotalMilliseconds; if (s != null) Halve(s); seen = true; }
      } catch (Exception e) { Error = "look: " + e.Message; }
      double c = _w.Elapsed.TotalMilliseconds;
      lock (_lock) {
        if (seen && s != null) { s.At = now; BeforeMs.Add(c - a); }
        if (!after || d != _d) continue;
        P2Shot f = seen ? Array.Find(_full, x => !x.Busy) : null;
        if (f == null) { d.Skipped++; continue; }
        int[] old = f.Px; f.Px = Px; Px = old; f.W = d.W = W; f.H = d.H = H; AfterMs.Add(b - a);      // the buffers change places, nothing is copied
        Give(f, false, now - d.T0);
      }
    }
  }
  void Halve(P2Shot s) {
    int w = W / 2, h = H / 2; if (s.Px == null || s.Px.Length != w * h) s.Px = new int[w * h]; s.W = w; s.H = h;
    int[] p = Px, o = s.Px; int at = 0;
    for (int y = 0; y < h; y++) {
      int i = 2 * y * W, j = i + W;
      for (int x = 0; x < w; x++, i += 2, j += 2) {
        int a = p[i], b = p[i + 1], c = p[j], d = p[j + 1];
        o[at++] = ((((a & 0xFF00FF) + (b & 0xFF00FF) + (c & 0xFF00FF) + (d & 0xFF00FF)) >> 2) & 0xFF00FF) | ((((a & 0xFF00) + (b & 0xFF00) + (c & 0xFF00) + (d & 0xFF00)) >> 2) & 0xFF00);
      }
    }
  }
  // ---- the writing thread ----
  void Write() {
    while (true) {
      Job j; string err = null;
      lock (_lock) { while (_jobs.Count == 0) Monitor.Wait(_lock); j = _jobs.Dequeue(); }
      try { Save(j.S, Path.Combine(_dir, j.Name)); } catch (Exception e) { err = "save: " + e.Message; }
      lock (_lock) {
        j.S.Busy = false; P2Dead d = j.D;
        if (err != null) { d.Err = Error = err; d.Skipped++; } else if (j.Before) d.Before++; else d.After++;
        if (--d.Left == 0 && d.End != null) Done.Enqueue(d);
      }
    }
  }

  // ---- the screen and the files (app/pc/check.ps1 puts its own in their place) ----
  IntPtr _front, _dc, _dib, _old, _bits; bool _isGame; int _dw, _dh; ImageCodecInfo _jpg;
  protected virtual IntPtr Front() {
    IntPtr h = GetForegroundWindow();
    if (h != _front) {
      uint pid; GetWindowThreadProcessId(h, out pid); _isGame = false; _front = h;
      try { using (Process p = Process.GetProcessById((int)pid)) _isGame = p.ProcessName == _game; } catch (ArgumentException) { } catch (InvalidOperationException) { }      // its program has just ended
    }
    return _isGame ? h : IntPtr.Zero;
  }
  protected virtual void Look(IntPtr h) {
    RECT r; if (!GetWindowRect(h, out r) || r.Right - r.Left < 2 || r.Bottom - r.Top < 2) throw new Exception("no window rect");
    W = r.Right - r.Left; H = r.Bottom - r.Top;
    if (W != _dw || H != _dh) {
      Free(); var bi = new BITMAPINFO { biSize = 40, biWidth = W, biHeight = -H, biPlanes = 1, biBitCount = 32 };
      _dc = CreateCompatibleDC(IntPtr.Zero); _dib = CreateDIBSection(_dc, ref bi, 0, out _bits, IntPtr.Zero, 0);
      if (_dib == IntPtr.Zero) { Free(); throw new Exception("CreateDIBSection"); }
      _old = SelectObject(_dc, _dib); _dw = W; _dh = H;
    }
    IntPtr scr = GetDC(IntPtr.Zero);
    try { if (!BitBlt(_dc, 0, 0, W, H, scr, r.Left, r.Top, 0x00CC0020)) throw new Exception("BitBlt " + Marshal.GetLastWin32Error()); } finally { ReleaseDC(IntPtr.Zero, scr); }
    GdiFlush(); if (Px == null || Px.Length != W * H) Px = new int[W * H];
    Marshal.Copy(_bits, Px, 0, Px.Length);
  }
  void Free() {
    if (_dc == IntPtr.Zero) return;
    if (_dib != IntPtr.Zero) { SelectObject(_dc, _old); DeleteObject(_dib); }
    DeleteDC(_dc); _dc = _dib = IntPtr.Zero; _dw = _dh = 0;
  }
  protected virtual void Save(P2Shot s, string path) {
    if (_jpg == null) _jpg = Array.Find(ImageCodecInfo.GetImageEncoders(), c => c.FormatID == ImageFormat.Jpeg.Guid);
    GCHandle pin = GCHandle.Alloc(s.Px, GCHandleType.Pinned);
    try {
      using (var b = new Bitmap(s.W, s.H, s.W * 4, PixelFormat.Format32bppRgb, pin.AddrOfPinnedObject())) using (var p = new EncoderParameters(1)) {
        p.Param[0] = new EncoderParameter(System.Drawing.Imaging.Encoder.Quality, 92L); b.Save(path + ".tmp", _jpg, p);
      }
    } finally { pin.Free(); }
    File.Move(path + ".tmp", path);
  }
  [StructLayout(LayoutKind.Sequential)] struct RECT { public int Left, Top, Right, Bottom; }
  [StructLayout(LayoutKind.Sequential)] struct BITMAPINFO { public int biSize, biWidth, biHeight; public short biPlanes, biBitCount; public int biCompression, biSizeImage, biXPels, biYPels, biClrUsed, biClrImportant, colors; }
  [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
  [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr h, out RECT r);
  [DllImport("user32.dll")] static extern IntPtr GetDC(IntPtr h);
  [DllImport("user32.dll")] static extern int ReleaseDC(IntPtr h, IntPtr dc);
  [DllImport("gdi32.dll")] static extern IntPtr CreateCompatibleDC(IntPtr dc);
  [DllImport("gdi32.dll")] static extern IntPtr CreateDIBSection(IntPtr dc, ref BITMAPINFO bi, uint use, out IntPtr bits, IntPtr sec, uint off);
  [DllImport("gdi32.dll")] static extern IntPtr SelectObject(IntPtr dc, IntPtr o);
  [DllImport("gdi32.dll")] static extern bool DeleteObject(IntPtr o);
  [DllImport("gdi32.dll")] static extern bool DeleteDC(IntPtr dc);
  [DllImport("gdi32.dll")] static extern bool GdiFlush();
  [DllImport("gdi32.dll", SetLastError = true)] static extern bool BitBlt(IntPtr dc, int x, int y, int w, int h, IntPtr src, int sx, int sy, uint op);
}
'@

# ---- pictures of the stash and of the temple console (P2Stash) ----
# A picture on the clipboard is opened only while a switch is on (Clip-Tick calls Look) and the game's program runs. It is kept only when the title of the stash or of the temple console and
# the ornament around it are at their place (stash-title.json, temple-title.json, made by app/pc/check.py from a saved screen); any other picture is dropped here in memory: no file, nothing sent.
# All of it runs on its own BelowNormal thread, so neither the window nor the game waits for the PNG.
$stashBad = $null      # it must not take the rest of the helper down with it
try { Add-Type -ReferencedAssemblies System.Windows.Forms, System.Drawing -TypeDefinition @'
using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Imaging;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;
using System.Windows.Forms;
public class P2Pic { public int[] Px; public int W, H, X, Y, Row; }      // Row > 0: Px is only a part of the W x H picture, Row wide, its corner at X, Y
public class P2Stash {
  const int KEEP = 5;                           // the server takes them away; while it is not there only the newest stay
  class Part { public string Kind; public int X, Y, W, H, Step; public double Min; public byte[] Px; }
  readonly List<Part> _parts = new List<Part>(); readonly AutoResetEvent _go = new AutoResetEvent(false);
  readonly string _game, _dir; Thread _t; volatile string _at, _kinds; long _last;
  public readonly ConcurrentQueue<string[]> Done = new ConcurrentQueue<string[]>();      // when it was copied, file name
  public int Seen, Kept; public double Ms, LiveMs; public string Error; public double[] Score = new double[0], Live = new double[0];      // Score: of the last picture, Live: of the title on screen; for helper.debug.json
  public P2Stash(string game, string dir) { _game = game; _dir = dir; }
  // a place of the title in a 1920x1080 picture and its brightness there, one byte for each Step x Step square
  public void Add(string kind, int x, int y, int w, int h, int step, double min, byte[] px) {
    if (px.Length != (w / step) * (h / step)) throw new Exception("stash title: wrong size");
    _parts.Add(new Part { Kind = kind, X = x, Y = y, W = w / step, H = h / step, Step = step, Min = min, Px = px });
  }
  public void Look(string at, string kinds) {      // kinds: those switched on, "stash temple"
    _at = at; _kinds = kinds;
    if (_t == null) { var t = new Thread(Loop); t.IsBackground = true; t.Priority = ThreadPriority.BelowNormal; t.SetApartmentState(ApartmentState.STA); t.Start(); _t = t; }
    _go.Set();
  }
  void Loop() { while (true) { _go.WaitOne(); try { One(_at, _kinds); } catch (Exception e) { Error = e.Message; } } }

  protected void One(string at, string kinds) {
    if (!There() || !Up()) return;
    var w = Stopwatch.StartNew(); P2Pic p = null;
    for (int i = 0; ; i++) { try { p = Grab(); break; } catch (ExternalException) { if (i == 4) throw; Thread.Sleep(60); } }      // another program holds the clipboard
    if (p == null) return;
    Seen++; string kind = Kind(p); Ms = w.Elapsed.TotalMilliseconds; if (kind == null || Array.IndexOf(kinds.Split(' '), kind) < 0) return;
    long hash = 1469598103934665603; unchecked { foreach (int c in p.Px) hash = (hash ^ (c & 0xFFFFFF)) * 1099511628211; }
    if (hash == _last) return;                  // some programs put the same picture in twice
    string name = DateTime.Now.ToString("yyyyMMdd-HHmmss-fff") + (kind == "stash" ? "" : "-" + kind) + ".png", path = Path.Combine(_dir, name);
    Directory.CreateDirectory(_dir); Save(p, path + ".tmp"); File.Move(path + ".tmp", path);
    _last = hash; Kept++; Ms = w.Elapsed.TotalMilliseconds; Done.Enqueue(new[] { at, name });
    string[] all = Directory.GetFiles(_dir); Array.Sort(all, string.CompareOrdinal); for (int i = 0; i < all.Length - KEEP; i++) File.Delete(all[i]);

  }

  // the kind whose every part looks like the saved one, else null. Anything not 16:9 is out at once
  public string Kind(P2Pic p) {
    var score = new double[_parts.Count]; string won = null; Score = score; if (!Wide(p.W, p.H)) return null;
    for (int i = 0; i < score.Length; i++) score[i] = Same(p, _parts[i]);
    foreach (Part t in _parts) if (won == null && All(t.Kind, score)) won = t.Kind;
    return won;
  }
  static bool Wide(int w, int h) { return h >= 720 && Math.Abs(w * 9 - h * 16) <= 16; }
  bool All(string kind, double[] score) { bool all = false; for (int i = 0; i < score.Length; i++) if (_parts[i].Kind == kind) { if (!(score[i] >= _parts[i].Min)) return false; all = true; } return all; }

  public void Forget() { _last = 0; }           // the same picture counts again

  // is the window of this kind on screen now? Only the place of its title in the game window is copied
  public bool OnScreen(string kind, int left, int top, int w, int h) {
    var score = new double[_parts.Count]; Live = score; if (!Wide(w, h)) return false;
    var c = Stopwatch.StartNew(); double k = h / 1080.0; int x0 = w, y0 = h, x1 = 0, y1 = 0;
    foreach (Part t in _parts) if (t.Kind == kind) { x0 = Math.Min(x0, (int)(t.X * k)); y0 = Math.Min(y0, (int)(t.Y * k)); x1 = Math.Max(x1, (int)((t.X + t.W * t.Step) * k) + 1); y1 = Math.Max(y1, (int)((t.Y + t.H * t.Step) * k) + 1); }
    x1 = Math.Min(x1, w); y1 = Math.Min(y1, h); if (x1 <= x0 || y1 <= y0) return false;
    var p = new P2Pic { W = w, H = h, X = x0, Y = y0, Row = x1 - x0, Px = Screen(left + x0, top + y0, x1 - x0, y1 - y0) };
    for (int i = 0; i < score.Length; i++) if (_parts[i].Kind == kind) score[i] = Same(p, _parts[i]);
    LiveMs = c.Elapsed.TotalMilliseconds; return All(kind, score);
  }
  static double Same(P2Pic p, Part t) {         // correlation of the brightness of the squares: -1..1
    double k = p.H / 1080.0, sa = 0, sb = 0, aa = 0, bb = 0, ab = 0; int n = t.Px.Length, row = p.Row > 0 ? p.Row : p.W;
    for (int i = 0; i < n; i++) {
      int x = t.X + i % t.W * t.Step, y = t.Y + i / t.W * t.Step, x0 = (int)(x * k), y0 = (int)(y * k), x1 = Math.Max(x0 + 1, (int)((x + t.Step) * k)), y1 = Math.Max(y0 + 1, (int)((y + t.Step) * k));
      long s = 0; for (int v = y0; v < y1; v++) for (int u = x0; u < x1; u++) { int c = p.Px[(v - p.Y) * row + u - p.X]; s += (c & 255) + 2 * ((c >> 8) & 255) + ((c >> 16) & 255); }
      double a = s / 4.0 / ((x1 - x0) * (y1 - y0)), b = t.Px[i]; sa += a; sb += b; aa += a * a; bb += b * b; ab += a * b;
    }
    double va = aa - sa * sa / n, vb = bb - sb * sb / n; return va < n || vb < n ? 0 : (ab - sa * sb / n) / Math.Sqrt(va * vb);
  }

  // ---- Windows (app/pc/check.ps1 puts its own in their place) ----
  protected virtual bool There() { return IsClipboardFormatAvailable(2) || IsClipboardFormatAvailable(8); }      // CF_BITMAP, CF_DIB; asked without opening it
  protected virtual bool Up() { Process[] all = Process.GetProcessesByName(_game); foreach (Process p in all) p.Dispose(); return all.Length > 0; }
  protected virtual P2Pic Grab() {
    using (Image im = Clipboard.GetImage()) {
      var b = im as Bitmap; if (b == null) return null;
      var p = new P2Pic { W = b.Width, H = b.Height, Px = new int[b.Width * b.Height] };
      BitmapData d = b.LockBits(new Rectangle(0, 0, p.W, p.H), ImageLockMode.ReadOnly, PixelFormat.Format32bppRgb);
      try { for (int y = 0; y < p.H; y++) Marshal.Copy(new IntPtr(d.Scan0.ToInt64() + (long)y * d.Stride), p.Px, y * p.W, p.W); } finally { b.UnlockBits(d); }
      return p;
    }
  }
  protected virtual int[] Screen(int x, int y, int w, int h) {
    using (var b = new Bitmap(w, h, PixelFormat.Format32bppRgb)) {
      using (var g = Graphics.FromImage(b)) g.CopyFromScreen(x, y, 0, 0, b.Size);
      var px = new int[w * h]; BitmapData d = b.LockBits(new Rectangle(0, 0, w, h), ImageLockMode.ReadOnly, PixelFormat.Format32bppRgb);
      try { for (int v = 0; v < h; v++) Marshal.Copy(new IntPtr(d.Scan0.ToInt64() + (long)v * d.Stride), px, v * w, w); } finally { b.UnlockBits(d); }
      return px;
    }
  }
  protected virtual void Save(P2Pic p, string path) {
    GCHandle pin = GCHandle.Alloc(p.Px, GCHandleType.Pinned);
    try { using (var b = new Bitmap(p.W, p.H, p.W * 4, PixelFormat.Format32bppRgb, pin.AddrOfPinnedObject())) b.Save(path, ImageFormat.Png); } finally { pin.Free(); }
  }
  [DllImport("user32.dll")] static extern bool IsClipboardFormatAvailable(uint f);
}
'@ } catch { $stashBad = $_.Exception.Message }

$utf8 = New-Object System.Text.UTF8Encoding($false)
$G = @{ lastMtime = [DateTime]::MinValue; lastId = $null; lastError = $null; clipCount = 0; clipDropped = 0
        drawnAt = $null; beat = [DateTime]::MinValue
        started = (Get-Date).ToString('o'); v2 = $null; gameUp = $true; gameAt = [DateTime]::MinValue
        hotkeySeen = 0; mw = $false; treeov = $false; treeOpen = $false; temple = $false; ovHidden = $false; moving = $false; dragging = $false; screen = ''; plain = $null; ovSeen = 0; ovHotkeyOk = $false
        ocrCount = 0; ocrMs = $null; ocrMatched = 0; ocrErr = $null; stale = @{}; installed = '' }
# the server sends the whole state {slots:{guide,info,rare}}; each slot is replaced, never stacked.
if (Test-Path -LiteralPath (Join-Path $Dir 'installed.txt')) { $G.installed = [IO.File]::ReadAllText((Join-Path $Dir 'installed.txt')).Trim() }
. (Join-Path $Dir 'dto.ps1'); . (Join-Path $Dir 'wire.ps1')
$SlotOrder = @('guide', 'info', 'rare')

# ---- settings ----
# x = 18 (left side), y = -320 (bottom anchor: 320px above screen bottom, cleanly above life globe + life numbers)
$S = @{ x = 18; y = -320; width = 540; opacity = 0.0; font_size = 14; overlay_hotkey = 'Alt+`' }
# the switches of the window's first tab (marketwin.ps1 HW-). Each value lives in one place: these in settings.json "switches" (this line = until first changed),
# the timer and its sound in pstimer.json. pc install keeps both files. the server does not decide any of them.
$SW = @{ tree = $true; judge = $true; info = $true; stash = $true; temple = $true; deathcap = $false }

function Settings-Read {
  if (Test-Path -LiteralPath $P.settings) { return ([IO.File]::ReadAllText($P.settings, $utf8) | ConvertFrom-Json) }
  return (New-Object PSObject)
}
function Settings-Put([string]$name, $value) {
  # one key; the others stay as they are in the file. An unreadable file is left alone (the error goes to last_error)
  $all = Settings-Read
  $all | Add-Member -NotePropertyName $name -NotePropertyValue $value -Force
  $tmp = $P.settings + '.tmp'
  [IO.File]::WriteAllText($tmp, ($all | ConvertTo-Json -Compress -Depth 4), $utf8)
  if (Test-Path -LiteralPath $P.settings) { [IO.File]::Replace($tmp, $P.settings, [NullString]::Value) } else { [IO.File]::Move($tmp, $P.settings) }
}
function SW-Load($all) { foreach ($k in @($SW.Keys)) { if ($null -ne $all.switches.$k) { $SW[$k] = [bool]$all.switches.$k } } }
function SW-On([string]$id) {
  if ($id -eq 'timer') { return [bool]$PST.cfg.enabled }
  if ($id -eq 'sound') { return [bool]$PST.cfg.sound }
  return [bool]$SW[$id]
}
function SW-Set([string]$id, [bool]$on) {
  # takes effect here and now, then is saved
  if ($id -eq 'timer') { PsTimer-Set 'enabled' $on }
  elseif ($id -eq 'sound') { PsTimer-Set 'sound' $on }
  else {
    $SW[$id] = $on
    if ($id -eq 'tree' -and $G.treeov) { TreeOv-Switch 'switch' }
    Render
    Settings-Put 'switches' $SW
  }
  Write-State
}
function Hide-All([bool]$hide) {
  # Alt+` and the window's button: everything drawn over the game, until pressed again. The switches stay as they are
  $G.ovHidden = $hide
  if ($hide) { Ocr-PinsHide; if ($G.pstimer) { PsTimer-Hide } }
  if ($G.treeov) { TreeOv-Switch $(if ($hide) { 'hide all' } else { 'show again' }) }
  Render; Write-State
}

try {
  $j = Settings-Read
  foreach ($k in @('x', 'y', 'width', 'opacity', 'font_size', 'overlay_hotkey')) { if ($null -ne $j.$k) { $S[$k] = $j.$k } }
  if ($j.game_process) { $GameProcess = [string]$j.game_process }
  foreach ($k in @('isle_python', 'isle_port', 'expedition_area_prefix')) { if ($null -ne $j.$k) { $S[$k] = $j.$k } }
  SW-Load $j
} catch { $G.lastError = 'settings: ' + $_.Exception.Message }

# ---- the place of the overlay ----
# y below 0: the lower edge stays that far above the bottom of the screen and the window grows upward. x below 0: at the right edge (the place an older install wrote).
# The place in settings.json is kept as it was chosen; a smaller screen only moves what is seen.
# $script:S and not $S: a button's handler has its own $s (the button), and the two names are one to PowerShell.
$MoveHome = @{ x = 18; y = -320 }
function Overlay-Place {
  if ($G.dragging) { return }
  $w = [double][System.Windows.SystemParameters]::PrimaryScreenWidth; $h = [double][System.Windows.SystemParameters]::PrimaryScreenHeight
  $G.screen = "$w x $h"; $tall = [Math]::Max(120, [double]$win.ActualHeight)
  $x = [double]$script:S.x; if ($x -lt 0) { $x = $w - $script:S.width - 24 }
  $y = [double]$script:S.y; if ($y -lt 0) { $y = [Math]::Max(12, $h + $y - [double]$win.ActualHeight) }
  $win.Left = [Math]::Max(0, [Math]::Min($x, $w - $script:S.width)); $win.Top = [Math]::Max(0, [Math]::Min($y, $h - $tall))
}
function Overlay-Screen {
  # after another resolution
  if ($G.screen -ne "$([double][System.Windows.SystemParameters]::PrimaryScreenWidth) x $([double][System.Windows.SystemParameters]::PrimaryScreenHeight)") { Overlay-Place }
}
function Overlay-Keep($x, $y) { $script:S.x = [int]$x; $script:S.y = [int]$y; Settings-Put 'x' $script:S.x; Settings-Put 'y' $script:S.y; Overlay-Place }
function Move-Set([bool]$on) {
  # only while this is on does the overlay take the mouse (user 2026-12-30: it must be movable, and clicks go to the game the rest of the time)
  $G.moving = $on
  $now = [P2Win]::GetWindowLong($hwnd, -20)
  [void][P2Win]::SetWindowLong($hwnd, -20, $(if ($on) { $now -band (-bnot 0x20) } else { $now -bor 0x20 }))
  $win.IsHitTestVisible = $on
  if ($on) {
    $G.plain = $border.Background      # a place with no color lets the mouse through
    $border.Background = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.Color]::FromArgb(170, 20, 24, 32))
    $border.BorderBrush = $Colors.rare; $border.BorderThickness = New-Object System.Windows.Thickness 2
  } else { $border.Background = $G.plain; $border.BorderThickness = New-Object System.Windows.Thickness 0 }
  Render
  if (-not $on -and $null -eq $G.v2 -and $win.IsVisible) { $win.Hide() }
  Write-State
}
function Move-Note([int]$n) {
  $say = '여기를 끌어 옮기세요. 끝나면 도우미 창에서 [여기에 두기]를 누르세요.'; if (-not $n) { $say += "`n판정과 알림이 이 자리에 뜹니다." }
  $tb = New-Object System.Windows.Controls.TextBlock
  $tb.Text = $say; $tb.TextWrapping = 'Wrap'; $tb.FontSize = 14; $tb.Foreground = $Colors.rare; $tb.Margin = New-Object System.Windows.Thickness 10, 8, 10, 10
  [void]$stack.Children.Add($tb)
}
function Move-Drag {
  if (-not $G.moving) { return }
  $G.dragging = $true
  try { $win.DragMove() } finally { $G.dragging = $false }      # comes back when the button is let go
  $h = [double][System.Windows.SystemParameters]::PrimaryScreenHeight; $tall = [double]$win.ActualHeight
  $low = ($win.Top + $tall / 2) -gt ($h / 2)      # in the lower half the lower edge is kept, so a longer text does not run off the screen
  Overlay-Keep ([Math]::Max(0, $win.Left)) $(if ($low) { -[Math]::Max(1, $h - $win.Top - $tall) } else { [Math]::Max(0, $win.Top) })
}

# ---- overlay window ----
$win = New-Object System.Windows.Window
$win.WindowStyle = 'None'
$win.AllowsTransparency = $true
$win.Background = [System.Windows.Media.Brushes]::Transparent
$win.Topmost = $true
$win.ShowInTaskbar = $false
$win.ShowActivated = $false
$win.Focusable = $false
$win.IsHitTestVisible = $false
$win.ResizeMode = 'NoResize'
$win.SizeToContent = 'Height'
$win.Width = $S.width
$win.Add_SizeChanged({ Overlay-Place })
$win.Add_MouseLeftButtonDown({ try { Move-Drag } catch { $G.lastError = 'move: ' + $_.Exception.Message } })
Overlay-Place
$win.Title = 'poe2-helper'
$border = New-Object System.Windows.Controls.Border
$border.Background = if ([double]$S.opacity -le 0.01) { [System.Windows.Media.Brushes]::Transparent } else { New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.Color]::FromArgb([byte]([Math]::Round([double]$S.opacity * 255)), 0, 0, 0)) }
$border.CornerRadius = New-Object System.Windows.CornerRadius 6
$border.Padding = New-Object System.Windows.Thickness 0, 0, 0, 0
$stack = New-Object System.Windows.Controls.StackPanel
$border.Child = $stack
$win.Content = $border
$hwnd = (New-Object System.Windows.Interop.WindowInteropHelper($win)).EnsureHandle()
# WS_EX_TRANSPARENT (clicks go through) | WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE (never takes focus)
$ex = [P2Win]::GetWindowLong($hwnd, -20)
[void][P2Win]::SetWindowLong($hwnd, -20, ($ex -bor 0x20 -bor 0x80000 -bor 0x80 -bor 0x08000000))

$Colors = @{
  next = [System.Windows.Media.Brushes]::White
  guide = [System.Windows.Media.Brushes]::White
  rare = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.Color]::FromRgb(255, 210, 90))
  info = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.Color]::FromRgb(150, 220, 255))
}

function Write-State {
  # overlay.state.json is what the server reads. How this program itself is doing goes to helper.debug.json, for a person looking into it
  $exNow = [P2Win]::GetWindowLong($hwnd, -20)
  $st = @{
    id = $G.lastId; ts = $G.drawnAt; visible = $win.IsVisible; slots = (V2-Summary)
    topmost = $win.Topmost; ex_topmost = (($exNow -band 0x8) -ne 0); click_through = (($exNow -band 0x20) -ne 0)
    exstyle = ('0x{0:X8}' -f $exNow); clip_listener = $clip.Listening; clip_count = $G.clipCount; clip_dropped = $G.clipDropped
    pid = $PID; session = (Get-Process -Id $PID).SessionId; started = $G.started; stale = @($G.stale.Keys)
    overlay_hidden = $G.ovHidden; overlay_hotkey = $S.overlay_hotkey; overlay_hotkey_ok = $G.ovHotkeyOk
    ocr = @{ count = $G.ocrCount; ms = $G.ocrMs; matched = $G.ocrMatched; visible = (Ocr-PinsVisible); err = $G.ocrErr; title = $OCR.title; title_right = $OCR.right; row_pairs = $OCR.pairs; title_ms = $OCR.titleMs }
    market_win = $null; deathcap = $null; stash = $null; pstimer = $null; tree = $null; content = $null; content_eye = $null; temple = $null
  }
  try { $st.deathcap = (DC-State) } catch { $G.lastError = 'dc-state: ' + $_.Exception.Message }
  if ($STASH.eye) { $st.stash = (Stash-State) }
  if ($G.templeUp) { try { $st.temple = (Temple-State) } catch { $G.lastError = 'temple-state: ' + $_.Exception.Message } }
  if ($G.mw) { try { $st.market_win = (MW-State) } catch { $G.lastError = 'mw-state: ' + $_.Exception.Message } }
  if ($G.mw) { try { $st.content = (CT-State); $st.content_eye = $CT.lastEye } catch { $G.lastError = 'content-state: ' + $_.Exception.Message } }
  if ($G.pstimer) { try { $st.pstimer = (PsTimer-State) } catch { $G.lastError = 'pstimer-state: ' + $_.Exception.Message } }
  if ($G.treeov) { try { $st.tree = (TreeOv-State) } catch { $G.lastError = 'tree-state: ' + $_.Exception.Message } }
  $now7 = [ordered]@{}; foreach ($k in @('tree', 'judge', 'info', 'stash', 'temple', 'deathcap', 'timer', 'sound')) { $now7[$k] = (SW-On $k) }      # not $sw: that is $SW
  $me = New-Dto 'PcStateFile' @{ updated = (Get-Date).ToString('yyyy-MM-ddTHH:mm:sszzz'); game_up = [bool]$G.gameUp; installed = $G.installed; switches = $now7; last_error = $G.lastError }
  [IO.File]::WriteAllText($P.debug, ($st | ConvertTo-Json -Compress -Depth 4), $utf8)
  [IO.File]::WriteAllText($P.state, ($me | ConvertTo-Json -Compress -Depth 4), $utf8)
  $G.beat = [DateTime]::UtcNow
}

function Now-Unix { return [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds() / 1000.0 }

function V2-Live {
  # live slots in fixed order: @(@{name; lines}) ; drops expired; applies max_total by hiding guide lines from the bottom (first guide line stays)
  $out = New-Object System.Collections.ArrayList
  if ($null -eq $G.v2) { return ,$out }
  $now = Now-Unix
  foreach ($n in $SlotOrder) {
    if (($n -eq 'info' -and -not $SW.info) -or ($n -eq 'rare' -and -not ($SW.judge -or $SW.stash))) { continue }      # rare: a judgement or the stash's worth
    if ($n -eq 'guide' -and -not ($G.treeOpen -and $SW.tree)) { continue }      # [다음 특성] only while the passive tree screen is open (user 2026-12-25)
    $sl = $G.v2.slots.$n
    $ls = @($sl.lines)
    if ($null -ne $sl -and [double]$sl.exp -gt $now -and $ls.Count -gt 0) {
      [void]$out.Add(@{ name = $n; id = [string]$sl.id; lines = $ls; tiles = @($sl.tiles | Where-Object { $null -ne $_ }); extra = @($sl.extra | Where-Object { $_ }); title = [string]$sl.title })
    }
  }
  $max = 6; if ($G.v2.max_total) { $max = [int]$G.v2.max_total }
  $total = 0; foreach ($o in $out) { $total += $o.lines.Count }
  if ($total -gt $max) {
    foreach ($o in $out) { if ($o.name -eq 'guide') { $keep = [Math]::Max(1, $o.lines.Count - ($total - $max)); $o.lines = @($o.lines[0..($keep - 1)]) } }
  }
  return ,$out
}

function V2-Summary {
  $r = @{}
  foreach ($o in (V2-Live)) { $r[$o.name] = @{ id = $o.id; n = $o.lines.Count } }
  return $r
}

function Game-Up {
  $now = [DateTime]::UtcNow
  if (($now - $G.gameAt).TotalSeconds -ge 5) {
    $G.gameAt = $now
    $G.gameUp = [bool](Get-Process -Name $GameProcess -ErrorAction SilentlyContinue)
  }
  return $G.gameUp
}

function Render-V2 {
  $stack.Children.Clear()
  $first = $true
  $live = V2-Live
  $hide = ($G.v2.hide_when_game_closed -and -not (Game-Up)) -or $G.ovHidden -or $G.temple      # temple: this window lies over the room cards of the console (temple.ps1)
  foreach ($o in $live) {
    if ($o.tiles -and $o.tiles.Count -gt 0) {
      $wrap = New-Object System.Windows.Controls.StackPanel
      $wrap.Margin = New-Object System.Windows.Thickness 0, ($(if ($first) { 0 } else { 8 })), 0, 0
      if ($o.title) {
        $tt = New-Object System.Windows.Controls.TextBlock
        $tt.Text = [string]$o.title
        $tt.Foreground = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.Color]::FromRgb(220, 228, 240))
        $tt.FontSize = 13
        $tt.FontWeight = 'SemiBold'
        $tt.Margin = New-Object System.Windows.Thickness 2, 0, 0, 4
        [void]$wrap.Children.Add($tt)
      }
      $row = New-Object System.Windows.Controls.StackPanel
      $row.Orientation = 'Vertical'        # one under the other, each a single short line (user, 12-27)
      foreach ($t in $o.tiles) {
        $tone = [string]$t.tone
        $fg = switch ($tone) {
          'good'   { New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.Color]::FromRgb(110, 235, 155)) }
          'bad'    { New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.Color]::FromRgb(255, 140, 120)) }
          'accent' { New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.Color]::FromRgb(120, 190, 255)) }
          'dim'    { New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.Color]::FromRgb(185, 192, 205)) }
          default  { [System.Windows.Media.Brushes]::White }
        }
        $bg = if ($tone -eq 'good') { New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.Color]::FromArgb(230, 22, 44, 34)) }
              else { New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.Color]::FromArgb(230, 24, 28, 36)) }
        $bd = New-Object System.Windows.Controls.Border
        $bd.Background = $bg
        $bd.BorderBrush = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.Color]::FromArgb(190, 82, 92, 110))
        $bd.BorderThickness = New-Object System.Windows.Thickness 1
        $bd.CornerRadius = New-Object System.Windows.CornerRadius 5
        $bd.Padding = New-Object System.Windows.Thickness 9, 3, 10, 4
        $bd.Margin = New-Object System.Windows.Thickness 0, 0, 0, 4
        $bd.HorizontalAlignment = 'Left'
        $tsp = New-Object System.Windows.Controls.StackPanel
        $tsp.Orientation = 'Horizontal'
        $tk = New-Object System.Windows.Controls.TextBlock
        $tk.Width = 30; $tk.VerticalAlignment = 'Center'
        $tk.Text = [string]$t.k; $tk.Foreground = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.Color]::FromRgb(150, 160, 175)); $tk.FontSize = 11
        $tv = New-Object System.Windows.Controls.TextBlock
        $tv.Text = [string]$t.v; $tv.Foreground = $fg; $tv.FontSize = 14; $tv.FontWeight = 'SemiBold'; $tv.VerticalAlignment = 'Center'
        [void]$tsp.Children.Add($tk); [void]$tsp.Children.Add($tv)
        if ($t.sub) {
          $ts = New-Object System.Windows.Controls.TextBlock
          $ts.Margin = New-Object System.Windows.Thickness 9, 0, 0, 0
          $ts.MaxWidth = 270; $ts.TextWrapping = 'Wrap'; $ts.VerticalAlignment = 'Center'
          $ts.Text = [string]$t.sub; $ts.Foreground = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.Color]::FromRgb(200, 208, 220)); $ts.FontSize = 12
          [void]$tsp.Children.Add($ts)
        }
        $bd.Child = $tsp
        [void]$row.Children.Add($bd)
      }
      [void]$wrap.Children.Add($row)
      foreach ($l in $o.extra) {      # under the tiles, folded at the window's width
        $tb = New-Object System.Windows.Controls.TextBlock
        $tb.Text = [string]$l; $tb.TextWrapping = 'Wrap'; $tb.FontSize = 13
        $tb.Foreground = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.Color]::FromRgb(235, 240, 248))
        $eb = New-Object System.Windows.Controls.Border
        $eb.Background = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.Color]::FromArgb(230, 24, 28, 36))
        $eb.CornerRadius = New-Object System.Windows.CornerRadius 5; $eb.HorizontalAlignment = 'Left'
        $eb.Padding = New-Object System.Windows.Thickness 11, 4, 12, 5; $eb.Margin = New-Object System.Windows.Thickness 0, 5, 7, 0
        $eb.Child = $tb; [void]$wrap.Children.Add($eb)
      }
      [void]$stack.Children.Add($wrap)
      $first = $false
      continue
    }
    if ($o.name -eq 'guide') {
      $gbd = New-Object System.Windows.Controls.Border
      $gbd.Background = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.Color]::FromArgb(220, 20, 24, 32))
      $gbd.BorderBrush = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.Color]::FromArgb(170, 72, 82, 98))
      $gbd.BorderThickness = New-Object System.Windows.Thickness 1
      $gbd.CornerRadius = New-Object System.Windows.CornerRadius 5
      $gbd.Padding = New-Object System.Windows.Thickness 10, 6, 10, 6
      $gbd.Margin = New-Object System.Windows.Thickness 0, ($(if ($first) { 0 } else { 8 })), 0, 0
      $gsp = New-Object System.Windows.Controls.StackPanel
      $li = 0
      foreach ($l in $o.lines) {
        $txt = [string]$l
        $tb = New-Object System.Windows.Controls.TextBlock
        $tb.Text = $txt
        $tb.TextWrapping = 'Wrap'
        if ($li -eq 0) {
          $tb.Foreground = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.Color]::FromRgb(235, 240, 248))
          $tb.FontSize = 13; $tb.FontWeight = 'SemiBold'
          $tb.Margin = New-Object System.Windows.Thickness 0, 0, 0, 3
        } elseif ($txt.StartsWith('환불')) {
          $tb.Foreground = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.Color]::FromRgb(255, 170, 145))
          $tb.FontSize = 12; $tb.Margin = New-Object System.Windows.Thickness 0, 1, 0, 1
        } elseif ($txt.StartsWith('찍기')) {
          $tb.Foreground = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.Color]::FromRgb(145, 235, 175))
          $tb.FontSize = 12; $tb.Margin = New-Object System.Windows.Thickness 0, 1, 0, 1
        } else {
          $tb.Foreground = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.Color]::FromRgb(205, 212, 224))
          $tb.FontSize = 12; $tb.Margin = New-Object System.Windows.Thickness 0, 1, 0, 1
        }
        [void]$gsp.Children.Add($tb)
        $li++
      }
      $gbd.Child = $gsp
      [void]$stack.Children.Add($gbd)
      $first = $false
      continue
    }
    $brush = $Colors[[string]$o.name]; if (-not $brush) { $brush = $Colors.info }
    $firstLine = $true
    foreach ($l in $o.lines) {
      $tb = New-Object System.Windows.Controls.TextBlock
      $tb.Text = [string]$l
      $tb.Foreground = $brush
      $tb.FontSize = [double]$script:S.font_size
      $tb.TextWrapping = 'Wrap'
      $top = 2; if ($first) { $top = 0 } elseif ($firstLine) { $top = 10 }
      $tb.Margin = New-Object System.Windows.Thickness 0, $top, 0, 0
      $first = $false; $firstLine = $false
      [void]$stack.Children.Add($tb)
    }
  }
  if ($G.moving) { Move-Note $live.Count }
  if ($G.moving -or ($live.Count -gt 0 -and -not $hide)) {
    if (-not $win.IsVisible) { $win.Show() }
    [void][P2Win]::SetWindowPos($hwnd, [IntPtr](-1), 0, 0, 0, 0, 0x0001 -bor 0x0002 -bor 0x0010)
  } elseif ($win.IsVisible) { $win.Hide() }
}

function Render { if ($null -ne $G.v2 -or $G.moving) { Render-V2 } }

function Wire-Read([string]$type, [string]$path) {
  # a file from the server -> its content, $null while it is being replaced (read it again), $false when it is of another version (the window says so: $G.stale)
  try { $d = Read-Dto $type ([IO.File]::ReadAllText($path, $utf8)); $G.stale.Remove($type); return $d } catch {
    if ($_.Exception.Message -notlike 'dto:*') { return $null }
    $G.stale[$type] = $true; $G.lastError = [IO.Path]::GetFileName($path) + ' ' + $_.Exception.Message
    return $false
  }
}

function Overlay-Tick {
  $changed = $false
  Overlay-Screen
  if (Test-Path -LiteralPath $P.overlay) {
    $mt = [IO.File]::GetLastWriteTimeUtc($P.overlay)
    if ($mt -ne $G.lastMtime) {
      $o = Wire-Read 'OverlayFile' $P.overlay
      if ($null -ne $o) {
        $G.lastMtime = $mt; $changed = $true
        if ($o -isnot [bool] -and $o.id -ne $G.lastId) { $G.lastId = $o.id; $G.v2 = $o; $G.drawnAt = (Get-Date).ToString('o') }
      }
    }
  }
  $now = [DateTime]::UtcNow
  if ($null -ne $G.v2) {
    # redraw when a slot expires or the game starts/stops
    $sig = ((V2-Live) | ForEach-Object { $_.name + ':' + $_.lines.Count }) -join ','
    $sig = $sig + '|' + [string](Game-Up)
    if ($sig -ne $G.v2sig) { $G.v2sig = $sig; $changed = $true }
  }
  if ($changed) { Render }
  if ($changed -or ($now - $G.beat).TotalSeconds -ge 30) { Write-State }
}

function Get-ClipText {
  for ($i = 0; $i -lt 5; $i++) {
    try {
      if ([System.Windows.Clipboard]::ContainsText()) { return [System.Windows.Clipboard]::GetText() }
      return $null
    } catch { Start-Sleep -Milliseconds 60 }
  }
  return $null
}

function Clip-Tick {
  [uint32]$fgPid = 0; $last = $null   # PowerShell variable names are case-insensitive: never reuse $P
  while ($clip.Q.TryDequeue([ref]$fgPid)) { $last = $fgPid }
  if ($null -eq $last) { return }
  $kinds = @('stash', 'temple' | Where-Object { $SW[$_] }) -join ' '
  if ($kinds -and $STASH.eye) { $STASH.eye.Look((Get-Date).ToString('yyyy-MM-ddTHH:mm:sszzz'), $kinds) }      # a picture: whichever window is in front, a capture tool puts it there
  if (-not $SW.judge) { return }      # switched off: the text is not even read
  $name = $null
  try { $name = (Get-Process -Id $last -ErrorAction Stop).ProcessName } catch { }
  if ($name -ne $GameProcess) { return }
  $text = Get-ClipText
  if ($text -and ($text -match '(?m)^--------\s*$')) {
    if ((Test-Path -LiteralPath $P.clip) -and ((Get-Item -LiteralPath $P.clip).Length -gt $ClipMaxBytes)) {
      if (Test-Path -LiteralPath $P.clip1) { Remove-Item -LiteralPath $P.clip1 -Force }
      Move-Item -LiteralPath $P.clip -Destination $P.clip1
    }
    $line = @{ ts = (Get-Date).ToString('o'); text = $text } | ConvertTo-Json -Compress
    [IO.File]::AppendAllText($P.clip, $line + "`n", $utf8)
    $G.clipCount++
  } else { $G.clipDropped++ }
  $text = $null
}

# ---- pictures of the stash (P2Stash above) ----
$STASH = @{ eye = $null }

function Stash-Init {
  # without the saved title nothing passes: no part, no picture
  foreach ($one in @(@('stash', $P.stashTitle), @('temple', $P.templeTitle))) {
    foreach ($sp in ([IO.File]::ReadAllText($one[1], $utf8) | ConvertFrom-Json)) { $STASH.eye.Add($one[0], $sp.x, $sp.y, $sp.w, $sp.h, $sp.step, $sp.min, [Convert]::FromBase64String($sp.px)) }
  }
}

function Stash-Tick {
  # what its thread has saved -> one line each in stash.jsonl, which the reader passes on to the server
  $sr = $null
  while ($STASH.eye.Done.TryDequeue([ref]$sr)) {
    if ((Test-Path -LiteralPath $P.stash) -and ((Get-Item -LiteralPath $P.stash).Length -gt $ClipMaxBytes)) { Remove-Item -LiteralPath $P.stash -Force }
    [IO.File]::AppendAllText($P.stash, ((New-Dto 'StashLine' @{ ts = $sr[0]; name = $sr[1] }) | ConvertTo-Json -Compress) + "`n", $utf8)
    if ($sr[1] -like '*-temple.png' -and $G.templeUp) { Temple-Took $sr[1] }
  }
}

function Stash-State { $se = $STASH.eye; return @{ seen = $se.Seen; kept = $se.Kept; score = @($se.Score | ForEach-Object { [Math]::Round($_, 3) }); ms = [Math]::Round($se.Ms); err = $se.Error } }

# ---- death capture (4) ----
# Scoping note: PowerShell variables are dynamically scoped and case-insensitive. Functions below never use the
# script-level names ($P, $S, $G, $DC, $j, $win, $clip, $msgs, ...) for their own locals.
$DC = @{ mtime = [DateTime]::MinValue; cfg = $null; rx = $null; back = $null; log = $null; logOk = $false; off = [int64]-1; lastOff = [int64]-1
         eye = $null; deaths = 0; last = $null; err = $null }

function DC-Key([string]$ts) {
  # capture key: digits of the log time, '-' after the date: '2026/12/16 01:28:55' -> '20261216-012855' (same rule as deathcap.py _key)
  $dg = $ts -replace '\D', ''
  if ($dg.Length -ne 14) { return $null }
  return $dg.Substring(0, 8) + '-' + $dg.Substring(8)
}

function DC-Took($tk) { return @{ avg = [Math]::Round($tk.Avg, 1); max = [Math]::Round($tk.Max, 1); n = $tk.N } }

function DC-State {
  $dx = $DC.eye
  return @{ on = $SW.deathcap; running = $dx.On; busy = $dx.Busy; frames = $dx.Frames; before_ms = (DC-Took $dx.BeforeMs); after_ms = (DC-Took $dx.AfterMs)
            rx_ok = ($null -ne $DC.rx); log_ok = $DC.logOk; off = $DC.off; deaths = $DC.deaths; last = $DC.last; err = $DC.err; eye_err = $dx.Error }
}

function DC-LoadConfig {
  if (-not (Test-Path -LiteralPath $P.dc)) {
    if ($null -ne $DC.cfg) { $DC.cfg = $null; $DC.rx = $null; $DC.mtime = [DateTime]::MinValue }
    return
  }
  $mt = [IO.File]::GetLastWriteTimeUtc($P.dc)
  if ($mt -eq $DC.mtime) { return }
  $cf = Wire-Read 'DeathcapConfig' $P.dc; if ($null -eq $cf) { return }   # being replaced; next tick
  $DC.mtime = $mt
  $DC.cfg = $cf
  $DC.err = $null
  $DC.rx = $null
  if ($cf -is [bool]) { return }      # of another version: Wire-Read has said so
  try {
    $DC.back = [regex]::new([string]$cf.revive_pattern, [System.Text.RegularExpressions.RegexOptions]::Multiline)
    $DC.rx = [regex]::new([string]$cf.pattern, [System.Text.RegularExpressions.RegexOptions]::Multiline)
  } catch { $DC.err = 'pattern: ' + $_.Exception.Message }
  $DC.eye.Set([int]$cf.before_ms, [int]$cf.before_every_ms, [int[]]@($cf.after | ForEach-Object { $_[0] }), [int[]]@($cf.after | ForEach-Object { $_[1] }))
  if ([string]$cf.log -ne $DC.log) { $DC.log = [string]$cf.log; $DC.off = [int64]-1; $DC.lastOff = [int64]-1 }   # new log path: start at its end
}

function DC-Index($row) {
  # one line per death, written when nothing more comes for it: the server waits for it
  if (-not (Test-Path -LiteralPath $P.dcDir)) { [void](New-Item -ItemType Directory -Force -Path $P.dcDir) }
  [IO.File]::AppendAllText($P.dcIndex, (($row | ConvertTo-Json -Compress) + "`n"), $utf8)
  $DC.last = $row
}

function DC-Prune {
  # Windows keeps the last keep_deaths capture keys (index lines and pictures); the server already has its own copies
  if (-not (Test-Path -LiteralPath $P.dcIndex)) { return }
  $keep = 30; if ($DC.cfg -and $DC.cfg.keep_deaths) { $keep = [int]$DC.cfg.keep_deaths }
  $lines = @([IO.File]::ReadAllLines($P.dcIndex, $utf8) | Where-Object { $_.Trim() })
  $keys = New-Object System.Collections.ArrayList
  $rows = @()
  foreach ($ln in $lines) {
    $kk = $null
    try { $kk = [string]($ln | ConvertFrom-Json).ts_log } catch { }
    $rows += ,@($kk, $ln)
    if ($kk -and -not $keys.Contains($kk)) { [void]$keys.Add($kk) }
  }
  if ($keys.Count -le $keep) { return }
  $alive = @{}
  foreach ($kk in $keys.GetRange($keys.Count - $keep, $keep)) { $alive[$kk] = $true }
  $out = @($rows | Where-Object { $_[0] -and $alive.ContainsKey($_[0]) } | ForEach-Object { $_[1] })
  $tmp = $P.dcIndex + '.tmp'
  [IO.File]::WriteAllText($tmp, (($out -join "`n") + "`n"), $utf8)
  [IO.File]::Copy($tmp, $P.dcIndex, $true); Remove-Item -LiteralPath $tmp -Force
  $oldest = [string]$keys[$keys.Count - $keep]      # a death still being captured has no line yet: only older ones go
  foreach ($fi in @(Get-ChildItem -LiteralPath $P.dcDir -File)) {
    if ($fi.Name -match '^\d{8}-\d{6}-' -and [string]::CompareOrdinal($fi.Name, 0, $oldest, 0, 15) -lt 0) { Remove-Item -LiteralPath $fi.FullName -Force -ErrorAction SilentlyContinue }
  }
}

function DC-OnDeath([string]$ts, [int64]$lineOff) {
  if ($lineOff -le $DC.lastOff) { return }       # the same death line is handled once
  $DC.lastOff = $lineOff
  $DC.deaths++
  $key = DC-Key $ts
  if (-not $key) { $DC.err = 'bad ts: ' + $ts; return }
  $age = 0
  try { $age = ((Get-Date) - [DateTime]::ParseExact($ts, 'yyyy/MM/dd HH:mm:ss', [Globalization.CultureInfo]::InvariantCulture)).TotalSeconds } catch { }
  if ($age -gt 20) {   # read late (process was stalled): the death screen is gone, record only
    DC-Index ([ordered]@{ ts_log = $key; done = $true; before = 0; after = 0; end = $null; skipped = 0; err = 'stale'; w = 0; h = 0; at = (Get-Date).ToString('o') })
    return
  }
  $DC.eye.Died($key)
}

function DC-ReadLog {
  if (-not (Test-Path -LiteralPath $DC.log)) { $DC.logOk = $false; return }
  $DC.logOk = $true
  $text = $null; $base = [int64]0
  $fs = [IO.File]::Open($DC.log, 'Open', 'Read', 'ReadWrite,Delete')
  try {
    $len = $fs.Length
    if ($DC.off -lt 0) { $DC.off = $len; return }                 # start at the end: old lines are never replayed
    if ($len -lt $DC.off) { $DC.off = [int64]0; $DC.lastOff = [int64]-1 }   # new log file
    if ($len -le $DC.off) { return }
    [void]$fs.Seek($DC.off, 'Begin')
    $n = [int][Math]::Min($len - $DC.off, 1MB)
    $buf = New-Object byte[] $n
    $got = 0
    while ($got -lt $n) { $rd = $fs.Read($buf, $got, $n - $got); if ($rd -le 0) { break }; $got += $rd }
    if ($got -le 0) { return }
    $lf = [Array]::LastIndexOf($buf, [byte]10, $got - 1)
    if ($lf -lt 0) { if ($got -ge 1MB) { $DC.off += $got }; return }   # partial line: wait for its end
    $text = $utf8.GetString($buf, 0, $lf + 1)
    $base = $DC.off
    $DC.off += $lf + 1
  } finally { $fs.Close() }
  if (-not $text) { return }
  # deaths and revivals in the order of their lines: one piece of the log may hold both
  $hits = @($DC.rx.Matches($text) | ForEach-Object { @{ at = $_.Index; ts = [string]$_.Groups['ts'].Value } }) + @($DC.back.Matches($text) | ForEach-Object { @{ at = $_.Index; ts = $null } })
  foreach ($hit in @($hits | Sort-Object { $_.at })) {
    if ($null -eq $hit.ts) { $DC.eye.Revived() } else { DC-OnDeath $hit.ts ($base + $utf8.GetByteCount($text.Substring(0, $hit.at))) }
  }
}

function DC-Flush {
  # the deaths whose pictures are all written
  $dd = $null
  while ($DC.eye.Done.TryPeek([ref]$dd)) {
    DC-Index ([ordered]@{ ts_log = $dd.Key; done = $true; before = $dd.Before; after = $dd.After; end = $dd.End; skipped = $dd.Skipped; err = $dd.Err; w = $dd.W; h = $dd.H; at = (Get-Date).ToString('o') })
    [void]$DC.eye.Done.TryDequeue([ref]$dd)      # only now: a line that could not be written is tried again
    try { DC-Prune } catch { $DC.err = 'prune: ' + $_.Exception.Message }
    Write-State
  }
}

function DC-Tick {
  DC-LoadConfig
  $able = $SW.deathcap -and $null -ne $DC.rx -and [bool]$DC.log
  $DC.eye.Turn($able)
  if ($able) { DC-ReadLog } else { $DC.off = [int64]-1 }
  DC-Flush
}

function DC-Stop {
  # the helper closes: what is waiting is still written
  $DC.eye.Turn($false)
  for ($i = 0; $i -lt 30 -and $DC.eye.Busy; $i++) { Start-Sleep -Milliseconds 100 }
  DC-Flush
}

# ---- prices beside the rows of the '룬형태 조합' list (Ctrl+` while the list is on screen, marketwin.ps1 MW-Toggle) ----
$OCR = @{ ready = $false; plate = $null; title = $null; right = $null; pairs = $null; sure = $false; titleMs = $null; eng = $null; asTask = $null; win = $null; canvas = $null; hwnd = [IntPtr]::Zero; until = [DateTime]::MinValue; timer = $null; held = @{}; list = $null; feed = $null; dump = $null; listAt = $null; listCpu = 0.0 }

function Ocr-Init {
  if ($OCR.ready) { return $true }
  Add-Type -AssemblyName System.Runtime.WindowsRuntime
  $OCR.asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
  })[0]
  [void][Windows.Storage.Streams.InMemoryRandomAccessStream, Windows.Storage.Streams, ContentType=WindowsRuntime]
  [void][Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
  [void][Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
  [void][Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
  [void][Windows.Media.Ocr.OcrResult, Windows.Foundation, ContentType=WindowsRuntime]
  [void][Windows.Globalization.Language, Windows.Globalization, ContentType=WindowsRuntime]
  $OCR.eng = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage((New-Object Windows.Globalization.Language 'ko'))
  if ($null -eq $OCR.eng) { $OCR.eng = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages() }
  if ($null -eq $OCR.eng) { throw 'no_ocr_engine' }
  $OCR.ready = $true
  return $true
}

function Ocr-Await($winrtTask, $resType) {
  $m = $OCR.asTask.MakeGenericMethod($resType)
  $t = $m.Invoke($null, @($winrtTask))
  $t.Wait(-1) | Out-Null
  return $t.Result
}

function Ocr-PinsEnsure {
  if ($null -ne $OCR.win) { return }
  $pw = New-Object System.Windows.Window
  $pw.WindowStyle = 'None'
  $pw.AllowsTransparency = $true
  $pw.Background = [System.Windows.Media.Brushes]::Transparent
  $pw.Topmost = $true
  $pw.ShowInTaskbar = $false
  $pw.ShowActivated = $false
  $pw.Focusable = $false
  $pw.IsHitTestVisible = $false
  $pw.ResizeMode = 'NoResize'
  $pw.Title = 'poe2-helper-ocr-pins'
  $cv = New-Object System.Windows.Controls.Canvas
  $cv.Background = [System.Windows.Media.Brushes]::Transparent
  $pw.Content = $cv
  $ph = (New-Object System.Windows.Interop.WindowInteropHelper($pw)).EnsureHandle()
  $pex = [P2Win]::GetWindowLong($ph, -20)
  [void][P2Win]::SetWindowLong($ph, -20, ($pex -bor 0x20 -bor 0x80000 -bor 0x80 -bor 0x08000000))
  $OCR.win = $pw; $OCR.canvas = $cv; $OCR.hwnd = $ph
}

function Ocr-PinsVisible {
  return (($null -ne $OCR.list -and $OCR.list.Alive) -or ($null -ne $OCR.win -and $OCR.win.IsVisible))
}

function Ocr-PinsHide {
  $OCR.until = [DateTime]::MinValue
  if ($null -ne $OCR.timer) { $OCR.timer.Stop() }
  if ($null -ne $OCR.list) { $OCR.list.End('key') }        # Ocr-ListTick then writes the record
  if ($null -ne $OCR.win -and $OCR.win.IsVisible) { $OCR.win.Hide() }
}

function Ocr-PinTick {
  # plain pins stand still, so they go after 20 s; the followed list stays until its panel closes (P2List sees that)
  if ($null -ne $OCR.win -and $OCR.win.IsVisible -and [DateTime]::UtcNow -gt $OCR.until) { Ocr-PinsHide }
}

# Any mouse click takes the pins away (P2List watches the buttons itself). Only while pins are shown, a 30 ms timer asks Windows whether a mouse button is down
# (left, right, middle, side 1, side 2; never the keyboard). No hook, nothing swallowed or sent: the click goes to the game as usual.
$OcrButtons = @(0x01, 0x02, 0x04, 0x05, 0x06)
function Ocr-ClickWatch {
  # a button already down when the pins appear counts only after it was let go; this first read also clears old "was pressed" bits
  $OCR.held = @{}
  foreach ($vk in $OcrButtons) { $OCR.held[$vk] = (([P2Win]::GetAsyncKeyState($vk) -band 0x8000) -ne 0) }
  if ($null -eq $OCR.timer) {
    $OCR.timer = New-Object System.Windows.Threading.DispatcherTimer
    $OCR.timer.Interval = [TimeSpan]::FromMilliseconds(30)
    $OCR.timer.Add_Tick({ try { Ocr-ClickTick } catch { $OCR.timer.Stop(); $G.lastError = 'ocr-click: ' + $_.Exception.Message } })
  }
  $OCR.timer.Start()
}

function Ocr-ClickTick {
  $hit = $false
  foreach ($vk in $OcrButtons) {
    $key = [int][P2Win]::GetAsyncKeyState($vk)
    if ($OCR.held[$vk]) { if (($key -band 0x8000) -eq 0) { $OCR.held[$vk] = $false } }
    elseif ($key -band 0x8001) { $hit = $true }          # 0x1: pressed and let go between two ticks
  }
  if ($hit) { Ocr-PinsHide; Write-State }
}

function Ocr-Norm([string]$s) {
  if (-not $s) { return '' }
  $t = $s.Replace('리I벨', '레벨').Replace('리l벨', '레벨').Replace('레밸', '레벨').Replace('리벨', '레벨').Replace('른', '룬').Replace('오부', '오브').Replace('마식학', '마석학')
  return ([regex]::Replace($t, '[^가-힣a-zA-Z0-9]', '')).ToLowerInvariant()
}

function Ocr-FmtEx([double]$ex, [double]$cEx, [double]$dEx) {
  $b = if ($ex -ge 10) { ('{0:0} ex' -f $ex) } elseif ($ex -ge 1) { ('{0:0.0} ex' -f $ex) } else { ('{0:0.00} ex' -f $ex) }
  if ($dEx -gt 0 -and $ex -ge ($dEx * 0.8)) { return ('{0:0.0} div' -f ($ex / $dEx)) }
  if ($cEx -gt 0 -and $ex -ge ($cEx * 0.9)) { return ('{0} ({1:0.0}카)' -f $b, ($ex / $cEx)) }
  return $b
}

function Ocr-Unturn([double]$x, [double]$y, [double]$deg, [double]$w, [double]$h) {
  # OcrResult.TextAngle: when the engine thinks the text is tilted it turns the picture back by that angle and gives boxes in the turned picture.
  # Turning a point clockwise by the angle around the picture centre gives its place on the screen (Microsoft docs, TextAngle remarks).
  $a = $deg * [Math]::PI / 180; $dx = $x - $w / 2; $dy = $y - $h / 2
  return @(($w / 2 + $dx * [Math]::Cos($a) - $dy * [Math]::Sin($a)), ($h / 2 + $dx * [Math]::Sin($a) + $dy * [Math]::Cos($a)))
}

function Ocr-Read($bmp) {
  # picture -> @{ deg; lines = @(@{ raw; x; y; x2; y2 }) }, places already turned back to the screen
  $ms = New-Object System.IO.MemoryStream
  try {
    $bmp.Save($ms, [System.Drawing.Imaging.ImageFormat]::Png)
    $ms.Position = 0
    $ras = [System.IO.WindowsRuntimeStreamExtensions]::AsRandomAccessStream($ms)
    $dec = Ocr-Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($ras)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $sbmp = Ocr-Await ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    $res = Ocr-Await ($OCR.eng.RecognizeAsync($sbmp)) ([Windows.Media.Ocr.OcrResult])
  } finally { $ms.Dispose() }
  $deg = 0.0; if ($null -ne $res.TextAngle) { $deg = [double]$res.TextAngle }
  $lines = New-Object System.Collections.ArrayList
  foreach ($ln in $res.Lines) {
    $raw = [string]$ln.Text
    if (-not $raw -or -not $raw.Trim()) { continue }
    $minX = 99999.0; $maxX = 0.0; $mids = @(); $hts = @()
    foreach ($w in $ln.Words) {
      $br = $w.BoundingRect
      $lx = $br.X; $rx = $br.X + $br.Width; $cy = $br.Y + $br.Height / 2
      if ($deg -ne 0) {                                # word by word: straight text taken for tilted text climbs or falls along the line
        $a0 = Ocr-Unturn $lx $cy $deg $bmp.Width $bmp.Height; $a1 = Ocr-Unturn $rx $cy $deg $bmp.Width $bmp.Height
        $lx = $a0[0]; $rx = $a1[0]; $cy = ($a0[1] + $a1[1]) / 2
      }
      if ($lx -lt $minX) { $minX = $lx }
      if ($rx -gt $maxX) { $maxX = $rx }
      $mids += $cy; $hts += $br.Height
    }
    # height and middle of the middle word: one stray tall mark must not move the line
    $mid = @($mids | Sort-Object)[[int][Math]::Floor(($mids.Count - 1) / 2)]; $half = @($hts | Sort-Object)[[int][Math]::Floor(($hts.Count - 1) / 2)] / 2
    [void]$lines.Add(@{ raw = $raw; x = $minX; y = $mid - $half; x2 = $maxX; y2 = $mid + $half })
  }
  return @{ deg = $deg; lines = $lines }
}

# ---- '룬형태 조합' panel: only the rows of that panel, matched only against its reward list (Ocr-Prices) ----

function Ocr-Reward([string]$raw, $rs) {
  # one panel row -> @{ raw; ko; qty (0 = not known); ex; tag }. No match, or two names equally close -> '값 모름'
  $body = $raw.Trim(); $qty = 0; $pre = $false
  $m = [regex]::Match($body, '^([0-9]+|[lI|])\s*(?:[xX×Ⅸ]|\)\()\s*(.+)$')
  if ($m.Success) { $pre = $true; $qty = 1; if ($m.Groups[1].Value -match '^[0-9]+$') { $qty = [int]$m.Groups[1].Value }; $body = $m.Groups[2].Value }
  $nb = Ocr-Norm $body; $bare = $nb -replace '[0-9]', ''
  $nums = (@([regex]::Matches($body, '[0-9]+') | ForEach-Object { $_.Value }) -join ',')
  $hit = $null; $r1 = 0.0; $r2 = 0.0
  foreach ($it in $rs) {
    $nk = [string]$it[0]; $cn = [string]$it[3]
    if (($cn -and $cn -ne $nums) -or ($nb.Contains('레벨') -and -not $nk.Contains('레벨'))) { continue }
    $r = [P2Win]::Sim($(if ($cn) { $nb } else { $bare }), $nk)
    if ($r -gt $r1) { $hit = $it; $r2 = $r1; $r1 = $r } elseif ($r -gt $r2) { $r2 = $r }
  }
  if ($null -eq $hit -or $r1 -lt 0.65 -or ($r1 - $r2) -lt 1e-6) { return @{ raw = $raw; ko = $null; qty = $qty; ex = 0.0; tag = '값 모름' } }
  $ex = [double]$hit[2]; $tag = [string]$hit[4]; $qs = @($hit[5])
  if (-not $pre -and $qs.Count -eq 1) { $qty = [int]$qs[0] }
  if ($qs -notcontains $qty) {                       # quantity not read, or one the list does not have
    $qty = 0
    if ($ex -gt 0) { $tag = '1개 ' + (Ocr-FmtEx $ex 0 0) + $(if ($tag) { ' · ' + $tag }) + ' · 수량 모름'; $ex = 0.0 }
  }
  return @{ raw = $raw; ko = [string]$hit[1]; qty = $qty; ex = $ex * $qty; tag = $tag }
}

function Ocr-Panel($lines, $rs, [double]$k) {
  # The panel always lies at the same place, so its title need not be read: rows = lines on the page whose right end is where the rows end (535).
  # A little off it still counts, the engine drops a last letter or adds a stray mark; one line per row.
  # -> one hit per row from top to bottom, or $null when none is on the reward list. $k = picture height / 1080
  $edge = 535 * $k; $best = @()
  foreach ($l in @($lines | Where-Object { $_.y -gt 150 * $k -and $_.y2 -lt 690 * $k -and $_.x2 -ge ($edge - 45 * $k) -and $_.x2 -le ($edge + 15 * $k) } | Sort-Object { $_.y })) {
    if ($best.Count -gt 0 -and ($l.y - $best[-1].y) -lt 20 * $k) {
      if ([Math]::Abs($l.x2 - $edge) -lt [Math]::Abs($best[-1].x2 - $edge)) { $best[-1] = $l }
    } else { $best += $l }
  }
  $out = New-Object System.Collections.ArrayList
  $known = 0
  foreach ($l in $best) {
    $h = Ocr-Reward $l.raw $rs
    if (-not $h.ko -and (Ocr-Norm $l.raw).Length -lt 3) { continue }      # a speck on the paper
    $h.x = [Math]::Max($l.x2, $edge); $h.y = $l.y; $h.line = $l
    if ($h.ko) { $known++ }
    [void]$out.Add($h)
  }
  if ($known -eq 0) { return $null }
  return ,@($out)                                     # rows the engine missed altogether: P2List finds them by their edges and has them read
}

function Ocr-Old([string]$at) {
  # when the prices are from, if that is more than 6 hours ago ('12-26 16:45'), else ''
  try { $t = [DateTimeOffset]::Parse($at) } catch { return '' }
  if (([DateTimeOffset]::Now - $t).TotalHours -le 6) { return '' }
  return $t.ToString('MM-dd HH:mm')
}
function Ocr-Prices($rp) {
  # rune_prices of market.json -> @{ at; old; chaos; divine; runeshape = rows @(name as Ocr-Norm gives it, name, ex of one (0 = not known), its numbers, words, @(quantities)) }
  if ($null -eq $rp) { return $null }
  $rows = New-Object System.Collections.ArrayList
  foreach ($r in $rp.rows) {
    $tag = [string]$r.tag
    if ($null -eq $r.each_ex -and $tag -notmatch '\d\s*(d|ex)|\d~\d|모름') { $tag = $(if ($tag) { $tag + ' · ' }) + '값 모름' }
    [void]$rows.Add(@((Ocr-Norm $r.text), [string]$r.text, [double]$r.each_ex, (@([regex]::Matches($r.text, '[0-9]+') | ForEach-Object { $_.Value }) -join ','), $tag, @($r.qty)))
  }
  return @{ at = [string]$rp.at; old = (Ocr-Old $rp.at); chaos = [double]$rp.chaos_ex; divine = [double]$rp.divine_ex; runeshape = $rows }
}

function Ocr-Label($h, $prices) {
  # words of a price label without the rank: the price and what is to be said of it, or only the words when there is no price
  $t = if ($h.ex -gt 0) { (Ocr-FmtEx $h.ex $prices.chaos $prices.divine) + $(if ($h.tag) { ' · ' + $h.tag }) } else { [string]$h.tag }
  if (($h.ex -gt 0 -or $t -match '^1개 |\d~\d') -and $prices.old) { $t += ' (' + [string]$prices.old + ')' }
  return $t
}
function Ocr-Special($h, [string]$t) { return ($h.ex -le 0 -and $t -match '대박|초희귀|은혜|열쇠|최대 \d+d') }

function Ocr-ListOpen($bmp, $hits, $prices, [int]$left, [int]$top) {
  # the panel on this picture as a P2List holding the rows already read, or $null when no row edge is seen (then plain pins).
  # Rows not read here, even all of them, are read one by one by Ocr-ListTick.
  $ls = New-Object P2List $left, $top, $bmp.Height
  if ($ls.Reg.Right -gt $bmp.Width) { return $null }
  [void]$ls.Feed([P2List]::Grab($bmp, $ls.Reg), 0)
  if ($ls.Rows().Count -eq 0) { return $null }
  foreach ($h in $hits) {
    if (-not $h.ko -or $h.qty -le 0) { continue }          # not read well: P2List asks for that row alone
    $t = Ocr-Label $h $prices
    [void]$ls.Seed(($h.line.y + $h.line.y2) / 2, $h.raw, $h.ko, $h.qty, $h.ex, $t, (Ocr-Special $h $t))
  }
  return $ls
}

function Ocr-Suspect($bmp, $prices, [int]$left, [int]$top) {
  # Row edges but no title: reads single rows (about 20 ms each, at most six) until two are on the reward list and end where rows end.
  # -> @{ list = the P2List, or $null when it is not the panel; seen = what was read }
  $k = $bmp.Height / 1080; $seen = @(); $n = 0
  $ls = Ocr-ListOpen $bmp @() $prices $left $top
  while ($null -ne $ls -and $n -lt 2 -and $seen.Count -lt 6 -and $null -ne ($job = $ls.NextRead())) {
    $h = Ocr-ListRead $job $prices
    Ocr-ListPut $ls $job $h; $seen += $h
    if ($h.ko -and $h.right -ge 490 * $k -and $h.right -le 550 * $k) { $n++ }
    if ($n -eq 0 -and $seen.Count -ge 3) { break }
  }
  if ($n -lt 2) { $ls = $null }
  return @{ list = $ls; seen = $seen }
}

function Ocr-ListRead($job, $prices) {
  # one row picture -> the answer for P2List.Put
  $t0 = [Diagnostics.Stopwatch]::StartNew()
  $h = $null
  foreach ($l in (Ocr-Read $job.Bmp).lines) {
    $r = Ocr-Reward $l.raw @($prices.runeshape)
    $r.right = $job.X + $l.x2 / 2                            # the row picture is twice as large
    if ($null -eq $h -or ($r.ko -and (-not $h.ko -or ($h.qty -eq 0 -and $r.qty -gt 0)))) { $h = $r }
  }
  if ($null -eq $h) { $h = Ocr-Reward '' @(); $h.right = 0 }
  $h.text = Ocr-Label $h $prices; $h.special = Ocr-Special $h $h.text; $h.ms = $t0.Elapsed.TotalMilliseconds
  $job.Bmp.Dispose()
  return $h
}
function Ocr-ListPut($ls, $job, $h) { $ls.Put($job.Gen, $job.Id, $h.raw, [string]$h.ko, $h.qty, $h.ex, $h.text, $h.special, $h.ms) }

function Ocr-ListTick {
  $ls = $OCR.list
  if (-not $ls.Alive) { $OCR.feed.Stop(); Ocr-ListEnd; Write-State; return }
  $job = $ls.NextRead()
  if ($null -eq $job) { return }
  $h = @{ raw = ''; ko = $null; qty = 0; ex = 0.0; text = '값 모름'; special = $false; ms = 0.0 }
  try { $h = Ocr-ListRead $job $MW.prices } catch { $G.lastError = 'ocr-row: ' + $_.Exception.Message }
  Ocr-ListPut $ls $job $h
}

function Ocr-ListStat($ls) {
  # what happened, for ocr_last.json: how it ended, moves, costs, what was lost and why, and every row
  $n = [Math]::Max(1, $ls.Frames); $mv = [Math]::Max(1, $ls.Moves); $rd = [Math]::Max(1, $ls.Reads)
  return [ordered]@{ end = $ls.Why; frames = $ls.Frames; moves = $ls.Moves; max_step = $ls.MaxStep; restarts = $ls.Resets; covered = $ls.Hidden; reads = $ls.Reads
    grab_ms = @([Math]::Round($ls.CapMs / $n, 1), [Math]::Round($ls.CapMax, 1)); follow_ms = @([Math]::Round($ls.TrackMs / $n, 1), [Math]::Round($ls.TrackMax, 1))
    shown_ms = @([Math]::Round($ls.ShowMs / $mv, 1), [Math]::Round($ls.ShowMax, 1)); read_ms = [Math]::Round($ls.ReadMs / $rd, 1); log = @($ls.Log())
    rows = @($ls.Rows() | ForEach-Object { [ordered]@{ at = $_.E - [P2List]::Zero; raw = $_.Raw; ko = $_.Ko; qty = $_.Qty; ex = [Math]::Round($_.Ex, 2); label = $_.Drawn; fit = [Math]::Round($_.Match, 2) } }) }
}

function Ocr-ListEnd {
  $ls = $OCR.list; $OCR.list = $null
  try {
    $st = Ocr-ListStat $ls
    $sec = ([DateTime]::UtcNow - $OCR.listAt).TotalSeconds
    $st.seconds = [Math]::Round($sec, 1); $st.cpu_core_pct = [Math]::Round(100 * ((Get-Process -Id $PID).CPU - $OCR.listCpu) / [Math]::Max(0.1, $sec), 1)
    $OCR.dump.track = $st
    [IO.File]::WriteAllText((Join-Path $Dir 'ocr_last.json'), ($OCR.dump | ConvertTo-Json -Depth 5 -Compress), $utf8)
    if ($ls.Reads -ge 3 -and -not ($st.rows | Where-Object { $_.ko })) { Copy-Item -LiteralPath (Join-Path $Dir 'ocr_last.png') -Destination (Ocr-Miss $OCR.dump) -Force }      # was up without one price
    $lost = $ls.LostPicture(); if ($null -ne $lost) { $lost.Save((Join-Path $Dir 'ocr_lost.png'), [System.Drawing.Imaging.ImageFormat]::Png); $lost.Dispose() }
  } catch { $G.lastError = 'ocr-list: ' + $_.Exception.Message }
}

function Ocr-Plate {
  # the title of the rune list as pictures (tree_banner.cs): the whole of it, and its right part
  if ($null -eq $OCR.plate) {
    $lib = Join-Path $Dir 'dcomp_lib'
    if (-not ('Plate' -as [type])) { Add-Type -ReferencedAssemblies System.Drawing -Path (Join-Path $lib 'tree_banner.cs') }
    $OCR.plate = @([Plate]::Rune($lib), [Plate]::RuneRight($lib))
  }
  return $OCR.plate
}

function Ocr-TitleSeen($saved) {
  # -> the game window's rectangle when the rune list may be on it, else $null. $OCR.sure: its title was seen, else only row edges were (Ocr-Suspect decides).
  # One small picture from the title down to the last row, no text is read, so the key stays quick on every other screen. $saved: a picture of the window instead (check).
  $OCR.title = $null; $OCR.right = $null; $OCR.pairs = $null; $OCR.sure = $false
  $rc = if ($saved) { @(0, 0, $saved.Width, $saved.Height) } else { CT-Game }
  if (-not $rc) { return $null }
  $t0 = [Diagnostics.Stopwatch]::StartNew(); $part = $saved
  $w = $rc[2] - $rc[0]; $h = $rc[3] - $rc[1]; $k = $h / 1080; $x0 = 0; $y0 = 0
  try {
    if (-not $saved) {
      $x0 = [int](244 * $k); $y0 = [int](116 * $k)
      $part = Ocr-Shot @(($rc[0] + $x0), ($rc[1] + $y0), ($rc[0] + [int](543 * $k)), ($rc[1] + [int](690 * $k)))
    }
    $OCR.title = [Math]::Round((Ocr-Plate)[0].ScorePart($part, $x0, $y0, $w, $h), 3)
    if ($OCR.title -lt 0.4) { $OCR.right = [Math]::Round((Ocr-Plate)[1].ScorePart($part, $x0, $y0, $w, $h), 3) }      # the small window of a content can lie on the left part
    $OCR.sure = ($OCR.title -ge 0.4 -or $OCR.right -ge 0.6)
    # our own window can lie on the place of the edges, and its words are no rows
    if (-not $OCR.sure -and ($saved -or -not $mwWin.IsVisible)) { $OCR.pairs = (New-Object P2List $rc[0], $rc[1], $h).RowPairs($part, $x0, $y0) }
  } catch { $G.lastError = 'ocr-title: ' + $_.Exception.Message } finally { if (-not $saved -and $null -ne $part) { $part.Dispose() } }
  $OCR.titleMs = [Math]::Round($t0.Elapsed.TotalMilliseconds, 1)
  if ($OCR.sure -or $OCR.pairs -ge 1) { return $rc }
  return $null
}

function Ocr-Find($bmp, $prices, [int]$left, [int]$top, $read) {
  # one picture of a window where Ocr-TitleSeen saw something -> @{ list; deg; hits; diag; panel }. $read: lines already read (check)
  if ($OCR.sure) {
    if (-not $read) { $read = Ocr-Read $bmp }
    $r = Ocr-Scan $bmp $read $prices
    $r.deg = $read.deg; $r.list = Ocr-ListOpen $bmp $r.hits $prices $left $top
    return $r
  }
  $s = Ocr-Suspect $bmp $prices $left $top
  return @{ list = $s.list; deg = $null; hits = @($s.seen | Where-Object { $_.ko }); panel = ($null -ne $s.list)
    diag = @($s.seen | ForEach-Object { [ordered]@{ raw = $_.raw; ko = $_.ko; qty = $_.qty; ex = [Math]::Round($_.ex, 2); tag = $_.tag; x2 = [int]$_.right } }) }
}

function Ocr-Miss($dump) {
  # the panel was suspected but no price went up: keeps that record beside the last one, the newest six. -> where its picture belongs
  $f = Join-Path $Dir ('ocr_miss-' + [DateTime]::Now.ToString('yyyyMMdd-HHmmss'))
  try {
    foreach ($e in @('png', 'json')) { Get-ChildItem -Path (Join-Path $Dir ('ocr_miss-*.' + $e)) | Sort-Object Name -Descending | Select-Object -Skip 5 | Remove-Item -Force }
    [IO.File]::WriteAllText($f + '.json', ($dump | ConvertTo-Json -Depth 5 -Compress), $utf8)
  } catch { $G.lastError = 'ocr-miss: ' + $_.Exception.Message }
  return $f + '.png'
}

function Ocr-Keep($bmp, $dump, [bool]$up) {
  # the last picture and what was read from it, and once more under its own name when no price went up. The picture is given away: it is written on another thread.
  $pics = @(Join-Path $Dir 'ocr_last.png')
  if (-not $up) { $pics += Ocr-Miss $dump }
  [P2List]::SaveLater($bmp, $pics)
  try { [IO.File]::WriteAllText((Join-Path $Dir 'ocr_last.json'), ($dump | ConvertTo-Json -Depth 4 -Compress), $utf8) } catch { $G.lastError = 'ocr-keep: ' + $_.Exception.Message }
}

function Ocr-Scan($bmp, $read, $prices) {
  # lines of one picture -> @{ hits; diag; panel }
  $panel = Ocr-Panel $read.lines @($prices.runeshape) ($bmp.Height / 1080)
  $hits = @($panel | Where-Object { $null -ne $_ })
  $diag = @($read.lines | Select-Object -First 80 | ForEach-Object { $l = $_; Ocr-Diag $l ($hits | Where-Object { [object]::ReferenceEquals($_.line, $l) } | Select-Object -First 1) })
  return @{ hits = $hits; diag = $diag; panel = ($null -ne $panel) }
}

function Ocr-Diag($l, $h) {
  $d = [ordered]@{ raw = $l.raw; norm = (Ocr-Norm $l.raw); qty = 1; ko = $null; ex = 0; tag = ''; x = [int]$l.x; y = [int]$l.y; x2 = [int]$l.x2; y2 = [int]$l.y2 }
  if ($null -ne $h) { $d.qty = $h.qty; $d.ko = $h.ko; $d.ex = [Math]::Round($h.ex, 2); $d.tag = $h.tag }
  return $d
}

function Ocr-Shot($rc) {
  $w = $rc[2] - $rc[0]; $h = $rc[3] - $rc[1]
  $b = New-Object System.Drawing.Bitmap $w, $h
  $g2 = [System.Drawing.Graphics]::FromImage($b)
  try { $g2.CopyFromScreen($rc[0], $rc[1], 0, 0, (New-Object System.Drawing.Size $w, $h)) } finally { $g2.Dispose() }
  return $b
}

function Ocr-CheckRead([string]$path) {
  # the lines of a saved ocr_last.json as Ocr-Read would give them
  $d = [IO.File]::ReadAllText($path, $utf8) | ConvertFrom-Json
  $ls = New-Object System.Collections.ArrayList
  foreach ($l in $d.lines) { [void]$ls.Add(@{ raw = [string]$l.raw; x = [double]$l.x; y = [double]$l.y; x2 = [double]$l.x2; y2 = [double]$l.y2 }) }
  return @{ deg = 0.0; lines = $ls }
}

function Ocr-Check([string[]]$files, [double]$turn, [string]$from) {
  # helper.ps1 -Check <png>[,<png>...] [-Turn degrees] [-Lines ocr_last.json] [-Out picture]: takes saved screens through what the key does, one line of result each.
  # Shows no window and writes nothing but -Out, and with -Keep the records the key would leave (into this file's folder). -Turn tilts the picture first, to see that the places come back; -Lines gives the first reading instead of the engine.
  # Next to this file: dto.ps1, wire.ps1, market.json (prices), dcomp_lib (tree_banner.cs, rune_title.png). look_ms: what every key press costs; find_ms: more when something was seen.
  $pr = Ocr-Prices (Read-Dto 'WindowView' ([IO.File]::ReadAllText((Join-Path $Dir 'market.json'), $utf8))).rune_prices
  [void](Ocr-Init); [void](Ocr-Plate); $warm = $false
  foreach ($path in $files) {
    $src = [System.Drawing.Image]::FromFile($path)
    $bmp = New-Object System.Drawing.Bitmap $src.Width, $src.Height
    $g2 = [System.Drawing.Graphics]::FromImage($bmp)
    $g2.TranslateTransform($src.Width / 2, $src.Height / 2); $g2.RotateTransform([single]$turn); $g2.TranslateTransform(-$src.Width / 2, -$src.Height / 2)
    $g2.DrawImage($src, 0, 0, $src.Width, $src.Height)
    $g2.Dispose(); $src.Dispose()
    if (-not $warm) { [void](Ocr-TitleSeen $bmp); $warm = $true }                # the first call also compiles
    $seen = [bool](Ocr-TitleSeen $bmp); if ($turn) { $OCR.sure = $true; $seen = $true }
    $o = [ordered]@{ file = [IO.Path]::GetFileName($path); title = $OCR.title; right = $OCR.right; pairs = $OCR.pairs; sure = $OCR.sure; look_ms = $OCR.titleMs; find_ms = 0; up = $false }
    if ($seen) {
      $t0 = [Diagnostics.Stopwatch]::StartNew()
      $r = Ocr-Find $bmp $pr 0 0 $(if ($from) { Ocr-CheckRead $from })
      $o.find_ms = [int]$t0.Elapsed.TotalMilliseconds; $o.up = ($null -ne $r.list); $o.deg = $r.deg; $o.first = @($r.hits | Where-Object { $_.ko }).Count
      if ($null -ne $r.list) {
        while ($null -ne ($job = $r.list.NextRead())) { Ocr-ListPut $r.list $job (Ocr-ListRead $job $pr) }
        if ($Out) { $r.list.PaintOn($bmp); $bmp.Save($Out, [System.Drawing.Imaging.ImageFormat]::Png); $r.list.PaintClose() }
        $o.list = Ocr-ListStat $r.list
      }
      $o.lines = @($r.diag)
    }
    if ($Keep -and $seen) { $t0 = [Diagnostics.Stopwatch]::StartNew(); Ocr-Keep $bmp $o $o.up; $o.keep_ms = [int]$t0.Elapsed.TotalMilliseconds; Start-Sleep -Milliseconds 1100 } else { $bmp.Dispose() }
    $o | ConvertTo-Json -Depth 5 -Compress
  }
}

function Ocr-CheckRoll([string[]]$files, [string]$closed) {
  # helper.ps1 -Check a.png,b.png,c.png -Closed game.png [-Out dir]: plays a scrolling list through P2List and the reading above.
  # The list is made of the rows of the given whole-window screens put under each other; frames are 16 ms apart, an answer arrives as late as its reading took.
  # Prints per scene how far the followed place was from the true one, unread rows left on screen, and the costs. -Out keeps a picture per scene.
  $pr = Ocr-Prices (Read-Dto 'WindowView' ([IO.File]::ReadAllText((Join-Path $Dir 'market.json'), $utf8))).rune_prices
  [void](Ocr-Init)
  $pics = @($files | ForEach-Object { New-Object System.Drawing.Bitmap $_ }); $base = $pics[0]
  $x0 = 45; $y0 = 153; $wd = 501; $ht = 535
  $cuts = @($pics | ForEach-Object {                 # rows of each screen, down to the shadow under the last whole one
      $l = New-Object P2List 0, 0, 1080; [void]$l.Feed([P2List]::Grab($_, $l.Reg), 0); $last = $l.Rows()[-1]; $l.ScreenY($last) + 18 + 8 - $y0 })
  $glue = {
    param($order)
    $h = 0; foreach ($i in $order) { $h += $cuts[$i] }
    $sh = New-Object System.Drawing.Bitmap $wd, $h; $g2 = [System.Drawing.Graphics]::FromImage($sh); $y = 0
    foreach ($i in $order) { $g2.DrawImage($pics[$i], (New-Object System.Drawing.Rectangle 0, $y, $wd, $cuts[$i]), (New-Object System.Drawing.Rectangle $x0, $y0, $wd, $cuts[$i]), [System.Drawing.GraphicsUnit]::Pixel); $y += $cuts[$i] }
    $g2.Dispose(); return $sh
  }
  $all = @(0..($pics.Count - 1)); $rev = @($all | Sort-Object -Descending)
  $one = & $glue $all; $two = & $glue $rev; $end = $one.Height - $ht
  $odd = New-Object System.Drawing.Bitmap $one           # the same list but for one row
  $g2 = [System.Drawing.Graphics]::FromImage($odd); $g2.DrawImage($one, (New-Object System.Drawing.Rectangle 0, 566, $wd, 47), (New-Object System.Drawing.Rectangle 0, 1118, $wd, 47), [System.Drawing.GraphicsUnit]::Pixel); $g2.Dispose()
  $frame = {
    param($sh, [double]$off, $cover)
    $f = New-Object System.Drawing.Bitmap $base; $g2 = [System.Drawing.Graphics]::FromImage($f)
    $g2.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::Bilinear; $g2.PixelOffsetMode = [System.Drawing.Drawing2D.PixelOffsetMode]::Half
    $g2.DrawImage($sh, (New-Object System.Drawing.RectangleF $x0, $y0, $wd, $ht), (New-Object System.Drawing.RectangleF 0, $off, $wd, $ht), [System.Drawing.GraphicsUnit]::Pixel)
    if ($cover) { $g2.FillRectangle([System.Drawing.Brushes]::Black, 180, 300, 330, 190); $g2.DrawString('덮는 설명 글 1x 카오스 오브', (New-Object System.Drawing.Font 'Malgun Gothic', 14), [System.Drawing.Brushes]::White, 200, 340) }
    $g2.Dispose(); return $f
  }
  $steps = { param([double]$a, [double]$b, [double]$d) $o = @(); $v = $a; while ([Math]::Abs($b - $v) -gt $d) { $v += $d * [Math]::Sign($b - $v); $o += $v }; return @($o + $b) }
  $still = { param([double]$v, [int]$n) return @(@($v) * $n) }
  $scenes = @(
    @{ name = 'down'; sheet = $one; offs = @(& $steps 0 $end 18) }
    @{ name = 'end-stop'; sheet = $one; offs = @(& $still $end 25) }
    @{ name = 'up'; sheet = $one; offs = @(& $steps $end 0 18) }
    @{ name = 'fast'; sheet = $one; offs = @(& $steps 0 $end 210) + @(& $steps $end 0 210) + @(& $steps 0 $end 210) }
    @{ name = 'half-pixel'; sheet = $one; offs = @(& $steps $end 40.5 23.3) }
    @{ name = 'covered'; sheet = $one; cover = $true; offs = @(& $steps 40.5 300 18) + @(& $still 300 60) }
    @{ name = 'uncovered'; sheet = $one; offs = @(& $still 300 10) }
    @{ name = 'one-row-differs'; sheet = $odd; offs = @(& $still 300 60) }
    @{ name = 'other-list'; sheet = $two; offs = @(& $still 0 60) }
    @{ name = 'jump-unseen'; sheet = $two; offs = @(& $still 780 40) }
    @{ name = 'jump-back'; sheet = $two; offs = @(& $still 400 5) + @(& $still 700 5) }
    @{ name = 'closed'; sheet = $null; offs = @(1..8) })
  $f = & $frame $one 0 $false
  $scan = Ocr-Scan $f (Ocr-Read $f) $pr
  $ls = Ocr-ListOpen $f $scan.hits $pr 0 0
  if (-not $scan.panel -or $null -eq $ls) { return '{"error":"no panel on the first frame"}' }
  $now = 0.0; $due = $null; $out2 = @(); $shut = New-Object System.Drawing.Bitmap $closed
  foreach ($sc in $scenes) {
    $base0 = $null; $gen = -1; $worst = 0.0; $lost = 0; $r0 = $ls.Reads; $t0 = $now; $diff = 0; $c0 = $ls.TrackMs; $n0 = $ls.Frames; $ls.TrackMax = 0
    foreach ($o in $sc.offs) {
      if (-not $ls.Alive) { break }
      if ($null -ne $f) { $f.Dispose() }
      $f = if ($null -eq $sc.sheet) { New-Object System.Drawing.Bitmap $shut } else { & $frame $sc.sheet $o ([bool]$sc.cover) }
      $now += 16; $px = [P2List]::Grab($f, $ls.Reg)
      $w = [Diagnostics.Stopwatch]::StartNew(); $ok = $ls.Feed($px, [long]$now); $ms = $w.Elapsed.TotalMilliseconds; $ls.TrackMs += $ms; $ls.TrackMax = [Math]::Max($ls.TrackMax, $ms)
      if (-not $ok) { $lost++ } elseif ($sc.sheet) {
        if ($gen -ne $ls.Gen) { $gen = $ls.Gen; $base0 = if ($gen -eq 1) { [P2List]::Zero } else { $ls.Off - $o } }
        $diff = [Math]::Abs($ls.Off - $base0 - $o); $worst = [Math]::Max($worst, $diff)
      }
      if ($null -ne $due -and $now -ge $due.at) { Ocr-ListPut $ls $due.job $due.h; $due = $null }
      if ($null -eq $due) { $job = $ls.NextRead(); if ($null -ne $job) { $h = Ocr-ListRead $job $pr; $due = @{ at = $now + $h.ms; job = $job; h = $h } } }
    }
    $seen = @($ls.Rows() | Where-Object { $sy = $ls.ScreenY($_); $sy -gt 175 -and $sy -lt 668 })
    $n = [Math]::Max(1, $ls.Frames - $n0)
    $out2 += [ordered]@{ scene = $sc.name; alive = $ls.Alive; frames = $n; off_by_max = [Math]::Round($worst, 1); not_followed = $lost; reads = $ls.Reads - $r0; restarts = $ls.Resets; rows = $ls.Rows().Count
      on_screen = $seen.Count; unread_on_screen = @($seen | Where-Object { -not $_.Read }).Count; hidden_on_screen = @($seen | Where-Object { $_.Bad }).Count; follow_ms = [Math]::Round(($ls.TrackMs - $c0) / $n, 2); follow_max = [Math]::Round($ls.TrackMax, 1) }
    if ($Out) { $ls.PaintOn($f); $cr = $f.Clone((New-Object System.Drawing.Rectangle 0, 60, 960, 660), $f.PixelFormat); $cr.Save((Join-Path $Out ('roll-' + $sc.name + '.png')), [System.Drawing.Imaging.ImageFormat]::Png); $cr.Dispose() }
    if ($sc.name -eq 'up') { $full = (Ocr-ListStat $ls).rows }
  }
  $ls.PaintClose()
  # the live loop itself, 2 s against whatever this session's screen shows: from ssh that is no game, so it must end by itself without an error
  $f = & $frame $one 0 $false; $live = Ocr-ListOpen $f $scan.hits $pr 0 0; $c0 = (Get-Process -Id $PID).CPU
  $live.Start([P2Win]::Fg()); Start-Sleep -Milliseconds 2000
  $lv = Ocr-ListStat $live; $lv.Remove('rows'); $lv.cpu_ms = [int](1000 * ((Get-Process -Id $PID).CPU - $c0))
  return ([ordered]@{ scenes = $out2; list_px = $one.Height; list = (Ocr-ListStat $ls); rows_after_up = $full; live = $lv } | ConvertTo-Json -Depth 5 -Compress)
}

function Ocr-PinScan($rc) {
  # puts the prices beside the rows of the '룬형태 조합' list in the game window $rc (from Ocr-TitleSeen). -> $true when they are up
  $t0 = [DateTime]::UtcNow
  $bmp = $null
  try {
    if ($null -eq $MW.prices) { return $false }
    $MW.prices.old = Ocr-Old $MW.prices.at
    $hw = [P2Win]::Fg()
    [void](Ocr-Init)
    $cw = $rc[2] - $rc[0]; $ch = $rc[3] - $rc[1]
    for ($try = 1; $try -le 3; $try++) {             # a book still opening is read again (P2List also starts over when it finds it moved)
      if ($null -ne $bmp) { $bmp.Dispose(); $bmp = $null; Start-Sleep -Milliseconds 120 }
      $bmp = Ocr-Shot $rc
      $scan = Ocr-Find $bmp $MW.prices $rc[0] $rc[1]
      if ($null -ne $scan.list -or (-not $OCR.sure -and $scan.hits.Count -eq 0)) { break }      # edges only and no reward read: another screen, no second look
    }
    $ls = $scan.list; $hits = $scan.hits; $diagLines = $scan.diag
    $el = [int]([DateTime]::UtcNow - $t0).TotalMilliseconds
    $G.ocrCount++; $G.ocrMs = $el; $G.ocrMatched = $hits.Count; $G.ocrErr = $null
    # Always overwrite 1 diagnostic capture + OCR dump for later analysis when a screen misses. The picture is saved behind the window's back.
    $up = ($null -ne $ls -or $scan.panel)
    $dump = [ordered]@{ ts = ([DateTime]::Now.ToString('o')); ms = $el; rect = @($rc[0], $rc[1], $rc[2], $rc[3]); deg = $scan.deg; title = $OCR.title; title_right = $OCR.right; row_pairs = $OCR.pairs; panel = $up; tries = [Math]::Min($try, 3); matched = $hits.Count; total = $diagLines.Count; lines = @($diagLines) }
    $give = $bmp; $bmp = $null; Ocr-Keep $give $dump $up
    if (-not $up) { return $false }
    if ($null -ne $ls) {
      $OCR.list = $ls; $OCR.dump = $dump; $OCR.listAt = [DateTime]::UtcNow; $OCR.listCpu = (Get-Process -Id $PID).CPU
      if ($null -eq $OCR.feed) {
        $OCR.feed = New-Object System.Windows.Threading.DispatcherTimer
        $OCR.feed.Interval = [TimeSpan]::FromMilliseconds(20)
        $OCR.feed.Add_Tick({ try { Ocr-ListTick } catch { $OCR.feed.Stop(); if ($null -ne $OCR.list) { $OCR.list.End('error') }; $OCR.list = $null; $G.lastError = 'ocr-list: ' + $_.Exception.Message } })
      }
      $ls.Start($hw); $OCR.feed.Start()
      Write-State
      return $true
    }

    $sorted = @($hits | Sort-Object -Property @{ Expression = { $_.ex }; Descending = $true })
    Ocr-PinsEnsure
    # DPI scale (physical px -> WPF DIP)
    $sx = 1.0; $sy = 1.0
    try {
      $psrc = [System.Windows.PresentationSource]::FromVisual($win)
      if ($null -ne $psrc -and $null -ne $psrc.CompositionTarget) {
        $m = $psrc.CompositionTarget.TransformFromDevice
        $sx = $m.M11; $sy = $m.M22
      }
    } catch { }
    $OCR.win.Left = $rc[0] * $sx; $OCR.win.Top = $rc[1] * $sy
    $OCR.win.Width = $cw * $sx; $OCR.win.Height = $ch * $sy
    $OCR.canvas.Children.Clear()

    $rankIdx = 0
    for ($i = 0; $i -lt $sorted.Count; $i++) {
      $h = $sorted[$i]
      $hasPrice = ($h.ex -gt 0)
      $txt = Ocr-Label $h $MW.prices
      $special = Ocr-Special $h $txt
      $rank = 0
      if ($hasPrice) {
        $rankIdx++
        $rank = $rankIdx
        if ($rank -eq 1) { $txt = [char]0x2605 + ' 1위 ' + $txt }
        elseif ($rank -le 3) { $txt = ('{0}위 {1}' -f $rank, $txt) }
      }

      $bd = New-Object System.Windows.Controls.Border
      $bd.CornerRadius = New-Object System.Windows.CornerRadius 4
      $bd.Padding = New-Object System.Windows.Thickness 6, 1, 6, 1
      $tb = New-Object System.Windows.Controls.TextBlock
      $tb.Text = $txt
      $tb.FontFamily = New-Object System.Windows.Media.FontFamily('Malgun Gothic, Segoe UI')
      if ($rank -eq 1) {
        $bd.Background = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.Color]::FromArgb(235, 190, 130, 10))
        $tb.Foreground = [System.Windows.Media.Brushes]::White
        $tb.FontWeight = 'Bold'
        $tb.FontSize = 14
      } elseif ($rank -ge 2 -and $rank -le 3) {
        $bd.Background = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.Color]::FromArgb(220, 28, 68, 108))
        $tb.Foreground = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.Color]::FromRgb(170, 230, 255))
        $tb.FontWeight = 'SemiBold'
        $tb.FontSize = 13
      } elseif ($special) {
        $bd.Background = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.Color]::FromArgb(220, 96, 36, 128))
        $tb.Foreground = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.Color]::FromRgb(240, 200, 255))
        $tb.FontWeight = 'SemiBold'
        $tb.FontSize = 13
      } else {
        $bd.Background = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.Color]::FromArgb(195, 22, 24, 28))
        $tb.Foreground = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.Color]::FromRgb(185, 190, 200))
        $tb.FontSize = 12
      }
      $bd.Child = $tb
      $px = ($h.x + 10) * $sx
      $py = [Math]::Max(0, ($h.y - 2) * $sy)
      [System.Windows.Controls.Canvas]::SetLeft($bd, $px)
      [System.Windows.Controls.Canvas]::SetTop($bd, $py)
      [void]$OCR.canvas.Children.Add($bd)
    }

    $OCR.until = [DateTime]::UtcNow.AddSeconds(20)
    if (-not $OCR.win.IsVisible) { $OCR.win.Show() }
    Ocr-ClickWatch
    [void][P2Win]::SetWindowPos($OCR.hwnd, [IntPtr](-1), 0, 0, 0, 0, 0x0001 -bor 0x0002 -bor 0x0010)
    Write-State
    return $true
  } catch {
    $G.ocrErr = ('L' + $_.InvocationInfo.ScriptLineNumber + ': ' + $_.Exception.Message)
    $G.lastError = 'ocr: ' + $G.ocrErr
    Write-State
    return $false
  } finally {
    if ($null -ne $bmp) { $bmp.Dispose() }
  }
}

if ($Check) {
  [Console]::OutputEncoding = $utf8
  if ($Closed) { Ocr-CheckRoll @($Check -split ',') $Closed } else { Ocr-Check @($Check -split ',') $Turn $Lines }
  exit 0
}

$clip = New-Object P2Clip
$DC.eye = New-Object P2Death $GameProcess, $P.dcDir
if (-not $stashBad) { try { $STASH.eye = New-Object P2Stash $GameProcess, $P.stashDir; Stash-Init } catch { $stashBad = $_.Exception.Message } }
if ($stashBad) { $G.lastError = 'stash: ' + $stashBad }
# hide-all hotkey (settings overlay_hotkey, default Alt+`): Hide-All, without activating anything
function Parse-Hotkey([string]$spec) {
  $mods = 0x4000; $vk = 0   # MOD_NOREPEAT
  foreach ($part in ($spec -split '\+')) {
    $t = $part.Trim().ToUpperInvariant()
    if ($t -eq 'CTRL' -or $t -eq 'CONTROL') { $mods = $mods -bor 0x2 }
    elseif ($t -eq 'ALT') { $mods = $mods -bor 0x1 }
    elseif ($t -eq 'SHIFT') { $mods = $mods -bor 0x4 }
    elseif ($t -eq 'WIN') { $mods = $mods -bor 0x8 }
    elseif ($t -match '^F([1-9]|1[0-2])$') { $vk = 0x70 + [int]$Matches[1] - 1 }
    elseif ($t -eq '`' -or $t -eq 'BACKTICK' -or $t -eq 'OEM3') { $vk = 0xC0 }
    elseif ($t -match '^[A-Z0-9]$') { $vk = [int][char]$t }
  }
  return @($mods, $vk)
}
try { $ohk = Parse-Hotkey ([string]$S.overlay_hotkey); if ($ohk[1] -ne 0) { $G.ovHotkeyOk = $clip.RegHotkey2([uint32]$ohk[0], [uint32]$ohk[1]) } } catch { $G.lastError = 'overlay hotkey: ' + $_.Exception.Message }
$G.ovSeen = $clip.OverlayHits
$app = New-Object System.Windows.Application
$app.ShutdownMode = 'OnExplicitShutdown'
# a handler exception must not kill the overlay/clip process (5th plan N5)
$app.add_DispatcherUnhandledException({ param($sender, $e) $G.lastError = 'unhandled: ' + $e.Exception.Message; $e.Handled = $true })
$MwFile = Join-Path $Dir 'marketwin.ps1'
if (Test-Path -LiteralPath $MwFile) {
  try { . $MwFile; MW-Init; $G.mw = $true } catch { $G.mw = $false; $G.lastError = 'marketwin: ' + $_.Exception.Message }
}
$TempleFile = Join-Path $Dir 'temple.ps1'      # draws with marketwin.ps1
$G.templeUp = $false
if ($G.mw -and (Test-Path -LiteralPath $TempleFile)) {
  try { . $TempleFile; Temple-Init; $G.templeUp = $true } catch { $G.lastError = 'temple: ' + $_.Exception.Message }
}
$TreeOvFile = Join-Path $Dir 'treeov.ps1'
if (Test-Path -LiteralPath $TreeOvFile) {
  try { . $TreeOvFile; $G.treeov = $true } catch { $G.treeov = $false; $G.lastError = 'treeov: ' + $_.Exception.Message }
}
$PsTimerFile = Join-Path $Dir 'pstimer.ps1'
if (Test-Path -LiteralPath $PsTimerFile) {
  try { . $PsTimerFile; PsTimer-Init; $G.pstimer = $true } catch { $G.pstimer = $false; $G.lastError = 'pstimer: ' + $_.Exception.Message }
}
$t1 = New-Object System.Windows.Threading.DispatcherTimer
$t1.Interval = [TimeSpan]::FromMilliseconds(500)
$t1.Add_Tick({
  try { Overlay-Tick } catch { $G.lastError = 'tick: ' + $_.Exception.Message }
  try { Ocr-PinTick } catch { $G.lastError = 'ocr-tick: ' + $_.Exception.Message }
  if ($G.mw) { try { MW-FileTick } catch { $G.lastError = 'mw-file: ' + $_.Exception.Message } }
  if ($G.mw) { try { MW-WealthTick } catch { $G.lastError = 'mw-wealth: ' + $_.Exception.Message } }
  if ($G.mw) { try { MW-SearchTick } catch { $G.lastError = 'mw-search: ' + $_.Exception.Message } }
})
$t2 = New-Object System.Windows.Threading.DispatcherTimer
$t2.Interval = [TimeSpan]::FromMilliseconds(200)
$t2.Add_Tick({
  try { Clip-Tick } catch { $G.lastError = 'clip: ' + $_.Exception.Message }
  if ($STASH.eye) { try { Stash-Tick } catch { $G.lastError = 'stash: ' + $_.Exception.Message } }
  if ($G.templeUp) { try { Temple-Tick } catch { $G.lastError = 'temple: L' + $_.InvocationInfo.ScriptLineNumber + ' ' + $_.Exception.Message } }
  if ($G.treeov) { try { TreeOv-Tick } catch { $G.lastError = 'tree-tick: ' + $_.Exception.Message; [TreeLog]::Slow('error-tick', 'error', 'at', 'helper', 'msg', $_.Exception.Message) } }
  if ($clip.OverlayHits -ne $G.ovSeen) {
    $G.ovSeen = $clip.OverlayHits
    try { Hide-All ((Ocr-PinsVisible) -or -not $G.ovHidden) } catch { $G.lastError = 'hide all: ' + $_.Exception.Message }
  }
  if ($G.mw) { try { MW-FastTick } catch { $G.lastError = 'mw-fast: ' + $_.Exception.Message } }
})
$t3 = New-Object System.Windows.Threading.DispatcherTimer
$t3.Interval = [TimeSpan]::FromMilliseconds(250)
$t3.Add_Tick({
  try { DC-Tick } catch { $DC.err = 'tick: ' + $_.Exception.Message; $G.lastError = 'deathcap: ' + $_.Exception.Message }
})
Write-State
$t1.Start(); $t2.Start(); $t3.Start()
$app.add_Exit({ Ocr-PinsHide; try { DC-Stop } catch { }; if ($G.pstimer) { PsTimer-Dispose }; if ($G.treeov) { TreeOv-Stop }; if ($G.mw) { MW-Dispose } })
[void]$app.Run()
