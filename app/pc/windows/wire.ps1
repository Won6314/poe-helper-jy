# The files the server and this PC give each other, checked against dto.ps1 (made from app/pc/shapes.py). Dot-sourced by helper.ps1.
# Type words: str int float bool, a name in $Dto, 'a,b' one of these, '[T]' list, '(A, B)' pair, '{K: V}' map; '|null' may be null.
$DtoV = @{ OverlayFile = 3; WindowView = 2; WealthView = 1; StashSearches = 1; ContentFile = 1; IsleFile = 1; TempleFile = 1; DeathcapConfig = 2 }
$DtoOld = '서버와 창의 판이 다릅니다. 새로 깔아 주세요 (poe pc install)'

function Dto-Wrong([string]$t, $x, [string]$at) {
  # -> what does not fit, or nothing. Of a list or a map only the first member is looked at: the server writes all of them from one type
  if ($t.EndsWith('|null')) { if ($null -eq $x) { return }; $t = $t.Substring(0, $t.Length - 5) }
  if ($null -eq $x) { return "$at is null" }
  if ($t[0] -eq '[') { $a = @($x); if ($a.Count) { return (Dto-Wrong $t.Substring(1, $t.Length - 2) $a[0] ($at + '[0]')) }; return }
  if ($t[0] -eq '{') {
    $one = @($x.PSObject.Properties)[0]; $v = $t.IndexOf(': ') + 2
    if ($one) { return (Dto-Wrong $t.Substring($v, $t.Length - $v - 1) $one.Value ($at + '.' + $one.Name)) }
    return
  }
  $f = $Dto[$t]; if (-not $f) { return }
  $has = @($x.PSObject.Properties | ForEach-Object { $_.Name })
  $odd = @($has | Where-Object { -not $f.Contains($_) }) + @($f.Keys | Where-Object { $has -notcontains $_ })
  if ($odd.Count) { return ('{0} ({1}): {2}' -f $at, $t, ($odd -join ', ')) }
  foreach ($k in $f.Keys) { $bad = Dto-Wrong $f[$k] $x.$k ($at + '.' + $k); if ($bad) { return $bad } }
}

function Read-Dto([string]$name, [string]$text) {
  # text that is no JSON throws as it is (a file being replaced); another shape or version throws 'dto: ...'
  $x = $text | ConvertFrom-Json
  $bad = if ($DtoV[$name] -and $x.v -ne $DtoV[$name]) { 'v ' + $x.v } else { Dto-Wrong $name $x $name }
  if ($bad) { throw ('dto: ' + $bad) }
  return $x
}

function New-Dto([string]$name, $h) {
  # every field in its order; one left out is null or an empty list, else it is an error
  $f = $Dto[$name]; $o = [ordered]@{}
  foreach ($k in $h.Keys) { if (-not $f.Contains($k)) { throw "dto: $name has no $k" } }
  foreach ($k in $f.Keys) {
    if ($null -ne $h[$k]) { $o[$k] = $h[$k] }
    elseif ($f[$k].EndsWith('|null')) { $o[$k] = $null }
    elseif ($f[$k][0] -eq '[') { $o[$k] = @() }
    else { throw "dto: $name needs $k" }
  }
  return $o
}
