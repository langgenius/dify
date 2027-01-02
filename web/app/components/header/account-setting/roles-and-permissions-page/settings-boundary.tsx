import type { ReactNode } from 'react'
import { Button } from '@langgenius/dify-ui/button'
import { Suspense } from 'react'
import { useTranslation } from 'react-i18next'
import ErrorBoundary from '@/app/components/base/error-boundary'

export function SettingsBoundary({
  children,
  fallback,
}: {
  children: ReactNode
  fallback: ReactNode
}) {
  return (
    <ErrorBoundary fallback={(_error, retry) => <LoadError onRetry={retry} />}>
      <Suspense fallback={fallback}>{children}</Suspense>
    </ErrorBoundary>
  )
}

export function LoadError({ isRetrying, onRetry }: { isRetrying?: boolean; onRetry: () => void }) {
  const { t } = useTranslation(['common', 'permission'])

  return (
    <div role="alert" className="flex items-center justify-center gap-3 py-10">
      <span className="system-sm-regular text-text-tertiary">
        {t(($) => $.loadFailed, { ns: 'permission' })}
      </span>
      <Button size="sm" loading={isRetrying} onClick={onRetry}>
        {t(($) => $['operation.retry'], { ns: 'common' })}
      </Button>
    </div>
  )
}
