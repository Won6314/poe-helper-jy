"""모듈 사이를 오가는 DTO의 정본. 표기 규칙은 설계 5.0이고 app/base/dto.py가 이 규칙으로 읽고 쓴다."""
from __future__ import annotations
from dataclasses import dataclass
from typing import Any, Literal

Slot = str      # weapon1 weapon2 weapon1_swap weapon2_swap helmet body gloves boots belt amulet ring1 ring2
                # flask1 flask2 charm1 charm2 charm3 gloves_jewel shield(방패 둘)  그리고 트리의 주얼 칸은 "jewel:24912"
Side = Literal["P", "S"]                                  # 접두, 접미
Rarity = Literal["Normal", "Magic", "Rare", "Unique", "Currency", "Gem", "Other"]
Element = Literal["fire", "cold", "lightning", "chaos"]
WeaponSet = Literal[0, 1, 2, 3]                           # 0 = 공용. 내 빌드는 1과 2만 쓴다. 3은 남의 빌드에 있다


# -------- 5.0 표기와 뽑는 법 --------

SLOT_KO = {"weapon1": "무기", "weapon2": "방패1", "weapon1_swap": "교체무기", "weapon2_swap": "방패2", "shield": "방패", "helmet": "투구", "body": "갑옷", "gloves": "장갑", "boots": "장화", "belt": "허리띠",
           "amulet": "목걸이", "ring1": "반지1", "ring2": "반지2", "gloves_jewel": "장갑주얼", "flask1": "생명력 플라스크", "flask2": "마나 플라스크", "charm1": "호신부1", "charm2": "호신부2", "charm3": "호신부3"}
SLOT_POB = {"weapon1": ("Weapon 1",), "weapon2": ("Weapon 2",), "weapon1_swap": ("Weapon 1 Swap",), "weapon2_swap": ("Weapon 2 Swap",), "shield": ("Weapon 2", "Weapon 2 Swap"), "helmet": ("Helmet",),
            "body": ("Body Armour",), "gloves": ("Gloves",), "boots": ("Boots",), "belt": ("Belt",), "amulet": ("Amulet",), "ring1": ("Ring 1",), "ring2": ("Ring 2",), "gloves_jewel": ("Gloves Jewel Socket 1",),
            "flask1": ("Flask 1",), "flask2": ("Flask 2",), "charm1": ("Charm 1",), "charm2": ("Charm 2",), "charm3": ("Charm 3",)}       # 트리의 주얼 칸 "jewel:24912"는 표에 없고 규칙이다: "Jewel 24912"
FITS = {"armour.helmet": ("helmet",), "armour.chest": ("body",), "armour.gloves": ("gloves",), "armour.boots": ("boots",), "armour.shield": ("shield",), "accessory.belt": ("belt",),
        "accessory.amulet": ("amulet",), "accessory.ring": ("ring1", "ring2"), "weapon.twomace": ("weapon1", "weapon1_swap"), "jewel": ("gloves_jewel",)}       # 거래소의 종류 → 끼울 수 있는 칸. 없는 종류는 못 끼운다


# -------- 5.1 아이템과 돈 --------

# ninja, market, value, ledger → 모두
@dataclass(frozen=True)
class Money:
    amount: float                 # 올린 그대로의 수. 0 이상
    currency: str                 # 닌자의 화폐 이름: "exalted" "divine" "chaos" …
    ex: float | None              # 그때의 시세로 바꾼 ex. 시세를 모르는 화폐면 None

# gamedata → 모두
@dataclass(frozen=True)
class ItemLine:                   # 접두나 접미 한 자리. 한 옵션이 두 줄로 보여도 한 자리다
    text: str                     # 한국어 글. 여러 줄 옵션은 \n
    en: str | None                # PoB가 읽는 영어 글. 못 옮겼으면 None(재기에 안 들어간다)
    stats: tuple[tuple[str, float | None], ...]   # (종류를 뗀 거래소 번호, 값). '방어도 % + 생명력'은 둘이다. 수가 없는 옵션의 값은 None
    kind: Literal["implicit", "explicit", "fractured", "desecrated", "crafted", "rune", "enchant"] | None   # None = 옛 기록이라 모름
    side: Side | None             # 접두·접미가 아닌 줄은 None
    tier: int | None              # 1이 최고. 모르면 None
    mod_id: str | None            # PoB의 옵션 이름: "IncreasedLife9"
    hidden: bool                  # 참 = 아직 안 드러난 훼손 옵션. 이때 stats는 ()

# gamedata → character, market, value, craft, judge, ledger
@dataclass(frozen=True)
class Item:
    rarity: Rarity
    name: str | None              # 마법·일반은 None
    base: str | None              # 한국어 베이스. 이름을 못 찾은 것은 None
    base_en: str | None
    category: str | None          # 거래소의 종류: "armour.gloves"
    ilvl: int | None              # 1~100
    need_level: int | None        # 착용 레벨
    quality: int | None           # 0~40. 글로 적은 것처럼 안 적혀 있으면 None
    sockets: int | None           # 증강 홈의 수. 0 = 없음, None = 모름(글로 적은 것)
    runes: tuple[str, ...]        # 박힌 것의 영어 이름
    corrupted: bool
    sanctified: bool
    identified: bool
    lines: tuple[ItemLine, ...]
    skills: dict[str, int]        # 이 아이템이 주는 스킬과 레벨 {"Anchor Drop": 20}
    count: int                    # 쌓인 수. 화폐가 아니면 1
    props: dict[str, float]       # 값을 바꾸는 그 밖의 수. 열쇠는 "지역 레벨" "젬 레벨" "보조 젬 칸"(부여 스킬의 것. 거래소 매물에만 있다)과 화면의 총 수치 "방어도" "회피" "에너지 보호막": {"지역 레벨": 80}. 기폭제로 바른 품질은 키우는 이름표를 붙여 "품질:fire"로 한 번 더 넣는다(글에 종류가 있을 때만)
    unknown: tuple[str, ...]      # 못 읽은 줄의 글
    raw_en: str | None            # PoB에 넣는 글. 끼울 수 없는 것은 None


# -------- 5.2 게임 자료 --------

# gamedata(엔진과 바깥에서) → cli · game-tables/<이름>.meta.json
@dataclass(frozen=True)
class TableInfo:
    v: int                        # 1
    name: str                     # "보스" "옵션 이름" "제작 비중" …
    source: str                   # 기준 출처 하나(주소나 PoB 파일)
    version: str | None           # 출처가 준 판. 판을 안 주면 None
    fingerprint: str              # 뽑아낸 값의 해시(sha1 앞 12자). 페이지 전체의 해시가 아니다
    fetched_at: str               # 마지막으로 받은 때
    changed_at: str               # fingerprint가 마지막으로 바뀐 때
    rows: int

# gamedata → market, content, value, cli
@dataclass(frozen=True)
class StatName:
    stat: str                     # "explicit.stat_3299347043"
    ko: str                       # "생명력 최대치 +#"
    en: str
    word: str | None              # 줄임말("생명"). 없으면 None

@dataclass(frozen=True)
class NameRow:                    # 화폐, 재료, 고유, 룬형태 보상의 이름
    id: str                       # 닌자의 이름. 고유는 영어 이름
    ko: str
    en: str
    group: str                    # "Currency" "Runes" "Unique" "Runeshape" …
    count: int | None             # 보상 한 줄의 수량. 보상이 아니면 None

@dataclass(frozen=True)
class NodeInfo:
    id: int
    ko: str
    en: str
    kind: Literal["small", "notable", "keystone", "attribute", "jewel", "ascendancy", "start", "image"]     # image = 그림뿐인 노드. 화면의 원과 맞출 때만 쓰고 찍을 수 없다
    x: float                      # PoB 트리의 자리
    y: float
    links: tuple[int, ...]
    lines_en: tuple[str, ...]
    locked: bool                  # 참 = 다른 노드나 전직이 있어야 열리는 노드

# engine.dump → gamedata의 표 만들기. PoB 자료 표 하나
@dataclass(frozen=True)
class PobTable:                   # 이름과 줄의 모양은 app/contracts.py 끝의 POB_TABLES에 있다
    name: str                     # POB_TABLES의 열쇠
    commit: str                   # PoB의 커밋
    rows: dict[str, Any]

# gamedata → setting
@dataclass(frozen=True)
class BossSpec:
    ko: str
    en: str
    page_level: int               # 아래 수를 적은 페이지의 지역 레벨
    life: float                   # 그 레벨의 체력(바 하나)
    armour: float                 # 그 레벨의 방어도
    res: dict[Element, float]     # %. 고유 등급의 값
    stun: float                   # 기절 한계의 배율
    source: dict[str, str]        # 필드마다의 출처 {"res": "https://poe2db.tw/us/…", "stun": "게임 데이터 1.0.0.5.3 …"}

# gamedata → craft
@dataclass(frozen=True)
class CraftOption:                # 어떤 베이스에 붙을 수 있는 옵션 한 등급
    mod_id: str
    ko: str
    side: Side | None             # None = 타락 인챈트(corrupted_options). craft_options의 것은 늘 접두나 접미다
    group: str                    # 같은 쪽(접두, 접미)의 같은 묶음은 함께 못 붙는다
    ladder: str                   # 한 옵션의 등급들. 최소 옵션 레벨과 등급 번호는 이것마다 센다. 한 묶음에 여럿일 수 있다(스킬 레벨)
    level: int                    # 이 아이템 레벨부터
    weight: float | None          # 붙는 비중. 비중을 모르는 베이스와 타락 인챈트는 None.0 = 저절로는 안 붙음(에센스, 합금, 훼손, 피의 징표로만)
    ranges: tuple[tuple[str, float, float], ...]      # (stat, 최소, 최대)

@dataclass(frozen=True)
class CraftRule:
    id: str                       # "exalted" "omen-of-the-sovereign" …. 에센스와 합금은 재료마다 한 줄: "규칙:재료"
    ko: str
    materials: tuple[tuple[str, int], ...]            # (닌자 이름, 개수)
    when: dict[str, Any]          # 쓸 수 있는 상태. 징조는 for(듣는 제작의 id들), 처음에 꺼 둔 제작은 off=true, 함께 쓰면 꺼 둔 제작도 켜는 징조는 opens=true, 얻을 수 없으면 gone=까닭과 출처, steps가 비면 reason. 기폭제는 stats(키우는 옵션)와 raises(그 이름표. Item.props의 "품질:<이름표>"와 같은 말). 확률을 모르는 제작은 may에 성공하면 무엇이 되는지만 적는다: [{do: add·replace·enchant·scale, …}]. replace는 고른 쪽(side)의 한 줄을 전용 옵션으로 바꿔 분열로 굳힌다
    steps: tuple[dict[str, Any], ...]                 # erase·add·mark·change·rarity(to="Magic"·"Rare"). erase의 mode="lowest"는 옵션 레벨이 가장 낮은 줄, add의 rerolls는 후보를 다시 뽑는 횟수. pool·extra·side_pool은 "normal"이나 {mod_id: 비중}, 유동체는 pairs=[[앞, 뒤], …], 단계마다의 p
    chance: Literal["certain", "weights", "uniform", "assumed", "unknown"]   # 확정, 비중표, 원문이 무작위라고만 함(똑같다고 봄), 출처 없는 추정, 모름
    source: str

# gamedata → content · game-tables/temple.json
@dataclass(frozen=True)
class TempleRoom:                 # 방 종류 하나
    ko: str                       # "대장간"
    names: dict[int, str]         # 등급 → 게임 화면에 뜨는 이름 {1: "청동세공실", 2: "방어구의 방"}. 있는 등급만
    kind: Literal["room", "restricted", "fixed"]          # 놓는 방, 놓는 데 조건이 있는 방, 처음부터 있는 방
    icon: str                     # 그림의 자리
    first_tier: int               # 놓았을 때의 등급. 1, 초월적 주둔지와 군단 주둔지는 2
    raised_by: tuple[tuple[tuple[str, ...], int], ...]    # (이 방들 가운데, 많아야 몇 개까지 하나마다 +1)
    becomes: dict[str, str]       # 옆에 이 방이 오면 → 이 방이 된다
    power: int                    # 등급을 올리는 데 드는 발전기 수. 0 = 동력을 안 씀

@dataclass(frozen=True)
class TempleRules:
    v: int                        # 1
    rooms: tuple[TempleRoom, ...]
    power_reach: tuple[int, ...]  # 발전기 1·2·3·4등급이 닿는 칸 수. 받는 방까지 센다
    follows: dict[str, str]       # 방 → 이 방의 등급을 따라간다
    apart: dict[str, tuple[str, ...]]     # 방 → 옆에 둘 수 없는 방
    single: tuple[str, ...]       # 하나뿐인 방
    medallions: dict[str, str]    # 메달리온(poe2db의 영어 이름) → 하는 일. 그림은 Medallion<열쇠>.webp
    sources: dict[str, str]       # 칸 → 어디서 왔나. 손으로 잰 칸은 "화면 2026-12-26 02:32"처럼 때까지

# gamedata → content · game-tables/expedition.json
@dataclass(frozen=True)
class ExpeditionRules:
    v: int                        # 1
    icons: dict[str, str]         # 아이콘 종류 → 견본 그림의 자리. 기폭장치와 체크포인트도 든다
    margin: dict[str, float]      # 종류 → 폭발 원 밖으로 더 닿는 거리(지도 픽셀)
    explosives: int               # 폭약의 기본 수. 15
    radius: float                 # 화면에서 반경을 못 읽을 때의 폭발 반경(가로 픽셀). 29.8
    reach: float                  # 놓는 거리(가로 픽셀). 95.6
    radius_scale: float           # 화면에서 읽은 폭발 반경에 곱하는 배율. 1 = 그대로
    reach_scale: float            # 놓는 거리의 배율
    sources: dict[str, str]


# -------- 5.3 유저세팅과 재는 조건 --------

@dataclass(frozen=True)
class TargetPick:                 # 누구를 상대로 재나. 적을 정하는 곳은 여기뿐이다
    name: str                     # 보스 이름, 또는 "지도 15등급"
    level: int                    # 상대의 레벨. 보스 페이지의 레벨과 다르면 PoB의 레벨표로 옮긴다
    res: dict[Element, float]     # 내가 정한 저항 %. 적은 원소만 자료의 값을 덮는다. {} = 자료 그대로, 넷 다 0 = '저항 0%'
    res_add: float                # 지도 모드: 원소 저항 +%. 없으면 0
    stun_inc: float               # 지도 모드: 기절 한계 +%
    damage_inc: float             # 지도 모드: 몬스터 피해 +%
    hits_as: Literal["normal", "boss", "pinnacle"]    # 적이 주는 피해는 보스마다의 자료가 없어 PoB의 세 등급 가운데 고른다
    curse_less: float | None      # 희귀 등급의 적에게 저주와 노출이 덜 듣는 정도 %. None = 자료 그대로(30). against가 "rare"인 장면에만 쓴다

@dataclass(frozen=True)
class GemLine:                    # PoB가 못 읽어 손으로 넣는 옵션 줄
    line: str                     # 영어 옵션 줄
    gem: str | None               # 재는 스킬에 이 젬이 있을 때만. None = 늘
    any_gem: str | None           # 어디든 이 젬이 켜져 있을 때만. None = 늘

@dataclass(frozen=True)
class Scene:                      # 잴 장면 하나
    name: str                     # "boss" "fresh" …
    about: str                    # 사람이 읽는 말
    against: Literal["boss", "mob", "rare"]       # rare = 잡몹 타겟이 희귀 등급일 때
    weapon_set: Literal[1, 2, 3]
    skill: str                    # 영어 스킬 이름
    part: dict[str, int]          # 스킬의 파트 {"PerfectStrikePlayer": 2}. 하나뿐이면 {}
    groups: tuple[str, ...]       # 켜는 조건 묶음의 이름
    toggles: tuple[str, ...]      # 이 장면에서만 켜는 스킬("cry")
    lines: tuple[GemLine, ...]
    trigger: str | None           # 보조 젬이 일으키는 스킬을 잴 때
    no_crit: bool                 # 참이면 치명타가 안 뜬 값

@dataclass(frozen=True)
class ResultRule:                 # 꺼낼 값 하나. key 하나에 식 하나, label 하나에 key 하나다. 같은 label이 둘이면 setting이 거절한다
    key: str                      # Measurement.values의 이름
    scene: str
    value: str                    # PoB output의 식: "MainHand.AverageHit"
    label: str                    # 모든 표가 쓰는 한국어 이름
    only_detail: bool             # 참이면 --detail일 때만 셈한다

@dataclass(frozen=True)
class LineSwap:                   # PoB가 못 읽는 줄을 읽는 줄로
    find: str                     # Lua 패턴
    put: tuple[str, ...]
    scenes: tuple[str, ...] | None        # None = 모든 장면
    where: Literal["node", "item"]

@dataclass(frozen=True)
class PobFix:                     # PoB 자료가 틀린 곳
    skill: str
    what: Literal["perStatLimit", "baseFlags"]
    put: dict[str, Any]
    why: str

@dataclass(frozen=True)
class MeasureRules:
    always: dict[str, Any]        # 늘 켜는 PoB 설정. 격노 수도 여기: {"multiplierRage": 30, …}
    groups: dict[str, dict[str, Any]]     # 이름 붙인 설정 묶음
    off_slots: tuple[str, ...]    # 효과를 끄는 칸 ("Flask", "Charm")
    toggles: dict[str, str]       # {"cry": "Cry"} 이름에 이 글이 든 스킬
    res_penalty: int              # 저항 페널티. -60
    scenes: tuple[Scene, ...]
    results: tuple[ResultRule, ...]
    lines: tuple[str, ...]        # 어느 장면에나 넣는 옵션 줄
    swaps: tuple[LineSwap, ...]
    fixes: tuple[PobFix, ...]
    assume: tuple[str, ...]       # 표 아래에 보일 가정

@dataclass(frozen=True)
class ScoreRule:                  # 견주는 표와 끼울지의 기준
    rows: tuple[str, ...]         # 표에 보일 값의 key 차례
    wear: tuple[str, ...]         # 오른 %를 1:1로 더할 key
    wear_min_pct: float           # 더한 값이 이 이상이면 끼우세요, -이 이하면 손해
    keep_res: bool                # 참이면 원소 저항이 75% 아래로 깨지는 것은 권하지 않는다
    belt_charms: int              # 허리띠의 호신부 칸이 이보다 적으면 견주지 않는다. 0 = 안 봄
    carry: Literal["fit", "as_is"]        # 새 장비에 끼고 있던 것의 룬과 품질 20%를 옮기나. 모든 툴이 이것을 따른다

@dataclass(frozen=True)
class GearGoal:                   # 찾거나 만들 장비 하나
    name: str                     # "장갑" "왼쪽반지" …
    slot: Slot
    bases: tuple[str, ...]        # 한국어 베이스
    ilvls: tuple[int, ...]
    implicit: str                 # 고정 옵션 조건. 없으면 ""
    prefix: tuple[str, ...]       # 한 글이 한 칸. 문법은 이 절 끝
    suffix: tuple[str, ...]
    worth_div: float              # 완성품 하나의 값
    allow: tuple[str, ...]        # 켤 재료(카오스와 유동체는 처음에 꺼져 있다)
    ban: tuple[str, ...]          # 끌 재료

@dataclass(frozen=True)
class TreeRule:                   # 트리 찾기의 기준
    raise_keys: tuple[str, ...]   # 올릴 값의 key. 비중은 weight
    floor: dict[str, float]       # `지금`(TreeAsk.floor_from)에서 잰 값의 몇 배 아래로는 안 된다 {"mobEHP": 0.8, "bossEHP": 1.0}
    floor_abs: dict[str, float]   # 이 수 아래로는 안 된다 {"ps": 14000000, "stun": 50}. 넘은 만큼은 점수가 없다
    enough: dict[str, float]      # 올릴 값의 충분한 선 {"ps": 10000000}. 올릴 값마다 있어야 한다. 1%당 점수가 선 근처에서 1쯤이고, 선에서 멀수록 급하게 달라진다(app/tree/score.py의 slope)
    weight: dict[str, float]      # 올릴 값의 비중 {"slam": 0.5}. 없는 key는 1
    put: dict[str, Any]           # 트리를 찾고 순서를 만들 때만 바꾸는 조건 {"mob.res.fire": 75}. 모양은 setting.resolve의 put과 같다
    keep: dict[int, WeaponSet | None]     # 빼지 않을 노드 → 이 세트에 찍힌 채로. None = 아무 세트
    ban: tuple[int, ...]          # 안 찍을 노드
    new_jewel: str                # 새로 여는 주얼 홈에 넣었다고 칠 주얼의 영어 글
    passive_points: int           # 레벨 말고 퀘스트로 받은 패시브 포인트
    set_points: int               # 무기 세트 포인트

@dataclass(frozen=True)
class ContentRule:                # 컨텐츠에서 무엇을 얼마나 치나
    expedition: dict[str, float]  # 아이콘 → 점수. 0이면 세지 않고 음수면 피한다
    temple: dict[str, float]      # 방 → 값. 등급이 하나 오를 때마다 절반씩 더한다
    temple_smithy3: float         # 대장간 III에 더하는 값

@dataclass(frozen=True)
class PickupTier:                 # 줍기 등급의 블록 하나. 한 등급이 여러 블록이면 같은 tier가 여럿이다
    tier: str                     # "T1"
    label: str
    match: tuple[str, ...]        # 필터 조건 줄
    style: tuple[str, ...]        # 필터 모양 줄
    high_only: str | None         # 이 등급을 반만 켤 때 남기는 조건

@dataclass(frozen=True)
class PickupRule:                 # 무엇을 줍나
    strictness: str               # "4-VERY-STRICT"
    stage: str                    # 지금 단계 "S4"
    tiers: tuple[PickupTier, ...]
    off: dict[str, tuple[str, ...]]       # 단계 → 끄는 등급. 끄는 것이 없는 단계도 ()로 넣는다. "T1-low"는 high_only가 아닌 것만
    area_from: dict[str, int]     # 단계 → 이 지역 레벨부터 저절로 끈다
    off_look: Literal["small", "hide"]
    hide_unique_below_chaos: float        # 베이스의 유니크가 모두 이 값(카오스)보다 싸면 그 베이스를 숨긴다. 5

# setting → 읽는 모듈 모두, cli · helper-settings/setting-<이름>.json
@dataclass(frozen=True)
class UserSetting:                # 사용자가 정하는 값은 모두 여기 있다
    v: int                        # 1
    name: str                     # "내빌드"
    boss: TargetPick
    mob: TargetPick
    rules: MeasureRules
    score: ScoreRule
    goals: dict[str, GearGoal]
    tree: TreeRule
    content: ContentRule
    pickup: PickupRule
    sell_min_ex: float            # 이 값 이상이면 팔기, 아래면 버리기. 1

# setting(gamedata.at_level의 답) → character, tree → engine
@dataclass(frozen=True)
class EnemySpec:                  # 타겟을 다 푼 것. 엔진은 이것만 보고 적을 만든다
    who: Literal["boss", "mob"]
    name: str
    level: int
    res: dict[Element, float]     # %. 내가 정한 값과 지도 모드까지 넣은 마지막 값
    armour: float | None          # None = PoB의 레벨표
    stun: float                   # 기절 한계의 배율(지도 모드까지 곱한 값). 보통 몹은 1
    hits_as: Literal["normal", "boss", "pinnacle"]    # PoB의 적 등급. 기본 피해, 관통, 고유 몹의 저주·노출 감소가 이것으로 정해진다
    damage: float                 # 그 기본 피해에 곱하는 배율. 1 = 그대로
    curse_less: float             # 희귀 등급일 때 저주와 노출이 덜 듣는 정도 %
    life: float | None            # 체력(바 하나). 모르면 None
    sources: dict[str, str]       # 칸 → 어디서 왔나: {"res": "poe2db", "armour": "poe2db 74 × PoB 레벨표", "damage": "PoB 최상위 보스 기본값"}

@dataclass(frozen=True)
class MeasureSetup:               # 엔진이 받는 재는 조건 전부. setting.resolve만 만든다
    setting: str                  # 유저세팅 이름
    key: str                      # enemies와 rules의 해시. 엔진 판은 engine이 더한다(Measurement.cond)
    label: str                    # 사람이 읽는 조건. 적의 이름, 레벨, 저항, 피해 등급이 늘 들어간다
    enemies: tuple[EnemySpec, EnemySpec]      # 보스, 잡몹
    rules: MeasureRules


# -------- 5.4 캐릭터 파일과 재기 --------

@dataclass(frozen=True)
class PartSource:                 # 바꿀 파츠를 어디서 가져오나
    kind: Literal["listing", "text", "character", "unique", "empty"]
    ref: str                      # listing "1328.1" · text 옵션 글이나 복사 글 · character "친구" · unique "영어 이름" · empty ""

@dataclass(frozen=True)
class Change:                     # 사람이 말한 변경 하나. 캐릭터 파일에 그대로 남아 다시 할 수 있다
    kind: Literal["item", "gem", "node", "anoint"]
    slot: Slot | None             # item, gem(한쪽 무기의 스킬만). "shield"는 방패1과 방패2 둘 다
    source: PartSource | None     # item일 때만
    got: Item | None              # 가져온 아이템. 부를 때는 None이고 swap이 채워 저장한다. redo는 거래소에 묻지 않고 이것을 쓴다
    paid: Money | None            # 매물이면 그 값. swap이 채운다
    skill: str | None             # gem: 어느 스킬의 젬인가(영어)
    gem_from: str | None          # gem: 뺄 젬. None = 더하기만
    gem_to: str | None            # gem: 넣을 젬. None = 빼기만
    gem_level: int | None         # None = 바꾸는 젬의 것을 잇거나 가장 높은 레벨
    gem_quality: int | None       # None = 바꾸는 젬의 것을 잇는다
    node: int | None              # node, anoint: 노드 번호
    node_set: WeaponSet           # node: 0 공용, 1~3
    node_pick: Literal["Strength", "Dexterity", "Intelligence"] | None    # node: 길에 새로 찍히는 능력치 칸에서 고를 것. None = 힘
    node_off: bool                # node: 참이면 뺀다
    as_is: bool | None            # item: None = 유저세팅 score.carry를 따른다. 참이면 이번만 옮기지 않는다

# engine → tree(읽기), tree → character → engine(통째로 바꾸기)
@dataclass(frozen=True)
class TreeSpec:                   # 트리 하나. 아무도 PoB 글에서 트리를 직접 읽거나 쓰지 않는다
    level: int                    # 이 트리를 찍는 캐릭터의 레벨. 통째로 바꿀 때 빌드의 레벨도 이것이 된다
    nodes: dict[int, WeaponSet]   # 찍은 노드 → 0 공용, 1~3
    attr: dict[int, str]          # 능력치 칸 → "Strength" …
    jewels: tuple[int, ...]       # 주얼이 든 홈
    fill: dict[int, str]          # 비어 있는 홈 → 넣었다고 칠 주얼의 영어 글. 읽을 때는 {}
    anoint: int | None            # 목걸이에 바른 노드

# character → engine
@dataclass(frozen=True)
class EngineChange:               # 엔진이 바로 할 수 있는 변경. 재는 조건을 바꾸는 종류는 없다
    kind: Literal["item", "empty", "gem", "node", "anoint", "quest", "tree"]
    slots: tuple[str, ...]        # PoB의 칸 이름 ("Gloves Jewel Socket 1",). 방패는 둘
    raw: str | None               # 아이템의 영어 글
    carry: bool                   # 끼고 있던 목걸이의 바르기와 장갑의 주얼 칸을 옮긴다
    fit_sockets: int | None       # 룬과 품질 20%를 옮길 때 새 아이템의 홈 수. None = 옮기지 않음
    fit_runes: tuple[str, ...]    # 새 아이템에 이미 박힌 룬
    corrupted: bool               # 참이면 홈과 품질을 안 바꾼다
    skill: str | None
    gem_from: str | None
    gem_to: str | None
    gem_level: int | None
    gem_quality: int | None
    node: int | None
    node_set: WeaponSet
    node_pick: str | None
    node_off: bool
    quest: tuple[str, str] | None # (보상 노드의 이름 "Tattoo of Ngamahu", 고른 보상 글). QuestPick의 name과 options다
    tree: TreeSpec | None         # tree일 때만: 트리를 이것으로 통째로

# engine → character. 이름은 영어와 번호다. 한국어로는 character가 옮긴다
@dataclass(frozen=True)
class EditResult:
    xml: str                      # 고친 PoB 파일
    carried: tuple[tuple[str, str], ...]  # (무엇, 영어 이름): ("anoint", "Easy Target") ("rune", "Iron Rune") ("lost_rune", …) ("quality", "20") ("sockets", "1>2")
    buy: tuple[tuple[str, int], ...]      # 옮기느라 새로 드는 재료 (영어 이름, 개수): ("Iron Rune", 2)
    points: int                   # 더 쓴 패시브 포인트. 줄었으면 음수

# character → engine, tree, cli · helper-autosave/characters/<이름>.json
@dataclass(frozen=True)
class CharacterFile:
    v: int                        # 1
    name: str                     # "지금" "지금+장갑주얼 1328.1" "친구"
    made_at: str
    made_by: Literal["account", "swap", "code", "ninja", "tree"]
    parent: str | None            # 어느 파일에서 바꿨나. 가져온 것은 None
    parent_at: str | None         # 그때 부모의 made_at. 지금 부모와 다르면 '바탕이 옛것'이라고 말한다
    changes: tuple[Change, ...]   # 부모에서 바꾼 것. 가져온 것은 ()
    carried: tuple[str, ...]      # 옮겼다고 치거나 가정한 것의 한국어 글. 트리면 "새 주얼 홈 2곳에 가정한 루비"
    buy: tuple[tuple[str, int], ...]      # 새로 드는 재료 (닌자 이름, 개수). character가 gamedata.name으로 바꿔 넣는다
    keep: Literal["named", "compare", "judge", "people"]    # 이름을 붙인 것 / 비교하며 생긴 것 / 복사 판정이 만든 것 / 닌자의 사람 목록에서 연 것(poe list에 안 나온다). 지우는 때가 다르다(6.9)
    setting: str                  # 이 캐릭터를 재는 유저세팅
    level: int
    char_class: str               # "타이탄"
    xml: str                      # PoB 빌드 글 전체. 장비, 젬, 트리, 퀘스트 선택이 모두 여기 있다

# engine → character, tree, live
@dataclass(frozen=True)
class Measurement:
    character: str
    cond: str                     # MeasureSetup.key + "/" + 엔진 판과 측정 코드의 해시. 다르면 견주지 않는다
    at: str
    values: dict[str, float]      # key → 값. 아래 '값의 이름'. 두 무기로 때리는 값에만 "hands.<key>"가 함께 있다: 2 = 무기마다 한 번씩 맞는 두 타격의 합, 1 = 한 타격(두 무기의 평균)
    missing: dict[str, str]       # 못 잰 key → 까닭. values에는 없다
    unread: tuple[str, ...]       # PoB가 못 읽은 영어 줄. 값에 안 들어갔다는 뜻이지 0이라는 뜻이 아니다
    detail: tuple[DetailRow, ...] | None      # --detail일 때만
    filled: bool                  # 참 = 저항을 상한까지 채웠다고 치고 잰 값. cond는 같다
    err: str | None               # 통째로 못 쟀으면 까닭. 이때 values는 {}

@dataclass(frozen=True)
class DetailRow:                  # 계산식의 항목 하나. 글은 영어고 한국어는 character가 채운다
    scene: str
    group: str                    # "physInc" "gainAsFire" …
    source: str                   # "item:Gloves" "node:64525" "gem:Stampede"
    line: str
    value: float

# engine → character
@dataclass(frozen=True)
class NumberRow:                  # 스킬 하나에 듣는 옵션 하나. 글은 영어고 한국어는 character가 채운다
    group: str                    # "firePen" "gainAsFire" "level" … 적의 저항은 "fireResCut"(우리가 깎은 것, 음수) "fireResLeft"(관통 앞에 남은 저항) "fireResInvert"(뒤집을 확률)
    source: str                   # "item:Gloves" "node:64525" "jewel:Dragon Shard" "gem:Stampede". "enemy:own" 따위는 fireResLeft를 이루는 몫
    line: str
    part: str | None              # 친화처럼 한 줄이 여러 옵션을 줄 때, 그 가운데 이 옵션의 글
    step: int | None              # 친화의 몇째 줄인가 = 그 종류의 장비가 이만큼 있어야 켜진다
    stat: str                     # PoB의 옵션 이름 "FireDamage"
    value: float                  # 지금 들어간 값. on이 거짓이면 켜졌을 때의 값이고 합에 안 들어간다. 참거짓 옵션(저항 무시)은 1
    on: bool
    when: tuple[str, ...]         # 붙은 조건. PoB의 이름 그대로 "HitRecently" "enemy:Ignited" "!Moving". 비면 상시
    raw: float | None             # 노드의 효과가 커졌으면 원래 값. 노출은 이 적에게 듣기 앞의 크기
    grown: tuple[tuple[str, float], ...]  # 무엇이 키웠나 (source, %)

@dataclass(frozen=True)
class AffinityCount:              # 친화 하나에 PoB가 센 장비 수
    line: str                     # "Grants Greater Molten Affinity"
    tag: str                      # "fire"
    items: int
    steps: int                    # 이 친화의 줄 수. items째 줄까지 켜진다

@dataclass(frozen=True)
class Numbers:                    # 한 캐릭터의 수치와 출처
    character: str                # 캐릭터 파일의 이름
    title: str                    # 표에 보일 이름. 닌자의 사람이면 그 캐릭터 이름
    weapon_set: int | None        # 그 스킬을 쓰는 무기 세트
    rows: tuple[NumberRow, ...]
    totals: dict[str, float]      # 종류 → PoB가 스스로 더한 값. 켜진 rows의 합과 맞아야 한다
    affinities: tuple[AffinityCount, ...]
    notes: tuple[str, ...]
    unread: tuple[str, ...]       # PoB가 못 읽은 줄
    err: str | None               # 못 쟀으면 까닭. rows는 ()

@dataclass(frozen=True)
class NumbersTable:
    skill: str
    about: str                    # 어떤 장면으로 쟀나
    setup: str                    # 재는 조건의 글. 적의 이름, 레벨, 저항이 들어간다
    people: tuple[Numbers, ...]
    show: tuple[str, ...]         # 보일 종류
    open: str | None              # 출처를 줄마다 볼 종류. None = 표만

@dataclass(frozen=True)
class CompareColumn:
    character: str
    price: Money | None           # 매물에서 온 파츠의 값을 모두 ex로 바꾼 합. 늘 currency="exalted"이고 amount와 ex가 같다. 올린 그대로의 값은 Change.paid에 있다. 매물이 없으면 None
    now: Measurement
    diff_pct: dict[str, float | None]     # 기준 대비 %. 못 재거나 기준이 0이면 None
    filled: Measurement | None    # 저항이 모자랄 때만: 상한까지 채웠다고 친 값
    wear: Literal["wear", "loss", "same", "broken_res", "few_charms"] | None  # None = 기준이 없는 세팅
    wear_pct: float | None        # ScoreRule.wear를 더한 값. broken_res여도 낸다
    notes: tuple[str, ...]        # 요구 미달, 착용 레벨, 옮긴 재료값, 가정한 것, 못 읽은 줄, 바탕이 옛것

# character → judge, tree, cli
@dataclass(frozen=True)
class CompareTable:
    base: Measurement
    base_notes: tuple[str, ...]   # 기준 캐릭터의 주의: 상한에 모자란 저항, 요구 능력치 미달
    setup: MeasureSetup           # 모든 열을 이 하나로 쟀다
    rows: tuple[tuple[str, str], ...]     # 보일 차례의 (key, 이름). 읽는 쪽은 이름을 스스로 짓지 않는다
    columns: tuple[CompareColumn, ...]    # 하나만 볼 때(poe compare 지금)는 ()
    changes: dict[str, tuple[str, ...]]   # 캐릭터 → 기준에서 바뀐 것(칸: 앞 → 뒤)

# engine → character → craft, cli · characters/weights.json. 열쇠는 (캐릭터 xml의 해시, 칸, cond, ScoreRule.wear, kinds)다
@dataclass(frozen=True)
class ModWeight:                  # 하나를 붙이거나 뺐을 때 나에게 얼마나 좋은가
    slot: Slot | None             # 노드면 None
    kind: Literal["mod", "rune", "anoint", "node"]
    stat: str                     # mod "explicit.stat_3299347043" · rune 룬의 영어 이름 "Iron Rune" · anoint와 node 노드 번호, 빼는 노드는 "-2645"
    text: str                     # engine은 영어, character가 한국어로 바꿔 준다
    tried: float                  # 붙여 본 수치(그 칸에 붙는 범위의 가운데). 노드는 0
    gain_pct: float               # ScoreRule.wear의 합이 오른 %
    cond: str

# character → pc, cli
@dataclass(frozen=True)
class CharacterSummary:
    character: str
    level: int
    char_class: str
    taken_at: str                 # 이 캐릭터를 받은 때
    gear: dict[Slot, Item]        # 빈 칸은 없다
    rows: tuple[tuple[str, str], ...]     # 보일 차례의 (key, 이름)
    now: Measurement
    warnings: tuple[str, ...]     # 상한에 모자란 저항, 요구 능력치 미달
    label: str                    # MeasureSetup.label. 어떤 적과 조건으로 잰 값인가
    setting: str                  # 잴 때 쓴 유저세팅의 이름

@dataclass(frozen=True)
class SkillInfo:
    id: str                       # PoB 안쪽 이름 "PerfectStrikePlayer"
    name: str                     # "Perfect Strike"
    weapon_sets: tuple[bool, bool, bool]
    parts: tuple[str, ...]
    kind: Literal["attack", "spell", "minion", "other"]
    hit: float | None             # 가장 단순한 조건의 한 타. 못 재면 None

@dataclass(frozen=True)
class QuestPick:                  # 고르는 퀘스트 보상 하나
    name: str                     # 트리에 있는 보상 노드의 이름 "Tattoo of Ngamahu"
    now: str                      # 지금 고른 것. 안 골랐으면 "None"
    options: tuple[str, ...]      # 고를 수 있는 보상 글

# engine → character, tree, setting
@dataclass(frozen=True)
class BuildSheet:                 # 재지 않고 파일에서 바로 아는 것
    level: int
    stats: dict[str, float]       # 파일의 설정 그대로 PoB가 보이는 능력치와 저항. 퀘스트를 맞추는 데만 쓴다
    skills: tuple[SkillInfo, ...]
    quests: tuple[QuestPick, ...]
    tree: TreeSpec

# engine → character. 젬 하나의 문구
@dataclass(frozen=True)
class GemText:
    name: str                     # PoB의 이름. 못 찾았으면 파일의 이름
    support: bool
    found: bool                   # 거짓 = PoB에 없는 젬
    parts: tuple[tuple[str, tuple[tuple[str, tuple[str, ...], tuple[tuple[str, tuple[int, ...]], ...]], ...]], ...]     # [(파트 이름, [(영어 줄, [내부 이름], [(PoB의 문구, 이름이 들어가는 빈칸들)])])]. 첫 파트의 이름은 ""

# gamedata → character. 옵션 하나를 문구의 틀로 읽은 것
@dataclass(frozen=True)
class ModText:
    line: str                     # 원문. 두 줄이 한 옵션이면 줄바꿈이 든다
    en: str                       # 틀 "+{0}% to Fire Resistance". 틀을 못 찾았으면 원문
    ko: str | None                # 한국어 틀. 없으면 None
    values: tuple[float, ...]     # {0}, {1} …의 수
    stats: tuple[str, ...]        # 게임의 내부 이름. ()이면 틀을 못 찾은 줄
    local: bool | None            # 그 장비에만 듣나(local_). None = 자료로 못 가름
    affix: str | None             # "접두" "접미" "고정" "룬" "인챈트" "분열" "훼손" "제작"을 파일에 있는 만큼. 없으면 None
    effect: str | None            # 이름뿐인 줄의 효과(마법사의 유산). 영어. 없으면 None
    kinds: tuple[str, ...]        # 분류. gamedata/option.py의 SORTS. ()이면 분류 안 됨

@dataclass(frozen=True)
class ModSource:                  # 합친 줄에 든 옵션 하나
    kind: Literal["gear", "jewel", "node", "gem", "rune"]
    name: str
    where: str                    # 장비 칸, 주얼 홈, 노드의 공용이나 세트, 젬을 끼운 스킬
    values: tuple[float, ...]
    line: str                     # 원문
    affix: str | None

@dataclass(frozen=True)
class AffinityStep:               # 친화의 효과 하나
    need: int                     # 이만큼 세어지면 켜진다
    text: str                     # 한국어가 없으면 영어
    en: str
    on: tuple[int, ...]           # 켜진 무기 세트. ()이면 안 켜졌다
    kinds: tuple[str, ...]        # 이 효과의 분류

@dataclass(frozen=True)
class Affinity:
    tag: str                      # 세는 이름표 "armour"
    items: dict[str, tuple[str, ...]]     # 무기 세트 "1", "2" → 세어진 장비들
    steps: tuple[AffinityStep, ...]       # 빈 차례는 뺐다

@dataclass(frozen=True)
class ModRow:
    no: int                       # 같은 파일이면 늘 같은 번호
    scope: str                    # 어디에 듣나: "캐릭터 전체" "무기 세트 1" "장갑: …" "젬 Shield Wall"
    text: str                     # 합친 수를 넣은 글. 한국어가 없으면 영어
    en: str
    values: tuple[float, ...]     # 합계. apart면 더하지 않은 수들
    apart: bool                   # 증폭과 감폭이라 더하지 않고 나란히 둔 줄
    stats: tuple[str, ...]        # 내부 이름. ()이면 원문 그대로인 줄
    unsure: bool                  # 장비 한정인지 자료로 못 갈라 그 장비에만 둔 줄
    actual: tuple[float, ...]     # 마법사의 유산만: 중복까지 셈해 실제로 들어가는 수. 같은 유산이 여럿이어도 한 번 들어간다. 아니면 ()
    sources: tuple[ModSource, ...]
    kinds: tuple[str, ...]        # 분류. 둘에 걸치면 둘 다. ()이면 분류 안 됨. 친화는 켜진 효과의 것
    affinity: Affinity | None     # 친화를 주는 줄만

@dataclass(frozen=True)
class GearStat:                   # 옵션이 아니라 아이템 자체에 적혀 보이는 수치
    where: str                    # 장비 칸
    name: str
    weapon_set: int               # 0 = 두 세트 모두
    values: dict[str, float]      # Armour Evasion EnergyShield Ward BlockChance, 무기는 PhysicalMin PhysicalMax … CritChance AttackRate. 0인 것은 없다. 품질, 룬, 그 장비에만 듣는 옵션이 든 값

@dataclass(frozen=True)
class ModTable:
    character: str
    gear: tuple[GearStat, ...]
    gear_totals: dict[str, dict[str, float]]      # 무기 세트 "1", "2" → 방어 수치의 합. 막기 확률은 더하지 않아 없다. 세트 2의 장비가 없으면 "1"만. find로 장비를 골랐으면 {}
    rows: tuple[ModRow, ...]
    open: int | None              # 출처를 펼칠 번호
    kind: str | None              # 이 분류만 남겼으면 그 이름
    gear_lines: int               # 장비와 주얼에서 읽은 옵션 줄의 수
    notes: tuple[str, ...]        # 문구를 못 찾은 줄, 없는 노드, 안 찍은 홈의 주얼

# engine → tree
@dataclass(frozen=True)
class NodeTable:                  # 고를 후보를 추리는 근사 표. 결과로 보이지 않는다
    base: dict[str, float]        # 열쇠는 "장면.칸". 칸은 hit ehp phys ele stun
    nodes: dict[int, dict[str, float]]    # 노드 → 넣거나 뺐을 때의 값들
    curves: dict[str, tuple[dict[str, float], ...]]       # 방어도, 막기, 명중, 생명력이 달라질 때의 꺾인 선
    failed: dict[int, str]        # 못 잰 노드 → 까닭. nodes에는 없다



# -------- 5.5 로그인, 매물, 닌자 --------

# account → cli · pob-engine/account/status.json
@dataclass(frozen=True)
class LoginState:
    v: int                        # 1
    state: Literal["없음", "기다림", "됨", "풀림"]
    until: str | None             # 출입증이나 기다림이 끝나는 때
    login_url: str | None         # 기다림일 때만. 사용자가 열 주소
    characters: tuple[str, ...]   # 계정의 캐릭터 이름

# account, ninja → character
@dataclass(frozen=True)
class ReceivedBuild:              # 밖에서 받은 빌드
    name: str
    account: str | None           # 남의 것을 닌자에서 받았을 때만
    char_class: str
    level: int
    taken_at: str
    xml: str                      # PoB 빌드 글. 닌자의 PoB 코드는 ninja가 풀어서 준다
    affinity_items: dict[str, int] | None     # 닌자가 친화의 종류마다 센 장비 수 {"fire": 5}. 닌자에서 받은 것이 아니면 None

@dataclass(frozen=True)
class StatNeed:                   # 옵션 조건 하나. 글을 이것으로 푸는 곳은 gamedata.needs 하나다
    stat: str                     # "explicit.stat_…" 또는 "pseudo.…"
    min: float | None
    max: float | None
    label: str                    # 사람이 쓴 말 "생명100"

# cli, value, craft, ledger → market
@dataclass(frozen=True)
class FindQuery:
    base: str | None              # 한국어 베이스
    category: str | None          # "accessory.ring"
    unique: str | None            # 고유 이름
    name: str | None              # 레어 이름의 글자
    seller: str | None            # "계정#번호"
    rarity: Literal["any", "nonunique", "rare", "magic", "normal", "unique"]
    need: tuple[StatNeed, ...]    # 모두 있어야
    some: tuple[tuple[int, tuple[StatNeed, ...]], ...]        # (n, 이 가운데 n개 이상)
    without: tuple[StatNeed, ...] # 있으면 뺌
    ilvl: tuple[int | None, int | None]
    corrupted: bool | None        # None = 안 가림
    desecrated: bool | None
    fractured: bool | None
    crafted: bool | None
    sockets_min: int | None
    quality_min: int | None
    armour_only: bool             # 방어도만 있는 장비
    listed_within: str | None     # "1day" "3days" "1week"
    price_ex: tuple[float | None, float | None]
    price_div: tuple[float | None, float | None] | None       # 디바인으로 올린 것만. 다른 화폐는 빠진다
    count: int                    # 받을 매물 수. 1~200
    patient: bool                 # 참 = 한도의 절반까지만 쓴다. 1분 넘게 걸리면 blocked
    note: str                     # 무엇을 찾나(기록용)
    props_min: dict[str, float]   # Item.props의 열쇠("지역 레벨" "젬 레벨" "방어도" "회피" "에너지 보호막") → 이 수 이상: {"젬 레벨": 19}. 없으면 {}
    sums: tuple[tuple[float, tuple[tuple[str, float], ...]], ...]     # (하한, (옵션 번호, 무게)들): 무게를 곱해 더한 합이 하한 이상. 룬을 뺀 원소 저항 합에 쓴다. 없으면 ()

# market → character, value, craft, ledger, cli · listings.db (한 줄에 하나)
@dataclass(frozen=True)
class Listing:
    no: str | None                # "1328.1" = 검색 1328의 첫째. 창고에서 꺼낸 것은 None
    id: str                       # 거래소의 매물 번호
    item: Item
    price: Money | None           # 값을 안 적은 매물은 None
    seller: str | None
    listed_at: str | None
    seen_at: str                  # 마지막으로 본 때
    alive: bool | None            # None = 다시 확인 안 함
    gold: int | None              # 살 때 드는 골드
    capped: bool | None           # 값 한도를 건 검색에서 왔나. 옛 기록은 None
    search: str                   # 이 매물을 가져온 검색의 표시(값 모델이 검색마다 나눠 배운다)
    url: str                      # 이 물건 하나만 나오는 주소

# market → value, craft, cli · finds/<번호>.json
@dataclass(frozen=True)
class FindResult:
    v: int                        # 1
    no: int
    at: str
    query: FindQuery | None       # None = 창고에서 고른 매물에 번호를 붙인 것
    total: int                    # 거래소가 말한 전체 수
    cut: bool                     # 거래소가 일부만 담아 줬나
    first_is_cheapest: bool       # 첫째가 최저가라고 믿어도 되나
    via: Literal["PoB", "카카오", "창고"]
    via_why: str | None           # 카카오로 간 까닭. 웹 화면(app/web)에서만 간다
    url: str
    listings: tuple[Listing, ...]
    note: str | None              # 이 결과에 붙는 덧말: number의 메모, 한도에 걸려 덜 받은 까닭. 없으면 None

# craft, value → cli, pc
@dataclass(frozen=True)
class ReadySearch:                # 누르기만 하면 되는 검색
    label: str
    command: str                  # 그대로 붙여 쓰는 명령 한 줄
    url: str                      # 브라우저로 여는 거래소 주소
    query: FindQuery
    expect: int | None            # 나올 것으로 보는 매물 수. 모르면 None

# market → cli · watch/<이름>.json
@dataclass(frozen=True)
class WatchReport:
    v: int                        # 1
    name: str
    checked_at: str
    same: int
    gone: int                     # 팔렸거나 내렸거나 다시 올림. 가를 수 없다
    lower: int
    higher: int
    listings: tuple[Listing, ...]

# market → ledger · 저장은 장부가 한다
@dataclass(frozen=True)
class Sale:
    key: str                      # 거래소 이력의 번호
    at: str
    item: Item
    price: Money

# market → cli
@dataclass(frozen=True)
class LimitState:
    policy: Literal["search", "fetch", "history", "search_pob", "fetch_pob"]
    used: int
    limit: int
    window_sec: int
    blocked_until: str | None

# ninja → market, value, craft, content, ledger · helper-autosave/ninja/prices.json
@dataclass(frozen=True)
class PriceTable:
    v: int                        # 1
    at: str                       # 받은 때
    ex_per_div: float
    ex: dict[str, float]          # 이름 → 1개의 ex. 표에 없으면 모름(0이 아니다)
    errors: dict[str, str]        # 못 받은 종류 → 까닭

# ninja → filter, value
@dataclass(frozen=True)
class UniquePrice:                # 유니크 하나의 시세. 이름과 베이스마다 한 줄이라 굴림이나 고른 옵션이 좋은 것의 값은 모른다
    name: str                     # 영어
    base: str                     # 영어. 룬벼림한 것은 "Runemastered …", "Runeforged …"로 따로 있다
    ex: float
    listings: int                 # 닌자가 센 매물 수. 몇 개뿐이면 값이 아니다
    corrupted: bool               # 참 = 타락한 것의 값
    options: int                  # 물건마다 다르게 붙는 옵션의 수. 여럿이면 어느 옵션이냐로 값이 크게 갈린다
    rolls: tuple[str, ...]        # 굴림이 있는 옵션의 영어 글 "+(2-3) to Level of all Melee Skills". 범위는 닌자가 본 것이라 게임의 것보다 좁을 수 있다
    skills: tuple[str, ...]       # 이 유니크가 주는, 레벨이 있는 스킬 "Level (11-19) Anchor Drop"
    at: str                       # 이 줄을 받은 때. 못 받은 종류는 표의 at보다 옛것이다

# ninja → filter, daemon, value · helper-autosave/ninja/uniques.json
@dataclass(frozen=True)
class UniqueTable:
    v: int                        # 1
    at: str                       # 받은 때
    chaos_ex: float | None        # 그때 1 카오스가 몇 ex. 모르면 None
    rows: tuple[UniquePrice, ...] # 표에 없으면 모름(0이 아니다)
    errors: dict[str, str]        # 못 받은 종류 → 까닭

# wealth → daemon, cli, web · helper-autosave/wealth/tabs/<탭>.json. 창고 화면 한 장에서 읽은 것
@dataclass(frozen=True)
class StashCell:                  # 물건이 있는 칸 하나. 빈 칸은 넣지 않는다. 가려져 빈 칸인지 모르는 칸은 넣는다(id도 n도 None)
    at: str                       # 칸의 자리 이름("a1", 자유 칸은 "free3")
    id: str | None                # 닌자의 화폐 이름. 무엇인지 모르면 None(모름)
    ko: str | None                # 한국어 이름. 모르면 None
    n: int | None                 # 개수. 못 읽었으면 None(모름)
    old: str | None               # 이 그림에서는 모름이라 앞서 읽은 값을 이어 쓰는 칸이면 그것을 읽은 때

@dataclass(frozen=True)
class StashRead:
    v: int                        # 1
    tab: str                      # "오브"
    at: str                       # 찍은 때
    cells: tuple[StashCell, ...]

# wealth → daemon, pc, cli, web. 탭마다 마지막으로 읽은 것을 지금 시세로 합친 것
@dataclass(frozen=True)
class WealthLine:
    id: str
    ko: str
    n: int
    div: float | None             # 모두의 값. 시세가 없으면 None이고 합계에 안 든다

@dataclass(frozen=True)
class WealthTab:
    tab: str
    at: str                       # 그 탭을 읽은 때
    div: float                    # 시세가 있는 것만
    unknown: int                  # 종류나 개수를 못 읽었고 앞서 읽은 것도 없는 칸
    unpriced: int                 # 시세가 없는 화폐의 종류 수
    kept: int                     # 이번에 가려져 앞서 읽은 값을 이어 쓴 칸. unknown에는 안 든다

@dataclass(frozen=True)
class WealthDay:                  # 그날 마지막으로 읽었을 때의 합계
    day: str                      # "2026-12-29"
    div: float
    tabs: tuple[str, ...]         # 그 합계에 든 탭. 앞날과 다르면 늘고 준 것을 견줄 수 없다
    unknown: int                  # 그때 못 읽은 칸. 앞서 읽은 값을 이어 쓴 칸도 센다

@dataclass(frozen=True)
class Wealth:
    v: int                        # 1
    at: str                       # 셈한 때
    prices_at: str                # 시세를 받은 때
    ex_per_div: float
    div: float                    # 탭들의 합계. 올려 둔 매물은 안 든다
    tabs: tuple[WealthTab, ...]
    lines: tuple[WealthLine, ...] # 탭을 합친 것. 값이 큰 것부터, 시세 없는 것은 끝에
    asking_div: float | None      # 올려 둔 매물의 호가를 더한 것. 팔린 돈이 아니다. 모르면 None
    asking_n: int                 # 그 매물 수
    asking_at: str | None         # 매물을 본 때
    days: tuple[WealthDay, ...]   # 오래된 것부터

# ninja → cli
@dataclass(frozen=True)
class UsageReport:
    title: str                    # "Titan+Perfect Strike · 반지"
    league: str
    taken_at: str
    sample: int                   # 센 사람 수
    rows: tuple[tuple[str, int, float], ...]      # (무엇, 몇, 비율 0~1)
    bias: str                     # 표본이 어디로 치우쳤나

# cli → ninja
@dataclass(frozen=True)
class PeopleQuery:                # 닌자에서 사람을 거르는 조건. 이름은 모두 닌자의 영어 그대로
    skills: tuple[str, ...]       # 모두 쓰는 사람
    char_class: str | None        # "Titan"
    items: tuple[str, ...]        # 모두 낀 사람. 고유 아이템의 이름
    without: tuple[str, ...]      # 하나도 안 낀 사람
    levels: tuple[int, int] | None
    gems: tuple[str, ...]         # 모두 쓰는 사람. 보조 젬까지 모든 젬의 이름
    keystones: tuple[str, ...]    # 모두 찍은 사람. 키스톤과 전직 노드의 이름
    anoints: tuple[str, ...]      # 목걸이에 모두 바른 사람. 노드의 이름. 닌자는 주얼이 준 노드도 여기에 넣는다
    affinities: tuple[str, ...]   # 창백한 군주의 요구에 모두 붙은 사람: "Greater Vitae Affinity"
    nodes: tuple[str, ...]        # 트리에서 모두 찍은 사람. 이름이나 번호. 닌자가 거르지 못해 캐릭터를 받아서 본다
    sort: str | None              # 이 스킬의 DPS가 큰 차례. None = 레벨이 높은 차례
    n: int                        # 받을 사람 수. 닌자는 한 번에 100명까지 준다

# ninja → cli, character → ninja
@dataclass(frozen=True)
class PersonRow:                  # 닌자가 안 준 값은 None(0이 아니다)
    name: str
    account: str
    level: int
    char_class: str | None
    dps: float | None             # sort로 정한 스킬의 것. 그 사람의 PoB 설정으로 잰 값이라 우리가 잰 값과 견주지 않는다
    life: float | None
    es: float | None
    ehp: float | None

@dataclass(frozen=True)
class PeopleList:
    id: str                       # "n7". 뒤의 명령이 이 목록을 이 번호로 부른다. 한 사람은 "n7.1"
    query: PeopleQuery
    league: str
    taken_at: str
    total: int                    # 닌자의 조건에 맞는 사람 수(nodes는 빼고 센다). rows는 그 가운데 앞의 n명이고, nodes가 있으면 받아 본 사람 가운데 그 노드를 찍은 사람만이다
    looked: int | None            # nodes를 보려고 캐릭터를 실제로 받아 본 사람 수. nodes가 없으면 None
    rows: tuple[PersonRow, ...]

# market → cli → gamedata
@dataclass(frozen=True)
class TradeNames:                 # 거래소가 주는 이름 목록
    at: str
    stats: dict[str, str]         # 옵션 번호 → 한국어 글
    bases: dict[str, str]         # 한국어 베이스 → 종류
    items: dict[str, tuple[str, str]]     # 화폐와 재료의 이름 → (한국어, 묶음)

# value, market → cli. 사람이 훑어보는 표. 다른 모듈은 읽지 않는다
@dataclass(frozen=True)
class TextTable:
    title: str
    columns: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]
    notes: tuple[str, ...]


# -------- 5.6 시세, 제작, 판정 --------

# value → craft, judge, cli
@dataclass(frozen=True)
class PriceEstimate:              # 값 하나와 그 근거
    kind: Literal["table", "model", "search", "salvage", "known_junk", "none"]
    ex: float | None              # 말할 값. 모르면 None
    lo: float | None              # 열에 여덟이 드는 폭(model), 가장 싼 값~셋째 값(search)
    hi: float | None
    enough: bool                  # 이 값을 믿고 순위를 매겨도 되나
    n: int                        # 근거 매물 수
    at: str                       # 근거가 언제 것인가
    why: str                      # 사람이 읽는 까닭
    search: ReadySearch | None    # 값을 본 검색. 못 찾았거나(none, 그 검색의 expect는 None) 검색 없이 정한 값이면 사용자가 직접 열어 볼 검색. 조건의 글은 query.note에 있다

# value → judge, cli · price-cache.json(1시간), 분류는 classes.json
@dataclass(frozen=True)
class PriceReport:
    v: int                        # 1
    label: str                    # "거대한 미트(레어, 81)"
    verdict: Literal["sell", "junk", "unknown"]
    best: PriceEstimate           # 말할 값
    tried: tuple[PriceEstimate, ...]      # 본 차례대로 전부. 어림과 검색이 다르면 둘 다 여기 남는다
    raw: Money | None             # 싼 매물의 올린 그대로의 값
    left_out: tuple[str, ...]     # 비슷한 것을 찾느라 뺀 옵션
    class_key: str | None         # 일반·마법의 분류. 쓰레기로 정할 때 쓴다. 레어는 None

# value → cli · relval/<부위>.json의 앞머리
@dataclass(frozen=True)
class ModelInfo:
    category: str
    at: str
    listings: int
    half_within: float            # 절반이 실제 호가의 몇 배 안인가
    factors: tuple[tuple[str, float, int], ...]   # (옵션, 몇 배, 매물 수)

# value →. 거래소에서 찾은 값만 모은다. 줍기 필터는 이것을 쓰지 않고 닌자의 표(UniqueTable)로 정한다
@dataclass(frozen=True)
class BaseUniques:                # 한 베이스에서 나올 수 있는 유니크와 그 값
    base: str                     # 한국어
    base_en: str
    at: str
    chaos_ex: float | None        # 그때 1 카오스가 몇 ex. 모르면 None(숨기지 않는다)
    rows: tuple[tuple[str, float | None, str | None], ...]    # (유니크 이름, ex, 모르는 까닭). ex가 None인 것이 하나라도 있으면 남긴다

# judge, cli → craft. 시작이 셋 가운데 하나다: 목표, 아이템, 매물 훑기
@dataclass(frozen=True)
class CraftAsk:
    goal: str | None              # 목표 이름이면 완성품에서 거꾸로
    setting: str                  # goal을 찾을 유저세팅의 이름. 명령에서 안 적으면 내빌드. goal이 없어도 내빌드로 적는다
    item: Item | None             # 아이템이면 이것을 더 올릴 길. goal과 함께 적으면 그 목표를 이 아이템에서 시작한다
    scan: FindQuery | None        # 살 재료를 훑을 때: 어느 베이스나 부위의, 얼마까지의 매물에서. count = 보일 수
    worth: PriceEstimate | None   # item의 지금 값(value.price의 best). 모르면 None(남는 돈을 셈하지 않는다)
    budget_ex: float              # 재료비 상한
    min_chance: float             # 0~1. 완성 확률이 이보다 낮은 길은 뺀다

@dataclass(frozen=True)
class CraftStep:
    materials: tuple[tuple[str, str, int], ...]   # (닌자 이름, 한국어, 개수)
    cost_ex: float                # 시세를 모르는 재료가 든 길은 아예 만들지 않으므로(unknown에 적음) 늘 수가 있다
    lose: tuple[str, ...]
    gain: tuple[str, ...]
    chance: float                 # 이 결과가 나올 확률 0~1
    assumed: bool                 # 참 = 확률이 출처 없는 우리 추정. 이런 단계가 있는 길은 guessed에만 들어간다

@dataclass(frozen=True)
class CraftWay:                   # 갈래에서 나올 수 있는 결과 하나
    chance: float                 # 0~1. 한 갈래의 것을 더하면 1이다
    gain: tuple[str, ...]
    lose: tuple[str, ...]
    next: int | None              # 이어지는 갈래의 자리(CraftPath.branches의 번호). 여기서 끝나면 None
    end: Literal["완성", "버림"] | None         # 여기서 끝나면 어떻게 끝나나. 이어지면 None

@dataclass(frozen=True)
class CraftBranch:                # 갈래 그림의 칸 하나: 이 아이템에 이것을 바른다
    have: tuple[str, ...]         # 이때 아이템의 줄들
    materials: tuple[tuple[str, str, int], ...]   # CraftStep과 같다
    cost_ex: float
    assumed: bool
    ways: tuple[CraftWay, ...]    # 확률이 큰 것부터

@dataclass(frozen=True)
class CraftPath:
    start: str                    # "지금 이 아이템", 매물이면 이름, 아직 매물이 없으면 시작 모양의 글("분열 생명120 장갑 79~82")
    listing: str | None           # 매물이면 번호 "1310.2". 이것으로 share, swap, ledger buy를 부른다
    buy_ex: float | None          # 시작 아이템의 값. 이미 가진 것은 0
    done: float                   # 완성할 확률 0~1
    cost_ex: float                # 실패까지 넣은 평균 재료비
    cost_high_ex: float | None    # 열 번에 한 번은 재료비가 이보다 많이 든다. 안 셌으면 None
    net_ex: float | None          # 평균 남는 돈. 셈하는 식은 6.7의 '남는 돈'. 값을 모르면 None
    lose: float | None            # 손해 볼 확률 0~1
    worst_ex: float | None        # 가장 망했을 때 남는 돈
    wear_pct: float | None        # 잘 풀렸을 때 내가 끼면 몇 % 좋아지나(끼워 잰 값). craft.worn이 채우고, 그 전이거나 못 끼우는 것은 None
    enough: bool                  # 값의 근거가 넉넉한가
    steps: tuple[CraftStep, ...]  # 잘 풀렸을 때의 차례
    branches: tuple[CraftBranch, ...]     # 갈래 그림. 0번이 시작이다. 안 만들었으면 ()

@dataclass(frozen=True)
class CraftChance:                # 확률을 모르는 제작에 거는 길. 남는 돈으로 줄 세우지 않고 paths, guessed와 섞지 않는다
    start: str                    # start, listing, buy_ex는 CraftPath와 같다
    listing: str | None
    buy_ex: float | None
    before: tuple[CraftStep, ...] # 운에 걸기 앞까지의 차례
    materials: tuple[tuple[str, str, int], ...]   # 운에 거는 제작의 재료
    cost_ex: float
    luck: str                     # 어디가 운인지
    candidates: tuple[str, ...]   # 나올 수 있는 것. 많으면 앞의 것만
    done_after: float | None      # 성공한 뒤 완성할 확률 0~1. 안 셌으면 None
    left_ex: float | None         # 성공한 뒤 더 드는 재료비 평균. 안 셌으면 None

@dataclass(frozen=True)
class CraftTry:                   # "이러면 비싸진다"는 예상 하나와 거래소에서 확인한 값
    path: CraftPath               # 예상대로일 때의 길
    made: Item                    # 남는 돈에 가장 크게 보태는 결과
    gain: tuple[str, ...]         # 그 결과에 새로 붙은 것
    chance: float                 # 그 결과로 끝날 확률 0~1
    ex: float                     # 그 결과의 예상 값
    up_ex: float                  # 지금보다 비싸지는 결과들이 보태는 평균. 확인한 값으로 다시 셈할 때 쓴다
    seen: PriceEstimate | None    # 찾은 값. None = 아직 안 찾음
    net_ex: float | None          # 찾은 값으로 다시 셈한 평균 남는 돈. None = 안 찾았거나 견줄 매물이 없음

# craft → judge, cli · helper-autosave/craft/<id>.json
@dataclass(frozen=True)
class CraftPlan:
    v: int                        # 1
    id: str                       # ask와 inputs의 해시 앞 16자. 입력이 하나라도 다르면 이름도 다르다
    ask: CraftAsk
    inputs: dict[str, str]        # 답을 바꾸는 것들의 표시. 열쇠는 prices model stock weights rules 다섯(6.7)
    at: str
    state: Literal["다 풂", "더 푸는 중", "못 풂"]    # 더 푸는 중이면 아래 셋은 ()다. 덜 푼 차례를 답으로 보이지 않는다
    why: str | None               # 못 풀었거나 길이 없거나 남는 돈을 셈하지 않은 까닭
    filled: str | None            # 매물을 채웠으면 무엇을 했는지 한 줄. 안 채웠으면 None
    scale: float | None           # 지금 값 ÷ 지금 값의 어림. 결과의 어림에도 이것을 곱했다. 목표에서 시작했거나 셈하지 않았으면 None
    paths: tuple[CraftPath, ...]  # 출처 있는 확률로만 된 길. net_ex가 큰 것부터
    guessed: tuple[CraftPath, ...]        # 추정 확률이 든 길. 화면에 늘 '추정'이라고 붙는다
    possible: tuple[CraftChance, ...]     # 확률을 모르는 길. 없으면 ()
    tries: tuple[CraftTry, ...]   # 아이템을 올리는 길만: 결과가 서로 다른 예상. 많이 남을 것부터. craft.prove를 지나면 찾아본 것만 남고, 남는 것이 있으면 맨 뒤다
    wear: tuple[CraftPath, ...]   # 내가 낄 때 좋은 길 셋까지. wear_pct가 큰 것부터. 남는 돈이 음수여도 된다. craft.worn이 채우고, craft.solve의 답에서는 늘 ()
    searches: tuple[ReadySearch, ...]     # 사면 되는 것의 검색. 길을 다 찾은 다음 묶어서 만든 가장 적은 수
    used: tuple[int, ...]         # 이미 해 본 검색 번호
    finished: ReadySearch | None  # 완성품을 바로 사는 검색. 아이템을 올리는 길이면 None
    unknown: tuple[str, ...]      # 셈하지 못한 제작과 까닭: "바알 오브: 확률을 모름", "…: 재료 값을 모름"

# craft → cli
@dataclass(frozen=True)
class OptionOdds:
    base: str
    ilvl: int
    side: Side | None             # None = 양쪽
    rows: tuple[tuple[str, int | None, float], ...]       # (옵션, 등급, 확률 0~1)
    weight_total: float | None    # None = 이 베이스는 비중을 모름. 이때 rows는 ()

@dataclass(frozen=True)
class CardLine:                   # 제작 카드의 한 줄
    kind: Literal["mod", "head", "path", "row", "note"]   # 옵션, 묶음 제목, 제작 하나, 그 결과, 덧글
    text: str                     # mod면 옵션 이름
    side: Side | None             # mod일 때만
    tier: str | None              # "T1/9"
    value: str | None             # "69%"
    tag: str | None               # "분열" "훼손" "제작"

# craft → pc. 장비 칸의 제작 카드 · helper-autosave/craft/slots.json
@dataclass(frozen=True)
class SlotCard:
    slot: Slot
    title: str
    lines: tuple[CardLine, ...]   # 옵션 표와 확정 강화. 견줄 값이 없어 남는 돈은 셈하지 않는다
    prices_at: str                # 어느 재료 시세로 만들었나

# live, cli → judge, ledger
@dataclass(frozen=True)
class Clip:
    id: str                       # 글의 해시 앞 16자
    at: str
    text: str
    by: Literal["game", "llm"]    # llm이면 화면에 띄우지 않는다

@dataclass(frozen=True)
class Tile:                       # 화면의 작은 칸
    k: str                        # "시세"
    v: str                        # "팔기 9 ex"
    sub: str | None               # "1,165건"
    tone: Literal["good", "bad", "dim", "accent"] | None

# judge → pc, cli · verdicts/<날짜>.jsonl
@dataclass(frozen=True)
class Verdict:
    v: int                        # 1
    clip_id: str
    at: str
    by: Literal["game", "llm"]
    title: str                    # 화면에 보일 이름
    label: str | None             # 끼워 본 조건(MeasureSetup.label). 끼울 수 없는 것이면 None
    lines: tuple[str, ...]        # 화면의 줄. judge가 다 만들고 pc는 놓기만 한다
    tiles: tuple[Tile, ...]
    price: PriceReport | None     # None = 시세를 못 구함. 까닭은 missing
    slot: Slot | None             # wear가 어느 칸의 것인가. 반지는 나은 쪽
    wear: CompareColumn | None    # None = 끼울 수 없는 것
    craft: CraftPlan | None       # None = 아직이거나 해당 없음. 나중에 오면 같은 clip_id로 다시 보낸다
    card: tuple[CardLine, ...]    # 옵션 표와 제작 길. craft가 오기 전에는 옵션 표만
    missing: dict[str, str]       # {"price": "한도 17:20까지"}
    extra: tuple[str, ...]        # 타일에 없어서 타일 아래에 글로 그릴 줄: "잘 풀리면 지금 낀 것보다 …". 타일이 있으면 lines는 안 그려진다. 없으면 ()


# -------- 5.7 트리 --------

# cli → tree
@dataclass(frozen=True)
class TreeAsk:
    name: str                     # 결과의 이름
    start: str                    # 출발 캐릭터 파일
    level: int                    # 몇 레벨의 포인트로
    sets: Literal["all", "set2"]  # set2 = 공용과 세트 1은 묶어 둔다
    lock: tuple[int, ...]         # 꼭 넣을 노드
    lock_all: bool                # 참 = 끝까지 잠근다. 거짓 = 잠그고 찾은 뒤 풀고 다시 찾는다
    ban: tuple[int, ...]          # TreeRule.ban에 더할 것
    anoint: int | None            # 이 노드를 바른 것으로 치고, 트리에서 빠지는 칸을 다시 채운다
    swap_only: bool               # 참 = 묶음 1~3개 교체까지만(바르기를 여럿 볼 때)
    keep_all: bool                # 참 = 출발 트리에 찍힌 것은 빼지 않고 남은 포인트만 더 찍는다
    minutes: float                # 시간 상한
    floor_from: Literal["now", "start"]   # 하한(TreeRule.floor)과 점수의 0점. now = `지금`을 같은 세팅으로 잰 값, start = 출발 캐릭터의 값. 명령의 처음 값은 now

# tree → cli · tree/<이름>/result.json
@dataclass(frozen=True)
class TreeResult:
    v: int                        # 1
    ask: TreeAsk
    character: str                # 찾은 트리가 든 캐릭터 파일의 이름 "트리 <이름>"
    table: CompareTable           # 기준은 출발 캐릭터 그대로다. 레벨이 다르면 더 든 포인트 수를 notes에 적는다
    added: tuple[int, ...]
    removed: tuple[int, ...]
    measured: int                 # PoB로 잰 횟수
    stopped: Literal["더 나아지지 않음", "시간"]

@dataclass(frozen=True)
class TreeStep:
    n: int                        # 1부터
    level: int
    kind: Literal["alloc", "refund", "move"]      # move = 세트에서 공용으로 옮기기
    node: int
    ko: str
    to_set: WeaponSet | None      # refund는 None
    from_set: WeaponSet | None    # alloc은 None
    where: str                    # 게임에서 찾는 말
    pick: str | None              # 찍을 때 고를 것("힘"). 없으면 None

# tree → tree(next) · tree/orders/<캐릭터>.json, 화면에 쓰는 것은 tree/plan.json
@dataclass(frozen=True)
class TreePlan:
    v: int                        # 1
    goal: str                     # 최종 트리가 든 캐릭터 파일
    via: dict[int, str]           # 거쳐 갈 레벨 → 캐릭터 파일. 없으면 {}
    lock: tuple[int, ...]         # 지금 레벨에서 먼저 찍을 노드
    made_at: str
    steps: tuple[TreeStep, ...]

# tree → pc, cli
@dataclass(frozen=True)
class NextSteps:
    passive_left: int             # 남은 패시브 포인트
    set_left: tuple[int, int]     # 세트 1, 2에만 더 찍을 수 있는 수
    done: int
    total: int
    steps: tuple[TreeStep, ...]   # 아직 안 한 것 가운데 앞의 여섯. 다 했으면 ()
    why_none: str | None          # 비었을 때의 까닭("순서표가 없다")

@dataclass(frozen=True)
class TreeMark:                   # 트리 화면의 표시 하나
    id: int
    x: float
    y: float
    t: Literal["ClassStart", "Keystone", "Normal", "Notable", "OnlyImage", "Socket"]
    kind: Literal["refund", "move", "alloc"]
    from_: int                    # 있던 세트. 없었으면 -1. JSON 이름은 "from"
    to: int                       # 갈 세트. refund면 from_과 같다(지금 게임 PC 프로그램의 약속)
    step: int                     # 순서표의 번호. 순서표에 없으면 999
    ko: str

# tree → pc → 게임 PC
@dataclass(frozen=True)
class TreeMarks:
    v: int                        # 2 (지금 게임 PC의 판)
    ts: str
    nodes_x: tuple[float, ...]    # 트리 전체의 점(화면에서 자리를 맞추는 데 쓴다)
    nodes_y: tuple[float, ...]
    nodes_r: tuple[float, ...]    # 끌기를 막는 크기(그려진 테두리의 반지름, 트리 자리의 단위). 0 = 누를 수 없는 그림
    edges_a: tuple[int, ...]      # 선의 양 끝(위 목록의 차례)
    edges_b: tuple[int, ...]
    markers: tuple[TreeMark, ...]
    counts: dict[str, int]        # 열쇠는 refund move alloc 셋


# -------- 5.8 게임 상태와 게임 PC --------

# pc → live, daemon
@dataclass(frozen=True)
class PcMessage:
    f: Literal["log", "clip", "stash", "isle", "beat", "hello", "lost"]  # stash = 클립보드에 창고나 사원 콘솔의 화면이 들어옴(사원이면 이름이 -temple.png로 끝난다). isle = 지도 엔진이 폭약 자리를 청함. lost = 끊김, 늘 마지막에 온다
    o: int | None                 # log일 때: 여기까지 읽었다(바이트)
    ts: str | None                # clip, stash, isle이 생긴 때
    t: str | None                 # log의 줄, clip의 아이템 글, stash의 그림 이름(pc.fetch_stash에 준다)
    game: bool | None             # beat일 때: 게임이 켜졌나
    isle: IsleAsk | None          # isle일 때: 청한 것. 데몬이 content.isle_ask에 넘긴다

# live → daemon, content, cli · helper-autosave/live.json
@dataclass(frozen=True)
class LiveState:
    v: int                        # 1
    log_offset: int               # 여기까지 읽었다. 다시 켜면 이어 읽는다
    connected: bool               # 게임 PC와 이어져 있나. lost가 왔거나 seen_at이 60초를 넘으면 거짓
    game_on: bool                 # connected이고 마지막 beat가 켜짐이었나
    seen_at: str                  # 마지막 신호
    level: int | None
    area_id: str | None
    area: str | None
    area_level: int | None
    area_seed: int | None         # 같은 자리로 돌아왔는지 가른다
    town: bool
    entered_at: str | None
    deaths_today: int
    other_character: bool         # 다른 캐릭터로 하는 중이면 참. 내 캐릭터에 적지 않는다

# live → character, daemon, cli · events/<날짜>.jsonl
@dataclass(frozen=True)
class GameEvent:
    ts: str                       # 게임 로그의 시각. 모양은 다른 시각과 같다
    kind: Literal["game_on", "game_off", "level", "area", "death", "node", "points", "clip", "system"]
    data: dict[str, Any]          # node {"op", "sid", "name", "character"} · area {"id", "name", "level", "seed", "town"} · level {"level"} · death {"area_id", "area", "area_level", "level"} · clip {"id", "text"} · points {"n", "weapon_set"} · system {"what", "text"}

# live → pc, cli · deathcap/deaths.jsonl
@dataclass(frozen=True)
class Death:
    v: int                        # 2 (1은 그림이 files 하나였다. 읽을 때 after로 본다)
    key: str                      # "20261227-145209" 로그 시각
    at: str
    area: str
    area_level: int
    level: int
    before: tuple[str, ...]       # 죽기 전 그림, 이른 것부터. 이름의 수는 사망 줄을 읽기 몇 ms 앞인가
    after: tuple[str, ...]        # 죽은 뒤 부활까지의 그림, 이른 것부터. 이름의 수는 몇 ms 뒤인가
    done: bool                    # 더 받을 그림이 없다. 그림이 0장이어도 참이 된다
    why: str | None               # "찍는 중" "캡처가 꺼져 있음" "12장을 건너뜀(…)". 다 찍혔으면 None
    now: Measurement | None       # 그때의 값. 잰 적이 없으면 None

# live → pc → 게임 PC deathcap.json
@dataclass(frozen=True)
class DeathcapConfig:
    v: int                        # 2
    pattern: str                  # 내 사망 줄의 .NET 정규식
    revive_pattern: str           # 부활한 줄의 .NET 정규식. 여기까지 찍는다
    before_ms: int                # 죽기 전 이만큼. 0이면 전은 안 찍는다
    before_every_ms: int
    after: tuple[tuple[int, int], ...]      # (사망 뒤 이 ms까지, 이 ms마다)
    keep_deaths: int
    foreground_only: bool         # 게임 PC는 늘 참으로 다룬다
    format: Literal["jpg"]
    log: str                      # 게임 로그의 자리

# cli → pc. pc say가 띄우는 글
@dataclass(frozen=True)
class OverlayCard:
    slot: Literal["guide", "rare", "info"]
    title: str | None
    lines: tuple[str, ...]        # ()면 그 칸을 지운다
    tiles: tuple[Tile, ...]
    ttl_sec: int

# content → pc. 컨텐츠의 작은 창
@dataclass(frozen=True)
class PanelLine:
    text: str
    tone: Literal["good", "bad", "dim", "strong"] | None

@dataclass(frozen=True)
class PanelButton:
    id: str
    text: str
    main: bool

@dataclass(frozen=True)
class PanelChoice:
    id: str
    text: str
    note: str
    on: bool

@dataclass(frozen=True)
class PanelMark:                  # 자리는 높이 1080 화면의 픽셀. image는 늘 맨 밑에 그린다
    kind: Literal["dot", "num", "line", "text", "image"]
    x: float | None               # line이면 None. image는 왼쪽 위
    y: float | None
    n: int | None                 # num일 때만
    text: str | None              # text일 때만
    color: str | None             # "#ff60ff". None = 기본색
    points: tuple[tuple[float, float], ...]       # line일 때만. 아니면 ()
    w: float | None               # image일 때만. 2400까지
    h: float | None
    png: str | None               # image일 때만: 투명 PNG의 base64. 한 Panel에 모두 합쳐 300KB까지

@dataclass(frozen=True)
class PanelAnchor:                # 표시가 지도를 따라가는 기준
    icon: str
    x: float
    y: float

@dataclass(frozen=True)
class PanelPick:                  # 한 점을 묻는다
    id: str
    text: str

@dataclass(frozen=True)
class Panel:
    title: str
    lines: tuple[PanelLine, ...]
    progress: float | None        # 0~100. None = 막대 없음
    busy: bool                    # 참 = 도는 표시
    buttons: tuple[PanelButton, ...]
    choices: tuple[PanelChoice, ...]
    marks: tuple[PanelMark, ...]
    anchors: tuple[PanelAnchor, ...]
    pick: PanelPick | None

# pc → content
@dataclass(frozen=True)
class PanelPress:
    content: Literal["expedition"]
    run: str                      # 이 창의 번호. [시작]마다 새로
    id: str                       # 요청 번호. 처리한 뒤 ack로 돌려준다
    op: Literal["start", "press", "end"]
    button: str | None            # 버튼, 고른 줄, pick의 id
    x: float | None               # 한 점을 찍었을 때. 지도가 밀린 거리(shift)를 게임 PC가 이미 뺀 값이다
    y: float | None
    shift: tuple[float, float] | None     # 그 순간 지도가 밀린 거리. 모르면 None
    cancel: bool

# pc → filter, cli
@dataclass(frozen=True)
class PcStatus:
    at: str
    reachable: bool
    game_on: bool | None          # 닿지 못했으면 None
    installed: str | None         # 깔린 판(파일들의 해시)
    switches: dict[str, bool]     # 열쇠는 tree judge info deathcap timer sound 여섯. 게임 PC가 주인이다
    filter_loaded: str | None     # 게임이 마지막으로 읽은 필터 파일
    last_error: str | None



# -------- 5.9 컨텐츠 --------

# 게임 PC의 지도 엔진(/ask) → pc(PcMessage.isle) → daemon → content.isle_ask. 자리는 모두 지도 좌표: 쌓기를 시작한 첫 프레임의 게임 화면 픽셀(높이 1080)
@dataclass(frozen=True)
class IsleAsk:                    # 이 지도에서 폭약 자리를 찾아 달라. 엔진이 준 칸 그대로다
    id: int                       # 청의 번호. 답이 이 번호로 돌아간다. 엔진을 다시 켜면 처음부터 셀 수 있어 새 청인지는 seed와 함께 본다
    seed: int                     # 섬
    bomb: tuple[float, float]     # 기폭 장치
    icons: tuple[tuple[str, float, float], ...]       # (종류, x, y)
    must: tuple[int, ...]         # 꼭 넣을 것. icons의 차례(0부터)
    n: int                        # 폭약의 수
    radius_pct: float             # 폭발 반경에 더하는 %. 0 = 그대로
    reach_pct: float              # 놓는 거리에 더하는 %
    origin: tuple[int, int]       # 벽 그림의 왼쪽 위
    w: int
    h: int
    wall: str                     # w × h인 1비트 PNG의 base64. 1이 벽. 사람이 고친 것까지 든 마지막 벽이라 다시 판정하지 않는다

@dataclass(frozen=True)
class IslePlan:                   # 배치 하나
    value: float                  # 점수
    points: tuple[tuple[float, float], ...]       # 놓는 차례. 첫 점은 기폭 장치
    got: tuple[int, ...]          # 터지는 것. IsleAsk.icons의 차례
    miss: tuple[int, ...]         # 꼭 넣을 것 가운데 못 넣은 것. 같은 차례

# content.isle_plans → daemon → pc.plans → 게임 PC의 지도 엔진(/plans)
@dataclass(frozen=True)
class IslePlans:                  # 찾는 동안 여러 번 나온다. 뒤의 것이 앞의 것을 통째로 바꾼다
    id: int                       # IsleAsk.id
    done: float                   # 0~100. 100이면 끝
    plans: tuple[IslePlan, ...]   # 좋은 것부터. 아직 없으면 ()
    error: str | None             # 못 찾은 까닭. 이것이 있으면 끝난 것이다

# content → cli, pc(Panel로)
@dataclass(frozen=True)
class ExpeditionPlan:
    explosives: int               # 쓴 폭약의 수
    points: tuple[tuple[float, float], ...]       # 놓는 차례. 첫째는 기폭 장치
    score: float
    tally: dict[str, int]         # 종류 → 터지는 수
    picture: str                  # 그림의 자리
    notes: tuple[str, ...]        # 못 읽었거나 확실하지 않은 것. 없으면 ()

# content → cli
@dataclass(frozen=True)
class TemplePlan:
    goal: Literal["atziri", "architect"]
    moves: tuple[tuple[str, str, str], ...]       # (카드, 놓을 칸, 까닭)
    second: tuple[tuple[str, str, str], ...]      # 길이 뚜렷이 다른 둘째 안. 없으면 ()
    medallions: tuple[str, ...]
    picture: str
    notes: tuple[str, ...]        # 못 읽었거나 확실하지 않은 것. 없으면 ()

# content → daemon → pc. 사원 콘솔 위에 가만히 떠 있는 표시. 자리는 높이 1080 화면의 픽셀
@dataclass(frozen=True)
class TempleView:
    title: str                    # "사원 배치"
    lines: tuple[str, ...]        # 카드 순서, 메달리온, 깰 방. 여덟 줄까지, 한 줄 40자까지. title은 넣지 않는다
    at: tuple[float, float]       # lines를 둘 상자의 왼쪽 위. 콘솔에서 가려도 되는 빈 곳
    marks: tuple[PanelMark, ...]  # kind는 num, text, line만

# content(정복자의 성). 시각은 모두 한국 시각
@dataclass(frozen=True)
class CastleRow:
    index: int                    # GGG 공개 API의 성 번호. 이름은 그 API에 없다
    side: str                     # 지도 가운데에서 본 방향
    right: int                    # 오른쪽으로 몇 칸. 왼쪽이면 음수
    up: int                       # 위로 몇 칸. 아래면 음수
    owners: tuple[str | None, ...]      # 진영이 바뀐 차례. 첫째는 그 전의 주인이고 모르면 None. 끝이 지금
    captured: str                 # 지금 진영이 차지한 때
    state: tuple[str, ...]        # 공격받는 중, 무너짐
    near: tuple[int, ...]         # 이웃한 성의 번호
    mine: bool                    # 사용자가 밝혀 뒀다고 표시한 성
    name: str | None              # 사용자가 붙인 이름

@dataclass(frozen=True)
class CastleReport:
    at: str                       # 자료를 받은 때
    since: str | None             # 이 뒤로 바뀐 것. None이면 모든 성의 지금 주인
    again: str                    # 이때부터 다시 받을 수 있다
    began: str                    # 모으기 시작한 때. 그 전의 주인은 모른다
    factions: dict[str, int]      # 진영마다 가진 성의 수
    rows: tuple[CastleRow, ...]   # 늦게 바뀐 것부터
    error: str | None             # 이번에 못 받은 까닭. 그때는 받아 둔 것으로 답한 것이다

@dataclass(frozen=True)
class RuneReward:                 # 룬형태 보상 한 가지
    text: str                     # 화면의 보상 글
    qty: tuple[int, ...]          # 나올 수 있는 수량
    each_ex: float | None         # 하나의 값. 닌자에 없으면 None(값 모름)
    tag: str | None               # 값 말고 붙일 짧은 말

# content → pc(창에 실어 보냄)
@dataclass(frozen=True)
class RunePrices:
    at: str                       # 닌자 시세의 때
    chaos_ex: float | None        # 1 카오스가 몇 ex
    divine_ex: float | None       # 1 디바인이 몇 ex
    rows: tuple[RuneReward, ...]


# -------- 5.10 장부, 필터, 위키, 도구 --------

@dataclass(frozen=True)
class LedgerMoney:
    money: Money
    at: str | None                # 모르면 None
    source: str                   # "복사 글" "상인 이력" "사용자 말" "판매 화면" "거래소 조회" "권함" "시세" "추정"(약)
    ref: str | None               # 이력 번호나 매물 번호
    ex_per_div: float | None      # 그때 1 디바인이 몇 ex였나. 모르면 None

@dataclass(frozen=True)
class LedgerStep:
    at: str | None
    used: tuple[str, ...]         # 바른 것의 한국어 이름
    cost_ex: float | None         # 모르면 None
    before: tuple[ItemLine, ...]
    after: tuple[ItemLine, ...]
    offered: tuple[str, ...]      # 뼈의 후보 셋. 뼈가 아니면 ()
    pick: str | None              # 후보 가운데 고른 것. 뼈가 아니거나 모르면 None
    note: str | None

# ledger → cli · ledger/<년-월>/<번호>.json
@dataclass(frozen=True)
class LedgerItem:
    v: int                        # 2 (지금 파일이 1)
    id: int
    name: str
    base: str
    category: str | None
    ilvl: int | None
    made: bool | None             # 우리가 만들었나. 모르면 None
    way: str | None               # 방법의 이름
    note: str
    buy: LedgerMoney | None       # None = 산 값을 모름. 주운 것은 0 ex로 적는다
    spent: LedgerMoney | None     # 총액만 알 때
    start: tuple[ItemLine, ...]
    steps: tuple[LedgerStep, ...]
    advised: tuple[LedgerMoney, ...]
    listed: tuple[LedgerMoney, ...]
    sold: LedgerMoney | None

# ledger → cli
@dataclass(frozen=True)
class LedgerSummary:
    items: tuple[LedgerItem, ...]
    sold: int
    net_div: float | None         # 남은 돈. 셀 수 있는 것이 없으면 None
    counted: int                  # 남은 돈을 셀 수 있던 수
    skipped: int                  # 들어간 돈이나 환율을 몰라 뺀 수
    ways: tuple[tuple[str, int, int, float | None], ...]      # (방법, 만든 수, 판 수, 평균 남은 div)
    total: int                    # 전체 항목
    approx: int                   # '약'(source가 "추정")이 붙은 항목 수
    unlinked: int                 # 장부에 없는 판매 수
    sold_avg_div: float | None    # 판 값의 평균. 셀 것이 없으면 None
    sold_vs_asked: float | None   # 판 값 ÷ 권한 값. 견줄 것이 없으면 None

# filter → cli · filter/state.json
@dataclass(frozen=True)
class FilterState:
    v: int                        # 1
    have: str | None              # 받은 NeverSink 판
    latest: str | None            # 알려진 새 판. 못 봤으면 None
    checked_at: str | None
    strictness: str
    stage: str
    built_md5: str | None
    installed_md5: str | None
    loaded: bool | None           # 게임이 읽었나. 아직 모르면 None
    tiers: dict[str, Literal["켬", "일부", "끔"]]
    hidden: dict[str, str]        # 값이 싸서 숨긴 유니크의 베이스. 영어 → 한국어
    hide_pending: bool            # 참 = 숨기기나 숨김 풀기 때문에 만들었는데 아직 안 깔림

# filter → daemon, cli. 그 베이스로 떨어지는 유니크를 필터에서 숨겨도 되나
@dataclass(frozen=True)
class HideRow:
    base: str                     # 한국어
    base_en: str
    why: Literal["비쌈", "값을 모름", "매물이 적음", "옵션마다 값이 다름", "여유가 모자람", "굴림이 값을 가름", "되살림", "필터가 모르는 베이스"] | None      # 남기는 까닭. None = 숨긴다
    uniques: tuple[tuple[str, UniquePrice | None], ...]       # (한국어 이름, 닌자의 줄). 비싼 것부터. 표에 없으면 None(모름)이고 맨 앞이다
    swings: tuple[tuple[str, str], ...]   # 굴림으로 값이 갈릴 수 있는 것: (유니크의 한국어 이름, 그 옵션이나 스킬)

# filter → daemon, cli
@dataclass(frozen=True)
class HideList:
    at: str                       # 닌자 시세를 받은 때
    below_ex: float | None        # 기준(PickupRule.hide_unique_below_chaos)이 몇 ex. 모르면 None(아무것도 안 숨긴다)
    room: float                   # 닌자 값의 이 배까지 비쌀 수 있다고 본다
    on: bool                      # 사용자가 한꺼번에 숨기기를 켰나. 거짓이면 복사한 베이스만 숨긴다
    rows: tuple[HideRow, ...]

# filter · filter/hides.json
@dataclass(frozen=True)
class HideRule:
    v: int                        # 1
    on: bool                      # 한꺼번에 숨기기를 켰나
    keep: tuple[str, ...]         # 사용자가 되살린 베이스(영어). 다시 숨기지 않는다

@dataclass(frozen=True)
class WikiFact:
    name: str
    value: str
    unit: str | None
    state: Literal["확인", "자료", "미확인", "계산"]
    src: str                      # 출처. "계산"이면 셈에 쓴 식
    note: str | None
    expr: str | None              # 다른 값에서 셈하는 식

# wiki ↔ cli, wiki → daemon → pc(창고 검색식 한 주제) · wiki/wiki.json, wiki/my-build.json
@dataclass(frozen=True)
class WikiTopic:
    title: str
    under: str | None             # 윗주제. 맨 위면 None
    book: Literal["게임", "내 빌드"]
    text: str
    facts: tuple[WikiFact, ...]

# web → cli
@dataclass(frozen=True)
class WebState:                   # 피시방용 웹 화면이 켜져 있나
    v: int                        # 1
    on: bool
    already: bool                 # 켜려고 했는데 이미 켜져 있었다
    tunnel: bool                  # 거짓 = 이 컴퓨터에서만 여는 시험(--no-tunnel)
    url: str | None               # 들어갈 주소. 꺼져 있으면 None
    until: str | None             # 저절로 꺼지는 때
    entered_at: str | None        # 비밀번호로 들어온 때. 아직이면 None
    password: str | None          # 방금 낸 비밀번호. 켤 때와 새로 낼 때만 있고 어디에도 저장하지 않는다

# 모든 모듈 → cli status
@dataclass(frozen=True)
class ToolStatus:
    module: str
    ok: bool
    line: str                     # 한 줄로 말한 상태
    fix: str | None               # 고칠 명령. 괜찮으면 None


# -------- PoB 자료의 이름과 모양 (PobTable) --------
# engine.dump(이름)이 받는 이름은 이것뿐이고 나머지는 not_found다. PoB가 불러온 표를 그대로 옮긴다: 1부터 이어진 Lua 표는 목록, 그 밖은 사전(번호 열쇠는 글 "1"),
# 빈 표는 {}, 함수는 뺀다. 칸을 고르거나 이름을 바꾸는 것은 gamedata가 한다. tree만 제 몸을 가리키는 표라 engine이 아래 칸으로 골라 준다.
_MOD = ('옵션 번호 → {"1": 영어 글(줄마다 "2" …), "type": "Prefix"|"Suffix"(mods.Corruption은 "Corrupted", 없으면 접두·접미가 아님), "affix", "level", "group", "weightKey": [태그], "weightVal": [비중], '
        '"modTags": [태그], "tradeHashes": {거래소 번호: [영어 글]}, "statOrder"}')
POB_TABLES = {
    "mods.Item": _MOD, "mods.Exclusive": _MOD, "mods.Desecrated": _MOD, "mods.Bloodmarked": _MOD, "mods.Corruption": _MOD, "mods.Jewel": _MOD, "mods.Flask": _MOD, "mods.Charm": _MOD,      # data.itemMods.<이름>
    "mods.Runes": '룬의 영어 이름 → {부위: {"type", "limit", "1": 영어 글, "tradeHashes", …}}',        # data.itemMods.Runes
    "essences": '안쪽 이름 → {"name", "type", "tierLevel", "mods": {아이템 종류: 옵션 번호}}',         # data.essences
    "bases": '베이스의 안쪽 이름 → {"name", "type", "tags": {태그: true}, "implicit", "req": {"level", …}, …}. 같은 name이 여럿일 수 있다',      # Data/Bases/*.lua의 itemBases
    "uniques": '종류("ring") → [고유 하나의 영어 글]',                                                # data.uniques
    "gems": '안쪽 이름 → {"name", "gameId", "variantId", "grantedEffectId", "gemType", "tags", …}',  # data.gems에서 표를 가리키는 칸은 뺀다
    "stats": '거래소 옵션 번호("explicit.stat_…") → 영어 글. 줄바꿈은 PoB가 지운 채다',               # Data/TradeSiteStats.lua
    "levels": '"life", "armour", "ailment" → [1레벨부터의 수]',                                       # data.monsterLifeTable, monsterArmourTable, monsterAilmentThresholdTable
    "quests": '노드 번호 → {"name", "stringId", "stats": [글], "options": [{"name", "stats": [글], "effect"}]}. 고르는 것이 아니면 options는 {}',      # 트리의 퀘스트 보상 노드
    "legacies": '유산의 영어 이름 → 영어 설명. [열쇠|보이는 글] 표시가 든 채다',      # Data/KeywordPopups.lua의 LegacyOf…
    "affinities": '친화의 소문자 영어 이름 → {tag: 장비에서 세는 이름표, lines: [영어 효과]}. i번째 효과는 장비 i개부터. 빈 글은 효과가 없는 차례다',      # Data/
    "phrases": '[{"hash": 거래소 번호의 해시, "alone": [내부 이름이 둘 이상이면 하나씩의 해시], "stats": [내부 이름], "forms": [{"text": 영어 문구, "named": [이름이 들어가는 빈칸]}]}]',      # Data/StatDescriptions
    "tree": '노드 번호 → {"stringId", "name", "type"(PoB의 "Normal" "Notable" "Keystone" "Socket" "ClassStart" "OnlyImage" …), "x", "y", "stats": [글], "links": [노드 번호, 양쪽], '
            '"ascendancy": 이름|null, "attribute": 참거짓, "start": 참거짓, "locked": 참거짓}',      # 불러온 트리(TreeData의 지금 판). x, y는 PoB가 셈한 자리
}
