<script setup>
import { computed } from 'vue'
import PlayingCard from '@/components/PlayingCard.vue'
import { isBomb, roleLabel, signed, resultForSeat } from '@/utils/replay'
import { useIsMobile } from '@/composables/useIsMobile'

const props = defineProps({
  round: { type: Object, required: true },
  playback: { type: Object, required: true },
  state: { type: Object, required: true },
  showAllHands: { type: Boolean, default: false },
  stepIndex: { type: Number, default: 0 },
  viewSeat: { type: Number, default: 0 },
})

const { isMobile } = useIsMobile()

// 逆时针：底家 -> 右手家 -> 左手家
const bottomSeat = computed(() => props.viewSeat)
const rightSeat = computed(() => (props.viewSeat + 1) % 3)
const leftSeat = computed(() => (props.viewSeat + 2) % 3)

const action = computed(() => props.state?.action || null)
const currentSeat = computed(() => action.value?.s)
const finished = computed(() => Boolean(props.state?.finished))
const bottom = computed(() => props.round?.bottom || [])
const bomb = computed(() => action.value?.t === 'play' && isBomb(action.value.cards || []))
const bottomRevealed = computed(() => Boolean(props.state?.bottomRevealed))

const seatColors = ['#4b7bec', '#e6a23c', '#2ecc71']

const viewerCardSize = computed(() => (isMobile.value ? 'xs' : 'md'))
const centerCardSize = computed(() => (isMobile.value ? 'sm' : 'md'))
const bottomCardSize = computed(() => (isMobile.value ? 'sm' : 'md'))

function player(seat) {
  return props.playback.playersBySeat?.[seat] || { nick: `座位 ${seat}`, seat }
}

function handFor(seat) {
  return props.state?.hands?.[seat] || []
}

function countFor(seat) {
  return props.state?.counts?.[seat] ?? 0
}

function resultFor(seat) {
  return resultForSeat(props.round?.results || [], seat)
}

function bidText(seat) {
  return props.state?.bids?.[seat] || ''
}

function lastActionFor(seat) {
  const steps = props.playback?.steps || []
  for (let i = Math.min(props.stepIndex, steps.length - 1); i >= 0; i -= 1) {
    const a = steps[i]?.action
    if (a && a.s === seat && ['bid', 'play', 'pass'].includes(a.t)) return a
  }
  return null
}

function bubbleText(seat) {
  if (!bottomRevealed.value) {
    const bid = bidText(seat)
    if (bid) return bid
  }
  const a = lastActionFor(seat)
  if (!a) return ''
  if (a.t === 'pass') return '不出'
  if (a.t === 'play') return `出 ${a.cards?.length || 0} 张`
  if (a.t === 'bid') return a.label || `${a.v}分`
  return ''
}

function bubbleCards(seat) {
  const a = lastActionFor(seat)
  return a?.t === 'play' ? a.cards || [] : []
}

const landlordName = computed(() =>
  props.playback?.landlord != null ? player(props.playback.landlord).nick : '流局',
)

const centerCards = computed(() => {
  if (!action.value || finished.value) return []
  if (action.value.t === 'play') return action.value.cards || []
  if (action.value.t === 'bottom') return action.value.cards || bottom.value
  return []
})

const centerHint = computed(() => {
  if (!action.value) return '准备开始'
  if (action.value.t === 'bid') return `${player(action.value.s).nick} · ${action.value.label || action.value.v + '分'}`
  if (action.value.t === 'bottom') return `地主：${landlordName.value}`
  if (action.value.t === 'play') return `${player(action.value.s).nick} 出牌`
  if (action.value.t === 'pass') return `${player(action.value.s).nick} 不出`
  return ''
})
</script>

<template>
  <div class="rt">
    <div class="rt__top">
      <div class="top-side">
        <span class="pill">底分 {{ round.scorebase ?? '-' }}</span>
        <span class="pill">炸弹 {{ playback.bombs }}</span>
      </div>
      <div class="bottom-cards" title="底牌">
        <template v-if="bottomRevealed">
          <PlayingCard v-for="(card, i) in bottom" :key="`${card}-${i}`" :card="card" :size="bottomCardSize" />
        </template>
        <template v-else>
          <span v-for="i in bottom.length || 3" :key="i" class="card-back" />
        </template>
      </div>
      <div class="top-side top-side--right">
        <span class="pill">地主 {{ landlordName }}</span>
        <span class="pill">{{ stepIndex + 1 }} / {{ playback.totalSteps }}</span>
      </div>
    </div>

    <div class="rt__table">
      <div class="seat seat--left" :class="{ 'seat--active': currentSeat === leftSeat }">
        <div class="seat__head">
          <span class="avatar" :style="{ background: seatColors[leftSeat] }">{{ (player(leftSeat).nick || '?')[0] }}</span>
          <div class="seat__meta">
            <div class="seat__name">
              {{ player(leftSeat).nick }}
              <span class="role" :class="{ 'role--landlord': playback.landlord === leftSeat }">
                {{ roleLabel(leftSeat, playback.landlord) }}
              </span>
            </div>
            <div class="seat__count">{{ countFor(leftSeat) }} 张</div>
          </div>
        </div>
        <div class="seat__bubble">
          <template v-if="bubbleCards(leftSeat).length">
            <PlayingCard v-for="(card, i) in bubbleCards(leftSeat).slice(0, 5)" :key="`${card}-${i}`" :card="card" size="xs" />
            <span v-if="bubbleCards(leftSeat).length > 5" class="more">+{{ bubbleCards(leftSeat).length - 5 }}</span>
          </template>
          <span v-else-if="bubbleText(leftSeat)" class="bubble-text">{{ bubbleText(leftSeat) }}</span>
        </div>
        <div v-if="showAllHands" class="seat__hand">
          <PlayingCard v-for="(card, i) in handFor(leftSeat)" :key="`${card}-${i}`" :card="card" size="xs" />
        </div>
      </div>

      <div class="center" :class="{ 'center--finished': finished, 'center--bomb': bomb }">
        <template v-if="finished && state.winnerSide">
          <div class="winner">{{ state.winnerSide }}</div>
          <div class="result-row">
            <span v-for="seat in [leftSeat, bottomSeat, rightSeat]" :key="seat" class="result-item">
              {{ player(seat).nick }}
              <b :class="resultFor(seat) >= 0 ? 'green' : 'red'">{{ signed(resultFor(seat)) }}</b>
            </span>
          </div>
          <div class="center-sub">本局结束 · {{ round.roundId }}</div>
        </template>

        <template v-else-if="action?.t === 'pass'">
          <div class="big-text">不出</div>
          <div class="center-sub">{{ player(action.s).nick }}</div>
        </template>

        <template v-else-if="centerCards.length">
          <div class="play-cards" :class="{ 'play-cards--bomb': bomb }">
            <PlayingCard
              v-for="(card, i) in centerCards"
              :key="`${card}-${i}`"
              :card="card"
              :size="centerCardSize"
              highlight
            />
          </div>
          <div class="center-sub">
            <template v-if="bomb">💥 {{ centerCards.length === 2 ? '王炸' : '炸弹' }} · </template>
            {{ centerHint }}
          </div>
        </template>

        <template v-else>
          <div class="center-title">{{ centerHint }}</div>
          <div class="center-sub">底分 {{ round.scorebase ?? '-' }} · 共 {{ playback.totalSteps - 1 }} 步</div>
        </template>
      </div>

      <div class="seat seat--right" :class="{ 'seat--active': currentSeat === rightSeat }">
        <div class="seat__head">
          <span class="avatar" :style="{ background: seatColors[rightSeat] }">{{ (player(rightSeat).nick || '?')[0] }}</span>
          <div class="seat__meta">
            <div class="seat__name">
              {{ player(rightSeat).nick }}
              <span class="role" :class="{ 'role--landlord': playback.landlord === rightSeat }">
                {{ roleLabel(rightSeat, playback.landlord) }}
              </span>
            </div>
            <div class="seat__count">{{ countFor(rightSeat) }} 张</div>
          </div>
        </div>
        <div class="seat__bubble">
          <template v-if="bubbleCards(rightSeat).length">
            <PlayingCard v-for="(card, i) in bubbleCards(rightSeat).slice(0, 5)" :key="`${card}-${i}`" :card="card" size="xs" />
            <span v-if="bubbleCards(rightSeat).length > 5" class="more">+{{ bubbleCards(rightSeat).length - 5 }}</span>
          </template>
          <span v-else-if="bubbleText(rightSeat)" class="bubble-text">{{ bubbleText(rightSeat) }}</span>
        </div>
        <div v-if="showAllHands" class="seat__hand">
          <PlayingCard v-for="(card, i) in handFor(rightSeat)" :key="`${card}-${i}`" :card="card" size="xs" />
        </div>
      </div>
    </div>

    <div class="rt__viewer" :class="{ 'rt__viewer--active': currentSeat === bottomSeat }">
      <div class="viewer-meta">
        <span class="avatar avatar--viewer" :style="{ background: seatColors[bottomSeat] }">
          {{ (player(bottomSeat).nick || '?')[0] }}
        </span>
        <span class="viewer-name">{{ player(bottomSeat).nick }}</span>
        <span class="role" :class="{ 'role--landlord': playback.landlord === bottomSeat }">
          {{ roleLabel(bottomSeat, playback.landlord) }}
        </span>
        <span class="viewer-count">{{ countFor(bottomSeat) }} 张</span>
        <span v-if="bubbleText(bottomSeat)" class="bubble-text bubble-text--viewer">{{ bubbleText(bottomSeat) }}</span>
        <span v-if="finished" class="delta" :class="resultFor(bottomSeat) >= 0 ? 'delta--pos' : 'delta--neg'">
          {{ signed(resultFor(bottomSeat)) }}
        </span>
      </div>
      <div class="viewer-hand">
        <PlayingCard
          v-for="(card, i) in handFor(bottomSeat)"
          :key="`${card}-${i}`"
          :card="card"
          :size="viewerCardSize"
        />
      </div>
    </div>
  </div>
</template>

<style scoped>
.rt {
  --felt: #14532d;
  width: 100%;
  max-width: 100%;
  min-width: 0;
  min-height: 0;
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 12px;
  border-radius: 16px;
  background: radial-gradient(circle at 50% 38%, #1d6b3c 0%, #0f3d24 72%, #0a2c1a 100%);
  color: #eaf6ec;
  overflow: hidden;
}
.rt__top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex: 0 0 auto;
}
.top-side {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.top-side--right {
  justify-content: flex-end;
}
.pill {
  font-size: 11px;
  color: #bfe8ca;
  background: rgba(0, 0, 0, 0.25);
  border: 1px solid rgba(255, 255, 255, 0.12);
  border-radius: 999px;
  padding: 2px 9px;
  white-space: nowrap;
}
.bottom-cards {
  display: flex;
  align-items: center;
  gap: 3px;
}
.card-back {
  display: inline-block;
  width: 28px;
  height: 38px;
  border-radius: 4px;
  background: repeating-linear-gradient(45deg, #2b5f9e, #2b5f9e 4px, #244c80 4px, #244c80 8px);
  border: 1px solid rgba(255, 255, 255, 0.3);
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.35);
}
.rt__table {
  flex: 1;
  min-height: 0;
  display: grid;
  grid-template-columns: minmax(110px, 17%) 1fr minmax(110px, 17%);
  gap: 10px;
}
.seat {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 8px;
  border-radius: 12px;
  background: rgba(0, 0, 0, 0.18);
  border: 1px solid rgba(255, 255, 255, 0.1);
  min-width: 0;
  transition: border-color 0.2s, box-shadow 0.2s;
  align-self: start;
}
.seat--left {
  grid-column: 1;
}
.seat--right {
  grid-column: 3;
}
.seat--active {
  border-color: #f2c037;
  box-shadow: 0 0 0 2px rgba(242, 192, 55, 0.55), 0 0 20px rgba(242, 192, 55, 0.18);
}
.seat__head {
  display: flex;
  align-items: center;
  gap: 7px;
  min-width: 0;
}
.avatar {
  width: 32px;
  height: 32px;
  border-radius: 50%;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: #fff;
  font-weight: 800;
  font-size: 14px;
  flex: 0 0 auto;
}
.avatar--viewer {
  width: 26px;
  height: 26px;
  font-size: 12px;
}
.seat__meta {
  min-width: 0;
}
.seat__name {
  display: flex;
  align-items: center;
  gap: 5px;
  font-size: 13px;
  font-weight: 700;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.seat__count {
  font-size: 11px;
  color: #a7d8b5;
  font-variant-numeric: tabular-nums;
}
.role {
  font-size: 10px;
  border-radius: 999px;
  padding: 1px 6px;
  background: rgba(255, 255, 255, 0.14);
  color: #d9f0de;
  font-weight: 500;
}
.role--landlord {
  background: #f2c037;
  color: #3a2a00;
  font-weight: 800;
}
.seat__bubble {
  display: flex;
  align-items: center;
  gap: 2px;
  min-height: 20px;
  flex-wrap: wrap;
}
.bubble-text {
  font-size: 11px;
  color: #fff3c4;
  background: rgba(0, 0, 0, 0.32);
  border: 1px solid rgba(255, 255, 255, 0.14);
  border-radius: 999px;
  padding: 2px 8px;
}
.bubble-text--viewer {
  color: #eaf6ec;
}
.more {
  font-size: 11px;
  color: #bfe8ca;
}
.seat__hand {
  display: flex;
  flex-wrap: wrap;
  gap: 1px;
  max-height: 74px;
  overflow-y: auto;
}
.center {
  grid-column: 2;
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
  text-align: center;
  border-radius: 14px;
  border: 1px dashed rgba(255, 255, 255, 0.18);
  background: rgba(0, 0, 0, 0.12);
  padding: 10px;
  overflow: hidden;
}
.center--bomb {
  border-color: #ffb84d;
  animation: bombPulse 0.7s ease-in-out infinite alternate;
}
.center--finished {
  background: rgba(0, 0, 0, 0.28);
}
@keyframes bombPulse {
  from { box-shadow: 0 0 0 rgba(255, 184, 77, 0); }
  to { box-shadow: 0 0 24px rgba(255, 184, 77, 0.45); }
}
.center-title {
  font-size: 17px;
  font-weight: 800;
}
.center-sub {
  font-size: 12px;
  color: #a7d8b5;
}
.big-text {
  font-size: 34px;
  font-weight: 900;
  color: #ffd08a;
}
.winner {
  font-size: 28px;
  font-weight: 900;
  color: #ffe07a;
}
.result-row {
  display: flex;
  gap: 12px;
  flex-wrap: wrap;
  justify-content: center;
  font-size: 13px;
}
.result-item b {
  margin-left: 4px;
  font-variant-numeric: tabular-nums;
}
.play-cards {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 3px;
  max-width: 100%;
  max-height: 100%;
  overflow-y: auto;
}
.play-cards--bomb {
  animation: cardBoom 0.45s ease-out;
}
@keyframes cardBoom {
  from { transform: scale(0.72); }
  to { transform: scale(1); }
}
.green { color: #7ef2a0; }
.red { color: #ff9b9b; }
.rt__viewer {
  flex: 0 0 auto;
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 6px 8px 2px;
  border-radius: 12px;
  border: 1px solid transparent;
}
.rt__viewer--active {
  border-color: rgba(242, 192, 55, 0.7);
  background: rgba(242, 192, 55, 0.06);
}
.viewer-meta {
  display: flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
  font-size: 12px;
}
.viewer-name {
  font-weight: 800;
  font-size: 13px;
}
.viewer-count {
  color: #a7d8b5;
  font-variant-numeric: tabular-nums;
}
.delta {
  font-weight: 800;
  font-variant-numeric: tabular-nums;
}
.delta--pos { color: #7ef2a0; }
.delta--neg { color: #ff9b9b; }
.viewer-hand {
  display: flex;
  align-items: flex-end;
  justify-content: center;
  gap: 2px;
  min-height: 52px;
  overflow-x: auto;
  overflow-y: hidden;
  padding-bottom: 2px;
}

@media (max-width: 768px) {
  .rt {
    padding: 8px;
    gap: 6px;
  }
  .rt__table {
    grid-template-columns: 1fr 1fr;
    grid-template-rows: auto minmax(120px, 1fr);
    gap: 6px;
  }
  .seat--left {
    grid-column: 1;
    grid-row: 1;
  }
  .seat--right {
    grid-column: 2;
    grid-row: 1;
  }
  .seat {
    padding: 6px;
  }
  .avatar {
    width: 26px;
    height: 26px;
    font-size: 12px;
  }
  .seat__name {
    font-size: 12px;
  }
  .seat__hand {
    max-height: 52px;
  }
  .center {
    grid-column: 1 / -1;
    grid-row: 2;
    padding: 8px;
  }
  .center-title {
    font-size: 15px;
  }
  .big-text {
    font-size: 28px;
  }
  .winner {
    font-size: 24px;
  }
  .viewer-hand {
    justify-content: flex-start;
    min-height: 28px;
  }
  .top-side .pill {
    font-size: 10px;
    padding: 1px 6px;
  }
}
</style>
