-- 노드 표: 장면마다, 지금 트리에서 노드를 하나씩 넣거나 뺀 값과 방어도·막기·명중·생명력만 바꾼 꺾인 선. 후보를 추리는 근사이고 결과로 보이지 않는다
local ELE = { Lightning = true, Cold = true, Fire = true }
local function incOf(list, cfg) local r = {}; for _, t in ipairs(TYPES) do r[t] = ELE[t] and list:Sum("INC", cfg, "Damage", "ElementalDamage", t .. "Damage") or list:Sum("INC", cfg, "Damage", t .. "Damage") end return r end
local function armInc(l) return l:Sum("INC", nil, "Armour", "ArmourAndEvasion", "Defences") end
local function pick(o, k, nocrit)   -- nocrit: 치명타가 안 뜬 값으로 보는 장면. 치명타 노드는 이 장면의 피해와 기절을 안 바꾼다
  local m = o.MainHand or {}; local function cap(v) v = v or 0; return (v ~= v or v > 1e9) and 1e9 or v end
  local hc = m.HitChance or 100
  local r = { hit = m.AverageHit or 0, after = o.AftershockEffect or 1, cm = m.CritMultiplier or 1, cc = m.CritChance or 0, ehp = cap(o.TotalEHP), life = o.Life or 0, arm = o.Armour or 0,
    blk = (o.BlockChance or 0) + (o.BlockChanceOverCap or 0), bmax = o.BlockChanceMax or 0, eblk = o.BlockChance or 0, acc = m.Accuracy or o.Accuracy or 0, stun = (o.HeavyStunBuildupAvg or 0) * k,
    str = o.Str or 0, dex = o.Dex or 0, int = o.Int or 0, rstr = o.ReqStr or 0, rdex = o.ReqDex or 0, rint = o.ReqInt or 0,
    phys = cap(o.PhysicalMaximumHitTaken), ele = cap(math.min(o.FireMaximumHitTaken or 0, o.ColdMaximumHitTaken or 0, o.LightningMaximumHitTaken or 0)),
    fr = o.FireResist or 0, cr = o.ColdResist or 0, lr = o.LightningResist or 0, xr = o.ChaosResist or 0 }
  if m.AverageHit and (o.OffHand or {}).AverageHit then r.hit, r.stun = JOIN(o, function(h) return h.AverageHit end), (NOCRIT(o).avgStun or 0) * k end   -- 두 무기로 때리면 재는 값과 같게 합친다
  if nocrit then local z = NOCRIT(o); r.hit = z.noCritHit or error("치명타가 안 뜬 피해를 못 가른다", 0); r.stun = (z.noCritStun or error("치명타가 안 뜬 기절을 못 가른다", 0)) * k; r.cc, r.cm = 0, 1 end
  r.hstun = r.stun * hc / 100; for _, t in ipairs(TYPES) do r["h" .. t] = JOIN(o, function(h) return h[t .. "HitAverage"] or 0 end) or 0 end
  return r
end
function RELINE(lines) SETMODS(lines); FINISHMODS(); FRAME() end   -- 넣는 줄을 바꿔 다시 셈한다

-- 노드 하나를 넣거나 뺀 output. calc는 비교용 셈, extra는 함께 바꿀 것(repItem 따위). 돌려주는 것: output, 부호(-1 = 이미 듣는 노드를 뺀 값), 쓰고 되돌리는 함수
function NODEOUT(n, scene, calc, extra)
  local env = build.calcsTab.mainEnv; local mode, ml0 = n.allocMode or 0, n.modList; local ov = copyTable(extra or {}, true); local more = NODELINES(n, scene); local on = n.alloc and (mode == 0 or mode == env.weaponSet)
  local lines = table.concat(LINES, "\n")
  if #more > 0 and on then   -- 이 노드 때문에 넣은 줄도 같이 뺀다
    local L = {}; for _, l in ipairs(LINES) do L[#L + 1] = l end
    for _, x in ipairs(more) do for i, l in ipairs(L) do if l == x then table.remove(L, i) break end end end
    RELINE(table.concat(L, "\n")); calc = build.calcsTab:GetMiscCalculator()
  elseif #more > 0 then
    n.modList = new("ModList"):ModList(); n.modList:AddList(ml0)
    for _, x in ipairs(more) do for _, m in ipairs(modLib.parseMod(x) or {}) do n.modList:AddMod(modLib.setSource(copyTable(m), "Tree:" .. n.id)) end end
  end
  if on then ov.removeNodes = { [n] = true } elseif n.alloc then n.allocMode = 0 else n.allocMode = 0; ov.addNodes = { [n] = true } end   -- 다른 세트의 노드: 공용이 됐을 때
  local ok, o = pcall(calc, ov)
  return ok and o or nil, on and -1 or 1, function() n.allocMode = mode; n.modList = ml0; if #more > 0 and on then RELINE(lines) end end, not ok and tostring(o) or nil
end

local CURVES = { { "arm", "%d%% more Armour", { -70, -50, -35, -25, -15, -7, 7, 15, 25, 40, 60, 90 } }, { "eblk", "%d%% more Block chance", { -60, -45, -32, -22, -14, -7, 7, 14, 25, 45 } },
  { "acc", "%d%% more Accuracy Rating", { -60, -45, -30, -15, 15, 35, 70 } }, { "life", "+%d to maximum Life", { -900, -600, -400, -200, 200, 400, 600, 900 } } }
local function probe(scene, a)
  local o, k = SCENE(scene); if not o then error("bad_input|" .. scene .. ": " .. k, 0) end
  local nc; for _, s in ipairs(a.no_crit) do nc = nc or s == scene end
  local tab = build.calcsTab; local calc, o0 = tab:GetMiscCalculator(); local env = tab.mainEnv; local sk = env.player.mainSkill; local cfg = sk.weapon1Cfg or sk.skillCfg
  local out = { base = pick(o0, k, nc), nodes = {}, failed = {}, curves = {} }; local i0, a0 = incOf(sk.skillModList, cfg), armInc(env.modDB); out.base.ai = a0; for t, v in pairs(i0) do out.base["i" .. t] = v end
  local small = 0; for _, n in pairs(SP.allocNodes) do small = small + n.modList:Sum("INC", nil, "SmallPassiveSkillEffect") end
  for _, id in ipairs(a.ids) do local n = SP.nodes[id]; local key = tostring(id)
    if not n then out.failed[key] = "없는 노드" else
      local r, sign, undo, why = NODEOUT(n, scene, calc)
      if r then local ok, p = pcall(pick, r, k, nc); if ok then
        local ml = new("ModList"):ModList(sk.skillModList); ml:AddList(tab.calcs.buildModListForNode(env, n, nil, small)); for t, v in pairs(incOf(ml, cfg)) do p["i" .. t] = v - i0[t] end   -- 노드가 주는 증가(넣는 쪽 부호)
        local md = new("ModList"):ModList(env.modDB); md:AddList(tab.calcs.buildModListForNode(env, n, nil, small)); p.ai = armInc(md) - a0; p.sign = sign; out.nodes[key] = p else out.failed[key] = tostring(p) end
      else out.failed[key] = why:sub(1, 200) end
      undo() end end
  if a.curves then local lines = table.concat(LINES, "\n"); local function at(l) RELINE(lines .. "\n" .. l); return pick(tab.mainOutput, k, nc) end
    for _, c in ipairs(CURVES) do local t = {}
      for _, v in ipairs(c[3]) do local l = c[2]:format(math.abs(v)); if v < 0 then l = l:gsub("more", "less"):gsub("^%+", "-") end; t[#t + 1] = at(l) end
      if c[1] == "eblk" then t[#t + 1] = at("80% more Block chance\n+6% to maximum Block chance") end
      out.curves[c[1]] = t end end
  return out
end
-- 표를 만들기 전에 한 번: 안 찍은 능력치 칸은 힘으로, 빈 홈에는 그 주얼을 넣었다고 친다
function NODESREADY(a)
  for id, n in pairs(SP.nodes) do if n.isAttribute and not n.alloc then SP:SwitchAttributeNode(id, 1) end end
  if a.jewel then for id, s in pairs(IT.sockets) do local n = SP.nodes[id]; if n and not n.alloc and (not s.selItemId or s.selItemId == 0) then
    local it = new("Item"):Item(a.jewel); if not it.base then error("bad_input|PoB가 못 읽는 주얼", 0) end; it:BuildModList(); IT:AddItem(it, true); SP.jewels[id] = it.id; s.selItemId = it.id end end
    SP:BuildClusterJewelGraphs() end   -- SetSelItemId는 홈마다 트리 전체를 다시 잇는다. 다 끼운 뒤 한 번만 한다
  SP:BuildAllDependsAndPaths(); READY()
end
function NODES(a) local r = {}; for _, s in ipairs(a.scenes) do r[s] = probe(s, a) end return r end
