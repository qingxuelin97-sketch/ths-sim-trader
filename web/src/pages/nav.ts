import type { TabKey } from '../components/Chrome'

export type TradeTab = 'buy' | 'sell' | 'cancel' | 'pos' | 'query'
export type NewsTab = 'news' | 'notice' | 'alerts' | 'rules'

export interface Nav {
  wide: boolean
  /** narrow: push the stock page; wide: select it in the middle column */
  openStock: (sym: string) => void
  /** open the trade page (narrow: pushed page; wide: right column) */
  openTrade: (tab: TradeTab, sym?: string, price?: number) => void
  openSearch: (init?: string) => void
  tab: (t: TabKey, sub?: NewsTab) => void
  back: () => void
}
