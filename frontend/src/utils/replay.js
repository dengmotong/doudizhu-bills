// 回放数据的前端解析与播放状态计算（纯函数，便于复用/测试）

const SUIT_ORDER = { '♠': 4, '♥': 3, '♣': 2, '♦': 1, '大': 5, '小': 6 }
const RANK_ORDER = {
  大王: 100,
  小王: 90,
  '2': 15,
  A: 14,
  K: 13,
  Q: 12,
  J: 11,
  '10': 10,
  9: 9,
  8: 8,
  7: 7,
  6: 6,
  5: 5,
  4: 4,
  3: 3,
}

export function parseCard(card) {
  const raw = String(card || '')
  if (raw === '大王' || raw === '小王') {
    return {
      raw,
      label: raw,
      rank: raw === '大王' ? '大' : '小',
      suit: '王',
      order: RANK_ORDER[raw],
      suitOrder: SUIT_ORDER[raw[0]] || 0,
      isJoker: true,
      red: raw === '大王',
    }
  }
  const suit = raw.slice(0, 1)
  const rank = raw.slice(1)
  return {
    raw,
    label: rank,
    rank,
    suit,
    order: RANK_ORDER[rank] || 0,
    suitOrder: SUIT_ORDER[suit] || 0,
    isJoker: false,
    red: suit === '♥' || suit === '♦',
  }
}

export function sortCards(cards = []) {
  return [...cards].sort((a, b) => {
    const ca = parseCard(a)
    const cb = parseCard(b)
    if (cb.order !== ca.order) return cb.order - ca.order
    return cb.suitOrder - ca.suitOrder
  })
}

export function groupCardsBySuit(cards = []) {
  const order = ['♠', '♥', '♣', '♦', '王']
  return order.map((suit) => cards.filter((c) => (suit === '王' ? c.includes('王') : c.startsWith(suit))))
}

export function landlordFromBids(actions = []) {
  let seat = null
  let best = 0
  for (const action of actions) {
    if (action.t !== 'bid') continue
    const value = Number(action.v) || 0
    if (value > best) {
      best = value
      seat = action.s
    }
  }
  return best > 0 ? seat : null
}

export function isBomb(cards = []) {
  if (cards.length === 2 && cards.includes('大王') && cards.includes('小王')) return true
  if (cards.length === 4) {
    const ranks = new Set(cards.map((c) => parseCard(c).rank))
    return ranks.size === 1
  }
  return false
}

function removeCards(hand, cards = []) {
  const next = [...hand]
  for (const card of cards) {
    const index = next.indexOf(card)
    if (index >= 0) next.splice(index, 1)
  }
  return next
}

/**
 * 把一局 round 转成可逐帧播放的 steps。
 * step 0 = 开局；之后每个 bid/bottom/play/pass 一帧（deal/event 跳过）。
 */
export function buildPlayback(round) {
  const actions = round?.actions || []
  const playersBySeat = {}
  for (const p of round?.players || []) playersBySeat[p.seat] = p
  const landlord = landlordFromBids(actions)

  const initialHands = {}
  for (const [seat, cards] of Object.entries(round?.hands || {})) {
    initialHands[seat] = [...(cards || [])]
  }
  for (let seat = 0; seat < 3; seat += 1) {
    if (!initialHands[seat]) initialHands[seat] = []
  }

  const kept = actions.filter((action) => ['bid', 'bottom', 'play', 'pass'].includes(action.t))
  const hands = Object.fromEntries(Object.entries(initialHands).map(([seat, cards]) => [seat, [...cards]]))
  let bottomRevealed = false
  const bids = {}
  const steps = []

  const makeState = (action) => {
    const counts = Object.fromEntries(Object.entries(hands).map(([seat, cards]) => [seat, cards.length]))
    const finished = Object.values(counts).some((n) => n === 0)
    let winnerSide = ''
    if (finished && landlord != null) {
      const result = (round?.results || []).find((r) => r.seat === landlord)
      winnerSide = (result?.score || 0) > 0 ? '地主胜' : '农民胜'
    } else if (finished) {
      winnerSide = '流局'
    }
    return {
      hands: Object.fromEntries(Object.entries(hands).map(([seat, cards]) => [seat, sortCards(cards)])),
      counts,
      bottomRevealed,
      bids: { ...bids },
      action,
      finished,
      winnerSide,
    }
  }

  steps.push({ index: 0, kind: 'init', state: makeState(null) })

  for (const action of kept) {
    if (action.t === 'bid') {
      bids[action.s] = action.label || `${action.v}分`
    } else if (action.t === 'bottom') {
      bottomRevealed = true
      if (landlord != null) {
        hands[landlord] = [...hands[landlord], ...(round.bottom || action.cards || [])]
      }
    } else if (action.t === 'play') {
      hands[action.s] = removeCards(hands[action.s] || [], action.cards || [])
    }
    steps.push({ index: steps.length, kind: action.t, action, state: makeState(action) })
  }

  const bombs = kept.filter((a) => a.t === 'play' && isBomb(a.cards || [])).length
  const finalResults = round?.results || []
  return {
    steps,
    landlord,
    playersBySeat,
    bombs,
    bids,
    finalResults,
    winnerSide: steps[steps.length - 1]?.state?.winnerSide || '',
    totalSteps: steps.length,
  }
}

export function resultForSeat(results = [], seat) {
  const row = results.find((r) => r.seat === seat)
  return row ? Number(row.score) || 0 : 0
}

export function formatDateTime(ts) {
  if (!ts) return '-'
  const date = new Date(Number(ts) * 1000)
  if (Number.isNaN(date.getTime())) return '-'
  return date.toLocaleString('zh-CN', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  })
}

export function formatTime(ts) {
  if (!ts) return '-'
  const date = new Date(Number(ts) * 1000)
  if (Number.isNaN(date.getTime())) return '-'
  return date.toLocaleTimeString('zh-CN', {
    timeZone: 'Asia/Shanghai',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  })
}

export function formatDate(ts) {
  if (!ts) return '-'
  const date = new Date(Number(ts) * 1000)
  if (Number.isNaN(date.getTime())) return '-'
  return date.toLocaleDateString('zh-CN', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  })
}

export function signed(value) {
  const n = Number(value) || 0
  return `${n > 0 ? '+' : ''}${n}`
}

export function roleLabel(seat, landlord) {
  if (landlord == null) return '流局'
  return seat === landlord ? '地主' : '农民'
}
