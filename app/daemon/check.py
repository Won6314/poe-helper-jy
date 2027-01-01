"""저장된 로그와 복사 글을 넣어 판정, 제작 길, 유니크 숨기기, 창, 때마다 하는 일까지 이어지나. 모듈을 하나씩 고장 내도 나머지가 도나.

게임 PC에는 아무것도 보내지 않는다. python -m app.daemon.check [진짜로 부를 모듈 …]"""
from __future__ import annotations

import base64
import dataclasses
import json
import os
import pathlib
import shutil
import signal
import sys
import tempfile
import time
from unittest import mock

from app import base
from app import contracts as C

from .fakes import Fakes, blank, clip_text
from .judging import Judging

TEMPLES = ("seen-temple.png", "held-temple.png", "hidden-temple.png")      # 다 보이는 콘솔, 카드를 집은 채, 가려진 판
LOG = pathlib.Path(__file__).parent.parent / "live/sample-log.txt"
UNIQUE = "고유/목걸이"
E2E = LOG.parent.parent / "samples/e2e"
ENV = ("POE_VAR", "POE_MARKET", "POE_SETTINGS", "POE_PC_DIR")

# 끝까지 갔다는 표시 → 이것이 되려면 있어야 하는 모듈
NEED = {
    "판정": {"judge"}, "제작 길": {"judge"}, "낄 때의 길": {"judge"},"유니크 숨김 알림": {"gamedata", "filter"}, "필터 깔기": {"gamedata", "filter"},
    "장비": {"character"}, "다음에 찍을 것": {"character", "tree"}, "트리 표시": {"character", "tree"}, "칸 카드": {"character", "craft"},
    "사망": {"live"}, "사망 화면": {"live"}, "사망 캡처 설정": {"live"}, "룬 값": {"ninja", "content"}, "작은 창": {"content"}, "막힌 창": set(),
    "다시 재기": {"value"}, "판 것": {"ledger"}, "필터 새 판": {"filter"}, "지우기 pc": set(), "다시 보내기": set(),
    "창고 재산": {"wealth"}, "막힌 창고": set(), "새 시세의 재산": {"ninja", "wealth"}, "창고 검색식": {"wiki"},
    "사원 표시": {"content"}, "막힌 사원": set(),
    "제작 데우기": {"character", "value", "craft"}, "폭약 자리": {"content"}, "막힌 폭약 자리": set(),
}

CALLS = {"judge.craft", "pc.temple", "filter.install", "filter.hide_all", "tree.next", "tree.marks", "craft.slot_card", "live.note_death", "pc.fetch_deaths", "value.retrain", "ledger.sync_sales", "judge.clean", "content.step", "wealth.total"}


def log_messages(days_ago: int = 0) -> list[C.PcMessage]:
    """저장된 로그의 때를 지금으로 옮긴 것. 사망, 레벨업, 지역이 들어 있다."""
    now, out, o = time.strftime("%Y/%m/%d %H:%M:%S", time.gmtime(time.time() + 9 * 3600 + 1 - days_ago * 86400)), [], 0
    for line in LOG.read_text().replace("sample_warrior", base.config().character).splitlines():
        o += len(line.encode()) + 1
        out.append(blank(C.PcMessage, f="log", o=o, t=now + line[19:]))
    return out


def copied(kind: str) -> C.PcMessage:
    return blank(C.PcMessage, f="clip", ts=base.now(), t=clip_text(kind))


def stash(name: str) -> C.PcMessage:
    return blank(C.PcMessage, f="stash", ts=base.now(), t=name)


def press(op: str, no: str) -> C.PanelPress:
    return blank(C.PanelPress, content="expedition", run="1", id=no, op=op)


def got(f: Fakes) -> set[str]:
    kinds = {type(x).__name__ for x in f.sent}
    text = " ".join(line for x in f.sent if isinstance(x, C.OverlayCard) for line in x.lines)
    panels = [x[0] for x in f.sent if isinstance(x, tuple) and x[0]]
    seen = {"판정": "Verdict" in kinds, "제작 길": any(isinstance(x, C.Verdict) and not any("푸는 중" in line for line in x.lines) for x in f.sent),
            "낄 때의 길": any(isinstance(x, C.Verdict) and "낄 때: +4%" in x.lines for x in f.sent) or "judge" in f.real and "judge.worn" in f.did,
            "유니크 숨김 알림": "담청색 목걸이 숨김(닌자 기준 최고 1 ex)" in text, "필터 깔기": "filter.install" in f.did, "장비": "CharacterSummary" in kinds,
            "다음에 찍을 것": "NextSteps" in kinds, "트리 표시": "TreeMarks" in kinds, "칸 카드": "SlotCard" in kinds, "사망": any(isinstance(x, C.Death) and not x.done for x in f.sent), "사망 화면": any(isinstance(x, C.Death) and x.done for x in f.sent),
            "사망 캡처 설정": "DeathcapConfig" in kinds, "룬 값": "RunePrices" in kinds,
            "작은 창": any(p.title == "대탐험" for p in panels), "막힌 창": f.broken != "content" or any("막혔습니다" in line.text for p in panels for line in p.lines),
            "다시 재기": "value.retrain" in f.did, "판 것": "ledger.sync_sales" in f.did and f.broken != "ledger", "필터 새 판": "NeverSink 새 판" in text or "filter" in f.real and "filter.news" in f.did,
            "지우기 pc": "pc.clean" in f.did, "다시 보내기": "pc.resend" in f.did, "제작 데우기": "craft.solve" in f.did,
            "창고 재산": "오브 12 div" in text and any(isinstance(x, C.Wealth) and x.div == 12 for x in f.sent), "막힌 창고": ("재산 못 셈" if f.broken == "wealth" else "모르는 탭이거나") in text,
            "새 시세의 재산": any(isinstance(x, C.Wealth) and x.div != 12 for x in f.sent), "창고 검색식": "WikiTopic" in kinds,
            "사원 표시": f.temples.get(TEMPLES[0], (None,))[0] is not None and len(f.temples) == len(TEMPLES),
            "막힌 사원": f.broken != "content" or len(f.temples) == len(TEMPLES) and all(view is None and say for view, say in f.temples.values()),
            "폭약 자리": any(isinstance(x, C.IslePlans) and x.done == 100 and x.plans for x in f.sent),
            "막힌 폭약 자리": f.broken != "content" or any(isinstance(x, C.IslePlans) and x.error for x in f.sent)}
    return {k for k, v in seen.items() if v}


def ask(cmd: str, args: dict) -> dict:
    with base.host.connect(base.var("daemon.sock"), 60) as s:
        s.sendall((base.dto.dump({"cmd": cmd, "args": args, "env": {}}) + "\n").encode())
        return json.loads(s.makefile(encoding="utf-8").readline())


def saved(var: str) -> None:
    """순서표는 견본의 목표만 e2e의 캐릭터로 바꾼다."""
    base.write(os.path.join(var, "tree/plan.json"), base.dto.dump(dataclasses.replace(base.dto.sample("TreePlan"), goal="시험-친구", via={})))


def play(real=(), broken: str | None = None, wait_s: float = 12, texts: tuple[str, ...] = (), then=None) -> tuple[Fakes, list[str]]:
    """한 번 돌리고 (가짜, 안 된 것). texts를 주면 그 복사 글들만 넣고, 다 끝나면 then(f, d)을 부른다."""
    talk = [blank(C.PcMessage, f="clip", ts=base.now(), t=t) for t in texts] if texts or then else [blank(C.PcMessage, f="hello"), blank(C.PcMessage, f="beat", game=True), *log_messages(), copied(UNIQUE),
            press("start", "a"), press("press", "b"), blank(C.PcMessage, f="isle", isle=base.dto.sample("IsleAsk")), stash("orbs"), stash("other"), *map(stash, TEMPLES)]
    want = set() if texts or then else {k for k, need in NEED.items() if broken not in need}
    old = {k: os.environ.get(k) for k in ENV}
    with tempfile.TemporaryDirectory(prefix="poe-daemon-", ignore_cleanup_errors=base.host.WINDOWS) as var, Fakes(talk, real, broken) as f:
        if real:                                      # 진짜 모듈이 읽을 자료: 모두가 함께 쓰는 e2e 견본
            shutil.copytree(E2E / "var", var, dirs_exist_ok=True)
            mine = base.dto.load(C.CharacterFile, (E2E / "var/characters/시험-92.json").read_text())
            base.write(os.path.join(var, "characters", "지금.json"), base.dto.dump(dataclasses.replace(mine, name="지금")))
            shutil.copytree(E2E / "settings", os.path.join(var, "settings"))
            shutil.copytree(base.var("filter"), os.path.join(var, "filter"))
            shutil.copy(base.settings("config.json"), os.path.join(var, "settings"))
            os.environ["POE_SETTINGS"] = os.path.join(var, "settings")
            saved(var)
            if then and os.path.exists(base.var("listings.db")):      # 제작 길의 값 모델은 창고의 매물에서 나온다
                shutil.copy(base.var("listings.db"), var)
        os.environ.update(POE_VAR=var, POE_MARKET="saved", POE_PC_DIR=os.path.join(var, "pc"))       # 거래소에 묻지 않고, 새 프로세스가 보내는 것도 이 폴더로 간다
        try:
            from . import chores, core, sock
            f._put(base, "is_copy", lambda: False)      # 보내기를 켠 데몬으로 본다. 보내는 곳이 가짜라 게임 PC에 가지 않는다
            d = core.Daemon()
            f._put(chores, "NODE_QUIET_SEC", 0.2)
            server = sock.Server(d)
            server.start()
            d.start()
            d.read()
            end = time.time() + wait_s
            while time.time() < end and (not want <= got(f) or "craft" in real and d.chores.busy()):      # 진짜 카드는 칸마다 다 본다
                time.sleep(0.1)
            if texts:
                settle(d, wait_s)
            if then:
                then(f, d)
            bad = [f"{k} 안 됨" for k in NEED if broken != "pc" and k in want - got(f)]
            if broken is None and not (texts or then):
                bad += more(f, d)
            d.take(press("end", "z"))
            d.chores.stop()
            if real:
                f.logs = base.logs(10)
            server.stop()
        finally:
            for k, v in old.items():
                os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
    return f, bad


def silent() -> list[str]:
    """--no-send: pc를 진짜로 두고 게임 PC로 나가는 선만 막아, 판정은 되고 나가는 것은 하나도 없나. 바깥에서 저절로 받는 것도 없나."""
    from . import core, judging
    from app.pc.shapes import ClipLine, PcRequest, StashLine
    raw = base.dto.dump
    ask = lambda kind, **kw: {"f": "req", "o": 1, "t": raw(blank(PcRequest, id=kind, ts=base.now(), kind=kind, **kw))}
    talk = [{"hello": 1}, {"hb": 1, "g": 1}, *({"f": "log", "o": m.o, "t": m.t} for m in log_messages()),
            {"f": "clip", "o": 1, "t": raw(ClipLine(base.now(), clip_text(UNIQUE)))},
            ask("content", press=press("start", "a")), ask("advisor_run"), ask("isle", ask=base.dto.sample("IsleAsk")), {"f": "stash", "o": 1, "t": raw(StashLine(base.now(), "20261229-231600-123.png"))}, lambda f: time.sleep(4)]       # advisor_run은 12-29 전에 깔린 창의 없앤 단추다. 읽기가 멈추지 않아야 한다. 창은 이어진 채로 2초를 모았다가 보낸다
    old = {k: os.environ.get(k) for k in ENV}
    with tempfile.TemporaryDirectory(prefix="poe-daemon-", ignore_cleanup_errors=base.host.WINDOWS) as var, Fakes(talk, wire=True) as f:
        os.environ.update(POE_VAR=var, POE_MARKET="saved")
        os.environ.pop("POE_PC_DIR", None)
        f._put(judging, "BESIDE_SEC", 0.1)
        try:
            d = core.Daemon(send=False)
            d.start()
            d.read()
            settle(d, 5)
            d.chores.stop()
            kept = os.listdir(os.environ["POE_PC_DIR"]) if os.path.isdir(os.environ["POE_PC_DIR"]) else []
        finally:
            for k, v in old.items():
                os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
    outside = [x for x in f.did if x in ("character.refresh", "ledger.sync_sales") or x.startswith("filter.")]
    bad = [f"게임 PC로 나간 것 {len(f.out)}번"] if f.out else []
    bad += [f"바깥에서 받은 것 {outside}"] if outside else []
    bad += [] if {"judge.judge", "judge.craft", "judge.worn"} <= set(f.did) else [f"판정을 안 함: {sorted(set(f.did))}"]
    bad += [] if "market.json" in kept else ["pc가 스스로 보내는 때를 못 만들었다"]      # 구멍이던 것. 폴더에 쓰였어야 막은 것을 본 것이다
    return [f"--no-send: {x}" for x in bad]


def wealth(real: bool = False) -> list[str]:
    """창고 화면 한 줄이 게임 PC에서 와서 카드와 [재산] 탭의 파일이 되나. pc는 진짜이고 게임 PC로 나가는 선만 가짜다. real이면 진짜 wealth로 견본을 읽고, 간 것을 찍는다"""
    from . import core, stash as part
    from app.pc.shapes import OverlayFile, StashLine, WealthView
    orbs, other = "20261229-231600-123.png", "20261229-231700-123.png"
    line = lambda name: {"f": "stash", "o": 1, "t": base.dto.dump(StashLine(base.now(), name))}
    old = {k: os.environ.get(k) for k in ENV}
    texts = []

    def wait(f):
        began = time.time()
        end = began + (part.TAKE_SEC if real else 10)
        d.inbox.join()
        while time.time() < end and (d.stash.line.busy() or not d.stash.line.q.empty()):
            time.sleep(0.05)
        texts.append(read("overlay.json"))
        if real:
            print(f"그림 한 장에 {time.time() - began:.1f}초")
    with tempfile.TemporaryDirectory(prefix="poe-daemon-", ignore_cleanup_errors=base.host.WINDOWS) as var, Fakes([{"hello": 1}, {"hb": 1, "g": 1}, line("../x.png"), line(orbs), wait, *([line(orbs), wait] if real else []), line(other), wait], real=("wealth",) if real else (), wire=True) as f:
        read = lambda name: pathlib.Path(var, "pc", name).read_text()
        f.files = {orbs: (E2E.parent / "stash/오브-1920.png").read_bytes() if real else b"png", other: (E2E.parent / "e2e/shot-01.png").read_bytes() if real else b"x"}
        f.wealth_take = (lambda take: lambda path, at: take(path, at) if pathlib.Path(path).read_bytes() == b"png" else take(os.devnull, at))(f.wealth_take)
        if real:
            shutil.copytree(base.var("ninja"), os.path.join(var, "ninja"))
        os.environ.update(POE_VAR=var, POE_MARKET="saved", POE_PC_DIR=os.path.join(var, "pc"))
        try:
            f._put(base, "is_copy", lambda: False)
            d = core.Daemon()
            d.start()
            d.read()
            d.chores.stop()
            time.sleep(0.3)
            left = os.listdir(os.path.join(var, "screen/stash"))
            view = base.dto.load(WealthView, read("wealth.json")) if "wealth.json" in os.listdir(os.path.join(var, "pc")) else None
        finally:
            for k, v in old.items():
                os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
    cards = [base.dto.load(OverlayFile, x).slots["rare"] for x in texts]
    if real:
        print(*(f"카드: {c.title} {c.lines} {[(t.k, t.v, t.sub) for t in c.tiles]}" for c in cards), sep="\n")
        print(*view.tiles, *view.tabs, *view.rows[:12], *view.days, sep="\n")
    bad = [] if view and view.tabs and view.rows and (real or view.tiles[0].v == "12.0 div") else [f"창의 재산: {view}"]
    bad += [] if cards[0].lines and (real or cards[0].lines == ("오브 12 div",)) and cards[-1].lines == ("창고: 아직 모르는 탭이거나 많이 가려졌음",) else [f"화면의 카드: {[c.lines for c in cards]}"]
    bad += [f"서버에 남은 창고 화면: {left}"] if left else []
    told = [base64.b64decode(x.split()[-1]).decode("utf-16-le") for x in f.told]
    bad += [] if all(any("Remove-Item" in x and n in x for x in told) for n in (orbs, other)) else ["게임 PC의 그림을 안 지움"]
    return [f"창고 재산: {x}" for x in bad]


def searches(tell: bool = False) -> list[str]:
    """위키의 검색식이 창의 파일까지 글자 그대로 가나. 그대로면 안 보내고, 고치면 보내고, 주제나 위키가 없으면 조용히 비나. 위키는 베낀 것이고, tell이면 간 것을 찍는다"""
    from . import core
    from .searches import TOPIC
    from app.pc.shapes import StashSearches
    from app.wiki import book
    from app.wiki import core as wiki
    bad, real = [], book.folder()
    fact = lambda name, value: C.WikiFact(name, value, None, "미확인", "확인용", None, None)
    with tempfile.TemporaryDirectory(prefix="poe-daemon-", ignore_cleanup_errors=base.host.WINDOWS) as var, Fakes([], real=("wiki",), wire=True) as f:
        path, home = pathlib.Path(var, "pc", "searches.json"), pathlib.Path(var, "wiki")
        home.mkdir()
        for name in ("wiki.json", "my-build.json"):
            if os.path.exists(os.path.join(real, name)):
                shutil.copy(os.path.join(real, name), home)
        with mock.patch.dict(os.environ, {"POE_VAR": var, "POE_MARKET": "saved", "POE_PC_DIR": str(path.parent), "POE_WIKI": str(home)}):
            f._put(base, "is_copy", lambda: False)
            job = next(c for c in core.Daemon().chores.clock if c.what == "창고 검색식")

            def sent() -> dict[str, str] | None:
                path.unlink(missing_ok=True)
                job.fn()
                return {r.name: r.text for r in base.dto.load(StashSearches, path.read_text("utf-8")).rows} if path.exists() else None
            if TOPIC not in [t.title for t in wiki.tree()]:
                wiki.add(TOPIC, None, "확인용", game=True)
            wiki.put_fact(TOPIC, fact("확인용 설명", '확인용 "가|나"'))
            wiki.put_fact(TOPIC, fact("확인용 식", '"가|나" "다 [67]"'))
            hope = {x.name: x.value for x in wiki.show(TOPIC).facts if x.value.startswith('"') and x.value.endswith('"')}
            steps = [("처음", sent(), hope), ("그대로", sent(), None)]
            if tell:
                print(*(f"{k}: {v}" for k, v in (steps[0][1] or {}).items()), sep="\n")
            wiki.put_fact(TOPIC, fact("확인용 식", '"라"'))
            steps.append(("고침", sent(), {**hope, "확인용 식": '"라"'}))
            (home / "my-build.json").unlink(missing_ok=True)
            base.write(str(home / "wiki.json"), '{"nodes": []}')
            steps += [("주제가 없음", sent(), {}), ("주제가 없는 그대로", sent(), None)]
            (home / "wiki.json").unlink()
            steps.append(("위키가 없음", sent(), None))
            bad += [f"{k}: {got}, 바란 것 {want}" for k, got, want in steps if got != want]
            bad += [f"기록에 남은 오류: {r}" for r in base.logs(10) if r["what"] in ("실패", "send_failed")]
    return [f"창고 검색식: {x}" for x in bad]


def behind(times: int = 20) -> list[str]:
    """갓 깔아 게임 로그를 처음부터 읽는 동안 복사한 것: 로그를 다 읽기 전에 판정하고, 로그는 빠짐없이 차례대로 읽나. 끼울지의 기준이 없는 세팅은 칸마다 묻지 않고(다시 재는 계기가 겹치면 두 번까지) 카드를 안 만드나"""
    from app import live
    from . import core
    one, seen = log_messages(0 if times == 20 else 5), {}
    size = one[-1].o
    logs = [dataclasses.replace(m, o=m.o + i * size) for i in range(times) for m in one]
    old = {k: os.environ.get(k) for k in ENV}

    def judged(clip, **_):
        seen["o"], seen["sec"] = live.state().log_offset, time.time() - seen["at"]
        return blank(C.Verdict)

    def unset(*_):
        raise base.ToolError("not_set", "기준이 없다")
    talk = [blank(C.PcMessage, f="hello"), blank(C.PcMessage, f="beat", game=True), *logs, lambda f: seen.update(at=time.time()), copied("희귀/반지")]
    with tempfile.TemporaryDirectory(prefix="poe-daemon-", ignore_cleanup_errors=base.host.WINDOWS) as var, Fakes(talk) as f:
        os.environ.update(POE_VAR=var, POE_MARKET="saved", POE_PC_DIR=os.path.join(var, "pc"))
        f.judge_judge, f.character_weights = judged, unset
        try:
            f._put(base, "is_copy", lambda: False)
            d = core.Daemon()
            d.start()
            began = time.time()
            d.read()
            seen["all"] = time.time() - began
            settle(d, 5)
            end = time.time() + 10
            while time.time() < end and "character.weights" not in f.did:
                time.sleep(0.1)
            time.sleep(0.3)
            d.chores.stop()
            s, n = live.state(), len(live.events(6 * 1440, ("death",)))
            said = [r for r in base.logs(10, "daemon") if "옵션 점수" in str(r.get("job") or r["what"]) or "카드" in str(r.get("job"))]
        finally:
            for k, v in old.items():
                os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
    if times != 20:
        print(f"밀린 로그 {len(logs)}줄을 {seen['all']:.1f}초에 읽음. 복사는 {seen.get('sec', -1):.2f}초 뒤, {seen.get('o', 0) * 100 // logs[-1].o}% 읽었을 때 판정")
    bad = [] if seen.get("o", logs[-1].o) < logs[-1].o else [f"복사가 밀린 로그를 다 기다렸다: {seen}"]
    bad += [] if (s.log_offset, s.area, n) == (logs[-1].o, "운하 은신처", 5 * times) else [f"밀린 로그를 빠뜨렸다: {s.log_offset}/{logs[-1].o}, {s.area}, 사망 {n}"]
    bad += [] if {r["what"] for r in said} == {"옵션 점수 안 잼"} and len(said) <= 2 and "craft.slot_card" not in f.did else [f"기준이 없는 세팅: {said}"]
    return [f"밀린 로그: {x}" for x in bad]


def moving(f: Fakes, d) -> list[str]:
    """섬 밖에서 켠 창은 다른 섬 밖을 거쳐 섬에 들어가도 이어지고, 섬을 나가면 닫힌다. 같은 창은 다시 보내지 않는다."""
    def enter(area: str, seed: int) -> None:
        now = time.strftime("%Y/%m/%d %H:%M:%S", time.gmtime(time.time() + 9 * 3600 + 1))
        for i, line in enumerate((f'2caa05ff [DEBUG Client 1] Generating level 80 area "{area}" with seed {seed}', f"775ae813 [INFO Client 1] [SCENE] Set Source [{area}]")):
            d.take(blank(C.PcMessage, f="log", o=10 ** 9 + seed * 10 + i, t=f"{now} 1 {line}"))
            d.window.line.put("틈", d.window._tick)       # 2초마다의 틈이 지역 바뀜보다 먼저 새 지역을 본 때
        time.sleep(0.4)
    d.take(press("start", "m"))
    time.sleep(0.4)
    sent, closed = f.did.count("pc.panel"), f.did.count("pc.close_panel")
    enter("HideoutFelled", 76)
    waiting = d.window.open is not None and f.did.count("pc.panel") == sent
    enter("ExpeditionLogBook_Basin", 77)
    kept = d.window.open is not None and f.did.count("pc.panel") == sent + 1 and f.did.count("pc.close_panel") == closed
    enter("HideoutCanal", 78)
    left = d.window.open is None and f.did.count("pc.close_panel") == closed + 1
    return [] if waiting and kept and left else [f"지역이 바뀔 때의 작은 창: 기다림 {waiting}, 이어짐 {kept}, 닫힘 {left}"]


def wearing(f: Fakes, d) -> list[str]:
    """낄 때의 길: 소켓은 그것까지 기다린다. 못 재면 앞의 판정이 남고, 새 복사가 오면 끝난다."""
    bad = []
    a = ask("judge", {"clip": C.Clip("1" * 16, base.now(), clip_text("희귀/반지"), "llm"), "craft": True})
    if "낄 때: +4%" not in a.get("ok", {}).get("lines", ()):
        bad.append(f"소켓이 낄 때의 길을 안 기다림: {str(a)[:200]}")
    lines = lambda n: [x.lines for x in f.sent[n:] if isinstance(x, C.Verdict)]
    n, f.no_worn = len(f.sent), True
    d.take(copied("희귀/반지"))
    settle(d, 5)
    if lines(n) != [("팔기 9 ex", "제작: 푸는 중"), ("팔기 9 ex", "제작: 다 풂")]:
        bad.append(f"낄 때의 길을 못 쟀을 때의 화면: {lines(n)}")
    n, f.no_worn, f.worn_sec = len(f.sent), False, 30
    d.take(copied("희귀/반지"))
    end = time.time() + 5
    while time.time() < end and len(lines(n)) < 2:
        time.sleep(0.05)
    time.sleep(0.3)
    job, f.worn_sec = f.jobs[-1], 0.2
    d.take(copied("희귀/장갑"))
    if not job.killed:
        bad.append("새 복사가 앞의 낄 때의 길을 끝내지 않음")
    settle(d, 5)
    return bad


def more(f: Fakes, d) -> list[str]:
    """다 도는 데몬에 더 해 보는 것: 소켓, 앞 풀이 끝내기, 늦은 풀이, 밀림."""
    from . import judging
    bad = []
    clip = C.Clip("0" * 16, base.now(), clip_text("희귀/반지"), "llm")
    file_level = next((x.level for x in f.sent if isinstance(x, C.CharacterSummary)), None)
    levels = [x.level for x in f.sent if isinstance(x, C.Death)]
    if file_level is None or any((x or 0) < file_level for x in levels):       # 로그의 레벨은 46까지다
        bad.append(f"캐릭터 파일의 레벨({file_level})을 안 넘김: {levels}")
    n = len([x for x in f.sent if isinstance(x, C.Verdict)])
    a = ask("judge", {"clip": clip, "craft": False})
    if a.get("ok", {}).get("clip_id") != clip.id or n != len([x for x in f.sent if isinstance(x, C.Verdict)]):
        bad.append(f"소켓의 판정: {str(a)[:200]}")
    if "lines" not in ask("health", {}).get("ok", {}) or "error" not in ask("shell", {}):
        bad.append("소켓의 상태")
    bad += moving(f, d)
    if "content" not in f.real and [f.temples[n] for n in TEMPLES[1:]] != [(None, None), (None, "사원: 판이 가려졌다")]:
        bad.append(f"집은 채이거나 가려진 사원: {f.temples}")
    if left := os.listdir(base.var("screen", "stash")):
        bad.append(f"서버에 남은 그림: {left}")
    if "judge" in f.real:
        return bad
    n = f.did.count("filter.install")
    d.take(copied(UNIQUE))
    time.sleep(0.5)
    if f.did.count("filter.install") != n or not any(isinstance(x, C.OverlayCard) and x.lines == ("담청색 목걸이 이미 숨김 · 필터 다시 불러오기",) for x in f.sent):
        bad.append("이미 숨긴 베이스를 다시 복사했을 때")
    bad += wearing(f, d)
    f.craft_sec = 30
    d.take(copied("희귀/반지"))
    time.sleep(0.5)
    first = f.jobs[-1]
    d.take(copied("희귀/장갑"))
    if not first.killed:
        bad.append("새 복사가 앞의 제작 풀이를 끝내지 않음")
    time.sleep(0.5)
    keep, judging.CRAFT_SEC = judging.CRAFT_SEC, -10       # 기다릴 시간이 없게
    d.take(copied("희귀/투구"))
    time.sleep(0.8)
    judging.CRAFT_SEC = keep
    if not any(isinstance(x, C.Verdict) and f"제작: {judging.LATE}" in x.lines for x in f.sent):
        bad.append("늦은 풀이를 말하지 않음")
    slow, f.judge_judge = f.judge_judge, lambda clip, **k: (time.sleep(0.3), blank(C.Verdict))[1]
    for _ in range(8):
        d.take(copied("희귀/장갑"))
    time.sleep(0.5)
    f.judge_judge = slow
    if not any(isinstance(x, C.OverlayCard) and "밀림" in x.lines[0] for x in f.sent):
        bad.append("밀림을 말하지 않음")
    d.judging.stop_craft()
    return bad


def cut() -> list[str]:
    """데몬이 꺼지면서 끊긴 판정: 화면에 말하지 않고, 다시 켜지면 이어서 한다. 틀린 판정은 말하고 다시 하지 않는다"""
    bad, clip = [], base.dto.sample("Clip")
    with tempfile.TemporaryDirectory(prefix="poe-daemon-", ignore_cleanup_errors=base.host.WINDOWS) as var, mock.patch.dict(os.environ, {"POE_VAR": var}):
        for e, said, left in ((base.Stopped("busy", "끊음"), 0, [clip]), (base.ToolError("bug", "틀림"), 1, [])):
            shown, again = [], []
            j = Judging(shown.append, lambda: True, lambda *a: None)
            with mock.patch.object(base, "fresh", side_effect=e):
                try:
                    j._judge(clip, 1)
                except base.ToolError:
                    pass
            new = Judging(shown.append, lambda: True, lambda *a: None)
            new.copied = again.append
            new.resume()
            new.resume()
            if len(shown) != said or again != left:
                bad.append(f"끊긴 판정({e.say}): 화면에 {len(shown)}번, 다시 {len(again)}번")
        if base.host.WINDOWS:            # 데몬을 꺼도 띄운 것이 함께 끊기지 않는다
            return bad
        job = base.spawn("setting", "names")
        os.kill(job._p.pid, signal.SIGTERM)
        try:
            job.result(20)
        except base.Stopped:
            pass
        except base.ToolError as x:
            bad.append(f"끊긴 프로세스를 못 알아봄: {x.say}")
    return bad


def check() -> C.ToolStatus:
    bad = play()[1] + silent() + wealth() + searches() + behind()
    broken = sorted({m for need in NEED.values() for m in need})
    lost = CALLS - set(play(broken="pc", wait_s=5)[0].did)       # 보내기가 다 실패해도 부르는 일은 이어진다
    bad += [f"pc 고장: {x}를 안 부름" for x in sorted(lost)]
    bad += cut()
    for m in broken:
        bad += [f"{m} 고장: {x}" for x in play(broken=m)[1]]
    return C.ToolStatus("daemon", not bad, "; ".join(bad) or f"로그와 복사 글이 판정, 제작, 숨기기, 창까지 이어지고 모듈 {len(broken) + 1}개를 하나씩 고장 내도 나머지가 돈다", None)


def brief(x) -> str:
    match x:
        case C.CharacterSummary():
            return f"캐릭터 요약: 레벨 {x.level}, 칸 {len(x.gear)}개, " + ", ".join(f"{ko} {x.now.values[k]:,.0f}" for k, ko in x.rows[:4] if k in x.now.values) + f", 주의 {x.warnings}, 오류 {x.now.err}"
        case C.RunePrices():
            return f"룬 값: {len(x.rows)}줄, 값 모름 {sum(r.each_ex is None for r in x.rows)}줄, 1 디바인 {x.divine_ex} ex"
        case C.NextSteps():
            return f"다음에 찍을 것: 남은 포인트 {x.passive_left}, {x.done}/{x.total}, {x.why_none}"
        case C.TreeMarks():
            return f"트리 표시: 노드 {len(x.nodes_x)}개, 표시 {x.counts}"
        case C.Death():
            return f"사망: {x.area}({x.area_level}), 레벨 {x.level}, 잰 값 {'있음' if x.now else '없음'}, {x.why}"
    return ""


def settle(d, wait_s: float) -> None:
    """복사한 것의 줄 셋이 다 빌 때까지."""
    end = time.time() + wait_s
    while time.time() < end and any(line.busy() for line in d.judging.lines()):
        time.sleep(0.05)


def crafting(scores: bool) -> None:
    """복사 → 판정 → 제작 길을 진짜 모듈로. 거래소는 저장된 답이다. 끝으로 푸는 도중에 새로 복사한다. scores면 먼저 게임이 켜진 때의 일을 다 하게 둔다."""
    crafts = sorted(p.stem for p in (E2E / "items").glob("craft-*.txt"))       # 제작 길이 나오는 견본
    text = {n: (E2E / f"items/{n}.txt").read_text() for n in ("gloves", "ruby-ring", "amulet", "normal-belt", "shield", *crafts)}

    def until(f, d, what: str):
        """judge의 그 함수가 도는 때를 잡는다. 못 잡으면 None."""
        n, end = f.did.count(what), time.time() + 60
        while time.time() < end:
            if f.did.count(what) > n and d.judging.job is not None:
                time.sleep(0.2)
                return d.judging.job
            time.sleep(0.01)

    def show(f, since: float, first: int) -> None:
        for at, v in zip(f.sent_at[first:], f.sent[first:]):
            if isinstance(v, C.Verdict):
                p = v.craft
                print(f"  {at - since:.1f}초 {v.title}", *v.lines, *(f"타일 아래: {x}" for x in v.extra), *(f"빠짐 {k}: {why[:160]}" for k, why in v.missing.items()), sep="\n    ")
                if p:
                    for w in p.wear:
                        print(f"    낄 때: {', '.join(m[1] for s in w.steps for m in s.materials)} → +{w.wear_pct:.1f}%, 재료 {w.cost_ex:.0f} ex, 얻는 줄 {[g for s in w.steps for g in s.gain]}")
                    print(f"    옵션 점수 {p.inputs.get('weights')}, 풀이 {p.state}, 길 {len(p.paths)} · 추정 {len(p.guessed)} · 낄 때 {len(p.wear)}, 카드 {len(v.card)}줄, {(p.why or '')[:160]}")

    def then(f, d) -> None:
        if scores:                 # 데몬이 게임이 켜진 것을 보고 스스로 재고, 데우고, 점수를 매기게 둔다
            began = time.time()
            d.take(blank(C.PcMessage, f="hello"))
            while time.time() < began + 200:
                d.take(blank(C.PcMessage, f="beat", game=True))       # 신호가 60초 없으면 끊긴 것이 된다
                time.sleep(2)
                warm = [r for r in base.logs(10, "daemon") if r["what"].startswith("제작")]
                if "ring1" in [x.slot for x in f.sent if isinstance(x, C.SlotCard)] and "gloves" in [x.slot for x in f.sent if isinstance(x, C.SlotCard)] and warm and not d.chores.busy():
                    break
            print(f"켠 뒤 {time.time() - began:.0f}초에 점수와 카드까지 끝남. 카드 {len([x for x in f.sent if isinstance(x, C.SlotCard)])}개,", warm)
        from . import judging
        n, keep, judging.CRAFT_SEC = len(f.sent), judging.CRAFT_SEC, -10       # 답을 기다릴 시간이 없게
        d.take(blank(C.PcMessage, f="clip", ts=base.now(), t=text["amulet"]))
        settle(d, 90)
        judging.CRAFT_SEC = keep
        late = [x for x in f.sent[n:] if isinstance(x, C.Verdict)][-1]
        print("답을 못 받았을 때:", late.lines[-1], [t for t in late.tiles if t.k == "제작"])
        for what, name in (("judge.craft", "shield"), ("judge.worn", crafts[-1])):      # 처음 푸는 것이라야 도는 때가 있다
            d.take(blank(C.PcMessage, f="clip", ts=base.now(), t=text[name]))
            job = until(f, d, what)
            if job is None or job.done():
                print(f"{what}: 도는 때를 못 잡음")
                continue
            n = len(f.sent)
            d.take(blank(C.PcMessage, f="clip", ts=base.now(), t=text["normal-belt"]))
            left = len(base.jobs._of(job.id))
            settle(d, 90)
            late = [x.title for x in f.sent[n:] if isinstance(x, C.Verdict) and "허리띠" not in x.title]
            print(f"{what} 도중에 새로 복사: 앞 풀이 끝남 {job.done()}, 남은 프로세스 {left}개, 뒤늦게 온 앞 판정 {late or '없음'}")
        for name in (*crafts, "gloves", "ruby-ring", "amulet", "normal-belt"):
            first, since = len(f.sent), time.time()
            d.take(blank(C.PcMessage, f="clip", ts=base.now(), t=text[name]))
            settle(d, 90)
            show(f, since, first)
    f, _ = play(real=("judge", "craft", "gamedata", "value", "character", "ninja", "market", "tree", "setting", "engine"), wait_s=90, then=then)
    print("실패:", [(r.get("job") or r.get("part") or r.get("where"), str(r.get("error") or r.get("trace"))[-300:]) for r in f.logs if r["what"] in ("실패", "error", "bug") and r.get("job") != "다시 재기"] or "없음", "(다시 재기는 뺌: 견본에 매물이 적다)")


def hiding() -> None:
    """유니크 숨기기를 진짜 gamedata, filter, ninja로. 값은 견본의 닌자 시세이고 깔기만 가짜다. 싼 베이스(오래된 수갑) 앞뒤로 루비 반지."""
    cheap = "아이템 종류: 장갑\n아이템 희귀도: 고유\n오래된 수갑\n--------\n아이템 레벨: 80\n--------\n미확인\n"       # 저장된 복사 글이 없어 지은 것
    ring = (E2E / "items/unique-ring.txt").read_text()
    # 가짜 깔기는 진짜 상태의 hide_pending을 안 끄므로, 뒤의 둘은 앞에서 못 깐 것이 남은 때를 보인다
    f, _ = play(real=("gamedata", "filter", "ninja"), wait_s=120, texts=(ring, cheap, cheap, ring))
    for name, x in f.answers:
        if name == "filter.hides":
            print(f"{x.rows[0].base}({x.rows[0].base_en}), 기준 {x.below_ex} ex, {x.rows[0].why or '숨김'}:", *(f"\n  {n}: {f'{p.ex} ex' if p else '모름'}" for n, p in x.rows[0].uniques))
        elif name == "filter.hide":
            print(f"  → 숨긴 베이스 {x.hidden}, 깔 것이 남음 {x.hide_pending}, 만든 것과 깔린 것이 {'같음' if x.built_md5 == x.installed_md5 else '다름'}")
    print("깔기를 부른 수", f.did.count("filter.install"))
    print("화면:", *(line for x in f.sent if isinstance(x, C.OverlayCard) for line in x.lines), sep="\n  ")
    print("실패:", [(r["job"], r["error"]) for r in f.logs if r["what"] == "실패"] or "없음")


if __name__ == "__main__":
    if sys.argv[1:2] == ["behind"]:          # 옛 로그 145줄을 이만큼 되풀이한 것을 읽으며 잰다
        print("안 된 것:", behind(int(sys.argv[2])) or "없음")
    elif sys.argv[1:] == ["wealth"]:
        print("안 된 것:", wealth(real=True) or "없음")
    elif sys.argv[1:] == ["searches"]:
        print("안 된 것:", searches(tell=True) or "없음")
    elif sys.argv[1:] == ["hide"]:
        hiding()
    elif sys.argv[1:] in (["craft"], ["craft", "cold"]):
        crafting(scores=len(sys.argv) == 2)
    elif sys.argv[1:]:
        f, bad = play(real=sys.argv[1:], wait_s=240)
        for x in f.sent:
            if isinstance(x, (C.Verdict, C.OverlayCard)):
                print(type(x).__name__, getattr(x, "title", ""), *x.lines, getattr(x, "missing", ""), sep="\n  ")
        for kind in (C.CharacterSummary, C.RunePrices, C.NextSteps, C.TreeMarks, C.Death):
            for x in [x for x in f.sent if isinstance(x, kind)][-1:]:
                print(brief(x))
        for x in f.sent:
            if isinstance(x, C.SlotCard):
                print(f"카드 {x.slot}: {x.title}, 시세 {x.prices_at}, {len(x.lines)}줄:", " / ".join(f"{line.text} {line.value or ''}".strip() for line in x.lines if line.kind != "mod")[:300])
        for x in f.sent:
            if isinstance(x, C.IslePlans):
                print(f"폭약 자리: 청 {x.id}, {x.done:.0f}%, 안 {len(x.plans)}개, 점수 {[p.value for p in x.plans]}, 못 찾은 까닭 {x.error}")
        for r in f.logs:
            if r["what"] != "보내지 않음":
                print({k: v for k, v in r.items() if k not in ("at", "tb")})
        print("안 된 것:", bad or "없음")
    else:
        print(check())
