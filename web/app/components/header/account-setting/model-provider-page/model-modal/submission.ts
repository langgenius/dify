import type { Mutation } from '@tanstack/react-query'
import { useIsMutating } from '@tanstack/react-query'
import { modelProviderWrite } from '../write-options'

const scope = { id: 'model-credential-dialog' }

/**
 * Options for every write the credential dialog makes. The shared scope runs them one at a time
 * and lets the dialog's Root, which outlives the lazily loaded form, find a pending one.
 */
export const credentialSubmission = { ...modelProviderWrite, scope }

export const credentialSubmissionFilter = {
  predicate: (mutation: Mutation<unknown, Error, unknown>) =>
    mutation.options.scope?.id === scope.id,
}

/** Whether the dialog refuses to close, so its close controls can show it. */
export const useIsCredentialSubmitting = () => useIsMutating(credentialSubmissionFilter) > 0
