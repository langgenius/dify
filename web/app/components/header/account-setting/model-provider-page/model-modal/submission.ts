import type { Mutation } from '@tanstack/react-query'
import { reportRequestError } from '@/app/query-error-toast'

const scope = { id: 'model-credential-dialog' }

/**
 * Options for every write the credential dialog makes. The shared scope runs them one at a time
 * and lets the dialog's Root, which outlives the lazily loaded form, find a pending one.
 */
export const credentialSubmission = {
  networkMode: 'always' as const,
  scope,
  // The mutation cache reports HTTP failures; this covers requests that never got a response.
  onError: (error: Error) => reportRequestError(error),
}

export const credentialSubmissionFilter = {
  predicate: (mutation: Mutation<unknown, Error, unknown>) =>
    mutation.options.scope?.id === scope.id,
}
