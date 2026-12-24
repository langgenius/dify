import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { useTranslation } from 'react-i18next'

type LoadErrorProps = {
  className?: string
  /** For a retry that keeps this error on screen while it runs. */
  isRetrying?: boolean
  onRetry: () => void
  /** `section` stands in for a whole list, `inline` for a row or a field. */
  variant?: 'section' | 'inline'
}

/** Takes the place of content that could not be loaded. */
export function LoadError({
  className,
  isRetrying = false,
  onRetry,
  variant = 'section',
}: LoadErrorProps) {
  const { t } = useTranslation(['common'])
  const isInline = variant === 'inline'

  return (
    <div
      className={cn(
        'flex items-center gap-2 text-text-tertiary',
        isInline ? 'min-h-8 justify-center system-xs-regular' : 'flex-col py-4 system-sm-regular',
        className,
      )}
    >
      <span role="alert">{t(($) => $['errorBoundary.title'], { ns: 'common' })}</span>
      <Button size={isInline ? 'sm' : 'md'} loading={isRetrying} onClick={onRetry}>
        {t(($) => $['operation.retry'], { ns: 'common' })}
      </Button>
    </div>
  )
}
