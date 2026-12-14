'use client'

import { Button } from '@langgenius/dify-ui/button'
import { useQueryErrorResetBoundary } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { isUnauthorizedError } from '@/service/http-error'
import { LoadingPlaceholder } from './components/base/loading-placeholder'

type Props = {
  error: Error & { digest?: string }
  retry: () => void
}

export default function AppError({ error, retry }: Props) {
  const { t } = useTranslation(['common'])
  const { reset: resetQueries } = useQueryErrorResetBoundary()

  console.error(error)

  if (isUnauthorizedError(error))
    return <LoadingPlaceholder className="min-h-dvh flex-1 bg-background-body" />

  return (
    <div className="flex h-screen w-screen flex-col items-center justify-center gap-4 bg-background-body">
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
