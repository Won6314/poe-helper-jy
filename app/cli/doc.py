"""설명서 보기(poe doc). 첫 장은 docs/사용법.md, 처음 깔기는 docs/구축.md, 하는 일마다의 장은 docs/<갈래>/<이름>.md, 모듈의 장은 목록(docs/tools.json)에서 뽑은 것, 인자는 poe <명령> --help."""
import glob, os, re

from app import base
from app.base import ToolError, dto

from . import place

ALL = '모든 DTO'


def args(p):
    p.add_argument('what', nargs='*', help='없으면 첫 장. 장(매물, 껴보기 …)이나 명령, 모듈의 이름, tree(목차), check(목록과 코드가 맞나), dto [이름](오가는 자료의 모양)')
    p.add_argument('--write', action='store_true', help='dto와 함께: app/generated/dto.json을 다시 뽑는다')


def pages():
    """{장 이름: 저장소에서의 자리}. 갈래 없이 docs 바로 아래에 있는 것이 앞에 온다"""
    return {os.path.basename(p)[:-3]: os.path.relpath(p, place.ROOT) for g in ('*.md', '*/*.md') for p in sorted(glob.glob(os.path.join(place.ROOT, 'docs', g))) if os.path.basename(os.path.dirname(p)) != 'graph'}


def spoken(text):
    """설명서에 적힌 명령들: `poe …`와 네모 칸 안의 poe로 시작하는 줄. -> ['find goal 장갑 --miss 1', …]"""
    ticks = re.findall(r'`((?:\S*/)?poe [^`\n]+)`', text)
    blocks = [line.strip() for b in re.findall(r'^```.*?^```', text, re.S | re.M) for line in b.splitlines()]
    return [re.sub(r'^\S*poe ', '', x) for x in ticks + [b for b in blocks if re.match(r'(\S*/)?poe ', b)]]


def page_of(command):
    """명령 -> 그것을 가장 많이 적은 장. 두루 적은 장(사용법, 구축, 옛명령)은 빼고 본다"""
    count = {n: sum(re.match(re.escape(command) + r'(?![\w-])', s) is not None for s in spoken(place.read(p))) for n, p in pages().items() if p.count(os.sep) > 1 and n != '옛명령'}
    best = max(count, key=count.get, default=None)
    return best if best and count[best] else None


def _tree():
    L = []
    for n, p in pages().items():
        g = p.split(os.sep)[1] if p.count(os.sep) > 1 else '먼저'
        L += ([g] if g not in L else []) + [f'  {n}']
    L.append('모듈(코드를 고칠 때)')
    for m in place.part('모듈'):
        L.append(f"  {m['이름']}: {m['물음']}")
    return '\n'.join(L)


def _page(m):
    rows = [('명령', [f'poe {c}' for c in m['명령']]), ('받는 것', m['입력']), ('내는 것', m['출력']), ('함수', m['함수']), ('부르는 모듈', m['부르는모듈']),
            ('저장', [p for s in m['저장소'] for p in s['자리']]), ('바깥', m['바깥']), ('파일', m['파일'])]
    L = [f"# {m['이름']}: {m['물음']}", ''] + [f"- {k}: {', '.join(ALL if x == '*' else x for x in v) or '없음'}" for k, v in rows]
    return '\n'.join(L)


def _dto(names, write):
    from app import contracts
    path, text = os.path.join(place.ROOT, 'app', 'generated', 'dto.json'), dto.json_text(contracts)
    if write:
        base.write(path, text)
        return f'다시 뽑았다: {path}'
    rows = {line.split('"')[1]: line.rstrip(',') for line in text.splitlines() if line.startswith('"')}
    for n in names:
        if n not in rows:
            raise ToolError('not_found', f'그런 DTO가 없다: {n}')
    return '\n'.join(rows[n] for n in names or rows)


def run(a):
    w = a.what
    if not w:
        return place.read(place.FIRST).rstrip()
    if w == ['tree']:
        return _tree()
    if w == ['check']:
        from . import doccheck
        bad = doccheck.problems()
        if bad:
            raise ToolError('bad_input', '\n'.join('- ' + b for b in bad) + f'\n모두 {len(bad)}개')
        return '문제 없음'
    if w[0] == 'dto':
        return _dto(w[1:], a.write)
    ms, name, found = place.part('모듈'), ' '.join(w), pages()
    if name in found:
        return place.read(found[name]).rstrip()
    if name not in [m['이름'] for m in ms] and page_of(name):
        return place.read(found[page_of(name)]).rstrip()
    m = next((m for m in ms if m['이름'] == name), None) or next((m for m in ms if name in m['명령']), None) or next((m for m in ms if any(c.split()[0] == w[0] for c in m['명령'])), None)
    if not m:
        raise ToolError('not_found', f'그런 장이 없다: {name}. 있는 것: ' + ', '.join([*found, *(m['이름'] for m in ms)]))
    return _page(m)
