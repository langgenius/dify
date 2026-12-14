import type { ReactNode } from 'react'
import {
  DETAIL_SIDEBAR_COOKIE_NAME,
  parseDetailSidebarMode,
} from '@/app/components/detail-sidebar/cookie'
import { cookies } from '@/next/headers'
import MainNavLayoutClient from './main-nav-layout'

export default async function MainNavLayout({
  children,
  detailSidebar,
}: {
  children: ReactNode
  detailSidebar?: ReactNode
}) {
  const requestCookies = await cookies()
  const initialDetailSidebarMode = parseDetailSidebarMode(
    requestCookies.get(DETAIL_SIDEBAR_COOKIE_NAME)?.value,
  )

  return (
    <MainNavLayoutClient
      detailSidebar={detailSidebar}
      initialDetailSidebarMode={initialDetailSidebarMode}
    >
      {children}
    </MainNavLayoutClient>
  )
}
