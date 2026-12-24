import { Button } from '@langgenius/dify-ui/button'
import { useTranslation } from 'react-i18next'
import { useRequestErrorMessage } from '@/service/use-request-error-message'

type CredentialLoadErrorProps = {
  /** Why the request failed. Without one, the answer lacks what was asked for. */
  error: Error | null
  onRetry: () => void
}

export function CredentialLoadError({ error, onRetry }: CredentialLoadErrorProps) {
  const { t } = useTranslation(['common'])
  const message = useRequestErrorMessage(error)

  return (
    <div className="flex min-h-48 flex-col items-center justify-center gap-3">
      <p role="alert" className="text-sm text-text-destructive">
        {message ?? t(($) => $['errorBoundary.title'], { ns: 'common' })}
      </p>
      <Button onClick={onRetry}>{t(($) => $['operation.retry'], { ns: 'common' })}</Button>
    </div>
  )
}
