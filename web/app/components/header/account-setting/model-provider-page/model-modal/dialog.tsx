'use client'

import type { ComponentRef } from 'react'
import { Dialog, DialogContent } from '@langgenius/dify-ui/dialog'
import { Suspense, useRef, useState } from 'react'
import { modelCredentialDialog } from './handle'
import { CredentialForm } from './lazy-form'
import { CredentialDialogLoading } from './loading'

export function ModelCredentialDialog() {
  const form = useRef<ComponentRef<typeof CredentialForm>>(null)
  const popupRef = useRef<HTMLDivElement>(null)
  const latestSession = useRef(0)
  const [session, setSession] = useState(0)
  return (
    <Dialog
      handle={modelCredentialDialog}
      disablePointerDismissal
      onOpenChange={(open, details) => {
        if (!open && form.current?.isPending() && details.reason !== 'imperative-action') {
          details.cancel()
          return
        }
        latestSession.current += 1
        if (open) setSession(latestSession.current)
      }}
    >
      {({ payload }) => (
        <DialogContent
          ref={popupRef}
          className="w-160"
          initialFocus={() => CredentialForm.isLoaded() || popupRef.current}
        >
          {payload && (
            <Suspense fallback={<CredentialDialogLoading {...payload} />}>
              <CredentialForm
                key={session}
                ref={form}
                {...payload}
                onSuccess={(values) => {
                  if (form.current && session === latestSession.current)
                    modelCredentialDialog.close()
                  if (values) payload.onSave?.(payload.credential, values)
                }}
              />
            </Suspense>
          )}
        </DialogContent>
      )}
    </Dialog>
  )
}
