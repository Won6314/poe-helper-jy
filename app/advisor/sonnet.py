"""Sonnet에 물을 글을 만들고, 묻고, 답을 읽는다."""
from __future__ import annotations

import json
import os
import subprocess
from typing import Any

from app.contracts import SLOT_KO, CharacterSummary, Item, SlotAdvice

STATUS = ("good", "upgrade", "fix")
ONLY_IF_WORN = ("weapon1_swap", "weapon2_swap", "gloves_jewel")   # 비어 있으면 묻지 않는 칸
MAX_LINES = 8


class AskFailed(Exception):
    """이번 물음의 실패. 까닭이 Diagnosis.error가 된다."""


def slots_to_ask(summary: CharacterSummary) -> list[str]:
    return [s for s in SLOT_KO if s != "shield" and (s in summary.gear or s not in ONLY_IF_WORN)]


def _item(it: Item | None) -> dict[str, Any] | None:
    if it is None:
        return None
    lines = [l.text for l in it.lines if not l.hidden and l.kind != "rune"]
    return {"이름": it.name, "베이스": it.base or it.base_en, "등급": it.rarity, "품질": it.quality, "홈": it.sockets,
            "룬": it.runes, "타락": it.corrupted, "옵션": lines[:MAX_LINES]}


def _round(x: float) -> float:
    """유효 숫자 셋. 재기의 작은 흔들림으로 다시 묻지 않게 한다."""
    r = float(f"{x:.3g}")
    return int(r) if r.is_integer() else r


def prompt(summary: CharacterSummary, purpose: str) -> str:
    now = summary.now
    state = {
        "레벨": summary.level, "직업": summary.char_class, "잰 조건": summary.label,
        "값": {name: _round(now.values[key]) if key in now.values else "못 잼" for key, name in summary.rows},
        "저항": {k: _round(v) for k, v in sorted(now.values.items()) if k.startswith(("res.", "resTotal."))},
        "경고": summary.warnings,
        "장비": {s: _item(summary.gear.get(s)) for s in slots_to_ask(summary)},
    }
    names = ", ".join(f"{s}={SLOT_KO[s]}" for s in slots_to_ask(summary))
    return f"""너는 Path of Exile 2 장비 조언자다. 아래 [빌드 목표]가 확정된 사실이다(일반 상식과 다르면 빌드 목표를 따른다).
[현재 상태]의 장비와 PoB 계산을 보고 칸마다 지금 상태와 바꿀 것을 한국어로 짧게 진단하라.

[빌드 목표]
{purpose}

[현재 상태] (JSON. 값은 PoB로 잰 것이다. 저항의 res는 상한까지, resTotal은 넘친 것까지. 장비가 null이면 빈 칸, 품질이나 홈이 null이면 모름)
{json.dumps(state, ensure_ascii=False)}

[출력] JSON 객체 하나만, 다른 글 없이:
{{"overall": "전체 판단 2~3문장",
 "priorities": ["가장 먼저 바꿀 칸", "다음 칸", "그다음 칸"],
 "slots": {{"<칸>": {{"status": "good|upgrade|fix", "gap": "지금 부족한 점 한 줄(20자 안팎)", "recommend": "추천 변경 한두 문장", "target": ["목표 옵션", "..."]}}}}}}
- 칸 키는 정확히 이것들: {names}
- status: good = 목표 수준, upgrade = 바꾸면 좋아짐, fix = 꼭 고칠 문제(저항이 상한에 모자람, 요구 능력치 미달 등)
- priorities는 위 칸 키로 셋까지. 빌드 목표에 적힌 유니크 칸은 그 유니크 기준으로 판단한다.
"""


def call(text: str, cfg: dict[str, Any]) -> str:
    # 데몬은 PATH가 없고 cwd가 달라 '~'를 펼쳐 넘긴다. cwd가 /tmp인 것은 프로젝트 지침이 섞이지 않게 하려는 것이다.
    argv = [os.path.expanduser(cfg["claude_bin"]), "-p", "--model", cfg["model"], "--no-session-persistence", "--tools", "",
            "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}', "--output-format", "json"]
    env = dict(os.environ)
    if cfg["config_dir"]:
        env["CLAUDE_CONFIG_DIR"] = os.path.expanduser(cfg["config_dir"])
    try:
        r = subprocess.run(argv, input=text, capture_output=True, text=True, timeout=cfg["timeout_sec"], cwd="/tmp", env=env)
    except subprocess.TimeoutExpired:
        raise AskFailed(f"{cfg['timeout_sec']}초 안에 답이 없음") from None
    except OSError as e:
        raise AskFailed(f"Claude를 띄우지 못함: {e}") from None
    try:
        outer = json.loads(r.stdout)
    except ValueError:
        raise AskFailed(f"Claude 종료 코드 {r.returncode}: {(r.stderr or r.stdout).strip()[:160]}") from None
    if outer.get("is_error"):
        raise AskFailed(f"Claude 오류: {str(outer.get('result'))[:160]}")
    return str(outer.get("result") or "")


def parse(text: str, asked: list[str]) -> tuple[str, tuple[str, ...], dict[str, SlotAdvice]]:
    a, b = text.find("{"), text.rfind("}")
    try:
        d = json.loads(text[a:b + 1])
        rows = {s: d["slots"][s] for s in asked if isinstance(d["slots"].get(s), dict)}
        overall, wanted = str(d["overall"]), list(d["priorities"])
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise AskFailed(f"답의 모양이 다름({type(e).__name__}): {text[:120]}") from None
    if not rows:
        raise AskFailed("답에 칸이 하나도 없음")
    return overall, tuple(s for s in wanted if s in rows)[:3], {s: advice(s, x, "target") for s, x in rows.items()}


def advice(slot: str, x: dict[str, Any], target_key: str) -> SlotAdvice:
    if x.get("status") not in STATUS:
        raise AskFailed(f"{slot}의 status가 세 말 밖: {x.get('status')}")
    target = x.get(target_key)
    return SlotAdvice(status=x["status"], gap=str(x.get("gap") or ""), recommend=str(x.get("recommend") or ""),
                      target=tuple(str(t) for t in target) if isinstance(target, list) else ())
