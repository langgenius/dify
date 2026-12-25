import type { Dispatch, RefObject, SetStateAction } from 'react'
import type { EditorResource } from '@/app/components/workflow/editor-resource/resource'
import type { useNodeDataUpdate } from '@/app/components/workflow/hooks/use-node-data-update'
import type { CommonNodeType } from '@/app/components/workflow/types'
import type { NodeTracing } from '@/types/workflow'
import { useCallback, useEffect, useRef, useState } from 'react'
import { useStoreApi } from 'reactflow'
import { getEditorResourceId } from '@/app/components/workflow/editor-resource/resource'
import { getExternalAgentInvocationId } from '@/app/components/workflow/nodes/agent-v2/execution'
import { NodeRunningStatus } from '@/app/components/workflow/types'
import { reportRequestError } from '@/app/query-error-toast'
import { singleNodeRun } from '@/service/workflow'
import { runWithCleanup } from '@/utils/run-with-cleanup'
import { throwError } from '@/utils/throw-error'
import { isExternalAgentWorkflowPreviewData } from './types'

export function getExternalAgentSingleRunScope(
  resource: EditorResource,
  nodeId: string,
  data: CommonNodeType | undefined,
) {
  if (!data || !isExternalAgentWorkflowPreviewData(data)) return undefined
  return JSON.stringify([
    resource.kind,
    getEditorResourceId(resource),
    nodeId,
    data.agent_binding?.agent_id,
    data.agent_binding?.binding_epoch,
  ])
}

const isPending = (status: string | null | undefined) =>
  status === NodeRunningStatus.Paused || status === NodeRunningStatus.Running

type ExternalRunRequest = { scope: string; active: boolean }

export function useExternalAgentSingleRun({
  resource,
  id,
  data,
  isPausedRef,
  isRunAfterSingleRun,
  invalidateLastRun,
  setInspectRunning,
  refreshInspectVars,
  handleNodeDataUpdate,
}: {
  resource: EditorResource
  id: string
  data: CommonNodeType
  isPausedRef: RefObject<boolean | undefined>
  isRunAfterSingleRun: boolean
  invalidateLastRun: () => Promise<void>
  setInspectRunning: (nodeId: string, isRunning: boolean) => void
  refreshInspectVars: (result: NodeTracing | null, isCurrent?: () => boolean) => Promise<void>
  handleNodeDataUpdate: ReturnType<typeof useNodeDataUpdate>['handleNodeDataUpdate']
}) {
  const scope = getExternalAgentSingleRunScope(resource, id, data)
  const flowStore = useStoreApi()
  const getCurrentScope = useCallback(
    () =>
      getExternalAgentSingleRunScope(
        resource,
        id,
        flowStore.getState().nodeInternals.get(id)?.data,
      ),
    [resource, id, flowStore],
  )
  const runningStatus = data._singleRunningStatus
  const [result, setResult] = useState<{ scope?: string; data: NodeTracing | null }>({
    data: null,
  })
  const scopeRef = useRef(scope)
  const requestRef = useRef<ExternalRunRequest | undefined>(undefined)
  useEffect(() => {
    scopeRef.current = scope
    return () => {
      scopeRef.current = undefined
      if (scope && getCurrentScope() !== scope) setInspectRunning(id, false)
    }
  }, [scope, getCurrentScope, id, setInspectRunning])

  const setRunResult = useCallback<Dispatch<SetStateAction<NodeTracing | null>>>(
    (next) => {
      setResult((previous) => ({
        scope,
        data:
          typeof next === 'function' ? next(previous.scope === scope ? previous.data : null) : next,
      }))
    },
    [scope],
  )

  const acceptResult = async (result: NodeTracing) => {
    if (isPausedRef.current || getCurrentScope() !== scope) return
    setRunResult(result)
    const request = requestRef.current
    const isExternalResult = Boolean(getExternalAgentInvocationId(result))
    if (isExternalResult && isPending(result.status)) return

    if (isExternalResult && request) request.active = false
    if (isRunAfterSingleRun && runningStatus !== NodeRunningStatus.Succeeded && !isExternalResult)
      return

    await refreshInspectVars(
      result,
      () =>
        scopeRef.current === scope && getCurrentScope() === scope && requestRef.current === request,
    )
  }

  const run = async (inputs: Record<string, unknown>) => {
    if (
      !scope ||
      scopeRef.current !== scope ||
      getCurrentScope() !== scope ||
      (requestRef.current?.scope === scope && requestRef.current.active) ||
      isPending(runningStatus)
    )
      return false

    const request = { scope, active: true }
    requestRef.current = request
    const isCurrent = () =>
      scopeRef.current === scope && getCurrentScope() === scope && requestRef.current === request
    setRunResult(null)
    setInspectRunning(id, true)
    handleNodeDataUpdate({
      id,
      data: { _isSingleRun: false, _singleRunningStatus: NodeRunningStatus.Running },
    })

    let response: Awaited<ReturnType<typeof singleNodeRun>> | undefined
    const completed = await runWithCleanup(
      async () => {
        try {
          response = await singleNodeRun(resource, id, { inputs })
          if (response?.error) throwError(new Error(response.error))
          return { response }
        } catch (error) {
          if (!isCurrent()) return false
          console.error(error)
          reportRequestError(error)
          void invalidateLastRun()
          if (isPausedRef.current) return
          handleNodeDataUpdate({
            id,
            data: { _isSingleRun: false, _singleRunningStatus: NodeRunningStatus.Failed },
          })
          return false
        }
      },
      () => {
        if (isCurrent()) {
          if (!isPending(response?.status)) request.active = false
          if (response?.status !== NodeRunningStatus.Paused) setInspectRunning(id, false)
          if (response && !isPausedRef.current) {
            const result = {
              ...response,
              created_by: response.created_by_account?.name || '',
            } as unknown as NodeTracing
            void acceptResult(result)
          }
        }
      },
    )
    if (!completed) return completed

    if (isPausedRef.current || !isCurrent()) return
    const status = completed.response?.status as NodeRunningStatus
    handleNodeDataUpdate({
      id,
      data: {
        _isSingleRun: false,
        _singleRunningStatus: Object.values(NodeRunningStatus).includes(status)
          ? status
          : NodeRunningStatus.Running,
        ...(completed.response &&
        isPending(status) &&
        getExternalAgentInvocationId(completed.response)
          ? {
              _externalSingleRunExecutionId: completed.response.id,
              _externalSingleRunCreatedAt: completed.response.created_at,
            }
          : {}),
      },
    })
  }

  return scope
    ? {
        run,
        runResult: result.scope === scope ? result.data : null,
        setRunResult,
        complete: acceptResult,
      }
    : undefined
}
