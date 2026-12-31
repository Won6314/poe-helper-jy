"""이 지도와 판에서 어디에 놓나, 이 보상은 얼마인가. 컨텐츠마다 답을 낸다."""
import os

# 따로 도는 일이 프로세스를 여럿 띄우므로, 그 하나하나가 코어를 다 쓰지 않게 한다. numpy를 읽기 전에 정해야 듣는다
os.environ.setdefault('OMP_NUM_THREADS', '1')
os.environ.setdefault('OPENBLAS_NUM_THREADS', '1')

from app.content.castles import castles, castles_list, castles_mark, castles_poll  # noqa: E402
from app.content.expedition import expedition  # noqa: E402
from app.content.island import isle_ask, isle_plans, step  # noqa: E402
from app.content.runes import rune_prices  # noqa: E402
from app.content.temple import picture, temple, temple_view  # noqa: E402
from app.contracts import ToolStatus  # noqa: E402

__all__ = ['castles', 'castles_list', 'castles_mark', 'castles_poll', 'check', 'expedition', 'health', 'isle_ask', 'isle_plans', 'rune_prices', 'step', 'temple', 'temple_view']


def health() -> ToolStatus:
    from app import gamedata
    if '사원' not in {t.name for t in gamedata.tables()}:
        return ToolStatus('content', False, '받은 사원 자료가 없다', 'poe data refresh 사원')
    lost = [r.icon for r in gamedata.temple().rooms if not os.path.isfile(picture(r.icon))]
    return ToolStatus(module='content', ok=not lost, line=f'사원의 견본 그림 {len(lost)}개가 없다: {lost[0]}' if lost else '사원의 견본 그림이 모두 있다', fix='poe data refresh 사원' if lost else None)


def check() -> ToolStatus:
    from app.content.check import check as run
    return run()
