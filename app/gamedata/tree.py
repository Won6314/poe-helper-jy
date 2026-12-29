"""패시브 트리의 노드. 모양은 PoB, 한국어 이름은 거래소와 게임 로그, 없으면 poe2db."""
import functools, re

from app.base import ToolError
from app.contracts import NodeInfo

from . import naming, store


@functools.lru_cache(None)
def nodes() -> dict[int, NodeInfo]:
    """그림뿐인 노드(kind="image")도 있다. 화면의 원과 맞추는 데만 쓰고 찍지는 못한다"""
    return {int(i): NodeInfo(int(i), r['ko'] or r['en'], r['en'], r['kind'], r['x'], r['y'], tuple(r['links']), tuple(r['lines']), r['locked']) for i, r in store.load('tree.json').items()}


def _real():
    return [n for n in nodes().values() if n.kind != 'image']


_RANK = ('keystone', 'notable', 'ascendancy', 'jewel', 'start', 'small', 'attribute')


@functools.lru_cache(None)
def _by_name():
    out = {}
    for n in _real():
        for t in {naming.flat(n.ko), naming.flat(n.en)}:
            out.setdefault(t, []).append(n)
    return {k: sorted(v, key=lambda n: (_RANK.index(n.kind), n.id)) for k, v in out.items()}


def node(id_or_name: int | str) -> NodeInfo:
    """번호나 이름. 이름이 같은 노드가 여럿이면 핵심과 주요 노드가 먼저이고, 그래도 여럿이면 번호로 묻는다"""
    if isinstance(id_or_name, int) or id_or_name.isdigit():
        n = nodes().get(int(id_or_name))
        if n is None or n.kind == 'image':
            raise ToolError('not_found', f'노드 {id_or_name}가 없다' if n is None else f'노드 {id_or_name}는 그림뿐이라 찍을 수 없다')
        return n
    got = _by_name().get(naming.flat(id_or_name), ())
    if not got:
        near = naming.near(id_or_name, [t for n in _real() for t in (n.ko, n.en)])
        raise ToolError('not_found', f'그런 이름의 노드가 없다: {id_or_name}' + (f". 비슷한 것: {', '.join(near)}" if near else ''))
    same = [n for n in got if n.kind == got[0].kind]
    if len(same) > 1:
        raise ToolError('not_found', f"'{id_or_name}'이라는 노드가 {len(same)}개다. 번호로 적는다: {', '.join(str(n.id) for n in same[:12])}")
    return same[0]


SINISTER = ('voices_jewel_slot1', 'voices_jewel_slot2', 'voices_jewel_slot3__', 'voices_jewel_slot4', 'voices_jewel_slot5')      # PoB Classes/PassiveSpec.lua의 voicesSinisterSocketAliases


def granted(line: str) -> tuple[int, ...]:
    """'Allocates …' 줄이 주는 노드. 모르는 이름이거나 노드를 주는 줄이 아니면 ()"""
    m = re.fullmatch(r'Allocates (?:(\d+) Sinister Jewel sockets?|(.+))', line, re.I)
    if not m or ' if you have ' in line:
        return ()
    if m[1]:
        by = {r['sid']: int(i) for i, r in store.load('tree.json').items()}
        return tuple(by[s] for s in SINISTER[:int(m[1])] if s in by)
    got = [n for n in _by_name().get(naming.flat(m[2]), ()) if n.kind in ('notable', 'keystone', 'jewel')]
    return (got[0].id,) if got else ()


def node_lines(id: int, option: int | None = None, attribute: str | None = None) -> tuple[str, ...] | None:
    """찍은 노드의 영어 줄. option = 고른 퀘스트 보상의 번호, attribute = 능력치 노드에서 고른 것("Strength"). 지금 트리에 없는 노드는 None, 고를 것을 안 고른 노드는 ()"""
    n = nodes().get(id)
    if n is None:
        return None
    picks = store.load('quest_keys.json').get(str(id), {}).get('options') or ()
    lines = next((p['stats'] for p in picks if p['effect'] == option), ()) if picks else n.lines_en
    return tuple(y.replace('any Attribute', attribute) if attribute and n.kind == 'attribute' else y for x in lines for y in x.split('\n') if y.strip())
