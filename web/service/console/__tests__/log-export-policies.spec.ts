import type { ConversationLogExportLatestResponse } from '@dify/contracts/api/console/apps/types.gen'
import type { QueryClient, QueryKey } from '@tanstack/react-query'
import { MutationObserver, QueryObserver } from '@tanstack/react-query'
import { afterEach, beforeEach, expect, it, onTestFinished, vi } from 'vite-plus/test'
import { createDeferred } from '@/test/deferred'
import { createTestQueryClient } from '@/test/query-client'
import { consoleQuery } from '../index'
import { createMutationInvalidation } from '../mutation-invalidation'

const request = vi.hoisted(() => vi.fn<() => Promise<Response>>())
// boundary: Run the generated mutation and its cache policy with a scripted HTTP response.
vi.mock('@/service/base', () => ({ request }))

const conversation = consoleQuery.apps.byAppId.conversationLogExports
const workflow = consoleQuery.apps.byAppId.workflowLogExports
const agent = consoleQuery.agent.byAgentId.logExports
const appParams = { app_id: 'app-1' }
const taskParams = { ...appParams, task_id: 'task-1' }
const pending = { task_id: taskParams.task_id, status: 'pending' } as const
const workflowLatest = workflow.latest.get.queryKey({ input: { params: appParams } })
const workflowStatus = workflow.byTaskId.get.queryKey({ input: { params: taskParams } })

beforeEach(() => {
  request.mockReset()
})

afterEach(() => vi.restoreAllMocks())

function createClient() {
  const client = createTestQueryClient(undefined, { invalidation: createMutationInvalidation() })
  onTestFinished(() => client.clear())
  return client
}

function watch<T>(client: QueryClient, queryKey: QueryKey, queryFn: () => Promise<T>) {
  const observer = new QueryObserver(client, { queryKey, queryFn })
  onTestFinished(observer.subscribe(() => undefined))
  return observer
}

it('marks only the created Workflow export’s latest cache stale without reloading it', async () => {
  const client = createClient()
  const otherLatest = workflow.latest.get.queryKey({ input: { params: { app_id: 'app-2' } } })
  const conversationLatest = conversation.latest.get.queryKey({ input: { params: appParams } })
  const empty = { task: null }
  for (const key of [workflowLatest, otherLatest, conversationLatest])
    client.setQueryData(key, empty)
  const reload = vi.fn(async () => empty)
  watch(client, workflowLatest, reload)
  request.mockResolvedValue(Response.json(pending, { status: 202 }))

  await new MutationObserver(client, workflow.post.mutationOptions()).mutate({
    params: appParams,
    body: {},
  })

  expect(reload).not.toHaveBeenCalled()
  expect(client.getQueryState(workflowLatest)?.isInvalidated).toBe(true)
  expect(client.getQueryState(otherLatest)?.isInvalidated).toBe(false)
  expect(client.getQueryState(conversationLatest)?.isInvalidated).toBe(false)
})

it('leaves Export untouched and marks only the submitted deletion’s latest task stale', async () => {
  const client = createClient()
  const deletion = consoleQuery.apps.byAppId.logDeletions
  const latest = deletion.latest.get.queryKey({ input: { params: appParams } })
  const other = deletion.latest.get.queryKey({ input: { params: { app_id: 'app-2' } } })
  const empty = { task: null }
  const reload = vi.fn(async () => empty)
  for (const key of [latest, other, workflowLatest]) {
    client.setQueryData(key, empty)
    watch(client, key, reload)
  }
  request.mockResolvedValue(Response.json(pending, { status: 202 }))

  await new MutationObserver(client, deletion.post.mutationOptions()).mutate({
    params: appParams,
    body: { preview_id: 'preview-1', confirmation_name: 'Workflow' },
  })

  expect(reload).not.toHaveBeenCalled()
  expect(client.getQueryState(latest)?.isInvalidated).toBe(true)
  expect(client.getQueryState(other)?.isInvalidated).toBe(false)
  expect(client.getQueryState(workflowLatest)?.isInvalidated).toBe(false)
})

it('waits for a fresh Conversation latest read when the create response is lost', async () => {
  const client = createClient()
  const latest = conversation.latest.get.queryKey({ input: { params: appParams } })
  const otherLatest = conversation.latest.get.queryKey({ input: { params: { app_id: 'app-2' } } })
  client.setQueryData(otherLatest, { task: null })
  const firstRead = createDeferred<ConversationLogExportLatestResponse>()
  const reconciliation = createDeferred<ConversationLogExportLatestResponse>()
  const readLatest = vi.fn(() => reconciliation.promise).mockReturnValueOnce(firstRead.promise)
  const latestObserver = watch(client, latest, readLatest)
  expect(readLatest).toHaveBeenCalledTimes(1)
  vi.spyOn(console, 'error').mockImplementation(() => {})
  request.mockRejectedValue(new TypeError('Connection lost'))
  const create = new MutationObserver(client, conversation.post.mutationOptions())
  const createError = create
    .mutate({ params: appParams, body: {} })
    .then(() => null)
    .catch((error: unknown) => error)

  await vi.waitFor(() => expect(readLatest).toHaveBeenCalledTimes(2))
  expect(create.getCurrentResult().isPending).toBe(true)
  reconciliation.resolve({
    task: {
      ...pending,
      filters: {
        account_ids: [],
        annotation_status: 'all',
        end: null,
        end_user_ids: [],
        keyword: null,
        sort_by: '-updated_at',
        start: null,
      },
    },
  })
  firstRead.resolve({ task: null })
  await expect(createError).resolves.toMatchObject({ message: 'Connection lost' })

  expect(latestObserver.getCurrentResult().data?.task?.task_id).toBe(pending.task_id)
  expect(client.getQueryState(otherLatest)?.isInvalidated).toBe(false)
})

it('commits a canceled Workflow status ahead of an older read and invalidates its latest', async () => {
  const client = createClient()
  const otherStatus = workflow.byTaskId.get.queryKey({
    input: { params: { ...taskParams, task_id: 'task-2' } },
  })
  client.setQueryData(workflowLatest, { task: null })
  client.setQueryData(workflowStatus, pending)
  client.setQueryData(otherStatus, { ...pending, task_id: 'task-2' })
  const oldStatus = createDeferred<typeof pending>()
  const statusObserver = watch(client, workflowStatus, () => oldStatus.promise)
  const statusRead = statusObserver.refetch()
  const canceled = { ...pending, status: 'canceled' }
  request.mockResolvedValue(Response.json(canceled))

  await new MutationObserver(client, workflow.byTaskId.cancel.post.mutationOptions()).mutate({
    params: taskParams,
  })
  oldStatus.resolve(pending)
  await statusRead

  expect(client.getQueryData(workflowStatus)).toEqual(canceled)
  expect(client.getQueryState(workflowLatest)?.isInvalidated).toBe(true)
  expect(client.getQueryState(otherStatus)?.isInvalidated).toBe(false)
})

it('reconciles both Workflow export caches after a failed cancellation', async () => {
  const client = createClient()
  client.setQueryData(workflowLatest, { task: null })
  client.setQueryData(workflowStatus, pending)
  vi.spyOn(console, 'error').mockImplementation(() => {})
  request.mockRejectedValue(new TypeError('Connection lost'))

  await expect(
    new MutationObserver(client, workflow.byTaskId.cancel.post.mutationOptions()).mutate({
      params: taskParams,
    }),
  ).rejects.toThrow('Connection lost')

  expect(client.getQueryState(workflowStatus)?.isInvalidated).toBe(true)
  expect(client.getQueryState(workflowLatest)?.isInvalidated).toBe(true)
})

function setupAgentEmailPolicyTest() {
  const client = createClient()
  const params = { agent_id: 'agent-1', task_id: 'task-1' }
  const status = agent.byTaskId.get.queryKey({ input: { params } })
  const latest = agent.latest.get.queryKey({ input: { params: { agent_id: params.agent_id } } })
  const otherStatus = agent.byTaskId.get.queryKey({
    input: { params: { ...params, agent_id: 'agent-2' } },
  })
  client.setQueryData(status, pending)
  client.setQueryData(latest, { task: null })
  client.setQueryData(otherStatus, pending)
  const updateEmail = new MutationObserver(client, agent.byTaskId.put.mutationOptions())
  return { client, params, status, latest, otherStatus, updateEmail }
}

it('reconciles only the Agent export status after email preference success', async () => {
  const { client, params, status, latest, otherStatus, updateEmail } = setupAgentEmailPolicyTest()
  request.mockResolvedValue(Response.json({ email_notification: 'waiting' }))
  await updateEmail.mutate({ params, body: { enabled: true } })

  expect(client.getQueryState(status)?.isInvalidated).toBe(true)
  expect(client.getQueryState(latest)?.isInvalidated).toBe(false)
  expect(client.getQueryState(otherStatus)?.isInvalidated).toBe(false)
})

it('reconciles only the Agent export status after a lost email preference response', async () => {
  const { client, params, status, latest, otherStatus, updateEmail } = setupAgentEmailPolicyTest()
  vi.spyOn(console, 'error').mockImplementation(() => {})
  request.mockRejectedValue(new TypeError('Connection lost'))
  await expect(updateEmail.mutate({ params, body: { enabled: true } })).rejects.toThrow(
    'Connection lost',
  )

  expect(client.getQueryState(status)?.isInvalidated).toBe(true)
  expect(client.getQueryState(latest)?.isInvalidated).toBe(false)
  expect(client.getQueryState(otherStatus)?.isInvalidated).toBe(false)
})

it('does not invalidate log export caches when issuing a download URL', async () => {
  const client = createClient()
  client.setQueryData(workflowLatest, { task: null })
  client.setQueryData(workflowStatus, pending)
  request.mockResolvedValue(
    Response.json({
      download_url: 'https://storage.example.test/workflow.csv?signature=signed',
      expires_at: '2026-12-25T06:00:00Z',
    }),
  )

  await new MutationObserver(client, workflow.byTaskId.downloadUrl.post.mutationOptions()).mutate({
    params: taskParams,
    query: { workspace_id: 'ws-1' },
  })

  expect(client.getQueryState(workflowLatest)?.isInvalidated).toBe(false)
  expect(client.getQueryState(workflowStatus)?.isInvalidated).toBe(false)
})

const resultsApi = consoleQuery.workspaces.current.logExports.results
const resultActionsApi = resultsApi.byExportKind.byTargetId.byTaskId
const resultScope = { workspace_id: 'ws-1', account_id: 'acc-1' }

it('batches concurrent log export result dismissals through the domain fallback without racing a refetch', async () => {
  const client = createClient()
  const resultsKey = resultsApi.get.infiniteKey({
    input: (offset: number) => ({ query: { ...resultScope, offset } }),
    initialPageParam: 0,
  })
  const firstResult = {
    kind: 'workflow' as const,
    app_id: 'app-1',
    app_name: 'App 1',
    task_id: 'task-1',
    status: 'ready' as const,
    expires_at: '2026-12-20T00:00:00Z',
    start: null,
    end: null,
  }
  const secondResult = { ...firstResult, task_id: 'task-2' }
  client.setQueryData(resultsKey, {
    pages: [{ results: [firstResult, secondResult], has_active: false, next_offset: null }],
    pageParams: [0],
  })
  const readResults = vi.fn(async () => ({
    pages: [{ results: [], has_active: false, next_offset: null }],
    pageParams: [0],
  }))
  watch(client, resultsKey, readResults)
  readResults.mockClear()

  const firstDelete = createDeferred<Response>()
  const secondDelete = createDeferred<Response>()
  request.mockReturnValueOnce(firstDelete.promise).mockReturnValueOnce(secondDelete.promise)

  const m1 = new MutationObserver(client, resultActionsApi.delete.mutationOptions())
  const m2 = new MutationObserver(client, resultActionsApi.delete.mutationOptions())
  const p1 = m1.mutate({
    params: { export_kind: 'workflow', target_id: 'app-1', task_id: 'task-1' },
    query: resultScope,
  })
  const p2 = m2.mutate({
    params: { export_kind: 'workflow', target_id: 'app-1', task_id: 'task-2' },
    query: resultScope,
  })

  firstDelete.resolve(new Response(null, { status: 204 }))
  await p1
  // First delete settled while second is still pending: domain fallback must wait.
  expect(readResults).not.toHaveBeenCalled()

  secondDelete.resolve(new Response(null, { status: 204 }))
  await p2
  await vi.waitFor(() => expect(readResults).toHaveBeenCalledTimes(1))
})

it('does not refetch log export results or latest when dismiss or retry fails', async () => {
  const client = createClient()
  const resultsKey = resultsApi.get.infiniteKey({
    input: (offset: number) => ({ query: { ...resultScope, offset } }),
    initialPageParam: 0,
  })
  client.setQueryData(resultsKey, {
    pages: [{ results: [], has_active: false, next_offset: null }],
    pageParams: [0],
  })
  client.setQueryData(workflowLatest, { task: null })
  const readResults = vi.fn(async () => ({
    pages: [{ results: [], has_active: false, next_offset: null }],
    pageParams: [0],
  }))
  const readLatest = vi.fn(async () => ({ task: null }))
  watch(client, resultsKey, readResults)
  watch(client, workflowLatest, readLatest)
  readResults.mockClear()
  readLatest.mockClear()
  vi.spyOn(console, 'error').mockImplementation(() => {})

  request.mockRejectedValueOnce(new TypeError('503'))
  await expect(
    new MutationObserver(client, resultActionsApi.delete.mutationOptions()).mutate({
      params: { export_kind: 'workflow', target_id: 'app-1', task_id: 'task-1' },
      query: resultScope,
    }),
  ).rejects.toThrow('503')

  request.mockRejectedValueOnce(new TypeError('429'))
  await expect(
    new MutationObserver(client, resultActionsApi.post.mutationOptions()).mutate({
      params: { export_kind: 'workflow', target_id: 'app-1', task_id: 'task-1' },
      query: resultScope,
    }),
  ).rejects.toThrow('429')

  expect(readResults).not.toHaveBeenCalled()
  expect(readLatest).not.toHaveBeenCalled()
})
