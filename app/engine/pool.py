"""PoB 여럿을 켜 두는 프로세스. 프로세스를 가르는(fork) worker.py를 못 쓰는 윈도우의 것이고, 묻고 답하는 글은 worker.py와 같다: python -m app.engine.pool <소켓>
PoB 하나는 자식 프로세스 하나(python -m app.engine.pool)이고 표준 입출력으로 일을 하나씩 받는다.
앞 일이 남긴 것이 다음 셈에 섞이지 않게, 일마다 PoB의 자료를 되돌리고(RESET) 준비(SETUP, LOAD, first)를 처음부터 다시 한다."""
import collections
import json
import os
import socket
import subprocess
import sys
import threading

from app import base
from app.base import host
from app.engine import place

MOST = int(os.environ.get('POE_ENGINES') or (8 if host.memory_gb() > 24 else 4))      # 함께 켜 둘 PoB의 수. 하나에 0.3~0.4GB
IDLE = 600


class One:
    """켜 둔 PoB 하나"""

    def __init__(self):
        self.p = subprocess.Popen([place.PYTHON, '-m', 'app.engine.pool'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, **host.quiet())

    def ask(self, line):
        """답 한 줄. 도중에 죽었으면 None"""
        try:
            self.p.stdin.write(line)
            self.p.stdin.flush()
            return json.loads(self.p.stdout.readline())
        except (OSError, ValueError):
            return None


class Pool:
    """쉬는 것부터 쓰고, 없으면 MOST개까지 새로 띄운다"""

    def __init__(self):
        self.idle, self.left, self.cond = [], MOST, threading.Condition()

    def take(self):
        with self.cond:
            self.cond.wait_for(lambda: self.idle or self.left)
            if self.idle:
                return self.idle.pop()
            self.left -= 1
        return One()

    def give(self, one, alive):
        if not alive:
            one.p.kill()
            one.p.wait()
        with self.cond:
            if alive:
                self.idle.append(one)
            else:
                self.left += 1
            self.cond.notify()


def answer(pool, c):
    with c, c.makefile('rwb') as f:
        line = f.readline()
        if not line:
            return      # 떠 있는지만 본 것
        q = json.loads(line)
        prep = {k: q.get(k) for k in ('setup', 'xml', 'first', 'arg')}
        out, todo, now, gone = [None] * len(q['jobs']), collections.deque(enumerate(q['jobs'])), set(), threading.Event()

        def work():
            while todo and not gone.is_set():
                try:
                    i, job = todo.popleft()
                except IndexError:
                    return
                one = pool.take()
                now.add(one)
                got = None if gone.is_set() else one.ask(json.dumps({'prep': prep, 'job': job}).encode() + b'\n')
                now.discard(one)
                pool.give(one, got is not None)
                out[i] = got or {'err': f'PoB 일꾼이 죽었다(종료 {one.p.returncode})'}

        def watch():      # 물은 쪽이 먼저 끊으면 하던 셈을 모두 그만둔다
            try:
                c.recv(1, socket.MSG_PEEK)
            except OSError:
                pass
            gone.set()
            for one in list(now):
                one.p.kill()

        threading.Thread(target=watch, daemon=True).start()
        crew = [threading.Thread(target=work, daemon=True) for _ in range(min(q['n'], MOST, len(out)))]
        for t in crew:
            t.start()
        for t in crew:
            t.join()
        if not gone.is_set():
            f.write(json.dumps(out).encode() + b'\n')
            f.flush()
            c.shutdown(socket.SHUT_RDWR)      # watch를 끝낸다


def one():
    """PoB 하나. 표준 입력 한 줄에 {"prep", "job"}, 표준 출력 한 줄에 답"""
    from app.engine.worker import Engine
    say = os.fdopen(os.dup(1), 'wb')
    os.dup2(os.open(os.devnull, os.O_WRONLY), 1)      # PoB가 찍는 글은 버린다
    e = Engine()
    for line in sys.stdin.buffer:
        q = json.loads(line)
        try:
            e.call('RESET', None)
            e.load(q['prep'])
            a = e.do(q['job'])
        except Exception as x:
            a = {'err': str(x)[:600]}
        say.write(json.dumps(a).encode() + b'\n')
        say.flush()


def main(path):
    if host.WINDOWS:
        base.enter_heavy()
    pool, s = Pool(), host.Listener(path)
    s.settimeout(IDLE)
    busy = lambda: pool.left + len(pool.idle) < MOST
    while s.mine() or busy():
        try:
            c = s.accept()
        except TimeoutError:
            if busy():
                continue
            break
        threading.Thread(target=answer, args=(pool, c), daemon=True).start()
    s.close()
    for x in pool.idle:
        x.p.kill()


if __name__ == '__main__':
    main(sys.argv[1]) if len(sys.argv) > 1 else one()
