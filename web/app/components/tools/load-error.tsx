import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { useTranslation } from 'react-i18next'

type ToolsLoadErrorProps = {
  className?: string
  isRetrying: boolean
  onRetry: () => void
}

export function ToolsLoadError({ className, isRetrying, onRetry }: ToolsLoadErrorProps) {
  const { t } = useTranslation(['common'])

  return (
    <div className={cn('flex flex-col items-center gap-2 py-4', className)}>
      <span className="system-sm-regular text-text-tertiary" role="alert">
        {t(($) => $['errorBoundary.title'], { ns: 'common' })}
      </span>
      <Button loading={isRetrying} onClick={onRetry}>
        {t(($) => $['operation.retry'], { ns: 'common' })}
      </Button>
    </div>
  )
}
