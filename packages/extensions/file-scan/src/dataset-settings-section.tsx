import type {
  DatasetSettingsSectionController,
  DatasetSettingsSectionExtension,
} from '@dify/web-sdk/extensions'
import type { FileScanPolicyController } from './use-file-scan-policy'
import { toast } from '@dify/web-sdk/notifications'
import { lazy, Suspense } from 'react'
import { useTranslation } from 'react-i18next'
import { useFileScanPolicyController } from './use-file-scan-policy'

const LazyFileScanSetting = lazy(() =>
  import('./file-scan-setting').then((m) => ({ default: m.FileScanSetting })),
)

type DatasetFileScanController = DatasetSettingsSectionController & {
  raw: FileScanPolicyController
}

function useDatasetFileScanController({
  active,
  datasetId,
  isExternalProvider,
  product = 'dataset',
  readonly,
}: {
  active?: boolean
  datasetId: string
  isExternalProvider: boolean
  product?: 'dataset' | 'knowledge-fs'
  readonly: boolean
}): DatasetFileScanController {
  const { t } = useTranslation(['fileScan'])
  const raw = useFileScanPolicyController({
    // An external knowledge base stores no uploaded files, so there is nothing to scan.
    active: active ?? !isExternalProvider,
    product,
    readonly,
    resourceId: datasetId,
  })

  return {
    active: raw.active,
    dirty: raw.dirty,
    isSaving: raw.isSaving,
    raw,
    reset: raw.reset,
    save: async () => {
      const result = await raw.save()
      if (result.status === 'invalid') {
        toast.error(t(($) => $['policy.scannerRequired'], { ns: 'fileScan' }))
        return false
      }
      if (result.status === 'failed') {
        toast.error(result.errorMessage ?? t(($) => $['policy.saveFailed'], { ns: 'fileScan' }))
        return false
      }
      return true
    },
  }
}

function DatasetFileScanSection({ controller }: { controller: DatasetSettingsSectionController }) {
  const { raw } = controller as DatasetFileScanController
  return (
    <Suspense fallback={null}>
      <LazyFileScanSetting controller={raw} />
    </Suspense>
  )
}

export const fileScanDatasetSettingsSection: DatasetSettingsSectionExtension = {
  id: 'file-scan',
  useController: useDatasetFileScanController,
  Component: DatasetFileScanSection,
}
