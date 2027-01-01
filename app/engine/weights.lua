-- 하나씩 붙여 본 점수. PoB의 TradeQueryGenerator처럼 옵션 없는 같은 베이스에 하나를 붙여 보고, 오른 만큼을 지금 캐릭터의 값에 대한 %로 낸다.
-- 점수의 값은 PoB의 기본 DPS가 아니라 받은 key들이다. PoB가 못 읽는 옵션은 0이 아니라 모르는 것이라 내지 않는다
local KIND = {}
local function rowsOf(keys)   -- 장면 -> 그 장면에서 읽을 식
  local by, order = {}, {}
  for _, key in ipairs(keys) do local hit; for _, r in ipairs(RESULTS()) do if r.key == key then hit = r end end; if not hit then error("bad_input|없는 값의 이름: " .. key, 0) end
    if not by[hit.scene] then by[hit.scene] = {}; order[#order + 1] = hit.scene end; table.insert(by[hit.scene], hit) end
  return by, order
end
local function slotFor(slots, set) for _, s in ipairs(slots) do if (s:find("Swap") and 2 or s:find("^Weapon") and 1 or set) == set then return s end end return slots[1] end
local function blank(slot)
  local old = IT.items[IT.slots[slot].selItemId]; local name = old and old.baseName or slot:find("Jewel") and ENGINE_CFG.default_jewel or error("bad_input|빈 칸이라 어느 베이스에 붙일지 모른다: " .. slot, 0)
  local it = new("Item"):Item("Rarity: RARE\nStat Tester\n" .. name .. ((old and old.base.armour or old and old.base.weapon) and "\nQuality: 20" or ""))
  if old and (old.jewelSocketCount or 0) > 0 then it.jewelSocketCount = old.jewelSocketCount; it:BuildAndParseRaw() end
  return it, old
end
local function mine(list, a) local r = {}; for i, x in ipairs(list) do if i % a.of == a.part then r[#r + 1] = x end end return r end

-- 이 베이스에 붙을 수 있는 옵션을 거래소 옵션마다 모은다(범위는 모든 등급의 것). 거래소 이름과 부호를 맞추는 것은 PoB의 ProcessMod가 한다.
-- PoB가 만들어 둔 Data/QueryMods.lua는 안 쓴다: 방패의 옵션이 통째로 빠져 있고, 부위로만 갈라 방어도 장갑에 회피 옵션까지 든다
-- extra: PoB가 이 베이스에 붙는 줄 모르는 것(합금). 부르는 쪽이 옵션 번호로 준다. 이미 모은 거래소 옵션의 범위는 바꾸지 않고 없는 것만 더한다
local POOLS = { "Item", "Desecrated", "Bloodmarked", "Corruption", "Jewel", "Flask", "Charm", "Exclusive" }
local function spawnable(it, gen, extra)
  gen.modData = { Explicit = {}, Implicit = {}, Corrupted = {} }; local me = { me = true }
  local pools = it.base.type == "Jewel" and { "Jewel", "Corruption" } or it.base.type == "Flask" and { "Flask" } or it.base.type == "Charm" and { "Charm" } or { "Item", "Desecrated", "Bloodmarked", "Corruption" }
  for _, k in ipairs(pools) do for _, m in pairsSortByKey(data.itemMods[k]) do if m.tradeHashes and it:GetModSpawnWeight(m) > 0 then gen:ProcessMod(m, me, me) end end end
  local function add(id) local m = data.itemMods.Item[id or ""]; if m and m.tradeHashes then gen:ProcessMod(m, me, me) end end
  for _, e in pairsSortByKey(data.essences) do local id = e.mods[it.base.type]; add(id)
    if id == "EssenceDisplayAttributes5" then for _, k in ipairs(ENGINE_CFG.essence_display_attrs) do add("EssencePercent" .. k .. "1") end end end   -- 셋 가운데 하나가 붙는 에센스. PoB에는 설명 글뿐인 옵션으로 적혀 있다
  local had = {}; for h in pairs(gen.modData.Explicit) do had[h] = true end
  for _, id in ipairs(extra) do local m; for _, k in ipairs(POOLS) do m = m or data.itemMods[k][id] end; if not m then UNREAD[id] = { stat = id, text = "PoB에 없는 옵션", why = id }; m = {} end
    local new = {}; for h, l in pairs(m.tradeHashes or {}) do if not had[tostring(h)] then new[h] = l end end
    if m.type == "Prefix" or m.type == "Suffix" then gen:ProcessMod({ type = m.type, weightKey = m.weightKey, weightVal = m.weightVal, tradeHashes = new }, me, me) end end
  for _, t in pairs(gen.modData) do for _, e in pairs(t) do local x = e.tradeMod; e.tradeMod = { id = x.id, type = x.type, text = x.text:gsub(" %(Jewel%)$", ""):gsub(" %(Global%)$", "") } end end   -- 거래소가 붙인 꼬리말. PoB는 (Local)만 뗀다
end
-- 거래소 옵션. 줄을 만드는 것도 PoB의 것을 그대로 쓴다: 붙여 보는 자리(calcFunc)만 우리 것이다
function KIND.mod(a, slot, calc, put)
  local it = blank(slot); local gen = new("TradeQueryGenerator"):TradeQueryGenerator({ itemsTab = IT })
  local cat = "me"; spawnable(it, gen, a.extra or {})
  local o0 = calc({ repSlotName = slot, repItem = it }); local seen, list = {}, {}
  for _, t in ipairs { "Explicit", "Corrupted" } do for h, e in pairs(gen.modData[t]) do if e[cat] and not seen[e.tradeMod.id] then seen[e.tradeMod.id] = true; list[#list + 1] = e end end end
  table.sort(list, function(x, y) return x.tradeMod.id < y.tradeMod.id end)
  gen.modWeights, gen.alreadyWeightedMods = {}, {}; gen.calcContext = { itemCategory = cat, testItem = it, slot = { slotName = slot }, options = { statWeights = {} }, baseOutput = {} }
  for _, e in ipairs(mine(list, a)) do local r = e[cat]
    gen.calcContext.calcFunc = function(ov) local ml = ov.repItem.explicitModLines[1]
      if not ml or ml.extra or not ml.modList or #ml.modList == 0 then UNREAD[e.tradeMod.id] = { stat = e.tradeMod.id, text = ml and ml.line or e.tradeMod.text, why = ml and ml.extra or "" } else put(e.tradeMod.id, ml.line, math.ceil((r.max - r.min) * (main.defaultItemAffixQuality or 0.5) + r.min), calc(ov), o0) end
      return {} end
    local co = coroutine.create(function() gen:GenerateModWeights({ e }) end); while coroutine.status(co) ~= "dead" do local ok, why = coroutine.resume(co); if not ok then error(why, 0) end end
  end
end
function KIND.rune(a, slot, calc, put)
  local it = blank(slot); if (it.jewelSocketCount or 0) > 0 then return end
  local bt, st = it:GetSocketedAugmentTypes(); local o0 = calc({ repSlotName = slot, repItem = it }); local list = {}
  for n, r in pairs(data.itemMods.Runes) do if bt and r[bt] or r[st] then list[#list + 1] = n end end; table.sort(list)
  for _, n in ipairs(mine(list, a)) do local x = blank(slot); x.sockets = { { group = 0 } }; x.itemSocketCount, x.runes = 1, { n }; x:UpdateRunes(); x:BuildAndParseRaw()
    local text, read = {}, false; for _, ml in ipairs(x.runeModLines) do if not ml.line:find("^Bonded:") then text[#text + 1] = ml.line; read = read or not ml.extra and ml.modList and #ml.modList > 0 end end
    if read then put(n, table.concat(text, " / "), tonumber(text[1]:match("%d+%.?%d*")) or 0, calc({ repSlotName = slot, repItem = x }), o0) end end
end
local function text(n) return n.dn .. ": " .. table.concat(n.sd or {}, " / ") end
function KIND.anoint(a, slot, calc, put, scene)
  if slot ~= "Amulet" then return end
  local old = IT.items[IT.slots[slot].selItemId] or error("bad_input|목걸이가 없어 바르지 못한다", 0); local it = new("Item"):Item(old:BuildRaw()); it.enchantModLines = {}; it:BuildAndParseRaw()
  local rep = { repSlotName = slot, repItem = it }; local o0, list = calc(rep), {}
  for id, n in pairs(SP.nodes) do if n.recipe and not n.alloc and SP:ResolveGrantedPassiveNodes(n.dn)[1] == n then list[#list + 1] = id end end; table.sort(list)
  for _, id in ipairs(mine(list, a)) do local n = SP.nodes[id]; local o, _, undo, why = NODEOUT(n, scene, calc, rep); if o then put(tostring(id), text(n), 0, o, o0) end; undo() end
end
-- 노드: 안 찍은 것은 공용으로 넣은 값(길은 셈하지 않는다), 찍은 것은 뺀 값("-번호")
function KIND.node(a, _, calc, put, scene)
  local o0, list, set = select(2, build.calcsTab:GetMiscCalculator()), {}, build.calcsTab.mainEnv.weaponSet
  for id, n in pairs(SP.nodes) do if (n.type == "Normal" or n.type == "Notable" or n.type == "Keystone") and not n.isQuestReward and not (n.isGrantedPassive and n.isFreeAllocate) and (not n.ascendancyName or n.ascendancyName == SP.curAscendClassName) and (n.alloc or not n.unlockConstraint) and #(n.sd or {}) > 0 then list[#list + 1] = id end end
  table.sort(list)
  for _, id in ipairs(mine(list, a)) do local n = SP.nodes[id]; local m = n.allocMode or 0
    if n.alloc and m ~= 0 and m ~= set then put("-" .. id, text(n), 0, o0, o0)   -- 이 장면의 세트에 없는 노드는 빼도 그대로다
    else local o, sign, undo = NODEOUT(n, scene, calc); if o then put((sign < 0 and "-" or "") .. id, text(n), 0, o, o0) end; undo() end end
end
function WEIGHTS(a)
  local by, order = rowsOf(a.keys); local R = {}; UNREAD = {}
  for _, scene in ipairs(order) do
    local o, k = SCENE(scene); if not o then error("bad_input|" .. scene .. ": " .. k, 0) end
    local calc, base = build.calcsTab:GetMiscCalculator(); local slot = a.slots and slotFor(a.slots, IT.activeItemSet.weaponSet); local now, was = {}, READER(base, k)
    for _, r in ipairs(by[scene]) do local v, why = was(r.value); if not v or v == 0 then error("bad_input|지금 캐릭터에서 못 재는 값 " .. r.key .. ": " .. (why or "0"), 0) end; now[r.key] = v end
    for _, kind in ipairs(a.kinds) do
      local last, from
      KIND[kind](a, slot, calc, function(stat, line, tried, out, out0)
        if last ~= out0 then last, from = out0, READER(out0, k) end; local new = READER(out, k); local gain = 0
        for _, r in ipairs(by[scene]) do local x, y = new(r.value), from(r.value); if not x or not y then return end; gain = gain + (x - y) / math.abs(now[r.key]) * 100 end
        local key = kind .. "|" .. stat; R[key] = R[key] or { kind = kind, stat = stat, text = line, tried = tried, gain = 0, n = 0 }; R[key].gain = R[key].gain + gain; R[key].n = R[key].n + 1
      end, scene) end end
  local out = {}; for _, r in pairs(R) do if r.n == #order then out[#out + 1] = r end end   -- 한 장면이라도 못 잰 것은 내지 않는다
  local no = {}; for _, x in pairs(UNREAD) do no[#no + 1] = x end return { rows = out, unread = no }
end
