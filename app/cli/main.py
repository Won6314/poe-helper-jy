"""명령 찾기와 부르기. 명령은 모듈마다의 commands.py가 갖고, 여기서는 이름으로 찾아 부르고 답을 찍는다."""
import argparse, difflib, importlib, os, sys

from app import base
from app.base import ToolError, dto

from . import place

# doc check가 여기의 글자열을 'cli가 부르는 모듈'로 센다
MODULES = ('app.engine', 'app.pc', 'app.account', 'app.ninja', 'app.wiki', 'app.gamedata', 'app.live', 'app.setting', 'app.market', 'app.character', 'app.value',
           'app.wealth', 'app.ledger', 'app.content', 'app.filter', 'app.craft', 'app.tree', 'app.judge', 'app.web', 'app.daemon')
HEAVY = {'swap', 'redo', 'compare', 'numbers', 'weights', 'find', 'share', 'stock', 'price', 'judge', 'craft', 'tree', 'check'}      # 셈이 큰 명령은 CPU 한도 안에서


def load(name, part=None):
    """모듈(이나 그 안의 파일)을 부른다. -> (모듈, 못 부른 까닭). 한 모듈이 없거나 깨져도 다른 명령은 돈다"""
    full = name + ('.' + part if part else '')
    try:
        return importlib.import_module(full), None
    except ModuleNotFoundError as e:
        if e.name and (full == e.name or full.startswith(e.name + '.')):
            return None, '아직 없음'
        return None, f'부르는 것이 없음: {e.name}'
    except Exception as e:      # 만드는 중인 모듈의 문법 오류까지
        return None, f'{type(e).__name__}: {e}'


def collect(only=None):
    """-> ({명령: Cmd}, {모듈: 못 부른 까닭}). only = 이 모듈 하나만"""
    from . import commands
    found, broken = {}, {}
    for m in [only] if only else MODULES:
        c, why = load(m, 'commands')
        if c:
            found.update(c.COMMANDS)
        else:
            broken[m[4:]] = why
    for m in place.tools().get('모듈', []):      # 명령이 없는 모듈(engine)은 못 부른 것이 아니다
        if not m['명령']:
            broken.pop(m['이름'], None)
    found.update({k: commands.filled(k, v) for k, v in found.items() if k in commands.FILL})
    return {**found, **commands.COMMANDS}, broken


def longest(argv, names):
    """'craft item -'에서 'craft item'처럼 가장 긴 이름"""
    return next((' '.join(argv[:n]) for n in (2, 1) if len(argv) >= n and ' '.join(argv[:n]) in names), None)


def owner(argv):
    """목록에서 이 명령을 가진 모듈. 목록이 없거나 명령이 없으면 None"""
    where = {c: m['이름'] for m in place.tools().get('모듈', []) for c in m['명령']}
    name = longest(argv, where)
    return name, where.get(name)


def find(argv):
    """-> (이름, Cmd). 목록으로 모듈 하나만 부르고, 거기 없으면 모두 부른다"""
    from . import commands
    name, own = owner(argv)
    if name is None or own == 'cli':
        name = longest(argv, commands.COMMANDS)
        if name:
            return name, commands.COMMANDS[name]
    elif own:
        got, broken = collect('app.' + own)
        if name in got:
            return name, got[name]
        raise ToolError('not_set', f'poe {name}: {own} 모듈을 부르지 못한다({broken.get(own, "그 모듈의 commands.py에 이 명령이 없다")})', f'poe check {own}')
    got, broken = collect()
    name = longest(argv, got)
    if name:
        return name, got[name]
    under = sorted(k for k in got if k.split()[0] == argv[0])
    near = under or difflib.get_close_matches(' '.join(argv[:2]), got, 3, 0.5)
    raise ToolError('not_found', f'그런 명령이 없다: poe {" ".join(argv[:2])}' + (f'. 있는 것: {", ".join(near)}' if near else '')
                    + (f' (부르지 못한 모듈: {", ".join(broken)})' if broken else ''), 'poe --help')


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ToolError('bad_input', f'{self.format_usage().strip()}\n{message}', f'{self.prog} --help')


def listing():
    got, broken = collect()
    from . import commands
    L, where = ['poe <명령> --help로 인자를 본다. 하는 일은 poe doc.'], {}
    for m in MODULES:
        c, _ = load(m, 'commands')
        where[m[4:]] = sorted(c.COMMANDS) if c else [f'({broken.get(m[4:], "명령 없음")})']
    where['cli'] = sorted(commands.COMMANDS)
    return '\n'.join(L + [f'  {m}: {", ".join(c)}' for m, c in where.items()])



def dispatch(argv):
    """담당을 보지 않고 명령 하나를 돌린다. -> 종료 코드"""
    from . import commands
    name, cmd = find(argv)
    p = Parser(prog='poe ' + name)
    cmd.args(p)
    if '--json' not in p._option_string_actions:
        p.add_argument('--json', action='store_true', help='글 대신 자료 그대로')
    a = p.parse_args(argv[len(name.split()):])
    value = cmd.run(a)
    print(dto.dump(value) if a.json else cmd.text(value))
    return int(name in commands.FAILED and commands.FAILED[name](value))


def say(e):
    print(e.say + (f'\n풀리는 때: {e.until}' if e.until else '') + (f'\n할 일: {e.fix}' if e.fix else ''), file=sys.stderr)
    return 1


def main(argv: list[str]) -> int:
    from . import copies, gate
    try:
        if not argv:
            argv = ['doc']
        if argv[0] in ('-h', '--help'):
            print(listing())
            return 0
        if argv[0] in HEAVY and not {'-h', '--help'} & set(argv):
            base.enter_heavy()
        copies.guard(argv)
        argv = gate.enter(argv)
        return dispatch(argv)
    except ToolError as e:
        return say(e)
    except BrokenPipeError:      # | head
        os.dup2(os.open(os.devnull, os.O_WRONLY), 1)
        return 1
