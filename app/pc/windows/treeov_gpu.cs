using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Imaging;
using System.IO;
using System.Numerics;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using Vortice.Direct2D1;
using Vortice.Direct3D;
using Vortice.Direct3D11;
using Vortice.DirectComposition;
using Vortice.DXGI;
using Vortice.Mathematics;

class TreeOvGpu {
  // ===== Win32 Constants & P/Invoke =====
  const uint WS_POPUP = 0x80000000;
  const uint WS_VISIBLE = 0x10000000;
  const uint WS_EX_TOPMOST = 0x00000008;
  const uint WS_EX_TRANSPARENT = 0x00000020;
  const uint WS_EX_TOOLWINDOW = 0x00000080;
  const uint WS_EX_LAYERED = 0x00080000;
  const uint WS_EX_NOACTIVATE = 0x08000000;
  const uint WS_EX_NOREDIRECTIONBITMAP = 0x00200000;
  const uint WM_NCHITTEST = 0x0084;
  const uint WM_INPUT = 0x00FF;
  const uint WM_DESTROY = 0x0002;
  const int HTNOWHERE = 0;
  const int VK_LBUTTON = 0x01;
  const uint RIDEV_INPUTSINK = 0x00000100;
  const uint RID_INPUT = 0x10000003;
  const uint RIM_TYPEMOUSE = 0;
  const ushort RI_MOUSE_LEFT_BUTTON_DOWN = 0x0001;
  const ushort RI_MOUSE_LEFT_BUTTON_UP = 0x0002;
  const ushort RI_MOUSE_WHEEL = 0x0400;
  const uint WDA_EXCLUDEFROMCAPTURE = 0x00000011;

  delegate IntPtr WndProcDelegate(IntPtr hWnd, uint msg, IntPtr wParam, IntPtr lParam);
  [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
  struct WNDCLASSEX {
    public uint cbSize, style;
    public WndProcDelegate lpfnWndProc;
    public int cbClsExtra, cbWndExtra;
    public IntPtr hInstance, hIcon, hCursor, hbrBackground;
    public string lpszMenuName, lpszClassName;
    public IntPtr hIconSm;
  }
  [StructLayout(LayoutKind.Sequential)] struct POINT { public int x, y; }
  [StructLayout(LayoutKind.Sequential)] struct RECT { public int Left, Top, Right, Bottom; }
  [StructLayout(LayoutKind.Sequential)] struct MSG {
    public IntPtr hwnd; public uint message; public IntPtr wParam, lParam; public uint time; public POINT pt;
  }
  [StructLayout(LayoutKind.Sequential)] struct RAWINPUTDEVICE {
    public ushort usUsagePage, usUsage; public uint dwFlags; public IntPtr hwndTarget;
  }
  [StructLayout(LayoutKind.Sequential)] struct RAWINPUTHEADER {
    public uint dwType, dwSize; public IntPtr hDevice, wParam;
  }
  [StructLayout(LayoutKind.Explicit)] struct RAWMOUSE {
    [FieldOffset(0)] public ushort usFlags;
    [FieldOffset(4)] public ushort usButtonFlags;
    [FieldOffset(6)] public short usButtonData;
    [FieldOffset(12)] public int lLastX;
    [FieldOffset(16)] public int lLastY;
  }
  [StructLayout(LayoutKind.Sequential)] struct RAWINPUT {
    public RAWINPUTHEADER header; public RAWMOUSE mouse;
  }

  [DllImport("user32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
  static extern ushort RegisterClassExW(ref WNDCLASSEX wc);
  [DllImport("user32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
  static extern IntPtr CreateWindowExW(uint exStyle, string cls, string title, uint style,
    int x, int y, int w, int h, IntPtr parent, IntPtr menu, IntPtr inst, IntPtr param);
  [DllImport("user32.dll")] static extern IntPtr DefWindowProcW(IntPtr hWnd, uint msg, IntPtr wParam, IntPtr lParam);
  [DllImport("user32.dll")] static extern bool DestroyWindow(IntPtr hWnd);
  [DllImport("user32.dll")] static extern bool PeekMessageW(out MSG msg, IntPtr hWnd, uint min, uint max, uint remove);
  [DllImport("user32.dll")] static extern bool TranslateMessage(ref MSG msg);
  [DllImport("user32.dll")] static extern IntPtr DispatchMessageW(ref MSG msg);
  [DllImport("user32.dll")] static extern void PostQuitMessage(int code);
  [DllImport("user32.dll")] static extern bool GetCursorPos(out POINT pt);
  [DllImport("user32.dll")] static extern int GetMessagePos();
  [DllImport("user32.dll")] static extern short GetAsyncKeyState(int vk);
  [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")] static extern bool IsIconic(IntPtr hWnd);
  [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint pid);
  [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr hWnd, out RECT rc);
  [DllImport("user32.dll")] static extern bool SetWindowDisplayAffinity(IntPtr hWnd, uint aff);
  [DllImport("user32.dll")] static extern bool SetWindowPos(IntPtr hWnd, IntPtr after, int x, int y, int cx, int cy, uint flags);
  [DllImport("user32.dll")] static extern bool SetProcessDPIAware();
  [DllImport("user32.dll", SetLastError = true)]
  static extern bool RegisterRawInputDevices(RAWINPUTDEVICE[] devs, uint num, uint size);
  [DllImport("user32.dll", SetLastError = true)]
  static extern uint GetRawInputData(IntPtr hRaw, uint cmd, IntPtr data, ref uint size, uint hdrSize);
  [DllImport("kernel32.dll")] static extern IntPtr GetModuleHandle(string name);

  // ===== Passive Tree Data & Matcher =====
  // One notch of the wheel adds or takes STEP and stops at both ends, so from the far end the steps are other ones than from the near end (measured 12-28).
  // All places the zoom can be at, small to large
  const double STEP = 0.0625;
  static readonly double[] BaseScales = { 0.1000, 0.1250, 0.1625, 0.1875, 0.2250, 0.2500, 0.2875, 0.3125, 0.3500, 0.3750, 0.4125, 0.4375, 0.4750, 0.5000 };
  const int ANGLE_BINS = 180;
  static readonly double[] Cos12 = new double[12];
  static readonly double[] Sin12 = new double[12];

  struct EdgeRec { public double X1, Y1, Dist; public EdgeRec(double x1, double y1, double d) { X1 = x1; Y1 = y1; Dist = d; } }
  struct CircleDet { public double Score, X, Y; public CircleDet(double s, double x, double y) { Score = s; X = x; Y = y; } }
  struct VoteSample { public double S, Tx, Ty; public VoteSample(double s, double tx, double ty) { S = s; Tx = tx; Ty = ty; } }
  class Marker {
    public int Id, From, To;
    public double X, Y;
    public float BaseR;
    public string Kind; // refund, move, alloc
  }

  static double[] _nx, _ny, _nr;
  static List<EdgeRec>[] _edgeBuckets;
  static List<Marker> _markers = new List<Marker>();
  static string _jsonPath, _gameProcName = "PathOfExile_KG", _shotDir;
  static Plate _tree;

  // Shared camera state
  static readonly object _lock = new object();
  static int _gLeft, _gTop, _gW = 1920, _gH = 1080;
  static int _zoomIdx = 0;
  static double _scale = 0.108, _tx = 0, _ty = 0;
  static bool _dragging = false;
  static int _lastMx, _lastMy;
  static int _inputSeq = 0;              // goes up with every press, release and wheel step
  static long _upAt = -1;                // since when the button is up without the message about it
  static IntPtr _gameWnd;
  static bool _renderDirty = true;
  static bool _shown = false;            // the place on the tree is known: draw and follow the mouse only then
  static volatile bool _running = true;
  static long _lastInputTick = 0;

  static double ScaleFor(int k, int h) {
    if (k < 0) k = 0;
    if (k >= BaseScales.Length) k = BaseScales.Length - 1;
    return BaseScales[k] * (h / 1000.0);
  }

  static bool LoadOverlayJson(string path) {
    if (!File.Exists(path)) return false;
    var ser = new JavaScriptSerializer { MaxJsonLength = 32 * 1024 * 1024 };
    var d = ser.Deserialize<Dictionary<string, object>>(File.ReadAllText(path, Encoding.UTF8));
    var nxL = (System.Collections.ArrayList)d["nodes_x"];
    var nyL = (System.Collections.ArrayList)d["nodes_y"];
    var eaL = (System.Collections.ArrayList)d["edges_a"];
    var ebL = (System.Collections.ArrayList)d["edges_b"];
    int nn = nxL.Count, ne = eaL.Count;
    var nrL = (System.Collections.ArrayList)d["nodes_r"];
    _nx = new double[nn]; _ny = new double[nn]; _nr = new double[nn];
    for (int i = 0; i < nn; i++) { _nx[i] = Convert.ToDouble(nxL[i]); _ny[i] = Convert.ToDouble(nyL[i]); _nr[i] = Convert.ToDouble(nrL[i]); }
    _edgeBuckets = new List<EdgeRec>[ANGLE_BINS];
    for (int i = 0; i < ANGLE_BINS; i++) _edgeBuckets[i] = new List<EdgeRec>();
    for (int e = 0; e < ne; e++) {
      int i = Convert.ToInt32(eaL[e]), j = Convert.ToInt32(ebL[e]);
      if ((uint)i >= (uint)nn || (uint)j >= (uint)nn) continue;
      double x1 = _nx[i], y1 = _ny[i], x2 = _nx[j], y2 = _ny[j];
      double dx = x2 - x1, dy = y2 - y1;
      double dist = Math.Sqrt(dx * dx + dy * dy);
      if (dist < 20.0 || dist > 1200.0) continue;
      double sx1 = x1, sy1 = y1;
      if (dy < 0 || (dy == 0 && dx < 0)) { dx = -dx; dy = -dy; sx1 = x2; sy1 = y2; }
      int b = (int)(Math.Atan2(dy, dx) / Math.PI * ANGLE_BINS) % ANGLE_BINS;
      if (b < 0) b += ANGLE_BINS;
      _edgeBuckets[b].Add(new EdgeRec(sx1, sy1, dist));
    }
    var mks = new List<Marker>();
    var mkL = (System.Collections.ArrayList)d["markers"];
    foreach (Dictionary<string, object> m in mkL) {
      string t = m.ContainsKey("t") && m["t"] != null ? m["t"].ToString() : "Normal";
      float br = t == "Keystone" ? 86f : (t == "Notable" ? 64f : 42f);
      mks.Add(new Marker {
        Id = Convert.ToInt32(m["id"]),
        X = Convert.ToDouble(m["x"]),
        Y = Convert.ToDouble(m["y"]),
        BaseR = br,
        Kind = m["kind"].ToString(),
        From = Convert.ToInt32(m["from"]),
        To = Convert.ToInt32(m["to"])
      });
    }
    lock (_lock) { _markers = mks; _renderDirty = true; }
    return nn >= 100;
  }

  static bool GetGameRect(out RECT rc) {
    rc = new RECT();
    try {
      var procs = Process.GetProcessesByName(_gameProcName);
      for (int i = 0; i < procs.Length; i++) {
        IntPtr hw = procs[i].MainWindowHandle;
        if (hw == IntPtr.Zero || IsIconic(hw)) continue;
        if (GetWindowRect(hw, out rc) && (rc.Right - rc.Left) > 300 && (rc.Bottom - rc.Top) > 200) {
          _gameWnd = hw; return true;
        }
      }
    } catch (Exception e) { Failed("window", e); }
    return false;
  }

  static Bitmap CaptureScreen(RECT rc) {
    int w = rc.Right - rc.Left, h = rc.Bottom - rc.Top;
    var bmp = new Bitmap(w, h, System.Drawing.Imaging.PixelFormat.Format32bppArgb);
    using (var g = Graphics.FromImage(bmp)) g.CopyFromScreen(rc.Left, rc.Top, 0, 0, new Size(w, h));
    return bmp;
  }


  static byte[] ExtractLum(Bitmap bmp, out int w, out int h) {
    w = bmp.Width; h = bmp.Height;
    var bd = bmp.LockBits(new Rectangle(0, 0, w, h), ImageLockMode.ReadOnly, System.Drawing.Imaging.PixelFormat.Format32bppArgb);
    byte[] lum = new byte[w * h];
    try {
      int stride = bd.Stride;
      byte[] buf = new byte[stride * h];
      Marshal.Copy(bd.Scan0, buf, 0, buf.Length);
      int hh = h, ww = w;
      Parallel.For(0, hh, y => {
        int sr = y * stride, dr = y * ww;
        for (int x = 0; x < ww; x++) {
          int i = sr + (x << 2);
          byte b = buf[i], g = buf[i + 1], r = buf[i + 2];
          // Mask out our own neon overlay ring colors so screenshots show the overlay without interfering with circle detection
          if ((r > 225 && g < 95 && b > 215) || (r > 230 && g < 90 && b < 90) || (g > 230 && r < 95 && b < 125) || (r > 235 && g > 210 && b < 85)) {
            lum[dr + x] = 0; continue;
          }
          byte mx = r > g ? r : g; if (b > mx) mx = b;
          lum[dr + x] = mx;
        }
      });
    } finally { bmp.UnlockBits(bd); }
    return lum;
  }

  static bool IsUiMasked(int x, int y, int w, int h) {
    if (y < (int)(h * 0.106) && x >= (int)(w * 0.302) && x <= (int)(w * 0.698)) return true;
    if (y < (int)(h * 0.306) && x >= (int)(w * 0.848)) return true;
    if (y >= (int)(h * 0.667) && x < (int)(w * 0.292)) return true;
    if (y >= (int)(h * 0.667) && x >= (int)(w * 0.708)) return true;
    return false;
  }

  static double EvalRing(byte[] lum, int w, int cx, int cy, int[] rdx, int[] rdy, int[] odx, int[] ody) {
    int rHi = 0, rSum = 0;
    for (int q = 0; q < 12; q++) {
      int v = lum[(cy + rdy[q]) * w + (cx + rdx[q])];
      if (v > 35) rHi++; else if (q - rHi >= 3) return -1.0;
      rSum += v;
    }
    if (rHi < 9) return -1.0;
    int oLo = 0, oSum = 0;
    for (int q = 0; q < 12; q++) {
      int v = lum[(cy + ody[q]) * w + (cx + odx[q])];
      if (v < 45) oLo++; else if (q - oLo >= 6) return -1.0;
      oSum += v;
    }
    if (oLo < 6) return -1.0;
    return (rSum - oSum) / 12.0;
  }

  static List<CircleDet> DetectCirclesAtRadius(byte[] lum, int w, int h, double r, int maxKeep) {
    double ro = r + Math.Max(3.5, 0.35 * r);
    int step = Math.Max(2, Math.Min(4, (int)(r * 0.25)));
    int pad = (int)Math.Ceiling(ro) + 3;
    int[] rdx = new int[12], rdy = new int[12], odx = new int[12], ody = new int[12];
    for (int q = 0; q < 12; q++) {
      rdx[q] = (int)Math.Round(r * Cos12[q]); rdy[q] = (int)Math.Round(r * Sin12[q]);
      odx[q] = (int)Math.Round(ro * Cos12[q]); ody[q] = (int)Math.Round(ro * Sin12[q]);
    }
    var cands = new List<CircleDet>(512);
    for (int y = pad; y < h - pad; y += step)
      for (int x = pad; x < w - pad; x += step) {
        if (IsUiMasked(x, y, w, h)) continue;
        double sc = EvalRing(lum, w, x, y, rdx, rdy, odx, ody);
        if (sc > 38.0) cands.Add(new CircleDet(sc, x, y));
      }
    cands.Sort((a, b) => b.Score.CompareTo(a.Score));
    var kept = new List<CircleDet>(maxKeep);
    double md2 = (r * 1.5) * (r * 1.5);
    for (int i = 0; i < cands.Count; i++) {
      var c = cands[i]; bool dup = false;
      for (int j = 0; j < kept.Count; j++) {
        double dx = c.X - kept[j].X, dy = c.Y - kept[j].Y;
        if (dx * dx + dy * dy < md2) { dup = true; break; }
      }
      if (!dup) { kept.Add(c); if (kept.Count >= maxKeep) break; }
    }
    int refRad = Math.Max(1, step / 2);
    for (int i = 0; i < kept.Count; i++) {
      var c = kept[i]; int bx = (int)c.X, by = (int)c.Y; double bsc = c.Score;
      for (int dy = -refRad; dy <= refRad; dy++) {
        int ty = (int)c.Y + dy; if (ty < pad || ty >= h - pad) continue;
        for (int dx = -refRad; dx <= refRad; dx++) {
          int tx = (int)c.X + dx; if (tx < pad || tx >= w - pad) continue;
          double sc = EvalRing(lum, w, tx, ty, rdx, rdy, odx, ody);
          if (sc > bsc) { bsc = sc; bx = tx; by = ty; }
        }
      }
      kept[i] = new CircleDet(bsc, bx, by);
    }
    return kept;
  }

  static double Median(List<double> v) {
    v.Sort(); int n = v.Count;
    return n == 0 ? 0.0 : (n % 2 == 1 ? v[n / 2] : 0.5 * (v[n / 2 - 1] + v[n / 2]));
  }

  static bool RefineTransform(List<CircleDet> dets, int w, int h, double sLo, double sHi,
      ref double s, ref double tx, ref double ty, double[] thrs, out int uniqInl, out int inView) {
    uniqInl = 0; inView = 0;
    var vnx = new List<double>(512); var vny = new List<double>(512);
    for (int i = 0; i < _nx.Length; i++) {
      double sx = s * _nx[i] + tx, sy = s * _ny[i] + ty;
      if (sx >= -40 && sx <= w + 40 && sy >= -40 && sy <= h + 40) { vnx.Add(_nx[i]); vny.Add(_ny[i]); }
    }
    inView = vnx.Count; if (inView < 4) return false;
    int nd = dets.Count, nv = vnx.Count;
    int[] nnIdx = new int[nd];
    for (int it = 0; it < thrs.Length; it++) {
      double thr2 = thrs[it] * thrs[it]; int cnt = 0;
      double mxS = 0, myS = 0, pxS = 0, pyS = 0;
      for (int i = 0; i < nd; i++) {
        double px = dets[i].X, py = dets[i].Y; int bj = -1; double bd2 = thr2;
        for (int j = 0; j < nv; j++) {
          double dx = s * vnx[j] + tx - px, dy = s * vny[j] + ty - py;
          double d2 = dx * dx + dy * dy;
          if (d2 < bd2) { bd2 = d2; bj = j; }
        }
        nnIdx[i] = bj;
        if (bj >= 0) { cnt++; mxS += vnx[bj]; myS += vny[bj]; pxS += px; pyS += py; }
      }
      if (cnt < 4) return false;
      double mxm = mxS / cnt, mym = myS / cnt, pxm = pxS / cnt, pym = pyS / cnt;
      double num = 0, den = 0;
      for (int i = 0; i < nd; i++) {
        int j = nnIdx[i]; if (j < 0) continue;
        double dmx = vnx[j] - mxm, dmy = vny[j] - mym;
        num += dmx * (dets[i].X - pxm) + dmy * (dets[i].Y - pym);
        den += dmx * dmx + dmy * dmy;
      }
      if (den < 1e-6) return false;
      double ns = num / den; if (ns < sLo || ns > sHi) return false;
      s = ns; tx = pxm - s * mxm; ty = pym - s * mym;
    }
    var used = new HashSet<int>();
    for (int i = 0; i < nd; i++) {
      double px = dets[i].X, py = dets[i].Y; int bj = -1; double bd2 = 3.5 * 3.5;
      for (int j = 0; j < nv; j++) {
        double dx = s * vnx[j] + tx - px, dy = s * vny[j] + ty - py;
        double d2 = dx * dx + dy * dy;
        if (d2 < bd2) { bd2 = d2; bj = j; }
      }
      if (bj >= 0) used.Add(bj);
    }
    uniqInl = used.Count;
    return uniqInl >= 4;
  }

  // the whole picture against the whole tree. Net and Net2: scores of the best place and of the next one (another zoom, or more than 20 px away)
  class Match { public bool Ok; public int Z = -1, Inl; public double S, Tx, Ty, Net = double.NaN, Net2 = double.NaN, Ms; public int[] Circles = new int[BaseScales.Length]; }

  static Match MatchGlobal(Bitmap bmp) {
    var o = new Match(); var watch = Stopwatch.StartNew();
    int w, h; byte[] lum = ExtractLum(bmp, out w, out h);
    int K = BaseScales.Length; double[] netScores = new double[K], nextScores = new double[K];
    double[][] results = new double[K][];
    Parallel.For(0, K, k => {
      netScores[k] = nextScores[k] = -1e9;
      double sNom = ScaleFor(k, h);
      double r = Math.Max(4.5, 38.5 * sNom);
      var dets = DetectCirclesAtRadius(lum, w, h, r, 140);
      o.Circles[k] = dets.Count;
      if (dets.Count < 4) return;
      double sLo = sNom * 0.98, sHi = sNom * 1.02;       // the steps are known exactly, the nearest two are 5 % apart
      int nUse = Math.Min(dets.Count, 85);
      double qBin = Math.Max(22.0, r * 1.5);
      var votes = new Dictionary<long, List<VoteSample>>(1024);
      for (int i = 0; i < nUse; i++) {
        int[] nbIdx = new int[8]; double[] nbD2 = new double[8];
        for (int q = 0; q < 8; q++) { nbIdx[q] = -1; nbD2[q] = 1e18; }
        double xi = dets[i].X, yi = dets[i].Y;
        for (int j = 0; j < nUse; j++) {
          if (j == i) continue;
          double dx = dets[j].X - xi, dy = dets[j].Y - yi, d2 = dx * dx + dy * dy;
          if (d2 < nbD2[7]) {
            int pos = 7;
            while (pos > 0 && d2 < nbD2[pos - 1]) { nbD2[pos] = nbD2[pos - 1]; nbIdx[pos] = nbIdx[pos - 1]; pos--; }
            nbD2[pos] = d2; nbIdx[pos] = j;
          }
        }
        for (int q = 0; q < 8; q++) {
          int j = nbIdx[q]; if (j <= i) continue;
          double dx = dets[j].X - xi, dy = dets[j].Y - yi, pd = Math.Sqrt(dx * dx + dy * dy);
          if (pd < r * 2.0) continue;
          double px1 = xi, py1 = yi;
          if (dy < 0 || (dy == 0 && dx < 0)) { dx = -dx; dy = -dy; px1 = dets[j].X; py1 = dets[j].Y; }
          int b = (int)(Math.Atan2(dy, dx) / Math.PI * ANGLE_BINS) % ANGLE_BINS;
          if (b < 0) b += ANGLE_BINS;
          for (int db = -1; db <= 1; db++) {
            var list = _edgeBuckets[(b + db + ANGLE_BINS) % ANGLE_BINS];
            for (int e = 0; e < list.Count; e++) {
              var er = list[e]; double s = pd / er.Dist;
              if (s < sLo || s > sHi) continue;
              double tx = px1 - sNom * er.X1, ty = py1 - sNom * er.Y1;
              long key = ((long)(int)Math.Round(tx / qBin) << 32) ^ (uint)(int)Math.Round(ty / qBin);
              List<VoteSample> vs;
              if (!votes.TryGetValue(key, out vs)) { vs = new List<VoteSample>(4); votes[key] = vs; }
              vs.Add(new VoteSample(sNom, tx, ty));
            }
          }
        }
      }
      if (votes.Count == 0) return;
      var top = new List<List<VoteSample>>(votes.Values);
      top.Sort((a, b) => b.Count.CompareTo(a.Count));
      int take = Math.Min(5, top.Count);
      double[] thrs = { Math.Max(8.0, r * 0.55), 4.5, 2.8 };
      double bestNet = -1e9; double[] bestK = null; var tried = new List<double[]>();
      for (int t = 0; t < take; t++) {
        var samps = top[t];
        var txl = new List<double>(samps.Count); var tyl = new List<double>(samps.Count);
        for (int u = 0; u < samps.Count; u++) { txl.Add(samps[u].Tx); tyl.Add(samps[u].Ty); }
        double s = sNom, tx = Median(txl), ty = Median(tyl);
        int inl, inV;
        if (!RefineTransform(dets, w, h, sLo, sHi, ref s, ref tx, ref ty, thrs, out inl, out inV)) continue;
        double dens = (double)inV / (w * (double)h);
        double net = inl - 2.5 * dets.Count * dens * Math.PI * 3.5 * 3.5;
        tried.Add(new double[] { net, tx, ty });
        if (net > bestNet) { bestNet = net; bestK = new double[] { inl, s, tx, ty, k }; }
      }
      if (bestK != null) {
        netScores[k] = bestNet; results[k] = bestK;
        foreach (var c in tried) if (Math.Abs(c[1] - bestK[2]) + Math.Abs(c[2] - bestK[3]) > 20) nextScores[k] = Math.Max(nextScores[k], c[0]);
      }
    });
    int top1 = -1; double next = -1e9;
    for (int k = 0; k < K; k++) if (results[k] != null && (top1 < 0 || netScores[k] > netScores[top1])) top1 = k;
    o.Ms = watch.Elapsed.TotalMilliseconds;
    if (top1 < 0) return o;
    for (int k = 0; k < K; k++) next = Math.Max(next, k == top1 ? nextScores[k] : netScores[k]);
    o.Net = netScores[top1]; if (next > -1e9) o.Net2 = next;
    o.Inl = (int)results[top1][0]; o.S = results[top1][1]; o.Tx = results[top1][2]; o.Ty = results[top1][3]; o.Z = top1;
    o.Ok = o.Net > 3.5;
    return o;
  }

  // ===== Win32 Window & Raw Input =====
  static readonly WndProcDelegate _wndProc = WndProc;
  static IntPtr WndProc(IntPtr hWnd, uint msg, IntPtr wParam, IntPtr lParam) {
    if (msg == WM_NCHITTEST) return new IntPtr(HTNOWHERE);
    if (msg == WM_INPUT) {
      uint size = 0; uint hdrSize = (uint)Marshal.SizeOf(typeof(RAWINPUTHEADER));
      GetRawInputData(lParam, RID_INPUT, IntPtr.Zero, ref size, hdrSize);
      if (size > 0 && size <= 128) {
        IntPtr buf = Marshal.AllocHGlobal((int)size);
        try {
          if (GetRawInputData(lParam, RID_INPUT, buf, ref size, hdrSize) == size) {
            var raw = (RAWINPUT)Marshal.PtrToStructure(buf, typeof(RAWINPUT));
            if (raw.header.dwType == RIM_TYPEMOUSE) {
              // where the cursor was when this happened, not where it is now: with a busy game it is read many milliseconds later
              int at = GetMessagePos(), x = (short)(at & 0xffff), y = (short)(at >> 16);
              ushort bf = raw.mouse.usButtonFlags; short delta = raw.mouse.usButtonData;
              lock (_lock) {
                double rx = x - _gLeft, ry = y - _gTop;
                bool inside = rx >= 0 && rx <= _gW && ry >= 0 && ry <= _gH && GetForegroundWindow() == _gameWnd;
                if (_shown && inside && (bf & RI_MOUSE_LEFT_BUTTON_DOWN) != 0 && !(rx > _gW * 0.84 && ry < _gH * 0.34)) {
                  Press(x, y);
                }
                if ((bf & RI_MOUSE_LEFT_BUTTON_UP) != 0 && _dragging) { DragTo(x, y); EndDrag(); }
                if ((bf & (RI_MOUSE_LEFT_BUTTON_DOWN | RI_MOUSE_LEFT_BUTTON_UP | RI_MOUSE_WHEEL)) != 0) { _inputSeq++; _lastInputTick = Environment.TickCount; }
                if (_shown && inside && (bf & RI_MOUSE_WHEEL) != 0 && delta != 0) {
                  if (_dragging) DragTo(x, y);
                  Zoom(delta > 0 ? 1 : -1, rx, ry);
                }
              }
            }
          }
        } finally { Marshal.FreeHGlobal(buf); }
      }
      return IntPtr.Zero;
    }
    if (msg == WM_DESTROY) { _running = false; PostQuitMessage(0); return IntPtr.Zero; }
    return DefWindowProcW(hWnd, msg, wParam, lParam);
  }

  // ---- The place is found exactly when the screen opens. After that the marks do what the game does with the same mouse. While it moves nothing else moves
  // them (user, 12-27: corrections on the way made it worse); when it rests they are put right by up to NEAR pixels. A drag that begins on a node leaves the tree where it is; everywhere else the tree goes
  // with the mouse. Each kind of node has its own size (nodes_r of tree_overlay.json: the frame that is drawn).
  const double NEAR = 10;                // measured 12-28: zooming while moving the mouse added up to 8 px
  static bool _onNode; static int _pressSeq = 0, _curDx, _curDy;
  static double[] _began;                // where the drag began on the tree, how far the nearest node was and its size
  static readonly AutoResetEvent _pressed = new AutoResetEvent(false);

  // under _lock, these four
  static void Press(int x, int y) {
    double px = (x - _gLeft - _tx) / _scale, py = (y - _gTop - _ty) / _scale, best = 1e18; int at = 0;
    _onNode = false;
    for (int i = 0; i < _nx.Length; i++) {
      if (_nr[i] <= 0) continue;         // only a picture: cannot be clicked
      double d = Math.Sqrt((_nx[i] - px) * (_nx[i] - px) + (_ny[i] - py) * (_ny[i] - py)) - _nr[i];
      if (d < best) { best = d; at = i; }
    }
    _onNode = best <= 0; _began = new[] { px, py, best + _nr[at], _nr[at] };
    _dragging = true; _upAt = -1; _lastMx = x; _lastMy = y; _curDx = _curDy = 0; _pressSeq++;
    _pressed.Set();
  }

  // one notch: the tree point under the cursor stays there. The circles are measured in whole pixels, whose middle is half a pixel further
  static void Zoom(int way, double rx, double ry) {
    double unit = _gH / 1000.0, next = Math.Max(BaseScales[0], Math.Min(BaseScales[BaseScales.Length - 1], _scale / unit + way * STEP)) * unit, ratio = next / _scale;
    if (Math.Abs(ratio - 1) < 1e-6) return;
    _tx = rx - 0.5 - (rx - 0.5 - _tx) * ratio; _ty = ry - 0.5 - (ry - 0.5 - _ty) * ratio;
    _scale = next; _zoomIdx = Nearest(next / unit); Wall(); _renderDirty = true;
  }
  static int Nearest(double b) { int at = 0; for (int i = 1; i < BaseScales.Length; i++) if (Math.Abs(BaseScales[i] - b) < Math.Abs(BaseScales[at] - b)) at = i; return at; }

  // the left end of the tree when zoomed out all the way: the game stops there (seen five times, always at the same place). The other ends are not known yet
  static void Wall() { if (_scale / _gH * 1000 < BaseScales[0] + 1e-6) _tx = Math.Min(_tx, 2003.7 / 1080 * _gH); }

  static void DragTo(int x, int y) {
    int dx = x - _lastMx, dy = y - _lastMy;
    if (dx == 0 && dy == 0) return;
    _lastMx = x; _lastMy = y; _curDx += dx; _curDy += dy; _lastInputTick = Environment.TickCount;
    if (_onNode) return;
    _tx += dx; _ty += dy; Wall(); _renderDirty = true;
  }

  static void EndDrag() { _dragging = false; _inputSeq++; _lastInputTick = Environment.TickCount; }

  static void PollDrag() {
    POINT pt;
    if (!GetCursorPos(out pt)) return;
    bool ldown = (GetAsyncKeyState(VK_LBUTTON) & 0x8000) != 0;
    lock (_lock) {
      if (!_dragging) return;
      if (ldown) { _upAt = -1; DragTo(pt.x, pt.y); return; }
      // let go: the message about it is on its way and says where. Without it for 0.3 s the drag ends here
      if (_upAt < 0) _upAt = _clock.ElapsedMilliseconds;
      else if (_clock.ElapsedMilliseconds - _upAt > 300) EndDrag();
    }
  }

  // ---- for the record only, nothing here moves the marks: did the tree really go with the mouse? "poe pc treelog" shows where the rule above was wrong
  static byte[] Middle(out int w) {      // the middle of the window, without the panels
    int left = _gLeft + (int)(_gW * 0.05), top = _gTop + (int)(_gH * 0.12), h;
    using (var bmp = CaptureScreen(new RECT { Left = left, Top = top, Right = left + (int)(_gW * 0.78), Bottom = top + (int)(_gH * 0.52) })) return ExtractLum(bmp, out w, out h);
  }

  // 0 = the same picture, about 1 = as different as when it is moved by (dx, dy). Block by block and then the middle one: a tooltip or a glow covers only some
  static double Changed(byte[] a, byte[] b, int w, int dx, int dy) {
    dx = Math.Max(-40, Math.Min(40, dx)); dy = Math.Max(-40, Math.Min(40, dy));
    int h = a.Length / w; const int B = 100, P = 40;
    var all = new List<double>();
    if (a.Length != b.Length) return double.NaN;
    for (int by = P; by + B <= h - P; by += B)
      for (int bx = P; bx + B <= w - P; bx += B) {
        long now = 0, moved = 0;
        for (int y = by; y < by + B; y++)
          for (int x = bx; x < bx + B; x++) {
            int v = a[y * w + x];
            now += Math.Abs(v - b[y * w + x]); moved += Math.Abs(v - a[(y + dy) * w + x + dx]);
          }
        if (moved > 2 * B * B) all.Add((double)now / moved);
      }
    return all.Count < 5 ? double.NaN : Median(all);
  }

  static void WatchDrags() {
    for (int done = 0; _running; ) {
      _pressed.WaitOne(500);
      int seq; lock (_lock) seq = _pressSeq;
      if (seq == done) continue;
      done = seq;
      try { WatchDrag(seq); } catch (Exception e) { Failed("drag", e); }
    }
  }

  static void WatchDrag(int seq) {
    int w; byte[] first = Middle(out w); bool onNode; double[] at; int z; double scale; long upAt = -1;
    lock (_lock) { if (_pressSeq != seq) return; onNode = _onNode; at = _began; z = _zoomIdx; scale = _scale; }
    for (; _running; Thread.Sleep(20)) {
      int dx, dy; bool down;
      lock (_lock) { if (_pressSeq != seq || _zoomIdx != z) return; down = _dragging; dx = _curDx; dy = _curDy; }
      long now = _clock.ElapsedMilliseconds;
      if (down) continue;
      if (upAt < 0) upAt = now;
      if (now - upAt < 80) continue;      // the game is a frame or two behind the mouse
      if (Math.Max(Math.Abs(dx), Math.Abs(dy)) < 12) return;
      double c = Changed(first, Middle(out w), w, dx, dy);
      lock (_lock) if (_pressSeq != seq || _zoomIdx != z) return;
      if (!double.IsNaN(c)) TreeLog.Write("press", "goes", c >= 0.5, "node", onNode, "changed", c, "mouse", new[] { dx, dy }, "x", at[0], "y", at[1], "near", at[2], "size", at[3], "z", z, "s", scale);
      return;
    }
  }

  static bool GameInFront() {
    uint pid;
    GetWindowThreadProcessId(GetForegroundWindow(), out pid);
    try { using (var p = Process.GetProcessById((int)pid)) return p.ProcessName == _gameProcName; } catch (Exception e) { Failed("front", e); return false; }
  }

  // ---- what goes into the record (TreeLog): when and why the marks are missing or out of place. Nothing is written while the following works.
  const int KeepShots = 12;
  static readonly Stopwatch _clock = Stopwatch.StartNew();
  static long _missAt = -1; static int _missN; static bool _missSaved;

  static void Failed(string at, Exception e) { TreeLog.Slow("error-" + at, "error", "at", at, "msg", e.GetType().Name + ": " + e.Message); }
  static object[] Join(object[] a, params object[] b) { var o = new object[a.Length + b.Length]; a.CopyTo(o, 0); b.CopyTo(o, a.Length); return o; }
  static object[] Info(Match m) { return new object[] { "z", m.Z, "circles", m.Circles, "inl", m.Inl, "net", m.Net, "net2", m.Net2, "s", m.S, "x", m.Tx, "y", m.Ty, "ms", m.Ms }; }
  // how far apart two places put the part of the tree that the first one has at this point of the window, in pixels
  static double Gap(double s0, double x0, double y0, double s, double x, double y, double px, double py) {
    double dx = (px - x0) / s0 * s + x - px, dy = (py - y0) / s0 * s + y - py; return Math.Sqrt(dx * dx + dy * dy);
  }

  // one frame without a place since the screen opened
  static void Miss(Bitmap bmp, object[] info) {
    long now = _clock.ElapsedMilliseconds;
    if (_missAt < 0) _missAt = now;
    _missN++;
    // the first moment of an opening screen is common: a picture only when it goes on
    if (!_missSaved && now - _missAt >= 400) { _missSaved = true; SaveShot(Copy(bmp), DateTime.Now, "open"); }
    TreeLog.Slow("miss", "miss", Join(info, "why", "open", "for", now - _missAt, "misses", _missN));
  }

  // seen on 12-27: right places scored 15 to 80 (7 to 10 when zoomed in), places that were off by 1300 px and more 4 to 5
  static bool Sure(Match m) { return m.Ok && m.Net >= 12 && !(m.Net < 2.5 * m.Net2); }
  static bool Fair(Match m) { return m.Ok && m.Net >= 6 && !(m.Net < 1.5 * m.Net2); }
  static bool SamePlace(Match a, Match b) { return a != null && a.Z == b.Z && Gap(a.S, a.Tx, a.Ty, b.S, b.Tx, b.Ty, _gW / 2, _gH / 2) <= 2; }

  // m with the game's own scale of its zoom step instead of the measured one (they differ by up to 0.3 %, and every later zoom would carry that along),
  // and the place that fits all circles best with it. false = the circles do not agree
  static bool Exact(Bitmap bmp, Match m) {
    int w, h; byte[] lum = ExtractLum(bmp, out w, out h);
    double s = ScaleFor(m.Z, h), cx = w / 2, cy = h / 2, tx = cx - (cx - m.Tx) / m.S * s, ty = cy - (cy - m.Ty) / m.S * s;
    var dets = DetectCirclesAtRadius(lum, w, h, Math.Max(4.5, 38.5 * s), 140);
    int used = 0;
    foreach (double reach in new[] { 9.0, 5.0, 3.0 }) {
      var ex = new List<double>(); var ey = new List<double>();
      foreach (var c in dets) {
        double best = reach * reach, bx = 0, by = 0; bool hit = false;
        for (int i = 0; i < _nx.Length; i++) {
          double dx = c.X - (s * _nx[i] + tx), dy = c.Y - (s * _ny[i] + ty), d2 = dx * dx + dy * dy;
          if (d2 < best) { best = d2; bx = dx; by = dy; hit = true; }
        }
        if (hit) { ex.Add(bx); ey.Add(by); }
      }
      used = ex.Count; if (used < 5) return false;
      double mx = 0, my = 0;
      if (reach > 3) { mx = Median(ex); my = Median(ey); } else { foreach (double v in ex) mx += v / used; foreach (double v in ey) my += v / used; }
      tx += mx; ty += my;
    }
    m.S = s; m.Tx = tx; m.Ty = ty; m.Inl = used;
    return true;
  }

  static Bitmap Copy(Bitmap b) { return b.Clone(new Rectangle(0, 0, b.Width, b.Height), b.PixelFormat); }

  // on its own slow thread: writing a png takes 0.1 s or more and the marks must go on moving meanwhile
  static void SaveShot(Bitmap own, DateTime t, string why) {
    var th = new Thread(() => {
      try {
        Directory.CreateDirectory(_shotDir);
        string name = TreeLog.Stamp(t) + "-" + why + ".png", path = Path.Combine(_shotDir, name);
        own.Save(path + ".tmp", ImageFormat.Png); File.Move(path + ".tmp", path);
        TreeLog.Write("shot", "file", name, "why", why);
        var all = Directory.GetFiles(_shotDir, "*.png"); Array.Sort(all, string.CompareOrdinal);
        for (int i = 0; i < all.Length - KeepShots; i++) File.Delete(all[i]);
        foreach (string f in Directory.GetFiles(_shotDir, "*.tmp")) if (File.GetLastWriteTimeUtc(f) < DateTime.UtcNow.AddMinutes(-1)) File.Delete(f);
      } catch (Exception e) { Failed("shot", e); } finally { own.Dispose(); }
    });
    th.Priority = ThreadPriority.Lowest; th.Start();
  }

  // looks at the screen until the tree screen is closed, then ends the program. helper.ps1 starts it again at the next opening
  static void BackgroundSyncLoop() {
    int closed = 0, lookedAt = -1, triedSeq = -1, tries = 0; Match seen = null; int seenSeq = 0;      // seen: the place found in the picture before this one
    long openAt = _clock.ElapsedMilliseconds;
    DateTime lastMtime = File.GetLastWriteTimeUtc(_jsonPath);
    for (; _running; Thread.Sleep(_shown ? 125 : 60)) {
      // Auto-reload tree_overlay.json if updated
      try {
        var mt = File.GetLastWriteTimeUtc(_jsonPath);
        if (mt != lastMtime) { lastMtime = mt; LoadOverlayJson(_jsonPath); }
      } catch (Exception e) { Failed("markers", e); }

      RECT rc;
      if (!GetGameRect(out rc)) { TreeLog.Write("close", "why", "no game window"); _running = false; break; }
      if (!GameInFront()) continue;            // Snipping Tool, alt-tab: keep what is drawn
      try {
        double score = _tree.ScoreScreen(rc.Left, rc.Top, rc.Right - rc.Left, rc.Bottom - rc.Top);
        if (score < Plate.TreeOpen) {
          if (++closed >= 2) { TreeLog.Write("close", "score", score); _running = false; }
          continue;
        }
        closed = 0;
        if (!_shown) {
          // This place has to be right, all that follows is built on it: clear, and the same in two pictures of a tree at rest with the mouse left alone
          // in between. The marks come a moment later rather than at a wrong place
          int seq; lock (_lock) seq = _inputSeq;
          bool held = (GetAsyncKeyState(VK_LBUTTON) & 0x8000) != 0;
          using (var bmp = CaptureScreen(rc)) {
            var m = MatchGlobal(bmp); var info = Info(m);
            if (held || !Fair(m) || !Exact(bmp, m)) { seen = null; if (!held) Miss(bmp, info); continue; }
            bool same = seenSeq == seq && SamePlace(seen, m);
            seen = m; seenSeq = seq;
            if (!same) continue;
            lock (_lock) {
              if (_inputSeq != seq) continue;
              _zoomIdx = m.Z; _scale = m.S; _tx = m.Tx; _ty = m.Ty; _dragging = false; _shown = _renderDirty = true;
            }
            lookedAt = seq;
            TreeLog.Write("match", Join(Info(m), "score", score, "for", _clock.ElapsedMilliseconds - openAt, "misses", _missN));
          }
          continue;
        }
      } catch (Exception e) { Failed("open", e); continue; }

      // The mouse has come to rest: look once more, and take away what the zooms have added up to (user, 12-28). Only a small step, to a place that two pictures
      // agree on and at the zoom we are at. Anything else is a failed look: the marks stay as they are, and the next rest looks again
      int now; double s0, x0, y0;
      lock (_lock) {
        if (_dragging || _inputSeq == lookedAt || (uint)(Environment.TickCount - (int)_lastInputTick) < 200) continue;
        now = _inputSeq; s0 = _scale; x0 = _tx; y0 = _ty;
      }
      try {
        using (var bmp = CaptureScreen(rc)) {
          if (triedSeq != now) { triedSeq = now; tries = 0; }
          if (++tries >= 6) lookedAt = now;
          var m = MatchGlobal(bmp);
          if (!Fair(m) || !Exact(bmp, m)) { seen = null; continue; }
          bool same = seenSeq == now && SamePlace(seen, m), moved = false;
          seen = m; seenSeq = now;
          if (!same) continue;
          double off = Gap(s0, x0, y0, m.S, m.Tx, m.Ty, _gW / 2, _gH / 2);
          lock (_lock) {
            if (_inputSeq != now || _dragging) continue;
            if (off <= NEAR && Math.Abs(m.S / s0 - 1) < 1e-4) { _tx = m.Tx; _ty = m.Ty; moved = _renderDirty = true; }
          }
          lookedAt = now;
          TreeLog.Write("rest", Join(Info(m), "s0", s0, "x0", x0, "y0", y0, "off", off, "moved", moved));
        }
      } catch (Exception e) { Failed("rest", e); }
    }
  }

  static ID2D1Bitmap BuildLegendBitmap(ID2D1DeviceContext d2dCtx, List<Marker> mks, out int lw, out int lh) {
    int nRef = 0, nMov = 0, nMain = 0, nS1 = 0, nS2 = 0;
    for (int i = 0; i < mks.Count; i++) {
      var mk = mks[i];
      if (mk.Kind == "refund") nRef++;
      else if (mk.Kind == "move") nMov++;
      else if (mk.To == 0) nMain++;
      else if (mk.To == 1) nS1++;
      else nS2++;
    }
    lw = 760; lh = 30;
    using (var bmp = new Bitmap(lw, lh, System.Drawing.Imaging.PixelFormat.Format32bppPArgb))
    using (var g = Graphics.FromImage(bmp)) {
      g.SmoothingMode = System.Drawing.Drawing2D.SmoothingMode.AntiAlias;
      g.TextRenderingHint = System.Drawing.Text.TextRenderingHint.AntiAliasGridFit;
      g.Clear(System.Drawing.Color.Transparent);
      using (var bg = new SolidBrush(System.Drawing.Color.FromArgb(215, 16, 18, 24)))
      using (var border = new Pen(System.Drawing.Color.FromArgb(180, 180, 155, 95), 1f)) {
        g.FillRectangle(bg, 1, 1, lw - 2, lh - 2);
        g.DrawRectangle(border, 1, 1, lw - 3, lh - 3);
      }
      using (var font = new Font("Malgun Gothic", 9.5f, FontStyle.Bold)) {
        float x = 14f, y = 6f;
        Action<System.Drawing.Color, string> drawSeg = (col, txt) => {
          using (var br = new SolidBrush(col)) g.DrawString(txt, font, br, x, y);
          x += g.MeasureString(txt, font).Width + 6f;
        };
        drawSeg(System.Drawing.Color.White, "패시브 추적");
        drawSeg(System.Drawing.Color.FromArgb(255, 255, 85, 245), string.Format("■보라X 빼기:{0}", nRef));
        drawSeg(System.Drawing.Color.FromArgb(255, 210, 210, 220), string.Format("■점선 전환:{0}", nMov));
        drawSeg(System.Drawing.Color.FromArgb(255, 255, 224, 64), string.Format("■노랑 공용:{0}", nMain));
        drawSeg(System.Drawing.Color.FromArgb(255, 255, 80, 80), string.Format("■빨강 세트1:{0}", nS1));
        drawSeg(System.Drawing.Color.FromArgb(255, 70, 255, 110), string.Format("■초록 세트2:{0}", nS2));
        drawSeg(System.Drawing.Color.FromArgb(255, 185, 185, 195), "(끄기: Ctrl+` 창)");
      }
      var bd = bmp.LockBits(new Rectangle(0, 0, lw, lh), ImageLockMode.ReadOnly, System.Drawing.Imaging.PixelFormat.Format32bppPArgb);
      try {
        var props = new BitmapProperties1(new Vortice.DCommon.PixelFormat(Format.B8G8R8A8_UNorm, Vortice.DCommon.AlphaMode.Premultiplied), 96f, 96f, BitmapOptions.None);
        return d2dCtx.CreateBitmap(new Size(lw, lh), bd.Scan0, bd.Stride, props);
      } finally { bmp.UnlockBits(bd); }
    }
  }

  // treeov_gpu.exe --check <tree_overlay.json> <out.txt> <png ...>: what the tree detection says about saved 1920x1080 game screens
  static int Check(string[] args) {
    var sb = new StringBuilder();
    if (!LoadOverlayJson(args[1])) return 1;
    for (int i = 3; i < args.Length; i++)
      using (var img = new Bitmap(args[i]))
      using (var bmp = img.Clone(new Rectangle(0, 0, img.Width, img.Height), System.Drawing.Imaging.PixelFormat.Format32bppArgb)) {
        var sw = Stopwatch.StartNew();
        double score = _tree.ScoreImage(bmp);
        double ms = sw.Elapsed.TotalMilliseconds;
        var m = MatchGlobal(bmp);
        if (Fair(m)) Exact(bmp, m);
        sb.AppendFormat("{0} open={1} banner={2:F3} ms={3:F1} match={4} z={5} s={6:F5} tx={7:F1} ty={8:F1} inl={9} net={10:F1} net2={11:F1} match_ms={12:F0} sure={13}\n",
          Path.GetFileName(args[i]), score >= Plate.TreeOpen ? 1 : 0, score, ms, m.Ok ? 1 : 0, m.Z, m.S, m.Tx, m.Ty, m.Inl, m.Net, m.Net2, m.Ms, Sure(m) ? 2 : Fair(m) ? 1 : 0);
      }
    File.WriteAllText(args[2], sb.ToString(), Encoding.UTF8);
    return 0;
  }

  // treeov_gpu.exe --check-moved <out.txt> <png ...>: from one picture to the next, how far the tree went and what Changed says
  static int CheckMoved(string[] args) {
    var sb = new StringBuilder(); byte[] last = null;
    _gLeft = _gTop = 0;
    for (int i = 2; i < args.Length; i++)
      using (var img = new Bitmap(args[i]))
      using (var bmp = img.Clone(new Rectangle((int)(img.Width * 0.05), (int)(img.Height * 0.12), (int)(img.Width * 0.78), (int)(img.Height * 0.52)), System.Drawing.Imaging.PixelFormat.Format32bppArgb)) {
        int w, h; var lum = ExtractLum(bmp, out w, out h);
        if (last != null) sb.AppendFormat("{0} changed={1:F2}\n", Path.GetFileName(args[i]), Changed(last, lum, w, 30, 20));
        last = lum;
      }
    File.WriteAllText(args[1], sb.ToString(), Encoding.UTF8);
    return 0;
  }

  static int Main(string[] args) {
    if (args.Length < 2) return 1;
    if (!args[0].StartsWith("--check")) TreeLog.Open(Path.GetDirectoryName(args[0]), "marks");      // before Run, so that a missing library is on record too
    try { return Run(args); } catch (Exception e) { Failed("run", e); return 7; }
  }

  static int Run(string[] args) {
    SetProcessDPIAware();
    for (int k = 0; k < 12; k++) { double a = k * (2.0 * Math.PI / 12.0); Cos12[k] = Math.Cos(a); Sin12[k] = Math.Sin(a); }

    // started by helper.ps1 (treeov.ps1): <tree_overlay.json> <game process>. Exit codes: 0 screen closed, 1 bad json, 2 no game window, 5 no window, 7 error in the record
    _tree = Plate.Tree(AppDomain.CurrentDomain.BaseDirectory);
    if (args[0] == "--check") return Check(args);
    if (args[0] == "--check-moved") return CheckMoved(args);
    _jsonPath = args[0]; _gameProcName = args[1];
    _shotDir = Path.Combine(Path.GetDirectoryName(_jsonPath), "tree_miss");

    RECT rc;
    if (!GetGameRect(out rc)) return 2;
    _gLeft = rc.Left; _gTop = rc.Top; _gW = rc.Right - rc.Left; _gH = rc.Bottom - rc.Top;
    if (!LoadOverlayJson(_jsonPath)) return 1;
    new Thread(WatchDrags) { IsBackground = true }.Start();
    new Thread(BackgroundSyncLoop) { IsBackground = true }.Start();     // looks for the place while the window is being made

    // Create click-through WS_EX_NOREDIRECTIONBITMAP overlay window
    IntPtr hInst = GetModuleHandle(null);
    var wc = new WNDCLASSEX {
      cbSize = (uint)Marshal.SizeOf(typeof(WNDCLASSEX)),
      lpfnWndProc = _wndProc, hInstance = hInst, lpszClassName = "P2TreeOvGpuCls"
    };
    RegisterClassExW(ref wc);
    IntPtr hwnd = CreateWindowExW(
      WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_NOREDIRECTIONBITMAP | WS_EX_LAYERED | WS_EX_TRANSPARENT,
      "P2TreeOvGpuCls", "poe2-tree-overlay-gpu", WS_POPUP | WS_VISIBLE,
      _gLeft, _gTop, _gW, _gH, IntPtr.Zero, IntPtr.Zero, hInst, IntPtr.Zero);
    if (hwnd == IntPtr.Zero) return 5;
    // Allow overlay to appear in screenshots (own neon colors masked in ExtractLum)

    // Register Raw Input mouse wheel (RIDEV_INPUTSINK)
    var rid = new RAWINPUTDEVICE[1];
    rid[0].usUsagePage = 0x01; rid[0].usUsage = 0x02; rid[0].dwFlags = RIDEV_INPUTSINK; rid[0].hwndTarget = hwnd;
    if (!RegisterRawInputDevices(rid, 1, (uint)Marshal.SizeOf(typeof(RAWINPUTDEVICE)))) TreeLog.Write("error", "at", "mouse", "msg", "RegisterRawInputDevices " + Marshal.GetLastWin32Error());

    // Initialize D3D11 + Direct2D1 + DirectComposition
    ID3D11Device d3d; ID3D11DeviceContext d3dCtx;
    var fls = new[] { Vortice.Direct3D.FeatureLevel.Level_11_1, Vortice.Direct3D.FeatureLevel.Level_11_0 };
    D3D11.D3D11CreateDevice(IntPtr.Zero, DriverType.Hardware, DeviceCreationFlags.BgraSupport, fls, out d3d, out d3dCtx).CheckError();

    using (d3dCtx)
    using (d3d)
    using (var dxgiDev = d3d.QueryInterface<IDXGIDevice>())
    using (var adapter = dxgiDev.GetAdapter())
    using (var factory2 = adapter.GetParent<IDXGIFactory2>())
    using (var d2dFactory = D2D1.D2D1CreateFactory<ID2D1Factory1>())
    using (var d2dDev = d2dFactory.CreateDevice(dxgiDev))
    using (var d2dCtx = d2dDev.CreateDeviceContext(DeviceContextOptions.None))
    using (var dcomp = DComp.DCompositionCreateDevice<IDCompositionDevice>(dxgiDev)) {
      IDCompositionTarget target;
      dcomp.CreateTargetForHwnd(hwnd, true, out target).CheckError();
      using (target)
      using (var visual = dcomp.CreateVisual()) {
        var desc = new SwapChainDescription1 {
          Width = _gW, Height = _gH, Format = Format.B8G8R8A8_UNorm,
          SampleDescription = new SampleDescription(1, 0),
          BufferUsage = Usage.RenderTargetOutput, BufferCount = 2,
          Scaling = Scaling.Stretch, SwapEffect = SwapEffect.FlipSequential,
          AlphaMode = AlphaMode.Premultiplied
        };
        using (var swap = factory2.CreateSwapChainForComposition(d3d, desc))
        using (var surf = swap.GetBuffer<IDXGISurface>(0))
        using (var bmpTarget = d2dCtx.CreateBitmapFromDxgiSurface(surf, new BitmapProperties1(
            new Vortice.DCommon.PixelFormat(Format.B8G8R8A8_UNorm, Vortice.DCommon.AlphaMode.Premultiplied),
            96, 96, BitmapOptions.Target | BitmapOptions.CannotDraw)))
        using (var brRefund = d2dCtx.CreateSolidColorBrush(new Color4(1.00f, 0.25f, 0.96f, 0.96f)))
        using (var brMain   = d2dCtx.CreateSolidColorBrush(new Color4(1.00f, 0.88f, 0.25f, 0.96f)))
        using (var brSet1   = d2dCtx.CreateSolidColorBrush(new Color4(1.00f, 0.25f, 0.25f, 0.96f)))
        using (var brSet2   = d2dCtx.CreateSolidColorBrush(new Color4(0.25f, 1.00f, 0.41f, 0.96f)))
        using (var dashStyle = d2dFactory.CreateStrokeStyle(new StrokeStyleProperties { DashStyle = DashStyle.Dash })) {
          d2dCtx.Target = bmpTarget;
          visual.SetContent(swap);
          target.SetRoot(visual);
          dcomp.Commit();

          int legW = 0, legH = 0, lastMkCount = -1;
          ID2D1Bitmap legBmp = null;

          MSG msg;
          while (_running) {
            while (PeekMessageW(out msg, IntPtr.Zero, 0, 0, 1)) {
              if (msg.message == 0x0012) { _running = false; break; }
              TranslateMessage(ref msg);
              DispatchMessageW(ref msg);
            }
            if (!_running) break;

            PollDrag();

            bool dirty, shown; double s, tx, ty; List<Marker> mks;
            lock (_lock) {
              dirty = _renderDirty; _renderDirty = false; shown = _shown;
              s = _scale; tx = _tx; ty = _ty; mks = _markers;
            }

            if (dirty) {
              if (legBmp == null || lastMkCount != mks.Count) {
                if (legBmp != null) legBmp.Dispose();
                legBmp = BuildLegendBitmap(d2dCtx, mks, out legW, out legH);
                lastMkCount = mks.Count;
              }
              d2dCtx.BeginDraw();
              d2dCtx.Clear(new Color4(0, 0, 0, 0));
              float uiX = _gW * 0.835f, uiY = _gH * 0.335f;
              float minY = 52f, maxY = _gH - 220f;
              for (int i = 0; shown && i < mks.Count; i++) {
                var mk = mks[i];
                float px = (float)(mk.X * s + tx + 0.5);
                float py = (float)(mk.Y * s + ty + 0.5);
                if (px < 16f || px > _gW - 16f || py < minY || py > maxY) continue;
                if (px > uiX && py < uiY) continue;
                float rad = Math.Max(6.5f, (float)(s * mk.BaseR));
                var br = mk.Kind == "refund" ? brRefund : (mk.To == 0 ? brMain : (mk.To == 1 ? brSet1 : brSet2));
                var st = (mk.Kind == "refund" || mk.Kind == "move") ? dashStyle : null;
                float sw_ = rad < 10f ? 2.5f : 3.5f;
                var c = new Vector2(px, py);
                d2dCtx.DrawEllipse(new Ellipse(ref c, rad, rad), br, sw_, st);
                if (mk.Kind == "refund") {
                  float xr = rad * 0.45f;
                  var a1 = new Vector2(px - xr, py - xr); var a2 = new Vector2(px + xr, py + xr);
                  var b1 = new Vector2(px - xr, py + xr); var b2 = new Vector2(px + xr, py - xr);
                  d2dCtx.DrawLine(ref a1, ref a2, br, 2.5f);
                  d2dCtx.DrawLine(ref b1, ref b2, br, 2.5f);
                }
              }
              if (shown && legBmp != null) {
                float lx = (_gW - legW) * 0.5f, ly = 54f;
                var lm = Matrix4x4.CreateTranslation(lx, ly, 0f);
                d2dCtx.DrawBitmap(legBmp, 1.0f, Vortice.Direct2D1.InterpolationMode.Linear, ref lm);
              }
              d2dCtx.EndDraw();
              var shownOk = swap.Present(1, PresentFlags.None);
              if (shownOk.Failure) TreeLog.Slow("error-draw", "error", "at", "draw", "msg", "Present " + shownOk.Code);
            } else {
              Thread.Sleep(2);
            }
          }
          if (legBmp != null) legBmp.Dispose();
        }
      }
    }

    DestroyWindow(hwnd);
    return 0;
  }
}
