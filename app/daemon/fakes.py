"""확인할 때 끼우는 가짜: 게임 PC, 작은 창의 컨텐츠, 새 프로세스로 부르는 모듈들. 부른 것과 보낸 것을 적어 둔다."""
from __future__ import annotations

import dataclasses
import importlib
import importlib.util
import json
import pathlib
import sys
import threading
import time
import types
import typing

from app import base
from app import contracts as C
from app.base import ToolError

HERE = pathlib.Path(__file__).parent
NEVER = {("filter", "install"), ("character", "refresh"), ("ledger", "sync_sales")}      # 진짜로 부르면 게임 PC나 바깥에 닿는다


def blank(cls, **put):
    """칸을 가장 빈 값으로 채운 DTO."""
    hints = typing.get_type_hints(cls)
    return cls(**{f.name: put[f.name] if f.name in put else _empty(hints[f.name]) for f in dataclasses.fields(cls)})


def _empty(tp):
    if dataclasses.is_dataclass(tp):
        return blank(tp)
    args = typing.get_args(tp)
    if type(None) in args:
        return None
    origin = typing.get_origin(tp)
    if origin is typing.Literal:
        return args[0]
    if origin is tuple and args[-1] is not Ellipsis:
        return tuple(_empty(a) for a in args)
    return (origin or tp)()


def clip_text(kind: str) -> str:
    """judge가 저장해 둔 진짜 복사 글."""
    for line in (HERE.parent / "judge/clips.jsonl").read_text().splitlines():
        if (r := json.loads(line))["k"] == kind:
            return r["text"]
    raise ToolError("not_found", kind)


class Job:
    def __init__(self, fn, sec: float):
        self.fn, self.end, self.killed = fn, time.time() + sec, False

    def done(self) -> bool:
        return self.killed or time.time() >= self.end

    def result(self, timeout_s=None):
        while not self.done():
            time.sleep(0.02)
        if self.killed:
            raise ToolError("busy", "끝냄")
        return self.fn()

    def kill(self) -> None:
        self.killed = True


class Fakes:
    """real의 모듈은 진짜를 새 프로세스로 부르고, broken의 모듈은 늘 실패한다. 게임 PC(pc)는 늘 가짜다."""

    def __init__(self, messages, real=(), broken=None, craft_sec: float = 0.3, wire: bool = False):
        """wire면 pc도 진짜로 두고 게임 PC로 나가는 선(link)만 막아 부른 것을 적는다."""
        self.wire, self.out = wire, []
        self.files: dict[str, bytes] = {}      # wire일 때 게임 PC에 있는 파일: 이름 → 내용
        self.told: list[str] = []              # wire일 때 ssh로 시킨 것
        self.messages, self.real, self.broken, self.craft_sec = messages, set(real), broken, craft_sec
        self.worn_sec = 0.2
        self.stash_div = 12.0
        self.lock = threading.Lock()
        self.sent: list = []             # 화면에 보낸 DTO
        self.sent_at: list[float] = []   # 그것을 보낸 때
        self.did: list[str] = []       # 한 일: "judge.judge", "pc.resend" …
        self.answers: list = []          # 진짜 모듈이 준 답: (이름, 값)
        self.hidden: dict[str, str] = {}
        self.temples: dict[str, tuple] = {}      # 사원 콘솔 그림마다 보낸 답: 이름 → (표시, 까닭)
        self.pending = self.waiting = self.no_worn = False
        self.undo: list = []
        self.jobs: list[Job] = []

    # ---- 끼우기와 되돌리기 ----
    def __enter__(self):
        self.fresh0, self.spawn0 = base.fresh, base.spawn
        self._put(base, "fresh", self.fresh)
        self._put(base, "spawn", self.spawn)
        for name, funcs in (("pc", ("stream", "show", "panel", "close_panel", "done", "status", "resend", "fetch_deaths", "fetch_stash", "clean", "plans", "temple")), ("content", ("step",) if "content" in self.real else ("step", "isle_ask", "isle_plans"))):
            if name == "pc" and self.wire:
                from app.pc import link
                self._put(link, "conf", lambda: {"dir": "C:\\x", "host": "없는-곳", "log": "x", "game_process": "x"})
                self._put(link, "follow", self.pc_stream)
                self._put(link, "_call", self._called)
                continue
            m = self._module(name)
            for f in funcs:
                self._put(m, f, self._guarded(name, f, getattr(self, f"{name}_{f}")))
        from app import live
        self._put(live, "note_death", self._noting("live.note_death", live.note_death))
        if self.broken == "live":
            for f in ("note_death", "pull_deaths", "deathcap_config", "clean"):
                self._put(live, f, self._guarded("live", f, None))
        return self

    def __exit__(self, *_):
        for m, k, old in reversed(self.undo):
            setattr(m, k, old) if old is not None else delattr(m, k)

    def _called(self, cmd, timeout_s, stdin=None):
        if cmd[0] == "scp" and (data := self.files.get(cmd[-2].split("/")[-1])):
            pathlib.Path(cmd[-1]).write_bytes(data)
            return ""
        self.out.append(cmd[0])
        if cmd[0] == "ssh":
            self.told.append(cmd[-1])
        raise ToolError("outside", "막아 둔 선")

    def _put(self, m, k, v):
        self.undo.append((m, k, getattr(m, k, None)))
        setattr(m, k, v)

    def _module(self, name):
        try:
            return importlib.import_module(f"app.{name}")
        except Exception:                # 아직 없거나 만드는 중이다
            m = sys.modules[f"app.{name}"] = types.ModuleType(f"app.{name}")
            setattr(sys.modules["app"], name, m)
            return m

    def _note(self, what):
        with self.lock:
            self.did.append(what)

    def _noting(self, what, fn):
        return lambda *a, **k: (self._note(what), fn(*a, **k))[1]

    def _guarded(self, module, func, fn):
        def call(*a, **k):
            self._note(f"{module}.{func}")
            if module == self.broken and func != "stream":
                raise ToolError("outside", f"{module}이 일부러 실패")
            return fn(*a, **k)
        return call

    # ---- 새 프로세스로 부르는 것 ----
    def fresh(self, module, func, *args, timeout_s=120, env=None, **kw):
        self._note(f"{module}.{func}")
        if module == self.broken:
            raise ToolError("outside", f"{module}이 일부러 실패")
        if module in self.real and (module, func) not in NEVER:
            x = self.fresh0(module, func, *args, timeout_s=timeout_s, env=env, **kw)
            self.answers.append((f"{module}.{func}", x))
            return x
        return getattr(self, f"{module}_{func}")(*args, **kw)

    def spawn(self, module, func, *args, env=None, **kw):
        self._note(f"{module}.{func}")
        if module.partition(".")[0] in self.real and module != self.broken and (module, func) not in NEVER:      # content.island처럼 진짜 모듈이 제 안의 것을 띄우기도 한다
            return self.spawn0(module, func, *args, env=env, **kw)

        def go():
            if module == self.broken:
                raise ToolError("outside", f"{module}이 일부러 실패")
            return getattr(self, f"{module}_{func}")(*args, **kw)
        job = Job(go, self.craft_sec if func == "craft" else self.worn_sec if func == "worn" else 0.1)
        self.jobs.append(job)
        return job

    def judge_judge(self, clip, on="지금", slot=None):
        return blank(C.Verdict, v=1, clip_id=clip.id, at=clip.at, by=clip.by, title=clip.text.splitlines()[2], lines=("팔기 9 ex", "제작: 푸는 중"))

    def judge_craft(self, clip, wait_sec):
        return dataclasses.replace(self.judge_judge(clip), lines=("팔기 9 ex", "제작: 다 풂"), craft=blank(C.CraftPlan, state="다 풂"))

    def judge_craft_note(self, verdict, say):
        return dataclasses.replace(verdict, lines=(*(x for x in verdict.lines if not x.startswith("제작:")), f"제작: {say}"))

    def judge_worn(self, clip, wait_sec):
        if self.no_worn:
            raise ToolError("busy", "시간 안에 못 잼")
        done = self.judge_craft(clip, wait_sec)
        return dataclasses.replace(done, lines=(*done.lines, "낄 때: +4%"))

    def judge_clean(self):
        return 0

    character_clean = craft_clean = wealth_clean = judge_clean

    def character_refresh(self, why):
        if "character" in self.real:
            return dataclasses.replace(self.fresh0("character", "get", "지금"), made_at=base.now())
        return self.character_get("지금")

    def character_get(self, name):
        return blank(C.CharacterFile, name=name, made_at=base.now(), xml="<x/>")

    def character_summary(self):
        return blank(C.CharacterSummary, character="지금", level=99, taken_at=base.now(), gear={"ring1": blank(C.Item, rarity="Rare"),"belt": blank(C.Item)})

    def character_weights(self, name, slot):
        return []

    def craft_slot_card(self, slot, item):
        return blank(C.SlotCard, slot=slot)

    def craft_item_ask(self, item, worth):
        return blank(C.CraftAsk, item=item, worth=worth)

    def craft_solve(self, ask, wait_sec):
        return blank(C.CraftPlan, scale=1.0)

    def value_guess(self, items):
        return [blank(C.PriceEstimate, ex=1.0) for _ in items]

    def tree_next(self):
        return blank(C.NextSteps)

    def tree_marks(self):
        return blank(C.TreeMarks)

    def ninja_prices(self):
        return blank(C.PriceTable, at="2026-12-27T00:00:00+09:00")

    def ninja_unique_prices(self):
        return blank(C.UniqueTable, at="2026-12-27T00:00:00+09:00")

    def wiki_show(self, title):
        return blank(C.WikiTopic, title=title)

    def wealth_take(self, path, at):
        if not pathlib.Path(path).stat().st_size:
            raise ToolError("bad_input", "모르는 탭")
        return blank(C.Wealth, v=1, at=at, div=self.stash_div, tabs=(C.WealthTab("오브", at, self.stash_div, 1, 0, 0),), lines=(C.WealthLine("divine", "신성한 오브", 12, 12.0),))

    def wealth_card(self, w, tab):
        return blank(C.OverlayCard, slot="rare", lines=(f"{tab} {w.div:g} div",), ttl_sec=20)

    def wealth_total(self):
        return blank(C.Wealth, tabs=(blank(C.WealthTab),))

    def content_rune_prices(self):
        return blank(C.RunePrices)

    def value_due(self):
        return ["accessory.ring"]

    def value_retrain(self, category):
        return blank(C.ModelInfo, category=category)

    def gamedata_read_clip(self, text):
        unique = "희귀도: 고유" in text
        return blank(C.Item, rarity="Unique" if unique else "Rare", base="담청색 목걸이", base_en="Azure Amulet")

    def filter_state(self):
        return blank(C.FilterState, have="0.4.0", latest="0.4.1", hidden=dict(self.hidden), hide_pending=self.pending)

    def filter_hides(self, base_en):
        price = C.UniquePrice("Eternal Gaze", base_en, 1.0, 900, False, 0, (), (), "")
        return C.HideList("", 90.0, 6.0, False, (C.HideRow("담청색 목걸이", base_en, None, (("영원한 응시", price),), ()),))

    def filter_hide(self, base_en):
        self.pending = self.pending or base_en not in self.hidden
        self.hidden[base_en] = "담청색 목걸이"
        return self.filter_state()

    def filter_hide_all(self):
        return self.filter_state()

    filter_news = filter_state

    def filter_install(self):
        self.pending = False
        return self.filter_state()

    def ledger_sync_sales(self):
        return blank(C.LedgerSummary)

    # ---- 게임 PC ----
    def pc_stream(self, offset, prefilter):
        for m in self.messages:
            if callable(m):
                m(self)
            else:
                yield m

    def pc_show(self, what):
        with self.lock:
            self.sent.append(what)
            self.sent_at.append(time.time())
        return True

    def pc_panel(self, run, panel, ack):
        with self.lock:
            self.sent.append((panel, ack))
            self.sent_at.append(time.time())
        return True

    def pc_close_panel(self, run):
        return True

    def pc_done(self, request, ok, msg):
        return True

    def pc_status(self):
        return blank(C.PcStatus, at=base.now(), reachable=True, switches={"deathcap": True})

    def pc_resend(self):
        return True

    def pc_fetch_deaths(self, keys, wait_s=0, over=()):
        return {k: (True, (), "찍힌 그림이 없음") for k in keys}

    def pc_fetch_stash(self, name):
        path = pathlib.Path(base.var("screen", "stash", name))
        path.parent.mkdir(parents=True, exist_ok=True)
        real = name.endswith("-temple.png") and "content" in self.real
        path.write_bytes((HERE.parent / "samples/e2e/shot-01.png").read_bytes() if real else b"" if name == "other" else b"png")
        return str(path)

    def pc_clean(self):
        return 0

    def pc_temple(self, name, view, say):
        self.temples[name] = (view, say)
        return True

    def pc_plans(self, plans):
        return self.pc_show(plans)

    def content_temple_view(self, path):
        name = pathlib.Path(path).name
        if name.startswith("held"):
            raise ToolError("busy", "카드를 집은 채다")
        if name.startswith("hidden"):
            raise ToolError("bad_input", "사원: 판이 가려졌다")
        return base.dto.sample("TempleView")

    def content_isle_ask(self, ask):
        self.isle = [None, blank(C.IslePlans, id=ask.id, done=40.0), None, blank(C.IslePlans, id=ask.id, done=100.0, plans=(blank(C.IslePlan, value=108.0),))]

    def content_isle_plans(self):
        return self.isle.pop(0)

    def content_step(self, press, live):
        """섬 밖에서 켜면 들어올 때까지 같은 창을 주며 기다리고, 들어오면 시작한다."""
        inside = (live.area_id or "").startswith("ExpeditionLogBook_")
        if press and press.op == "end":
            self.waiting = False
        elif press and press.op == "start" or self.waiting:
            self.waiting = not inside
            return blank(C.Panel, title="대탐험", lines=(C.PanelLine("시작" if inside else "기다림", None),))
        return None
