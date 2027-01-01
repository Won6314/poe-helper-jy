"""filter의 함수. 상태는 filter/state.json(FilterState), 정책·예외 설정은 app/filter/config.json, 사용자 추가/해제는 filter/hides.json(HideRule), 받은 판은 filter/ns/<판>/, 만든 것은 filter/built/에 있다."""
import collections, dataclasses, hashlib, io, json, os, re, urllib.error, urllib.request, zipfile

from app import base, gamedata, ninja, pc, setting
from app.base import ToolError, dto, locked
from app.contracts import FilterState, HideList, HideRow, HideRule, ToolStatus
from app.filter import blocks

FETCH = 'poe filter fetch <판>'
CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'config.json')


def _cfg():
    """설정 JSON을 매번 새로 읽는다. 코드 수정·데몬 재시작 없이 즉시 반영된다."""
    with open(CONFIG_PATH, encoding='utf-8') as f:
        return json.load(f)


def _name():
    return _cfg()['name']


def _wait():
    return _cfg()['wait_s']


def _file():
    return base.var('filter', 'state.json')


def _built():
    return base.var('filter', 'built', _name())


def _on_pc():
    """게임 PC에 깐 것과 같은 글을 남겨 두는 자리"""
    return base.var('filter', 'installed', _name())


def _from_old(d):
    """옛 state.json(ns_tag …)을 새 모양으로. 다음에 쓸 때 새 모양으로 남는다"""
    rows = (d.get('tiers') or {}).get('rows') or []
    return FilterState(v=1, have=d.get('ns_tag'), latest=d.get('latest_tag'), checked_at=d.get('ns_checked_at'),
                       strictness=d.get('strictness') or '', stage=d.get('stage') or '',
                       built_md5=d.get('built_md5'), installed_md5=d.get('installed_md5'),
                       loaded=(d['loaded'].get('loaded') == _name()) if d.get('loaded') else None,
                       tiers={r['tier']: '켬' if r['state'] == '항상' else r['state'] for r in rows},
                       hidden={en: x['ko'] for en, x in (d.get('hidden') or {}).items()}, hide_pending=False)


def state() -> FilterState:
    if not os.path.exists(_file()):
        return FilterState(v=1, have=None, latest=None, checked_at=None, strictness='', stage='', built_md5=None, installed_md5=None,
                           loaded=None, tiers={}, hidden={}, hide_pending=False)
    with open(_file(), encoding='utf-8') as f:
        text = f.read()
    old = json.loads(text)
    return _from_old(old) if 'v' not in old else dto.load(FilterState, json.dumps({'hide_pending': False, **old}))


def _save(s, **new):
    s = dataclasses.replace(s, **new)
    base.write(_file(), dto.dump(s))
    return s


def _get(url, missing):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'poe2-helper'}), timeout=60) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise ToolError('not_found', missing, 'poe filter news')
        raise ToolError('outside', f'GitHub이 거절했습니다({e.code})')
    except OSError as e:
        raise ToolError('outside', f'GitHub에 닿지 못했습니다({e})')


def news() -> FilterState:
    """새 판이 있는지 보기만 한다. 받지도 깔지도 않는다"""
    tags = json.loads(_get(f'https://api.github.com/repos/{_cfg()["repo"]}/tags', 'NeverSink 저장소가 없습니다'))
    with locked(_file(), _wait()):
        return _save(state(), latest=tags[0]['name'] if tags else None, checked_at=base.now())


def fetch(version: str) -> FilterState:
    if not re.fullmatch(r'\w[\w.-]*', version):
        raise ToolError('bad_input', f'판의 이름이 아닙니다: {version}. 1.0.3처럼 적습니다')
    data = _get(f'https://codeload.github.com/{_cfg()["repo"]}/zip/refs/tags/{version}', f'NeverSink에 {version} 판이 없습니다')
    files = {}
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for n in z.namelist():
                m = re.search(r"NeverSink's filter 2 - (\d-[A-Z-]+)\.filter$", n)
                if m and '/(STYLE)' not in n:
                    files[m.group(1)] = z.read(n).decode('utf-8')
    except (zipfile.BadZipFile, UnicodeDecodeError) as e:
        raise ToolError('outside', f'받은 {version} 판을 읽지 못했습니다({e})')
    if not files:
        raise ToolError('outside', f'받은 {version} 판에 필터 파일이 없습니다')
    with locked(_file(), _wait()):
        for name, text in files.items():
            base.write(base.var('filter', 'ns', version, name + '.filter'), text)
        return _save(state(), have=version)


def _raw(version, strictness):
    path = base.var('filter', 'ns', version, strictness + '.filter')
    have = sorted(f[:-7] for f in os.listdir(os.path.dirname(path)) if f.endswith('.filter')) if os.path.isdir(os.path.dirname(path)) else []
    if not have:
        raise ToolError('not_set', f'NeverSink {version} 판이 없습니다', FETCH)
    if strictness not in have:
        raise ToolError('bad_input', f'모르는 엄격함: {strictness}. 쓸 수 있는 것: {", ".join(have)}')
    with open(path, 'rb') as f:
        return f.read()


def _same_version(version):
    """그 판의 모든 단계의 글을 이은 것"""
    folder = base.var('filter', 'ns', version)
    out = []
    for name in sorted(os.listdir(folder)):
        if name.endswith(".filter"):
            with open(os.path.join(folder, name), encoding="utf-8") as f:
                out.append(f.read())
    return "\n".join(out)


def _installed(s):
    """게임 PC에 깔린 것의 {version, strictness, stage}. 깐 적이 없거나 그 글이 없으면 {}(유저세팅대로 만든다). 뒤의 자리는 옛 툴이 깐 것"""
    for path in (_on_pc(), base.var('filter', _name())):
        if os.path.exists(path):
            with open(path, 'rb') as f:
                data = f.read()
            if hashlib.md5(data).hexdigest() == s.installed_md5:
                _, version, strictness, stage = blocks.made_with(data.decode('utf-8'))
                return {'version': version, 'strictness': strictness, 'stage': stage}
    return {}


def _build(s, hidden, stage=None, strictness=None, version=None, pending=None):
    """잠근 채로 부른다. 만들지 못하면 파일도 목록도 그대로다"""
    version = version or s.have
    if not version:
        raise ToolError('not_set', '받은 NeverSink 판이 없습니다', FETCH)
    rule = setting.get(base.config().default_setting).pickup
    stage, strictness = stage or rule.stage, strictness or rule.strictness
    text, tiers = blocks.render(_raw(version, strictness), version, strictness, rule, stage, hidden, base.now(), _same_version(version))
    base.write(_built(), text)
    return _save(s, strictness=strictness, stage=stage, tiers=tiers, hidden=hidden, built_md5=hashlib.md5(text.encode('utf-8')).hexdigest(),
                 hide_pending=s.hide_pending if pending is None else pending)


def build(stage: str | None = None, strictness: str | None = None) -> FilterState:
    with locked(_file(), _wait()):
        s = state()
        return _build(s, s.hidden, stage, strictness)


def _rule():
    try:
        with open(base.var('filter', 'hides.json'), encoding='utf-8') as f:
            old = json.loads(f.read())
        return dto.load(HideRule, json.dumps({'force': [], **old}))
    except FileNotFoundError:
        return HideRule(v=1, on=False, keep=(), force=())


def _save_rule(rule):
    base.write(base.var('filter', 'hides.json'), dto.dump(rule))


def _ko(base_en, names):
    """베이스의 한국어 이름. 그 베이스의 유니크에서 읽는다. 모르면 게임 자료에서, 그래도 모르면 영어 그대로"""
    for n in names:
        try:
            item = gamedata.unique(n)
        except ToolError:
            continue
        if item.base_en == base_en and item.base:
            return item.base
    try:
        item = gamedata.read_lines(base_en, [])
        if item.base_en == base_en and item.base:
            return item.base
    except ToolError:
        pass
    return base_en


def _real(base_en):
    """게임 자료에 글자까지 같은 이름의 베이스가 있나"""
    try:
        return gamedata.read_lines(base_en, []).base_en == base_en
    except ToolError:
        return False


def _resolve_base(name: str, s: FilterState) -> tuple[str, str]:
    """한국어나 영어 베이스 이름 -> (base_en, base_ko). 없으면 not_found"""
    for en, ko in s.hidden.items():
        if name in (en, ko):
            return en, ko
    try:
        item = gamedata.read_lines(name, [])
        if item.base_en:
            return item.base_en, item.base or item.base_en
    except ToolError:
        pass
    if s.have:
        for r in hides().rows:
            if name in (r.base_en, r.base):
                return r.base_en, r.base
    raise ToolError('not_found', f'알 수 없는 베이스입니다: {name}', 'poe filter hide')


def _look(base_en, rows, below_ex, keep, known, ko, force=(), cfg=None):
    """-> HideRow. rows = 닌자에 이 베이스로 나온 줄들, below_ex = 기준(모르면 None), known = 필터에 적어도 되는 베이스들, ko = 유니크의 영어 이름 → 한국어"""
    cfg = cfg or _cfg()
    room, enough, good_rolls, cheap_options = cfg['room'], cfg['enough'], cfg['good_rolls'], cfg['cheap_options']
    try:
        names = {u.en: u.ko for u in gamedata.uniques(base_en)}
    except ToolError:
        names = {'': '이 베이스의 유니크 목록'}
    priced = {r.name: r for r in rows}
    for n in priced.keys() - names.keys():
        names[n] = ko.get(n, n)
    got = sorted(((x, priced.get(n)) for n, x in names.items()), key=lambda x: -x[1].ex if x[1] else float('-inf'))
    prices = [p for _, p in got if p]
    swings = tuple((x, good_rolls[p.name]) for x, p in got if p and p.name in good_rolls)
    top = max((p.ex for p in prices), default=0)
    why = ('필터가 모르는 베이스' if base_en not in known else
           None if base_en in force else
           '되살림' if base_en in keep else
           '값을 모름' if below_ex is None else '비쌈' if top >= below_ex else
           '값을 모름' if len(prices) < len(got) or not got else
           '매물이 적음' if min(p.listings for p in prices) < enough else
           '옵션마다 값이 다름' if any(p.options > 1 and p.name not in cheap_options for p in prices) else
           '여유가 모자람' if top * room >= below_ex else
           '굴림이 값을 가름' if swings else None)
    return HideRow(base=_ko(base_en, names), base_en=base_en, why=why, uniques=tuple(got), swings=swings)


def _list(table, s, only=None):
    """only를 주면 그 베이스 하나만"""
    version = _installed(s).get('version') or s.have
    if not version:
        raise ToolError('not_set', '받은 NeverSink 판이 없습니다', FETCH)
    cfg = _cfg()
    below, rule, at = setting.get(base.config().default_setting).pickup.hide_unique_below_chaos, _rule(), collections.defaultdict(list)
    for r in table.rows:
        at[r.base].append(r)
    ko = {u.en: u.ko for u in gamedata.names('Unique')}      # gamedata.name은 이름이 같은 재료를 먼저 준다(Temporalis)
    known, below_ex = blocks.bases(_same_version(version)), below * table.chaos_ex if table.chaos_ex else None
    # NeverSink가 빠뜨린 베이스(행진 철퇴)는 거래소에 매물이 있고 게임 자료에도 있으면 쓴다. 틀린 이름이 하나라도 있으면 게임이 필터를 안 읽는다
    known |= {b for b in (*at, *rule.force) if b not in known and _real(b)}
    # 룬벼림한 베이스는 땅에 떨어지지 않고, 필터는 ==로 견주므로 보통 베이스를 숨겨도 걸리지 않는다
    want = [only] if only else sorted({b for b in at if not re.match('Rune(mastered|forged) ', b)} | s.hidden.keys() | set(rule.force))
    return HideList(at=table.at, below_ex=below_ex, room=cfg['room'], on=rule.on, rows=tuple(_look(b, at[b], below_ex, rule.keep, known, ko, rule.force, cfg) for b in want))


def hides(base_en: str | None = None) -> HideList:
    """닌자 시세로 보아 숨길 베이스와 남길 베이스. 보기만 한다. 영어 베이스를 주면 그것만"""
    return _list(ninja.unique_prices(), state(), base_en)


def hide(base_en: str, force: bool = False) -> FilterState:
    """force=False: 닌자 시세로 보아 싸면 숨기고 다시 만든다(데몬용). force=True: 한국어나 영어 베이스를 hides.json(force)에 추가해 시세와 무관하게 바로 숨기고 빌드한다(CLI용)."""
    if force:
        with locked(_file(), _wait()):
            s, rule = state(), _rule()
            version = _installed(s).get('version') or s.have
            if not version:
                raise ToolError('not_set', '받은 NeverSink 판이 없습니다', FETCH)
            en, ko = _resolve_base(base_en, s)
            known = blocks.bases(_same_version(version))
            if en not in known and not _real(en):
                raise ToolError('bad_input', f'필터가 모르는 베이스입니다: {en}')
            keep = tuple(x for x in rule.keep if x != en)
            forced = tuple(sorted({*rule.force, en}))
            _save_rule(dataclasses.replace(rule, keep=keep, force=forced))
            return _build(s, {**s.hidden, en: ko}, **_installed(s), pending=True)
    table = ninja.unique_prices()
    with locked(_file(), _wait()):
        s = state()
        if not s.have or base_en in s.hidden or (row := _list(table, s, base_en).rows[0]).why:
            return s
        return _build(s, {**s.hidden, base_en: row.base}, **_installed(s), pending=True)


def hide_all(on: bool = False) -> FilterState:
    """숨길 목록을 닌자 시세에 맞춘다: 싼 베이스는 모두 숨기고, 숨겼던 것이라도 이제 아니면 다시 보인다. 만들기만 하고 깔지 않는다.
    사용자가 켠(on) 적이 없으면 아무것도 안 바꾼다."""
    if not state().have or not (on or _rule().on):
        return state()
    table = ninja.unique_prices()
    with locked(_file(), _wait()):
        s, rule = state(), _rule()
        if table.chaos_ex:                 # 카오스의 시세를 모르면 기준도 모른다. 있던 목록을 둔다
            want = {r.base_en: r.base for r in _list(table, s).rows if r.why is None}
            if want != s.hidden:
                s = _build(s, want, **_installed(s), pending=True)
        if not rule.on:
            _save_rule(dataclasses.replace(rule, on=True))
        return s


def unhide(base: str) -> FilterState:
    """base는 베이스의 한국어나 영어 이름. 다시 숨기지 않게 적어 두고 force에서도 뺀다. 아직 안 숨긴 베이스도 미리 적을 수 있다"""
    s0 = state()
    en, _ = _resolve_base(base, s0)
    with locked(_file(), _wait()):
        s, rule = state(), _rule()
        forced = tuple(x for x in rule.force if x != en)
        _save_rule(dataclasses.replace(rule, keep=tuple(sorted({*rule.keep, en})), force=forced))
        left = {k: ko for k, ko in s.hidden.items() if k != en}
        return s if left == s.hidden else _build(s, left, **_installed(s), pending=True)


def install() -> FilterState:
    with locked(_file(), _wait()):
        s = state()
        if not s.built_md5 or not os.path.exists(_built()):
            raise ToolError('not_set', '만든 필터가 없습니다', 'poe filter build')
        with open(_built(), 'rb') as f:
            data = f.read()
        if not pc.put_filter(_name(), data.decode('utf-8')):
            raise ToolError('outside', '게임 PC에 필터를 깔지 못했습니다', 'poe pc status')
        base.write(_on_pc(), data.decode('utf-8'))
        return _save(s, installed_md5=hashlib.md5(data).hexdigest(), loaded=None, hide_pending=False)


def check_loaded() -> FilterState:
    now = pc.status()
    if not now.reachable:
        raise ToolError('outside', '게임 PC에 닿지 못했습니다', 'poe pc status')
    with locked(_file(), _wait()):
        return _save(state(), loaded=None if now.filter_loaded is None else now.filter_loaded == _name())


def health() -> ToolStatus:
    s = state()
    if not s.have:
        return ToolStatus('filter', False, '받은 NeverSink 판이 없음', FETCH)
    if not s.built_md5:
        return ToolStatus('filter', False, f'NeverSink {s.have}, 만든 필터가 없음', 'poe filter build')
    line = f'NeverSink {s.have} {s.strictness}, 단계 {s.stage}, 숨긴 고유 {len(s.hidden)}' + (f', 새 판 {s.latest}' if s.latest and s.latest != s.have else '')
    if s.built_md5 != s.installed_md5:
        return ToolStatus('filter', False, line + ', 만든 것이 아직 안 깔림', 'poe filter install')
    return ToolStatus('filter', True, line, None)
