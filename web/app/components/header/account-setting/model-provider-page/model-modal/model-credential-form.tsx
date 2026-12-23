import type { ParserCredentialCreate } from '@dify/contracts/api/console/workspaces/types.gen'
import type { CredentialDialogPayload } from './handle'
import { zModelType } from '@dify/contracts/api/console/workspaces/zod.gen'
import { DialogBody } from '@langgenius/dify-ui/dialog'
import { skipToken, useMutation, useQuery } from '@tanstack/react-query'
import { useId } from 'react'
import { AuthFormSkeleton } from '@/app/components/base/form/form-scenarios/auth/skeleton'
import { useCredentialPermissions } from '@/hooks/use-credential-permissions'
import { consoleQuery } from '@/service/console'
import { ConfigurationMethodEnum, ModelModalModeEnum } from '../declarations'
import { useRefreshModel } from '../hooks'
import { hasCredentialValues, resolveCredentialModel } from '../utils'
import { CredentialFields } from './credential-fields'
import { DeleteCredential } from './delete-credential'
import { CredentialFooter } from './footer'
import { modelCredentialDialog } from './handle'
import { credentialSubmission } from './submission'
import { useCreateModelCredential } from './use-create-model-credential'
import { useCredentialFields } from './use-credential-fields'
import { useCredentialSaved } from './use-credential-saved'

const { credentials } = consoleQuery.workspaces.current.modelProviders.byProvider.models

/** The custom model named in the submitted form itself. */
function readSubmittedModel({ __model_name: model, __model_type }: Record<string, unknown>) {
  const { data: model_type } = zModelType.safeParse(__model_type)
  if (typeof model === 'string' && model && model_type) return { model, model_type }
}

/** Adds a custom model with its credential, or edits a credential of an existing model. */
export function ModelCredentialForm(payload: CredentialDialogPayload) {
  const { provider, configurateMethod, mode, credential } = payload
  const params = { provider: provider.provider }
  const model = resolveCredentialModel(
    payload.model,
    payload.currentCustomConfigurationModelFixedFields,
  )
  const formId = useId()
  const { canCreateCredential, canManageCredential } = useCredentialPermissions()
  const { handleRefreshModel } = useRefreshModel()
  const handleSaved = useCredentialSaved(payload)
  const { data: saved, isLoading } = useQuery(
    credentials.get.queryOptions({
      input:
        credential && model
          ? {
              params,
              query: {
                ...model,
                credential_id: credential.credential_id,
                config_from:
                  configurateMethod === ConfigurationMethodEnum.predefinedModel
                    ? 'predefined-model'
                    : 'custom-model',
              },
            }
          : skipToken,
    }),
  )
  const creation = useCreateModelCredential(payload)
  const update = useMutation(
    credentials.put.mutationOptions({
      ...credentialSubmission,
      onSuccess: (_data, { body }) => handleSaved(body),
    }),
  )
  const deletion = useMutation(
    credentials.delete.mutationOptions({
      ...credentialSubmission,
      onSuccess: () => handleRefreshModel(provider, undefined, true),
    }),
  )
  const isPending = creation.isPending || update.isPending || deletion.isPending
  const canSubmit = credential ? canManageCredential : canCreateCredential
  const fields = useCredentialFields(payload, saved?.credentials)

  const handleSubmit = (submitted: ParserCredentialCreate) => {
    if (isPending || !canSubmit) return
    const target =
      mode === ModelModalModeEnum.configCustomModel
        ? readSubmittedModel(submitted.credentials)
        : model
    if (!target) return
    const body = { ...submitted, ...target }
    const options = { onSuccess: () => modelCredentialDialog.close() }
    if (credential)
      update.mutate({ params, body: { ...body, credential_id: credential.credential_id } }, options)
    else creation.mutate({ params, body }, options)
  }

  return (
    <>
      <DialogBody>
        {isLoading ? (
          <AuthFormSkeleton {...fields} />
        ) : (
          <CredentialFields {...fields} id={formId} disabled={isPending} onSubmit={handleSubmit} />
        )}
      </DialogBody>
      <CredentialFooter
        provider={provider}
        mode={mode}
        isPending={isPending}
        type="submit"
        form={formId}
        disabled={isLoading || !canSubmit}
      >
        {credential && model && canManageCredential && hasCredentialValues(saved?.credentials) && (
          <DeleteCredential
            disabled={isPending}
            isDeleting={deletion.isPending}
            onDelete={(options) =>
              deletion.mutate(
                { params, query: { ...model, credential_id: credential.credential_id } },
                options,
              )
            }
          />
        )}
      </CredentialFooter>
    </>
  )
}
