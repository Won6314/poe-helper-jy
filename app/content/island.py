"""게임 중의 대탐험. 지도를 읽고 고치는 일은 게임 PC의 지도 엔진과 편집 창이 한다. 여기서는 청이 오면 배치를 따로 찾고, 창에는 시작했다는 것만 적는다."""
import os

from app import base, gamedata
from app.base import ToolError
from app.content.expedition import scores_of
from app.content.expedition_plan import improve
from app.contracts import IsleAsk, IslePlans, LiveState, Panel, PanelLine, PanelPress

_job, _last, _told = None, None, True               # 도는 찾기, 마지막 답, 그것을 이미 주었나
_waiting = False                                    # 창은 켰고 섬에는 아직 안 들어갔다


def _file():
    return base.var('content', 'expedition', 'plans.json')


def search(ask: IsleAsk) -> None:
    """따로 도는 프로세스. 나오는 대로 plans.json을 바꿔 쓴다."""
    for done, plans in improve(ask, scores_of(ask.icons), gamedata.expedition()):
        base.write(_file(), base.dto.dump(IslePlans(id=ask.id, done=done, plans=plans, error=None)))


def _stop():
    global _job
    if _job:
        _job.kill()
    _job = None


def isle_ask(ask: IsleAsk) -> None:
    global _job, _last, _told
    _stop()
    if os.path.exists(_file()):
        os.remove(_file())
    _last, _told = IslePlans(id=ask.id, done=0, plans=(), error=None), False
    _job = base.spawn('content.island', 'search', ask)


def isle_plans() -> IslePlans | None:
    global _job, _last, _told
    if _job:
        over = _job.done()                          # 먼저 본다: 끝난 뒤에 읽으면 마지막 답까지 들어 있다
        if os.path.exists(_file()):
            with open(_file(), encoding='utf-8') as f:
                new = base.dto.load(IslePlans, f.read())
            if new.done != _last.done:
                _last, _told = new, False
        if over:
            job, _job = _job, None
            try:
                job.result()
            except ToolError as e:
                _last, _told = IslePlans(id=_last.id, done=_last.done, plans=_last.plans, error=e.say), False
    if _told:
        return None
    _told = True
    return _last


def _panel(*lines):
    return Panel(title='대탐험', lines=lines, progress=None, busy=False, buttons=(), choices=(), marks=(), anchors=(), pick=None)


def step(press: PanelPress | None, live: LiveState) -> Panel | None:
    global _waiting
    inside = (live.area_id or '').startswith('ExpeditionLogBook_')
    if press and press.op == 'end':
        _waiting = False
        _stop()
        return None
    if not (press and press.op == 'start') and not _waiting:
        return None                                 # 지역이 바뀌었을 때 None이면 데몬이 창을 닫는다
    _waiting = not inside
    if _waiting:
        return _panel(PanelLine(text='대탐험 섬에 들어가면 시작합니다.', tone=None))
    return _panel(PanelLine(text='지도를 켠 채 평소처럼 걸으세요.', tone='strong'), PanelLine(text='지도가 다 차면 편집 창이 뜹니다.', tone='dim'))
