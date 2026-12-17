import { RoleHall } from '../components/RoleHallModal'
import { Tabs } from '../shell/Dialogs'
import { RoleConsole } from '../views/ProDeskView'

/** 身份中心：身份选择（6 身份 × 3 档资金）+ 合规与控制台 */
export function RoleCenter({ tab, onTab }: { tab?: string; onTab: (t: string) => void }) {
  const t = tab === 'console' ? 'console' : 'hall'
  return (
    <div className="w-stack">
      <Tabs<'hall' | 'console'> value={t} onChange={onTab} tabs={[['hall', '身份选择'], ['console', '合规与控制台']]} />
      {t === 'hall' ? <RoleHall onChosen={() => onTab('console')} /> : <RoleConsole onHall={() => onTab('hall')} />}
    </div>
  )
}
