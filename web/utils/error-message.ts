import { isUnansweredRequest } from '@/service/client-error'
import { describeRequestError } from '@/service/request-error-message'
import { actionFailedMessage, getRequestErrorTranslator } from '@/service/request-error-translator'

/**
 * An error's own text, or `undefined` when it has none. A request that got no answer has only the
 * transport's text, which names the URL, so it is translated. Server errors are not: use
 * `useRequestErrorMessage` in new code, which also translates those by their code.
 */
export function getErrorMessage(error: unknown): string | undefined {
  if (isUnansweredRequest(error)) {
    const t = getRequestErrorTranslator()
    return t ? describeRequestError(error, { t }) : actionFailedMessage()
  }
  return error instanceof Error ? error.message || undefined : undefined
}
