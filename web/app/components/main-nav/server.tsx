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
  const initialDetailSidebarMode = parseDetailSidebarMode(Cookies.get(DETAIL_SIDEBAR_COOKIE_NAME))

  return (
    <MainNavLayoutClient
      detailSidebar={detailSidebar}
      initialDetailSidebarMode={initialDetailSidebarMode}
    >
      {children}
    </MainNavLayoutClient>
  )
}
