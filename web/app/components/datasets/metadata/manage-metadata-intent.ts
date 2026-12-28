let pendingManageMetadataDatasetId: string | null = null

export const requestManageMetadataOpen = (datasetId: string) => {
  pendingManageMetadataDatasetId = datasetId
}

export const hasPendingManageMetadataOpen = (datasetId: string): boolean => {
  return pendingManageMetadataDatasetId === datasetId
}

export const consumeManageMetadataOpen = (datasetId: string): boolean => {
  if (pendingManageMetadataDatasetId !== datasetId) return false
  pendingManageMetadataDatasetId = null
  return true
}
