<script setup>
import { computed, onMounted, ref } from 'vue'
import VChart from 'vue-echarts'
import { fetchCumulativeStats, fetchDailyStats, fetchSessionStats } from '@/api'
import WinLossPill from '@/components/WinLossPill.vue'
import { useIsMobile } from '@/composables/useIsMobile'

const { isMobile } = useIsMobile()

const loading = ref(true)
const cumulative = ref([])
const daily = ref([])
const session = ref([])
const gran = ref('day') // day / week / month
/** 时间范围筛选（[开始时间戳, 结束时间戳]，null 表示不限） */
const range = ref(null)

const granOptions = [
  { label: '按日', value: 'day' },
  { label: '按周', value: 'week' },
  { label: '按月', value: 'month' },
]

// ---- 日期/桶工具 ----
function fmtDate(d) {
  const y = d.getFullYear()
  const m = String(d.getMonth() + 1).padStart(2, '0')
  const dd = String(d.getDate()).padStart(2, '0')
  return `${y}-${m}-${dd}`
}
function weekStartStr(dateStr) {
  const d = new Date(`${dateStr}T00:00:00`)
  const day = (d.getDay() + 6) % 7
  d.setDate(d.getDate() - day)
  return fmtDate(d)
}
function bucketOf(g, dateStr) {
  if (g === 'month') return dateStr.slice(0, 7)
  if (g === 'week') return weekStartStr(dateStr)
  return dateStr
}
function bucketLabel(g, key) {
  const [y, m, d] = key.split('-')
  if (g === 'month') return `${y}年${Number(m)}月`
  if (g === 'week') return `${y}年${Number(m)}月${Number(d)}日起`
  return `${y}年${Number(m)}月${Number(d)}日`
}

/** 时间范围内的日数据（未选择范围时即全部） */
const filteredDaily = computed(() => {
  if (!range.value || range.value.length !== 2) return daily.value
  const [from, to] = range.value
  const fromStr = fmtDate(new Date(from))
  const toStr = fmtDate(new Date(to))
  return daily.value.filter((r) => r.day >= fromStr && r.day <= toStr)
})

const trendKeys = computed(() => [...new Set(filteredDaily.value.map((r) => bucketOf(gran.value, r.day)))].sort())
const trendPlayers = computed(() => [...new Set(filteredDaily.value.map((r) => r.player_name))])
const trendLabels = computed(() => trendKeys.value.map((k) => bucketLabel(gran.value, k)))

/** 筛选说明文案 */
const rangeLabel = computed(() => {
  if (!range.value || range.value.length !== 2) return ''
  return `${fmtDate(new Date(range.value[0]))} 至 ${fmtDate(new Date(range.value[1]))}`
})
const granLabel = computed(() => ({ day: '天', week: '周', month: '月' }[gran.value] || '天'))

function perPlayerSeries(accum) {
  const map = {}
  for (const p of trendPlayers.value) map[p] = trendKeys.value.map(() => 0)
  for (const r of filteredDaily.value) {
    const k = bucketOf(gran.value, r.day)
    const idx = trendKeys.value.indexOf(k)
    if (idx >= 0) map[r.player_name][idx] += r.total_points || 0
  }
  if (!accum) return map
  const out = {}
  for (const p of trendPlayers.value) {
    let acc = 0
    out[p] = map[p].map((v) => (acc += v))
  }
  return out
}

const baseGrid = computed(() =>
  isMobile.value
    ? { left: 34, right: 8, top: 40, bottom: 34, containLabel: true }
    : { left: 44, right: 20, top: 44, bottom: 44 },
)

/** 图表在手机上的高度略矮，避免一屏放不下 */
const chartH = computed(() => (isMobile.value ? 260 : 340))

const cumLine = computed(() => {
  const s = perPlayerSeries(true)
  return {
    tooltip: { trigger: 'axis' },
    legend: { top: 0, type: 'scroll' },
    grid: baseGrid.value,
    xAxis: { type: 'category', data: trendLabels.value },
    yAxis: { type: 'value', name: '累计分数' },
    series: trendPlayers.value.map((p) => ({ name: p, type: 'line', smooth: false, data: s[p] })),
  }
})

const trendBar = computed(() => {
  const s = perPlayerSeries(false)
  return {
    tooltip: { trigger: 'axis' },
    legend: { top: 0, type: 'scroll' },
    grid: baseGrid.value,
    xAxis: { type: 'category', data: trendLabels.value },
    yAxis: { type: 'value', name: '分数' },
    series: trendPlayers.value.map((p) => ({ name: p, type: 'bar', data: s[p], barMaxWidth: 18 })),
  }
})

const trendTable = computed(() => {
  const s = perPlayerSeries(false)
  // 注：「总净额」恒为 0（每局零和），故不再单独列出
  return trendKeys.value.map((_, i) => {
    const row = { period: trendLabels.value[i] }
    for (const p of trendPlayers.value) row[p] = s[p][i]
    return row
  })
})

const columns = computed(() => [
  { title: '期间', key: 'period' },
  ...trendPlayers.value.map((p) => ({ title: p, key: p })),
])

// ---- 累计排名 ----
const cumBar = computed(() => ({
  tooltip: { trigger: 'axis' },
  grid: { left: 44, right: 20, top: 30, bottom: 44 },
  xAxis: { type: 'category', data: cumulative.value.map((s) => s.player_name), axisLabel: { interval: 0, rotate: 22 } },
  yAxis: { type: 'value', name: '累计分数' },
  series: [{
    type: 'bar',
    data: cumulative.value.map((s) => s.total_points),
    barMaxWidth: 42,
    itemStyle: { borderRadius: [6, 6, 0, 0], color: (p) => (p.value >= 0 ? '#18a058' : '#d03050') },
  }],
}))

const cumPie = computed(() => ({
  tooltip: { trigger: 'item' },
  series: [{
    type: 'pie',
    radius: ['40%', '70%'],
    data: cumulative.value.map((s) => ({ name: s.player_name, value: s.game_count || 0 })),
  }],
}))

// ---- 按局 ----
const sessionGroups = computed(() => {
  const map = {}
  for (const r of session.value) {
    const key = `${r.game_session_id}`
    if (!map[key]) map[key] = { id: r.game_session_id, game_date: r.game_date, game_time: r.game_time, rows: [] }
    map[key].rows.push(r)
  }
  return Object.values(map)
})

function pieFor(rows) {
  const pos = rows.filter((r) => r.win_points > 0)
  return {
    tooltip: { trigger: 'item' },
    series: [{
      type: 'pie',
      radius: ['40%', '68%'],
      data: pos.map((r) => ({ name: r.player_name, value: r.win_points })),
    }],
  }
}

async function load() {
  loading.value = true
  try {
    const [c, d, s] = await Promise.all([fetchCumulativeStats(), fetchDailyStats(), fetchSessionStats()])
    cumulative.value = c
    daily.value = d
    session.value = s
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<template>
  <div>
    <div class="page-title">
      <n-h2 style="margin: 0">📊 统计分析</n-h2>
    </div>
    <n-p style="color: #909399; margin-top: 4px">累计排名 · 日/周/月趋势 · 按局统计，多维度反映对局情况。</n-p>

    <n-spin :show="loading">
      <n-empty v-if="!cumulative.length && !daily.length" description="暂无数据，请先上传账单" style="margin-top: 60px" />

      <template v-else>
        <!-- ===== 累计排名 ===== -->
        <n-card :bordered="true" size="small" style="margin-top: 16px">
          <template #header><span class="section-title">🏆 累计排名</span></template>
          <n-grid :cols="isMobile ? 1 : 2" :x-gap="16" :y-gap="16">
            <n-grid-item>
              <n-card title="累计分数" size="small"><v-chart v-if="cumulative.length" :option="cumBar" autoresize :style="{ height: chartH + 'px' }" /></n-card>
            </n-grid-item>
            <n-grid-item>
              <n-card title="对局数占比" size="small"><v-chart v-if="cumulative.length" :option="cumPie" autoresize :style="{ height: chartH + 'px' }" /></n-card>
            </n-grid-item>
          </n-grid>
          <n-data-table
            v-if="cumulative.length"
            :columns="[
              { title: '玩家', key: 'player_name' },
              { title: '累计分数', key: 'total_points' },
              { title: '对局数', key: 'game_count' },
              { title: '地主胜率', key: 'l_rate' },
              { title: '农民胜率', key: 'f_rate' },
              { title: '首次参与', key: 'first_game' },
              { title: '最近参与', key: 'last_game' },
            ]"
            :data="cumulative.map((s) => ({
              player_name: s.player_name,
              total_points: s.total_points,
              game_count: s.game_count,
              l_rate: s.total_landlord > 0 ? `${((s.total_landlord_win / s.total_landlord) * 100).toFixed(0)}%` : '-',
              f_rate: s.total_farmer > 0 ? `${((s.total_farmer_win / s.total_farmer) * 100).toFixed(0)}%` : '-',
              first_game: s.first_game,
              last_game: s.last_game,
            }))"
            size="small"
            striped
            :scroll-x="isMobile ? 620 : undefined"
            style="margin-top: 16px"
          />
        </n-card>

        <!-- ===== 趋势分析 ===== -->
        <n-card :bordered="true" size="small" style="margin-top: 16px">
          <template #header>
            <div class="trend-head" :class="{ 'trend-head--mobile': isMobile }">
              <span class="section-title">📈 趋势分析</span>
              <div class="trend-controls">
                <n-date-picker
                  v-model:value="range"
                  type="daterange"
                  size="small"
                  clearable
                  :start-placeholder="'开始日期'"
                  :end-placeholder="'结束日期'"
                  style="width: 240px"
                />
                <n-radio-group v-model:value="gran" :size="isMobile ? 'small' : 'medium'">
                  <n-radio-button v-for="opt in granOptions" :key="opt.value" :value="opt.value">{{ opt.label }}</n-radio-button>
                </n-radio-group>
              </div>
            </div>
          </template>
          <n-text v-if="range" depth="3" style="font-size: 12px; display: block; margin-bottom: 8px">
            已筛选 {{ rangeLabel }}，共 {{ trendKeys.length }} 个{{ granLabel }}、{{ filteredDaily.length }} 条记录
          </n-text>
          <n-empty v-if="!filteredDaily.length" description="当前时间范围内暂无数据" style="margin-top: 20px" />
          <template v-else>
            <n-grid :cols="isMobile ? 1 : 2" :x-gap="16" :y-gap="16">
              <n-grid-item>
                <n-card title="各玩家累计趋势" size="small"><v-chart :option="cumLine" autoresize :style="{ height: chartH + 'px' }" /></n-card>
              </n-grid-item>
              <n-grid-item>
                <n-card title="各玩家分数对比" size="small"><v-chart :option="trendBar" autoresize :style="{ height: (isMobile ? 240 : 320) + 'px' }" /></n-card>
              </n-grid-item>
            </n-grid>
            <n-card title="明细汇总" size="small" style="margin-top: 16px">
              <n-data-table v-if="trendTable.length" :columns="columns" :data="trendTable" size="small" striped :scroll-x="isMobile ? 520 : undefined" />
            </n-card>
          </template>
        </n-card>

        <!-- ===== 按局统计 ===== -->
        <n-card :bordered="true" size="small" style="margin-top: 16px">
          <template #header><span class="section-title">🎮 按局统计</span></template>
          <n-empty v-if="!sessionGroups.length" description="暂无数据" style="margin-top: 20px" />
          <n-collapse v-else>
            <n-collapse-item v-for="g in sessionGroups" :key="g.id">
              <template #header>
                <div class="sess-head">
                  <span class="mono">{{ g.game_date }}</span>
                  <n-tag v-if="g.game_time" size="tiny" :bordered="false">{{ g.game_time }}</n-tag>
                </div>
              </template>
              <n-grid :cols="isMobile ? 1 : 2" :x-gap="16">
                <n-grid-item>
                  <div class="sess-players">
                    <div v-for="r in [...g.rows].sort((a, b) => b.win_points - a.win_points)" :key="r.player_name" class="sess-player">
                      <span>{{ r.player_name }}</span>
                      <WinLossPill :value="r.win_points" />
                    </div>
                  </div>
                </n-grid-item>
                <n-grid-item>
                  <v-chart v-if="g.rows.some((r) => r.win_points > 0)" :option="pieFor(g.rows)" autoresize :style="{ height: (isMobile ? 180 : 220) + 'px' }" />
                  <n-empty v-else description="本局无赢家" size="small" :style="{ height: (isMobile ? 180 : 220) + 'px' }" />
                </n-grid-item>
              </n-grid>
            </n-collapse-item>
          </n-collapse>
        </n-card>
      </template>
    </n-spin>
  </div>
</template>

<style scoped>
.section-title {
  font-weight: 800;
  font-size: 16px;
}
.trend-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}
.trend-controls {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.sess-head {
  display: flex;
  align-items: center;
  gap: 8px;
  font-weight: 600;
}
.sess-players {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.sess-player {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

/* ---- 移动端适配 ---- */
@media (max-width: 768px) {
  .section-title {
    font-size: 15px;
  }
  .trend-head--mobile {
    flex-direction: column;
    align-items: stretch;
  }
  .trend-head--mobile .trend-controls {
    flex-direction: column;
    align-items: stretch;
  }
  .trend-head--mobile .trend-controls .n-date-picker {
    width: 100% !important;
  }
  .trend-head--mobile .n-radio-group {
    display: flex;
    width: 100%;
  }
  .trend-head--mobile .n-radio-group .n-radio-button {
    flex: 1;
    text-align: center;
  }
  .sess-head {
    flex-wrap: wrap;
  }
}
</style>
