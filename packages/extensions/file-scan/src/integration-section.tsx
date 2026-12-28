import type {
  IntegrationSectionExtension,
  IntegrationSectionLayoutRenderer,
} from '@dify/web-sdk/extensions'
import { lazy, Suspense } from 'react'
import { useTranslation } from 'react-i18next'
import { useFileScanEnabled } from './provider-types'

const LazyFileScanProvidersPage = lazy(() =>
  import('./scanner-page').then((m) => ({ default: m.FileScanProvidersPage })),
)

function FileScanProvidersPageBoundary({ layout }: { layout: IntegrationSectionLayoutRenderer }) {
  return (
    <Suspense fallback={null}>
      <LazyFileScanProvidersPage layout={layout} />
    </Suspense>
  )
}

function useFileScanNavEntry() {
  const { t } = useTranslation(['fileScan'])
  const enabled = useFileScanEnabled()
  if (!enabled) return null

  const title = t(($) => $['settings.title'], { ns: 'fileScan' })
  return {
    item: {
      section: 'file-scan' as const,
      label: title,
      icon: 'i-ri-shield-check-line',
      iconClassName: 'size-4',
    },
    header: {
      title,
      description: t(($) => $['settings.description'], { ns: 'fileScan' }),
    },
  }
}

export const fileScanIntegrationSection: IntegrationSectionExtension = {
  id: 'file-scan',
  pathSegment: 'file-scan',
  useEnabled: useFileScanEnabled,
  useNavEntry: useFileScanNavEntry,
  Component: FileScanProvidersPageBoundary,
}
