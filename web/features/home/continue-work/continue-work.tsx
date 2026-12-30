'use client'

import type { RecentAppResponse } from '@dify/contracts/api/console/apps/types.gen'
import type { DialogHandle } from '@langgenius/dify-ui/dialog'
import type { ReactNode } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { createDialogHandle } from '@langgenius/dify-ui/dialog'
import { useAtomValue } from 'jotai'
import { useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { RESOURCE_CARD_GRID_CLASS_NAME } from '@/app/components/base/resource-card/grid'
import { isCurrentWorkspaceManagerAtom } from '@/context/workspace-state'
import { AppPlanLockDialog } from '@/features/subscription-downgrade/app-plan-lock-dialog'
import { AppRetention } from '@/features/subscription-downgrade/app-retention'
import { deploymentEditionAtom } from '@/features/system-features/state'
import Link from '@/next/link'
import { ContinueWorkItem, ContinueWorkItemSkeleton } from './item'

function ContinueWorkSection({ children }: { children: ReactNode }) {
  const { t } = useTranslation(['explore'])
  const titleId = useId()

  return (
    <section className="px-8 pb-5" aria-labelledby={titleId}>
      <div className="flex items-center gap-3 pt-2">
        <h2 id={titleId} className="min-w-0 flex-1 truncate system-xl-medium text-text-primary">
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
      <div className={cn('gap-2.5 pt-2', RESOURCE_CARD_GRID_CLASS_NAME)}>{children}</div>
    </section>
  )
}

function RecentAppPlanLockDialog({ handle }: { handle: DialogHandle }) {
  const isWorkspaceManager = useAtomValue(isCurrentWorkspaceManagerAtom)
  const edition = useAtomValue(deploymentEditionAtom)
  return (
    <AppPlanLockDialog canUpgrade={edition === 'CLOUD' && isWorkspaceManager} handle={handle}>
      <AppRetention placement="recent" onConfirmed={() => handle.close()} />
    </AppPlanLockDialog>
  )
}

export function ContinueWork({ apps }: { apps: RecentAppResponse[] }) {
  const [planLockDialog] = useState(() => createDialogHandle())
  if (apps.length === 0) return null

  return (
    <>
      <ContinueWorkSection>
        {apps.map((app) => (
          <ContinueWorkItem
            key={app.id}
            app={app}
            planLockDialog={app.status === 'disabled' ? planLockDialog : undefined}
          />
        ))}
      </ContinueWorkSection>
      {apps.some((app) => app.status === 'disabled') && (
        <RecentAppPlanLockDialog handle={planLockDialog} />
      )}
    </>
  )
}

export function ContinueWorkSkeleton({ count }: { count: number }) {
  if (count === 0) return null

  return (
    <ContinueWorkSection>
      {Array.from({ length: count }, (_, index) => (
        <ContinueWorkItemSkeleton key={index} />
      ))}
    </ContinueWorkSection>
  )
}
