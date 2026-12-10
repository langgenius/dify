import type { StreamCallbacks } from '@/service/event-stream'
import type { WorkflowVersionListItem } from '@/service/workflow-queries'
import type { SnippetDraftRunPayload } from '@/types/snippet'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { produce } from 'immer'
import { useAtomValue } from 'jotai'
import { useCallback, useRef } from 'react'
import { useReactFlow, useStoreApi } from 'reactflow'
import { snippetIdentityAtom } from '@/app/components/workflow/editor-resource/state'
import { useSetWorkflowVarsWithValue } from '@/app/components/workflow/hooks/use-fetch-workflow-inspect-vars'
import { useWorkflowRunEvent } from '@/app/components/workflow/hooks/use-workflow-run-event/use-workflow-run-event'
import { useWorkflowUpdate } from '@/app/components/workflow/hooks/use-workflow-update'
import { useWorkflowStore } from '@/app/components/workflow/store/workflow'
import { WorkflowRunningStatus } from '@/app/components/workflow/types'
import {
  toGraphEdges,
  toGraphNodes,
  toStoredViewport,
} from '@/app/components/workflow/utils/published-workflow'
import { consoleClient, consoleQuery } from '@/service/console'
import { streamEvents } from '@/service/event-stream'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import { lastRunQueryKey, workflowRunHistoryQueryOptions } from '@/service/workflow-queries'
import { useNodesSyncDraft } from './use-nodes-sync-draft'

export const useSnippetRun = () => {
  const resource = useAtomValue(snippetIdentityAtom)
  const { snippetId } = resource
  const store = useStoreApi()
  const workflowStore = useWorkflowStore()
  const reactflow = useReactFlow()
  const { doSyncWorkflowDraft } = useNodesSyncDraft(snippetId)
  const { handleUpdateWorkflowCanvas } = useWorkflowUpdate()

  const {
    handleWorkflowStarted,
    handleWorkflowFinished,
    handleWorkflowFailed,
    handleWorkflowNodeStarted,
    handleWorkflowNodeFinished,
    handleWorkflowNodeIterationStarted,
    handleWorkflowNodeIterationNext,
    handleWorkflowNodeIterationFinished,
    handleWorkflowNodeLoopStarted,
    handleWorkflowNodeLoopNext,
    handleWorkflowNodeLoopFinished,
    handleWorkflowNodeRetry,
    handleWorkflowAgentLog,
    handleWorkflowTextChunk,
    handleWorkflowTextReplace,
  } = useWorkflowRunEvent()

  const abortControllerRef = useRef<AbortController | null>(null)

  const handleBackupDraft = useCallback(() => {
    const { getNodes, edges } = store.getState()
    const { getViewport } = reactflow
    const { backupDraft, setBackupDraft } = workflowStore.getState()

    if (!backupDraft) {
      setBackupDraft({
        nodes: getNodes(),
        edges,
        viewport: getViewport(),
        environmentVariables: [],
      })
      void doSyncWorkflowDraft()
    }
  }, [doSyncWorkflowDraft, reactflow, store, workflowStore])

  const handleLoadBackupDraft = useCallback(() => {
    const { backupDraft, setBackupDraft, setEnvironmentVariables } = workflowStore.getState()

    if (backupDraft) {
      const { nodes, edges, viewport } = backupDraft
      handleUpdateWorkflowCanvas({
        nodes,
        edges,
        viewport,
      })
      setEnvironmentVariables([])
      setBackupDraft(undefined)
    }
  }, [handleUpdateWorkflowCanvas, workflowStore])

  const queryClient = useQueryClient()

  const invalidAllLastRun = useCallback(
    () => invalidateQueryKeys(queryClient, [lastRunQueryKey(resource)]),
    [queryClient, resource],
  )
  const invalidateRunHistory = useCallback(
    () => invalidateQueryKeys(queryClient, [workflowRunHistoryQueryOptions(resource).queryKey]),
    [queryClient, resource],
  )
  const { fetchInspectVars } = useSetWorkflowVarsWithValue()

  const handleRun = useCallback(
    async (params: SnippetDraftRunPayload, callback?: StreamCallbacks) => {
      const { getNodes, setNodes } = store.getState()
      const newNodes = produce(getNodes(), (draft) => {
        draft.forEach((node) => {
          node.data.selected = false
          node.data._runningStatus = undefined
        })
      })
      setNodes(newNodes)
      await doSyncWorkflowDraft()

      const {
        onWorkflowStarted,
        onWorkflowFinished,
        onNodeStarted,
        onNodeFinished,
        onIterationStart,
        onIterationNext,
        onIterationFinish,
        onLoopStart,
        onLoopNext,
        onLoopFinish,
        onNodeRetry,
        onAgentLog,
        onError,
        ...restCallback
      } = callback || {}
      workflowStore.setState({ historyWorkflowData: undefined })
      const workflowContainer = document.getElementById('workflow-container')

      const { clientWidth, clientHeight } = workflowContainer!

      const { setWorkflowRunningData } = workflowStore.getState()
      setWorkflowRunningData({
        result: {
          inputs_truncated: false,
          process_data_truncated: false,
          outputs_truncated: false,
          status: WorkflowRunningStatus.Running,
        },
        tracing: [],
        resultText: '',
      })

      abortControllerRef.current?.abort()
      abortControllerRef.current = null

      streamEvents(
        (options) =>
          consoleClient.snippets.bySnippetId.workflows.draft.run.post(
            { params: { snippet_id: snippetId }, body: params },
            options,
          ),
        {
          getAbortController: (controller: AbortController) => {
            abortControllerRef.current = controller
          },
          onWorkflowStarted: (params) => {
            handleWorkflowStarted(params)
            invalidateRunHistory()

            onWorkflowStarted?.(params)
          },
          onWorkflowFinished: (params) => {
            handleWorkflowFinished(params)
            void invalidateRunHistory()
            void fetchInspectVars({})
            void invalidAllLastRun()

            onWorkflowFinished?.(params)
          },
          onError: (params) => {
            handleWorkflowFailed()
            invalidateRunHistory()

            onError?.(params)
          },
          onNodeStarted: (params) => {
            handleWorkflowNodeStarted(params, {
              clientWidth,
              clientHeight,
            })

            onNodeStarted?.(params)
          },
          onNodeFinished: (params) => {
            handleWorkflowNodeFinished(params)

            onNodeFinished?.(params)
          },
          onIterationStart: (params) => {
            handleWorkflowNodeIterationStarted(params, {
              clientWidth,
              clientHeight,
            })

            onIterationStart?.(params)
          },
          onIterationNext: (params) => {
            handleWorkflowNodeIterationNext(params)

            onIterationNext?.(params)
          },
          onIterationFinish: (params) => {
            handleWorkflowNodeIterationFinished(params)

            onIterationFinish?.(params)
          },
          onLoopStart: (params) => {
            handleWorkflowNodeLoopStarted(params, {
              clientWidth,
              clientHeight,
            })

            onLoopStart?.(params)
          },
          onLoopNext: (params) => {
            handleWorkflowNodeLoopNext(params)

            onLoopNext?.(params)
          },
          onLoopFinish: (params) => {
            handleWorkflowNodeLoopFinished(params)

            onLoopFinish?.(params)
          },
          onNodeRetry: (params) => {
            handleWorkflowNodeRetry(params)

            onNodeRetry?.(params)
          },
          onAgentLog: (params) => {
            handleWorkflowAgentLog(params)

            onAgentLog?.(params)
          },
          onTextChunk: (params) => {
            handleWorkflowTextChunk(params)
          },
          onTextReplace: (params) => {
            handleWorkflowTextReplace(params)
          },
          ...restCallback,
        },
      )
    },
    [
      doSyncWorkflowDraft,
      fetchInspectVars,
      handleWorkflowAgentLog,
      handleWorkflowFailed,
      handleWorkflowFinished,
      handleWorkflowNodeFinished,
      handleWorkflowNodeIterationFinished,
      handleWorkflowNodeIterationNext,
      handleWorkflowNodeIterationStarted,
      handleWorkflowNodeLoopFinished,
      handleWorkflowNodeLoopNext,
      handleWorkflowNodeLoopStarted,
      handleWorkflowNodeRetry,
      handleWorkflowNodeStarted,
      handleWorkflowStarted,
      handleWorkflowTextChunk,
      handleWorkflowTextReplace,
      invalidAllLastRun,
      invalidateRunHistory,
      snippetId,
      store,
      workflowStore,
    ],
  )

  const { mutate: stopRun } = useMutation(
    consoleQuery.snippets.bySnippetId.workflowRuns.tasks.byTaskId.stop.post.mutationOptions(),
  )

  const handleStopRun = useCallback(
    (taskId: string) => {
      const { workflowRunningData, setWorkflowRunningData } = workflowStore.getState()

      if (taskId) stopRun({ params: { snippet_id: snippetId, task_id: taskId } })

      if (abortControllerRef.current) abortControllerRef.current.abort()

      abortControllerRef.current = null

      if (workflowRunningData) {
        setWorkflowRunningData(
          produce(workflowRunningData, (draft) => {
            draft.result.status = WorkflowRunningStatus.Stopped
          }),
        )
      }
    },
    [snippetId, stopRun, workflowStore],
  )

  const handleRestoreFromPublishedWorkflow = useCallback(
    (publishedWorkflow: WorkflowVersionListItem) => {
      const nodes = toGraphNodes(publishedWorkflow.graph).map((node) => ({
        ...node,
        selected: false,
        data: { ...node.data, selected: false },
      }))
      const edges = toGraphEdges(publishedWorkflow.graph)
      const viewport = toStoredViewport(publishedWorkflow.graph)
      handleUpdateWorkflowCanvas({
        nodes,
        edges,
        viewport,
      })

      workflowStore.getState().setEnvironmentVariables([])
    },
    [handleUpdateWorkflowCanvas, workflowStore],
  )

  return {
    handleBackupDraft,
    handleLoadBackupDraft,
    handleRun,
    handleStopRun,
    handleRestoreFromPublishedWorkflow,
  }
}
