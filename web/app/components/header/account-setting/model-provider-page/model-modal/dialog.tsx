'use client'

import type { CredentialDialogPayload } from './handle'
import { Badge } from '@langgenius/dify-ui/badge'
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
import { EncryptedBottom } from '@/app/components/base/encrypted-bottom'
import { useRenderI18nObject } from '@/hooks/use-i18n'
import ModelIcon from '../model-icon'
import { modelTypeFormat } from '../utils'
import { modelCredentialDialog } from './handle'
import { CredentialForm } from './lazy-form'
import { CredentialFormLoading } from './loading'
import { credentialSubmissionFilter } from './submission'

function CredentialDialogTitle({ payload }: { payload: CredentialDialogPayload }) {
  const { t } = useTranslation(['modelProvider'])

  if (payload.type === 'new-model' || payload.type === 'known-model')
    return (
      <DialogTitle>
        {t(($) => $['modelProvider.auth.addModel'], { ns: 'modelProvider' })}
      </DialogTitle>
    )

  if (payload.type === 'provider-credential' && !payload.inModelSettings)
    return (
      <DialogTitle>
        {t(($) => $['modelProvider.auth.apiKeyModal.title'], { ns: 'modelProvider' })}
      </DialogTitle>
    )

  return (
    <DialogTitle>
      {payload.credential
        ? t(($) => $['modelProvider.auth.editModelCredential'], { ns: 'modelProvider' })
        : t(($) => $['modelProvider.auth.addModelCredential'], { ns: 'modelProvider' })}
    </DialogTitle>
  )
}

function CredentialDialogHeader({ payload }: { payload: CredentialDialogPayload }) {
  const { type, provider } = payload
  const { t } = useTranslation(['common', 'modelProvider'])
  const renderI18nObject = useRenderI18nObject()
  const isSubmitting = useIsMutating(credentialSubmissionFilter) > 0

  return (
    <DialogHeader>
      <CredentialDialogTitle payload={payload} />
      {type === 'provider-credential' && (
        <DialogDescription>
          {t(($) => $['modelProvider.auth.apiKeyModal.desc'], { ns: 'modelProvider' })}
        </DialogDescription>
      )}
      {type === 'new-model' && (
        <div className="mt-2 flex items-center">
          <ModelIcon size={16} className="me-2" provider={provider} />
          <div className="me-1 system-md-regular text-text-secondary">
            {renderI18nObject(provider.label)}
          </div>
        </div>
      )}
      {(type === 'model-credential' || type === 'known-model') && (
        <div className="mt-2 flex items-center">
          <ModelIcon
            size={16}
            className="me-2"
            provider={provider}
            modelName={payload.model.model}
          />
          <div className="me-1 system-md-regular text-text-secondary">{payload.model.model}</div>
          <Badge>{modelTypeFormat(payload.model.model_type)}</Badge>
        </div>
      )}
      <DialogHeaderCloseButton
        disabled={isSubmitting}
        aria-label={t(($) => $['operation.close'], { ns: 'common' })}
      />
    </DialogHeader>
  )
}

function EncryptionNotice() {
  const { t } = useTranslation(['modelProvider'])

  return (
    <EncryptedBottom
      front={t(($) => $['modelProvider.encrypted.front'], { ns: 'modelProvider' })}
      back={t(($) => $['modelProvider.encrypted.back'], { ns: 'modelProvider' })}
    />
  )
}

/** Identifies what a payload edits, so opening another target never inherits the previous draft. */
const getSessionKey = (payload: CredentialDialogPayload) =>
  JSON.stringify([
    payload.type,
    payload.provider.provider,
    'model' in payload && [payload.model.model, payload.model.model_type],
    'credential' in payload && payload.credential?.credential_id,
  ])

export function ModelCredentialDialog() {
  const queryClient = useQueryClient()

  return (
    <Dialog
      handle={modelCredentialDialog}
      disablePointerDismissal
      onOpenChange={(open, details) => {
        if (
          !open &&
          details.reason !== 'imperative-action' &&
          queryClient.isMutating(credentialSubmissionFilter)
        )
          details.cancel()
      }}
    >
      {({ payload }) => (
        <DialogContent className="w-160">
          {payload && (
            <>
              <CredentialDialogHeader payload={payload} />
              <Suspense fallback={<CredentialFormLoading payload={payload} />}>
                <CredentialForm key={getSessionKey(payload)} payload={payload} />
              </Suspense>
              {(payload.type === 'new-model' ||
                (payload.type === 'provider-credential' && !payload.inModelSettings)) && (
                <EncryptionNotice />
              )}
            </>
          )}
        </DialogContent>
      )}
    </Dialog>
  )
}
