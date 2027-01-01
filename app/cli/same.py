"""값 일치 시험(poe check 값): 같은 캐릭터와 아이템을 여러 실제 명령으로 재서 값이 끝자리까지 같은지 본다. 합치기를 막고 여는 기준이다.

무엇을 돌리고 무엇을 견주나는 docs/tools.json의 시험묶음과 시험(설계 4.4, 4.6)이 정한다. 여기에는 돌리고 견주는 법만 있다.
진짜 저장과 세팅은 안 건드린다: app/samples/e2e/를 임시 폴더에 옮겨 거기서 돌고, 거래소는 저장된 답만 쓴다.
지나가려면 묶음마다 모든 명령이 돌고, 값이 비지 않고, 서로 같고, 타겟을 바꾸면 함께 바뀌어야 한다. 못 돌린 것이 하나라도 있으면 지나간 것이 아니다.
"""
import collections, concurrent.futures, glob, hashlib, itertools, json, os, shlex, shutil, subprocess, sys, tempfile

from app import setting
from app.base import ToolError, home, is_copy, now
from app.contracts import ToolStatus

from . import place

LANES = 4                 # 나란히 돌리는 프로세스
LIMIT_S = 600             # 명령 하나
NOW = '지금'
SETTLE = ('재기', '끼워 재기', '끼울지', '조건', '적')      # 타겟을 바꾸면 값도 바뀌어야 하는 묶음
CAUGHT = ('재기', '조건')  # 격노만 바꾼 세팅으로 돌리면 어긋나야 하는 묶음
# 양쪽이 함께 비어 있어도 되는 자리. 끼울지의 기준이 없는 빌드, 저항이 안 모자란 캐릭터, 폭이 없는 화폐 값, 추정이 안 든 제작
MAY_BE_EMPTY = {'.wear', '.wear_pct', '.filled.values', '.best.lo', '.best.hi', '.guessed'}

BLANK = {'제작 길': ('.paths', '.scale')}      # '비어도되는묶음'에 적힌 아이템이 함께 비어야 하는 자리. 첫째는 꼭 비어야 한다

Run = collections.namedtuple('Run', 'command stdin')      # 명령(poe 뒤의 말들)과 표준 입력으로 줄 파일


def parts(where):
    """'.wear | [.wear, .diff_pct]' -> ['.wear', '.diff_pct']. 값 하나를 뽑는 식이면 None"""
    inside = where.rpartition('|')[2].strip()
    return [x.strip() for x in inside[1:-1].split(',')] if inside.startswith('[') and inside.endswith(']') else None


def empties(where, value):
    """빈 자리"""
    ps = parts(where)
    pairs = zip(ps, value) if ps and isinstance(value, list) and len(ps) == len(value) else [(where, value)]
    return [p for p, v in pairs if v is None or v in ('', [], {})]


def pick(where, text, blank=(), why_at=None):
    """명령의 JSON에서 견줄 값. -> (글, 못 뽑은 까닭). blank = 비어야 맞는 자리. 이때는 비었는지와 까닭(why_at)까지 견준다"""
    r = subprocess.run(['jq', '-c', '-S', where], input=text, capture_output=True, text=True)
    if r.returncode or not r.stdout.strip():
        return None, f'{where}를 못 뽑았다: {r.stderr.strip()[:200]}'
    out = r.stdout.strip()
    gone = [p for p in empties(where, json.loads(out)) if p not in MAY_BE_EMPTY]
    if blank:
        if blank[0] not in gone:
            return out, f'{blank[0]}가 나왔다. 시험 목록의 비어도 되는 아이템에서 뺀다'
        gone = [p for p in gone if p not in blank]
        said, none = pick(why_at, text)
        if none:
            return out, '비었는데 까닭이 없다'
        out += f' 까닭 {said}'
    return out, f'값이 비었다: {", ".join(gone)}' if gone else None


def _reason(text):
    """답이 스스로 말한 까닭: 제작 계획의 why, 값의 best.why"""
    try:
        x = json.loads(text or 'null')
    except ValueError:
        return ''
    x = x if isinstance(x, dict) else {}
    said = [(p.get('why') or (p.get('best') or {}).get('why')) for p in (x, x.get('craft'), x.get('price')) if isinstance(p, dict)]
    return next((f' ({w[:160]})' for w in said if w), '')


def cases(bundle, rows, spec, folder, characters):
    """묶음 하나를 돌릴 자료마다의 {자리: 값}. 명령들이 쓰는 자리만 채운다"""
    text = ' '.join(r['명령'] for r in rows)
    axes = []
    if '{캐릭터}' in text:
        axes.append([{'캐릭터': c} for c in characters])
    if '{매물}' in text:
        axes.append([{'매물': x['번호'], '칸': x['칸']} for x in spec['매물']])
    if '{재료}' in text:
        axes.append([{'재료': x['글'], '재료id': x['id']} for x in spec['재료']])
    if '{아이템}' in text:
        items = [x for x in spec['아이템'] if bundle in x['묶음']]
        axes.append([{'아이템': os.path.join(folder, x['파일']), **({'칸': s} if s else {})} for x in items for s in (x['칸'] if '{칸}' in text else [None])])
    return [{k: v for d in combo for k, v in d.items()} for combo in itertools.product(*axes)]


def put(text, case):
    for k, v in case.items():
        text = text.replace('{' + k + '}', v)
    return text


def fill(template, case):
    """시험묶음의 글 -> Run. 낱말로 가른 다음 채우므로 이름에 빈칸이 있어도 된다"""
    words = [put(w, case) for w in shlex.split(template)]
    if words[:1] != ['poe']:
        raise ToolError('bad_input', f'시험묶음의 명령은 poe로 시작한다: {template}')
    stdin = None
    if '<' in words:
        i = words.index('<')
        stdin, words = words[i + 1], words[:i] + words[i + 2:]
    return Run(tuple(words[1:]), stdin)


def lane(run):
    """함께 돌면 서로 막거나 덮는 명령은 한 줄로: 같은 이름의 트리 찾기, 같은 글의 판정"""
    return ' '.join(run.command[:2]) if run.command[:2] == ('tree', 'find') else run.stdin or run


def _why(err):
    """표준 오류에서 까닭 한 줄. 멈춘 코드면 맨 끝 줄, 아니면 첫 줄"""
    lines = err.strip().splitlines() or ['까닭 없이 끝났다']
    return (lines[-1] if lines[0].startswith('Traceback') else lines[0])[:300]


def execute(run, env):
    """명령 하나를 새 프로세스로. -> (JSON 글, 못 돌린 까닭)"""
    try:
        with open(run.stdin or os.devnull, encoding='utf-8') as f:
            r = subprocess.run([sys.executable, '-m', 'app.cli.one', *run.command], stdin=f, capture_output=True, text=True, timeout=LIMIT_S, cwd=place.ROOT, env={**os.environ, **env})
    except subprocess.TimeoutExpired:
        return None, f'{LIMIT_S}초 안에 안 끝났다'
    except OSError as e:
        return None, f'{type(e).__name__}: {e}'
    if r.returncode:
        return None, _why(r.stderr)
    return r.stdout, None


def execute_all(runs, env):
    """{Run: (글, 까닭)}. 같은 명령은 한 번만 돈다"""
    lanes = collections.defaultdict(list)
    for r in dict.fromkeys(runs):
        lanes[lane(r)].append(r)
    with concurrent.futures.ThreadPoolExecutor(LANES) as pool:
        done = pool.map(lambda rs: [(r, execute(r, env)) for r in rs], lanes.values())
        return {r: got for rows in done for r, got in rows}


def compare(rows):
    """rows = [(명령의 글, 값, 까닭)]. -> 다르거나 못 견준 것의 글들. 비면 모두 같다"""
    bad = [f'{c}: {why}' for c, _, why in rows if why]
    values = {}
    for c, v, _ in rows:
        if v is not None:      # 빈 자리가 있어도 나머지가 같은지는 본다
            values.setdefault(v, c)
    if len(values) > 1:
        bad.append('값이 다르다\n' + '\n'.join(f'    {c}\n      {v[:400]}' for v, c in values.items()))
    return bad


def label(run):
    return 'poe ' + shlex.join(run.command) + (f' < {os.path.basename(run.stdin)}' if run.stdin else '')


# ---- 시험 폴더 ----

def stage(spec, top):
    """e2e를 임시 폴더에 옮긴다. -> (아이템 폴더, 환경, 알릴 말)"""
    src = os.path.join(place.ROOT, spec['자리'])
    if not os.path.isdir(src):
        raise ToolError('not_set', f'시험 자료가 없다: {spec["자리"]}', '설계 4.6의 캐릭터, 아이템, 저장된 거래소 답을 그 폴더에 만든다')
    for d in ('var', 'settings'):
        shutil.copytree(os.path.join(src, d), os.path.join(top, d))
    mine = os.path.join(place.ROOT, 'helper', 'helper-autosave', 'characters', NOW + '.json')      # 시험을 돌리는 때의 내 캐릭터
    now_file, note, why = os.path.join(top, 'var', 'characters', NOW + '.json'), None, '받은 캐릭터가 없어'
    if os.path.exists(mine):
        with open(mine, encoding='utf-8') as f, open(os.path.join(top, 'settings', 'setting-내빌드.json'), encoding='utf-8') as g:
            me, lost = f.read(), sorted({s['skill'] for s in json.load(g)['rules']['scenes']})
        lost = [s for s in lost if s not in me]      # 시험 세팅은 굳혀 둔 것이라, 빌드를 바꾸면 거기 적힌 스킬이 없을 수 있다
        why = f'지금 빌드에 시험 세팅의 {", ".join(lost)}이 없어'
    if os.path.exists(mine) and not lost:
        shutil.copy(mine, now_file)
        own = setting.get('내빌드').tree      # 퀘스트로 받은 포인트는 캐릭터를 따라간다. 굳혀 둔 수로 세면 하나 더 받은 뒤부터 쓴 것이 더 많다고 나온다
        _settings(os.path.join(top, 'settings'), lambda s: s['tree'].update(passive_points=own.passive_points, set_points=own.set_points))
    else:
        stand = next(c for c in spec['캐릭터'] if c['이름'] != NOW)
        with open(os.path.join(top, 'var', stand['파일']), encoding='utf-8') as f:
            body = {**json.load(f), 'name': NOW}
        with open(now_file, 'w', encoding='utf-8') as f:
            json.dump(body, f, ensure_ascii=False)
        note = f"{why} {stand['이름']}을 지금으로 썼다"
    config = os.path.join(top, 'settings', 'config.json')
    if not os.path.exists(config):
        shutil.copy(os.path.join(place.ROOT, 'helper', 'helper-settings', 'config.json'), config)
    shutil.copytree(os.path.join(top, 'var'), os.path.join(top, 'var-clean'))      # 되풀이가 쓸 처음 모습
    env = {'POE_VAR': os.path.join(top, 'var'), 'POE_SETTINGS': os.path.join(top, 'settings'), 'POE_MARKET': 'saved', 'POE_SESSION': '시험'}
    return src, env, note


def _settings(folder, change):
    for n in os.listdir(folder):
        if n.startswith('setting-') and n.endswith('.json'):
            path = os.path.join(folder, n)
            with open(path, encoding='utf-8') as f:
                s = json.load(f)
            change(s)
            with open(path, 'w', encoding='utf-8') as f:
                json.dump(s, f, ensure_ascii=False)


def _rage(s):
    always = s['rules']['always']
    always['multiplierRage'] = 0 if always.get('multiplierRage') == 200 else 200


def _code():
    """새 코드와 표의 해시. 재는 사이에 코드가 바뀌면 앞과 뒤의 값을 견줄 수 없다"""
    h = hashlib.sha1()
    for p in sorted(glob.glob(os.path.join(place.ROOT, 'app', '**', '*'), recursive=True)):
        if p.endswith(('.py', '.lua', '.cpp', '.hpp', '.json')) and os.path.isfile(p) and not os.path.basename(p).startswith('setting-'):      # 유저세팅은 점검 중에도 다른 대화가 고친다. 여기서는 시험 폴더의 것만 쓴다
            s = os.stat(p)
            h.update(f'{p} {s.st_size} {s.st_mtime_ns}'.encode())
    return h.hexdigest()


def target_name(t):
    b = t['boss']
    return f'{b["name"]} {b["level"]}' + (' 저항 정함' if b['res'] else '')


# ---- 돌리기 ----

def run(only=(), characters=()) -> list[ToolStatus]:
    """묶음마다 한 줄. only나 characters로 좁힌 것은 합치는 기준이 못 된다"""
    try:
        bundles, spec = place.part('시험묶음'), place.part('시험')
        for n in only:
            if n not in bundles:
                raise ToolError('not_found', f'그런 묶음이 없다: {n}. 있는 것: {", ".join(bundles)}')
        people = [c['이름'] for c in spec['캐릭터']]
        for n in characters:
            if n not in people:
                raise ToolError('not_found', f'시험에 그런 캐릭터가 없다: {n}. 있는 것: {", ".join(people)}')
        with tempfile.TemporaryDirectory(prefix='poe-same-') as top:
            return _run({k: v for k, v in bundles.items() if not only or k in only}, spec, list(characters) or people, top, bool(only or characters))
    except ToolError as e:
        return [ToolStatus('값', False, f'시험을 못 돌렸다: {e.say}', e.fix)]


def _run(bundles, spec, people, top, partial):
    folder, env, note = stage(spec, top)
    skipped, code = 0, _code()
    left = dict.fromkeys(f'{who}은 {" ".join(shlex.split(r["명령"])[1:3])}에서 뺐다: {why}' for rows in bundles.values() for r in rows for who, why in r.get('빼는캐릭터', {}).items() if who in people)
    if is_copy():      # 떠 있는 데몬은 원래 폴더의 코드라 사본의 코드와 견줄 수 없다
        skipped = sum('--daemon' in r['명령'] for rows in bundles.values() for r in rows)
        bundles = {k: [r for r in rows if '--daemon' not in r['명령']] for k, rows in bundles.items()}
    items = {os.path.join(folder, x['파일']): x for x in spec['아이템']}
    about = lambda key, name, case: items.get(case.get('아이템'), {}).get(key, {}).get(name)
    plan = [(name, case, [(fill(r['명령'], case), (put(r['자리'], case), BLANK[name] if about('비어도되는묶음', name, case) else (), r.get('까닭자리'))) for r in rows if case.get('캐릭터') not in r.get('빼는캐릭터', {})]) for name, rows in bundles.items() for case in cases(name, rows, spec, folder, people)]
    prepare = []
    if '제작 길' in bundles:      # 제작은 저장된 옵션 점수만 읽고, 캐릭터를 안 적으면 '지금'의 것이다
        slots = dict.fromkeys(s for x in spec['아이템'] if '제작 길' in x['묶음'] for s in x['칸'])
        prepare = [fill(p, {'캐릭터': NOW, '칸': s}) for p in spec['준비'] for s in slots]
    bad, seen, count = collections.defaultdict(list), collections.defaultdict(list), collections.Counter()
    for name in BLANK:
        if name in bundles and all(about('비어도되는묶음', name, case) for n, case, _ in plan if n == name):
            bad[name].append('비어도 되는 아이템뿐이다. 답이 나오는 아이템이 하나는 있어야 이 묶음이 제 일을 한다')
    for t in spec['타겟']:
        at = target_name(t)
        _settings(env['POE_SETTINGS'], lambda s: s.update(boss=t['boss']))
        bad['제작 길'] += [f'[{at}] 준비 {label(r)}: {why}' for r, (_, why) in execute_all(prepare, env).items() if why]
        got = execute_all([r for _, _, rs in plan for r, _ in rs], env)
        again = _again(plan, prepare, items, about, env, top)
        for i, (name, _, rs) in enumerate(plan):
            rows = []
            for r, where in rs:
                for k, (text, why) in enumerate([got[r], *again.get(i, {}).get(r, [])]):
                    value, why = (None, why) if why else pick(where[0], text, *where[1:])
                    rows.append((label(r) + (f' ({k + 1}번째)' if k else ''), value, why and why + _reason(text)))
            bad[name] += [f'[{at}] {b}' for b in compare(rows)]
            count[name] += len(rows)
            seen[i].append(rows[0][1])
        if t is spec['타겟'][0]:
            _catch(bundles, plan, got, env, top, bad)
    for i, (name, _, rs) in enumerate(plan):
        if name in SETTLE and None not in seen[i] and len(set(seen[i])) < len(spec['타겟']):
            bad[name].append(f'타겟을 바꿔도 값이 그대로다: {label(rs[0][0])}')
    out = []
    for name, rows in bundles.items():
        bad[name] = list(dict.fromkeys(bad[name]))      # 명령 하나가 못 돌면 자료마다 같은 말이 나온다
        if not count[name]:
            bad[name].append('돌린 명령이 없다')
        line = '\n  '.join([f'{len(bad[name])}곳이 안 맞다', *bad[name]]) if bad[name] else f'명령 {len(rows)}가지로 {count[name]}번 잰 값이 모두 같다' if len(rows) > 1 else f'견줄 명령이 하나뿐이다({count[name]}번 돌림)'
        out.append(ToolStatus(f'값 · {name}', not bad[name], line, None))
    notes = [f'{now()[:16].replace("T", " ")}'] + ([f'사본이라 데몬에 묻는 명령 {skipped}가지는 안 돌렸다. 합친 뒤 {home()}에서 poe check 값'] if skipped else []) + (['일부만 돌렸다. 합치는 기준은 poe check 전체다'] if partial else [])
    notes += [*left, *([note] if note else [])]
    changed = _code() != code
    if changed:
        notes.append('재는 사이에 app/의 코드가 바뀌었다. 이 결과로 정하지 말고 다시 돌린다')
    return out + [ToolStatus('값', not changed and not any(bad.values()), ' · '.join(notes), None)]


def _again(plan, prepare, items, about, env, top):
    """목록에 '되풀이'가 적힌 것을 저장이 빈 새 폴더에서 그 수만큼 다시 잰다. 같은 폴더면 저장해 둔 답이 나와 갈리는 것을 못 본다.
    -> {plan의 번호: {Run: [답, …]}}"""
    out = collections.defaultdict(lambda: collections.defaultdict(list))
    most = {i: about('되풀이', name, case) or 1 for i, (name, case, _) in enumerate(plan)}
    def once(k):
        todo = [i for i, n in most.items() if k < n]
        var = os.path.join(top, f'var-again-{k}')
        shutil.copytree(os.path.join(top, 'var-clean'), var)
        fresh = {**env, 'POE_VAR': var}
        slots = {s for i in todo if plan[i][0] == '제작 길' for s in items[plan[i][1]['아이템']]['칸']}
        for p in prepare:
            if slots & set(p.command):
                execute(p, fresh)
        got = [(i, r, execute(r, fresh)) for i in todo for r, _ in plan[i][2]]
        shutil.rmtree(var)
        return got
    with concurrent.futures.ThreadPoolExecutor(LANES) as pool:
        for got in pool.map(once, range(1, max(most.values(), default=1))):
            for i, r, answer in got:
                out[i][r].append(answer)
    return out


def _catch(bundles, plan, got, env, top, bad):
    """시험이 제 일을 하나: 격노만 바꾼 세팅으로 한 명령을 돌리면 어긋나야 한다"""
    wrong = os.path.join(top, 'settings-rage')
    shutil.copytree(env['POE_SETTINGS'], wrong)
    _settings(wrong, _rage)
    for name in CAUGHT:
        first = next(((r, where) for n, _, rs in plan if n == name for r, where in rs if not got[r][1]), None)
        if name not in bundles or not first:
            continue      # 묶음이 통째로 안 돌았으면 위에서 이미 실패다
        r, where = first
        text, why = execute(r, {**env, 'POE_SETTINGS': wrong})
        if why or pick(where[0], text)[0] == pick(where[0], got[r][0])[0]:
            bad[name].append(f'격노를 바꿔도 어긋남을 못 잡는다: {label(r)}' + (f' ({why})' if why else ''))


def selftest():
    """견주는 법만 본다. -> 틀린 것"""
    bad = []
    if compare([('a', '1', None), ('b', '1', None)]) or not compare([('a', '1', None), ('b', '1.0000001', None)]) or not compare([('a', '1', None), ('b', None, '없음')]):
        bad.append('값 시험이 같고 다름을 못 가른다')
    if not shutil.which('jq'):      # 값 시험은 개발하는 컴퓨터에서만 돌린다
        return bad
    if pick('[.a, .wear]', '{"a": 1, "wear": null}') != ('[1,null]', None) or not pick('.a', '{"a": null}')[1] or not pick('.a', '{"a": {}}')[1]:
        bad.append('값 시험이 빈 값을 못 가른다')
    blank = ('.p', '.s')
    if pick('[.p, .s]', '{"p": [], "s": null, "why": "모자람"}', blank, '.why') != ('[[],null] 까닭 "모자람"', None) or not pick('[.p, .s]', '{"p": [1], "s": 1, "why": null}', blank, '.why')[1] \
            or not pick('[.p, .s]', '{"p": [], "s": null, "why": null}', blank, '.why')[1]:
        bad.append('값 시험이 비어도 되는 아이템을 못 가른다')
    r = fill('poe swap {캐릭터} {칸}=- --json < {아이템}', {'캐릭터': '내 빌드', '칸': '장갑', '아이템': '/x/a b.txt'})
    if r != Run(('swap', '내 빌드', '장갑=-', '--json'), '/x/a b.txt'):
        bad.append('값 시험이 명령을 잘못 채운다')
    return bad
