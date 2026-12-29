// 우리가 붙인 입구. 나머지 파일은 Temple Solver(https://github.com/HonorCodes/a-temple-solver, MPL-2.0) 원본 그대로다.
// 표준 입력: 첫 줄 JSON {images: [{name, w, h}], state, hand}, 이어서 그림마다 RGBA. 첫 그림이 화면이다. 표준 출력: JSON.
import { readFileSync } from 'node:fs'
import { imageData, loadTemplates } from './capture-match.mjs'
import { readScreenshot } from './capture-read.mjs'
import { applyCapture } from './capture-state.mjs'
import { looseTiles } from './connections.mjs'
import { place, reachable } from './engine.mjs'
import { planEncounter } from './encounters.mjs'
import { bossRoute, doorsNeed } from './rush.mjs'
import { initial, medallionUse, planTurn, roomMedallions } from './state.mjs'
import { roomsToRun } from './visits.mjs'

const input = readFileSync(0)
const cut = input.indexOf(10)
const { images, state: settings, hand } = JSON.parse(input.subarray(0, cut).toString())
let at = cut + 1
const loaded = Object.fromEntries(images.map(({ name, w, h }) => {
  const data = input.subarray(at, (at += w * h * 4))
  return [name, imageData({ width: w, height: h, data })]
}))
const templates = await loadTemplates(async (path) => loaded[path.split('/').pop()])
const seen = readScreenshot(loaded[images[0].name], templates)
const out = { read: { board: seen.board, uncertain: seen.uncertain, lit: seen.lit, hand: seen.hand, rewards: seen.rewards, inventory: seen.inventory } }
const items = (tray) => tray?.items.filter(Boolean) ?? []
const look = (board) => ({ board: board.map((c) => c && { id: c.id, t: c.t }), route: bossRoute(board), doors: doorsNeed(board) })
if (seen.board) {
  const altar = items(seen.hand).filter((c) => c.id === 'sacrificial')
  const rewards = seen.rewards && { ...seen.rewards, items: items(seen.rewards) }
  // 직행 전략은 왕실 전실이 있으면 제한된 방 화면을 안 받는다. 받을 때만 끄고, 자리는 직행으로 정한다
  const blank = { ...initial(), ...settings, ...(rewards && { rush: false }) }
  const state = applyCapture(blank, {
    board: seen.board, hand: rewards ? [] : hand ? [...hand, ...altar] : items(seen.hand), inventory: items(seen.inventory), rewards, lit: seen.lit,
  })
  out.accepted = state !== blank
  out.phase = state.phase
  out.inventory = state.inventory
  out.steps = [look(state.board)]
  if (rewards) out.encounter = state.encounter && { cards: state.encounter.cards, tiles: state.encounter.tiles, ...(({ moves, optional }) => ({ moves, optional }))(planEncounter({ ...state, ...settings })) }
  else if (state.phase === 'plan') {
    const plan = planTurn(state)
    let board = state.board
    for (const { index, i, after } of plan.moves) if (!after) out.steps.push(look((board = place(board, i, plan.cards[index]))))
    out.plan = { ...plan, left: medallionUse(state, plan).inventory, use: roomMedallions(state, plan) }
    out.end = { ...look(plan.board), loose: looseTiles(plan.board, reachable(plan.board)) }
    out.visits = plan.reroll ? null : roomsToRun(state, plan)
  }
}
console.log(JSON.stringify(out))
