"""짧은 확인: dto.ps1 일치, 패키지 BOM·구성, reader 길이, 대표 파일 직렬화만 확인한다. pwsh·PIL·게임 PC를 쓰지 않는다.

python -m app.pc.check          확인
python -m app.pc.check write    windows/dto.ps1을 다시 뽑는다"""
from __future__ import annotations

import base64
import json
import os
import shutil
import sys
import tempfile

from app import base, gamedata
from app.base import dto
from app.contracts import ToolStatus
from app.pc import device, link, screen
from app.pc.link import q
from app.pc.shapes import OUT

DTO_PS1 = os.path.join(link.WIN, "dto.ps1")


def check() -> ToolStatus:
    bad: list[str] = []
    with open(DTO_PS1, encoding="utf-8") as f:
        if f.read() != device.dto_ps1():
            bad.append("dto.ps1이 옛것이다: python -m app.pc.check write")
    files, _ = device.package(gamedata.expedition().icons)
    if not all(files[n].startswith(b"\xef\xbb\xbf") for n in device.SCRIPTS):
        bad.append("PowerShell 스크립트에 UTF-8 BOM 누락")
    have = json.loads(files["content-icons.json"])["expedition"]
    if not ({"기폭장치", "체크포인트", "잔존물"} <= set(have)):
        bad.append(f"지도 아이콘 견본 부족: {sorted(have)}")
    if not (set(device.ISLE) <= set(files)):
        bad.append("지도 엔진 파일 누락")
    if b"isle_python" not in files["isle.ps1"] or b"game_process" not in files["helper.ps1"]:
        bad.append("isle.ps1/helper.ps1 설정 연동 누락")
    line = link.reader(GAME=q("PathOfExile_KG"), LOG=q("C:\\" + "x" * 90), LOGOFF="100000000", CLIP=q("C:\\" + "x" * 70), REQ=q("C:\\" + "x" * 70), STASH=q("C:\\" + "x" * 70), PREFILTER=q("x" * 80))
    if len(base64.b64encode((link.PRE + line).encode("utf-16-le"))) >= 8000:
        bad.append("reader.ps1 명령 줄 길이 초과")
    with tempfile.TemporaryDirectory(prefix="poe-pc-check-") as d:
        pc, var = os.path.join(d, "pc"), os.path.join(d, "var")
        old = {k: os.environ.get(k) for k in ("POE_VAR", "POE_PC_DIR")}
        os.environ.update(POE_VAR=var, POE_PC_DIR=pc)
        try:
            screen.show(dto.sample("Verdict"))
            path = os.path.join(pc, "overlay.json")
            if not os.path.exists(path):
                bad.append("overlay.json 미생성")
            else:
                dto.load(OUT["overlay.json"], open(path, encoding="utf-8").read())
        finally:
            for k, v in old.items():
                os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
    return ToolStatus("pc", not bad, "; ".join(bad) or f"dto.ps1 · BOM · 패키지 {len(files)}파일 · reader 길이 · overlay 직렬화 정상", None)


if __name__ == "__main__":
    if sys.argv[1:] == ["write"]:
        base.write(DTO_PS1, device.dto_ps1())
    else:
        r = check()
        print(r.line)
        raise SystemExit(not r.ok)
