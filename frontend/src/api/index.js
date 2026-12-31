import axios from 'axios'

const api = axios.create({
  baseURL: '/api',
  timeout: 180000,
})

api.interceptors.response.use(
  (res) => res.data,
  (err) => {
    const detail = err?.response?.data?.detail || err?.message || '请求失败'
    return Promise.reject(new Error(typeof detail === 'string' ? detail : JSON.stringify(detail)))
  },
)

// ---- 图片地址 ----
export const imageUrl = (filename) => `/api/images/${encodeURIComponent(filename)}`

// ---- 玩家 ----
export const fetchPlayers = () => api.get('/players')
export const createPlayer = (name) => api.post('/players', { name })
export const renamePlayer = (id, name) => api.put(`/players/${id}`, { name })
export const deletePlayer = (id) => api.delete(`/players/${id}`)

// ---- 账单 / 对局 ----
export const fetchSessions = () => api.get('/sessions')
export const fetchBills = () => api.get('/bills')
export const deleteSession = (id) => api.delete(`/sessions/${id}`)
export const updateSession = (id, data) => api.put(`/sessions/${id}`, data)
export const uploadSessionImage = (id, file) => {
  const fd = new FormData()
  fd.append('file', file)
  return api.post(`/sessions/${id}/image`, fd, { timeout: 120000 })
}
export const updateBill = (id, data) => api.put(`/bills/${id}`, data)
export const deleteBill = (id) => api.delete(`/bills/${id}`)
export const saveSessionBatch = (files, payload) => {
  const fd = new FormData()
  files.forEach((f) => fd.append('files', f))
  fd.append('payload', JSON.stringify(payload))
  return api.post('/sessions/batch', fd)
}

// ---- 识别 ----
// 只发送「用户在页面上明确填写」的覆盖项（overrides）；
// 未填写的字段一律不提交，由后端使用环境变量 / .env 中的配置。
export const recognize = (files, overrides = {}) => {
  const fd = new FormData()
  files.forEach((f) => fd.append('files', f))
  if (overrides.api_key) fd.append('api_key', overrides.api_key)
  if (overrides.base_url) fd.append('base_url', overrides.base_url)
  if (overrides.model) fd.append('model', overrides.model)
  return api.post('/recognize', fd)
}

// ---- 配置 ----
export const fetchServerConfig = () => api.get('/config')

// ---- 系统 ----
export const fetchHealth = () => api.get('/health')

// ---- 统计 ----
export const fetchCumulativeStats = () => api.get('/stats/cumulative')
export const fetchMonthlyStats = () => api.get('/stats/monthly')
export const fetchDailyStats = () => api.get('/stats/daily')
export const fetchSessionStats = () => api.get('/stats/session')

// ---- 结账 ----
export const computeTransfers = (sessionIds, pricePerPoint) =>
  api.post('/settlement/transfers', { session_ids: sessionIds, price_per_point: pricePerPoint })
export const settleSingle = (id, pricePerPoint) =>
  api.post(`/sessions/${id}/settle`, { price_per_point: pricePerPoint })
export const unsettleSingle = (id) => api.post(`/sessions/${id}/unsettle`)
export const batchSettle = (sessionIds, pricePerPoint) =>
  api.post('/settlement/batch-settle', { session_ids: sessionIds, price_per_point: pricePerPoint })

export default api

// ---- 对局回放 ----
export const fetchReplaySummary = () => api.get('/replays/summary')
export const fetchReplaySessions = (params = {}) => api.get('/replays/sessions', { params })
export const fetchReplaySession = (id) => api.get(`/replays/sessions/${id}`)
export const fetchReplayRound = (id, roundId) => api.get(`/replays/sessions/${id}/rounds/${roundId}`)
export const fetchReplayCandidates = (id) => api.get(`/replays/sessions/${id}/candidates`)
export const linkReplaySession = (id, gameSessionId) =>
  api.post(`/replays/sessions/${id}/link`, { game_session_id: gameSessionId })
export const createReplayGameSession = (id) =>
  api.post(`/replays/sessions/${id}/create-game-session`)
export const createAllUnlinkedReplayGameSessions = () =>
  api.post('/replays/unlinked/create-game-sessions')
export const unlinkReplaySession = (id) => api.delete(`/replays/sessions/${id}/link`)
export const deleteReplaySession = (id) => api.delete(`/replays/sessions/${id}`)
export const rematchReplays = () => api.post('/replays/rematch')
export const fetchReplayMap = () => api.get('/replays/map')
export const uploadReplayBundle = (
  file,
  autoLink = true,
  linkGameSessionId = null,
  unmatchedAction = 'skip',
) => {
  const fd = new FormData()
  fd.append('file', file)
  fd.append('auto_link', autoLink ? 'true' : 'false')
  fd.append('unmatched_action', unmatchedAction)
  if (linkGameSessionId != null) fd.append('link_game_session_id', String(linkGameSessionId))
  return api.post('/replays/upload', fd, { timeout: 600000 })
}
