"""엔진의 자리와 판. PoB는 원래 폴더에 하나만 두고 코드 사본들이 같이 쓴다."""
import functools
import glob
import hashlib
import os

from app import base

HERE = os.path.dirname(os.path.abspath(__file__))
DIR = base.pob()
SRC = DIR + '/run/src'
PYTHON = base.host.python(DIR + '/v')


@functools.lru_cache
def commit() -> str:
    """지금 쓰는 PoB의 커밋"""
    try:
        with open(DIR + '/repo/.git/HEAD', encoding='utf-8') as f:
            head = f.read().strip()
        if head.startswith('ref: '):
            with open(f'{DIR}/repo/.git/{head[5:]}', encoding='utf-8') as f:
                head = f.read().strip()
    except FileNotFoundError:
        raise base.ToolError('not_set', f'PoB 엔진이 없다: {DIR}', fix=f'{base.home(base.host.SETUP)}를 한 번 실행한다') from None
    return head


def stamp(*patterns: str) -> str:
    """PoB의 커밋과 엔진 코드의 해시"""
    h = hashlib.sha1(commit().encode())
    for p in sorted(p for x in patterns for p in glob.glob(os.path.join(HERE, x))):
        with open(p, 'rb') as f:
            h.update(os.path.basename(p).encode() + f.read())
    return h.hexdigest()[:10]
