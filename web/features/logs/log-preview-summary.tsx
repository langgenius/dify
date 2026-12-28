import { Button } from '@langgenius/dify-ui/button'
import { useTranslation } from 'react-i18next'

type LogPreviewSummaryProps = {
  summary: string
  description?: string
  error?: string
  retrying?: boolean
  onRetry?: () => void
}

export function LogPreviewSummary({
  summary,
  description,
  error,
  retrying,
  onRetry,
}: LogPreviewSummaryProps) {
  const { t } = useTranslation(['common'])

  return (
    <div className="flex min-h-14 items-center gap-2 rounded-xl bg-background-section p-3">
      <div className="min-w-0 flex-1">
        <p role="status" className="system-sm-semibold text-text-secondary">
          {!error && summary}
        </p>
        {error && (
          <p role="alert" className="system-sm-semibold text-text-destructive">
            {error}
          </p>
        )}
        {!error && description && (
          <p className="mt-0.5 system-xs-regular text-text-tertiary">{description}</p>
        )}
      </div>
      {error && onRetry && (
        <Button type="button" variant="secondary" size="sm" loading={retrying} onClick={onRetry}>
          {t(($) => $['operation.retry'])}
        </Button>
      )}
    </div>
  )
}
