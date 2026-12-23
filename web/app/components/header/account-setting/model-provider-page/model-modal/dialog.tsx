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
import { useQueryClient } from '@tanstack/react-query'
import { Suspense } from 'react'
import { useTranslation } from 'react-i18next'
import { EncryptedBottom } from '@/app/components/base/encrypted-bottom'
import { useRenderI18nObject } from '@/hooks/use-i18n'
import { ConfigurationMethodEnum, ModelModalModeEnum } from '../declarations'
import ModelIcon from '../model-icon'
import { modelTypeFormat, resolveCredentialModel } from '../utils'
import { modelCredentialDialog } from './handle'
import { CredentialForm } from './lazy-form'
import { CredentialFormLoading } from './loading'
import { credentialSubmissionFilter, useIsCredentialSubmitting } from './submission'

function CredentialDialogTitle({ mode, credential }: CredentialDialogPayload) {
  const { t } = useTranslation(['modelProvider'])

  if (
    mode === ModelModalModeEnum.configCustomModel ||
    mode === ModelModalModeEnum.addCustomModelToModelList
  )
    return (
      <DialogTitle>
        {t(($) => $['modelProvider.auth.addModel'], { ns: 'modelProvider' })}
      </DialogTitle>
    )

  if (mode === ModelModalModeEnum.configModelCredential)
    return (
      <DialogTitle>
        {credential
          ? t(($) => $['modelProvider.auth.editModelCredential'], { ns: 'modelProvider' })
          : t(($) => $['modelProvider.auth.addModelCredential'], { ns: 'modelProvider' })}
      </DialogTitle>
    )

  return (
    <DialogTitle>
      {t(($) => $['modelProvider.auth.apiKeyModal.title'], { ns: 'modelProvider' })}
    </DialogTitle>
  )
}

function CredentialDialogHeader(payload: CredentialDialogPayload) {
  const { provider, configurateMethod, mode, model } = payload
  const { t } = useTranslation(['common', 'modelProvider'])
  const renderI18nObject = useRenderI18nObject()
  const isSubmitting = useIsCredentialSubmitting()

  return (
    <DialogHeader>
      <CredentialDialogTitle {...payload} />
      {configurateMethod === ConfigurationMethodEnum.predefinedModel && (
        <DialogDescription>
          {t(($) => $['modelProvider.auth.apiKeyModal.desc'], { ns: 'modelProvider' })}
        </DialogDescription>
      )}
      {mode === ModelModalModeEnum.configCustomModel && (
        <div className="mt-2 flex items-center">
          <ModelIcon size={16} className="me-2" provider={provider} />
          <div className="me-1 system-md-regular text-text-secondary">
            {renderI18nObject(provider.label)}
          </div>
        </div>
      )}
      {model &&
        (mode === ModelModalModeEnum.configModelCredential ||
          mode === ModelModalModeEnum.addCustomModelToModelList) && (
          <div className="mt-2 flex items-center">
            <ModelIcon size={16} className="me-2" provider={provider} modelName={model.model} />
            <div className="me-1 system-md-regular text-text-secondary">{model.model}</div>
            <Badge>{modelTypeFormat(model.model_type)}</Badge>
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
    payload.provider.provider,
    payload.mode,
    resolveCredentialModel(payload.model, payload.currentCustomConfigurationModelFixedFields),
    payload.credential?.credential_id,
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
              <CredentialDialogHeader {...payload} />
              <Suspense fallback={<CredentialFormLoading {...payload} />}>
                <CredentialForm key={getSessionKey(payload)} {...payload} />
              </Suspense>
              {(!payload.mode ||
                payload.mode === ModelModalModeEnum.configProviderCredential ||
                payload.mode === ModelModalModeEnum.configCustomModel) && <EncryptionNotice />}
            </>
          )}
        </DialogContent>
      )}
    </Dialog>
  )
}
