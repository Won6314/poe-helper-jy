using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;

// Is a screen of the game open? Reads the lettering of its title in the game window and compares it with png files cut from 1920x1080 screenshots.
// Tree: the plate at the top centre ("패시브 스킬", "패시브 스킬 반환"), tree_banner_*.png. Rune list: "룬형태 조합" on the page at the left, rune_title.png.
// No key is read: opening with P, closing with P / Esc / the X button and typing p in chat all follow from the screen itself.
// Colour alone is not enough: sand floors are as gold as the plate, and other screens use the same plate with other words.
public class Plate {
  public const double TreeOpen = 0.80;
  const int M = 2;                       // search margin
  readonly int X, Y, W, H; readonly bool _centre;      // lettering at 1920x1080; the UI scales with the height and keeps to the centre or to the left edge
  readonly List<double[]> _t = new List<double[]>();

  // cut: columns left out at the left side of the picture
  Plate(string dir, string files, int x, int y, int w, int h, bool centre, int cut) {
    X = x + cut; Y = y; W = w - cut; H = h; _centre = centre;
    foreach (string f in Directory.GetFiles(dir, files))
      using (var b = new Bitmap(f)) {
        if (b.Width != w || b.Height != h) continue;
        double[] v = Gray(b, new Rectangle(cut, 0, W, H));
        if (Normalize(v)) _t.Add(v);
      }
    if (_t.Count < 1) throw new FileNotFoundException(files + " missing in " + dir);
  }
  public static Plate Tree(string dir) { return new Plate(dir, "tree_banner_*.png", 880, 18, 160, 28, true, 0); }
  public static Plate Rune(string dir) { return new Plate(dir, "rune_title.png", 248, 120, 84, 24, false, 0); }
  public static Plate RuneRight(string dir) { return new Plate(dir, "rune_title.png", 248, 120, 84, 24, false, 28); }      // what the small window of a content (272 wide) leaves of it

  static double[] Gray(Bitmap b, Rectangle r) {
    var bd = b.LockBits(r, ImageLockMode.ReadOnly, PixelFormat.Format32bppArgb);
    var v = new double[r.Width * r.Height];
    try {
      byte[] buf = new byte[bd.Stride * r.Height];
      Marshal.Copy(bd.Scan0, buf, 0, buf.Length);
      for (int y = 0; y < r.Height; y++)
        for (int x = 0; x < r.Width; x++) {
          int i = y * bd.Stride + x * 4;
          v[y * r.Width + x] = 0.114 * buf[i] + 0.587 * buf[i + 1] + 0.299 * buf[i + 2];
        }
    } finally { b.UnlockBits(bd); }
    return v;
  }

  static bool Normalize(double[] v) {
    double m = 0, s = 0;
    foreach (double a in v) m += a;
    m /= v.Length;
    for (int i = 0; i < v.Length; i++) { v[i] -= m; s += v[i] * v[i]; }
    s = Math.Sqrt(s);
    if (s < 60.0) return false;                        // flat area
    for (int i = 0; i < v.Length; i++) v[i] /= s;
    return true;
  }

  // where the lettering is in a game window of w x h
  Rectangle Area(int w, int h) {
    double k = h / 1080.0;
    return new Rectangle((int)Math.Round(_centre ? w / 2.0 + (X - M - 960) * k : (X - M) * k), (int)Math.Round((Y - M) * k),
                         (int)Math.Round((W + 2 * M) * k), (int)Math.Round((H + 2 * M) * k));
  }

  double Best(Bitmap area) {
    int w = W + 2 * M, h = H + 2 * M;
    Bitmap b = area;
    if (area.Width != w || area.Height != h) {
      b = new Bitmap(w, h, PixelFormat.Format32bppArgb);
      using (var g = Graphics.FromImage(b)) { g.InterpolationMode = InterpolationMode.HighQualityBicubic; g.DrawImage(area, new Rectangle(0, 0, w, h)); }
    }
    double best = -1.0;
    try {
      double[] all = Gray(b, new Rectangle(0, 0, w, h));
      var v = new double[W * H];
      for (int dy = 0; dy <= 2 * M; dy++)
        for (int dx = 0; dx <= 2 * M; dx++) {
          for (int y = 0; y < H; y++) Array.Copy(all, (y + dy) * w + dx, v, y * W, W);
          if (!Normalize(v)) continue;
          foreach (double[] t in _t) {
            double c = 0;
            for (int i = 0; i < v.Length; i++) c += v[i] * t[i];
            if (c > best) best = c;
          }
        }
    } finally { if (!object.ReferenceEquals(b, area)) b.Dispose(); }
    return best;
  }

  public double ScoreScreen(int left, int top, int w, int h) {
    Rectangle a = Area(w, h);
    if (a.Width < 40 || a.Height < 8) return -1.0;
    using (var b = new Bitmap(a.Width, a.Height, PixelFormat.Format32bppArgb)) {
      using (var g = Graphics.FromImage(b)) g.CopyFromScreen(left + a.X, top + a.Y, 0, 0, a.Size);
      return Best(b);
    }
  }

  public double ScoreImage(Bitmap window) { return ScorePart(window, 0, 0, window.Width, window.Height); }
  // part: a picture of some of the w x h window, its corner at left, top
  public double ScorePart(Bitmap part, int left, int top, int w, int h) {
    Rectangle a = Area(w, h); a.Offset(-left, -top);
    using (var b = part.Clone(a, PixelFormat.Format32bppArgb)) return Best(b);
  }
}

// The one record of the passive tree guide (tree_log.jsonl): one JSON line per event with the PC clock in milliseconds, to be laid beside a screen recording.
// helper.ps1 and treeov_gpu.exe both write it. Read it with "poe pc treelog" (app/pc/treelog.py).
public static class TreeLog {
  const long MaxBytes = 2 * 1024 * 1024;
  static string _path, _by;
  static readonly Mutex _one = new Mutex(false, "Local\\poe2-tree-log");
  static readonly Dictionary<string, long> _last = new Dictionary<string, long>();
  static readonly Dictionary<string, int> _skipped = new Dictionary<string, int>();
  public static string Error;

  public static void Open(string dir, string by) { _path = Path.Combine(dir, "tree_log.jsonl"); _by = by; }
  public static string Stamp(DateTime t) { return t.ToString("yyyyMMdd-HHmmss.fff", CultureInfo.InvariantCulture); }

  // kv = name, value, name, value ...
  public static void Write(string ev, params object[] kv) {
    var s = new StringBuilder("{\"ts\":\"").Append(DateTime.Now.ToString("yyyy-MM-ddTHH:mm:ss.fffzzz", CultureInfo.InvariantCulture)).Append("\",\"by\":\"").Append(_by).Append("\",\"ev\":\"").Append(ev).Append('"');
    for (int i = 0; i + 1 < kv.Length; i += 2) { s.Append(",\"").Append(kv[i]).Append("\":"); Value(s, kv[i + 1]); }
    byte[] line = new UTF8Encoding(false).GetBytes(s.Append("}\n").ToString());
    bool mine = false;
    try {
      try { mine = _one.WaitOne(200); } catch (AbandonedMutexException) { mine = true; }
      var f = new FileInfo(_path);
      if (f.Exists && f.Length > MaxBytes) { string old = Path.ChangeExtension(_path, ".1.jsonl"); File.Delete(old); File.Move(_path, old); }
      using (var o = new FileStream(_path, FileMode.Append, FileAccess.Write, FileShare.ReadWrite | FileShare.Delete)) o.Write(line, 0, line.Length);
    } catch (Exception e) { Error = e.Message; } finally { if (mine) _one.ReleaseMutex(); }
  }

  // for what can go on failing: one line a second per key, the next line tells how many were left out
  public static void Slow(string key, string ev, params object[] kv) {
    int n;
    lock (_last) {
      long now = DateTime.UtcNow.Ticks / TimeSpan.TicksPerMillisecond, was;
      _skipped.TryGetValue(key, out n);
      if (_last.TryGetValue(key, out was) && now - was < 1000) { _skipped[key] = n + 1; return; }
      _last[key] = now; _skipped[key] = 0;
    }
    if (n > 0) { var more = new List<object>(kv); more.Add("skipped"); more.Add(n); kv = more.ToArray(); }
    Write(ev, kv);
  }

  public static void Forget(string key) { lock (_last) { _last.Remove(key); _skipped.Remove(key); } }

  static void Value(StringBuilder s, object v) {
    if (v == null) s.Append("null");
    else if (v is bool) s.Append((bool)v ? "true" : "false");
    else if (v is double || v is float) { double d = Convert.ToDouble(v); if (double.IsNaN(d) || double.IsInfinity(d)) s.Append("null"); else s.Append(d.ToString("0.#####", CultureInfo.InvariantCulture)); }
    else if (v is int || v is uint || v is long) s.Append(Convert.ToString(v, CultureInfo.InvariantCulture));
    else if (v is int[]) s.Append('[').Append(string.Join(",", (int[])v)).Append(']');
    else {
      s.Append('"');
      foreach (char c in v.ToString()) { if (c == '"' || c == '\\') s.Append('\\').Append(c); else if (c < ' ') s.Append(' '); else s.Append(c); }
      s.Append('"');
    }
  }
}
