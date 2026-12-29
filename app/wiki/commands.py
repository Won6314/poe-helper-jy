"""poe wiki …"""
from dataclasses import replace

from app import wiki
from app.base.cmd import Cmd
from app.contracts import WikiFact
from app.wiki import book, core

SIDE = {'게임': True, '내빌드': False, None: None}


def _num(v):
    return f'{v:,.10g}' if isinstance(v, (int, float)) else v


# ── 글로 ──
def tree_text(topics):
    depth = {None: -1}
    for t in topics:
        depth[t.title] = depth[t.under] + 1
    return '\n'.join('  ' * depth[t.title] + t.title + (f' ({len(t.facts)})' if t.facts else '') for t in topics)


def show_text(t):
    """참조는 지금 값으로 바꿔 보이고, 자리와 하위 주제와 이것을 쓰는 곳을 붙인다"""
    w = core.read()
    out = [' › '.join(w.path(t.title)), w.plain(t.text) or '(설명 없음)']
    for f in t.facts:
        v = w.value(t.title, f.name)
        line = f'- {f.name}: ' + (_num(v) + (f.unit or '') if isinstance(v, (int, float)) else w.plain(f.value))
        out.append(line + (f'  [계산: {f.expr}]' if f.expr else f'  [{f.state}: {f.src}]'))
        if f.note:
            out.append('    ' + w.plain(f.note))
    kids = w.kids(t.title)
    if kids:
        out.append('하위: ' + ', '.join(k['title'] for k in kids))
    used = sorted({f'{o["title"]} › {at}' for o in w.nodes if o['title'] != t.title for to, _, at, _ in w.refs(o) if to == t.title})
    if used:
        out.append('여기를 쓰는 곳: ' + ', '.join(used))
    return '\n'.join(out)


def find_text(topics):
    """주제마다 한 줄, 걸린 항목은 그 아래에. 항목이 없으면 제목이나 설명에서 걸린 것이다"""
    w = core.read()
    return '\n'.join(x for t in topics for x in (' › '.join(w.path(t.title)), *('  # ' + f.name for f in t.facts))) or '없음'


def saved_text(topics):
    """어느 쪽에 적었는지. 게임 쪽 글이 내 쪽을 가리키면 알린다"""
    w, out = core.read(), []
    outward = w.outward()
    for t in topics:
        n, names = w.node(t.title), {f.name for f in t.facts}
        mine = [f['name'] for f in n['facts'] if f['name'] in names and f.get('_my')] or (['설명'] if n.get('_sum') and not names else [])
        out.append(f'저장함 · {t.title} · ' + ('내 빌드' if n.get('_my') else '게임 주제 안의 내 빌드 쪽: ' + ', '.join(mine) if mine else '게임'))
        for title, at, to, k in outward:
            if title == t.title and (at in names or not names) or to == t.title and (k in names or not names):
                out.append(f'알림: 게임 쪽 글이 내 빌드 쪽을 가리킨다. 내 빌드 파일이 없는 사람에게는 이름만 보인다: {title} › {at} → [[{to}{"#" + k if k else ""}]]')
    return '\n'.join(out)


def check_text(found):
    return '\n'.join(found) or f'문제 없음 (주제 {len(core.read().nodes)}개)'


# ── 하기. 고친 뒤에는 고친 항목만 담아 준다 ──
def _only(t, names=()):
    return [replace(t, facts=tuple(f for f in t.facts if f.name in names))]


def _add(a):
    return [wiki.add(t, a.under, a.sum or '', a.game, a.before) for t in a.titles]


def _sum(a):
    with core.edit() as w:
        w.describe(a.title, a.text, a.game)
    return _only(core.topic(w, a.title))


def _set(a):
    if (a.value is None) == (a.expr is None):
        raise book.bad('--value와 --expr 가운데 하나만 준다')
    if a.value is not None and not (a.state and a.src):
        raise book.bad(f'값에는 --state({"|".join(book.STATES)})와 --src(출처)가 있어야 한다')
    fact = WikiFact(name=a.name, value=a.value or '', unit=a.unit, state=a.state or '계산', src=a.src or a.expr or '', note=a.note, expr=a.expr)
    return _only(wiki.put_fact(a.title, fact, a.game), [a.name])


def _move(a):
    game = SIDE[a.to]
    if not a.sum:
        return _only(wiki.move(a.title, tuple(a.names), a.under, game, a.before), a.names)
    if game is None or a.under is not None or a.before:
        raise book.bad('설명(--sum)은 --to 내빌드|게임 으로만 옮긴다')
    with core.edit(game) as w:
        w.move_facts(a.title, a.names, True, game)
    return _only(core.topic(w, a.title), a.names)


# ── 인자 ──
def _none(p):
    pass


def _title(p):
    p.add_argument('title', help='주제의 제목')


def _game(p):
    p.add_argument('--game', action='store_true', help='누구에게나 맞는 게임 정보. 안 붙이면 새로 적는 것은 내 빌드 쪽이고, 있던 것은 있던 쪽에 남는다')


def _add_args(p):
    p.add_argument('titles', nargs='+')
    p.add_argument('--under', help='윗주제')
    p.add_argument('--before', help='이 주제 앞에 둔다')
    p.add_argument('--sum', help='설명')
    _game(p)


def _sum_args(p):
    _title(p)
    p.add_argument('text')
    _game(p)


def _set_args(p):
    _title(p)
    p.add_argument('name', help='항목. 있으면 통째로 바꾸니 남길 근거와 단위도 다시 준다')
    p.add_argument('--value')
    p.add_argument('--expr', help='다른 값에서 셈하는 식: [주제#항목] * 2, [#같은 주제의 항목] + 1')
    p.add_argument('--unit')
    p.add_argument('--state', choices=book.STATES, help='게임에서 확인 / 문서와 데이터 / 아직 모름')
    p.add_argument('--src', help='출처')
    p.add_argument('--note', help='근거')
    _game(p)


def _move_args(p):
    _title(p)
    p.add_argument('names', nargs='*', help='옮길 항목들. 안 주면 주제를 하위 주제째')
    p.add_argument('--under', help='새 윗주제. ""이면 맨 위로')
    p.add_argument('--before', help='이 주제 앞으로')
    p.add_argument('--to', choices=['내빌드', '게임'])
    p.add_argument('--sum', action='store_true', help='주제의 설명을 옮긴다. 항목과 함께 줘도 된다')


def _rename_args(p):
    _title(p)
    p.add_argument('new')


def _rm_args(p):
    _title(p)
    p.add_argument('name', nargs='?', help='항목. 안 주면 주제')


COMMANDS = {
    'wiki tree': Cmd(_none, lambda a: wiki.tree(), tree_text),
    'wiki show': Cmd(_title, lambda a: wiki.show(a.title), show_text),
    'wiki find': Cmd(lambda p: p.add_argument('words', nargs='+'), lambda a: wiki.find(a.words), find_text),
    'wiki add': Cmd(_add_args, _add, saved_text),
    'wiki sum': Cmd(_sum_args, _sum, saved_text),
    'wiki set': Cmd(_set_args, _set, saved_text),
    'wiki move': Cmd(_move_args, _move, saved_text),
    'wiki rename': Cmd(_rename_args, lambda a: [replace(wiki.rename(a.title, a.new), facts=())], lambda ts: f'저장함 · {ts[0].title}. 가리키던 글도 바꿈'),
    'wiki rm': Cmd(_rm_args, lambda a: wiki.remove(a.title, a.name), lambda _: '지움'),
    'wiki check': Cmd(_none, lambda a: wiki.problems(), check_text),
}
