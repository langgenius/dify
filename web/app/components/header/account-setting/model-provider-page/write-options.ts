import { reportRequestError } from '@/app/query-error-toast'

/** Options for model provider writes: an offline write fails at once, and visibly. */
export const modelProviderWrite = {
  networkMode: 'always' as const,
  // The mutation cache reports HTTP failures; this covers requests that never got a response.
  onError: (error: Error) => reportRequestError(error),
}
