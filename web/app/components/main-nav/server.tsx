import type { ReactNode } from 'react'
import Cookies from 'js-cookie'
import {
  DETAIL_SIDEBAR_COOKIE_NAME,
  parseDetailSidebarMode,
} from '@/app/components/detail-sidebar/cookie'
import MainNavLayoutClient from './main-nav-layout'

export default function MainNavLayout({
  children,
  detailSidebar,
}: {
  children: ReactNode
  detailSidebar?: ReactNode
}) {
  const cookieVal =
    typeof document !== 'undefined' ? Cookies.get(DETAIL_SIDEBAR_COOKIE_NAME) : undefined
  const initialDetailSidebarMode = parseDetailSidebarMode(cookieVal)

  return (
    <MainNavLayoutClient
      detailSidebar={detailSidebar}
      initialDetailSidebarMode={initialDetailSidebarMode}
    >
      {children}
    </MainNavLayoutClient>
  )
}
