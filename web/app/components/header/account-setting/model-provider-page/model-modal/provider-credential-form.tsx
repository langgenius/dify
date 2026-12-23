import type { ParserCredentialCreate } from '@dify/contracts/api/console/workspaces/types.gen'
import type { CredentialDialogPayload } from './handle'
import { DialogBody } from '@langgenius/dify-ui/dialog'
import { skipToken, useMutation, useQuery } from '@tanstack/react-query'
import { useId } from 'react'
import { AuthFormSkeleton } from '@/app/components/base/form/form-scenarios/auth/skeleton'
import { useCredentialPermissions } from '@/hooks/use-credential-permissions'
import { consoleQuery } from '@/service/console'
import { useRefreshModel } from '../hooks'
import { hasCredentialValues } from '../utils'
import { CredentialFields } from './credential-fields'
import { DeleteCredential } from './delete-credential'
import { CredentialFooter } from './footer'
import { modelCredentialDialog } from './handle'
import { credentialSubmission } from './submission'
import { useCredentialFields } from './use-credential-fields'
import { useCredentialSaved } from './use-credential-saved'

const { credentials } = consoleQuery.workspaces.current.modelProviders.byProvider

export function ProviderCredentialForm(payload: CredentialDialogPayload) {
  const { provider, mode, credential } = payload
  const params = { provider: provider.provider }
  const formId = useId()
  const { canCreateCredential, canManageCredential } = useCredentialPermissions()
  const { handleRefreshModel } = useRefreshModel()
  const handleSaved = useCredentialSaved(payload)
  const { data: saved, isLoading } = useQuery(
    credentials.get.queryOptions({
      input: credential
        ? { params, query: { credential_id: credential.credential_id } }
        : skipToken,
    }),
  )
  const creation = useMutation(
    credentials.post.mutationOptions({
      ...credentialSubmission,
      onSuccess: (_data, { body }) => handleSaved(body),
    }),
  )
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

  const handleSubmit = (body: ParserCredentialCreate) => {
    if (isPending || !canSubmit) return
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
        {credential && canManageCredential && hasCredentialValues(saved?.credentials) && (
          <DeleteCredential
            disabled={isPending}
            isDeleting={deletion.isPending}
            onDelete={(options) =>
              deletion.mutate(
                { params, body: { credential_id: credential.credential_id } },
                options,
              )
            }
          />
        )}
      </CredentialFooter>
    </>
  )
}
