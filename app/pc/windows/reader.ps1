# poe2-helper reader: 서버가 ssh로 실어 보내는 읽기 코드(설치하지 않음). 게임 로그·clip.jsonl·req.jsonl·stash.jsonl의 새 줄을 JSON 줄로 내보낸다. 게임 로그만 준 자리부터, 나머지는 이은 때의 끝부터 읽는다.
$files = @(
  @{ k = 'log';  p = __LOG__;  o = [int64]__LOGOFF__;  re = [regex]__PREFILTER__ },
  @{ k = 'clip'; p = __CLIP__; o = [int64]0; re = $null },
  @{ k = 'req';  p = __REQ__;  o = [int64]0;  re = $null },
  @{ k = 'stash'; p = __STASH__; o = [int64]0; re = $null }
)
foreach ($f in $files[1..3]) { if (Test-Path -LiteralPath $f.p) { $f.o = (Get-Item -LiteralPath $f.p).Length } }
$out = [Console]::OpenStandardOutput()
$enc = New-Object System.Text.UTF8Encoding($false)
function Emit($obj) {
  $b = $enc.GetBytes(($obj | ConvertTo-Json -Compress) + "`n")
  $out.Write($b, 0, $b.Length); $out.Flush()
}
Emit @{ hello = 1; log = $files[0].o; clip = $files[1].o; req = $files[2].o }
$hb = [DateTime]::UtcNow
while ($true) {
  foreach ($f in $files) {
    if (-not (Test-Path -LiteralPath $f.p)) { if ($f.o -ne 0) { $f.o = 0 }; continue }
    $fs = [IO.File]::Open($f.p, 'Open', 'Read', 'ReadWrite,Delete')
    try {
      $len = $fs.Length
      if ($len -lt $f.o) { $f.o = 0; Emit @{ f = $f.k; o = 0; reset = 1 } }
      if ($len -gt $f.o) {
        [void]$fs.Seek($f.o, 'Begin')
        $n = [int][Math]::Min($len - $f.o, 4MB)
        $buf = New-Object byte[] $n
        $read = 0
        while ($read -lt $n) { $r = $fs.Read($buf, $read, $n - $read); if ($r -le 0) { break }; $read += $r }
        $last = [Array]::LastIndexOf($buf, [byte]10, $read - 1)
        if ($last -ge 0) {
          $text = $enc.GetString($buf, 0, $last + 1)
          $parts = $text.Split([char]10)
          $o = $f.o
          for ($i = 0; $i -lt $parts.Length - 1; $i++) {
            $o += $enc.GetByteCount($parts[$i]) + 1
            $line = $parts[$i].TrimEnd([char]13)
            if ($null -eq $f.re -or $f.re.IsMatch($line)) { Emit @{ f = $f.k; o = $o; t = $line } }
          }
          $f.o = $f.o + $last + 1
          Emit @{ f = $f.k; o = $f.o }
        }
      }
    } finally { $fs.Close() }
  }
  if (([DateTime]::UtcNow - $hb).TotalSeconds -ge 10) { $g = [int][bool](Get-Process -Name __GAME__ -ErrorAction SilentlyContinue); Emit @{ hb = 1; log = $files[0].o; clip = $files[1].o; req = $files[2].o; g = $g }; $hb = [DateTime]::UtcNow }
  Start-Sleep -Milliseconds 1000
}
