<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useMessage } from 'naive-ui'
import ReplayTable from '@/components/ReplayTable.vue'
import {
  createReplayGameSession,
  fetchReplayCandidates,
  fetchReplayRound,
  fetchReplaySession,
  linkReplaySession,
  unlinkReplaySession,
  uploadSessionImage,
} from '@/api'
import {
  buildPlayback,
  formatDateTime,
  formatTime,
  resultForSeat,
  signed,
} from '@/utils/replay'
import { useIsMobile } from '@/composables/useIsMobile'

const route = useRoute()
const router = useRouter()
const message = useMessage()
const { isMobile } = useIsMobile()

const replayId = Number(route.params.id)
const loading = ref(true)
const session = ref(null)
const rounds = computed(() => session.value?.rounds || [])

const selectedRoundId = ref(null)
const roundData = ref(null)
const roundLoading = ref(false)
const roundCache = reactive({})

const stepIndex = ref(0)
const playing = ref(false)
const showAllHands = ref(false)
const viewSeat = ref(0)
// 抓取账号（莫）的 JJ userId：默认以该玩家为底部视角，和游戏内截图一致
const DEFAULT_VIEW_USER_ID = 767264394
let viewSeatInitialized = false
const intervalChoice = ref(1)
const customInterval = ref(1.5)

const intervalOptions = [
  { label: '0.5 秒', value: 0.5 },
  { label: '0.8 秒', value: 0.8 },
  { label: '1 秒', value: 1 },
  { label: '1.5 秒', value: 1.5 },
  { label: '2 秒', value: 2 },
  { label: '3 秒', value: 3 },
  { label: '自定义', value: 'custom' },
]

const playInterval = computed(() => {
  const value = intervalChoice.value === 'custom' ? Number(customInterval.value) : Number(intervalChoice.value)
  return Number.isFinite(value) && value > 0 ? Math.max(0.2, value) : 1
})

let timer = null

const playback = computed(() => (roundData.value ? buildPlayback(roundData.value) : null))
const totalSteps = computed(() => playback.value?.totalSteps || 1)
const state = computed(() => playback.value?.steps?.[Math.min(stepIndex.value, totalSteps.value - 1)]?.state || null)

const currentMeta = computed(() =>
  rounds.value.find((r) => r.round_id === selectedRoundId.value) || rounds.value[0] || null,
)

const currentIndex = computed(() =>
  rounds.value.findIndex((r) => r.round_id === selectedRoundId.value),
)
const canPrevRound = computed(() => currentIndex.value > 0)
const canNextRound = computed(() => currentIndex.value >= 0 && currentIndex.value < rounds.value.length - 1)

const seatNames = computed(() => {
  const map = {}
  for (const p of roundData.value?.players || []) map[p.seat] = p
  return map
})

const viewSeatOptions = computed(() =>
  [0, 1, 2].map((seat) => ({
    label: seatNames.value[seat]?.nick || `座位 ${seat}`,
    value: seat,
  })),
)

const roundOptions = computed(() =>
  rounds.value.map((r) => ({
    label: `第 ${(r.round_index ?? 0) + 1} 局 · ${signed(roundScore(r, viewSeat.value))}`,
    value: r.round_id,
  })),
)

const landlordName = computed(() => {
  const seat = currentMeta.value?.landlord_seat
  return seat == null ? '流局' : seatNames.value[seat]?.nick || `座位 ${seat}`
})

const currentRoundScore = computed(() => roundScore(currentMeta.value, viewSeat.value))

const currentStepText = computed(() => {
  const step = playback.value?.steps?.[stepIndex.value]
  return stepLabel(step)
})

function roundScore(meta, seat) {
  return resultForSeat(meta?.results || [], seat)
}

async function loadSession() {
  loading.value = true
  try {
    const data = await fetchReplaySession(replayId)
    session.value = data
    if (!data.rounds?.length) {
      message.warning('该场次没有单局回放')
      return
    }
    const keep = selectedRoundId.value
    const target = data.rounds.find((r) => r.round_id === keep) || data.rounds[0]
    await selectRound(target.round_id)
  } catch (e) {
    message.error(e.message)
  } finally {
    loading.value = false
  }
}

async function selectRound(roundId) {
  if (roundId == null) return
  stopPlay()
  selectedRoundId.value = roundId
  stepIndex.value = 0
  if (roundCache[roundId]) {
    roundData.value = roundCache[roundId]
    applyDefaultViewSeat()
    return
  }
  roundLoading.value = true
  try {
    const data = await fetchReplayRound(replayId, roundId)
    roundCache[roundId] = data
    if (selectedRoundId.value === roundId) {
      roundData.value = data
      applyDefaultViewSeat()
    }
  } catch (e) {
    message.error(e.message)
  } finally {
    roundLoading.value = false
  }
}

function applyDefaultViewSeat() {
  if (viewSeatInitialized) return
  const me = (roundData.value?.players || []).find((p) => Number(p.id) === DEFAULT_VIEW_USER_ID)
  if (me) viewSeat.value = me.seat
  viewSeatInitialized = true
}

function prevRound() {
  if (!canPrevRound.value) return
  selectRound(rounds.value[currentIndex.value - 1].round_id)
}

function nextRound() {
  if (!canNextRound.value) return
  selectRound(rounds.value[currentIndex.value + 1].round_id)
}

// ---- 播放控制 ----
function clearTimer() {
  if (timer) {
    clearInterval(timer)
    timer = null
  }
}

function startTimer() {
  clearTimer()
  if (!playing.value) return
  timer = setInterval(() => {
    if (stepIndex.value >= totalSteps.value - 1) {
      playing.value = false
      clearTimer()
      return
    }
    stepIndex.value += 1
  }, Math.max(120, playInterval.value * 1000))
}

watch([playing, playInterval], () => {
  if (playing.value) startTimer()
  else clearTimer()
})

function stopPlay() {
  playing.value = false
  clearTimer()
}

function togglePlay() {
  if (!playback.value) return
  if (!playing.value && stepIndex.value >= totalSteps.value - 1) stepIndex.value = 0
  playing.value = !playing.value
}

function prevStep() {
  stopPlay()
  stepIndex.value = Math.max(0, stepIndex.value - 1)
}

function nextStep() {
  stopPlay()
  stepIndex.value = Math.min(totalSteps.value - 1, stepIndex.value + 1)
}

function firstStep() {
  stopPlay()
  stepIndex.value = 0
}

function lastStep() {
  stopPlay()
  stepIndex.value = totalSteps.value - 1
}

function progressLabel() {
  return `${stepIndex.value + 1} / ${totalSteps.value}`
}

function stepLabel(step) {
  if (!step || step.kind === 'init') return '开局'
  const a = step.action
  const name = seatNames.value[a?.s]?.nick || `座位 ${a?.s}`
  if (!a) return '开局'
  if (a.t === 'bid') return `${name} · ${a.label || a.v + '分'}`
  if (a.t === 'bottom') return '亮底牌'
  if (a.t === 'play') return `${name} 出 ${a.cards?.length || 0} 张`
  if (a.t === 'pass') return `${name} 不出`
  return name
}

function onKeydown(event) {
  const tag = (event.target?.tagName || '').toLowerCase()
  if (['input', 'textarea', 'select'].includes(tag)) return
  if (event.key === 'ArrowLeft') {
    event.preventDefault()
    prevStep()
  } else if (event.key === 'ArrowRight') {
    event.preventDefault()
    nextStep()
  } else if (event.key === ' ') {
    event.preventDefault()
    togglePlay()
  }
}

// ---- 全屏 ----
const replayStage = ref(null)
const isFullscreen = ref(false)

function onFullscreenChange() {
  isFullscreen.value = document.fullscreenElement === replayStage.value
}

async function toggleFullscreen() {
  try {
    if (document.fullscreenElement) {
      await document.exitFullscreen()
    } else if (replayStage.value?.requestFullscreen) {
      await replayStage.value.requestFullscreen()
    }
  } catch (e) {
    message.error('当前浏览器不支持全屏或全屏被拒绝')
  }
}

// ---- 关联账单 ----
const showLink = ref(false)
const candidates = ref([])
const candidatesLoading = ref(false)
const linking = ref(false)
const creating = ref(false)
const uploadingImage = ref(false)
const sessionImageInput = ref(null)

function pickSessionImage() {
  if (!session.value?.game_session_id) return
  sessionImageInput.value?.click()
}

async function onSessionImageChosen(event) {
  const file = event.target?.files?.[0]
  event.target.value = ''
  if (!file || !session.value?.game_session_id) return
  if (!String(file.type || '').startsWith('image/')) {
    return message.error('请选择图片文件（png / jpg / webp）')
  }
  if (file.size > 20 * 1024 * 1024) {
    return message.error('图片不能超过 20MB')
  }
  uploadingImage.value = true
  try {
    await uploadSessionImage(session.value.game_session_id, file)
    message.success('已上传对局截图')
  } catch (e) {
    message.error(e.message)
  } finally {
    uploadingImage.value = false
  }
}

async function openLink() {
  showLink.value = true
  candidatesLoading.value = true
  candidates.value = []
  try {
    const r = await fetchReplayCandidates(replayId)
    candidates.value = r.items || []
  } catch (e) {
    message.error(e.message)
  } finally {
    candidatesLoading.value = false
  }
}

async function chooseCandidate(item) {
  linking.value = true
  try {
    await linkReplaySession(replayId, item.game_session_id)
    message.success(`已关联对局记录 #${item.game_session_id}`)
    showLink.value = false
    await loadSession()
  } catch (e) {
    message.error(e.message)
  } finally {
    linking.value = false
  }
}

async function clearLink() {
  try {
    await unlinkReplaySession(replayId)
    message.success('已取消关联')
    showLink.value = false
    await loadSession()
  } catch (e) {
    message.error(e.message)
  }
}

async function createGameSession() {
  creating.value = true
  try {
    const r = await createReplayGameSession(replayId)
    message.success(`已新建对局记录 #${r.game_session_id}`)
    showLink.value = false
    await loadSession()
  } catch (e) {
    message.error(e.message)
  } finally {
    creating.value = false
  }
}

onMounted(() => {
  loadSession()
  window.addEventListener('keydown', onKeydown)
  document.addEventListener('fullscreenchange', onFullscreenChange)
})

onBeforeUnmount(() => {
  clearTimer()
  window.removeEventListener('keydown', onKeydown)
  document.removeEventListener('fullscreenchange', onFullscreenChange)
})
</script>

<template>
  <div class="detail-page">
    <input
      ref="sessionImageInput"
      type="file"
      accept="image/png,image/jpeg,image/webp"
      style="display: none"
      @change="onSessionImageChosen"
    />
    <div class="detail-head">
      <div class="head-line">
        <n-button quaternary size="small" @click="router.push('/replays')">← 返回</n-button>
        <span class="head-title">{{ session?.match_name || '对局回放' }}</span>
        <n-tag v-if="session" size="tiny" :bordered="false" class="mono">{{ session.session_key }}</n-tag>
        <n-tag v-if="session" size="tiny" :bordered="false">{{ session.round_count }} 局</n-tag>
        <n-tag v-if="session?.game_session_id" size="tiny" type="success" :bordered="false">
          对局记录 #{{ session.game_session_id }}
        </n-tag>
        <n-tag v-else size="tiny" type="warning" :bordered="false">未关联对局记录</n-tag>
        <n-button size="tiny" secondary @click="openLink">🔗 关联对局</n-button>
        <n-button
          v-if="session && !session.game_session_id"
          size="tiny"
          type="success"
          secondary
          :loading="creating"
          @click="createGameSession"
        >🆕 新建对局</n-button>
        <n-button
          v-if="session?.game_session_id"
          size="tiny"
          secondary
          :loading="uploadingImage"
          @click="pickSessionImage"
        >🖼️ 上传/更换截图</n-button>
        <span v-if="session" class="muted head-time">{{ formatDateTime(session.match_start_time) }}</span>
      </div>

      <div class="toolbar">
        <div class="toolbar-group">
          <span class="toolbar-label">单局</span>
          <n-select
            v-model:value="selectedRoundId"
            :options="roundOptions"
            size="small"
            filterable
            style="width: 190px"
            @update:value="selectRound"
          />
          <n-button size="small" secondary :disabled="!canPrevRound" @click="prevRound">上一局</n-button>
          <n-button size="small" secondary :disabled="!canNextRound" @click="nextRound">下一局</n-button>
        </div>

        <div class="toolbar-group">
          <span class="toolbar-label">视角</span>
          <n-select v-model:value="viewSeat" :options="viewSeatOptions" size="small" style="width: 104px" />
          <n-switch v-model:value="showAllHands" size="small">
            <template #checked>明牌</template>
            <template #unchecked>暗牌</template>
          </n-switch>
        </div>

        <div class="toolbar-group">
          <span class="toolbar-label">出牌间隔</span>
          <n-select v-model:value="intervalChoice" :options="intervalOptions" size="small" style="width: 96px" />
          <n-input-number
            v-if="intervalChoice === 'custom'"
            v-model:value="customInterval"
            size="small"
            :min="0.2"
            :max="10"
            :step="0.1"
            style="width: 104px"
          />
          <span v-if="intervalChoice === 'custom'" class="toolbar-label">秒</span>
        </div>

        <n-button size="small" secondary @click="toggleFullscreen">
          {{ isFullscreen ? '退出全屏' : '全屏' }}
        </n-button>
      </div>
    </div>

    <div ref="replayStage" class="replay-stage">
      <div v-if="loading" class="stage-placeholder">
        <n-spin size="large" />
      </div>
      <div v-else-if="roundData && playback && state" class="stage-inner">
        <div class="stage-top">
          <span class="round-title">第 {{ (currentMeta?.round_index ?? 0) + 1 }} 局</span>
          <n-tag size="tiny" :bordered="false">roundId {{ roundData.roundId }}</n-tag>
          <span class="muted">{{ formatTime(roundData.time) }}</span>
          <span class="muted">底分 {{ roundData.scorebase ?? '-' }}</span>
          <span class="muted">地主 {{ landlordName }}</span>
          <n-tag size="tiny" :type="currentRoundScore >= 0 ? 'success' : 'error'" :bordered="false">
            本局 {{ signed(currentRoundScore) }}
          </n-tag>
          <span class="muted stage-step">{{ currentStepText }}</span>
        </div>

        <div class="stage-body">
          <ReplayTable
            :round="roundData"
            :playback="playback"
            :state="state"
            :show-all-hands="showAllHands"
            :step-index="stepIndex"
            :view-seat="viewSeat"
          />
          <div v-if="roundLoading" class="stage-loading">
            <n-spin />
          </div>
        </div>

        <div class="controls">
          <div class="control-buttons">
            <n-button size="small" secondary @click="firstStep">⏮</n-button>
            <n-button size="small" secondary @click="prevStep">◀ 上一步</n-button>
            <n-button size="small" type="primary" @click="togglePlay">
              {{ playing ? '⏸ 暂停' : '▶ 播放' }}
            </n-button>
            <n-button size="small" secondary @click="nextStep">下一步 ▶</n-button>
            <n-button size="small" secondary @click="lastStep">⏭</n-button>
          </div>
          <div class="control-progress">
            <n-slider
              v-model:value="stepIndex"
              :min="0"
              :max="totalSteps - 1"
              :step="1"
              :tooltip="false"
              class="progress-slider"
              @update:value="stopPlay"
            />
            <span class="progress-text">{{ progressLabel() }}</span>
          </div>
        </div>
      </div>
      <n-empty v-else description="暂无可播放的单局" class="stage-placeholder" />
    </div>

    <!-- 关联对局记录 -->
    <n-modal v-model:show="showLink" preset="card" title="关联对局记录" style="max-width: 760px">
      <n-alert v-if="session?.game_session_id" type="success" style="margin-bottom: 12px">
        当前关联：对局记录 #{{ session.game_session_id }}
        <n-button size="tiny" quaternary type="warning" @click="clearLink">取消关联</n-button>
      </n-alert>
      <n-text depth="3">按三家得分完全一致 + 时间接近排序，点击「关联」即可。</n-text>
      <n-spin :show="candidatesLoading">
        <n-empty v-if="!candidatesLoading && !candidates.length" description="没有找到得分一致的对局记录" style="margin: 20px 0" />
        <div class="candidate-list">
          <div v-for="c in candidates" :key="c.game_session_id" class="candidate-row">
            <div>
              <div class="candidate-title">
                <b>#{{ c.game_session_id }}</b>
                <span>{{ c.game_date }} {{ c.game_time }}</span>
                <n-tag v-if="c.delta_minutes != null" size="tiny" :bordered="false">
                  时间差 {{ c.delta_minutes }} 分钟
                </n-tag>
              </div>
              <div class="candidate-scores">
                <span v-for="b in c.bills" :key="b.id">
                  {{ b.player_name }}
                  <b :class="Number(b.win_points) >= 0 ? 'pos' : 'neg'">{{ signed(b.win_points) }}</b>
                </span>
              </div>
            </div>
            <n-button size="small" type="primary" :loading="linking" @click="chooseCandidate(c)">关联</n-button>
          </div>
        </div>
      </n-spin>
      <n-space
        v-if="session && !session.game_session_id"
        justify="space-between"
        align="center"
        style="margin-top: 12px"
      >
        <n-text depth="3" style="font-size: 12px">
          没有合适的已有对局时，可用本场回放玩家得分新建一条对局记录。
        </n-text>
        <n-button size="small" type="success" :loading="creating" @click="createGameSession">
          🆕 新建对局
        </n-button>
      </n-space>
    </n-modal>
  </div>
</template>

<style scoped>
.detail-page {
  height: calc(100vh - 118px);
  min-height: 560px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.detail-head {
  flex: 0 0 auto;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.head-line,
.toolbar {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.head-title {
  font-size: 17px;
  font-weight: 800;
}
.head-time {
  margin-left: auto;
}
.toolbar-group {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.toolbar-label {
  font-size: 12px;
  color: #909399;
}
.muted {
  color: #909399;
  font-size: 12px;
}
.replay-stage {
  position: relative;
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  background: #0b1f13;
  border-radius: 16px;
  overflow: hidden;
}
.replay-stage:fullscreen {
  box-sizing: border-box;
  width: 100vw;
  height: 100vh;
  padding: 12px;
  border-radius: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.stage-inner {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 8px;
}
.stage-top {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  color: #d9f0de;
  padding: 2px 4px;
}
.stage-step {
  margin-left: auto;
}
.stage-body {
  flex: 1;
  min-height: 0;
  position: relative;
  display: flex;
}
.stage-body > :first-child {
  flex: 1;
  min-height: 0;
}
.stage-loading {
  position: absolute;
  inset: 0;
  z-index: 5;
  display: flex;
  align-items: center;
  justify-content: center;
  background: rgba(0, 0, 0, 0.25);
}
.stage-placeholder {
  flex: 1;
  min-height: 260px;
  display: flex;
  align-items: center;
  justify-content: center;
}
.round-title {
  font-size: 16px;
  font-weight: 800;
  color: #eaf6ec;
}
.controls {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  padding: 2px 4px;
}
.control-buttons {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.control-progress {
  flex: 1;
  min-width: 220px;
  display: flex;
  align-items: center;
  gap: 10px;
}
.progress-slider {
  flex: 1;
  min-width: 120px;
}
.progress-text {
  color: #a7d8b5;
  font-size: 12px;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.candidate-list {
  margin-top: 10px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.candidate-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  border: 1px solid rgba(128, 128, 128, 0.16);
  border-radius: 10px;
  padding: 10px 12px;
}
.candidate-title {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  font-size: 13px;
}
.candidate-scores {
  display: flex;
  gap: 14px;
  flex-wrap: wrap;
  margin-top: 4px;
  font-size: 13px;
}
.pos {
  color: #18a058;
}
.neg {
  color: #d03050;
}

@media (max-width: 768px) {
  .detail-page {
    height: calc(100vh - 52px - 44px - env(safe-area-inset-top, 0px) - env(safe-area-inset-bottom, 0px));
    min-height: 480px;
  }
  .head-title {
    font-size: 15px;
  }
  .head-time {
    margin-left: 0;
  }
  .toolbar {
    gap: 6px;
  }
  .toolbar :deep(.n-select) {
    width: auto !important;
    min-width: 92px;
  }
  .stage-inner {
    padding: 4px;
  }
  .stage-top {
    gap: 6px;
    font-size: 12px;
  }
  .stage-step {
    width: 100%;
    margin-left: 0;
  }
  .controls {
    gap: 6px;
  }
  .control-progress {
    min-width: 100%;
  }
  .replay-stage:fullscreen {
    padding: 6px;
  }
}
</style>
