import type { MutationFilters } from '@tanstack/react-query'
import { matchMutation } from '@tanstack/react-query'
import { consoleQuery } from '@/service/console'

const { credentials, models } = consoleQuery.workspaces.current.modelProviders.byProvider

/** Options for the dialog's submissions: an offline one fails at once, and the form shows why. */
export const credentialSubmission = {
  networkMode: 'always',
  meta: { errorToast: false },
} as const

// Only the credential dialog makes these writes, so a pending one is always its own.
const submissionKeys = [
  credentials.post.mutationKey(),
  credentials.put.mutationKey(),
  models.credentials.post.mutationKey(),
  models.credentials.put.mutationKey(),
  models.credentials.switch.post.mutationKey(),
]

/** Finds a pending submission from the dialog's Root, which outlives the lazily loaded form. */
export const credentialSubmissionFilter: MutationFilters = {
  predicate: (mutation) =>
    submissionKeys.some((mutationKey) => matchMutation({ mutationKey, exact: true }, mutation)),
}
