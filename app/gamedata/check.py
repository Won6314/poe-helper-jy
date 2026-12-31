"""짧은 확인(설계 10.2의 gamedata 줄). 바깥에 묻지 않는다. 옛 툴이 읽어 둔 매물(saved/listings.json)과 옛 목표의 수를 답으로 쓴다."""
import collections, glob, json, os, re, sys

from app import base, gamedata
from app.contracts import TargetPick, ToolStatus

from . import naming, option, pool, store

RINGS = ('토파즈 반지', '사파이어 반지', '루비 반지', '자수정 반지', '분광 반지', '황금 반지', '철제 반지', '진주 반지', '무보석 반지', '에메랄드 반지', '청금석 반지', '역학 반지', '활력 반지', '균열 반지', '제련된 균열 반지')
MITTS = ('거대한 미트', '바알 미트', '파괴자 미트', '화려한 미트', '기사의 미트', '거신 미트')
GOALS = (('화염@60', MITTS, (20,)), ('번개@60 냉기@60 물리@60', MITTS, (21, 18, 10.5)), ('방어도@70', ('판금 허리띠',), (268,)), ('화염@65', RINGS, (26.5,)), ('번개@54 냉기@54', ('토파즈 반지',), (17, 14.5)),
         ('치확20 치피25 공격범위10 처치생명41 냉저30 번저30 힘25', MITTS, (20, 25, 10, 41, 30, 30, 25)), ('저항규모', (), (None,)))


def _stored():
    """옛 affix.py가 읽어 둔 매물 400개"""
    with open(os.path.join(base.ROOT, 'app', 'samples', 'e2e', 'listings.json'), encoding='utf-8') as f:
        return json.load(f)


def _listing(r, cells):
    """저장된 줄로 거래소의 매물 모양을 되살린다. 한 줄에 더해져 보였던 두 옵션은 다시 한 줄로 합친다"""
    by, mods = {}, []
    for n, a in enumerate(cells):
        for (stat, v), x in zip(a['v'] or [(None, None)], a['x'].split(' / ') if len(a['v']) > 1 else [a['x']]):
            by.setdefault((a['k'], stat, x), []).append((n, a, v))
    for (k, stat, x), owners in by.items():
        subs = []
        for n, a, v in owners:
            lo, hi = pool.span(a['m'], stat) if a['m'] and stat in pool.row(a['m'])[4] else (abs(v or 0),) * 2
            sign = -1 if (v or 0) < 0 else 1
            subs.append({'name': str(n), 'tier': f"{a['s']}{a['t']}" if a['t'] else a['s'] or '', 'level': a['l'], 'magnitudes': [{'min': str(lo * sign), 'max': str(hi * sign)}]})
        mods.append({'description': x, 'hash': f'stat.explicit.{stat}' if stat else '', 'flags': {k: True} if k != 'explicit' else {}, 'mods': subs})
    return {'id': r['id'], 'listing': {}, 'item': {'rarity': r['rarity'], 'name': r['name'], 'baseType': r['base'], 'typeLine': r['base'], 'ilvl': r['ilvl'], 'corrupted': bool(r['corrupted']), 'explicitMods': mods}}


def listings():
    """-> (매물 수, 줄 수, 다른 줄 {까닭: [예]})"""
    n, lines, bad = 0, 0, collections.defaultdict(list)
    for r in _stored():
        cells = json.loads(r['affixes'] or '[]')
        item = gamedata.read_listing(_listing(r, cells))
        n += 1
        want = sorted(((a['s'], a['t'], a['k'], tuple(sorted((s, v) for s, v in a['v'])), bool(a.get('h')), a['m']) for a in cells), key=str)
        got = sorted(((x.side, x.tier, x.kind, tuple(sorted(x.stats)), x.hidden, x.mod_id) for x in item.lines), key=str)
        lines += len(want)
        if len(want) != len(got):
            bad['줄 수'].append((r['id'][:10], len(want), len(got)))
            continue
        for a, b in zip(want, got):
            for name, x, y in (('쪽', a[0], b[0]), ('종류', a[2], b[2]), ('옵션 행', a[5], b[5]), ('등급', a[1], b[1])):
                if x != y and not (name in ('등급', '옵션 행') and x is None) and not (name == '옵션 행' and r['category'] == 'jewel'):      # 옛 툴에는 주얼의 옵션표가 없었다
                    bad[name].append((r['id'][:10], a, b))
            if len({s for s, _ in a[3]}) < len(a[3]):          # 같은 스탯이 둘인 자리는 저장된 줄로 원문을 되살릴 수 없다
                continue
            if [s for s, _ in a[3]] != [s for s, _ in b[3]] or any(abs((v or 0) - (w or 0)) > 0.02 for (s, v), (_, w) in zip(a[3], b[3]) if s != 'stat_3325883026'):      # 옛 기록은 '1초마다'의 1까지 평균 냈다
                bad['값'].append((r['id'][:10], a, b))
    return n, lines, bad


def english():
    """글로벌 거래소의 저장된 답(PoB의 길). 영어 매물이 한국어 Item이 되고, 영어 줄이 그대로 남나"""
    n, bad = 0, []
    for f in sorted(glob.glob(os.path.join(base.ROOT, 'app', 'market', 'saved', '*.json'))):
        with open(f, encoding='utf-8') as h:
            entries = json.load(h).get('entries') or []
        for e in entries:
            it, raw = gamedata.read_listing(e), e['item']
            if re.search('[가-힣]', raw.get('baseType') or ''):
                continue
            n += 1
            said = [option.plain(m['description']) for m in raw.get('explicitMods') or [] if isinstance(m, dict)]
            off = [x.text for x in it.lines if not re.search('[가-힣]', x.text) or not x.stats and not x.hidden]
            if not it.base or not re.search('[가-힣]', it.base) or it.unknown or off or not set(said) <= set((it.raw_en or '').split('\n')) or it.rarity == 'Rare' and any(not x.mod_id for x in it.lines if x.side):
                bad.append((e['id'][:10], it.name, it.base, it.unknown, off, said, it.raw_en, [(x.text, x.mod_id) for x in it.lines]))
    return n, bad


def health() -> ToolStatus:
    empty = [n for n, x in store.TABLES.items() if not all(map(store.have, x.files))]
    rows = store.tables()
    pobs = {t.version for t in rows if 'PoB' in t.source and t.version}
    line = f'표 {len(store.TABLES) - len(empty)}개, 가장 오래된 것 {min(t.fetched_at for t in rows)[:10]}, PoB {"·".join(sorted(v[:9] for v in pobs))}' if rows else '받은 표가 없다'
    if empty:
        line += f', 없는 표 {", ".join(empty)}'
    old = bool(pobs) and not all(v.startswith(base.POB_VERSION) for v in pobs)
    if old:
        line += f', 쓰는 PoB는 {base.POB_VERSION}이라 표가 옛것이다'
    elif len(pobs) > 1:
        line += ', 표마다 PoB 판이 다르다'
    ok = bool(rows) and not empty and not old and len(pobs) <= 1
    return ToolStatus('gamedata', ok, line, None if ok else 'poe data refresh 전부' if empty or old else 'poe data list')


def check() -> ToolStatus:
    bad = []
    for text, bases, want in GOALS:
        got = tuple(x.min for x in gamedata.needs(text, bases))
        if got != want:
            bad.append(f'{text}: {got} (옛 값 {want})')
    armour = gamedata.at_level('boss', TargetPick('재의 중재자', 82, {}, 0, 0, 0, 'pinnacle', None)).armour
    if armour != 6450:
        bad.append(f'재의 중재자 82의 방어도 {armour} (6450이어야 함)')
    vaal = {b: gamedata.corrupted_options(b) for b in ('호박 목걸이', '거대한 미트')}
    found = {b: any('SkillGemLevel' in o.mod_id for o in v) for b, v in vaal.items()}
    if found != {'호박 목걸이': True, '거대한 미트': False} or any(o.side or o.weight is not None or not o.ko or o.ko.startswith('stat_') for v in vaal.values() for o in v):
        bad.append(f'타락 인챈트: 모든 스킬 레벨은 목걸이에만 붙어야 하는데 {found}, 또는 쪽이나 이름이 틀림')
    if [o.ko for o in gamedata.craft_options('무거운 허리띠') if any(s == 'stat_264262054' for s, *_ in o.ranges)] != ['마법사의 유산']:
        bad.append('허리띠의 피의 징표에 붙는 마법사의 유산의 이름이 없음')
    skills = {o.ladder: o.group for o in gamedata.craft_options('호박 목걸이') if 'SkillGemLevel' in o.ladder}
    if len(skills) < 6 or len(set(skills.values())) != 1:
        bad.append(f'목걸이의 스킬 레벨 옵션은 등급 사다리가 저마다이고 묶음은 하나여야 하는데 {skills}')
    clip = '아이템 종류: 목걸이\n아이템 희귀도: 고유\n학살 심장\n호박 목걸이\n--------\n퀄리티 (생명력 속성 부여): +20% (augmented)\n--------\n아이템 레벨: 84'      # 게임에서 복사한 글의 모양
    sold = {'item': {'rarity': 'Rare', 'baseType': 'Gold Amulet', 'properties': [{'name': '[Quality] (Defence Modifiers)', 'values': [['+20%', 1]]}]}}
    pob = "Rarity: RARE\nTest\nGold Amulet\nItem Level: 80\nCatalyst: Xoph's\nCatalystQuality: 24\nImplicits: 0"
    sorts = [{k: v for k, v in i.props.items() if k.startswith('품질:')} for i in (gamedata.read_clip(clip), gamedata.read_listing(sold), gamedata.read_pob(pob))]
    if sorts != [{'품질:life': 20.0}, {'품질:defences': 20.0}, {'품질:fire': 24.0}] or any('stats' in r.when and not r.when.get('raises') for r in gamedata.craft_rules() if 'catalyst:' in r.id):
        bad.append(f'기폭제의 종류를 잘못 읽음(복사 글, 매물, PoB 글): {sorts}, 또는 기폭제 규칙에 이름표가 없음')
    one, four = [{'magnitudes': [{'min': 1, 'max': 1}]}], ('Gold', 'Silver', 'Gold', 'Amethyst')      # 마법사의 피. 겹친 유산은 거래소가 줄마다 그 옵션을 모두 단다
    belt = gamedata.read_listing({'item': {'rarity': 'Unique', 'name': 'Mageblood', 'baseType': 'Utility Belt', 'explicitMods': [
        {'description': f'Legacy of [LegacyOf{x}|{x}]', 'hash': f"stat.explicit.stat_264262054|{ {'Gold': 5, 'Silver': 11, 'Amethyst': 1}[x]}", 'mods': one * four.count(x)} for x in four]}})
    if [s for x in belt.lines for s, _ in x.stats] != [f'stat_264262054|{n}' for n in (5, 11, 5, 1)]:
        bad.append(f'겹친 유산의 줄이 원문과 다름: {[x.stats for x in belt.lines]}')
    maul = lambda n: gamedata.read_listing({'item': {'rarity': 'Unique', 'name': 'Tidebreaker', 'baseType': 'Pointed Maul', 'socketedItems': [{'typeLine': 'Anchor Drop', 'support': False, 'sockets': [{'group': i, 'type': 'gem'} for i in range(n)]}]}}).props.get('보조 젬 칸')      # 부여 스킬은 박힌 젬으로 온다
    if (got := (maul(3), maul(0))) != (3.0, None):
        bad.append(f'부여 스킬의 보조 젬 칸을 잘못 읽음: {got} (3칸과 없음이어야 함)')
    n, lines, off = listings()
    if off:
        bad.append(f"매물 {n}개 줄 {lines}개 가운데 다름 " + ', '.join(f'{k} {len(v)}' for k, v in off.items()))
    return ToolStatus('gamedata', not bad, ' / '.join(bad) or f'목표 글 {len(GOALS)}개, 매물 {n}개의 줄 {lines}개가 옛것과 같음', None)


if __name__ == '__main__':
    print(check())
    if '-v' in sys.argv:
        for k, v in listings()[2].items():
            print(k, len(v), *v[:12], sep='\n  ')
