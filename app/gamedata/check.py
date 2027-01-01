"""짧은 확인(설계 10.2의 gamedata 줄). 바깥에 묻지 않는다. 옛 툴이 읽어 둔 매물(saved/listings.json)과 옛 목표의 수를 답으로 쓴다."""
import collections, glob, json, os, re, sys

from app import base, gamedata
from app.contracts import TargetPick, ToolStatus

from . import items, naming, option, pool, store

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
        raw = _listing(r, cells)
        if items._paired(raw['item']['explicitMods']) != raw['item']['explicitMods']:      # 옛 툴은 거래소가 엇갈려 준 글을 그대로 읽었다(7a8b0014). 답으로 못 쓴다
            continue
        item = gamedata.read_listing(raw)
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


COUNTED = (('의식 서판', 'Ritual Tablet', 'stat_120737942', '지도 내 의식 제단이 헌정품 무작위 변경 추가 {}회 허용', 'Ritual Altars in Map allow rerolling Favours an additional time', 'Ritual Altars in Map allow rerolling Favours 2 additional times'),
           ('황량한 석궁', 'Desolate Crossbow', 'stat_1967051901', '볼트 {}개 추가 장전', 'Loads an additional bolt', 'Loads 2 additional bolts'),
           ('의식 서판', 'Ritual Tablet', 'stat_1183698646', '지도 내 탐험에 얼음에 뒤덮인 보스 {}마리 추가 등장', 'Expeditions contain 1 Additional Boss encased in ice in Map', 'Expeditions contain 2 Additional Bosses encased in ice in Map'))
# (적는 말, 번호, 최소)
COUNT_WORDS = (('헌정품무작위변경추가1회허용', 'stat_120737942', None), ('헌정품무작위변경추가2회허용', 'stat_120737942', 2), ('헌정품무작위변경추가1회허용2', 'stat_120737942', 2), ('볼트2개추가장전', 'stat_1967051901', 2), ('연쇄공격2회추가', 'stat_3868118796', 2),
               ('지도에금고개추가등장2', 'stat_3240183538', 2), ('지도에금고2개추가등장', 'stat_3240183538', 2))


def counts():
    """거래소가 수를 1로 적은 옵션이 복사 글, 매물, PoB 글에서 같은 값이고, 다른 말로도 맞게 적히나. -> 다른 것들"""
    bad = []
    for base_ko, base_en, stat, ko, one, two in COUNTED:
        for n, en in ((1, one), (2, two)):
            said = ko.format(n)
            clip = lambda b, x: gamedata.read_clip(f'아이템 종류: 서판\n아이템 희귀도: 희귀\n시험\n{b}\n--------\n아이템 레벨: 80\n--------\n{{ 접미어 속성 부여 "시험" (등급: 1) }}\n{x}')
            sold = lambda b, x: gamedata.read_listing({'item': {'rarity': 'Rare', 'baseType': b, 'explicitMods': [{'description': x, 'hash': f'stat.explicit.{stat}'}]}})
            got = [clip(base_ko, said), clip(base_en, en), sold(base_ko, said), sold(base_en, en), gamedata.read_pob(f'Rarity: RARE\nTest\n{base_en}\nItem Level: 80\nImplicits: 0\n{en}')]
            rows = {(x.lines[0].stats, x.lines[0].text, x.lines[0].en) if x.lines else None for x in got}
            if rows != {(((stat, float(n)),), said, en)}:
                bad.append(f'{said}: {rows}')
    for word, stat, low in COUNT_WORDS:
        need = gamedata.needs(word)[0]
        if (need.stat, need.min) != ('explicit.' + stat, low):
            bad.append(f'{word}: {need}')
    for line in ('볼트 2개 추가 장전', '연쇄 공격 2회 추가', '유탄 스킬이 투사체 2개 추가 발사', '함성이 공격 2회 추가로 강화'):      # PoB가 계산하는 것은 PoB의 문구 그대로여야 한다
        en = option.write(option.match(line), 1)
        if not any('{0}' in f and vs == (2.0,) for f, vs, *_ in option.phrases(en)):
            bad.append(f'{line}: PoB의 문구에 없는 글 {en}')
    tiers = {o.mod_id: o.ranges for o in gamedata.craft_options('황량한 석궁') if o.mod_id.startswith('AdditionalAmmo')}
    if sorted(tiers.values()) != [(('stat_1967051901', n, n),) for n in (1.0, 2.0)]:
        bad.append(f'볼트의 등급마다의 수: {tiers}')
    if (hit := option.match('지도에서 발견하는 골드 25% 증가')) is None or (hit.stat, hit.value) != ('stat_1276056105', 25.0):      # 거래소의 글에는 끝에 (골드 더미)가 붙는다
        bad.append(f'서판의 골드 옵션을 못 읽음: {hit}')
    for line in ('1.2미터 이동할 때마다 부패 발동', '카오스 저항 0'):
        if (hit := option.match(line)) is None or hit.value is not None:
            bad.append(f'{line}: 세는 옵션이 아닌데 값이 있음 {hit}')
    return bad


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
    for texts in (('+177 to maximum [Mana|Mana]', '+45 to [Spirit|Spirit]', '+20% to Maximum [Quality]'), ('마나 최대치 +177', '정신력 +45', '최대 퀄리티 +20%')):      # 거래소가 글만 한 칸씩 밀어 준 비취 목걸이(dd354775)
        slid = gamedata.read_listing({'item': {'rarity': 'Rare', 'baseType': 'Jade Amulet', 'ilvl': 82, 'fracturedMods': [
            {'description': x, 'hash': f'stat.fractured.stat_{s}'} for x, s in zip(texts, (2039822488, 1050105434, 3981240776))]}})
        if (got := dict(s for x in slid.lines for s in x.stats)) != {'stat_2039822488': 20.0, 'stat_1050105434': 177.0, 'stat_3981240776': 45.0} or '+45 to Spirit' not in slid.raw_en:
            bad.append(f'거래소가 글과 번호를 엇갈려 준 분열 줄을 잘못 읽음: {got}')
    maul = lambda n: gamedata.read_listing({'item': {'rarity': 'Unique', 'name': 'Tidebreaker', 'baseType': 'Pointed Maul', 'socketedItems': [{'typeLine': 'Anchor Drop', 'support': False, 'sockets': [{'group': i, 'type': 'gem'} for i in range(n)]}]}}).props.get('보조 젬 칸')      # 부여 스킬은 박힌 젬으로 온다
    if (got := (maul(3), maul(0))) != (3.0, None):
        bad.append(f'부여 스킬의 보조 젬 칸을 잘못 읽음: {got} (3칸과 없음이어야 함)')
    bad += counts()
    n, lines, off = listings()
    if off:
        bad.append(f"매물 {n}개 줄 {lines}개 가운데 다름 " + ', '.join(f'{k} {len(v)}' for k, v in off.items()))
    return ToolStatus('gamedata', not bad, ' / '.join(bad) or f'목표 글 {len(GOALS)}개, 매물 {n}개의 줄 {lines}개가 옛것과 같음', None)


if __name__ == '__main__':
    print(check())
    if '-v' in sys.argv:
        for k, v in listings()[2].items():
            print(k, len(v), *v[:12], sep='\n  ')
