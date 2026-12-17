import type { ReactNode } from 'react'
import { useSim } from '../store'
import { IcoBuy, IcoCancel, IcoF10, IcoFlow, IcoHold, IcoKline, IcoMinute, IcoQuote, IcoRole, IcoSearch, IcoSell, IcoWatch } from './Icons'
import { SearchBox } from './KeySprite'

function TB({ icon, label, on, onClick, title }: { icon: ReactNode; label: string; on?: boolean; onClick: () => void; title?: string }) {
  return (
    <button className={`tb-b ${on ? 'on' : ''}`} onClick={onClick} title={title ?? label}>
      {icon}<span>{label}</span>
    </button>
  )
}

/** 工具栏：自选 | 行情 | 分时 | K线 | F10 | 资金 | 买入 | 卖出 | 撤单 | 持仓 | 身份  + 搜索框 */
export function Toolbar() {
  const {
    page, board, chartMode, infoTab, sym, tradeOpen, tradeTab,
    setBoard, openStock, setInfoTab, openTrade, openWin,
  } = useSim()
  const isK = chartMode !== 'min' && chartMode !== 'min5'
  return (
    <div className="toolbar">
      <TB icon={<IcoWatch />} label="自选" title="自选股 (F6)" on={page === 'list' && board === 'watch'} onClick={() => setBoard('watch')} />
      <TB icon={<IcoQuote />} label="行情" title="沪深京A股行情报价" on={page === 'list' && board !== 'watch'} onClick={() => setBoard(board === 'watch' ? 'all' : board)} />
      <i className="tb-sep" />
      <TB icon={<IcoMinute />} label="分时" title="分时走势 (F5)" on={page === 'stock' && !isK} onClick={() => openStock(sym, 'min')} />
      <TB icon={<IcoKline />} label="K线" title="日K线 (F5 切换)" on={page === 'stock' && isK} onClick={() => openStock(sym, isK ? chartMode : 'day')} />
      <TB icon={<IcoF10 />} label="F10" title="个股资料 (F10)" on={page === 'stock' && infoTab === 'zhi'} onClick={() => { openStock(sym); setInfoTab('zhi') }} />
      <TB icon={<IcoFlow />} label="资金" title="资金流向" on={page === 'stock' && infoTab === 'zi'} onClick={() => { openStock(sym); setInfoTab('zi') }} />
      <i className="tb-sep" />
      <TB icon={<IcoBuy />} label="买入" title="买入 (F1)" on={tradeOpen && tradeTab === 'buy'} onClick={() => openTrade('buy')} />
      <TB icon={<IcoSell />} label="卖出" title="卖出 (F2)" on={tradeOpen && tradeTab === 'sell'} onClick={() => openTrade('sell')} />
      <TB icon={<IcoCancel />} label="撤单" title="撤单 (F3)" on={tradeOpen && tradeTab === 'cancel'} onClick={() => openTrade('cancel')} />
      <TB icon={<IcoHold />} label="持仓" title="资金股份 (F4)" on={tradeOpen && tradeTab === 'funds'} onClick={() => openTrade('funds')} />
      <TB icon={<IcoRole />} label="身份" title="身份中心" onClick={() => openWin('role')} />
      <div className="tb-fill" />
      <div className="tb-search">
        <IcoSearch />
        <SearchBox placeholder="代码/名称/拼音" />
      </div>
    </div>
  )
}
