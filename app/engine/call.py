"""켜 둔 PoB(worker.py)에 일을 맡긴다. 꺼져 있으면 띄운다. PoB를 부르는 프로세스는 이 하나를 나눠 쓴다."""
import glob
import hashlib
import json
import os
import subprocess
import time

from app import base
from app.engine import place

WIDE = 8      # 한 물음을 나란히 셈하는 수
HOW = os.environ.get('POE_ENGINE') or ('worker' if hasattr(os, 'fork') else 'pool')      # 프로세스를 못 가르는 윈도우는 pool


def _path() -> str:
    """판과 코드가 같아도 엔진의 폴더가 다르면(POB_DIR) 다른 엔진이다. 켜져 있는 남의 것이 대신 답하지 않게 폴더도 이름에 넣는다"""
    folder, which = '' if base.host.WINDOWS else f'/run/user/{os.getuid()}', hashlib.sha1(os.path.realpath(place.DIR).encode()).hexdigest()[:6]
    return f'{folder if os.path.isdir(folder) else place.DIR}/poe2-engine-{HOW}-{place.stamp("*.py", "*.lua")}-{which}.sock'


def retire() -> None:
    """이 엔진 폴더의 떠 있는 PoB를 모두 물린다. 소켓이 없어지면 다음 물음에는 새것이 뜨고, 앞의 것은 스스로 끝난다"""
    folder, name = os.path.split(_path())
    for p in glob.glob(os.path.join(glob.escape(folder), 'poe2-engine-*-' + name.rsplit('-', 1)[1])):
        os.remove(p)


def _talk(path: str, line: bytes, left: float) -> bytes:
    with base.host.connect(path, max(1, left)) as c:
        f = c.makefile('rwb')
        f.write(line)
        f.flush()
        return f.readline()


def _up(path: str) -> bool:
    try:
        with base.host.connect(path):
            return True
    except OSError:
        return False


def _start(path: str, end: float) -> None:
    if not os.path.exists(place.PYTHON):
        raise base.ToolError('not_set', f'PoB 엔진이 없다: {place.DIR}', fix=f'{base.home(base.host.SETUP)}를 한 번 실행한다')
    log = path + '.log'
    with base.locked(path):
        if _up(path):
            return
        env = {k: v for k, v in os.environ.items() if k != 'POE_JOB'}      # 부른 일이 끝나도 남아 여럿이 쓴다. 쓰지 않으면 스스로 끝난다
        env['POB_DIR'] = place.DIR
        with open(log, 'w', encoding='utf-8') as out:
            p = base.host.launch(base.heavy([place.PYTHON, '-m', 'app.engine.' + HOW, path]), cwd=base.ROOT, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT)
        while not _up(path):
            if p.poll() is not None or time.time() > end:
                p.kill()
                with open(log, encoding='utf-8', errors='replace') as f:
                    raise base.ToolError('engine', 'PoB가 뜨지 않는다: ' + f.read()[-300:])
            time.sleep(0.05)


def ask(jobs: list[dict], setup: dict | None = None, xml: str | None = None, first: str | None = None, arg: dict | None = None, timeout_s: float = 600) -> list[dict]:
    """일 여럿 → 답 여럿. 답 하나는 {"ok": 값}이나 {"err": 까닭}"""
    if not jobs:
        return []
    path, end = _path(), time.time() + timeout_s
    line = json.dumps({'setup': setup, 'xml': xml, 'first': first, 'arg': arg, 'jobs': jobs, 'n': WIDE}).encode() + b'\n'
    for _ in range(3):
        try:
            a = _talk(path, line, end - time.time())
            if a:
                return json.loads(a)
        except TimeoutError:
            raise base.ToolError('engine', f'PoB가 {timeout_s:.0f}초 안에 답하지 않는다') from None
        except (FileNotFoundError, ConnectionError):
            pass
        _start(path, end)
    raise base.ToolError('engine', 'PoB가 답 없이 끊었다')


def value(a: dict):
    """답 하나의 값. 못 했으면 ToolError. Lua가 "bad_input|까닭"으로 낸 것은 그 종류로"""
    if 'err' not in a:
        return a.get('ok')
    code, bar, say = a['err'].partition('|')
    if bar and code in ('bad_input', 'not_found'):
        raise base.ToolError(code, say.split('\n')[0])
    raise base.ToolError('engine', 'PoB가 멈췄다: ' + a['err'].split('\n')[0])
