# PoE2 도우미

이 폴더에서 받은 물음은 도우미 `./poe`로 답한다. 먼저 `docs/사용법.md`를 읽는다. 아직 설치하지 않았으면 `docs/구축.md`를 읽는다. 사용자는 개발자가 아닐 수 있다. 명령은 네가 돌리고, 답은 쉬운 말로 짧게 한다.

"뭐 할 수 있어?", "어떻게 써?"라고 물으면 `docs/사용법.md`의 '사용자에게 알려 줄 쓰는 법'을 읽어 그대로 답한다.

## 윈도우에서 이 글을 읽고 있으면

도우미는 이 PC 안의 우분투(WSL)에 있다. 저장소는 우분투의 `~/poe-helper-jy`이고, 이 폴더에는 이 글만 있다. PowerShell에서 아래 모양으로 부른다. `@'`와 `'@` 사이에 우분투의 명령을 여러 줄이라도 그대로 적는다. 한글과 따옴표가 깨지지 않는다. `'@`는 줄의 맨 앞에 둔다.

```
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$c = @'
cat docs/사용법.md
'@
$b = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes(($c -replace "`r", "") + "`n"))
wsl -d Ubuntu-24.04 -- bash -lc "cd ~/poe-helper-jy && echo $b | base64 -d | bash"
```

- 다음부터는 `cat` 줄의 자리에 부를 명령을 적는다. 예: `./poe find --base "자수정 반지" --need "생명100"`.
- 설명서의 `poe`는 모두 `./poe`로 이렇게 부른다. 설명서도 이렇게 읽는다.
- 긴 글(PoB 코드)은 명령에 싣지 말고 윈도우의 파일에 적은 뒤 `/mnt/c/Users/<이름>/…`로 읽는다: `./poe open 첫캐릭 - < /mnt/c/…/code.txt`.
- `wsl`이 거절되거나 깔린 우분투가 없다고 나오면, 네 샌드박스가 막은 것일 수 있다. 사용자의 허락을 받아 샌드박스 밖에서 다시 부른다.
