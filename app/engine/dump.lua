-- PoB가 불러온 자료 표를 그대로 내준다. 이름과 모양은 app/contracts.py의 POB_TABLES. 고르거나 이름을 바꾸는 것은 받는 쪽이 한다
local function flat(t) for _, v in pairs(t) do if type(v) == "table" then return false end end return true end
local T = {}
for _, k in ipairs { "Item", "Exclusive", "Desecrated", "Bloodmarked", "Corruption", "Jewel", "Flask", "Charm", "Runes" } do T["mods." .. k] = function() return data.itemMods[k] end end
T.essences = function() return data.essences end
T.bases = function() return data.itemBases end
T.uniques = function() return data.uniques end
T.gems = function() local r = {}
  for id, g in pairs(data.gems) do local x = {}; for k, v in pairs(g) do if type(v) ~= "table" or flat(v) then x[k] = v end end; r[id] = x end   -- 스킬 자료를 가리키는 칸은 뺀다
  return r end
T.stats = function() local r = {}; for _, c in ipairs(require("Data.TradeSiteStats")) do for _, e in ipairs(c.entries) do r[e.id] = e.text end end return r end
T.levels = function() return { life = data.monsterLifeTable, armour = data.monsterArmourTable, ailment = data.monsterAilmentThresholdTable } end
T.quests = function() local r = {}   -- 이 판의 PoB에는 questRewards가 없고 퀘스트 보상이 트리의 노드다
  for id, n in pairs(build.spec.tree.nodes) do if n.isQuestReward then local o = {}
    for i, x in ipairs(n.isMultipleChoiceVariant and n.options or {}) do o[i] = { name = x.name or x.dn, stats = x.stats or x.sd, effect = x.effectId } end
    r[tostring(id)] = { name = n.dn, stringId = n.stringId, stats = n.sd, options = o } end end
  return r end
T.tree = function() local r = {}
  for id, n in pairs(build.spec.tree.nodes) do local links = {}; for i, o in ipairs(n.linkedId or {}) do links[i] = o end; table.sort(links)
    r[tostring(id)] = { stringId = n.stringId, name = n.dn, type = n.type, x = n.x, y = n.y, stats = n.sd, links = links, ascendancy = n.ascendancyName, attribute = n.isAttribute and true or false,
      start = n.type == "ClassStart" or n.type == "AscendClassStart", locked = n.unlockConstraint ~= nil } end
  return r end
function DUMP(a) return (T[a.name] or error("not_found|그런 PoB 표가 없다: " .. tostring(a.name), 0))() end

-- ── 문구의 틀 ── PoB의 Data/StatDescriptions. named = 수가 아니라 이름이 들어가는 빈칸의 번호
local SCOPE = {}
local function scope(n)
  n = n:gsub("^specific_skill_stat_descriptions/", "")
  if not SCOPE[n] then local own = "Data/StatDescriptions/Specific_Skill_Stat_Descriptions/" .. n; local f = io.open(own .. ".lua", "rb")
    if f then f:close() end; SCOPE[n] = LoadModule(f and own or "Data/StatDescriptions/" .. n) end
  return SCOPE[n]
end
local function forms(d) local r = {}   -- 이름의 목록이 있는 빈칸은 이름마다 문구 하나로 푼다. 빈칸뿐인 문구는 무엇에나 맞아 뺀다
  for _, x in ipairs(d[1] or {}) do if not x.text:find("^{%d*:?[%+%-]?d?}$") then local named, texts = {}, { x.text }
    for _, s in ipairs(x) do local list = data.statLookups[s.k]
      if list then local full = {}; for _, name in pairsSortByKey(list) do for _, t in ipairs(texts) do full[#full + 1] = t:gsub("{" .. (s.v - 1) .. "[^}]*}", function() return name end) end end; texts = full
      elseif s.k == "passive_hash" or s.k == "mod_value_to_item_class" then named[#named + 1] = s.v - 1 end end
    for _, t in ipairs(texts) do r[#r + 1] = { text = t, named = named } end end end
  return r end
-- 마법사의 피의 유산: 이름 -> 설명
T.legacies = function() local r = {}; for k, v in pairs(data.keywordPopups) do if k:find("^LegacyOf") then r[v.name] = v.description end end return r end
-- 친화: 소문자 이름 -> 효과들(차례대로)과 세는 이름표. 빈 효과도 차례를 차지한다
T.affinities = function() local r = {}; for k, v in pairs(data.affinities) do local l = {}; for i, x in ipairs(v) do l[i] = x end; r[k] = { tag = v.tag, lines = l } end return r end
T.phrases = function() local r = {}
  for _, n in ipairs { "stat_descriptions", "passive_skill_stat_descriptions", "passive_skill_aura_stat_descriptions", "utility_flask_buff_stat_descriptions" } do
    for _, d in ipairs(scope(n)) do local f = forms(d); if #f > 0 then local alone = {}
      if #d.stats > 1 then for i, s in ipairs(d.stats) do alone[i] = ("%.0f"):format(HashStats({ s })) end end   -- 룬 자료는 내부 이름 둘을 함께 적는 문구도 한 이름의 해시로 적는다
      r[#r + 1] = { hash = ("%.0f"):format(HashStats(d.stats)), alone = alone, stats = d.stats, forms = f } end end end
  return r end

-- 젬의 문구. 빌드를 불러오지 않는다. 젬의 레벨과 퀄리티만 보고, 장비가 올린 레벨은 안 넣는다
function GEMS(a)
  local out = {}
  for i, g in ipairs(a.gems) do
    local gd = g.gem and data.gems[g.gem]; local ge = gd and gd.grantedEffect or g.skill and data.skills[g.skill]
    if not ge then for _, x in pairsSortByKey(data.gems) do if x.name:lower() == g.name:lower() then gd, ge = x, x.grantedEffect break end end end
    local r = { found = ge ~= nil, name = gd and gd.name or ge and ge.name or g.name, support = ge and ge.support and true or false, parts = {} }; out[i] = r
    local all = { ge }; for _, x in ipairs(gd and gd.additionalGrantedEffects or {}) do all[#all + 1] = x end
    for j, e in ipairs(all) do for k, set in ipairs(e.statSets or {}) do
      local lines, map = data.describeStats(calcLib.buildSkillInstanceStats({ level = g.level, quality = g.quality }, e, set), set.statDescriptionScope)
      local label = j > 1 and k == 1 and not e.support and e.name or k > 1 and set.label or ""; local p = { label = label, lines = {} }; r.parts[#r.parts + 1] = p
      for n, l in ipairs(lines) do local s, d = scope(set.statDescriptionScope), nil
        while s and not d do local at = map[l] and s[map[l]]; d = at and s[at]; s = s.parent and scope(s.parent) end
        p.lines[n] = { line = l, stats = d and d.stats or {}, forms = d and forms(d) or {} } end end end
  end
  return out
end

-- 아이템에 적혀 보이는 수치. 아이템 글만 읽는다. PoB가 품질, 룬, 그 장비에만 듣는 옵션까지 넣어 셈한 것이다
-- tags = 친화가 세는 이름표(PoB의 CalcSetup.lua, "Affinities count each item once per tag"). 고정과 일반 줄만 보고 주얼, 플라스크, 호신부는 뺀다. 재는 쪽처럼 이름표가 없는 줄은 채워서 센다
function ITEMS(a)
  local out = {}
  for i, x in ipairs(a.items) do local it = new("Item"):Item(x.raw); local r, seen, tags = {}, {}, {}; out[i] = { stats = r, tags = tags }
    if it.base then it:BuildModList(); local w = it.weaponData and it.weaponData[x.hand] or it.weaponData and it.weaponData[1]
      if it.base.weapon and w then for _, t in ipairs { "Physical", "Fire", "Cold", "Lightning", "Chaos" } do r[t .. "Min"], r[t .. "Max"] = w[t .. "Min"], w[t .. "Max"] end; r.CritChance, r.AttackRate = w.CritChance, w.AttackRate
      elseif it.base.armour then for _, k in ipairs { "Armour", "Evasion", "EnergyShield", "Ward" } do r[k] = it:GetArmourDataValue(k, a.level) end; r.BlockChance = it.armourData.BlockChance end end
    for k, v in pairs(r) do if v == 0 then r[k] = nil end end
    if it.base and it.type ~= "Jewel" and it.type ~= "Flask" and it.type ~= "Charm" then FILLTAGS(it); for _, ls in ipairs { it.implicitModLines, it.explicitModLines } do for _, l in ipairs(ls) do
      if it:CheckModLineVariant(l) then for _, t in ipairs(l.modTags or {}) do if not seen[t] then seen[t] = true; tags[#tags + 1] = t end end end end end end end
  return out
end
