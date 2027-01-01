"""캐릭터의 명령. 수치, 종류별 합계(--detail), 끼울지의 점수가 모두 compare의 표 하나에서 나온다."""
import dataclasses, json, re

from app import base, gamedata
from app.base import ToolError
from app.base.cmd import Cmd
from app.contracts import SLOT_KO, Change, Numbers, PartSource

from . import change as _swap, files, pobfile, scores as _weights, table as _compare
from .change import slot_ko
from .short import RES

SLOTS = {**{ko.replace(' ', ''): s for s, ko in SLOT_KO.items()}, **base.files._blank()['build']['slot_aliases']}
PICK = {'힘': 'Strength', '민첩': 'Dexterity', '지능': 'Intelligence'}
WEAR = {'wear': '끼우세요', 'loss': '끼우면 손해', 'same': '비슷함', 'broken_res': '저항 깨짐', 'few_charms': '호신부 칸 모자람'}
HOW = """바꿀 것(여럿이면 한 번에, /로 끊으면 파일을 따로):
  장갑주얼=1328.1              매물 번호. 칸을 안 적으면 끼울 수 있는 칸마다 파일 하나
  장갑=-                       게임에서 복사한 글을 표준 입력으로
  장갑주얼="루비: 옵션; 옵션"    직접 적기
  방패=친구                    다른 캐릭터 파일의 같은 칸
  방패2=교체무기                바탕의 다른 칸에 낀 것을 그대로 하나 더(쌍수)
  갑옷="고유:<영어 이름>"        고유 아이템
  허리띠=비움
  젬:Stampede="A>B"            젬 바꾸기. "A>"는 빼기, ">B"는 더하기, "B@21/23"은 레벨과 퀄리티
  "젬:Anchor Drop@방패2=>Heft"  두 무기가 같은 스킬을 줄 때 그 칸의 무기 것만
  노드:+60404,-2645          찍기와 빼기. 무기 세트는 노드1:, 능력치는 노드:+60404=민첩
  바르기="Easy Target"
칸: 무기 교체무기 방패(둘 다) 방패1 방패2 투구 갑옷 장갑 장갑주얼 장화 허리띠 목걸이 반지1 반지2 주얼:<번호>"""


# ---- 바꿀 것 읽기 ----

def _change(kind, **kw):
    return Change(**{**dict.fromkeys(f.name for f in dataclasses.fields(Change)), 'node_set': 0, 'node_off': False, 'kind': kind, **kw})


def _slot(word):
    w = word.replace(' ', '')
    if m := re.fullmatch(r'주얼:(\d+)', w):
        return 'jewel:' + m[1]
    if w not in SLOTS:
        raise ToolError('bad_input', f"모르는 칸: {word}. 쓸 수 있는 칸: {', '.join(SLOT_KO.values())}, 주얼:<번호>")
    return SLOTS[w]


def _source(text, stdin):
    if text == '-':
        return PartSource('text', stdin())
    if text == '비움':
        return PartSource('empty', '')
    if text.startswith('고유:'):
        return PartSource('unique', text[3:].strip())
    if re.fullmatch(r'\d+\.\d+|[0-9a-f]{32,}', text):
        return PartSource('listing', text)
    if ':' not in text:
        return PartSource('character', text)
    return PartSource('text', text)


def _gem(skill, how):
    src, arrow, to = how.partition('>')
    if not arrow:
        src = to = how
    m = re.fullmatch(r'(.*?)(?:@(\d+)?(?:/(\d+))?)?', to.strip())
    name = m[1].strip()
    src = re.sub(r'@.*', '', src).strip()
    skill, _, where = skill.partition('@')
    return _change('gem', skill=skill.strip(), slot=_slot(where) if where else None,gem_from=src or None, gem_to=name or None, gem_level=int(m[2]) if m[2] else None, gem_quality=int(m[3]) if m[3] else None)


def _spec(word, stdin, on):
    """바꿀 것 한 마디 -> 할 수 있는 Change 묶음들. 칸을 안 정한 반지처럼 여럿이면 묶음도 여럿이다"""
    if m := re.fullmatch(r'노드([123]?):(.+?)(?:=(힘|민첩|지능))?', word):
        out = []
        for n in m[2].split(','):
            off, n = n.strip().startswith('-'), n.strip().lstrip('+-').strip()
            out.append(_change('node', node=gamedata.node(int(n) if n.isdigit() else n).id, node_set=int(m[1] or 0), node_pick=PICK.get(m[3]), node_off=off))
        return [sorted(out, key=lambda c: not c.node_off)]      # 뺄 것부터 해야 포인트가 남는다
    if re.fullmatch(r'\d+\.\d+', word):
        got, paid = _swap.fetch(PartSource('listing', word))
        ok = _swap.fits(got)
        if not ok:
            raise ToolError('bad_input', f'{word} {got.name or got.base}: 끼울 수 있는 물건이 아니다')
        return [[_change('item', slot=s, source=PartSource('listing', word), got=got, paid=paid)] for s in ok]
    left, eq, right = word.partition('=')
    if not eq or not right.strip():
        raise ToolError('bad_input', f'바꿀 것을 못 읽었다: {word}. 칸=무엇 으로 적는다', fix='poe swap --help')
    if left.startswith('젬:'):
        return [[_gem(left[2:], right)]]
    if left == '바르기':
        return [[_change('anoint', node=gamedata.node(int(right) if right.isdigit() else right.strip()).id)]]
    slots = ['ring1', 'ring2'] if left.strip() == '반지' else [_slot(left)]
    if right.replace(' ', '') in SLOTS:      # 바탕의 다른 칸에 낀 것을 그대로 하나 더
        was = _slot(right)
        got, _ = _swap.fetch(PartSource('character', on), was)
        if bad := [slot_ko(s) for s in slots if not _swap.can(got, s)]:
            raise ToolError('bad_input', f'{slot_ko(was)}의 {got.name or got.base}: {bad[0]} 칸에 못 끼운다')
        return [[_change('item', slot=s, source=PartSource('character', f'{on}의 {slot_ko(was)}'), got=got, as_is=True)] for s in slots]
    src = _source(right.strip(), stdin)
    return [[_change('item', slot=s, source=src)] for s in slots]


def _split(words):
    parts = [[]]
    for w in words:
        parts.append([]) if w == '/' else parts[-1].append(w)
    return [p for p in parts if p]


def _groups(words, on):
    """'/'로 끊은 묶음마다 파일 하나"""
    text = []

    def stdin():
        if not text:
            text.append(base.stdin())
        return text[0]
    out = []
    for part in _split(words):
        ways = [[]]
        for w in part:
            ways = [a + b for a in ways for b in _spec(w, stdin, on)]
        out += ways
    if not out:
        raise ToolError('bad_input', '바꿀 것이 없다', fix='poe swap --help')
    return out


# ---- 하기 ----

def _do_swap(a):
    if a.check and (refs := list(dict.fromkeys(m[1] for w in a.what if (m := re.fullmatch(r'(?:[^=]*=)?(\d+\.\d+)', w))))):
        from app import market
        if left := [r for r, x in zip(refs, market.recheck(refs)) if x.alive is None]:
            until = max((x.blocked_until for x in market.limits() if x.policy == 'fetch_pob' and x.blocked_until), default=None)
            raise ToolError('blocked' if until else 'outside', f"거래소에 못 물은 매물: {', '.join(left)}. 한도는 poe limit으로 본다", fix='--check를 빼면 저장된 매물로 잰다', until=until)
    groups = _groups(a.what, a.base)
    if a.as_is:
        groups = [[dataclasses.replace(c, as_is=True) if c.kind == 'item' else c for c in g] for g in groups]
    if a.name and len(groups) > 1:
        raise ToolError('bad_input', f'파일이 {len(groups)}개 생기는데 이름은 하나다. 칸을 정하거나 --name을 뺀다')
    made = [_swap.swap(a.base, g, name=a.name, anyway=a.anyway) for g in groups]
    return _compare.compare([f.name for f in made], a.against or a.base, detail=a.detail)


def _puts(words):
    out = {}
    for w in words or []:
        k, eq, v = w.partition('=')
        if not eq:
            raise ToolError('bad_input', f'--put은 자리=값이다: {w}')
        try:
            out[k] = json.loads(v)
        except ValueError:
            out[k] = v
    return out or None


def _do_compare(a):
    names = a.names or [files.NOW]
    if a.base is None and len(names) == 1:
        return _compare.compare([], names[0], a.setting, _puts(a.put), a.detail)
    return _compare.compare(names, a.base or files.NOW, a.setting, _puts(a.put), a.detail)


def _do_quest(a):
    picks = {}
    for w in a.pick:
        q, eq, o = w.partition('=')
        if not eq:
            raise ToolError('bad_input', f'고르기는 퀘스트=보상이다: {w}')
        picks[q] = o
    return files.quests(a.name, picks or None)


class Scores(list):
    """ModWeight 목록. 점수를 못 잰 옵션 (글, 까닭)도 들고 있다"""
    missing = ()


def _do_weights(a):
    if a.slot == '트리':
        return Scores(_weights.weights(a.name, None, ('node',)))
    slot, kinds = _slot(a.slot), tuple(a.kind or ('mod', 'rune', 'anoint'))
    out = Scores(_weights.weights(a.name, slot, kinds))
    out.missing = _weights.unmeasured(a.name, slot, out) if 'mod' in kinds else ()
    return out


# ---- 사람이 읽는 글 ----

def _weights_text(ws):
    out = [f'{w.gain_pct:+.1f}%  {w.text}' for w in ws] + [f'못 잼  {x} ({why})' for x, why in ws.missing]
    return '\n'.join(out + ['하나씩 붙여 본 점수다. 살지는 swap으로 본다'] + (["'못 잼'은 0이라는 뜻이 아니다"] if ws.missing else []))


def num(v):
    return '못 잼' if v is None else f'{v:,.0f}' if abs(v) >= 100 else f'{v:,.3g}'


def _pct(p, now, was):
    if p is None:
        return '못 잼' if now is None else num(now) if now != was else '그대로'
    return '그대로' if p == 0 else f'{p:+.1f}%'.replace('-', '−')


def _hands(m, k):
    """두 무기로 때리는 값이면 무엇을 센 것인지"""
    return {2: ' (두 타격 합)', 1: ' (한 타격)'}.get(m.values.get('hands.' + k), '')


def _table(rows):
    head, *rest = rows
    return ['| ' + ' | '.join(head) + ' |', '|' + '---|' * len(head)] + ['| ' + ' | '.join(r) + ' |' for r in rest]


def _res(m, s=''):
    return '/'.join(num(m.values.get(f'res{s}.{k}')) for k in RES)


def _refresh_text(f):
    until = files.wait_until()
    return file_text(f) + (f"\n- 계정에서 받는 한도에 걸려 {until[11:16]}까지 앞에 받은 것을 쓴다" if until else '')


def _detail(t):
    """계산식의 종류마다 합계를 캐릭터끼리 나란히. 달라진 종류는 어디서 왔는지까지"""
    every = [t.base, *(c.now for c in t.columns)]
    about = {s.name: s.about for s in t.setup.rules.scenes}
    sums, by = {}, {}
    for i, m in enumerate(every):
        for r in m.detail or ():
            row = sums.setdefault((r.scene, r.group), [0] * len(every))
            row[i] = ((1 + row[i] / 100) * (1 + r.value / 100) - 1) * 100 if r.group.endswith('More') else row[i] + r.value      # 증폭은 곱한다
            if r.source != 'result':
                by.setdefault((r.scene, r.group), {}).setdefault((r.source, r.line), [0] * len(every))[i] += r.value
    out = []
    for scene in dict.fromkeys(s for s, _ in sums):
        mine = {g: v for (s, g), v in sums.items() if s == scene and (len(every) == 1 or max(v) - min(v) > 1e-6)}      # 견줄 때는 달라진 종류만. 전부는 --json에 있다
        if not mine:
            continue
        out += ['', f'종류별 합계: {about.get(scene, scene)}', *_table([['종류', *(m.character for m in every)]] + [[group_ko(g), *map(num, v)] for g, v in mine.items()])]
        out += [f"- {group_ko(g)} · {src}: {line} ({' / '.join(map(num, x))})" for g in mine for (src, line), x in by.get((scene, g), {}).items() if len(set(x)) > 1]
    return out


TYPE = {'phys': '물리', 'Physical': '물리', 'fire': '화염', 'cold': '냉기', 'lightning': '번개', 'chaos': '카오스'}
GROUP = {'Base': '기본 피해', 'Summed': '전환 뒤 기본 피해', 'Hit': '평균 타격', 'EffMult': '적에게 듣는 배율', 'Inc': '피해 증가 %', 'More': '피해 증폭 %', 'Pen': '관통 %', 'EnemyRes': '적 저항 %',
         'EnemyTakenInc': '적이 받는 피해 증가 %', 'EnemyTakenMore': '적이 받는 피해 증폭 %', 'TakenInc': '받는 피해 증가 %', 'TakenMore': '받는 피해 증폭 %', 'TakenMult': '실제로 받는 비율',
         'Reduction': '피해 감소 %', 'ResMax': '저항 최대치 %', 'Res': '저항 합계 %'}
GROUP_ONE = {'critDamageBase': '치명타 피해 보너스 기본 %', 'critDamageInc': '치명타 피해 보너스 증가 %', 'critDamageMore': '치명타 피해 보너스 증폭 %', 'critChanceInc': '치명타 확률 증가 %',
             'critChance': '치명타 확률 %', 'critDamage': '치명타 배율', 'hitChance': '명중률 %', 'speed': '초당 횟수', 'speedInc': '속도 증가 %', 'speedMore': '속도 증폭 %', 'stunInc': '기절 축적 증가 %',
             'stunMore': '기절 축적 증폭 %', 'lifeBase': '생명력 기본', 'lifeInc': '생명력 증가 %', 'lifeMore': '생명력 증폭 %', 'armourBase': '방어도 기본(장비 밖)', 'armourInc': '방어도 증가 %',
             'armourMore': '방어도 증폭 %', 'blockBase': '막기 확률 추가 %', 'blockInc': '막기 확률 증가 %'}


def group_ko(g):
    """엔진의 종류 이름 -> 한국어. 모르는 것은 그대로 둔다"""
    if g in GROUP_ONE:
        return GROUP_ONE[g]
    kinds = {**TYPE, **{k.title(): v for k, v in TYPE.items()}}
    one = '|'.join(kinds)
    if m := re.fullmatch(rf'({one})TakenAs({one})', g):
        return f'받는 {kinds[m[1]]} 피해를 {kinds[m[2]]} 피해로 %'
    if m := re.fullmatch(rf'(gainAs|convertTo|armourApplies)({one})', g):
        return {'gainAs': '{} 피해로 추가 획득 %', 'convertTo': '{} 피해로 전환 %', 'armourApplies': '방어도의 {} 적용 %'}[m[1]].format(kinds[m[2]])
    m = re.fullmatch(rf'({one})(\w+)', g)
    return f'{kinds[m[1]]} {GROUP[m[2]]}' if m and m[2] in GROUP else g


def table_text(t):
    b = t.base
    cols = [(c, m, title) for c in t.columns for m, title in [(c.now, c.character)] + ([(c.filled, '저항까지 채움')] if c.filled else [])]
    rows = [['', b.character, *(title for _, _, title in cols)]]
    for k, label in t.rows:
        was = b.values.get(k)
        rows.append([label, num(was) + _hands(b, k), *(_pct(c.diff_pct.get(k) if m is c.now else _compare.diff(m, b, k), m.values.get(k), was) + _hands(m, k) for c, m, _ in cols)])
    rows.append(['저항 ' + '/'.join(RES.values()), _res(b), *(_res(m) for _, m, _ in cols)])
    if any(f'res2.{k}' in m.values and m.values[f'res2.{k}'] != m.values.get(f'res.{k}') for m in (b, *(m for _, m, _ in cols)) for k in RES):
        rows.append(['저항(무기 세트 2)', _res(b, '2'), *(_res(m, '2') for _, m, _ in cols)])
    if any(c.wear for c in t.columns):
        rows.append(['끼울지', '', *('' if m is not c.now or not c.wear else WEAR[c.wear] + (f'({c.wear_pct:+.1f})'.replace('-', '−') if c.wear_pct is not None else '') for c, m, _ in cols)])
    if any(c.price for c in t.columns):
        rows.append(['값', '', *(f'{c.price.ex:,.1f} ex' if m is c.now and c.price else '' for c, m, _ in cols)])
    main = {m.character: pobfile.main_skill(files.get(m.character).xml) for m in (b, *(c.now for c in t.columns))} if any(not s.skill for s in t.setup.rules.scenes) else {}      # 스킬을 안 정한 세팅은 PoB가 골라 둔 것을 잰다
    out = [*_table(rows), '', f'PoB 계산이고 게임에서 잰 값이 아니다. 조건({t.setup.setting}): {t.setup.label}' + (f' · 주 스킬 {main[b.character]}(PoB에서 골라 둔 것)' if main.get(b.character) else '')]
    out += [f'- {b.character}: {x}' for x in t.base_notes]
    for c in t.columns:
        out += ['', f'{c.character}'] + ([f'- 주 스킬이 기준과 다름: {main[c.character]}'] if main.get(c.character) != main.get(b.character) else []) + [f'- 바뀐 것: {x}' for x in t.changes.get(c.character, ()) or ['없음']] + [f'- {x}' for x in c.notes]
    label, miss = dict(t.rows), {}
    for m in (b, *(c.now for c in t.columns)):
        for k, why in m.missing.items():
            if k in label:
                miss.setdefault((m.character, why), []).append(label[k])
    out += [f"- {who}에서 못 잰 값({why}): {', '.join(ks)}" for (who, why), ks in miss.items()]
    out += [f'- 가정: {x}' for x in t.setup.rules.assume]
    if b.detail is not None:
        out += _detail(t)
    return '\n'.join(out)


# ---- 수치와 출처(numbers) ----

GROUP.update({'Ignore': '저항 무시', 'EnemyIgnore': '저항 무시(적에게 붙은 것)'})
GROUP_ONE.update({'level': '스킬 레벨', 'areaInc': '범위 증가 %', 'areaMore': '범위 증폭 %', 'rageMax': '최대 격노', 'stunBase': '기절 축적 추가', 'critChanceBase': '치명타 확률 추가 %', 'critChanceMore': '치명타 확률 증폭 %',
                  'speedBase': '속도 추가'})
GROUP_ONE.update({f'{k}{g}': f'적 {TYPE[k]} 저항 {ko} %' for k in ('fire', 'cold', 'lightning', 'chaos') for g, ko in (('ResCut', '깎음'), ('ResLeft', '남음'), ('ResInvert', '뒤집기'))})
KIND = {'물리': 'phys', '화염': 'fire', '냉기': 'cold', '번개': 'lightning', '카오스': 'chaos'}
PART = {'FireDamage': '이름에 화염 피해라고 적힌 것', 'PhysicalDamage': '이름에 물리 피해라고 적힌 것', 'ColdDamage': '이름에 냉기 피해라고 적힌 것', 'LightningDamage': '이름에 번개 피해라고 적힌 것',
        'ChaosDamage': '이름에 카오스 피해라고 적힌 것', 'ElementalDamage': '이름에 원소 피해라고 적힌 것'}
WHEN = {'ExposureOutdone': '더 큰 노출에 밀림', 'ExposureOff': '노출이 안 걸림', 'ExposureChance': '노출을 거는 것(세팅에서 안 켬. 걸리면 PoB의 기본 30)', 'CurseOff': '저주 수 제한에 밀리거나 저주가 안 듣는 적', 'EnemyInPresence': '존재감 안에 있음', 'Effective': '적에게 듣는 조건', 'Surrounded': '포위됨', 'Moving': '이동 중', 'Stationary': '멈춰 있음', 'HitRecently': '최근 명중', 'KilledRecently': '최근 처치', 'BlockedRecently': '최근 막음', 'BeenHitRecently': '최근 맞음',
        'UsedWarcryRecently': '최근 함성', 'Empowered': '강화된 공격', 'Channelling': '집중 유지 중', 'CriticalStrike': '치명타일 때', 'CritRecently': '최근 치명타', 'StunnedEnemyRecently': '최근 기절시킴', 'HeavyStunned': '강력 기절',
        'Ignited': '점화', 'Chilled': '냉각', 'Shocked': '감전', 'Bleeding': '출혈', 'Poisoned': '중독', 'ArmourBroken': '방어구 파괴', 'FullyBrokenArmour': '방어구 완전 파괴', 'RareOrUnique': '희귀나 고유', 'Immobilised': '이동 불가', 'FullLife': '생명력 가득',
        'LowLife': '낮은 생명력', 'Burning': '불타는 중', 'Stunned': '기절', 'Dazed': '멍해짐', 'Intimidated': '위협', 'Cursed': '저주', 'Leeching': '흡수 중', 'ArmourFullyBroken': '방어구 완전 파괴', 'Debilitated': '쇠약', 'Moved2m': '2m 이동', 'enemyDistance': '적과의 거리', 'BannerPlanted': '깃발 꽂음', 'OnslaughtRecently': '최근 맹공', 'Onslaught': '맹공'}


def when_ko(w):
    m = re.fullmatch(r'(!?)(?:(\w+):)?(.*?)((?:>=|<=).*)?', w)
    if (m[3] or '').startswith('AffinityItem'):
        return f"{gem_tag(m[3][12:])} 장비 {(m[4] or '').lstrip('>=')}개 이상"
    names = '이나 '.join(WHEN.get(x, x) for x in m[3].split('|'))
    return ({'enemy': '적이 ', 'parent': '주인이 ', 'player': ''}.get(m[2], f'{m[2]} ') if m[2] else '') + names + (f' {m[4]}' if m[4] else '') + (' 아님' if m[1] else '')


def gem_tag(t):
    return TYPE.get(t, {'physical': '물리', 'attack': '공격', 'life': '생명력', 'defences': '방어', 'critical': '치명타', 'speed': '속도', 'caster': '시전', 'mana': '마나', 'resistance': '저항', 'armour': '방어도', 'evasion': '회피', 'energy_shield': '에너지 보호막', 'ailment': '상태 이상', 'aura': '오라', 'curse': '저주', 'minion': '소환수'}.get(t, t))


def _flat(label):
    return re.sub(r'피해로?|[ %]', '', label)


def _shown(kinds):
    out = ['level']
    for ko in kinds:
        k = KIND[ko]
        out += [k + 'Inc', k + 'More', *([k + 'Pen', k + 'Ignore', k + 'EnemyIgnore', k + 'ResCut', k + 'ResLeft', k + 'ResInvert'] if k != 'phys' else []), 'gainAs' + (ko := {'phys': 'Physical'}.get(k, k.title())), 'convertTo' + ko]
    return (*out, 'areaInc', 'areaMore', 'stunInc', 'stunMore', 'critChanceInc', 'critChance' + 'Base', 'critDamageBase', 'critDamageInc', 'speedInc', 'speedMore', 'rageMax')


def _do_numbers(a):
    kinds = a.type or list(base.config().build['default_damage_types'])
    show, open_, people, lost = _shown(kinds), None, [], {}
    if a.open:
        by = {_flat(group_ko(g)): g for g in _shown(KIND)}
        open_ = by.get(_flat(a.open))
        if not open_:
            raise ToolError('bad_input', f"그런 수치가 없다: {a.open}. 있는 것: {', '.join(group_ko(g).replace(' %', '') for g in show)}")
    for w in a.who:
        if re.fullmatch(r'n\d+(\.\d+)?', w):
            got, failed = files.open_people(w, a.n)
            people += [(f.name, title) for f, title in got]
            lost.update(failed)
        else:
            people.append((w, w))
    if files.NOW not in a.who and not a.only:
        people.insert(0, (files.NOW, files.NOW))
    if not people:
        raise ToolError('not_found', '연 사람이 없다: ' + ', '.join(f'{k}({v})' for k, v in lost.items()))
    t = _compare.numbers(people, a.skill, show, open_, a.scene, a.setting, _puts(a.put))
    gone = tuple(Numbers(k, k, None, (), {}, (), (), (), f'닌자에서 못 받았다: {v}') for k, v in lost.items())
    return dataclasses.replace(t, people=t.people + gone)


def _val(group, rows):
    if not rows:
        return '·'
    v = _compare.total(rows, group)
    return ('무시' if v else '·') if group.endswith('Ignore') else num(v)


def numbers_text(t):
    ok, out = [m for m in t.people if not m.err], [f'{t.skill} · {t.about}', f'모두 이 조건으로 쟀다: {t.setup}', 'PoB 계산이고 게임에서 잰 값이 아니다', '']
    if t.open:
        for m in ok:
            out += [*_opened(m, t.open), '']
    else:
        table = [['', *(m.title for m in ok)], ['무기 세트', *(str(m.weapon_set) for m in ok)]]
        for g in t.show:
            mine = [[r for r in m.rows if r.group == g] for m in ok]
            if not any(mine):
                continue
            table.append([f'**{group_ko(g)}**', *(_val(g, [r for r in x if r.on]) for x in mine)])
            for stat in dict.fromkeys(r.stat for x in mine for r in x if g.endswith('Inc') and r.stat in PART):
                table.append([f'· 그 가운데 {PART[stat]}', *(_val(g, [r for r in x if r.on and r.stat == stat]) for x in mine)])
            whens = list(dict.fromkeys(r.when for x in mine for r in x if r.when))
            if whens:
                table.append(['· 상시', *(_val(g, [r for r in x if not r.when]) for x in mine)])
            for w in whens:
                cells = []
                for x in mine:
                    some = [r for r in x if r.when == w]
                    off = some and not any(r.on for r in some)
                    cells.append(f'({_val(g, [dataclasses.replace(r, on=True) for r in some])})' if off else _val(g, some))
                table.append([f"· {', '.join(map(when_ko, w))}", *cells])
        out += [*_table(table), '', '괄호는 지금 꺼진 조건이라 합에 안 들어간 값이다. ·는 그 옵션이 없다는 뜻이다. 출처는 --from "화염 관통"처럼 부른다']
    for m in ok:
        out += [f'- {m.title}: {x.line} · PoB가 센 {gem_tag(x.tag)} 장비 {x.items}개, 줄 {x.steps}개 가운데 {min(x.items, x.steps)}째까지 켜짐' for x in m.affinities if not t.open]
        out += [f'- {m.title}: {group_ko(x.partition(":")[0])}:{x.partition(":")[2]}' for x in m.notes]
        out += [f'- {m.title}: PoB가 못 읽어 어디에도 안 들어간 줄: ' + ' / '.join(m.unread)] if m.unread and not t.open else []
    return '\n'.join(out + [f'- {m.title}: 못 쟀다. {m.err}' for m in t.people if m.err])


def _opened(m, g):
    rows = sorted((r for r in m.rows if r.group == g), key=lambda r: (not r.on, -abs(r.value)))
    out = [f'{m.title} · {group_ko(g)}: 줄의 합 {_val(g, rows)} · PoB가 더한 값 ' + (('무시' if m.totals.get(g) else '없음') if g.endswith('Ignore') else num(m.totals.get(g, 0)))]
    for r in rows:
        v = '무시' if g.endswith('Ignore') else f'{r.value:+.4g}'
        text = r.line + (f' → {r.step}째 줄: {r.part}' if r.part else '')
        more = [f"원래 {r.raw:.4g}, " + (f"노드 효과가 커짐({', '.join(f'{s} +{x:.4g}%' for s, x in r.grown)})" if r.grown else '이 적에게 듣는 만큼')] if r.raw is not None else []
        more += [('조건: ' if r.on else '지금 꺼짐, 조건: ') + ', '.join(map(when_ko, r.when))] if r.when else []
        out.append(f"- {v if r.on else f'({v})'} · {r.source}" + (f' · {text}' if text else '') + (f" · {' · '.join(more)}" if more else ''))
    return out if rows else [*out, '- 없음']


def _numbers_args(p):
    p.add_argument('who', nargs='+', help='poe usage people이 준 목록 번호(n7), 그 가운데 한 사람(n7.2), 캐릭터 파일. 지금은 늘 함께 나온다')
    p.add_argument('--skill', required=True, help='영어 스킬 이름. poe skills에 나온 그대로')
    p.add_argument('--n', type=int, default=10, help='목록의 앞 몇 명')
    p.add_argument('--from', dest='open', help='이 수치가 어디서 왔는지 줄마다: "화염 관통"')
    p.add_argument('--type', action='append', choices=list(KIND), help='볼 피해 종류. 여러 번 준다. 안 주면 화염과 물리')
    p.add_argument('--only', action='store_true', help='지금 캐릭터를 뺀다')
    p.add_argument('--scene', help='재는 장면. 안 주면 유저세팅에서 그 스킬의 첫 장면')
    p.add_argument('--setting', help='유저세팅. 안 주면 첫 캐릭터의 것')
    p.add_argument('--put', action='append', help='이번만 바꿔 볼 세팅: mob.res.fire=75')


# ---- 모든 옵션을 합쳐 보기(mods) ----

MOD_KIND = {'gear': '장비', 'jewel': '주얼', 'node': '노드', 'gem': '젬', 'rune': '룬'}


def _source_text(r, s):
    v = ' ~ '.join(f'{x:.10g}' for x in s.values) if s.values else '수 없음'
    return f'- {v} · {MOD_KIND[s.kind]}' + (f'({s.affix})' if s.affix and s.affix != '룬' else '') + f' · {s.name} · {s.where}' + (f' · {s.line}'.replace('\n', ' / ') if s.line != r.en else '')


def _mod_line(r):
    n, where = len(r.sources), '' if r.scope == '캐릭터 전체' else r.scope if r.scope.startswith('젬 ') else re.sub(r' 캐릭터 전체$|\([^()]*\)$', '', r.scope)      # 장비는 베이스를 뗀다
    return (f'{r.no}. ' + r.text.replace('\n', ' / ') + (f' · {n}개지만 효과는 한 번만 들어간다' if n > 1 and r.actual else f' (×{n})' if n > 1 and not r.values else f' ({n}곳)' if n > 1 else '') + (f' · {where}' if where else '')
            + (' · 장비 한정인지 모름' if r.unsure else '') + ('' if r.stats else ' · 원문') + (f' · {_fam_head(r.affinity)}' if r.affinity else ''))


def _fam_head(a):
    return f'{gem_tag(a.tag)} 옵션이 있는 장비 ' + ', '.join(f'세트 {s} {len(x)}개' for s, x in a.items.items())


def _fam_on(a, x):
    """켜진 무기 세트가 다르면 그것을 적는다"""
    return '' if len(x.on) == len(a.items) else f" (무기 세트 {', '.join(map(str, x.on))}에서만)"


def _fam_lines(r, sort):
    """친화의 효과를 이 분류의 것, 다른 분류의 것, 안 켜진 것으로 갈라 보인다"""
    a, at = r.affinity, lambda x: x.kinds or (gamedata.UNSORTED,)
    on = [x for x in a.steps if x.on]
    return ([f'   - 켜짐: {x.text}{_fam_on(a, x)}' for x in on if sort in at(x)] + [f"   - 다른 분류({', '.join(at(x))})에서 켜짐: {x.text}{_fam_on(a, x)}" for x in on if sort not in at(x)]
            + [f'   - 장비 {x.need}개면 켜짐: {x.text}' for x in a.steps if not x.on])


def _fam_open(a):
    return [*(f"  - 무기 세트 {s}에서 센 장비: {', '.join(x) or '없음'}" for s, x in a.items.items()), '  효과',
            *(f'  - 장비 {x.need}개: {x.text} · ' + (f"켜짐{_fam_on(a, x)} · 분류: {', '.join(x.kinds) or gamedata.UNSORTED}" if x.on else '안 켜짐') for x in a.steps)]


def _gear_text(t, sort):
    """아이템 자체의 수치 표. 옵션 번호를 붙이지 않는다"""
    labels = _compare.GEAR_STATS[sort]
    have = [k for k in labels if any(k in g.values for g in t.gear)]
    if not have:
        return []
    cols = list(dict.fromkeys(labels[k] for k in have))
    tail = {'막기 확률': '%', '치명타 확률': '%'}

    def cell(v, col):
        got = [f'{v[k]:,.10g}' for k in have if labels[k] == col and k in v]
        return '~'.join(got) + tail.get(col, '') if got else '·'
    rows = [['', *cols]] + [[f'{g.where}: {g.name}', *(cell(g.values, c) for c in cols)] for g in t.gear if set(g.values) & set(have)]
    if sort == '방어':
        rows += [[f'**합계(무기 세트 {s})**', *(cell(v, c) for c in cols)] for s, v in t.gear_totals.items()]
    return ['', f'아이템 기본 수치({sort}). 품질, 룬, 그 장비에만 듣는 옵션이 이미 들어간 값이다. 아래의 장비 이름이 붙은 옵션 줄을 다시 더하지 않는다', *_table(rows),
            *([f'캐릭터의 최종 방어도는 poe compare "{t.character}" --detail에 있다'] if sort == '방어' else [])]


def mods_text(t):
    if not t.rows and not t.gear:
        return '\n'.join(['그런 옵션이 없다', *(f'- {x}' for x in t.notes if x.startswith(_compare.UNSORTED_LEFT))])
    if t.open:
        r = t.rows[0]
        return '\n'.join([_mod_line(r), *[f'  {r.en}'.replace('\n', ' / ')] * (r.en != r.text), '  분류: ' + (', '.join(r.kinds) or gamedata.UNSORTED), *(_fam_open(r.affinity) if r.affinity else ()), *(_source_text(r, s) for s in r.sources)] + ['증폭과 감폭은 더하지 않는다'] * r.apart)
    by = {k: [r for r in t.rows if k in (r.kinds or (gamedata.UNSORTED,))] for k in ([t.kind] if t.kind else (*gamedata.SORTS, gamedata.UNSORTED))}
    both = sum(len(r.kinds) > 1 for r in t.rows)
    gear = {k: _gear_text(t, k) for k in by if k in _compare.GEAR_STATS}
    out = [x for k, rows in by.items() if rows or gear.get(k) for x in ('', f'**{k}** {len(rows)}줄', *(gear[k] + [''] if gear.get(k) else []), *(y for r in rows for y in (_mod_line(r), *(_fam_lines(r, k) if r.affinity else ()))))]
    return '\n'.join([f'{t.character}: 옵션 {len(t.rows)}줄. 출처는 poe mods "{t.character}" <번호>', ' · '.join(f'{k} {len(rows)}' for k, rows in by.items()) + (f' (둘 이상에 걸친 {both}줄은 양쪽에 셌다)' if both and not t.kind else ''), *out, '','- 옵션의 수는 파일에 적힌 그대로다. 촉매와 노드 효과 증가, 장비가 올린 젬 레벨은 안 넣었다', *(f'- {x}' for x in t.notes)])


def file_text(f):
    how = {'account': '계정에서 받음', 'swap': f"'{f.parent}'에서 바꿈", 'code': 'PoB 코드로 엶', 'ninja': 'poe.ninja에서 받음', 'tree': f"'{f.parent}'의 트리를 바꿈"}[f.made_by]
    out = [f"{f.name}: {f.char_class} {f.level}레벨 · {how} · {f.made_at[:16].replace('T', ' ')} · 세팅 {f.setting}"]
    if f.changes and files.exists(f.parent):
        out += ['- 바뀐 것: ' + x for x in _compare.changes(files.get(f.parent), f)]
    out += [f'- {x}' for x in f.carried]
    out += [f'견주기: poe compare "{f.name}"' + ('' if f.name == files.NOW else f' --base "{f.parent or files.NOW}"')]
    return '\n'.join(out)


def _list_text(fs):
    if not isinstance(fs, list):
        f = fs
        gear = [f'- {slot_ko(s)}: {_compare.item_name(raw)}' for p, raw in pobfile.gear(f.xml).items() if (s := pobfile.our_slot(p))]
        ns, _ = pobfile.nodes(f.xml)
        gems = [f"- {n}: {', '.join(map(_compare.gem_text, g[1:])) or '보조 없음'}" for n, g in pobfile.gems(f.xml)]
        return '\n'.join([file_text(f), '', '장비', *gear, '', '젬', *gems, '', f'노드 {len(ns)}개(세트 1 {sum(v == 1 for v in ns.values())}, 세트 2 {sum(v == 2 for v in ns.values())})'])
    return '\n'.join(f"- {f.name}: {f.char_class} {f.level}레벨 · {f.made_at[5:16].replace('T', ' ')}" + (f" · '{f.parent}'에서" if f.parent else '') + ('' if f.keep == 'named' else ' · 이름 안 붙임') for f in fs) or '캐릭터 파일이 없다. poe refresh로 받는다'


def _do_list(a):
    return files.get(a.name) if a.name else [f for n in files.names() if (f := files.get(n)).keep != 'people']


def _quest_text(got):
    f, off = got
    have = files.sheet(f.name).quests
    out = [f'- {q.name}: ' + (q.now.replace('\n', ', ') if q.now != 'None' else '안 고름 · 고를 수 있는 것: ' + ' | '.join(o.replace('\n', ', ') for o in q.options)) for q in have]
    out += [f'- 아직 안 맞는 능력치: {k} 파일 {a:,.4g} / 잰 값 {b:,.4g}' for k, (a, b) in off.items()]
    return '\n'.join([f'{f.name}의 고르는 퀘스트 보상', *(out or ['- 고를 것이 없다']), '직접 고르기: poe quest <캐릭터> "퀘스트=보상"'])


def _skills_text(s):
    kind = {'attack': '공격', 'spell': '주문', 'minion': '소환수', 'other': '그 밖'}
    return '\n'.join(f"- {x.name} · {kind[x.kind]} · 무기 세트 {','.join(str(i) for i, on in enumerate(x.weapon_sets, 1) if on)}" + (f" · 파트 {', '.join(f'{i} {p}' for i, p in enumerate(x.parts, 1))}" if len(x.parts) > 1 else '') + f' · 한 타 {num(x.hit)}' for x in s.skills)


def _arg(*names, **kw):
    return lambda p: p.add_argument(*names, **kw)


def _args(*adds):
    return lambda p: [add(p) for add in adds] and None


def _swap_args(p):
    import argparse
    p.formatter_class, p.epilog = argparse.RawDescriptionHelpFormatter, HOW
    p.add_argument('base', help='바탕 캐릭터 파일(지금, 친구 …)')
    p.add_argument('what', nargs='+', help='칸=무엇. 아래를 본다')
    p.add_argument('--name', help='이름을 붙여 남긴다')
    p.add_argument('--against', help='견줄 기준. 안 주면 바탕')
    p.add_argument('--as-is', action='store_true', help='룬과 품질을 옮기지 않고 매물 그대로')
    p.add_argument('--anyway', action='store_true', help='못 옮긴 옵션 줄이 있어도 만든다')
    p.add_argument('--check', action='store_true', help='매물이 아직 있는지와 지금 값을 거래소에 먼저 묻는다. 안 주면 저장된 매물로 잰다')
    p.add_argument('--detail', action='store_true', help='계산식의 종류별 합계까지')


_name = _arg('name', help='캐릭터 파일')
COMMANDS = {
    'swap': Cmd(_swap_args, _do_swap, table_text),
    'compare': Cmd(_args(_arg('names', nargs='*', help='견줄 캐릭터 파일. 안 주면 지금 하나'), _arg('--base', help='기준. 하나만 주고 안 적으면 그 하나의 수치만'), _arg('--setting', help='유저세팅. 안 주면 기준 캐릭터의 것'),
                         _arg('--put', action='append', help='이번만 바꿔 볼 세팅: boss.level=84'), _arg('--detail', action='store_true', help='계산식의 종류별 합계까지')), _do_compare, table_text),
    'numbers': Cmd(_numbers_args, _do_numbers, numbers_text),
    'mods': Cmd(_args(_name, _arg('no', nargs='?', type=int, help='이 번호의 출처를 펼친다'), _arg('--find', help='이 낱말이 든 줄만. 한국어나 영어'), _arg('--kind', help='이 분류만: ' + ', '.join((*gamedata.SORTS, gamedata.UNSORTED)))), lambda a: _compare.mods(a.name, a.no, a.find, a.kind), mods_text),
    'refresh': Cmd(_args(_arg('--name', help='계정의 다른 캐릭터'), _arg('--force', action='store_true', help='60초 안이어도 다시 받는다')), lambda a: files.refresh('cli', a.name, a.force), _refresh_text),
    'list': Cmd(_arg('name', nargs='?', help='하나의 장비, 젬, 바뀐 것'), _do_list, _list_text),
    'open': Cmd(_args(_name, _arg('source', help='PoB 코드, poe.ninja의 캐릭터 주소나 공유 주소, PoB 글. -는 표준 입력')), lambda a: files.open_(a.name, base.stdin() if a.source == '-' else a.source), file_text),
    'quest': Cmd(_args(_name, _arg('pick', nargs='*', help='퀘스트=보상. 안 주면 파일에 적힌 능력치로 찾는다')), _do_quest, _quest_text),
    'skills': Cmd(_name, lambda a: files.sheet(a.name), _skills_text),
    'redo': Cmd(_args(_name, _arg('--on', help='새 바탕. 안 주면 앞의 바탕')), lambda a: (lambda f: _compare.compare([f.name], f.parent))(_swap.redo(a.name, a.on)), table_text),
    'save': Cmd(_args(_name, _arg('new', help='붙일 이름')), lambda a: files.keep(a.name, a.new), file_text),
    'remove': Cmd(_name, lambda a: files.remove(a.name), lambda _: '지웠다'),
    'code': Cmd(_name, lambda a: files.code(a.name), str),
    'weights': Cmd(_args(_name, _arg('slot', help='칸, 또는 트리'), _arg('--kind', action='append', choices=['mod', 'rune', 'anoint', 'node'])),
                   _do_weights, _weights_text),
    'use': Cmd(_args(_name, _arg('setting', help='유저세팅 이름')), lambda a: files.use_setting(a.name, a.setting), file_text),
}
