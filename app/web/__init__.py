"""피시방용 웹 화면. 도우미가 안 깔린 PC의 브라우저에서 임시 주소로 들어와, 복사한 아이템을 Ctrl+V로 붙여 판정받는다. 셈은 하지 않고 다른 모듈의 답을 보이기만 한다.

켜고 끄는 것은 run.py(이 컴퓨터), 화면과 답은 server.py(도커 안)다. 도커에는 켤 때 베낀 자료만 있고 로그인 파일, 위키, 장부는 없다."""
from app.web.run import health, password, start, status, stop
from app.web.check import check

__all__ = ['start', 'stop', 'status', 'password', 'health', 'check']
