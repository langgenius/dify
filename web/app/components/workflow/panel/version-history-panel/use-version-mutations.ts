import type { EditorResource } from '@/app/components/workflow/editor-resource/resource'
import { useMutation } from '@tanstack/react-query'
import { useCallback } from 'react'
import { consoleQuery } from '@/service/console'

type UpdateVersionParams = {
  versionId: string
  title: string
  releaseNotes: string
}

/**
 * Composes the per-resource generated workflow version mutations so the cache policies
 * registered in `service/console/policies/` still run for each editor resource kind.
 * Callers show their own failure messages.
 */
export function useVersionMutations(resource: EditorResource) {
  const { mutateAsync: updateAppVersion } = useMutation(
    consoleQuery.apps.byAppId.workflows.byWorkflowId.patch.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const { mutateAsync: updatePipelineVersion } = useMutation(
    consoleQuery.rag.pipelines.byPipelineId.workflows.byWorkflowId.patch.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const { mutateAsync: updateSnippetVersion } = useMutation(
    consoleQuery.snippets.bySnippetId.workflows.byWorkflowId.patch.mutationOptions({
      meta: { errorToast: false },
    }),
  )

  const { mutateAsync: deleteAppVersion } = useMutation(
    consoleQuery.apps.byAppId.workflows.byWorkflowId.delete.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const { mutateAsync: deletePipelineVersion } = useMutation(
    consoleQuery.rag.pipelines.byPipelineId.workflows.byWorkflowId.delete.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const { mutateAsync: deleteSnippetVersion } = useMutation(
    consoleQuery.snippets.bySnippetId.workflows.byWorkflowId.delete.mutationOptions({
      meta: { errorToast: false },
    }),
  )

  const updateWorkflow = useCallback(
    ({ versionId, title, releaseNotes }: UpdateVersionParams) => {
      const body = { marked_name: title, marked_comment: releaseNotes }
      switch (resource.kind) {
        case 'app':
          return updateAppVersion({
            params: { app_id: resource.appId, workflow_id: versionId },
            body,
          })
        case 'knowledge-pipeline':
          return updatePipelineVersion({
            params: { pipeline_id: resource.pipelineId, workflow_id: versionId },
            body,
          })
        case 'snippet':
          return updateSnippetVersion({
            params: { snippet_id: resource.snippetId, workflow_id: versionId },
            body,
          })
      }
    },
    [resource, updateAppVersion, updatePipelineVersion, updateSnippetVersion],
  )

  const deleteWorkflow = useCallback(
    (versionId: string) => {
      switch (resource.kind) {
        case 'app':
          return deleteAppVersion({ params: { app_id: resource.appId, workflow_id: versionId } })
        case 'knowledge-pipeline':
          return deletePipelineVersion({
            params: { pipeline_id: resource.pipelineId, workflow_id: versionId },
          })
        case 'snippet':
          return deleteSnippetVersion({
            params: { snippet_id: resource.snippetId, workflow_id: versionId },
          })
      }
    },
    [resource, deleteAppVersion, deletePipelineVersion, deleteSnippetVersion],
  )

  return { updateWorkflow, deleteWorkflow }
}
