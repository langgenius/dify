'use client'

import { Badge } from '@langgenius/dify-ui/badge'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogHeaderCloseButton,
} from '@langgenius/dify-ui/dialog'
import { useMutation } from '@tanstack/react-query'
import { Suspense } from 'react'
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

type CredentialDialogPayload = NonNullable<
  Parameters<typeof modelCredentialDialog.openWithPayload>[0]
>

function CredentialDialogSession({
  payload,
  isPending,
  onRunAction,
}: {
  payload: CredentialDialogPayload
  isPending: boolean
  onRunAction: (run: () => Promise<void>) => void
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
  const isPredefined = configurateMethod === ConfigurationMethodEnum.predefinedModel

  return (
    <>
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
          isPending={isPending}
          onRunAction={onRunAction}
          onSuccess={(values) => {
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
    </>
  )
}

export function ModelCredentialDialog() {
  const submission = useMutation({
    networkMode: 'always',
    meta: { errorToast: false },
    mutationFn: (run: () => Promise<void>) => run(),
  })
  const isPending = submission.isPending

  return (
    <Dialog
      handle={modelCredentialDialog}
      disablePointerDismissal
      onOpenChange={(open, details) => {
        if (!open && isPending && details.reason !== 'imperative-action') {
          details.cancel()
          return
        }
        submission.reset()
      }}
    >
      {({ payload }) => (
        <DialogContent className="w-160">
          {payload && (
            <CredentialDialogSession
              payload={payload}
              isPending={isPending}
              onRunAction={(run) => {
                if (isPending) return
                submission.mutate(run, {
                  onSuccess: () => modelCredentialDialog.close(),
                })
              }}
            />
          )}
        </DialogContent>
      )}
    </Dialog>
  )
}
