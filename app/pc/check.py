"""견본으로 만든 파일이 5.11의 모양이고 창의 PowerShell이 그것을 읽어 그리는지, 두 프로세스가 함께 불러도 screen.json이 온전한지. 게임 PC에 닿지 않는다.

python -m app.pc.check          확인. 만든 파일은 helper-autosave/pc-check/pc에 남는다
python -m app.pc.check write    windows/dto.ps1을 다시 뽑는다
python -m app.pc.check real <numba가 든 python> <대탐험 녹화>    진짜 지도 엔진을 isle.ps1로 켜고 묻고 끝낸다(1~3분)"""
from __future__ import annotations
import glob
import json
import os
import shutil
import subprocess
import sys
import time
from collections import deque
from dataclasses import replace

from app import base, gamedata
from app.base import dto
from app.contracts import IslePlans, PanelPress, RuneReward, ToolStatus
from app.pc import demo, device, feed, link, screen
from app.pc.shapes import OUT, PcStateFile

HERE = os.path.dirname(os.path.abspath(__file__))
DTO_PS1 = os.path.join(link.WIN, "dto.ps1")
FIRST = ("CharacterSummary", "OverlayCard", "Verdict", "Diagnosis", "TreeMarks", "DeathcapConfig")      # 두 프로세스가 나눠 부르는 것. OverlayCard와 Verdict는 같은 칸이라 한쪽에서 차례로
SECOND = ("NextSteps", "SlotCard", "RunePrices")
RUN = "1798356717114"
EXTRA = "내가 낄 제작: " + " → ".join(["완벽한 제왕의 오브 + 갑충석의 징조"] * 4) + " · 잘 풀리면 지금 낀 것보다 +12.3%"      # 90자를 넘어도 끝까지 보여야 한다


def sample(name: str):
    """견본. 창의 모든 자리가 차게 조금 더한다"""
    x = dto.sample(name)
    if name == "CharacterSummary":
        glove = replace(x.gear["gloves_jewel"], name="Glyph Paw", base="거대한 미트", need_level=80)
        return replace(x, gear={**x.gear, "gloves": glove, "helmet": glove})
    if name == "Verdict":
        return replace(x, extra=(EXTRA,))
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


def _python(env: dict[str, str], *args: str) -> subprocess.Popen:
    return subprocess.Popen([sys.executable, "-m", "app.pc.check", *args], cwd=base.ROOT, env={**os.environ, **env}, stderr=subprocess.PIPE, text=True)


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
    want(set(s.slots) == {"guide", "rare"} and w.header and w.judge and w.advice and w.rune_prices and w.cards and len(w.done) == screen.DONE_KEEP, "screen.json에서 빠진 것이 있다")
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

    pwsh = shutil.which("pwsh") or os.path.expanduser("~/opt/pwsh/pwsh")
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
    want(texts["tabs"] == ["home", "judge", "market"], f"탭: {texts['tabs']}")
    want(all(EXTRA in texts[k] and not set(s.window.judge.lines) & set(texts[k]) for k in ("overlay", "judge")), f"타일 아래의 줄: {texts['overlay']}, {texts['judge']}")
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
    # 사망 화면: 찍은 것과, 받으러 갈 때 게임 PC에서 돌리는 글
    want(texts["death"] == ["전 후 revive", "전  revive", "전  switch"] and texts["skipped"] == 1, f"사망 화면: {texts['death']}, 건너뜀 {texts['skipped']}, {texts['dc']}")
    want(texts["px"] == ["2x2 203040", "5x4 102030"] and not any(n.endswith(".png") for n in texts["shots"]), f"찍은 것과 옛 그림 지우기: {texts['px']}, {texts['shots']}")
    ps = lambda text: json.loads(subprocess.run([pwsh, "-NoProfile", "-NonInteractive", "-Command", link.PRE + text], capture_output=True, text=True, timeout=30).stdout)
    here = ps(device.deaths_ps(pc, [*texts["keys"], "20261218-000000"], texts["keys"], 0))
    want(here["on"] and [json.loads(x)["ts_log"] for x in here["rows"]] == texts["keys"] and len(here["files"]) == len(texts["shots"]) - 1 and all(device.DEATH_FILE.fullmatch(x.split("|")[0]) for x in here["files"]), f"받으러 간 답: {here}")
    want(ps("$e=$null; [void][Management.Automation.Language.Parser]::ParseInput(@'\n" + device.load_ps("C:\\x", "x", 20) + "\n'@, [ref]$null, [ref]$e); ConvertTo-Json @($e | ForEach-Object { [string]$_ })") == [], "poe pc load의 글이 PowerShell이 아니다")
    # 창이 적은 단추를 서버가 읽나
    with open(os.path.join(pc, "req.jsonl"), encoding="utf-8") as f:
        press = [feed._request(x, deque()) for x in f]
    say = [(m.op, m.button, m.x, m.y, m.shift, m.cancel) if isinstance(m, PanelPress) else m and m.f for m in press]
    cancel = ("press", "bomb", None, None, None, True)
    want(say == [("start", None, None, None, None, False), ("press", "ok", None, None, None, False), ("press", "bomb", 961, 609, (21.8, 27.4), False), cancel, cancel, cancel,
                 "advice", ("end", None, None, None, None, False), "isle"], f"단추: {say}")
    want(all(m.run == RUN for m in press if isinstance(m, PanelPress)), "단추의 창 번호")
    want(press[-1].isle == sample("IsleAsk"), "지도 엔진의 청이 달라졌다")
    with open(os.path.join(pc, "overlay.state.json"), encoding="utf-8") as f:
        want(set(dto.load(PcStateFile, f.read()).switches) == {"tree", "judge", "info", "deathcap", "timer", "sound"}, "스위치 여섯")
    return bad, texts


def check() -> ToolStatus:
    t = time.time()
    bad, _ = run()
    return ToolStatus("pc", not bad, "; ".join(bad) or f"보낼 파일 {len(OUT)}개의 모양, 창이 읽고 그리기, 단추, 두 프로세스가 함께 보내기 ({time.time() - t:.0f}초)", None)


if __name__ == "__main__":
    what = sys.argv[1:] or [""]
    if what[0] == "write":
        base.write(DTO_PS1, device.dto_ps1())
    elif what[0] == "send":
        send(what[1])
    else:
        found, words = run(what[1:3] if what[0] == "real" else None)
        print(json.dumps(words, ensure_ascii=False, indent=1))
        print("\n".join(found) or "괜찮다")
        sys.exit(bool(found))
