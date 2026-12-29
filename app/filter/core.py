"""filter의 함수. 상태는 filter/state.json(FilterState), 받은 판은 filter/ns/<판>/, 만든 것은 filter/built/에 있다."""
import dataclasses, hashlib, io, json, os, re, urllib.error, urllib.request, zipfile

from app import base, pc, setting
from app.base import ToolError, dto, locked
from app.contracts import BaseUniques, FilterState, ToolStatus
from app.filter import blocks

REPO = 'NeverSinkDev/NeverSink-Filter-for-PoE2'
NAME = 'poe2-helper-ns.filter'      # 게임 PC에는 이 이름만 쓴다. 다른 필터는 건드리지 않는다
WAIT_S = 10                         # 다른 프로세스가 만들고 까는 동안 기다리는 시간
FETCH = 'poe filter fetch <판>'


def _file():
    return base.var('filter', 'state.json')


def _built():
    return base.var('filter', 'built', NAME)


def _on_pc():
    """게임 PC에 깐 것과 같은 글을 남겨 두는 자리"""
    return base.var('filter', 'installed', NAME)


def _from_old(d):
    """옛 state.json(ns_tag …)을 새 모양으로. 다음에 쓸 때 새 모양으로 남는다"""
    rows = (d.get('tiers') or {}).get('rows') or []
    return FilterState(v=1, have=d.get('ns_tag'), latest=d.get('latest_tag'), checked_at=d.get('ns_checked_at'),
                       strictness=d.get('strictness') or '', stage=d.get('stage') or '',
                       built_md5=d.get('built_md5'), installed_md5=d.get('installed_md5'),
                       loaded=(d['loaded'].get('loaded') == NAME) if d.get('loaded') else None,
                       tiers={r['tier']: '켬' if r['state'] == '항상' else r['state'] for r in rows},
                       hidden={en: x['ko'] for en, x in (d.get('hidden') or {}).items()}, hide_pending=False)


def state() -> FilterState:
    if not os.path.exists(_file()):
        return FilterState(v=1, have=None, latest=None, checked_at=None, strictness='', stage='', built_md5=None, installed_md5=None,
                           loaded=None, tiers={}, hidden={}, hide_pending=False)
    with open(_file(), encoding='utf-8') as f:
        text = f.read()
    old = json.loads(text)
    return _from_old(old) if 'v' not in old else dto.load(FilterState, json.dumps({'hide_pending': False, **old}))      # hide_pending이 생기기 전에 적은 것도 읽는다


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
    tags = json.loads(_get(f'https://api.github.com/repos/{REPO}/tags', 'NeverSink 저장소가 없습니다'))
    with locked(_file(), WAIT_S):
        return _save(state(), latest=tags[0]['name'] if tags else None, checked_at=base.now())


def fetch(version: str) -> FilterState:
    if not re.fullmatch(r'\w[\w.-]*', version):
        raise ToolError('bad_input', f'판의 이름이 아닙니다: {version}. 1.0.3처럼 적습니다')
    data = _get(f'https://codeload.github.com/{REPO}/zip/refs/tags/{version}', f'NeverSink에 {version} 판이 없습니다')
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
    with locked(_file(), WAIT_S):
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
    for path in (_on_pc(), base.var('filter', NAME)):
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
    rule = setting.get('내빌드').pickup
    stage, strictness = stage or rule.stage, strictness or rule.strictness
    text, tiers = blocks.render(_raw(version, strictness), version, strictness, rule, stage, hidden, base.now(), _same_version(version))
    base.write(_built(), text)
    return _save(s, strictness=strictness, stage=stage, tiers=tiers, hidden=hidden, built_md5=hashlib.md5(text.encode('utf-8')).hexdigest(),
                 hide_pending=s.hide_pending if pending is None else pending)


def build(stage: str | None = None, strictness: str | None = None) -> FilterState:
    with locked(_file(), WAIT_S):
        s = state()
        return _build(s, s.hidden, stage, strictness)


def _all_cheap(found, below_chaos):
    """그 베이스에 나올 유니크의 값을 모두 알고, 모두 기준보다 싼가"""
    if found.chaos_ex is None or not found.rows:
        return False
    return all(ex is not None and ex < below_chaos * found.chaos_ex for _, ex, _ in found.rows)


def hide(found: BaseUniques) -> FilterState:
    """모두 싸면 숨기고 다시 만든다. 아니면 아무것도 안 바꾼다. 깔지는 않는다.
    뒤이어 저절로 깔리므로, 만들기만 하고 안 깐 것이 딸려 가지 않게 지금 깔린 판, 단계, 엄격함으로 만든다."""
    with locked(_file(), WAIT_S):
        s = state()
        if not s.have or not found.base_en or found.base_en in s.hidden or not _all_cheap(found, setting.get('내빌드').pickup.hide_unique_below_chaos):
            return s
        return _build(s, {**s.hidden, found.base_en: found.base}, **_installed(s), pending=True)


def unhide(base: str) -> FilterState:
    """base는 베이스의 한국어나 영어 이름"""
    with locked(_file(), WAIT_S):
        s = state()
        left = {en: ko for en, ko in s.hidden.items() if base not in (en, ko)}
        if len(left) == len(s.hidden):
            raise ToolError('not_found', f'숨긴 베이스가 아닙니다: {base}. 숨긴 것: {", ".join(s.hidden.values()) or "없음"}')
        return _build(s, left, **_installed(s), pending=True)


def install() -> FilterState:
    with locked(_file(), WAIT_S):
        s = state()
        if not s.built_md5 or not os.path.exists(_built()):
            raise ToolError('not_set', '만든 필터가 없습니다', 'poe filter build')
        with open(_built(), 'rb') as f:
            data = f.read()
        if not pc.put_filter(NAME, data.decode('utf-8')):
            raise ToolError('outside', '게임 PC에 필터를 깔지 못했습니다', 'poe pc status')
        base.write(_on_pc(), data.decode('utf-8'))
        return _save(s, installed_md5=hashlib.md5(data).hexdigest(), loaded=None, hide_pending=False)


def check_loaded() -> FilterState:
    now = pc.status()
    if not now.reachable:
        raise ToolError('outside', '게임 PC에 닿지 못했습니다', 'poe pc status')
    with locked(_file(), WAIT_S):
        return _save(state(), loaded=None if now.filter_loaded is None else now.filter_loaded == NAME)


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
