/* 工具栏 16px 小图标（同花顺 PC 风格：彩色线框小图） */
import type { ReactNode } from 'react'

const S = ({ children }: { children: ReactNode }) => (
  <svg width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true">{children}</svg>
)

export const IcoWatch = () => (
  <S><path d="M8 1.6l1.9 4 4.3.5-3.2 2.9.9 4.3L8 11.1 4.1 13.3l.9-4.3L1.8 6.1l4.3-.5z" fill="#F5B300" stroke="#C98A00" strokeWidth=".8" strokeLinejoin="round" /></S>
)
export const IcoQuote = () => (
  <S>
    <rect x="1.5" y="2.5" width="13" height="11" fill="#fff" stroke="#3C6FBE" />
    <path d="M1.5 5.5h13M1.5 8.5h13M1.5 11h13M5.5 2.5v11" stroke="#3C6FBE" strokeWidth=".8" />
  </S>
)
export const IcoMinute = () => (
  <S>
    <rect x="1.5" y="1.5" width="13" height="13" fill="#fff" stroke="#8A8A8A" />
    <path d="M2.5 10l2.5-3 2 2 3-5 3.5 4" stroke="#1E5BC6" strokeWidth="1.3" fill="none" />
    <path d="M2.5 9l3-1 2.5.5 2.5-1.5 3.5 1" stroke="#F5A623" strokeWidth="1" fill="none" />
  </S>
)
export const IcoKline = () => (
  <S>
    <path d="M4 2v12M8 4v9M12 1.5v10" stroke="#555" strokeWidth=".9" />
    <rect x="2.5" y="5" width="3" height="6" fill="#fff" stroke="#E4393C" />
    <rect x="6.5" y="6" width="3" height="4" fill="#009944" />
    <rect x="10.5" y="3" width="3" height="6" fill="#fff" stroke="#E4393C" />
  </S>
)
export const IcoF10 = () => (
  <S>
    <path d="M3 1.5h7l3 3v10H3z" fill="#fff" stroke="#6B6B6B" />
    <text x="8" y="12" textAnchor="middle" fontSize="6.2" fontWeight="700" fill="#1E5BC6" fontFamily="Arial">F10</text>
  </S>
)
export const IcoFlow = () => (
  <S>
    <circle cx="8" cy="8" r="6.3" fill="#FFF6E5" stroke="#E08A00" />
    <path d="M5.2 6.2h5.6M5.2 9h5.6M8 6.2v5.3M6 3.8L8 6l2-2.2" stroke="#E08A00" strokeWidth="1.1" fill="none" />
  </S>
)
export const IcoBuy = () => (
  <S>
    <rect x="1.5" y="1.5" width="13" height="13" rx="1" fill="#E4393C" />
    <text x="8" y="12" textAnchor="middle" fontSize="9.5" fontWeight="700" fill="#fff">买</text>
  </S>
)
export const IcoSell = () => (
  <S>
    <rect x="1.5" y="1.5" width="13" height="13" rx="1" fill="#2F6FDB" />
    <text x="8" y="12" textAnchor="middle" fontSize="9.5" fontWeight="700" fill="#fff">卖</text>
  </S>
)
export const IcoCancel = () => (
  <S>
    <rect x="1.5" y="1.5" width="13" height="13" rx="1" fill="#fff" stroke="#8A8A8A" />
    <path d="M5 5l6 6M11 5l-6 6" stroke="#D04040" strokeWidth="1.6" />
  </S>
)
export const IcoHold = () => (
  <S>
    <rect x="1.5" y="4.5" width="13" height="9" rx="1" fill="#F3E3C8" stroke="#9A6B2E" />
    <path d="M5.5 4.5V3h5v1.5M1.5 8h13" stroke="#9A6B2E" />
  </S>
)
export const IcoRole = () => (
  <S>
    <circle cx="8" cy="5.2" r="3" fill="#EADCF8" stroke="#7A4FB5" />
    <path d="M2.5 14.5c.6-3.2 2.8-4.8 5.5-4.8s4.9 1.6 5.5 4.8" fill="#EADCF8" stroke="#7A4FB5" />
  </S>
)
export const IcoSearch = () => (
  <svg width="13" height="13" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <circle cx="7" cy="7" r="4.6" stroke="#777" strokeWidth="1.5" />
    <path d="M10.5 10.5L14 14" stroke="#777" strokeWidth="1.6" />
  </svg>
)

/* 消息框图标（32px，Windows 经典对话框风格） */
export function MsgIconSvg({ kind }: { kind: 'info' | 'warn' | 'error' | 'question' }) {
  if (kind === 'error') {
    return (
      <svg width="32" height="32" viewBox="0 0 32 32" aria-hidden="true">
        <circle cx="16" cy="16" r="14" fill="#E0433C" />
        <path d="M10.5 10.5l11 11M21.5 10.5l-11 11" stroke="#fff" strokeWidth="3" strokeLinecap="round" />
      </svg>
    )
  }
  if (kind === 'warn') {
    return (
      <svg width="32" height="32" viewBox="0 0 32 32" aria-hidden="true">
        <path d="M16 3L30 28H2z" fill="#F7C600" stroke="#B88F00" strokeWidth="1" strokeLinejoin="round" />
        <path d="M16 11v9" stroke="#222" strokeWidth="3" strokeLinecap="round" />
        <circle cx="16" cy="24" r="1.8" fill="#222" />
      </svg>
    )
  }
  if (kind === 'question') {
    return (
      <svg width="32" height="32" viewBox="0 0 32 32" aria-hidden="true">
        <circle cx="16" cy="16" r="14" fill="#2F6FDB" />
        <text x="16" y="22.5" textAnchor="middle" fontSize="19" fontWeight="700" fill="#fff" fontFamily="Arial">?</text>
      </svg>
    )
  }
  return (
    <svg width="32" height="32" viewBox="0 0 32 32" aria-hidden="true">
      <circle cx="16" cy="16" r="14" fill="#2F6FDB" />
      <text x="16" y="23" textAnchor="middle" fontSize="19" fontWeight="700" fill="#fff" fontFamily="Georgia,serif">i</text>
    </svg>
  )
}
