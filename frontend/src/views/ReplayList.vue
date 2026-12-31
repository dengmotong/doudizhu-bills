<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useMessage } from 'naive-ui'
import {
  createAllUnlinkedReplayGameSessions,
  createReplayGameSession,
  deleteReplaySession,
  fetchReplayCandidates,
  fetchReplaySessions,
  fetchReplaySummary,
  linkReplaySession,
  rematchReplays,
  unlinkReplaySession,
  uploadReplayBundle,
} from '@/api'
import { formatDateTime, signed } from '@/utils/replay'
import { useIsMobile } from '@/composables/useIsMobile'

const router = useRouter()
const message = useMessage()
const { isMobile } = useIsMobile()

const loading = ref(true)
const sessions = ref([])
const summary = ref({ sessions: 0, rounds: 0, linked: 0, unlinked: 0 })
const total = ref(0)
const filter = reactive({ linked: 'all', q: '' })

const linkedOptions = [
  { label: '全部', value: 'all' },
  { label: '已关联对局', value: 'linked' },
  { label: '未关联', value: 'unlinked' },
]

const filteredEmpty = computed(() => !loading.value && !sessions.value.length)

async function refresh() {
  loading.value = true
  try {
    const [list, sum] = await Promise.all([
      fetchReplaySessions({ linked: filter.linked, q: filter.q.trim() }),
      fetchReplaySummary(),
    ])
    sessions.value = list.items || []
    total.value = list.total || 0
    summary.value = sum
  } catch (e) {
    message.error(e.message)
  } finally {
    loading.value = false
  }
}

function openDetail(session) {
  router.push(`/replays/${session.id}`)
}

// ---- 上传 ----
const showUpload = ref(false)
const uploadFile = ref(null)
const uploadFileName = ref('')
const uploadAutoLink = ref(true)
const uploadUnmatchedAction = ref('skip')
const uploading = ref(false)
const uploadError = ref('')
const uploadResult = ref(null)

function openUpload() {
  uploadFile.value = null
  uploadFileName.value = ''
  uploadError.value = ''
  uploadResult.value = null
  uploadAutoLink.value = true
  uploadUnmatchedAction.value = 'skip'
  showUpload.value = true
}

function onUploadChange({ file }) {
  uploadFile.value = file?.file || null
  uploadFileName.value = file?.name || ''
  uploadError.value = ''
  uploadResult.value = null
}

function onUploadRemove() {
  uploadFile.value = null
  uploadFileName.value = ''
}

async function doUpload() {
  if (!uploadFile.value) {
    uploadError.value = '请先选择 .zip / .json / .json.gz 数据包'
    return
  }
  uploading.value = true
  uploadError.value = ''
  uploadResult.value = null
  try {
    const r = await uploadReplayBundle(
      uploadFile.value,
      uploadAutoLink.value,
      null,
      uploadUnmatchedAction.value,
    )
    uploadResult.value = r
    message.success(`上传完成：${r.sessions_total} 场 / ${r.rounds_created + r.rounds_updated} 局`)
    await refresh()
  } catch (e) {
    uploadError.value = e.message
  } finally {
    uploading.value = false
  }
}

// ---- 关联对局记录 ----
const showLink = ref(false)
const linkTarget = ref(null)
const candidates = ref([])
const candidatesLoading = ref(false)
const linking = ref(false)

async function openLink(session) {
  linkTarget.value = session
  showLink.value = true
  candidatesLoading.value = true
  candidates.value = []
  try {
    const r = await fetchReplayCandidates(session.id)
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
    await linkReplaySession(linkTarget.value.id, item.game_session_id)
    message.success(`已关联对局 #${item.game_session_id}`)
    showLink.value = false
    await refresh()
  } catch (e) {
    message.error(e.message)
  } finally {
    linking.value = false
  }
}

async function clearLink(session) {
  try {
    await unlinkReplaySession(session.id)
    message.success('已取消关联')
    showLink.value = false
    await refresh()
  } catch (e) {
    message.error(e.message)
  }
}

// ---- 用回放新建账单对局 ----
const creatingSession = ref(null)

async function createGameSession(session) {
  creatingSession.value = session.id
  try {
    const r = await createReplayGameSession(session.id)
    message.success(`已新建对局 #${r.game_session_id}`)
    await refresh()
  } catch (e) {
    message.error(e.message)
  } finally {
    creatingSession.value = null
  }
}

async function removeSession(session) {
  try {
    await deleteReplaySession(session.id)
    message.success('已删除回放数据')
    await refresh()
  } catch (e) {
    message.error(e.message)
  }
}

async function doRematch() {
  try {
    const r = await rematchReplays()
    message.success(`自动关联完成：新匹配 ${r.matched} 场`)
    await refresh()
  } catch (e) {
    message.error(e.message)
  }
}

const creatingAll = ref(false)

async function createAllUnlinked() {
  creatingAll.value = true
  try {
    const r = await createAllUnlinkedReplayGameSessions()
    const msg = `已处理 ${r.total} 场：自动关联 ${r.linked} 场，新建对局 ${r.created} 场`
    if (r.failed) message.warning(`${msg}，失败 ${r.failed} 场`)
    else message.success(msg)
    await refresh()
  } catch (e) {
    message.error(e.message)
  } finally {
    creatingAll.value = false
  }
}

onMounted(refresh)
</script>

<template>
  <div>
    <div class="page-title">
      <n-h2 style="margin: 0">🃏 对局回放</n-h2>
      <n-tag round type="info" size="small">{{ summary.sessions }} 场</n-tag>
      <n-tag round type="default" size="small">{{ summary.rounds }} 局</n-tag>
      <n-tag round type="success" size="small">已关联 {{ summary.linked }}</n-tag>
      <n-tag round type="warning" size="small">未关联 {{ summary.unlinked }}</n-tag>
    </div>
    <n-p style="color: #909399; margin-top: 4px">
      上传从 JJ 斗地主抓取的逐局回放数据，按「场次编号 + roundId」存储；可自动或手动关联到已有对局记录。
    </n-p>

    <n-card :bordered="true" size="small" style="margin-top: 16px">
      <div class="toolbar" :class="{ 'toolbar--mobile': isMobile }">
        <n-select
          v-model:value="filter.linked"
          :options="linkedOptions"
          style="width: 150px"
          @update:value="refresh"
        />
        <n-input
          v-model:value="filter.q"
          placeholder="搜索场次编号 / 玩家 / 场次名"
          clearable
          style="max-width: 320px"
          @keyup.enter="refresh"
          @clear="refresh"
        />
        <n-button secondary @click="refresh">刷新</n-button>
        <n-button type="primary" @click="openUpload">⬆️ 上传回放数据</n-button>
        <n-button secondary type="info" @click="doRematch">🔗 自动关联</n-button>
        <n-popconfirm @positive-click="createAllUnlinked">
          <template #trigger>
            <n-button
              secondary
              type="success"
              :loading="creatingAll"
              :disabled="summary.unlinked === 0"
            >🔗 一键关联并新建</n-button>
          </template>
          对所有未关联回放先尝试自动关联已有对局，关联不上的再按回放玩家得分与
          地主/农民统计新建对局，确定吗？
        </n-popconfirm>
      </div>
      <n-text depth="3">共 {{ total }} 场；数据单位是「局」，一场好友房通常 30 局。</n-text>
    </n-card>

    <n-spin :show="loading">
      <n-empty v-if="filteredEmpty" description="暂无回放数据，请先上传数据包" style="margin-top: 60px" />

      <n-card
        v-for="s in sessions"
        :key="s.id"
        size="small"
        :bordered="true"
        class="replay-card"
        style="margin-top: 14px"
      >
        <template #header>
          <div class="card-head">
            <div class="card-title">
              <span class="mono session-key">{{ s.session_key }}</span>
              <n-tag size="tiny" :bordered="false">{{ s.round_count }} 局</n-tag>
              <n-tag v-if="s.match_name" size="tiny" :bordered="false">{{ s.match_name }}</n-tag>
            </div>
            <div class="card-actions">
              <n-button size="small" type="primary" secondary @click="openDetail(s)">▶ 回放</n-button>
              <n-button size="small" secondary @click="openLink(s)">🔗 关联对局</n-button>
              <n-popconfirm v-if="!s.game_session_id" @positive-click="createGameSession(s)">
                <template #trigger>
                  <n-button
                    size="small"
                    type="success"
                    secondary
                    :loading="creatingSession === s.id"
                  >🆕 新建对局</n-button>
                </template>
                将按本场玩家得分新建一条对局记录并自动关联，确定吗？
              </n-popconfirm>
              <n-popconfirm @positive-click="removeSession(s)">
                <template #trigger>
                  <n-button size="tiny" quaternary type="error">删除</n-button>
                </template>
                删除后该场所有单局回放都会移除，确定吗？
              </n-popconfirm>
            </div>
          </div>
        </template>

        <div class="meta-line">
          <span class="meta-item">开始：{{ formatDateTime(s.match_start_time) }}</span>
          <span class="meta-item" v-if="s.game_session_id">
            对局：
            <n-tag size="tiny" type="success" :bordered="false">
              #{{ s.game_session_id }} · {{ s.game_session_date }} {{ s.game_session_time }}
            </n-tag>
          </span>
          <n-tag v-else size="tiny" type="warning" :bordered="false">未关联对局</n-tag>
        </div>

        <div class="players-line">
          <div v-for="p in s.players" :key="p.user_id || p.nickname" class="player-chip">
            <span class="player-name">{{ p.nickname }}</span>
            <span class="player-score" :class="Number(p.total_match_score) >= 0 ? 'pos' : 'neg'">
              {{ signed(p.total_match_score) }}
            </span>
          </div>
        </div>
      </n-card>
    </n-spin>

    <!-- 上传弹窗 -->
    <n-modal v-model:show="showUpload" preset="card" title="上传回放数据包" style="max-width: 560px">
      <n-upload
        :default-upload="false"
        :max="1"
        accept=".json,.gz,.zip"
        @change="onUploadChange"
        @remove="onUploadRemove"
      >
        <n-upload-dragger>
          <div style="padding: 18px 8px">
            <div style="font-size: 34px">📦</div>
            <n-p style="margin: 8px 0 0">点击或拖拽文件到这里</n-p>
            <n-text depth="3" style="font-size: 12px">
              支持 .zip（manifest + rounds）、.json、.json.gz；单次最大 80MB
            </n-text>
          </div>
        </n-upload-dragger>
      </n-upload>

      <n-checkbox v-model:checked="uploadAutoLink" style="margin-top: 14px">
        上传后自动关联「已上传得分」的对局记录
      </n-checkbox>
      <div v-if="uploadAutoLink" style="margin-top: 10px; padding-left: 24px">
        <n-text depth="3" style="font-size: 12px; display: block; margin-bottom: 6px">
          自动关联失败时：
        </n-text>
        <n-radio-group v-model:value="uploadUnmatchedAction" size="small">
          <n-radio-button value="skip">暂不关联</n-radio-button>
          <n-radio-button value="create">自动新建对局</n-radio-button>
        </n-radio-group>
        <n-text depth="3" style="font-size: 12px; display: block; margin-top: 6px">
          自动新建会用本场玩家得分创建账单对局并关联；暂不关联可稍后在列表中手动关联或新建。
        </n-text>
      </div>

      <n-alert v-if="uploadError" type="error" style="margin-top: 12px" :title="uploadError" />
      <n-alert v-if="uploadResult" type="success" style="margin-top: 12px" title="上传完成">
        场次 {{ uploadResult.sessions_total }}（新增 {{ uploadResult.sessions_created }} / 更新
        {{ uploadResult.sessions_updated }}）；单局新增 {{ uploadResult.rounds_created }} / 更新
        {{ uploadResult.rounds_updated }}；已关联 {{ uploadResult.linked }}，未关联
        {{ uploadResult.unlinked }}；自动新建对局 {{ uploadResult.created_game_sessions ?? 0 }} 场。
        <template v-if="uploadResult.create_failed">
          其中 {{ uploadResult.create_failed }} 场自动新建失败，已暂不关联。
        </template>
      </n-alert>

      <template #footer>
        <div style="display: flex; justify-content: flex-end; gap: 8px">
          <n-button @click="showUpload = false">关闭</n-button>
          <n-button type="primary" :loading="uploading" @click="doUpload">开始上传</n-button>
        </div>
      </template>
    </n-modal>

    <!-- 关联对局记录弹窗 -->
    <n-modal v-model:show="showLink" preset="card" title="关联对局记录" style="max-width: 760px">
      <template v-if="linkTarget">
        <n-alert v-if="linkTarget.game_session_id" type="success" :show-icon="true" style="margin-bottom: 12px">
          当前已关联对局 #{{ linkTarget.game_session_id }}（{{ linkTarget.game_session_date }}
          {{ linkTarget.game_session_time }}）
          <n-button size="tiny" quaternary type="warning" @click="clearLink(linkTarget)">取消关联</n-button>
        </n-alert>
        <n-text depth="3">
          下列对局记录按「三家得分完全一致 + 时间接近」排序。点击「关联」即可把本场回放挂到该对局。
        </n-text>
        <n-spin :show="candidatesLoading">
          <n-empty v-if="!candidatesLoading && !candidates.length" description="没有找到得分一致的对局记录" style="margin: 20px 0" />
          <div class="candidate-list">
            <div v-for="c in candidates" :key="c.game_session_id" class="candidate-row">
              <div class="candidate-main">
                <div class="candidate-title">
                  <b>#{{ c.game_session_id }}</b>
                  <span>{{ c.game_date }}</span>
                  <span>{{ c.game_time }}</span>
                  <n-tag v-if="c.delta_minutes != null" size="tiny" :bordered="false">
                    时间差 {{ c.delta_minutes }} 分钟
                  </n-tag>
                </div>
                <div class="candidate-scores">
                  <span v-for="b in c.bills" :key="b.id" class="candidate-score">
                    {{ b.player_name }}
                    <b :class="Number(b.win_points) >= 0 ? 'pos' : 'neg'">{{ signed(b.win_points) }}</b>
                  </span>
                </div>
              </div>
              <n-button size="small" type="primary" :loading="linking" @click="chooseCandidate(c)">关联</n-button>
            </div>
          </div>
        </n-spin>
      </template>
    </n-modal>
  </div>
</template>

<style scoped>
.toolbar {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 10px;
}
.toolbar--mobile {
  align-items: stretch;
}
.toolbar--mobile :deep(.n-select),
.toolbar--mobile :deep(.n-input) {
  width: 100% !important;
  max-width: none !important;
}
.replay-card {
  border-radius: 12px;
}
.card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}
.card-title {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.session-key {
  font-weight: 800;
  font-size: 15px;
}
.card-actions {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.meta-line {
  display: flex;
  align-items: center;
  gap: 14px;
  flex-wrap: wrap;
  color: #909399;
  font-size: 13px;
}
.players-line {
  display: flex;
  align-items: center;
  gap: 14px;
  flex-wrap: wrap;
  margin-top: 8px;
}
.player-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  background: rgba(128, 128, 128, 0.08);
  border-radius: 999px;
  padding: 4px 12px;
}
.player-name {
  font-weight: 600;
}
.player-score {
  font-weight: 800;
  font-variant-numeric: tabular-nums;
}
.pos {
  color: #18a058;
}
.neg {
  color: #d03050;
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
.candidate-main {
  min-width: 0;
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
.candidate-score b {
  margin-left: 3px;
  font-variant-numeric: tabular-nums;
}
</style>
