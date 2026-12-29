from app import account, base
from app.base.cmd import Cmd


def text(s):
    when = s.until and s.until[5:16].replace('T', ' ')
    if s.state == '기다림':
        return f'''허락을 기다리는 중({when}까지)
{s.login_url or ''}

- 위 주소를 폰이나 PC의 브라우저에서 열어 로그인하고 허락을 누른다(허락을 구하는 이름은 Path of Building).
- 그러면 http://localhost:… 로 가면서 페이지가 안 열린다. 정상이다. 주소창의 그 주소를 처음부터 끝까지 복사해 account return에 넘긴다.'''
    if s.state == '됨':
        return '\n'.join([f'로그인됨. 출입증은 {when}까지이고 그 뒤에는 PoB가 스스로 새로 받는다', *(f'- {n}' for n in s.characters)])
    return {'없음': '로그인 안 됨', '풀림': '로그인이 풀렸다'}[s.state] + '. account login으로 주소를 만든다'


def none(_parser):
    pass


COMMANDS = {
    'account login': Cmd(none, lambda a: account.login(), text),
    'account return': Cmd(none, lambda a: account.give(base.stdin()), text),      # 주소는 표준 입력으로만 받는다
    'account status': Cmd(none, lambda a: account.status(), text),
    'account logout': Cmd(none, lambda a: account.logout(), text),
}
