import { lazy, Suspense } from 'react'
import { PaymentResult } from '@/app/components/billing/payment-result'
import { Pricing } from '@/app/components/billing/pricing'
import { SettingsModal } from '@/app/components/header/account-setting/settings-modal'
import { ExtensionSlot } from '@/extensions/slot'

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
      <ExtensionSlot name="console.global.mounts" />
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
