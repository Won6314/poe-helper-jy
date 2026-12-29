"""작은 창의 견본: 대탐험의 단계마다 창이 어떻게 보이나. 진짜 글은 content의 몫이다. run이 demo-로 시작하는 창은 게임 PC가 [시작] 없이도 띄운다."""
from __future__ import annotations
import base64
import io
import time
from dataclasses import replace

from app.base import ToolError
from app.contracts import Panel, PanelButton, PanelChoice, PanelLine, PanelMark, PanelPick, PanelPress
from app.pc import screen

SPOT = ((1012, 640), (1088, 604), (1160, 566), (1236, 536), (1300, 480), (940, 690), (868, 742))
WALL = ((760, 520), (840, 480), (990, 470), (1130, 420), (1330, 400), (1400, 520), (1340, 640), (1180, 720), (900, 790), (790, 700), (760, 520))
EMPTY = Panel("대탐험", (), None, False, (), (), (), (), None)
OK, AGAIN = PanelButton("ok", "맞음", True), PanelButton("again", "다시 읽기", False)


def _mark(kind: str, x=None, y=None, n=None, text=None, color=None, points=(), w=None, h=None, png=None) -> PanelMark:
    return PanelMark(kind, x, y, n, text, color, tuple(points), w, h, png)


def _image() -> PanelMark:
    """투명 그림: 땅은 옅게, 벽은 진하게, 번호 둘레는 완전히 투명하게"""
    from PIL import Image, ImageDraw
    im = Image.new("RGBA", (680, 400))
    g = ImageDraw.Draw(im)
    wall = [(20, 140), (100, 100), (250, 90), (390, 40), (590, 20), (660, 140), (600, 260), (440, 340), (160, 390), (50, 320)]
    g.polygon(wall, fill=(60, 200, 90, 70))
    g.line(wall + wall[:2], fill=(255, 96, 255, 170), width=12, joint="curve")
    for x, y in SPOT:
        g.ellipse((x - 756, y - 396, x - 724, y - 364), fill=(0, 0, 0, 0))
    b = io.BytesIO()
    im.save(b, "PNG", optimize=True)
    return _mark("image", 740, 380, w=im.width, h=im.height, png=base64.b64encode(b.getvalue()).decode())


def stages() -> dict[str, Panel]:
    line = PanelLine
    nums = tuple(_mark("num", x, y, n=i) for i, (x, y) in enumerate(SPOT, 1))
    return {
        "읽기": replace(EMPTY, lines=(line("지도를 읽는 중입니다.", None), line("섬을 한 바퀴 걸어 주세요.", "dim")), progress=40),
        "확인": replace(EMPTY, lines=(line("지도 이거 맞아요?", "strong"), line("아이콘 40개, 벽 닫힘", "dim")),
                      buttons=(OK, AGAIN, PanelButton("edit", "벽 고치기", False), PanelButton("pick", "폭탄 자리 찍기", False), PanelButton("fewer", "폭약 −", False), PanelButton("more", "폭약 +", False)),
                      marks=(_mark("line", points=WALL, color="#5ad1ff"), _mark("dot", 983, 636, color="#ff5040"), _mark("text", 996, 610, text="폭탄"))),
        "찾기": replace(EMPTY, lines=(line("배치를 찾는 중입니다.", None), line("지금 가장 좋은 점수 96점", "good")), busy=True),
        "결과": replace(EMPTY, lines=(line("배치를 고르면 지도에 번호가 뜹니다.", None),), buttons=(PanelButton("again", "다시 찾기", False),),
                      choices=(PanelChoice("1", "108점", "폭약 15개, 잔존물 7", True), PanelChoice("2", "104점", "폭약 15개, 잔존물 5", False), PanelChoice("3", "99점", "폭약 13개, 잔존물 6", False)),
                      marks=(_mark("line", points=((983, 636),) + SPOT[:5], color="#ffe000"), _mark("line", points=((983, 636),) + SPOT[5:], color="#ffe000")) + nums),
        "막힘": replace(EMPTY, lines=(line("막혔습니다: 벽이 닫히지 않아 못 찾습니다.", "bad"),), buttons=(AGAIN,)),
        "벽": replace(EMPTY, lines=(line("분홍으로 칠한 곳이 벽입니다.", "dim"),), buttons=(OK,), marks=nums + (_image(),)),
    }


def stage(name: str) -> Panel:
    all_ = stages()
    if name not in all_:
        raise ToolError("not_found", f"그런 단계가 없다: {name}. 쓸 수 있는 것: {', '.join(all_)}")
    return all_[name]


def start(name: str) -> bool:
    return screen.panel(f"demo-{list(stages()).index(name) if stage(name) else 0}-{int(time.time() * 1000)}", stage(name), None)


def pressed(p: PanelPress) -> None:
    """견본의 단추: 무엇을 받았는지 창에 적는다"""
    if p.op == "end":
        screen.close_panel(p.run)
        return
    got = stage(list(stages())[int(p.run.split("-")[1])])
    said = " ".join(str(v) for v in (p.button, p.x, p.y, "취소" if p.cancel else None) if v is not None)
    pick = PanelPick("bomb", "지도에서 폭탄 자리를 눌러 주세요.") if p.button == "pick" else None
    screen.panel(p.run, replace(got, lines=got.lines + (PanelLine("받은 버튼: " + said, "good"),), pick=pick), p.id)
