"""화면에 떠 있어야 할 것(screen.json)과 그것을 게임 PC로 보내기.

바꾸는 쪽은 먼저 screen.json에 적고 보낸다. 보내는 쪽은 파일마다 잠금을 쥐고 그때의 screen.json을 읽어 보내므로, 여러 프로세스가 함께 불러도 늦게 간 옛것이 새것을 덮지 않는다."""
from __future__ import annotations
import base64
import hashlib
import json
import os
import re
import threading
import time
from dataclasses import dataclass, replace
from datetime import timedelta, timezone

from app import base
from app.base import ToolError, dto
from app.contracts import (SLOT_KO, CharacterSummary, Death, DeathcapConfig, IslePlans, NextSteps, OverlayCard, Panel, RunePrices, SlotCard, TempleView, Tile, TreeMarks, Verdict, Wealth, WikiTopic)
from app.pc import link
from app.pc.shapes import (OUT, ContentFile, IsleFile, JudgeLink, JudgeView, OverlayFile, OverlaySlot, PaperSlot, RequestDone, StashSearch, StashSearches, TempleFile, WealthRow, WealthView, WindowHeader, WindowView)

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json"), encoding="utf-8") as _f:
    _SC = json.load(_f)

KST = timezone(timedelta(hours=9))
SLOTS = ("weapon1", "helmet", "amulet", "weapon2", "ring1", "body", "ring2", "gloves", "belt", "boots", "flask1", "flask2", "charm1", "charm2", "charm3")
MAX_LINES = dict(_SC["max_lines"])
LINE_MAX = _SC["line_max"]
DONE_KEEP = _SC["done_keep"]
WINDOW_WAIT = _SC["window_wait"]
DOWN_SEC = _SC["down_sec"]
IMAGE_MAX, IMAGE_SIDE = _SC["image_max"], _SC["image_side"]
SAVED = {"tree_overlay.json": TreeMarks, "wealth.json": WealthView, "searches.json": StashSearches,"deathcap.json": DeathcapConfig, "isle.json": IsleFile, "temple.json": TempleFile}      # 통째로 받은 것. screen/에 그대로 둔다
KEY_SKIP = ("id", "ts")


@dataclass(frozen=True)
class Window:                     # 도우미 창의 재료
    game_on: bool
    header: WindowHeader | None   # 캐릭터를 아직 못 받았으면 None
    paper: tuple[PaperSlot, ...]  # lines에 옵션이 모두 있고 card는 비어 있다
    cards: dict[str, SlotCard]
    judge: JudgeView | None
    rune_prices: RunePrices | None
    done: dict[str, RequestDone]


@dataclass(frozen=True)
class Screen:
    v: int                        # 1
    slots: dict[str, OverlaySlot]
    window: Window
    panel: ContentFile | None
    sent: dict[str, str]          # 파일 → 보낸 글의 해시
    down_at: float | None         # 끊긴 것을 안 때(유닉스 초). 이어져 있거나 모르면 None


EMPTY = Screen(1, {}, Window(False, None, (), {}, None, None, {}), None, {}, None)


def _path() -> str:
    return base.var("screen.json")


def load() -> Screen:
    try:
        with open(_path(), encoding="utf-8") as f:
            return dto.load(Screen, f.read())
    except FileNotFoundError:
        return EMPTY
    except ToolError as e:       # 옛 판이거나 깨진 것. 화면은 다시 채워진다
        base.log("pc", "screen_unreadable", error=str(e)[:200])
        return EMPTY


def change(fn) -> Screen:
    """screen.json을 읽어 고치고 쓴다. 겹쳐 불러도 하나씩"""
    with base.locked(_path()):
        s = load()
        new = fn(s)
        if new != s:
            base.write(_path(), dto.dump(new))
        return new


def set_window(**kv) -> Screen:
    return change(lambda s: replace(s, window=replace(s.window, **kv)))


# ---- 보낼 모양 ----

def _overlay(s: Screen) -> OverlayFile:
    t = time.time()
    return OverlayFile(3, str(int(t * 1000)), base.now(), 7, True, {k: v for k, v in s.slots.items() if v.exp > t})


def _paper(p: PaperSlot, card: SlotCard | None) -> PaperSlot:
    if card and any(x.kind == "mod" for x in card.lines):       # 카드의 옵션 표와 겹치지 않게
        p = replace(p, lines=tuple(x for x in p.lines if x.startswith("착용 레벨")))
    return replace(p, card=card)


def window_view(s: Screen) -> WindowView:
    w = s.window
    head = w.header or WindowHeader("", "", False, (None,) * 4, (), "Ctrl+`")
    return WindowView(2, str(int(time.time() * 1000)), base.now(), replace(head, game_on=w.game_on), tuple(_paper(p, w.cards.get(p.slot)) for p in w.paper), w.judge, None, w.rune_prices, w.done)


def _saved(name: str):
    try:
        with open(base.var("screen", name), encoding="utf-8") as f:
            return dto.load(SAVED[name], f.read())
    except FileNotFoundError:
        return None
    except ToolError as e:
        if e.code != "bad_input":
            raise
        return None      # 앞 판의 모양이다. 만드는 쪽이 새로 줄 때까지 보낼 것이 없다


def outgoing(name: str, s: Screen):
    """게임 PC의 파일 하나에 지금 들어가야 할 것. 없으면 None"""
    return {"overlay.json": _overlay, "market.json": window_view, "content.json": lambda s: s.panel}.get(name, lambda _: _saved(name))(s)


def _key(text: str) -> str:
    d = json.loads(text)
    return hashlib.sha1(json.dumps({k: v for k, v in d.items() if k not in KEY_SKIP}, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _send(name: str, force: bool = False) -> bool | None:
    """지금 것을 보낸다. 보냈으면 참, 앞에 보낸 것과 같으면 거짓, 못 보냈으면 None. force면 같아도 보내고 실패를 그대로 낸다"""
    with base.locked(base.var("screen", "send-" + name)):
        s = load()
        x = outgoing(name, s)
        if x is None:
            return False
        text = dto.dump(x)
        key = _key(text)
        if not force and s.sent.get(name) == key:
            return False
        if not force and s.down_at and time.time() - s.down_at < DOWN_SEC:
            return None
        try:
            link.put_file(name, text.encode("utf-8"))
        except ToolError as e:
            base.log("pc", "send_failed", file=name, error=e.say[:300])
            change(lambda s: replace(s, sent={k: v for k, v in s.sent.items() if k != name}))
            if force:
                raise
            return None
        change(lambda s: replace(s, sent={**s.sent, name: key}))
        return True


def _send_window() -> bool:
    """창은 잠금을 쥔 쪽이 잠깐 기다렸다가 그때까지 쌓인 것을 한 번에 보낸다. 못 쥔 쪽은 적어 둔 것을 맡기고 돌아간다"""
    name, any_sent = "market.json", False
    while True:
        s = load()
        if s.sent.get(name) == _key(dto.dump(window_view(s))):       # 잠금을 놓는 사이에 적힌 것까지 갔다
            return any_sent
        try:
            with base.locked(base.var("screen", "window"), 0):
                time.sleep(WINDOW_WAIT)
                sent = _send(name)
        except ToolError as e:
            if e.code != "busy":
                raise
            return True
        if sent is None:
            return any_sent
        any_sent = any_sent or sent


def resend() -> bool:
    """떠 있어야 할 것 전부를 다시 보낸다"""
    change(lambda s: replace(s, down_at=None))
    return any([bool(_send(name, force=True)) for name in OUT])


def set_link(up: bool) -> None:
    change(lambda s: replace(s, down_at=None if up else time.time()))


def set_game(on: bool) -> None:
    """게임이 켜지고 꺼진 것은 창의 제목에 보인다. 읽기 흐름을 막지 않게 따로 보낸다"""
    if load().window.game_on != on:
        set_window(game_on=on)
        threading.Thread(target=_send_window, name="pc-window", daemon=True).start()


# ---- 화면의 칸 ----

def _put_slot(slot: str, title: str | None, lines: tuple[str, ...], tiles: tuple, ttl: float, extra: tuple[str, ...] = ()) -> bool:
    cut = tuple(x if len(x) <= LINE_MAX else x[:LINE_MAX - 1] + "…" for x in lines if x.strip())[:MAX_LINES[slot]]      # extra는 뜻이 끝에 있어 안 자르고 창이 접는다
    t = time.time()

    def fn(s: Screen) -> Screen:
        live = {k: v for k, v in s.slots.items() if v.exp > t and k != slot}
        old = s.slots.get(slot)
        if not cut:
            return replace(s, slots=live)
        if slot == "guide" and old and (old.title, old.lines, old.tiles) == (title, cut, tiles) and old.exp - t > ttl / 2:      # 늘 떠 있는 칸은 같은 글이면 그대로 둔다
            return s
        return replace(s, slots={**live, slot: OverlaySlot(str(int(t * 1000)), title, cut, tiles, extra, t + ttl)})
    change(fn)
    return bool(_send("overlay.json"))


SET_KO = ("공용", "세트1", "세트2", "세트3")


def guide_lines(n: NextSteps) -> tuple[str, ...]:
    """[다음 특성] 줄. 게임 PC는 '환불'과 '찍기'로 시작하는 줄에 색을 입힌다"""
    if not n.steps:
        return ()
    first = n.steps[0]
    same = [s for s in n.steps if s.level == first.level]
    pick = lambda s: f" → {s.pick}" if s.pick else ""
    if len(same) == 1:
        s = first
        say = {"alloc": lambda: f"{s.ko}({SET_KO[s.to_set]}){pick(s)}", "refund": lambda: f"환불({SET_KO[s.from_set]}에서 빼기) {s.ko}",
               "move": lambda: f"공용 전환({SET_KO[s.from_set]}에서 빼고 {SET_KO[s.to_set]}로 다시 찍기) {s.ko}{pick(s)}"}[s.kind]()
        return (f"[다음 특성] L{s.level}: {say}",) + ((f"위치: {s.where}",) if s.where else ())
    out = [f"{s.ko}({SET_KO[s.from_set]})" for s in same if s.kind != "alloc"]
    into = [f"{s.ko}({SET_KO[s.to_set]}){pick(s)}" for s in same if s.kind != "refund"]
    parts = [f"환불 {len(out)}개"] * bool(out) + [f"찍기 {len(into)}개"] * bool(into)
    return (f"[다음 특성] L{first.level} 한꺼번에: " + " → ".join(parts),) + (("환불: " + ", ".join(out),) if out else ()) + (("찍기: " + ", ".join(into),) if into else ())


# ---- 창의 재료 ----

def _summary(c: CharacterSummary) -> bool:
    val = lambda k: c.now.values.get(k)
    paper = []
    for slot in SLOTS:
        it = c.gear.get(slot)
        lines = () if it is None else ((f"착용 레벨 {it.need_level}",) if it.need_level else ()) + tuple(x.text for x in it.lines if not x.hidden)
        paper.append(PaperSlot(slot, SLOT_KO[slot], it and (it.name or it.base), it and it.base, it and it.rarity, lines, None))
    head = WindowHeader(f"{base.config().character or c.character} {c.char_class} {c.level}", c.taken_at, False, tuple(val(k) for k in ("res.fire", "res.cold", "res.lightning", "res.chaos")), c.warnings, "Ctrl+`")

    def fn(s: Screen) -> Screen:
        was = {p.slot: p for p in s.window.paper}
        cards = {k: v for k, v in s.window.cards.items() if k not in was or was[k] in paper}       # 장비가 바뀐 칸의 카드는 옛것이다
        return replace(s, window=replace(s.window, header=head, paper=tuple(paper), cards=cards))
    change(fn)
    return _send_window()


def _judge_view(v: Verdict) -> JudgeView:
    """검색 조건의 줄(query.note)은 여기에만 보인다. 게임 위의 작은 판정 창은 v.extra만 그린다"""
    found = {e.search.url: e.search for e in ((v.price.best, *v.price.tried) if v.price else ()) if e.search}.values()
    said = tuple(line for r in found for line in r.query.note.splitlines())
    return JudgeView(v.title, v.at, v.lines, v.tiles, v.extra + said, tuple(JudgeLink(r.label, r.url, r.expect) for r in found), v.card)


# ---- 재산 ----

ROWS_MAX, DAYS_MAX = 80, 14


def _div(x: float) -> str:
    return f"{x:,.1f} div" if abs(x) >= 1 or not x else f"{x:.2f} div"


def _when(iso: str) -> str:
    return iso[5:16].replace("T", " ")


def wealth_view(w: Wealth) -> WealthView:
    tabs, unknown, unpriced = {t.tab for t in w.tabs}, sum(t.unknown for t in w.tabs), sum(t.unpriced for t in w.tabs)
    last = next((d for d in reversed(w.days) if d.day < w.at[:10]), None)
    if last is None:
        change = Tile("앞날보다", "아직 모름", "내일부터 견준다", "dim")
    elif set(last.tabs) != tabs:
        change = Tile(f"{last.day[5:]}보다", "견줄 수 없음", f"그날 읽은 탭: {', '.join(last.tabs)}", "dim")
    else:
        gain = w.div - last.div
        change = Tile(f"{last.day[5:]}보다", f"{'+' if gain > 0 else ''}{_div(gain)}", f"그날 {_div(last.div)}" + (f", 모름 {last.unknown}칸" if last.unknown else ""), "good" if gain > 0 else "bad" if gain < 0 else None)
    tiles = (Tile("합계", _div(w.div), f"1 div = {w.ex_per_div:,.0f} ex, 시세 {_when(w.prices_at)}", "accent"), change,
             Tile("합계에 못 넣은 것", f"모름 {unknown}칸", f"시세 없음 {unpriced}종", "bad" if unknown else "dim"),
             Tile("올려 둔 매물의 호가", "모름" if w.asking_div is None else _div(w.asking_div), ", ".join(([f"{w.asking_n}개"] if w.asking_div is not None else []) + ([f"{_when(w.asking_at)}에 봄"] if w.asking_at else []) + ["합계에 안 듦"]), "dim"))
    rows = tuple(WealthRow(x.ko, f"{x.n:,}개", "시세 없음" if x.div is None else _div(x.div)) for x in w.lines[:ROWS_MAX])
    if rest := w.lines[ROWS_MAX:]:
        rows += (WealthRow(f"그 밖의 {len(rest)}종", "", _div(sum(x.div or 0 for x in rest))),)
    return WealthView(1, str(int(time.time() * 1000)), base.now(), tiles,
                      tuple(f"{t.tab}: {_div(t.div)} · {_when(t.at)}에 읽음 · 모름 {t.unknown}칸 · 시세 없음 {t.unpriced}종" + (f" · 가려져 앞서 읽은 값 {t.kept}칸" if t.kept else "") for t in w.tabs), rows,
                      tuple(f"{d.day[5:]}: {_div(d.div)} ({', '.join(d.tabs)}" + (f", 모름 {d.unknown}칸)" if d.unknown else ")") for d in reversed(w.days[-DAYS_MAX:])))


# ---- 창고 검색식 ----

SEARCH = re.compile(r'"[^"\r\n]+"(?: +"[^"\r\n]+")*')      # 따옴표로 묶은 글들로만 된 값. 설명이 섞인 항목은 단추가 아니다


def search_view(t: WikiTopic) -> StashSearches:
    return StashSearches(1, str(int(time.time() * 1000)), base.now(), tuple(StashSearch(f.name, f.value) for f in t.facts if SEARCH.fullmatch(f.value)))


def show(what: OverlayCard | CharacterSummary | Verdict | NextSteps | TreeMarks | SlotCard | RunePrices | Death | DeathcapConfig | Wealth | WikiTopic) -> bool:
    ttl = base.config().overlay_ttl
    if isinstance(what, OverlayCard):
        return _put_slot(what.slot, what.title, what.lines, what.tiles, what.ttl_sec)
    if isinstance(what, NextSteps):
        return _put_slot("guide", None, guide_lines(what), (), ttl.get("guide", 43200))
    if isinstance(what, Death):
        return bool(what.before or what.after) and _put_slot("info", None, (f"사망 화면 저장: 전 {len(what.before)}장, 후 {len(what.after)}장",), (), ttl.get("death", ttl.get("info", 8)))
    if isinstance(what, Verdict):
        set_window(judge=_judge_view(what))
        seen = what.by == "game" and _put_slot("rare", what.title, what.lines, what.tiles, ttl.get("rare", 20), what.extra)
        return _send_window() or seen
    if isinstance(what, Wealth):
        what = wealth_view(what)
    if isinstance(what, WikiTopic):
        what = search_view(what)
    if isinstance(what, CharacterSummary):
        return _summary(what)
    if isinstance(what, SlotCard):
        change(lambda s: replace(s, window=replace(s.window, cards={**s.window.cards, what.slot: what})))
    elif isinstance(what, RunePrices):
        set_window(rune_prices=what)
    else:
        name = next((k for k, c in SAVED.items() if isinstance(what, c)), None)
        if not name:
            raise ToolError("bad_input", f"화면에 띄울 수 없는 것: {type(what).__name__}")
        base.write(base.var("screen", name), dto.dump(what))
        return bool(_send(name))
    return _send_window()


def done(request_id: str, ok: bool, msg: str) -> bool:
    row = RequestDone(ok, msg, base.now())
    change(lambda s: replace(s, window=replace(s.window, done=dict([*((k, v) for k, v in s.window.done.items() if k != request_id), (request_id, row)][-DONE_KEEP:]))))
    return _send_window()


# ---- 컨텐츠의 작은 창 ----

def _check(p: Panel) -> None:
    """그림의 크기와 색. 창은 그대로 믿고 그린다"""
    size = 0
    for m in p.marks:
        if m.kind != "image":
            continue
        if None in (m.x, m.y, m.w, m.h) or not (0 < m.w <= IMAGE_SIDE and 0 < m.h <= IMAGE_SIDE):
            raise ToolError("bad_input", f"그림 표시에는 x, y, w, h가 있어야 하고 w와 h는 {IMAGE_SIDE}까지다")
        try:
            png = base64.b64decode(m.png or "", validate=True)
        except ValueError:
            png = b""
        if not png.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ToolError("bad_input", "그림 표시의 png가 base64로 적은 PNG가 아니다")
        size += len(png)
    if size > IMAGE_MAX:
        raise ToolError("bad_input", f"그림이 너무 크다: {size // 1024}KB, 한도 {IMAGE_MAX // 1024}KB")


def _older(run: str, than: str | None) -> bool:
    return run.isdigit() and bool(than) and than.isdigit() and int(run) < int(than)


def panel(run: str, panel: Panel | None, ack: str | None) -> bool:
    if panel:
        _check(panel)
    go = False

    def fn(s: Screen) -> Screen:
        nonlocal go
        c = s.panel
        if _older(run, c and c.run) or (c and c.run == run and c.panel is None):      # 이미 닫았거나 새 창이 떴다
            return s
        mine = c and c.run == run
        body = panel or (c.panel if mine else None)
        if body is None:                                    # 보일 것이 아직 없다. 빈 채로 보내면 창이 닫힌다
            return s
        go = True
        return replace(s, panel=ContentFile(1, run, ack or (c.ack if mine else None), body))
    change(fn)
    return go and bool(_send("content.json"))


def close_panel(run: str | None) -> bool:
    go = False

    def fn(s: Screen) -> Screen:
        nonlocal go
        c = s.panel
        if run and _older(run, c and c.run):
            return s
        if run is None and (c is None or c.panel is None):
            return s
        go = True
        return replace(s, panel=ContentFile(1, run or c.run, None, None))      # 아직 아무것도 안 보낸 창([시작]만 누른 것)도 닫는다
    change(fn)
    return go and bool(_send("content.json"))


def plans(plans: IslePlans) -> bool:
    """지도 엔진에 넘길 배치. 앞에 보낸 것과 같아도 참이고, 못 보냈을 때만 거짓"""
    base.write(base.var("screen", "isle.json"), dto.dump(IsleFile(1, plans.id, dto.dump(plans))))
    return _send("isle.json") is not None


def temple(pic: str, view: TempleView | None, say: str | None) -> bool:
    """사원 콘솔 그림 하나의 답. 둘 다 None이면 창은 셈하는 중이라는 말만 지우고 앞의 표시를 그대로 둔다. 못 보냈을 때만 거짓"""
    base.write(base.var("screen", "temple.json"), dto.dump(TempleFile(1, str(int(time.time() * 1000)), base.now(), pic, view, say and say[:LINE_MAX])))
    return _send("temple.json") is not None
