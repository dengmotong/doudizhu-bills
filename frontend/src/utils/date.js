/**
 * 日期工具：把日期选择器可能返回的 number / 各种字符串统一成 YYYY-MM-DD。
 * 以浏览器本地时区为准，和后端按北京时间保存的日期一致。
 */
const pad = (n) => String(n).padStart(2, '0')

export function dateToString(d) {
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}

export function todayStr() {
  return dateToString(new Date())
}

export function normalizeDate(v) {
  if (v === null || v === undefined || v === '') return ''
  if (typeof v === 'number') return dateToString(new Date(v))

  const s = String(v).trim()
  if (!s) return ''

  // 时间戳（选择器未设置 value-format 时可能返回）
  if (/^\d{10,13}$/.test(s)) {
    return dateToString(new Date(Number(s)))
  }
  if (/^\d{8}$/.test(s)) {
    return `${s.slice(0, 4)}-${s.slice(4, 6)}-${s.slice(6, 8)}`
  }

  let m = s.match(/^(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})日?/)
  if (m) return `${m[1]}-${pad(m[2])}-${pad(m[3])}`

  // 缺少年份时按当年补全
  m = s.match(/^(\d{1,2})[-/.月](\d{1,2})日?$/)
  if (m) return `${new Date().getFullYear()}-${pad(m[1])}-${pad(m[2])}`

  return s
}
