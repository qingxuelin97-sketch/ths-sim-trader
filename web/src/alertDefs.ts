/** 模拟器内预警的条件定义（后端 simcore/price_alerts.py 的指标名 → 中文、单位、换算） */
export interface AlertMetric { label: string; unit: string; scale: number; needsValue: boolean; hint: string }

export const ALERT_METRICS: Record<string, AlertMetric> = {
  PRICE_GTE: { label: '股价 ≥', unit: '元', scale: 1, needsValue: true, hint: '最新价达到或超过' },
  PRICE_LTE: { label: '股价 ≤', unit: '元', scale: 1, needsValue: true, hint: '最新价达到或低于' },
  CHANGE_PCT_GTE: { label: '涨幅 ≥', unit: '%', scale: 1, needsValue: true, hint: '相对昨收的涨幅，填 5 表示 +5%' },
  CHANGE_PCT_LTE: { label: '涨幅 ≤', unit: '%', scale: 1, needsValue: true, hint: '跌幅提醒填负数，填 -5 表示跌 5%' },
  OBI_L5_GTE: { label: '五档委比 ≥', unit: '%', scale: 100, needsValue: true, hint: '委比 =（五档委买 − 委卖）÷（委买 + 委卖），-100% 至 100%' },
  OBI_L5_LTE: { label: '五档委比 ≤', unit: '%', scale: 100, needsValue: true, hint: '委比 =（五档委买 − 委卖）÷（委买 + 委卖），-100% 至 100%' },
  LIMIT_UP_SEAL: { label: '涨停封板', unit: '', scale: 1, needsValue: false, hint: '最新价在涨停价且卖一为空' },
  LIMIT_DOWN_SEAL: { label: '跌停封板', unit: '', scale: 1, needsValue: false, hint: '最新价在跌停价且买一为空' },
}

const num = (v: number, unit: string) => (unit === '元' ? v.toFixed(2) : Number(v.toFixed(2)).toString())

/** 条件文字，例如「股价 ≥ 12.00 元」「涨停封板」 */
export function alertCond(metric: string, threshold: number): string {
  const m = ALERT_METRICS[metric]
  if (!m) return metric
  if (!m.needsValue) return m.label
  return `${m.label} ${num(threshold * m.scale, m.unit)}${m.unit === '元' ? ' 元' : m.unit}`
}

/** 观测值文字（触发值 / 当前值） */
export function alertValue(metric: string, v: number | null | undefined): string {
  const m = ALERT_METRICS[metric]
  if (v === null || v === undefined || !Number.isFinite(v)) return '--'
  if (!m) return String(v)
  if (!m.needsValue) return v ? '已封板' : '未封板'
  return `${num(v * m.scale, m.unit)}${m.unit === '元' ? '' : m.unit}`
}
