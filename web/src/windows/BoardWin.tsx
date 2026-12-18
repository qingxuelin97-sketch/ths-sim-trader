import { useEffect, useState } from 'react'
import { api, fmt } from '../api'
import { Group, Tabs } from '../shell/Dialogs'
import { useSim } from '../store'
import { KV } from '../views/ProDeskView'
import { useAction } from './useAction'

/* 董事会与考核：所在机构的考核（周例会/投委会/董事会）、季度目标、成就称号、随机事件（虚构）、上市公司控制权 */

type BTab = 'review' | 'targets' | 'ach' | 'events' | 'control'

interface Metric { ret: number; bench: number; alpha: number; max_dd: number; breaches: number; reg: number; nav: number; stock_pct: number; mood: number; coverage: number; net_flow: number }
interface Career {
  role_id: string; org: string; institution: boolean; status: string; generation: number; pace: string
  pace_options: { key: string; label: string }[]; events_on: boolean; title: string; points: number
  next_title: { name: string; points: number } | null; tier: number; tier_name: string; bonus_total: number
  auth: { single_pct: number; gross_pct: number; note: string; default_single: number; default_gross: number }
  warnings: number; next_meetings: { kind: string; in_days: number }[]
  current: Record<'week' | 'month' | 'quarter', Metric>
  targets: { start: string; days_left: number; items: { label: string; unit: string; goal: number; up: boolean; value: number; done: boolean }[] }
  reviews: { meeting: string; date: string; from: string; days: number; score: number; grade: string; actions: string[] }[]
  achievements: { key: string; name: string; desc: string; unlocked: boolean; date?: string; detail?: string }[]
  events: { id: string; title: string; detail: string; date: string; status: string; outcome: string; fiction: string
    choices: { key: string; label: string; desc: string }[] }[]
  inbox: { date: string; time: string; title: string; body: string; level: string }[]
  fiction_note: string
}
interface Meeting { id: string; kind: string; convener: string; notice: string; date: string; status: string; solicit: number
  agenda: { label: string; by: string }[]; result: null | { user_share: number; frozen_shares: number; items: { label: string; rule: string; for_pct: number; passed: boolean; seats_won: number }[] } }
interface Company {
  symbol: string; name: string; pct: number; holding: number; total: number; frozen: number; votes: number
  controller: string; incumbent_pct: number; allies: { name: string; shares: number }[]
  board: { non: { incumbent: number; user: number }; ind: { incumbent: number; user: number } }
  control: string; control_date: string | null; lock_until: string | null; charter_cumulative: boolean; term_end_year: number
  meetings: Meeting[]; requests: { date: string; seats: number; status: string; reply_by: string; history: string[] }[]
  offers: { date: string; end: string; pct: number; qty: number; price: number; status: string; accepted: number }[]
  max_paid_6m: number; rights: { pct: number; name: string; ok: boolean; basis: string; held_days?: number }[]
  log: { date: string; text: string }[]
}
interface Control { companies: Company[]; assumptions: string }

const GRADE_CLS: Record<string, string> = { 优秀: 'up', 良好: 'up', 合格: '', 警告: 'down', 不合格: 'down' }
const pct = (v: number | undefined, d = 2) => (v === undefined || v === null ? '--' : `${v > 0 ? '+' : ''}${v.toFixed(d)}%`)

export function BoardWin({ tab }: { tab?: string }) {
  const { account } = useSim()
  const [t, setT] = useState<BTab>((['review', 'targets', 'ach', 'events', 'control'].includes(tab ?? '') ? tab : 'review') as BTab)
  const [c, setC] = useState<Career | null>(null)
  const [err, setErr] = useState('')
  const [tick, setTick] = useState(0)
  const role = account?.role
  useEffect(() => {
    let live = true
    const load = () => api.x<Career>('career', { role })
      .then((r) => { if (live) { setC(r); setErr('') } })
      .catch((e) => { if (live) setErr(e?.message ?? String(e)) })
    void load()
    const h = window.setInterval(load, 3000)
    return () => { live = false; window.clearInterval(h) }
  }, [role, tick])
  useEffect(() => { api.x('career', { role, action: 'read' }, true).catch(() => {}) }, [role])
  const reload = () => setTick((n) => n + 1)
  if (err && !c) return <div className="w-empty">{err}</div>
  if (!c) return <div className="w-empty">正在读取…</div>
  const open = c.events.filter((e) => e.status === 'open').length
  return (
    <div className="w-stack">
      <Head c={c} reload={reload} />
      <Tabs<BTab> value={t} onChange={setT} tabs={[
        ['review', c.institution ? '机构考核' : '个人复盘'], ['targets', '季度目标'], ['ach', `成就与称号（${c.achievements.filter((a) => a.unlocked).length}）`],
        ['events', `事件${open ? `（待处理 ${open}）` : ''}`], ['control', '上市公司控制权'],
      ]} />
      {t === 'review' && <ReviewTab c={c} />}
      {t === 'targets' && <TargetsTab c={c} />}
      {t === 'ach' && <AchTab c={c} />}
      {t === 'events' && <EventsTab c={c} reload={reload} />}
      {t === 'control' && <ControlTab />}
    </div>
  )
}

function Head({ c, reload }: { c: Career; reload: () => void }) {
  const { run, busy } = useAction()
  const meet = c.next_meetings.map((m) => `${m.kind} ${m.in_days} 日后`).join(' · ')
  const authTight = c.auth.single_pct < c.auth.default_single || c.auth.gross_pct < c.auth.default_gross
  return (
    <>
      {c.status === 'dismissed' && (
        <div className="note red">
          你已被{c.org}解聘，账户由公司接管，不能再下单。
          <button className="btn btn-def" style={{ marginLeft: 10 }} disabled={busy}
            onClick={() => run(() => api.x('career', { role: c.role_id, action: 'rehire' }, true), '已重新入职').then(reload)}>
            重新入职（从最低档位开始，保留成就与履历）
          </button>
        </div>
      )}
      <KV cols={6} items={[
        [c.institution ? '所在机构' : '身份', c.org],
        ['称号', `${c.title}（${c.points} 分）`],
        ['下一称号', c.next_title ? `${c.next_title.name}（${c.next_title.points} 分）` : '已到顶'],
        ['产品档位', c.tier_name],
        ['累计奖金', c.institution ? fmt.cash(c.bonus_total) : '--'],
        ['投资授权', c.institution ? `单票 ≤ ${c.auth.single_pct}%${c.role_id !== 'public_fund' ? ` · 仓位 ≤ ${c.auth.gross_pct}%` : ''}` : '无', authTight ? 'down' : ''],
      ]} />
      <div className="btn-row wrap">
        <span className="w-dim">考核节奏</span>
        <select className="ot-in" style={{ width: 230 }} value={c.pace} disabled={busy}
          onChange={(e) => run(() => api.x('career', { role: c.role_id, action: 'pace', pace: e.target.value }, true), '已切换考核节奏').then(reload)}>
          {c.pace_options.map((o) => <option key={o.key} value={o.key}>{o.label}</option>)}
        </select>
        <span className="w-dim">{meet}</span>
        <span className="w-dim" style={{ marginLeft: 'auto' }}>第 {c.generation} 次入职{c.warnings ? ` · 连续警告 ${c.warnings} 次` : ''}</span>
      </div>
    </>
  )
}

function ReviewTab({ c }: { c: Career }) {
  const rows: [string, Metric][] = [['本周期（周）', c.current.week], ['本周期（月）', c.current.month], ['本季度', c.current.quarter]]
  return (
    <>
      <Group title={c.institution ? '当前考核期表现' : '当前周期表现'}>
        <table className="dt num">
          <thead><tr><th className="l">周期</th><th>收益</th><th>沪深300</th><th>超额</th><th>最大回撤</th><th>合规违规</th><th>监管措施</th>{c.institution && <th>出资人满意度</th>}</tr></thead>
          <tbody>
            {rows.map(([k, x]) => (
              <tr key={k}>
                <td className="l">{k}</td><td className={x.ret > 0 ? 'up' : x.ret < 0 ? 'down' : ''}>{pct(x.ret)}</td><td>{pct(x.bench)}</td>
                <td className={x.alpha > 0 ? 'up' : x.alpha < 0 ? 'down' : ''}>{pct(x.alpha)}</td><td>{x.max_dd.toFixed(2)}%</td>
                <td>{x.breaches}</td><td>{x.reg ? '有' : '无'}</td>{c.institution && <td>{x.mood.toFixed(0)}</td>}
              </tr>
            ))}
          </tbody>
        </table>
      </Group>
      <Group title={`考核记录（${c.reviews.length}）`}>
        <div className="dt-wrap" style={{ maxHeight: 300 }}>
          <table className="dt num">
            <thead><tr><th className="l">日期</th><th className="l">会议</th><th className="l">考核期</th><th>评分</th><th className="l">结论</th><th className="l">处理</th></tr></thead>
            <tbody>
              {c.reviews.map((r, i) => (
                <tr key={i}>
                  <td className="l">{r.date}</td><td className="l">{r.meeting}</td><td className="l">{r.from} 起 {r.days} 日</td>
                  <td>{r.score.toFixed(1)}</td><td className={`l ${GRADE_CLS[r.grade] ?? ''}`}>{r.grade}</td>
                  <td className="l dt-msg">{r.actions.join('；') || '--'}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {c.reviews.length === 0 && <div className="dt-empty">还没有召开过考核会议</div>}
        </div>
        <div className="stmt-note">{c.institution
          ? '周例会只做反馈；投委会可收紧或恢复投资授权（买入时按授权检查）；董事会发奖金、升降档位，连续不合格会被解聘。'
          : '独立操盘没有董事会：周期复盘只记录成绩和称号；资金方的配资压力见「资金与杠杆」。'}{' '}{c.fiction_note}</div>
      </Group>
    </>
  )
}

function TargetsTab({ c }: { c: Career }) {
  const tg = c.targets
  return (
    <Group title={`本季度目标（${tg.start} 起，剩余 ${tg.days_left} 个交易日）`}>
      <table className="dt num">
        <thead><tr><th className="l">目标</th><th>要求</th><th>当前</th><th className="l">状态</th></tr></thead>
        <tbody>
          {tg.items.map((it, i) => (
            <tr key={i}>
              <td className="l">{it.label}</td>
              <td>{it.up ? '≥' : '≤'} {it.goal}{it.unit}</td>
              <td>{it.value?.toFixed(2)}{it.unit}</td>
              <td className={`l ${it.done ? 'up' : 'down'}`}>{it.done ? '达成' : '未达成'}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="stmt-note">季度目标在季度董事会（或季度复盘）时结算：每完成一项加 4 分，全部完成解锁「季度全勤」。目标随考核节奏按季度长度折算。</div>
    </Group>
  )
}

function AchTab({ c }: { c: Career }) {
  return (
    <Group title={`成就（${c.achievements.filter((a) => a.unlocked).length}/${c.achievements.length}）· 当前称号：${c.title}`}>
      <div className="dt-wrap" style={{ maxHeight: 420 }}>
        <table className="dt">
          <thead><tr><th className="l">成就</th><th className="l">条件</th><th className="l">解锁</th></tr></thead>
          <tbody>
            {c.achievements.map((a) => (
              <tr key={a.key} className={a.unlocked ? '' : 'w-dim'}>
                <td className={`l ${a.unlocked ? 'up' : ''}`}>{a.unlocked ? '★ ' : '☆ '}{a.name}</td>
                <td className="l">{a.desc}</td>
                <td className="l">{a.unlocked ? `${a.date}${a.detail ? ` · ${a.detail}` : ''}` : '未解锁'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="stmt-note">每个成就 10 分；考核为优秀、良好也加分。称号按分数晋升。</div>
    </Group>
  )
}

function EventsTab({ c, reload }: { c: Career; reload: () => void }) {
  const { run, busy } = useAction()
  return (
    <>
      <div className="btn-row">
        <label className="w-dim"><input type="checkbox" checked={c.events_on} disabled={busy}
          onChange={(e) => run(() => api.x('career', { role: c.role_id, action: 'events', on: e.target.checked ? 1 : 0 }, true), e.target.checked ? '已开启随机事件' : '已关闭随机事件').then(reload)} /> 随机事件</label>
        <span className="w-dim">{c.fiction_note}</span>
      </div>
      <Group title="事件">
        <div className="dt-wrap" style={{ maxHeight: 300 }}>
          <table className="dt">
            <thead><tr><th className="l">日期</th><th className="l">事件</th><th className="l">内容</th><th className="l">处理</th></tr></thead>
            <tbody>
              {c.events.map((e) => (
                <tr key={e.id}>
                  <td className="l">{e.date}</td>
                  <td className="l"><span className="tag">{e.fiction}</span> {e.title}</td>
                  <td className="l dt-msg">{e.detail}</td>
                  <td className="l">
                    {e.status === 'open' ? (
                      <span className="btn-row tight">
                        {e.choices.map((ch) => (
                          <button key={ch.key} className="btn sm" title={ch.desc} disabled={busy}
                            onClick={() => run(() => api.x('career', { role: c.role_id, action: 'respond', id: e.id, choice: ch.key }, true), `已选择：${ch.label}`).then(reload)}>{ch.label}</button>
                        ))}
                      </span>
                    ) : <span className="dt-msg">{e.outcome || (e.status === 'chosen' ? '已决定，待到期执行' : '已处理')}</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {c.events.length === 0 && <div className="dt-empty">暂无事件</div>}
        </div>
      </Group>
      <Group title="通知">
        <div className="dt-wrap" style={{ maxHeight: 200 }}>
          <table className="dt">
            <tbody>
              {c.inbox.map((n, i) => (
                <tr key={i}><td className="l" style={{ width: 130 }}>{n.date} {n.time}</td>
                  <td className={`l ${n.level === 'error' ? 'down' : n.level === 'ok' ? 'up' : ''}`}>{n.title}</td><td className="l dt-msg">{n.body}</td></tr>
              ))}
            </tbody>
          </table>
          {c.inbox.length === 0 && <div className="dt-empty">暂无通知</div>}
        </div>
      </Group>
    </>
  )
}

function ControlTab() {
  const { sym, quote } = useSim()
  const { run, busy } = useAction()
  const [d, setD] = useState<Control | null>(null)
  const [sel, setSel] = useState<string>('')
  const [seats, setSeats] = useState('3')
  const [offerPct, setOfferPct] = useState('5')
  const [offerPx, setOfferPx] = useState('')
  const [tick, setTick] = useState(0)
  useEffect(() => {
    let live = true
    const load = () => api.x<Control>('control', {}).then((r) => { if (live) setD(r) }).catch(() => {})
    void load()
    const h = window.setInterval(load, 4000)
    return () => { live = false; window.clearInterval(h) }
  }, [tick])
  const reload = () => setTick((n) => n + 1)
  const list = d?.companies ?? []
  const cur = list.find((x) => x.symbol === sel) ?? list[0]
  const act = (body: Record<string, unknown>, ok: string) => run(() => api.x('control', { symbol: cur?.symbol, ...body }, true), ok).then(reload)
  return (
    <>
      <div className="btn-row wrap">
        <span className="w-dim">持股 1% 以上的公司会自动建立股东档案；也可以先为当前股票建立档案查看门槛。</span>
        <button className="btn" disabled={busy || !sym} onClick={() => run(() => api.x('control', { symbol: sym }), `已建立 ${quote?.name ?? sym} 股东档案`).then(() => { setSel(sym); reload() })}>
          查看 {quote?.name ?? sym}
        </button>
        {list.length > 1 && (
          <select className="ot-in" style={{ width: 160 }} value={cur?.symbol} onChange={(e) => setSel(e.target.value)}>
            {list.map((x) => <option key={x.symbol} value={x.symbol}>{x.name}（{x.pct.toFixed(2)}%）</option>)}
          </select>
        )}
      </div>
      {!cur ? <div className="w-empty">还没有股东档案</div> : (
        <>
          <KV cols={6} items={[
            ['公司', `${cur.name} ${cur.symbol.slice(2)}`],
            ['你方合计持股', `${cur.pct.toFixed(3)}%`, cur.pct >= 5 ? 'up' : ''],
            ['有表决权股数', `${fmt.int(cur.votes)}${cur.frozen ? `（冻结 ${fmt.int(cur.frozen)}）` : ''}`, cur.frozen ? 'down' : ''],
            ['现任控股股东', `${cur.controller}（${cur.incumbent_pct.toFixed(2)}%${cur.allies.length ? ' + 一致行动人' : ''}）`],
            ['董事会（你方/9）', `${cur.board.non.user + cur.board.ind.user} 席`],
            ['控制权', cur.control === 'user' ? `你方（${cur.control_date}）` : '现任方', cur.control === 'user' ? 'up' : ''],
          ]} />
          {cur.lock_until && <div className="note">所持股份 {cur.lock_until} 前不得转让（证券法第七十五条）</div>}
          <Group title="持股门槛与权利（法规原文出处）">
            <table className="dt">
              <thead><tr><th>门槛</th><th className="l">权利 / 义务</th><th className="l">状态</th><th className="l">依据</th></tr></thead>
              <tbody>
                {cur.rights.map((r) => (
                  <tr key={r.pct}><td>{r.pct}%</td><td className="l">{r.name}</td>
                    <td className={`l ${r.ok ? 'up' : 'w-dim'}`}>{r.ok ? '已达到' : '未达到'}{r.pct === 10 && r.ok ? `（连续 ${r.held_days ?? 0} 日）` : ''}</td>
                    <td className="l dt-msg">{r.basis}</td></tr>
                ))}
              </tbody>
            </table>
          </Group>
          <Group title="股东会" extra={
            <span className="btn-row tight">
              <span className="w-dim">改选席位</span>
              <select className="ot-in" style={{ width: 52 }} value={seats} onChange={(e) => setSeats(e.target.value)}>
                {[1, 2, 3, 4, 5, 6].map((n) => <option key={n} value={n}>{n}</option>)}
              </select>
              <button className="btn sm" disabled={busy || cur.pct < 10} onClick={() => act({ action: 'request_egm', seats: Number(seats) }, '已提交临时股东会请求')}>请求召开临时股东会</button>
              <button className="btn sm" disabled={busy} onClick={() => act({ action: 'self_convene', seats: Number(seats) }, '已自行召集临时股东会')}>自行召集</button>
            </span>
          }>
            <table className="dt num">
              <thead><tr><th className="l">日期</th><th className="l">会议</th><th className="l">召集人</th><th className="l">议题</th><th className="l">结果</th><th className="l">操作</th></tr></thead>
              <tbody>
                {cur.meetings.map((mt) => (
                  <tr key={mt.id}>
                    <td className="l">{mt.date}</td><td className="l">{mt.kind}</td><td className="l">{mt.convener}</td>
                    <td className="l dt-msg">{mt.agenda.map((a) => a.label).join('；') || '常规议题'}</td>
                    <td className="l dt-msg">{mt.result ? `你方占出席表决权 ${(mt.result.user_share * 100).toFixed(1)}%；` + mt.result.items.map((it) => `${it.label}：${it.passed ? '通过' : '未通过'}（${it.rule}）${it.seats_won ? `，当选 ${it.seats_won} 席` : ''}`).join('；') : (mt.status === 'scheduled' ? `待召开${mt.solicit ? `，已征集 ${(mt.solicit * 100).toFixed(0)}% 散户表决权` : ''}` : '')}</td>
                    <td className="l">{mt.status === 'scheduled' && (
                      <span className="btn-row tight">
                        <button className="btn sm" disabled={busy || cur.pct < 1} onClick={() => act({ action: 'propose', meeting: mt.id, seats: Number(seats) }, '已提交临时提案')}>临时提案</button>
                        <button className="btn sm" disabled={busy || cur.pct < 1 || mt.solicit > 0} onClick={() => act({ action: 'solicit', meeting: mt.id }, '已公开征集投票权')}>征集投票权</button>
                      </span>
                    )}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {cur.requests.length > 0 && (
              <div className="stmt-note">请求记录：{cur.requests.map((r) => `${r.date} 改选 ${r.seats} 席 · ${r.status}${r.history.length ? `（${r.history.join('；')}）` : ''}`).join('　')}</div>
            )}
          </Group>
          <Group title="要约收购（持股 30% 后继续增持）" extra={
            <span className="btn-row tight">
              <span className="w-dim">比例%</span><input className="ot-in num" style={{ width: 50 }} value={offerPct} onChange={(e) => setOfferPct(e.target.value)} />
              <span className="w-dim">价格</span><input className="ot-in num" style={{ width: 70 }} value={offerPx} placeholder={cur.max_paid_6m ? `≥${cur.max_paid_6m.toFixed(2)}` : ''} onChange={(e) => setOfferPx(e.target.value)} />
              <button className="btn sm" disabled={busy} onClick={() => act({ action: 'tender', pct: Number(offerPct) / 100, price: Number(offerPx) }, '已发出要约')}>发出要约</button>
            </span>
          }>
            <table className="dt num">
              <thead><tr><th className="l">发出日</th><th className="l">期满日</th><th>比例</th><th>价格</th><th>预受股数</th><th className="l">状态</th></tr></thead>
              <tbody>{cur.offers.map((o, i) => (
                <tr key={i}><td className="l">{o.date}</td><td className="l">{o.end}</td><td>{(o.pct * 100).toFixed(1)}%</td><td>{o.price.toFixed(2)}</td><td>{fmt.int(o.accepted)}</td><td className="l">{o.status === 'open' ? '要约期内' : '已结算'}</td></tr>
              ))}</tbody>
            </table>
            {cur.offers.length === 0 && <div className="dt-empty">要约价不得低于前 6 个月内你买入该股的最高价{cur.max_paid_6m ? ` ${cur.max_paid_6m.toFixed(2)} 元` : ''}；比例不低于 5%；期限 30 日（收购管理办法第二十五、三十五、三十七条）</div>}
          </Group>
          <Group title="过程记录">
            <div className="dt-wrap" style={{ maxHeight: 180 }}>
              <table className="dt"><tbody>{cur.log.map((l, i) => <tr key={i}><td className="l" style={{ width: 90 }}>{l.date}</td><td className="l dt-msg">{l.text}</td></tr>)}</tbody></table>
            </div>
            <div className="stmt-note">{d?.assumptions}</div>
          </Group>
        </>
      )}
    </>
  )
}
