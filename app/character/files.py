"""캐릭터 파일을 두고 꺼내고 받는다. 파일 하나가 빌드 하나다."""
import concurrent.futures, dataclasses, datetime, hashlib, json, os, re, time, urllib.parse

from app import base, engine, gamedata
from app import setting as settings
from app.base import ToolError, dto
from app.contracts import BuildSheet, CharacterFile, EngineChange, Item, Slot, TreeSpec

from . import pobfile

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'config.json'), encoding='utf-8') as _f:
    _CC = json.load(_f)

NOW, PREV = '지금', '지금.prev'
FRESH_SEC = _CC['fresh_sec']
KEEP_DAYS = dict(_CC['keep_days'])
COUNTED = '닌자가 센 친화 장비: '
QUEST_SKIP = tuple(_CC['quest_skip'])


def path(name):
    if not re.fullmatch(r"[\w가-힣 .,:%@>'()+\-]{1,120}", name) or name.startswith('.') or name == 'weights' or len(name.encode()) > 240:
        raise ToolError('bad_input', f'캐릭터 파일 이름으로 쓸 수 없다: {name}. 한글, 영어, 숫자, 빈칸과 .+-로 짧게 적는다')
    return base.var('characters', name + '.json')


def names() -> list[str]:
    d = base.var('characters')
    found = [f[:-5] for f in os.listdir(d) if f.endswith('.json')] if os.path.isdir(d) else []
    return sorted((n for n in found if n not in ('weights', PREV)), key=lambda n: (n != NOW, n))


def exists(name):
    return bool(name) and os.path.exists(path(name))


def get(name: str = NOW) -> CharacterFile:
    try:
        with open(path(name), encoding='utf-8') as f:
            return dto.load(CharacterFile, f.read())
    except FileNotFoundError:
        pass
    if name == NOW:
        raise ToolError('not_found', '지금 캐릭터를 아직 안 받았다', fix='poe refresh')
    near = sorted(names(), key=lambda n: -len(set(n) & set(name)))[:3]
    raise ToolError('not_found', f"'{name}'이라는 캐릭터 파일이 없다. 비슷한 것: {', '.join(near) or '없음'}", fix='poe list')


def write(f):
    base.write(path(f.name), dto.dump(f))
    return f


def used(name):
    """안 쓴 날을 세는 시각만 지금으로 바꾼다"""
    try:
        os.utime(path(name))
    except FileNotFoundError:
        pass


def new_file(name, made_by, xml, *, parent=None, changes=(), carried=(), buy=(), keep='named', use=None):
    use = use or base.config().default_setting
    level, cls = pobfile.head(xml)
    row = gamedata.name(cls) if cls else None
    return CharacterFile(v=1, name=name, made_at=base.now(), made_by=made_by, parent=parent and parent.name, parent_at=parent and parent.made_at,
                         changes=tuple(changes), carried=tuple(carried), buy=tuple(buy), keep=keep, setting=use, level=level, char_class=row.ko if row else cls, xml=xml)


def free_name(name, overwrite=()):
    """이 이름으로 새 파일을 만들어도 되나. 이름을 붙여 남긴 것은 덮지 않는다"""
    if name in (NOW, PREV):
        raise ToolError('bad_input', f"'{name}'은 게임에서 받은 캐릭터의 자리다. 다른 이름을 준다")
    if exists(name) and (f := get(name)).keep == 'named' and f.made_by not in overwrite:
        raise ToolError('bad_input', f"'{name}'이 이미 있다. 다른 이름을 주거나 poe remove로 지운다")
    return name


def worn(name: str, slot: Slot) -> Item | None:
    raw = pobfile.gear(get(name).xml).get(pobfile.pob_slots(slot)[0])
    return gamedata.read_pob(raw) if raw else None


def keep(name: str, new: str) -> CharacterFile:
    f = get(name)
    free_name(new)
    return write(dataclasses.replace(f, name=new, keep='named'))


def remove(name: str) -> None:
    get(name)
    os.remove(path(name))


def clean() -> int:
    files = [(n, os.path.getmtime(path(n)), get(n)) for n in names()]
    parents = {f.parent for _, _, f in files}
    old = [n for n, t, f in files if n != NOW and n not in parents and time.time() - t > KEEP_DAYS.get(f.keep, 10 ** 6) * 86400]
    for n in old:
        os.remove(path(n))
    return len(old)


def code(name: str) -> str:
    return pobfile.encode(get(name).xml)


def use_setting(name: str, setting: str) -> CharacterFile:
    if setting not in settings.names():
        raise ToolError('not_found', f"'{setting}'라는 유저세팅이 없다. 있는 것: {', '.join(settings.names())}")
    with base.locked(path(name)):
        return write(dataclasses.replace(get(name), setting=setting))


def wait_until():
    """계정에서 받는 한도에 걸려 기다리는 때. 아니면 None. 어느 캐릭터를 받든 한도는 하나다"""
    try:
        with open(base.shared('account-wait.txt'), encoding='utf-8') as f:
            until = f.read().strip()
    except FileNotFoundError:
        return None
    return until if until > base.now() else None


def _receive(who, was):
    """계정에서 받는다. 한도에 걸렸으면 풀릴 때까지 묻지 않는다 -> ReceivedBuild | None(앞의 것을 쓴다)"""
    from app import account
    until = wait_until()
    if not until:
        try:
            return account.character(who)
        except ToolError as e:
            if not e.until or e.code not in ('outside', 'blocked'):
                raise
            until = e.until
            base.write(base.shared('account-wait.txt'), until)
    if was:
        return None
    raise ToolError('blocked', '계정에서 캐릭터를 받는 한도에 걸렸고 앞에 받은 것도 없다', until=until)


def _keep_quests(f, was):
    """고르는 퀘스트 보상이 새로 받은 쪽에서 비었으면 앞의 것을 잇는다. 받은 쪽에 있으면 그것이 맞다"""
    empty = [q.name for q in engine.sheet(f).quests if q.now == 'None']
    old = {q.name: q.now for q in engine.sheet(was).quests} if empty else {}
    picks = [_engine('quest', quest=(n, old[n])) for n in empty if old.get(n, 'None') != 'None']
    return dataclasses.replace(f, xml=engine.edit(f, picks).xml) if picks else f


def refresh(why: str, character: str | None = None, force: bool = False) -> CharacterFile:
    mine = base.config().character
    who = character or mine
    if not who:
        raise ToolError('not_set', '내 캐릭터 이름이 기계 설정에 없다', fix='helper-settings/config.json의 character를 채운다')
    name = NOW if who == mine else who
    with base.locked(path(name), wait_s=0):
        was = get(name) if exists(name) else None
        if was and was.made_by != 'account':
            if name != NOW:
                raise ToolError('bad_input', f"'{name}'은 다른 길로 만든 파일의 이름이다. poe save로 옮기고 다시 받는다")
        elif was and not force and time.time() - datetime.datetime.fromisoformat(was.made_at).timestamp() < FRESH_SEC:
            return was
        got = _receive(who, was)
        if not got:
            return was
        f = dataclasses.replace(new_file(name, 'account', got.xml, use=was.setting if was else base.config().default_setting), made_at=got.taken_at)
        f = _keep_quests(f, was) if was else f
        from .table import changes      # table이 이 파일을 부른다
        moved = bool(was and changes(was, f))      # 글의 차례만 다른 것은 바뀐 것이 아니다
        if name == NOW and moved:
            write(dataclasses.replace(was, name=PREV))
        base.log('character', 'refresh', why=why, name=name, changed=moved or not was)
        return write(f)


def open_(name: str, source: str) -> CharacterFile:
    free_name(name)
    text = source.strip()
    m = re.search(r'poe\.ninja/\S*?/(?:character/([^/?#]+)|profile/([^/?#]+)/(?:[^/?#]+/)?character)/([^/?#\s]+)', text)
    if m:
        from app import ninja
        got = ninja.character(urllib.parse.unquote(m[1] or m[2]), urllib.parse.unquote(m[3]))
        return write(new_file(name, 'ninja', got.xml))
    if m := re.fullmatch(r'(?:https?://)?poe\.ninja/poe2/pob/(?:raw/)?(\w+)/?', text):
        from app import ninja
        text = ninja.shared_pob(m[1])
    if re.match(r'https?://', text):
        raise ToolError('bad_input', '읽을 수 있는 주소는 poe.ninja의 캐릭터 주소와 공유 주소(poe.ninja/poe2/pob/…)뿐이다. 아니면 PoB 코드나 PoB 빌드 글을 준다')
    return write(new_file(name, 'code', pobfile.decode(text)))


def open_people(which: str, n: int) -> tuple[list[tuple[CharacterFile, str]], dict[str, str]]:
    """닌자의 사람 목록 "n7"의 앞 n명이나 한 사람 "n7.2"를 연다. 이미 연 사람은 다시 안 받는다 -> ([(파일, 캐릭터 이름)], {못 연 사람: 까닭})"""
    from app import ninja
    of, _, one = which.partition('.')
    rows = list(enumerate(ninja.people_list(of).rows, 1))
    if one and not any(i == int(one) for i, _ in rows):
        raise ToolError('bad_input', f'{of}에는 {len(rows)}명이 있다: {which}')
    rows = [(f'{of}.{i}', r) for i, r in (rows[:n] if not one else rows[int(one) - 1:int(one)])]
    lack = [r for name, r in rows if not exists(name)]
    got, failed = ninja.characters(lack) if lack else ([], {})
    by = {(g.account, g.name): g for g in got}
    for name, r in rows:
        if g := by.get((r.account, r.name)):
            counted = ', '.join(f'{k} {v}' for k, v in (g.affinity_items or {}).items() if v)
            write(dataclasses.replace(new_file(name, 'ninja', g.xml, keep='people', carried=(COUNTED + counted,) if counted else ()), made_at=g.taken_at))
    return [(get(name), r.name) for name, r in rows if exists(name)], failed


def sheet(name: str) -> BuildSheet:
    return engine.sheet(get(name))


def save_tree(name: str, parent: str, tree: TreeSpec, assumed: tuple[str, ...] = ()) -> CharacterFile:
    p = get(parent)
    free_name(name, overwrite=('tree',))
    got = engine.edit(p, [_engine('tree', tree=tree)])
    return write(new_file(name, 'tree', got.xml, parent=p, carried=assumed, use=p.setting))


def _engine(kind, **kw):
    empty = dict(slots=(), raw=None, carry=False, fit_sockets=None, fit_runes=(), corrupted=False, skill=None, gem_from=None, gem_to=None, gem_level=None,
                 gem_quality=None, node=None, node_set=0, node_pick=None, node_off=False, quest=None, tree=None)
    return EngineChange(kind=kind, **{**empty, **kw})


# ---- 고르는 퀘스트 보상 ----

def _off(want, got):
    """파일에 적힌 능력치와 다른 것 {이름: (파일, 잰 값)}"""
    return {k: (want[k], v) for k, v in got.items() if k in want and k not in QUEST_SKIP and abs(want[k] - v) > max(1, abs(want[k]) * 0.003)}


def quests(name: str, picks: dict[str, str] | None = None) -> tuple[CharacterFile, dict[str, tuple[float, float]]]:
    f = get(name)
    have = engine.sheet(f)
    want = pobfile.stats(f.xml)
    pick = lambda g, q, o: dataclasses.replace(g, xml=engine.edit(g, [_engine('quest', quest=(q, o))]).xml)
    if picks:
        rows = {q.name: q for q in have.quests}
        for q, o in picks.items():
            if q not in rows:
                raise ToolError('bad_input', f"그런 퀘스트 보상이 없다: {q}. 있는 것: {', '.join(rows)}")
            if o not in (*rows[q].options, 'None'):
                raise ToolError('bad_input', f"{q}에서 고를 수 있는 것: {' | '.join(rows[q].options)} | None")
            f = pick(f, q, o)
    elif want:
        score = lambda s: sum(abs(a - b) / max(1, abs(a)) for a, b in _off(want, s.stats).values())
        chosen, best = {q.name: q.now for q in have.quests}, score(have)
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            while best > 0:      # 어긋남이 가장 많이 줄어드는 선택을 하나씩 고른다
                tries = [(q.name, o) for q in have.quests for o in (*q.options, 'None') if o != chosen[q.name]]
                got = list(pool.map(lambda t: (lambda g: (score(engine.sheet(g)), g))(pick(f, *t)), tries))
                i = min(range(len(got)), key=lambda i: got[i][0], default=None)
                if i is None or got[i][0] > best - 0.002:
                    break
                (best, f), (q, o) = got[i], tries[i]
                chosen[q] = o
    with base.locked(path(name)):
        write(f)
    return f, _off(want, engine.sheet(f).stats)


def short_hash(text):
    return hashlib.sha1(text.encode()).hexdigest()[:12]
