"""견본으로 만든 파일이 5.11의 모양이고 창의 PowerShell이 그것을 읽어 그리는지, 두 프로세스가 함께 불러도 screen.json이 온전한지. 게임 PC에 닿지 않는다.

python -m app.pc.check          확인. 만든 파일은 helper-autosave/pc-check/pc에 남는다
python -m app.pc.check write    windows/dto.ps1을 다시 뽑는다
python -m app.pc.check title    windows의 stash-title.json과 temple-title.json을 견본에서 다시 뽑는다
python -m app.pc.check stash <그림 …>    그림들이 창고나 사원 콘솔로 갈리는지 게임 PC의 코드로 본다
python -m app.pc.check temple <그림 …>   사원 콘솔 그림 위에 표시를 그려 본다. 그린 것은 helper-autosave/pc-check에 남는다
python -m app.pc.check real <numba가 든 python> <대탐험 녹화>    진짜 지도 엔진을 isle.ps1로 켜고 묻고 끝낸다(1~3분)"""
from __future__ import annotations
import base64
import glob
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from collections import deque
from dataclasses import replace

from app import base, gamedata
from app.base import ToolError, dto
from app.contracts import IslePlans, PanelPress, RuneReward, ToolStatus, Wealth, WealthDay, WealthLine, WealthTab, WikiFact, WikiTopic
from app.pc import demo, device, feed, link, screen
from app.pc.link import q
from app.pc.shapes import OUT, PcStateFile, StashLine

HERE = os.path.dirname(os.path.abspath(__file__))
DTO_PS1 = os.path.join(link.WIN, "dto.ps1")
FIRST = ("CharacterSummary", "OverlayCard", "Verdict", "Wealth", "WikiTopic", "TreeMarks","DeathcapConfig")      # 두 프로세스가 나눠 부르는 것. OverlayCard와 Verdict는 같은 칸이라 한쪽에서 차례로
SECOND = ("NextSteps", "SlotCard", "RunePrices")
RUN = "1798356717114"
TEMPLE_PIC = "20261231-010000-000-temple.png"
EXTRA = "내가 낄 제작: " + " → ".join(["완벽한 제왕의 오브 + 갑충석의 징조"] * 4) + " · 잘 풀리면 지금 낀 것보다 +12.3%"      # 90자를 넘어도 끝까지 보여야 한다
ASKED = "넣은 조건: 연마한 단검 · 일반 · 아이템 레벨 81 이상"      # 창에만 보이고 게임 위의 작은 판정 창에는 안 보인다


WEALTH = Wealth(1, "2026-12-29T23:16:05+09:00", "2026-12-29T18:00:00+09:00", 300.0, 123.44, (WealthTab("오브", "2026-12-29T23:16:00+09:00", 123.44, 2, 1, 3),),
                (WealthLine("divine", "신성한 오브", 51, 51.0), WealthLine("exalted", "엑잘티드 오브", 1450, 4.83), WealthLine("x", "시세 모르는 것", 3, None)), 45.0, 12, "2026-12-29T12:00:00+09:00",
                (WealthDay("2026-12-28", 120.2, ("오브",), 3), WealthDay("2026-12-29", 123.44, ("오브",), 2)))
SEARCHES = {"하나": '"가 나|다 [67]|라"', "둘": '"1[56]등급" "희귀도: 일반|16등급"', "셋": '"%+\\d|\'$x"'}      # 단추가 될 것. 뒤의 넷은 아니다
TOPIC = WikiTopic("검색식", None, "게임", "", tuple(WikiFact(k, v, None, "미확인", "", None, None) for k, v in {**SEARCHES, "설명이 섞임": '하나 "가|나", 둘 "다"', "글": "그냥 글", "빈 묶음": '""', "뒤에 글": '"가" 나'}.items()))


def sample(name: str):
    """견본. 창의 모든 자리가 차게 조금 더한다"""
    if name == "Wealth":
        return WEALTH
    if name == "WikiTopic":
        return TOPIC
    x = dto.sample(name)
    if name == "CharacterSummary":
        glove = replace(x.gear["gloves_jewel"], name="Glyph Paw", base="거대한 미트", need_level=80)
        return replace(x, gear={**x.gear, "gloves": glove, "helmet": glove})
    if name == "Verdict":
        best = replace(x.price.best, search=replace(x.price.best.search, query=replace(x.price.best.search.query, note=ASKED)))
        return replace(x, extra=(EXTRA,), price=replace(x.price, best=best, tried=(best,)))
    if name == "RunePrices":
        return replace(x, rows=x.rows + (RuneReward("신성한 오브", (1, 3), x.divine_ex, None), RuneReward("고유 허리띠", (1,), None, "도박(최대 404d)"), RuneReward("올로스의 은혜", (1,), None, "보스 은혜(10룬)")))
    return x


def send(who: str) -> None:
    screen.WINDOW_WAIT = 0.2
    for n in FIRST if who == "1" else SECOND:
        screen.show(sample(n))
    for i in range(15):
        screen.done(f"{who}-{i}", True, "완료")
    if who == "1":
        screen.panel(RUN, demo.stage("벽"), None)
        screen.plans(sample("IslePlans"))
        screen.temple(TEMPLE_PIC, sample("TempleView"), None)


def _python(env: dict[str, str], *args: str) -> subprocess.Popen:
    return subprocess.Popen([sys.executable, "-m", "app.pc.check", *args], cwd=base.ROOT, env={**os.environ, **env}, stderr=subprocess.PIPE, text=True)


# ---- 창고와 사원 콘솔 화면 가르기. 셈은 게임 PC의 코드(helper.ps1의 P2Stash)가 하고 여기서는 견본의 화소만 넘긴다 ----

SAMPLES = os.path.join(os.path.dirname(HERE), "samples")
STASH = os.path.join(SAMPLES, "stash", "오브-1920.png")
PARTS = {"stash-title.json": (STASH, ((300, 60, 66, 24, 2, 0.85), (130, 8, 410, 84, 6, 0.85))),
         "temple-title.json": (os.path.join(SAMPLES, "e2e", "shot-01.png"), ((920, 20, 80, 24, 2, 0.85), (636, 0, 648, 54, 6, 0.85)))}      # 견본과, 거기서 볼 자리(제목 글자, 제목 판과 둘레 장식: 1920x1080에서의 x, y, 너비, 높이, 네모의 크기, 넘어야 할 닮음)
TOP = 100      # 1080에서 이만큼 위쪽만 넘긴다


def write_title() -> None:
    """견본에서 stash-title.json과 temple-title.json을 뽑는다: 네모마다의 밝기"""
    import numpy as np
    from PIL import Image
    for name, (path, parts) in PARTS.items():
        a = np.asarray(Image.open(path).convert("RGB")) @ (0.25, 0.5, 0.25)
        out = []
        for x, y, w, h, step, least in parts:
            px = a[y:y + h // step * step, x:x + w // step * step].reshape(h // step, step, w // step, step).mean((1, 3))
            out.append({"x": x, "y": y, "w": w, "h": h, "step": step, "min": least, "px": base64.b64encode(px.round().astype("uint8").tobytes()).decode()})
        base.write(os.path.join(link.WIN, name), json.dumps(out, indent=1) + "\n")


def _pictures() -> dict:
    """이름 → 그림. 창고로 시작하는 것은 창고, 사원으로 시작하는 것은 사원 콘솔이어야 하고 나머지는 어느 것도 아니다. 견본이 없는 저장소에서는 비어 있다"""
    from PIL import Image
    if not os.path.exists(STASH):
        return {}
    im = Image.open(STASH).convert("RGB")
    moved = lambda dx: im.transform(im.size, Image.AFFINE, (1, 0, dx, 0, 1, 0))
    cover = lambda box, color: (lambda c: (c.paste(color, box), c)[1])(im.copy())
    out = {"창고": im, "창고 어둡게": im.point(lambda v: int(v * 0.6)), **{f"창고 {h}": im.resize((h * 16 // 9, h), Image.LANCZOS) for h in (1440, 2160, 900)},
           "소지품창을 창고 자리에": moved(1255), "2픽셀 밀림": moved(2), "오른쪽의 창고": moved(-1255), "왼쪽을 가림": cover((0, 0, 664, 1080), (90, 80, 60)), "제목 글자만 가림": cover((290, 56, 376, 88), (170, 140, 70)),
           "검은 화면": Image.new("RGB", im.size), "4:3으로 자름": im.crop((0, 0, 1440, 1080)), "잘라 늘린 창고": im.crop((0, 0, 664, 760)).resize(im.size)}
    shots = {f"사원 {os.path.basename(p)}": Image.open(p).convert("RGB") for p in sorted(glob.glob(os.path.join(SAMPLES, "e2e", "*.png")))}
    im = next(iter(shots.values()))
    out |= shots | {"사원 어둡게": im.point(lambda v: int(v * 0.6)), **{f"사원 {h}": im.resize((h * 16 // 9, h), Image.LANCZOS) for h in (1440, 2160, 900)}, "제목 글자만 가린 콘솔": cover((916, 18, 1002, 46), (170, 140, 70)),
                    "콘솔의 제목이 없음": cover((620, 0, 1300, 60), (12, 12, 12)), "옆으로 밀린 콘솔": moved(300)}
    return out | {os.path.basename(p): Image.open(p).convert("RGB") for p in sorted(glob.glob(os.path.join(SAMPLES, "stash", "*.png"))) if p != STASH}


def _hand_over(pics: dict, folder: str) -> None:
    import numpy as np
    os.makedirs(folder)
    rows = []
    for i, (name, im) in enumerate(pics.items()):
        a = np.asarray(im)[:im.height * TOP // 1080 + 1].astype("<i4")
        with open(os.path.join(folder, f"{i}.raw"), "wb") as f:
            f.write((a[..., 0] << 16 | a[..., 1] << 8 | a[..., 2]).tobytes())
        rows.append({"name": name, "w": im.width, "h": im.height, "file": f"{i}.raw"})
    base.write(os.path.join(folder, "pics.json"), json.dumps(rows, ensure_ascii=False))


def stash_scores(paths: list[str]) -> dict:
    """그림 파일들을 게임 PC의 코드로 갈라 본 것: 이름 → [지나감, 닮음 …]"""
    from PIL import Image
    folder = base.var("pc-check", "shots")
    shutil.rmtree(folder, ignore_errors=True)
    _hand_over({p: Image.open(p).convert("RGB") for p in paths}, folder)
    p = subprocess.run([_pwsh(), "-NoProfile", "-NonInteractive", "-File", os.path.join(HERE, "check.ps1"), "-Src", link.WIN, "-Work", os.path.dirname(folder), "-Pics"], capture_output=True, text=True, timeout=300)
    shutil.rmtree(folder)
    if p.returncode:
        raise ToolError("outside", (p.stderr or p.stdout)[-600:])
    return json.loads(p.stdout.strip().splitlines()[-1])


def _pwsh() -> str:
    return shutil.which("pwsh") or os.path.expanduser("~/opt/pwsh/pwsh")



def old_log(mb: float) -> str:
    """갓 깐 PC에 쌓여 있는 게임 로그의 모양. 다섯 줄에 하나가 도우미가 보는 줄이다"""
    head = "2026/12/20 10:00:00 1 2caa05ff [INFO Client 1] "
    one = "".join(f'{head}Generating level 65 area "MapA{i % 9}" with seed {i}\n' + f"{head}[SHADER] Delay: OFF, nothing the helper reads, line {i}\n" * 4 + f"{head}[SCENE] Set Source [가라앉은 도시 {i % 9}]\n" + f"{head}[ENGINE] nothing the helper reads, line {i}\n" * 4 for i in range(500))
    return one * max(1, round(mb * 1e6 / len(one.encode())))


def behind(pc: str, mb: float = 1, look_ms: int = 5) -> tuple[list[str], float, float]:
    """진짜 reader.ps1: 밀린 게임 로그를 흘리는 도중에 들어온 복사를 먼저 내보내나. 로그는 빠짐없이 차례대로인가 -> (틀린 것, 복사가 나온 초, 로그를 다 흘린 초)"""
    folder = os.path.join(pc, "behind")
    os.makedirs(folder)
    at = lambda name: os.path.join(folder, name)
    base.write(at("log"), old_log(mb))
    base.write(at("clip"), "old\n")
    text = link.reader(GAME=q("no-such-game"), LOG=q(at("log")), LOGOFF="0", CLIP=q(at("clip")), REQ=q(at("req")), STASH=q(at("stash")), PREFILTER=q(r"Generating level|\[SCENE\]")).replace("-ge 500", f"-ge {look_ms}")
    shell = "powershell" if base.host.WINDOWS else _pwsh()
    p = subprocess.Popen([shell, "-NoProfile", "-NonInteractive", "-EncodedCommand", base64.b64encode((link.PRE + text).encode("utf-16-le")).decode()], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8")
    late, size, seen, clip, began = threading.Timer(300, p.kill), os.path.getsize(at("log")), [0], None, 0.0
    late.start()
    try:
        for raw in p.stdout:
            d = json.loads(raw)
            if "hello" in d:
                began = time.time()
                with open(at("clip"), "a", encoding="utf-8") as f:
                    f.write("새 복사\n")
            elif d.get("f") == "clip" and "t" in d:
                clip = (time.time() - began, seen[-1], d["t"])
            elif d.get("f") == "log":
                seen.append(d["o"])
            if seen[-1] >= size and clip:
                break
    finally:
        late.cancel()
        p.kill()
        p.wait()
    took = time.time() - began
    bad = [] if clip and clip[1] < size and clip[2] == "새 복사" else [f"밀린 로그 도중의 복사: {clip}, 로그 {size}"]
    bad += [] if seen == sorted(seen) and seen[-1] == size and len(set(seen)) >= open(at("log"), encoding="utf-8").read().count("Generating level") * 2 else [f"밀린 로그를 빠뜨렸다: {seen[-1]}/{size}, {len(seen)}줄"]
    return bad, clip[0] if clip else -1, took


def reading(pc: str) -> list[str]:
    """진짜 reader.ps1: stash.jsonl이 없는 PC에서 멈추지 않고, 뒤에 생긴 첫 줄부터 흘리나. 가져오기는 이름을 가리나"""
    folder = os.path.join(pc, "reader")
    os.makedirs(folder)
    at = lambda name: os.path.join(folder, name)
    for n in ("log", "clip", "req"):
        base.write(at(n), "old\n")
    text = link.reader(GAME=q("no-such-game"), LOG=q(at("log")), LOGOFF="0", CLIP=q(at("clip")), REQ=q(at("req")), STASH=q(at("stash")), PREFILTER=q("x"))
    p = subprocess.Popen([_pwsh(), "-NoProfile", "-NonInteractive", "-Command", link.PRE + text], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    late, got = threading.Timer(25, p.kill), []
    late.start()
    line = dto.dump(StashLine("2026-12-29T23:16:00+09:00", "20261229-231600-123.png"))
    try:
        for raw in p.stdout:
            d = json.loads(raw)
            if "hello" in d:
                time.sleep(1.5)       # 없는 채로 한 바퀴 돈 뒤에
                base.write(at("stash"), line + "\n")
            elif "t" in d:
                got.append(feed._message(d, deque()))
                break
    finally:
        late.cancel()
        p.kill()
        p.wait()
    bad = [] if [(m.f, m.ts, m.t) for m in got] == [("stash", "2026-12-29T23:16:00+09:00", "20261229-231600-123.png")] else [f"stash 줄 읽기: {got}, {p.stderr.read()[-300:]}"]
    for name in ("../20261229-231600-123.png", "20261229-231600-123.png\n", "a.png", "20261229-231600-123.png'; x", "20261229-231600-123.jpg", "20261229-231600-123-x.png"):
        try:
            device.fetch_stash(name)
            bad.append(f"이상한 이름을 가져온다: {name!r}")
        except ToolError as e:
            if e.code != "bad_input":
                bad.append(f"이상한 이름 {name!r}: {e.code}")
    return bad


def _temple(t: dict) -> list[str]:
    """사원 콘솔: 복사부터 닫힐 때까지(check.ps1의 'temple')"""
    v, bad = sample("TempleView"), []
    body = " / ".join([*(m.text or str(m.n) for m in v.marks), v.title, *v.lines])
    waits, reads = "보임|사원 배치 / 셈하는 중", "보임|" + body
    hope = {"hidden": 0x11, "off": [0, False], "wait": waits, "notes": False, "name": True, "other": waits, "view": reads, "marks": len(v.marks) + 1, "again": reads + " / 새 그림을 셈하는 중", "held": reads,
            "pointer": [False, True], "behind": [False, True, True], "hideall": [False, True], "say": "보임|사원 배치 / 사원: 판이 가려졌다. 커서와 설명 창을 치운다", "closed": [False, "title"], "late": "숨음|", "same": True,
            "switch": [False, "switch"], "err": None}
    for k, x in hope.items():
        if t.get(k) != x:
            bad.append(f"사원 표시 {k}: {t.get(k)}, 바란 것 {x}")
    return bad


def draw_temple(path: str) -> str:
    """콘솔 그림 위에 표시를 창과 같은 자리와 크기로 그려 본 것(글꼴은 다르다). -> 그림의 자리"""
    from PIL import Image, ImageDraw, ImageFont
    v = base.fresh("content", "temple_view", os.path.abspath(path), timeout_s=60)
    im = Image.open(path).convert("RGB")
    k = im.height / 1080
    font = lambda n: ImageFont.truetype("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", round(n * k), index=1)
    d, shade = ImageDraw.Draw(im, "RGBA"), (16, 18, 22, 205)
    for m in v.marks:
        x, y, color = (m.x or 0) * k, (m.y or 0) * k, m.color or "#ffe000"
        if m.kind == "line":
            pts = [(a * k, b * k) for a, b in m.points]
            d.line(pts, shade, round(6 * k))
            d.line(pts, color, round(3 * k))
        elif m.kind == "num":
            d.ellipse((x - 12 * k, y - 12 * k, x + 12 * k, y + 12 * k), color, shade, round(2 * k))
            d.text((x, y), str(m.n), "black", font(13), "mm")
        else:
            w = d.textlength(m.text, font(13))
            d.rounded_rectangle((x, y, x + w + 10 * k, y + 19 * k), 3 * k, shade)
            d.text((x + 5 * k, y + 9 * k), m.text, color, font(13), "lm")
    x, y, lines = v.at[0] * k, v.at[1] * k, (v.title, *v.lines)
    wide = max(d.textlength(t, font(14)) for t in lines)
    d.rounded_rectangle((x, y, x + wide + 22 * k, y + (12 + 20 * len(lines)) * k), 4 * k, shade)
    for i, t in enumerate(lines):
        d.text((x + 10 * k, y + (5 + 20 * i) * k), t, "white" if i else "#78beff", font(14))
    to = base.var("pc-check", "temple-" + os.path.basename(path))
    im.save(to)
    return to


def run(real: list[str] | None = None) -> tuple[list[str], dict]:
    """(틀린 곳, 창에 그려진 글). real: 진짜 지도 엔진을 돌릴 파이썬과 녹화"""
    bad: list[str] = []
    want = lambda ok, say: None if ok else bad.append(say)
    with open(DTO_PS1, encoding="utf-8") as f:
        want(f.read() == device.dto_ps1(), "dto.ps1이 옛것이다: python -m app.pc.check write")
    out = base.var("pc-check")
    for d in ("pc", "var"):
        shutil.rmtree(os.path.join(out, d), ignore_errors=True)
    pc = os.path.join(out, "pc")
    env = {"POE_VAR": os.path.join(out, "var"), "POE_PC_DIR": pc}
    for p in [_python(env, "send", w) for w in "12"]:
        err = p.communicate(timeout=50)[1]
        want(p.returncode == 0, "보내기가 멈췄다: " + err[-400:])
    # 두 프로세스가 적은 것이 하나도 안 빠졌나
    with open(os.path.join(out, "var", "screen.json"), encoding="utf-8") as f:
        s = dto.load(screen.Screen, f.read())
    w = s.window
    want(set(s.slots) == {"guide", "rare"} and w.header and w.judge and w.rune_prices and w.cards and len(w.done) == screen.DONE_KEEP, "screen.json에서 빠진 것이 있다")
    sent = {}
    for name, shape in OUT.items():
        path = os.path.join(pc, name)
        if not os.path.exists(path):
            bad.append(f"{name}을 안 만들었다")
            continue
        with open(path, encoding="utf-8") as f:
            sent[name] = f.read()
        dto.load(shape, sent[name])
        want(s.sent.get(name) == screen._key(sent[name]), f"{name}: 보낸 것과 적어 둔 것이 다르다")
    want(json.loads(sent.get("market.json", "{}")).get("done") == {k: dto.plain(v) for k, v in w.done.items()}, "창에 마지막 것이 안 갔다")
    files, _ = device.package(gamedata.expedition().icons)
    want(all(files[n].startswith(b"\xef\xbb\xbf") for n in device.SCRIPTS), "BOM이 빠졌다")
    have = json.loads(files["content-icons.json"])["expedition"]
    want({"기폭장치", "체크포인트", "잔존물"} <= set(have), f"지도 아이콘의 견본이 모자란다: {sorted(have)}")
    want(set(device.ISLE) <= set(files), "지도 엔진과 편집 창을 안 놓는다")
    want(f"python = '{device.PYTHON}'".encode() in files["isle.ps1"], "설치가 준비시키는 파이썬이 isle.ps1의 것과 다르다")
    with open(os.path.join(pc, "content-icons.json"), "wb") as f:
        f.write(files["content-icons.json"])

    pics = _pictures()
    _hand_over(pics, os.path.join(pc, "shots"))
    pwsh = _pwsh()
    if not os.path.exists(pwsh):
        return bad + ["pwsh가 없어 창의 PowerShell을 못 돌려 봤다"], {}
    warm = lambda python, engine: json.loads(subprocess.run([pwsh, "-NoProfile", "-NonInteractive", "-Command", link.PRE + device.warm_ps(python, engine)], capture_output=True, text=True, timeout=200).stdout)["why"]
    if real:
        with open(os.path.join(pc, device.ISLE[0]), "wb") as f:
            f.write(files[device.ISLE[0]])
        want(warm(real[0], os.path.join(pc, device.ISLE[0])) is None, "진짜 엔진을 준비시키지 못했다")
    else:
        why = warm(sys.executable, os.path.join(HERE, "fake_engine.py"))
        want(why and "--seed" in why, f"준비하지 못한 까닭을 못 얻었다: {why}")      # 가짜 엔진은 --warm을 모른다
    p = subprocess.run([pwsh, "-NoProfile", "-NonInteractive", "-File", os.path.join(HERE, "check.ps1"), "-Src", link.WIN, "-Work", pc, "-Python", real[0] if real else sys.executable, *(["-Recording", real[1]] if real else [])],
                       capture_output=True, text=True, timeout=600 if real else 80, env={**os.environ, "TZ": "Asia/Seoul"})
    if p.returncode:
        return bad + ["check.ps1: " + (p.stderr or p.stdout)[-600:]], {}
    got = json.loads(p.stdout.strip().splitlines()[-1])
    texts = got["texts"]
    bad += got["errors"] + ([got["last_error"]] if got["last_error"] else [])
    if got["errors"] or real:
        return bad, texts.get("real", texts)
    want(texts["tabs"] == ["home", "judge", "market", "wealth"], f"탭: {texts['tabs']}")
    want(all(EXTRA in texts[k] and not set(s.window.judge.lines) & set(texts[k]) for k in ("overlay", "judge")), f"타일 아래의 줄: {texts['overlay']}, {texts['judge']}")
    want(ASKED in texts["judge"] and ASKED not in texts["overlay"], f"검색 조건의 줄: {texts['overlay']}, {texts['judge']}")
    want(texts["full"] == ["안내1", "안내2", "안내3", "판정1", "판정2", "판정3", "판정4"], f"두 칸이 다 찼을 때: {texts['full']}")
    want("새로 깔아" in texts["old"], "판이 다를 때 말하지 않는다")
    want(texts["ring"] == [True, False, True, False, True, False, True] and texts["free"] == [True] * 3, f"점 찍기에서 빠져나오기: 고리 {texts['ring']}, 풀림 {texts['free']}")
    want(texts["isle"] == ["섬에 들어가면 지도 엔진을 켭니다.", "지도 93%, 남은 쪽: 오른쪽 위\nCtrl+Shift+백틱: 편집 창과 겹쳐 보기", "지도 엔진: 꺼졌습니다(1): 포트가 막혔습니다"], f"지도 엔진의 줄: {texts['isle']}")
    want(texts["shown"] == [False, True] and texts["gone"], f"표시 {texts['shown']}, 엔진이 꺼졌나 {texts['gone']}")
    said = [json.loads(x) for x in texts["engine"]]
    nomap, usual = "지도를 못 찾았습니다. 겹쳐 보이는 지도를 켜 주세요.|plain", texts["isle"][1] + "|plain"
    want(texts["nomap"] == [nomap, nomap, usual, "지도 엔진: BitBlt 5|bad"] and texts["alive"], f"지도를 못 찾았을 때: {texts['nomap']}, 엔진 {texts['alive']}")
    want([x[0] for x in said] == ["/plans", "/view", "/view", "/lose", "/error", "/error", "/error"] and dto.load(IslePlans, json.dumps(said[0][1])) == sample("IslePlans"), f"엔진이 받은 것: {str(said)[:300]}")
    want({"· 착용 레벨 80", "제작", "방어도 증가"} <= set(texts["detail"]) and "· 방어도 16% 증가" not in texts["detail"], f"장갑의 상세: {texts['detail']}")
    want(texts["marks"] == 8, f"지도 위 표시: {texts['marks']}")
    say = [x.split(" | ")[1].split(" (12-")[0] for x in texts["prices"]]
    want(say == ["270 ex (18.0카)", "값 모름", "3.0 div", "도박(최대 404d)", "보스 은혜(10룬) · 값 모름"], f"룬 값: {say}")
    # 창고 검색식: 위키의 글 그대로 복사되고, 된 것만 됐다고 한다
    find, r = list(SEARCHES.values()), texts["searches"]
    want([(x["name"], x["text"]) for x in json.loads(sent["searches.json"])["rows"]] == list(SEARCHES.items()), f"보낸 검색식: {sent['searches.json']}")
    want({"창고 검색식 · 누르면 복사", *SEARCHES} <= set(texts["home"]), f"[컨텐츠]의 검색식: {texts['home']}")
    want("busy" in r.pop("why") and r == {"put": find, "done": ["복사됨"], "again": ["복사됨"], "swapped": True, "back": [0, True], "busy": [0, ""], "late": ["복사됨", find[0]], "trying": 0, "failed": ["복사 못 함", "", 5],
                                          "open": True, "fresh": '"새 식"', "judged": [len(find), False], "none": 0}, f"검색식 단추: {r}")
    # 판정 창 옮기기: 화면 1920x1080, 창 520x200. 32 = 클릭이 게임으로 지나간다
    want(texts["move"] == {"home": "18,560", "locked": "18,560", "on": [0, True, True, True], "high": ["900,100", "900,100"], "low": ["600,700", "600,-180"], "out": "1400,879", "small": ["760,500", "1400,-20"],
                           "back": "1400,860", "off": [32, False, False], "closed": 32, "reset": ["18,560", "18,-320"], "keep": 1, "hide": True, "old": "1376,160"}, f"판정 창 옮기기: {texts.get('move')}")
    # 사망 화면: 찍은 것과, 받으러 갈 때 게임 PC에서 돌리는 글. 한 덩이에 든 사망과 부활은 그 사이에 찍는 스레드가 먼저 돌면 후가 한 장 있다. 둘 다 맞다
    want(texts["death"] in (["전 후 revive", x, "전  switch"] for x in ("전  revive", "전 후 revive")) and texts["skipped"] == 1, f"사망 화면: {texts['death']}, 건너뜀 {texts['skipped']}, {texts['dc']}")
    want(texts["px"] == ["2x2 203040", "5x4 102030"] and not any(n.endswith(".png") for n in texts["shots"]), f"찍은 것과 옛 그림 지우기: {texts['px']}, {texts['shots']}")
    ps = lambda text: json.loads(subprocess.run([pwsh, "-NoProfile", "-NonInteractive", "-Command", link.PRE + text], capture_output=True, text=True, timeout=30).stdout)
    here = ps(device.deaths_ps(pc, [*texts["keys"], "20261218-000000"], texts["keys"], 0))
    want(here["on"] and [json.loads(x)["ts_log"] for x in here["rows"]] == texts["keys"] and len(here["files"]) == len(texts["shots"]) - 1 and all(device.DEATH_FILE.fullmatch(x.split("|")[0]) for x in here["files"]), f"받으러 간 답: {here}")
    want(ps("$e=$null; [void][Management.Automation.Language.Parser]::ParseInput(@'\n" + device.load_ps("C:\\x", "x", 20) + "\n'@, [ref]$null, [ref]$e); ConvertTo-Json @($e | ForEach-Object { [string]$_ })") == [], "poe pc load의 글이 PowerShell이 아니다")
    # 창고 화면: 가르기, 게임이 꺼졌거나 스위치가 꺼졌을 때, 같은 그림, 최근 몇 개만
    for name, (ok, *score) in texts["pics"].items():
        want(ok == ("stash" if name.startswith("창고") else "temple" if name.startswith("사원") else None), f"창고와 사원 가르기: {name} {ok} {score}")
    if pics:
        want(texts["stash"] == {"off": 0, "closed": 0, "other": [1, 0], "kept": 1, "twice": 1, "files": 5, "err": None}, f"창고 화면 저장: {texts['stash']}")
        bad += _temple(texts["temple"])
        with open(os.path.join(pc, "stash.jsonl"), encoding="utf-8") as f:
            names = [dto.load(StashLine, x).name for x in f]
        want(len(names) == 7 and all(device.STASH_FILE.fullmatch(n) for n in names) and sorted(os.listdir(os.path.join(pc, "stash"))) == names[-5:], f"stash.jsonl: {names}")
    want({"123.4 div", "+3.2 div", "모름 2칸", "45.0 div", "오브: 123.4 div · 12-29 23:16에 읽음 · 모름 2칸 · 시세 없음 1종 · 가려져 앞서 읽은 값 3칸", "1,450개", "시세 없음", "12-28: 120.2 div (오브, 모름 3칸)"} <= set(texts["wealth"]), f"재산 탭: {texts['wealth']}")
    bad += reading(pc)
    bad += behind(pc)[0]
    line = link.reader(GAME=q("PathOfExile_KG"), LOG=q("C:\\" + "x" * 90), LOGOFF="100000000", CLIP=q("C:\\" + "x" * 70), REQ=q("C:\\" + "x" * 70), STASH=q("C:\\" + "x" * 70), PREFILTER=q("x" * 80))
    want(len(base64.b64encode((link.PRE + line).encode("utf-16-le"))) < 8000, "reader.ps1이 명령 줄에 싣기에 너무 길다")
    # 창이 적은 단추를 서버가 읽나
    with open(os.path.join(pc, "req.jsonl"), encoding="utf-8") as f:
        press = [feed._request(x, deque()) for x in f]
    say = [(m.op, m.button, m.x, m.y, m.shift, m.cancel) if isinstance(m, PanelPress) else m and m.f for m in press]
    cancel = ("press", "bomb", None, None, None, True)
    want(say == [("start", None, None, None, None, False), ("press", "ok", None, None, None, False), ("press", "bomb", 961, 609, (21.8, 27.4), False), cancel, cancel, cancel,
                 ("end", None, None, None, None, False), "isle"], f"단추: {say}")
    want(all(m.run == RUN for m in press if isinstance(m, PanelPress)), "단추의 창 번호")
    want(press[-1].isle == sample("IsleAsk"), "지도 엔진의 청이 달라졌다")
    with open(os.path.join(pc, "overlay.state.json"), encoding="utf-8") as f:
        want(set(dto.load(PcStateFile, f.read()).switches) == {"tree", "judge", "info", "stash", "temple", "deathcap", "timer", "sound"}, "스위치 여덟")
    return bad, texts


def check() -> ToolStatus:
    t = time.time()
    bad, _ = run()
    return ToolStatus("pc", not bad, "; ".join(bad) or f"보낼 파일 {len(OUT)}개의 모양, 창이 읽고 그리기, 단추, 두 프로세스가 함께 보내기 ({time.time() - t:.0f}초)", None)


if __name__ == "__main__":
    what = sys.argv[1:] or [""]
    if what[0] == "write":
        base.write(DTO_PS1, device.dto_ps1())
    elif what[0] == "title":
        write_title()
    elif what[0] == "stash":
        for name, row in stash_scores(what[1:]).items():
            print(*row, name)
    elif what[0] == "temple":
        print(*map(draw_temple, what[1:]), sep="\n")
    elif what[0] == "behind":          # behind 23.6 = 갓 깔았을 때의 로그 크기(MB)
        folder = base.var("pc-check", "behind-run")
        shutil.rmtree(folder, ignore_errors=True)
        found, clip, whole = behind(folder, float(what[1]), 500)
        shutil.rmtree(folder)
        print(f"복사는 {clip:.1f}초, 로그 끝까지 {whole:.1f}초", found or "괜찮다")
    elif what[0] == "send":
        send(what[1])
    else:
        found, words = run(what[1:3] if what[0] == "real" else None)
        print(json.dumps(words, ensure_ascii=False, indent=1))
        print("\n".join(found) or "괜찮다")
        sys.exit(bool(found))
