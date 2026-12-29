"""PoB를 올려 두는 프로세스. 엔진 폴더의 파이썬(lupa가 있는)으로 돈다: python -m app.engine.worker <소켓>
연결 하나에 한 줄 묻고 한 줄 답한다. 물음은 {"setup", "xml", "first", "arg", "n", "jobs": [일, …]}이고 jobs와 n 말고는 모든 일이 함께 쓰는 준비다(first = 먼저 부를 Lua 함수).
연결마다 프로세스를 가르고(fork) 거기서 빌드와 조건을 한 번 읽은 뒤 일마다 다시 갈라 셈한다. 셈하며 생긴 것은 그 프로세스와 함께 사라져 다음 셈에 남지 않는다.
코드가 바뀌면 소켓 이름이 달라져 새것이 뜨고, IDLE초 동안 아무도 안 쓰면 스스로 끝난다."""
import json
import os
import selectors
import signal
import socket
import sys

from app.engine import place

IDLE = 600
FILES = ('measure.lua', 'edit.lua', 'dump.lua', 'nodes.lua', 'weights.lua')
# setpause 120: PoB가 정하는 400은 쓰레기를 살아 있는 양의 네 배까지 쌓는다. 엔진이 작아야 나눠 쓰는 몫도 작다
BOOT = r'''
package.path="../runtime/lua/?.lua;../runtime/lua/?/init.lua;./?.lua;"..package.path
arg={} _E=setmetatable({},{__newindex=function() end}) io.stdout:setvbuf("no") io.read=function() error("PoB prompt") end
package.preload["lua-utf8"]=function() local u={} for k,v in pairs(string) do u[k]=v end
 u.charpattern="[%z\1-\127\194-\244][\128-\191]*"; u.next=function(s,i,o) return (i or 0)+(o or 1) end; u.offset=function(s,n) return n end; return u end
package.preload["lzip"]=function() return {} end
os.exit=function(c) error("os.exit "..tostring(c)) end
local gc=collectgarbage; gc("setpause",120) collectgarbage=function(o,...) if o=="setpause" then return 0 end return gc(o,...) end
'''


class Engine:
    """글은 utf-8 바이트 그대로 주고받는다(lupa에는 latin-1로 보인다)"""

    def __init__(self):
        import lupa.luajit21 as lj
        os.chdir(place.SRC)
        self.L = lj.LuaRuntime(unpack_returned_tuples=True, encoding='latin-1')
        self.L.execute(BOOT)
        self.L.execute('dofile("HeadlessWrapper.lua")')
        self.L.execute('function CALL(f, a) local ok, r = pcall(_G[f], a); return ok, not ok and tostring(r) or r end')      # 오류 글을 lupa가 자르지 않게 Lua에서 받는다
        self.g = self.L.globals()
        self.L.execute('newBuild()')
        for f in FILES:
            p = os.path.join(place.HERE, f)
            if os.path.exists(p):
                with open(p, encoding='utf-8') as h:
                    self.L.execute(self.text(h.read()))
        self.g.collectgarbage('collect')
        self.g.collectgarbage('collect')

    @staticmethod
    def text(s):
        return s.encode('utf-8').decode('latin-1')

    def lua(self, x):
        if isinstance(x, dict):
            return self.L.table_from({self.text(k): self.lua(v) for k, v in x.items() if v is not None})
        if isinstance(x, list):
            return self.L.table_from([self.lua(v) for v in x])
        return self.text(x) if isinstance(x, str) else x

    def back(self, x):
        """Lua 표 → 파이썬. 1부터 이어진 표는 목록, 빈 표는 {}, 함수는 뺀다"""
        if isinstance(x, str):
            return x.encode('latin-1').decode('utf-8', 'replace')
        if hasattr(x, 'items'):
            d = {k: self.back(v) for k, v in x.items() if not callable(v) or hasattr(v, 'items')}
            if d and all(isinstance(k, int) for k in d) and sorted(d) == list(range(1, len(d) + 1)):
                return [d[k] for k in range(1, len(d) + 1)]
            return {self.back(k) if isinstance(k, str) else f'{k:g}' if isinstance(k, float) else str(k): v for k, v in d.items()}
        return x if isinstance(x, (int, float, bool)) or x is None else str(x)

    def call(self, f, a):
        ok, r = self.g.CALL(f, a)
        if not ok:
            raise RuntimeError(self.back(r))
        return r

    def load(self, q):
        if q.get('setup'):
            self.call('SETUP', self.lua(q['setup']))
        if q.get('xml'):
            self.call('LOAD', self.text(q['xml']))
        if q.get('first'):
            self.call(q['first'], self.lua(q.get('arg') or {}))

    def do(self, q):
        """일 하나: op는 Lua 함수 이름. 답은 {"ok": 값}이나 {"err": 까닭}"""
        try:
            self.load({k: q.get(k) for k in ('setup', 'xml')})
            return {'ok': self.back(self.call(q['op'], self.lua(q.get('arg') or {})))}
        except Exception as e:
            return {'err': str(e)[:600]}


def share(e, jobs, n, client):
    """일마다 프로세스를 갈라 한다. 답은 준 차례대로. 물은 쪽이 먼저 끊으면 하던 셈을 모두 그만둔다"""
    out, todo, sel, live = [None] * len(jobs), list(enumerate(jobs))[::-1], selectors.DefaultSelector(), 0
    sel.register(client, selectors.EVENT_READ, None)
    pids = set()
    while todo or live:
        while todo and live < n:
            i, q = todo.pop()
            r, w = os.pipe()
            pid = os.fork()
            if not pid:
                try:
                    os.close(r)
                    b = json.dumps(e.do(q)).encode()
                    with os.fdopen(w, 'wb') as f:
                        f.write(b)
                finally:
                    os._exit(0)
            os.close(w)
            sel.register(r, selectors.EVENT_READ, (i, pid, []))
            live += 1
            pids.add(pid)
        for k, _ in sel.select():
            if k.data is None:
                for p in pids:
                    os.kill(p, signal.SIGKILL)
                os._exit(1)
            i, pid, buf = k.data
            b = os.read(k.fd, 1 << 20)
            if b:
                buf.append(b)
                continue
            sel.unregister(k.fd)
            os.close(k.fd)
            live -= 1
            st = os.waitpid(pid, 0)[1]
            pids.discard(pid)
            try:
                out[i] = json.loads(b''.join(buf))
            except ValueError:
                out[i] = {'err': f'PoB 일꾼이 죽었다(종료 {st})'}
    return out


def answer(e, c):
    f = c.makefile('rwb')
    line = f.readline()
    if not line:
        return      # 떠 있는지만 본 것
    q = json.loads(line)
    try:
        e.load(q)
        a = share(e, q['jobs'], q['n'], c)
    except Exception as x:
        a = [{'err': str(x)[:600]}] * len(q['jobs'])
    f.write(json.dumps(a).encode() + b'\n')
    f.flush()


def main(path):
    e = Engine()
    os.dup2(os.open(os.devnull, os.O_WRONLY), 1)      # PoB가 셈할 때마다 찍는 글은 버린다
    signal.signal(signal.SIGCHLD, signal.SIG_IGN)
    s = socket.socket(socket.AF_UNIX)
    tmp = f'{path}.{os.getpid()}'
    s.bind(tmp)
    os.chmod(tmp, 0o600)
    s.listen(64)
    os.rename(tmp, path)
    s.settimeout(IDLE)
    me = os.stat(path).st_ino
    try:
        while os.stat(path).st_ino == me:
            c, _ = s.accept()
            if os.fork():
                c.close()
                continue
            try:
                signal.signal(signal.SIGCHLD, signal.SIG_DFL)
                s.close()
                c.settimeout(None)
                answer(e, c)
            finally:
                os._exit(0)
    except (TimeoutError, FileNotFoundError):
        pass
    try:
        if os.stat(path).st_ino == me:
            os.unlink(path)
    except FileNotFoundError:
        pass


if __name__ == '__main__':
    main(sys.argv[1])
