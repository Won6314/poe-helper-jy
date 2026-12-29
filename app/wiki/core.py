"""위키의 공개 함수. 글과 근거 속 참조([[주제#항목]])는 적힌 그대로 준다. 그래야 읽은 것을 고쳐 다시 적어도 참조가 남는다."""
import contextlib

from app import base
from app.contracts import ToolStatus, WikiFact, WikiTopic
from app.wiki import book


def read():
    with book.lock():
        return book.Book()


@contextlib.contextmanager
def edit(game_first=False):
    book.writable()
    with book.lock():
        w = book.Book()
        yield w
        w.save(game_first)


def _fact(w, title, f):
    """식 항목은 value가 지금 셈한 값, 상태가 '계산', 출처가 그 식이다. 적을 때는 식만 쓴다"""
    v = w.value(title, f['name'])
    return WikiFact(name=f['name'], value='모름' if v is None else str(v), unit=f.get('unit'), state=f.get('state', '계산'), src=f.get('src') or f.get('expr', ''), note=f.get('note'), expr=f.get('expr'))


def topic(w, title, names=None):
    """names를 주면 그 항목만 담는다"""
    n = w.node(title)
    return WikiTopic(title=title, under=n['parent'], book='내 빌드' if n.get('_my') else '게임', text=n['sum'],
                     facts=tuple(_fact(w, title, f) for f in n['facts'] if names is None or f['name'] in names))


def tree() -> list[WikiTopic]:
    """윗주제 바로 뒤에 그 하위 주제가 온다"""
    w = read()
    return [topic(w, n['title']) for n in w.ordered()]


def show(title: str) -> WikiTopic:
    return topic(read(), title)


def find(words: list[str]) -> list[WikiTopic]:
    """모든 낱말이 든 주제를, 제목에 든 것부터. facts에는 걸린 항목만 담는다(제목의 낱말은 항목마다 있는 것으로 친다)"""
    w, words = read(), [x.lower() for x in words]
    first, rest = [], []
    for n in w.nodes:
        def hit(*parts):
            s = ' '.join([n['title'], *map(str, parts)]).lower()
            return all(x in s for x in words)
        names = {f['name'] for f in n['facts'] if hit(*(f.get(k, '') for k in ('name', 'value', 'note', 'src')))}
        if names or hit(n['sum']):
            (first if hit() else rest).append(topic(w, n['title'], names))
    return first + rest


def add(title: str, under: str | None, text: str, game: bool = False, before: str | None = None) -> WikiTopic:
    with edit() as w:
        w.add(title, under, text, game, before)
    return topic(w, title)


def set_text(title: str, text: str) -> WikiTopic:
    with edit() as w:
        w.describe(title, text, False)
    return topic(w, title)


def put_fact(title: str, fact: WikiFact, game: bool = False) -> WikiTopic:
    """같은 이름의 항목이 있으면 통째로 바꾼다"""
    with edit() as w:
        w.put_fact(title, fact, game)
    return topic(w, title)


def move(title: str, facts: tuple[str, ...], under: str | None, game: bool | None, before: str | None) -> WikiTopic:
    """facts가 있으면 그 항목만 game 쪽으로 옮긴다. 없으면 주제째 옮긴다(under "" = 맨 위로, None = 그대로)"""
    if facts and (game is None or under is not None or before):
        raise book.bad('항목은 게임 쪽과 내 빌드 쪽 사이로만 옮긴다')
    with edit(bool(game)) as w:
        if facts:
            w.move_facts(title, facts, False, game)
        else:
            w.move(title, under, game, before)
    return topic(w, title)


def rename(title: str, new: str) -> WikiTopic:
    """가리키던 글도 같이 바뀐다"""
    with edit() as w:
        w.rename(title, new)
    return topic(w, new)


def remove(title: str, fact: str | None = None) -> None:
    """다른 곳이 가리키는 것은 지울 수 없다"""
    with edit() as w:
        w.remove(title, fact)


def problems() -> list[str]:
    w = read()
    return w.problems(w.known)


def health() -> ToolStatus:
    w = read()
    n = len(w.nodes)
    return ToolStatus('wiki', bool(n), f'주제 {n}개' if n else f'위키가 비었다: {book.folder()}', None if n else '처음이면 poe wiki add로 적기 시작한다. 있던 것이 없어졌으면 백업에서 되돌린다(poe doc 구축)')
