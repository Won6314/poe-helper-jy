# Draws the window with one of its tabs (home, market, judge, wealth), one detail panel of it, or the small content window on a saved game screen (slot "content"),
# with the installed marketwin.ps1, in its own process.
# The running helper, its window and market.json are not touched. Not installed: app/pc/device.py sends this text for each run.
Set-ExecutionPolicy -Scope Process Bypass -Force
Add-Type -AssemblyName PresentationFramework, PresentationCore, WindowsBase, System.Windows.Forms, System.Drawing
$Dir = __DIR__; $in = __DATA__
$utf8 = New-Object System.Text.UTF8Encoding $false
$P = @{ settings = Join-Path $Dir 'settings.json' }; $G = @{ lastError = $null; ovHidden = $false; stale = @{} }
. (Join-Path $Dir 'dto.ps1'); . (Join-Path $Dir 'wire.ps1')
. (Join-Path $Dir 'marketwin.ps1')
$d = [IO.File]::ReadAllText($in, $utf8) | ConvertFrom-Json      # a WindowView, for "content" a ContentFile, for "wealth" a WealthView
Remove-Item -LiteralPath $in -Force
if (__SLOT__ -eq "content") {
  $d = $d.panel
  $g = New-Object System.Windows.Controls.Grid; $g.Width = 1920; $g.Height = 1080; $g.Background = (MW-Brush 255 70 74 60)
  $scene = Join-Path $Dir "ocr_last.png"                # the last screen the price reading saved
  if (Test-Path -LiteralPath $scene) { $im = New-Object System.Windows.Controls.Image; $im.Source = [System.Windows.Media.Imaging.BitmapFrame]::Create([Uri]$scene, "None", "OnLoad"); [void]$g.Children.Add($im) }
  $cv = New-Object System.Windows.Controls.Canvas; [void](CT-Marks $cv $d); [void]$g.Children.Add($cv)
  $pn = CT-Panel $d; $pn.HorizontalAlignment = "Left"; $pn.VerticalAlignment = "Top"; [void]$g.Children.Add($pn)
  $size = New-Object System.Windows.Size 1920, 1080; $g.Measure($size); $g.Arrange((New-Object System.Windows.Rect $size)); $g.UpdateLayout()
  $r = New-Object System.Windows.Media.Imaging.RenderTargetBitmap 1920, 1080, 96, 96, ([System.Windows.Media.PixelFormats]::Pbgra32); $r.Render($g)
  $e = New-Object System.Windows.Media.Imaging.JpegBitmapEncoder; $e.QualityLevel = 88; $e.Frames.Add([System.Windows.Media.Imaging.BitmapFrame]::Create($r))
  $m = New-Object IO.MemoryStream; $e.Save($m)
  @{ png = [Convert]::ToBase64String($m.ToArray()); err = $G.lastError } | ConvertTo-Json -Compress
  exit 0
}
# the switches as they are now: their defaults and reading from helper.ps1, the timer's from pstimer.ps1
$tk = $null; $er = $null
foreach ($x in [System.Management.Automation.Language.Parser]::ParseFile((Join-Path $Dir 'helper.ps1'), [ref]$tk, [ref]$er).EndBlock.Statements) {
  if ($x.Extent.Text -match '^(\$SW = @|function (Settings-Read|SW-Load|SW-On|Wire-Read)\b)') { . ([scriptblock]::Create($x.Extent.Text)) }
}
SW-Load (Settings-Read)
. (Join-Path $Dir 'pstimer.ps1'); PsTimer-LoadCfg
$slot = __SLOT__
if (Get-Command MW-SearchTick -ErrorAction SilentlyContinue) { MW-SearchTick }      # the stash searches: from the file the window itself reads. An installed window of an earlier version has none
$page = MW-Build; if ($slot -eq 'wealth') { MW-RenderWealth $d } else { $MW.data = $d; $MW.detail = New-Object System.Windows.Controls.StackPanel; MW-Render $d }
if (@('home', 'market', 'judge', 'wealth') -contains $slot) {      # the whole window with that tab
  MW-SetTab $slot
  $b = $page; $b.Width = $MwDefaultPos.w; $b.Height = $MwDefaultPos.h
} else {                                                 # one slot's detail
  $b = New-Object System.Windows.Controls.Border
  $b.Background = (MW-Brush 255 22 24 28); $b.Padding = New-Object System.Windows.Thickness 14
  $b.Width = __WIDTH__; $MW.selected = $slot; $MW.detail = New-Object System.Windows.Controls.StackPanel; MW-RenderDetail $d; $b.Child = $MW.detail
}
[System.Windows.Documents.TextElement]::SetFontFamily($b, (New-Object System.Windows.Media.FontFamily('Malgun Gothic, Segoe UI')))
[System.Windows.Documents.TextElement]::SetFontSize($b, 13)
$b.Measure((New-Object System.Windows.Size([double]::PositiveInfinity, [double]::PositiveInfinity)))
$b.Arrange((New-Object System.Windows.Rect($b.DesiredSize)))
$b.UpdateLayout()
$z = 1.5
$r = New-Object System.Windows.Media.Imaging.RenderTargetBitmap([int]($b.ActualWidth * $z), [int]($b.ActualHeight * $z), (96 * $z), (96 * $z), [System.Windows.Media.PixelFormats]::Pbgra32)
$r.Render($b)
$e = New-Object System.Windows.Media.Imaging.PngBitmapEncoder
$e.Frames.Add([System.Windows.Media.Imaging.BitmapFrame]::Create($r))
$m = New-Object IO.MemoryStream; $e.Save($m)
@{ png = [Convert]::ToBase64String($m.ToArray()); err = $G.lastError } | ConvertTo-Json -Compress
