import type { MutationFilters } from '@tanstack/react-query'
import { isPlainObject } from 'es-toolkit/predicate'
import { consoleQuery } from '@/service/console'

export function documentRenameFilter(datasetId: string, documentId: string): MutationFilters {
  return {
    mutationKey: consoleQuery.datasets.byDatasetId.documents.byDocumentId.rename.post.mutationKey(),
    predicate: ({ state: { variables } }) =>
      isPlainObject(variables) &&
      variables.params?.dataset_id === datasetId &&
      variables.params?.document_id === documentId,
  }
}
