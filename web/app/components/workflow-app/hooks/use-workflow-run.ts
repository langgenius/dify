import type { WorkflowRunDetailResponse } from '@dify/contracts/api/console/apps/types.gen'
import type { HandleRunOptions } from './use-workflow-run-utils'
import type { AudioPlayer } from '@/app/components/base/audio-btn/audio'
import type { WorkflowRunCallbacks } from '@/app/components/workflow/hooks-store/store'
import type { Node } from '@/app/components/workflow/types'
import type { WorkflowVersionListItem } from '@/service/workflow-queries'
import { useTimeout } from '@langgenius/dify-ui/use-timeout'
import { useMutation, useQueryClient, useSuspenseQuery } from '@tanstack/react-query'
import { noop } from 'es-toolkit/function'
import { produce } from 'immer'
import { useAtomValue } from 'jotai'
import { useCallback, useRef } from 'react'
import { useReactFlow, useStoreApi } from 'reactflow'
import { v4 as uuidV4 } from 'uuid'
import { trackEvent } from '@/app/components/base/amplitude/utils'
import { AudioPlayerManager } from '@/app/components/base/audio-btn/audio.player.manager'
import { useFeaturesStore } from '@/app/components/base/features/hooks'
import {
  editorResourceAtom,
  workflowAppIdentityAtom,
} from '@/app/components/workflow/editor-resource/state'
import { TriggerType } from '@/app/components/workflow/header/test-run-menu.types'
import { useCollaborativeWorkflow } from '@/app/components/workflow/hooks/use-collaborative-workflow'
import { useSetWorkflowVarsWithValue } from '@/app/components/workflow/hooks/use-fetch-workflow-inspect-vars'
import { useWorkflowRunEvent } from '@/app/components/workflow/hooks/use-workflow-run-event/use-workflow-run-event'
import { useWorkflowUpdate } from '@/app/components/workflow/hooks/use-workflow-update'
import { useWorkflowStore } from '@/app/components/workflow/store/workflow'
import { WorkflowRunningStatus } from '@/app/components/workflow/types'
import {
  toEnvironmentVariables,
  toGraphEdges,
  toStoredViewport,
} from '@/app/components/workflow/utils/published-workflow'
import { usePathname } from '@/next/navigation'
import { consoleQuery } from '@/service/console'
import { abortStoppedStream, streamEvents } from '@/service/event-stream'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import { lastRunQueryKey, workflowRunHistoryQueryOptions } from '@/service/workflow-queries'
import { useExternalWaitRun } from './use-external-wait-run'
import { useNodesSyncDraft, useNodesSyncDraftByCanEdit } from './use-nodes-sync-draft'
import {
  createBaseWorkflowRunCallbacks,
  createFinalWorkflowRunCallbacks,
} from './use-workflow-run-callbacks'
import {
  applyRunningStateForMode,
  buildTTSConfig,
  buildWorkflowRunRequestBody,
  clearListeningState,
  clearWindowDebugControllers,
  isDebuggableTriggerType,
  mapPublishedWorkflowFeatures,
  normalizePublishedWorkflowNodes,
  resolveWorkflowRunRequest,
  runTriggerDebug,
  validateWorkflowRunRequest,
} from './use-workflow-run-utils'

type WorkflowRunParams = Record<string, unknown> & {
  token?: string
  appId?: string
}

type DebugAbortController = {
  abort: () => void
}

type WorkflowDebugWindow = Window & {
  __webhookDebugAbortController?: DebugAbortController
  __pluginDebugAbortController?: DebugAbortController
  __scheduleDebugAbortController?: DebugAbortController
  __allTriggersDebugAbortController?: DebugAbortController
}

const WORKFLOW_DATA_CHUNK_SIZE = 900

const stringifyWorkflowData = (workflowData: unknown) => {
  if (!workflowData) return undefined

  try {
    return JSON.stringify(workflowData)
  } catch {
    return undefined
  }
}

const chunkWorkflowData = (serializedWorkflowData: string) => {
  const workflowDataChars = Array.from(serializedWorkflowData)
  const chunks: string[] = []

  for (let index = 0; index < workflowDataChars.length; index += WORKFLOW_DATA_CHUNK_SIZE)
    chunks.push(workflowDataChars.slice(index, index + WORKFLOW_DATA_CHUNK_SIZE).join(''))

  return chunks
}

const buildWorkflowDataTrackingProperties = (workflowData: unknown) => {
  const serializedWorkflowData = stringifyWorkflowData(workflowData)
  if (!serializedWorkflowData) return {}

  return {
    workflow_data_chunks: chunkWorkflowData(serializedWorkflowData),
  }
}

const getWorkflowStatus = (workflowData: unknown) => {
  if (typeof workflowData !== 'object' || workflowData === null) return undefined

  const result = (workflowData as Record<string, unknown>).result
  if (typeof result !== 'object' || result === null) return undefined

  const status = (result as Record<string, unknown>).status
  return typeof status === 'string' ? status : undefined
}

const getWorkflowTracingCount = (workflowData: unknown) => {
  if (typeof workflowData !== 'object' || workflowData === null) return undefined

  const tracing = (workflowData as Record<string, unknown>).tracing
  return Array.isArray(tracing) ? tracing.length : undefined
}

type DoSyncWorkflowDraft = ReturnType<typeof useNodesSyncDraft>['doSyncWorkflowDraft']

const useWorkflowRunBase = (doSyncWorkflowDraft: DoSyncWorkflowDraft) => {
  const store = useStoreApi()
  const collaborativeWorkflow = useCollaborativeWorkflow()
  const workflowStore = useWorkflowStore()
  const reactflow = useReactFlow()
  const featuresStore = useFeaturesStore()
  const { handleUpdateWorkflowCanvas } = useWorkflowUpdate()
  const pathname = usePathname()
  const { appId } = useAtomValue(workflowAppIdentityAtom)
  const { data: appDetail } = useSuspenseQuery(
    consoleQuery.apps.byAppId.get.queryOptions({ input: { params: { app_id: appId } } }),
  )
  const resource = useAtomValue(editorResourceAtom)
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
  const externalCallbacksRef = useRef<WorkflowRunCallbacks>({})
  const resumeAfterExternalWaitRef = useRef<(runId: string) => void>(undefined)
  const updateExternalRunSnapshot = useCallback<
    NonNullable<WorkflowRunCallbacks['onExternalWorkflowSnapshot']>
  >((run, executions) => {
    externalCallbacksRef.current.onExternalWorkflowSnapshot?.(run, executions)
  }, [])
  const completeExternalWaitRun = useCallback(
    (run: WorkflowRunDetailResponse) => {
      void fetchInspectVars({})
      invalidAllLastRun()
      invalidateRunHistory()
      const failed = run.status === 'failed' || run.status === 'stopped'
      void externalCallbacksRef.current.onCompleted?.(failed, run.error ?? undefined)
    },
    [fetchInspectVars, invalidAllLastRun, invalidateRunHistory],
  )
  const discardExternalWaitRun = useExternalWaitRun(
    appId,
    completeExternalWaitRun,
    updateExternalRunSnapshot,
    (runId) => resumeAfterExternalWaitRef.current?.(runId),
  )

  const stopCheck = useTimeout()
  const abortControllerRef = useRef<AbortController | null>(null)

  const {
    handleWorkflowStarted,
    handleWorkflowFinished,
    handleWorkflowStopped,
    handleWorkflowFailed,
    handleWorkflowNodeStarted,
    handleWorkflowNodeFinished,
    handleWorkflowNodeHumanInputRequired,
    handleWorkflowNodeHumanInputFormFilled,
    handleWorkflowNodeHumanInputFormTimeout,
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
    handleWorkflowReasoning,
    handleWorkflowPaused,
  } = useWorkflowRunEvent()

  const handleBackupDraft = useCallback(() => {
    const { getNodes, edges } = store.getState()
    const { getViewport } = reactflow
    const { backupDraft, setBackupDraft, environmentVariables } = workflowStore.getState()
    const { features } = featuresStore!.getState()

    if (!backupDraft) {
      setBackupDraft({
        nodes: getNodes(),
        edges,
        viewport: getViewport(),
        features,
        environmentVariables,
      })
      doSyncWorkflowDraft()
    }
  }, [reactflow, workflowStore, store, featuresStore, doSyncWorkflowDraft])

  const handleLoadBackupDraft = useCallback(() => {
    const { backupDraft, setBackupDraft, setEnvironmentVariables } = workflowStore.getState()

    if (backupDraft) {
      const { nodes, edges, viewport, features, environmentVariables } = backupDraft
      handleUpdateWorkflowCanvas({
        nodes,
        edges,
        viewport,
      })
      setEnvironmentVariables(environmentVariables)
      featuresStore!.setState({ features })
      setBackupDraft(undefined)
    }
  }, [handleUpdateWorkflowCanvas, workflowStore, featuresStore])

  const handleRun = useCallback(
    async (
      params: WorkflowRunParams | null | undefined,
      callback?: WorkflowRunCallbacks,
      options?: HandleRunOptions,
    ) => {
      const runMode = options?.mode ?? TriggerType.UserInput
      discardExternalWaitRun()
      externalCallbacksRef.current = callback ?? {}
      resumeAfterExternalWaitRef.current = undefined
      const resolvedParams: WorkflowRunParams = params ?? {}
      const { getNodes } = store.getState()
      const newNodes = produce(getNodes(), (draft: Node[]) => {
        draft.forEach((node) => {
          node.data.selected = false
          node.data._runningStatus = undefined
        })
      })
      collaborativeWorkflow.setNodes(newNodes, false)
      await doSyncWorkflowDraft()
      if (options?.signal?.aborted) return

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
        onWorkflowPaused,
        onHumanInputRequired,
        onHumanInputFormFilled,
        onHumanInputFormTimeout,
        onCompleted,
        ...restCallback
      } = callback || {}
      workflowStore.setState({ historyWorkflowData: undefined })
      const workflowContainer = document.getElementById('workflow-container')

      const { clientWidth, clientHeight } = workflowContainer!

      const isInWorkflowDebug = appDetail.mode === 'workflow'

      const requestBody = buildWorkflowRunRequestBody(runMode, resolvedParams, options)
      const request = resolveWorkflowRunRequest(appDetail, runMode, isInWorkflowDebug, requestBody)

      if (!request) return

      const validationMessage = validateWorkflowRunRequest(runMode, options)
      if (validationMessage) {
        console.error(validationMessage)
        return
      }

      stopCheck.clear()
      abortStoppedStream(abortControllerRef.current)
      abortControllerRef.current = null

      const {
        setWorkflowRunningData,
        setIsListening,
        setShowVariableInspectPanel,
        setListeningTriggerType,
        setListeningTriggerNodeIds,
        setListeningTriggerIsAll,
        setListeningTriggerNodeId,
      } = workflowStore.getState()

      applyRunningStateForMode(
        {
          setWorkflowRunningData,
          setIsListening,
          setShowVariableInspectPanel,
          setListeningTriggerType,
          setListeningTriggerNodeIds,
          setListeningTriggerIsAll,
          setListeningTriggerNodeId,
        },
        runMode,
        options,
      )

      const { ttsUrl, ttsIsPublic } = buildTTSConfig(resolvedParams, pathname)
      // Lazy initialization: Only create AudioPlayer when TTS is actually needed
      // This prevents opening audio channel unnecessarily
      let player: AudioPlayer | null = null
      const getOrCreatePlayer = () => {
        if (!player)
          player = AudioPlayerManager.getInstance().getAudioPlayer(
            ttsUrl,
            ttsIsPublic,
            uuidV4(),
            'none',
            'none',
            noop,
          )

        return player
      }

      const clearAbortController = () => {
        abortControllerRef.current = null
        clearWindowDebugControllers(window as unknown as Record<string, unknown>)
      }

      const clearListeningStateInStore = () => {
        const state = workflowStore.getState()
        clearListeningState({
          setIsListening: state.setIsListening,
          setListeningTriggerType: state.setListeningTriggerType,
          setListeningTriggerNodeId: state.setListeningTriggerNodeId,
          setListeningTriggerNodeIds: state.setListeningTriggerNodeIds,
          setListeningTriggerIsAll: state.setListeningTriggerIsAll,
        })
      }

      const workflowRunEventHandlers = {
        handleWorkflowStarted,
        handleWorkflowFinished,
        handleWorkflowFailed,
        handleWorkflowNodeStarted,
        handleWorkflowNodeFinished,
        handleWorkflowNodeHumanInputRequired,
        handleWorkflowNodeHumanInputFormFilled,
        handleWorkflowNodeHumanInputFormTimeout,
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
        handleWorkflowReasoning,
        handleWorkflowPaused,
      }
      const userCallbacks = {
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
        onWorkflowPaused,
        onHumanInputRequired,
        onHumanInputFormFilled,
        onHumanInputFormTimeout,
        onCompleted,
      }

      const getWorkflowRunningData = () => workflowStore.getState().workflowRunningData

      const trackWorkflowRunFailed = (eventParams: unknown, workflowData: unknown) => {
        const payload =
          typeof eventParams === 'object' && eventParams !== null
            ? (eventParams as Record<string, unknown>)
            : undefined
        const reason =
          typeof eventParams === 'string'
            ? eventParams
            : eventParams instanceof Error
              ? eventParams.message
              : typeof payload?.error === 'string'
                ? payload.error
                : undefined
        const nodeType = typeof payload?.node_type === 'string' ? payload.node_type : undefined
        const workflowDataTrackingProperties = buildWorkflowDataTrackingProperties(workflowData)

        trackEvent('workflow_run_failed', {
          workflow_id: appId,
          reason,
          node_type: nodeType,
          data: {
            workflow_status: getWorkflowStatus(workflowData),
            workflow_tracing_count: getWorkflowTracingCount(workflowData),
            ...workflowDataTrackingProperties,
          },
        })
      }

      const baseSseOptions = createBaseWorkflowRunCallbacks({
        clientWidth,
        clientHeight,
        isInWorkflowDebug,
        fetchInspectVars,
        invalidAllLastRun,
        invalidateRunHistory,
        clearAbortController,
        clearListeningState: clearListeningStateInStore,
        getWorkflowRunningData,
        trackWorkflowRunFailed,
        handlers: workflowRunEventHandlers,
        callbacks: userCallbacks,
        restCallback,
        getOrCreatePlayer,
        registerResume: (resume) => {
          resumeAfterExternalWaitRef.current = resume
        },
      })

      if (isDebuggableTriggerType(runMode)) {
        await runTriggerDebug({
          debugType: runMode,
          request,
          baseSseOptions,
          controllerTarget: window as unknown as Record<string, unknown>,
          setAbortController: (controller) => {
            abortControllerRef.current = controller
          },
          clearAbortController,
          clearListeningState: clearListeningStateInStore,
          setWorkflowRunningData,
        })
        return
      }

      const finalCallbacks = createFinalWorkflowRunCallbacks({
        clientWidth,
        clientHeight,
        isInWorkflowDebug,
        fetchInspectVars,
        invalidAllLastRun,
        invalidateRunHistory,
        clearAbortController,
        clearListeningState: clearListeningStateInStore,
        getWorkflowRunningData,
        trackWorkflowRunFailed,
        handlers: workflowRunEventHandlers,
        callbacks: userCallbacks,
        restCallback,
        baseSseOptions,
        player,
        registerResume: (resume) => {
          resumeAfterExternalWaitRef.current = resume
        },
        setAbortController: (controller) => {
          abortControllerRef.current = controller
        },
      })

      streamEvents(request, finalCallbacks)
    },
    [
      collaborativeWorkflow,
      store,
      doSyncWorkflowDraft,
      workflowStore,
      pathname,
      appDetail,
      handleWorkflowFailed,
      appId,
      handleWorkflowStarted,
      handleWorkflowFinished,
      fetchInspectVars,
      invalidAllLastRun,
      invalidateRunHistory,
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
      handleWorkflowReasoning,
      handleWorkflowPaused,
      handleWorkflowNodeHumanInputRequired,
      handleWorkflowNodeHumanInputFormFilled,
      handleWorkflowNodeHumanInputFormTimeout,
      discardExternalWaitRun,
      stopCheck,
    ],
  )

  const { mutate: stopRun } = useMutation(
    consoleQuery.apps.byAppId.workflowRuns.tasks.byTaskId.stop.post.mutationOptions({
      onSuccess: (_, { params }) => {
        const getActiveRun = () => {
          const run = workflowStore.getState().workflowRunningData
          if (
            run?.task_id !== params.task_id ||
            run.result.status !== WorkflowRunningStatus.Running
          )
            return
          return run
        }
        // A stop receipt only confirms dispatch. Prefer workflow_finished, then check
        // the persisted run if the stream has not supplied a terminal frame.
        if (!getActiveRun()) return
        stopCheck.start(1500, async () => {
          const active = getActiveRun()
          if (!active) return
          const runId = active.result.id
          if (!runId) {
            handleWorkflowStopped(false)
            return
          }
          const run = await queryClient
            .query(
              consoleQuery.apps.byAppId.workflowRuns.byRunId.get.queryOptions({
                input: { params: { app_id: appId, run_id: runId } },
                staleTime: 0,
                retry: false,
                meta: { errorToast: false },
              }),
            )
            .catch(() => undefined)
          if (getActiveRun()?.result.id !== runId) return
          if (run?.status === WorkflowRunningStatus.Failed)
            handleWorkflowFailed(run.error ?? undefined)
          else if (
            run?.status === WorkflowRunningStatus.Succeeded ||
            run?.status === 'partial-succeeded'
          )
            handleWorkflowFinished({
              data: { id: runId, status: run.status, outputs: run.outputs },
            })
          else handleWorkflowStopped(run?.status === WorkflowRunningStatus.Stopped)
          void invalidateRunHistory()
        })
      },
    }),
  )

  const handleStopRun = useCallback(
    (taskId: string) => {
      if (taskId) {
        stopRun({ params: { app_id: appId, task_id: taskId } })
        return
      }

      // Try webhook debug controller from global variable first
      const debugWindow = window as WorkflowDebugWindow

      const webhookController = debugWindow.__webhookDebugAbortController
      if (webhookController) webhookController.abort()

      const pluginController = debugWindow.__pluginDebugAbortController
      if (pluginController) pluginController.abort()

      const scheduleController = debugWindow.__scheduleDebugAbortController
      if (scheduleController) scheduleController.abort()

      const allTriggerController = debugWindow.__allTriggersDebugAbortController
      if (allTriggerController) allTriggerController.abort()

      // Also try the ref
      abortStoppedStream(abortControllerRef.current)

      abortControllerRef.current = null
      const state = workflowStore.getState()
      clearListeningState(state)
      state.setShowVariableInspectPanel(true)
      handleWorkflowStopped(!state.workflowRunningData?.result.id)
    },
    [appId, stopRun, workflowStore, handleWorkflowStopped],
  )

  const handleRestoreFromPublishedWorkflow = useCallback(
    (publishedWorkflow: WorkflowVersionListItem) => {
      const nodes = normalizePublishedWorkflowNodes(publishedWorkflow)
      const edges = toGraphEdges(publishedWorkflow.graph)
      const viewport = toStoredViewport(publishedWorkflow.graph)
      handleUpdateWorkflowCanvas({
        nodes,
        edges,
        viewport,
      })
      const features = mapPublishedWorkflowFeatures(publishedWorkflow)
      // Upload limits come from the server's current upload config, not the saved version.
      const { fileUploadConfig } = workflowStore.getState()
      featuresStore?.setState({
        features: features.file
          ? { ...features, file: { ...features.file, fileUploadConfig } }
          : features,
      })
      workflowStore
        .getState()
        .setEnvironmentVariables(toEnvironmentVariables(publishedWorkflow.environment_variables))
    },
    [featuresStore, handleUpdateWorkflowCanvas, workflowStore],
  )

  return {
    handleBackupDraft,
    handleLoadBackupDraft,
    handleRun,
    handleStopRun,
    handleRestoreFromPublishedWorkflow,
  }
}

export const useWorkflowRunByCanEdit = (canEdit: boolean) => {
  const { doSyncWorkflowDraft } = useNodesSyncDraftByCanEdit(canEdit)

  return useWorkflowRunBase(doSyncWorkflowDraft)
}

export const useWorkflowRun = () => {
  const { doSyncWorkflowDraft } = useNodesSyncDraft()

  return useWorkflowRunBase(doSyncWorkflowDraft)
}
