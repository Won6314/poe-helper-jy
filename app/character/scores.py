"""옵션, 룬, 바르기, 노드를 하나씩 붙여 본 점수. 재는 데 오래 걸려 characters/weights.json에 둔다."""
import dataclasses, json, re

from app import base, engine, gamedata, setting
from app.base import ToolError, dto
from app.contracts import ModWeight, Slot

from . import files, pobfile
from .table import korean_lines, node_ko


def _stored():
    try:
        with open(base.var('characters', 'weights.json'), encoding='utf-8') as f:
            d = json.load(f)
    except FileNotFoundError:
        return {}
    if d.get('v') != 1:
        raise ToolError('bad_input', f"weights.json의 판이 다르다: {d.get('v')}")
    return d['rows']


def _store(key, rows):
    path = base.var('characters', 'weights.json')
    same = key.split('|')[:3]      # 캐릭터, 칸, 종류가 같으면 새것 하나만 남긴다
    with base.locked(path):
        kept = {k: v for k, v in _stored().items() if k.split('|')[:3] != same}
        base.write(path, json.dumps({'v': 1, 'rows': {**kept, key: [json.loads(dto.dump(w)) for w in rows]}}, ensure_ascii=False))


def _name(w, lines):
    if w.kind == 'mod':
        return lines.get(w.text, w.text)
    if w.kind == 'rune':
        row = gamedata.name(w.stat)
        return row.ko if row else w.text
    return ('빼기: ' if w.stat.startswith('-') else '') + node_ko(int(w.stat.lstrip('-')))


def _options(name, slot):
    """지금 낀 베이스에 붙을 수 있는 옵션. 빈 칸이나 플라스크처럼 옵션표가 없는 베이스는 []"""
    item = files.worn(name, slot) if slot else None
    if not item or not item.base:
        return []
    try:
        return gamedata.craft_options(item.base)
    except ToolError as e:
        if e.code != 'not_found':
            raise
        return []


WITH_OTHERS = re.compile(r'속성 부여 규모|최대 퀄리티')      # 그 아이템의 다른 옵션이나 품질을 키우는 것. 하나만 붙여서는 달라지는 것이 없다


def _stat(s):
    """'explicit.stat_264262054|6' -> 'stat_264262054'. 허리띠의 유산은 번호 뒤에 고른 것이 붙는다"""
    return s.rpartition('.')[2].partition('|')[0]


def unmeasured(name, slot, rows):
    """그 칸에 붙는데 점수가 없는 옵션 [(한국어 글, 까닭)]. 0이 아니라 모르는 것이다"""
    known = {_stat(w.stat) for w in rows if w.kind == 'mod'}
    left = {o.ko.replace('\n', ' ') for o in _options(name, slot) if o.ranges and not any(_stat(s) in known for s, _, _ in o.ranges)}
    why = lambda x: '다른 옵션과 함께 끼워 재야 함' if WITH_OTHERS.search(x) else 'PoB가 못 읽음'
    return sorted(((x, why(x)) for x in left), key=lambda r: (r[1], r[0]))


def weights(name: str, slot: Slot | None, kinds: tuple[str, ...] = ('mod', 'rune', 'anoint'), stored: bool = False) -> list[ModWeight]:
    f = files.get(name)
    setup, keys = setting.resolve(f.setting), setting.get(f.setting).score.wear
    if not keys:
        raise ToolError('not_set', f"유저세팅 '{f.setting}'에 끼울지의 기준(score.wear)이 없어 점수를 못 매긴다", 'poe setting put score.wear ps,bossEHP')
    if slot:
        pobfile.pob_slots(slot)
    extra = tuple(sorted({o.mod_id for o in _options(name, slot)})) if 'mod' in kinds else ()      # 합금처럼 PoB가 붙는 칸을 모르는 옵션까지 재게 한다
    key = '|'.join([name, slot or '노드', ','.join(kinds), files.short_hash(f.xml), engine.cond(setup), ','.join(keys), files.short_hash(','.join(extra))])
    have = _stored().get(key)
    if have is not None or stored:
        return [dto.load(ModWeight, json.dumps(x)) for x in have or []]
    got = engine.weights(f, slot, setup, keys, kinds, extra)
    lines = korean_lines([w.text for w in got if w.kind == 'mod'])
    rows = sorted((dataclasses.replace(w, text=_name(w, lines)) for w in got), key=lambda w: -w.gain_pct)
    _store(key, rows)
    return rows
