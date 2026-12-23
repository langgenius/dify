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
import { consoleQuery } from '@/service/console'
import { systemModelDialog } from './handle'
import { SystemModelSession } from './lazy-session'
import { SystemModelLoading } from './loading'

const saveFilter = {
  mutationKey: consoleQuery.workspaces.current.defaultModel.post.mutationKey(),
  exact: true,
}

function SystemModelHeader() {
  const { t } = useTranslation(['common', 'modelProvider'])
  const isSaving = useIsMutating(saveFilter) > 0

  return (
    <DialogHeader>
      <DialogTitle>
        {t(($) => $['modelProvider.systemModelSettingsTitle'], { ns: 'modelProvider' })}
      </DialogTitle>
      <DialogDescription>
        {t(($) => $['modelProvider.systemModelSettingsDesc'], { ns: 'modelProvider' })}
      </DialogDescription>
      <DialogHeaderCloseButton
        disabled={isSaving}
        aria-label={t(($) => $['operation.close'], { ns: 'common' })}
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
