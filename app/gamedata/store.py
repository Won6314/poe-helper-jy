"""표의 출처와 자리. 받은 표는 tables에, 받을 곳이 없어 손으로 적은 것은 hand에 있다. 둘을 여는 곳은 이 파일뿐이다."""
import functools, hashlib, json, os
from dataclasses import dataclass

from app import base
from app.base import ToolError
from app.contracts import TableInfo

_DIR = os.path.dirname(os.path.abspath(__file__))
HERE = os.environ.get('POE_TABLES') or os.path.join(_DIR, 'tables')      # 딴 자리에 받아 지금 표와 견줄 때 POE_TABLES=<폴더>
HAND = os.path.join(_DIR, 'hand')


@dataclass(frozen=True)
class Source:
    address: str        # {판}과, 받을 때 채우는 칸
    version: str        # 박아 둔 판. 판을 바꾸려면 여기만 고친다. 늘 지금 것을 받으면 "지금"
    gives: str


@dataclass(frozen=True)
class Table:
    files: tuple        # 첫 파일이 그 표의 몸이다
    sources: tuple      # SOURCES의 이름
    without: str        # 이 표가 없으면 안 되는 것


with open(os.path.join(HAND, 'sources.json'), encoding='utf-8') as _f:
    _SRC_DATA = json.load(_f)['sources']
SOURCES = {k: Source(v[0], base.POB_VERSION if v[1] is None else v[1], v[2]) for k, v in _SRC_DATA.items()}
# 적힌 차례로 받는다. 기대는 표가 늘 앞에 있다
TABLES = {
    '이름': Table(('static.json', 'bases.json', 'classes.json', 'trade_types.json'), ('카카오 거래소', '게임 표', 'PoB', 'poe2db', 'poe2db 트리'), '아이템을 읽는 모든 것: judge, find, price, share, swap, weights, craft, 게임 화면의 판정'),
    '옵션': Table(('stats.json',), ('PoB', '카카오 거래소'), '아이템과 옵션을 읽는 모든 것: judge, find, share, swap, weights, mods, craft, data word, 게임 화면의 판정'),
    '혈통 젬': Table(('lineage.json',), ('PoB', 'poe2db', '게임 표'), '이름을 찾는 모든 것: judge, find, price, swap, craft, 게임 화면의 판정'),
    '고유': Table(('unique_names.json', 'uniques.json'), ('PoB', 'poe2db', '게임 표'), '이름을 찾는 모든 것: judge, find, price, swap, craft, 게임 화면의 판정'),
    '트리': Table(('tree.json',), ('PoB', '게임 트리', 'poe2db 트리'), 'tree, mods, swap, judge, 게임 화면의 노드 안내'),
    '퀘스트': Table(('quest_keys.json',), ('PoB',), 'mods'),
    '문구': Table(('phrases.json', 'mod_tags.json', 'legacies.json', 'affinities.json', 'rune_mods.json', 'base_kinds.json'), ('PoB',), 'mods'),
    '제작': Table(('craft_pools.json', 'base_tags.json'), ('PoB', 'poe2db'), '아이템의 옵션 등급을 읽는 모든 것: judge, find, share, swap, weights, mods, craft, 게임 화면의 판정'),
    '비중': Table(('craft_weights.json',), ('Craft of Exile',), 'craft, weights'),
    '룬형태': Table(('runeshape.json',), ('poe2db', 'PoB'), '게임 화면의 룬형태 보상 값'),
    '보스': Table(('boss.json', 'levels.json'), ('poe2db', '게임 표', 'PoB'), 'data boss, 타겟이 보스 이름인 유저세팅으로 재는 compare, numbers, swap, weights, tree, craft(PoB 최상위 보스가 타겟이면 된다)'),
    '사원': Table(('temple.json',), ('poe2db', 'poe2db 그림'), 'temple, 게임 화면의 사원 안내'),
    '대탐험': Table(('expedition.json',), ('poe2db',), '없음. 아이콘의 이름이 바뀌었는지 보는 데만 쓴다'),
    '레어이름': Table(('rare_names.json',), ('게임 표',), '없음. 영어로 온 레어의 이름이 영어로 보인다'),
}


def address(source, **blanks):
    s = SOURCES[source]
    return s.address.format(판=s.version, **blanks)


def path(name):
    """받은 표나 그림의 자리"""
    return os.path.join(HERE, name)


def owner(name):
    """그 파일이 든 표의 이름. 사원의 그림은 temple/ 아래에 있다"""
    return next((t for t, x in TABLES.items() if name in x.files), '사원' if name.startswith('temple/') else None)


def have(name):
    return os.path.exists(path(name))


@functools.lru_cache(None)
def load(name):
    """받은 표의 내용. 한 프로세스 안에서 한 번만 읽는다. 없으면 빈 표로 답하지 않고 무엇을 받을지 말한다"""
    try:
        return _read(path(name))
    except FileNotFoundError:
        t = owner(name)
        raise ToolError('not_set', f'게임 자료의 표가 없다: {t}({name})', f'poe data refresh {t}. 처음이면 poe data refresh 전부') from None


@functools.lru_cache(None)
def hand(name):
    """손으로 적은 자료. 받기가 고치지 않는다"""
    return _read(os.path.join(HAND, name))


def _read(at):
    with open(at, encoding='utf-8') as f:
        return json.load(f)


def save(name, body):
    base.write(path(name), json.dumps(body, ensure_ascii=False, separators=(',', ':')) if len(body) > 300 else json.dumps(body, ensure_ascii=False, indent=1))
    load.cache_clear()


def fingerprint(body):
    return hashlib.sha1(json.dumps(body, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:12]


def info(table):
    return TableInfo(**load(f'{table}.meta.json')) if have(f'{table}.meta.json') else None


def tables() -> list[TableInfo]:
    """받아 둔 표마다 언제 어디서 받은 어느 판인지"""
    return [t for n in TABLES for t in [info(n)] if t]
