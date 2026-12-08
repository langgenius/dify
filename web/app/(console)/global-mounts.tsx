'use client'

import dynamic from 'next/dynamic'
import { Pricing } from '@/app/components/billing/pricing'
import { SettingsModal } from '@/app/components/header/account-setting/settings-modal'

const ConsoleNotificationStack = dynamic(() => import('@/app/(console)/notification-stack'), {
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
      <ConsoleNotificationStack />
      <ReadmePanel />
      <GotoAnything />
      <WorkflowGeneratorMount />
      <SettingsModal />
      <Pricing />
    </>
  )
}
