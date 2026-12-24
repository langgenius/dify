import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { useTranslation } from 'react-i18next'

type LoadErrorProps = {
  isRetrying: boolean
  onRetry: () => void
  className?: string
}

export function LoadError({ isRetrying, onRetry, className }: LoadErrorProps) {
  const { t } = useTranslation(['common'])

  return (
    <div
      className={cn(
        'flex min-h-8 items-center justify-center gap-2 system-xs-regular text-text-tertiary',
        className,
      )}
    >
      <span role="alert">{t(($) => $['errorBoundary.title'], { ns: 'common' })}</span>
      <Button size="sm" variant="secondary" loading={isRetrying} onClick={onRetry}>
        {t(($) => $['operation.retry'], { ns: 'common' })}
      </Button>
    </div>
  )
}
