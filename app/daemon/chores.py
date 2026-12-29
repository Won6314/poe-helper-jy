"""느린 일 줄: 받기, 다시 재기, 트리, 옵션 점수와 카드, 사망, 조언, 때마다 하는 일. 급한 것부터 하나씩 한다."""
from __future__ import annotations

import datetime
import queue
import threading
import time

from app import base, live, pc
from app.base import ToolError
from app.contracts import CharacterFile, CharacterSummary, GameEvent

from .judging import say
from .lines import Line

NODE_QUIET_SEC = 20          # 마지막 노드에서 이만큼 잠잠하면 받는다
REFRESH_GAP_SEC = 60         # character.refresh가 앞의 것을 그대로 주는 동안
ADVICE_SEC = 25 * 60
OLD_DEATH_SEC = 120          # 이보다 지난 사망(끊긴 동안의 줄)은 화면에 알리지 않고 지금 값도 붙이지 않는다
RETRY_SEC = 600


def stamp(iso: str) -> float:
    return datetime.datetime.fromisoformat(iso).timestamp()


class Every:
    """때마다 하는 일 하나. 실패하면 10분 뒤(간격이 더 짧으면 그 간격 뒤) 다시 한다."""

    def __init__(self, what: str, sec: float, needs: str, fn):
        self.what, self.sec, self.needs, self.fn, self.at = what, sec, needs, fn, 0.0


class Chores:
    def __init__(self, show, resend, report, send: bool):
        self.show, self.resend, self.report, self.send = show, resend, report, send
        self.line = Line("느린 일", report)
        self.todo: queue.Queue = queue.Queue()       # 급한 일: 이어짐, 사망, 조언 단추
        self.lock = threading.Lock()
        self.want: tuple[float, float, str] | None = None      # 받기: (언제, 이 뒤에 받은 것이어야 함, 까닭)
        self.xml: str | None = None
        self.made_at: str | None = None
        self.summary: CharacterSummary | None = None
        self.slots: list[str] = []                   # 점수를 재고 카드를 만들 칸
        self.prices_at: str | None = None
        self.jobs: list[tuple] = []                  # 뒤에서 도는 것: (이름, Job, 끝낼 때, 답을 받을 곳, 실패를 받을 곳)
        self.refit: list[str] = []
        self.advice_at = 0.0
        self.clock = [
            Every("시세", 600, "always", self._prices),                 # ninja가 6시간이 지났을 때만 새로 받는다. 손으로 받은 것도 여기서 안다
            Every("지우기", 86400, "always", self._clean),
            Every("다시 잴 부위", 600, "connected", self._due),
            Every("캐릭터 보기", 60, "game", self._look),               # 명령으로 받은 캐릭터와 바꾼 순서표
            Every("제작 데우기", 6 * 3600, "game", self._warm),         # 엔진은 위에서 요약을 재며 뜬다
        ]
        if send:                                 # 옛 데몬 옆에서 돌 때는 바깥에 묻지 않는다. 계정과 거래소의 한도를 함께 쓴다
            self.clock += [
                Every("조언", 60, "game", self._advice),
                Every("필터 새 판", 86400, "game", self._filter_news),
                Every("판 것", 6 * 3600, "game", self._sales),
            ]

    def start(self) -> None:
        threading.Thread(target=self._work, name="느린 일", daemon=True).start()

    def _work(self) -> None:
        while True:
            if not self.turn(live_state(self.report)):
                time.sleep(1)

    def turn(self, st) -> bool:
        """급한 것부터 하나 한다. 한 일이 있으면 참."""
        self._poll()
        try:
            what, fn, args = self.todo.get_nowait()
        except queue.Empty:
            pass
        else:
            self.line.run(what, fn, *args)
            return True
        on = st is not None and st.game_on
        if on and self.want and time.time() >= self.want[0]:
            self.line.run("받기", self._refresh)
            return True
        for c in self.clock:
            if time.time() >= c.at and (c.needs == "always" or on or c.needs == "connected" and st is not None and st.connected):
                c.at = time.time() + min(c.sec, RETRY_SEC)
                self.line.run(c.what, self._clocked, c)
                return True
        if on and self.slots:
            self.line.run("옵션 점수와 카드", self._slot, self.slots.pop(0))
            return True
        return False

    def _clocked(self, c: Every) -> None:
        c.fn()
        c.at = time.time() + c.sec

    # ---- 읽기 줄이 부르는 것 ----
    def connected(self) -> None:
        self.todo.put(("이어짐", self._connected, ()))

    def event(self, e: GameEvent, town: bool) -> None:
        now = time.time()
        if e.kind == "death" and not self.send:      # 옛 데몬 옆에서는 사망 그림을 가져오러 게임 PC에 가지 않는다
            return
        if e.kind == "death":
            old = now - stamp(e.ts) > OLD_DEATH_SEC
            self.todo.put(("사망", self._death, (e, None if old else self.summary, old)))
            return
        if e.kind == "area" and self.send:           # 부활하면 지역에 다시 들어온다
            self.todo.put(("사망 화면", self._death_shots, ()))
        if e.kind == "node" and not e.data["character"]:      # 아틀라스와 기원의 나무
            return
        elif e.kind == "node":
            self.ask_refresh("node", now + NODE_QUIET_SEC, now)
        elif e.kind in ("game_on", "level") or e.kind == "area" and town:
            self.ask_refresh("town" if e.kind == "area" else e.kind, now, now)

    def advice_asked(self, request: str | None) -> None:
        self.todo.put(("조언 단추", self._advice_asked, (request,)))

    def ask_refresh(self, why: str, at: float, since: float, only_if_none: bool = False) -> None:
        with self.lock:
            if self.send and not (only_if_none and self.want):
                self.want = (at, since, why)

    # ---- 이어질 때 (A15) ----
    def _connected(self) -> None:
        if self.send:
            self.line.run("다시 보내기", self.resend)
        self.line.run("사망 캡처 설정", lambda: self.show(live.deathcap_config()))
        if self.send:
            self.line.run("사망 화면", live.pull_deaths)
        self.line.run("캐릭터 보기", self._look)

    # ---- 내 캐릭터 (A3, A4, A6) ----
    def _refresh(self) -> None:
        with self.lock:
            (_, since, why), self.want = self.want, None
        try:
            c = base.fresh("character", "refresh", why, timeout_s=90)
        except ToolError as e:
            if e.code == "busy":        # 다른 명령이 받는 중이다. 그것이 이 계기보다 앞선 것일 수 있어 한 번 더 본다
                self.ask_refresh(why, time.time() + REFRESH_GAP_SEC, since, only_if_none=True)
            raise
        again = stamp(c.made_at) + REFRESH_GAP_SEC
        if stamp(c.made_at) < int(since) and again > time.time():      # 60초 안이라 앞의 것이 왔다. made_at은 초까지다
            self.ask_refresh(why, again, since, only_if_none=True)
        self._took(c)

    def _look(self) -> None:
        c = base.fresh("character", "get", "지금")
        if c.made_at != self.made_at:
            self._took(c)
        else:
            self._tree()

    def _took(self, c: CharacterFile) -> None:
        self.line.run("다시 재기(캐릭터)", self._measured, c)      # 못 재도 트리는 보낸다. 다음에 볼 때 다시 잰다
        self._tree()

    def _measured(self, c: CharacterFile) -> None:
        s = base.fresh("character", "summary")
        before, changed = self.summary, c.xml != self.xml
        self.summary, self.xml, self.made_at = s, c.xml, c.made_at
        self.line.run("장비 보내기", self.show, s)
        if changed:
            new = [k for k, item in s.gear.items() if before is None or before.gear.get(k) != item]
            self.slots = new + [k for k in s.gear if k not in new]
            if before is not None and (new or set(before.gear) - set(s.gear)):
                self.advice_at = 0.0

    def _tree(self) -> None:
        self.line.run("다음에 찍을 것", lambda: self.show(base.fresh("tree", "next")))
        self.line.run("트리 표시", lambda: self.show(base.fresh("tree", "marks")))

    # ---- 옵션 점수와 카드 (A16) ----
    def _slot(self, slot: str) -> None:
        item = self.summary.gear.get(slot) if self.summary else None
        if item is None:
            return
        self.line.run(f"옵션 점수 {slot}", lambda: base.fresh("character", "weights", "지금", slot, timeout_s=300))
        if self.want and time.time() >= self.want[0]:      # 그 사이 새로 받을 때가 됐다. 카드는 그 뒤에
            self.slots.insert(0, slot)
            return
        self.line.run(f"카드 {slot}", lambda: self.show(base.fresh("craft", "slot_card", slot, item)))

    # ---- 사망 (A7) ----
    def _death(self, e: GameEvent, s: CharacterSummary | None, old: bool) -> None:
        s = s or (None if old else self.summary)      # 켜자마자 죽었으면 그 사이 처음 잰 것
        d = live.note_death(e, s.now if s else None, at_least=s.level if s else None)
        if not old:
            self.show(d)

    def _death_shots(self) -> None:
        for d in live.pull_deaths():
            self.show(d)

    def _state(self):
        """조언에 넘길 게임 상태. 게임 로그에는 레벨업 줄이 빠질 때가 있어 캐릭터 파일의 레벨을 함께 준다."""
        return live.state(at_least=self.summary.level if self.summary else None)

    # ---- 조언 (A11) ----
    def _advice(self) -> None:
        if time.time() < self.advice_at or any(j[0] == "조언" for j in self.jobs):
            return
        self.advice_at = time.time() + ADVICE_SEC

        def got(d):
            if d is None:
                return
            due = stamp(d.tried_at) + ADVICE_SEC       # 앞의 것이 왔으면 25분이 차는 때 다시 묻는다
            if due > time.time():
                self.advice_at = due
            self.show(d)
        self._later("조언", base.spawn("advisor", "run", self._state()), 180, got, None)

    def _advice_asked(self, request: str | None) -> None:
        def done(ok: bool, msg: str) -> None:
            if request and self.send:
                pc.done(request, ok, msg)

        def got(d):
            if d is not None:
                self.show(d)
            done(d is not None and not d.error, (d.error if d is not None else "답이 없음") or "새 조언을 받았습니다")
        self._later("조언", base.spawn("advisor", "run", self._state(), force=True), 180, got, lambda e: done(False, getattr(e, "say", None) or str(e)))

    # ---- 때마다 ----
    def _warm(self) -> None:
        """끼고 있는 레어 하나를 어림 값으로 풀어 본다. 제작 풀이는 코드가 바뀐 뒤 처음 풀 때 g++로 지어(7초쯤) 첫 복사가 늦어진다. 답은 쓰지 않는다."""
        if self.summary is None:
            raise ToolError("not_found", "아직 캐릭터를 못 재서 데울 아이템이 없음")
        began = time.time()
        for item in [x for x in self.summary.gear.values() if x.rarity == "Rare"]:
            worth = base.fresh("value", "guess", [item])[0]
            plan = base.fresh("craft", "solve", base.fresh("craft", "item_ask", item, worth), 60)
            if plan.scale is not None:          # 끝까지 풀었다. 타락이나 값의 근거가 없어 안 푼 것이면 다음 것으로
                base.log("daemon", "제작 데움", item=item.name, sec=round(time.time() - began, 1))
                return
        base.log("daemon", "제작 못 데움", why="끝까지 풀 수 있는 레어가 없음")

    def _prices(self) -> None:
        t = base.fresh("ninja", "prices", timeout_s=180)
        if t.at == self.prices_at:
            return
        first, self.prices_at = self.prices_at is None, t.at
        self.line.run("룬 값", lambda: self.show(base.fresh("content", "rune_prices")))
        if not first and self.summary:
            self.slots += [k for k in self.summary.gear if k not in self.slots]

    def _clean(self) -> None:
        self.line.run("지우기 live", live.clean)
        self.line.run("지우기 pc", pc.clean)
        self.line.run("지우기 judge", lambda: base.fresh("judge", "clean"))
        self.line.run("지우기 character", lambda: base.fresh("character", "clean"))
        self.line.run("지우기 craft", lambda: base.fresh("craft", "clean"))

    def _due(self) -> None:
        self.refit += [c for c in base.fresh("value", "due") if c not in self.refit]

    def _filter_news(self) -> None:
        f = base.fresh("filter", "news")
        if f.latest and f.latest != f.have:
            self.show(say("info", f"NeverSink 새 판 {f.latest} (지금 {f.have or '없음'})"))

    def _sales(self) -> None:
        base.fresh("ledger", "sync_sales", timeout_s=180)

    # ---- 뒤에서 도는 것 ----
    def _later(self, what: str, job, sec: float, got, failed) -> None:
        self.jobs.append((what, job, time.time() + sec, got, failed))

    def _poll(self) -> None:
        if self.refit and not any(j[0] == "다시 재기" for j in self.jobs):       # A13. 몇 분이 걸려 한 번에 하나
            self.line.run("다시 재기", lambda c: self._later("다시 재기", base.spawn("value", "retrain", c), 1800, None, None), self.refit.pop(0))
        for j in list(self.jobs):
            what, job, end, got, failed = j
            if not job.done() and time.time() < end:
                continue
            self.jobs.remove(j)
            self.line.run(what, self._finish, job, got, failed)

    def _finish(self, job, got, failed) -> None:
        try:
            if not job.done():
                job.kill()
                raise ToolError("busy", "시간 안에 끝나지 않음")
            answer = job.result()
        except Exception as e:
            if failed:
                failed(e)
            raise
        if got:
            got(answer)

    def stop(self) -> None:
        for _, job, *_ in self.jobs:
            job.kill()

    def busy(self) -> bool:
        return bool(self.jobs or self.line.doing or self.slots or not self.todo.empty())


def live_state(report):
    try:
        return live.state()
    except Exception as e:
        report("게임 상태", e)
        return None
