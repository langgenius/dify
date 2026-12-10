'use client'

import { Button } from '@langgenius/dify-ui/button'
import { useQueryErrorResetBoundary } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { isUnauthorizedError } from '@/service/http-error'

type Props = {
  error: Error & { digest?: string }
  retry: () => void
}

export default function ConsoleError({ error, retry }: Props) {
  const { t } = useTranslation(['common'])
  const { reset: resetQueries } = useQueryErrorResetBoundary()

  console.error(error)

  // 401 already triggered jumpTo(/signin) inside service/base.ts. Render Loading
  // until the browser navigation completes, matching main's Splash behavior.
  // Showing the "Try again" button here would just flash for a few frames before
  // the page navigates away, and clicking it would 401 again anyway.
  if (isUnauthorizedError(error))
    return <LoadingPlaceholder className="min-h-dvh flex-1 bg-background-body" />

  return (
    <div className="flex h-full min-h-0 w-full flex-1 flex-col items-center justify-center gap-4 bg-background-body">
      <div className="system-sm-regular text-text-tertiary">
        {t(($) => $['errorBoundary.message'])}
      </div>
      <Button
        size="small"
        variant="secondary"
        onClick={() => {
          resetQueries()
          retry()
        }}
      >
        {t(($) => $['errorBoundary.tryAgain'])}
      </Button>
    </div>
  )
}
