"""poe usage …"""
from app.base import ToolError
from app.base.cmd import Cmd
from app.contracts import SLOT_KO, PeopleQuery
from . import people, raw, usage
from .builds import GROUPS


def _slot(text):
    names = {**{ko: s for s, ko in SLOT_KO.items()}, **{g[0]: g[2][0] for g in GROUPS}}
    if text not in names:
        raise ToolError('bad_input', f'그런 칸이 없다: {text}. 쓸 수 있는 칸: ' + ', '.join(g[0] for g in GROUPS))
    return names[text]


def _levels(text):
    if not text:
        return None
    lo, _, hi = text.partition('~')
    if not lo.isdigit() or not (hi or lo).isdigit():
        raise ToolError('bad_input', f'레벨은 92나 92~95로 적는다: {text}')
    return int(lo), int(hi or lo)


def _sampled(p, sample):
    p.add_argument('--build', action='append', default=[], required=True, help='"직업+스킬". usage top에 나온 영어 그대로. 여러 번 줄 수 있다')
    p.add_argument('--n', type=int, default=sample, help='빌드마다 뽑을 사람 수')
    p.add_argument('--level', help='92나 92~95. 한 레벨로 좁히면 덜 부유한 사람을 본다')


def _top_args(p):
    p.add_argument('--n', type=int, default=25, help='보일 줄 수')


def _all_args(p):
    p.add_argument('slot', nargs='?', help='칸 하나만. 없으면 모든 칸')
    _sampled(p, 16)


def _slot_args(p):
    p.add_argument('slot', help='반지, 목걸이, 허리띠, 투구, 갑옷, 장갑, 장화, 무기, 보조 무기, 주얼')
    _sampled(p, 16)


def _match_args(p):
    _slot_args(p)
    p.add_argument('--has', action='append', default=[], required=True, help='"희귀도줄1 총저항80". 모두 이상. 여러 번 줄 수 있다')


def _people_args(p):
    p.add_argument('--skill', action='append', default=[], help='이 스킬을 쓰는 사람. 여러 번 주면 모두 쓰는 사람. 이름은 모두 닌자의 영어 그대로')
    p.add_argument('--gem', action='append', default=[], help='이 젬을 끼운 사람. 보조 젬도 된다. 예: "Atziri\'s Communion"')
    p.add_argument('--class', dest='char_class', help='직업. 예: Titan')
    p.add_argument('--item', action='append', default=[], help='이 고유 아이템을 낀 사람. 여러 번 줄 수 있다')
    p.add_argument('--without', action='append', default=[], help='이 고유 아이템을 안 낀 사람. 여러 번 줄 수 있다')
    p.add_argument('--keystone', action='append', default=[], help='이 키스톤이나 전직 노드가 있는 사람. 예: "Blood Magic"')
    p.add_argument('--anoint', action='append', default=[], help='목걸이에 이 노드를 바른 사람. 주얼이 준 노드도 들어간다')
    p.add_argument('--affinity', action='append', default=[], help='창백한 군주의 요구에 이 친화가 있는 사람. 예: "Greater Vitae Affinity"')
    p.add_argument('--node', action='append', default=[], help='트리에서 이 노드를 찍은 사람만 남긴다. 이름이나 번호. 다른 조건으로 거른 앞의 --n명을 받아서 본다(한 사람에 3초쯤)')
    p.add_argument('--level', help='92나 92~95')
    p.add_argument('--sort', help='이 스킬의 DPS가 큰 차례. --skill에도 적은 것이어야 한다. 없으면 레벨이 높은 차례')
    p.add_argument('--n', type=int, default=10, help='받을 사람 수. --node를 주면 받아 볼 사람 수. 100까지')


def _people(a):
    return people(PeopleQuery(skills=tuple(a.skill), gems=tuple(a.gem), char_class=a.char_class, items=tuple(a.item), without=tuple(a.without), keystones=tuple(a.keystone),
                              anoints=tuple(a.anoint), affinities=tuple(a.affinity), nodes=tuple(a.node), levels=_levels(a.level), sort=a.sort, n=a.n))


def people_text(r):
    q = r.query
    want = [*q.skills, *(f'젬 {x}' for x in q.gems), *filter(None, [q.char_class]), *(f'{x} 낌' for x in q.items), *(f'{x} 안 낌' for x in q.without), *q.keystones,
            *(f'{x} 바름' for x in q.anoints), *q.affinities, *([f'레벨 {q.levels[0]}~{q.levels[1]}'] if q.levels else [])]
    num = lambda x: '모름' if x is None else f'{x:,.0f}'
    order = f'{q.sort + " DPS가 큰" if q.sort else "레벨이 높은"} 차례'
    count = f'모두 {r.total}명 가운데 ' + (f'{len(r.rows)}명({order})' if r.looked is None else f'앞의 {r.looked}명({order})을 받아 봄 · {", ".join(q.nodes)} 찍은 사람 {len(r.rows)}명')
    out = [f'{r.id} · {", ".join(want)} · {count} · {r.league} · {r.taken_at[:16].replace("T", " ")}에 받음']
    if r.looked is not None and r.looked < r.total:
        out.append(f'(나머지 {r.total - r.looked}명은 안 받아 봤거나 못 받아서 찍었는지 모른다' + (')' if q.n >= r.total or q.n == 100 else '. 더 보려면 --n을 늘린다. 100까지)'))
    for i, x in enumerate(r.rows, 1):
        out.append(f'{r.id}.{i} {x.name} ({x.account}) · {x.level} {x.char_class or "직업 모름"} · ' + (f'DPS {num(x.dps)} · ' if q.sort else '') + f'생명력 {num(x.life)} · 보호막 {num(x.es)} · EHP {num(x.ehp)}')
    return '\n'.join(out + ['(DPS와 EHP는 닌자가 그 사람의 PoB 설정으로 잰 값을 줄여 적은 것이다. 우리가 잰 값과 견주지 않는다)'])


def _raw_args(p):
    p.add_argument('address', help='API 주소나 "search?class=…"')
    p.add_argument('--n', type=int, default=4000, help='보일 글자 수')
    p.add_argument('--grep', help='이 말이 나오는 곳부터')


def _raw(a):
    t = raw(a.address)
    if a.grep:
        i = t.find(a.grep)
        if i < 0:
            raise ToolError('not_found', f'답에 없다: {a.grep}')
        t = t[max(0, i - 300):]
    return t[:a.n]


def _net_args(p):
    p.add_argument('page', nargs='?', default='', help='/poe2/builds/… 화면. 없으면 지금 리그의 빌드 화면')


def text(r):
    return '\n'.join([f'{r.title} · {r.sample}명 · {r.league} · {r.taken_at[:16].replace("T", " ")}에 받음', *(f'{n:6d} {share:6.1%}  {what}' for what, n, share in r.rows), f'({r.bias})'])


COMMANDS = {
    'usage top': Cmd(_top_args, lambda a: usage('top', (), None, (), None, a.n), text),
    'usage all': Cmd(_all_args, lambda a: usage('all', tuple(a.build), _slot(a.slot) if a.slot else None, (), _levels(a.level), a.n), text),
    'usage slot': Cmd(_slot_args, lambda a: usage('slot', tuple(a.build), _slot(a.slot), (), _levels(a.level), a.n), text),
    'usage match': Cmd(_match_args, lambda a: usage('match', tuple(a.build), _slot(a.slot), tuple(a.has), _levels(a.level), a.n), text),
    'usage people': Cmd(_people_args, _people, people_text),
    'usage raw': Cmd(_raw_args, _raw, str),
    'usage net': Cmd(_net_args, lambda a: raw(('net ' + a.page).strip()), str),
}
