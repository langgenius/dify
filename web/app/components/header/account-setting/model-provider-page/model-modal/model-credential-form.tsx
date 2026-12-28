import type { ParserCredentialCreate } from '@dify/contracts/api/console/workspaces/types.gen'
import type { ModelCredentialPayload } from './handle'
import { DialogBody } from '@langgenius/dify-ui/dialog'
import { skipToken, useMutation, useQuery } from '@tanstack/react-query'
import { useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { AuthFormSkeleton } from '@/app/components/base/form/form-scenarios/auth/skeleton'
import { toast } from '@/app/notifications'
import { useCredentialPermissions } from '@/hooks/use-credential-permissions'
import { consoleQuery } from '@/service/console'
import { useRevealProviderModels } from '../atoms'
import { modelProviderWrite } from '../write-options'
import { CredentialFields } from './credential-fields'
import { DeleteCredential } from './delete-credential'
import { CredentialFooter } from './footer'
import { modelCredentialDialog } from './handle'
import { CredentialLoadError } from './load-error'
import { credentialSubmission } from './submission'
import { CredentialSubmitError } from './submit-error'
import { useCredentialFields } from './use-credential-fields'

const { credentials } = consoleQuery.workspaces.current.modelProviders.byProvider.models

export function ModelCredentialForm({ payload }: { payload: ModelCredentialPayload }) {
  const { provider, credential, onSave } = payload
  const model = { model: payload.model.model, model_type: payload.model.model_type }
  const params = { provider: provider.provider }
  const formId = useId()
  const { t } = useTranslation(['modelProvider'])
  const { canCreateCredential, canManageCredential } = useCredentialPermissions()
  const revealProviderModels = useRevealProviderModels()
  const savedQuery = useQuery(
    credentials.get.queryOptions({
      input: credential
        ? {
            params,
            query: {
              ...model,
              config_from: 'custom-model',
              credential_id: credential.credential_id,
            },
          }
        : skipToken,
      meta: { errorToast: false },
    }),
  )
  const creation = useMutation(
    credentials.post.mutationOptions({
      ...credentialSubmission,
      onSuccess: (_data, { body }) => {
        onSave?.(undefined, body)
      },
    }),
  )
  const update = useMutation(
    credentials.put.mutationOptions({
      ...credentialSubmission,
      onSuccess: (_data, { body }) => {
        onSave?.(credential, body)
      },
    }),
  )
  const deletion = useMutation(credentials.delete.mutationOptions(modelProviderWrite))
  const saved = savedQuery.data?.credentials
  const fields = useCredentialFields(payload, saved)
  // Saving replaces the whole credential, so editing starts from a read made after opening. A later
  // failed refresh keeps the form.
  const [isReady, setIsReady] = useState(!credential)
  if (!isReady && savedQuery.isFetchedAfterMount && savedQuery.isSuccess) setIsReady(true)
  const isPending = creation.isPending || update.isPending || deletion.isPending
  const canSubmit = credential ? canManageCredential : canCreateCredential

  const handleSubmit = (submitted: ParserCredentialCreate) => {
    if (isPending || !canSubmit) return
    const body = { ...submitted, ...model }
    const handleSaved = () => {
      toast.success(t(($) => $['modelProvider.auth.credentialSaved'], { ns: 'modelProvider' }))
      if (!credential) revealProviderModels(provider)
      modelCredentialDialog.close()
    }
    if (credential)
      update.mutate(
        { params, body: { ...body, credential_id: credential.credential_id } },
        { onSuccess: handleSaved },
      )
    else creation.mutate({ params, body }, { onSuccess: handleSaved })
  }

  return (
    <>
      <DialogBody>
        {isReady ? (
          <CredentialFields
            {...fields}
            id={formId}
            savedCredentials={saved}
            onSubmit={handleSubmit}
          />
        ) : savedQuery.isError ? (
          <CredentialLoadError error={savedQuery.error} onRetry={() => void savedQuery.refetch()} />
        ) : (
          <AuthFormSkeleton {...fields} />
        )}
      </DialogBody>
      <CredentialSubmitError error={credential ? update.error : creation.error} />
      <CredentialFooter payload={payload} form={formId} disabled={!isReady || !canSubmit}>
        {credential && canManageCredential && Object.values(saved ?? {}).some(Boolean) && (
          <DeleteCredential
            disabled={isPending}
            isDeleting={deletion.isPending}
            onDelete={({ onSuccess }) =>
              deletion.mutate(
                { params, query: { ...model, credential_id: credential.credential_id } },
                {
                  onSuccess: () => {
                    revealProviderModels(provider)
                    onSuccess()
                  },
                },
              )
            }
          />
        )}
      </CredentialFooter>
    </>
  )
}
