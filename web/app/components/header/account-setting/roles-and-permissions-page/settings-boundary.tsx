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
  const { t } = useTranslation(['common'])

  return (
    <ErrorBoundary
      fallback={(_error, retry) => (
        <div role="alert" className="flex items-center justify-center gap-3 py-10">
          <span className="system-sm-regular text-text-tertiary">
            {t(($) => $['api.actionFailed'])}
          </span>
          <Button size="sm" onClick={retry}>
            {t(($) => $['operation.retry'])}
          </Button>
        </div>
      )}
    >
      <Suspense fallback={fallback}>{children}</Suspense>
    </ErrorBoundary>
  )
}
