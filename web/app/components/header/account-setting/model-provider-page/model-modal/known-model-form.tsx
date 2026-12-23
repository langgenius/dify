import type { CredentialSelection } from '../model-auth/credential-selector'
import type { KnownModelPayload } from './handle'
import { DialogBody } from '@langgenius/dify-ui/dialog'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { toast } from '@/app/notifications'
import { useCredentialPermissions } from '@/hooks/use-credential-permissions'
import { consoleQuery } from '@/service/console'
import { useRevealProviderModels } from '../atoms'
import CredentialSelector from '../model-auth/credential-selector'
import { modelProviderWrite } from '../write-options'
import { CredentialFields } from './credential-fields'
import { CredentialFooter } from './footer'
import { modelCredentialDialog } from './handle'
import { CredentialLoadError } from './load-error'
import { CredentialSelectorSkeleton } from './loading'
import { useCredentialFields } from './use-credential-fields'

const { credentials } = consoleQuery.workspaces.current.modelProviders.byProvider.models

export function KnownModelForm({ payload }: { payload: KnownModelPayload }) {
  const { provider } = payload
  const params = { provider: provider.provider }
  const model = { model: payload.model.model, model_type: payload.model.model_type }
  const { t } = useTranslation(['common', 'modelProvider'])
  const formId = useId()
  const { canUseCredential, canCreateCredential } = useCredentialPermissions()
  const revealProviderModels = useRevealProviderModels()
  const [selection, setSelection] = useState<CredentialSelection>()
  const modelQuery = useQuery(
    credentials.get.queryOptions({
      input: { params, query: { ...model, config_from: 'custom-model' } },
      meta: { errorToast: false },
    }),
  )
  const activation = useMutation(credentials.switch.post.mutationOptions(modelProviderWrite))
  const creation = useMutation(credentials.post.mutationOptions(modelProviderWrite))
  const isPending = activation.isPending || creation.isPending
  const fields = useCredentialFields(payload)
  const finish = (message: string) => {
    toast.success(message)
    revealProviderModels(provider)
    modelCredentialDialog.close()
  }

  return (
    <>
      <DialogBody>
        {modelQuery.data ? (
          <CredentialSelector
            credentials={modelQuery.data.available_credentials}
            onSelect={setSelection}
            selection={selection}
            disabled={isPending}
            notAllowAddNewCredential={provider.allow_custom_token === false || !canCreateCredential}
          />
        ) : modelQuery.isError ? (
          <CredentialLoadError error={modelQuery.error} onRetry={() => void modelQuery.refetch()} />
        ) : (
          <CredentialSelectorSkeleton />
        )}
        {selection === 'new' && (
          <>
            <div className="mt-6 mb-3 flex items-center system-xs-medium-uppercase text-text-tertiary">
              {t(($) => $['modelProvider.auth.modelCredential'], { ns: 'modelProvider' })}
              <div className="ms-2 h-px grow bg-linear-to-r from-divider-regular to-background-gradient-mask-transparent rtl:bg-linear-to-l" />
            </div>
            <CredentialFields
              {...fields}
              id={formId}
              disabled={isPending}
              onSubmit={(body) => {
                if (isPending || !canCreateCredential) return
                creation.mutate(
                  { params, body: { ...body, ...model } },
                  {
                    onSuccess: () =>
                      finish(t(($) => $['actionMsg.modifiedSuccessfully'], { ns: 'common' })),
                  },
                )
              }}
            />
          </>
        )}
      </DialogBody>
      {selection === 'new' ? (
        <CredentialFooter payload={payload} form={formId} disabled={!canCreateCredential} />
      ) : (
        <CredentialFooter
          payload={payload}
          disabled={!selection || !canUseCredential}
          onClick={() => {
            if (!selection) return
            activation.mutate(
              { params, body: { ...model, credential_id: selection.credential_id } },
              {
                onSuccess: () => finish(t(($) => $['api.actionSuccess'], { ns: 'common' })),
              },
            )
          }}
        />
      )}
    </>
  )
}
