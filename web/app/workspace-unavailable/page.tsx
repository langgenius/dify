import AccountSection from '@/app/components/main-nav/components/account-section'
import { getRouteMetadata } from '@/app/route-metadata'
import { WorkspaceAccessRecovery } from './workspace-access-recovery'
import { WorkspaceRecoveryPreferences } from './workspace-recovery-preferences'

export function generateMetadata() {
  return getRouteMetadata('navigation', ($) => $['workspaceUnavailable.planLimitTitle'])
}

export default function WorkspaceUnavailablePage() {
  return (
    <>
      <meta name="robots" content="noindex" />
      <div className="grid min-h-dvh grid-rows-[1fr_auto_1fr] bg-neutral-50 dark:bg-background-body">
        <WorkspaceAccessRecovery />
        <footer className="row-start-3 w-60 max-w-full self-end py-3 ps-3 pe-1">
          <AccountSection preferencesOnly />
        </footer>
      </div>
      <WorkspaceRecoveryPreferences />
    </>
  )
}
