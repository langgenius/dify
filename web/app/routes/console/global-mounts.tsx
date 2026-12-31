import { lazy, Suspense } from 'react'
import { PaymentResult } from '@/app/components/billing/payment-result'
import { Pricing } from '@/app/components/billing/pricing'
import { SettingsModal } from '@/app/components/header/account-setting/settings-modal'

const InSiteMessageNotification = lazy(
  () => import('@/app/components/app/in-site-message/notification'),
)
const LogDeletionNotifications = lazy(() => import('@/features/log-deletion/result-notifications'))
const LogExportNotifications = lazy(() => import('@/features/log-export/result-notifications'))
const ReadmePanel = lazy(() => import('@/app/components/plugins/readme-panel'))
const WorkflowGeneratorMount = lazy(
  () => import('@/app/components/workflow/workflow-generator/mount'),
)
const GotoAnything = lazy(() =>
  import('@/app/components/goto-anything').then((mod) => ({ default: mod.GotoAnything })),
)

export function ConsoleGlobalMounts() {
  return (
    <>
      <Suspense fallback={null}>
        <InSiteMessageNotification />
      </Suspense>
      <Suspense fallback={null}>
        <LogExportNotifications />
      </Suspense>
      <Suspense fallback={null}>
        <LogDeletionNotifications />
      </Suspense>
      <Suspense fallback={null}>
        <ReadmePanel />
      </Suspense>
      <Suspense fallback={null}>
        <GotoAnything />
      </Suspense>
      <Suspense fallback={null}>
        <WorkflowGeneratorMount />
      </Suspense>
      <SettingsModal />
      <PaymentResult />
      <Pricing />
    </>
  )
}
