import type { CredentialDialogPayload } from './handle'
import { useMutation } from '@tanstack/react-query'
import { consoleQuery } from '@/service/console'
import { credentialSubmission } from './submission'
import { useCredentialSaved } from './use-credential-saved'

export function useCreateModelCredential(payload: CredentialDialogPayload) {
  const handleSaved = useCredentialSaved(payload)

  return useMutation(
    consoleQuery.workspaces.current.modelProviders.byProvider.models.credentials.post.mutationOptions(
      {
        ...credentialSubmission,
        onSuccess: (_data, { body }) => handleSaved(body),
      },
    ),
  )
}
