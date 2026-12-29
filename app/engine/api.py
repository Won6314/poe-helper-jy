"""engine의 함수. 부르는 쪽 프로세스에서 돈다. 셈은 켜 둔 PoB(worker.py)가 한다. 이름은 영어와 번호로만 주고받는다."""
from __future__ import annotations

from app import base, contracts as C
from app.engine import call, place

plain = base.dto.plain


def cond(setup: C.MeasureSetup) -> str:
    """재는 조건의 해시: 유저세팅의 것 + PoB의 커밋과 재는 코드"""
    return f'{setup.key}/{place.stamp("*.lua", "build.py")}'


def _measurement(name: str, a: dict, of: str, filled: bool) -> C.Measurement:
    at = base.now()
    try:
        r = call.value(a)
    except base.ToolError as e:
        return C.Measurement(name, of, at, {}, {}, (), None, filled, e.say)
    detail = r.get('detail')
    return C.Measurement(name, of, at, dict(sorted((r['values'] or {}).items())), dict(r['missing'] or {}), tuple(r['unread'] or ()),
                         None if detail is None else tuple(C.DetailRow(**x) for x in detail or ()), filled, None)


def measure(builds: list[C.CharacterFile], setup: C.MeasureSetup, detail: bool = False, fill_res: bool = False) -> list[C.Measurement]:
    of = cond(setup)
    got = call.ask([{'op': 'WHOLE', 'xml': b.xml, 'arg': {'detail': detail, 'fill': fill_res}} for b in builds], setup=plain(setup))
    return [_measurement(b.name, a, of, fill_res) for b, a in zip(builds, got)]


def numbers(builds: list[C.CharacterFile], setup: C.MeasureSetup, scene: str) -> list[C.Numbers]:
    """장면 하나에서 그 스킬에 듣는 옵션을 줄마다. measure --detail과 달리 꺼진 조건의 옵션, 저항 무시, 스킬 레벨, 노드가 커진 까닭까지 낸다"""
    at = next(s for s in setup.rules.scenes if s.name == scene)
    out = []
    for b, a in zip(builds, call.ask([{'op': 'NUMBERS', 'xml': b.xml, 'arg': {'scene': scene, 'no_crit': at.no_crit}} for b in builds], setup=plain(setup))):
        try:
            r = call.value(a)
        except base.ToolError as e:
            out.append(C.Numbers(b.name, b.name, at.weapon_set, (), {}, (), (), (), e.say))
            continue
        rows = tuple(C.NumberRow(x['group'], x['source'], x['line'], x.get('part'), None if x.get('step') is None else int(x['step']), x['stat'], x['value'], x['on'], tuple(x['when'] or ()), x.get('raw'),
                                 tuple((s, v) for s, v in x['grown'] or ())) for x in r['rows'] or ())
        out.append(C.Numbers(b.name, b.name, at.weapon_set, rows, dict(sorted(r['totals'].items())), tuple(C.AffinityCount(x['line'], x['tag'], int(x['items']), int(x['steps'])) for x in r['affinities'] or ()),
                             (), tuple(r['unread'] or ()), None))
    return out


def edit(build: C.CharacterFile, changes: list[C.EngineChange]) -> C.EditResult:
    r = call.value(call.ask([{'op': 'EDIT', 'xml': build.xml, 'arg': {'changes': plain(changes)}}])[0])
    return C.EditResult(r['xml'], tuple((a, b) for a, b in r['carried'] or ()), tuple((a, int(b)) for a, b in r['buy'] or ()), int(r['points']))


def dump(name: str) -> C.PobTable:
    if name not in C.POB_TABLES:
        raise base.ToolError('not_found', f'그런 PoB 표가 없다: {name}. 있는 것: ' + ', '.join(C.POB_TABLES))
    return C.PobTable(name, place.commit(), call.value(call.ask([{'op': 'DUMP', 'arg': {'name': name}}])[0]))


def sheet(build: C.CharacterFile) -> C.BuildSheet:
    r = call.value(call.ask([{'op': 'SHEET', 'xml': build.xml}])[0])
    t = r['tree']
    ids = lambda d: {int(k): v for k, v in sorted((d or {}).items(), key=lambda x: int(x[0]))}
    tree = C.TreeSpec(int(t['level']), ids(t['nodes']), ids(t['attr']), tuple(t['jewels'] or ()), {}, t.get('anoint'))
    skills = tuple(C.SkillInfo(s['id'], s['name'], tuple(s['weapon_sets']), tuple(s['parts'] or ()), s['kind'], s.get('hit')) for s in r['skills'] or ())
    return C.BuildSheet(int(r['level']), dict(r['stats']), skills, tuple(C.QuestPick(q['name'], q['now'], tuple(q['options'])) for q in r['quests'] or ()), tree)


def measure_trees(build: C.CharacterFile, trees: list[C.TreeSpec], setup: C.MeasureSetup) -> list[C.Measurement]:
    of = cond(setup)
    got = call.ask([{'op': 'TREED', 'arg': {'tree': plain(t)}} for t in trees], setup=plain(setup), xml=build.xml, timeout_s=60 + 3 * len(trees))
    return [_measurement(build.name, a, of, False) for a in got]


def weights(build: C.CharacterFile, slot: C.Slot | None, setup: C.MeasureSetup, keys: tuple[str, ...], kinds: tuple[str, ...], extra: tuple[str, ...] = ()) -> list[C.ModWeight]:
    """extra: PoB가 그 칸에 붙는 줄 모르는 옵션(합금)의 번호. 붙여 볼 것에 더한다. PoB가 못 읽는 옵션은 내지 않는다(목록은 python3 -m app.engine.check 못읽음)"""
    wrong = [k for k in kinds if k not in ('mod', 'rune', 'anoint', 'node')] or (['node'] if 'node' in kinds and slot else []) or ([k for k in kinds if k != 'node'] if not slot else [])
    if wrong or not keys or not kinds:
        raise base.ToolError('bad_input', f'이 칸({slot})에서 못 재는 종류: {", ".join(wrong) or "비었음"}. 칸을 주면 mod, rune, anoint, 칸이 없으면 node')
    slots = None if slot is None else [f'Jewel {slot[6:]}'] if slot.startswith('jewel:') else list(C.SLOT_POB.get(slot) or ())
    if slots == []:
        raise base.ToolError('bad_input', f'없는 칸: {slot}')
    arg, n = {'slots': slots, 'keys': list(keys), 'kinds': list(kinds), 'extra': list(extra)}, 4 * call.WIDE if 'node' in kinds else call.WIDE
    got = [x for a in call.ask([{'op': 'WEIGHTS', 'arg': {**arg, 'part': i, 'of': n}} for i in range(n)], setup=plain(setup), xml=build.xml, first='READY') for x in call.value(a)['rows'] or ()]
    of = cond(setup)
    return sorted((C.ModWeight(slot, x['kind'], x['stat'], x['text'], float(x['tried']), x['gain'], of) for x in got), key=lambda w: (-w.gain_pct, w.kind, w.stat))


def node_table(build: C.CharacterFile, setup: C.MeasureSetup, nodes: list[int], scenes: tuple[str, ...], jewel: str | None, curves: bool) -> C.NodeTable:
    known = {s.name: s for s in setup.rules.scenes}
    if bad := [s for s in scenes if s not in known]:
        raise base.ToolError('bad_input', f'없는 장면: {", ".join(bad)}. 있는 것: {", ".join(known)}')
    arg = {'scenes': list(scenes), 'no_crit': [s for s in scenes if known[s].no_crit]}
    k = max(call.WIDE, len(nodes) // 12)
    jobs = [{**arg, 'ids': [], 'curves': curves}] + [{**arg, 'ids': nodes[i::k]} for i in range(k) if nodes[i::k]]
    got = [call.value(a) for a in call.ask([{'op': 'NODES', 'arg': j} for j in jobs], setup=plain(setup), xml=build.xml, first='NODESREADY', arg={'jewel': jewel})]
    table, failed = {n: {} for n in nodes}, {}
    for g in got:
        for s, r in g.items():
            for n, row in (r['nodes'] or {}).items():
                table[int(n)].update({f'{s}.{c}': v for c, v in row.items()})
            failed.update({int(n): f'{s}: {why}' for n, why in (r['failed'] or {}).items()})
    return C.NodeTable({f'{s}.{c}': v for s in scenes for c, v in got[0][s]['base'].items()}, {n: r for n, r in table.items() if n not in failed},
                       {f'{s}.{c}': tuple(p) for s in scenes for c, p in (got[0][s]['curves'] or {}).items()}, failed)


def gems(rows: list[dict[str, str | int | None]]) -> list[C.GemText]:
    """젬의 이름과 문구. rows = [{"gem": 젬 번호, "skill": 스킬 번호, "name", "level", "quality"}]. 빌드를 불러오지도 재지도 않는다"""
    got = call.value(call.ask([{'op': 'GEMS', 'arg': {'gems': rows}}])[0]) if rows else []
    return [C.GemText(g['name'], g['support'], g['found'], tuple((p['label'], tuple((x['line'], tuple(x['stats'] or ()), tuple((f['text'], tuple(f['named'] or ())) for f in x['forms'] or ())) for x in p['lines'] or ())) for p in g['parts'] or ())) for g in got]


def item_stats(raws: list[tuple[str, int]], level: int) -> list[tuple[dict[str, float], tuple[str, ...]]]:
    """아이템마다 (적혀 보이는 수치, 친화가 세는 이름표들). raws = [(영어 글, 든 손 1|2)]. 방어구는 Armour, Evasion, EnergyShield, Ward, BlockChance, 무기는 PhysicalMin …, CritChance, AttackRate. 0은 뺀다. 빌드를 불러오지 않는다"""
    return [({k: float(v) for k, v in (x['stats'] or {}).items()}, tuple(x['tags'] or ())) for x in call.value(call.ask([{'op': 'ITEMS', 'arg': {'level': level, 'items': [{'raw': r, 'hand': h} for r, h in raws]}}])[0])] if raws else []
