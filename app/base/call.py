"""python -m app.base.call <모듈> <함수>: 새 프로세스 쪽. 모양은 jobs.py에 있다."""
import os, sys

from .jobs import child

if __name__ == "__main__":
    real = os.dup(1)
    os.dup2(2, 1)      # 부른 함수가 찍는 것은 표준 오류로. 표준 출력에는 답 한 줄만
    line = child(sys.argv[1], sys.argv[2])
    sys.stdout.flush()
    with os.fdopen(real, "w", encoding="utf-8") as out:
        out.write(line + "\n")
