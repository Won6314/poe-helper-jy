"""복사 한 번에 하는 일: 판정 → 화면 → 제작 길, 유니크 숨기기. 줄 셋이 따로 돌아 서로 기다리지 않는다."""
from __future__ import annotations

import contextlib
import json
import os
import threading
import time

from app import base
from app.base import ToolError
from app.contracts import Clip, HideList, HideRow, OverlayCard, Verdict

from .lines import Line

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json"), encoding="utf-8") as _f:
    _JC = json.load(_f)["judging"]

WAITING_MAX = _JC["waiting_max"]
CRAFT_SEC = _JC["craft_sec"]
LATE = "시간 안에 못 풂"
BESIDE_SEC = _JC["beside_sec"]
UNDONE_SEC = _JC["undone_sec"]


def say(slot: str, *lines: str) -> OverlayCard:
    ttl = base.config().overlay_ttl
    return OverlayCard(slot=slot, title=None, lines=lines, tiles=(), ttl_sec=ttl.get(slot, ttl.get("info", 20)))


def money(ex: float) -> str:
    return f"{round(ex, 2):,g} ex"


def top(row: HideRow) -> tuple[str, float]:
    return max(((n, p.ex) for n, p in row.uniques if p), key=lambda x: x[1], default=("", 0.0))


def kept(found: HideList) -> str:
    """숨기지 않고 남긴 까닭 한 줄."""
    row = found.rows[0]
    name, ex = top(row)
    few = min((p.listings, n) for n, p in row.uniques if p) if name else (0, "")
    why = {"비쌈": f"{name} {money(ex)} 때문에", "여유가 모자람": f"{name} {money(ex)}, 굴림이 좋으면 더 비싸서",
           "값을 모름": "카오스 시세를 몰라" if found.below_ex is None else f"{next((n for n, p in row.uniques if p is None), '')} 값을 몰라",
           "매물이 적음": f"{few[1]} 매물이 {few[0]}개뿐이라", "옵션마다 값이 다름": f"최고 {money(ex)}, 옵션마다 값이 달라",
           "굴림이 값을 가름": f"최고 {money(ex)}, 좋은 굴림이 비싸",
           "되살림": f"최고 {money(ex)}, 되살린 베이스라", "필터가 모르는 베이스": f"최고 {money(ex)}, 필터가 모르는 베이스라"}[row.why]
    return f"{row.base}: 닌자 기준 {why} 남김"


def noted(v: Verdict, text: str, env: dict[str, str] | None = None) -> Verdict:
    """제작 길을 못 받은 판정. '푸는 중'이던 줄과 타일을 judge가 바꾼다."""
    return base.fresh("judge", "craft_note", v, text, **with_env(env))


class Judging:
    def __init__(self, show, install_filter, report, beside: bool = False):
        """beside: 옛 데몬과 나란히 돈다. 거래소 한도를 함께 쓰므로 옛 판정이 끝나기를 기다렸다 하고, 유니크 숨기기는 하지 않는다."""
        self.show, self.install_filter, self.beside = show, install_filter, beside
        self.judge = Line("판정", report)
        self.craft = Line("제작 길", report)
        self.unique = Line("유니크 숨기기", report)
        self.lock = threading.Lock()
        self.turn = 0                 # 게임에서 복사할 때마다 하나씩. 지나간 복사의 제작 길을 알아본다
        self.job = None               # 도는 제작 풀이

    def lines(self) -> list[Line]:
        return [self.judge, self.craft, self.unique]

    def stop_craft(self) -> None:
        with self.lock:
            job, self.job = self.job, None
        if job:
            job.kill()

    @staticmethod
    def undone() -> str:
        """판정하는 동안만 있는 파일: 그 복사 글. 데몬이 꺼지면서 끊기면 남는다"""
        return base.var("judging.json")

    def _over(self) -> None:
        if not self.beside:
            with contextlib.suppress(FileNotFoundError):
                os.remove(self.undone())

    def resume(self) -> None:
        """꺼지면서 끊긴 판정을 이어서 한다. 꺼져 있는 사이에 다시 복사한 것은 게임 PC가 알려 주지 않는다"""
        try:
            fresh = time.time() - os.path.getmtime(self.undone()) < UNDONE_SEC
            with open(self.undone(), encoding="utf-8") as f:
                clip = base.dto.load(Clip, f.read())
            os.remove(self.undone())
        except FileNotFoundError:
            return
        if fresh:
            self.copied(clip)

    # ---- 게임에서 복사한 것 ----
    def copied(self, clip: Clip) -> None:
        """읽기 줄이 부른다. 기다리지 않는다."""
        with self.lock:
            self.turn += 1
            turn = self.turn
        self.stop_craft()
        if self.judge.waiting() >= WAITING_MAX:
            self.unique.put("밀림 알리기", self.show, say("rare", "시세 확인 못 함(밀림)"))
            base.log("daemon", "판정 밀림", clip=clip.id)
            return
        self.judge.put("판정", self._judge, clip, turn)

    def _judge(self, clip: Clip, turn: int) -> None:
        if self.beside:
            time.sleep(BESIDE_SEC)
        began = time.time()
        if not self.beside:
            base.write(self.undone(), base.dto.dump(clip))
        try:
            v = base.fresh("judge", "judge", clip, timeout_s=90)
        except base.Stopped:                    # 화면에는 말하지 않고 파일을 남긴다. 다시 켜지면 이어서 한다
            raise
        except Exception as e:
            self._over()
            self.show(say("rare", f"판정 못 함: {getattr(e, 'say', None) or type(e).__name__}"[:40]))
            raise
        finally:
            if not self.beside:
                self.unique.put("유니크 숨기기", self._hide, clip)      # 판정이 실패해도 한다. 다른 줄이라 화면이 기다리지 않는다
        self._over()
        self._took("판정", clip, began)
        self.show(v)
        self.craft.put("제작 길", self._craft, clip, turn, v, began)

    def _took(self, what: str, clip: Clip, began: float) -> None:
        base.log("daemon", "걸림", part=what, clip=clip.id, sec=round(time.time() - began, 1))

    def _craft(self, clip: Clip, turn: int, v: Verdict, began: float) -> None:
        if turn != self.turn:
            return
        try:
            done = self.solve(clip, CRAFT_SEC, turn, None)
        except ToolError as e:
            if turn != self.turn:       # 새 복사가 끝냈다. 화면은 새 판정의 것이다
                return
            self.show(noted(v, f"못 풂: {e.say}"))
            raise
        if turn != self.turn:
            return
        self._took("제작 길", clip, began)
        self.show(done or noted(v, LATE))
        if done is None:
            return
        try:
            worn = self.worn(done, clip, CRAFT_SEC, turn, None)
        except ToolError:
            if turn != self.turn:
                return
            raise                       # 화면은 건드리지 않는다. 앞에 보낸 팔 때의 길이 남는다
        if turn == self.turn and worn != done:
            self._took("낄 때의 길", clip, began)
            self.show(worn)

    def solve(self, clip: Clip, wait_sec: float, turn: int, env: dict[str, str] | None) -> Verdict | None:
        """제작 길을 채운 판정. 새 복사가 오면 busy, 시간 안에 답이 없으면 None."""
        return self._run(lambda: base.spawn("judge", "craft", clip, wait_sec, **with_env(env)), wait_sec, turn)

    def worn(self, done: Verdict, clip: Clip, wait_sec: float, turn: int, env: dict[str, str] | None) -> Verdict:
        """낄 때의 길까지 채운 판정. 풀린 제작이 없거나 시간 안에 못 재면 받은 그대로. 새 복사가 오면 busy."""
        if done.craft is None or done.craft.state != "다 풂":
            return done
        return self._run(lambda: base.spawn("judge", "worn", clip, wait_sec, **with_env(env)), wait_sec, turn) or done

    def _run(self, spawn, wait_sec: float, turn: int) -> Verdict | None:
        with self.lock:
            if turn != self.turn:
                raise ToolError("busy", "새로 복사해서 이 풀이를 멈춤")
            job = self.job = spawn()
        end = time.time() + wait_sec + 10      # 뜨고 읽는 시간
        while not job.done() and time.time() < end:
            time.sleep(0.1)
        with self.lock:
            mine = self.job is job
            if mine:
                self.job = None
        if not mine:
            raise ToolError("busy", "새로 복사해서 이 풀이를 멈춤")
        if not job.done():
            job.kill()
            return None
        v = job.result()
        if v.craft is not None and v.craft.state == "더 푸는 중":
            job.kill()                         # 뒤에 남아 마저 푸는 것까지 끝낸다
        return v

    # ---- 유니크 숨기기 ----
    def _hide(self, clip: Clip) -> None:
        item = base.fresh("gamedata", "read_clip", clip.text)
        if item.rarity != "Unique":
            return
        before = base.fresh("filter", "state")
        if not before.have:                    # 필터를 안 쓰는 곳이면 값도 찾지 않는다
            return
        if item.base_en in before.hidden:      # 숨긴 것이 게임에 또 보였다: 필터를 다시 안 불러왔다. 값은 다시 찾지 않는다
            state, hidden = before, f"{item.base} 이미 숨김"
        else:
            found = base.fresh("filter", "hides", item.base_en or item.base)      # 받아 둔 닌자 시세를 읽는다. 거래소에 묻지 않는다
            state = base.fresh("filter", "hide", item.base_en or item.base)
            row = found.rows[0]
            hidden = f"{row.base} 숨김(닌자 기준 최고 {money(top(row)[1])})" if row.base_en in state.hidden else None
        tail = "필터 다시 불러오기"
        if state.hide_pending and not self.install_filter():      # 숨기기 때문에 만든 것만 깐다. 앞에서 못 깐 것도 여기서 다시 깔린다
            tail = "게임 PC에 아직 못 깖"
        lines = [f"{hidden} · {tail}"] if hidden else [kept(found)] + ([f"밀린 숨김 반영 · {tail}"] if state.hide_pending else [])
        self.show(say("info", *lines))

    # ---- 명령이 물은 것 (소켓) ----
    def asked(self, clip: Clip, on: str, slot: str | None, craft: bool, wait_sec: float, env: dict[str, str]) -> Verdict:
        """게임에서 복사한 글과 같은 줄에 세운다. 화면에 보내지 않고 돌려준다."""
        if self.judge.waiting() >= WAITING_MAX:
            raise ToolError("busy", "판정이 밀려 있음")
        turn = self.turn
        v = through(self.judge, "물은 판정", lambda: base.fresh("judge", "judge", clip, on=on, slot=slot, timeout_s=90, **with_env(env)))
        if not craft:
            return v
        done = through(self.craft, "물은 제작 길", lambda: self.solve(clip, wait_sec, turn, env))
        if done is None:
            return noted(v, LATE, env)
        try:
            return through(self.craft, "물은 낄 때의 길", lambda: self.worn(done, clip, wait_sec, turn, env))
        except ToolError as e:
            if turn != self.turn:
                raise
            self.craft.report("물은 낄 때의 길", e)
            return done


def with_env(env: dict[str, str] | None) -> dict:
    return {"env": env} if env else {}


def through(line: Line, what: str, fn):
    """줄에 세우고 답을 기다린다. 오류는 물은 쪽으로 간다."""
    end, box = threading.Event(), {}

    def work():
        try:
            box["ok"] = fn()
        except Exception as e:
            box["error"] = e
        finally:
            end.set()
    line.put(what, work)
    end.wait()
    if "error" in box:
        raise box["error"]
    return box["ok"]
