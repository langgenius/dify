import type { CredentialSelection } from '../model-auth/credential-selector'
import type { KnownModelPayload } from './handle'
import { DialogBody } from '@langgenius/dify-ui/dialog'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useId, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { toast } from '@/app/notifications'
import { useCredentialPermissions } from '@/hooks/use-credential-permissions'
import { consoleQuery } from '@/service/console'
import { useRevealProviderModels } from '../atoms'
import CredentialSelector from '../model-auth/credential-selector'
import { CredentialFields } from './credential-fields'
import { CredentialFooter } from './footer'
import { modelCredentialDialog } from './handle'
import { CredentialLoadError } from './load-error'
import { CredentialSelectorSkeleton } from './loading'
import { credentialSubmission } from './submission'
import { CredentialSubmitError } from './submit-error'
import { useCredentialFields } from './use-credential-fields'

const { credentials } = consoleQuery.workspaces.current.modelProviders.byProvider.models

export function KnownModelForm({ payload }: { payload: KnownModelPayload }) {
  const { provider } = payload
  const params = { provider: provider.provider }
  const model = { model: payload.model.model, model_type: payload.model.model_type }
  const { t } = useTranslation(['modelProvider'])
  const selectionFormId = useId()
  const credentialFormId = useId()
  const selectorRef = useRef<HTMLButtonElement>(null)
  const { canUseCredential, canCreateCredential } = useCredentialPermissions()
  const revealProviderModels = useRevealProviderModels()
  const [selection, setSelection] = useState<CredentialSelection>()
  const [isSelectionMissing, setIsSelectionMissing] = useState(false)
  const modelQuery = useQuery(
    credentials.get.queryOptions({
      input: { params, query: { ...model, config_from: 'custom-model' } },
      meta: { errorToast: false },
    }),
  )
  const activation = useMutation(credentials.switch.post.mutationOptions(credentialSubmission))
  const creation = useMutation(credentials.post.mutationOptions(credentialSubmission))
  const isPending = activation.isPending || creation.isPending
  const fields = useCredentialFields(payload)
  const finish = () => {
    toast.success(t(($) => $['modelProvider.auth.modelAdded'], { ns: 'modelProvider' }))
    revealProviderModels(provider)
    modelCredentialDialog.close()
  }

  return (
    <>
      <DialogBody>
        <form
          id={selectionFormId}
          onSubmit={(event) => {
            event.preventDefault()
            if (isPending || !canUseCredential || selection === 'new') return
            if (!selection) {
              setIsSelectionMissing(true)
              selectorRef.current?.focus()
              return
            }
            activation.mutate(
              { params, body: { ...model, credential_id: selection.credential_id } },
              { onSuccess: finish },
            )
          }}
        >
          {modelQuery.data ? (
            <CredentialSelector
              ref={selectorRef}
              credentials={modelQuery.data.available_credentials}
              onSelect={(next) => {
                setSelection(next)
                setIsSelectionMissing(false)
                activation.reset()
                creation.reset()
              }}
              selection={selection}
              disabled={isPending}
              notAllowAddNewCredential={
                provider.allow_custom_token === false || !canCreateCredential
              }
              error={
                isSelectionMissing
                  ? t(($) => $['modelProvider.auth.selectModelCredential'], { ns: 'modelProvider' })
                  : undefined
              }
            />
          ) : modelQuery.isError ? (
            <CredentialLoadError
              error={modelQuery.error}
              onRetry={() => void modelQuery.refetch()}
            />
          ) : (
            <CredentialSelectorSkeleton />
          )}
        </form>
        {selection === 'new' && (
          <>
            <div className="mt-6 mb-3 flex items-center system-xs-medium-uppercase text-text-tertiary">
              {t(($) => $['modelProvider.auth.modelCredential'], { ns: 'modelProvider' })}
              <div className="ms-2 h-px grow bg-linear-to-r from-divider-regular to-background-gradient-mask-transparent rtl:bg-linear-to-l" />
            </div>
            <CredentialFields
              {...fields}
              id={credentialFormId}
              onSubmit={(body) => {
                if (isPending || !canCreateCredential) return
                creation.mutate({ params, body: { ...body, ...model } }, { onSuccess: finish })
              }}
            />
          </>
        )}
      </DialogBody>
      <CredentialSubmitError error={selection === 'new' ? creation.error : activation.error} />
      <CredentialFooter
        payload={payload}
        form={selection === 'new' ? credentialFormId : selectionFormId}
        disabled={
          !modelQuery.data || !(selection === 'new' ? canCreateCredential : canUseCredential)
        }
      />
    </>
  )
}
