"""대탐험 지도 엔진. 게임 화면(1920x1080 RGB)을 흘려 받아 겹쳐 뜬 반투명 지도만 쌓는다.

    e = Engine(icon_dir); e.frame(그림, 시각) ...; e.state(); e.map(); e.save(파일); Engine.load(파일, icon_dir)

화면 = 배경*(1-가림) + 지도색*가림. 지도 자리마다 (보이는 값, 옆 바닥값)의 합계를 쌓고,
보이는 값이 바닥값과 규칙적으로 어긋난 픽셀만 지도로 남긴다. 좌표는 첫 프레임의 화면 좌표다.
"""
import base64, collections, glob, io, json, os, threading, time
for _k, _v in (('NUMBA_NUM_THREADS', '1'), ('OPENBLAS_NUM_THREADS', '1'), ('MKL_NUM_THREADS', '1')): os.environ.setdefault(_k, _v)     # 게임에 코어를 남긴다
import numpy as np
from numba import njit
from PIL import Image
from scipy import ndimage as nd

X0, Y0, X1, Y1 = 225, 30, 1560, 925          # 붙박이 UI를 뺀 곳
WIDE, TALL, MARGIN = 3200, 2400, 96          # 쌓는 판이 이보다 커질 일은 없다 / 판을 넓힐 때 한 번에 더 두는 폭
CELL = 4                                     # 바닥은 4픽셀 칸으로 재고 부드럽게 늘린다
NC = 11                                      # 합계: 무게, 본 값 3, 바닥값 3, 본*본, 바닥*바닥, 본*바닥, 장 수
EVEN = 200.                                  # 바닥이 얼룩덜룩할수록 바닥값을 못 믿는다: 무게 = EVEN / (EVEN + 둘레 밝기의 분산)
LOAD = .42                                   # 따라가기와 쌓기가 1초에 쓰는 시간의 위쪽(초)
PART = 50                                    # 화면 전체에서 아이콘을 찾을 때 한 프레임에 보는 줄 수(반으로 줄인 화면)
MIN_N, CAP_N = 12, 240                       # 이만큼은 봐야 안다 / 넘으면 반으로 줄여 새 값에 자리를 준다
R = 8                                        # 따라갈 때 견주는 조각의 반지름
EIGHT = np.ones((3, 3), bool)
SPECIAL = ('기폭장치', '체크포인트')
ASK_BOMB = 90                               # 이만큼 쌓고도 폭탄을 못 찾았으면 사람에게 찍어 달라고 한다(걸어서 10초쯤)
SIDES = ('오른쪽', '오른쪽 아래', '아래', '왼쪽 아래', '왼쪽', '왼쪽 위', '위', '오른쪽 위')


# ---------- 따라가기 ----------
@njit(cache=True, fastmath=True, nogil=True, error_model='numpy')
def _like(a, L, j, k):
    n0 = n1 = n2 = np.float32(0); P = 2 * R + 1
    for v in range(P):
        A, B = a[j + v, k * 3:(k + P) * 3], L[v]
        for u in range(P * 3): n0 += A[u] * B[u]; n1 += A[u]; n2 += A[u] * A[u]
    return n0 / np.sqrt(max(n2 - n1 * n1 / (P * P * 3), np.float32(1)))


@njit(cache=True, fastmath=True, nogil=True, error_model='numpy')
def _seek(f, looks, px, py, s, out):
    """짐작한 자리 둘레 s픽셀에서 가장 닮은 곳(소수점까지): 두 칸 걸러 보고 가장 닮은 데서 기어오른다. out: x, y, 닮은 정도(없으면 -1)"""
    r = R + s; n = 2 * s + 1; q = np.empty((n, n), np.float32); a = np.empty((2 * r + 1, (2 * r + 1) * 3), np.float32)
    for i in range(len(px)):
        out[i, 2] = -1
        x, y = px[i], py[i]
        if x - r < X0 + 10 or y - r < Y0 + 15 or x + r >= X1 - 10 or y + r >= Y1 - 10: continue
        for j in range(2 * r + 1):
            A, F = a[j], f[y - r + j, x - r:x + r + 1].reshape(-1)
            for k in range(len(A)): A[k] = F[k]
        q[:] = -2; best, bj, bi = np.float32(-2), 0, 0
        for j in range(0, n, 2):
            for k in range(0, n, 2):
                w = _like(a, looks[i], j, k); q[j, k] = w
                if w > best: best, bj, bi = w, j, k
        while best > .5:
            cj, ci = bj, bi
            for j in range(max(0, cj - 1), min(n, cj + 2)):
                for k in range(max(0, ci - 1), min(n, ci + 2)):
                    if q[j, k] == -2: q[j, k] = _like(a, looks[i], j, k)
                    if q[j, k] > best: best, bj, bi = q[j, k], j, k
            if cj == bj and ci == bi: break
        if best < .75 or bi == 0 or bj == 0 or bi == n - 1 or bj == n - 1: continue
        d = q[bj, bi - 1] + q[bj, bi + 1] - 2 * best; dx = 0. if d == 0 else .5 * (q[bj, bi - 1] - q[bj, bi + 1]) / d
        d = q[bj - 1, bi] + q[bj + 1, bi] - 2 * best; dy = 0. if d == 0 else .5 * (q[bj - 1, bi] - q[bj + 1, bi]) / d
        out[i, 0], out[i, 1], out[i, 2] = x + bi - s + dx, y + bj - s + dy, best


@njit(cache=True, fastmath=True, nogil=True, error_model='numpy')
def _half(f):
    h, w = (Y1 - Y0) // 2, (X1 - X0) // 2
    o = np.empty((h, w * 3), np.float32)
    for y in range(h):
        a, b = f[Y0 + 2 * y], f[Y0 + 2 * y + 1]
        for x in range(w):
            u = X0 + 2 * x
            for c in range(3): o[y, x * 3 + c] = (np.float32(a[u, c]) + a[u + 1, c] + b[u, c] + b[u + 1, c]) * np.float32(.25)
    return o


@njit(cache=True, fastmath=True, nogil=True, error_model='numpy')
def _scan_half(g, T, y0, y1, best, kind):
    """반으로 줄인 화면의 y0~y1줄에서 견본마다 정규 상관이 가장 높은 값과 그 견본. T: 견본, 147값(평균 0, 길이 1)"""
    h, w = g.shape[0], g.shape[1] // 3; p = np.empty(147, np.float32)
    for y in range(max(3, y0), min(h - 3, y1)):
        for x in range(3, w - 3):
            for v in range(7):
                A, B = g[y - 3 + v, (x - 3) * 3:(x + 4) * 3], p[v * 21:v * 21 + 21]
                for u in range(21): B[u] = A[u]
            m = ss = np.float32(0)
            for u in range(147): m += p[u]; ss += p[u] * p[u]
            var = ss - m * m / 147
            if var < 147 * 250: continue
            top = np.float32(0); at = 0
            for k in range(len(T)):
                L = T[k]; z = np.float32(0)
                for u in range(147): z += p[u] * L[u]
                if z > top: top = z; at = k
            best[y, x] = top / np.sqrt(var); kind[y, x] = at


@njit(cache=True, fastmath=True, nogil=True, error_model='numpy')
def _exact(f, best, kind, T, Mk, y0, y1, out, n):
    """반으로 줄인 화면에서 찾은 자리를 제 크기에서 다시 본다. out: 닮은 정도, 견본, x, y. 돌려주는 것: 찾은 수(n에서 이어 센다)"""
    h, w = best.shape
    for y in range(max(14, y0), min(h - 14, y1)):
        for x in range(14, w - 14):
            b = best[y, x]
            if b <= .6 or b < best[y - 2:y + 3, x - 2:x + 3].max(): continue
            k = kind[y, x]; t, m = T[k], Mk[k]; N = tt = np.float32(0); top, X, Y = np.float32(0), 0, 0
            for v in range(17):
                for u in range(51):
                    N += m[v, u]
                    if m[v, u] > 0: tt += t[v, u] * t[v, u] / m[v, u]
            for cy in range(Y0 + 2 * y - 2, Y0 + 2 * y + 3):
                for cx in range(X0 + 2 * x - 2, X0 + 2 * x + 3):
                    n0 = n1 = n2 = np.float32(0)
                    for v in range(17):
                        P = f[cy - 8 + v, cx - 8:cx + 9].reshape(-1); A, B = t[v], m[v]
                        for u in range(51): q = np.float32(P[u]); n0 += q * A[u]; n1 += q * B[u]; n2 += q * q * B[u]
                    z = n0 / np.sqrt(max(n2 - n1 * n1 / N, N * 60) * tt)
                    if z > top: top, X, Y = z, cx, cy
            if top > .8 and n < len(out): out[n, 0], out[n, 1], out[n, 2], out[n, 3] = top, k, X, Y; n += 1
    return n


# ---------- 쌓기 ----------
@njit(cache=True, fastmath=True, nogil=True, error_model='numpy')
def _blur(a, sig):
    """a: 갈래, 줄, 칸. 가장자리는 끝 값을 이어 쓴다"""
    r = max(1, int(np.ceil(2.5 * sig))); k = np.exp(-.5 * (np.arange(-r, r + 1) / sig) ** 2).astype(np.float32); k /= k.sum()
    n, h, w = a.shape; o = np.zeros_like(a); p = np.zeros(w + 2 * r, np.float32); m = p[r:r + w]
    for c in range(n):
        for y in range(h):
            p[:] = 0
            for d in range(-r, r + 1):
                q, A = k[d + r], a[c, min(max(y + d, 0), h - 1)]
                for x in range(w): m[x] += q * A[x]
            p[:r] = m[0]; p[r + w:] = m[w - 1]; O = o[c, y]
            for d in range(2 * r + 1):
                q, A = k[d], p[d:d + w]
                for x in range(w): O[x] += q * A[x]
    return o


@njit(cache=True, fastmath=True, nogil=True, error_model='numpy')
def _cells(f, mask, ix, iy, hole):
    """칸마다 지도가 아닌 픽셀의 색 합 3, 수, 밝기 제곱 합"""
    n = X1 - X0; h, w = (Y1 - Y0 + CELL - 1) // CELL, (n + CELL - 1) // CELL; o = np.zeros((5, h, w), np.float32)
    v = np.zeros((5, w * CELL), np.float32); lo, hi = max(0, -ix - X0), min(n, mask.shape[1] - ix - X0); third = np.float32(1 / 3)
    for y in range(Y0, Y1):
        my = y + iy
        if my < 0 or my >= mask.shape[0]: continue
        F, U, M = f[y, X0:X1], hole[y, X0:X1], mask[my]; s, c0, c1, c2, l = v[3], v[0], v[1], v[2], v[4]
        s[:] = 0
        Q = M[X0 + ix + lo:X0 + ix + hi]; Ul, sl = U[lo:hi], s[lo:hi]
        for x in range(hi - lo): sl[x] = np.float32(((Q[x] & 1) | Ul[x]) == 0)
        for x in range(n): c0[x] = F[x, 0]; c1[x] = F[x, 1]; c2[x] = F[x, 2]
        for x in range(n): t = (c0[x] + c1[x] + c2[x]) * third; l[x] = t * t * s[x]
        for c in range(3):
            A = v[c]
            for x in range(n): A[x] *= s[x]
        gy = (y - Y0) // CELL
        for c in range(5):
            A, O = v[c], o[c, gy]
            for k in range(w): O[k] += A[4 * k] + A[4 * k + 1] + A[4 * k + 2] + A[4 * k + 3]
    o /= np.float32(CELL * CELL)
    return o


@njit(cache=True, fastmath=True, nogil=True, error_model='numpy')
def _floor(g):
    """지도가 아닌 이웃만으로 바닥을 어림한다. 이웃이 모자라면 더 넓게(어림폭 4, 9, 20, 45픽셀). 돌려주는 것: 색 3, 믿을 만한 정도"""
    h, w = g.shape[1:]; H, W = (h + 3) // 4, (w + 3) // 4; G = np.zeros((5, H, W), np.float32)
    for c in range(5):
        for y in range(H):
            for x in range(W): q = g[c, y * 4:y * 4 + 4, x * 4:x * 4 + 4]; G[c, y, x] = q.sum() / q.size
    a, b, c20, c45 = _blur(g, .87), _blur(g, 2.2), _blur(G, 1.15), _blur(G, 2.75); o = np.empty((4, h, w), np.float32); q = np.empty(5, np.float32)
    for y in range(h):
        for x in range(w):
            if a[3, y, x] > .12: p, Y, X = a, y, x
            else: p, Y, X = b, y, x
            if p[3, Y, X] > .12:
                for c in range(5): q[c] = p[c, Y, X]
            else:
                v = min(max((y - 1.5) / 4, 0.), H - 1.); u = min(max((x - 1.5) / 4, 0.), W - 1.); j, i = min(int(v), H - 2), min(int(u), W - 2); v -= j; u -= i
                for big in (c20, c45):
                    for c in range(5): q[c] = (big[c, j, i] * (1 - u) + big[c, j, i + 1] * u) * (1 - v) + (big[c, j + 1, i] * (1 - u) + big[c, j + 1, i + 1] * u) * v
                    if q[3] > .12: break
            z = np.float32(1) / max(q[3], np.float32(1e-4)); r0, r1, r2 = q[0] * z, q[1] * z, q[2] * z; t = (r0 + r1 + r2) / 3
            o[0, y, x], o[1, y, x], o[2, y, x], o[3, y, x] = r0, r1, r2, EVEN / (EVEN + max(q[4] * z - t * t, np.float32(0)))
    return o


@njit(cache=True, fastmath=True, nogil=True, error_model='numpy')
def _add(f, B, S, sx, sy, OX, OY, hole, live, tick):
    """한 장을 지도 자리에 맞춰(소수점까지) 더한다. 지금까지의 규칙에서 크게 튀는 값(불빛, 캐릭터)은 버린다.
    live: 32픽셀 타일마다 1이면 늘, 0이면 네 번에 한 번만 쌓는다. 돌려주는 것: 쌓은 타일의 몫"""
    fx, fy = int(np.floor(sx)), int(np.floor(sy)); u, v = np.float32(sx - fx), np.float32(sy - fy); f32 = np.float32
    CH, CW = S.shape[0], S.shape[2]                    # 판의 (cx, cy) = 화면 (cx-OX+sx, cy-OY+sy)
    x0, x1 = max(X0 + 2, fx - OX), min(X1 - 3, CW - 1 + fx - OX); y0, y1 = max(Y0 + 2, fy - OY), min(Y1 - 3, CH - 1 + fy - OY); n = x1 - x0
    if n <= 0: return 0.
    one, two, three, zero = f32(1), f32(2), f32(3), f32(0); w00, w01, w10, w11 = (one - v) * (one - u), (one - v) * u, v * (one - u), v * u
    gw = B.shape[2]; at = x0 - X0 + float(u) - 1.5; whole = int(np.floor(at)); first = whole // CELL; skip = whole - first * CELL; W = np.array([(j + at - whole) / CELL for j in range(CELL)], f32); groups = (n + skip) // CELL + 1
    t3 = np.empty(3 * n, f32); a = np.empty((3, n), f32); bb = np.empty((4, groups * CELL), f32); row = np.empty((4, groups + 1), f32); work = np.empty((16, n), f32); o = x0 - fx + OX; done = 0
    for y in range(y0, y1):
        cy = y - fy + OY; L = live[cy >> 5]; lazy = (tick + (cy >> 5)) % 4 == 0; run = 0; ready = False
        while run < n:                                       # 이 줄에서 이어진 쌓을 타일 [run, end)
            T = (o + run) >> 5
            if not (L[T] or lazy): run = ((T + 1) << 5) - o; continue
            end = ((T + 1) << 5) - o
            while end < n and (L[T + 1] or lazy): T += 1; end += 32
            end = min(end, n); m = end - run; done += m
            if not ready:
                ready = True; P, Q = f[y, x0:x0 + n + 1].reshape(-1), f[y + 1, x0:x0 + n + 1].reshape(-1)
                for i in range(3 * n): t3[i] = w00 * P[i] + w01 * P[i + 3] + w10 * Q[i] + w11 * Q[i + 3]
                for i in range(n): a[0, i] = t3[3 * i]; a[1, i] = t3[3 * i + 1]; a[2, i] = t3[3 * i + 2]
                g = min(max((y + v - Y0 - 1.5) / CELL, 0.), B.shape[1] - 1.001); j = int(g); t = f32(g - j); r = one - t
                for c in range(4):
                    A, E, R, D = B[c, j], B[c, j + 1], row[c], bb[c]
                    for k in range(groups + 1): i = min(max(first + k, 0), gw - 1); R[k] = A[i] * r + E[i] * t
                    for k in range(groups):
                        p, d = R[k], R[k + 1] - R[k]
                        for i in range(CELL): D[k * CELL + i] = p + d * W[i]
            s = S[cy]; l, r1 = o + run, o + end; s0, s7, s8, s9, cnt = s[0, l:r1], s[7, l:r1], s[8, l:r1], s[9, l:r1], s[10, l:r1]; U = hole[y, x0 + run:x0 + end]
            K, O, V, z, va, vb, cab, sl, far, lim = work[0, :m], work[1, :m], work[2, :m], work[3, :m], work[4, :m], work[5, :m], work[6, :m], work[7, :m], work[8, :m], work[9, :m]
            # 한 번에 한 줄씩 짧은 되풀이로 나눈다. 그래야 여덟 개씩 셈한다
            for i in range(m): z[i] = one / max(s0[i], f32(1e-3))
            for i in range(m): va[i] = s7[i] * z[i]
            for i in range(m): vb[i] = s8[i] * z[i]
            for i in range(m): cab[i] = s9[i] * z[i]
            for c in range(3):
                P, Q, A, D = s[1 + c, l:r1], s[4 + c, l:r1], work[10 + c, :m], work[13 + c, :m]
                for i in range(m): A[i] = P[i] * z[i]
                for i in range(m): D[i] = Q[i] * z[i]
                for i in range(m): va[i] -= A[i] * A[i]
                for i in range(m): vb[i] -= D[i] * D[i]
                for i in range(m): cab[i] -= A[i] * D[i]
            for i in range(m): h = min(max(cab[i] / max(vb[i], one), zero), one); sl[i] = h if vb[i] > f32(30) else one
            for i in range(m): h = max(va[i] - two * sl[i] * cab[i] + sl[i] * sl[i] * vb[i], f32(.5)); h = three * np.sqrt(h) + f32(7); lim[i] = h * h
            far[:] = zero
            for c in range(3):
                A, D, P, Q = work[10 + c, :m], work[13 + c, :m], a[c, run:end], bb[c, skip + run:skip + end]
                for i in range(m): h = P[i] - A[i] - sl[i] * (Q[i] - D[i]); far[i] += h * h
            for i in range(m): V[i] = f32((cnt[i] < f32(8)) | (far[i] < lim[i]))
            for i in range(m): z[i] = f32(U[i] == 0)
            for i in range(m): h = f32(.98) + f32(.02) * V[i]; h = f32(.5) if cnt[i] > f32(CAP_N) else h; O[i] = one + z[i] * (h - one)      # 버려지기만 하면 옛 규칙이 틀린 것이라 조금씩 잊는다
            for i in range(m): K[i] = V[i] * z[i]
            for i in range(m): cnt[i] = cnt[i] * O[i] + K[i]
            wt = bb[3, skip + run:skip + end]
            for i in range(m): K[i] *= wt[i]
            for i in range(m): s0[i] = s0[i] * O[i] + K[i]
            va[:] = zero; vb[:] = zero; cab[:] = zero
            for c in range(3):
                A, D, P, Q = a[c, run:end], bb[c, skip + run:skip + end], s[1 + c, l:r1], s[4 + c, l:r1]
                for i in range(m): P[i] = P[i] * O[i] + K[i] * A[i]
                for i in range(m): Q[i] = Q[i] * O[i] + K[i] * D[i]
                for i in range(m): va[i] += A[i] * A[i]
                for i in range(m): vb[i] += D[i] * D[i]
                for i in range(m): cab[i] += A[i] * D[i]
            for i in range(m): s7[i] = s7[i] * O[i] + K[i] * va[i]
            for i in range(m): s8[i] = s8[i] * O[i] + K[i] * vb[i]
            for i in range(m): s9[i] = s9[i] * O[i] + K[i] * cab[i]
            run = end
    return done / max(1, n * (y1 - y0))


# ---------- 픽셀 판정 ----------
@njit(cache=True, fastmath=True, nogil=True, error_model='numpy')
def _judge(S, wall):
    """0 덜 봄, 1 빈 곳, 2 빈 곳인지 희미한 선인지 가를 수 없는 곳, 3 약한 지도, 4 뚜렷한 지도. wall: 이 섬 선의 (색 3, 가림)"""
    h, w = S.shape[0], S.shape[2]
    o = np.zeros((h, w), np.uint8)
    for y in range(h):
        s = S[y]
        for x in range(w):
            m = s[10, x]
            if m < MIN_N: continue
            z = 1 / s[0, x]; va = s[7, x] * z; vb = s[8, x] * z; cab = s[9, x] * z; d2 = e2 = np.float32(0)
            for c in range(3):
                a, b = s[1 + c, x] * z, s[4 + c, x] * z
                va -= a * a; vb -= b * b; cab -= a * b; d2 += (a - b) ** 2; e2 += (wall[3] * (wall[c] - b)) ** 2
            vb = max(vb, np.float32(0)); sl = min(max(cab / max(vb, np.float32(1)), np.float32(0)), np.float32(1)) if vb > 30 else np.float32(1)
            res = max(va - 2 * sl * cab + sl * sl * vb, np.float32(.5)) / 3
            err = max(np.sqrt(res / max(m / 4, np.float32(1))), np.float32(.6)); diff = np.sqrt(d2 / 3)
            if diff > 5 and diff > 5 * err: o[y, x] = 4
            elif diff > 3 and diff > 3 * err: o[y, x] = 3
            else: z = np.sqrt(e2 / 3); o[y, x] = 1 if z > 3 * err and z - diff > 2 * err else 2
    return o


@njit(cache=True, fastmath=True, nogil=True, error_model='numpy')
def _rest(S, code, mask, oy, ox, live):
    """타일마다 정한다: 모두 넉넉히 봤고 가를 수 없는 데가 없으면 0(드물게 쌓는다). 둘레에 지도가 없는 타일은 덜 봐도 된다"""
    h, w = code.shape; H, W = live.shape; low = np.full((H, W), 1e9, np.float32); vague = np.zeros((H, W), np.int32); size = np.zeros((H, W), np.int32); near = np.zeros((H, W), np.uint8)
    for y in range(h):
        a = (y + oy) >> 5; n = S[y, 10]
        for x in range(w):
            b = (x + ox) >> 5; size[a, b] += 1; low[a, b] = min(low[a, b], n[x])
            if mask[y, x] & 2: near[a, b] = 1
            elif code[y, x] == 2 and not mask[y, x] & 1: vague[a, b] += 1
    for a in range(H):
        for b in range(W):
            if size[a, b] < 1024: live[a, b] = 1; continue
            by = near[max(0, a - 1):a + 2, max(0, b - 1):b + 2].max()
            live[a, b] = 0 if (low[a, b] >= 24 and not by) or (low[a, b] >= 60 and vague[a, b] <= 10) else 1


@njit(cache=True, nogil=True, error_model='numpy')
def _join(code):
    """뚜렷한 픽셀과 이어진 약한 픽셀까지 지도로 본다(8방향)"""
    h, w = code.shape; new = np.zeros((h, w), np.bool_); st = np.empty(h * w, np.int32); n = 0
    for y in range(h):
        for x in range(w):
            if code[y, x] == 4: new[y, x] = True; st[n] = y * w + x; n += 1
    while n:
        n -= 1; y, x = divmod(st[n], w)
        for j in range(max(0, y - 1), min(h, y + 2)):
            for i in range(max(0, x - 1), min(w, x + 2)):
                if code[j, i] == 3 and not new[j, i]: new[j, i] = True; st[n] = j * w + i; n += 1
    return new


@njit(cache=True, nogil=True, error_model='numpy')
def _paint(m, r, val, out):
    """m의 테두리 픽셀마다 반지름 r 원을 out에 val로 칠한다"""
    h, w = m.shape; half = np.array([int(np.sqrt(r * r - d * d)) for d in range(-r, r + 1)])
    for y in range(h):
        for x in range(w):
            if not m[y, x]: continue
            if 0 < y < h - 1 and 0 < x < w - 1 and m[y - 1, x] and m[y + 1, x] and m[y, x - 1] and m[y, x + 1]: continue
            for j in range(max(0, y - r), min(h, y + r + 1)):
                k = half[j - y + r]; out[j, max(0, x - k):min(w, x + k + 1)] = val


def _cover(new):
    """바닥을 잴 때 뺄 곳: 지도 픽셀과, 지도로 둘러싸인 좁은 속(반지름 7로 메움), 그 둘레 2픽셀"""
    big = np.pad(new, 9); a = big.copy(); _paint(big, 7, True, a)
    b = a.copy(); _paint(~a, 7, False, b); b |= big
    c = b.copy(); _paint(b, 2, True, c)
    return c[9:-9, 9:-9]


@njit(cache=True, fastmath=True, nogil=True, error_model='numpy')
def _mend(S, q, old, new):
    """늦게 알아본 지도 픽셀이 그동안 바닥값에 q만큼 섞여 있었다. 
    지도 픽셀에 섞인 것은 자기 색이라 풀어서 바로잡고, 둘레의 빈 픽셀에 섞인 것은 남의 색이라 그만큼 옛 합계를 잊는다"""
    h, w = S.shape[0], S.shape[2]
    for y in range(h):
        s = S[y]; g = min(max((y - 1.5) / CELL, 0.), q.shape[0] - 1.001); j = int(g); v = np.float32(g - j)
        for x in range(w):
            if old[y, x] & 2 or s[0, x] <= 0: continue
            g = min(max((x - 1.5) / CELL, 0.), q.shape[1] - 1.001); i = int(g); u = np.float32(g - i)
            t = min((q[j, i] * (1 - u) + q[j, i + 1] * u) * (1 - v) + (q[j + 1, i] * (1 - u) + q[j + 1, i + 1] * u) * v, np.float32(.6))
            if t < .005: continue
            aa, bb, ab = s[7, x], s[8, x], s[9, x]
            if new[y, x] & 2:
                k = 1 / (1 - t)
                for c in range(1, 4): s[3 + c, x] = (s[3 + c, x] - t * s[c, x]) * k
                s[8, x] = (bb - 2 * t * ab + t * t * aa) * k * k; s[9, x] = (ab - t * aa) * k
            else:
                k = min(max(MIN_N / max(s[10, x], np.float32(MIN_N)), 1 - 4 * t), np.float32(1))
                for c in range(NC): s[c, x] *= k


@njit(cache=True, fastmath=True, nogil=True, error_model='numpy')
def _paints(S, a0):
    """본 값의 평균, 바닥과의 차이, 되살린 지도색(바닥을 뺌), 가림을 재는 재료(바닥의 흩어짐, 바닥과 같이 움직인 만큼)"""
    h, w = S.shape[0], S.shape[2]
    A = np.zeros((h, w, 3), np.uint8); D = np.zeros((h, w, 3), np.int16); M = np.zeros((h, w, 3), np.uint8); V = np.zeros((h, w), np.float32); C = np.zeros((h, w), np.float32)
    for y in range(h):
        s = S[y]
        for x in range(w):
            m = s[0, x]
            if m < .05: continue
            z = 1 / m; vb = s[8, x] * z; cab = s[9, x] * z
            for c in range(3): b = s[4 + c, x] * z; vb -= b * b; cab -= b * s[1 + c, x] * z
            # 바닥이 덜 바뀐 픽셀일수록 섬 전체의 가림 a0에 기댄다
            t = 1 - (cab + 400 * (1 - a0)) / (max(vb, np.float32(0)) + 400); t = min(max(t, np.float32(.25)), np.float32(1)); V[y, x] = max(vb, np.float32(0)); C[y, x] = cab
            for c in range(3):
                a, b = s[1 + c, x] * z, s[4 + c, x] * z
                A[y, x, c] = int(min(max(a, np.float32(0)), np.float32(255))); D[y, x, c] = int(a - b); M[y, x, c] = int(min(max((a - (1 - t) * b) / t, np.float32(0)), np.float32(255)))
    return A, D, M, V, C


# ---------- 아이콘 ----------
@njit(cache=True, fastmath=True, nogil=True, error_model='numpy')
def _scan(A, box, T, Mk):
    """지도에서 견본과 닮은 자리. T: 견본, 줄, 칸*3(평균을 빼고 가림을 곱함)"""
    h, w = A.shape[:2]; K, a, b = T.shape[0], T.shape[1], T.shape[2] // 3
    r = np.zeros((h, w), np.float32); kd = np.zeros((h, w), np.int8)
    N = np.zeros(K, np.float32); tt = np.zeros(K, np.float32)
    for k in range(K):
        for v in range(a):
            for u in range(b * 3):
                N[k] += Mk[k, v, u]
                if Mk[k, v, u] > 0: tt[k] += T[k, v, u] ** 2 / Mk[k, v, u]
    for turn in range(2):                                    # 두 칸 걸러 훑고, 닮은 곳 둘레만 마저 본다
        for y in range(a // 2, h - a // 2 - 1):
            p = np.empty((a, b * 3), np.float32)
            for x in range(b // 2, w - b // 2 - 1):
                if not box[y, x] or (turn == 0) != (y % 2 == 0 and x % 2 == 0): continue
                if turn and max(r[y - y % 2, x - x % 2], r[y - y % 2, x + x % 2], r[y + y % 2, x - x % 2], r[y + y % 2, x + x % 2]) < .3: continue
                for v in range(a):
                    for u in range(b):
                        for c in range(3): p[v, u * 3 + c] = A[y - a // 2 + v, x - b // 2 + u, c]
                for k in range(K):
                    n0 = n1 = n2 = np.float32(0)
                    for v in range(a):
                        t, m, q = T[k, v], Mk[k, v], p[v]
                        for u in range(b * 3): n0 += q[u] * t[u]; g = q[u] * m[u]; n1 += g; n2 += g * q[u]
                    z = n0 / np.sqrt(max(n2 - n1 * n1 / N[k], N[k] * 60) * tt[k])
                    if z > r[y, x]: r[y, x] = z; kd[y, x] = k
    return r, kd


@njit(cache=True, fastmath=True, nogil=True, error_model='numpy')
def _fit(P, T, Mk, use):
    """반 픽셀까지 맞춰 본 (닮은 정도, 진하기, 밝기비, 보인 몫). use: 견줄 픽셀"""
    best = (-1., 0., 0., 0.)
    for s in range(T.shape[0]):
        N = full = np.float32(0); sp = st = np.float32(0)
        for y in range(P.shape[0]):
            for x in range(P.shape[1]):
                m = Mk[s, y, x]; full += m
                if m <= 0 or not use[y, x]: continue
                N += m
                for c in range(3): sp += P[y, x, c] * m; st += T[s, y, x, c] * m
        if N < 12: continue
        sp /= N * 3; st /= N * 3; pp = tt = pt = np.float32(0)
        for y in range(P.shape[0]):
            for x in range(P.shape[1]):
                m = Mk[s, y, x]
                if m <= 0 or not use[y, x]: continue
                for c in range(3):
                    p, t = P[y, x, c] - sp, T[s, y, x, c] - st
                    pp += p * p * m; tt += t * t * m; pt += p * t * m
        r = pt / np.sqrt(pp * tt + 1e-6)
        if r > best[0]: best = (r, pt / tt, sp / max(st, np.float32(1)), N / full)
    return best


@njit(cache=True, fastmath=True, nogil=True, error_model='numpy')
def _behind(A, firm, used, y0, x0, T, Mk, need):
    """(y0, x0) 아이콘 뒤에 일부 가린 아이콘: 이미 찾은 것이 덮지 않은 픽셀만 견준 가장 닮은 (정도, 견본, y, x)"""
    best = (0., 0, 0, 0)
    for y in range(y0 - 15, y0 + 16):
        for x in range(x0 - 15, x0 + 16):
            if (y - y0) ** 2 + (x - x0) ** 2 < 25 or y < 9 or x < 9 or y >= A.shape[0] - 9 or x >= A.shape[1] - 9: continue
            n = 0
            for v in range(-8, 9):
                for u in range(-8, 9): n += firm[y + v, x + u] and not used[y + v, x + u]
            if n < need: continue
            for k in range(T.shape[0]):
                N = sp = st = np.float32(0); m = f = 0
                for v in range(17):
                    for u in range(17):
                        g = Mk[k, v, u]
                        if g <= 0 or used[y - 8 + v, x - 8 + u]: continue
                        m += 1; f += firm[y - 8 + v, x - 8 + u]; N += g
                        for c in range(3): sp += A[y - 8 + v, x - 8 + u, c] * g; st += T[k, v, u, c] * g
                if m < 40 or f < .35 * m: continue
                sp /= N * 3; st /= N * 3; pp = tt = pt = np.float32(0)
                for v in range(17):
                    for u in range(17):
                        g = Mk[k, v, u]
                        if g <= 0 or used[y - 8 + v, x - 8 + u]: continue
                        for c in range(3):
                            a, t = A[y - 8 + v, x - 8 + u, c] - sp, T[k, v, u, c] - st; pp += a * a * g; tt += t * t * g; pt += a * t * g
                z = pt / np.sqrt(pp * tt + 1e-6)
                if z > best[0]: best = (z, k, y, x)
    return best


# ---------- 신뢰도 ----------
@njit(cache=True, nogil=True, error_model='numpy')
def _flood(cell, y, x):
    """cell: 0 빈 곳, 1 벽, 2 모름, 3 아이콘에 가림. 폭탄에서 빈 곳으로만 퍼진다(4방향). 닿은 것: 1 빈 곳, 2 벽, 3 모름, 4 가림"""
    h, w = cell.shape; hit = np.zeros((h, w), np.uint8); st = np.empty(h * w, np.int32); st[0] = y * w + x; n = 1; hit[y, x] = 1
    while n:
        n -= 1; y, x = divmod(st[n], w)
        for d in range(4):
            j, i = y + (d == 0) - (d == 1), x + (d == 2) - (d == 3)
            if j < 0 or i < 0 or j >= h or i >= w or hit[j, i]: continue
            hit[j, i] = cell[j, i] + 1
            if cell[j, i] == 0: st[n] = j * w + i; n += 1
    return hit


def _png(a, bits=False):
    f = io.BytesIO(); im = Image.fromarray(a); (im.convert('1') if bits else im).save(f, 'PNG', compress_level=3); return base64.b64encode(f.getvalue()).decode()


def icons(d):
    """견본 {종류: 그림}. 폴더의 expedition-<종류>.png, 없으면 도우미가 깔아 둔 content-icons.json"""
    ps = sorted(glob.glob(os.path.join(d, 'expedition-*.png'))); j = os.path.join(d, 'content-icons.json')
    if ps: return {os.path.basename(p)[11:-4]: Image.open(p).convert('RGBA') for p in ps}
    if not os.path.exists(j): raise FileNotFoundError(f'견본 아이콘이 없습니다: {d}')
    with open(j, encoding='utf-8-sig') as f: return {k: Image.open(io.BytesIO(base64.b64decode(v))).convert('RGBA') for k, v in sorted(json.load(f)['expedition'].items())}


class _Icon:
    __slots__ = ('x', 'y', 'look', 'k', 'hit', 'miss')

    def __init__(self, x, y, look, k, hit=1): self.x, self.y, self.look, self.k, self.hit, self.miss = x, y, look, k, hit, 0


class Engine:
    def __init__(self, icon_dir):
        self.hand = None                                     # 사람이 찍은 폭탄 자리(지도 좌표). 읽은 것보다 앞선다
        self.shot = np.zeros((1080, 1920, 3), np.uint8); self.hole = np.zeros((1080, 1920), np.uint8); self.holes = []; self.lock = threading.RLock(); self.work = threading.Lock(); self.busy = None; self._icons(icon_dir)
        self.at = self.fault = None; self.t_look = -1e9; self.gap = 1 / 30; self.frames = self.version = 0; self.full = False; self.left = ''; self.known = 0.; self.took = collections.defaultdict(lambda: collections.deque(maxlen=3000)); self._begin()

    def _begin(self):
        self.S = np.zeros((0, NC, 0), np.float32); self.mask = np.zeros((0, 0), np.uint8); self.org = (0, 0)      # 쌓은 합계 / 1 바닥을 잴 때 뺄 곳, 2 지도 픽셀 / 판 왼쪽 위의 지도 좌표
        self.box = None                                      # 본 범위 x0, y0, x1, y1(지도 좌표)
        self.track = []; self.known_icons = []; self.started = self.wide = False; self.lost = 0; self.cur = np.zeros(2); self.vel = np.zeros(2)
        self.t_ok = self.t_add = self.last = self.hunt = None; self.boot = True; self.live = np.ones((0, 0), np.uint8); self.added = self.firm = 0
        self.next_mask = MIN_N; self.next_check = 30; self.wall = np.array([110, 110, 112, .5], np.float32)

    # --- 견본 ---
    def _icons(self, d):
        self.T = {}; self.body = {}                          # body: 그림이 차지하는 자리. 견본에서 옅은 픽셀(투명도 110 이하)은 견주지 않고 자리로만 친다
        for k, im in icons(d).items():
            if im.width == im.height: im = im.resize((17, 17), Image.LANCZOS)
            a = np.asarray(im, np.float32); self.body[k] = a[..., 3] > 0; self.T[k] = (a[..., :3], np.where(a[..., 3] > 110, (a[..., 3] / 255) ** 2, 0).astype(np.float32))
        self.names = [k for k in self.T if k not in SPECIAL]
        def pack(ks):
            t, m = np.stack([self.T[k][0] for k in ks]), np.repeat(np.stack([self.T[k][1] for k in ks])[..., None], 3, 3)
            i, j = (min(int(q[0]), n - 1 - int(q[-1])) for q, n in ((np.flatnonzero(m[0].any((1, 2))), m.shape[1]), (np.flatnonzero(m[0].any((0, 2))), m.shape[2])))
            if len(ks) == 1: t, m = (v[:, i:v.shape[1] - i, j:v.shape[2] - j] for v in (t, m))      # 견주지 않는 둘레는 훑지 않는다. 가운데는 그대로다
            t = (t - (t * m).sum((1, 2, 3), keepdims=True) / m.sum((1, 2, 3), keepdims=True)) * m
            return t.reshape(*t.shape[:2], -1).copy(), m.reshape(*m.shape[:2], -1).copy()
        self.packs = [(self.names, *pack(self.names))] + [([k], *pack([k])) for k in SPECIAL]
        half = []
        for k in self.names:
            t, m = self.T[k]; q = np.where(m[..., None] > 0, t, 40); q = np.pad(q, ((0, 1), (0, 1), (0, 0)), mode='edge').reshape(9, 2, 9, 2, 3).mean((1, 3))[1:8, 1:8].ravel(); q = q - q.mean(); half.append(q / np.linalg.norm(q))
        self.half = np.array(half, np.float32)
        self.fine = {}                                       # 0.25픽셀씩 민 견본 49개
        for k, (t, m) in self.T.items():
            v = [(dy, dx) for dy in np.arange(-.75, .8, .25) for dx in np.arange(-.75, .8, .25)]
            mm = np.stack([nd.shift(np.pad(m, 1), s, order=1) for s in v]).astype(np.float32); mm[mm <= .3] = 0
            tt = np.stack([np.dstack([nd.shift(np.pad(t[..., c], 1), s, order=1) for c in range(3)]) for s in v]).astype(np.float32); self.fine[k] = (tt, mm)

    # --- 따라가기 ---
    def _sweep(self, f, dt):
        """화면 전체에서 아이콘을 찾는다. 한 장을 떠 두고 여러 프레임에 나눠 본다. 다 본 프레임에만 [닮은 정도, 종류, x, y]들을 돌려주고 그때까지는 None"""
        h = self.hunt
        if h is None:
            if self.at - self.t_look < .3: return None
            self.shot[:] = f; g = _half(self.shot); s = g.shape[0], g.shape[1] // 3; self.hunt = [g, np.zeros(s, np.float32), np.zeros(s, np.int8), 0, self.cur.copy(), self.lost, np.zeros((400, 4)), 0]; return None
        g, best, kind, y, _, _, out, n = h; to = y + int(PART * dt); _scan_half(g, self.half, y, to, best, kind); h[7] = _exact(self.shot, best, kind, *self.packs[0][1:], y - 3, to - 3, out, n); h[3] = to
        if to < len(g) + 3: return None
        self.hunt = None; self.t_look = self.at; keep = []
        for v, k, x, y in sorted(out[:h[7]].tolist(), reverse=True):
            if all(np.hypot(x - q[2], y - q[3]) > 10 for q in keep): keep.append((v, self.names[int(k)], int(x), int(y)))
        return keep

    def _patch(self, f, x, y):
        x, y = int(round(x)), int(round(y))
        return f[y - R:y + R + 1, x - R:x + R + 1].astype(np.float32) if x - R >= X0 + 10 and y - R >= Y0 + 15 and x + R < X1 - 10 and y + R < Y1 - 10 else None

    def _learn(self, seen, cur):
        for v, k, x, y in seen:
            mx, my = x - cur[0], y - cur[1]; p = self._patch(self.shot, x, y)
            if p is not None and all(np.hypot(i.x - mx, i.y - my) >= 11 for i in self.track): self.track.append(_Icon(mx, my, p, k))

    def _again(self, seen):
        """놓친 뒤: 보이는 아이콘들과 아는 아이콘들이 가장 많이 겹치는 밀림. 넷 이상 맞아야 한다"""
        base = [(i.k, i.x, i.y) for i in self.track] + [(q[0], q[1], q[2]) for q in self.known_icons]
        d = np.array([(x - a, y - b) for _, k, x, y in seen for n, a, b in base if n == k])
        if len(d) < 4: return None
        near = np.hypot(d[:, None, 0] - d[None, :, 0], d[:, None, 1] - d[None, :, 1]) < 2.5; b = near.sum(1).argmax(); s = np.median(d[near[b]], 0)
        hit = sum(any(k == n and np.hypot(x - a - s[0], y - c - s[1]) < 3 for n, a, c in base) for _, k, x, y in seen)
        return s if hit >= max(4, .4 * len(seen)) else None

    def _follow(self, f, now, add):
        dt = 1. if self.at is None else min(max((now - self.at) * 30, .2), 6.); self.at = now
        if self.started and self.lost > 8 and self.added < MIN_N: self._begin()      # 아이콘 비슷한 것들에 속아 시작했다. 처음부터 다시
        if not self.started or self.lost > 8:                # 처음이거나 오래 놓침: 화면 전체에서 찾는다
            seen = self._sweep(f, dt)
            if seen is None: return False
            if not self.started:
                if len(seen) < 8: return False
                self.started = True; s = np.zeros(2)
            else:
                s = self._again(seen)
                if s is None: return False
            self.cur, self.vel, self.lost, self.wide = np.array(s, float), np.zeros(2), 6, True      # 찾는 동안 밀렸으니 다음 장에서 둘레를 넓게 본다
            if add or not self.track: self._learn(seen, self.cur)
            return False
        g = self.cur + self.vel * dt; s = 6 if self.lost == 0 else min(6 + 4 * self.lost, 30); T = self.track
        if self.wide: s, self.wide = 48, False
        if s > 10: T = sorted((i for i in T if X0 + 70 < i.x + g[0] < X1 - 70 and Y0 + 70 < i.y + g[1] < Y1 - 70), key=lambda i: -i.hit)[:14]      # 넓게 볼 때는 믿을 만한 몇 개만
        if not T: self.lost += 1; return False
        px = np.array([round(i.x + g[0]) for i in T], np.int64); py = np.array([round(i.y + g[1]) for i in T], np.int64); out = np.zeros((len(T), 3))
        L = np.stack([i.look for i in T]).reshape(len(T), -1); L = L - L.mean(1, keepdims=True); L /= np.linalg.norm(L, axis=1, keepdims=True) + 1e-6
        _seek(f, L.reshape(len(T), 2 * R + 1, -1).astype(np.float32), px, py, s, out)
        got = np.flatnonzero(out[:, 2] > 0); ok = None
        if len(got) >= 4:
            a = np.array([(out[i, 0] - T[i].x, out[i, 1] - T[i].y) for i in got]); near = np.hypot(a[:, None, 0] - a[None, :, 0], a[:, None, 1] - a[None, :, 1]) < 1.5; same = near[near.sum(1).argmax()]
            if same.sum() >= max(4, .4 * len(got)): ok = np.median(a[same], 0)
        if ok is None: self.lost += 1; self.vel *= .5; return False
        self.vel = .5 * self.vel + .5 * (ok - self.cur) / dt if self.lost == 0 else np.zeros(2)
        self.lost = 0; self.cur = ok; self.t_ok = now; self.firm += 1
        for i, z in zip(got, same):
            if z:
                T[i].hit += 1; p = self._patch(f, T[i].x + ok[0], T[i].y + ok[1]) if add else None
                if p is not None: T[i].look = T[i].look + .05 * (p - T[i].look)
            elif add: T[i].miss += 1
        self.track = [i for i in self.track if i.miss <= 8 + i.hit * .5]
        if self.hunt and self.hunt[5] > 0: self.hunt = None      # 놓친 동안 뜬 것이라 자리를 모른다
        if add and not self.known_icons:                     # 지도에서 아이콘을 떼어 내기 전까지만 화면에서 더 찾는다
            at = self.hunt and self.hunt[4]; seen = self._sweep(f, dt)
            if seen: self._learn(seen, at)
        return True

    # --- 받기 ---
    def cover(self, rects):
        """화면에서 게임이 아닌 자리(우리 창) [x0, y0, x1, y1]. 여기는 쌓지 않는다"""
        rects = sorted([max(0, int(v)) for v in q] for q in rects)
        if rects == self.holes: return
        with self.lock:
            self.holes = rects; self.hole = np.zeros((1080, 1920), np.uint8)
            for x0, y0, x1, y1 in rects: self.hole[max(0, y0 - 3):y1 + 3, max(0, x0 - 3):x1 + 3] = 1

    def frame(self, f, now=None, add=True):
        """f: 1080x1920x3 uint8 RGB(이어진 배열), now: 초, add: 거짓이면 따라가기만 한다(게임 위에 우리 표시가 떠 있거나 밀렸을 때)"""
        now = time.time() if now is None else now
        with self.lock:
            t = time.perf_counter(); self.frames += 1; gap = 1 / 30 if self.at is None else min(max(now - self.at, 1 / 30), .2)
            ok = self._follow(f, now, add); self.took['follow'].append(time.perf_counter() - t); self.gap += .1 * (gap - self.gap)
            if not ok or not add or self.firm < 5 or not (self.last is None or (np.hypot(*(self.cur - self.last)) >= 3 and now - self.t_add >= self._pace())): return
            t = time.perf_counter(); self._stack(f); self.last = self.cur.copy(); self.t_add = now; self.took['add'].append(time.perf_counter() - t)
            if (self.added >= self.next_mask or self.added >= self.next_check) and not (self.busy and self.busy.is_alive()): self.busy = threading.Thread(target=self._chores, daemon=True); self.busy.start()

    def _pace(self):
        """다음에 쌓기까지 둘 사이(초). 요즘 실제로 걸린 시간으로 따라가기와 쌓기가 1초에 LOAD초를 넘지 않게 맞춘다"""
        mid = lambda k: float(np.median(list(self.took[k])[-15:]))
        return .095 if len(self.took['add']) < 5 else min(max(.095, mid('add') / max(LOAD - mid('follow') / self.gap, .1)), .5)      # 처음 몇 번은 준비가 섞여 길다

    def _chores(self):
        """오래 걸리는 일(가림 고치기, 아이콘과 신뢰도)은 따로 돌아 따라가기를 멈추지 않는다"""
        try:
            if self.added >= self.next_mask:
                with self.work: t = time.perf_counter(); self._remask(); self.took['mask'].append(time.perf_counter() - t)
            if self.added >= self.next_check: self.next_check = self.added + 40; self._check()
            self.fault = None
        except Exception as x: self.fault = f'지도를 읽지 못했습니다: {x!r}'

    def _stack(self, f):
        sx, sy = self.cur; b = [int(X0 - sx) - 1, int(Y0 - sy) - 1, int(X1 - sx) + 2, int(Y1 - sy) + 2]
        if self.box: b = [min(b[0], self.box[0]), min(b[1], self.box[1]), max(b[2], self.box[2]), max(b[3], self.box[3])]
        if b[2] - b[0] > WIDE or b[3] - b[1] > TALL: return
        self.box = b; self._room(); ox, oy = -self.org[0], -self.org[1]; g = _cells(f, self.mask, ox - int(round(sx)), oy - int(round(sy)), self.hole)
        if self.boot:                                        # 지도를 아직 모르니 자기 둘레 칸(3x3)만 빼고 5x5 칸으로 잰다
            k = lambda n: np.stack([nd.uniform_filter(g[c], n, mode='nearest') for c in range(4)]) * n * n
            q = k(5) - k(3); B = np.ones(q.shape, np.float32); B[:3] = q[:3] / np.maximum(q[3], 1e-4)
        else: B = _floor(g)
        _add(f, B, self.S, float(sx), float(sy), ox, oy, self.hole, self.live, self.added); self.added += 1; self.version += 1

    def _room(self):
        """본 범위가 판을 넘으면 판을 넓힌다"""
        x0, y0, x1, y1 = self.box; (ox, oy), (h, w) = self.org, self.mask.shape
        if h and ox <= x0 and oy <= y0 and x1 <= ox + w and y1 <= oy + h: return
        a0, b0 = (min(ox, x0 - MARGIN * (x0 < ox)), min(oy, y0 - MARGIN * (y0 < oy))) if h else (x0 - 8, y0 - 8)
        a1, b1 = (max(ox + w, x1 + MARGIN * (x1 > ox + w)), max(oy + h, y1 + MARGIN * (y1 > oy + h))) if h else (x1 + 8, y1 + 8)
        a0, b0 = a0 // 32 * 32, b0 // 32 * 32                # 타일이 어긋나지 않게
        S = np.zeros((b1 - b0, NC, a1 - a0), np.float32); live = np.ones(((b1 - b0) // 32 + 2, (a1 - a0) // 32 + 2), np.uint8); i, j = (oy - b0) // 32, (ox - a0) // 32
        if h: q = self.live[:live.shape[0] - i, :live.shape[1] - j]; live[i:i + q.shape[0], j:j + q.shape[1]] = q
        m = np.zeros((b1 - b0, a1 - a0), np.uint8); q = np.s_[oy - b0:oy - b0 + h, ox - a0:ox - a0 + w]
        S[q[0], :, q[1]] = self.S; m[q] = self.mask; self.S, self.mask, self.org, self.live = S, m, (a0, b0), live

    def _at(self): (x0, y0, x1, y1), (ox, oy) = self.box, self.org; return slice(y0 - oy, y1 - oy), slice(x0 - ox, x1 - ox)

    def _remask(self):
        with self.lock: box, (y, x) = self.box, self._at(); S, old = self.S[y, :, x], self.mask[y, x].copy(); boot = self.boot
        code = _judge(S, self.wall); new = _join(code)       # 쌓는 도중에 읽어도 몇 픽셀이 한 장 어긋날 뿐이다
        hard = new | ((old & 2 > 0) & (code != 1)); m = _cover(hard) | (hard * np.uint8(2))      # 한 번 지도로 본 픽셀은 빈 곳이 확실해질 때까지 바닥에서 뺀다
        h, w = m.shape; H, W = -(-h // CELL), -(-w // CELL); cell = lambda a: nd.gaussian_filter(np.pad(a, ((0, H * CELL - h), (0, W * CELL - w))).reshape(H, CELL, W, CELL).mean((1, 3), dtype=np.float32), .87)
        q = None if boot else cell(m & ~old & 1) / np.maximum(cell(1 - (old & 1)), .12)
        with self.lock:
            y, x = slice(box[1] - self.org[1], box[3] - self.org[1]), slice(box[0] - self.org[0], box[2] - self.org[0]); S = self.S[y, :, x]      # 그새 판이 넓어졌을 수 있다
            if boot: self.S[:] = 0; self.boot = False        # 첫 가림은 거친 바닥으로 얻은 것이라 합계를 버리고 다시 쌓는다
            else: _mend(S, q, old, m)
            self.mask[y, x] = m; self.next_mask = self.added + (MIN_N if self.added < 60 else 25); _rest(S, code, m, y.start, x.start, self.live)
        p = np.argwhere(new[::3, ::3])                       # 이 섬 선의 색과 가림(선이 있어도 못 알아볼 곳을 가를 때 쓴다)
        if len(p) > 200 and not boot:
            q = S[p[:, 0] * 3, :, p[:, 1] * 3]; q = q[q[:, 10] >= 20]; q = q[:, 1:] / q[:, :1]; vb = q[:, 7] - (q[:, 3:6] ** 2).sum(1); q, vb = q[vb > 200], vb[vb > 200]
            if len(q) > 200:
                al = np.clip(1 - (q[:, 8] - (q[:, :3] * q[:, 3:6]).sum(1)) / vb, 0, 1); z = al > np.median(al); a = float(np.median(al[z]))
                self.wall = np.array([*np.clip(np.median(q[z, :3] - (1 - a) * q[z, 3:6], 0) / a, 0, 255), a], np.float32)

    # --- 지도 읽기 ---
    def _read(self):
        """쌓은 것에서 지도 픽셀, 아이콘, 지형을 가른다. 쌓는 도중에 읽어도 몇 픽셀이 한 장 어긋날 뿐이라 받기를 막지 않는다"""
        with self.lock: Y, X = y, x = self._at(); full, wall, version, org = self.S, self.wall, self.version, self.org
        S = full[y, :, x]; code = _judge(S, wall); some = code == 4; a, b = (np.flatnonzero(some.sum(i) > 2) for i in (1, 0))
        if len(a) and len(b):                                # 지도가 있는 데만 본다
            y = slice(y.start + max(0, int(a[0]) - 40), y.start + min(code.shape[0], int(a[-1]) + 41)); x = slice(x.start + max(0, int(b[0]) - 40), x.start + min(code.shape[1], int(b[-1]) + 41))
            code = code[y.start - Y.start:y.stop - Y.start, x.start - X.start:x.stop - X.start].copy(); S = full[y, :, x]
        A, D, M, V, C = _paints(S, wall[3]); org = (x.start + org[0], y.start + org[1])
        new = _join(code)
        got, unk, layer = self._pick(A, D, new, V, C)
        lab, n = nd.label(new & ~layer, EIGHT); size = np.bincount(lab.ravel(), minlength=n + 1); near = np.bincount(lab.ravel(), nd.binary_dilation(layer, EIGHT, iterations=3).ravel(), n + 1)
        crumb = (near >= .7 * size) & (size < 60); crumb[0] = False; layer |= crumb[lab]      # 아이콘에 붙은 테두리 부스러기는 아이콘 몫
        big = size >= 14; big[0] = False; terr = big[lab] & ~layer
        return dict(version=version, o=org, code=code, terr=terr, layer=layer, got=got, unk=unk, M=M, A=A)

    def _pick(self, A, D, new, V, C):
        """아이콘은 불투명하고(가림 0.84~0.99) 지형은 비친다(0.7 아래). 닮은 정도와 함께 이것으로 가른다"""
        h, w = new.shape; con = np.abs(D).max(-1); hits = []; mean = lambda a, n: nd.uniform_filter(a, n, output=np.float32, mode='constant')
        busy = mean((con > 25).astype(np.float32), 13) > .15; v = mean(V, 11); solid = (v < 30) | (mean(C, 11) < .4 * v)
        for ks, t, m in self.packs:
            r, kd = _scan(A, busy if ks[0] in SPECIAL else busy & solid, t, m)
            for y, x in np.argwhere((r > .5) & (nd.maximum_filter(r, 5) == r)): hits.append((float(r[y, x]), ks[kd[y, x]], int(x), int(y)))
        pad = lambda a: np.pad(a, ((24, 24), (24, 24)) + ((0, 0),) * (a.ndim - 2))
        Af = pad(A); V, C = pad(V), pad(C); firm = pad(con > 25) & ((V < 30) | (C < .5 * V)); used = np.zeros(V.shape, bool)
        def fit(k, x, y, over=None):                         # over: 다른 그림이 덮은 자리. 거기는 빼고 견준다
            t, m = self.fine[k]; a, b = m.shape[1:]; q = np.s_[y + 24 - a // 2:y + 24 - a // 2 + a, x + 24 - b // 2:x + 24 - b // 2 + b]; see = np.ones((a, b), bool) if over is None else ~over[q]
            g = see & (np.pad(self.T[k][1], 1) > .5); v = V[q][g].sum(); return (*_fit(Af[q].astype(np.float32), t, m, see), 1. if v < 30 * g.sum() else 1 - C[q][g].sum() / v)
        def stamp(k, x, y): m = nd.binary_dilation(np.pad(self.body[k] if k == '기폭장치' else self.T[k][1] > 0, 1)); a, b = m.shape; used[y + 24 - a // 2:y + 24 - a // 2 + a, x + 24 - b // 2:x + 24 - b // 2 + b] |= m
        cand = []; text = np.zeros(V.shape, bool)
        for r0, k, x, y in sorted(hits, key=lambda q: q[1] == '기폭장치'):      # 폭탄은 맨 뒤에: '체크포인트' 글자가 섬마다 다른 데를 가린다
            q = fit(k, x, y)
            if k == '기폭장치':
                v, u, x, y = max((fit(k, x + i, y + j, text), -i * i - j * j, x + i, y + j) for i in (-1, 0, 1) for j in (-1, 0, 1)); q = v if v[3] >= .35 and v[0] > q[0] else q
            elif k == '체크포인트' and q[0] >= .6: text[y + 17:y + 32, x + 1:x + 48] = True
            # 글자는 밝은 바탕에서 옅어 0.72까지 떨어진다. 글자가 아닌 데는 0.42가 가장 높았다(섬 셋)
            if q[0] >= (.6 if k == '체크포인트' else .72) and q[1] >= .53 and q[2] >= .75 and q[4] >= (.5 if k in SPECIAL else .75): cand.append((q[0], q[1], k, x, y))
        cand.sort(reverse=True); usual = {k: np.median([c[1] for c in cand if c[2] == k and c[0] >= .8] or [1]) for k in self.T}; got = []
        for r, g, k, x, y in cand:                           # 같은 종류는 진하기가 한결같다
            d = min([np.hypot(x - q[2], y - q[3]) for q in got], default=99)
            if k == '기폭장치' and any(q[1] == k for q in got): continue      # 섬에 하나뿐이다
            if d < 6 or g < (.6 if r > .85 else .75) * usual[k] or (r < .8 and d > 16 and k != '체크포인트'): continue
            if d < 14 and k not in SPECIAL:                  # 먼저 찾은 것과 겹치면 드러난 데만 다시 본다
                q = fit(k, x, y, used)
                if q[0] < .8 or q[3] < .3 or q[4] < .7: continue
            got.append((r, k, x, y)); stamp(k, x, y)
        t, m = np.stack([self.T[k][0] for k in self.names]), np.stack([self.T[k][1] for k in self.names]); todo = [q for q in got if q[1] not in SPECIAL]
        while todo:                                          # 다른 아이콘에 일부 가린 것
            _, _, x0, y0 = todo.pop(); r, k, y, x = _behind(Af, firm, used, y0 + 24, x0 + 24, t, m, 28)
            if r < .75: continue
            k = self.names[k]; q = fit(k, x - 24, y - 24, used)
            if q[0] > .9 and q[1] > .6 * usual[k] and q[3] > .28 and q[4] > .75: more = (q[0], k, x - 24, y - 24); got.append(more); stamp(*more[1:]); todo.append(more)
        layer = np.zeros((h + 48, w + 48), bool)
        for r, k, x, y in got:
            x, y = x + 24, y + 24
            if k == '체크포인트':
                layer[y - 6:y + 7, x - 22:x + 23] = True      # 글자 한 줄과 푸른 기둥
                q = np.s_[y - 15:y + 21, x - 15:x + 16]; d = np.pad(D, ((24, 24), (24, 24), (0, 0)))[q]; c = np.abs(d).max(-1); p = (c > 20) & (d[..., 2] - d[..., 0] > 18); p[:, 6:-6] |= (c[:, 6:-6] > 45) & (Af[q][:, 6:-6].min(-1) > 150); layer[q] |= nd.binary_dilation(p, EIGHT); continue
            m = self.body[k] if k == '기폭장치' else self.T[k][1] > 0; m = nd.binary_dilation(np.pad(m, 1)); a, b = m.shape; layer[y - a // 2:y - a // 2 + a, x - b // 2:x - b // 2 + b] |= m
        layer = layer[24:-24, 24:-24].copy()
        return got, self._strange(D, new, V[24:-24, 24:-24], C[24:-24, 24:-24], layer), layer

    def _strange(self, D, new, V, C, layer):
        """견본에 없는데 아이콘처럼 작고 불투명하며 따로 떨어진 덩이. 찾으면 layer에 넣는다"""
        lab, n = nd.label(new & ~layer, EIGHT); unk = []
        for i, sl in enumerate(nd.find_objects(lab), 1):
            m = lab[sl] == i; a, b = m.shape
            if not (8 <= a <= 21 and 8 <= b <= 21 and m.sum() >= 50 and m.mean() > .5): continue
            d = D[sl]; core = m & (np.abs(d).max(-1) > 34); v = V[sl][core].sum()
            if core.sum() < 28 or v < 30 * core.sum(): continue
            dense = 1 - C[sl][core].sum() / v; hue = (d[core].max(-1) - d[core].min(-1)).mean()
            if not (.8 if hue > 12 else .9) < dense < 1.2: continue      # 빛깔이 없으면 더 불투명해야 아이콘으로 본다
            y0, x0 = sl[0].start, sl[1].start; unk.append((x0 + b // 2, y0 + a // 2)); q = np.s_[max(0, y0 - 2):y0 + a + 2, max(0, x0 - 2):x0 + b + 2]
            layer[q] |= nd.binary_dilation(lab[q] == i, iterations=2)
        return unk

    # --- 신뢰도 ---
    def _check(self):
        """지도를 읽어 폭탄에서 갈 수 있는 곳을 재고, 읽은 것을 돌려준다"""
        with self.work:
            t = time.perf_counter(); z = self._read(); self._reach(z); ox, oy = z['o']
            with self.lock:
                self.full, self.known, self.left = z['sure']; self.known_icons = [(k, x + ox, y + oy) for r, k, x, y in z['got'] if k not in SPECIAL]
                for r, k, x, y in z['got']:                  # 깨끗한 아이콘 모습을 따라가기에 보탠다
                    if k in SPECIAL or r < .85 or any(np.hypot(i.x - x - ox, i.y - y - oy) < 11 for i in self.track): continue
                    p = z['A'][y - R:y + R + 1, x - R:x + R + 1]
                    if p.shape == (17, 17, 3): self.track.append(_Icon(float(x + ox), float(y + oy), p.astype(np.float32), k))
            self.took['check'].append(time.perf_counter() - t); return z

    def _reach(self, z):
        code, terr, layer = z['code'], z['terr'], z['layer']; bomb = next(((x, y) for r, k, x, y in z['got'] if k == '기폭장치'), None); hand = self.hand
        if hand: bomb = tuple(int(np.clip(round(hand[i]) - z['o'][i], 13, code.shape[1 - i] - 14)) for i in (0, 1))
        cell = np.where((code == 0) | (code == 2), 2, 0).astype(np.uint8); cell[layer] = 0
        hl, n = nd.label(layer, EIGHT); t = np.unique(hl[nd.binary_dilation(terr, EIGHT, iterations=2) & layer]); hid = np.isin(hl, t[t > 0]); cell[hid] = 3
        rim = (cell == 2) & (code == 2) & nd.binary_dilation(terr, EIGHT); cell[rim] = 3; cell[terr] = 1      # 선의 옅은 가장자리. 지나가지는 못하되 모름으로 세지 않는다
        z['cell'], z['bomb'], z['hidden'] = cell, bomb, hid | (cell == 2) | (rim & nd.binary_closing(terr, EIGHT))
        if bomb is None: z['sure'] = False, 0., '폭탄'; return
        l, n = nd.label(cell == 2, EIGHT); few = np.bincount(l.ravel(), minlength=n + 1) < 14; few[0] = False; cell[few[l]] = 0      # 지형으로도 안 치는 크기의 모름 부스러기는 끝을 가를 때 세지 않는다
        q = cell[bomb[1] - 12:bomb[1] + 13, bomb[0] - 12:bomb[0] + 13]; q[(q == 3) | (hand is not None)] = 0       # 폭탄 둘레는 폭탄 그림이 가린 것뿐이다. 사람이 찍었으면 그림을 벽으로 잘못 읽은 것도 있다
        hit = _flood(cell, bomb[1], bomb[0]); z['hit'] = hit; wall, unk = (hit == 2).sum(), (hit == 3)
        edge = hit[0].tolist() + hit[-1].tolist() + hit[:, 0].tolist() + hit[:, -1].tolist(); n = int(unk.sum()) + edge.count(1)
        left = ''
        if n:
            ys, xs = np.nonzero(unk) if unk.any() else np.nonzero(hit == 1); yy, xx = np.nonzero(hit == 1); a = np.arctan2(ys - yy.mean(), xs - xx.mean())
            left = SIDES[int(np.bincount(np.rint(a / (np.pi / 4)).astype(int) % 8, minlength=8).argmax())]
        z['sure'] = n == 0, round(float(wall / max(wall + n, 1)), 3), left

    # --- 내는 것 ---
    def state(self):
        s = self.cur; v = self.vel
        return dict(at=self.t_ok, tracking=self.started and self.lost == 0, shift=[round(float(s[0]), 2), round(float(s[1]), 2)], speed=[round(float(v[0]), 2), round(float(v[1]), 2)],
                    frames=self.frames, added=self.added, full=self.full, left=self.left, known=self.known)

    def map(self):
        if self.box is None: return None
        z = self._check()
        terr = z['terr']; ys, xs = np.nonzero(terr)
        if not len(ys): return None
        x0, y0 = max(0, int(xs.min()) - 15), max(0, int(ys.min()) - 15); s = np.s_[y0:int(ys.max()) + 16, x0:int(xs.max()) + 16]; T = terr[s]; ox, oy = z['o'][0] + x0, z['o'][1] + y0
        im = np.zeros((*T.shape, 4), np.uint8); im[..., :3] = z['M'][s]; im[..., 3] = 255; im[~T] = 0
        lab, n = nd.label(T, EIGHT); lb = np.zeros((*T.shape, 3), np.uint8); lb[..., 0] = lab & 255; lb[..., 1] = lab >> 8
        at = lambda x, y: [float(x + z['o'][0]), float(y + z['o'][1])]
        return dict(version=z['version'], origin=[int(ox), int(oy)], w=T.shape[1], h=T.shape[0], terrain=_png(im), chunks=_png(lb), hidden=_png(z['hidden'][s], True),
                    icons=[[k, *at(x, y)] for r, k, x, y in z['got'] if k not in SPECIAL], unknown=[at(*q) for q in z['unk']], bomb=next((at(x, y) for r, k, x, y in z['got'] if k == '기폭장치'), None))

    # --- 껐다 켜기 ---
    def save(self, path):
        with self.work:
            if self.box is None: return
            y, x = self._at(); S = self.S[y, :, x]; n = np.maximum(S[:, :1], .05); q = np.empty(S.shape, np.float32); q[:, 0] = S[:, 0]; q[:, 10] = S[:, 10]; q[:, 1:7] = S[:, 1:7] / n     # 평균과 흩어짐으로 바꾸면 반 크기로도 값이 산다
            A, B = S[:, 1:4] / n, S[:, 4:7] / n; q[:, 7] = S[:, 7] / n[:, 0] - (A * A).sum(1); q[:, 8] = S[:, 8] / n[:, 0] - (B * B).sum(1); q[:, 9] = S[:, 9] / n[:, 0] - (A * B).sum(1)
            t = path + '.tmp.npz'; q = np.clip(q, -6e4, 6e4).astype(np.float16)
            np.savez(t, q=q, mask=self.mask[y, x], box=self.box, wall=self.wall, n=(self.added, self.frames, self.version), pos=[(i.x, i.y, i.hit) for i in self.track], kind=[i.k for i in self.track],
                     look=np.array([i.look for i in self.track], np.float32), known=[(a, b) for k, a, b in self.known_icons], known_kind=[k for k, a, b in self.known_icons])
        os.replace(t, path)

    @classmethod
    def load(cls, path, icon_dir):
        """쌓은 것을 잇는다. 지금 화면의 자리는 아이콘 무리를 견줘 다시 찾는다"""
        e = cls(icon_dir); z = np.load(path); e.box = z['box'].tolist(); e._room(); y, x = e._at(); q = z['q'].astype(np.float32); n = q[:, :1]; S = e.S[y, :, x]
        S[:, 0] = q[:, 0]; S[:, 10] = q[:, 10]; S[:, 1:7] = q[:, 1:7] * n; A, B = q[:, 1:4], q[:, 4:7]
        S[:, 7] = (q[:, 7] + (A * A).sum(1)) * n[:, 0]; S[:, 8] = (q[:, 8] + (B * B).sum(1)) * n[:, 0]; S[:, 9] = (q[:, 9] + (A * B).sum(1)) * n[:, 0]
        e.mask[y, x] = z['mask']; e.wall = z['wall']; e.added, e.frames, e.version = map(int, z['n'])
        e.track = [_Icon(float(a), float(b), l, str(k), int(c)) for (a, b, c), k, l in zip(z['pos'], z['kind'], z['look'])]; e.known_icons = [(str(k), float(a), float(b)) for k, (a, b) in zip(z['known_kind'], z['known'])]
        e.boot = e.added <= MIN_N; e.started, e.lost, e.firm, e.next_mask, e.next_check = True, 99, 5, max(e.added + 12, 2 * MIN_N), max(e.added + 20, 30)
        if e.added >= MIN_N: e._check()
        return e


# ========== 여기부터 게임 PC에서 도는 프로그램 ==========
HERE = (960, 520)                            # 겹쳐 뜬 지도에서 캐릭터(x 표)가 늘 있는 화면 자리. 두 녹화에서 잰 값
TITLE = '대탐험 지도 고치기'                 # 편집 창의 제목. 창을 이것으로 찾는다
DIR = os.path.dirname(os.path.abspath(__file__))
# 쌓은 지도와 준비 표시를 두는 자리. 설치하는 쪽이 ssh로 --warm을 돌릴 때와 도우미가 켤 때가 같은 윈도우 사용자여야 같은 자리가 된다(다르면 처음 켤 때 준비를 한 번 더 할 뿐이다)
DATA = os.path.join(os.environ.get('LOCALAPPDATA') or os.path.expanduser('~\\AppData\\Local' if os.name == 'nt' else '~/.cache'), 'poe2-isle')
NO_MAP = '지도를 못 찾았습니다. 겹쳐 보이는 지도를 켜 주세요.'
NO_BOMB = '폭탄을 못 찾았습니다. 편집 창에서 [폭탄 자리]를 고르고 지도의 폭탄을 눌러 주세요.'
MARK = dict(kind='line', x=None, y=None, n=None, text=None, color=None, points=[], w=None, h=None, png=None)


@njit(cache=True, fastmath=True, nogil=True)
def _bring(raw, out, k):
    """받은 화면(BGRA, 실제 크기)을 1080 높이의 RGB로 옮긴다. raw는 X0, Y0에서 시작한다"""
    h, w = raw.shape[0], raw.shape[1]
    if k == 1.:
        for y in range(min(h, Y1 - Y0)):
            A, O = raw[y], out[Y0 + y]
            for x in range(min(w, X1 - X0)): O[X0 + x, 0] = A[x, 2]; O[X0 + x, 1] = A[x, 1]; O[X0 + x, 2] = A[x, 0]
        return
    for y in range(Y1 - Y0):
        v = min(max((y + .5) * k - .5, 0.), h - 1.001); j = int(v); v -= j; A, E, O = raw[j], raw[j + 1], out[Y0 + y]
        for x in range(X1 - X0):
            u = min(max((x + .5) * k - .5, 0.), w - 1.001); i = int(u); u -= i
            for c in range(3): O[X0 + x, 2 - c] = int((A[i, c] * (1 - u) + A[i + 1, c] * u) * (1 - v) + (E[i, c] * (1 - u) + E[i + 1, c] * u) * v + .5)


class Replay:
    """게임 화면 대신 녹화를 초당 30장으로 흘린다. 늦으면 그만큼 건너뛴다(시험용)"""
    holes, marks, edge = [], False, None

    def __init__(self, path):
        import subprocess
        self.p = subprocess.Popen(['ffmpeg', '-v', 'error', '-i', path, '-r', '30', '-pix_fmt', 'rgb24', '-f', 'rawvideo', '-'], stdout=subprocess.PIPE); self.t0 = None; self.n = 0

    def grab(self, out):
        now = time.time(); self.t0 = self.t0 or now; view = memoryview(out).cast('B'); got = False
        while self.n <= (now - self.t0) * 30:
            if self.p.stdout.readinto(view) != len(view): return False
            self.n += 1; got = True
        return got

    def show(self, url): pass

    def hide(self): pass

    def close(self): self.p.kill()

    def edit_open(self): return None


class Windows:
    """게임 창을 BitBlt로 받고, 편집 창(Edge 앱 창)을 띄우고 내린다"""

    def __init__(self, data):
        import ctypes as c
        from ctypes import wintypes as w
        self.c, self.w, self.data = c, w, data; self.u, self.g, self.k = (c.WinDLL(n, use_last_error=True) for n in ('user32', 'gdi32', 'kernel32')); H = c.c_void_p
        def sig(f, res, *args): f.restype, f.argtypes = res, args
        self.CB = c.WINFUNCTYPE(w.BOOL, H, w.LPARAM); u, g, k = self.u, self.g, self.k
        sig(u.GetForegroundWindow, H); sig(u.GetWindowThreadProcessId, w.DWORD, H, c.POINTER(w.DWORD)); sig(u.IsIconic, w.BOOL, H); sig(u.IsWindowVisible, w.BOOL, H); sig(u.GetClientRect, w.BOOL, H, c.POINTER(w.RECT)); sig(u.GetWindowRect, w.BOOL, H, c.POINTER(w.RECT))
        sig(u.ClientToScreen, w.BOOL, H, c.POINTER(w.POINT)); sig(u.GetWindowTextW, c.c_int, H, w.LPWSTR, c.c_int); sig(u.GetClassNameW, c.c_int, H, w.LPWSTR, c.c_int); sig(u.EnumWindows, w.BOOL, self.CB, w.LPARAM); sig(u.ShowWindow, w.BOOL, H, c.c_int); sig(u.SetForegroundWindow, w.BOOL, H)
        sig(u.SetWindowPos, w.BOOL, H, H, c.c_int, c.c_int, c.c_int, c.c_int, w.UINT); sig(u.PostMessageW, w.BOOL, H, w.UINT, w.WPARAM, w.LPARAM); sig(u.GetDC, H, H)
        sig(g.CreateCompatibleDC, H, H); sig(g.CreateDIBSection, H, H, H, w.UINT, c.POINTER(H), H, w.DWORD); sig(g.SelectObject, H, H, H); sig(g.DeleteObject, w.BOOL, H); sig(g.BitBlt, w.BOOL, H, c.c_int, c.c_int, c.c_int, c.c_int, H, c.c_int, c.c_int, w.DWORD); sig(g.GdiFlush, w.BOOL)
        sig(k.OpenProcess, H, w.DWORD, w.BOOL, w.DWORD); sig(k.QueryFullProcessImageNameW, w.BOOL, H, w.DWORD, w.LPWSTR, c.POINTER(w.DWORD)); sig(k.CloseHandle, w.BOOL, H); sig(k.GetCurrentProcess, H); sig(k.SetPriorityClass, w.BOOL, H, w.DWORD)
        try: c.windll.shcore.SetProcessDpiAwareness(2)       # 배율을 쓰는 화면에서도 진짜 픽셀로 받는다
        except (OSError, AttributeError): u.SetProcessDPIAware()
        k.SetPriorityClass(k.GetCurrentProcess(), 0x4000); c.WinDLL('winmm').timeBeginPeriod(1)      # BELOW_NORMAL
        # 안 청하면 윈도우가 절전용 느린 코어에서만 돌린다. 게임 PC에서 쌓기 44ms가 20ms, CPU 60%가 37%가 됐다(12-27)
        sig(k.SetProcessInformation, w.BOOL, H, c.c_int, H, w.DWORD); k.SetProcessInformation(k.GetCurrentProcess(), 4, (w.DWORD * 3)(1, 1, 0), 12)      # ProcessPowerThrottling: 실행 속도 제한을 끈다
        self.scr, self.dc = u.GetDC(None), g.CreateCompatibleDC(None); self.bmp = self.raw = self.game = self.proc = None; self.size = (0, 0); self.pids = {}; self.looked = 0.; self.holes, self.marks = [], False

    def _title(self, h, f): b = self.c.create_unicode_buffer(200); f(h, b, 200); return b.value

    def _all(self):
        out = []; self.u.EnumWindows(self.CB(lambda h, _: out.append(h) or True), 0); return out

    def _game(self):
        """앞에 있는 게임 창의 (왼쪽, 위, 높이). 게임이 앞에 없거나 최소화면 None"""
        c, w, u, k = self.c, self.w, self.u, self.k; h = u.GetForegroundWindow(); pid = w.DWORD()
        if not h or not u.GetWindowThreadProcessId(h, c.byref(pid)): return None
        if pid.value not in self.pids:
            p = k.OpenProcess(0x1000, False, pid.value); b = c.create_unicode_buffer(600); n = w.DWORD(600); ok = p and k.QueryFullProcessImageNameW(p, 0, b, c.byref(n))
            if p: k.CloseHandle(p)
            if len(self.pids) > 200: self.pids.clear()
            self.pids[pid.value] = bool(ok) and os.path.basename(b.value).lower().startswith('pathofexile')
        if not self.pids[pid.value] or u.IsIconic(h): return None
        r, o = w.RECT(), w.POINT(0, 0)
        if not u.GetClientRect(h, c.byref(r)) or not u.ClientToScreen(h, c.byref(o)) or r.bottom < 400: return None
        self.game = h; return o.x, o.y, r.bottom

    def _ours(self, left, top, k):
        """게임 위에 뜬 도우미 창: 작은 창은 그 자리만 빼고, 지도에 겹친 표시가 떠 있으면 쌓기를 쉰다"""
        holes, marks = [], False
        for h in self._all():
            if not self.u.IsWindowVisible(h): continue
            t = self._title(h, self.u.GetWindowTextW)
            if not t.startswith('poe2-helper'): continue
            r = self.w.RECT(); self.u.GetWindowRect(h, self.c.byref(r)); q = [int((r.left - left) / k), int((r.top - top) / k), int((r.right - left) / k) + 1, int((r.bottom - top) / k) + 1]
            if q[2] <= X0 or q[3] <= Y0 or q[0] >= X1 or q[1] >= Y1 or q[2] - q[0] < 4: continue
            if 'marks' in t or 'follow' in t or (q[2] - q[0]) * (q[3] - q[1]) > .4 * 1920 * 1080: marks = True
            else: holes.append(q)
        self.holes, self.marks = holes, marks

    def grab(self, out):
        at = self._game()
        if not at: return False
        left, top, H = at; k = H / 1080; x, y = left + round(X0 * k), top + round(Y0 * k); size = (int(np.ceil((X1 - X0) * k)) + 1, int(np.ceil((Y1 - Y0) * k)) + 1) if k != 1 else (X1 - X0, Y1 - Y0)
        if size != self.size:
            import struct
            head = self.c.create_string_buffer(struct.pack('<IiiHHIIiiII', 40, size[0], -size[1], 1, 32, 0, 0, 0, 0, 0, 0) + b'\0' * 4); bits = self.c.c_void_p(); b = self.g.CreateDIBSection(self.dc, head, 0, self.c.byref(bits), None, 0)
            if not b: raise OSError('화면을 받을 자리를 만들지 못했습니다')
            self.g.SelectObject(self.dc, b)
            if self.bmp: self.g.DeleteObject(self.bmp)
            self.bmp, self.size = b, size; self.raw = np.ctypeslib.as_array((self.c.c_uint8 * (size[0] * size[1] * 4)).from_address(bits.value)).reshape(size[1], size[0], 4)
        if time.time() - self.looked > .2: self.looked = time.time(); self._ours(left, top, k)
        if not self.g.BitBlt(self.dc, 0, 0, *size, self.scr, x, y, 0x00CC0020): raise OSError('화면을 받지 못했습니다')
        self.g.GdiFlush(); _bring(self.raw, out, float(k)); return True

    # --- 편집 창 ---
    def _edit(self): return next((h for h in self._all() if self.u.IsWindowVisible(h) and self._title(h, self.u.GetWindowTextW).startswith(TITLE) and self._title(h, self.u.GetClassNameW).startswith('Chrome_WidgetWin')), None)

    def edit_open(self): return self._edit() is not None

    def show(self, url):
        import subprocess
        h = self._edit()
        if h:
            if self.u.IsIconic(h): self.u.ShowWindow(h, 9)
            self._raise(h); return
        exe = next((p for p in (os.path.join(os.environ.get(v, ''), r'Microsoft\Edge\Application\msedge.exe') for v in ('ProgramFiles(x86)', 'ProgramFiles', 'LOCALAPPDATA')) if os.path.exists(p)), None)
        if not exe: raise OSError('Edge를 찾지 못했습니다')
        self.proc = subprocess.Popen([exe, f'--app={url}', f'--user-data-dir={os.path.join(self.data, "edge")}', '--no-first-run', '--no-default-browser-check', '--disable-background-mode', '--window-size=1500,980'], creationflags=0x20)      # NORMAL_PRIORITY: 엔진의 낮은 우선순위를 물려받지 않는다
        def front():
            for _ in range(60):
                time.sleep(.2); h = self._edit()
                if h: self._raise(h); return
        threading.Thread(target=front, daemon=True).start()

    def _raise(self, h):
        for after in (-1, -2): self.u.SetWindowPos(h, after, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)      # 맨 앞으로 올렸다가 늘 위는 바로 푼다
        self.u.SetForegroundWindow(h)

    def hide(self):
        h = self._edit()
        if h: self.u.ShowWindow(h, 6)                        # 숨기지 않고 최소화한다. 작업 표시줄에서 늘 다시 열 수 있다
        if self.game: self.u.SetForegroundWindow(self.game)

    def close(self):
        h = self._edit()
        if h: self.u.PostMessageW(h, 0x0010, 0, 0)


def parent_gone(pid):
    """켠 쪽이 없어졌는지 묻는 함수"""
    if os.name != 'nt':
        def gone():
            try: os.kill(pid, 0); return False
            except OSError: return True
        return gone
    import ctypes as c
    k = c.WinDLL('kernel32'); k.OpenProcess.restype = c.c_void_p; k.WaitForSingleObject.argtypes = c.c_void_p, c.c_uint32; h = k.OpenProcess(0x00100000, False, pid)
    return lambda: not h or k.WaitForSingleObject(h, 0) == 0


def _bits(b64): return np.asarray(Image.open(io.BytesIO(base64.b64decode(b64))).convert('L')) > 0


class App:
    def __init__(self, a):
        self.a, self.seed, self.port, self.data = a, a.seed, a.port, a.data; self.engine = self.screen = None; self.view = 'read'; self.error = '지도 엔진을 준비하는 중입니다'
        self.lock = threading.RLock(); self.stop = threading.Event(); self.opened = False; self.quiet = 0.; self.shown = 0.; self.looks = 1; self.cache = (-1, None); self.making = threading.Lock(); self.here = None; self.picture = (None, None); self.note = None; self.warming = None
        self.file = os.path.join(a.data, str(a.seed)); self.mine = dict(edit=None, look=None, job=None, pick=None, last=0)
        if os.path.exists(self.file + '.json'):
            with open(self.file + '.json', encoding='utf-8') as f: self.mine.update(json.load(f))

    def no_bomb(self):
        """폭탄을 못 찾아 사람이 찍어 줘야 하나"""
        e = self.engine; return bool(e and e.left == '폭탄' and not e.hand and e.added >= ASK_BOMB)

    def hand(self):
        """사람이 찍은 폭탄 자리를 엔진에 알린다"""
        e, b = self.engine, (self.mine['edit'] or {}).get('bomb')
        if e and e.hand != b:
            e.hand = b
            if e.box is not None and e.added >= MIN_N: threading.Thread(target=e._check, daemon=True).start()      # 편집 창을 보는 동안에는 새 화면이 안 와 저절로 다시 재지 않는다

    # --- 저장 ---
    def keep(self):
        with self.lock:
            t = self.file + '.json.tmp'
            with open(t, 'w', encoding='utf-8') as f: json.dump(self.mine, f, ensure_ascii=False)
            os.replace(t, self.file + '.json')

    # --- 화면 ---
    def turn(self, view):
        if view not in ('edit', 'look'): raise ValueError('view')
        if view == 'look' and self.mine['pick'] is not None: view = 'plan'
        with self.lock: self.quiet = time.time() + .5; self.view = view; self.opened = True; self.note = None; self.looks += 1
        if view == 'edit': self.shown = time.time(); self.screen and self.screen.show(f'http://127.0.0.1:{self.port}/')
        elif self.screen: self.screen.hide()

    def closed(self):
        """편집 창이 닫혔다"""
        with self.lock: self.view = 'read'; self.quiet = time.time() + .5; self.looks += 1

    def loop(self):
        """화면을 초당 30장 받아 따라가고 쌓는다"""
        try:
            import subprocess, sys
            if not is_ready(self.data):                      # 처음 한 번은 셈을 기계말로 바꾸느라 오래 걸린다. 따로 돌려 그동안에도 답한다
                self.error = '처음 한 번 준비하는 중입니다(1~2분)'
                p = self.warming = subprocess.Popen([sys.executable, os.path.abspath(__file__), '--warm', '--icons', self.a.icons, '--data', self.data], stderr=subprocess.PIPE, creationflags=0x08004000 if os.name == 'nt' else 0); err = p.communicate()[1]
                if p.returncode: raise RuntimeError('준비하지 못했습니다: ' + (err.decode('utf-8', 'replace').strip().splitlines() or ['까닭 모름'])[-1])
            self.warming = None; old = self.file + '.npz'; e = None
            if os.path.exists(old):
                try: e = Engine.load(old, self.a.icons)
                except (OSError, ValueError, KeyError, EOFError) as x: print(f'저장한 지도를 못 읽어 처음부터 쌓습니다: {x}', file=sys.stderr)
            self.engine = e = e or Engine(self.a.icons); self.hand()
            self.screen = Replay(self.a.replay) if self.a.replay else Windows(self.data); self.error = None
            if self.view == 'edit': self.turn('edit')
        except Exception as x: self.error = str(x) or type(x).__name__; raise
        buf = np.zeros((1080, 1920, 3), np.uint8); due = saved = found = got = time.time(); kept = e.added
        while not self.stop.is_set():
            now = time.time()
            if now < due: time.sleep(due - now); now = time.time()
            late = now - due > 1 / 30; due = max(due + 1 / 30, now - .1)
            try:
                missing = False
                if self.screen.grab(buf):
                    got = now; e.cover(self.screen.holes); e.frame(buf, now, add=not (late or self.screen.marks or self.view in ('look', 'plan') or now < self.quiet))
                    if e.lost == 0 and e.started: self.here = [HERE[0] - float(e.cur[0]), HERE[1] - float(e.cur[1])]
                    if e.started and e.lost == 0 and e.firm >= 5: found = now
                    missing = now - found > 10
                elif now - got > .5: found = now                 # 게임이 앞에 없다
                if (e.full or self.no_bomb()) and not self.opened: self.turn('edit')
                if e.added != kept and now - saved > 60: threading.Thread(target=e.save, args=(self.file + '.npz',), daemon=True).start(); saved, kept = time.time(), e.added
                self.error = e.fault or (NO_MAP if missing else NO_BOMB if self.no_bomb() else None)
            except Exception as x: self.error = str(x) or type(x).__name__; time.sleep(1)

    def watch(self):
        """켠 쪽이 없어졌는지, 편집 창이 닫혔는지 본다"""
        gone = parent_gone(self.a.parent); seen = False
        while not self.stop.wait(.5):
            if gone(): self.stop.set(); return
            if self.screen and self.view != 'read':
                try: o = self.screen.edit_open()
                except OSError: continue
                if o is None: continue
                if seen and not o: self.closed()
                elif not seen and not o and self.view == 'edit' and time.time() - self.shown > 20: self.closed(); self.note = '편집 창이 뜨지 않았습니다'
                seen = o

    # --- 답 ---
    def state(self):
        e = self.engine; s = e.state() if e else dict(at=None, tracking=False, shift=[0., 0.], speed=[0., 0.], frames=0, added=0, full=False, left='', known=0.)
        s['at'] = s['at'] or 0.; s['tracking'] = s['tracking'] and time.time() - s['at'] < .5
        return dict(seed=self.seed, **s, view=self.view, error=self.error or self.note)

    def map(self):
        with self.making:                                    # 같은 지도를 둘이 물으면 한 번만 만든다
            e = self.engine
            if not e or e.box is None or e.added < MIN_N: return None
            if self.cache[0] != e.version: m = e.map(); self.cache = (m['version'] if m else e.version, m)
            return self.cache[1]

    def ask(self):
        j = self.mine['job']; return j['ask'] if j and j['done'] < 100 and not j['error'] else None

    def find(self, q):
        q['wall'] = _png(_bits(q['wall']), True)
        with self.lock:
            n = max(int(time.time()), self.mine['last'] + 1); a = dict(id=n, seed=self.seed, **{k: q[k] for k in ('bomb', 'icons', 'must', 'n', 'radius_pct', 'reach_pct', 'origin', 'w', 'h', 'wall')})
            self.mine.update(last=n, job=dict(ask=a, done=0, plans=[], error=None), pick=None); self.looks += 1; self.keep()
        return dict(id=n)

    def plans(self, p):
        with self.lock:
            j = self.mine['job']
            if not j or p['id'] != j['ask']['id']: return    # 늦게 온 앞 청의 답
            j.update(done=float(p['done']), plans=p['plans'][:3], error=p.get('error'))
            if self.mine['pick'] is not None and self.mine['pick'] >= len(j['plans']): self.mine['pick'] = None
            self.looks += 1
            if j['done'] >= 100 or j['error']: self.keep()

    def page(self):
        """편집 창이 0.5초마다 묻는 것"""
        j = self.mine['job']; return dict(self.state(), version=self.engine.version if self.engine else 0, here=self.here, pick=self.mine['pick'], job=j and dict(id=j['ask']['id'], icons=j['ask']['icons'], done=j['done'], plans=j['plans'], error=j['error']))

    def look(self):
        """게임 위에 겹칠 것: 사람이 고친 벽, 꼭 먹을 것, 고른 배치"""
        with self.lock:
            v, l, j, p = self.looks, self.mine['look'], self.mine['job'], self.mine['pick']; marks = []
            if self.view not in ('look', 'plan'): return dict(version=v, marks=marks)
            if l:
                if self.picture[0] is not l: im = np.zeros((l['h'], l['w'], 4), np.uint8); im[_bits(l['wall'])] = (90, 225, 255, 150); self.picture = l, _png(im)
                marks.append(dict(MARK, kind='image', x=float(l['origin'][0]), y=float(l['origin'][1]), w=float(l['w']), h=float(l['h']), png=self.picture[1]))
                marks += [dict(MARK, kind='dot', x=x, y=y - 15., color='#ff60ff') for x, y in l['must']]
            if j and p is not None and p < len(j['plans']):
                q = j['plans'][p]['points']; marks.append(dict(MARK, points=q, color='#ffe000')); marks += [dict(MARK, kind='num', x=x, y=y, n=i) for i, (x, y) in enumerate(q) if i]
            return dict(version=v, marks=marks)

    def end(self):
        """쌓은 것을 남기고 끝낸다"""
        if self.warming: self.warming.kill()
        try:
            if self.screen: self.screen.close()
            if self.engine and self.engine.box is not None and self.engine.added >= MIN_N: self.engine.save(self.file + '.npz')
        finally: os._exit(0)


def server(app):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class Say(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'

        def log_message(self, *_): pass

        def say(self, x, code=200, kind='application/json; charset=utf-8'):
            b = x if isinstance(x, bytes) else json.dumps(x, ensure_ascii=False).encode()
            self.send_response(code); self.send_header('Content-Type', kind); self.send_header('Content-Length', str(len(b))); self.send_header('Cache-Control', 'no-store'); self.end_headers(); self.wfile.write(b)

        def allowed(self):
            me = f'127.0.0.1:{app.port}'; o = self.headers.get('Origin')
            if self.headers.get('Host') == me and (o is None or o == 'http://' + me): return True
            self.close_connection = True; self.say(dict(error='이 프로그램의 창에서 온 청이 아닙니다'), 403); return False

        def do_GET(self):
            if not self.allowed(): return
            p = self.path.split('?')[0]
            if p == '/':
                with open(os.path.join(DIR, 'isle_edit.html'), 'rb') as f: return self.say(f.read(), kind='text/html; charset=utf-8')
            f = {'/state': app.state, '/map': app.map, '/look': app.look, '/ask': app.ask, '/page': app.page, '/edit': lambda: app.mine['edit'],
                 '/icons': lambda: {k: _png(np.asarray(im.resize((34, 34), Image.LANCZOS))) for k, im in icons(app.a.icons).items() if k not in SPECIAL}}.get(p)
            self.say(f()) if f else self.say(None, 404)

        def do_POST(self):
            if not self.allowed(): return
            n = int(self.headers.get('Content-Length') or 0)
            if n > 8 << 20: self.close_connection = True; return self.say(dict(error='너무 큽니다'), 413)
            try:
                q = json.loads(self.rfile.read(n) or b'{}'); p = self.path; out = {}
                if p == '/view': app.turn(q['view'])
                elif p == '/find': out = app.find(q)
                elif p == '/plans': app.plans(q)
                elif p == '/pick':
                    with app.lock: app.mine['pick'] = q['pick']; app.looks += 1; app.keep()
                elif p == '/edit':
                    with app.lock: app.mine.update(edit=q['edit'], look=q['look']); app.hand(); app.looks += 1; app.keep()
                elif p == '/here': app.view, app.opened = 'edit', True       # 편집 창이 열렸다
                elif p == '/bye': app.closed()
                elif p != '/quit': return self.say(None, 404)
            except (KeyError, ValueError, TypeError) as x: return self.say(dict(error=f'청을 읽지 못했습니다: {x!r}'), 400)
            except OSError as x: app.note = str(x); return self.say(dict(error=str(x)), 500)
            self.say(out)
            if p == '/quit': app.stop.set()

    class Server(ThreadingHTTPServer):
        daemon_threads = True; allow_reuse_address = os.name != 'nt'      # 윈도우에서는 이것이 켜져 있으면 남이 쓰는 포트에도 열린다

        def handle_error(self, request, client_address): pass      # 답을 받다 만 쪽
    return Server(('127.0.0.1', app.port), Say)


def _sign(): st = os.stat(__file__); return f'{st.st_mtime_ns} {st.st_size} {np.__version__}'


def is_ready(data):
    """이 파일의 이 판으로 준비(--warm)를 마쳤나"""
    try:
        with open(os.path.join(data, 'ready')) as f: return f.read() == _sign()
    except OSError: return False


def warm(icon_dir, data):
    """셈을 모두 한 번씩 돌려 기계말로 바꿔 둔다: 만든 지도가 흘러가는 만든 화면을 읽힌다"""
    e = Engine(icon_dir); rng = np.random.default_rng(1); big = nd.gaussian_filter(rng.normal(0, 1, (1500, 2300, 3)), (5, 5, 0)); big = (90 + 22 * big / big.std()).clip(0, 255); pic = np.zeros((1080, 1920, 4), np.float32)
    for i, k in enumerate(e.names + ['기폭장치'] + e.names):
        t, m = e.T[k]; a, b = m.shape; y, x = 250 + 60 * (i // 9), 500 + 70 * (i % 9); pic[y:y + a, x:x + b, :3] = t; pic[y:y + a, x:x + b, 3] = m > 0
    for x in (420, 1200): pic[200:640, x:x + 3] = (120, 118, 125, .7)
    for y in (200, 640): pic[y:y + 3, 420:1203] = (120, 118, 125, .7)
    for i in range(80):
        s = int(60 * np.sin(i / 14)), int(40 * np.sin(i / 9)); q = np.roll(pic, (s[1], s[0]), (0, 1)); f = (big[i * 5:i * 5 + 1080, i * 4:i * 4 + 1920] * (1 - q[..., 3:]) + q[..., :3] * q[..., 3:]).clip(0, 255).astype(np.uint8); e.frame(f, i / 8)
    if e.busy: e.busy.join()
    if e.added < 2 * MIN_N or not e.map(): raise RuntimeError(f'준비용 화면을 읽지 못했습니다({e.added})')
    raw = np.zeros((900, 1340, 4), np.uint8)
    for k in (1., 1.2): _bring(raw, f, k)
    os.makedirs(data, exist_ok=True)
    with open(os.path.join(data, 'ready'), 'w') as h: h.write(_sign())


def main():
    import argparse, sys
    p = argparse.ArgumentParser(); p.add_argument('--seed', type=int); p.add_argument('--parent', type=int); p.add_argument('--port', type=int, default=47831); p.add_argument('--icons', default=DIR); p.add_argument('--replay'); p.add_argument('--warm', action='store_true')
    p.add_argument('--data', default=DATA); a = p.parse_args()
    if a.warm: return warm(a.icons, a.data)
    if a.seed is None or a.parent is None: sys.exit('--seed와 --parent가 있어야 합니다')
    try:
        os.makedirs(a.data, exist_ok=True)
        for q in glob.glob(os.path.join(a.data, '*.npz')) + glob.glob(os.path.join(a.data, '*.json')):
            if time.time() - os.path.getmtime(q) > 7 * 86400: os.remove(q)       # 이레 지난 섬
        icons(a.icons); app = App(a)
    except (OSError, ValueError, KeyError) as x: sys.exit(f'켜지 못했습니다: {x}')
    try: srv = server(app)
    except OSError as x: sys.exit(f'켜지 못했습니다: 포트 {a.port}을(를) 다른 프로그램이 쓰고 있습니다({x})')
    for f in (srv.serve_forever, app.watch, app.loop): threading.Thread(target=f, daemon=True).start()
    try: app.stop.wait()
    except KeyboardInterrupt: pass
    app.stop.set(); time.sleep(.1); app.end()


if __name__ == '__main__': main()
