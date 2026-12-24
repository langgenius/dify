import { Button } from '@langgenius/dify-ui/button'
import { useTranslation } from 'react-i18next'

export function LoadError({ onRetry }: { onRetry: () => void }) {
  const { t } = useTranslation(['common'])

  return (
    <div className="flex flex-col items-center gap-2 py-4">
      <span className="system-sm-regular text-text-tertiary" role="alert">
        {t(($) => $['errorBoundary.title'], { ns: 'common' })}
      </span>
      <Button onClick={onRetry}>{t(($) => $['operation.retry'], { ns: 'common' })}</Button>
    </div>
  )
}
