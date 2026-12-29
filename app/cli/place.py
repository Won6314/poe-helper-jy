"""자리와 목록(docs/tools.json). cli의 다른 파일이 모두 여기서 읽는다."""
import json, os

from app import base
from app.base import ToolError

ROOT, HOME, COPY = base.ROOT, base.home(), base.is_copy()
FIRST = os.path.join('docs', '사용법.md')      # 설명서의 첫 장(poe doc). README.md는 사람이 읽는 글이다
SAMPLES = os.path.isdir(os.path.join(ROOT, 'app', 'samples'))      # 확인에 쓰는 견본. 코드만 올린 저장소에는 없다(.gitattributes)


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding='utf-8') as f:
        return f.read()


def tools():
    return json.loads(read('docs', 'tools.json'))


def part(name):
    """docs/tools.json의 한 덩어리. 아직 없으면 할 일을 말한다"""
    got = tools().get(name)
    if not got:
        raise ToolError('not_set', f'docs/tools.json에 "{name}"이 아직 없다', '설계 3.21, 4.4~4.6의 목록을 docs/tools.json에 넣는다')
    return got
