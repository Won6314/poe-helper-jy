"""창에 올릴 창고 검색식. 글은 위키에만 있고 여기서는 읽어 넘긴다."""
from app import base
from app.base import ToolError
from app.contracts import WikiTopic

def _topic() -> str:
    return base.config().daemon["stash_searches_topic"]


def stash_searches() -> WikiTopic:
    """위키의 그 주제. 주제가 없으면 항목이 없는 것을 준다(창의 단추도 없어진다)"""
    topic = _topic()
    try:
        return base.fresh("wiki", "show", topic)
    except ToolError as e:
        if e.code != "not_found":
            raise
        return WikiTopic(topic, None, "게임", "", ())
