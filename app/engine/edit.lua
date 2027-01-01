-- 빌드 고치기. PoB에서 바꾸고 PoB가 스스로 저장한 글을 내준다. 재지 않는다. 못 하면 넘어가지 않고 오류를 낸다.
local function bad(s) error("bad_input|" .. s, 0) end
local CARRIED, BUY
local function carry(what, name) CARRIED[#CARRIED + 1] = { what, name } end
local function buy(name, n) for _, b in ipairs(BUY) do if b[1] == name then b[2] = b[2] + (n or 1) return end end BUY[#BUY + 1] = { name, n or 1 } end

-- ── 장비 ──
local RADII
local function radius(it)   -- 반경이 있는 주얼의 반경. 매물의 글과 직접 적은 글에는 없는데, 없으면 PoB가 반경 옵션을 0으로 친다. 고유는 PoB의 고유 목록에서, 나머지는 베이스의 종류에서 읽는다
  if it.rarity == "UNIQUE" then
    if not RADII then RADII = {}; for _, l in pairs(data.uniques) do for _, t in pairs(l) do local r = t:match("\nRadius: ([^\n]+)"); if r then RADII[t:match("^%s*([^\n]+)")] = r end end end end
    return RADII[it.title]
  end
  return it.base.subType == "Radius" and "Small" or nil   -- PoB도 이 베이스로 새 주얼을 만들 때 Small로 둔다(Classes/ItemsTab.lua). 키우는 옵션은 PoB가 그 줄에서 읽는다
end
local function item(raw)
  local it = new("Item"):Item(raw); if not it.base then bad("PoB가 못 읽는 아이템: " .. raw:sub(1, 120):gsub("\n", " / ")) end
  local r = it.type == "Jewel" and not it.jewelRadiusLabel and radius(it); if not r then return it end
  local a = raw:find("\nImplicits: ", 1, true) or #raw + 1
  return new("Item"):Item(raw:sub(1, a - 1) .. "\nRadius: " .. r .. raw:sub(a))
end
local function slot(name) local s = IT.slots[name] or bad("없는 칸: " .. tostring(name)); if s.nodeId and not SP.allocNodes[s.nodeId] then bad("안 찍은 주얼 홈: " .. name) end return s end
local function wear(name, raw)
  local s, it = slot(name), item(raw); it:BuildModList(); IT:AddItem(it, true); s:SetSelItemId(it.id)
  for _, g in ipairs(build.skillsTab.socketGroupList) do local x = g.gemList[1]   -- PoB는 장비가 주는 스킬 묶음을 장비의 번호와 이름으로 찾는다. 같은 스킬을 주는 장비로 바꾸면 보조 젬이 든 묶음의 주인을 새 장비로 고친다
    if x and g.slot == name and g.source and g.source:find("^Item:") then for _, k in ipairs(it.grantedSkills or {}) do if k.skillId == x.skillId then g.source = k.source end end end end
end
local function oilOf(it) for _, m in ipairs(it and it.enchantModLines or {}) do local n = m.line:match("^Allocates (.+)$"); if n then return n end end end
local function oils(node)   -- 바르는 재료. 트리에는 감정 이름만 있다: "Paranoia" -> "Liquid Paranoia"
  for _, r in ipairs(node.recipe or {}) do local hit; for _, e in pairs(data.emotions) do if e.name:find(" " .. r .. "$") and not e.name:find("^Ancient") then hit = e.name end end; buy(hit or r) end
end
local function carried(c, name)   -- 끼고 있던 목걸이의 바르기와 장갑의 주얼 칸을 새 장비에 옮긴 원문
  local old = IT.items[IT.slots[name].selItemId]; if not old then return c.raw end
  local it = item(c.raw)
  if name == "Amulet" then
    local want = oilOf(old); if not want or oilOf(it) == want then return c.raw end
    if c.corrupted then carry("lost_anoint", want) return c.raw end
    it.enchantModLines = { { enchant = true, line = "Allocates " .. want } }; carry("anoint", want); local n = SP:ResolveGrantedPassiveNodes(want)[1]; if n then oils(n) end
  elseif name == "Gloves" and (old.jewelSocketCount or 0) > 0 and (it.jewelSocketCount or 0) == 0 then
    local j = IT.slots["Gloves Jewel Socket 1"]; j = j and IT.items[j.selItemId]; local what = j and (j.title or j.name) or ""
    if c.corrupted then carry("lost_jewel", what) return c.raw end
    it.sockets, it.runes, it.runeModLines = {}, {}, {}; it.itemSocketCount = 0; it.jewelSocketCount = 1; carry("jewel", what); buy("Cadigan's Epiphany")   -- 증강 홈을 모두 없애고 주얼 칸 하나를 만든다
  else return c.raw end
  it:BuildAndParseRaw(); return it:BuildRaw()
end
local function bound(n) for _, m in pairs(data.itemMods.Runes[n] or {}) do if m.isSocketBound then return true end end return false end
local function typed(it, bt, st)   -- 손으로 적은 아이템의 룬 줄(이름도 홈도 없다) -> 그 줄을 주는 룬. 룬 줄은 룬의 이름에서 다시 만들어지므로 이름을 못 찾은 줄은 사라진다. 그 줄은 알린다
  local left, r, names = {}, {}, {}; for _, m in ipairs(it.runeModLines) do left[m.line] = true end
  for n in pairs(next(left) and data.itemMods.Runes or {}) do names[#names + 1] = n end; table.sort(names)
  for _, n in ipairs(names) do local m = data.itemMods.Runes[n][bt] or data.itemMods.Runes[n][st]; local all = m and #m > 0
    for _, l in ipairs(m or {}) do all = all and left[l] end
    if all then r[#r + 1] = n; for _, l in ipairs(m) do left[l] = nil end end end
  for _, m in ipairs(it.runeModLines) do if left[m.line] then carry("lost_line", m.line) end end
  return r
end
local function fitted(c, name, raw)  -- 지금 그 칸의 장비처럼 맞춘 원문: 품질 20%, 끼고 있던 것의 룬
  local old, it = IT.items[IT.slots[name].selItemId], item(raw); local b, had = it.base, c.fit_sockets
  if not (b.armour or b.weapon) then return raw end
  if not c.corrupted and (it.quality or 0) < 20 then it.quality = 20; carry("quality", "20") end
  if (it.jewelSocketCount or 0) == 0 then
    local keep, loose = {}, {}; for _, n in ipairs(c.fit_runes) do table.insert((bound(n) or not data.itemMods.Runes[n]) and keep or loose, n) end   -- 소켓 귀속(과 모르는 것)이 든 홈은 찬 것으로 친다
    local w = b.weapon and data.weaponTypeInfo[b.type]; local max = (b.type == "Body Armour" or w and not w.oneHand) and 2 or 1
    local bt, st = it:GetSocketedAugmentTypes(); local want = {}
    if it.itemSocketCount == 0 then for _, n in ipairs(typed(it, bt, st)) do keep[#keep + 1] = n end end
    for _, n in ipairs(old and old.runes or {}) do local r = data.itemMods.Runes[n]
      if r then local m = r[bt] or r[st]; if m and (it.rarity ~= "UNIQUE" or m.canSocketInUniqueItems) and (not c.corrupted or m.canSocketInCorruptedSanctified) then want[#want + 1] = n else carry("lost_rune", n) end end end
    local most = c.corrupted and had or math.max(had, max); local holes = math.max(had, #keep, math.min(most, #keep + #want))
    local runes = copyTable(keep)
    for _, n in ipairs(want) do if #runes < holes then runes[#runes + 1] = n; carry("rune", n); buy(n) else carry("lost_rune", n) end end
    for _, n in ipairs(loose) do if #runes < holes then runes[#runes + 1] = n else carry("lost_rune", n) end end
    if holes > had then carry("sockets", had .. ">" .. holes); buy("Artificer's Orb", holes - had) end
    it.sockets = {}; for i = 1, holes do it.sockets[i] = { group = i - 1 } end
    it.itemSocketCount, it.runes = holes, runes; it:UpdateRunes()
  end
  it:BuildAndParseRaw(); return it:BuildRaw()
end
local CH = {}
function CH.item(c)
  if not c.raw or #c.slots == 0 then bad("끼울 아이템과 칸이 있어야 한다") end
  local raws = {}; for i, s in ipairs(c.slots) do slot(s); local raw = c.carry and carried(c, s) or c.raw; raws[i] = c.fit_sockets and fitted(c, s, raw) or raw end
  for i, s in ipairs(c.slots) do wear(s, raws[i]) end   -- 칸마다 제 룬을 옮긴다
end
function CH.empty(c) for _, s in ipairs(c.slots) do slot(s):SetSelItemId(0) end end

-- ── 트리 ──
local function pickAttr(id, name) local i = SP:GetAttributeIndexForNodeId(id, name); if i == 0 then bad("없는 능력치: " .. tostring(name)) end; SP:SwitchAttributeNode(id, i) end
local function anoint(node)   -- 이미 있던 바르기는 바꾼다
  local n = SP.nodes[node] or bad("없는 노드: " .. tostring(node)); local got = SP:ResolveGrantedPassiveNodes(n.dn)[1]
  if not got or got.id ~= n.id then bad("바를 수 있는 노드가 아니다: " .. n.dn .. " " .. n.id) end
  local old = IT.items[IT.slots["Amulet"].selItemId] or bad("목걸이가 없어 바르지 못한다")
  local it = item(old:BuildRaw()); it.enchantModLines = { { enchant = true, line = "Allocates " .. n.dn } }; it:BuildAndParseRaw(); wear("Amulet", it:BuildRaw()); return n
end
function CH.anoint(c) if oilOf(IT.items[IT.slots["Amulet"].selItemId]) == (SP.nodes[c.node] or {}).dn then return end; oils(anoint(c.node)) end
function CH.node(c)
  local n = SP.nodes[c.node] or bad("없는 노드: " .. tostring(c.node)); local nm = n.dn .. " " .. n.id
  if c.node_off then if not n.alloc then bad("안 찍은 노드: " .. nm) end; SP:DeallocNode(n); SP:BuildAllDependsAndPaths() return end   -- 딸린 노드도 빠진다
  if n.alloc then bad("이미 찍은 노드: " .. nm) end
  local had = {}; for id in pairs(SP.allocNodes) do had[id] = true end
  SP.allocMode = c.node_set or 0; SP:BuildAllDependsAndPaths()
  local path = n.path and SP:GetEffectiveAllocationPath(n); if not path then SP.allocMode = 0; bad("그 노드까지 길을 못 잇는다: " .. nm) end
  for _, x in ipairs(path) do if x.alloc then SP.allocMode = 0; bad("길에 다른 세트의 노드가 있다: " .. x.dn .. " " .. x.id) end end
  SP:AllocNode(n); SP.allocMode = 0; SP:BuildAllDependsAndPaths(); if not n.alloc then bad("그 노드를 못 찍는다: " .. nm) end
  local new = {}; for id, x in pairs(SP.allocNodes) do if not had[id] and x.isAttribute then new[#new + 1] = id end end
  for _, id in ipairs(new) do pickAttr(id, c.node_pick or ENGINE_CFG.default_attr) end; SP:BuildAllDependsAndPaths()
end
-- 퀘스트 보상도 이 판의 PoB에서는 트리의 노드다. 고르는 것은 노드의 선택지다
function QUESTTEXT(o) return table.concat(o.stats or o.sd or {}, ", ") end
function CH.quest(c)
  local name, pick = c.quest[1], c.quest[2]; local seen
  for id, n in pairs(SP.tree.nodes) do if n.isQuestReward and n.isMultipleChoiceVariant and n.dn == name then seen = true
    if pick == "None" then if SP.nodes[id].alloc then SP:DeallocNode(SP.nodes[id]) end; SP:BuildAllDependsAndPaths() return end
    for _, o in ipairs(n.options) do if QUESTTEXT(o) == pick then
      SP:SwitchVariantNode(id, o.effectId); local x = SP.nodes[id]; x.alloc = true; x.allocMode = 0; SP.allocNodes[id] = x; SP:BuildAllDependsAndPaths() return end end end end
  bad((seen and "고를 수 없는 보상: " .. tostring(pick) or "없는 퀘스트 보상: " .. tostring(name)))
end
local function points()   -- 쓴 패시브 포인트: 공용 + 무기 세트 가운데 많이 쓴 쪽
  local used, _, _, _, a, b, c = SP:CountAllocNodes(); return used - a - b - c + math.max(a, b, c) end
function CH.tree(c)   -- 노드, 능력치 칸, 주얼, 바르기, 레벨을 통째로
  local t = c.tree; local list, sets, variants = {}, {}, {}; for id, m in pairs(t.nodes) do id = tonumber(id); if not SP.nodes[id] then bad("없는 노드: " .. id) end; list[#list + 1] = id; sets[id] = m end; table.sort(list)
  for id, o in pairs(SP.hashOverrides) do if o.variantEffectId and sets[id] then variants[id] = o end end
  build.characterLevel = t.level; build.characterLevelAutoMode = false
  SP:ImportFromNodeList(nil, SP.curClassId, SP.curAscendClassId, SP.curSecondaryAscendClassId or 0, list, sets, variants, copyTable(SP.masterySelections)); SP.allocMode = 0
  for _, id in ipairs(list) do if SP.nodes[id].isAttribute then pickAttr(id, t.attr[tostring(id)] or ENGINE_CFG.default_attr) end end
  SP:BuildAllDependsAndPaths(); for _, id in ipairs(list) do if not SP.nodes[id].alloc then bad("찍을 수 없는 노드: " .. SP.nodes[id].dn .. " " .. id) end end
  local keep = {}; for _, id in ipairs(t.jewels) do keep[id] = true; if (SP.jewels[id] or 0) == 0 then bad("주얼이 없는 홈: " .. id) end end
  for id, s in pairs(IT.sockets) do if (SP.jewels[id] or 0) ~= 0 and not keep[id] then s:SetSelItemId(0); SP.jewels[id] = nil end end
  if t.anoint then local was = oilOf(IT.items[IT.slots["Amulet"].selItemId]); if was ~= (SP.nodes[t.anoint] or {}).dn then anoint(t.anoint) end
  else local it = IT.items[IT.slots["Amulet"].selItemId]; if oilOf(it) then it = item(it:BuildRaw()); it.enchantModLines = {}; it:BuildAndParseRaw(); wear("Amulet", it:BuildRaw()) end end
  if next(t.fill) then FRAME() end   -- 바르기로 얻는 홈은 셈한 뒤에 생긴다
  for id, raw in pairs(t.fill) do local s = IT.sockets[tonumber(id)] or bad("주얼 홈이 아니다: " .. id); local it = item(raw); it:BuildModList(); IT:AddItem(it, true); s:SetSelItemId(it.id) end
  SP:BuildAllDependsAndPaths()
end

-- ── 젬 ──
function CH.gem(c)   -- gem_from을 gem_to로 바꾼다. from만 있으면 빼고, to만 있으면 더한다. 둘이 같거나 to 없이 레벨·퀄리티를 주면 그 젬의 것을 바꾼다
  local gid, gd; if c.gem_to then for id, g in pairs(data.gems) do if g.name == c.gem_to and (not gid or id < gid) then gid, gd = id, g end end; if not gid then bad("없는 젬: " .. c.gem_to) end end
  if not c.gem_from and not c.gem_to then bad("뺄 젬이나 넣을 젬이 있어야 한다") end
  local hit, seen
  for _, grp in ipairs(build.skillsTab.socketGroupList) do if GEMNAME(grp) == c.skill and (#c.slots == 0 or isValueInArray(c.slots, grp.slot)) then seen = true   -- 칸을 적으면 그 칸이 주는 스킬만
    local at; for i, x in ipairs(grp.gemList) do if c.gem_from and x.gemData and x.gemData.name == c.gem_from then at = i end end
    if not c.gem_from then for _, x in ipairs(grp.gemList) do if x.gemId == gid then bad(c.skill .. "에 이미 있는 젬: " .. c.gem_to) end end end
    if not c.gem_from then at = #grp.gemList + 1; grp.gemList[at] = { level = c.gem_level or gd.naturalMaxLevel or 1, quality = c.gem_quality or 0, enabled = true, enableGlobal1 = true, enableGlobal2 = true, count = 1, corruptLevel = 0, corrupted = false } end
    if at then hit = true; local x = grp.gemList[at]
      if gid and x.gemId ~= gid then x.gemId = gid; x.gemData = gd; x.skillId = gd.grantedEffectId; x.nameSpec = c.gem_to end
      if c.gem_level then x.level = c.gem_level end; if c.gem_quality then x.quality = c.gem_quality end
      if not c.gem_to and not c.gem_level and not c.gem_quality then if at == 1 then bad("주 스킬 젬은 뺄 수 없다: " .. c.skill) end; table.remove(grp.gemList, at) end
      build.skillsTab:ProcessSocketGroup(grp) end end end
  if not seen then bad("없는 스킬: " .. tostring(c.skill)) end
  if not hit then bad(c.skill .. "에 없는 젬: " .. c.gem_from) end
end

function APPLY(changes)
  CARRIED, BUY = {}, {}; local p0 = points()
  for _, c in ipairs(changes) do (CH[c.kind] or bad("모르는 변경: " .. tostring(c.kind)))(c) end
  FRAME(); return points() - p0
end
function SAVE() build.displayStats, build.minionDisplayStats = {}, {}; return build:SaveDB("t") or error("PoB가 빌드를 못 적었다") end   -- 화면에 띄우는 능력치 목록은 셈에 안 쓰여 비운다
function EDIT(a) FRAME(); local pts = APPLY(a.changes); return { xml = SAVE(), carried = CARRIED, buy = BUY, points = pts } end

-- ── 읽기 ──
function TREE()
  local r = { level = build.characterLevel, nodes = {}, attr = {}, jewels = {} }
  for id, n in pairs(SP.allocNodes) do if not (n.isGrantedPassive and n.isFreeAllocate) and n.type ~= "ClassStart" and n.type ~= "AscendClassStart" then r.nodes[tostring(id)] = n.allocMode or 0; if n.isAttribute then r.attr[tostring(id)] = n.dn end end end
  for id, item in pairs(SP.jewels) do if item ~= 0 and IT.items[item] and SP.allocNodes[id] then r.jewels[#r.jewels + 1] = id end end; table.sort(r.jewels)
  local oil = oilOf(IT.items[IT.slots["Amulet"].selItemId]); local n = oil and SP:ResolveGrantedPassiveNodes(oil)[1]; r.anoint = n and n.id; return r
end
-- 재지 않고 파일에서 바로 아는 것. stats는 파일에 적힌 설정 그대로의 값이다
function SHEET()
  FRAME(); local o = build.calcsTab.mainOutput; local r = { level = build.characterLevel, stats = {}, skills = {}, quests = {}, tree = TREE() }
  for _, k in ipairs { "Life", "EnergyShield", "Armour", "Evasion", "FireResist", "ColdResist", "LightningResist", "ChaosResist", "FireResistOverCap", "ColdResistOverCap", "LightningResistOverCap", "Str", "Dex", "Int", "Spirit", "Mana", "AverageDamage", "Speed", "TotalDPS", "TotalEHP" } do
    local v = o[k]; if type(v) == "number" and v == v and math.abs(v) < math.huge then r.stats[k] = v end end
  for id, n in pairs(SP.tree.nodes) do if n.isQuestReward and n.isMultipleChoiceVariant then local x = SP.nodes[id]; local over = x.alloc and SP.hashOverrides[id]; local q = { name = n.dn, now = "None", options = {}, id = id }
    for i, c in ipairs(n.options) do q.options[i] = QUESTTEXT(c); if over and over.variantEffectId == c.effectId then q.now = q.options[i] end end; r.quests[#r.quests + 1] = q end end
  table.sort(r.quests, function(a, b) return a.id < b.id end)
  for k in pairs(CI) do CI[k] = nil end; build.configTab:BuildModList()   -- 여기부터는 조건을 아무것도 안 켠 한 타
  for i, g in ipairs(build.skillsTab.socketGroupList) do local x = g.gemList[1]
    if x and x.gemData and g.enabled ~= false and x.enabled ~= false then local ge = data.skills[x.gemData.grantedEffectId] or {}; local t, parts = ge.skillTypes or {}, {}
      for j, s in ipairs(ge.statSets or {}) do parts[j] = s.label or "" end
      build.mainSocketGroup = i; local ok = pcall(FRAME); local out = ok and build.calcsTab.mainOutput or {}; local hit = (out.MainHand or {}).AverageHit or out.AverageHit
      r.skills[#r.skills + 1] = { id = ge.id or x.skillId, name = x.gemData.name, weapon_sets = { g.set1 ~= false, g.set2 ~= false, g.set3 ~= false }, parts = parts,
        kind = ge.minionList and "minion" or t[SkillType.Attack] and "attack" or t[SkillType.Spell] and "spell" or "other", hit = type(hit) == "number" and hit > 0 and hit < math.huge and hit or nil } end end
  return r
end
-- 트리만 바꿔 잰다. 빌드는 이미 불러와 있다
function TREED(a) FRAME(); APPLY({ { kind = "tree", tree = a.tree } }); return WHOLE({}) end
