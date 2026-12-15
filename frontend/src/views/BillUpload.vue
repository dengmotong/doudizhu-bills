<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { useMessage } from 'naive-ui'
import { fetchPlayers, fetchServerConfig, imageUrl, recognize, saveSessionBatch } from '@/api'
import { useIsMobile } from '@/composables/useIsMobile'
import { normalizeDate, todayStr } from '@/utils/date'

const { isMobile } = useIsMobile()

const message = useMessage()

// 浏览器覆盖项（只有用户点击「保存配置」后才会写入并生效）
const CONFIG_KEY = 'dzz-llm-override'

// 服务端生效的配置（来自环境变量 / .env，Key 已打码）
const serverConfig = ref(null)

// 表单草稿：用户正在编辑的内容，未保存时不参与识别
const config = reactive({ api_key: '', base_url: '', model: '' })

/** 浏览器覆盖项：null 表示该字段听从服务端配置 */
const overrides = reactive({ api_key: null, base_url: null, model: null })

const hasOverride = computed(() => Object.values(overrides).some((v) => v !== null))

/** 实际会用于识别的配置（服务端值 ← 浏览器覆盖） */
const effective = computed(() => ({
  api_key: overrides.api_key || '',
  base_url: overrides.base_url || serverConfig.value?.base_url?.value || '',
  model: overrides.model || serverConfig.value?.model?.value || '',
}))

/** 当前生效的 Base URL / 模型（用于表单占位提示） */
const effectiveBaseUrl = computed(() => effective.value.base_url)
const effectiveModel = computed(() => effective.value.model)
const hasApiKey = computed(() => Boolean(overrides.api_key) || Boolean(serverConfig.value?.api_key?.set))

/** 表单是否与已保存状态一致；不一致时才允许保存 */
const configDirty = computed(() => {
  const d = (v) => (v ?? '').trim()
  return (
    d(config.api_key) !== d(overrides.api_key) ||
    d(config.base_url) !== d(overrides.base_url) ||
    d(config.model) !== d(overrides.model)
  )
})

async function loadServerConfig() {
  try {
    serverConfig.value = await fetchServerConfig()
  } catch {
    serverConfig.value = null
  }
}

function loadConfig() {
  try {
    const saved = JSON.parse(localStorage.getItem(CONFIG_KEY) || '{}')
    for (const k of ['api_key', 'base_url', 'model']) {
      if (typeof saved[k] === 'string') overrides[k] = saved[k]
    }
  } catch {
    /* ignore */
  }
  // 草稿初始值 = 已保存的覆盖项（服务端值只作为占位提示，不写进输入框）
  syncConfigToOverrides()
}

/** 让表单内容与已保存的覆盖项保持一致（未覆盖时显示为空，表示走服务端） */
/**
 * 真正提交给后端的配置：**只含浏览器覆盖项**。
 * 未覆盖的字段不提交，后端始终以自己的环境变量 / .env 为准，
 * 避免页面加载时的快照过期后把服务端新配置顶掉。
 */
const submitConfig = computed(() => ({
  api_key: overrides.api_key || '',
  base_url: overrides.base_url || '',
  model: overrides.model || '',
}))

function syncConfigToOverrides() {
  for (const k of ['api_key', 'base_url', 'model']) config[k] = overrides[k] || ''
}

/** 保存浏览器覆盖项 —— 保存后才生效 */
function saveConfigNow() {
  const clean = (v) => (v || '').trim()
  for (const k of ['api_key', 'base_url', 'model']) {
    const v = clean(config[k])
    overrides[k] = v || null
  }
  try {
    const stored = {}
    for (const k of ['api_key', 'base_url', 'model']) {
      if (overrides[k] !== null) stored[k] = overrides[k]
    }
    if (Object.keys(stored).length) localStorage.setItem(CONFIG_KEY, JSON.stringify(stored))
    else localStorage.removeItem(CONFIG_KEY)
  } catch {
    /* ignore */
  }
  syncConfigToOverrides()
  message.success(hasOverride.value ? '已保存，浏览器配置已生效' : '已清空浏览器配置，改回服务端配置')
}

/** 放弃全部浏览器覆盖，改回服务端配置 */
function resetConfig() {
  for (const k of ['api_key', 'base_url', 'model']) overrides[k] = null
  try {
    localStorage.removeItem(CONFIG_KEY)
  } catch {
    /* ignore */
  }
  syncConfigToOverrides()
  message.success('已改回服务端配置')
}

const existingPlayers = ref([])
const rawFiles = ref([])
const items = ref([])
const recognizing = ref(false)
const saving = ref(false)
const previewIndex = ref(null)
const previewZoom = ref(false)
const previewTarget = computed(() => (previewIndex.value === null ? null : items.value[previewIndex.value] || null))

function openPreview(item) {
  previewIndex.value = items.value.indexOf(item)
  previewZoom.value = false
}

function movePreview(step) {
  if (previewIndex.value === null) return
  previewIndex.value = (previewIndex.value + step + items.value.length) % items.value.length
  previewZoom.value = false
}

function reconcile(newFiles) {
  const names = new Set(newFiles.map((f) => f.name))
  const kept = items.value.filter((i) => names.has(i.name))
  const keptNames = new Set(kept.map((i) => i.name))
  const added = newFiles
    .filter((f) => !keptNames.has(f.name))
    .map((f) => ({
      name: f.name,
      file: f,
      // 预先生成预览地址，避免模板里反复 createObjectURL 造成内存泄漏
      url: URL.createObjectURL(f),
      status: 'pending',
      result: null,
      fn_date: null,
      fn_time: '',
      error: '',
      players: [],
    }))
  // 释放被移除文件的预览地址
  items.value
    .filter((i) => !names.has(i.name))
    .forEach((i) => {
      if (i.url) URL.revokeObjectURL(i.url)
    })
  items.value = [...kept, ...added]
  rawFiles.value = newFiles
}

function handleUpload({ fileList }) {
  const files = fileList.map((i) => i.file).filter(Boolean)
  reconcile(files)
}

function removeItem(item) {
  const idx = items.value.indexOf(item)
  if (idx < 0) return
  if (item.url) URL.revokeObjectURL(item.url)
  items.value.splice(idx, 1)
  rawFiles.value = rawFiles.value.filter((f) => f.name !== item.name)
  if (previewIndex.value !== null) {
    if (!items.value.length) previewIndex.value = null
    else if (idx < previewIndex.value) previewIndex.value -= 1
    else if (idx === previewIndex.value) previewIndex.value = Math.min(idx, items.value.length - 1)
  }
  message.success('已移除该截图')
}

function pendingItems() {
  return items.value.filter((i) => i.status === 'pending')
}

async function startRecognize() {
  const pending = pendingItems()
  if (!pending.length) return message.info('没有待识别的截图')
  if (!hasApiKey.value) {
    // 服务端没配、浏览器也没覆盖时，先提示而不是发一次注定失败的请求
    return message.error('未配置 API Key：请在「API 配置」中填写并保存，或让服务端设置环境变量 OPENAI_API_KEY')
  }
  if (configDirty.value && !hasOverride.value) {
    return message.warning('配置已修改但尚未保存，请先点击「保存配置」后再识别')
  }
  recognizing.value = true
  try {
    // 先标记状态
    pending.forEach((i) => (i.status = 'recognizing'))
    const fs = pending.map((i) => i.file)
    // 只提交浏览器覆盖项；未覆盖的字段由后端使用环境变量 / .env
    const res = await recognize(fs, submitConfig.value)
    const byName = {}
    res.results.forEach((r) => (byName[r.file_name] = r))
    for (const item of pending) {
      const r = byName[item.name]
      if (!r) {
        item.status = 'error'
        item.error = '未返回结果'
        continue
      }
      if (r.status === 'done') {
        item.status = 'done'
        item.result = r.result
        item.fn_date = r.fn_date
        // 后端已综合文件名与 AI 识别结果给出 game_date；优先使用它。
        item.game_date =
          normalizeDate(r.game_date) ||
          normalizeDate(r.fn_date) ||
          normalizeDate(r.result?.game_date) ||
          null
        item.game_time = r.result?.game_time || r.fn_time || ''
        // 初始化可编辑 players（胜负盘数由本地按「盘数 × 胜率」推导，不可直接编辑）
        item.players = (r.result.players || []).map((p) => ({
          name: p.name,
          win_points: p.win_points ?? 0,
          landlord_count: p.landlord_count ?? 0,
          landlord_rate: p.landlord_rate ?? 0,
          landlord_win: p.landlord_win ?? 0,
          farmer_count: p.farmer_count ?? 0,
          farmer_rate: p.farmer_rate ?? 0,
          farmer_win: p.farmer_win ?? 0,
          remark: '',
        }))
        syncWins(item)
      } else {
        item.status = 'error'
        item.error = r.error || '识别失败'
      }
    }
    message.success('识别完成')
  } catch (e) {
    message.error(`识别失败：${e.message}`)
    pending.forEach((i) => (i.status = 'pending'))
  } finally {
    recognizing.value = false
  }
}

function totalOf(item) {
  return item.players.reduce((s, p) => s + (Number(p.win_points) || 0), 0)
}

/** 按「盘数 × 胜率」推导胜负盘数，夹在 [0, 盘数] 之间。 */
function deriveWin(count, rate) {
  const c = Math.max(0, Math.round(Number(count) || 0))
  const r = Math.min(100, Math.max(0, Number(rate) || 0))
  return Math.min(c, Math.round((c * r) / 100))
}

function syncWins(item) {
  for (const p of item.players) {
    p.landlord_win = deriveWin(p.landlord_count, p.landlord_rate)
    p.farmer_win = deriveWin(p.farmer_count, p.farmer_rate)
  }
}

/** 玩家昵称自动补全选项（排除自己当前的值） */
function nameOptions(current) {
  return existingPlayers.value
    .map((e) => ({ value: e.name, label: e.name }))
    .filter((o) => o.value !== current)
}

/**
 * 校验一局的玩家昵称。
 *
 * 后端 merge_duplicate_players() 会把同名列合并累加、并静默丢弃空名字的行，
 * 所以这里必须提前拦下，避免用户重名后「分数被悄悄合并」或「整行丢失」。
 */
function nameIssues(item) {
  const issues = []
  const blank = item.players.filter((p) => !String(p.name || '').trim()).length
  if (blank) issues.push(`有 ${blank} 名玩家昵称为空`)

  const seen = new Map()
  for (const p of item.players) {
    const n = String(p.name || '').trim()
    if (!n) continue
    seen.set(n, (seen.get(n) || 0) + 1)
  }
  const dup = [...seen.entries()].filter(([, c]) => c > 1).map(([n]) => n)
  if (dup.length) issues.push(`昵称重复：${dup.join('、')}（会被合并成同一个人）`)
  return issues
}

/** 新增一名玩家（识别漏人时补齐） */
function addPlayer(item) {
  item.players.push({
    name: '',
    win_points: 0,
    landlord_count: 0,
    landlord_rate: 0,
    landlord_win: 0,
    farmer_count: 0,
    farmer_rate: 0,
    farmer_win: 0,
    remark: '',
  })
}

/** 移除一名玩家 */
function removePlayer(item, index) {
  item.players.splice(index, 1)
}

/** 汇总整局的盘数与胜盘，用于面板说明。 */
function sessionSummary(item) {
  const acc = { landlord_count: 0, landlord_win: 0, farmer_count: 0, farmer_win: 0 }
  for (const p of item.players) {
    acc.landlord_count += Number(p.landlord_count) || 0
    acc.landlord_win += Number(p.landlord_win) || 0
    acc.farmer_count += Number(p.farmer_count) || 0
    acc.farmer_win += Number(p.farmer_win) || 0
  }
  return acc
}

function buildPayload(item) {
  syncWins(item)
  return {
    file_name: item.name,
    game_date: normalizeDate(item.game_date || item.fn_date) || todayStr(),
    game_time: item.game_time || item.fn_time || '',
    raw_text: JSON.stringify(item.result || {}),
    players: item.players.map((p) => ({
      name: p.name,
      win_points: Number(p.win_points) || 0,
      landlord_count: Number(p.landlord_count) || 0,
      landlord_rate: Number(p.landlord_rate) || 0,
      landlord_win: Number(p.landlord_win) || 0,
      farmer_count: Number(p.farmer_count) || 0,
      farmer_rate: Number(p.farmer_rate) || 0,
      farmer_win: Number(p.farmer_win) || 0,
      remark: p.remark || '',
    })),
  }
}

async function saveOne(item) {
  const nameErr = nameIssues(item)
  if (nameErr.length) return message.error(`请先修正玩家昵称：${nameErr.join('；')}`)
  const total = totalOf(item)
  if (Math.abs(total) > 0.001) return message.error(`「${item.name}」总分必须为 0，当前 ${total.toFixed(1)} 分`)
  saving.value = true
  try {
    await saveSessionBatch([item.file], [buildPayload(item)])
    item.status = 'saved'
    message.success(`「${item.name}」已保存`)
  } catch (e) {
    message.error(`保存失败：${e.message}`)
  } finally {
    saving.value = false
  }
}

async function saveAll() {
  const done = items.value.filter((i) => i.status === 'done')
  if (!done.length) return message.info('没有待保存的识别结果')
  const badNames = done.find((i) => nameIssues(i).length)
  if (badNames) return message.error(`「${badNames.name}」玩家昵称有问题：${nameIssues(badNames).join('；')}`)
  const invalid = done.find((i) => Math.abs(totalOf(i)) > 0.001)
  if (invalid) return message.error(`「${invalid.name}」总分必须为 0，请先修正`)
  saving.value = true
  try {
    await saveSessionBatch(done.map((i) => i.file), done.map(buildPayload))
    done.forEach((i) => (i.status = 'saved'))
    message.success(`已保存 ${done.length} 条记录`)
  } catch (e) {
    message.error(`保存失败：${e.message}`)
  } finally {
    saving.value = false
  }
}

function previewUrl(item) {
  return item.url
}

const statusMap = {
  pending: { label: '待识别', type: 'default' },
  recognizing: { label: '识别中', type: 'warning' },
  done: { label: '待保存', type: 'info' },
  error: { label: '失败', type: 'error' },
  saved: { label: '已保存', type: 'success' },
}

onMounted(async () => {
  loadConfig()
  await loadServerConfig()
  existingPlayers.value = await fetchPlayers()
})
</script>

<template>
  <div>
    <div class="page-title">
      <n-h2 style="margin: 0">📤 对局上传</n-h2>
      <n-tag round type="info" size="small">AI 截图识别</n-tag>
    </div>
    <n-p style="color: #909399; margin-top: 4px">上传斗地主结算截图，AI 自动识别玩家输赢，编辑后保存。</n-p>

    <!-- API 配置 -->
    <n-collapse style="margin-top: 16px">
      <n-collapse-item title="🧠 API 配置（OpenAI 兼容 / Mimo）">
        <!-- 服务端生效配置（环境变量 / .env），Key 只显示打码提示 -->
        <n-alert :type="hasApiKey ? 'success' : 'warning'" :bordered="false" style="margin-bottom: 12px">
          <div class="cfg-status">
            <div>
              🖥️ <b>服务端配置</b>（环境变量 / .env）：
              <template v-if="!serverConfig">读取失败，将直接使用浏览器配置</template>
              <template v-else>
                API Key
                <b>{{ serverConfig.api_key.set ? `已配置 ${serverConfig.api_key.hint}` : '未配置' }}</b>
                · Base URL <b>{{ serverConfig.base_url.value }}</b>
                · 模型 <b>{{ serverConfig.model.value }}</b>
              </template>
            </div>
            <div v-if="hasOverride" style="margin-top: 4px">
              ✏️ <b>浏览器覆盖已启用</b>：
              <b>{{ overrides.api_key ? 'API Key 已覆盖' : 'API Key 用服务端' }}</b>
              · Base URL <b>{{ effectiveBaseUrl }}</b>
              · 模型 <b>{{ effectiveModel }}</b>
            </div>
          </div>
        </n-alert>

        <n-grid :cols="isMobile ? 1 : 3" :x-gap="12">
          <n-grid-item>
            <n-form-item label="API Key（留空则用服务端）" :show-feedback="false">
              <n-input
                v-model:value="config.api_key"
                type="password"
                show-password-on="click"
                :placeholder="serverConfig?.api_key?.set ? `已由服务端配置 ${serverConfig.api_key.hint}，填写则覆盖` : 'sk-...'"
              />
            </n-form-item>
          </n-grid-item>
          <n-grid-item>
            <n-form-item label="Base URL（留空则用服务端）" :show-feedback="false">
              <n-input v-model:value="config.base_url" :placeholder="effectiveBaseUrl || 'https://api.xiaomimimo.com/v1'" />
            </n-form-item>
          </n-grid-item>
          <n-grid-item>
            <n-form-item label="模型（留空则用服务端）" :show-feedback="false">
              <n-input v-model:value="config.model" :placeholder="effectiveModel || 'mimo-v2.5'" />
            </n-form-item>
          </n-grid-item>
        </n-grid>

        <n-space align="center" :size="10">
          <n-button size="small" type="primary" :disabled="!configDirty" @click="saveConfigNow">
            💾 保存配置
          </n-button>
          <n-button size="small" secondary :disabled="!hasOverride && !configDirty" @click="resetConfig">
            ↩️ 改回服务端配置
          </n-button>
          <n-text depth="3" style="font-size: 12px">
            只有点击「保存配置」后才会生效；保存内容仅存于本浏览器，不会改动服务端。
          </n-text>
        </n-space>
      </n-collapse-item>
    </n-collapse>

    <!-- 上传 -->
    <n-card :bordered="true" size="small" style="margin-top: 16px">
      <template #header><span style="font-weight: 700">🖼️ 上传结算截图</span></template>
      <n-upload
        :default-upload="false"
        accept="image/png,image/jpeg,image/webp"
        multiple
        :show-file-list="false"
        @change="handleUpload"
      >
        <n-upload-dragger>
          <div style="padding: 20px 0">
            <div style="font-size: 40px">📷</div>
            <n-p style="margin: 8px 0 0; font-weight: 600">点击或拖拽多张结算截图到此处</n-p>
            <n-p style="margin: 4px 0 0; color: #909399; font-size: 13px">支持 png / jpg / webp，可批量上传</n-p>
          </div>
        </n-upload-dragger>
      </n-upload>
    </n-card>

    <!-- 文件卡片 -->
    <div v-if="items.length" class="upload-cards">
      <n-card
        v-for="(item, idx) in items"
        :key="item.name"
        size="small"
        :bordered="true"
        class="upload-card"
        :style="{ borderColor: item.status === 'error' ? '#d03050' : undefined }"
      >
        <template #header>
          <div class="card-header">
            <span class="card-file">{{ item.name }}</span>
            <div class="card-header-right">
              <n-tag :type="statusMap[item.status].type" size="small" :bordered="false">{{ statusMap[item.status].label }}</n-tag>
              <n-button size="tiny" quaternary type="error" @click="removeItem(item)">删除</n-button>
            </div>
          </div>
        </template>

        <div class="card-body">
          <div class="card-img" @click="openPreview(item)">
            <img :src="previewUrl(item)" class="thumb" alt="结算截图缩略图" />
            <div class="thumb-hint">🔍 点击放大核对</div>
          </div>

          <div class="card-main">
            <!-- 错误 -->
            <n-alert v-if="item.status === 'error'" type="error" :bordered="false">
              识别失败：{{ item.error }}
              <template #action>
                <n-button size="tiny" @click="item.status = 'pending'">重试</n-button>
              </template>
            </n-alert>

            <!-- 识别中 -->
            <n-skeleton v-else-if="item.status === 'recognizing'" text :repeat="3" />

            <!-- 待识别 -->
            <n-empty v-else-if="item.status === 'pending'" description="等待识别" size="small" />

            <!-- 编辑区 -->
            <template v-else-if="item.status === 'done'">
              <n-grid :cols="isMobile ? 1 : 3" :x-gap="10">
                <n-grid-item>
                  <n-form-item label="游戏日期" :show-feedback="false" label-placement="top" style="margin-bottom: 10px">
                    <n-date-picker
                      v-model:value="item.game_date"
                      type="date"
                      value-format="yyyy-MM-dd"
                      clearable
                      style="width: 100%"
                    />
                  </n-form-item>
                </n-grid-item>
                <n-grid-item>
                  <n-form-item label="游戏时间" :show-feedback="false" label-placement="top" style="margin-bottom: 10px">
                    <n-input v-model:value="item.game_time" placeholder="HH:MM" clearable />
                  </n-form-item>
                </n-grid-item>
                <n-grid-item>
                  <n-form-item label="总分" :show-feedback="false" label-placement="top" style="margin-bottom: 10px">
                    <n-input-number
                      :value="totalOf(item)"
                      readonly
                      :status="Math.abs(totalOf(item)) > 0.001 ? 'error' : 'success'"
                      style="width: 100%"
                    />
                  </n-form-item>
                </n-grid-item>
              </n-grid>

              <n-divider style="margin: 8px 0" />

              <div v-for="(p, pi) in item.players" :key="pi" class="player-row">
                <n-auto-complete
                  v-model:value="p.name"
                  :options="nameOptions(p.name)"
                  :input-props="{ placeholder: '玩家昵称' }"
                  size="small"
                  class="pr-name"
                />
                <n-input-number v-model:value="p.win_points" size="small" :step="1" class="pr-score">
                  <template #prefix>分数</template>
                </n-input-number>
                <n-button text size="small" type="error" @click="item.players.splice(pi, 1)">移除</n-button>
              </div>

              <n-collapse :default-expanded-names="[]" style="margin-top: 4px">
                <n-collapse-item name="advanced">
                  <template #header>
                    <span style="font-size: 13px; font-weight: 600">📊 高级统计（地主 / 农民）</span>
                  </template>
                  <div v-if="item.players.length" class="advanced-area">
                    <n-alert type="info" :bordered="false" style="margin-bottom: 8px">
                      <div style="font-size: 12px; line-height: 1.7">
                        <b>地主</b>：该玩家抢到地主、一个人打两个农民的盘数；<b>农民</b>：该玩家当农民、与另一名农民合作的盘数。<br />
                        <b>胜率</b>：截图上显示的胜率，可直接修改；<b>胜盘</b>由程序按「盘数 × 胜率」自动算出，不取 AI 结果，无需手填。
                      </div>
                    </n-alert>

                    <div v-for="(p, pi) in item.players" :key="pi" class="adv-player">
                      <div class="adv-player-name">{{ p.name || '未命名' }}</div>

                      <div class="adv-line">
                        <span class="adv-role adv-role-landlord">地主</span>
                        <n-input-number
                          v-model:value="p.landlord_count"
                          size="tiny"
                          :min="0"
                          placeholder="0"
                          class="adv-input"
                          @update:value="syncWins(item)"
                        >
                          <template #suffix>盘</template>
                        </n-input-number>
                        <n-input-number
                          v-model:value="p.landlord_rate"
                          size="tiny"
                          :min="0"
                          :max="100"
                          placeholder="0"
                          class="adv-input"
                          @update:value="syncWins(item)"
                        >
                          <template #suffix>%</template>
                        </n-input-number>
                        <span class="adv-win">胜 <b>{{ p.landlord_win }}</b> 盘</span>
                      </div>

                      <div class="adv-line">
                        <span class="adv-role adv-role-farmer">农民</span>
                        <n-input-number
                          v-model:value="p.farmer_count"
                          size="tiny"
                          :min="0"
                          placeholder="0"
                          class="adv-input"
                          @update:value="syncWins(item)"
                        >
                          <template #suffix>盘</template>
                        </n-input-number>
                        <n-input-number
                          v-model:value="p.farmer_rate"
                          size="tiny"
                          :min="0"
                          :max="100"
                          placeholder="0"
                          class="adv-input"
                          @update:value="syncWins(item)"
                        >
                          <template #suffix>%</template>
                        </n-input-number>
                        <span class="adv-win">胜 <b>{{ p.farmer_win }}</b> 盘</span>
                      </div>
                    </div>

                    <n-divider style="margin: 8px 0" />
                    <div class="adv-total">
                      本局合计：地主 {{ sessionSummary(item).landlord_count }} 盘 / 胜 {{ sessionSummary(item).landlord_win }} 盘 ·
                      农民 {{ sessionSummary(item).farmer_count }} 盘 / 胜 {{ sessionSummary(item).farmer_win }} 盘
                    </div>
                  </div>
                </n-collapse-item>
              </n-collapse>

              <n-space style="margin-top: 12px" justify="space-between" align="center">
                <div>
                  <n-button size="small" secondary @click="item.status = 'pending'">重新识别</n-button>
                </div>
                <n-button size="small" type="primary" :loading="saving" @click="saveOne(item)">💾 保存此条</n-button>
              </n-space>
            </template>
          </div>
        </div>
      </n-card>
    </div>

    <!-- 底部操作 -->
    <div v-if="items.length" class="action-bar">
      <n-space :size="12" align="center">
        <n-button type="primary" :loading="recognizing" :disabled="!pendingItems().length" @click="startRecognize">
          🔍 开始识别（{{ pendingItems().length }} 张待识别）
        </n-button>
        <n-button type="success" :loading="saving" :disabled="!items.some((i) => i.status === 'done')" @click="saveAll">
          💾 一键保存全部待保存结果
        </n-button>
        <n-text depth="3" v-if="items.some((i) => i.status === 'done')">已识别，编辑后可保存</n-text>
      </n-space>
    </div>

    <!-- 放大核对：左侧原图 + 右侧识别数据，两者同屏对照 -->
    <n-modal
      :show="previewIndex !== null"
      preset="card"
      title="🔍 放大核对（左图右数据）"
      :style="isMobile ? 'width: 100vw; max-width: 100vw' : 'width: 96vw; max-width: 1600px'"
      :bordered="false"
      @update:show="(v) => !v && (previewIndex = null)"
    >
      <template v-if="previewTarget">
        <!-- 多张截图时可直接切换 -->
        <div v-if="items.length > 1" class="pv-picker">
          <n-button size="tiny" secondary :disabled="items.length < 2" @click="movePreview(-1)">← 上一张</n-button>
          <n-radio-group v-model:value="previewIndex" size="small">
            <n-radio-button v-for="(it, i) in items" :key="it.name" :value="i">
              {{ i + 1 }}
            </n-radio-button>
          </n-radio-group>
          <n-button size="tiny" secondary :disabled="items.length < 2" @click="movePreview(1)">下一张 →</n-button>
          <n-text depth="3" style="font-size: 12px">
            第 {{ previewIndex + 1 }} / {{ items.length }} 张 · {{ statusMap[previewTarget.status].label }}
          </n-text>
        </div>

        <div class="pv-body">
          <!-- 左：原图 -->
          <div class="pv-image-col">
            <div class="pv-toolbar">
              <n-button size="tiny" secondary @click="previewZoom = !previewZoom">
                {{ previewZoom ? '适应窗口' : '原始大小（可拖动查看）' }}
              </n-button>
              <n-button size="tiny" secondary tag="a" :href="previewUrl(previewTarget)" target="_blank">在新标签页打开</n-button>
            </div>
            <div class="pv-image-scroll" :class="{ zoomed: previewZoom }">
              <img :src="previewUrl(previewTarget)" class="pv-img" alt="结算截图原图" />
            </div>
          </div>

          <!-- 右：识别数据（与左图逐项对照，可直接修正） -->
          <div class="pv-data-col">
            <div class="pv-file">{{ previewTarget.name }}</div>

            <n-alert v-if="previewTarget.status !== 'done'" type="warning" :bordered="false" style="margin-bottom: 10px">
              该截图当前状态为「{{ statusMap[previewTarget.status].label }}」，暂无识别数据。
            </n-alert>

            <template v-else>
              <div class="pv-grid">
                <div class="pv-field">
                  <span class="pv-label">游戏日期</span>
                  <n-date-picker v-model:value="previewTarget.game_date" size="small" type="date" value-format="yyyy-MM-dd" clearable style="width: 130px" />
                </div>
                <div class="pv-field">
                  <span class="pv-label">游戏时间</span>
                  <n-input v-model:value="previewTarget.game_time" size="small" placeholder="HH:MM" style="width: 110px" />
                </div>
                <div class="pv-field">
                  <span class="pv-label">总分</span>
                  <n-input-number
                    :value="totalOf(previewTarget)"
                    readonly
                    size="small"
                    :status="Math.abs(totalOf(previewTarget)) > 0.001 ? 'error' : 'success'"
                    style="width: 100px"
                  />
                </div>
              </div>

              <!-- 桌面端：六列表格，一屏对照 -->
              <div v-if="!isMobile" class="pv-table">
                <div class="pv-tr pv-th">
                  <span class="pv-name">玩家</span>
                  <span class="pv-score">得分</span>
                  <span class="pv-stat">地主 盘 / 率</span>
                  <span class="pv-win">地主胜</span>
                  <span class="pv-stat">农民 盘 / 率</span>
                  <span class="pv-win">农民胜</span>
                  <span class="pv-act"></span>
                </div>
                <div v-for="(p, pi) in previewTarget.players" :key="pi" class="pv-tr">
                  <n-auto-complete
                    v-model:value="p.name"
                    :options="nameOptions(p.name)"
                    :input-props="{ placeholder: '玩家昵称' }"
                    size="tiny"
                    class="pv-name"
                  />
                  <n-input-number v-model:value="p.win_points" size="tiny" :step="1" class="pv-score" />
                  <span class="pv-stat">
                    <n-input-number v-model:value="p.landlord_count" size="tiny" :min="0" class="pv-num" @update:value="syncWins(previewTarget)" />
                    <span class="pv-slash">/</span>
                    <n-input-number v-model:value="p.landlord_rate" size="tiny" :min="0" :max="100" class="pv-num" @update:value="syncWins(previewTarget)" />
                  </span>
                  <span class="pv-win pv-calc">{{ p.landlord_win }}</span>
                  <span class="pv-stat">
                    <n-input-number v-model:value="p.farmer_count" size="tiny" :min="0" class="pv-num" @update:value="syncWins(previewTarget)" />
                    <span class="pv-slash">/</span>
                    <n-input-number v-model:value="p.farmer_rate" size="tiny" :min="0" :max="100" class="pv-num" @update:value="syncWins(previewTarget)" />
                  </span>
                  <span class="pv-win pv-calc">{{ p.farmer_win }}</span>
                  <n-button
                    size="tiny"
                    quaternary
                    type="error"
                    class="pv-act"
                    :disabled="previewTarget.players.length <= 1"
                    @click="removePlayer(previewTarget, pi)"
                  >✕</n-button>
                </div>
              </div>

              <!-- 移动端：每位玩家一块，地主/农民各一行，字段有完整标签，无需横向滑动 -->
              <div v-else class="pv-cards">
                <div v-for="(p, pi) in previewTarget.players" :key="pi" class="pv-card">
                  <div class="pv-card-head">
                    <n-auto-complete
                      v-model:value="p.name"
                      :options="nameOptions(p.name)"
                      :input-props="{ placeholder: '玩家昵称' }"
                      size="tiny"
                      class="pv-card-name"
                    />
                    <n-input-number v-model:value="p.win_points" size="tiny" :step="1" class="pv-card-score">
                      <template #prefix>得分</template>
                    </n-input-number>
                    <n-button
                      size="tiny"
                      quaternary
                      type="error"
                      :disabled="previewTarget.players.length <= 1"
                      @click="removePlayer(previewTarget, pi)"
                    >✕</n-button>
                  </div>

                  <div class="pv-card-line">
                    <span class="adv-role adv-role-landlord">地主</span>
                    <n-input-number v-model:value="p.landlord_count" size="tiny" :min="0" class="pv-card-num" @update:value="syncWins(previewTarget)">
                      <template #suffix>盘</template>
                    </n-input-number>
                    <n-input-number v-model:value="p.landlord_rate" size="tiny" :min="0" :max="100" class="pv-card-num" @update:value="syncWins(previewTarget)">
                      <template #suffix>%</template>
                    </n-input-number>
                    <span class="pv-card-win">胜 <b>{{ p.landlord_win }}</b> 盘</span>
                  </div>

                  <div class="pv-card-line">
                    <span class="adv-role adv-role-farmer">农民</span>
                    <n-input-number v-model:value="p.farmer_count" size="tiny" :min="0" class="pv-card-num" @update:value="syncWins(previewTarget)">
                      <template #suffix>盘</template>
                    </n-input-number>
                    <n-input-number v-model:value="p.farmer_rate" size="tiny" :min="0" :max="100" class="pv-card-num" @update:value="syncWins(previewTarget)">
                      <template #suffix>%</template>
                    </n-input-number>
                    <span class="pv-card-win">胜 <b>{{ p.farmer_win }}</b> 盘</span>
                  </div>
                </div>
              </div>

              <!-- 昵称冲突提示：重名会被后端合并、空名会被丢弃，必须提前告知 -->
              <n-alert v-if="nameIssues(previewTarget).length" type="warning" :bordered="false" style="margin-top: 10px">
                <div style="font-size: 12px">⚠️ {{ nameIssues(previewTarget).join('；') }}</div>
              </n-alert>

              <n-space align="center" :size="10" style="margin-top: 10px">
                <n-button size="tiny" secondary @click="addPlayer(previewTarget)">➕ 添加玩家</n-button>
                <n-button
                  size="tiny"
                  quaternary
                  type="error"
                  :disabled="previewTarget.players.length <= 1"
                  @click="removePlayer(previewTarget, previewTarget.players.length - 1)"
                >
                  ➖ 移除末位
                </n-button>
                <n-text depth="3" style="font-size: 12px">识别漏人时可手动补齐</n-text>
              </n-space>

              <div class="pv-total">
                本局合计：地主 {{ sessionSummary(previewTarget).landlord_count }} 盘 / 胜 {{ sessionSummary(previewTarget).landlord_win }} 盘 ·
                农民 {{ sessionSummary(previewTarget).farmer_count }} 盘 / 胜 {{ sessionSummary(previewTarget).farmer_win }} 盘
              </div>
              <n-text depth="3" style="font-size: 12px; display: block; margin-top: 6px">
                玩家昵称、得分、地主/农民「盘 / 率」都可直接对照左图修改；胜盘由程序按「盘数 × 胜率」自动算出。修改会同步到卡片。
              </n-text>
            </template>
          </div>
        </div>
      </template>

      <template #footer>
        <n-space justify="space-between" align="center" style="width: 100%">
          <n-text depth="3" style="font-size: 12px">点「原始大小」可放大到 100% 并拖动查看细节</n-text>
          <n-button size="small" type="primary" @click="previewIndex = null">关闭</n-button>
        </n-space>
      </template>
    </n-modal>
  </div>
</template>

<style scoped>
.cfg-status {
  font-size: 12px;
  line-height: 1.7;
  word-break: break-word;
}
.cfg-status b {
  font-weight: 700;
}
.upload-cards {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(420px, 1fr));
  gap: 14px;
  margin-top: 16px;
}
.card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}
.card-file {
  font-weight: 600;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.card-header-right {
  display: flex;
  align-items: center;
  gap: 6px;
  flex: 0 0 auto;
}
.card-body {
  display: flex;
  gap: 12px;
}
.card-img {
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  cursor: zoom-in;
}
.thumb {
  height: 104px;
  width: 104px;
  /* contain：完整显示截图，不裁切，便于核对 */
  object-fit: contain;
  border-radius: 8px;
  border: 1px solid var(--n-border-color, rgba(128, 128, 128, 0.24));
  background: rgba(128, 128, 128, 0.08);
  transition: transform 0.15s ease;
}
.card-img:hover .thumb {
  transform: scale(1.04);
}
.thumb-hint {
  font-size: 11px;
  color: #909399;
  white-space: nowrap;
}
.card-main {
  flex: 1;
  min-width: 0;
}
.player-row {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}
.advanced-area {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 10px 12px;
  border-radius: 8px;
  background: var(--n-color, rgba(128, 128, 128, 0.06));
}
.adv-player {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding-bottom: 6px;
  border-bottom: 1px dashed var(--n-border-color, rgba(128, 128, 128, 0.2));
}
.adv-player:last-of-type {
  border-bottom: none;
}
.adv-player-name {
  font-weight: 600;
  font-size: 13px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.adv-line {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.adv-role {
  flex-shrink: 0;
  width: 34px;
  font-size: 12px;
  text-align: center;
  border-radius: 4px;
  padding: 1px 0;
}
.adv-role-landlord {
  color: #d03050;
  background: rgba(208, 48, 80, 0.12);
}
.adv-role-farmer {
  color: #18a058;
  background: rgba(24, 160, 88, 0.12);
}
.adv-input {
  width: 96px;
}
.adv-win {
  font-size: 12px;
  color: #606266;
  white-space: nowrap;
}
.adv-win b {
  color: #18a058;
  font-size: 13px;
}
.adv-total {
  font-size: 12px;
  color: #606266;
}
/* ---- 放大核对弹窗：左图右数据 ---- */
.pv-picker {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 10px;
}
.pv-body {
  display: flex;
  gap: 16px;
  align-items: stretch;
}
.pv-image-col {
  flex: 0 1 54%;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.pv-toolbar {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}
.pv-image-scroll {
  overflow: auto;
  max-height: 72vh;
  border-radius: 8px;
  border: 1px solid var(--n-border-color, rgba(128, 128, 128, 0.24));
  background: #1b1b1f;
  display: flex;
  align-items: flex-start;
  justify-content: center;
  padding: 6px;
}
.pv-img {
  max-width: 100%;
  max-height: 70vh;
  object-fit: contain;
  border-radius: 6px;
}
.pv-image-scroll.zoomed {
  justify-content: flex-start;
}
.pv-image-scroll.zoomed .pv-img {
  max-width: none;
  max-height: none;
  width: auto;
  height: auto;
}
.pv-data-col {
  flex: 1 1 46%;
  min-width: 0;
  max-height: 72vh;
  overflow-y: auto;
  padding-right: 4px;
}
.pv-file {
  font-weight: 600;
  font-size: 12px;
  color: #909399;
  margin-bottom: 8px;
  word-break: break-all;
}
.pv-grid {
  display: flex;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 10px;
}
.pv-field {
  display: flex;
  align-items: center;
  gap: 6px;
}
.pv-label {
  font-size: 12px;
  color: #606266;
  white-space: nowrap;
}
.pv-table {
  display: flex;
  flex-direction: column;
  gap: 4px;
  overflow-x: auto;
}
.pv-tr {
  display: flex;
  align-items: center;
  gap: 5px;
  padding: 3px 0;
  border-bottom: 1px dashed var(--n-border-color, rgba(128, 128, 128, 0.18));
}
.pv-th {
  font-size: 12px;
  color: #909399;
  border-bottom: 1px solid var(--n-border-color, rgba(128, 128, 128, 0.28));
}
/* 昵称现在是输入框；整表要能塞进弹窗右栏，故各列宽度都收紧一些 */
.pv-name {
  flex: 0 0 112px;
  min-width: 0;
}
.pv-th .pv-name {
  font-weight: 400;
  font-size: 12px;
}
.pv-act {
  flex: 0 0 30px;
  text-align: center;
  padding: 0;
}
.pv-score {
  flex: 0 0 72px;
  width: 72px;
}
.pv-stat {
  flex: 1 1 0;
  display: flex;
  align-items: center;
  gap: 3px;
  min-width: 0;
}
.pv-num {
  width: 66px;
  flex-shrink: 0;
}
/* 这张表列多且窄，隐藏数字微调按钮，把宽度让给数值本身 */
.pv-table :deep(.n-input-number .n-input-number-suffix),
.pv-table :deep(.n-input-number__increase),
.pv-table :deep(.n-input-number__decrease) {
  display: none;
}
.pv-table :deep(.n-input-number .n-input__suffix) {
  display: none;
}
.pv-slash {
  color: #c0c4cc;
}
.pv-win {
  flex: 0 0 30px;
  text-align: center;
  font-size: 12px;
}
.pv-calc {
  color: #18a058;
  font-weight: 700;
  font-size: 14px;
}
.pv-total {
  font-size: 12px;
  color: #606266;
  margin-top: 10px;
  padding-top: 8px;
  border-top: 1px solid var(--n-border-color, rgba(128, 128, 128, 0.2));
}
.action-bar {
  margin-top: 18px;
  padding: 14px;
  border-radius: 12px;
  background: var(--n-color, rgba(128, 128, 128, 0.06));
}

/* ---- 移动端适配 ---- */
@media (max-width: 768px) {
  /* 卡片列表：单列，去掉 420px 的最小宽度限制 */
  .upload-cards {
    grid-template-columns: 1fr;
    gap: 12px;
  }
  /* 关键：卡片默认 min-width:auto，会被超长文件名（不换行）撑到 800px+，
     导致栅格列被拉宽、整页横向溢出。这里显式允许收缩。 */
  .upload-card {
    min-width: 0;
    max-width: 100%;
    overflow: hidden;
  }
  .card-file {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .card-header {
    min-width: 0;
  }
  /* 缩略图与数据不再并排，改为上下排列，数据区拿到整行宽度 */
  .card-body {
    flex-direction: column;
  }
  .card-img {
    flex-direction: row;
    align-items: center;
    justify-content: flex-start;
    gap: 10px;
  }
  .thumb {
    height: 72px;
    width: 72px;
  }
  /* 玩家行：昵称占满一行，分数与移除按钮另起一行 */
  .player-row {
    flex-wrap: wrap;
    gap: 6px;
  }
  .pr-name {
    flex: 1 1 100%;
  }
  .pr-score {
    flex: 1 1 auto;
    width: auto !important;
  }
  /* 操作栏按钮占满整行，便于拇指点击 */
  .action-bar .n-space {
    width: 100%;
  }
  .action-bar .n-button {
    width: 100%;
  }
  /* 放大核对弹窗：上下排布，图片占约半屏 */
  .pv-body {
    flex-direction: column;
    gap: 10px;
  }
  .pv-image-col,
  .pv-data-col {
    flex: 1 1 100%;
    max-height: none;
  }
  .pv-image-scroll {
    max-height: 42vh;
  }
  .pv-data-col {
    max-height: none;
  }
  .pv-img {
    max-height: 40vh;
  }
  /* 移动端数据区：每位玩家一块，两行（地主 / 农民），字段标签完整、无需横向滑动 */
  .pv-cards {
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
  .pv-card {
    border: 1px solid var(--n-border-color, rgba(128, 128, 128, 0.18));
    border-radius: 8px;
    padding: 8px 10px;
    background: var(--n-color, rgba(128, 128, 128, 0.04));
  }
  .pv-card-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    margin-bottom: 6px;
  }
  .pv-card-name {
    flex: 1 1 auto;
    min-width: 0;
  }
  .pv-card-score {
    width: 108px;
    flex-shrink: 0;
  }
  .pv-card-line {
    display: flex;
    align-items: center;
    gap: 6px;
  }
  .pv-card-num {
    width: 96px;
    flex-shrink: 0;
  }
  .pv-card-win {
    font-size: 12px;
    color: #606266;
    white-space: nowrap;
  }
  .pv-card-win b {
    color: #18a058;
    font-size: 14px;
  }
  .pv-picker .n-radio-group {
    flex: 1;
    display: flex;
    justify-content: center;
  }
}
</style>
