import type { SVGProps } from 'react'

type P = SVGProps<SVGSVGElement> & { size?: number }

const S = ({ size = 22, children, ...rest }: P & { children: React.ReactNode }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.7}
    strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" {...rest}>{children}</svg>
)

export const IconBack = (p: P) => <S {...p}><path d="M15 4.5 7.5 12l7.5 7.5" /></S>
export const IconSearch = (p: P) => <S {...p}><circle cx="10.8" cy="10.8" r="6.3" /><path d="m15.6 15.6 4.4 4.4" /></S>
export const IconClose = (p: P) => <S {...p}><path d="M6 6l12 12M18 6 6 18" /></S>
export const IconRight = (p: P) => <S {...p}><path d="m9.5 5.5 6.5 6.5-6.5 6.5" /></S>
export const IconDown = (p: P) => <S {...p}><path d="m6 9.5 6 6 6-6" /></S>
export const IconUp = (p: P) => <S {...p}><path d="m6 14.5 6-6 6 6" /></S>
export const IconPlus = (p: P) => <S {...p}><path d="M12 5v14M5 12h14" /></S>
export const IconMinus = (p: P) => <S {...p}><path d="M5 12h14" /></S>
export const IconPlay = (p: P) => <S {...p}><path d="M8 5.5v13l10.5-6.5z" fill="currentColor" stroke="none" /></S>
export const IconPause = (p: P) => <S {...p}><path d="M8 5.5v13M16 5.5v13" strokeWidth={2.6} /></S>
export const IconNext = (p: P) => <S {...p}><path d="M5.5 5.5v13l9-6.5z" fill="currentColor" stroke="none" /><path d="M18 5.5v13" strokeWidth={2.2} /></S>
export const IconFlag = (p: P) => <S {...p}><path d="M6 21V4M6 4h11l-2.5 4L17 12H6" /></S>
export const IconTriL = (p: P) => <S {...p}><path d="M15 6.5v11L7 12z" fill="currentColor" stroke="none" /></S>
export const IconTriR = (p: P) => <S {...p}><path d="M9 6.5v11L17 12z" fill="currentColor" stroke="none" /></S>
export const IconStar = ({ filled, ...p }: P & { filled?: boolean }) => (
  <S {...p}><path d="m12 3.6 2.6 5.3 5.8.8-4.2 4.1 1 5.8L12 16.9l-5.2 2.7 1-5.8-4.2-4.1 5.8-.8z" fill={filled ? 'currentColor' : 'none'} /></S>
)
export const IconSort = ({ dir, ...p }: P & { dir?: 'asc' | 'desc' | null }) => (
  <svg width={p.size ?? 10} height={(p.size ?? 10) * 1.4} viewBox="0 0 10 14" aria-hidden="true" className={p.className}>
    <path d="M5 1 9 5.6H1z" fill={dir === 'asc' ? 'currentColor' : '#c8c8c8'} />
    <path d="M5 13 1 8.4h8z" fill={dir === 'desc' ? 'currentColor' : '#c8c8c8'} />
  </svg>
)

// ------------------------------------------------------------------ tab bar
export const IconTabHome = (p: P) => <S {...p}><path d="M3.8 10.6 12 4l8.2 6.6" /><path d="M5.8 9.2V20h12.4V9.2" /><path d="M10 20v-5.2h4V20" /></S>
export const IconTabMarket = (p: P) => <S {...p}><rect x="3.5" y="4" width="17" height="16" rx="3" /><path d="m7 15 3.3-3.6 2.7 2.4L17.2 9" /></S>
export const IconTabWatch = (p: P) => <S {...p}><path d="m12 3.8 2.5 5.1 5.6.8-4 3.9.9 5.6-5-2.6-5 2.6.9-5.6-4-3.9 5.6-.8z" /></S>
export const IconTabTrade = (p: P) => <S {...p}><circle cx="12" cy="12" r="8.4" /><path d="m9 7.8 3 3.6 3-3.6M8.6 12.2h6.8M8.6 15h6.8M12 11.4V18" /></S>
export const IconTabNews = (p: P) => <S {...p}><rect x="5" y="3.6" width="14" height="16.8" rx="2.4" /><path d="M8.5 8.3h7M8.5 12h7M8.5 15.7h4.4" /></S>

/** generic app mark (a candlestick), not any vendor logo */
export const Mark = ({ size = 24 }: { size?: number }) => (
  <svg className="mark" width={size} height={size} viewBox="0 0 24 24" aria-hidden="true">
    <rect className="mk-bg" width="24" height="24" rx="6" />
    <path className="mk-s" d="M7.5 6v12M16.5 5v14" strokeWidth="1.4" strokeLinecap="round" fill="none" />
    <rect className="mk-f" x="5.6" y="9" width="3.8" height="6" rx=".8" />
    <rect className="mk-s" x="14.6" y="7.5" width="3.8" height="7.5" rx=".8" fill="none" strokeWidth="1.4" />
  </svg>
)
