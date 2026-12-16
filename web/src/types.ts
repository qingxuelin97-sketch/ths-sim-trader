// API contract of simcore (prices in yuan; `vol` fields in 手 unless noted)

export interface Level { price: number; vol: number; n: number }

export interface AuctionInfo { price: number | null; vol: number; imbalance: number }

export interface Quote {
  symbol: string; code: string; name: string; board: string; board_cn: string; exchange: string; sector: string
  price: number; prev_close: number; open: number | null; high: number | null; low: number | null
  change: number; pct: number; up_limit: number; dn_limit: number
  volume: number            // 手
  amount: number; avg_price: number; turnover: number; vol_ratio: number; amplitude: number
  outer: number; inner: number; last_qty: number; weibi: number; weicha: number
  bids: Level[]; asks: Level[]; float_cap: number; float_shares: number
  phase: string; phase_cn: string; time: string; suspended: boolean; sealed_up: boolean; sealed_dn: boolean
  auction: AuctionInfo | null
  opened_board: number; lot: number; order_types: string[]
  bid_queue?: { vol: number; mine: boolean }[]; ask_queue?: { vol: number; mine: boolean }[]
}

export interface ListRow {
  symbol: string; code: string; name: string; price: number; change: number; pct: number
  volume: number            // 手
  amount: number; turnover: number; vol_ratio: number; high: number | null; low: number | null; open: number | null
  prev_close: number; board_cn: string; sector: string; amplitude: number; suspended: boolean
  sealed_up: boolean; sealed_dn: boolean; bid1: number | null; ask1: number | null; speed5: number
}

export interface Tick { time: string; price: number; vol: number; dir: 'B' | 'S' | ''; amt: number }

export interface MinutePoint { i: number; price: number; avg: number; vol: number; amt: number }
export interface Minute { symbol: string; prev_close: number; up_limit: number; dn_limit: number; points: MinutePoint[] }
export interface MinuteDay { date: string; prev_close: number; points: MinutePoint[] }
export interface Minute5 { symbol: string; days: MinuteDay[] }

export interface Bar {
  date: string; open: number; high: number; low: number; close: number
  volume: number            // 股
  amount: number; sim?: boolean; live?: boolean
}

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
  id: number; date: string; time: string; name: string; kind: string; detail: string; level: number; measure: string
  symbol?: string; day?: number; basis?: string
}
export interface Announcement { kind: string; detail: string; date: string; symbol: string; name: string; suspend: boolean }
export interface Alert { time: string; symbol: string; name: string; kind: string; value: string }
export interface Regulation {
  user: { level: number; measure: string | null; cases: RegCase[]; restricted: { symbol: string; name: string; until_day: number }[] }
  announcements: Announcement[]
  alerts: Alert[]
  rules: { name: string; rule: string }[]
}

export interface FlowBucket { key: 'super' | 'large' | 'medium' | 'small'; name: string; buy: number; sell: number; net: number }
export interface Flow { symbol: string; buckets: FlowBucket[]; main_net: number; history: { date: string; main_net: number }[] }

export interface Chips {
  symbol: string; date: string; price: number; profit_ratio: number; avg_cost: number
  cost_90: [number, number]; conc_90: number; cost_70: [number, number]; conc_70: number
  bins: { price: number; pct: number }[]
}

export interface Profile {
  symbol: string; code: string; name: string; sector: string; board_cn: string; exchange: string
  float_shares: number; total_shares: number | null; listing_date: string | null; ipo_price: number | null
  bps: number | null; eps: number | null; controller: string | null
  holders_count: number | null; holders_count_date: string | null
  top_float_holders: { name: string; shares: number; pct: number }[]
  source: string | null; plans: { kind: string; detail: string; date: string }[]
}

export interface NewsItem { symbol: string; name: string; time: string; title: string; impact: '利好' | '利空' | '公告' | string; date: string }

export interface FillEvent extends FillRec { type: 'fill' }
export interface RegEvent extends RegCase { type: 'regulation' }
export type UserEvent = FillEvent | RegEvent | { type: string; [k: string]: unknown }

export interface Frame {
  type: 'frame'; status: Status; quote: Quote; ticks: Tick[]; minute_tail: MinutePoint[]
  account: Account; list: ListRow[]; events: UserEvent[]
}
