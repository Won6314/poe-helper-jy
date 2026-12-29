"""위키 파일 둘을 겹쳐 하나처럼 읽고 고친다.
  wiki.json      게임 정보. 누구에게나 맞는 것
  my-build.json  내 빌드 쪽: 내 주제와, 게임 주제 안에 끼운 내 항목과 설명. 없어도 돈다

주제(제목은 위키 전체에서 하나뿐) 아래에 항목이 있다. 값은 주인 주제에만 적고 다른 곳은 참조한다.
  글 안 참조  [[주제]]  [[주제#항목]]        식 안 참조  [주제#항목]  [#같은 주제의 항목]
내 쪽의 것은 바로 앞에 오는 게임 쪽 이름(after, 맨 앞이면 null)을 같이 적어 제자리에 보인다. 그것이 없어지면 맨 뒤에 보인다.
겹쳐 읽은 것에서 내 쪽은 _my(주제, 항목)와 _sum(설명)으로 표시한다.
"""
import ast
import difflib
import json
import math
import operator
import os
import re

from app import base
from app.base import ToolError

STATES = ('확인', '자료', '미확인')
TEXT_REF, EXPR_REF = re.compile(r'\[\[([^\]#]+)(?:#([^\]]+))?\]\]'), re.compile(r'\[([^\]#]*)#([^\]]+)\]')
OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv, ast.USub: operator.neg}
FUNCS = {'min': min, 'max': max, 'floor': math.floor, 'round': round}


def folder():
    """위키의 자리. 사본에서도 원래 폴더의 것을 읽는다. POE_WIKI로 다른 폴더를 줄 수 있다"""
    return os.environ.get('POE_WIKI') or base.home('wiki')


def writable():
    real = base.home('wiki')
    if base.is_copy() and os.path.realpath(folder()) == os.path.realpath(real):
        raise ToolError('bad_input', f'위키는 원래 폴더의 것 하나다. 코드 사본에서는 고치지 않는다: {real}')


def lock():
    """두 파일을 함께 쥔다. 잠그는 파일은 <자리>/.lock으로, 옛 helper wiki와 같다"""
    return base.locked(os.path.join(folder(), ''))


def _read(name):
    try:
        with open(os.path.join(folder(), name), encoding='utf-8') as f:
            return json.load(f)['nodes']
    except FileNotFoundError:
        return []


def bad(say):
    return ToolError('bad_input', say)


class Gap(ToolError):
    """식이 가리키는 항목이 없다"""


def _place(game, mine, key):
    """내 쪽 것을 저마다 after 뒤에 끼운다. 양쪽에 다 있으면(쓰다 끊긴 것) 내 쪽 하나만 보인다"""
    names = {x[key] for x in mine}
    game = [x for x in game if x[key] not in names]
    have, at = {x[key] for x in game}, {}
    for x in mine:
        after = x.pop('after', '')
        at.setdefault(after if after is None or after in have else '', []).append(x)
    return at.pop(None, []) + [y for x in game for y in (x, *at.pop(x[key], []))] + at.pop('', [])


def _merge(game, mine):
    by, own = {n['title']: n for n in game}, []
    for p in mine:
        for f in p['facts']:
            f['_my'] = True
        n = by.get(p['title'])
        if n and 'parent' not in p:      # 게임 주제 안의 내 항목과 설명
            n['facts'] = _place(n['facts'], p['facts'], 'name')
            if 'sum' in p:
                n.update(sum=p['sum'], _sum=True)
            continue
        own.append({'parent': None, 'sum': '', **p, 'facts': _place(n['facts'] if n else [], p['facts'], 'name'), '_my': True})
    nodes = _place(game, own, 'title')
    titles = {n['title'] for n in nodes}
    for n in nodes:
        if n['parent'] not in titles:      # 윗주제가 없어졌으면 맨 위에 보인다
            n['parent'] = None
    return nodes


def _split(nodes):
    game, mine, last = [], [], None
    for n in nodes:
        facts, my, at = [], [], None
        for f in n['facts']:
            x = {k: v for k, v in f.items() if k != '_my'}
            if n.get('_my'):
                my.append(x)
            elif f.get('_my'):
                my.append({**x, 'after': at})
            else:
                facts.append(x)
                at = f['name']
        if n.get('_my'):
            mine.append({'title': n['title'], 'parent': n['parent'], 'after': last, 'sum': n['sum'], 'facts': my})
            continue
        own_sum = n.get('_sum')
        game.append({'title': n['title'], 'parent': n['parent'], 'sum': '' if own_sum else n['sum'], 'facts': facts})
        last = n['title']
        if my or own_sum:
            mine.append({'title': n['title'], **({'sum': n['sum']} if own_sum else {}), 'facts': my})
    return game, mine


class Book:
    def __init__(self):
        """부르는 쪽이 lock()을 쥐고 부른다. 두 파일을 쓰는 사이에 읽지 않기 위해서다"""
        game, mine = _read('wiki.json'), _read('my-build.json')
        alone = not mine
        self.nodes = _merge(game, mine)
        self.gaps = {(t, k) for _, t, k, _, my in self._broken() if not my}      # 게임 쪽 글이 가리키는데 처음부터 없던 것
        self.known = self.gaps if alone else set()      # 내 쪽 파일이 없는 사람에게는 문제로 보이지 않는다

    # ── 찾기 ──
    def has(self, title):
        return any(n['title'] == title for n in self.nodes)

    def node(self, title):
        for n in self.nodes:
            if n['title'] == title:
                return n
        raise ToolError('not_found', f'주제 "{title}"가 없다.' + self._like(title, [n['title'] for n in self.nodes]))

    def fact(self, title, name):
        facts = self.node(title)['facts']
        for f in facts:
            if f['name'] == name:
                return f
        raise ToolError('not_found', f'"{title}"에 항목 "{name}"이 없다.' + self._like(name, [f['name'] for f in facts]))

    @staticmethod
    def _like(word, names):
        near = [x for x in names if word and (word.lower() in x.lower() or x.lower() in word.lower())]
        near += [x for x in difflib.get_close_matches(word, names, 3, 0.4) if x not in near]
        return ' 비슷한 이름: ' + ', '.join(near[:3]) if near else ''

    def kids(self, title):
        return [n for n in self.nodes if n['parent'] == title]

    def path(self, title):
        out = [title]
        while up := self.node(out[0])['parent']:
            out.insert(0, up)
        return out

    def ordered(self):
        """윗주제 바로 뒤에 하위 주제가 오는 차례"""
        def walk(title):
            for n in self.kids(title):
                yield n
                yield from walk(n['title'])
        return list(walk(None))

    # ── 참조 ──
    def refs(self, n):
        """주제 n이 참조하는 (주제, 항목 또는 None, 어디서, 내 쪽 글인가)"""
        out = [(t, k or None, '설명', bool(n.get('_my') or n.get('_sum'))) for t, k in TEXT_REF.findall(n['sum'])]
        for f in n['facts']:
            my = bool(n.get('_my') or f.get('_my'))
            for s in (f.get('value'), f.get('note')):
                if isinstance(s, str):
                    out += [(t, k or None, f['name'], my) for t, k in TEXT_REF.findall(s)]
            out += [(t or n['title'], k, f['name'], my) for t, k in EXPR_REF.findall(f.get('expr') or '')]
        return out

    def _broken(self):
        """없는 것을 가리키는 참조: (주제, 가리킨 주제, 가리킨 항목, 어디서, 내 쪽 글인가)"""
        have = {n['title']: {f['name'] for f in n['facts']} for n in self.nodes}
        return [(n['title'], t, k, at, my) for n in self.nodes for t, k, at, my in self.refs(n) if t not in have or k and k not in have[t]]

    def outward(self):
        """게임 쪽 글이 내 쪽을 가리키는 참조: (주제, 어디서, 가리킨 주제, 가리킨 항목)"""
        mine = {(n['title'], None) for n in self.nodes if n.get('_my')}
        mine |= {(n['title'], f['name']) for n in self.nodes for f in n['facts'] if n.get('_my') or f.get('_my')}
        return [(n['title'], at, t, k) for n in self.nodes for t, k, at, my in self.refs(n) if not my and (t, k) in mine]

    # ── 값 ──
    def num(self, title, name, seen=()):
        """항목의 숫자 값. 식이면 참조를 따라가 셈한다"""
        if (title, name) in seen:
            raise bad(f'식이 자기 자신을 참조한다: {title}#{name}')
        try:
            f = self.fact(title, name)
        except ToolError as e:
            raise Gap(e.code, e.say)
        if not f.get('expr'):
            if isinstance(f['value'], (int, float)):
                return f['value']
            raise bad(f'"{title}#{name}"은 숫자가 아니라 식에 못 쓴다')
        vals = []

        def put(m):
            vals.append(self.num(m[1] or title, m[2], seen + ((title, name),)))
            return f'v{len(vals) - 1}'

        def ev(e):
            if isinstance(e, ast.Constant) and isinstance(e.value, (int, float)):
                return e.value
            if isinstance(e, ast.Name) and re.fullmatch(r'v\d+', e.id) and int(e.id[1:]) < len(vals):
                return vals[int(e.id[1:])]
            if isinstance(e, ast.BinOp) and type(e.op) in OPS:
                return OPS[type(e.op)](ev(e.left), ev(e.right))
            if isinstance(e, ast.UnaryOp) and type(e.op) in OPS:
                return OPS[type(e.op)](ev(e.operand))
            if isinstance(e, ast.Call) and getattr(e.func, 'id', '') in FUNCS:
                return FUNCS[e.func.id](*map(ev, e.args))
            raise bad(f'식에 쓸 수 없는 것이 있다: {f["expr"]}')

        try:
            return ev(ast.parse(EXPR_REF.sub(put, f['expr']), mode='eval').body)
        except (SyntaxError, ZeroDivisionError, TypeError, ValueError) as e:
            raise bad(f'식을 셈할 수 없다({e}): {f["expr"]}')

    def value(self, title, name):
        """항목의 값. 없거나, 식이 없는 것을 가리키면 None"""
        f = next((f for n in self.nodes if n['title'] == title for f in n['facts'] if f['name'] == name), None)
        try:
            return f and (self.num(title, name) if f.get('expr') else f['value'])
        except Gap:
            return None

    def plain(self, s):
        """글 속 참조를 지금 값으로 바꿔 보인다. 없는 것은 이름만 보인다"""
        def put(m):
            if not m[2]:
                return m[1]
            v = self.value(m[1], m[2])
            return f'{m[1]} {m[2]}' + (f' {v:,.10g}{self.fact(m[1], m[2]).get("unit", "")}' if isinstance(v, (int, float)) else '')
        return TEXT_REF.sub(put, s)

    # ── 어긋난 곳 ──
    def problems(self, known):
        """known = 게임 쪽 글이 가리켜도 넘어갈 없는 것"""
        titles = [n['title'] for n in self.nodes]
        out = [f'주제 "{t}"가 두 개 이상이다' for t in sorted({t for t in titles if titles.count(t) > 1})]
        for title, t, k, at, my in self._broken():
            if my or (t, k) not in known:
                out.append(f'{title} › {at}: 없는 {"항목" if t in titles else "주제"}{"을" if t in titles else "를"} 가리킨다 [[{t}{"#" + k if k and t in titles else ""}]]')
        for n in self.nodes:
            texts = [('설명', n['sum'])] + [(f['name'], s) for f in n['facts'] for s in (f.get('value'), f.get('note')) if isinstance(s, str)]
            for at, s in texts:
                s = TEXT_REF.sub('', s)
                for o in self.nodes:
                    if o is n or o['title'] not in s:
                        continue
                    out += [f'{n["title"]} › {at}: "{o["title"]}"의 "{f["name"]}"은 이미 그 주제에 있다. 옮겨 적지 말고 [[{o["title"]}#{f["name"]}]]로 건다'
                            for f in o['facts'] if re.search(re.escape(o['title']) + r'의?\s*' + re.escape(f['name']), s)]
        if out:
            return out
        for n in self.nodes:
            for f in n['facts']:
                if f.get('expr'):
                    try:
                        self.num(n['title'], f['name'])
                    except Gap:      # 넘어간 것
                        pass
                    except ToolError as e:
                        out.append(f'{n["title"]} › {f["name"]}: {e.say}')
        return out

    def save(self, game_first=False):
        """어긋나면 저장하지 않는다. 옮겨 가는 쪽을 먼저 써서, 중간에 끊겨도 양쪽에 있을 뿐 사라지지 않게 한다"""
        wrong = self.problems(self.gaps)
        if wrong:
            raise bad('\n  '.join(wrong))
        game, mine = _split(self.nodes)
        files = [('my-build.json', mine), ('wiki.json', game)]
        for name, nodes in reversed(files) if game_first else files:
            if _read(name) != nodes:
                base.write(os.path.join(folder(), name), json.dumps({'nodes': nodes}, ensure_ascii=False, indent=1))

    # ── 고치기 ──
    @staticmethod
    def side(old, game, topic):
        """내 쪽에 적나. old = 있던 것의 쪽(없으면 None). 새것은 game이 아니면 내 쪽"""
        if game and topic.get('_my'):
            raise bad(f'"{topic["title"]}"는 내 빌드 주제다. 그 아래에는 게임 쪽을 둘 수 없다')
        if game and old:
            raise bad('내 빌드 쪽에 있다. 게임 쪽으로 옮기려면 wiki move … --to 게임')
        return bool(topic.get('_my') or (not game if old is None else old))

    def before(self, n, title):
        at = self.node(title)
        if at is n:
            raise bad('자기 앞으로는 옮길 수 없다')
        self.nodes.remove(n)
        self.nodes.insert(self.nodes.index(at), n)

    def add(self, title, under, text, game, before):
        if self.has(title):
            raise bad(f'주제 "{title}"는 이미 있다: ' + ' › '.join(self.path(title)))
        self.name_ok(title)
        for t in (under, before):
            if t and not self.has(t):
                raise bad(f'주제 "{t}"가 없다.' + self._like(t, [n['title'] for n in self.nodes]))
        n = {'title': title, 'parent': under or None, 'sum': text or '', 'facts': [], '_my': self.side(None, game, self.node(under) if under else {})}
        self.nodes.append(n)
        if before:
            self.before(n, before)

    @staticmethod
    def name_ok(name):
        if not name.strip() or re.search(r'[\[\]#]', name):
            raise bad(f'이름은 비울 수 없고 [ ] # 을 쓸 수 없다: "{name}"')

    def describe(self, title, text, game):
        n = self.node(title)
        old = bool(n.get('_sum')) if n['sum'] or n.get('_sum') else None
        my = self.side(old, game, n)
        if text != n['sum']:
            n.update(_sum=my, sum=text)

    def put_fact(self, title, new, game):
        n = self.node(title)
        self.name_ok(new.name)
        f = {'name': new.name}
        if new.expr:
            f['expr'] = new.expr
        else:
            if new.state not in STATES or not new.src or not new.value:
                raise bad(f'항목에는 값과 상태({", ".join(STATES)})와 출처가 있어야 한다. 셈하는 항목이면 식만 준다')
            v = new.value
            f['value'] = float(v) if re.fullmatch(r'-?\d+\.\d+', v) else int(v) if re.fullmatch(r'-?\d+', v) else v
            f.update(state=new.state, src=new.src)
        f.update({k: v for k, v in (('unit', new.unit), ('note', new.note)) if v})
        i = next((i for i, o in enumerate(n['facts']) if o['name'] == new.name), None)
        f['_my'] = self.side(None if i is None else bool(n['facts'][i].get('_my')), game, n)
        if i is None:
            n['facts'].append(f)
        else:
            n['facts'][i] = f

    def _put(self, n, my):
        """주제를 하위 주제, 설명, 항목째 한쪽으로"""
        n.update(_my=my, _sum=False)
        for f in n['facts']:
            f['_my'] = my
        for k in self.kids(n['title']):
            self._put(k, my)

    def move_facts(self, title, names, text, game):
        """항목과 설명(text가 참)을 다른 쪽으로. 글과 보이는 자리는 그대로다"""
        n = self.node(title)
        if n.get('_my') and game:
            raise bad(f'"{title}"는 주제째 내 빌드 쪽이다. 항목만 게임 쪽에 둘 수 없으니 주제를 옮긴다')
        for f in [self.fact(title, x) for x in names]:
            f['_my'] = not game
        if text:
            n['_sum'] = not game and not n.get('_my')

    def move(self, title, under, game, before):
        """주제째 옮긴다. under: None = 그대로, "" = 맨 위로. game: None = 쪽은 그대로"""
        n = self.node(title)
        if under is not None:
            if under and title in self.path(under):
                raise bad('자기 아래로는 옮길 수 없다')
            n['parent'] = under or None
        up = self.node(n['parent']) if n['parent'] else {}
        if up.get('_my') and game:
            raise bad(f'윗주제 "{up["title"]}"가 내 빌드 쪽이다. 윗주제부터 옮긴다')
        if game is not None:
            self._put(n, not game)
        elif up.get('_my') and not n.get('_my'):      # 내 주제 아래로 가면 내 쪽이 된다
            self._put(n, True)
        if before:
            self.before(n, before)

    def rename(self, title, new):
        self.node(title)
        self.name_ok(new)
        if self.has(new):
            raise bad(f'주제 "{new}"는 이미 있다')

        def fix(s):
            return s.replace(f'[[{title}]]', f'[[{new}]]').replace(f'[{title}#', f'[{new}#') if isinstance(s, str) else s
        for n in self.nodes:
            n.update(title=new if n['title'] == title else n['title'], parent=new if n['parent'] == title else n['parent'], sum=fix(n['sum']))
            for f in n['facts']:
                f.update({k: fix(f[k]) for k in ('value', 'expr', 'note') if k in f})

    def remove(self, title, name):
        n = self.node(title)
        if name:
            n['facts'].remove(self.fact(title, name))
        elif self.kids(title):
            raise bad('하위 주제가 있다: ' + ', '.join(k['title'] for k in self.kids(title)))
        else:
            self.nodes.remove(n)
