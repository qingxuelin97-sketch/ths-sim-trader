import { RoleHall } from '../components/RoleHallModal'
import { Tabs } from '../shell/Dialogs'
import { RoleConsole } from '../views/ProDeskView'
import { RuleCardView } from './RuleCard'

type T = 'card' | 'hall' | 'console'

/** 身份中心：规则卡（当前身份 × 当前股票，带出处与实时用量）+ 身份账户 + 控制台 */
export function RoleCenter({ tab, onTab }: { tab?: string; onTab: (t: string) => void }) {
  const t: T = tab === 'console' ? 'console' : tab === 'hall' ? 'hall' : 'card'
  return (
    <div className="w-stack">
      <Tabs<T> value={t} onChange={onTab} tabs={[['card', '规则卡'], ['hall', '身份账户'], ['console', '控制台']]} />
      {t === 'card' && <RuleCardView />}
      {t === 'hall' && <RoleHall onChosen={() => onTab('card')} />}
      {t === 'console' && <RoleConsole onHall={() => onTab('hall')} />}
    </div>
  )
}
