-- 재기. PoB 파일 하나(LOAD)를 MeasureSetup 하나(SETUP)로 잰다. 스킬 이름, 조건, 적의 수치는 여기에 없다. 모두 SETUP이 받은 것에서 온다.
-- 차례: SETUP(setup) -> LOAD(xml) -> READY() -> MEASURE(opt). 장면만 걸려면 SCENE(이름).
-- 빌드 파일에서 쓰는 것은 장비, 젬, 트리, 퀘스트 선택뿐이다. 파일에 남은 다른 PoB 설정은 지우고 새로 건다.
TYPES = { "Physical", "Fire", "Cold", "Lightning", "Chaos" }
local ELE = { "Fire", "Cold", "Lightning" }
local RANK = { normal = "None", boss = "Boss", pinnacle = "Pinnacle" }
local RULES, SCENES, ENEMY
local TRIG = {}   -- 보조 젬이 일으키는 스킬의 원래 레벨 표
local UNDO = {}   -- SETUP이 PoB의 자료를 바꾸기 전의 것으로 되돌리는 함수들
function RESET()   -- 프로세스를 가르지 않는 pool.py가 일마다 부른다
  FILL = nil   -- 저항을 채워 재라는 표시. MEASURE만 새로 정하므로 남으면 다음 일이 저항 +300%로 잰다
  for i = #UNDO, 1, -1 do UNDO[i]() end; UNDO = {}
  for name, old in pairs(TRIG) do local ge = data.skills[name]; for i in pairs(old.levels) do ge.levels[i] = old.levels[i]; ge.statSets[1].levels[i] = old.set[i] end end
end

function SETUP(s)
  RULES, SCENES, ENEMY = s.rules, {}, {}
  for _, e in ipairs(s.enemies) do ENEMY[e.who] = e end
  for _, sc in ipairs(RULES.scenes) do
    if sc.trigger and not TRIG[sc.trigger] then local t = data.skills[sc.trigger] or error("bad_input|PoB에 없는 스킬: " .. sc.trigger, 0)
      TRIG[sc.trigger] = { levels = copyTable(t.levels, true), set = copyTable(t.statSets[1].levels, true) } end
    SCENES[sc.name] = sc
  end
  for _, f in ipairs(RULES.fixes) do
    if f.what == "baseFlags" then if data.skills[f.skill] then local ss = data.skills[f.skill].statSets[1]; local was = ss.baseFlags; UNDO[#UNDO + 1] = function() ss.baseFlags = was end; ss.baseFlags = f.put end
    else for _, k in pairs(data.skills) do if k.name == f.skill then for _, ss in ipairs(k.statSets or {}) do for _, ms in pairs(ss.statMap or {}) do for _, m in ipairs(ms) do
      for _, tag in ipairs(m) do if type(tag) == "table" and tag.type == "PerStat" and tag.limit == f.put.from then UNDO[#UNDO + 1] = function() tag.limit = f.put.from end; tag.limit = f.put.to end end end end end end end end
  end
end

-- "Causes 30% increased Stun Buildup"은 그 무기의 타격에만 듣는다(게임 자료의 이름이 local_hit_damage_stun_multiplier_+%. 전체에 듣는 것은 "Causes" 없이 적힌다).
-- PoB는 둘을 똑같이 읽어 다른 손의 타격에도 넣으므로 그 손에 묶는다. {Hand}는 PoB가 무기를 낀 손으로 바꾼다
local parseMod = modLib.parseMod
function modLib.parseMod(line, ...)
  local mods, extra = parseMod(line, ...)
  if mods and line:lower():find(ENGINE_CFG.local_stun_pattern) then for _, m in ipairs(mods) do
    if m.name == "EnemyHeavyStunBuildup" then table.insert(m, { type = "Condition", var = "{Hand}Attack" }) end end end
  return mods, extra
end

-- PoB의 BuildOutput은 화면을 채우려고 켜진 스킬 전부, 계산 탭용 한 벌, 비교용 한 벌까지 셈한다. 읽는 것은 주 스킬의 값(mainEnv)뿐이라 그것만 셈하고, 비교용은 부를 때 셈한다
local CT = common.classes.CalcsTab; build.RefreshStatList = function() end
local function mainOf(tab) local env = tab.calcs.initEnv(tab.build, "MAIN"); tab.calcs.perform(env); return env end
function CT:BuildOutput(check)
  for _, n in pairs(self.build.spec.nodes) do n.finalModList = n.modList end
  self.mainEnv = mainOf(self)
  if self.build.skillsTab:ReconcileSocketGroupWeaponSets(self.mainEnv, check) then
    wipeGlobalCache(); self.mainEnv = mainOf(self); self.build.skillsTab:CacheSocketGroupWeaponSetValidity(self.mainEnv) end
  self.mainOutput = self.mainEnv.player.output; self.calcsEnv, self.calcsOutput, self.miscCalculator = self.mainEnv, self.mainOutput, nil
end
function CT:GetMiscCalculator()
  if LOADING then return end
  if not self.miscCalculator then self.miscCalculator = { self.calcs.getMiscCalculator(self.build) } end
  return self.miscCalculator[1], self.miscCalculator[2]
end
function FRAME() wipeGlobalCache(); build.buildFlag = false; build.calcsTab:BuildOutput() end
function SETMODS(t) local cs = build.configTab.configSets[build.configTab.activeConfigSetId]; cs.customModsList = { { title = "Default", enabled = true, text = t } }; CI.customMods = t; build.configTab:BuildModList() end
function GEMNAME(g) return g.gemList[1] and g.gemList[1].gemData and g.gemList[1].gemData.name end
local function group(n, set)   -- 이름이 같은 묶음이 둘이면 그 무기 세트에서 쓰는 것을 고른다
  local a, b; for i, g in ipairs(build.skillsTab.socketGroupList) do if GEMNAME(g) == n and g.enabled ~= false then if not set or g["set" .. set] ~= false then return i, g end; a, b = a or i, b or g end end return a, b end
local function hasGem(g, n) for _, x in ipairs(g and g.gemList or {}) do if x.enabled ~= false and x.gemData and x.gemData.name == n then return true end end return false end
local function anyGem(n) for _, g in ipairs(build.skillsTab.socketGroupList) do if g.enabled ~= false and hasGem(g, n) then return true end end end

local KEEP, TOG, MAIN
function LOAD(xml)
  for _, tag in ipairs { "PathOfBuilding2", "Build", "Tree", "Items", "Skills" } do if not xml:find("<" .. tag .. "[%s>]") then error("bad_input|PoB 빌드 글이 아니다(" .. tag .. "이 없다)", 0) end end
  LOADING = true; loadBuildFromXML(xml, "t"); LOADING = false
  IT, SP, CI = build.itemsTab, build.spec, build.configTab.input
  MAIN = build.mainSocketGroup   -- PoB에서 골라 둔 주 스킬. 장면을 걸면 바뀐다
end

-- 친화 주얼은 옵션 줄의 태그로 장비를 센다. 매물, 복사 글, 손으로 적은 글로 만든 장비에는 태그가 없어 PoB의 옵션 자료에서 같은 문구의 것을 찾아 채운다.
-- 저장하는 글에는 넣지 않는다: 보이는 수에 이미 든 옵션 강화를 PoB가 태그를 보고 한 번 더 곱한다
local TAGS = {}
local function shape(l) l = l:lower():gsub("%([%+%-]?[%d%.]+%-[%+%-]?[%d%.]+%)", "#"):gsub("[%d%.]*%d", "#"):gsub("[%+%-]#", "#"):gsub("reduced", "increased"):gsub("%f[%a]less%f[%A]", "more"); return l end
local function tagged(pool)   -- 문구 -> 그 줄을 가진 옵션들(태그가 없는 것도. 빼면 딴 옵션의 태그가 붙는다). 줄이 하나인 옵션이 먼저다: 둘을 함께 주는 옵션의 태그에는 다른 줄의 것도 섞여 있다
  if not TAGS[pool] then local by = {}; TAGS[pool] = by
    for _, m in pairsSortByKey(data.itemMods[pool] or {}) do if m.modTags then for _, l in ipairs(m) do local k = shape(l); by[k] = by[k] or {}; table.insert(by[k], m) end end end
    for _, ms in pairs(by) do local one, more = {}, {}; for _, m in ipairs(ms) do table.insert(#m == 1 and one or more, m) end; for i = 1, #one + #more do ms[i] = one[i] or more[i - #one] end end end
  return TAGS[pool]
end
local function tagsOf(it, line)
  local k, own = shape(line), data.itemMods[it.base.type] and it.base.type or "Item"; local any
  for _, pool in ipairs(it.rarity == "UNIQUE" and { "Exclusive", own } or { own, "Desecrated", "Bloodmarked", "Exclusive" }) do
    for _, m in ipairs(tagged(pool)[k] or {}) do if m.weightKey and it:GetModSpawnWeight(m) > 0 then return m.modTags end; any = any or m.modTags end end
  return any
end
function FILLTAGS(it)
  local i, base = 0, {}; for l in (it.base.implicit or ""):gmatch("[^\n]+") do i = i + 1; base[shape(l)] = (it.base.implicitModTypes or {})[i] end
  for _, ml in ipairs(it.implicitModLines) do if #(ml.modTags or {}) == 0 then ml.modTags = base[shape(ml.line)] or ml.modTags end end
  for _, ml in ipairs(it.explicitModLines) do if #(ml.modTags or {}) == 0 then ml.modTags = tagsOf(it, ml.line) or ml.modTags end end
end

-- 불러온(또는 고친) 빌드를 재기 전에 한 번. 트리나 장비를 바꿨으면 다시 부른다
function READY()
  KEEP = {}; for k, v in pairs(CI) do if k:find("^quest") then KEEP[k] = v end end
  for _, s in pairs(IT.slots) do local it = s.selItemId and IT.items[s.selItemId]; if it and it.base then FILLTAGS(it) end end
  FRAME(); TOG = {}   -- 이름에 그 글이 든 스킬은 장면이 켤 때만 켠다(함성 따위)
  for key, part in pairs(RULES.toggles) do TOG[key] = {}
    for _, g in ipairs(build.skillsTab.socketGroupList) do local n = GEMNAME(g); if n and g.enabled ~= false and n:find(part, 1, true) then table.insert(TOG[key], g) end end end
  for _, s in pairs(IT.slots) do for _, o in ipairs(RULES.off_slots) do if s.slotName and s.slotName:find("^" .. o) then s.active = false; if IT.activeItemSet[s.slotName] then IT.activeItemSet[s.slotName].active = false end end end end
  for id in pairs(build.calcsTab.mainEnv.grantedPassives or {}) do local n = SP.nodes[id]   -- 목걸이에 바른 노드를 한 세트에만 찍어 두었어도 두 세트에 다 듣는다. PoB는 찍은 세트에만 넣는다
    if n and n.alloc and (n.allocMode or 0) ~= 0 then n.allocMode = 0 end end
end

-- ── 장면 걸기 ──
local function on(swap, scene) if not swap.scenes then return true end for _, n in ipairs(swap.scenes) do if n == scene then return true end end end
-- 노드 하나가 이 장면에서 더 넣어야 하는 줄. 비교용 셈으로 노드를 넣어 볼 때는 PoB가 이 줄을 모르므로 따로 더한다
function NODELINES(node, scene)
  local r = {}
  for _, l in ipairs(node.sd or {}) do for _, s in ipairs(RULES.swaps) do if s.where == "node" and on(s, scene) and l:find(s.find) then for _, to in ipairs(s.put) do r[#r + 1] = (l:gsub(s.find, to)) end end end end
  return r
end
local function worn(set)   -- 이 무기 세트에서 끼는 칸의 아이템
  local r = {}
  for name, s in pairs(IT.slots) do local it = s.selItemId and IT.items[s.selItemId]; local swap = name:find("Swap") and 2 or name:find("^Weapon %d") and 1
    if it and (not swap or swap == set) and not name:find("^Flask") and not name:find("^Charm") and (not s.nodeId or SP.allocNodes[s.nodeId]) then r[#r + 1] = { name, it } end end
  table.sort(r, function(a, b) return a[1] < b[1] end); return r
end
local function nodesOn(set) local r = {}
  for id, n in pairs(build.calcsTab.mainEnv.allocNodes) do local m = n.allocMode or 0; if m == 0 or m == set then r[#r + 1] = n end end
  table.sort(r, function(a, b) return a.id < b.id end); return r end
local function itemLines(it) local r = {}
  for _, k in ipairs { "enchantModLines", "runeModLines", "implicitModLines", "explicitModLines" } do for _, ml in ipairs(it[k] or {}) do if not ml.line:find("^Bonded:") then
    r[#r + 1] = { itemLib.applyRange(ml.line, ml.range or 0.5, ml.valueScalar), ml } end end end
  return r end

-- 돌려주는 것: PoB output, 기절에 곱할 배율. 재는 스킬이 없으면 nil과 까닭
function SCENE(name)
  local sc = SCENES[name] or error("bad_input|없는 장면: " .. tostring(name), 0); local e = ENEMY[sc.against == "rare" and "mob" or sc.against]
  for k in pairs(CI) do CI[k] = nil end
  for k, v in pairs(KEEP) do CI[k] = v end
  for k, v in pairs(RULES.always) do CI[k] = v end
  for _, n in ipairs(sc.groups) do for k, v in pairs(RULES.groups[n] or error("bad_input|없는 조건 묶음: " .. n, 0)) do CI[k] = v end end
  CI.resistancePenalty = RULES.res_penalty
  CI.enemyIsBoss = RANK[e.hits_as]; CI.enemyLevel = e.level; CI.enemyArmour = e.armour
  for _, t in ipairs(ELE) do CI["enemy" .. t .. "Resist"] = e.res[t:lower()] or 0 end
  CI.enemyChaosResist = e.res.chaos or 0
  if sc.against == "rare" then CI.conditionEnemyRareOrUnique = true end
  local want = {}; for _, k in ipairs(sc.toggles) do want[k] = true end
  for key, gs in pairs(TOG) do for _, g in ipairs(gs) do g.enabled = want[key] or false end end
  local set = sc.weapon_set; local gi, g
  if sc.skill == "" then   -- 빈 세팅: 빌드가 골라 둔 주 스킬을 그 스킬이 되는 무기 세트에서 잰다
    gi, g = MAIN, build.skillsTab.socketGroupList[MAIN]; if not g then return nil, "이 빌드에는 주 스킬이 없다" end
    if g["set" .. set] == false then set = 3 - set end
  else gi, g = group(sc.skill, set); if not gi then return nil, "이 스킬이 없다: " .. sc.skill end end
  IT.activeItemSet.useSecondWeaponSet = set == 2; IT.activeItemSet.weaponSet = set
  if next(sc.part) then local x = g.gemList[1]; x.statSet = x.statSet or {}; for id, i in pairs(sc.part) do x.statSet[id] = i end; g.mainActiveSkill = 1 end
  build.mainSocketGroup = gi; SETMODS(table.concat(RULES.lines, "\n")); FRAME()   -- 이 세트에서 찍힌 노드(바른 것 포함)를 먼저 알아낸다
  if sc.trigger then   -- 보조 젬이 일으키는 스킬은 끼운 젬의 레벨을 그대로 쓴다(PoB는 보조 젬 레벨 1로 셈한다)
    local lv, at = build.calcsTab.mainEnv.player.mainSkill.activeEffect.level
    for i, s in ipairs(g.displaySkillList or {}) do if s.activeEffect.grantedEffect.id == sc.trigger then at = i end end
    if not at then return nil, "이 스킬이 없다: " .. sc.trigger end
    local ge, old = data.skills[sc.trigger], TRIG[sc.trigger]
    for i in pairs(old.levels) do ge.levels[i] = old.levels[lv]; ge.statSets[1].levels[i] = old.set[lv] end
    g.mainActiveSkill = at
  end
  local L = {}; for _, l in ipairs(RULES.lines) do L[#L + 1] = l end
  for _, n in ipairs(nodesOn(set)) do for _, l in ipairs(NODELINES(n, name)) do L[#L + 1] = l end end
  for _, w in ipairs(worn(set)) do for _, x in ipairs(itemLines(w[2])) do for _, s in ipairs(RULES.swaps) do
    if s.where == "item" and on(s, name) and x[2].extra and x[1]:find(s.find) then for _, to in ipairs(s.put) do L[#L + 1] = (x[1]:gsub(s.find, to)) end end end end end   -- PoB가 스스로 읽는 줄이면 넣지 않는다
  for _, x in ipairs(sc.lines) do if (not x.gem or hasGem(g, x.gem)) and (not x.any_gem or anyGem(x.any_gem)) then L[#L + 1] = x.line end end
  if FILL then L[#L + 1] = "+300% to all Elemental Resistances"; L[#L + 1] = "+300% to Chaos Resistance" end
  LINES = L; SETMODS(table.concat(L, "\n"))
  if e.damage ~= 1 then   -- PoB가 그 등급과 레벨로 정한 기본 피해에 곱한다
    local ph = build.configTab.placeholder
    for _, t in ipairs(TYPES) do CI["enemy" .. t .. "Damage"] = (tonumber(ph["enemy" .. t .. "Damage"]) or 0) * e.damage end
    build.configTab:BuildModList()
  end
  FINISHMODS = function()   -- SETMODS는 적의 옵션을 지우고 새로 만든다. 그 뒤에 늘 부른다
    if sc.against == "rare" and e.curse_less ~= 0 then for _, n in ipairs { "ExposureEffectOnSelf", "CurseEffectOnSelf" } do
      build.configTab.enemyModList:NewMod(n, "MORE", -e.curse_less, "Rare", { type = "Condition", var = "Effective" }) end end   -- PoB는 고유 등급의 것만 넣는다
  end
  FINISHMODS()
  local pob = 1   -- PoB가 이 등급에 넣은 기절 한계의 배율. 고유 등급 공통의 6배(source "Unique")는 빼고 보스 몫만 본다: EnemySpec.stun이 그 몫이다
  for _, m in ipairs(build.configTab.enemyModList) do if m.name == "PoiseThreshold" and m.type == "MORE" and m.source ~= "Unique" then pob = pob * (1 + m.value / 100) end end
  FRAME(); return build.calcsTab.mainOutput, pob / e.stun
end

-- 두 무기로 때리는 공격이면 두 손의 값을 PoB처럼 합친다(CalcOffence의 combineStat "DPS"). 둘째 답: 2 = 한 번 쓸 때 무기마다 한 번씩 맞는 두 타격의 합, 1 = 번갈아 때리는 한 타격(두 무기의 평균), 없음 = 한 손.
-- PoB의 AverageDamage는 두 타격으로 때리는 스킬에서도 평균이고, 두 번 맞는 것은 DPS 배율과 AverageBurstHits에만 넣는다. 그래서 손마다의 값을 더해도 두 번 세지 않는다
function JOIN(o, f)
  local a, b, sk = o.MainHand, o.OffHand, build.calcsTab.mainEnv.player.mainSkill
  if not a or not a.AverageHit then return nil end
  if not b or not b.AverageHit then return f(a, sk.weapon1Cfg) end
  local x, y = f(a, sk.weapon1Cfg), f(b, sk.weapon2Cfg); if not x or not y then return nil end
  if sk.skillData.doubleHitsWhenDualWielding or sk.skillData.combinesHitsWhenDualWielding then return x + y, 2 end
  return (x + y) / 2, 1
end

-- 치명타가 안 뜬 값: noCritHit 피해, noCritStun·critStun 기절 축적(치명타가 안 뜰 때·뜰 때), noCritIgnite 점화 한 번의 총 피해. avgStun은 치명타 평균 기절 축적.
-- PoB는 평균만 내므로, 평균에 넣은 두 몫(치명타가 안 뜬 것과 뜬 것)을 PoB output에서 다시 모아 가른다. 점화는 한 손으로 때리는 공격만 된다. 못 가르면 그 값이 없다
function NOCRIT(o)
  local h, r = o.MainHand, {}; if not h or not h.AverageHit then return r end
  local sk, parts = build.calcsTab.mainEnv.player.mainSkill, {}
  local function part(h, cfg)   -- 한 손의 몫. n, c = 기절에 치는 피해(치명타가 안 뜰 때·뜰 때). 종류마다 붙는 증폭은 PoB가 남긴 최소 피해의 비율로 안다
    if parts[h] then return parts[h] end
    local p, never, hit, n, c = (h.CritChance or 0) / 100, sk.skillModList:Flag(cfg, "AilmentsAreNeverFromCrit"), 0, 0, 0
    for _, t in ipairs(TYPES) do hit = hit + (h[t .. "HitAverage"] or 0) end
    for _, t in ipairs(TYPES) do local low, a, b = h["HeavyStun" .. t .. "Min"], h[t .. "HitAverage"] or 0, h[t .. "CritAverage"] or 0
      if low and a + b > 0 then local m = low / (h[t .. "StoredHitMin"] or 0); n, c = n + a * m, c + (never and a or b) * m end end
    local cond = cfg.skillCond; local was = cond.CriticalStrike
    local function boost(on) cond.CriticalStrike = on; return (1 + sk.skillModList:Sum("INC", cfg, "EnemyHeavyStunBuildup", "EnemyImmobilisationBuildup") / 100) * sk.skillModList:More(cfg, "EnemyHeavyStunBuildup", "EnemyImmobilisationBuildup") end
    local crit, plain = boost(true), boost(false); cond.CriticalStrike = was
    parts[h] = { p = p, never = never, hit = h.AverageHit == 0 and 0 or hit, n = n, c = c, avg = n * (1 - p) + c * p, plain = plain,
      only = crit / plain }   -- 치명타일 때만 붙는 기절 축적(압도적인 타격 30%). PoB는 치명타 몫에도 안 넣는다(12-27)
    return parts[h]
  end
  r.noCritHit = JOIN(o, function(h, cfg) return part(h, cfg).hit end)
  -- PoB의 HeavyStunBuildupAvg는 손마다 덮어써서 마지막 손(보조 무기)의 한 타격만 남는다. 주 무기의 것은 기절에 치는 피해와 증폭의 비율로 셈한다. 적의 기절 한계는 두 손이 같다
  local main, two, s = part(h, sk.weapon1Cfg), o.OffHand and o.OffHand.AverageHit, o.HeavyStunBuildupAvg or 0
  local last = two and part(o.OffHand, sk.weapon2Cfg) or main
  local function stun(f) return (JOIN(o, function(h, cfg) local x = part(h, cfg)
    if s == 0 then return 0 elseif not (x.avg > 0 and x.avg < math.huge and last.avg > 0) then return nil end
    return f(x, x == last and s or s * (x.avg * x.plain) / (last.avg * last.plain)) end)) end
  r.noCritStun = stun(function(x, s) return s * x.n / x.avg end); r.critStun = stun(function(x, s) return s * x.c / x.avg * x.only end); r.avgStun = stun(function(_, s) return s end)
  if two then return r end
  local p, never = main.p, main.never
  local dps = o.IgniteDPS or 0
  if dps == 0 then r.noCritIgnite = 0
  elseif dps < data.misc.DotDpsCap then
    local roll, lo, hi, clo, chi = o.IgniteRollAverage / 100, 0, 0, 0, 0
    for _, t in ipairs(TYPES) do local low, high = h["Ignite" .. t .. "Min"], h["Ignite" .. t .. "Max"]
      if high and high > 0 then local m = high / h[t .. "StoredHitMax"]; lo, hi = lo + low, hi + high
        if not never then clo, chi = clo + (h[t .. "StoredCritMin"] or 0) * m, chi + (h[t .. "StoredCritMax"] or 0) * m end end end
    local a, b, q = lo + (hi - lo) * roll, clo + (chi - clo) * roll, 1 - (1 - p) ^ math.max(o.IgniteStackPotential, 1)   -- q = 겹친 점화 가운데 치명타가 건 것이 있을 확률(PoB와 같다)
    local wa, wb = h.IgniteChanceOnHit * (1 - q), h.IgniteChanceOnCrit * q
    local ic = sk.igniteCfg; local function mag(on) ic.skillCond.CriticalStrike = on; return (1 + sk.skillModList:Sum("INC", ic, "AilmentMagnitude") / 100) * sk.skillModList:More(ic, "AilmentMagnitude") end
    local only = mag(false) / mag(true)   -- PoB는 치명타로 걸 때만 붙는 상태 이상 강도를 늘 넣는다. 치명타가 안 뜬 점화에서는 뺀다
    if a > 0 then r.noCritIgnite = dps * o.IgniteDuration * a * (wa + wb) / (a * wa + b * wb) * only end
  end
  return r
end
local NOCRITS = { noCritHit = true, noCritStun = true, critStun = true, noCritIgnite = true }
local JOINED = { noCritHit = true, noCritStun = true, critStun = true, AverageHit = true, HeavyStunBuildupAvg = true, AverageDamage = true }   -- 두 손의 값을 합친 것

-- PoB가 읽지 못했고 우리도 바꿔 넣지 않은 줄(값이 0이라는 뜻이 아니다)
local function unread()
  local r, seen = {}, {}
  local function known(l, where) for _, s in ipairs(RULES.swaps) do if s.where == where and l:find(s.find) then return true end end end
  local function add(where, l) if not seen[where .. l] then seen[where .. l] = true; r[#r + 1] = where .. ": " .. l end end
  for set = 1, 2 do for _, w in ipairs(worn(set)) do for _, x in ipairs(itemLines(w[2])) do if x[2].extra and not known(x[1], "item") then add(w[2].title or w[2].name or w[1], x[1]) end end end end
  for _, n in pairs(SP.allocNodes) do for i, l in ipairs(n.sd or {}) do local m = n.mods and n.mods[i]; if m and (m.extra or not m.list) and not known(l, "node") then add(n.dn, l) end end end
  table.sort(r); return r
end

-- ── 값 꺼내기 ──
-- 식은 PoB output의 이름과 경로(MainHand.AverageHit), 수, + - * / 괄호, or, min, max, stunScale(기절 배율), 치명타를 가른 값(NOCRIT)만 쓴다. 경로 없는 AverageHit는 두 손을 합친 값이다(JOIN)
local EXPR = {}
local function expr(e)
  if not EXPR[e] then
    if not e:find("^[%w_%.%s%+%-%*/%(%),]+$") then error("bad_input|못 읽는 식: " .. e, 0) end
    EXPR[e] = loadstring("return " .. e) or error("bad_input|못 읽는 식: " .. e, 0) end
  return EXPR[e]
end
-- 장면 하나의 output에서 식의 값을 꺼내는 함수를 만든다. 비교용 셈의 output에도 쓴다. 셋째 답은 두 무기로 때릴 때만: 2 = 두 타격의 합, 1 = 한 타격
function READER(o, scale)
  local nc, hands; local _, how = JOIN(o, function() return 0 end)
  local env = setmetatable({ min = math.min, max = math.max, stunScale = scale }, { __index = function(_, n)
    if how and JOINED[n] then hands = n == "AverageDamage" and not build.calcsTab.mainEnv.player.mainSkill.skillData.combinesHitsWhenDualWielding and 1 or how end   -- PoB의 AverageDamage는 두 타격이어도 평균이다
    if how and n == "HeavyStunBuildupAvg" then n = "avgStun" end
    if NOCRITS[n] or n == "avgStun" then nc = nc or NOCRIT(o); return nc[n] end
    if n == "AverageHit" and o.MainHand then return (JOIN(o, function(h) return h.AverageHit end)) end
    return o[n] end })
  return function(e) hands = nil; local ok, v = pcall(setfenv(expr(e), env))
    if not ok or type(v) ~= "number" then return nil, "PoB가 값을 안 냈다: " .. e end
    if v ~= v or v == math.huge or v == -math.huge then return nil, "PoB의 값이 끝이 없다: " .. e end
    return v, nil, hands end
end

-- opt: detail 자세한 값과 항목까지, fill 저항을 상한까지 채웠다고 치기
function MEASURE(opt)
  FILL = opt.fill
  local R = { values = {}, missing = {}, detail = opt.detail and {} or nil }
  for _, sc in ipairs(RULES.scenes) do
    local want = {}; for _, r in ipairs(RULES.results) do if r.scene == sc.name and (opt.detail or not r.only_detail) then want[#want + 1] = r end end
    if #want > 0 then
      local o, k = SCENE(sc.name); local read = o and READER(o, k); local off = o and build.calcsTab.mainEnv.player.mainSkill.disableReason
      for _, r in ipairs(want) do local v, why, hands; if o then v, why, hands = read(r.value) else why = k end
        if v == 0 and off then v, why = nil, "PoB가 이 스킬을 못 쓴다고 한다: " .. off end   -- 이때의 0은 약하다는 뜻이 아니다
        if v ~= nil then R.values[r.key], R.values["hands." .. r.key] = v, hands else R.missing[r.key] = why end end
      if o and opt.detail then DETAIL(R.detail, sc, o) end
    end end
  R.unread = unread(); return R
end

-- ── 계산식의 항목(detail). PoB가 쓴 옵션을 읽기만 한다 ──
local function typed(t, ...)   -- "@Damage" -> FireDamage, ElementalDamage
  local r, ele = {}, t == "Fire" or t == "Cold" or t == "Lightning"
  for _, p in ipairs { ... } do r[#r + 1] = (p:gsub("@", t)); if ele and p:find("@") then r[#r + 1] = (p:gsub("@", "Elemental")) end end
  return r
end
local function lineBook(inner)   -- 옵션 하나가 어느 줄에서 왔는지: 출처와 뜻이 같은 옵션을 낸 줄. inner = 적에게 붙이는 옵션(EnemyModifier) 안의 것도 찾는다
  local book = {}; local function sign(src, m) return src .. "|" .. m.name .. "|" .. m.type end
  local function exact(src, m) return sign(src, m) .. "|" .. tostring(type(m.value) == "number" and m.value or "") end   -- 작은 노드의 효과가 커지면 수가 줄과 다르다. 그때는 이름만으로 찾는다
  local add; function add(src, l, ms) for _, m in ipairs(ms or {}) do if m.name then for _, k in ipairs { exact(src, m), sign(src, m) } do book[k] = book[k] or l end
    if inner and m.name == "EnemyModifier" and m.value.mod then add(src, l, { m.value.mod }) end end end end
  for _, n in pairs(build.calcsTab.mainEnv.allocNodes) do for i, l in ipairs(n.sd or {}) do add("Tree:" .. n.id, l, n.mods and n.mods[i] and n.mods[i].list) end end
  local at = {}
  for name, s in pairs(IT.slots) do local it = s.selItemId and IT.items[s.selItemId]; if it then at[it.id] = at[it.id] or { name, it }; for _, x in ipairs(itemLines(it)) do add("Item:" .. it.id, x[1], x[2].modList) end end end
  return function(m)
    local s = m.source or "?"; local node, item = s:match("^Tree:(%d+)"), s:match("^Item:(%-?%d+):")
    local src, key = "other:" .. s, s
    if node then src, key = "node:" .. node, "Tree:" .. node
    elseif item then local w = at[tonumber(item)]; key = "Item:" .. item; src = not w and "item:" .. s or w[2].type == "Jewel" and "jewel:" .. (w[2].title or w[2].name) or "item:" .. w[1]
    elseif s:find("^Skill") then local g = data.skills[s:match("^Skill:(.*)") or ""]; src = "gem:" .. (g and g.name or s)
    elseif s:find("^Custom") then src = "rule:line" end
    return src, book[exact(key, m)] or book[sign(key, m)] or modLib.formatMod(m)
  end
end
function DETAIL(out, sc, o)
  local env = build.calcsTab.mainEnv; local sk = env.player.mainSkill; local sl, cfg, en, db, h = sk.skillModList, sk.weapon1Cfg or sk.skillCfg, env.enemyDB, env.player.modDB, o.MainHand or {}
  local from = lineBook()
  local function put(group, source, line, v) if type(v) == "number" and v ~= 0 and v == v and math.abs(v) < math.huge then out[#out + 1] = { scene = sc.name, group = group, source = source, line = line, value = v } end end
  local function rows(group, store, typ, c, names)
    local fl, kw = c and c.flags or 0, c and c.keywordFlags or 0; local s = store
    while s do
      for _, n in ipairs(names) do for _, m in ipairs(s.mods and (s.mods[n] or {}) or s) do if m.name == n and m.type == typ and AND64(fl, m.flags) == m.flags and MatchKeywordFlags(kw, m.keywordFlags) then
        local v = m.value; if m[1] then v = store:EvalMod(m, c) end; if type(v) == "number" and v ~= 0 then local src, line = from(m); put(group, src, line, v) end end end end
      s = s.parent
    end
  end
  local was = cfg.skillCond and cfg.skillCond.CriticalStrike; if sc.no_crit and cfg.skillCond then cfg.skillCond.CriticalStrike = false end
  for _, t in ipairs(TYPES) do local g = t == "Physical" and "phys" or t:lower()
    put(g .. "Base", "result", "base damage", ((h[t .. "MinBase"] or 0) + (h[t .. "MaxBase"] or 0)) / 2); put(g .. "Summed", "result", "base damage after conversion", ((h[t .. "SummedMinBase"] or 0) + (h[t .. "SummedMaxBase"] or 0)) / 2)
    put(g .. "Hit", "result", "average hit", h[t .. "HitAverage"]); put(g .. "EffMult", "result", "enemy multiplier", h[t .. "EffMult"])
    if (h[t .. "SummedMaxBase"] or 0) > 0 then local names, taken = typed(t, "Damage", "@Damage"), typed(t, "DamageTaken", "@DamageTaken")
      rows(g .. "Inc", sl, "INC", cfg, names); rows(g .. "More", sl, "MORE", cfg, names); rows(g .. "MinMore", sl, "MORE", cfg, { "Min" .. t .. "Damage" }); rows(g .. "MaxMore", sl, "MORE", cfg, { "Max" .. t .. "Damage" })
      rows(g .. "Pen", sl, "BASE", cfg, typed(t, "@Penetration")); rows(g .. "EnemyRes", en, "BASE", cfg, typed(t, "@Resist")); rows(g .. "EnemyTakenInc", en, "INC", cfg, taken); rows(g .. "EnemyTakenMore", en, "MORE", cfg, taken) end
    local gn, cn = {}, {}
    for _, f in ipairs { "", "Physical", "Fire", "Cold", "Lightning", "Elemental", "NonChaos", "NonFire" } do for _, k in ipairs { "", "Skill" } do gn[#gn + 1] = k .. f .. "DamageGainAs" .. t; gn[#gn + 1] = k .. f .. "DamageAs" .. t; cn[#cn + 1] = k .. f .. "DamageConvertTo" .. t end end
    rows("gainAs" .. t, sl, "BASE", sk.skillCfg, gn); rows("convertTo" .. t, sl, "BASE", sk.skillCfg, cn)
    local tk = typed(t, "DamageTaken", "@DamageTaken", "DamageTakenWhenHit", "@DamageTakenWhenHit")
    rows(g .. "TakenInc", db, "INC", nil, tk); rows(g .. "TakenMore", db, "MORE", nil, tk); rows(g .. "Reduction", db, "BASE", nil, typed(t, "@DamageReduction", "@DamageReductionWhenHit")); put(g .. "TakenMult", "result", "damage taken multiplier", o[t .. "TakenHitMult"])
    rows("armourApplies" .. t, db, "BASE", nil, { "ArmourAppliesTo" .. t .. "DamageTaken" })
    if t ~= "Physical" then rows(g .. "ResMax", db, "BASE", nil, typed(t, "@ResistMax")); rows(g .. "Res", db, "BASE", nil, typed(t, "@Resist")) end
    for _, u in ipairs(TYPES) do if u ~= t then rows(g .. "TakenAs" .. u, db, "BASE", nil, typed(t, "@DamageTakenAs" .. u, "@DamageFromHitsTakenAs" .. u)) end end
  end
  for k, n in pairsSortByKey { critChance = "CritChance", critDamage = "CritMultiplier", speed = "Speed" } do rows(k .. "Base", sl, "BASE", cfg, { n }); rows(k .. "Inc", sl, "INC", cfg, { n }); rows(k .. "More", sl, "MORE", cfg, { n }) end
  put("critChance", "result", "crit chance", h.CritChance); put("critDamage", "result", "crit multiplier", h.CritMultiplier); put("hitChance", "result", "hit chance", h.HitChance); put("speed", "result", "attacks per second", h.Speed or o.Speed)
  local st, es = { "EnemyHeavyStunBuildup", "EnemyImmobilisationBuildup" }, { "HeavyStunBuildup", "ImmobilisationBuildup", "StunBuildup" }
  rows("stunInc", sl, "INC", cfg, st); rows("stunMore", sl, "MORE", cfg, st); rows("stunEnemyInc", en, "INC", nil, es); rows("stunEnemyMore", en, "MORE", nil, es)
  for k, ns in pairsSortByKey { life = { "Life" }, armour = { "Armour", "ArmourAndEvasion", "Defences" }, block = { "BlockChance" } } do rows(k .. "Base", db, "BASE", nil, ns); rows(k .. "Inc", db, "INC", nil, ns); rows(k .. "More", db, "MORE", nil, ns) end
  rows("blockMax", db, "BASE", nil, { "BlockChanceMax" })
  if cfg.skillCond then cfg.skillCond.CriticalStrike = was end
end

-- ── 수치와 출처(NUMBERS) ── 장면 하나를 걸고, 그 스킬에 듣는 옵션을 종류마다 줄로 낸다. 꺼진 조건의 옵션도 켜졌을 때의 값으로 낸다.
-- 종류마다 PoB가 스스로 더한 값(totals)도 낸다. 줄의 합과 맞는지는 받는 쪽이 본다
local ASK = { Condition = true, ActorCondition = true, MultiplierThreshold = true, StatThreshold = true }   -- 참거짓을 묻는 태그. 나머지는 이 스킬에 듣는지, 몇 배인지를 정한다
local function word(t)
  local s = (t.neg and "!" or "") .. (t.actor and t.actor .. ":" or "") .. table.concat(t.varList or t.statList or { t.var or t.stat or "?" }, "|")
  if t.type:find("Threshold") then s = s .. (t.upper and "<=" or ">=") .. tostring(t.threshold or t.thresholdVar or t.thresholdStat or "?") end
  return s
end
local function gear(t) if t.type ~= "Condition" then return false end   -- 낀 것과 무기 세트로 정해지는 조건. 안 맞으면 이 사람에게는 없는 옵션이다
  for _, n in ipairs(t.varList or { t.var or "" }) do if n:find("^WeaponSet") or n:find("^DualWield") or n:find("^Using") and not n:find("Flask") then return true end end return false end
local function readMod(store, m, c)   -- 옵션 하나 -> 값, 켜졌나, 조건들. 이 스킬에 안 듣는 것이면 nil
  local function num(v) if v == true then return 1 elseif type(v) == "number" and v ~= 0 and v == v and math.abs(v) < math.huge then return v end end
  local when = {}; for _, t in ipairs(m) do if ASK[t.type] and not gear(t) then when[#when + 1] = word(t) end end
  local v = m.value; if m[1] then v = store:EvalMod(m, c) end
  if num(v) then return num(v), true, when end
  if #when == 0 then return nil end
  local x = {}; for k, y in pairs(m) do if type(k) ~= "number" then x[k] = y end end
  for _, t in ipairs(m) do if not ASK[t.type] or gear(t) then x[#x + 1] = t end end
  v = x.value; if x[1] then v = store:EvalMod(x, c) end
  if num(v) then return num(v), false, when end
end
local function linesOf(it) local r = {}; for _, k in ipairs { "enchantModLines", "runeModLines", "implicitModLines", "explicitModLines" } do for _, l in ipairs(it and it[k] or {}) do r[#r + 1] = l.line end end return r end
local function affinityOf(line) return data.affinities[line:lower():match("^grants (.+ affinity)$") or ""] end
local function radiusLine(it, name)   -- 반경 주얼이 노드에 더해 준 줄
  for _, l in ipairs(linesOf(it)) do local s = l:match("[Aa]lso [Gg]rants? (.+)$"); for _, m in ipairs(s and modLib.parseMod(s) or {}) do if m.name == name then return l end end end end
function NUMBERS(a)
  READY(); local o, why = SCENE(a.scene); if not o then error("not_found|" .. why, 0) end
  local env = build.calcsTab.mainEnv; local sk = env.player.mainSkill
  if sk.disableReason then error("not_found|PoB가 이 스킬을 못 쓴다고 한다: " .. sk.disableReason, 0) end
  local sl, cfg, en, db, h = sk.skillModList, sk.weapon1Cfg or sk.skillCfg, env.enemyDB, env.player.modDB, o.MainHand or {}
  local book, rows, totals = lineBook(true), {}, {}
  local function treeId(m) return tonumber((m.source or ""):match("^Tree:(%d+)")) end
  local function from(m)
    local src, line = book(m); local s = IT.sockets[treeId(m)]; local it = s and s.selItemId and IT.items[s.selItemId]
    if it then src, line = "jewel:" .. (it.title or it.name), radiusLine(it, m.name) or line end
    return src, line
  end
  local small = {}   -- 작은 노드를 모두 키우는 것
  for _, n in pairs(env.allocNodes) do for _, m in ipairs(n.modList or {}) do if m.name == "SmallPassiveSkillEffect" and type(m.value) == "number" then small[#small + 1] = m end end end
  local function grown(m)   -- 효과가 커진 노드의 옵션이면 (원래 값 / 지금 값), 키운 것들
    local n = env.allocNodes[treeId(m)]; if not n or type(m.value) ~= "number" or IT.sockets[n.id] then return end
    local by, sum = {}, 0; local function add(x) by[#by + 1] = { (from(x)), x.value }; sum = sum + x.value end
    if n.type == "Normal" then for _, x in ipairs(small) do add(x) end end
    for _, x in ipairs(n.finalModList or {}) do if x.name == (n.type == "Normal" and "JewelSmallPassiveSkillEffect" or "JewelNotablePassiveSkillEffect") then add(x) end end
    local best; for _, l in pairs(sum ~= 0 and n.mods or {}) do for _, x in ipairs(l.list or {}) do if x.name == m.name and x.type == m.type and type(x.value) == "number" and x.value ~= 0 and x.value ~= m.value then
      local off = math.abs(x.value * (1 + sum / 100) - m.value); if off <= 1 and (not best or off < best[2]) then best = { x.value, off } end end end end
    if best then return best[1] / m.value, by end
  end
  local wrap, wraps, up = {}, {}, db   -- 적에게 붙는 옵션 -> 그것을 싼 우리 옵션
  while up do for _, m in ipairs(up.mods and up.mods.EnemyModifier or {}) do if m.value.mod then wrap[m.value.mod] = m; wraps[#wraps + 1] = m.value.mod end end; up = up.parent end
  local function row(group, n, m, v, on, when)
    local src, line = from(m); local r = { group = group, source = src, line = line, stat = n, value = v, on = on, when = when, grown = {} }
    for _, x in ipairs { m, wrap[m] or {} } do for _, t in ipairs(x) do local tag = t.type == "MultiplierThreshold" and (t.var or ""):match("^AffinityItem(.+)")   -- 친화는 몇째 줄인지까지
      if tag then r.step = t.threshold; for _, l in ipairs(linesOf(IT.items[tonumber((m.source or ""):match("^Item:(%-?%d+)"))])) do local f = affinityOf(l); if f and f.tag == tag then r.line, r.part = l, f[t.threshold] end end end end end
    rows[#rows + 1] = r; return r
  end
  local function each(store, typ, c, names, fn)   -- 이 스킬에 듣는 옵션마다
    local fl, kw, s = c and c.flags or 0, c and c.keywordFlags or 0, store
    while s do
      for _, n in ipairs(names) do for _, m in ipairs(s.mods and (s.mods[n] or {}) or s) do if m.name == n and m.type == typ and AND64(fl, m.flags) == m.flags and MatchKeywordFlags(kw, m.keywordFlags) then
        local v, on, when = readMod(store, m, c); if v then fn(n, m, v, on, when) end end end end
      s = s.parent
    end
  end
  local function take(group, store, typ, c, names)
    each(store, typ, c, names, function(n, m, v, on, when) local r, k, by = row(group, n, m, v, on, when), grown(m); if k then r.raw, r.grown = v * k, by end end)
    totals[group] = (totals[group] or 0) + (typ == "FLAG" and (store:Flag(c, unpack(names)) and 1 or 0) or typ == "MORE" and (store:More(c, unpack(names)) - 1) * 100 or typ ~= "FLAG" and store:Sum(typ, c, unpack(names)) or 0)
  end
  -- 적의 저항: 깎은 합(ResCut)과 관통 앞에 남은 저항(ResLeft). 셈은 PoB의 CalcOffence.lua calcResistForType, 노출은 CalcPerform.lua의 Exposure와 같다
  local function calcRes(t)
    local ns = typed(t, "@Resist"); local own = CI["enemy" .. t .. "Resist"] or 0
    local sum = en:Sum("BASE", cfg, unpack(ns)); local mult = math.max(calcLib.mod(en, cfg, unpack(ns)), 0); local v = en:Override(cfg, t .. "Resist") or db:Flag(nil, "Enemy" .. t .. "ResistEqualToYours") and env.player.output[t .. "Resist"]
    local top = en:Flag(nil, "DoNotChangeMaxResFromConfig") and data.misc.EnemyMaxResist or math.min(math.max(own, data.misc.EnemyMaxResist), data.misc.MaxResistCap)
    local last = math.max(math.min(v or sum * mult, top), data.misc.ResistFloor)
    return last, { cut = sum - own, scale = not v and sum * mult - sum or 0, set = v and v - sum or 0, limit = last - (v or sum * mult) }
  end
  local function exposures(t)   -- 노출 후보들. 크기는 이 적에게 듣는 만큼. PoB는 가장 큰 것 하나만 저항에서 뺀다
    local name, out, seen = t .. "Exposure", {}, {}
    local function size(v, src) local eff = 0
      for _, s in ipairs(env.player.activeSkillList) do for _, x in ipairs(s.effectList or {}) do if x.grantedEffect.modSource == src then eff = math.max(eff, s.skillModList:Sum("INC", { source = "Skill" }, t .. "ExposureEffect")) break end end end
      return math.floor((v + db:Sum("BASE", nil, "ExtraExposure", "Extra" .. t .. "Exposure")) * ((db:Sum("INC", nil, t .. "ExposureEffect") + eff) / 100 + 1) * en:More(nil, "ExposureEffectOnSelf")) end
    each(en, "BASE", nil, { name }, function(n, m, v, on, when) out[#out + 1] = { m = m, raw = v, v = size(v, m.source), on = on, when = when } end)
    for _, s in ipairs(env.player.activeSkillList) do   -- 맞힐 때 확률로 거는 노출은 PoB가 세팅에서 켤 때만 30으로 넣는다. 걸 수 있는 것으로만 낸다
      local function chance(n, m, v, _, when) local k = tostring(m.source) .. n; if not seen[k] then seen[k] = true; out[#out + 1] = { m = m, raw = 30, v = size(30, m.source), on = false, when = { "ExposureChance", unpack(when) } } end end
      each(s.skillModList, "BASE", s.skillCfg, { name .. "Chance" }, chance); each(s.skillModList, "FLAG", s.skillCfg, { "InflictExposure" }, chance) end
    return out
  end
  local function enemyRes(t) local g, ele, ns = t:lower(), t ~= "Chaos", typed(t, "@Resist"); local cut, left = g .. "ResCut", g .. "ResLeft"
    local ex = ele and exposures(t) or {}; local won, best   -- won = PoB가 고른 노출을 저항에 넣은 옵션. 출처를 그대로 남긴다
    if ele and en:Flag(nil, "Condition:Has" .. t .. "Exposure") then for _, m in ipairs(en.mods[t .. "Resist"] or {}) do if not m[1] and m.source ~= "EnemyConfig" then
      for _, x in ipairs(ex) do if x.on and x.m.source == m.source and (won ~= m or x.v > best.v) then won, best = m, x end end end end end
    local on = 0; rows[#rows + 1] = { group = left, source = "enemy:own", line = "", stat = "Resist", value = CI["enemy" .. t .. "Resist"] or 0, on = true, when = {}, grown = {} }
    each(en, "BASE", cfg, ns, function(n, m, v, yes, when)
      if m.source == "EnemyConfig" then return end
      local r = m == won and row(cut, t .. "Exposure", best.m, v, true, best.when) or row(cut, n, m, v, yes, when); if m == won and best.raw ~= -v then r.raw = -best.raw end
      if yes then on = on + v end end)
    for _, x in ipairs(ex) do if x ~= best then local r = row(cut, t .. "Exposure", x.m, -x.v, false, x.on and { won and "ExposureOutdone" or "ExposureOff" } or x.when); if x.raw ~= x.v then r.raw = -x.raw end end end
    for _, m in ipairs(wraps) do local o = wrap[m]; for _, n in ipairs { t .. "Exposure", unpack(ns) } do if m.name == n and m.type == "BASE" then   -- 싼 옵션의 조건이 꺼져 적에게 아예 안 붙은 것
      local x = {}; for k, y in pairs(o) do x[k] = y end; x.value = 1; local ok, yes, when = readMod(db, x)
      if ok and not yes then local v, _, more = readMod(en, m, cfg); for _, w in ipairs(more or {}) do when[#when + 1] = w end
        if v then row(cut, n, m, n:find("Exposure") and -v or v, false, when) end end end end end
    local hung = {}; for _, c in ipairs(env.curseSlots or {}) do hung[c.name] = true end
    for _, s in ipairs(env.player.activeSkillList) do for _, b in ipairs(s.buffList or {}) do if b.type == "Curse" and not hung[b.name] then hung[b.name] = true
      local ml = new("ModList"):ModList(); local k = (1 + (s.skillModList:Sum("INC", s.skillCfg, "CurseEffect") + en:Sum("INC", nil, "CurseEffectOnSelf")) / 100) * s.skillModList:More(s.skillCfg, "CurseEffect") * calcLib.mod(s.skillModList, s.skillCfg, "Magnitude")
      ml:ScaleAddList(b.modList, s.skillTypes[SkillType.Mark] and k or k * en:More(nil, "CurseEffectOnSelf"), true)
      for _, m in ipairs(ml) do for _, n in ipairs(ns) do if m.name == n and m.type == "BASE" then local v, _, when = readMod(en, m, cfg); if v then row(cut, n, m, v, false, { "CurseOff", unpack(when) }) end end end end end end end
    local v, how = calcRes(t); totals[cut] = how.cut; local function step(src, x) if x ~= 0 then rows[#rows + 1] = { group = left, source = "enemy:" .. src, line = "", stat = "Resist", value = x, on = true, when = {}, grown = {} } end end
    step("cut", on); step("scale", how.scale); step("set", how.set); step("limit", how.limit)
    if sl:Flag(cfg, ele and "ElementalDamageUsesLowestResistance" or "ChaosDamageUsesLowestResistance") then local low = v   -- 가장 낮은 원소 저항으로 친다. 그때는 관통도 그 원소의 것을 쓴다
      for _, u in ipairs(ELE) do if u ~= t and not sl:Flag(cfg, "Ignore" .. u .. "Resistance", "IgnoreElementalResistances") and not en:Flag(nil, "SelfIgnore" .. u .. "Resistance") then low = math.min(low, (calcRes(u))) end end
      step("lowest", low - v); v = low end
    totals[left] = v
    if ele then local turn = g .. "ResInvert"; totals[turn] = math.min(sl:Sum("CHANCE", cfg, "HitsInvertEleResChance"), 1) * 100   -- 명중이 원소 저항을 뒤집을 확률. 뒤집히면 남은 저항의 부호가 바뀌고 그 뒤에 관통이 듣는다
      each(sl, "CHANCE", cfg, { "HitsInvertEleResChance" }, function(n, m, x, yes, when) row(turn, n, m, math.min(x, 1) * 100, yes, when) end) end
  end
  local was = cfg.skillCond and cfg.skillCond.CriticalStrike; if a.no_crit and cfg.skillCond then cfg.skillCond.CriticalStrike = false end
  for _, t in ipairs(TYPES) do local g = t == "Physical" and "phys" or t:lower(); local names = typed(t, "Damage", "@Damage")
    take(g .. "Inc", sl, "INC", cfg, names); take(g .. "More", sl, "MORE", cfg, names)
    if t ~= "Physical" then
      take(g .. "Pen", sl, "BASE", cfg, typed(t, "@Penetration"))
      take(g .. "Ignore", sl, "FLAG", cfg, t == "Chaos" and { "IgnoreChaosResistance" } or { "Ignore" .. t .. "Resistance", "IgnoreElementalResistances" })
      take(g .. "EnemyIgnore", en, "FLAG", nil, { "SelfIgnore" .. t .. "Resistance" }); enemyRes(t)
    end
    for _, f in ipairs { "", "Physical", "Fire", "Cold", "Lightning", "Chaos", "Elemental", "NonChaos", "NonFire" } do   -- 어느 피해에서 오든 이 종류가 되는 것
      take("gainAs" .. t, sl, "BASE", sk.skillCfg, { f .. "DamageGainAs" .. t, f .. "DamageAs" .. t, "Skill" .. f .. "DamageGainAs" .. t, "Skill" .. f .. "DamageAs" .. t })
      take("convertTo" .. t, sl, "BASE", sk.skillCfg, { f .. "DamageConvertTo" .. t, "Skill" .. f .. "DamageConvertTo" .. t })
    end
  end
  for k, n in pairsSortByKey { critChance = { "CritChance" }, critDamage = { "CritMultiplier" }, speed = { "Speed" }, stun = { "EnemyHeavyStunBuildup", "EnemyImmobilisationBuildup" } } do
    take(k .. "Base", sl, "BASE", cfg, n); take(k .. "Inc", sl, "INC", cfg, n); take(k .. "More", sl, "MORE", cfg, n) end
  take("areaInc", sl, "INC", sk.skillCfg, { "AreaOfEffect", "AreaOfEffectPrimary" }); take("areaMore", sl, "MORE", sk.skillCfg, { "AreaOfEffect", "AreaOfEffectPrimary" })
  take("rageMax", db, "BASE", nil, { "MaximumRage" })
  if cfg.skillCond then cfg.skillCond.CriticalStrike = was end
  local e = sk.activeEffect; local function level(src, line, v) rows[#rows + 1] = { group = "level", source = src, line = line, stat = "Level", value = v, on = true, when = {}, grown = {} } end
  if e.srcInstance and e.srcInstance.level then level("gem:" .. e.grantedEffect.name, "", e.srcInstance.level) end
  for _, p in ipairs(e.gemPropertyInfo or {}) do if p.value.key == "level" and p.value.value ~= 0 then local src, line = from(p.mod); level(src, line, p.value.value) end end
  for _, m in ipairs(sl.mods and (sl.mods.GemSupportLevel or {}) or sl) do if m.name == "GemSupportLevel" then local src, line = from(m); level(src, line, m.value) end end   -- 보조 젬이 올리는 레벨
  if (e.corruptLevel or 0) ~= 0 then level("gem:" .. e.grantedEffect.name, "corrupted", e.corruptLevel) end
  totals.level = e.level
  local fam = {}   -- 친화마다 PoB가 센 장비 수
  for _, s in pairsSortByKey(IT.slots) do local it = s.selItemId and IT.items[s.selItemId]; if it and (not s.nodeId or env.allocNodes[s.nodeId]) then
    for _, l in ipairs(linesOf(it)) do local f = affinityOf(l); if f then fam[#fam + 1] = { line = l, tag = f.tag, items = env.modDB:GetMultiplier("AffinityItem" .. f.tag), steps = #f } end end end end
  return { rows = rows, totals = totals, affinities = fam, unread = unread() }
end
function RESULTS() return RULES.results end
function WHOLE(opt) READY(); return MEASURE(opt) end   -- 불러온 빌드를 통째로 잰다
