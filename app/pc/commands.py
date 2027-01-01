from app import base, pc
from app.base import stdin
from app.base.cmd import Cmd
from app.contracts import OverlayCard
from app.pc import demo

SLOTS = ("guide", "rare", "info")
SWITCH = {"tree": "노드 안내", "judge": "복사 판정", "info": "알림", "stash": "창고 재산", "temple": "사원 배치", "timer": "타격 타이머", "sound": "타이머 소리", "deathcap": "사망 캡처"}


def none(_parser):
    pass


def status_text(s):
    if not s.reachable:
        return f"게임 PC에 닿지 않는다: {s.last_error}"
    return "\n".join([f"게임 {'켜짐' if s.game_on else '꺼짐'}, 깔린 판 {s.installed or '모름'}, 읽은 필터 {s.filter_loaded or '모름'}",
                      "스위치: " + (", ".join(f"{SWITCH.get(k, k)} {'켬' if v else '끔'}" for k, v in s.switches.items()) or "모름"), *([f"마지막 오류: {s.last_error}"] if s.last_error else [])])


def sent(ok):
    return "보냈다" if ok else "보내지 않았다(앞과 같거나 게임 PC에 닿지 않음)"


def say_args(p):
    p.add_argument("slot", choices=list(SLOTS), help="guide는 패시브 화면이 열려 있을 때만 보인다")
    p.add_argument("text", nargs="*", help="한 줄. -면 표준 입력의 줄들, 비우면 그 칸을 지운다")
    p.add_argument("--ttl", type=int, help="초")


def say(a):
    lines = stdin().splitlines() if a.text == ["-"] else [" ".join(a.text)] if a.text else []
    ttl = a.ttl if a.ttl is not None else base.config().overlay_ttl.get(a.slot, 20)
    return pc.show(OverlayCard(a.slot, None, tuple(x for x in lines if x.strip()), (), ttl))


def off(_a):
    ok = pc.close_panel(None)
    for slot in SLOTS:
        ok = pc.show(OverlayCard(slot, None, (), (), 0)) or ok
    return ok


COMMANDS = {
    "pc status": Cmd(none, lambda a: pc.status(), status_text),
    "pc say": Cmd(say_args, say, sent),
    "pc shot": Cmd(lambda p: p.add_argument("tab", nargs="?", default="컨텐츠", help="컨텐츠, 장비, 최근 판정, 재산, 장비 칸(helmet …), 작은 창의 견본 단계(확인 …)"), lambda a: pc.preview(a.tab), str),
    "pc demo": Cmd(lambda p: p.add_argument("stage", choices=list(demo.stages())), lambda a: demo.start(a.stage), sent),
    "pc off": Cmd(none, off, sent),
    "pc treelog": Cmd(lambda p: p.add_argument("--since", type=int, default=30, metavar="분"), lambda a: pc.tree_log(a.since), "\n".join),
    "pc load": Cmd(lambda p: p.add_argument("--sec", type=int, default=20, metavar="초"), lambda a: pc.load(a.sec), "\n".join),
    "pc rollback": Cmd(none, lambda a: pc.rollback(), status_text),
}
