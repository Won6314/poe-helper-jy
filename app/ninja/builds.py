"""다른 사람들이 쓰는 빌드와 장비를 센다(usage). 조건으로 사람을 거르고(people) 그 캐릭터를 받는다(character, characters).

옵션은 닌자의 옵션 이름과 단계 번호로만 적는다("옵션 IncreasedLife8"). 접두·접미와 옵션 레벨은 cli가 gamedata로 채운다.
"""
import base64, collections, dataclasses, datetime, itertools, os, re, statistics, zlib
from typing import Literal

from app import base, gamedata
from app.base import ToolError, dto
from app.contracts import SLOT_KO, PeopleList, PeopleQuery, PersonRow, ReceivedBuild, Slot, UsageReport
from .economy import KST
from .web import Web, shape

# 닌자의 칸은 둘씩 묶여 있다: (이름, 닌자의 칸, 우리 칸)
GROUPS = (('반지', ('Ring', 'Ring2'), ('ring1', 'ring2')), ('목걸이', ('Amulet',), ('amulet',)), ('허리띠', ('Belt',), ('belt',)), ('투구', ('Helm',), ('helmet',)),
          ('갑옷', ('BodyArmour',), ('body',)), ('장갑', ('Gloves',), ('gloves',)), ('장화', ('Boots',), ('boots',)), ('무기', ('Weapon', 'Weapon2'), ('weapon1', 'weapon1_swap')),
          ('보조 무기', ('Offhand', 'Offhand2'), ('weapon2', 'weapon2_swap', 'shield')), ('주얼', ('PassiveJewels',), ('gloves_jewel', 'jewel')))
KINDS = ('fractured', 'explicit', 'crafted', 'desecrated')
MADE = {'fractured': '분열', 'crafted': '제작', 'desecrated': '훼손'}
SHARE = 0.3             # usage all: 레어의 이만큼에 있으면 그 빌드가 쓰는 옵션으로 센다
CLASSES = 10            # usage top: 사람이 많은 직업 몇 개까지 보나
TOP_AGE_S = 6 * 3600    # usage top: 비율은 답 여럿을 함께 세므로 받은 때가 이보다 벌어지지 않게 한다
MOST = 100              # 닌자가 한 번에 주는 사람 수
PEOPLE_AGE_S = 3600     # 같은 조건을 이 안에 다시 물으면 받은 답을 쓴다
PEOPLE_KEEP = 100       # 남기는 목록 수


def _group(slot):
    for g in GROUPS:
        if slot.partition(':')[0] in g[2]:
            return g
    raise ToolError('bad_input', f'{SLOT_KO.get(slot, slot)}은 통계에 없다. 쓸 수 있는 칸: ' + ', '.join(g[0] for g in GROUPS))


def _build(text):
    cls, plus, skill = (x.strip() for x in text.partition('+'))
    if not cls or not skill:
        raise ToolError('bad_input', f'빌드는 "직업+스킬"로 적는다(poe usage top에 나온 영어 그대로): {text}')
    return cls, skill


def _people(w, build, levels, n):
    """그 빌드에서 고르게 뽑은 n명의 캐릭터(원문)."""
    cls, skill = _build(build)
    lo, hi = levels or (None, None)
    rows = w.search(**{'class': cls, 'skills': skill, 'min-level': lo, 'max-level': hi})['rows']
    if not rows:
        raise ToolError('not_found', f'{build}를 쓰는 사람이 없다' + (f'(레벨 {lo}~{hi})' if levels else ''))
    n, out, gone = min(n, len(rows)), [], 0
    for i in range(n):
        for r in rows[i * len(rows) // n:(i + 1) * len(rows) // n][:3]:      # 지우거나 이름을 바꾼 사람이면 바로 다음 사람
            try:
                out.append(w.person(r['account'], r['name']))
                break
            except ToolError as e:
                if e.code != 'not_found':
                    raise
                gone += 1
            if gone >= 3 and not out:
                w.forget()
                raise ToolError('outside', 'poe.ninja가 지난 판의 캐릭터를 더 주지 않는다', '같은 명령을 다시 부르면 새 판으로 센다')
    return out


def _items(people, group):
    return [i['itemData'] for c in people for i in (c.get('items') or []) + (c.get('jewels') or []) if i['itemData'].get('inventoryId') in group[1]]


def _rare(items):
    return [i for i in items if i.get('rarity') == 'Rare']


def _mods(item):
    """-> [(옵션 이름, 단계 | None, 옵션 id, 종류, {스탯: 값})]. 이름은 옵션 id에서 끝의 단계 번호를 뗀 것."""
    out = []
    for kind in KINDS:
        for m in (item.get('mods') or {}).get(kind) or []:
            name, stage = re.fullmatch(r'(.*?)(\d*)_*', m['id']).groups()
            out.append((name, int(stage) if stage else None, m['id'], kind, m.get('stats') or {}))
    return out


def _attack(st):
    return any('attack_minimum_added' in k for k in st)


def _tags(mods):
    """묶음을 셀 이름들. 원소 저항과 공격 추가 피해는 줄 수로 묶는다."""
    ele = sum(bool(st) and all(re.fullmatch(r'base_(fire|cold|lightning)_damage_resistance_%', k) for k in st) for *_, st in mods)
    flat = sum(_attack(st) for *_, st in mods)
    tags = {name for name, _, _, _, st in mods if not _attack(st) and not all(re.fullmatch(r'base_(fire|cold|lightning)_damage_resistance_%', k) for k in st or ['-'])}
    return tags | ({f'원소저항{ele}줄'} if ele else set()) | ({f'공격추가피해{flat}줄'} if flat else set())


def _of(what, n, d):
    return what, n, round(n / max(1, d), 4)


def _top(w, sample):
    a = w.search(max_age_s=TOP_AGE_S)
    rows = []
    for cls, _ in sorted(a['dims']['class'].items(), key=lambda x: -x[1])[:CLASSES]:
        s = w.search(**{'class': cls}, max_age_s=TOP_AGE_S)
        rows += [_of(f'{cls}+{skill}', n, a['total']) for skill, n in s['dims']['skills'].items()]
    return a['total'], sorted(rows, key=lambda r: -r[1])[:sample]


def _slot(people, group):
    items = _items(people, group)
    rare = _rare(items)
    count = collections.Counter
    uni, bases = count(i.get('name') for i in items if i.get('rarity') == 'Unique'), count(i.get('baseType') for i in rare)
    made, combo, options = count(), count(), collections.defaultdict(list)
    for i in rare:
        mods = _mods(i)
        made.update({MADE[m[3]] for m in mods if m[3] in MADE})
        for m in mods:
            options[m[0]].append(m)
        for k in (2, 3):
            combo.update(itertools.combinations(sorted(_tags(mods)), k))
    rows = [_of('레어', len(rare), len(items))]
    rows += [_of(f'고유 {k}', n, len(items)) for k, n in uni.most_common(6)]
    rows += [_of(f'베이스 {k}', n, len(rare)) for k, n in bases.most_common(6)]
    rows += [_of(f'만든 자국 {k}', n, len(rare)) for k, n in made.most_common()]
    by_kind = count((m[3], m[0]) for ms in options.values() for m in ms if m[3] in MADE)
    for kind in MADE:
        rows += [_of(f'{MADE[kind]} {name}', n, len(rare)) for (k, name), n in by_kind.most_common() if k == kind][:8]
    for ms in sorted(options.values(), key=len, reverse=True)[:22]:
        ms.sort(key=lambda m: m[1] or 0)
        value = statistics.median([sum(st.values()) / (2 if any('minimum_added' in k for k in st) else 1) for *_, st in ms])
        rows.append(_of(f'옵션 {ms[len(ms) // 2][2]} · 수치 {value:g}', len(ms), len(rare)))      # 단계와 수치는 가운데 값
    for k in (2, 3):
        rows += [_of('묶음 ' + ' + '.join(c), n, len(rare)) for c, n in [x for x in combo.most_common() if len(x[0]) == k][:8]]
    return rows


def _all(people_of, groups):
    """칸마다: 그 옵션이 레어의 SHARE 이상에 있는 빌드가 몇인지와, 빌드 평균 비율. 레어가 다섯 이상인 빌드만 센다."""
    rows = []
    for g in groups:
        per, uni, total, rares, builds = collections.defaultdict(list), collections.Counter(), 0, 0, 0
        for people in people_of.values():
            items = _items(people, g)
            rare = _rare(items)
            total, rares = total + len(items), rares + len(rare)
            uni.update(i.get('name') for i in items if i.get('rarity') == 'Unique')
            if len(rare) < 5:
                continue
            builds += 1
            for k, n in collections.Counter(x for i in rare for x in {m[0] for m in _mods(i)}).items():
                per[k].append(n / len(rare))
        rows.append(_of(f'{g[0]} · 레어', rares, total))
        rows += [_of(f'{g[0]} · 고유 {k}', n, total) for k, n in uni.most_common(5)]
        best = sorted(((k, sum(x >= SHARE for x in v), sum(v) / builds) for k, v in per.items()), key=lambda x: (-x[1], -x[2]))[:14]
        rows += [(f'{g[0]} · 옵션 {k}', n, round(avg, 4)) for k, n, avg in best]
    return rows


# 글로 세는 조건: 옵션 글(영어)에 맞는 줄 수
TEXT = {'냉각면역': r'immune to chill', '동결불가': r'cannot be frozen', '부패': r'decompose', '원소적용': r'armour also applies to elemental damage'}
HAS = ('희귀도줄', '희귀도', '공격추가줄', '생명', '총저항', '총카저', '총번저', '저항규모', *TEXT)


def _sums(item):
    mods = _mods(item)
    text = [re.sub(r'\[(?:[^|\]]+\|)?([^\]]+)\]', r'\1', x.get('description', '') if isinstance(x, dict) else x)
            for g in ('implicitMods', 'fracturedMods', 'explicitMods', 'craftedMods', 'desecratedMods') for x in item.get(g) or []]
    res = collections.Counter()
    for t in text:
        m = re.fullmatch(r'\+?(-?\d+)% to (all Elemental|Fire|Cold|Lightning|Chaos)(?: and (Fire|Cold|Lightning|Chaos))? Resistances?', t)
        if m:
            for e in ('Fire', 'Cold', 'Lightning') if m[2] == 'all Elemental' else filter(None, m.groups()[1:]):
                res[e] += int(m[1])
    rarity = [sum(st.values()) for name, _, _, _, st in mods if name.startswith('ItemFoundRarity')]
    return {'희귀도줄': len(rarity), '희귀도': sum(rarity), '공격추가줄': sum(_attack(st) for *_, st in mods),
            '생명': sum(sum(st.values()) for name, _, _, _, st in mods if name == 'IncreasedLife'),
            '총저항': sum(res.values()), '총카저': res['Chaos'], '총번저': res['Lightning'], '저항규모': sum(name == 'AlloyEffectOfResistanceMods' for name, *_ in mods),
            **{k: sum(bool(re.search(p, t, re.I)) for t in text) for k, p in TEXT.items()}}


def _wants(has):
    out = []
    for c in has:
        pairs = [re.fullmatch(r'(\D+)(\d+)', x) for x in c.split()]
        if not pairs or not all(p and p[1] in HAS for p in pairs):
            raise ToolError('bad_input', f'조건은 "희귀도줄1 총저항80"처럼 적는다: {c}. 쓸 수 있는 이름: ' + ', '.join(HAS))
        out.append((c, [(p[1], int(p[2])) for p in pairs]))
    return out


def _match(people_of, group, wants):
    rows, every = [], []
    for b, people in [*people_of.items(), ('모두', None)]:
        sums = every if people is None else [_sums(i) for i in _rare(_items(people, group))]
        if people is not None:
            every += sums
        elif len(people_of) == 1:
            break
        rows += [_of(f'{b} · {c}', sum(all(s[k] >= v for k, v in want) for s in sums), len(sums)) for c, want in wants]
    return rows


def usage(view: Literal['top', 'all', 'slot', 'match'], builds: tuple[str, ...], slot: Slot | None, has: tuple[str, ...], levels: tuple[int, int] | None, sample: int) -> UsageReport:
    """sample = 빌드마다 뽑는 사람 수(top에서는 보일 줄 수)."""
    if sample < 1:
        raise ToolError('bad_input', '사람 수는 1 이상이다')
    if view != 'top' and not builds:
        raise ToolError('bad_input', '빌드를 적는다: "직업+스킬"')
    if view in ('slot', 'match') and not slot:
        raise ToolError('bad_input', '칸을 적는다: ' + ', '.join(g[0] for g in GROUPS))
    group, wants = _group(slot) if slot else None, _wants(has)
    if view == 'match' and not wants:
        raise ToolError('bad_input', '조건을 적는다. 쓸 수 있는 이름: ' + ', '.join(HAS))
    with Web() as w:
        if view == 'top':
            n, rows = _top(w, sample)
            title, bias = '많이 쓰는 빌드', f'사람이 많은 직업 {CLASSES}개만 봄. 한 사람이 스킬 여럿을 써서 비율을 더하면 1을 넘는다'
        else:
            people_of = {b: _people(w, b, levels, sample) for b in builds}
            n = sum(map(len, people_of.values()))
            lv = [c['level'] for p in people_of.values() for c in p]
            title = ', '.join(builds) + ' · ' + (group[0] if group else '모든 칸')
            bias = f'빌드마다 레벨이 높은 사람 100명에서 고르게 뽑음(레벨 {min(lv)}~{max(lv)}). 부유한 쪽으로 치우친다. 비율은 장비 개수로 셈'
            if view == 'slot':
                rows = [((f'{b} · ' if len(builds) > 1 else '') + r[0], *r[1:]) for b, p in people_of.items() for r in _slot(p, group)]
            elif view == 'all':
                rows = _all(people_of, [group] if group else GROUPS)
                bias += f'. 옵션의 수는 레어의 {SHARE:.0%} 이상에 그 옵션이 있는 빌드 수, 비율은 빌드 평균'
            else:
                rows = _match(people_of, group, wants)
                bias += '. 레어만 셈'
        at = w.taken()
    return UsageReport(title=title, league=base.config().league, taken_at=at, sample=n, rows=tuple(rows), bias=bias)


# ---- 조건으로 거른 사람 목록: ninja/people/<번호>.json ----

def _numbers():
    return sorted(int(m[1]) for f in os.listdir(base.var('ninja', 'people', '')) if (m := re.fullmatch(r'n(\d+)\.json', f)))


def _allocated(w, row):
    """그 사람이 트리에서 찍은 노드 번호(무기 세트 1·2에만 찍은 것까지). 캐릭터를 못 받으면 None.

    닌자의 passiveSelection에는 목걸이에 바른 노드와 주얼이 준 노드도 있다. 아이템에 부호 있는 16비트 번호로 적혀 있어 그것을 뺀다."""
    try:
        c = w.person(row['account'], row['name'], PEOPLE_AGE_S)
    except ToolError as e:
        if e.code != 'not_found':
            raise
        return None
    try:
        given = {v & 0xFFFF for i in (c.get('items') or []) + (c.get('jewels') or []) for ms in (i['itemData'].get('mods') or {}).values() for m in ms or []
                 for k, v in (m.get('stats') or {}).items() if re.search(r'granted_passive_hash|grants_notable_hash', k)}
        return {*c['passiveSelection'], *(c.get('passiveSelectionSet1') or ()), *(c.get('passiveSelectionSet2') or ())} - given
    except (KeyError, TypeError, AttributeError) as e:
        raise shape(f'캐릭터의 패시브 ({type(e).__name__} {e})') from e


def people(query: PeopleQuery) -> PeopleList:
    q = query
    if not 1 <= q.n <= MOST:
        raise ToolError('bad_input', f'사람 수는 1~{MOST}이다(닌자가 한 번에 {MOST}명까지 준다)')
    if not (q.skills or q.gems or q.char_class or q.items or q.without or q.keystones or q.anoints or q.affinities or q.levels):
        raise ToolError('bad_input', '닌자가 거르는 조건을 하나는 적는다: 스킬, 젬, 직업, 낀 것, 안 낀 것, 키스톤, 바른 노드, 친화, 레벨')
    if q.sort and q.sort not in q.skills:
        raise ToolError('bad_input', f'{q.sort}의 DPS 순으로 보려면 그 스킬을 조건에도 적는다')
    nodes = {gamedata.node(x).id for x in q.nodes}
    lo, hi = q.levels or (None, None)
    skills = sorted(q.skills, key=lambda x: x != q.sort)      # 닌자는 맨 앞에 적은 스킬의 DPS만 준다
    with Web() as w:
        found = w.search(**{'class': q.char_class, 'skills': skills, 'allskills': q.gems, 'items': [*q.items, *('!' + x for x in q.without)],
                            'keypassives': q.keystones, 'anointed': q.anoints, 'affinities': q.affinities, 'min-level': lo, 'max-level': hi,
                            'sort': q.sort and 'dps-' + q.sort}, max_age_s=PEOPLE_AGE_S)
        at = w.taken()
        picked, looked = found['rows'][:q.n], None
        if nodes:
            taken = [(r, _allocated(w, r)) for r in picked]
            looked = sum(t is not None for _, t in taken)
            picked = [r for r, t in taken if t is not None and nodes <= t]
    rows = tuple(PersonRow(name=r['name'], account=r['account'], level=r['level'], char_class=r['class'], dps=r['dps'], life=r['life'], es=r['es'], ehp=r['ehp'])
                 for r in picked)
    with base.locked(base.var('ninja', 'people', 'no')):
        nos = _numbers()
        no = (nos[-1] if nos else 0) + 1
        out = PeopleList(id=f'n{no}', query=q, league=base.config().league, taken_at=at, total=found['total'], looked=looked, rows=rows)
        base.write(base.var('ninja', 'people', f'n{no}.json'), dto.dump(out))
        for old in nos:
            if old <= no - PEOPLE_KEEP:
                os.remove(base.var('ninja', 'people', f'n{old}.json'))
    return out


def people_list(id: str) -> PeopleList:
    try:
        if not re.fullmatch(r'n\d+', id):
            raise FileNotFoundError
        with open(base.var('ninja', 'people', id + '.json'), encoding='utf-8') as f:
            text = f.read()
        try:
            return dto.load(PeopleList, text)
        except ToolError as e:
            raise ToolError('not_found', f'사람 목록 {id}은 지난 모양으로 저장돼 읽지 못한다', '같은 조건으로 poe usage people을 다시 부른다') from e
    except FileNotFoundError:
        nos = _numbers()
        raise ToolError('not_found', f'사람 목록 {id}이 없다. ' + (f'있는 것: n{nos[0]}~n{nos[-1]}' if nos else '아직 받은 적이 없다'), 'poe usage people로 받는다') from None


def decode_pob(code):
    return zlib.decompress(base64.urlsafe_b64decode(code + '=' * (-len(code) % 4))).decode('utf-8')


def _with_pob(w, account, name):
    """-> (캐릭터, PoB 코드). 닌자는 둘을 다른 주소로 준다. 캐릭터 답에는 코드가 있는지(hasPathOfBuildingExport)만 있다."""
    c = w.person(account, name, 600)
    if c.get('hasPathOfBuildingExport') is False:
        raise ToolError('outside', f'poe.ninja에 {name}의 PoB 코드가 없다')
    return c, w.pob(account, name, 600)


def character(account: str, name: str) -> ReceivedBuild:
    with Web() as w:
        return _receive(w, account, name)


def characters(rows: list[PersonRow]) -> tuple[list[ReceivedBuild], dict[str, str]]:
    """-> (받은 빌드들, {이름: 못 받은 까닭}). 탭은 한 번만 빌린다. 부른 쪽이 짝을 맞추게 계정과 이름은 rows의 글자 그대로 준다."""
    got, failed = [], {}
    with Web() as w:
        for r in rows:
            try:
                got.append(dataclasses.replace(_receive(w, r.account, r.name), account=r.account, name=r.name))
            except ToolError as e:
                failed[r.name] = e.say
    return got, failed


def _receive(w, account, name):
    account = account.replace('#', '-')
    try:
        try:
            c, code = _with_pob(w, account, name)
        except ToolError as e:
            if e.code != 'not_found':
                raise
            w.forget()                                    # 지난 판이라 없을 수도 있다. 새 판으로 한 번만 더
            c, code = _with_pob(w, account, name)
    except ToolError as e:
        raise ToolError('outside', e.say, e.fix) from e
    try:
        at = datetime.datetime.fromisoformat(c['updatedUtc'].replace('Z', '+00:00')).astimezone(KST).isoformat(timespec='seconds')
        return ReceivedBuild(name=c['name'], account=c['account'], char_class=c['class'], level=c['level'], taken_at=at, xml=decode_pob(code),
                             affinity_items=c.get('affinityItems'))
    except (KeyError, TypeError, AttributeError, ValueError, zlib.error) as e:
        raise shape(f'캐릭터 ({type(e).__name__} {e})') from e
