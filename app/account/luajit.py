"""윈도우의 luajit 대신: PoB가 함께 주는 lua51.dll(LuaJIT)을 불러 Lua 파일 하나를 돌린다. worker.py만 부른다.

  luajit.py <lua51.dll이 있는 폴더> <파일.lua>

PoB의 socket.dll은 이 lua51.dll에 묶여 있어 lupa 안의 LuaJIT로는 못 부른다."""
import ctypes, os, sys

folder, path = sys.argv[1:3]
os.add_dll_directory(folder)
os.environ["PATH"] = folder + os.pathsep + os.environ.get("PATH", "")      # Lua가 스스로 여는 DLL(socket, libcurl)이 기대는 것까지 찾는다
crt = ctypes.CDLL("ucrtbase")
for fd in (0, 1):
    crt._setmode(fd, 0x8000)      # 글의 길이를 세며 주고받으므로 줄바꿈을 바꾸면 안 된다
L51 = ctypes.CDLL(os.path.join(folder, "lua51.dll"))
P, I, S = ctypes.c_void_p, ctypes.c_int, ctypes.c_char_p
for name, back, given in (("luaL_newstate", P, ()), ("luaL_openlibs", None, (P,)), ("luaL_loadbuffer", I, (P, S, ctypes.c_size_t, S)), ("lua_pcall", I, (P, I, I, I)), ("lua_tolstring", S, (P, I, P)), ("lua_close", None, (P,))):
    f = getattr(L51, name)
    f.restype, f.argtypes = back, given
L = L51.luaL_newstate()
L51.luaL_openlibs(L)
with open(path, "rb") as f:
    text = f.read()
if L51.luaL_loadbuffer(L, text, len(text), b"@" + os.path.basename(path).encode()) or L51.lua_pcall(L, 0, 0, 0):
    sys.stderr.write((L51.lua_tolstring(L, -1, None) or b"?").decode("utf-8", "replace") + "\n")
    sys.exit(1)
L51.lua_close(L)
