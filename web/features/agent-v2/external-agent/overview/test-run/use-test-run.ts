import type {
  ExternalTestPayload,
  ExternalTestStatusResponse,
} from '@dify/contracts/api/console/external-agents/types.gen'
import type { ExternalAgentOverview } from '../../model'
import { skipToken, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useEffectEvent, useLayoutEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { v4 as uuid4 } from 'uuid'
import { consoleClient, consoleQuery } from '@/service/console'
import {
  getHttpErrorStatus,
  getRequestErrorMessage,
  isTransientHttpError,
} from '@/service/http-error'
import { runWithCleanup } from '@/utils/run-with-cleanup'

export type TestAgentRunOutcome = 'succeeded' | 'failed'
export type TestAgentResultTab = 'result' | 'tracing'
type TestAgentTerminalState = TestAgentRunOutcome | 'ended' | 'stopped'
export type TestAgentRunEvent =
  | { action: 'run_started' | 'run_cancelled' }
  | { action: 'run_finished'; outcome: TestAgentTerminalState | 'error' }
type TestRequestInput = {
  body: ExternalTestPayload
  identity: string
  tracing: boolean
}
type TestRequest = TestRequestInput &
  (
    | { phase: 'starting' | 'unknown' | 'rejected'; anchorId?: never }
    | { phase: 'accepted'; anchorId: string }
  )
type TabSelection = { idempotencyKey: string; completed: boolean; value: TestAgentResultTab }
export type TestAgentRun = {
  result: ExternalTestStatusResponse | undefined
  status: 'running' | 'stopping' | 'unknown' | 'error' | TestAgentTerminalState
  errorMessage?: string | null
  elapsedSeconds: number | null
  currentInvocationId: string | undefined
  tracing: boolean
  fileAccess?: {
    agentId: string
    invocationId: string
    pageSessionId: string
    generation: number
  }
}
const isTerminal = (state: string): state is TestAgentTerminalState =>
  ['succeeded', 'failed', 'ended', 'stopped'].includes(state)
const canRetryStatusRead = (error: unknown) =>
  getHttpErrorStatus(error) === undefined || isTransientHttpError(error)
export function useTestAgentPageSession() {
  const [pageSessionId, setPageSessionId] = useState(() => uuid4())
  const mountedRef = useRef(false)
  useEffect(() => {
    mountedRef.current = true
    let left = false
    const leavePage = () => {
      if (left) return
      left = true
      void consoleClient.externalAgentTests.leavePage
        .post({ body: { page_session_id: pageSessionId } }, { context: { keepalive: true } })
        .catch(() => {
          // Leaving is best effort; server TTL owns eventual cleanup.
        })
    }
    const restorePage = (event: PageTransitionEvent) => {
      if (event.persisted) setPageSessionId(uuid4())
    }
    window.addEventListener('pagehide', leavePage)
    window.addEventListener('pageshow', restorePage)
    return () => {
      mountedRef.current = false
      window.removeEventListener('pagehide', leavePage)
      window.removeEventListener('pageshow', restorePage)
      // Strict Mode's setup/cleanup/setup is not a real page departure.
      queueMicrotask(() => {
        if (!mountedRef.current) leavePage()
      })
    }
  }, [pageSessionId])
  return pageSessionId
}

export function useTestAgentRun({
  overview,
  pageSessionId,
  onRunEvent,
  onAccepted,
  onCompleted,
}: {
  overview: ExternalAgentOverview
  pageSessionId: string
  onRunEvent: (event: TestAgentRunEvent) => void
  onAccepted: (leaseIds: string[]) => void
  onCompleted: (outcome: TestAgentRunOutcome) => void
}) {
  const { t } = useTranslation(['agentRoster', 'common'])
  const queryClient = useQueryClient()
  const [request, setRequest] = useState<TestRequest | null>(null)
  const [requestError, setRequestError] = useState<string | null>(null)
  const [selection, setSelection] = useState<TabSelection | null>(null)
  const requestRef = useRef<TestRequest | null>(null)
  const completedRef = useRef<string | null>(null)
  const reportedRunRef = useRef<string | null>(null)
  const generation = overview.asset.test_display_generation
  const identity = `${overview.asset.tenant_id}:${overview.asset.id}:${pageSessionId}:${generation}`
  const committedIdentityRef = useRef<string | null>(null)
  const reportCompletion = useEffectEvent(onCompleted)
  const reportRunEvent = useEffectEvent(onRunEvent)
  useLayoutEffect(() => {
    committedIdentityRef.current = identity
    return () => {
      committedIdentityRef.current = null
    }
  }, [identity])

  const activeRequest = request?.identity === identity ? request : null
  const anchorId = activeRequest?.anchorId
  const start = useMutation(
    consoleQuery.externalAgents.byAgentId.tests.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const cancel = useMutation(
    consoleQuery.externalAgents.byAgentId.tests.byInvocationId.cancel.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const resultOptions = consoleQuery.externalAgents.byAgentId.tests.byInvocationId.get.queryOptions(
    {
      input: anchorId
        ? { params: { agent_id: overview.asset.id, invocation_id: anchorId } }
        : skipToken,
      meta: { errorToast: false },
      refetchOnMount: false,
      refetchOnWindowFocus: false,
      refetchInterval: ({ state }) => {
        if (!state.data || !['waiting', 'retry_pending'].includes(state.data.state)) return false
        if (!state.error) return 1_500
        return canRetryStatusRead(state.error) ? 5_000 : false
      },
    },
  )
  const resultQuery = useQuery(resultOptions)
  const invalid = resultQuery.error !== null && !canRetryStatusRead(resultQuery.error)
  const readFailure = invalid
    ? (getRequestErrorMessage(resultQuery.error) ??
      t(($) => $['external.overview.testRun.expired']))
    : null
  const result =
    activeRequest &&
    !invalid &&
    resultQuery.data?.metadata.test_generation === generation &&
    resultQuery.data.metadata.agent_id === overview.asset.id
      ? resultQuery.data
      : undefined
  const state =
    result?.state === 'ended' && result.metadata.cancellation_state === 'confirmed'
      ? 'stopped'
      : result?.state
  const terminalState = state && isTerminal(state) ? state : null
  const completed = terminalState !== null
  const outcome = terminalState ?? (invalid || activeRequest?.phase === 'rejected' ? 'error' : null)
  const finishedKey =
    activeRequest && outcome ? `${identity}:${activeRequest.body.idempotency_key}` : null
  useEffect(() => {
    if (!finishedKey || !outcome || reportedRunRef.current === finishedKey) return
    reportedRunRef.current = finishedKey
    reportRunEvent({ action: 'run_finished', outcome })
  }, [finishedKey, outcome])

  const completionKey = completed && anchorId ? `${identity}:${anchorId}` : null
  useEffect(() => {
    if (!completionKey || completedRef.current === completionKey) return
    completedRef.current = completionKey
    if (state !== 'stopped') reportCompletion(state === 'succeeded' ? 'succeeded' : 'failed')
  }, [completionKey, state])

  async function submit(input: TestRequestInput) {
    if (start.isPending || requestRef.current?.phase === 'starting') return
    const isNewRun = requestRef.current?.body.idempotency_key !== input.body.idempotency_key
    const snapshot: TestRequest = {
      body: input.body,
      identity: input.identity,
      tracing: input.tracing,
      phase: 'starting',
    }
    requestRef.current = snapshot
    setRequest(snapshot)
    setRequestError(null)
    if (isNewRun) onRunEvent({ action: 'run_started' })
    return await runWithCleanup(
      async () => {
        try {
          const response = await start.mutateAsync({
            params: { agent_id: overview.asset.id },
            body: snapshot.body,
          })
          if (snapshot.identity !== committedIdentityRef.current || requestRef.current !== snapshot)
            return
          const accepted: TestRequest = {
            ...snapshot,
            anchorId: response.invocation_id,
            phase: 'accepted',
          }
          const options =
            consoleQuery.externalAgents.byAgentId.tests.byInvocationId.get.queryOptions({
              input: {
                params: { agent_id: overview.asset.id, invocation_id: response.invocation_id },
              },
            })
          queryClient.setQueryData(options.queryKey, response)
          onAccepted(snapshot.body.input_lease_ids ?? [])
          requestRef.current = accepted
          setRequest(accepted)
        } catch (error) {
          if (snapshot.identity !== committedIdentityRef.current || requestRef.current !== snapshot)
            return
          const status = getHttpErrorStatus(error)
          const unknown = status === undefined || status === 408 || status >= 500
          const next: TestRequest = { ...snapshot, phase: unknown ? 'unknown' : 'rejected' }
          requestRef.current = next
          setRequest(next)
          setSelection(null)
          setRequestError(
            getRequestErrorMessage(error) ?? t(($) => $['api.actionFailed'], { ns: 'common' }),
          )
        }
      },
      () => {
        if (requestRef.current === snapshot) requestRef.current = null
      },
    )
  }
  function startRun(task: string, leaseIds: string[]) {
    if (!task.trim() || activeRequest?.phase === 'unknown' || (result && !completed)) return
    void submit({
      body: {
        page_session_id: pageSessionId,
        expected_generation: generation,
        idempotency_key: uuid4(),
        task_text: task,
        input_lease_ids: leaseIds,
      },
      identity,
      tracing: overview.tracing,
    })
  }
  function recoverRequest() {
    if (activeRequest?.phase === 'unknown') void submit(activeRequest)
  }
  function stopRun() {
    if (!activeRequest || !result || completed || cancel.isPending) return
    onRunEvent({ action: 'run_cancelled' })
    const isCurrent = () =>
      identity === committedIdentityRef.current && requestRef.current === activeRequest
    cancel.mutate(
      { params: { agent_id: overview.asset.id, invocation_id: result.invocation_id } },
      {
        onError(error) {
          if (!isCurrent()) return
          setRequestError(
            getRequestErrorMessage(error) ?? t(($) => $['api.actionFailed'], { ns: 'common' }),
          )
        },
        onSuccess() {
          if (isCurrent()) void resultQuery.refetch()
        },
      },
    )
  }
  function resetRun() {
    requestRef.current = null
    setRequest(null)
    setRequestError(null)
  }
  const isSubmitting = activeRequest?.phase === 'starting'
  const requestUnknown = activeRequest?.phase === 'unknown'
  const failure = readFailure ?? (activeRequest && !completed ? requestError : null)
  const status: TestAgentRun['status'] = isSubmitting
    ? 'running'
    : requestUnknown || activeRequest?.phase === 'rejected'
      ? 'error'
      : (terminalState ??
        (cancel.isPending || result?.metadata.cancellation_state === 'requested'
          ? 'stopping'
          : state === 'waiting' || state === 'retry_pending'
            ? 'running'
            : 'unknown'))
  const run: TestAgentRun | null =
    activeRequest && !readFailure
      ? {
          result,
          status,
          errorMessage: requestError && !completed ? requestError : null,
          currentInvocationId: result?.invocation_id,
          tracing: activeRequest.tracing,
          fileAccess: result
            ? {
                agentId: overview.asset.id,
                invocationId: result.invocation_id,
                pageSessionId,
                generation,
              }
            : undefined,
          elapsedSeconds:
            typeof result?.statistics?.elapsed_time === 'number' &&
            Number.isFinite(result.statistics.elapsed_time) &&
            result.statistics.elapsed_time >= 0
              ? result.statistics.elapsed_time
              : null,
        }
      : null
  const idempotencyKey = activeRequest?.body.idempotency_key
  const tab =
    selection?.idempotencyKey === idempotencyKey && selection?.completed === completed
      ? selection.value
      : activeRequest?.tracing && (status === 'running' || status === 'stopping')
        ? 'tracing'
        : 'result'
  function setTab(value: TestAgentResultTab) {
    if (idempotencyKey) setSelection({ idempotencyKey, completed, value })
  }
  return {
    run,
    tab,
    setTab,
    startRun,
    stopRun,
    resetRun,
    pageSessionId,
    recoverRequest,
    isSubmitting,
    requestUnknown,
    failure,
  }
}
