"""표를 새로 만든다. 어느 표를 어디서 받는지는 store의 SOURCES와 TABLES에 있다. 앞의 표를 이어받지 않아, 빈 자리에서 받아도 같은 표가 된다. 사람이 부를 때만 돈다."""
import json, math, os, re, unicodedata, urllib.parse

from app import base
from app.base import ToolError
from app.contracts import PobTable, TableInfo, TradeNames

from . import extra, option, store, web

BUILD = {}                      # 표 이름 -> 만드는 함수(trade) -> (출처, 판, {파일: 내용})


def builds(name):
    return lambda f: BUILD.setdefault(name, f)


def pob(name) -> PobTable:
    from app import engine
    return engine.dump(name)


def refresh(table: str, trade: TradeNames | None = None) -> TableInfo:
    if table not in BUILD:
        raise ToolError('not_found', f"그런 표가 없다: {table}. 있는 것: {', '.join(store.TABLES)}")
    if trade is None and '카카오 거래소' in store.TABLES[table].sources:
        raise ToolError('bad_input', f'{table}은 거래소의 이름 목록이 있어야 한다', f'poe data refresh {table}')
    source, version, files = BUILD[table](trade)
    n, old = _rows(files[store.TABLES[table].files[0]]), store.info(table)
    if n < 0.8 * (old.rows if old else 1):
        raise ToolError('outside', f'{table}: 새로 받은 줄이 {n}개로 ' + (f'앞의 {old.rows}개보다 많이 적어 바꾸지 않았다. 지금 표는 {old.fetched_at}의 것' if old else '쓸 것이 없다') + '. 쪽의 모양이 바뀌었는지 본다')
    mark, at = store.fingerprint(files), base.now()
    for f, b in files.items():
        if not store.have(f) or b != store.load(f):
            store.save(f, b)
    info = TableInfo(1, table, source, version, mark, at, old.changed_at if old and old.fingerprint == mark else at, n)
    base.write(store.path(f'{table}.meta.json'), base.dto.dump(info))
    store.load.cache_clear()
    return info


def refresh_all(names, say) -> dict[str, TableInfo | str]:
    """모든 표를 store.TABLES의 차례로 받는다. 한 표가 막혀도 나머지를 받고, 막힌 표에는 까닭을 적는다. names = 거래소의 이름 목록을 받는 함수, say = 받는 중인 표를 알리는 함수"""
    trade, out = None, {}
    for t, x in store.TABLES.items():
        say(t)
        try:
            if '카카오 거래소' in x.sources:
                trade = trade or names()
            out[t] = refresh(t, trade)
        except ToolError as e:
            out[t] = str(e)
        except (LookupError, TypeError, ValueError, AttributeError) as e:      # 쪽의 모양이 바뀌면 읽다가 난다
            out[t] = f'{t}: 받은 것을 읽지 못했다({type(e).__name__}: {e}). 그쪽의 모양이 바뀌었는지 본다'
    return out


def _rows(body):
    if isinstance(body, dict) and set(body) == {'first', 'last'}:      # 레어이름
        return len(body['first']) + len(body['last'])
    if isinstance(body, dict) and isinstance(body.get('rows'), (list, dict)):
        return len(body['rows'])
    return len(body['mods']) if isinstance(body, dict) and 'mods' in body and 'w' in body else len(body)


# ---------- 옵션

def _lines():
    """{해시: [줄마다 묶음 하나인 정규식]}. PoB의 거래소 표가 줄바꿈을 지운 글을 문구의 틀로 다시 가른다. 이름이 들어가는 빈칸에는 무엇이나 맞는다"""
    out = {}
    for r in pob('phrases').rows:
        for f in r['forms']:
            if '\n' in f['text']:
                blank = lambda m: '\0' if int(m[1] or 0) in (f['named'] or ()) else '#'
                t = re.sub(r'\{(\d*)(?::[^}]*)?\}', blank, option.plain(f['text']))
                out.setdefault(r['hash'], []).append(re.compile(' '.join(f'({re.escape(x)})' for x in t.split('\n')).replace(re.escape('\0'), '.+')))
    return out


@builds('옵션')
def _stats(trade):
    """번호 -> [한국어, 영어]. 무엇이 있는지는 PoB의 거래소 표가 정하고 한국어는 거래소의 것이다"""
    t, lines, out = pob('stats'), _lines(), {}
    for sid in dict.fromkeys([*trade.stats, *t.rows]):
        en = t.rows.get(sid)
        bonded, plain = ('Bonded: ', en[8:]) if (en or '').startswith('Bonded: ') else ('', en)
        rows = lines.get(sid.split('stat_')[-1].split('|')[0], ()) if not bonded else [x for r in lines.values() for x in r]      # 결속 옵션의 해시는 문구의 틀에 없다
        m = en and next((m for x in rows for m in [x.fullmatch(plain)] if m), None)
        out[sid] = [trade.stats.get(sid), bonded + '\n'.join(m.groups()) if m else en]
    return 'PoB Data/TradeSiteStats.lua, 한국어는 카카오 거래소의 옵션 목록', t.commit, {'stats.json': out}


# ---------- 보스

BOSSES = ('The Arbiter of Ash', 'The Arbiter of Divinity', 'Xesht, We That Are One', 'The King in the Mists', 'Olroth, Origin of the Fall', 'Zarokh, the Temporal', 'The Trialmaster', 'Kosis, The Revelation', 'The Bodach')


def boss_row(en, stuns):
    """poe2db의 보스 쪽에서 저항(고유 등급), 그 보스가 나오는 지역의 쪽에서 레벨, 체력, 방어도. stuns = 몬스터의 안쪽 이름 -> 기절 한계(100 = 1배)"""
    page = web.page(en)
    res = re.findall(r'uniqueitem&quot;&gt;Unique&lt;/span&gt; (-?\d+)%"[^>]*><img[^>]*IconEnemyResistance(Fire|Cold|Lightning|Chaos)', page)[:4]
    if len({e for _, e in res}) < 4:
        raise ToolError('not_found', f'{en}: poe2db의 쪽에 몬스터의 저항이 없다')
    ids = [i for i in dict.fromkeys(re.findall(r'Metadata/Monsters/[\w/]+', page)) if i in stuns and not re.search(r'/(BossBase|PinnacleBossBase|Monster)$', i)]
    stun = {stuns[i] for i in ids}
    if not stun:
        raise ToolError('not_found', f'{en}: 게임 데이터에서 기절 한계를 찾지 못했다')
    found = []
    for area in dict.fromkeys(re.findall(r'class="WorldAreas"[^>]*href="([^"]+)"', page.split('<th>Area<td>', 1)[-1].split('<tr>', 1)[0])):
        at = store.address('poe2db', 말='us', 쪽=area)
        for row in re.findall(r'<tr><td>(\d+)<td><a class="MonsterVarieties"[^>]*href="/us/([^"]+)">[^<]*</a>(.*?)(?=<tr>|</table>)', web.get(at)[0].replace('\n', ' '), re.S):
            if web.address(en).endswith('/' + row[1]) or urllib.parse.unquote(row[1]) == urllib.parse.unquote(web.address(en).rsplit('/', 1)[1]):
                cells = [web.text(c).replace(',', '') for c in row[2].split('<td>')[1:]]
                found.append((int(row[0]), float(cells[3]), float(cells[4] or 0), at))
    if not found:
        raise ToolError('not_found', f'{en}: 나오는 지역의 쪽에서 체력과 방어도를 찾지 못했다')
    level, life, armour, url = max(found)
    title = re.search(r'<title>(.*?) - PoE2DB', web.page(en, 'kr'))[1]
    src = store.address('게임 표', 표='MonsterVarieties') + ' (PoiseThreshold)' + (f", 모습마다 {'/'.join(f'{s / 100:g}' for s in sorted(stun))}" if len(stun) > 1 else '')
    return {'ko': title if re.search('[가-힣]', title) else en, 'en': en, 'page_level': level, 'life': life, 'armour': armour, 'res': {e.lower(): float(v) for v, e in res}, 'stun': stuns[ids[0]] / 100,
            'source': {'life': url, 'armour': url, 'res': web.address(en), 'stun': src}}


def _boss_rows(names):
    """-> (줄, 쪽에 수치가 없어 못 만든 것 {이름: 까닭}). 쪽을 못 받은 것은 오류다"""
    stuns, rows, lost = {m['Id']: int(m['PoiseThreshold']) for m in web.game('MonsterVarieties')}, {}, {}
    for en in names:
        try:
            rows[en] = boss_row(en, stuns)
        except ToolError as e:
            if e.code != 'not_found':
                raise
            lost[en] = e.say
    return rows, lost


@builds('보스')
def _bosses(trade):
    """사용자가 poe data boss --new로 더한 보스도 이름을 이어받아 다시 받는다"""
    rows, lost = _boss_rows(dict.fromkeys([*BOSSES, *(store.load('boss.json')['rows'] if store.have('boss.json') else ())]))
    return 'poe2db의 보스와 지역 쪽, 기절 한계는 게임 표, 레벨표는 PoB Data/Misc.lua', None, {'boss.json': {'rows': rows, 'lost': lost}, 'levels.json': pob('levels').rows}


def add_boss(en):
    """처음 찾는 보스를 받아 표에 더한다"""
    now = store.load('boss.json')
    rows, lost = _boss_rows([en])
    if lost:
        raise ToolError('not_found', lost[en])
    store.save('boss.json', {'rows': {**now['rows'], **rows}, 'lost': {k: v for k, v in now['lost'].items() if k != en}})


# ---------- 트리

ALLOCATE = 'explicit.stat_2954116742|'


def _places():
    """{노드 번호: (x, y)}. 묶음의 가운데에서 궤도의 반지름만큼, 위에서 시계 방향으로. 가운데는 여섯 자리, 소수 둘째 자리까지 쓴다(게임 화면과 맞춰 본 자리가 그랬다)"""
    d, out = json.loads(web.get(store.address('게임 트리'))[0]), {}
    for g in d['groups']:
        x, y = (math.floor(float(f'{g[k]:.6g}') * 100 + 0.5) / 100 for k in 'xy')
        for n in g['passives']:
            r, a = d['orbit_radii'][n['radius']], 2 * math.pi * n['position_clockwise'] / d['skills_per_orbit'][n['radius']]
            out[str(n['hash'])] = x + r * math.sin(a), y - r * math.cos(a)
    return out


@builds('트리')
def _tree(trade):
    """모양은 PoB, 자리는 게임 파일. 전직만 PoB가 따로 옮겨 놓은 자리다. 한국어 이름은 거래소의 '할당 …' 옵션, 없으면 poe2db"""
    t, at = pob('tree'), store.address('poe2db 트리', 말='kr')
    db, spot = json.loads(web.get(at)[0])['nodes'], {**_places(), **store.hand('tree_xy.json')['nodes']}
    allocated = {k[len(ALLOCATE):]: v[0].removeprefix('할당 ') for k, v in store.load('stats.json').items() if k.startswith(ALLOCATE) and v[0]}
    out = {}
    for i, n in t.rows.items():
        d = db.get(i) or {}
        there = option.plain(d['name']) if d.get('name') and d.get('id') == n['stringId'] else None
        kind = ('image' if n['type'] == 'OnlyImage' else 'start' if n['start'] else 'ascendancy' if n.get('ascendancy') else 'jewel' if n['type'] == 'Socket' else 'attribute' if n['attribute'] else {'Notable': 'notable', 'Keystone': 'keystone'}.get(n['type'], 'small'))
        x, y = (n['x'], n['y']) if n.get('ascendancy') or i not in spot else spot[i]
        out[i] = {'sid': n['stringId'], 'ko': allocated.get(i) or there, 'en': n['name'], 'kind': kind, 'x': round(x, 2), 'y': round(y, 2),
                  'links': [x for x in n['links'] or ()], 'lines': [str(x) for x in n['stats'] or ()], 'locked': n['locked']}
    for i, n in out.items():
        n['links'] = [x for x in n['links'] if str(x) in out]
    return 'PoB TreeData, 자리는 게임 파일, 한국어는 거래소, 없으면 ' + at, t.commit, {'tree.json': out}


# ---------- 제작: 옵션의 줄

LORDS = ('ulaman_mod', 'kurgal_mod', 'amanamu_mod')
_NUMS = re.compile(r'\((-?\d+(?:\.\d+)?)-(-?\d+(?:\.\d+)?)\)|(?<![\w.])(\d+(?:\.\d+)?)')


def slug(name):
    """영어 이름 -> 닌자의 이름. 글자 위의 부호는 뗀다"""
    return re.sub(r'[^a-z0-9]+', '-', re.sub('[\u0300-\u036f]', '', unicodedata.normalize('NFKD', name.lower().replace("'", '')))).strip('-')


def _numbers(text, template):
    """옵션 글의 수 [(최소, 최대)]. 거래소의 문구에서 #인 자리만 값이고, 문구에 박힌 수는 값이 아니다"""
    if template and '#' in template:
        parts = [re.escape(p) for p in template.replace(' (Local)', '').replace('\n', ' ').split('#')]
        m = re.fullmatch(r'(\([^()]*\)|[+-]?\d+(?:\.\d+)?)'.join(parts), text.replace('\n', ' '))
        if m:
            return [(float(a), float(b)) if a else (float(c), float(c)) for g in m.groups() for a, b, c in _NUMS.findall(g.lstrip('+'))]
    return [(float(a), float(b)) if a else (float(c), float(c)) for a, b, c in _NUMS.findall(text)]


def _mod(mid, m):
    """PoB의 옵션 하나 -> 쪽, 묶음, 레벨, 비중, 스탯과 그 범위(줄 안의 수의 평균). 스탯은 옵션 글의 줄 차례로 놓는다"""
    lines = [str(m[str(i)]) for i in range(1, 9) if str(i) in m]
    hashes = {k: v[0] for k, v in dict(m.get('tradeHashes') or {}).items() if v and v[0]}
    order = sorted(hashes, key=lambda k: (next((i for i, x in enumerate(lines) if hashes[k] in x or x in hashes[k]), 99), int(k)))
    spans = []
    for k in order:
        ns = _numbers(hashes[k], option.en('explicit.stat_' + k))
        spans.append([round(sum(n[i] for n in ns) / len(ns), 2) for i in (0, 1)] if ns else [0.0, 0.0])
    keys, tags = list(m.get('weightKey') or ()), list(m.get('modTags') or ())
    return {'side': {'Prefix': 'P', 'Suffix': 'S'}.get(m.get('type')), 'group': m.get('group') or mid, 'level': m.get('level') or 0, 'weights': [list(x) for x in zip(keys, m.get('weightVal') or ())],
            'stats': ['stat_' + k for k in order], 'spans': spans, 'range': spans[0] if spans else [0.0, 0.0], 'lord': next((t for t in LORDS if t in keys or t in tags), None)}


# 촉매가 키우는 옵션의 꼬리표. 말은 poe2db의 촉매 글, 꼬리표는 PoB의 modTags(Classes/Item.lua의 catalystTags와 같다)
_WORDS = {'Life': ['life'], 'Mana': ['mana'], 'Armour , Evasion and Energy Shield': ['defences', 'armour', 'evasion', 'energy_shield'], 'Physical': ['physical'], 'Fire': ['fire'], 'Cold': ['cold'], 'Lightning': ['lightning'],
          'Chaos': ['chaos'], 'Attack': ['attack'], 'Caster': ['caster'], 'Speed': ['speed'], 'Attribute': ['attribute'], 'Minion': ['minion']}


def _catalysts(dumps, raw):
    """촉매의 닌자 이름 -> 그것이 키우는 스탯. 반지와 목걸이용은 거기 붙을 수 있는 옵션에서, 정제된 것은 주얼 옵션에서"""
    out = {}
    for href, body in re.findall(r'<a class="[^"]*item_currency[^"]*"[^>]*href="([^"/]*Catalyst)"[^>]*>(?:<img[^>]*>)?[^<]+</a>(.*?)(?=<a class="[^"]*item_currency|$)', web.page('Catalysts')):
        m = re.search(r'enhances (.+?) modifiers on a (ring or amulet|jewel)', web.text(body))
        if not m or m[1] not in _WORDS:
            continue
        jewel, found = m[2] == 'jewel', set()
        for sec, names_ in (('mods', ('mods.Jewel',) if jewel else ('mods.Item',)), ('veiled', ('mods.Desecrated',))):
            for n in names_:
                for i, r in dumps[n].rows.items():
                    keys = {k for k, w in (raw[sec].get(i) or {'weights': []})['weights'] if w}
                    if set(_WORDS[m[1]]) & set(r.get('modTags') or ()) and any('jewel' in k and k != 'jewellery' for k in keys) == jewel and (jewel or keys & {'ring', 'amulet'}):
                        found.update(raw[sec][i]['stats'])
        out[slug(urllib.parse.unquote(href).replace('_', ' '))] = sorted(found)
    return out


def _sockets(rows):
    """거래소의 종류 -> 보통 베이스에 뚫을 수 있는 가장 많은 홈. PoB의 socketLimit은 타락과 특별한 베이스로 하나씩 더 붙는 것까지 센 수라 둘을 뺀다.
    쌓인 매물(타락 안 한 것)과 맞는다: 장갑·투구·장화·방패·한손 1, 갑옷·양손 2가 대부분이고 하나 더 많은 것은 드물다(2026-12-27에 셈)"""
    kinds, out = {b['en']: b['category'] for b in store.load('bases.json')}, {}
    for b in rows.values():
        c = kinds.get(b['name'])
        if c and b.get('socketLimit') and b['socketLimit'] > 2:
            out[c] = max(out.get(c, 0), b['socketLimit'] - 2)
    return dict(sorted(out.items()))


@builds('제작')
def _pools(trade):
    """craft_pools.json: w = 비중 묶음, 원천마다 {mod_id: [쪽, 묶음, 레벨, w의 번호, [스탯], [최소, 최대], 군주|null]}, spans = 스탯마다의 범위, essences, alloys"""
    names_ = {'mods': ('mods.Item', 'mods.Jewel'), 'veiled': ('mods.Desecrated',), 'bloodmarks': ('mods.Bloodmarked',)}
    dumps = {n: pob(n) for ns in names_.values() for n in ns}
    raw = {sec: {i: r for n in ns for i, m in dumps[n].rows.items() for r in [_mod(i, m)] if r['side']} for sec, ns in names_.items()}
    # 바알 오브의 타락 인챈트. 접두도 접미도 아니다(쪽이 null). 비중이 없는 SpecialCorrupted는 베이스에 붙는다는 말이 없어 뺀다
    raw['corrupted'] = {i: _mod(i, m) for i, m in pob('mods.Corruption').rows.items() if m.get('type') == 'Corrupted'}
    only, ess = pob('mods.Exclusive').rows, {}
    for e in pob('essences').rows.values():
        ess[slug(e['name'])] = {'name': e['name'], 'tier': e['tierLevel'], 'm': {k.replace(' ', ''): v for k, v in e['mods'].items()}}
    for e in ess.values():                          # 에센스 전용 행은 따로 있다
        for i in e['m'].values():
            if i not in raw['mods'] and i in only and _mod(i, only[i])['side']:
                raw['mods'][i] = _mod(i, only[i])
    for i in ('EssenceAbyssPrefix', 'EssenceAbyssSuffix', 'EssenceOnslaughtonKill1', *(i for _, m in extra.ALLOYS.values() for i in m.values())):
        if i not in raw['mods'] and i in only:
            raw['mods'][i] = _mod(i, only[i])
    extra.fix_essences(ess, raw['mods'])
    alloys = {k: {'name': n, 'm': m} for k, (n, m) in extra.ALLOYS.items()}
    lost = sorted({f'{k} {i}' for g in (ess, alloys) for k, e in g.items() for part in ('m', 'm2') for c, i in (e.get(part) or {}).items() if i not in raw['mods'] and c not in (e.get('alts') or {})})
    weights, body, spans = {}, {}, {}
    for sec, rows in raw.items():
        body[sec] = {}
        for i, r in sorted(rows.items(), key=lambda x: (x[1]['side'], x[1]['group'], x[1]['level'], x[0])):
            w = weights.setdefault(json.dumps(r['weights']), len(weights))
            body[sec][i] = [r['side'], r['group'], r['level'], w, r['stats'], r['range'], r['lord']]
            if len(r['stats']) > 1:
                spans[i] = r['spans']
    commit = dumps['mods.Item'].commit
    tags = {}
    rows = pob('bases').rows
    for b in rows.values():
        tags.setdefault(b['name'], set()).update(b['tags'])
    return 'PoB Data/Mod*.lua, Essence.lua, Bases. 합금과 에센스의 빈 곳은 poe2db(app/gamedata/extra.py)', commit, {
        'craft_pools.json': {**body, 'spans': spans, 'essences': dict(sorted(ess.items())), 'alloys': alloys, 'w': [json.loads(k) for k in weights], 'lost': lost, 'catalysts': _catalysts(dumps, raw), 'sockets': _sockets(rows)}, 'base_tags.json': {k: sorted(v) for k, v in sorted(tags.items())}}


# ---------- 이름

PAGES = ('Helmets', 'Body_Armours', 'Gloves', 'Boots', 'Tower_Shields', 'Crest_Shields', 'Targes', 'Bucklers', 'Foci', 'Quivers', 'Belts', 'Amulets', 'Rings', 'One_Hand_Maces', 'Two_Hand_Maces', 'Sceptres', 'Spears', 'Bows',
         'Crossbows', 'Quarterstaves', 'Wands', 'Staves', 'Claws', 'Daggers', 'One_Hand_Swords', 'Two_Hand_Swords', 'One_Hand_Axes', 'Two_Hand_Axes', 'Flails', 'Talismans', 'Jewels', 'Traps', 'Charms', 'Life_Flasks', 'Mana_Flasks')
# poe2db가 적는 아이템 종류 -> 거래소의 종류(이름은 PoB Classes/TradeHelpers.lua). 거래소의 목록은 큰 갈래까지만 준다
CATEGORY = {'Helmet': 'armour.helmet', 'BodyArmour': 'armour.chest', 'Gloves': 'armour.gloves', 'Boots': 'armour.boots', 'Shield': 'armour.shield', 'TowerShield': 'armour.shield', 'CrestShield': 'armour.shield', 'Targe': 'armour.shield',
            'Buckler': 'armour.buckler', 'Focus': 'armour.focus', 'Quiver': 'armour.quiver', 'Belt': 'accessory.belt', 'Amulet': 'accessory.amulet', 'Ring': 'accessory.ring', 'OneHandMace': 'weapon.onemace', 'TwoHandMace': 'weapon.twomace',
            'Sceptre': 'weapon.sceptre', 'Spear': 'weapon.spear', 'Bow': 'weapon.bow', 'Crossbow': 'weapon.crossbow', 'Warstaff': 'weapon.warstaff', 'Wand': 'weapon.wand', 'Staff': 'weapon.staff', 'Claw': 'weapon.claw', 'Dagger': 'weapon.dagger',
            'OneHandSword': 'weapon.onesword', 'TwoHandSword': 'weapon.twosword', 'OneHandAxe': 'weapon.oneaxe', 'TwoHandAxe': 'weapon.twoaxe', 'Flail': 'weapon.flail', 'Talisman': 'weapon.talisman', 'TrapTool': 'weapon.trap', 'Jewel': 'jewel',
            'UtilityFlask': 'charm', 'LifeFlask': 'flask.life', 'ManaFlask': 'flask.mana'}


def _key(s):
    return re.sub(r'[^a-z0-9]', '', urllib.parse.unquote(s).lower())


@builds('이름')
def _names(trade):
    """화폐와 재료, 베이스, 직업. 무엇이 있는지는 거래소의 목록과 PoB, 영어 짝은 게임 표, 베이스의 한국어 짝은 poe2db의 한국어판"""
    english = {}
    for r in web.game('BaseItemTypes'):
        english.setdefault(r['Name (Korean)'], []).append(r['Name'])
    pick = lambda i, ens: next((e for e in ens if slug(e) == i), ens[0] if ens else i)
    out = {**store.hand('ninja_ids.json')['static.json'], **{i: {'ko': ko, 'en': pick(i, english.get(ko, [])), 'group': g} for i, (ko, g) in trade.items.items()}}
    dump = pob('bases')
    known, links = {_key(b['name']): b['name'] for b in dump.rows.values()}, []
    for p in PAGES:
        links += re.findall(r'<a class="whiteitem ([A-Za-z]+)"[^>]*href="([^"/]+)">([^<]+)</a>', web.page(p.replace('_', ' '), 'kr'))
    bases = {}
    for cls, href, ko in links:
        if cls in CATEGORY:
            bases.setdefault(ko.strip(), {'ko': ko.strip(), 'en': known.get(_key(href)) or urllib.parse.unquote(href).replace('_', ' '), 'cls': cls, 'category': CATEGORY[cls]})
    have = {_key(v['en']) for v in out.values()}                      # 거래소의 목록에 없는 증강물(우상, 영혼 핵)
    augments = dict((_key(h), web.text(t)) for h, t in re.findall(r'<a [^>]*href="([^"/]+)"[^>]*>([^<]*[가-힣][^<]*)</a>', web.page('Augment', 'kr')))
    for en in pob('mods.Runes').rows:
        if _key(en) not in have and augments.get(_key(en)):
            out[slug(en)] = {'ko': augments[_key(en)], 'en': en, 'group': 'Runes'}
    kr, us = (json.loads(web.get(store.address('poe2db 트리', 말=x))[0])['classes'] for x in ('kr', 'us'))
    classes = {}
    for a, b in zip(kr, us):
        both = {x['id']: x['name'] for x in b['ascendancies'] or ()}
        classes.update({b['name']: a['name'], **{both[x['id']]: x['name'] for x in a['ascendancies'] or () if both.get(x['id']) and x['name']}})
    return '카카오 거래소의 이름 목록, PoB Data/Bases, 영어 짝은 게임 표, 베이스의 한국어 짝은 poe2db', dump.commit, {
        'static.json': out, 'bases.json': sorted(bases.values(), key=lambda b: (b['category'], b['en'])), 'classes.json': classes, 'trade_types.json': {ko: [group, list(dict.fromkeys(english.get(ko, ())))] for ko, group in sorted(trade.bases.items())}}


@builds('혈통 젬')
def _lineage(trade):
    """PoB가 혈통으로 적지 않은 젬이 있어 poe2db의 목록을 더한다"""
    dump, own = pob('gems'), store.hand('ninja_ids.json')['lineage.json']
    known = {_key(g['name']) for g in dump.rows.values() if (g.get('tags') or {}).get('lineage')} | {_key(h) for h in re.findall(r'href="/us/([^"/]+)"', web.page('Lineage Supports'))}
    gems = {r['Name']: r['Name (Korean)'] for r in web.game('BaseItemTypes') if '/Items/Gem' in r['Id'] and not r['Name'].startswith('[DNT') and _key(r['Name']) in known}
    rows = {own.get(slug(n), slug(n)): {'ko': ko, 'en': n, 'group': 'LineageSupportGems'} for n, ko in sorted(gems.items())}
    return 'PoB Data/Gems.lua와 ' + web.address('Lineage Supports') + ', 한국어는 게임 표', dump.commit, {'lineage.json': rows}


@builds('고유')
def _uniques(trade):
    dump, rows = pob('uniques'), {}
    for kind, texts in dump.rows.items():
        for t in texts if kind not in ('new', 'race') else ():
            rows[t.strip().split('\n')[0].strip()] = t.strip()
    known, ko = {_key(n) for n in rows} | {_key(h) for h in re.findall(r'href="/us/([^"/]+)"[^>]*><span class="uniqueName">', web.page('Unique item'))}, {}      # 서판처럼 PoB에 없는 것은 poe2db에만 있다
    for r in web.game('Words'):
        if r['Wordlist'] == '6' and _key(r['Text2']) in known:
            ko.setdefault(r['Text2 (Korean)'], set()).add(r['Text2'])
    out = {k: next(iter(v)) for k, v in sorted(ko.items()) if len(v) == 1}
    return 'PoB Data/Uniques와 ' + web.address('Unique item') + ', 한국어는 게임 표', dump.commit, {'unique_names.json': out, 'uniques.json': dict(sorted(rows.items()))}


@builds('레어이름')
def _rare(trade):
    """레어의 이름은 게임의 낱말 표에서 앞말(목록 1)과 뒷말(목록 2)을 하나씩 뽑아 붙인 것이다"""
    words = {k: {r['Text2'].strip(): r['Text2 (Korean)'] for r in web.game('Words') if r['Wordlist'] == n and r['Text2 (Korean)']} for k, n in (('first', '1'), ('last', '2'))}
    return store.address('게임 표', 표='Words'), store.SOURCES['게임 표'].version, {'rare_names.json': words}


@builds('퀘스트')
def _quests(trade):
    dump = pob('quests')
    return 'PoB의 트리에 든 퀘스트 보상 노드', dump.commit, {'quest_keys.json': dump.rows}


@builds('룬형태')
def _runeshape(trade):
    """보상 목록을 화면에 보이는 글 그대로. 젬은 앞에 '스킬 레벨 20: '이나 '보조: '가 붙는다. 이름이 같은 다른 룬은 id만 다르다"""
    page, support = web.page('Runeshape Combinations', 'kr'), {_key(g['name']) for g in pob('gems').rows.values() if g['gemType'] == 'Support'}
    ids = {}
    for f in ('static.json', 'lineage.json'):
        for i, r in store.load(f).items():
            ids.setdefault(r['ko'], []).append((i, r['en']))
    rows, n = {}, 0
    for r in re.findall(r'<div class="d-flex justify-content-between"><div><span>(.*?)</span>\s*<span class="default small">', page):
        m = re.fullmatch(r'(.+?)(?: \(Level (\d+)\))?(?: x(\d+))?', web.text(r))
        n += 1
        ko, href = m[1], (re.search(r'href="(?:[^"]*/)?([^"/]+)"', r) or ['', ''])[1]
        if 'class="gemitem"' in r:                      # 화폐에 붙은 (Level 20)은 쪽의 잘못이다
            ko = ('보조: ' if _key(href) in support else f'스킬 레벨 {m[2]}: ' if int(m[2] or 1) > 1 else '스킬: ') + ko
        for i, en in ids.get(m[1]) or [(slug(urllib.parse.unquote(href).replace('_', ' ')) or m[1], urllib.parse.unquote(href).replace('_', ' ') or m[1])]:
            rows[ko, i, int(m[3] or 1)] = {'id': i, 'ko': ko, 'en': en or i, 'count': int(m[3] or 1)}
    return web.address('Runeshape Combinations', 'kr'), None, {'runeshape.json': {'seen': n, 'rows': [rows[k] for k in sorted(rows, key=str)]}}


# ---------- 비중

_GROUP = {'1': 'base', '10': 'desecrated', '13': 'essence'}
_SIDE = {'prefix': 'P', 'suffix': 'S', 'corrupted': 'C'}


def _site_ranges(vals):
    """사이트의 수치 '[[a,b],c]' -> 견줄 [최소, 최대]들: 줄마다의 값과 그 평균"""
    v = [[float(y) for y in (x if isinstance(x, list) else [x, x])] for x in json.loads(vals or '[]')]
    rs = [x for x in v if len(x) == 2 and x[0] != x[1]]
    return v + ([[round(sum(x[i] for x in rs) / len(rs), 2) for i in (0, 1)]] if rs else [])


@builds('비중')
def _site_weights(trade):
    """사이트의 옵션과 PoB의 옵션 행을 묶음 이름과 등급의 레벨, 수치로 잇는다. 비중 1 이하는 사이트가 값을 안 넣은 자리라 모름(null)이다"""
    from . import pool
    body, date = web.get(store.address('Craft of Exile'))
    d = json.loads(re.sub(r'^poecd=', '', body))
    P, tags_of = store.load('craft_pools.json'), store.load('base_tags.json')
    names = {b['id_base']: b['name_base'] for b in d['bases']['seq']}
    mm = {m['id_modifier']: m for m in d['modifiers']['seq'] if m['affix'] in _SIDE}
    groups = {k: json.loads(m['modgroups'] or '[]') or [] for k, m in mm.items()}
    kind = {k: 'corrupted' if m['affix'] == 'corrupted' else _GROUP.get(m['id_mgroup'], 'other') for k, m in mm.items()}
    items = {b['name_bitem']: b['id_base'] for b in d['bitems']['seq'] if b['id_base'] in names}
    tags = {b: set() for b in names}
    for n, b in items.items():
        t = tags_of.get(n) or tags_of.get(re.sub(r'^(Runeforged|Runemastered) ', '', n))
        if t:
            tags[b].add(frozenset(t))
    out = {}
    for b in names:
        fam = {}                                            # (원천, 쪽, 묶음, 스탯) -> {옵션 레벨: (mod_id, 범위들)}
        for sec in ('mods', 'veiled'):
            for mid, r in P[sec].items():
                if any(pool.spawn(P['w'][r[3]], t) > 0 for t in tags[b]):
                    fam.setdefault((sec, r[0], r[1], tuple(r[4])), {})[r[2]] = (mid, [[float(x) for x in s] for s in (P['spans'].get(mid) or [r[5]])] + [[float(x) for x in r[5]]])
        mine = {k: sorted(d['tiers'][k][b], key=lambda t: int(t['ilvl'])) for k in mm if b in (d['tiers'].get(k) or {})}
        cand = []
        for k, ts in mine.items():
            if kind[k] in ('base', 'desecrated'):
                for f, lv in fam.items():
                    if f[0] == ('mods' if kind[k] == 'base' else 'veiled') and f[1] == _SIDE[mm[k]['affix']]:
                        hit = [t for t in ts if int(t['ilvl']) in lv]
                        val = sum(any(x in _site_ranges(t['nvalues']) for x in lv[int(t['ilvl'])][1]) for t in hit)
                        if hit and (f[2] in groups[k] or val):
                            cand.append((val + len(hit) + 20 * (f[2] in groups[k]) - abs(len(lv) - len(ts)), k, f))
        pair, used = {}, set()
        for _, k, f in sorted(cand, key=lambda c: -c[0]):
            if k not in pair and f not in used:
                pair[k] = f
                used.add(f)
        taken = {fam[f][int(t['ilvl'])][0] for k, f in pair.items() for t in mine[k] if int(t['ilvl']) in fam[f]}
        for k, ts in mine.items():                          # 사이트가 단수·복수 문구를 따로 센 옵션: 같은 묶음에 남은 등급
            if k not in pair and kind[k] == 'base':
                for f, lv in fam.items():
                    if f[0] == 'mods' and f[1] == _SIDE[mm[k]['affix']] and f[2] in groups[k] and all(int(t['ilvl']) in lv and lv[int(t['ilvl'])][0] not in taken for t in ts):
                        pair[k] = f
        tab = {k: [[int(t['ilvl']), float(t['weighting']) if float(t['weighting']) > 1 else None, t['nvalues'], ((fam.get(pair.get(k)) or {}).get(int(t['ilvl'])) or [None])[0]] for t in ts] for k, ts in mine.items()}
        if tab:
            out[b] = tab
    keep = sorted({k for t in out.values() for k in t}, key=int)
    lost = {}                                               # PoB에는 저절로 붙는다고 있는데 비중을 모르는 옵션. craft_options가 뺀다
    for b, tab in out.items():
        have = {x[3] for k, v in tab.items() if kind[k] == 'base' for x in v if x[1] is not None}
        gone = sorted(m for m, r in P['mods'].items() if m not in have and any(pool.spawn(P['w'][r[3]], t) > 0 for t in tags[b]))
        if gone:
            lost[names[b]] = gone
    return store.address('Craft of Exile'), date, {'craft_weights.json': {'bases': names, 'items': items, 'mods': {k: [mm[k]['name_modifier'], _SIDE[mm[k]['affix']], groups[k], kind[k]] for k in keep}, 'w': out, 'lost': lost}}


# ---------- 사원과 대탐험

@builds('사원')
def _temple(trade):
    page = web.page('Atziris Temple', 'kr')
    rooms, medals = {}, {}
    for icon, name, tier, kind, rest in re.findall(r'RoomIcons/(\w+\.webp)" alt="\w+" class="size64" /></div><div class="flex-grow-1 ms-2">([^<]+)<div class="text-white-50">(\d) (.+?)등급</div>(.*?)(?=<div class="flex-shrink-0">|$)', page):
        ko = web.text(name) if icon.startswith(('IconBiome', 'IconVault', 'SacrificeRoom')) else web.text(kind)
        r = rooms.setdefault(ko, {'ko': ko, 'names': {}, 'icon': icon, 'first_tier': int(tier), 'raised_by': [], 'becomes': {}, 'power': 0, 'body': ''})
        r['names'][tier] = web.text(name)
        r['first_tier'] = min(r['first_tier'], int(tier))
        r['body'] += web.text(rest.split('Upgraded by:')[0])
        m = re.search(r'Requires (\d) 발전기', web.text(rest))
        r['power'] = max(r['power'], int(m[1]) if m else 0)
        up = re.search(r'Upgraded by:(.*?)</div>', rest)
        for x in web.text(up[1]).split(' , ' if ' , ' in web.text(up[1]) else ',') if up and not r['raised_by'] and not r['becomes'] else ():
            x = x.strip(' ,')
            m = re.fullmatch(r'\+ ?(.+?) ?= ?(.+)', x)
            if m:
                r['becomes'][m[1].strip()] = m[2].strip()
            elif x:
                m = re.fullmatch(r'(.+?)(?: x(\d))?', x)
                r['raised_by'].append([[m[1].strip()], int(m[2] or 1)])
    for r in rooms.values():
        same = {n for _, n in r['raised_by'] if n > 1}
        if len(r['raised_by']) > 1 and len(same) == 1:                  # '수비실 x3, 초월적 주둔지 x3'은 둘을 합쳐 셋까지다
            r['raised_by'] = [[[k for g, _ in r['raised_by'] for k in g], same.pop()]]
    made = {k for r in rooms.values() for k in r['becomes'].values()}
    helps = {k for r in rooms.values() for g, _ in r['raised_by'] for k in g} | {k for r in rooms.values() for k in r['becomes']}
    for r in rooms.values():
        body = r.pop('body')
        r['kind'] = 'fixed' if r['ko'] in ('건축가의 방', '앗지리의 석실', '희생실') else 'restricted' if '방에 들어갈 수 있게 되면' in body or '방이 들어갈 수 있게 되면' in body else 'room'
        if r['kind'] == 'room' and not (r['raised_by'] or r['ko'] in helps | made or r['icon'] == 'IconVault.webp'):
            raise ToolError('outside', f"사원: {r['ko']}이 어떤 방인지 쪽에서 알 수 없다. 쪽의 모양이 바뀐 것 같다")
    for icon, ko, does in re.findall(r'Incursion2/Medallion(\w+)\.webp" alt="\w+" class="size64" /></div><div class="flex-grow-1 ms-2">([^<]+)<div>(.*?)</div><div class="FlavourText">', page):
        medals[icon] = re.sub(r'(^사용 시 |: ?\{0\}$)', '', web.text(does))
    for f in [r['icon'] for r in rooms.values()] + [f'Medallion{k}.webp' for k in medals]:
        if not os.path.exists(store.path('temple/' + f)):
            os.makedirs(os.path.join(store.HERE, 'temple'), exist_ok=True)
            with open(os.path.join(store.HERE, 'temple', f), 'wb') as h:
                h.write(web.get(store.address('poe2db 그림', 그림=('' if f.startswith('Medallion') else 'RoomIcons/') + f), True)[0])
    return web.address('Atziris Temple', 'kr'), None, {'temple.json': {'rows': list(rooms.values()), 'medallions': medals}}


@builds('대탐험')
def _expedition(trade):
    """아이콘 이름의 목록이 바뀌었는지만 본다"""
    seen = sorted(set(re.findall(r'\b(?:RewardChest|Expedition(?:Marker|Icon))\w+', web.text(web.page('Expedition')))))
    if not seen:
        raise ToolError('outside', '대탐험: 쪽에서 아이콘의 이름을 찾지 못했다')
    return web.address('Expedition'), None, {'expedition.json': {'rows': seen}}


# ---------- 문구의 틀

@builds('문구')
def _phrases(trade):
    """phrases.json: 수를 지운 글 -> [[틀, 거래소 번호의 해시, [내부 이름]]]. mod_tags.json: 해시 -> [이름표]. legacies.json: 유산 -> 효과. affinities.json: 소문자 친화 -> [이름표, [효과]]. rune_mods.json: 룬 -> {부위: [해시]}. base_kinds.json: 베이스 -> [종류, 제 속성을 가진 갈래|null]"""
    dump, runes, bases = pob('phrases'), pob('mods.Runes'), pob('bases')
    out = {}
    for r in dump.rows:
        for x in r['forms']:
            f = option.form(x['text'], tuple(x['named'] or ()))
            row = [f, r['hash'], r['stats']]
            if row not in out.setdefault(option.shape(f), []):
                out[option.shape(f)].append(row)
    full, kinds = {r['hash'] for r in dump.rows}, {}
    whole = {a: r['hash'] for r in dump.rows for a in r['alone'] or () if a not in full}
    for b in bases.rows.values():
        own = next((k for k in ('weapon', 'armour', 'flask', 'charm') if b.get(k)), None) or ('caster' if {'wand', 'staff', 'sceptre'} & set(b['tags']) else None)
        kinds[b['name']] = [b['type'].lower(), own]
    tags = {}      # 해시가 하나뿐인 옵션의 이름표만 믿는다. 둘을 함께 주는 옵션의 이름표는 둘의 합이다
    for n in ('Item', 'Exclusive', 'Desecrated', 'Bloodmarked', 'Corruption', 'Jewel', 'Flask', 'Charm'):
        for m in pob('mods.' + n).rows.values():
            if len(m.get('tradeHashes') or {}) == 1 and m.get('modTags'):
                h = whole.get(k := next(iter(m['tradeHashes'])), k)
                tags[h] = tags.get(h, set(m['modTags'])) & set(m['modTags'])
    return 'PoB Data/StatDescriptions, Mod*.lua, Bases', dump.commit, {
        'legacies.json': {n: option.plain(m[1]).rstrip('.') for n, t in sorted(pob('legacies').rows.items()) for m in [re.search(r' which grants (.+)', t, re.S)] if m},
        'affinities.json': {n: [a['tag'], [option.plain(x) for x in a['lines']]] for n, a in sorted(pob('affinities').rows.items())},
        'mod_tags.json': {h: sorted(t) for h, t in sorted(tags.items()) if t},
        'phrases.json': out, 'rune_mods.json': {n: {s: sorted(whole.get(h, h) for h in m.get('tradeHashes') or {}) for s, m in v.items()} for n, v in sorted(runes.rows.items())}, 'base_kinds.json': dict(sorted(kinds.items()))}
