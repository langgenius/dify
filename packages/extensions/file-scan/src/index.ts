import type { DifyWebExtension } from '@dify/web-sdk/extensions'
import { fileScanDatasetSettingsSection } from './dataset-settings-section'
import { fileScanIntegrationSection } from './integration-section'
import { fileScanPolicies } from './policies'
import { fileScanUploadFeedback } from './upload-scan-feedback'

export const extension: DifyWebExtension = {
  id: 'file-scan',
  integrationSections: [fileScanIntegrationSection],
  datasetSettingsSections: [fileScanDatasetSettingsSection],
  uploadScanFeedback: fileScanUploadFeedback,
  queryPolicies: (query) => ({
    fileScan: fileScanPolicies(query),
  }),
}
