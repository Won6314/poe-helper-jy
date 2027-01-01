"""게임 PC와 주고받는 파일의 모양(설계 5.11). pc와 게임 PC 프로그램만 읽는다. windows/dto.ps1은 여기서 뽑는다."""
from __future__ import annotations
from dataclasses import dataclass
from typing import Literal

from app.contracts import (CardLine, DeathcapConfig, IsleAsk, Panel, PanelPress, Rarity, RunePrices, Slot, SlotCard, TempleView, Tile, TreeMarks)


# -------- 서버 → 게임 PC --------

# → overlay.json. 살아 있는 칸 전부
@dataclass(frozen=True)
class OverlaySlot:
    id: str
    title: str | None
    lines: tuple[str, ...]
    tiles: tuple[Tile, ...]       # 있으면 lines 대신 이것과 extra를 그린다
    extra: tuple[str, ...]        # 타일 아래의 줄(Verdict.extra). 다른 칸은 ()
    exp: float                   # 끝나는 때(유닉스 초)

@dataclass(frozen=True)
class OverlayFile:
    v: int                        # 3
    id: str
    ts: str
    max_total: int                # 7. 넘으면 guide를 아래부터 줄인다
    hide_when_game_closed: bool
    slots: dict[str, OverlaySlot] # guide info rare

# → market.json. 도우미 창 전체
@dataclass(frozen=True)
class WindowHeader:
    character: str
    taken_at: str
    game_on: bool
    res: tuple[float | None, ...] # 화염, 냉기, 번개, 카오스. 못 쟀으면 None
    warnings: tuple[str, ...]
    hotkey: str

@dataclass(frozen=True)
class PaperSlot:                  # 장비 그림의 한 칸
    slot: Slot
    ko: str
    name: str | None              # 빈 칸이면 None
    base: str | None
    rarity: Rarity | None
    lines: tuple[str, ...]        # 착용 레벨과, 카드가 없을 때 보일 옵션
    card: SlotCard | None         # 제작 카드. 아직 못 만들었으면 None

@dataclass(frozen=True)
class JudgeLink:
    label: str
    url: str
    total: int | None

@dataclass(frozen=True)
class JudgeView:                  # 최근 판정
    title: str
    at: str
    lines: tuple[str, ...]
    tiles: tuple[Tile, ...]       # 있으면 lines 대신 이것과 extra를 그린다
    extra: tuple[str, ...]
    links:tuple[JudgeLink, ...]  # Verdict.price의 검색들
    card: tuple[CardLine, ...]

@dataclass(frozen=True)
class RequestDone:                # 창의 단추를 누른 결과
    ok: bool
    msg: str
    at: str

@dataclass(frozen=True)
class WindowView:
    v: int                        # 2 (퀘스트 탭을 뺀 판)
    id: str
    ts: str
    header: WindowHeader
    paper: tuple[PaperSlot, ...]  # 15칸. 캐릭터를 아직 못 받았으면 ()
    judge: JudgeView | None
    advice: str | None            # 늘 None. 조언은 없앴다(12-29). 칸이 없으면 그 전에 깔린 창이 '판이 다르다'며 파일을 통째로 안 받는다(wire.ps1의 Dto-Wrong)
    rune_prices: RunePrices | None
    done: dict[str, RequestDone]  # PcRequest.id → 결과. 최근 20개

# → wealth.json. 도우미 창의 [재산] 탭. market.json에 넣지 않는 까닭: 모르는 칸이 있으면 옛 창이 파일을 통째로 안 받는다(wire.ps1의 Dto-Wrong)
@dataclass(frozen=True)
class WealthRow:                  # 화폐 하나
    name: str
    n: str                        # "51개"
    value: str                    # "12.3 div", 시세가 없으면 "시세 없음"

@dataclass(frozen=True)
class WealthView:
    v: int                        # 1
    id: str
    ts: str
    tiles: tuple[Tile, ...]       # 합계, 앞날과의 차이, 못 센 것, 호가
    tabs: tuple[str, ...]         # 탭마다 한 줄
    rows: tuple[WealthRow, ...]   # 값이 큰 것부터
    days: tuple[str, ...]         # 새것부터

# → searches.json. [컨텐츠] 탭의 창고 검색식 단추. market.json에 넣지 않는 까닭은 wealth.json과 같다
@dataclass(frozen=True)
class StashSearch:
    name: str                     # 단추의 글
    text: str                     # 복사할 글

@dataclass(frozen=True)
class StashSearches:
    v: int                        # 1
    id: str
    ts: str
    rows: tuple[StashSearch, ...] # 비었으면 창은 묶음을 안 그린다

# → content.json. 컨텐츠의 작은 창
@dataclass(frozen=True)
class ContentFile:
    v: int                        # 1
    run: str | None
    ack: str | None               # 마지막으로 처리한 PanelPress.id. 창은 '전송 중'을 푼다
    panel: Panel | None           # None = 창을 닫는다

# → temple.json. 사원 콘솔을 찍은 그림 하나의 답
@dataclass(frozen=True)
class TempleFile:
    v: int                        # 1
    id: str
    ts: str
    pic: str                      # 어느 그림의 답인가(StashLine.name). 창은 콘솔이 그 뒤로 닫힌 적이 없을 때만 띄운다
    view: TempleView | None
    say: str | None               # 못 읽은 까닭. view와 say가 둘 다 None이면 카드를 집은 채 찍은 것이라 앞의 표시를 그대로 둔다

# → isle.json. 지도 엔진에 넘길 배치
@dataclass(frozen=True)
class IsleFile:
    v: int                        # 1
    id: int                       # 어느 청의 답인가(IsleAsk.id, 엔진을 다시 켜도 겹치지 않는다). 창은 지금 청의 것만 넘긴다
    plans: str                    # IslePlans의 JSON 글. 창은 읽지 않고 엔진의 /plans로 그대로 넘긴다


# -------- 게임 PC → 서버 --------

# ← clip.jsonl, stash.jsonl, req.jsonl의 한 줄, overlay.state.json
@dataclass(frozen=True)
class ClipLine:
    ts: str
    text: str

@dataclass(frozen=True)
class StashLine:                  # 클립보드에 들어온 창고나 사원 콘솔의 화면
    ts: str                       # 복사한 때
    name: str                     # stash\ 아래의 그림 이름

@dataclass(frozen=True)
class PcRequest:
    id: str
    ts: str
    kind: Literal["content", "isle"]
    press: PanelPress | None      # content일 때만
    ask: IsleAsk | None           # isle일 때만. 지도 엔진의 /ask가 준 글 그대로

@dataclass(frozen=True)
class PcStateFile:
    updated: str
    game_up: bool
    installed: str                # 깔린 파일들의 해시
    switches: dict[str, bool]
    last_error: str | None


OUT = {"overlay.json": OverlayFile, "market.json": WindowView, "wealth.json": WealthView, "searches.json": StashSearches,"content.json": ContentFile, "isle.json": IsleFile, "temple.json": TempleFile, "tree_overlay.json": TreeMarks, "deathcap.json": DeathcapConfig}
IN = {"clip.jsonl": ClipLine, "stash.jsonl": StashLine, "req.jsonl": PcRequest, "overlay.state.json": PcStateFile}
