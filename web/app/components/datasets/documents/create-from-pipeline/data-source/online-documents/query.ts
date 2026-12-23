import type { DataSourceNodeType } from '@/app/components/workflow/nodes/data-source/types'
import type { DataSourceNotionWorkspace } from '@/models/common'
import type { DataSourceNodeCompletedResponse, DataSourceNodeErrorResponse } from '@/types/pipeline'
import { queryOptions, skipToken } from '@tanstack/react-query'
import { DatasourceType } from '@/models/pipeline'
import { consoleClient } from '@/service/console'

/** The node ran and explains why it has no pages. */
export class DatasourceNodeError extends Error {}

/** The nodes take plain values; the node data also says where each one comes from. */
const toInputs = (parameters: DataSourceNodeType['datasource_parameters'] | undefined) =>
  Object.fromEntries(
    Object.entries(parameters ?? {}).map(([key, value]) => [
      key,
      typeof value === 'object' && value !== null && 'value' in value ? value.value : value,
    ]),
  )

/** The pages a credential gives access to. Reading them runs the node, so only opening it does. */
export const onlineDocumentsQueryOptions = ({
  pipelineId,
  nodeId,
  isInPipeline,
  parameters,
  credentialId,
}: {
  pipelineId: string | null | undefined
  nodeId: string
  /** Runs the draft workflow when true, the published one otherwise. */
  isInPipeline: boolean
  parameters: DataSourceNodeType['datasource_parameters'] | undefined
  credentialId: string
}) => {
  const input = {
    // The run is requested even before the dataset is loaded, as it always was.
    params: { pipeline_id: String(pipelineId), node_id: nodeId },
    body: {
      inputs: toInputs(parameters),
      credential_id: credentialId,
      datasource_type: DatasourceType.onlineDocument,
    },
  }
  return queryOptions({
    queryKey: ['online-documents', { isInPipeline }, input],
    queryFn: credentialId
      ? async ({ signal }) => {
          const workflows = consoleClient.rag.pipelines.byPipelineId.workflows
          const { post } = (isInPipeline ? workflows.draft : workflows.published).datasource.nodes
            .byNodeId.run
          const events = await post(input, { signal, context: { stream: true } })
          for await (const event of events as AsyncIterable<
            DataSourceNodeCompletedResponse | DataSourceNodeErrorResponse
          >) {
            if (event.event === 'datasource_completed')
              return event.data as DataSourceNotionWorkspace[]
            if (event.event === 'datasource_error') throw new DatasourceNodeError(event.error)
          }
          throw new Error('The datasource node ended without a result')
        }
      : skipToken,
    staleTime: 0,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
    retry: false,
    // The page list shows the failure itself.
    meta: { errorToast: false },
  })
}
