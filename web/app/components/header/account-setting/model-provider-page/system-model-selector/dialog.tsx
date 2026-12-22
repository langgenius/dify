'use client'

import { Dialog, DialogContent } from '@langgenius/dify-ui/dialog'
import { useQueryClient } from '@tanstack/react-query'
import { Suspense, useRef } from 'react'
import { consoleQuery } from '@/service/console'
import { systemModelDialog } from './handle'
import { SystemModelSession } from './lazy-session'
import { SystemModelLoading } from './loading'

const saveFilter = {
  mutationKey: consoleQuery.workspaces.current.defaultModel.post.mutationKey(),
  exact: true,
}

export function SystemModelDialog() {
  const queryClient = useQueryClient()
  const popupRef = useRef<HTMLDivElement>(null)

  return (
    <Dialog
      handle={systemModelDialog}
      disablePointerDismissal
      onOpenChange={(open, details) => {
        if (!open && details.reason !== 'imperative-action' && queryClient.isMutating(saveFilter))
          details.cancel()
      }}
    >
      <DialogContent
        ref={popupRef}
        initialFocus={() => SystemModelSession.isLoaded() || popupRef.current}
      >
        <Suspense fallback={<SystemModelLoading />}>
          <SystemModelSession />
        </Suspense>
      </DialogContent>
    </Dialog>
  )
}
