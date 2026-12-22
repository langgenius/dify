'use client'

import { Dialog, DialogBody, DialogContent } from '@langgenius/dify-ui/dialog'
import { useQueryClient } from '@tanstack/react-query'
import { lazy, Suspense } from 'react'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { consoleQuery } from '@/service/console'
import { systemModelDialog } from './handle'

const SystemModelSession = lazy(() => import('./session'))

const saveFilter = {
  mutationKey: consoleQuery.workspaces.current.defaultModel.post.mutationKey(),
  exact: true,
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
        <Suspense
          fallback={
            <DialogBody>
              <LoadingPlaceholder className="min-h-48" />
            </DialogBody>
          }
        >
          <SystemModelSession />
        </Suspense>
      </DialogContent>
    </Dialog>
  )
}
