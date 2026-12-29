"""모든 모듈이 내는 오류 하나. 설계 6.0."""
CODES = ("not_set", "not_found", "bad_input", "blocked", "outside", "engine", "busy", "bug")


class ToolError(Exception):
    """not_set    설정이나 로그인이 없다. fix를 꼭 적는다
    not_found  그런 이름이 없다. say에 비슷한 이름을 셋까지
    bad_input  잘못 적었다. say에 쓸 수 있는 것
    blocked    한도에 걸렸다. until을 꼭 적는다
    outside    바깥 시스템이 답하지 않거나 거절했다
    engine     PoB가 뜨지 않는다
    busy       같은 일이 이미 돌고 있다
    bug        새 프로세스에서 부른 함수가 ToolError가 아닌 것으로 멈췄다. base만 낸다"""

    def __init__(self, code, say: str, fix: str | None = None, until: str | None = None):
        if code not in CODES:
            raise ValueError(f"모르는 오류 종류: {code}")
        super().__init__(say)
        self.code, self.say, self.fix, self.until = code, say, fix, until

    def __str__(self):
        return self.say + (f" (~{self.until})" if self.until else "") + (f"\n→ {self.fix}" if self.fix else "")

    def __reduce__(self):
        return ToolError, (self.code, self.say, self.fix, self.until)
