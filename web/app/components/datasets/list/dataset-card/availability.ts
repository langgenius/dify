import type { DatasetCardItem } from './types'

export const isDatasetAvailable = (dataset: DatasetCardItem) =>
  !!dataset.embedding_available && dataset.reranking_available !== false
