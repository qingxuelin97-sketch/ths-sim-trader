import { Fragment, useCallback, useEffect, useState } from 'react'
import { api } from '../api'
import { Group } from '../shell/Dialogs'
import { useSim } from '../store'

interface RuleItem {
  key: string; title: string; rule: string; source: string; kind: string; value: string; limit: string
  usage: number | null; status: 'ok' | 'warn' | 'breach' | 'info'; note: string
}
interface RuleCardData {
  ok: boolean; role_id: string; symbol: string | null; kind_cn: string; breach: number; warn: number
  account: { name: string; short: string; tier_name: string; equity: number; owner: string }
  groups: { title: string; items: RuleItem[] }[]
  legend: Record<string, string>
}

const ST_CN: Record<string, string> = { ok: '正常', warn: '接近', breach: '触发', info: '' }
const KIND_CLS: Record<string, string> = {
  法律: 'red', 部门规章: 'red', 交易所规则: 'blue', 监管口径: 'blue', 合同约定: 'orange', 行业惯例: 'orange', 模拟假设: '',
}

function Usage({ u, status }: { u: number | null; status: string }) {
  if (u === null || u === undefined) return <span className="w-dim">—</span>
  const pct = Math.max(0, u * 100)
  const lvl = status === 'breach' ? 'danger' : status === 'warn' ? 'warn' : 'ok'
  return (
    <span className="rcu">
      <span className="meter rcu-m"><i className={lvl} style={{ width: `${Math.min(100, Math.max(1, pct))}%` }} /></span>
      <span className="num rcu-t">{pct >= 1000 ? '>999' : pct.toFixed(pct < 10 ? 1 : 0)}%</span>
    </span>
  )
}

/** 规则卡：当前身份 × 当前股票适用的每一条约束 —— 出处、当前值、上限、实时用量 */
export function RuleCardView() {
  const { sym } = useSim()
  const [data, setData] = useState<RuleCardData | null>(null)
  const [err, setErr] = useState('')
  const [open, setOpen] = useState<string | null>(null)
  const load = useCallback(() => {
    api.x<RuleCardData>('rulecard', { symbol: sym || '' })
      .then((d) => { setData(d); setErr('') })
      .catch((e) => setErr(String(e?.message ?? e)))
  }, [sym])
  useEffect(() => {
    load()
    const t = setInterval(load, 2000)
    return () => clearInterval(t)
  }, [load])
  if (err && !data) return <div className="w-empty">规则卡加载失败：{err}</div>
  if (!data) return <div className="w-empty">正在加载规则卡…</div>
  return (
    <div className="w-stack">
      <div className="rc-head">
        <b>{data.account.name}</b>
        <span className="tag blue">{data.account.tier_name}</span>
        <span className="tag">{data.kind_cn}</span>
        <span className="w-dim">账户号 {data.account.owner}</span>
        <span className="rc-fill" />
        {data.breach > 0 && <span className="tag red">{data.breach} 项已触发</span>}
        {data.warn > 0 && <span className="tag orange">{data.warn} 项接近上限</span>}
        {!data.breach && !data.warn && <span className="tag green">全部正常</span>}
      </div>
      {data.groups.map((g) => (
        <Group key={g.title} title={g.title}>
          <table className="dt num rc-tbl">
            <thead>
              <tr>
                <th className="l" style={{ width: '20%' }}>规则</th>
                <th className="l">当前</th>
                <th className="l">上限</th>
                <th className="l" style={{ width: 130 }}>用量</th>
                <th className="c" style={{ width: 46 }}>状态</th>
                <th className="l" style={{ width: '26%' }}>出处</th>
              </tr>
            </thead>
            <tbody>
              {g.items.map((it) => (
                <Fragment key={it.key}>
                  <tr className="open" onClick={() => setOpen(open === it.key ? null : it.key)} title="点击查看规则原文要点">
                    <td className="l"><b>{it.title}</b></td>
                    <td className="l">{it.value || <span className="w-dim">—</span>}</td>
                    <td className="l">{it.limit || <span className="w-dim">—</span>}</td>
                    <td className="l"><Usage u={it.usage} status={it.status} /></td>
                    <td className={`c st-${it.status === 'breach' ? 'bad' : it.status === 'warn' ? 'warn' : 'ok'}`}>{ST_CN[it.status]}</td>
                    <td className="l dt-msg"><span className={`tag ${KIND_CLS[it.kind] ?? ''}`}>{it.kind}</span> {it.source}</td>
                  </tr>
                  {open === it.key && (
                    <tr className="rc-x">
                      <td colSpan={6} className="l wrap">
                        <div>{it.rule}</div>
                        {it.note && <div className="w-dim">说明：{it.note}</div>}
                      </td>
                    </tr>
                  )}
                </Fragment>
              ))}
            </tbody>
          </table>
        </Group>
      ))}
      <div className="w-dim rc-legend">
        出处分级：{Object.entries(data.legend).map(([k, v]) => <span key={k}><span className={`tag ${KIND_CLS[k] ?? ''}`}>{k}</span>{v}　</span>)}
      </div>
    </div>
  )
}
