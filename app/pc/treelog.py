"""노드 안내의 기록: 게임 PC의 tree_log.jsonl(TreeLog)과 tree_miss의 그림을 받아 사람이 읽게 한다. 줄의 모양은 windows/tree_banner.cs의 TreeLog"""
from __future__ import annotations
import json
import os
from datetime import datetime, timedelta

from app import base
from app.pc import link, screen
from app.pc.link import q

WHY = {"start": "도우미 시작", "switch": "창의 스위치", "hide all": "화면 표시 모두 숨기기", "show again": "화면 표시 다시 보이기"}
HOW = {"local": "근처에서", "global": "트리 전체에서", "wheel": "휠 뒤 트리 전체에서"}
ODD_PX = 100      # 휠 뒤 예상과 이만큼 다르면 둘 중 하나가 틀린 자리다(treeov_gpu.cs가 그림을 남기는 기준과 같다)
KEEP = 60


def pull() -> list[dict]:
    """기록(지금 것과 앞의 것)과 아직 없는 그림을 받는다"""
    d = link.conf()["dir"]
    have = link.run_json(f"""
$d={q(d)}; @{{logs=@(foreach ($n in 'tree_log.1.jsonl','tree_log.jsonl') {{ if (Test-Path -LiteralPath "$d\\$n") {{ $n }} }})
shots=@(if (Test-Path -LiteralPath "$d\\tree_miss") {{ Get-ChildItem -LiteralPath "$d\\tree_miss" -Filter *.png | Sort-Object Name | ForEach-Object {{ $_.Name }} }})}} | ConvertTo-Json -Compress
""")
    rows = []
    for n in have["logs"]:
        to = base.var("screen", "tree", n)
        link.get(d + "\\" + n, to)
        with open(to, encoding="utf-8") as f:
            for line in f:
                try:
                    rows.append(json.loads(line))
                except ValueError:      # 두 프로그램이 함께 적다 깨진 줄
                    continue
    for n in have["shots"][-KEEP:]:
        if not os.path.exists(base.var("screen", "tree", n)):
            link.get(d + "\\tree_miss\\" + n, base.var("screen", "tree", n))
    folder = os.path.dirname(base.var("screen", "tree", "x"))
    for n in sorted(x for x in os.listdir(folder) if x.endswith(".png"))[:-KEEP]:
        os.remove(os.path.join(folder, n))
    return sorted(rows, key=lambda r: r["ts"])


def _seen(r: dict) -> str:
    """맞은 정도: 맞은 원/찾은 원, 1등과 2등 점수, 배율, 걸린 시간"""
    c, z = r.get("circles") or [0], r.get("z", -1)
    out = [f"원 {c[z] if len(c) > z >= 0 else max(c)}개 중 {r.get('inl', 0)}개 맞음"]
    if "net" in r:
        out.append(f"점수 {r['net']}(다음 {r['net2']})" if r["net"] is not None else "맞는 자리 없음")
    if z >= 0:
        out.append(f"배율 {r['s']:.3f}" if r.get("s") else f"배율 {z + 1}번째")
    if r.get("ms"):
        out.append(f"{r['ms']:.0f}ms")
    if r.get("sure") is False:
        out.append("애매해서 안 옮김")
    if r.get("late"):
        out.append(f"누름을 {r['late']}px 늦게 읽음")
    return ", ".join(out)


def _odd(r: dict) -> bool:
    return r["ev"] == "wheel" and r["ok"] and (r["z"] != r["z0"] or r["off"] > ODD_PX)


def _say(r: dict) -> str:
    ev, sec = r["ev"], f"{(r.get('for') or 0) / 1000:.1f}초"
    if ev in ("on", "off"):
        return ("켬" if ev == "on" else "끔") + f" ({WHY.get(r['why'], r['why'])})"
    if ev in ("open", "close"):
        who = "패시브 화면" if r["by"] == "helper" else "트리 위 표시: 화면"
        return f"{who} {'열림' if ev == 'open' else '닫힘'} ({'게임 창 없음' if 'why' in r else '명패 ' + str(r.get('score'))})"
    if ev == "match":
        return f"자리 찾음: 표시가 뜬 지 {sec}, 그 전에 못 찾음 {r['misses']}번. {_seen(r)}"
    if ev == "miss":
        return f"{'놓침' if r['why'] == 'follow' else '자리 못 찾음'}: {sec}째. {_seen(r)}" + (f". 바로 앞에 끌기 {r['mouse']}" if r.get("mouse") else "")
    if ev == "found":
        return f"다시 찾음({HOW[r['how']]}): {sec} 만에, 자리 차이 {r['moved']:.0f}px. {_seen(r)}"
    if ev == "wheel":
        head = f"휠: 배율 {r['z0'] + 1}단계로 예상, "
        return head + (f"어긋남 {r['off']:.0f}px. {_seen(r)}" + (" ← 크게 다름" if _odd(r) else "") if r["ok"] else f"화면에서 확인 못 함. {_seen(r)}")
    if ev == "drag":
        return f"끌기: 마우스 {r['mouse'][0]},{r['mouse'][1]} 트리 {r['dx']:.0f},{r['dy']:.0f}, 어긋남 {r['off']:.0f}px. {_seen(r)}"
    if ev == "press":
        where = f"가장 가까운 노드에서 {r['near']:.0f}, 그 노드의 크기 {r['size']:.0f}, 배율 {r["s"]:.3f}" if "s" in r else f"가장 가까운 노드에서 {r['near']:.0f}, 그 노드의 크기 {r['size']:.0f}" if "size" in r else "앞 판의 기록"
        return f"끌기: 표시는 {'멈춤(노드 위)' if r['node'] else '따라감'}, 트리는 {'따라감' if r['goes'] else '멈춤'}" + (" ← 다름" if r["node"] == r["goes"] else "") + f". {where}. 마우스 {r['mouse'][0]},{r['mouse'][1]}"
    if ev == "rest":
        return f"멈춘 뒤 표시의 어긋남 {r['off']:.1f}px{'' if 'moved' not in r else ', 맞춤' if r['moved'] else ', 멀어서 그대로 둠'}. 화면 가운데 {(960 - r['x']) / r['s']:.0f},{(540 - r['y']) / r['s']:.0f}. {_seen(r)}"
    if ev == "fix":
        return f"크게 고침: {r['off']:.0f}px. {_seen(r)}"
    if ev == "shot":
        return "그림 " + base.var("screen", "tree", r["file"])
    if ev == "exit":
        return f"트리 위 표시 프로그램이 잘못 끝남(코드 {r['code']})"
    if ev == "error":
        return f"오류({r['at']}): {r['msg']}"
    return json.dumps(r, ensure_ascii=False)


def text(rows: list[dict], since_min: int) -> list[str]:
    """시각은 게임 PC의 시계(밀리초)라 녹화와 맞춰 볼 수 있다"""
    cut = (datetime.now(screen.KST) - timedelta(minutes=since_min)).isoformat(timespec="milliseconds")
    rows = [r for r in rows if r["ts"] >= cut]
    if not rows:
        return ["이 시간의 기록이 없다. 스위치가 꺼져 있었거나 패시브 화면을 열지 않았다"]
    n = lambda *ev: sum(r["ev"] in ev for r in rows)
    out = [f"화면 열림 {n('open')}번, 자리 찾음 {n('match')}번, 놓쳤다가 다시 찾음 {n('found')}번, 휠 {n('wheel')}번 가운데 예상과 크게 다름 {sum(map(_odd, rows))}번, 오류 {n('error', 'exit')}번"]
    day = None
    for r in rows:
        if r["ts"][:10] != day:
            day = r["ts"][:10]
            out.append(day)
        out.append(f"{r['ts'][11:23]} {_say(r)}" + (f" (사이에 {r['skipped']}줄 줄임)" if r.get("skipped") else ""))
    return out


def tree_log(since_min: int) -> list[str]:
    return text(pull(), since_min)
