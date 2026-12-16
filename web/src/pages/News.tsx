import { api } from '../api'
import { usePoll } from '../hooks'
import { useSim } from '../store'
import { PageHead } from '../components/Chrome'
import { AlertList, ImpactTag, NewsList } from './Home'
import type { Nav, NewsTab } from './nav'

const TABS: { k: NewsTab; t: string }[] = [
  { k: 'news', t: '要闻' },
  { k: 'notice', t: '公告' },
  { k: 'alerts', t: '短线精灵' },
  { k: 'rules', t: '监管规则' },
]

export function NewsPage({ nav, sub, setSub }: { nav: Nav; sub: NewsTab; setSub: (t: NewsTab) => void }) {
  const { reg } = useSim()
  const news = usePoll(() => api.news(), [], 6000)
  const notices = (news ?? []).filter((n) => n.impact === '公告')
  const items = (news ?? []).filter((n) => n.impact !== '公告')
  return (
    <div className="page">
      <PageHead className="tabs-hd" left={
        <div className="hd-tabs">
          {TABS.map((t) => <span key={t.k} className={`hd-tab ${sub === t.k ? 'on' : ''}`} onClick={() => setSub(t.k)}>{t.t}</span>)}
        </div>
      } />
      <div className="page-body">
        {sub === 'news' && (
          <section className="card">
            <NewsList items={items} onOpen={nav.openStock} />
          </section>
        )}
        {sub === 'notice' && (
          <>
            <section className="card">
              <div className="card-hd"><h3>交易所公告</h3></div>
              {(reg?.announcements ?? []).length === 0 && <div className="empty sm">暂无异常波动公告</div>}
              <div className="news">
                {(reg?.announcements ?? []).map((a, i) => (
                  <div key={i} className="nw-row" onClick={() => nav.openStock(a.symbol)}>
                    <div className="nw-title">{a.name}：{a.kind}{a.suspend ? '（停牌核查）' : ''}</div>
                    <div className="nw-sub">{a.detail}</div>
                    <div className="nw-meta"><ImpactTag impact="公告" /><span className="num">{a.date}</span></div>
                  </div>
                ))}
              </div>
            </section>
            <section className="card">
              <div className="card-hd"><h3>公司公告</h3></div>
              <NewsList items={notices} onOpen={nav.openStock} />
            </section>
          </>
        )}
        {sub === 'alerts' && (
          <section className="card">
            <div className="card-hd"><h3>短线精灵</h3><span className="hint">盘中异动实时推送</span></div>
            <AlertList alerts={reg?.alerts ?? []} onOpen={nav.openStock} />
          </section>
        )}
        {sub === 'rules' && (
          <section className="card">
            <div className="card-hd"><h3>异常交易监控标准</h3></div>
            <div className="rules">
              {(reg?.rules ?? []).map((r) => (
                <div key={r.name} className="rule"><b>{r.name}</b><p>{r.rule}</p></div>
              ))}
            </div>
            <div className="foot-note">依据沪深交易所异常交易实时监控细则。触发后按「口头警示 → 书面警示 → 重点监控 → 限制交易」逐级处理，本账户的记录见「交易 › 查询 › 监管记录」。</div>
          </section>
        )}
      </div>
    </div>
  )
}
