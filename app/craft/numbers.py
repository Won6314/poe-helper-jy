"""풀이에 넘기는 수의 표와, 푸는 프로그램(solve.cpp)을 부르는 곳. 게임을 모른다.

아이템 = 줄 번호를 정렬해 16비트씩 이은 정수. 줄 번호 = 8 × (줄 표의 자리 + 1) + 표시(분열 1, 훼손 2, 제작 4).
"""
import ctypes, dataclasses, functools, hashlib, math, os, struct, subprocess
from collections import namedtuple
from dataclasses import dataclass, field

import numpy as np

from app import base

PLAIN, LOCK, OFFER, MADE = 0, 1, 2, 4
PLAIN_MARKS = 1 << PLAIN | 1 << LOCK | 1 << OFFER
ERASE, ADD, CHANGE, MARK, RARITY = range(5)
RARITIES = ('Normal', 'Magic', 'Rare')      # 번호가 이 차례다. 레어가 아닌 아이템은 등급을 말하는 줄(side 2, group이 등급) 하나를 더 갖는다
RECORD = struct.Struct('=16siiddd16s16s')
Record = namedtuple('Record', 'key goal action value probability cost example cut')
HERE = os.path.dirname(os.path.abspath(__file__))
SOURCES = ('solve.cpp', 'step.hpp', 'raise.hpp')
FLAGS = ('-std=c++20', '-O3', '-march=native', '-Wall', '-Wextra', '-Werror', '-fPIC', '-shared', '-fopenmp')
WIN = ('-march=x86-64-v3', '-static')     # 윈도우의 것은 다른 PC에서 지으므로 2013년 뒤의 CPU면 되는 명령까지만 쓰고, 딸린 DLL이 없게 한다
THREADS = base.CPUS


@dataclass
class Line:
    side: int               # 0 접두, 1 접미, 2 등급
    group: int              # 같은 묶음은 copies개까지만 함께 붙는다
    copies: int
    marks: int              # 가질 수 있는 표시마다 비트 하나
    weights: list           # 뽑는 통마다의 비중
    members: list = field(default_factory=list)       # 합친 묶음이면 묶음마다의 비중
    levels: list = field(default_factory=list)        # 표의 요구 레벨마다 이 줄이 그 레벨일 몫. 가장 낮은 줄을 지우는 제작이 있을 때만
    same: int = 0           # 0이 아니면, 그 줄(표의 자리 + 1)의 요구 레벨을 더 잘게 아는 것이다. 분열되거나 held인 줄이 다 없어지면 그 줄로 되돌아간다
    held: int = 0           # 가진 아이템에 처음부터 붙어 있는 줄인가. 새로 붙지 않는다


@dataclass(frozen=True)
class Step:
    kind: int
    side: int = -1
    n: int = 1
    flag: int = 0
    exclude: int = 0
    only: int = 0
    minimum: int = 1
    choose: int = 0
    full: int = 0
    destination: int = -1
    pool: int = -1
    count: int = 1
    extra: int = -1
    more: int = 0
    direction_pool: int = -1
    lowest: int = 0         # 요구 레벨이 가장 낮은 줄을 지우나
    rerolls: int = 0        # 후보를 몇 번 다시 뽑을 수 있나
    changes: tuple = ()


@dataclass(frozen=True)
class Action:
    cost: float
    steps: tuple
    minimum: int = 0
    forbid: int = 0
    blocked: tuple = ()
    needs: int = 0
    opened: int = 0
    guess: int = 0          # 출처 없이 추정한 확률이 들었나
    rarities: int = 1 << RARITIES.index('Rare')       # 쓸 수 있는 등급마다 비트 하나


def pack(xs):
    return sum(x << (16 * i) for i, x in enumerate(sorted(xs)))


def codes(k):
    while k:
        yield k & 65535
        k >>= 16


def _row(*xs):
    return ' '.join(map(str, xs))


@dataclass
class Table:
    cap: tuple              # 접두, 접미의 수
    limits: tuple           # 줄 전체, 분열, 훼손, 제작의 수
    lines: list
    actions: list
    ends: dict              # 완성품 -> 목표마다의 값
    strict: tuple = (0,)    # 목표마다: 추정한 확률을 못 쓰나
    root: int = 0           # 이 분열 줄이 다 있는 아이템만 푼다. 0이면 모두
    lower: tuple = ((0, 0), (0, 0))         # 일반과 마법의 접두, 접미의 수. cap은 레어의 것이다
    floor: float = 0        # 값이 이보다 크지 않은 상태는 0으로 친다

    def data(self):
        width, levels = len(self.lines[0].weights), max(len(x.levels) for x in self.lines)
        out = [_row(*self.lower[0], *self.lower[1], *self.cap, len(self.strict), *self.strict, width, levels, len(self.lines), len(self.actions), *self.limits)]
        for x in self.lines:
            assert len(x.weights) == width and all(math.isfinite(w) and w >= 0 for w in x.weights) and len(x.members) in (0, x.copies)
            assert x.side == 2 or len(x.levels) == levels and (not levels or abs(sum(x.levels) - 1) < 1e-9)
            out.append(_row(x.side, x.group, x.copies, x.marks, x.same, x.held, int(bool(x.members)), *x.weights, *(x.levels or [0] * levels)))
            out += [_row(*w) for w in x.members]
        for a in self.actions:
            assert math.isfinite(a.cost) and a.cost > 0 and a.steps
            out.append(_row(a.cost, a.minimum, a.forbid, a.needs, a.opened, a.guess, a.rarities, len(a.blocked), *a.blocked, len(a.steps)))
            for s in a.steps:
                assert s.kind != ADD or 0 <= s.pool < width and -1 <= s.direction_pool < width and (not s.more or 0 <= s.extra < width)
                out.append(_row(*dataclasses.astuple(s)[:-1], len(s.changes)))
                out += [_row(*c) for c in s.changes]
        out.append(str(len(self.ends)))
        out += [_row(k, *v) for k, v in self.ends.items()]
        return ('\n'.join(out) + f'\n0\n{self.root} {self.floor}\n').encode()

    def solve(self, path, mode=0):
        """완성품에서 거꾸로 푼 표를 path에 쓴다"""
        error = library().solve(self.data(), str(path).encode(), mode)
        if error:
            raise RuntimeError(error.decode())


def read(path):
    with open(path, 'rb') as f:
        while chunk := f.read(RECORD.size * 8192):
            for k, g, a, v, p, c, e, d in RECORD.iter_unpack(chunk):
                yield Record(int.from_bytes(k, 'little'), g, a, v, p, c, int.from_bytes(e, 'little'), int.from_bytes(d, 'little'))


@functools.cache
def code_mark():
    h = hashlib.sha256(' '.join(FLAGS).encode())
    for n in SOURCES:
        with open(os.path.join(HERE, n), 'rb') as f:
            h.update(f.read())
    return h.hexdigest()[:16]


def build(out):
    """푸는 프로그램을 짓는다"""
    flags = [f for f in FLAGS if f not in ("-march=native", "-fPIC")] + [*WIN] if base.host.WINDOWS else FLAGS
    got = subprocess.run(["g++", *flags, os.path.join(HERE, "solve.cpp"), "-o", out], capture_output=True, text=True)
    if got.returncode:
        raise RuntimeError(got.stderr[-2000:])


@functools.cache
def library():
    if base.host.WINDOWS:
        so = os.path.join(HERE, f'solve-{code_mark()}.dll')      # 지어 둔 것을 설치할 때 받는다
        if not os.path.exists(so):
            raise base.ToolError('not_set', '제작 풀이 프로그램이 이 판의 것이 아니다', '설치를 다시 돌리면 받는다')
    else:
        so = base.var('craft', code_mark() + '.so')
        if not os.path.exists(so):
            tmp = f'{so}.{os.getpid()}.tmp'
            build(tmp)
            os.replace(tmp, so)
        os.utime(so)
    lib = ctypes.CDLL(so)
    P, I, L, D, S = ctypes.c_void_p, ctypes.c_int, ctypes.c_longlong, ctypes.c_double, ctypes.c_char_p
    for name, back, *given in (
            ('solve', S, S, S, I), ('mirror_check', L, S), ('raise_open', P, S, S, D, I, L, I), ('raise_close', None, P), ('raise_size', L, P), ('raise_expanded', I, P), ('raise_guessed', I, P),
            ('raise_keys', None, P, P), ('raise_solve', L, P, P, D), ('raise_values', None, P, I, P, P), ('raise_first', L, P, I, P, P, P, L),
            ('walk_open', P, S, S, P, P, I, I, L, I), ('walk_close', None, P), ('walk_size', None, P, P), ('walk_read', None, P, P, P, P, P, P), ('exact_open', P, S, P, P, P, I, D, I), ('exact_close', None, P), ('exact_size', L, P), ('exact_read', None, P, P),
            ('raise_flow', L, P, I, I, P, P, P, L), ('raise_outcomes', L, P, I, I, I, P, P, L), ('set_threads', None, I)):
        f = getattr(lib, name)
        f.restype, f.argtypes = back, given
    lib.set_threads(THREADS)
    return lib


def _done(n):
    if n < 0:
        raise RuntimeError('풀이가 멈췄다(까닭은 표준 오류에)')
    return n


@dataclass
class Walked:
    """푼 표가 고른 대로 한 아이템을 여러 번 만들어 본 것. 늘 같은 난수라 같은 물음의 답이 같다"""
    keys: list              # 지나간 상태. 0번이 시작이다
    actions: np.ndarray     # 상태마다 하는 제작. 음수면 끝난 것(완성)
    edges: np.ndarray       # [(앞, 뒤 | -1 버림, 지나간 횟수)]
    spent: np.ndarray       # 한 번마다 쓴 재료비
    done: np.ndarray        # 한 번마다 완성했나


def _given(tables):
    """푼 줄들을 넘기는 꼴 (붙들고 있을 것, 자리들, 수들)"""
    rows = [np.ascontiguousarray(t) for t in tables]
    return rows, (ctypes.c_void_p * len(rows))(*(t.ctypes.data for t in rows)), (ctypes.c_longlong * len(rows))(*map(len, rows))


def walk(table, root, tables, goal, most=200000, runs=20000) -> Walked:
    """tables = 그 목표의 푼 줄(번호 차례)들. 앞의 것부터 찾는다. 지나갈 상태가 most를 넘으면 ValueError"""
    lib, (_rows, at, n), size = library(), _given(tables), np.empty(2, np.int64)
    h = lib.walk_open(table.data(), str(root).encode(), at, n, len(tables), goal, most, runs)
    if not h:
        raise ValueError('따라가 볼 상태가 너무 많다')
    try:
        lib.walk_size(h, size.ctypes.data)
        raw, actions, edges = np.empty((size[0], 2), np.uint64), np.empty(size[0], np.int32), np.empty((size[1], 3), np.int64)
        spent, done = np.empty(runs), np.empty(runs, bool)
        lib.walk_read(h, *(x.ctypes.data for x in (raw, actions, edges, spent, done)))
    finally:
        lib.walk_close(h)
    return Walked([int(lo) | int(hi) << 64 for lo, hi in raw], actions, edges, spent, done)


def exact(table, tables, roots, seldom, most=20000) -> np.ndarray:
    """가진 아이템(roots)마다 가장 나은 길. tables = 줄의 요구 레벨을 잘게 나누지 않고(Line.same) 푼 답, 목표마다 하나(번호 차례).
    -> 처음의 줄(Line.held)이 남은 채로 지나는 상태들의 푼 줄. 값이 0이면 버리는 것이다. 처음의 줄이 다 없어진 뒤와,
    한 번 만들 때 seldom번도 안 지나는 곳은 tables의 답이 그대로 이어진다"""
    lib, (_rows, at, n) = library(), _given(tables)
    h = lib.exact_open(table.data(), at, n, b''.join(k.to_bytes(16, 'little') for k in roots), len(roots), seldom, most)
    if not h:
        raise RuntimeError('풀이가 멈췄다(까닭은 표준 오류에)')
    try:
        out = np.empty(lib.exact_size(h), tables[0].dtype)
        lib.exact_read(h, out.ctypes.data)
    finally:
        lib.exact_close(h)
    return out


class Raiser:
    """가진 아이템 하나에서 앞으로 펼친 것. keys의 0번이 그 아이템이다."""

    def __init__(self, table, root, budget, states, cells, whole=False):
        self._lib, self._h = library(), None
        self._h = self._lib.raise_open(table.data(), str(root).encode(), budget, states, cells, int(whole))
        if not self._h:
            raise RuntimeError('풀이가 멈췄다(까닭은 표준 오류에)')
        self.n, self.expanded, self.actions = self._lib.raise_size(self._h), self._lib.raise_expanded(self._h), len(table.actions)
        raw = ctypes.create_string_buffer(16 * self.n)
        self._lib.raise_keys(self._h, raw)
        self.keys = [int.from_bytes(raw.raw[i:i + 16], 'little') for i in range(0, 16 * self.n, 16)]

    def __del__(self):
        if self._h:
            self._lib.raise_close(self._h)

    def solve(self, sells, heavier=1.0):
        """sells는 keys의 차례대로 팔 값. heavier는 재료비를 몇 배로 무겁게 볼까(예산 안에 들게 할 때)"""
        x = np.ascontiguousarray(sells, float)
        _done(self._lib.raise_solve(self._h, x.ctypes.data, heavier))

    def values(self, goal):
        v, a = np.empty(self.n), np.empty(self.n, np.int32)
        self._lib.raise_values(self._h, goal, v.ctypes.data, a.ctypes.data)
        return v, a

    def first(self, goal):
        """처음에 할 수 있는 제작 {번호: (값, 재료비의 평균)}"""
        i, v, c = np.empty(self.actions, np.int32), np.empty(self.actions), np.empty(self.actions)
        n = _done(self._lib.raise_first(self._h, goal, i.ctypes.data, v.ctypes.data, c.ctypes.data, self.actions))
        return {a: (x, y) for a, x, y in zip(i[:n].tolist(), v[:n].tolist(), c[:n].tolist())}

    def flow(self, goal, action):
        """처음에 action을 하고 그 뒤 가장 나은 대로 했을 때 끝나는 곳: (자리, 확률, 거기까지 쓴 돈의 평균), 추정한 확률을 썼나"""
        i, p, c = np.empty(self.n, np.int32), np.empty(self.n), np.empty(self.n)
        n = _done(self._lib.raise_flow(self._h, goal, action, i.ctypes.data, p.ctypes.data, c.ctypes.data, self.n))
        return i[:n].copy(), p[:n].copy(), c[:n] / p[:n], bool(self._lib.raise_guessed(self._h))

    def outcomes(self, goal, at, action):
        i, p = np.empty(self.n, np.int32), np.empty(self.n)
        n = _done(self._lib.raise_outcomes(self._h, goal, at, action, i.ctypes.data, p.ctypes.data, self.n))
        return i[:n].copy(), p[:n].copy()


if __name__ == "__main__":      # python -m app.craft.numbers build: 윈도우에서 불러 쓸 DLL을 짓는다(.github/workflows)
    import sys
    if sys.argv[1:] == ["build"]:
        build(os.path.join(HERE, f"solve-{code_mark()}.dll"))
    print(library())
