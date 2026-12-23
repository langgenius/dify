import { isNetworkError, isTimeoutError } from '@/service/client-error'
import { describeRequestError } from '@/service/request-error-message'
import { getRequestErrorTranslator } from '@/service/request-error-translator'

/**
 * The text of an error, or `undefined` for the caller's translated fallback. A request that got no
 * response has only the transport's own text, which names the URL, so its translation is used.
 */
export function getErrorMessage(error: unknown): string | undefined {
  if (isNetworkError(error) || isTimeoutError(error)) {
    const t = getRequestErrorTranslator()
    return t && describeRequestError(error, { t })
  }
  return error instanceof Error ? error.message || undefined : undefined
}
