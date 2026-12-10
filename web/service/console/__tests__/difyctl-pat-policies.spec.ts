import type { AgentDifyctlPatResponse } from '@dify/contracts/api/console/agent/types.gen'
import type { QueryClient, QueryKey, UseQueryOptions } from '@tanstack/react-query'
import { MutationObserver, QueryObserver } from '@tanstack/react-query'
import { afterEach, beforeEach, expect, it, onTestFinished, vi } from 'vite-plus/test'
import { createHttpError } from '@/service/http-error'
import { createDeferred } from '@/test/deferred'
import { createTestQueryClient } from '@/test/query-client'
import { consoleQuery } from '../index'
import { createMutationInvalidation } from '../mutation-invalidation'

const request = vi.hoisted(() => vi.fn<() => Promise<Response>>())
// boundary: Run the generated difyctl PAT query/mutation policies with scripted HTTP responses.
vi.mock('@/service/base', () => ({ request }))

const difyctlPat = consoleQuery.agent.byAgentId.difyctlPat
const agentParams = { agent_id: 'agent-1' }
const patStatusKey = difyctlPat.get.queryKey({ input: { params: agentParams } })
const patListKey = consoleQuery.account.personalAccessTokens.get.queryKey()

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

it('configures staleTime 0 and skips retries only on 404 for difyctlPat.get', () => {
  const options: UseQueryOptions<AgentDifyctlPatResponse> = difyctlPat.get.queryOptions({
    input: { params: agentParams },
  })

  expect(options).toMatchObject({ staleTime: 0 })
  expect(typeof options.retry).toBe('function')

  const retry = options.retry as (failureCount: number, error: Error) => boolean
  const notFound = createHttpError(new Response(null, { status: 404 }))
  const serverError = createHttpError(new Response(null, { status: 500 }))

  expect(retry(0, notFound)).toBe(false)
  expect(retry(0, serverError)).toBe(true)
  expect(retry(2, serverError)).toBe(true)
  expect(retry(3, serverError)).toBe(false)
})

it('writes issued PAT status into cache, cancels in-flight reads, and invalidates account PAT list', async () => {
  const client = createClient()
  client.setQueryData(patStatusKey, { enabled: false })
  client.setQueryData(patListKey, { data: [], total: 0, page: 1, limit: 20, has_more: false })

  const staleRead = createDeferred<AgentDifyctlPatResponse>()
  const observer = watch(client, patStatusKey, () => staleRead.promise)
  const inFlight = observer.refetch()

  const issued: AgentDifyctlPatResponse = {
    enabled: true,
    status: 'active',
    secret_last_four: 'abcd',
    last_used_at: null,
    is_owner: true,
    issuer_name: 'Alice',
  }
  request.mockResolvedValue(Response.json(issued))

  await new MutationObserver(client, difyctlPat.post.mutationOptions()).mutate({
    params: agentParams,
  })

  staleRead.resolve({ enabled: false })
  await inFlight

  expect(client.getQueryData(patStatusKey)).toEqual(issued)
  expect(client.getQueryState(patListKey)?.isInvalidated).toBe(true)
})

it('writes disabled PAT status on delete and invalidates account PAT list', async () => {
  const client = createClient()
  client.setQueryData(patStatusKey, {
    enabled: true,
    status: 'active',
    secret_last_four: 'abcd',
    last_used_at: null,
    is_owner: true,
    issuer_name: 'Alice',
  })
  client.setQueryData(patListKey, { data: [], total: 1, page: 1, limit: 20, has_more: false })
  request.mockResolvedValue(Response.json({ enabled: false }))

  await new MutationObserver(client, difyctlPat.delete.mutationOptions()).mutate({
    params: agentParams,
  })

  expect(client.getQueryData(patStatusKey)).toEqual({ enabled: false })
  expect(client.getQueryState(patListKey)?.isInvalidated).toBe(true)
})
