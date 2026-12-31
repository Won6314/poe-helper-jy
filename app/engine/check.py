"""짧은 확인: 캐릭터 `지금`을 여러 길로 재도 값이 같은가. 옛 측정기(pob-measure)와 옛 조건 파일이 있으면 그것과도 견준다.
python3 -m app.engine.check                         1분 안의 것
python3 -m app.engine.check 옛값 [빌드.xml …] | 고치기 견줄.xml | 트리 [다른.xml …] | 표 노드수 장면 … | 점수 | 퀘스트 | 쌍수 | 이어 | 못읽음 [옵션 번호 …]   하나를 자세히"""
from __future__ import annotations

import contextlib
import dataclasses
import glob
import hashlib
import html
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time

from app import base, contracts as C
from app import engine
from app.engine import call, place

OLD = os.path.join(base.ROOT, 'pob-measure')
RES = ('fire', 'cold', 'lightning', 'chaos')


NOW = '지금'
SAMPLE = os.path.join(base.ROOT, 'app', 'samples', 'e2e', 'var', 'characters', '시험-92.json')
RUBY = 'Rarity: RARE\nCheck Ruby\nRuby\nImplicits: 0\n12% increased Armour'


def mine() -> C.CharacterFile | None:
    """재 볼 캐릭터 파일. 아직 받지 않았으면 None. 빌드가 바뀌어 견본 조건의 스킬이 없으면 견본 캐릭터"""
    try:
        with open(base.var('characters', NOW + '.json'), encoding='utf-8') as f:
            me = base.dto.load(C.CharacterFile, f.read())
    except FileNotFoundError:
        return None
    if not os.path.exists(SAMPLE) or all(s.skill in me.xml for s in base.dto.sample('MeasureSetup').rules.scenes):
        return me
    with open(SAMPLE, encoding='utf-8') as f:
        return base.dto.load(C.CharacterFile, f.read())


def plain_setup() -> C.MeasureSetup:
    """새 길끼리 견줄 때의 조건: 견본의 조건에 볼 값을 더한 것. 유저세팅을 바꿔도 이 확인은 안 흔들린다"""
    s = base.dto.sample('MeasureSetup')
    have = {r.key for r in s.rules.results}
    more = (('ps', 'boss', 'MainHand.AverageHit'), ('bossEHP', 'boss', 'TotalEHP'), ('physMax', 'boss', 'PhysicalMaximumHitTaken'), ('life', 'boss', 'Life'), ('armour', 'boss', 'Armour'), ('str', 'boss', 'Str'),
            ('fireRes', 'boss', 'FireResistTotal'), ('mobEHP', 'fresh', 'TotalEHP'), ('dps', 'fresh', 'TotalDPS'))
    return dataclasses.replace(s, rules=dataclasses.replace(s.rules, results=s.rules.results + tuple(C.ResultRule(k, scene, v, k, False) for k, scene, v in more if k not in have)))


def tmp(name: str, text: str) -> str:
    """옛 측정기에 넘길 파일"""
    path = os.path.join(place.HERE, 'check.tmp', name)
    base.write(path, text)
    return path


def setup_of(path: str) -> C.MeasureSetup:
    """옛 conditions.json과 같은 조건의 MeasureSetup"""
    with open(path, encoding='utf-8') as f:
        c = json.load(f)
    st = {}
    for s in c['states']:
        st[s['name']] = {**st.get(s.get('like'), {}), **s}
    line = lambda x: C.GemLine(x['line'], x.get('gem'), x.get('anyGem'))
    scenes = tuple(C.Scene(s['name'], s.get('about', ''), 'rare' if s.get('enemyMods') else s['enemy'], s['set'], s['skill'], s.get('statSet') or {}, tuple(s['cond']), tuple(s.get('on') or ()),
                           tuple(line(x) for x in (s.get('lines') or []) + (s.get('extra') or [])), s.get('trigger'), bool(s.get('noCrit'))) for s in st.values())
    results = []
    for r in c['results']:
        v = r['value']
        if isinstance(v, list):
            names = RES if r['key'] in ('res', 'resTotal') else ('have', 'need') if len(v) == 2 else ('free',)
            v = dict(zip(names, v))
        for k, e in (v.items() if isinstance(v, dict) else [(None, v)]):
            key = r['key'] + (f'.{k}' if k else '')
            results.append(C.ResultRule(key, r['from'], e, key, bool(r.get('full'))))
    groups = {k: {a: b for a, b in g.items() if a != 'enemyIsBoss'} for k, g in c['groups'].items()}
    swaps = tuple(C.LineSwap(x['find'], tuple(x['put']), tuple(x['states']) if where == 'node' else None, where) for where, k in (('node', 'nodeLines'), ('item', 'itemLines')) for x in c[k])
    fixes = tuple(C.PobFix(x['skill'], 'perStatLimit', {'from': x['from'], 'to': x['to']}, x['why']) for x in c['pobFixes']['perStatLimit']) + tuple(C.PobFix(x['skill'], 'baseFlags', x['flags'], x['why']) for x in c['pobFixes']['baseFlags'])
    rules = C.MeasureRules(c['always'], groups, tuple(c['off']), c['toggles'], -60, scenes, tuple(results), tuple(c['lines']), swaps, fixes, tuple(c['assume']))
    enemies = tuple(C.EnemySpec(e['name'], e['name'], e['level'], {k: float(v) for k, v in e['res'].items()}, None, e['stun'], 'pinnacle' if e['name'] == 'boss' else 'normal', 1.0, 30.0, None, {}) for e in c['enemies'])
    return C.MeasureSetup('확인', 'check', '옛 conditions.json과 같은 조건', enemies, rules)


def character(name: str, xml: str) -> C.CharacterFile:
    return C.CharacterFile(1, name, base.now(), 'code', None, None, (), (), (), 'compare', '확인', 0, '', xml)


def flat(r: dict) -> dict[str, float]:
    """옛 결과를 새 이름으로 편다"""
    out = {}

    def walk(at, x):
        if isinstance(x, dict):
            for k, v in x.items():
                walk(f'{at}.{k}' if at else k, v)
        elif isinstance(x, list):
            names = RES if at in ('res', 'resTotal') else ('have', 'need') if len(x) == 2 else ('free',)
            for k, v in zip(names, x):
                walk(f'{at}.{k}', v)
        elif isinstance(x, (int, float)):
            out[at] = x
    walk('', {k: v for k, v in r.items() if k not in ('missing', 'unread', 'note', 'pts', 'cond', 'fit', 'points', 'err', 'base', 'sec')})
    return out


def old(base_xml: str, cases: list[list[dict]]) -> list[dict]:
    """옛 측정기로: 빌드에 옛 방식의 변경을 얹어 잰 값들"""
    files = [tmp(f'{i}.json', json.dumps({'id': str(i), 'changes': ch})) for i, ch in enumerate(cases)]
    p = subprocess.run([place.PYTHON, OLD + '/run.py', *files, '--base', base_xml, '--json', '-j', '4'], capture_output=True, text=True)
    if p.returncode:
        raise SystemExit('옛 측정기가 멈췄다: ' + p.stderr[-600:])
    return json.loads(p.stdout.strip().splitlines()[-1])[1:]


def differ(a: dict, b: dict) -> list[str]:
    return [f'{k}: 옛 {a.get(k)} / 새 {b.get(k)}' for k in sorted({*a, *b}) if a.get(k) != b.get(k)]


def same_as_old(paths: list[str]) -> int:
    setup, bad = setup_of(base.settings('conditions.json')), 0
    for path in paths:
        with open(path, encoding='utf-8') as f:
            new = engine.measure([character(os.path.basename(path), f.read())], setup, detail=True)[0]
        was = old(path, [[]])[0]
        d = differ(flat(was), new.values) if not new.err else [new.err]
        bad += bool(d)
        print(f'{os.path.basename(path)}: 값 {len(new.values)}개, 다른 것 {len(d)}개, 못 읽은 줄 {"같음" if list(new.unread) == (was.get("unread") or []) else "다름"}, 못 잰 것 {new.missing or "없음"} / 옛 {was.get("missing") or "없음"}')
        for x in d[:20]:
            print('  ', x)
    return bad


# ---- 고치기 ----

def change(kind: str, **kw) -> C.EngineChange:
    d = dict(kind=kind, slots=(), raw=None, carry=False, fit_sockets=None, fit_runes=(), corrupted=False, skill=None, gem_from=None, gem_to=None, gem_level=None, gem_quality=None,
             node=None, node_set=0, node_pick=None, node_off=False, quest=None, tree=None)
    return C.EngineChange(**{**d, **kw})


def gear(xml: str) -> dict[str, str]:
    """빌드에 낀 장비의 영어 글: 칸 → 글"""
    items = {m[1]: html.unescape(re.sub(r'<ModRange[^>]*/>', '', m[2])).strip() for m in re.finditer(r'<Item\b[^>]*?\bid="(\d+)"[^>]*>(.*?)</Item>', xml, re.S)}
    a = xml.index('<ItemSet ')
    tags = [dict(re.findall(r'(\w+)="([^"]*)"', t)) for t in re.findall(r'<Slot\b[^>]*/>', xml[a:xml.index('</ItemSet>', a)])]
    return {t['name']: items[t['itemId']] for t in tags if t.get('itemId') in items}


def edits(xml: str, other: str) -> list[tuple[str, list[C.EngineChange], list[dict]]]:
    """(이름, 새 방식의 변경, 옛 방식의 변경)"""
    out, have, new = [], gear(xml), gear(other)

    def put(slots, raw, **kw):
        fit = {'fit': {'sockets': kw['fit_sockets'], 'runes': list(kw.get('fit_runes', ()))}} if 'fit_sockets' in kw else {}
        return change('item', slots=tuple(slots), raw=raw, **kw), {'type': 'item', 'slots': list(slots), 'raw': raw, 'carry': kw.get('carry', False), 'corrupted': kw.get('corrupted', False), **fit}
    plain_of = lambda raw: '\n'.join(x for x in raw.splitlines() if not re.match(r'(Rune|Sockets|Quality|LevelReq|Armour|Evasion|Energy Shield|Block chance|UniqueID|Unique ID): ?', x) and not x.startswith('{enchant}'))
    for name in ('Helmet', 'Gloves', 'Boots', 'Body Armour', 'Amulet', 'Belt', 'Ring 1', 'Weapon 1', 'Weapon 1 Swap', 'Gloves Jewel Socket 1'):
        if name in new:
            a, b = put([name], new[name])
            out.append((name, [a], [b]))
    shield = ('Weapon 2', 'Weapon 2 Swap')
    a, b = put(shield, plain_of(new['Weapon 2']), carry=True, fit_sockets=1)
    out.append(('방패 둘, 룬과 품질 옮김', [a], [b]))
    for name in ('Helmet', 'Gloves', 'Amulet', 'Boots', 'Body Armour'):
        a, b = put([name], plain_of(new[name]), carry=True, fit_sockets=0)
        out.append((f'{name} 옮겨 끼우기', [a], [b]))
    a, b = put(['Amulet'], plain_of(new['Amulet']), carry=True, corrupted=True)
    out.append(('타락한 목걸이', [a], [b]))
    out.append(('반지 빼기', [change('empty', slots=('Ring 1',))], [{'type': 'empty', 'slots': ['Ring 1']}]))
    out.append(('젬 바꾸기', [change('gem', skill='Perfect Strike', gem_from='Momentum', gem_to='Heft')], [{'type': 'gem', 'group': 'Perfect Strike', 'from': 'Momentum', 'to': 'Heft'}]))
    out.append(('젬 더하기', [change('gem', skill='Stampede', gem_to='Heft')], [{'type': 'gem', 'group': 'Stampede', 'to': 'Heft'}]))
    out.append(('젬 빼기', [change('gem', skill='Perfect Strike', gem_from='Momentum')], [{'type': 'gem', 'group': 'Perfect Strike', 'from': 'Momentum'}]))
    out.append(('젬 레벨', [change('gem', skill='Perfect Strike', gem_from='Perfect Strike', gem_level=15)], [{'type': 'gem', 'group': 'Perfect Strike', 'from': 'Perfect Strike', 'level': 15}]))
    out.append(('바르기', [change('anoint', node=23935)], [{'type': 'anoint', 'name': "Hinekora's Fury", 'id': 23935}]))
    ids = lambda s, x: {int(i) for m in re.findall(rf'<{s} [^>]*?nodes="([^"]*)"', x)[:1] for i in m.split(',') if i}
    now, goal = ids('Spec', xml), ids('Spec', other)
    for z in (1, 2):
        for n in sorted(ids(f'WeaponSet{z}', other) - now)[:4]:
            out.append((f'세트 {z}에 노드 {n}', [change('node', node=n, node_set=z)], [{'type': 'node', 'id': n, 'mode': z, 'attr': 'Strength'}]))
        for n in sorted(ids(f'WeaponSet{z}', xml))[:3]:
            out.append((f'세트 {z}의 노드 {n} 빼기', [change('node', node=n, node_off=True)], [{'type': 'node', 'id': n, 'off': True}]))
    for n in sorted(goal - now)[:6]:
        out.append((f'공용 노드 {n}', [change('node', node=n, node_pick='Intelligence')], [{'type': 'node', 'id': n, 'mode': 0, 'attr': 'Intelligence'}]))
    for n in re.findall(r'<Socket [^>]*nodeId="(\d+)"', xml):
        a, b = put([f'Jewel {n}'], have.get('Gloves Jewel Socket 1') or new['Gloves Jewel Socket 1'])
        out.append((f'트리 주얼 {n}', [a], [{'type': 'jewel', 'node': int(n), 'raw': b['raw']}]))
    many = [x for x in out if x[0] in ('방패 둘, 룬과 품질 옮김', 'Gloves 옮겨 끼우기', '젬 바꾸기', '바르기')]
    out.append(('넷을 함께', [c for x in many for c in x[1]], [c for x in many for c in x[2]]))
    return out


def edit_as_old(path: str, other: str) -> int:
    """고친 파일을 잰 값이 옛 방식(파일은 두고 바꿨다 치고 잰 값)과 같은가"""
    setup, bad = setup_of(base.settings('conditions.json')), 0
    with open(path, encoding='utf-8') as f, open(other, encoding='utf-8') as g:
        me = character('지금', f.read())
        cases = edits(me.xml, g.read())
    was, files, news = old(path, [x[2] for x in cases]), [], {}
    for name, ch, _ in cases:
        try:
            news[name] = engine.edit(me, ch)
            files.append(character(name, news[name].xml))
        except base.ToolError as e:
            news[name] = e
    got = {m.character: m for m in engine.measure(files, setup, detail=True)}
    for (name, _, _), w in zip(cases, was):
        r = news[name]
        if isinstance(r, base.ToolError):
            ok = bool(w['err'])
            print(f'{"같음" if ok else "다름"} {name}: 못 바꿈({r.say}) / 옛 {(w["err"] or "바꿈").splitlines()[0][:80]}')
        else:
            d = differ(flat(w), got[name].values) if not w['err'] and not got[name].err else [f'옛 {w["err"]} / 새 {got[name].err}']
            ok = not d
            print(f'{"같음" if ok else "다름"} {name}: 보스 {got[name].values.get("ps", 0):,.0f}, 포인트 {r.points:+d}, 옮긴 것 {r.carried}, 살 것 {r.buy}' + ''.join('\n     ' + x for x in d[:4]) + (f'\n     모두 {len(d)}개' if len(d) > 4 else ''))
        bad += not ok
    print(f'고치기 {len(cases)}가지 가운데 다른 것 {bad}가지')
    return bad


# ---- 트리 ----

def trees_of(me: C.CharacterFile, others: list[C.CharacterFile], jewel: str) -> list[C.TreeSpec]:
    """시험할 트리: 지금 것, 노드 하나씩 뺀 것, 다른 빌드의 트리(없는 주얼 홈은 jewel로 채운다), 레벨과 바르기를 바꾼 것"""
    now = engine.sheet(me).tree
    info = engine.dump('tree').rows
    out = [now, dataclasses.replace(now, level=100), dataclasses.replace(now, anoint=23935), dataclasses.replace(now, anoint=None)]
    ends = [n for n in now.nodes if n not in now.jewels and sum(m in now.nodes for m in info[str(n)]['links'] or ()) == 1]
    out += [dataclasses.replace(now, nodes={k: v for k, v in now.nodes.items() if k != n}, attr={k: v for k, v in now.attr.items() if k != n}) for n in ends[:8]]
    for o in others:
        t = engine.sheet(o).tree
        out.append(dataclasses.replace(t, jewels=tuple(j for j in t.jewels if j in now.jewels), fill={j: jewel for j in t.jewels if j not in now.jewels}))
    return out


def trees_same(me: C.CharacterFile, others: list[str]) -> int:
    """measure_trees가 하나씩 edit해서 잰 것과 같은가. 지금 트리를 그대로 다시 넣으면 원래 값인가"""
    setup = plain_setup()
    read = lambda p: character(os.path.basename(p), open(p, encoding='utf-8').read())
    trees = trees_of(me, [read(p) for p in others], RUBY)
    t0 = time.time()
    fast = engine.measure_trees(me, trees, setup)
    t1 = time.time()
    one = []
    for t in trees:
        try:
            one += engine.measure([dataclasses.replace(me, xml=engine.edit(me, [change('tree', tree=t)]).xml)], setup)
        except base.ToolError as e:
            one.append(dataclasses.replace(fast[0], values={}, err=e.say))
    bad = 0
    for i, (a, b) in enumerate(zip(fast, one)):
        d = differ(b.values, a.values) if a.err == b.err else [f'하나씩 {b.err} / 한꺼번에 {a.err}']
        if a.err:
            print('  ', a.err)
        bad += bool(d)
        print(f'{"다름" if d else "같음"} 트리 {i}: {trees[i].level}레벨 노드 {len(trees[i].nodes)}개, 보스 {a.values.get("ps", 0):,.0f}' + ''.join('\n     ' + x for x in d[:4]))
    d = differ(engine.measure([me], setup)[0].values, fast[0].values)
    print(f'지금 트리를 그대로 넣은 값이 원래와 {"다름 " + str(d[:4]) if d else "같음"} · 트리 {len(trees)}개를 한꺼번에 {t1 - t0:.1f}초, 하나씩 {time.time() - t1:.1f}초')
    return bad + bool(d)


def table_as_old(path: str, count: int, scenes: tuple[str, ...]) -> int:
    """노드 표가 옛 treetable.lua의 표와 같은가. 옛 hit에는 명중률이 곱해져 있어 그것만 되돌려 견준다"""
    setup = setup_of(base.settings('conditions.json'))
    me = character('지금', open(path, encoding='utf-8').read())
    now = engine.sheet(me).tree
    rows = engine.dump('tree').rows
    ids = [n for n in sorted(map(int, rows)) if rows[str(n)]['type'] in ('Normal', 'Notable', 'Keystone', 'Socket') and not rows[str(n)].get('ascendancy') and rows[str(n)]['links']]
    ids = sorted(set(ids[::max(1, len(ids) // count)]) | {n for n in now.nodes if n in ids})
    jewel = gear(me.xml)['Gloves Jewel Socket 1']
    t0 = time.time()
    new = engine.node_table(me, setup, ids, scenes, jewel, True)
    t1 = time.time()
    k = 16
    jobs = [{'op': 'table', 'base': path, 'ch': [], 'job': {'ids': ids[i::k], 'curves': i == 0, 'states': list(scenes), 'jewel': jewel}} for i in range(k)]
    p = subprocess.run([place.PYTHON, OLD + '/engine_call.py'], input=json.dumps({'jobs': jobs, 'n': 4}), capture_output=True, text=True)
    was = json.loads(p.stdout.strip().splitlines()[-1])
    n, bad = 0, {}

    def look(where, s, a, b):
        nonlocal n
        for c, v in a.items():
            w = b.get(s + c)
            if c == 'hit' and w is not None:
                w = w * (a['hstun'] / a['stun'] if a['stun'] else 1)
                if abs(w - v) <= 1e-9 * abs(v):
                    w = v
            n += 1
            if v != w:
                bad.setdefault((where, s + c), []).append((v, w))
    for i, r in enumerate(was):
        for s, x in zip(scenes, r):
            look('바탕', s + '.', x['base'], new.base)
            for node, a in (x['nodes'] or {}).items():
                if 'err' not in a:
                    look('노드', s + '.', a, new.nodes.get(int(node), {}))
            for c, points in (x['curves'] or {}).items():
                for a, b in zip(points, new.curves[f'{s}.{c}']):
                    look('선', '', a, b)
    print(f'노드 표: 노드 {len(new.nodes)}개(못 잰 것 {len(new.failed)}개), 값 {n:,}개 가운데 다른 것 {sum(map(len, bad.values()))}개 · 새것 {t1 - t0:.1f}초, 옛것 {time.time() - t1:.1f}초')
    for (where, c), v in sorted(bad.items(), key=lambda x: -len(x[1]))[:25]:
        far = max(v, key=lambda x: abs((x[0] or 0) - (x[1] or 0)))
        print(f'   {where} {c}: {len(v)}개, 가장 먼 것 옛 {far[0]} / 새 {far[1]}')
    return len(bad)


def weights_true(me: C.CharacterFile) -> int:
    """붙여 본 점수가 진짜로 그 아이템을 끼운 파일을 잰 것과 같은가. 옵션과 바르기를 고루 몇 개씩"""
    setup, keys = plain_setup(), ('ps', 'bossEHP')
    cases, bad = [], 0
    for slot, name in (('ring1', 'Ring 1'), ('gloves', 'Gloves'), ('weapon1', 'Weapon 1')):
        raw = gear(me.xml)[name].splitlines()
        kind = raw[2]      # 레어와 고유는 셋째 줄이 베이스다
        blank = f'Rarity: RARE\nStat Tester\n{kind}' + ('' if slot == 'ring1' else '\nQuality: 20') + ('\nSockets: J' if any(x == 'Sockets: J' for x in raw) else '')
        rows = [w for w in engine.weights(me, slot, setup, keys, ('mod',)) if abs(w.gain_pct) > 0.01 and w.stat.startswith('explicit')]
        cases.append((slot, blank, name, None))
        cases += [(slot, blank + '\nImplicits: 0\n' + w.text, name, w) for w in rows[::max(1, len(rows) // 6)]]
    # 합금은 PoB가 어디에 붙는지 몰라 번호로 준다. 한 방에는 안 걸리는 공격 속도라 초당 피해로 본다
    for slot, name, mod, stat in (('ring1', 'Ring 1', 'AlloyAttackSpeedRing1', '681332047'), ('gloves', 'Gloves', 'AlloyCastSpeedGloves1', '2891184298')):
        w = next((w for w in engine.weights(me, slot, setup, ('dps',), ('mod',), (mod,)) if w.stat == 'explicit.stat_' + stat), None)
        blank = next(raw for s, raw, _, x in cases if s == slot and x is None)
        put = lambda raw: dataclasses.replace(me, xml=engine.edit(me, [change('item', slots=(name,), raw=raw)]).xml)
        x, y, z = (m.values['dps'] for m in engine.measure([me, put(blank), put(f'{blank}\nImplicits: 0\n{w.text if w else ""}')], setup))
        ok = w is not None and abs((z - y) / x * 100 - w.gain_pct) < 0.005
        bad += not ok
        print(f'{"같음" if ok else "다름"} {slot} 합금 {w and w.text}: 붙여 본 점수 {w and w.gain_pct:+.3f}%, 끼워 잰 값 {(z - y) / x * 100:+.3f}%(쇄도 초당 피해)')
    files = [dataclasses.replace(me, xml=engine.edit(me, [change('item', slots=(name,), raw=raw)]).xml) for _, raw, name, _ in cases]
    got = engine.measure([me, *files], setup)
    zero = {slot: m for (slot, _, _, w), m in zip(cases, got[1:]) if w is None}
    for (slot, _, _, w), m in zip(cases, got[1:]):
        if w:
            real = sum((m.values[k] - zero[slot].values[k]) / got[0].values[k] * 100 for k in keys)
            ok = abs(real - w.gain_pct) < 0.005
            bad += not ok
            print(f'{"같음" if ok else "다름"} {slot} {w.text}: 붙여 본 점수 {w.gain_pct:+.3f}%, 끼워 잰 값 {real:+.3f}%')
    return bad


def unread(me: C.CharacterFile, extra: list[str]) -> int:
    """칸마다 PoB가 못 읽어 점수를 안 내는 옵션과, PoB가 남긴 못 읽은 부분"""
    setup, xml = plain_setup(), me.xml
    for name in gear(xml):
        if not re.match(r'(Flask|Charm|Jewel)', name):
            arg = {'slots': [name], 'keys': ['ps'], 'kinds': ['mod'], 'part': 0, 'of': 1, 'extra': extra}
            r = call.value(call.ask([{'op': 'WEIGHTS', 'arg': arg}], setup=base.dto.plain(setup), xml=xml, first='READY')[0])
            print(f'{name}: 점수 {len(r["rows"])}개, 못 읽는 것 {len(r["unread"])}개')
            for x in sorted(r['unread'] or (), key=lambda x: x['stat']):
                print(f'   {x["stat"]} {x["text"]} · 못 읽은 부분: {x["why"].strip() or "없음(읽지만 재는 값이 없다)"}')
    return 0


def quest_kept(me: C.CharacterFile) -> int:
    """퀘스트 보상을 바꾸면 읽은 것도 바뀌고, 되돌리면 값이 원래대로인가"""
    setup = plain_setup()
    q = next(q for q in engine.sheet(me).quests if q.now != 'None')
    other = next(o for o in q.options if o != q.now)
    turn = lambda b, pick: dataclasses.replace(b, xml=engine.edit(b, [change('quest', quest=(q.name, pick))]).xml)
    b = turn(me, other)
    now = next(x.now for x in engine.sheet(b).quests if x.name == q.name)
    x, y = engine.measure([me, turn(b, q.now)], setup)
    ok = now == other and x.values == y.values
    print(f'{"같음" if ok else "다름"} 퀘스트 {q.name}: {q.now} → {now} → 되돌림')
    return not ok


def two_hands(me: C.CharacterFile) -> int:
    """세트 2에 다른 무기 둘을 들고 쇄도: 두 타격의 합이 PoB가 두 번 맞았다고 친 피해와 같고, 두 무기의 손을 바꿔도 합이 같은가. 무기의 '유발하는 기절 축적'은 그 무기의 타격만 올리는가(센 무기에 붙인 것과 약한 무기에 붙인 것이 달라야 한다)"""
    s, mine = plain_setup(), gear(me.xml).get('Weapon 1 Swap')
    if not mine:
        print('안 봄 쌍수: 세트 2에 무기가 없다')
        return 0
    want = {'off': 'OffHand.AverageHit', 'hit': 'noCritHit', 'stun': 'noCritStun', 'avgStun': 'HeavyStunBuildupAvg', 'sum': 'AverageHit * HitChance / 100', 'burst': 'AverageBurstDamage'}
    s = dataclasses.replace(s, rules=dataclasses.replace(s.rules, results=tuple(C.ResultRule(k, 'fresh', v, k, False) for k, v in want.items())))
    plain, more = f'Rarity: RARE\nCheck Mace\n{mine.splitlines()[2]}\nImplicits: 0', '\nCauses 100% increased Stun Buildup'
    mine = mine.rstrip()
    both = [dataclasses.replace(me, xml=engine.edit(me, [change('item', slots=('Weapon 1 Swap',), raw=a), change('item', slots=('Weapon 2 Swap',), raw=b)]).xml) for a, b in ((mine, plain), (plain, mine), (mine + more, plain), (mine, plain + more))]
    x, y, one, two = (m.values for m in engine.measure(both, s))
    if 'off' not in x:
        print('안 봄 쌍수: 이 무기는 두 손에 하나씩 못 든다')
        return 0
    near = lambda a, b: a is not None and b is not None and abs(a - b) <= 1e-9 * abs(b)
    ok = x.get('hands.hit') == 2 and near(x.get('sum'), x.get('burst')) and x['off'] != y['off'] and all(near(x.get(k), y.get(k)) for k in ('hit', 'stun', 'avgStun'))
    up = [v['avgStun'] - x['avgStun'] for v in (one, two)] if ok else [0, 0]
    ok = ok and min(up) > 0 and not near(*up)
    print(f'{"같음" if ok else "다름"} 쌍수: {x} / 손을 바꾸면 {y} / 한 무기에 유발하는 기절 축적 100%를 붙이면 {up}만큼 오름')
    return not ok


def tags_filled(me: C.CharacterFile) -> int:
    """태그 없이 만든 반지와 목걸이도 친화 주얼이 센다: PoB의 태그를 적어 준 것과 값이 같은가. 화염 저항 75인 적에게 재어 '화염 저항 무시' 줄이 드러나게 한다"""
    hole = next((m[1] for m in re.finditer(r'<Socket [^>]*>', me.xml) if 'itemId="0"' not in m[0] for m in [re.search(r'nodeId="(\d+)"', m[0])] if m), None)
    if not hole:
        print('안 봄 친화: 주얼 홈이 없다')
        return 0
    s = plain_setup()
    s = dataclasses.replace(s, enemies=tuple(dataclasses.replace(e, res={**e.res, 'fire': 75}) for e in s.enemies))
    jewel = change('item', slots=(f'Jewel {hole}',), raw="Rarity: UNIQUE\nPale Sovereign's Demand\nDiamond\nImplicits: 0\nGrants Greater Molten Affinity")
    def worn(tags, line):
        return dataclasses.replace(me, xml=engine.edit(me, [jewel, *(change('item', slots=(slot,), raw=f'Rarity: RARE\nTag Check\n{kind}\nImplicits: 0\n{tags}{line}') for slot, kind in (('Ring 1', 'Iron Ring'), ('Ring 2', 'Iron Ring'), ('Amulet', 'Amber Amulet')))]).xml)
    a, b, c = (m.values for m in engine.measure([worn('', '+40% to Fire Resistance'), worn('{tags:elemental_resistance,fire_resistance,elemental,fire,resistance}', '+40% to Fire Resistance'), worn('', '+40% to Cold Resistance')], s))
    ok = a == b and a['ps'] != c['ps']
    print(f'{"같음" if ok else "다름"} 친화: 태그 없음 {a["ps"]:,.0f}, 태그 적음 {b["ps"]:,.0f}, 화염 옵션이 없는 것 {c["ps"]:,.0f}')
    return not ok


def radius_filled(me: C.CharacterFile) -> int:
    """반경 줄 없이 끼운 주얼도 반경을 적은 것과 같은 파일이 되나. 없으면 PoB가 반경 옵션을 말없이 0으로 친다"""
    hole = next((m[1] for m in re.finditer(r'<Socket [^>]*nodeId="(\d+)"[^>]*>', me.xml) if 'itemId="0"' not in m[0]), None)
    if not hole:
        print('안 봄 반경: 주얼 홈이 없다')
        return 0
    bad = 0
    for head, size, line in (('RARE\nRadius Check\nTime-Lost Ruby', 'Small', 'Notable Passive Skills in Radius also grant 7% increased Critical Damage Bonus'), ('UNIQUE\nUndying Hate\nTimeless Jewel', 'Very Large', 'Passives in radius are Conquered by the Abyssals')):
        a, b = (engine.edit(me, [change('item', slots=(f'Jewel {hole}',), raw=f'Rarity: {head}{r}\nImplicits: 0\n{line}')]).xml for r in ('', f'\nRadius: {size}'))
        ok = a == b and f'Radius: {size}' in a
        print(f'{"같음" if ok else "다름"} 반경 {size}')
        bad += not ok
    return bad


def one_after_another(me: C.CharacterFile, only: str = '') -> int:
    """PoB 하나에 여러 일을 이어 시켜도(pool.py) 앞 일이 남긴 것이 뒤의 답에 안 섞이나. 바른 차례와 거꾸로 시켜 평소의 답과 견준다.
    only: 어긋난 일의 이름. 새 PoB마다 다른 일 하나를 먼저 시켜, 무엇이 남긴 것인지 가린다"""
    from unittest import mock
    from app.engine import pool
    s, people = plain_setup(), [me]
    for path in sorted(glob.glob(os.path.join(os.path.dirname(SAMPLE), '*.json')))[-2:]:
        with open(path, encoding='utf-8') as f:
            people.append(base.dto.load(C.CharacterFile, f.read()))
    hard = dataclasses.replace(s, enemies=tuple(dataclasses.replace(e, res={**e.res, 'fire': 75}, level=e.level - 5) for e in s.enemies), rules=dataclasses.replace(s.rules, fixes=(), lines=()))
    some = sorted(engine.sheet(me).tree.nodes)[:6]
    asks = [(f'{what} {p.name}', f, p) for p in people for what, f in (
        ('채워 재기', lambda p: engine.measure([p], s, fill_res=True)), ('목걸이 점수', lambda p: engine.weights(p, 'amulet', s, ('ps', 'bossEHP'), ('mod', 'anoint'))), ('자세히', lambda p: engine.measure([p], s, detail=True)),
        ('다른 조건', lambda p: engine.measure([p], hard)), ('옵션 줄', lambda p: engine.numbers([p], s, 'boss')), ('빼기', lambda p: engine.edit(p, [change('empty', slots=('Gloves',))])), ('요약', engine.sheet),
        ('노드 표', lambda p: engine.node_table(p, s, some, ('boss', 'fresh'), RUBY, True)), ('젬 표', lambda p: engine.dump('gems')))]

    def answer(f, p):
        try:
            x = f(p)
        except base.ToolError as e:
            return e.say
        return [dataclasses.replace(m, at='') for m in x] if isinstance(x, list) and x and isinstance(x[0], C.Measurement) else x

    want, pob, bad = [answer(f, p) for _, f, p in asks], pool.One(), 0

    def ask(jobs, setup=None, xml=None, first=None, arg=None, timeout_s=0):
        prep = {'setup': setup, 'xml': xml, 'first': first, 'arg': arg}
        return [pob.ask(json.dumps({'prep': prep, 'job': j}).encode() + b'\n') for j in jobs]
    try:
        with mock.patch.object(call, 'ask', ask):
            last = next(((f, p, w) for (name, f, p), w in zip(asks, want) if name == only), None)
            for name, f, p in [('(아무것도 안 함)', engine.sheet, me), *asks] if last else ():
                answer(f, p)
                print('같음' if answer(*last[:2]) == last[2] else '다름', name, '뒤')
                pob.p.kill()
                pob = pool.One()
            for way in (1, -1) if not last else ():
                for (name, f, p), w in list(zip(asks, want))[::way]:
                    if (got := answer(f, p)) != w:
                        bad += 1
                        a, b = (repr(base.dto.plain(x)) for x in (w, got))
                        at = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), 0)
                        print(f'다름 이어 하기({"바른 차례" if way > 0 else "거꾸로"}) {name}: 평소 …{a[max(0, at - 90):at + 60]} / 이어서 …{b[max(0, at - 20):at + 60]}')
    finally:
        pob.p.kill()
        pob.p.wait()
    print(f'이어 하기: 일 {len(asks)}가지를 두 차례로, 다른 것 {bad}개')
    return bad


def bare() -> int:
    """캐릭터 파일이 없는 곳에서도 되는 확인: 지어낸 전사 하나를 재어 값을 찍는다. 다른 컴퓨터에서 돌린 것과 글자까지 같아야 한다"""
    from app import setting
    xml = ('<PathOfBuilding2><Build level="90" className="Warrior" ascendClassName="Titan" targetVersion="0_1" mainSocketGroup="1"/><Tree activeSpec="1"></Tree><Items></Items>'
           '<Skills activeSkillSet="1"><SkillSet id="1"><Skill enabled="true" mainActiveSkill="1" label=""><Gem nameSpec="Boneshatter" level="20" quality="0" enabled="true" count="1"/></Skill></SkillSet></Skills><Config/></PathOfBuilding2>')
    me = character('확인', xml)
    me = dataclasses.replace(me, xml=engine.edit(me, [change('item', slots=('Weapon 1',), raw='Rarity: RARE\nCheck Mace\nFelled Greatclub\nQuality: 20\nImplicits: 0\n150% increased Physical Damage\nAdds 20 to 40 Physical Damage\n+5 to Level of all Melee Skills'),
                                                      change('item', slots=('Body Armour',), raw='Rarity: RARE\nCheck Plate\nFull Plate\nQuality: 20\nImplicits: 0\n+120 to maximum Life\n80% increased Armour\n+30% to Fire Resistance'), change('item', slots=('Ring 1',), raw=RUBY.replace('Ruby', 'Iron Ring'))]).xml)
    s = setting.resolve('내빌드')
    t0 = time.time()
    m = engine.measure([me] * 16, s, detail=True)
    took = time.time() - t0
    sheet = engine.sheet(me)
    text = json.dumps([sorted(m[0].values.items()), sorted(m[0].missing.items()), [list(vars(d).values()) for d in m[0].detail or ()], sorted(sheet.stats.items())], ensure_ascii=False)
    print(f'{m[0].err or ""} 값 {len(m[0].values)}개 {dict(sorted(m[0].values.items()))}\n항목 {len(m[0].detail or ())}개, 열여섯 번이 같나 {all(x.values == m[0].values for x in m)}, 글의 해시 {hashlib.sha1(text.encode()).hexdigest()[:12]}, {took:.1f}초')
    return int(bool(m[0].err) or not m[0].values)


def health() -> C.ToolStatus:
    try:
        line = f'PoB {place.commit()[:9]}, 재는 코드 {place.stamp("*.lua", "build.py")}'
    except base.ToolError as e:
        return C.ToolStatus('engine', False, e.say, e.fix)
    ok = os.path.exists(place.PYTHON) and os.path.exists(place.SRC + '/Launch.lua')
    return C.ToolStatus('engine', ok, line if ok else f'PoB 엔진이 덜 만들어졌다: {place.DIR}', None if ok else f'{base.home(base.host.SETUP)}를 한 번 실행한다')


def _nobody() -> C.ToolStatus:
    return C.ToolStatus('engine', True, f'{health().line}. 재 볼 캐릭터 파일이나 견줄 견본이 없어 값은 안 봤다', 'poe refresh로 내 캐릭터를 받는다')


def check() -> C.ToolStatus:
    if not (h := health()).ok:
        return h
    me = mine()
    if not me or not os.path.exists(SAMPLE):      # 올린 저장소에는 견줄 견본이 없다
        return _nobody()
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            bad = {'트리': trees_same(me, []), '점수': weights_true(me), '퀘스트': quest_kept(me), '쌍수': two_hands(me), '친화': tags_filled(me), '반경': radius_filled(me), '이어 하기': one_after_another(me)}
            if os.path.isdir(OLD) and os.path.exists(base.settings('conditions.json')):
                with open(SAMPLE, encoding='utf-8') as f:      # 내 캐릭터가 쌍수면 옛 측정기가 못 잰다. 늘 같은 방패 캐릭터로 견준다
                    path = tmp(NOW + '.xml', json.load(f)['xml'])
                bad.update({'옛 값': same_as_old([path]), '노드 표': table_as_old(path, 5, ('boss', 'fresh'))})
    finally:
        shutil.rmtree(os.path.join(place.HERE, 'check.tmp'), ignore_errors=True)
    wrong = [k for k, n in bad.items() if n]
    return C.ToolStatus('engine', not wrong, f'다른 것: {", ".join(wrong)}' if wrong else f'{", ".join(bad)}: 모두 같다', 'python3 -m app.engine.check <트리|점수|…>으로 자세히' if wrong else None)


def main(what: str = '', *rest: str) -> int:
    if what == '빈빌드':
        return bare()
    me = mine()
    if what and me:
        path = tmp(NOW + '.xml', me.xml)
        one = {'옛값': lambda: same_as_old(list(rest) or [path]), '고치기': lambda: edit_as_old(path, rest[0]), '트리': lambda: trees_same(me, list(rest)), '표': lambda: table_as_old(path, int(rest[0]), rest[1:]),
               '점수': lambda: weights_true(me), '퀘스트': lambda: quest_kept(me), '쌍수': lambda: two_hands(me), '친화': lambda: tags_filled(me), '반경': lambda: radius_filled(me), '이어': lambda: one_after_another(me, *rest), '못읽음': lambda: unread(me, list(rest))}
        try:
            return int(bool(one[what]()))
        finally:
            shutil.rmtree(os.path.join(place.HERE, 'check.tmp'), ignore_errors=True)
    r = check()
    print(r.line + (f'\n→ {r.fix}' if r.fix else ''))
    return int(not r.ok)


if __name__ == '__main__':
    sys.exit(main(*sys.argv[1:]))
