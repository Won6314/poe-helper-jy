"""모든 모듈이 쓰는 것. 게임을 모른다. 서명은 설계 6.0.

DTO를 쓰고 읽는 것은 base.dto(dump, load, from_table, sample), 명령의 모양은 base.cmd(Cmd)."""
from . import dto, host
from .jobs import Job, Stopped, ask, fresh, pack, pack_error, spawn
from .chrome import Tab, tab
from .cmd import Cmd
from .errors import ToolError
from .files import POB_VERSION, ROOT, Config, append, bring, config, home, is_copy, locked, log, logs, now, pob, settings, shared, var, write
from .heavy import CPUS, MEMORY_GB, enter_heavy, heavy
from .who import session, stdin
