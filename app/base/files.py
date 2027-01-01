"""파일 자리, 기계 설정, 쓰기와 잠금, 도구 기록."""
from __future__ import annotations
import contextlib, datetime, fnmatch, glob, json, os, shutil, sqlite3, tempfile, time
from dataclasses import dataclass
from typing import Any

from . import host
from .errors import ToolError

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
KST = datetime.timezone(datetime.timedelta(hours=9))


def now() -> str:
    """한국 시각 ISO 글. DTO의 시각은 모두 이 모양이다"""
    return datetime.datetime.now(KST).isoformat(timespec="seconds")


def home(*parts: str) -> str:
    """원래 폴더 아래의 자리. 코드 사본에서도 엔진, 로그인, 위키는 원래 폴더의 것을 함께 쓴다(.copy)"""
    try:
        with open(os.path.join(ROOT, ".copy"), encoding="utf-8") as f:
            top = f.read().strip()
    except FileNotFoundError:
        top = ROOT
    return os.path.join(top, *parts)


def _blank() -> dict[str, Any]:
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "config-blank.json"), encoding="utf-8") as f:
        return json.load(f)


_POB_CFG = _blank()["pob"]
POB_FOLDER, POB_VERSION = _POB_CFG["folder"], _POB_CFG["version"]


def pob(*parts: str) -> str:
    """쓰는 PoB 엔진의 폴더 아래 자리. 환경 POB_DIR이 있으면 그 폴더(한 번만 다른 판으로 돌릴 때)"""
    return os.path.join((os.environ.get("POB_DIR") or home(POB_FOLDER)).rstrip("/\\"), *parts)


def is_copy() -> bool:
    return home() != ROOT


def _under(top: str, parts) -> str:
    path = os.path.join(top, *parts)
    os.makedirs(os.path.dirname(path) if parts else path, exist_ok=True)
    return path


def var(*parts: str) -> str:
    """helper-autosave(또는 POE_VAR) 아래의 자리. 윗폴더를 만들어 둔다"""
    return _under(os.environ.get("POE_VAR") or os.path.join(ROOT, "helper", "helper-autosave"), parts)


def shared(*parts: str) -> str:
    """사본과 원래 폴더가 함께 세거나 빌리는 것의 자리: 거래소 한도, 로그인 잠금. POE_VAR를 주면 그 아래"""
    return _under(os.environ.get("POE_VAR") or home("helper", "helper-autosave"), parts)


def settings(*parts: str) -> str:
    """helper-settings(또는 POE_SETTINGS) 아래의 자리"""
    return os.path.join(os.environ.get("POE_SETTINGS") or os.path.join(ROOT, "helper", "helper-settings"), *parts)


def write(path: str, text: str) -> None:
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=os.path.basename(path) + ".", suffix=".tmp", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(tmp, os.stat(path).st_mode & 0o777 if os.path.exists(path) else 0o644)
        host.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp)
        raise


def bring(src: str, dst: str, skip: set[str]) -> None:
    """자동 저장 폴더를 베낀다. skip은 맨 위에서 뺄 이름이고 "arch-*"처럼도 적는다. 창고(.db)는 쓰는 중에도 온전하게 뜨는 방법으로 뜨고, 소켓과 잠금은 늘 뺀다"""
    def left(d, names):
        top = os.path.relpath(d, src) == "."
        return [n for n in names if top and any(fnmatch.fnmatchcase(n, s) for s in skip) or n.endswith((".db", ".db-wal", ".db-shm", ".lock", ".tmp", ".sock"))]
    shutil.copytree(src, dst, ignore=left, dirs_exist_ok=True, ignore_dangling_symlinks=True)
    for n in os.listdir(src):
        if n.endswith(".db"):
            with (contextlib.closing(sqlite3.connect(f"file:{os.path.join(src, n)}?mode=ro", uri=True)) as a,
                  contextlib.closing(sqlite3.connect(os.path.join(dst, n))) as b):
                a.backup(b)


@contextlib.contextmanager
def locked(path: str, wait_s: float | None = None):
    """path를 쥔다. 잠그는 파일은 <path>.lock이라 write로 바꿔 넣어도 풀리지 않는다. 쥔 채로 같은 path를 또 쥐면 멈추니 안에서 다시 부르지 않는다"""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)      # 끝이 /인 path는 그 폴더 자체다
    with open(path + ".lock", "a") as f:
        if wait_s is None:
            host.lock(f)
        else:
            end = time.monotonic() + wait_s
            while True:
                try:
                    host.lock(f, wait=False)
                    break
                except BlockingIOError:
                    if time.monotonic() >= end:
                        raise ToolError("busy", f"{os.path.basename(path)}을 다른 일이 쓰고 있다") from None
                    time.sleep(0.05)
        try:
            yield
        finally:
            host.unlock(f)


def append(path: str, row: Any) -> None:
    from . import dto
    line = dto.dump(row) + "\n"
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        host.lock(f)
        f.write(line)
        f.flush()
        host.unlock(f)


def log(module: str, what: str, **data: str | int | float | bool | None) -> None:
    try:
        at = now()
        append(var("log", at[:10] + ".jsonl"), {"at": at, "module": module, "what": what, **data})
    except Exception:      # 기록이 안 된다고 하던 일을 멈추지 않는다
        pass


def logs(since_min: int, module: str | None = None) -> list[dict[str, Any]]:
    cut = datetime.datetime.now(KST) - datetime.timedelta(minutes=since_min)
    since, out = cut.isoformat(timespec="seconds"), []
    for path in sorted(glob.glob(var("log", "*.jsonl"))):
        if os.path.basename(path)[:10] < since[:10]:
            continue
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    row = json.loads(line)
                except ValueError:      # 쓰다 끊긴 줄
                    continue
                if row["at"] >= since and module in (None, row["module"]):
                    out.append(row)
    return out


@dataclass(frozen=True)
class Config:                     # 기계 설정. 사용자의 취향이나 재는 조건은 여기 없다(유저세팅)
    league: str
    character: str
    account: str                  # 내 계정 "이름#번호". 안 적었으면 ""
    pc: dict[str, Any]            # host dir log filter_dir task game_process python isle_port expedition_area_prefix
    chrome: dict[str, Any]        # mcp_caller mcp_url
    kakao: dict[str, Any]         # base site ratio share realtime_max_wait_sec patient_sec rules …
    overlay_ttl: dict[str, int]
    deathcap: dict[str, Any]
    default_setting: str = "내빌드"
    live: dict[str, Any] = None
    daemon: dict[str, Any] = None
    build: dict[str, Any] = None


def _over(a: dict, b: dict) -> dict:
    return {**a, **{k: _over(a[k], v) if isinstance(v, dict) and isinstance(a.get(k), dict) else v for k, v in b.items()}}


def config() -> Config:
    """helper-settings/config.json. config-blank.json 기본값 위에 옛 helper/config.json과 사용자 config.json을 얹는다"""
    path = settings("config.json")
    try:
        with open(path, encoding="utf-8-sig") as f:      # PowerShell로 저장하면 앞에 표시(BOM)가 붙는다
            mine = json.load(f)
    except FileNotFoundError:
        raise ToolError("not_set", "기계 설정이 없다", fix=f"{home(host.SETUP)}를 돌리면 빈 설정이 {path}에 생긴다. 칸의 뜻은 app/base/config-blank.json") from None
    except ValueError as e:
        raise ToolError("not_set", f"기계 설정을 못 읽었다: {e}", fix=f"{path}를 고친다") from None
    try:
        with open(os.path.join(ROOT, "helper", "config.json"), encoding="utf-8") as f:
            mine = _over(json.load(f), mine)
    except FileNotFoundError:
        pass
    blank = _blank()
    gear = mine.get("gear") or {}
    pc_raw = mine.get("pc") or mine.get("windows") or {}
    chrome_raw = mine.get("chrome") or {k: gear.get(k) or "" for k in ("mcp_caller", "mcp_url")}
    return Config(
        league=mine.get("league") or blank["league"], character=mine.get("character") or "", account=mine.get("account") or "",
        pc=_over(blank["pc"], pc_raw),
        chrome=_over(blank["chrome"], chrome_raw),
        kakao=_over(blank["kakao"], mine.get("kakao") or {}),
        overlay_ttl=_over(blank["overlay_ttl"], mine.get("overlay_ttl") or {}),
        deathcap=_over(blank["deathcap"], mine.get("deathcap") or {}),
        default_setting=mine.get("default_setting") or blank["default_setting"],
        live=_over(blank["live"], mine.get("live") or {}),
        daemon=_over(blank["daemon"], mine.get("daemon") or {}),
        build=_over(blank["build"], mine.get("build") or {}))
