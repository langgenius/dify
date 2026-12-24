import { Button } from '@langgenius/dify-ui/button'
import { useTranslation } from 'react-i18next'
import { useRequestErrorMessage } from '@/service/use-request-error-message'

type CredentialLoadErrorProps = {
  error: Error
  onRetry: () => void
}

export function CredentialLoadError({ error, onRetry }: CredentialLoadErrorProps) {
  const { t } = useTranslation(['common'])
  const message = useRequestErrorMessage(error)

  return (
    <div className="flex min-h-48 flex-col items-center justify-center gap-3">
      <p role="alert" className="text-sm text-text-destructive">
        {message}
      </p>
      <Button onClick={onRetry}>{t(($) => $['operation.retry'], { ns: 'common' })}</Button>
    </div>
  )
}
