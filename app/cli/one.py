"""값 일치 시험(same.py)이 띄우는 명령 하나. 담당과 CPU 묶음은 시험을 부른 명령이 이미 봤다. 사람과 대화는 poe를 쓴다."""
import os, sys

from app.base import ToolError
from app.cli.main import dispatch, say

if __name__ == '__main__':
    if os.environ.get('POE_MARKET') != 'saved' or not os.environ.get('POE_VAR'):      # 진짜 자료로는 못 쓴다: 담당표를 비켜 가는 길이 되지 않게
        sys.exit('시험 폴더에서만 돈다. poe <명령>을 쓴다')
    try:
        sys.exit(dispatch(sys.argv[1:]))
    except ToolError as e:
        sys.exit(say(e))
