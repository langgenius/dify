import { getImportedToolGraph } from '@/app/components/workflow/nodes/tool/authorization-config'
import { importedPipelineDraft } from '@/app/components/workflow/utils/imported-draft'
import { reportRequestError } from '@/app/query-error-toast'
import { consoleClient } from '@/service/console'
import { fetchPipelineWorkflowDraft } from '@/service/workflow'

export async function prepareImportedPipelineDraft(pipelineId: string) {
  const draft = await fetchPipelineWorkflowDraft(pipelineId)
  const graph = getImportedToolGraph(draft.graph, 'knowledge-pipeline')
  if (graph === draft.graph) return draft

  // Patch only the graph. The server retains the imported variables, including secrets.
  const saved = await consoleClient.rag.pipelines.byPipelineId.workflows.draft.post({
    params: { pipeline_id: pipelineId },
    body: { graph, hash: draft.hash },
  })
  return { ...draft, graph, hash: saved.hash, updated_at: saved.updated_at }
}

export async function prepareNewPipeline(
  pipelineId: string,
  checkDependencies: (id: string, isPipeline: boolean) => Promise<unknown>,
) {
  const [draft] = await Promise.all([
    prepareImportedPipelineDraft(pipelineId).catch(reportRequestError),
    checkDependencies(pipelineId, true).catch(reportRequestError),
  ])
  if (draft) importedPipelineDraft.prepare(pipelineId, draft)
}
