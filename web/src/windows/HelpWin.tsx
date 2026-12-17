import { Tabs } from '../shell/Dialogs'

const KEYS: [string, string][] = [
  ['数字 / 字母', '键盘精灵：输入代码、名称或拼音首字母，↑↓ 选择，Enter 打开'],
  ['F1', '买入（交易面板）'],
  ['F2', '卖出（交易面板）'],
  ['F3', '撤单'],
  ['F4', '查询（资金股份）'],
  ['F5', '分时 / K 线切换'],
  ['F6', '自选股'],
  ['F10', '个股资料'],
  ['F12', '显示 / 隐藏交易面板'],
  ['Enter', '报价表中打开选中股票'],
  ['Esc', '关闭窗口 / 取消光标 / 返回报价表'],
  ['↑ ↓', '报价表移动选中行；分时图切换上一只/下一只；K 线图放大/缩小'],
  ['PgUp PgDn', '报价表翻页；个股页切换上一只/下一只'],
  ['Home End', '报价表跳到首行 / 末行'],
  ['← →', '个股图表移动十字光标'],
  ['Insert / Delete', '加入 / 删除自选股'],
  ['06 / 60 / 61 / 63 / 68', '自选股 / 沪深京A股、上证A股、深证A股、科创板涨幅排名（键盘精灵输入后回车）'],
  ['05 / 10 / 66', '分时K线切换 / 个股资料 / 持仓股'],
]

export function HelpWin({ tab, onTab }: { tab?: string; onTab: (t: string) => void }) {
  const t = tab === 'about' ? 'about' : 'keys'
  return (
    <div className="w-stack">
      <Tabs<'keys' | 'about'> value={t} onChange={onTab} tabs={[['keys', '快捷键'], ['about', '关于']]} />
      {t === 'keys' ? (
        <table className="dt">
          <thead><tr><th className="l" style={{ width: 170 }}>按键</th><th className="l">功能</th></tr></thead>
          <tbody>{KEYS.map(([k, v]) => <tr key={k}><td className="l"><b>{k}</b></td><td className="l wrap">{v}</td></tr>)}</tbody>
        </table>
      ) : (
        <div className="about">
          <p><b>模拟炒股</b> —— 全市场 A 股（沪/深/京，含 ST）与部分美股的高拟真模拟交易终端。</p>
          <p>行情由模拟撮合引擎实时生成：逐笔成交、五档盘口、集合竞价、价格笼子、涨跌停、T+1、异常交易监管均按交易所规则模拟。资金为虚拟资金。</p>
          <p>多身份：公募经理、ETF 管理员、量化管理员、对冲私募、主力/游资、做市商，各有 3 档资金规模与专属工具、合规红线。</p>
        </div>
      )}
    </div>
  )
}
