import type { ExternalAgentAssetResponse } from '@dify/contracts/api/console/external-agents/types.gen'
import { useMutation } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useRef, useState } from 'react'
import { editorResourceAtom } from '@/app/components/workflow/editor-resource/state'
import { useCollaborativeWorkflow } from '@/app/components/workflow/hooks/use-collaborative-workflow'
import { useNodesSyncDraft } from '@/app/components/workflow/hooks/use-nodes-sync-draft'
import { useWorkflowStore } from '@/app/components/workflow/store/workflow'
import { consoleQuery } from '@/service/console'
import { runWithCleanup } from '@/utils/run-with-cleanup'
import { throwError } from '@/utils/throw-error'
import { isExternalAgentWorkflowPreviewData } from './types'

export function useExternalAgentBinding(nodeId: string) {
  const resource = useAtomValue(editorResourceAtom)
  const workflowStore = useWorkflowStore()
  const { doSyncWorkflowDraft, handleSyncWorkflowDraft } = useNodesSyncDraft()
  const collaborativeWorkflow = useCollaborativeWorkflow()
  const changingRef = useRef(false)
  const [isChanging, setIsChanging] = useState(false)
  const [hasError, setHasError] = useState(false)
  const rebind = useMutation(
    consoleQuery.apps.byAppId.workflows.draft.externalAgentBindings.byNodeId.rebind.post.mutationOptions(
      { meta: { errorToast: false } },
    ),
  )

  const changeAgent = async (
    agent: ExternalAgentAssetResponse,
    { includeMatching, previousName }: { includeMatching: boolean; previousName?: string },
  ) => {
    if (resource.kind !== 'app' || changingRef.current) return false
    changingRef.current = true
    setIsChanging(true)
    setHasError(false)
    // Cancel the pending debounce; the awaited save includes every current author edit.
    workflowStore.getState().debouncedSyncWorkflowDraft.cancel?.()
    return await runWithCleanup(
      async () => {
        try {
          const saved = await doSyncWorkflowDraft(true)
          if (!saved?.hash) throwError(new Error('Draft save did not complete'))
          const rebound = await rebind.mutateAsync({
            params: { app_id: resource.appId, node_id: nodeId },
            body: {
              target_agent_id: agent.id,
              expected_hash: saved.hash,
              include_matching: includeMatching,
            },
          })
          const current = collaborativeWorkflow.getState()
          const changedIds = new Set(rebound.node_ids)
          let hasUpdatedTitle = false
          const nodes = current.nodes.map((node) => {
            if (!changedIds.has(node.id) || !isExternalAgentWorkflowPreviewData(node.data))
              return node
            const bindingEpoch = rebound.binding_epochs[node.id]
            const previousBinding = node.data.agent_binding
            const identityChanged =
              previousBinding?.agent_id !== agent.id ||
              previousBinding?.binding_epoch !== bindingEpoch
            const previousAgentName =
              (node.id === nodeId ? previousName : undefined) ??
              previousBinding?.original_reference?.display_name
            const shouldRename = identityChanged && node.data.title === previousAgentName
            hasUpdatedTitle ||= shouldRename
            return {
              ...node,
              data: {
                ...node.data,
                agent_binding: {
                  binding_type: 'roster_agent' as const,
                  agent_id: agent.id,
                  binding_epoch: bindingEpoch,
                  original_reference: {
                    workspace_id: agent.tenant_id,
                    agent_id: agent.id,
                    display_name: agent.name,
                  },
                },
                ...(shouldRename ? { title: agent.name } : {}),
                ...(identityChanged
                  ? {
                      _singleRunningStatus: undefined,
                      _isSingleRun: undefined,
                      _externalSingleRunExecutionId: undefined,
                      _externalSingleRunCreatedAt: undefined,
                    }
                  : {}),
              },
            }
          })
          // Apply the committed identities onto the current graph, keeping concurrent author edits.
          current.setNodes(nodes)
          workflowStore
            .getState()
            .setSyncWorkflowDraftHash(rebound.hash, { nodes, edges: current.edges })
          if (hasUpdatedTitle) handleSyncWorkflowDraft()
          return true
        } catch {
          setHasError(true)
          return false
        }
      },
      () => {
        changingRef.current = false
        setIsChanging(false)
      },
    )
  }
  return { changeAgent, isChanging, hasError }
}
