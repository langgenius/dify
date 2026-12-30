'use client'

import type { ReactNode } from 'react'
import { useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { MAIN_CONTENT_ID, SkipLink } from '@/app/components/main-nav/skip-link'
import { usePathname, useSearchParams } from '@/next/navigation'
import { WEBAPP_PORTAL_LOGIN_CODE } from '@/service/webapp-address'
import { isWebAppPortalSignedOut } from '@/service/webapp/portal-login'
import PortalLoginHandoff from './portal-login-handoff'
import Sidebar from './sidebar'

export default function EndUserLayout({ children }: { children: ReactNode }) {
  const { t } = useTranslation(['common'])
  const pathname = usePathname()
  const searchParams = useSearchParams()
  const loginCode = searchParams.get(WEBAPP_PORTAL_LOGIN_CODE)

  useEffect(() => {
    // A page restored from the back/forward cache can still show pre-logout account data.
    const onPageShow = (event: PageTransitionEvent) => {
      if (event.persisted && isWebAppPortalSignedOut()) window.location.reload()
    }
    window.addEventListener('pageshow', onPageShow)
    return () => window.removeEventListener('pageshow', onPageShow)
  }, [])

  if (pathname.replace(/\/$/, '') === '/my-apps' && loginCode !== null)
    return <PortalLoginHandoff key={loginCode} />

  return (
    <div className="flex h-dvh min-h-0 flex-col overflow-hidden bg-background-body md:flex-row">
      <SkipLink>{t(($) => $['navigation.skipToMain'], { ns: 'common' })}</SkipLink>
      <Sidebar />
      <main
        id={MAIN_CONTENT_ID}
        className="min-h-0 min-w-0 flex-1 overflow-y-auto focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
      >
        {children}
      </main>
    </div>
  )
}
