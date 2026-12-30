-- PoB의 LaunchSubScript를 대신 돌리는 프로그램(worker.py가 luajit으로 띄운다). PoB가 준 Lua 글을 고치지 않고 그대로 실행한다.
-- 글과 인자(출입증이 든 헤더 포함)는 표준 입력으로만 받고 결과는 표준 출력으로만 준다. 명령줄, 파일, 기록에는 아무것도 남기지 않는다.
-- 여기서 채우는 것은 둘: PoB가 부르는 lcurl.safe(시스템 libcurl에 이어 줌)와, 로그인 답을 기다리는 시간(hold).
jit.off()
local ffi = require("ffi")
local out = io.stdout
out:setvbuf("full")

local function get()
	local t = io.read(1)
	if t == "t" then return true elseif t == "f" then return false
	elseif t == "d" then return tonumber(io.read("*l"))
	elseif t == "s" then local n = tonumber(io.read("*l")); return n == 0 and "" or io.read(n) end
	return nil
end
local function put(v)
	local t = type(v)
	if t == "boolean" then out:write(v and "t" or "f")
	elseif t == "number" then out:write("d", string.format("%.17g", v), "\n")
	elseif t == "string" then out:write("s", #v, "\n", v)
	else out:write("n") end
end
local function send(kind, ...)
	local n = select("#", ...)
	out:write(kind, n, "\n")
	for i = 1, n do put((select(i, ...))) end
	out:flush()
end

local hold, script, n = get(), get(), get()
local args = {}
for i = 1, n do args[i] = get() end

print = function() end
function ConPrintf(...) send("P", ...) end
function OpenURL(url) send("O", url) end
function Copy() end

-- PoB는 로그인 답을 60초만 기다린다. 폰에서 허락하고 주소를 옮기는 데 더 걸리므로, hold초가 될 때까지 이 글이 보는 시계를 세워 둔다
if hold then
	local real, t0 = os.time, os.time()
	os.time = function(x)
		if x then return real(x) end
		local now = real()
		return now - t0 < hold and t0 or now + 60
	end
end

package.preload["lcurl.safe"] = function()
	ffi.cdef [[
		typedef void CURL; struct curl_slist;
		typedef size_t (*curl_data)(char *, size_t, size_t, void *);
		CURL *curl_easy_init(void); void curl_easy_cleanup(CURL *);
		int curl_easy_setopt(CURL *, int, ...); int curl_easy_getinfo(CURL *, int, ...); int curl_easy_perform(CURL *);
		const char *curl_easy_strerror(int);
		struct curl_slist *curl_slist_append(struct curl_slist *, const char *); void curl_slist_free_all(struct curl_slist *);
	]]
	local C = ffi.load(os.getenv("POE_CURL") or "libcurl.so.4")
	local M = { OPT_URL = 10002, OPT_PROXY = 10004, OPT_POSTFIELDS = 10015, OPT_USERAGENT = 10018, OPT_HTTPHEADER = 10023, OPT_POST = 47, OPT_FOLLOWLOCATION = 52, OPT_SSL_VERIFYPEER = 64,
		OPT_SSL_VERIFYHOST = 81, OPT_ACCEPT_ENCODING = 10102, OPT_IPRESOLVE = 113, INFO_RESPONSE_CODE = 0x200002 }
	local COPYPOSTFIELDS, POSTFIELDSIZE, NOSIGNAL, WRITE, HEADER = 10165, 60, 99, 20011, 20079
	local E = {}
	E.__index = E
	local function check(r) if r ~= 0 then error("curl: " .. ffi.string(C.curl_easy_strerror(r)), 3) end end
	function E:long(opt, v) check(C.curl_easy_setopt(self.h, opt, ffi.cast("long", v))) end
	function E:text(opt, v) check(C.curl_easy_setopt(self.h, opt, ffi.cast("const char *", v))) end
	function E:list(opt, t)
		local l = nil
		for _, s in ipairs(t) do l = C.curl_slist_append(l, s) end
		self.lists[#self.lists + 1] = l
		check(C.curl_easy_setopt(self.h, opt, ffi.cast("struct curl_slist *", l)))
	end
	function E:setopt(opt, v)
		if opt == M.OPT_SSL_VERIFYPEER or opt == M.OPT_SSL_VERIFYHOST then error("인증서 검사는 끄지 않는다") end
		if opt == M.OPT_POSTFIELDS then self:long(POSTFIELDSIZE, #v); self:text(COPYPOSTFIELDS, v)
		elseif type(v) == "table" then self:list(opt, v)
		elseif type(v) == "string" then self:text(opt, v)
		else self:long(opt, v == true and 1 or v or 0) end
	end
	function E:setopt_url(u) self:text(M.OPT_URL, u) end
	function E:data(opt, f)
		local cb = ffi.cast("curl_data", function(p, a, b) f(ffi.string(p, a * b)); return a * b end)
		self.cbs[#self.cbs + 1] = cb
		check(C.curl_easy_setopt(self.h, opt, cb))
	end
	function E:setopt_headerfunction(f) self:data(HEADER, f) end
	function E:setopt_writefunction(f) self:data(WRITE, f) end
	function E:perform()
		local r = C.curl_easy_perform(self.h)
		if r ~= 0 then local m = ffi.string(C.curl_easy_strerror(r)); return nil, { msg = function() return m end } end
		return self
	end
	function E:getinfo(what)
		local v = ffi.new("long[1]")
		check(C.curl_easy_getinfo(self.h, what, v))
		return tonumber(v[0])
	end
	function E:close()
		C.curl_easy_cleanup(self.h)
		for _, l in ipairs(self.lists) do C.curl_slist_free_all(l) end
		for _, cb in ipairs(self.cbs) do cb:free() end
	end
	function M.easy()
		local e = setmetatable({ h = C.curl_easy_init(), lists = {}, cbs = {} }, E)
		e:long(NOSIGNAL, 1)
		return e
	end
	return M
end

local f, err = loadstring(script, "=PoB")
if not f then send("E", err) return end
local function done(ok, ...)
	if ok then send("R", ...) else send("E", tostring((...))) end
end
done(pcall(f, unpack(args, 1, n)))
