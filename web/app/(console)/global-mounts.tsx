'use client'

import dynamic from 'next/dynamic'
import { PaymentResult } from '@/app/components/billing/payment-result'
import { Pricing } from '@/app/components/billing/pricing'
import { SettingsDialog } from '@/app/components/header/account-setting/settings-dialog'

const InSiteMessageNotification = dynamic(
  () => import('@/app/components/app/in-site-message/notification'),
  { ssr: false },
)
const LogExportNotifications = dynamic(() => import('@/features/log-export/result-notifications'), {
  ssr: false,
})
const ReadmePanel = dynamic(() => import('@/app/components/plugins/readme-panel'), { ssr: false })
const WorkflowGeneratorMount = dynamic(
  () => import('@/app/components/workflow/workflow-generator/mount'),
  { ssr: false },
)
const GotoAnything = dynamic(
  () => import('@/app/components/goto-anything').then((mod) => mod.GotoAnything),
  { ssr: false },
)

export function ConsoleGlobalMounts() {
  return (
    <>
      <InSiteMessageNotification />
      <LogExportNotifications />
      <ReadmePanel />
      <GotoAnything />
      <WorkflowGeneratorMount />
      <SettingsDialog />
      <PaymentResult />
      <Pricing />
    </>
  )
}
