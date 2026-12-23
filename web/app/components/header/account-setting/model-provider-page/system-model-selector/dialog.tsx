'use client'

import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { useIsMutating, useQueryClient } from '@tanstack/react-query'
import { Suspense } from 'react'
import { useTranslation } from 'react-i18next'
import { SkeletonRectangle } from '@/app/components/base/skeleton'
import { consoleQuery } from '@/service/console'
import { systemModelDialog } from './handle'
import { SystemModelSession } from './lazy-session'
import { SystemModelLoading } from './loading'

const saveFilter = {
  mutationKey: consoleQuery.workspaces.current.defaultModel.post.mutationKey(),
  exact: true,
}

function SystemModelHeader() {
  const { t: tCommon } = useTranslation(['common'], { useSuspense: false })
  const { t, ready } = useTranslation(['modelProvider'], { useSuspense: false })
  const isSaving = useIsMutating(saveFilter) > 0

  return (
    <DialogHeader>
      <DialogTitle>
        {ready ? (
          t(($) => $['modelProvider.systemModelSettingsTitle'], { ns: 'modelProvider' })
        ) : (
          <SkeletonRectangle className="my-0 h-5 w-44" />
        )}
      </DialogTitle>
      {ready ? (
        <DialogDescription>
          {t(($) => $['modelProvider.systemModelSettingsDesc'], { ns: 'modelProvider' })}
        </DialogDescription>
      ) : (
        <SkeletonRectangle className="my-0 h-4 w-72" />
      )}
      <DialogHeaderCloseButton
        disabled={isSaving}
        aria-label={tCommon(($) => $['operation.close'], { ns: 'common' })}
      />
    </DialogHeader>
  )
}

export function SystemModelDialog() {
  const queryClient = useQueryClient()

  return (
    <Dialog
      handle={systemModelDialog}
      disablePointerDismissal
      onOpenChange={(open, details) => {
        if (!open && details.reason !== 'imperative-action' && queryClient.isMutating(saveFilter))
          details.cancel()
      }}
    >
      <DialogContent>
        <SystemModelHeader />
        <Suspense fallback={<SystemModelLoading />}>
          <SystemModelSession />
        </Suspense>
      </DialogContent>
    </Dialog>
  )
}
