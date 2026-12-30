"""짧은 확인: 견본 캐릭터로 바꾸고 견주는 흐름을 임시 폴더에서 끝까지 돌린다. 거래소에 묻지 않는다."""
import contextlib, dataclasses, math, os, re, shutil, tempfile

from app import base, gamedata
from app.base import ToolError
from app.contracts import Change, CharacterFile, Money, PartSource, ToolStatus

E2E = os.path.join(base.ROOT, 'app', 'samples', 'e2e')
ME = '시험-92'
JEWEL = 'jewel:40415'
NODE = 2645     # 두개골 타쇄자. 무기 세트 1에 찍은 끝 노드
# 설계 8장의 값은 이 적으로 잰 것이다. 내 세팅의 타겟이 바뀌어도 여기서는 이것으로 잰다
OLD_BOSS = {'boss': {'name': 'PoB 최상위 보스', 'level': 83, 'res': {'fire': 0, 'cold': -15, 'lightning': 0, 'chaos': 0}, 'res_add': 0, 'stun_inc': 0, 'damage_inc': 0, 'hits_as': 'pinnacle', 'curse_less': None}}
# 8.1의 매물 1328.1(구울의 위안)과 8.2의 직접 적은 주얼
LISTING = '루비: 방어도 16% 증가; 치명타 피해 보너스 12% 증가; 화염 저항 최대치 +1%; 철퇴 사용 시 피해 10% 증가'
TYPED = '루비: 완전히 파괴된 방어구를 가진 적에게 주는 피해 18% 증가; 치명타 피해 보너스 18% 증가; 철퇴 사용 시 피해 10% 증가; 화염 저항 최대치 +1%'
WANT = {'매물': {'ps': -2.3, 'stampedeMove': 1.1, 'rareStampede': 1.4, 'bossEHP': 0.0}, '글': {'ps': 0.7, 'stampedeMove': 1.1, 'bossEHP': -2.4}}


@contextlib.contextmanager
def _room():
    """견본을 옮긴 빈 폴더에서 돈다. 진짜 캐릭터 파일과 거래소를 건드리지 않는다"""
    was = {k: os.environ.get(k) for k in ('POE_VAR', 'POE_SETTINGS', 'POE_MARKET')}
    with tempfile.TemporaryDirectory(prefix='poe-character-') as d:
        for part in ('var', 'settings'):
            shutil.copytree(os.path.join(E2E, part), os.path.join(d, part))
        os.environ.update(POE_VAR=os.path.join(d, 'var'), POE_SETTINGS=os.path.join(d, 'settings'), POE_MARKET='saved')
        try:
            yield
        finally:
            for k, v in was.items():
                os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)


def _item(slot, source, **kw):
    return Change(**{**dict.fromkeys(f.name for f in dataclasses.fields(Change)), 'kind': 'item', 'slot': slot, 'source': source, 'node_set': 0, 'node_off': False, **kw})


def _run():
    from . import change, files, table
    bad = []

    def same(what, got, want):
        if got != want:
            bad.append(f'{what}: {got} (바라는 것 {want})')
    got, _ = change.fetch(PartSource('text', LISTING))
    listing = change.swap(ME, [_item('gloves_jewel', PartSource('listing', '1328.1'), got=got, paid=Money(3, 'chaos', 44.9))])
    typed = change.swap(ME, [_item('gloves_jewel', PartSource('text', TYPED))])
    t = table.compare([listing.name, typed.name, ME], ME, put=OLD_BOSS)
    for c, (what, want) in zip(t.columns, WANT.items()):
        same(f'{what}로 바꾼 값', {k: c.diff_pct[k] for k in want}, want)
        same(f'{what}로 바꾼 끼울지', c.wear, 'same')
    same('매물의 값', t.columns[0].price, Money(44.9, 'exalted', 44.9))
    # 바꾼 파일을 또 바꾸면 값은 기준 뒤에 산 것만 더한다
    twice = change.swap(listing.name, [_item(JEWEL, PartSource('listing', '1328.1'), got=got, paid=Money(3, 'chaos', 44.9))])
    again = change.swap(listing.name, [_item('gloves_jewel', PartSource('listing', '1328.1'), got=got, paid=Money(2, 'chaos', 30.0))])
    ex = lambda names, on: [c.price and c.price.ex for c in table.compare(names, on, put=OLD_BOSS).columns]
    same('바로 앞과 견준 값', ex([twice.name, again.name], listing.name), [44.9, 30.0])
    same('처음과 견준 값', ex([twice.name, again.name], ME), [89.8, 30.0])
    belt = change.swap(ME, [_item('belt', PartSource('unique', '마법사의 피'))])
    same('고유 허리띠의 끼울지', table.compare([belt.name], ME, put=OLD_BOSS).columns[0].wear in ('wear', 'loss', 'same', 'broken_res'), True)
    same('자기 자신과 견줌', {v for v in t.columns[2].diff_pct.values() if v is not None}, {0.0})
    same('이번만 바꾼 기준', table.compare([listing.name], ME, put={**OLD_BOSS, 'score.wear_min_pct': 1}).columns[0].wear, 'loss')

    with open(os.path.join(E2E, 'items', 'shield.txt'), encoding='utf-8') as f:
        text = f.read()
    fit, plain = (change.swap(ME, [_item('shield', PartSource('text', text), as_is=x)], name=n) for x, n in ((None, '맞춤'), (True, '그대로')))
    if not any('룬' in x and '옮김' in x for x in fit.carried) or not any('품질' in x for x in fit.carried) or not fit.buy or plain.buy:
        bad.append(f'방패에 룬과 품질을 안 옮겼다: {fit.carried}')
    a, b = table.compare(['맞춤', '그대로'], ME, put=OLD_BOSS).columns
    if not a.now.values['armour'] > b.now.values['armour']:
        bad.append('룬과 품질을 옮긴 방패의 방어도가 그대로보다 높지 않다')

    # 손으로 적은 무기의 룬 줄: 룬으로 바꿔 끼우고, 어느 룬인지 모르는 줄은 알린다(12-28 전에는 말없이 빠졌다)
    typed_maul = change.swap(ME, [_item('weapon1_swap', PartSource('text', '거대 대형 망치: 모든 근접 스킬 레벨 +4; 모든 강타 스킬 젬 레벨 +1'))], name='적은 무기')
    same('적은 룬 줄', 'Level of all Slam Skill Gems' in files.pobfile.gear(typed_maul.xml)['Weapon 1 Swap'], True)
    odd = change.swap(ME, [_item('weapon1_swap', PartSource('text', '거대 대형 망치: 모든 근접 스킬 레벨 +4; 모든 강타 스킬 젬 레벨 +9'))], name='모르는 룬')
    same('모르는 룬 줄을 알림', any('어느 룬인지 모름' in x for x in odd.carried), True)

    # 쌍수: 거인의 피를 찍었으면 양손 철퇴를 방패 손에도 들고, 빼면 막는다
    maul, blood = files.worn(ME, 'weapon1_swap'), dataclasses.replace(_item(None, None), kind='node', node=gamedata.node("Giant's Blood").id, node_off=True)
    second = _item('weapon2_swap', PartSource('character', ME), got=maul, as_is=True)
    same('방패 손의 양손 철퇴', files.worn(change.swap(ME, [second], name='쌍수').name, 'weapon2_swap'), maul)
    try:
        change.swap(ME, [second, blood])
        bad.append('거인의 피 없이 방패 손에 양손 철퇴를 들었다')
    except ToolError:
        pass

    files.write(dataclasses.replace(files.get(ME), made_at=base.now()))      # 바탕을 새로 받은 셈
    again = change.redo(listing.name)
    same('다시 한 파일의 바탕', again.parent_at, files.get(ME).made_at)
    same('다시 한 값', table.compare([again.name], ME, put=OLD_BOSS).columns[0].now.values, t.columns[0].now.values)
    try:
        change.swap(ME, [_item('gloves_jewel', PartSource('text', '루비: 없는 옵션 12% 증가'))])
        bad.append('못 읽은 줄이 있는데 파일을 만들었다')
    except ToolError:
        pass
    _files(same, typed.name)
    return bad, t


def _files(same, typed):
    """트리로 만들기, 이름 붙이기, 세팅 바꾸기, 지우기, 상태"""
    from app import setting
    from . import change, commands, files, table
    value = lambda n: table.compare([], n, put=OLD_BOSS).base.values
    cut = change.swap(ME, [dataclasses.replace(_item(None, None), kind='node', node=NODE, node_off=True)], name='노드뺌')
    for name, tree in (('트리 그대로', files.sheet(ME).tree), ('트리 노드뺌', files.sheet(cut.name).tree), ('트리 노드뺌', files.sheet(cut.name).tree)):      # 같은 이름은 덮는다
        f = files.save_tree(name, ME, tree, ('가정한 루비',))
    same('트리로 만든 파일', (f.made_by, f.parent, f.keep, f.carried), ('tree', ME, 'named', ('가정한 루비',)))
    same('같은 트리로 바꾼 값', value('트리 그대로'), value(ME))
    same('트리로 노드를 뺀 값', value('트리 노드뺌'), value(cut.name))

    setting.copy('내빌드', '다른세팅')
    same('바꾼 세팅', (files.use_setting('트리 그대로', '다른세팅').setting, table.summary('트리 그대로').setting), ('다른세팅', '다른세팅'))

    # 새 프로세스로 불러도 DTO로 돌아온다. 장갑을 비우면 주얼도 잃는다고 말한다
    bare = base.fresh('character', 'swap', ME, [_item('gloves', PartSource('empty', ''))], name='맨손')
    same('새 프로세스의 답', (type(bare), type(bare.changes[0])), (CharacterFile, Change))
    notes = table.compare([bare.name], ME, put=OLD_BOSS).columns[0].notes
    same('잃는 주얼', [x for x in notes if x.startswith('잃는 것: 장갑주얼')] != [], True)
    _, off = base.fresh('character', 'quests', bare.name, {(q := files.sheet(bare.name).quests[0]).name: q.now})
    same('새 프로세스의 퀘스트 답', all(isinstance(v, tuple) for v in off.values()), True)

    # 수치와 출처: 줄의 합이 PoB가 더한 값과 같고, compare --detail의 관통과도 같다. 안 쓰는 스킬은 못 쟀다고 한다
    for skill in ('Stampede', 'Perfect Strike'):
        m = table.numbers([(ME, ME)], skill, put=OLD_BOSS).people[0]
        same(f'{skill}의 줄과 합', (m.err, m.notes, bool(m.rows)), (None, (), True))
        scene = next(s.name for s in setting.resolve(files.get(ME).setting).rules.scenes if s.skill == skill)
        detail = [r for r in table.compare([], ME, put=OLD_BOSS, detail=True).base.detail if r.scene == scene]
        for g in ('firePen', 'fireInc', 'gainAsFire'):
            same(f'{skill}의 {g}', round(table.total(m.rows, g), 3), round(sum(r.value for r in detail if r.group == g), 3))
        # 관통 앞에 남은 적 저항이 PoB가 피해에 쓴 것과 같은가: 거기서 관통(0까지)을 빼고 받는 피해를 곱하면 PoB의 배율(EffMult)이 된다
        d = lambda g: [r.value for r in detail if r.group == g]
        left, pen, ignored = m.totals['fireResLeft'], m.totals['firePen'], m.totals['fireIgnore'] or m.totals['fireEnemyIgnore']
        after = lambda r: max(r - pen, 0) if r > 0 else r
        turn = m.totals['fireResInvert'] / 100      # 뒤집힌 저항을 쓰는 몫
        hit = 0 if ignored else after(left) * (1 - turn) + after(-left) * turn
        same(f'{skill}의 적 화염 저항', round((1 - hit / 100) * (1 + sum(d('fireEnemyTakenInc')) / 100) * math.prod(1 + v / 100 for v in d('fireEnemyTakenMore')), 4), round(sum(d('fireEffMult')), 4))
    same('안 쓰는 스킬', bool(table.numbers([(ME, ME)], 'Whirling Slash').people[0].err), True)

    # 합친 옵션: 펼친 합이 합계와 같고(증폭은 나란히), 장비의 옵션 줄이 하나도 안 빠지고, 다시 불러도 번호가 같다
    m = table.mods(ME)
    adds = lambda r: 2 if len(r.values) > 1 and any(s.values[1:] != r.values[1:] for s in r.sources) else 1
    each = lambda r: tuple(s.values[0] for s in r.sources) if r.apart else (*(round(sum(s.values[i] for s in r.sources), 4) for i in range(min(adds(r), len(r.values)))), *r.sources[0].values[adds(r):])
    same('펼친 합이 다른 줄', [r.no for r in m.rows if each(r) != r.values], [])
    raws = [x for s, x in files.pobfile.gear(files.get(ME).xml).items()]
    inside = [x for raw in raws for x in raw.split('\nImplicits: ')[1].split('\n')[1:] if x not in ('Corrupted', 'Mirrored', 'Sanctified', 'Twice Corrupted')]
    same('모은 장비 옵션 줄', (m.gear_lines, sum(s.line.count('\n') + 1 for r in m.rows for s in r.sources if s.kind not in ('node', 'gem'))), (len(inside), len(inside)))
    same('다시 부른 번호', table.mods(ME), m)
    written = {(s, k): int(v) for s, x in files.pobfile.gear(files.get(ME).xml).items() for k, v in re.findall(r"^(Armour|Evasion): (\d+)$", x, re.M)}
    same("아이템에 적힌 방어 수치", sorted(int(v) for g in m.gear for k, v in g.values.items() if k in ("Armour", "Evasion")), sorted(written.values()))
    same('분류한 화면에서 빠진 번호', {r.no for r in m.rows} - {int(x) for x in re.findall(r'^(\d+)\. ', commands.mods_text(m), re.M)}, set())
    left = sum(not r.kinds for r in m.rows)
    same('한 분류만 볼 때 알린 분류 안 된 줄', [int(x) for x in re.findall(table.UNSORTED_LEFT + r' (\d+)개', commands.mods_text(table.mods(ME, sort='공격')))], [left] if left else [])

    kept = files.keep(typed, '남긴것')
    child = change.swap(typed, [_item('gloves_jewel', PartSource('empty', ''))])
    long_ago = os.path.getmtime(files.path(ME)) - 15 * 86400
    for n in files.names():
        os.utime(files.path(n), (long_ago, long_ago))
    os.utime(files.path(child.name))
    before = set(files.names())
    count, gone = files.clean(), before - set(files.names())
    same('지운 수', count, len(gone))
    if not gone or gone & {kept.name, typed, child.name, ME, '트리 그대로'}:
        same('지운 파일', gone, '이름 없는 옛것만')


def check() -> ToolStatus:
    with _room():
        try:
            bad, t = _run()
        except ToolError as e:
            return ToolStatus('character', False, f'확인이 멈췄다: {e.say}', e.fix)
    return ToolStatus('character', not bad, ' / '.join(bad) or f"매물과 글로 바꾼 값, 자기 자신, 룬과 품질, 다시 하기, 트리로 만들기, 남기고 지우기가 맞다 (보스 한 방 {t.base.values['ps']:,.0f})", None)
