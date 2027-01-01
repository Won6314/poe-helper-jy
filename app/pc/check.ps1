# 창의 PowerShell을 리눅스에서 돌려 본다(check.py가 부른다). WPF 자리에는 글과 짜임만 갖는 빈 껍데기를 세우고, 서버가 만든 파일을 창의 코드로 읽어 그린 뒤 단추를 눌러 req.jsonl을 만든다.
# $Work = 게임 PC의 도우미 폴더 노릇을 하는 곳. 마지막 줄에 {errors, texts, last_error}를 JSON으로 찍는다.
param([string]$Src, [string]$Work, [string]$Python, [string]$Recording, [switch]$Pics)      # $Python: 지도 엔진을 켤 것. $Recording이 있으면 가짜(fake_engine.py) 대신 진짜 엔진에 이 녹화를 보인다. $Pics: shots의 그림이 창고 화면인지만 가른다
$ErrorActionPreference = 'Stop'
$errors = @(); $ast = @{}
foreach ($f in Get-ChildItem -LiteralPath $Src -Filter *.ps1) {
  $t = $null; $e = $null
  $text = [IO.File]::ReadAllText($f.FullName) -replace '__[A-Z]+__', "'x'" -replace "\[int64\]'x'", '[int64]0'
  $ast[$f.Name] = [System.Management.Automation.Language.Parser]::ParseInput($text, [ref]$t, [ref]$e)
  foreach ($x in @($e)) { if ($x) { $errors += ('{0}:{1}: {2}' -f $f.Name, $x.Extent.StartLineNumber, $x.Message) } }
}
if ($errors.Count) { @{ errors = $errors; texts = @{}; last_error = $null } | ConvertTo-Json -Compress; exit 0 }

$sim = [regex]::Match([IO.File]::ReadAllText((Join-Path $Src 'helper.ps1')), '(?s)  public static double Sim\(.*?\n  \}').Value
Add-Type -TypeDefinition (@'
using System; using System.Collections.Generic;
namespace System.Windows {
  public enum GridUnitType { Auto, Pixel, Star }
  public class Thickness { public Thickness(double a) { } public Thickness(double a, double b, double c, double d) { } }
  public class CornerRadius { public CornerRadius(double a) { } }
  public class GridLength { public static GridLength Auto = new GridLength(0); public GridLength(double a) { } public GridLength(double a, GridUnitType t) { } }
  public class Size { public double Width, Height; public Size(double w, double h) { Width = w; Height = h; } }
  public class Point { public double X, Y; public Point(double x, double y) { X = x; Y = y; } }
  public class El {
    public object Margin, Padding, Background, Foreground, BorderBrush, BorderThickness, CornerRadius, FontSize, FontWeight, FontFamily, TextWrapping, MaxWidth, TextTrimming, TextAlignment, HorizontalAlignment, VerticalAlignment,
      Tag, Cursor, ToolTip, Focusable, IsEnabled = true, Width, Height, Opacity, Orientation, Visibility, Fill, Stroke, StrokeThickness, StrokeLineJoin, StrokeStartLineCap, StrokeEndLineCap, Stretch, Source, IsHitTestVisible, LayoutTransform, RenderTransform, Left, Top, MinWidth;
    public Dictionary<string, object> Resources = new Dictionary<string, object>(); public Size DesiredSize = new Size(20, 20); public double ActualWidth = 272, ActualHeight = 200;
    public event EventHandler Click, MouseLeftButtonUp, MouseLeftButtonDown; public void Press() { if (Click != null) Click(this, null); if (MouseLeftButtonDown != null) MouseLeftButtonDown(this, null); if (MouseLeftButtonUp != null) MouseLeftButtonUp(this, null); }
    public void Measure(object s) { } public void UpdateLayout() { } public void ReleaseMouseCapture() { }
  }
  public class Box : El { public List<object> Children = new List<object>(); public List<object> ColumnDefinitions = new List<object>(), RowDefinitions = new List<object>(); }
  public class One : El { public object Child, Content; public bool IsVisible; public void Show() { IsVisible = true; } public void Hide() { IsVisible = false; } public void ScrollToTop() { } }
  public class Window : One { public bool Topmost = true; public double ToX, ToY; public void DragMove() { Left = ToX; Top = ToY; } }
  public static class SystemParameters { public static double PrimaryScreenWidth = 1920, PrimaryScreenHeight = 1080; }
  public static class PresentationSource { public static object FromVisual(object e) { return null; } }
}
namespace System.Windows.Controls {
  using System.Windows;
  public class StackPanel : Box { } public class WrapPanel : Box { } public class DockPanel : Box { public static void SetDock(object e, object d) { } }
  public class Grid : Box { public static void SetColumn(object e, int i) { } public static void SetRow(object e, int i) { } public static void SetRowSpan(object e, int i) { } }
  public class Canvas : Box { public static void SetLeft(object e, double x) { } public static void SetTop(object e, double y) { } }
  public class ColumnDefinition { public object Width; } public class RowDefinition { public object Height; }
  public class Border : One { } public class Button : One { } public class ScrollViewer : One { public object VerticalScrollBarVisibility, HorizontalScrollBarVisibility; }
  public class TextBlock : El { public string Text; } public class Image : El { }
  public static class ToolTipService { public static void SetShowOnDisabled(object e, bool b) { } }
}
namespace System.Windows.Shapes { public class Ellipse : System.Windows.El { } public class Polyline : System.Windows.El { public object Points; } }
namespace System.Windows.Documents { public static class TextElement { public static void SetFontFamily(object e, object f) { } } }
namespace System.Windows.Input { public static class Cursors { public static object Hand; } }
namespace System.Windows.Media {
  public class Color { public static Color FromArgb(byte a, byte r, byte g, byte b) { return new Color(); } public static Color FromRgb(byte r, byte g, byte b) { return new Color(); } }
  public class SolidColorBrush { public SolidColorBrush(Color c) { } } public static class Brushes { public static object White = 1, Black = 2, Transparent = 3; }
  public class FontFamily { public FontFamily(string s) { } } public class BrushConverter { public object ConvertFromString(string s) { return s; } } public class PointCollection : List<System.Windows.Point> { }
  public class ScaleTransform { public double ScaleX, ScaleY; public ScaleTransform() { } public ScaleTransform(double x, double y) { ScaleX = x; ScaleY = y; } }
}
public class FakeClip { public System.Collections.Concurrent.ConcurrentQueue<uint> Q = new System.Collections.Concurrent.ConcurrentQueue<uint>(); public bool Listening = true; public int HotkeyHits, EditHits, EscHits; public List<int> Keys = new List<int>();
  public bool RegKey(int id, uint mods, uint vk) { if (!Keys.Contains(id)) Keys.Add(id); return true; } public void UnregKey(int id) { Keys.Remove(id); } }
public class FakeTimer { public bool On; public void Start() { On = true; } public void Stop() { On = false; } }
namespace System.Windows.Media.Imaging { public class BitmapImage { public object CacheOption, StreamSource; public void BeginInit() { } public void EndInit() { } } }
public class P2Eye { public bool Open, Hide, Found; public object Icons, Shift, Under, Shown; public int Frames; public void Forget() { } public void Place(int x, int y, int h) { } public void AddIcon(string n, byte[] b) { Icons = n; } public void Undab(int i) { }
  public void Marks(string[] n, double[] x, double[] y, byte[] p, int w, int h, int a, int b) { } }
public static class P2Win { public static uint Hidden; public static int Front = 1; public static bool SetWindowDisplayAffinity(IntPtr h, uint how) { Hidden = how; return true; } public static IntPtr Fg() { return new IntPtr(Front); } public static uint PidOf(IntPtr h) { return (uint)System.Environment.ProcessId; } public static int[] Rect(IntPtr h) { return new[] { 0, 0, 1920, 1080 }; }
  public static int Ex = 0x20; public static int GetWindowLong(IntPtr h, int i) { return Ex; } public static int SetWindowLong(IntPtr h, int i, int v) { Ex = v; return 0; } public static bool SetWindowPos(IntPtr h, IntPtr a, int x, int y, int c, int d, uint f) { return true; }
SIM
}
'@.Replace('SIM', $sim))
# 지도 엔진과 이야기하는 C#은 그대로 돌린다(게임 PC의 C# 5로). 그림을 화면에 얹는 것만 뺀다
$cs = [regex]::Match([IO.File]::ReadAllText((Join-Path $Src 'isle.ps1')), "(?s)-TypeDefinition @'\r?\n(.*?)\r?\n'@").Groups[1].Value.Replace('t.SetApartmentState(ApartmentState.STA); ', '')
Add-Type -IgnoreWarnings -WarningAction SilentlyContinue -CompilerOptions '-langversion:5' -TypeDefinition ($cs + @'

public class FakeIsle : P2Isle { public int Drawn; protected override void Draw(bool on) { if (on) Drawn++; Shown = on; } protected override void Allow() { } protected override bool InFront() { return true; } }
namespace System.Windows.Forms {
  public class CreateParams { public string Caption; public int X, Y, Width, Height, Style, ExStyle; } public class NativeWindow { public IntPtr Handle; public void CreateHandle(CreateParams p) { } }
  public static class Application { public static void DoEvents() { } }
  public class DataObject { public string Text; public void SetText(string t) { Text = t; } }
  public static class Clipboard { public static int Locked; public static string Text; public static void SetDataObject(object d, bool copy, int times, int ms) { if (Locked > 0) { Locked--; throw new System.Runtime.InteropServices.ExternalException("busy"); } Text = ((DataObject)d).Text; } }
}
'@)

# 사망 화면을 찍는 C#도 그대로 돌린다. 화면을 읽는 것과 JPG로 쓰는 것만 바꾼다
$cs = @([regex]::Matches([IO.File]::ReadAllText((Join-Path $Src 'helper.ps1')), "(?s)-TypeDefinition @'\r?\n(.*?)\r?\n'@") | ForEach-Object { $_.Groups[1].Value } | Where-Object { $_ -match 'public class P2Death ' })[0]
Add-Type -ReferencedAssemblies System.Drawing.Common, System.Drawing.Primitives, System.Private.Windows.Core, System.Collections, System.Collections.Concurrent, System.Diagnostics.Process, System.ComponentModel.Primitives, System.Runtime.InteropServices, System.Threading, System.Threading.Thread -IgnoreWarnings -WarningAction SilentlyContinue -CompilerOptions '-langversion:5' -TypeDefinition ($cs + @'

public class FakeDeath : P2Death { public bool Away; public FakeDeath(string dir) : base("game", dir) { } protected override IntPtr Front() { return Away ? IntPtr.Zero : new IntPtr(1); }
  protected override void Look(IntPtr h) { W = 5; H = 4; if (Px == null || Px.Length != 20) Px = new int[20]; for (int i = 0; i < 20; i++) Px[i] = i % 2 == 0 ? 0x102030 : 0x304050; }
  protected override void Save(P2Shot s, string path) { File.WriteAllText(path, s.W + "x" + s.H + " " + s.Px[0].ToString("X6")); } }
'@)

# 창고 화면을 가르는 C#도 그대로 돌린다. 클립보드를 여는 것과 PNG로 쓰는 것만 바꾼다
$cs = @([regex]::Matches([IO.File]::ReadAllText((Join-Path $Src 'helper.ps1')), "(?s)-TypeDefinition @'\r?\n(.*?)\r?\n'@") | ForEach-Object { $_.Groups[1].Value } | Where-Object { $_ -match 'public class P2Stash ' })[0] -replace '(?s)  protected virtual P2Pic Grab\(\).*?\n  \}\r?\n', "  protected virtual P2Pic Grab() { return null; }`n" -replace '(?s)  protected virtual int\[\] Screen\(.*?\n  \}\r?\n', "  protected virtual int[] Screen(int x, int y, int w, int h) { return null; }`n" -replace 'using System.Windows.Forms;', '' -replace 't\.SetApartmentState\(ApartmentState\.STA\); ', ''
Add-Type -ReferencedAssemblies System.Drawing.Common, System.Drawing.Primitives, System.Private.Windows.Core, System.Collections, System.Collections.Concurrent, System.Diagnostics.Process, System.ComponentModel.Primitives, System.Runtime.InteropServices, System.Threading, System.Threading.Thread -IgnoreWarnings -WarningAction SilentlyContinue -CompilerOptions '-langversion:5' -TypeDefinition ($cs + @'

public class FakeStash : P2Stash { public P2Pic Pic, Live2; public bool Game = true; public int Opened, Locked; public FakeStash(string dir) : base("game", dir) { }
  protected override bool There() { return Pic != null; } protected override bool Up() { return Game; }
  protected override int[] Screen(int x, int y, int w, int h) { var a = new int[w * h]; if (Live2 != null) for (int v = 0; v < h; v++) for (int u = 0; u < w; u++) a[v * w + u] = Live2.Px[(y + v) * Live2.W + x + u]; return a; }
  protected override P2Pic Grab() { Opened++; if (Locked-- > 0) throw new ExternalException("busy"); return Pic; }
  protected override void Save(P2Pic p, string path) { File.WriteAllText(path, p.W + "x" + p.H); } }
'@)

$Dir = $Work; $utf8 = New-Object System.Text.UTF8Encoding $false
. (Join-Path $Src 'dto.ps1'); . (Join-Path $Src 'wire.ps1')
$P = @{ settings = "$Dir/settings.json"; overlay = "$Dir/overlay.json"; state = "$Dir/overlay.state.json"; debug = "$Dir/helper.debug.json"; dc = "$Dir/deathcap.json"; dcDir = "$Dir/deathcap"; dcIndex = "$Dir/deathcap/index.jsonl"; stash = "$Dir/stash.jsonl"; stashDir = "$Dir/stash"; stashTitle = (Join-Path $Src 'stash-title.json'); templeTitle = (Join-Path $Src 'temple-title.json'); temple = "$Dir/temple.json" }
foreach ($s in $ast['helper.ps1'].EndBlock.Statements) {      # 함수와, 화면이 없어도 되는 값
  if ($s -is [System.Management.Automation.Language.FunctionDefinitionAst] -or $s.Extent.Text -match '^\$(G|S|SW|MoveHome|OCR|DC|STASH|SlotOrder|Colors|GameProcess|ClipMaxBytes) = ') { . ([scriptblock]::Create($s.Extent.Text)) }
}
$S = @{ x = 18; y = -320; width = 520; opacity = 0.3; font_size = 16 }      # 위의 $s가 $S를 덮는다
$PST = @{ cfg = @{ enabled = $true; sound = $false } }
foreach ($st in $ast['marketwin.ps1'].EndBlock.Statements) {
  if ($st -is [System.Management.Automation.Language.FunctionDefinitionAst] -or $st.Extent.Text -match '^\$(M[Ww]\w*|Hw\w+|CT|Ct(List|Path|Icons|C|Tone)) = ') { . ([scriptblock]::Create($st.Extent.Text)) }
}
foreach ($st in $ast['temple.ps1'].EndBlock.Statements) { . ([scriptblock]::Create($st.Extent.Text)) }
foreach ($st in $ast['isle.ps1'].EndBlock.Statements) {
  if ($st -is [System.Management.Automation.Language.FunctionDefinitionAst] -or $st.Extent.Text -match '^\$ISLE = ') { . ([scriptblock]::Create($st.Extent.Text)) }
}
function CT-Picture($d, [double]$k) { if (@($d.marks).Count) { return @{ px = [byte[]]@(1, 2, 3, 4); w = 1; h = 1; x = 0; y = 0; boxes = @() } } }
function Game-Up { return $true }
$win = New-Object System.Windows.Window; $border = New-Object System.Windows.Controls.Border; $hwnd = [IntPtr]::Zero; $stack = New-Object System.Windows.Controls.StackPanel; $mwWin = New-Object System.Windows.Window
$clip = New-Object FakeClip; $DC.eye = New-Object FakeDeath $P.dcDir; $ISLE.eng = New-Object FakeIsle; $ISLE.eng.Begin()
$texts = [ordered]@{}
function Words($x) { if ($null -eq $x) { return }; if ($x.Text) { $x.Text }; if ($x.Content -is [string]) { $x.Content } elseif ($x.Content) { Words $x.Content }; if ($x.Child) { Words $x.Child }; foreach ($c in @($x.Children)) { if ($c) { Words $c } } }
function Find-Button($x, [string]$text) { if ($null -eq $x) { return }; if ($x -is [System.Windows.Controls.Border] -and $x.Child.Text -eq $text) { return $x }; foreach ($c in @($x.Child) + @($x.Content) + @($x.Children)) { if ($c -and $c -isnot [string]) { Find-Button $c $text } } }
function Try-It([string]$name, [scriptblock]$do) { try { & $do } catch { $script:errors += ('{0}: L{1} {2} [{3}]' -f $name, $_.InvocationInfo.ScriptLineNumber, $_.Exception.Message, $_.InvocationInfo.Line.Trim()) } }
function Stash-Pic($row) {
  $raw = [IO.File]::ReadAllBytes("$Dir/shots/$($row.file)"); $pic = New-Object P2Pic; $pic.W = $row.w; $pic.H = $row.h
  $pic.Px = New-Object int[] ($raw.Length / 4); [Buffer]::BlockCopy($raw, 0, $pic.Px, 0, $raw.Length); return $pic
}
$STASH.eye = New-Object FakeStash $P.stashDir; Stash-Init
$rows = @([IO.File]::ReadAllText("$Dir/shots/pics.json") | ConvertFrom-Json); $texts.pics = [ordered]@{}
foreach ($row in $rows) { $ok = $STASH.eye.Kind((Stash-Pic $row)); $texts.pics[$row.name] = @($ok) + @((Stash-State).score) }
if ($Pics) { $texts.pics | ConvertTo-Json -Compress; exit 0 }
if ($rows.Count) { Try-It 'stash' {      # 클립보드에 들어온 그림: 스위치와 게임, 다른 그림, 잠긴 클립보드, 같은 그림, 최근 몇 개
  $e = $STASH.eye; $e.Pic = Stash-Pic $rows[0]; $r = $texts.stash = [ordered]@{}
  $copy = { param($ms = 150) $clip.Q.Enqueue(0); Clip-Tick; Start-Sleep -Milliseconds $ms; Stash-Tick }
  $SW.stash = $SW.temple = $false; & $copy; $r.off = $e.Opened; $SW.stash = $true; $e.Game = $false; & $copy; $r.closed = $e.Opened; $e.Game = $true
  $good = $e.Pic; $e.Pic = Stash-Pic @($rows | Where-Object { $_.name -eq '소지품창을 창고 자리에' })[0]; & $copy; $r.other = @($e.Seen, $e.Kept)
  $e.Pic = $good; $e.Locked = 2; & $copy 600; $r.kept = $e.Kept; & $copy; $r.twice = $e.Kept
  for ($i = 1; $i -le 6; $i++) { $good.Px[0] = $i; & $copy }
  $r.files = @(Get-ChildItem -LiteralPath $P.stashDir -File).Count; $r.err = $e.Error
} }

# 읽기: 파일 모두
foreach ($x in @(@('isle.json', 'IsleFile'), @('temple.json', 'TempleFile'),@('overlay.json', 'OverlayFile'), @('market.json', 'WindowView'), @('wealth.json', 'WealthView'), @('searches.json', 'StashSearches'), @('content.json', 'ContentFile'), @('tree_overlay.json', 'TreeMarks'), @('deathcap.json', 'DeathcapConfig'))) {
  Try-It $x[0] { if (-not (Wire-Read $x[1] "$Dir/$($x[0])")) { throw $G.lastError } }
}
Try-It 'overlay' { $G.treeOpen = $true; Overlay-Tick; $texts.overlay = @(Words $stack)
  $keep = $G.v2 | ConvertTo-Json -Depth 8; $s = $G.v2.slots      # 두 칸이 다 찼을 때: 판정 넷이 모두 보이고 안내는 셋이 남는다
  $s.guide.lines = @(1..4 | ForEach-Object { "안내$_" }); $s.rare.lines = @(1..4 | ForEach-Object { "판정$_" }); $s.rare.tiles = @(); Render
  $texts.full = @(Words $stack); $G.v2 = $keep | ConvertFrom-Json; Render }
Try-It 'window' {
  $page = MW-Build; MW-FileTick; MW-WealthTick; MW-SearchTick
  foreach ($k in 'home', 'market', 'judge', 'wealth') { MW-SetTab $k; $texts[$k] = @(Words $MW.tabs[$k].body) }
  MW-Select 'gloves'; $texts.detail = @(Words $MW.detail); $texts.title = $mwTitle.Text; $texts.tabs = @($MW.tabs.Keys | Sort-Object)
}
Try-It 'move' {      # 판정 창 옮기기: 단추를 누른 동안만 마우스를 받고, 놓은 자리를 적고, 화면이 바뀌면 보이는 데로 온다. 창의 높이는 200이다
  $at = { '{0},{1}' -f $win.Left, $win.Top }; $file = { $j = Settings-Read; '{0},{1}' -f $j.x, $j.y }; $r = $texts.move = [ordered]@{}
  $screen = [System.Windows.SystemParameters]; $drag = { param($x, $y) $win.ToX = $x; $win.ToY = $y; Move-Drag }
  $press = { param($name) MW-SetTab 'home'; HW-Render; $b = Find-Button $MW.tabs.home.body $name; if (-not $b) { throw ($name + ' 단추가 없다: ' + ((Words $MW.tabs.home.body) -join ' | ')) }; $b.Press() }
  [IO.File]::WriteAllText($P.settings, '{"width":520,"keep":1}'); $S.width = 520
  Overlay-Place; $r.home = & $at; & $drag 900 100; $r.locked = & $at
  & $press '판정 창 옮기기'; $r.on = @([P2Win]::Ex, $win.IsHitTestVisible, $win.IsVisible, [bool](@(Words $stack) -match '끌어 옮기세요'))
  & $drag 900 100; $r.high = @((& $at), (& $file)); & $drag 600 700; $r.low = @((& $at), (& $file)); & $drag 1900 1000; $r.out = & $at
  & $drag 1400 860; $screen::PrimaryScreenWidth = 1280; $screen::PrimaryScreenHeight = 720; Overlay-Tick; $r.small = @((& $at), (& $file))
  $screen::PrimaryScreenWidth = 1920; $screen::PrimaryScreenHeight = 1080; Overlay-Tick; $r.back = & $at
  & $press '여기에 두기'; $r.off = @([P2Win]::Ex, $win.IsHitTestVisible, [bool](@(Words $stack) -match '끌어 옮기세요'))
  & $press '판정 창 옮기기'; MW-Hide; $r.closed = [P2Win]::Ex
  & $press '판정 창을 처음 자리로'; $r.reset = @((& $at), (& $file)); $r.keep = (Settings-Read).keep
  Hide-All $true; HW-Render; $r.hide = [bool](Find-Button $MW.tabs.home.body '화면 표시 다시 보이기 (Alt+백틱)'); Hide-All $false
  $S.x = -1; $S.y = 160; Overlay-Place; $r.old = & $at; Remove-Item -LiteralPath $P.settings; $S.x = 18; $S.y = -320
}
Try-It 'prices' {
  $texts.prices = @(foreach ($raw in $MW.data.rune_prices.rows) { $n = @($raw.qty)[-1]; $h = Ocr-Reward ("$n" + 'x ' + $raw.text) @($MW.prices.runeshape); '{0} | {1}' -f $h.raw, (Ocr-Label $h $MW.prices) })
}
Try-It 'content' {
  $CT.eye = New-Object P2Eye; $CT.eye.Found = $true; $CT.win = New-Object System.Windows.Window; $CT.layer = New-Object System.Windows.Window
  $CT.canvas = New-Object System.Windows.Controls.Canvas; $CT.grid = New-Object System.Windows.Controls.Grid
  $CT.zoom = New-Object System.Windows.Media.ScaleTransform; $CT.aim = New-Object System.Windows.Window; $CT.mover = New-Object FakeTimer
  $c = Get-Content -Raw "$Dir/content.json" | ConvertFrom-Json
  $CT.run = [string]$c.run; $CT.id = 'expedition'; CT-Load
  $texts.content = @(Words $CT.win.Content); $texts.marks = (CT-Marks $CT.canvas $CT.data).Count
  # 누르기: 시작, 버튼, 한 점(지도가 밀린 만큼 뺀다), 취소, 끝내기
  [void](MW-AppendReq 'content' @{ op = 'start' })
  CT-Press 'ok'; $CT.sent = $null
  $CT.markSig = 'x'; $CT.pick = @{ id = 'bomb'; shift = [double[]]@(21.8, 27.4) }; CT-PickDone @(983, 636); $CT.sent = $null
  $CT.pick = @{ id = 'bomb'; shift = $null }; CT-PickDone $null; $CT.sent = $null
  # 점을 묻는 동안: 마우스를 받는 고리는 게임 위에만 있고 우리 창 위와 게임 밖에는 없다. Esc, [취소], [끝내기]로 언제나 빠져나온다
  $CT.rect = @(0, 0, 1920, 1080); CT-Show $CT.win 0; $ask = [pscustomobject]@{ id = 'bomb'; text = '자리' }; $script:at = @(0, 0)
  function CT-Mouse { return @{ X = $script:at[0]; Y = $script:at[1] } }
  $texts.ring = @(foreach ($to in @(900, 600), @(100, 100), @(900, 600), @(290, 100), @(900, 600), @(2000, 600), @(900, 600)) { if (-not $CT.pick) { CT-PickStart $ask; CT-Draw }; $script:at = $to; CT-Aim; $CT.aim.IsVisible })
  $free = { -not $CT.pick -and -not $CT.aim.IsVisible -and -not $CT.mover.On -and -not $clip.Keys.Contains(4) }
  $clip.EscHits++; CT-Aim; $CT.sent = $null; $texts.free = @(& $free)
  CT-PickStart $ask; CT-Draw; CT-Aim; (Find-Button $CT.win.Content '취소 (Esc)').Press(); $CT.sent = $null; $texts.free += (& $free)
  CT-PickStart $ask; CT-Draw; CT-Aim; (Find-Button $CT.win.Content '끝내기').Press(); $texts.free += ((& $free) -and -not $CT.run -and -not $CT.win.IsVisible)
}
Try-It 'searches' {      # 창고 검색식: 누르기, 보이는 사이에 다시 그리기, 잠긴 클립보드, 새 파일, 판정이 안 집는지, 빈 파일
  $board = [System.Windows.Forms.Clipboard]; $r = $texts.searches = [ordered]@{ put = @() }; $MW.dirtyPos = $false; $mwWin.Show(); MW-SetTab 'home'
  $press = { param($name) (Find-Button $MW.tabs.home.body $name).Press() }; $says = { @(Words $MW.tabs.home.body | Where-Object { $_ -in '복사됨', '복사 못 함' }) }
  $rows = @($MW.searches.rows); $last = $rows[-1].name; foreach ($one in $rows) { & $press $one.name; $r.put += $board::Text }
  $r.done = @(& $says); HW-Render; $r.again = @(& $says); $r.swapped = -not (Find-Button $MW.tabs.home.body $last)
  $MW.copy.until = [DateTime]::UtcNow; MW-FastTick; $r.back = @(@(& $says).Count, [bool](Find-Button $MW.tabs.home.body $last))
  $board::Locked = 2; $board::Text = ''; & $press $rows[0].name; $r.busy = @(@(& $says).Count, $board::Text); MW-FastTick; MW-FastTick; $r.late = @(@(& $says)[0], $board::Text)
  $board::Locked = 99; $board::Text = ''; & $press $rows[1].name; for ($i = 0; $i -lt 3; $i++) { MW-FastTick }; $r.trying = @(& $says).Count; MW-FastTick
  $r.failed = @(@(& $says)[0], $board::Text, (99 - $board::Locked)); $r.why = $G.lastError; $board::Locked = 0; $G.lastError = $null; $r.open = $mwWin.IsVisible
  $put = { param($list) [IO.File]::WriteAllText($MwPath.searches, ([ordered]@{ v = 1; id = "$(Get-Random)"; ts = 'x'; rows = @($list) } | ConvertTo-Json -Compress -Depth 4)); $MW.searchesAt = [DateTime]::MinValue; MW-SearchTick; MW-FastTick }
  $keep = [IO.File]::ReadAllText($MwPath.searches); & $put @(@{ name = '새 이름'; text = '"새 식"' }); & $press '새 이름'; $r.fresh = $board::Text
  # 게임이 앞에 있을 때 클립보드에 들어온 것으로 보고, 감시가 버리는지
  function Get-ClipText { return $script:said }
  $was = $SW.stash, $SW.temple, $P.clip; $SW.stash = $SW.temple = $false; $P.clip = "$Dir/clip-search.jsonl"; $GameProcess = (Get-Process -Id $PID).ProcessName; $n = $G.clipDropped
  foreach ($one in $r.put) { $script:said = $one; $clip.Q.Enqueue([uint32]$PID); Clip-Tick }; $r.judged = @(($G.clipDropped - $n), (Test-Path -LiteralPath $P.clip))
  $SW.stash, $SW.temple, $P.clip = $was
  & $put @(); $r.none = @(Words $MW.tabs.home.body | Where-Object { $_ -match '검색식' }).Count
  [IO.File]::WriteAllText($MwPath.searches, $keep); $MW.copy = $null; $mwWin.Hide()
}
function Wait-Isle([string]$why, [scriptblock]$ok, [int]$turns = 160) { for ($i = 0; $i -lt $turns; $i++) { Isle-Tick; if (& $ok) { return }; Start-Sleep -Milliseconds 50 }; throw ('{0}: {1}' -f $why, (Isle-State | ConvertTo-Json -Compress)) }
if ($Recording) {
  Try-It 'real' {      # 진짜 엔진: 켜기, 준비와 쌓기, 청(편집 창이 하듯 /find), 서버의 답, 고른 배치의 표시, 키, 끝내기, 다시 켜기
    $t = New-Object Net.Sockets.TcpListener ([Net.IPAddress]::Loopback), 0; $t.Start(); $port = $t.LocalEndpoint.Port; $t.Stop()
    $e = $ISLE.eng; $e.Port = $port; $ISLE.python = $Python; $ISLE.program = "$Dir/isle_engine.py"; $DC.log = "$Dir/Client.txt"; $ISLE.more = ' --replay "{0}" --data "{1}"' -f $Recording, "$Dir/../isle"
    foreach ($f in 'isle_engine.py', 'isle_edit.html') { Copy-Item -LiteralPath (Join-Path $Src $f) -Destination "$Dir/$f" }      # 깔린 것처럼 content-icons.json과 한 폴더에
    [IO.File]::WriteAllText($DC.log, '2026/12/27 16:31:46 Generating level 81 area "ExpeditionLogBook_Basin" with seed 3121870449' + "`n")
    $url = "http://127.0.0.1:$port"; $post = { param($path, $body) [void](Invoke-RestMethod "$url$path" -Method Post -ContentType 'application/json; charset=utf-8' -Body ([Text.Encoding]::UTF8.GetBytes($body))) }
    $texts.real = [ordered]@{ says = @() }; $r = $texts.real; $say = { $s = Isle-Say; if ($r.says -notcontains "$($s[0])|$($s[1])") { $r.says += "$($s[0])|$($s[1])" } }
    Isle-Open; Wait-Isle '켜기' { & $say; $e.Up } 400; Wait-Isle '쌓기' { & $say; $e.Tracking } 5000; $e.Hide = $false; $CT.k = 1.0
    Wait-Isle '지도' { & $say; $script:map = Invoke-RestMethod "$url/map"; $map.w -gt 0 } 1200; $r.map = @($map.w, $map.h, @($map.icons).Count)
    $n0 = @(Get-Content "$Dir/req.jsonl").Count; & $post '/find' ([IO.File]::ReadAllText("$PSScriptRoot/../samples/IsleAsk.json"))
    Wait-Isle '청' { @(Get-Content "$Dir/req.jsonl").Count -gt $n0 }; $r.ask = $ISLE.askNo
    $file = Get-Content -Raw "$Dir/isle.json" | ConvertFrom-Json; $plans = ($file.plans | ConvertFrom-Json); $plans.id = $ISLE.askNo; $plans.done = 100; $file.id = $ISLE.askNo; $file.plans = $plans | ConvertTo-Json -Depth 6 -Compress
    [IO.File]::WriteAllText("$Dir/isle.json", ($file | ConvertTo-Json -Compress))
    Wait-Isle '답' { $j = (Invoke-RestMethod "$url/page").job; $j.done -eq 100 -and @($j.plans).Count }
    & $post '/pick' '{"pick": 0}'; $clip.EditHits++; Wait-Isle '편집 창' { $e.View -eq 'edit' }; $clip.EditHits++; Wait-Isle '겹쳐 보기' { Isle-Look; $e.View -eq 'plan' -and $e.Shown }
    $r.marks = @(($e.Look | ConvertFrom-Json).marks | ForEach-Object { $_.kind }); foreach ($m in ($e.Look | ConvertFrom-Json).marks) { $bad = Dto-Wrong 'PanelMark' $m 'mark'; if ($bad) { throw $bad } }
    $w = [Diagnostics.Stopwatch]::StartNew(); Isle-Close; while ($e.Running -and $w.Elapsed.TotalSeconds -lt 12) { Start-Sleep -Milliseconds 50 }; $r.quit_sec = [Math]::Round($w.Elapsed.TotalSeconds, 1)
    $r.kept = @(Get-ChildItem "$Dir/../isle" -Filter '3121870449*' | ForEach-Object { $_.Name } | Sort-Object)
    $w.Restart(); Isle-Open; Wait-Isle '다시 켜기' { $e.Tracking } 1200; $r.again_sec = [Math]::Round($w.Elapsed.TotalSeconds, 1); $r.job = (Invoke-RestMethod "$url/page").job.done
    Isle-Close; while ($e.Running -and $w.Elapsed.TotalSeconds -lt 90) { Start-Sleep -Milliseconds 50 }; if ($e.Error) { throw $e.Error }
  }
  $e = $ISLE.eng; if ($e.Running) { $e.Kill() }
  @{ errors = @($errors); texts = $texts; last_error = $G.lastError } | ConvertTo-Json -Compress -Depth 6; exit 0
}
Try-It 'isle' {      # 지도 엔진(fake_engine.py): 켜기, 청과 답, 표시, 키, 끝내기, 못 켤 때
  $t = New-Object Net.Sockets.TcpListener ([Net.IPAddress]::Loopback), 0; $t.Start(); $port = $t.LocalEndpoint.Port; $t.Stop()
  $e = $ISLE.eng; $e.Port = $port; $ISLE.python = $Python; $ISLE.program = Join-Path $PSScriptRoot 'fake_engine.py'; $DC.log = "$Dir/Client.txt"
  $line = '2026/12/27 16:31:46 Generating level 81 area "{0}" with seed {1}' + "`n"
  [IO.File]::WriteAllText($DC.log, ($line -f 'ExpeditionLogBook_Basin', 5) + ($line -f 'G1_town', 6))
  Isle-Open; Isle-Tick; $texts.isle = @((Isle-Say)[0])
  [IO.File]::AppendAllText($DC.log, ($line -f 'ExpeditionLogBook_Basin', 3121870449))
  Wait-Isle '켜기' { $e.Up }; $texts.isle += (Isle-Say)[0]; $e.Hide = $false
  $got = { @((Invoke-RestMethod "http://127.0.0.1:$port/got") | ForEach-Object { $_ }) }
  Wait-Isle '답 넘기기' { "$(& $got)" -match '/plans' }; $CT.k = 1.0
  $clip.EditHits++; Wait-Isle '편집 창' { $e.View -eq 'edit' }; $texts.shown = @($e.Shown)
  $clip.EditHits++; Wait-Isle '겹쳐 보기' { Isle-Look; $e.Shown }; $texts.shown += [bool]$e.Look
  $e.Post('/lose', '{}'); Wait-Isle '놓치면 숨기기' { -not $e.Shown }
  # 지도를 못 찾았다는 말: 창에 보통 글로 뜨고, 엔진은 그대로 돌고, 엔진이 지우면 창에서도 사라진다
  $CT.isleTb = New-Object System.Windows.Controls.TextBlock; $look = { CT-Turn $null; '{0}|{1}' -f $CT.isleTb.Text, $(if ([object]::ReferenceEquals($CT.isleTb.Foreground, $MwC.bad)) { 'bad' } else { 'plain' }) }
  $e.Post('/error', '{"error": "지도를 못 찾았습니다. 겹쳐 보이는 지도를 켜 주세요."}'); Wait-Isle '못 찾은 말' { $e.Fault }; $texts.nomap = @(& $look)
  for ($i = 0; $i -lt 20; $i++) { Isle-Tick; Start-Sleep -Milliseconds 50 }; $texts.nomap += (& $look); $texts.alive = $e.Up -and $e.Running
  $e.Post('/error', '{"error": null}'); Wait-Isle '지운 말' { -not $e.Fault }; $texts.nomap += (& $look)
  $e.Post('/error', '{"error": "BitBlt 5"}'); Wait-Isle '고장' { $e.Fault }; $texts.nomap += (& $look); $CT.isleTb = $null
  $texts.engine = @(Invoke-RestMethod "http://127.0.0.1:$port/got" | ForEach-Object { $_ } | ForEach-Object { if ($_ -is [string]) { $_ } else { $_ | ConvertTo-Json -Compress -Depth 6 } })
  Isle-Close; for ($i = 0; $i -lt 100 -and $e.Running; $i++) { Start-Sleep -Milliseconds 50 }
  $c = New-Object Net.Sockets.TcpClient; try { $c.Connect('127.0.0.1', $port); $texts.gone = $false } catch { $texts.gone = -not $e.Running -and -not $clip.Keys.Count } finally { $c.Dispose() }
  [IO.File]::AppendAllText($DC.log, ($line -f 'ExpeditionLogBook_Reef', 666))
  Isle-Open; Wait-Isle '못 켤 때' { $e.Fault }; $texts.isle += (Isle-Say)[0]; Isle-Close
  if ($e.Error) { throw $e.Error }
}
Try-It 'death' {      # 사망 → 부활, 한 덩이에 든 사망과 부활, 게임이 앞에 없는 동안의 사망 → 스위치 끔. 앞의 두 줄은 옛 판이 남긴 것
  [void](New-Item -ItemType Directory -Force -Path $P.dcDir); [IO.File]::WriteAllText($P.dcIndex, '{"ts_log":"20261218-000000","k":"1","file":"20261218-000000-1.png","ok":true}' + "`n"); [IO.File]::WriteAllText("$($P.dcDir)/20261218-000000-1.png", 'x')
  $SW.deathcap = $true; DC-LoadConfig; $DC.cfg.keep_deaths = 3; $DC.log = "$Dir/Death.txt"; [IO.File]::WriteAllText($DC.log, "`n")
  $line = { param($sec, $what) (Get-Date).AddSeconds($sec).ToString('yyyy/MM/dd HH:mm:ss') + " 1 2d912f7f [DEBUG Client 4072] $what`n" }; $died = ': sample_warrior 님이 사망했습니다'; $back = 'Got Instance Details from login server'
  $rows = { @([IO.File]::ReadAllLines($P.dcIndex) | ConvertFrom-Json | Where-Object { $_.done }) }
  $until = { param($n) for ($i = 0; $i -lt 100; $i++) { DC-Tick; if ((& $rows).Count -ge $n) { return }; Start-Sleep -Milliseconds 50 }; throw ('사망 {0}: {1}' -f $n, (DC-State | ConvertTo-Json -Compress)) }
  DC-Tick; Start-Sleep -Milliseconds 700
  [IO.File]::AppendAllText($DC.log, (& $line -3 $died)); DC-Tick; Start-Sleep -Milliseconds 700
  [IO.File]::AppendAllText($DC.log, (& $line 0 $back)); & $until 1
  [IO.File]::AppendAllText($DC.log, (& $line -2 $back) + (& $line -1 $died) + (& $line 0 $back)); & $until 2
  $DC.eye.Away = $true; [IO.File]::AppendAllText($DC.log, (& $line 0 $died)); DC-Tick; Start-Sleep -Milliseconds 100; $SW.deathcap = $false; & $until 3
  $texts.death = @(& $rows | ForEach-Object { '{0} {1} {2}' -f $(if ($_.before) { '전' }), $(if ($_.after) { '후' }), $_.end }); $texts.skipped = (& $rows)[2].skipped; $texts.dc = DC-State
  $texts.shots = @(Get-ChildItem -LiteralPath $P.dcDir -File | ForEach-Object { $_.Name }); $texts.px = @(Get-ChildItem -LiteralPath $P.dcDir -Filter *.jpg | ForEach-Object { [IO.File]::ReadAllText($_.FullName) } | Sort-Object -Unique)
  $texts.keys = @(& $rows | ForEach-Object { $_.ts_log }); $SW.deathcap = $true
}
Try-It 'old' {      # 판이 다른 파일: 까닭을 말하고 앞의 것을 그대로 둔다
  $keep = $MW.data.id; $MwPath.market = "$Dir/old.json"; $MW.mtime = [DateTime]::MinValue
  [IO.File]::WriteAllText($MwPath.market, '{"v":1,"id":"1","slots":[],"quests":{}}'); MW-FileTick; MW-SetTab 'home'
  $texts.old = @(Words $MW.tabs.home.body)[0]; if ($MW.data.id -ne $keep) { throw 'an old file was taken' }
  $texts.why = $G.lastError; $G.lastError = $null; Remove-Item -LiteralPath $MwPath.market
}
if ($rows.Count) { Try-It 'temple' {      # 사원 콘솔: 복사 → 셈하는 중 → 답 → 집은 채의 답 → 못 읽음, 제목이 가렸다 돌아옴, 게임이 뒤로 감, 닫힌 뒤의 답, 스위치
  function CT-Window($title, $ex) { return @((New-Object System.Windows.Window), [IntPtr]9) }
  $r = $texts.temple = [ordered]@{}; $keepStash = $STASH.eye, $P.stash; $P.stash = "$Dir/stash2.jsonl"; $GameProcess = (Get-Process -Id $PID).ProcessName
  $e = $STASH.eye = New-Object FakeStash "$Dir/stash2"; Stash-Init; Temple-Init; $G.templeUp = $true; $r.hidden = [P2Win]::Hidden
  $good = Stash-Pic @($rows | Where-Object { $_.name -like '사원 shot-01*' })[0]; $none = Stash-Pic @($rows | Where-Object { $_.name -eq '검은 화면' })[0]
  $copy = { $clip.Q.Enqueue(0); Clip-Tick; Start-Sleep -Milliseconds 250; Stash-Tick }
  $view = ([IO.File]::ReadAllText("$Dir/temple.json") | ConvertFrom-Json).view; $script:n = 0
  $answer = { param($pic, $v, $say) [IO.File]::WriteAllText($P.temple, ([ordered]@{ v = 1; id = '1'; ts = 'x'; pic = $pic; view = $v; say = $say } | ConvertTo-Json -Depth 6 -Compress)); [IO.File]::SetLastWriteTimeUtc($P.temple, [DateTime]::UtcNow.AddSeconds(++$script:n)) }
  $look = { '{0}|{1}' -f $(if ($TCON.layer.IsVisible) { '보임' } else { '숨음' }), ((Words $TCON.canvas) -join ' / ') }
  $SW.temple = $false; $SW.stash = $true; $e.Pic = $good; & $copy; $r.off = @($e.Kept, $G.temple); $SW.temple = $true
  $e.Live2 = $good; & $copy; Temple-Tick; $r.wait = & $look; $r.notes = $win.IsVisible; $one = $TCON.pics[-1]; $r.name = $one -like '*-temple.png'
  & $answer '20261231-010000-000-temple.png' $view $null; Temple-Tick; $r.other = & $look
  & $answer $one $view $null; Temple-Tick; $r.view = & $look; $r.marks = $TCON.canvas.Children.Count
  $good.Px[0] = 1; & $copy; $two = $TCON.pics[-1]; Temple-Tick; $r.again = & $look; & $answer $two $null $null; Temple-Tick; $r.held = & $look
  $e.Live2 = $none; Temple-Tick; $r.pointer = @($TCON.layer.IsVisible); $e.Live2 = $good; Temple-Tick; $r.pointer += $TCON.layer.IsVisible
  [P2Win]::Front = 0; for ($i = 0; $i -lt 9; $i++) { Temple-Tick }; $r.behind = @($TCON.layer.IsVisible, $G.temple); [P2Win]::Front = 1; Temple-Tick; $r.behind += $TCON.layer.IsVisible
  Hide-All $true; Temple-Tick; $r.hideall = @($TCON.layer.IsVisible); Hide-All $false; Temple-Tick; $r.hideall += $TCON.layer.IsVisible
  $good.Px[0] = 2; & $copy; & $answer $TCON.pics[-1] $null '사원: 판이 가려졌다. 커서와 설명 창을 치운다'; Temple-Tick; $r.say = & $look; $r.state = Temple-State
  $good.Px[0] = 3; & $copy; $late = $TCON.pics[-1]; $e.Live2 = $none; for ($i = 0; $i -lt 5; $i++) { Temple-Tick }; $r.closed = @($G.temple, $TCON.closed)
  & $answer $late $view $null; Temple-Tick; $e.Live2 = $good; Temple-Tick; $r.late = & $look; & $copy; $r.same = $G.temple      # 닫혔다 열리면 같은 그림도 새것이다
  $SW.temple = $false; Temple-Tick; $r.switch = @($G.temple, $TCON.closed); $SW.temple = $true; $r.err = $e.Error
  $STASH.eye, $P.stash = $keepStash; $G.templeUp = $false; Remove-Item -Recurse -LiteralPath "$Dir/stash2", "$Dir/stash2.jsonl"
} }
Try-It 'state' { Write-State }
@{ errors = @($errors); texts = $texts; last_error = $G.lastError } | ConvertTo-Json -Compress -Depth 5
