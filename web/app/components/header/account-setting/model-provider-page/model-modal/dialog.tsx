'use client'

import type { RefObject } from 'react'
import { Badge } from '@langgenius/dify-ui/badge'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogHeaderCloseButton,
} from '@langgenius/dify-ui/dialog'
import { Suspense, useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { EncryptedBottom } from '@/app/components/base/encrypted-bottom'
import { SkeletonRectangle } from '@/app/components/base/skeleton'
import { useRenderI18nObject } from '@/hooks/use-i18n'
import { ConfigurationMethodEnum, ModelModalModeEnum } from '../declarations'
import ModelIcon from '../model-icon'
import { modelTypeFormat } from '../utils'
import { modelCredentialDialog } from './handle'
import { CredentialForm } from './lazy-form'
import { CredentialDialogLoading, CredentialDialogTitle } from './loading'
import { CredentialSessionPendingContext } from './session-context'

type CredentialDialogPayload = NonNullable<
  Parameters<typeof modelCredentialDialog.openWithPayload>[0]
>

function CredentialDialogSession({
  payload,
  pendingRef,
}: {
  payload: CredentialDialogPayload
  pendingRef: RefObject<boolean>
}) {
  const { onSave, ...formProps } = payload
  const {
    provider,
    configurateMethod,
    model,
    credential,
    mode = ModelModalModeEnum.configProviderCredential,
  } = formProps
  const { t: tCommon } = useTranslation(['common'], { useSuspense: false })
  const { t, ready: isModelProviderReady } = useTranslation(['modelProvider'], {
    useSuspense: false,
  })
  const renderI18nObject = useRenderI18nObject()
  const [isPending, setIsPending] = useState(false)
  const activePayloadRef = useRef<CredentialDialogPayload | null>(null)
  const isPredefined = configurateMethod === ConfigurationMethodEnum.predefinedModel

  const handlePendingChange = useCallback(
    (pending: boolean) => {
      pendingRef.current = pending
      setIsPending(pending)
    },
    [pendingRef],
  )

  useLayoutEffect(() => {
    activePayloadRef.current = payload
    return () => {
      activePayloadRef.current = null
    }
  }, [payload])

  useEffect(() => {
    return () => {
      pendingRef.current = false
    }
  }, [pendingRef])

  return (
    <CredentialSessionPendingContext value={handlePendingChange}>
      <DialogHeader>
        <CredentialDialogTitle mode={mode} credential={credential} />
        {isPredefined &&
          (isModelProviderReady ? (
            <DialogDescription>
              {t(($) => $['modelProvider.auth.apiKeyModal.desc'], { ns: 'modelProvider' })}
            </DialogDescription>
          ) : (
            <SkeletonRectangle className="my-0 h-4 w-72" />
          ))}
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
          disabled={isPending}
          aria-label={tCommon(($) => $['operation.close'], { ns: 'common' })}
        />
      </DialogHeader>
      <Suspense fallback={<CredentialDialogLoading {...formProps} />}>
        <CredentialForm
          {...formProps}
          onSuccess={(values) => {
            if (activePayloadRef.current === payload) modelCredentialDialog.close()
            if (values) onSave?.(credential, values)
          }}
        />
      </Suspense>
      {isModelProviderReady &&
        (mode === ModelModalModeEnum.configCustomModel ||
          mode === ModelModalModeEnum.configProviderCredential) && (
          <EncryptedBottom
            front={t(($) => $['modelProvider.encrypted.front'], { ns: 'modelProvider' })}
            back={t(($) => $['modelProvider.encrypted.back'], { ns: 'modelProvider' })}
          />
        )}
    </CredentialSessionPendingContext>
  )
}

export function ModelCredentialDialog() {
  const pendingRef = useRef(false)

  return (
    <Dialog
      handle={modelCredentialDialog}
      disablePointerDismissal
      onOpenChange={(open, details) => {
        if (!open && pendingRef.current && details.reason !== 'imperative-action') details.cancel()
      }}
    >
      {({ payload }) => (
        <DialogContent className="w-160">
          {payload && <CredentialDialogSession payload={payload} pendingRef={pendingRef} />}
        </DialogContent>
      )}
    </Dialog>
  )
}
