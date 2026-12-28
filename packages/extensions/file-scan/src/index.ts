import type { DifyWebExtension } from '@dify/web-sdk/extensions'
import { fileScanDatasetSettingsSection } from './dataset-settings-section'
import { fileScanIntegrationSection } from './integration-section'
import { fileScanPolicies } from './policies'

export const extension: DifyWebExtension = {
  id: 'file-scan',
  integrationSections: [fileScanIntegrationSection],
  datasetSettingsSections: [fileScanDatasetSettingsSection],
  queryPolicies: (query) => ({
    fileScan: fileScanPolicies(query),
  }),
}
