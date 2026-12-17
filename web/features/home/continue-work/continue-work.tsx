'use client'

import type { RecentAppResponse } from '@dify/contracts/api/console/apps/types.gen'
import type { DialogHandle } from '@langgenius/dify-ui/dialog'
import { cn } from '@langgenius/dify-ui/cn'
import { createDialogHandle } from '@langgenius/dify-ui/dialog'
import { useAtomValue } from 'jotai'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { MAIN_NAV_APP_CARD_GRID_CLASS_NAME } from '@/app/components/main-nav/app-card-grid'
import { isCurrentWorkspaceManagerAtom } from '@/context/workspace-state'
import { AppPlanLockDialog } from '@/features/subscription-downgrade/app-plan-lock-dialog'
import { subscriptionDowngradePreview } from '@/features/subscription-downgrade/preview-config'
import { canManageDowngradeBilling } from '@/features/subscription-downgrade/upgrade-permission'
import { deploymentEditionAtom } from '@/features/system-features/state'
import Link from '@/next/link'
import { ContinueWorkItem } from './item'

type ContinueWorkProps = {
  apps: RecentAppResponse[]
  className?: string
}

function RecentAppPlanLockDialog({ handle }: { handle: DialogHandle }) {
  const isWorkspaceManager = useAtomValue(isCurrentWorkspaceManagerAtom)
  const edition = useAtomValue(deploymentEditionAtom)
  return (
    <AppPlanLockDialog
      canUpgrade={edition === 'CLOUD' && canManageDowngradeBilling(isWorkspaceManager)}
      handle={handle}
    />
  )
}

export function ContinueWork({ apps, className }: ContinueWorkProps) {
  const { t } = useTranslation(['explore'])
  const [planLockDialog] = useState(() => createDialogHandle())
  // TODO(subscription-downgrade-preview): Use the app's lock state once the API provides it.
  const disableFirstApp =
    subscriptionDowngradePreview.enabled && subscriptionDowngradePreview.disableFirstApp

  if (apps.length === 0) return null

  return (
    <section className={cn('px-8 pb-5', className)} aria-labelledby="continue-work-title">
      <div className="flex items-center gap-3 pt-2">
        <h2
          id="continue-work-title"
          className="min-w-0 flex-1 truncate system-xl-medium text-text-primary"
        >
          {t(($) => $['continueWork.title'], { ns: 'explore' })}
        </h2>
        <Link
          href="/apps"
          className="-my-1 -me-1 flex min-h-6 shrink-0 touch-manipulation items-center gap-1 rounded-md p-1 system-xs-medium text-text-tertiary outline-hidden outline-offset-0 outline-state-accent-solid transition-colors hover:text-text-secondary focus-visible:outline-2 focus-visible:outline-solid motion-reduce:transition-none"
        >
          {t(($) => $['continueWork.exploreStudio'], { ns: 'explore' })}
          <span
            className="i-ri-arrow-right-line size-3 shrink-0 rtl:rotate-180"
            aria-hidden="true"
          />
        </Link>
      </div>
      <div className={cn('gap-2.5 pt-2', MAIN_NAV_APP_CARD_GRID_CLASS_NAME)}>
        {apps.map((app, index) => (
          <ContinueWorkItem
            key={app.id}
            app={app}
            previewLockDialog={index === 0 && disableFirstApp ? planLockDialog : undefined}
          />
        ))}
      </div>
      {disableFirstApp && <RecentAppPlanLockDialog handle={planLockDialog} />}
    </section>
  )
}
