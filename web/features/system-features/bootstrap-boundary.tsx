import type { ReactNode } from 'react'
import { Button } from '@langgenius/dify-ui/button'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { StartupPlaceholder } from '@/app/components/base/loading-placeholder'
import { isClient } from '@/utils/client'
import { systemFeaturesQueryOptions } from './client'

export function SystemFeaturesBootstrapBoundary({ children }: { children: ReactNode }) {
  const { t } = useTranslation(['common'])
  const { data, error, isFetching, refetch } = useQuery({
    ...systemFeaturesQueryOptions(),
    enabled: isClient,
  })

  if (data) return children
  if (!error || isFetching) return <StartupPlaceholder label={t(($) => $.loading)} />

  return (
    <div className="flex min-h-dvh w-full flex-1 flex-col items-center justify-center gap-4 bg-background-body">
      <title>{t(($) => $['errorBoundary.title'])}</title>
      <div role="alert" className="system-sm-regular text-text-tertiary">
        {t(($) => $['errorBoundary.message'])}
      </div>
      <Button size="sm" variant="secondary" onClick={() => void refetch()}>
        {t(($) => $['errorBoundary.tryAgain'])}
      </Button>
    </div>
  )
}
