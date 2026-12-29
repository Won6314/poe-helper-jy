"""손으로 돌려 보는 입구: python3 -m app.market find --base 루비 --need 치피12 | check | health"""
import argparse, sys
from app import market
from app.base import ToolError, dto
from .commands import COMMANDS

try:
    if sys.argv[1] in ('check', 'health'):
        print(getattr(market, sys.argv[1])())
    else:
        p = argparse.ArgumentParser(prog='poe ' + sys.argv[1])
        p.add_argument('--json', action='store_true')
        COMMANDS[sys.argv[1]].args(p)
        a = p.parse_args(sys.argv[2:])
        got = COMMANDS[sys.argv[1]].run(a)
        print(dto.dump(got) if a.json else COMMANDS[sys.argv[1]].text(got))
except ToolError as e:
    sys.exit(f'{e.code}: {e}')
