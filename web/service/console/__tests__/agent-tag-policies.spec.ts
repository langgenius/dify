// @vitest-environment node

import type { TagResponse } from '@dify/contracts/api/console/tags/types.gen'
import { MutationObserver, QueryObserver } from '@tanstack/react-query'
import { consoleQuery } from '@/service/console'
import { createExternalAgentDetail } from '@/test/console/external-agents'
import { createDeferred } from '@/test/deferred'
import { createTestQueryClient } from '@/test/query-client'
import { createMutationInvalidation } from '../mutation-invalidation'

const { call } = vi.hoisted(() => ({ call: vi.fn() }))
// boundary: supply the Console API response while the generated mutation executes its cache policy.
vi.mock('@/service/console/browser', () => ({ consoleBrowserLink: { call } }))

async function setupAgentTagSync() {
  // The tag's own catalogs are written from the response; the fallback refreshes the rest.
  const client = createTestQueryClient(undefined, { invalidation: createMutationInvalidation() })
  const agentTag = { id: 'agent-tag', name: 'Research', type: 'agent' }
  const appTag = { id: 'app-tag', name: 'Research', type: 'app' }
  const agentCatalog = consoleQuery.tags.get.queryKey({ input: { query: { type: 'agent' } } })
  const appCatalog = consoleQuery.tags.get.queryKey({ input: { query: { type: 'app' } } })
  const financeSearch = consoleQuery.tags.get.queryKey({
    input: { query: { type: 'agent', keyword: 'Finance' } },
  })
  const agentResults = [
    consoleQuery.agent.get.key({
      type: 'infinite',
      input: { query: { tag_ids: [agentTag.id] } },
    }),
    consoleQuery.agent.inviteOptions.get.key({
      type: 'infinite',
      input: { query: { tag_ids: [agentTag.id] } },
    }),
    consoleQuery.agent.byAgentId.get.queryKey({ input: { params: { agent_id: 'agent-1' } } }),
    consoleQuery.externalAgents.get.key({
      type: 'infinite',
      input: { query: { tag_ids: [agentTag.id] } },
    }),
    consoleQuery.externalAgents.byAgentId.get.queryKey({
      input: { params: { agent_id: 'agent-1' } },
    }),
  ]
  const appResults = consoleQuery.apps.get.key({ type: 'infinite' })
  for (const key of [...agentResults, appResults]) client.setQueryData(key, {})
  client.setQueryData(agentCatalog, [agentTag])
  client.setQueryData(appCatalog, [appTag])
  client.setQueryData(financeSearch, [])
  await client.invalidateQueries({ queryKey: appCatalog })

  const staleRead = createDeferred<TagResponse[]>()
  call.mockReturnValueOnce(staleRead.promise)
  const pendingRead = client.query(
    consoleQuery.tags.get.queryOptions({ input: { query: { type: 'agent' } }, staleTime: 0 }),
  )

  return {
    client,
    agentTag,
    appTag,
    appCatalog,
    financeSearch,
    agentResults,
    appResults,
    staleRead,
    pendingRead,
    params: { tag_id: agentTag.id },
  }
}

async function expectAgentTagSyncCompleted({
  client,
  agentTag,
  appTag,
  appCatalog,
  agentResults,
  appResults,
  staleRead,
  pendingRead,
}: Awaited<ReturnType<typeof setupAgentTagSync>>) {
  await vi.waitFor(() => expect(client.getQueryState(agentResults[0]!)?.isInvalidated).toBe(true))
  // The policy cancels the unobserved pre-write read before writing: whoever awaits it gets
  // the catalog as it was when the read started.
  staleRead.resolve([agentTag])
  await expect(pendingRead).resolves.toEqual([agentTag])
  for (const key of agentResults) expect(client.getQueryState(key)?.isInvalidated).toBe(true)
  expect(client.getQueryData(appCatalog)).toEqual([appTag])
  expect(client.getQueryState(appCatalog)?.isInvalidated).toBe(true)
  // A renamed or deleted tag may be on any tagged resource, so app lists refresh too.
  expect(client.getQueryState(appResults)?.isInvalidated).toBe(true)
}

it('syncs Agent tags, roster, detail and Workflow options after rename', async () => {
  const ctx = await setupAgentTagSync()
  const updatedTag = { ...ctx.agentTag, name: 'Finance' }
  call.mockResolvedValueOnce(updatedTag)
  await new MutationObserver(ctx.client, consoleQuery.tags.byTagId.patch.mutationOptions()).mutate({
    params: ctx.params,
    body: { name: updatedTag.name },
  })
  // The catalog refresh no longer holds the rename.
  await vi.waitFor(() =>
    expect(ctx.client.getQueryState(ctx.financeSearch)?.isInvalidated).toBe(true),
  )
  await expectAgentTagSyncCompleted(ctx)
})

it('syncs Agent tags, roster, detail and Workflow options after delete', async () => {
  const ctx = await setupAgentTagSync()
  call.mockResolvedValueOnce(undefined)
  await new MutationObserver(ctx.client, consoleQuery.tags.byTagId.delete.mutationOptions()).mutate(
    {
      params: ctx.params,
    },
  )
  await expectAgentTagSyncCompleted(ctx)
})

it.each(['rename', 'delete'] as const)(
  'keeps the %s over an unobserved Agent tag catalog read started before it',
  async (operation) => {
    const client = createTestQueryClient()
    const tag = { id: 'agent-tag', name: 'Research', type: 'agent' }
    const otherTag = { id: 'other-tag', name: 'Finance', type: 'agent' }
    const catalog = consoleQuery.tags.get.queryKey({ input: { query: { type: 'agent' } } })
    client.setQueryData(catalog, [tag, otherTag])
    const staleRead = createDeferred<TagResponse[]>()
    call.mockReturnValueOnce(staleRead.promise)
    const pendingRead = client
      .query(
        consoleQuery.tags.get.queryOptions({ input: { query: { type: 'agent' } }, staleTime: 0 }),
      )
      .catch(() => undefined)

    const params = { tag_id: tag.id }
    const renamedTag = { ...tag, name: 'Research 2' }
    if (operation === 'rename') {
      call.mockResolvedValueOnce(renamedTag)
      await new MutationObserver(client, consoleQuery.tags.byTagId.patch.mutationOptions()).mutate({
        params,
        body: { name: renamedTag.name },
      })
    } else {
      call.mockResolvedValueOnce(undefined)
      await new MutationObserver(client, consoleQuery.tags.byTagId.delete.mutationOptions()).mutate(
        { params },
      )
    }
    staleRead.resolve([tag, otherTag])
    await pendingRead

    expect(client.getQueryData(catalog)).toEqual(
      operation === 'rename' ? [renamedTag, otherTag] : [otherTag],
    )
  },
)

it('includes a newly created Agent tag when the first catalog read is still pending', async () => {
  const client = createTestQueryClient()
  const createdTag = { id: 'research', name: 'Research', type: 'agent' as const }
  const existingTag = { id: 'finance', name: 'Finance', type: 'agent' }
  const staleRead = createDeferred<TagResponse[]>()
  call.mockReturnValueOnce(staleRead.promise)
  const observer = new QueryObserver(
    client,
    consoleQuery.tags.get.queryOptions({ input: { query: { type: 'agent' } } }),
  )
  onTestFinished(observer.subscribe(() => {}))
  const pendingRead = observer.refetch()

  call.mockResolvedValueOnce(createdTag).mockResolvedValueOnce([createdTag, existingTag])
  await new MutationObserver(client, consoleQuery.tags.post.mutationOptions()).mutate({
    body: { name: createdTag.name, type: createdTag.type },
  })
  staleRead.resolve([existingTag])
  await pendingRead
  expect(observer.getCurrentResult().data).toEqual([createdTag, existingTag])
})

it('leaves the deferred Agent tag catalog refresh to the binding flow', async () => {
  const client = createTestQueryClient(undefined, { invalidation: createMutationInvalidation() })
  const createdTag = { id: 'research', name: 'Research', type: 'agent' as const }
  const existingTag = { id: 'finance', name: 'Finance', type: 'agent' }
  const catalog = consoleQuery.tags.get.queryOptions({ input: { query: { type: 'agent' } } })
  client.setQueryData(catalog.queryKey, [existingTag])
  const queryFn = vi.fn(async () => [existingTag])
  const observer = new QueryObserver(client, { ...catalog, queryFn })
  onTestFinished(observer.subscribe(() => {}))

  call.mockResolvedValueOnce(createdTag)
  await new MutationObserver(
    client,
    consoleQuery.tags.post.mutationOptions({ meta: { deferAgentTagCatalogRefresh: true } }),
  ).mutate({ body: { name: createdTag.name, type: createdTag.type } })

  expect(observer.getCurrentResult().data).toEqual([createdTag, existingTag])
  expect(queryFn).not.toHaveBeenCalled()
})

it.each(['dify', 'external'] as const)(
  'refreshes shared binding counts after deleting a %s Agent',
  async (source) => {
    const client = createTestQueryClient(undefined, { invalidation: createMutationInvalidation() })
    const tag = { id: 'research', name: 'Research', type: 'agent', binding_count: '1' }
    const unboundTag = { ...tag, binding_count: '0' }
    const catalog = consoleQuery.tags.get.queryOptions({ input: { query: { type: 'agent' } } })
    const search = consoleQuery.tags.get.queryKey({
      input: { query: { type: 'agent', keyword: 'Re' } },
    })
    client.setQueryData(catalog.queryKey, [tag])
    client.setQueryData(search, [tag])
    const queryFn = vi.fn(async () => [unboundTag])
    const observer = new QueryObserver(client, { ...catalog, queryFn })
    onTestFinished(observer.subscribe(() => {}))

    const externalDetail = createExternalAgentDetail()
    const params = { agent_id: externalDetail.asset.id }
    const refetchExternalDetail = vi.fn(async () => externalDetail)
    if (source === 'external') {
      const detail = consoleQuery.externalAgents.byAgentId.get.queryOptions({ input: { params } })
      client.setQueryData(detail.queryKey, externalDetail)
      const detailObserver = new QueryObserver(client, {
        ...detail,
        queryFn: refetchExternalDetail,
      })
      onTestFinished(detailObserver.subscribe(() => {}))
    }

    call.mockResolvedValueOnce(undefined)
    const deletion =
      source === 'dify'
        ? consoleQuery.agent.byAgentId.delete.mutationOptions()
        : consoleQuery.externalAgents.byAgentId.delete.mutationOptions()
    await new MutationObserver(client, deletion).mutate({ params })

    await vi.waitFor(() => expect(observer.getCurrentResult().data).toEqual([unboundTag]))
    expect(queryFn).toHaveBeenCalledTimes(1)
    expect(client.getQueryState(search)?.isInvalidated).toBe(true)
    expect(refetchExternalDetail).not.toHaveBeenCalled()
  },
)
