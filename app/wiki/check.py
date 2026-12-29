"""짧은 확인. 지금 위키에 어긋난 곳이 없고, 베낀 위키에 모든 글과 항목을 읽은 그대로 다시 적거나 더했다 지워도 파일이 글자까지 그대로인지 본다."""
import os
import shutil
import tempfile

from app.base import ToolError
from app.contracts import ToolStatus, WikiFact
from app.wiki import book, core

FILES = ('wiki.json', 'my-build.json')


def _files():
    out = []
    for name in FILES:
        with open(os.path.join(book.folder(), name), encoding='utf-8') as f:
            out.append(f.read())
    return out


def _refused(do, *args):
    try:
        do(*args)
    except ToolError as e:
        return e.code == 'bad_input'
    return False


def _write_and_read():
    bad, start, topics = [], _files(), core.tree()
    with core.edit() as w:
        for t in topics:
            w.describe(t.title, t.text, False)
            for f in t.facts:
                w.put_fact(t.title, f, False)
    if _files() != start or core.tree() != topics:
        bad.append('읽은 그대로 다시 적었는데 달라짐')

    a, b = '확인용 주제', '확인용 다른 주제'
    fact = WikiFact('값', '12.5', '%', '자료', '확인', '근거', None)
    core.add(a, None, '처음 글', game=True)
    core.put_fact(a, fact)
    core.add(b, a, f'[[{a}#값]]을 본다', before=topics[0].title)
    core.put_fact(b, WikiFact('두 배', '', None, '계산', f'[{a}#값] * 2', None, f'[{a}#값] * 2'))
    if core.show(a).facts != (fact,) or core.show(b).facts[0].value != '25.0':
        bad.append('적은 항목이 다르게 읽힘')
    if not (_refused(core.remove, a, '값') and _refused(core.remove, a)):
        bad.append('다른 곳이 가리키는 것을 지움')
    core.move(a, ('값',), None, True, None)
    core.rename(a, a + '2')
    if core.show(b).facts[0].expr != f'[{a}2#값] * 2' or core.show(b).under != a + '2' or core.show(a + '2').facts != (fact,):
        bad.append('이름을 바꿨는데 가리키던 글이 안 따라옴')
    if [t.title for t in core.find(['확인용', '근거'])] != [a + '2']:
        bad.append('적은 것을 못 찾음')
    core.remove(b)
    core.remove(a + '2')
    if _files() != start:
        bad.append('더했다 지웠는데 파일이 달라짐')
    return bad


def check() -> ToolStatus:
    if not os.path.exists(os.path.join(book.folder(), FILES[0])):
        return core.health()
    bad, before = core.problems(), os.environ.get('POE_WIKI')
    n = len(core.tree())
    with tempfile.TemporaryDirectory(prefix='.check-', dir=os.path.dirname(os.path.abspath(__file__))) as tmp:
        for name in FILES:
            shutil.copy(os.path.join(book.folder(), name), tmp)
        os.environ['POE_WIKI'] = tmp
        try:
            bad += _write_and_read()
        finally:
            if before is None:
                del os.environ['POE_WIKI']
            else:
                os.environ['POE_WIKI'] = before
    return ToolStatus('wiki', not bad, ' / '.join(bad) or f'주제 {n}개에 어긋난 곳이 없고, 다시 적어도 글자까지 같음', None if not bad else 'poe wiki check')


if __name__ == '__main__':
    print(check())
