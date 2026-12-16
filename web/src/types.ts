export interface Level { price: number; vol: number; n: number }

export interface Quote {
  symbol: string; code: string; name: string; board: string; board_cn: string; exchange: string; sector: string
  price: number; prev_close: number; open: number | null; high: number | null; low: number | null
  change: number; pct: number; up_limit: number; dn_limit: number
  volume: number; amount: number; avg_price: number; turnover: number; vol_ratio: number; amplitude: number
  outer: number; inner: number; last_qty: number; weibi: number; weicha: number
  bids: Level[]; asks: Level[]; float_cap: number; float_shares: number
  phase: string; phase_cn: string; time: string; suspended: boolean; sealed_up: boolean; sealed_dn: boolean
  auction: { price: number | null; vol: number; imbalance: number } | null
  opened_board: number; lot: number; order_types: string[]
  bid_queue?: { vol: number; mine: boolean }[]; ask_queue?: { vol: number; mine: boolean }[]
}

export interface ListRow {
  symbol: string; code: string; name: string; price: number; change: number; pct: number; volume: number
  amount: number; turnover: number; vol_ratio: number; high: number | null; low: number | null; open: number | null
  prev_close: number; board_cn: string; sector: string; amplitude: number; suspended: boolean
  sealed_up: boolean; sealed_dn: boolean; bid1: number | null; ask1: number | null; speed5: number
}

export interface Tick { time: string; price: number; vol: number; dir: string; cls: string; amt: number }
export interface MinutePoint { i: number; price: number; avg: number; vol: number; amt: number }
export interface Minute { symbol: string; prev_close: number; up_limit: number; dn_limit: number; points: MinutePoint[] }
export interface Bar { date: string; open: number; high: number; low: number; close: number; volume: number; amount: number; sim?: boolean; live?: boolean }

export interface IndexRow { symbol: string; name: string; last: number; prev_close: number; change: number; pct: number }
export interface Status {
  date: string; day_index: number; time: string; t: number; phase: string; phase_cn: string
  speed: number; paused: boolean; auto_next_day: boolean; indices: IndexRow[]
}

export interface Position {
  symbol: string; name: string; total: number; sellable: number; locked: number; frozen: number
  cost: number; price: number; value: number; pnl: number; pnl_pct: number; today_pnl: number
}
export interface Account {
  cash: number; available: number; frozen: number; market_value: number; equity: number; initial: number
  total_pnl: number; fees: number; positions: Position[]; reg_level: number
}
export interface OrderRec {
  oid: number; symbol: string; name: string; side: string; otype: string; otype_cn: string; price: number | null
  qty: number; filled: number; amount: number; avg_price: number; status: string; time: string; date: string
  msg: string; queue_ahead: number | null
}
export interface FillRec { time: string; date: string; oid: number; symbol: string; name: string; side: string; price: number; qty: number; amount: number; fee: number }

export interface RegCase {
  id: number; day: number; date: string; time: string; owner: string; owner_cls: string; symbol: string; name: string
  kind: string; detail: string; basis: string; level: number; measure: string
}
export interface Regulation {
  user: { level: number; measure: string | null; cases: RegCase[]; restricted: { symbol: string; name: string; until_day: number }[] }
  market_cases: RegCase[]
  announcements: { kind: string; detail: string; date: string; symbol: string; name: string; suspend: boolean }[]
  alerts: { time: string; symbol: string; name: string; kind: string; value: string }[]
  rules: { name: string; rule: string }[]
}
export interface Flow {
  symbol: string
  buckets: { key: string; name: string; buy: number; sell: number; net: number }[]
  participants: { cls: string; name: string; share: number; amount: number }[]
  counterparties: any[]
  targets: Record<string, number>
}
export interface NewsItem { symbol: string; name: string; time: string; title: string; impact: string; date: string }
