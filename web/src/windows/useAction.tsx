import { useState } from 'react'
import { useSim } from '../store'

/** 窗口里的业务按钮：成功 → 右下角提示；被后端拒绝 → 同花顺式提示框 */
export function useAction() {
  const { toast, alert, refreshTrading, refreshWorkbench } = useSim()
  const [busy, setBusy] = useState(false)
  const run = async (fn: () => Promise<any>, okTitle: string, failTitle = '操作失败') => {
    setBusy(true)
    try {
      const r = await fn()
      toast('ok', okTitle, r?.msg || '')
      refreshTrading()
      refreshWorkbench()
      return true
    } catch (e: any) {
      await alert(<><div>{failTitle}：</div><div className="msg-strong">{e?.message ?? String(e)}</div></>, { title: '提示', icon: 'error' })
      return false
    } finally {
      setBusy(false)
    }
  }
  return { run, busy }
}
