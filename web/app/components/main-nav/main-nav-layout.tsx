import type { ReactNode } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { useAtomValue } from 'jotai'
import { useTranslation } from 'react-i18next'
import { useLocation } from 'react-router'
import { isCurrentWorkspaceDatasetOperatorAtom } from '@/context/workspace-state'
import { isAgentV2Enabled } from '@/features/agent-v2/feature-flag'
import { MainNav } from '.'
import { MainNavMobileBar } from './mobile-nav'
import { shouldHideMainNavigation, shouldUseDetailSidebar } from './routes'
import { MAIN_CONTENT_ID, SkipLink } from './skip-link'

type MainNavLayoutProps = {
  children: ReactNode
  detailSidebar?: ReactNode
}

const MainNavLayout = ({ children, detailSidebar }: MainNavLayoutProps) => {
  const { t } = useTranslation(['common'])
  const { pathname } = useLocation()
  const isCurrentWorkspaceDatasetOperator = useAtomValue(isCurrentWorkspaceDatasetOperatorAtom)
  const hideMainNavigation = shouldHideMainNavigation(pathname)
  const useDetailSidebar = shouldUseDetailSidebar(pathname, {
    agentV2Enabled: isAgentV2Enabled(),
    isCurrentWorkspaceDatasetOperator,
  })
  const showMainNav = !hideMainNavigation && !useDetailSidebar

  return (
    <div
      className={cn(
        'flex h-0 min-h-0 min-w-0 grow overflow-clip bg-background-body',
        showMainNav && 'max-md:flex-col',
      )}
    >
      <SkipLink>{t(($) => $['navigation.skipToMain'])}</SkipLink>
      {useDetailSidebar && !hideMainNavigation && detailSidebar}
      {showMainNav && (
        <>
          <MainNavMobileBar />
          <MainNav className="max-md:hidden" />
        </>
      )}
      <main
        id={MAIN_CONTENT_ID}
        className={cn(
          'flex min-h-0 min-w-0 grow flex-col overflow-clip',
          pathname.startsWith('/integrations/') && 'max-md:overflow-y-auto',
        )}
      >
        {children}
      </main>
    </div>
  )
}

export default MainNavLayout
