import type { MutationFunctionContext, QueryKey } from '@tanstack/react-query'
import { QueryClient, QueryObserver } from '@tanstack/react-query'
import { afterEach, describe, expect, it, vi } from 'vite-plus/test'
import { createDeferred } from '@/test/deferred'

type MutationCallback = (...args: unknown[]) => unknown

const clients: QueryClient[] = []

afterEach(() => {
  for (const client of clients.splice(0)) client.clear()
  vi.restoreAllMocks()
  vi.doUnmock('@/utils/client')
})

const setup = async () => {
  vi.resetModules()
  vi.doMock('@/utils/client', () => ({ isClient: true, isServer: false }))
  const { consoleQuery } = await import('@/service/console')
  const client = new QueryClient()
  clients.push(client)
  const invalidateQueries = vi.spyOn(client, 'invalidateQueries')
  const resetQueries = vi.spyOn(client, 'resetQueries')
  const context: MutationFunctionContext = { client, meta: undefined }
  const mutate = (options: { onMutate?: unknown }, variables: unknown) =>
    (options.onMutate as MutationCallback)(variables, context)
  const fail = (
    options: { onError?: unknown },
    error: unknown,
    variables: unknown,
    snapshot: unknown,
  ) => (options.onError as MutationCallback)(error, variables, snapshot, context)
  const success = (
    options: { onSuccess?: unknown },
    data: unknown,
    variables: unknown,
    snapshot?: unknown,
  ) => (options.onSuccess as MutationCallback)(data, variables, snapshot, context)
  const settled = (
    options: { onSettled?: unknown },
    data: unknown,
    variables: unknown,
    error: unknown = null,
  ) => (options.onSettled as MutationCallback)(data, error, variables, undefined, context)
  const invalidatedKeys = () =>
    invalidateQueries.mock.calls.map(([filters]) => filters?.queryKey as QueryKey)
  return {
    client,
    consoleQuery,
    fail,
    invalidateQueries,
    invalidatedKeys,
    mutate,
    resetQueries,
    settled,
    success,
  }
}

describe('skill mutation policies', () => {
  it('refreshes the skill lists and tags after a create, import, duplicate, or delete', async () => {
    const { consoleQuery, invalidatedKeys, settled, success } = await setup()
    const skills = consoleQuery.workspaces.current.skills
    const listKeys = [
      skills.get.key({ type: 'query' }),
      skills.get.key({ type: 'infinite' }),
      skills.tags.get.key({ type: 'query' }),
    ]
    const params = { skill_id: 'skill-1' }

    await success(skills.post.mutationOptions(), { id: 'skill-2' }, { body: {} })
    await success(skills.import.post.mutationOptions(), { id: 'skill-3' }, { body: {} })
    await success(skills.bySkillId.duplicate.post.mutationOptions(), { id: 'skill-4' }, { params })
    await settled(skills.bySkillId.delete.mutationOptions(), undefined, { params, body: {} })

    expect(invalidatedKeys()).toEqual([...listKeys, ...listKeys, ...listKeys, ...listKeys])
    // Agent skill bindings refresh through the fallback.
    expect(skills.bySkillId.delete.mutationOptions().meta?.alsoInvalidate).toEqual([
      'workspaces.current.agents',
    ])
  })

  it('refreshes the published skill detail, versions, and lists after a publish', async () => {
    const { consoleQuery, invalidatedKeys, success } = await setup()
    const skills = consoleQuery.workspaces.current.skills

    await success(
      skills.bySkillId.publish.post.mutationOptions(),
      { id: 'version-1' },
      { params: { skill_id: 'skill-1' }, body: {} },
    )

    expect(invalidatedKeys()).toEqual([
      skills.bySkillId.get.queryKey({ input: { params: { skill_id: 'skill-1' } } }),
      skills.bySkillId.versions.get.key({
        type: 'query',
        input: { params: { skill_id: 'skill-1' } },
      }),
      skills.get.key({ type: 'query' }),
      skills.get.key({ type: 'infinite' }),
    ])
  })

  it('waits for one agent skill binding after replacing bindings', async () => {
    const { consoleQuery, invalidatedKeys, success } = await setup()
    const input = { params: { agent_id: 'agent-1' } }

    await success(
      consoleQuery.workspaces.current.agents.byAgentId.skills.put.mutationOptions(),
      {},
      { ...input, body: { skill_ids: [] } },
    )

    expect(invalidatedKeys()).toEqual([
      consoleQuery.workspaces.current.agents.byAgentId.skills.get.key({ type: 'query', input }),
    ])
    // The agent composer and skills list reference counts refresh through the fallback.
    expect(
      consoleQuery.workspaces.current.agents.byAgentId.skills.put.mutationOptions().meta
        ?.alsoInvalidate,
    ).toEqual(['agent', 'workspaces.current.skills'])
  })
})

describe('app mutation policies', () => {
  it.each([
    { outcome: 'success', refreshReferences: true },
    { outcome: 'conflict', refreshReferences: true },
    { outcome: 'network failure', refreshReferences: false },
  ])(
    'refreshes the exact agent autosave queries once after $outcome',
    async ({ outcome, refreshReferences }) => {
      const { consoleQuery, invalidateQueries, settled } = await setup()
      const { createHttpError } = await import('@/service/http-error')
      const draft = consoleQuery.apps.byAppId.workflows.draft
      const params = { app_id: 'app-1', node_id: 'node-1' }
      const error =
        outcome === 'conflict'
          ? createHttpError(new Response(null, { status: 409 }))
          : outcome === 'network failure'
            ? new TypeError('Failed to fetch')
            : null
      await settled(
        draft.nodes.byNodeId.agentComposer.put.mutationOptions(),
        error ? undefined : { variant: 'workflow' },
        { params, body: {} },
        error,
      )
      const checklist = draft.callAgentChecklist.get.queryKey({
        input: { params: { app_id: 'app-1' } },
      })
      const references = draft.nodes.byNodeId.agentComposer.callAgents.references.get.queryKey({
        input: { params },
      })
      const expected = refreshReferences ? [checklist, references] : [checklist]
      expect(invalidateQueries.mock.calls.map(([filters]) => filters)).toEqual(
        expected.map((queryKey) => ({ queryKey, exact: true })),
      )
    },
  )

  it('waits for the refreshed triggers, app detail, and custom config', async () => {
    const { consoleQuery, invalidatedKeys, success } = await setup()
    const params = { app_id: 'app-1' }

    await expect(
      success(consoleQuery.apps.byAppId.triggerEnable.post.mutationOptions(), {}, { params }),
    ).resolves.toBeDefined()
    await expect(
      success(consoleQuery.apps.byAppId.modelConfig.post.mutationOptions(), {}, { params }),
    ).resolves.toBeDefined()
    await expect(
      success(consoleQuery.workspaces.customConfig.post.mutationOptions(), {}, { body: {} }),
    ).resolves.toBeDefined()

    expect(invalidatedKeys()).toEqual([
      consoleQuery.apps.byAppId.triggers.get.queryKey({ input: { params } }),
      consoleQuery.apps.byAppId.get.queryKey({ input: { params } }),
      consoleQuery.workspaces.customConfig.get.key(),
    ])
  })

  it('writes a rotated MCP server code and refreshes that server exactly', async () => {
    const { client, consoleQuery, invalidateQueries, success } = await setup()
    const params = { app_id: 'app-1' }
    const queryKey = consoleQuery.apps.byAppId.server.get.queryKey({ input: { params } })
    client.setQueryData(queryKey, { id: 'server-1', server_code: 'old', status: 'active' } as never)

    await success(
      consoleQuery.apps.byAppId.server.refresh.post.mutationOptions(),
      { id: 'server-1', server_code: 'new' },
      { params },
    )

    expect(client.getQueryData(queryKey)).toEqual({
      id: 'server-1',
      server_code: 'new',
      status: 'active',
    })
    expect(invalidateQueries).toHaveBeenCalledWith({ queryKey, exact: true })
  })

  it('refreshes the published workflow after a version is renamed', async () => {
    const { consoleQuery, invalidatedKeys, success } = await setup()
    const params = { app_id: 'app-1', workflow_id: 'workflow-1' }

    await success(
      consoleQuery.apps.byAppId.workflows.byWorkflowId.patch.mutationOptions(),
      { id: 'workflow-1' },
      { params, body: {} },
    )

    expect(invalidatedKeys()).toContainEqual(
      consoleQuery.apps.byAppId.workflows.publish.get.queryKey({
        input: { params: { app_id: 'app-1' } },
      }),
    )
  })

  it('writes an environment site and refreshes its subjects after an access mode change', async () => {
    const { client, consoleQuery, invalidatedKeys, success } = await setup()
    const accessService = consoleQuery.enterprise.appDeploy.accessService
    const input = { params: { app_id: 'app-1', environment_id: 'env-1' } }
    const site = { access_mode: 'public', code: 'site-code' }

    await success(accessService.updateEnvironmentWebAppAccessMode.mutationOptions(), site, {
      ...input,
      body: { access_mode: 'public' },
    })

    expect(client.getQueryData(accessService.getEnvironmentSite.queryKey({ input }))).toEqual(site)
    expect(invalidatedKeys()).toEqual([
      accessService.getEnvironmentWebAppSubjects.queryKey({ input }),
    ])

    const resetSite = { ...site, code: 'new-code' }
    await success(accessService.resetEnvironmentSiteAccessToken.mutationOptions(), resetSite, input)
    expect(client.getQueryData(accessService.getEnvironmentSite.queryKey({ input }))).toEqual(
      resetSite,
    )
  })

  it('writes the onboarding tour state a patch returns', async () => {
    const { client, consoleQuery, success } = await setup()
    const state = { completed_task_ids: ['task-1'] }

    await success(consoleQuery.onboarding.stepByStepTour.state.patch.mutationOptions(), state, {
      body: {},
    })

    expect(
      client.getQueryData(consoleQuery.onboarding.stepByStepTour.state.get.queryKey()),
    ).toEqual(state)
  })
})

describe('snippet mutation policies', () => {
  it('marks the snippet published and reloads its version list from the first page', async () => {
    const { client, consoleQuery, resetQueries, success } = await setup()
    const params = { snippet_id: 'snippet-1' }
    const detailKey = consoleQuery.workspaces.current.customizedSnippets.bySnippetId.get.queryKey({
      input: { params },
    })
    client.setQueryData(detailKey, { id: 'snippet-1', is_published: false } as never)

    await success(
      consoleQuery.snippets.bySnippetId.workflows.publish.post.mutationOptions(),
      { created_at: 1 },
      { params, body: {} },
    )

    expect(client.getQueryData(detailKey)).toEqual({ id: 'snippet-1', is_published: true })
    expect(resetQueries).toHaveBeenCalledWith({
      queryKey: consoleQuery.snippets.bySnippetId.workflows.get.key({
        type: 'infinite',
        input: { params },
      }),
    })
  })
})

describe('agent mutation policies', () => {
  it('waits for the published agent detail', async () => {
    const { consoleQuery, invalidatedKeys, success } = await setup()
    const input = { params: { agent_id: 'agent-1' } }

    await expect(
      success(
        consoleQuery.agent.byAgentId.publish.post.mutationOptions(),
        { active_config_snapshot_id: 'snapshot-2' },
        { ...input, body: {} },
      ),
    ).resolves.toBeDefined()

    expect(invalidatedKeys()).toContainEqual(consoleQuery.agent.byAgentId.get.queryKey({ input }))
    // Versions and API access are in the agent domain and refresh through the fallback.
    expect(invalidatedKeys()).not.toContainEqual(
      consoleQuery.agent.byAgentId.versions.get.key({ input }),
    )
    expect(invalidatedKeys()).not.toContainEqual(
      consoleQuery.agent.byAgentId.apiAccess.get.queryKey({ input }),
    )
  })

  it('waits for the restored agent detail and composer', async () => {
    const { consoleQuery, invalidatedKeys, success } = await setup()
    const input = { params: { agent_id: 'agent-1' } }

    await success(
      consoleQuery.agent.byAgentId.versions.byVersionId.restore.post.mutationOptions(),
      {},
      { params: { agent_id: 'agent-1', version_id: 'version-1' } },
    )

    expect(invalidatedKeys()).toHaveLength(2)
    expect(invalidatedKeys()).toEqual(
      expect.arrayContaining([
        consoleQuery.agent.byAgentId.get.queryKey({ input }),
        consoleQuery.agent.byAgentId.composer.get.queryKey({ input }),
      ]),
    )
  })

  it('writes the saved or checked-out build draft and refreshes the agent after applying it', async () => {
    const { client, consoleQuery, invalidatedKeys, success } = await setup()
    const input = { params: { agent_id: 'agent-1' } }
    const buildDraftKey = consoleQuery.agent.byAgentId.buildDraft.get.queryKey({ input })
    const buildDraft = consoleQuery.agent.byAgentId.buildDraft

    await success(buildDraft.put.mutationOptions(), { id: 'saved' }, { ...input, body: {} })
    expect(client.getQueryData(buildDraftKey)).toEqual({ id: 'saved' })
    await success(buildDraft.checkout.post.mutationOptions(), { id: 'checked-out' }, input)
    expect(client.getQueryData(buildDraftKey)).toEqual({ id: 'checked-out' })

    await success(buildDraft.apply.post.mutationOptions(), {}, input)
    expect(invalidatedKeys()).toEqual([
      consoleQuery.agent.byAgentId.get.queryKey({ input }),
      consoleQuery.agent.get.key(),
    ])
  })

  it('writes the refreshed debug conversation and API access into the agent detail', async () => {
    const { client, consoleQuery, success } = await setup()
    const input = { params: { agent_id: 'agent-1' } }
    const detailKey = consoleQuery.agent.byAgentId.get.queryKey({ input })
    client.setQueryData(detailKey, { id: 'agent-1', enable_api: false } as never)

    await success(
      consoleQuery.agent.byAgentId.debugConversation.refresh.post.mutationOptions(),
      { debug_conversation_id: 'conversation-1' },
      input,
    )
    await success(
      consoleQuery.agent.byAgentId.apiEnable.post.mutationOptions(),
      { enabled: true },
      { ...input, body: { enable_api: true } },
    )

    expect(client.getQueryData(detailKey)).toEqual({
      id: 'agent-1',
      enable_api: true,
      debug_conversation_id: 'conversation-1',
      debug_conversation_has_messages: false,
      debug_conversation_message_count: 0,
    })
    expect(
      client.getQueryData(consoleQuery.agent.byAgentId.apiAccess.get.queryKey({ input })),
    ).toEqual({ enabled: true })
  })
})

// Keys a policy awaits: its promise settles only once every refresh it started has landed.
const expectAwaitedRefresh = async (
  invalidateQueries: ReturnType<typeof vi.spyOn>,
  run: () => unknown,
) => {
  const pending: Array<() => void> = []
  invalidateQueries.mockImplementation(() => new Promise<void>((resolve) => pending.push(resolve)))
  let finished = false
  const result = Promise.resolve(run()).then(() => {
    finished = true
  })
  await new Promise((resolve) => setTimeout(resolve, 0))
  expect(pending.length).toBeGreaterThan(0)
  expect(finished).toBe(false)
  pending.forEach((resolve) => resolve())
  await result
  expect(finished).toBe(true)
}

describe('rating policies', () => {
  it('waits for the completion conversations after rating an app message', async () => {
    const { consoleQuery, invalidateQueries, invalidatedKeys, success } = await setup()
    const options = consoleQuery.apps.byAppId.feedbacks.post.mutationOptions()

    await expectAwaitedRefresh(invalidateQueries, () =>
      success(options, {}, { params: { app_id: 'app-1' }, body: { message_id: 'message-1' } }),
    )

    expect(invalidatedKeys()).toEqual([
      consoleQuery.apps.byAppId.completionConversations.byConversationId.get.key({
        input: { params: { app_id: 'app-1' } },
      }),
    ])
  })

  it("waits for the agent's logs and log messages after rating an agent message", async () => {
    const { consoleQuery, invalidateQueries, invalidatedKeys, success } = await setup()
    const options = consoleQuery.agent.byAgentId.feedbacks.post.mutationOptions()
    const input = { params: { agent_id: 'agent-1' } }

    await expectAwaitedRefresh(invalidateQueries, () =>
      success(options, {}, { ...input, body: { message_id: 'message-1' } }),
    )

    expect(invalidatedKeys()).toEqual([
      consoleQuery.agent.byAgentId.logs.get.key({ input }),
      consoleQuery.agent.byAgentId.logs.byConversationId.messages.get.key({ input }),
    ])
  })
})

describe('app site policies and the agents backed by the app', () => {
  const agentKey = (consoleQuery: Awaited<ReturnType<typeof setup>>['consoleQuery'], id: string) =>
    consoleQuery.agent.byAgentId.get.queryKey({ input: { params: { agent_id: id } } })
  const seedAgents = ({ client, consoleQuery }: Awaited<ReturnType<typeof setup>>) => {
    const site = { code: 'old-code', access_token: 'old-code', title: 'Site' }
    const backed = { id: 'agent-1', app_id: 'app-1', enable_site: false, site }
    const other = { id: 'agent-2', app_id: 'app-2', enable_site: false, site }
    client.setQueryData(agentKey(consoleQuery, 'agent-1'), backed as never)
    client.setQueryData(agentKey(consoleQuery, 'agent-2'), other as never)
    return { backed, other }
  }

  it('writes the site switch into every agent of the app and leaves other agents untouched', async () => {
    const harness = await setup()
    const { client, consoleQuery, settled } = harness
    const { backed, other } = seedAgents(harness)

    await settled(
      consoleQuery.apps.byAppId.siteEnable.post.mutationOptions(),
      { enable_site: true, updated_at: 2, updated_by: 'user-1' },
      { params: { app_id: 'app-1' }, body: { enable_site: true } },
    )

    expect(client.getQueryData(agentKey(consoleQuery, 'agent-1'))).toEqual({
      ...backed,
      enable_site: true,
      updated_at: 2,
      updated_by: 'user-1',
    })
    expect(client.getQueryData(agentKey(consoleQuery, 'agent-2'))).toBe(other)
  })

  it('writes a reset site code into every agent of the app and leaves other agents untouched', async () => {
    const harness = await setup()
    const { client, consoleQuery, settled } = harness
    const { backed, other } = seedAgents(harness)

    await settled(
      consoleQuery.apps.byAppId.site.accessTokenReset.post.mutationOptions(),
      { code: 'new-code' },
      { params: { app_id: 'app-1' } },
    )

    expect(client.getQueryData(agentKey(consoleQuery, 'agent-1'))).toEqual({
      ...backed,
      site: { ...backed.site, code: 'new-code', access_token: 'new-code' },
    })
    expect(client.getQueryData(agentKey(consoleQuery, 'agent-2'))).toBe(other)
  })
})

describe('web app access policy', () => {
  it('waits for the app detail, the access data, the access check and the agent detail', async () => {
    const { consoleQuery, invalidateQueries, invalidatedKeys, success } = await setup()

    await expectAwaitedRefresh(invalidateQueries, () =>
      success(
        consoleQuery.apps.byAppId.webappAccess.put.mutationOptions(),
        { result: 'success' },
        { params: { app_id: 'app-1' }, body: { access_mode: 'private' } },
      ),
    )

    expect(invalidatedKeys()).toEqual([
      consoleQuery.enterprise.webAppAuth.getWebAppAccessMode.key(),
      consoleQuery.apps.byAppId.webappAccess.subjects.get.key(),
      consoleQuery.enterprise.webAppAuth.isUserAllowedToAccessWebApp.key(),
      consoleQuery.apps.byAppId.get.key(),
      consoleQuery.agent.byAgentId.get.key(),
    ])
  })
})

describe('skill publish policy', () => {
  it('writes the published version into the cached detail and waits for that detail', async () => {
    const { client, consoleQuery, invalidateQueries, invalidatedKeys, success } = await setup()
    const skills = consoleQuery.workspaces.current.skills
    const params = { skill_id: 'skill-1' }
    const detailKey = skills.bySkillId.get.queryKey({ input: { params } })
    const detail = { id: 'skill-1', display_name: 'Skill', latest_published_version_number: 1 }
    client.setQueryData(detailKey, detail as never)

    await expectAwaitedRefresh(invalidateQueries, () =>
      success(
        skills.bySkillId.publish.post.mutationOptions(),
        { id: 'version-2', created_at: 20, version_number: 2 },
        { params, body: {} },
      ),
    )

    expect(client.getQueryData(detailKey)).toEqual({
      ...detail,
      latest_published_at: 20,
      latest_published_version_id: 'version-2',
      latest_published_version_number: 2,
    })
    expect(invalidatedKeys()[0]).toEqual(detailKey)
  })
})

describe('MCP provider policies', () => {
  const mcpListKeys = (consoleQuery: Awaited<ReturnType<typeof setup>>['consoleQuery']) => [
    consoleQuery.workspaces.current.toolProviders.get.key(),
    consoleQuery.workspaces.current.tools.mcp.get.key(),
  ]

  it('waits for the MCP catalogs after creating a provider', async () => {
    const { consoleQuery, invalidateQueries, invalidatedKeys, success } = await setup()

    await expectAwaitedRefresh(invalidateQueries, () =>
      success(
        consoleQuery.workspaces.current.toolProvider.mcp.post.mutationOptions(),
        { id: 'provider-1' },
        { body: {} },
      ),
    )

    expect(invalidatedKeys()).toEqual(mcpListKeys(consoleQuery))
  })

  it.each(['put', 'delete'] as const)(
    'waits for the MCP catalogs after a successful %s',
    async (method) => {
      const { consoleQuery, invalidateQueries, invalidatedKeys, success } = await setup()

      await expectAwaitedRefresh(invalidateQueries, () =>
        success(
          consoleQuery.workspaces.current.toolProvider.mcp[method].mutationOptions(),
          { result: 'success' },
          { body: { provider_id: 'provider-1' } },
        ),
      )

      expect(invalidatedKeys()).toEqual(mcpListKeys(consoleQuery))
    },
  )

  it.each(['put', 'delete'] as const)(
    'refreshes nothing after a %s the server refused',
    async (method) => {
      const { consoleQuery, invalidatedKeys, success } = await setup()

      await success(
        consoleQuery.workspaces.current.toolProvider.mcp[method].mutationOptions(),
        { result: 'error' },
        { body: { provider_id: 'provider-1' } },
      )

      expect(invalidatedKeys()).toEqual([])
    },
  )
})

describe('policy writes and reads started before them', () => {
  type ConsoleQuery = Awaited<ReturnType<typeof setup>>['consoleQuery']
  type Case = {
    name: string
    options: (query: ConsoleQuery) => { onSuccess?: unknown }
    key: (query: ConsoleQuery) => QueryKey
    cached: unknown
    data: unknown
    variables: unknown
    written: unknown
    // Another cache entry the policy reads before it writes.
    seed?: (query: ConsoleQuery) => [QueryKey, unknown]
  }
  const appParams = { app_id: 'app-1' }
  const workflow = { id: 'workflow-1', marked_name: 'v1' }
  const renamed = { id: 'workflow-1', marked_name: 'v2' }
  const node = { snippet_id: 'snippet-1', node_id: 'node-1' }
  const site = { params: { app_id: 'app-1', environment_id: 'env-1' } }
  const cases: Case[] = [
    {
      name: 'an app save writes its detail',
      options: (query) => query.apps.byAppId.put.mutationOptions(),
      key: (query) => query.apps.byAppId.get.queryKey({ input: { params: appParams } }),
      cached: { id: 'app-1', name: 'Old' },
      data: { id: 'app-1', name: 'New' },
      variables: { params: appParams, body: { name: 'New' } },
      written: { id: 'app-1', name: 'New' },
    },
    {
      // The deployment detail is the one cache the rename writes but does not refresh.
      name: 'a workflow version rename writes the deployed version',
      options: (query) => query.apps.byAppId.workflows.byWorkflowId.patch.mutationOptions(),
      key: (query) =>
        query.enterprise.appDeploy.deploymentService.getEnvironmentDeployment.queryKey({
          input: { params: { ...appParams, environment_id: 'env-1' } },
        }),
      cached: { environment_deployment: { deployment: { current_version: workflow } } },
      data: renamed,
      variables: { params: { ...appParams, workflow_id: 'workflow-1' }, body: {} },
      written: { environment_deployment: { deployment: { current_version: renamed } } },
    },
    {
      // The autosave opts out of the fallback, so only its own cancel protects its write.
      name: 'an agent composer autosave writes the composer',
      options: (query) => query.agent.byAgentId.composer.put.mutationOptions(),
      key: (query) =>
        query.agent.byAgentId.composer.get.queryKey({ input: { params: { agent_id: 'a-1' } } }),
      cached: { draft: 'before', agent_soul: {} },
      data: { draft: 'autosaved', agent_soul: {} },
      variables: { params: { agent_id: 'a-1' }, body: { save_strategy: 'draft' } },
      written: { draft: 'autosaved', agent_soul: {} },
    },
    {
      // The shared helper cancels the list read before adding the created key.
      name: 'an API key create adds the key to its list',
      options: (query) => query.apps.byResourceId.apiKeys.post.mutationOptions(),
      key: (query) =>
        query.apps.byResourceId.apiKeys.get.queryKey({ input: { params: { resource_id: 'r-1' } } }),
      cached: { data: [{ id: 'old' }] },
      data: { id: 'new' },
      variables: { params: { resource_id: 'r-1' } },
      written: { data: [{ id: 'old' }, { id: 'new' }] },
    },
    {
      name: 'an agent save writes its detail',
      options: (query) => query.agent.byAgentId.put.mutationOptions(),
      key: (query) =>
        query.agent.byAgentId.get.queryKey({ input: { params: { agent_id: 'a-1' } } }),
      cached: { id: 'a-1', name: 'Old' },
      data: { id: 'a-1', name: 'New' },
      variables: { params: { agent_id: 'a-1' }, body: {} },
      written: { id: 'a-1', name: 'New' },
    },
    {
      // The skill lists are written from the saved skill but refresh only through the fallback.
      name: 'a skill rename writes the skill lists',
      options: (query) => query.workspaces.current.skills.bySkillId.patch.mutationOptions(),
      key: (query) =>
        query.workspaces.current.skills.get.queryKey({
          input: { query: { page: 1, limit: 10, keyword: 'Old' } },
        }),
      seed: (query) => [
        query.workspaces.current.skills.bySkillId.get.queryKey({
          input: { params: { skill_id: 'skill-1' } },
        }),
        { id: 'skill-1', name: 'Old' },
      ],
      cached: { data: [{ id: 'skill-1', name: 'Old' }] },
      data: { id: 'skill-1', name: 'New' },
      variables: { params: { skill_id: 'skill-1' }, body: { name: 'New' } },
      written: { data: [expect.objectContaining({ id: 'skill-1', name: 'New' })] },
    },
    {
      name: 'a snippet agent composer save writes the composer',
      options: (query) =>
        query.snippets.bySnippetId.workflows.draft.nodes.byNodeId.agentComposer.put.mutationOptions(),
      key: (query) =>
        query.snippets.bySnippetId.workflows.draft.nodes.byNodeId.agentComposer.get.queryKey({
          input: { params: node },
        }),
      cached: { draft: 'old' },
      data: { draft: 'new' },
      variables: { params: node, body: {} },
      written: { draft: 'new' },
    },
    {
      name: 'an environment site token reset writes the site',
      options: (query) =>
        query.enterprise.appDeploy.accessService.resetEnvironmentSiteAccessToken.mutationOptions(),
      key: (query) =>
        query.enterprise.appDeploy.accessService.getEnvironmentSite.queryKey({ input: site }),
      cached: { access_token: 'old' },
      data: { access_token: 'new' },
      variables: site,
      written: { access_token: 'new' },
    },
  ]

  it.each(cases)('keeps what $name over a read started before it', async (testCase) => {
    const { client, consoleQuery, success } = await setup()
    const queryKey = testCase.key(consoleQuery)
    if (testCase.seed) client.setQueryData(...testCase.seed(consoleQuery))
    client.setQueryData(queryKey, testCase.cached)
    const staleRead = createDeferred<unknown>()
    const pendingRead = client
      .query({ queryKey, queryFn: () => staleRead.promise, staleTime: 0 })
      .catch(() => undefined)

    await success(testCase.options(consoleQuery), testCase.data, testCase.variables)
    staleRead.resolve(testCase.cached)
    await pendingRead

    expect(client.getQueryData(queryKey)).toEqual(testCase.written)
  })
})

describe('app star optimistic policies', () => {
  const createPage = <T extends { id: string; name: string; is_starred: boolean }>(items: T[]) => ({
    data: items,
    page: 1,
    limit: 30,
    total: items.length,
    has_more: false,
  })

  it('optimistically updates app lists and starred list on star and invalidates latest success', async () => {
    const { client, consoleQuery, invalidatedKeys, mutate, success } = await setup()
    const targetApp = { id: 'app-1', name: 'App One', is_starred: false }
    const otherApp = { id: 'app-2', name: 'App Two', is_starred: false }
    const appsKey = consoleQuery.apps.get.queryKey({ input: {} })
    const infiniteKey = consoleQuery.apps.get.infiniteKey({
      input: () => ({}),
      initialPageParam: 1,
    })
    const starredKey = consoleQuery.apps.starred.get.queryKey({ input: {} })

    client.setQueryData(appsKey, createPage([targetApp, otherApp]) as never)
    client.setQueryData(infiniteKey, {
      pages: [createPage([targetApp, otherApp])],
      pageParams: [1],
    } as never)
    client.setQueryData(starredKey, createPage([]) as never)

    const cancelQueries = vi.spyOn(client, 'cancelQueries')
    const staleRead = createDeferred<unknown>()
    const pendingRead = client
      .query({ queryKey: appsKey, queryFn: () => staleRead.promise, staleTime: 0 })
      .catch(() => undefined)

    const options = consoleQuery.apps.byAppId.star.post.mutationOptions()
    const variables = { params: { app_id: 'app-1' } }
    const snapshot = await mutate(options, variables)
    staleRead.resolve(createPage([targetApp, otherApp]))
    await pendingRead

    expect(cancelQueries).toHaveBeenCalled()
    expect(client.getQueryData(appsKey)).toMatchObject({
      data: [
        { id: 'app-1', is_starred: true },
        { id: 'app-2', is_starred: false },
      ],
    })
    expect(client.getQueryData(infiniteKey)).toMatchObject({
      pages: [
        {
          data: [
            { id: 'app-1', is_starred: true },
            { id: 'app-2', is_starred: false },
          ],
        },
      ],
    })
    expect(client.getQueryData(starredKey)).toMatchObject({
      data: [{ id: 'app-1', is_starred: true }],
      total: 1,
    })

    await success(options, { result: 'success' }, variables, snapshot)
    expect(invalidatedKeys()).toEqual([
      consoleQuery.apps.get.key(),
      consoleQuery.apps.starred.get.key(),
    ])
  })

  it('restores starred position and unstar flags cleanly on unstar failure', async () => {
    const { client, consoleQuery, fail, mutate } = await setup()
    const first = { id: 'app-1', name: 'App One', is_starred: true }
    const second = { id: 'app-2', name: 'App Two', is_starred: true }
    const appsKey = consoleQuery.apps.get.queryKey({ input: {} })
    const infiniteKey = consoleQuery.apps.get.infiniteKey({
      input: () => ({}),
      initialPageParam: 1,
    })
    const starredKey = consoleQuery.apps.starred.get.queryKey({ input: {} })

    client.setQueryData(appsKey, createPage([first, second]) as never)
    client.setQueryData(infiniteKey, {
      pages: [createPage([first, second])],
      pageParams: [1],
    } as never)
    client.setQueryData(starredKey, createPage([first, second]) as never)

    const options = consoleQuery.apps.byAppId.star.delete.mutationOptions()
    const variables = { params: { app_id: 'app-1' } }
    const snapshot = await mutate(options, variables)

    expect(client.getQueryData(starredKey)).toMatchObject({
      data: [{ id: 'app-2', is_starred: true }],
      total: 1,
    })

    await fail(options, new Error('Network error'), variables, snapshot)

    expect(client.getQueryData(appsKey)).toMatchObject({
      data: [
        { id: 'app-1', is_starred: true },
        { id: 'app-2', is_starred: true },
      ],
    })
    expect(client.getQueryData(infiniteKey)).toMatchObject({
      pages: [
        {
          data: [
            { id: 'app-1', is_starred: true },
            { id: 'app-2', is_starred: true },
          ],
        },
      ],
    })
    expect(client.getQueryData(starredKey)).toMatchObject({
      data: [
        { id: 'app-1', is_starred: true },
        { id: 'app-2', is_starred: true },
      ],
      total: 2,
    })
  })

  it('prevents a superseded star failure or success from overwriting a newer unstar', async () => {
    const { client, consoleQuery, fail, invalidatedKeys, mutate, success } = await setup()
    const app = { id: 'app-1', name: 'App One', is_starred: false }
    const appsKey = consoleQuery.apps.get.queryKey({ input: {} })
    const starredKey = consoleQuery.apps.starred.get.queryKey({ input: {} })
    client.setQueryData(appsKey, createPage([app]) as never)
    client.setQueryData(starredKey, createPage([]) as never)

    const starOptions = consoleQuery.apps.byAppId.star.post.mutationOptions()
    const unstarOptions = consoleQuery.apps.byAppId.star.delete.mutationOptions()
    const variables = { params: { app_id: 'app-1' } }

    const starSnapshot = await mutate(starOptions, variables)
    const unstarSnapshot = await mutate(unstarOptions, variables)

    // Superseded star failure/success must not revert or invalidate newer unstar state
    await fail(starOptions, new Error('Late failure'), variables, starSnapshot)
    await success(starOptions, { result: 'success' }, variables, starSnapshot)
    expect(invalidatedKeys()).toEqual([])
    expect(client.getQueryData(appsKey)).toMatchObject({
      data: [{ id: 'app-1', is_starred: false }],
    })
    expect(client.getQueryData(starredKey)).toMatchObject({ data: [], total: 0 })

    await success(unstarOptions, { result: 'success' }, variables, unstarSnapshot)
    expect(invalidatedKeys()).toEqual([
      consoleQuery.apps.get.key(),
      consoleQuery.apps.starred.get.key(),
    ])
  })

  it('does not cancel newly created filtered catalog queries during star rollback', async () => {
    const { client, consoleQuery, fail, mutate } = await setup()
    const app = { id: 'app-1', name: 'Workflow', mode: 'workflow', is_starred: false }
    const unfilteredAppsKey = consoleQuery.apps.get.infiniteKey({
      input: (pageParam) => ({ query: { page: Number(pageParam) } }),
      initialPageParam: 1,
    })
    const unfilteredStarredKey = consoleQuery.apps.starred.get.queryKey({ input: {} })
    client.setQueryData(unfilteredAppsKey, {
      pages: [createPage([app])],
      pageParams: [1],
    } as never)
    client.setQueryData(unfilteredStarredKey, createPage([]) as never)

    const starOptions = consoleQuery.apps.byAppId.star.post.mutationOptions()
    const variables = { params: { app_id: 'app-1' } }
    const snapshot = await mutate(starOptions, variables)

    // User changes search/filter after star started, creating new catalog queries.
    const filteredAppsKey = consoleQuery.apps.get.infiniteKey({
      input: (pageParam) => ({ query: { page: Number(pageParam), name: 'workflow' } }),
      initialPageParam: 1,
    })
    const filteredStarredKey = consoleQuery.apps.starred.get.queryKey({
      input: { query: { mode: 'advanced-chat', published: true } },
    })
    const filteredAppsDeferred = createDeferred<unknown>()
    const filteredStarredDeferred = createDeferred<unknown>()
    const filteredAppsRead = client.infiniteQuery({
      queryKey: filteredAppsKey,
      queryFn: () => filteredAppsDeferred.promise,
      getNextPageParam: () => undefined,
      initialPageParam: 1,
    })
    const filteredStarredRead = client.query({
      queryKey: filteredStarredKey,
      queryFn: () => filteredStarredDeferred.promise,
    })

    const cancelQueries = vi.spyOn(client, 'cancelQueries')
    await fail(starOptions, new Error('Star failed'), variables, snapshot)

    expect(cancelQueries).not.toHaveBeenCalledWith(
      expect.objectContaining({ queryKey: consoleQuery.apps.get.key({ type: 'infinite' }) }),
    )
    expect(cancelQueries).not.toHaveBeenCalledWith(
      expect.objectContaining({ queryKey: consoleQuery.apps.starred.get.key({ type: 'query' }) }),
    )
    expect(client.getQueryData(unfilteredStarredKey)).toMatchObject({ data: [], total: 0 })

    const filteredAppsPage = createPage([{ id: 'app-2', name: 'Workflow App', is_starred: false }])
    const filteredStarredPage = createPage([])
    filteredAppsDeferred.resolve(filteredAppsPage)
    filteredStarredDeferred.resolve(filteredStarredPage)

    await expect(filteredAppsRead).resolves.toMatchObject({ pages: [filteredAppsPage] })
    await expect(filteredStarredRead).resolves.toEqual(filteredStarredPage)
  })

  async function setupOverlappingUnstarThenStar() {
    const { client, consoleQuery, fail, invalidatedKeys, mutate } = await setup()
    const first = { id: 'app-1', name: 'App One', is_starred: true }
    const second = { id: 'app-2', name: 'App Two', is_starred: true }
    const appsKey = consoleQuery.apps.get.queryKey({ input: {} })
    const infiniteKey = consoleQuery.apps.get.infiniteKey({
      input: () => ({}),
      initialPageParam: 1,
    })
    const starredKey = consoleQuery.apps.starred.get.queryKey({ input: {} })

    client.setQueryData(appsKey, createPage([first, second]) as never)
    client.setQueryData(infiniteKey, {
      pages: [createPage([first, second])],
      pageParams: [1],
    } as never)
    client.setQueryData(starredKey, createPage([first, second]) as never)

    const unstarOptions = consoleQuery.apps.byAppId.star.delete.mutationOptions()
    const starOptions = consoleQuery.apps.byAppId.star.post.mutationOptions()
    const variables = { params: { app_id: 'app-1' } }

    const unstarSnapshot = await mutate(unstarOptions, variables)
    expect(client.getQueryData(starredKey)).toMatchObject({
      data: [{ id: 'app-2', is_starred: true }],
      total: 1,
    })

    const starSnapshot = await mutate(starOptions, variables)
    expect(client.getQueryData(appsKey)).toMatchObject({
      data: [
        { id: 'app-1', is_starred: true },
        { id: 'app-2', is_starred: true },
      ],
    })
    expect(client.getQueryData(starredKey)).toMatchObject({
      data: [
        { id: 'app-1', is_starred: true },
        { id: 'app-2', is_starred: true },
      ],
      total: 2,
    })

    function expectRestoredStarredState() {
      expect(invalidatedKeys()).toEqual([])
      expect(client.getQueryData(appsKey)).toMatchObject({
        data: [
          { id: 'app-1', is_starred: true },
          { id: 'app-2', is_starred: true },
        ],
      })
      expect(client.getQueryData(infiniteKey)).toMatchObject({
        pages: [
          {
            data: [
              { id: 'app-1', is_starred: true },
              { id: 'app-2', is_starred: true },
            ],
          },
        ],
      })
      expect(client.getQueryData(starredKey)).toMatchObject({
        data: [
          { id: 'app-1', is_starred: true },
          { id: 'app-2', is_starred: true },
        ],
        total: 2,
      })
    }

    return {
      client,
      fail,
      appsKey,
      starredKey,
      unstarOptions,
      starOptions,
      variables,
      unstarSnapshot,
      starSnapshot,
      expectRestoredStarredState,
    }
  }

  it('restores committed starred state when overlapping unstar and star both fail (unstar-first)', async () => {
    const {
      client,
      fail,
      starredKey,
      unstarOptions,
      starOptions,
      variables,
      unstarSnapshot,
      starSnapshot,
      expectRestoredStarredState,
    } = await setupOverlappingUnstarThenStar()

    await fail(unstarOptions, new Error('Unstar failed'), variables, unstarSnapshot)
    expect(client.getQueryData(starredKey)).toMatchObject({
      data: [
        { id: 'app-1', is_starred: true },
        { id: 'app-2', is_starred: true },
      ],
      total: 2,
    })
    await fail(starOptions, new Error('Star failed'), variables, starSnapshot)

    expectRestoredStarredState()
  })

  it('restores committed starred state when overlapping unstar and star both fail (star-first)', async () => {
    const {
      client,
      fail,
      appsKey,
      starredKey,
      unstarOptions,
      starOptions,
      variables,
      unstarSnapshot,
      starSnapshot,
      expectRestoredStarredState,
    } = await setupOverlappingUnstarThenStar()

    await fail(starOptions, new Error('Star failed'), variables, starSnapshot)
    expect(client.getQueryData(appsKey)).toMatchObject({
      data: [
        { id: 'app-1', is_starred: false },
        { id: 'app-2', is_starred: true },
      ],
    })
    expect(client.getQueryData(starredKey)).toMatchObject({
      data: [{ id: 'app-2', is_starred: true }],
      total: 1,
    })
    await fail(unstarOptions, new Error('Unstar failed'), variables, unstarSnapshot)

    expectRestoredStarredState()
  })

  it('defers shared list invalidation while another app star is still pending and flushes when it settles', async () => {
    const { client, consoleQuery, fail, invalidatedKeys, mutate, success } = await setup()
    const appA = { id: 'app-a', name: 'App A', is_starred: false }
    const appB = { id: 'app-b', name: 'App B', is_starred: false }
    const appsKey = consoleQuery.apps.get.queryKey({ input: {} })
    const starredKey = consoleQuery.apps.starred.get.queryKey({ input: {} })
    client.setQueryData(appsKey, createPage([appA, appB]) as never)
    client.setQueryData(starredKey, createPage([]) as never)

    const starOptions = consoleQuery.apps.byAppId.star.post.mutationOptions()
    const varsA = { params: { app_id: 'app-a' } }
    const varsB = { params: { app_id: 'app-b' } }

    const snapA = await mutate(starOptions, varsA)
    const snapB = await mutate(starOptions, varsB)

    // App A settles first while App B is still pending: shared-list invalidation must wait.
    await success(starOptions, { result: 'success' }, varsA, snapA)
    expect(invalidatedKeys()).toEqual([])
    expect(client.getQueryData(appsKey)).toMatchObject({
      data: [
        { id: 'app-a', is_starred: true },
        { id: 'app-b', is_starred: true },
      ],
    })

    // If App B then fails, App B rolls back, App A stays starred, and deferred invalidation flushes.
    await fail(starOptions, new Error('Star B failed'), varsB, snapB)
    expect(client.getQueryData(appsKey)).toMatchObject({
      data: [
        { id: 'app-a', is_starred: true },
        { id: 'app-b', is_starred: false },
      ],
    })
    expect(client.getQueryData(starredKey)).toMatchObject({
      data: [{ id: 'app-a', is_starred: true }],
      total: 1,
    })
    expect(invalidatedKeys()).toEqual([
      consoleQuery.apps.get.key(),
      consoleQuery.apps.starred.get.key(),
    ])
  })

  it('reconciles committed state when one overlapping star/unstar succeeds and the other fails', async () => {
    const { client, consoleQuery, fail, invalidatedKeys, mutate, success } = await setup()
    const app = { id: 'app-1', name: 'App One', is_starred: true }
    const appsKey = consoleQuery.apps.get.queryKey({ input: {} })
    const starredKey = consoleQuery.apps.starred.get.queryKey({ input: {} })
    client.setQueryData(appsKey, createPage([app]) as never)
    client.setQueryData(starredKey, createPage([app]) as never)

    const unstarOptions = consoleQuery.apps.byAppId.star.delete.mutationOptions()
    const starOptions = consoleQuery.apps.byAppId.star.post.mutationOptions()
    const variables = { params: { app_id: 'app-1' } }

    const unstarSnap = await mutate(unstarOptions, variables)
    const starSnap = await mutate(starOptions, variables)

    await success(unstarOptions, { result: 'success' }, variables, unstarSnap)
    expect(invalidatedKeys()).toEqual([])

    await fail(starOptions, new Error('Star failed'), variables, starSnap)
    expect(client.getQueryData(appsKey)).toMatchObject({
      data: [{ id: 'app-1', is_starred: false }],
    })
    expect(client.getQueryData(starredKey)).toMatchObject({
      data: [],
      total: 0,
    })
    expect(invalidatedKeys()).toEqual([
      consoleQuery.apps.get.key(),
      consoleQuery.apps.starred.get.key(),
    ])
  })

  async function setupUnstarringAThenB() {
    const { client, consoleQuery, fail, invalidatedKeys, mutate } = await setup()
    const appA = { id: 'app-a', name: 'App A', is_starred: true }
    const appB = { id: 'app-b', name: 'App B', is_starred: true }
    const appC = { id: 'app-c', name: 'App C', is_starred: true }
    const appsKey = consoleQuery.apps.get.queryKey({ input: {} })
    const infiniteKey = consoleQuery.apps.get.infiniteKey({
      input: () => ({}),
      initialPageParam: 1,
    })
    const starredKey = consoleQuery.apps.starred.get.queryKey({ input: {} })

    client.setQueryData(appsKey, createPage([appA, appB, appC]) as never)
    client.setQueryData(infiniteKey, {
      pages: [createPage([appA, appB, appC])],
      pageParams: [1],
    } as never)
    client.setQueryData(starredKey, createPage([appA, appB, appC]) as never)

    const unstarOptions = consoleQuery.apps.byAppId.star.delete.mutationOptions()
    const varsA = { params: { app_id: 'app-a' } }
    const varsB = { params: { app_id: 'app-b' } }

    const snapA = await mutate(unstarOptions, varsA)
    const snapB = await mutate(unstarOptions, varsB)
    expect(client.getQueryData(starredKey)).toMatchObject({
      data: [{ id: 'app-c', is_starred: true }],
      total: 1,
    })

    function expectOriginalOrderRestored() {
      expect(invalidatedKeys()).toEqual([])
      expect(client.getQueryData(starredKey)).toMatchObject({
        data: [
          { id: 'app-a', is_starred: true },
          { id: 'app-b', is_starred: true },
          { id: 'app-c', is_starred: true },
        ],
        total: 3,
      })
      expect(client.getQueryData(appsKey)).toMatchObject({
        data: [
          { id: 'app-a', is_starred: true },
          { id: 'app-b', is_starred: true },
          { id: 'app-c', is_starred: true },
        ],
      })
      expect(client.getQueryData(infiniteKey)).toMatchObject({
        pages: [
          {
            data: [
              { id: 'app-a', is_starred: true },
              { id: 'app-b', is_starred: true },
              { id: 'app-c', is_starred: true },
            ],
          },
        ],
      })
    }

    return {
      client,
      fail,
      starredKey,
      unstarOptions,
      varsA,
      varsB,
      snapA,
      snapB,
      expectOriginalOrderRestored,
    }
  }

  it('restores original starred order [A, B, C] when unstarring A then B both fail (first-fails-first)', async () => {
    const {
      client,
      fail,
      starredKey,
      unstarOptions,
      varsA,
      varsB,
      snapA,
      snapB,
      expectOriginalOrderRestored,
    } = await setupUnstarringAThenB()

    await fail(unstarOptions, new Error('Unstar A failed'), varsA, snapA)
    expect(client.getQueryData(starredKey)).toMatchObject({
      data: [
        { id: 'app-a', is_starred: true },
        { id: 'app-c', is_starred: true },
      ],
      total: 2,
    })
    await fail(unstarOptions, new Error('Unstar B failed'), varsB, snapB)

    expectOriginalOrderRestored()
  })

  it('restores original starred order [A, B, C] when unstarring A then B both fail (second-fails-first)', async () => {
    const {
      client,
      fail,
      starredKey,
      unstarOptions,
      varsA,
      varsB,
      snapA,
      snapB,
      expectOriginalOrderRestored,
    } = await setupUnstarringAThenB()

    await fail(unstarOptions, new Error('Unstar B failed'), varsB, snapB)
    expect(client.getQueryData(starredKey)).toMatchObject({
      data: [
        { id: 'app-b', is_starred: true },
        { id: 'app-c', is_starred: true },
      ],
      total: 2,
    })
    await fail(unstarOptions, new Error('Unstar A failed'), varsA, snapA)

    expectOriginalOrderRestored()
  })

  it('restores original starred order [A, B, C] when unstarring non-adjacent A then C both fail', async () => {
    const { client, consoleQuery, fail, invalidatedKeys, mutate } = await setup()
    const appA = { id: 'app-a', name: 'App A', is_starred: true }
    const appB = { id: 'app-b', name: 'App B', is_starred: true }
    const appC = { id: 'app-c', name: 'App C', is_starred: true }
    const starredKey = consoleQuery.apps.starred.get.queryKey({ input: {} })

    client.setQueryData(starredKey, createPage([appA, appB, appC]) as never)

    const unstarOptions = consoleQuery.apps.byAppId.star.delete.mutationOptions()
    const varsA = { params: { app_id: 'app-a' } }
    const varsC = { params: { app_id: 'app-c' } }

    const snapA = await mutate(unstarOptions, varsA)
    const snapC = await mutate(unstarOptions, varsC)
    expect(client.getQueryData(starredKey)).toMatchObject({
      data: [{ id: 'app-b', is_starred: true }],
      total: 1,
    })

    await fail(unstarOptions, new Error('Unstar A failed'), varsA, snapA)
    await fail(unstarOptions, new Error('Unstar C failed'), varsC, snapC)

    expect(invalidatedKeys()).toEqual([])
    expect(client.getQueryData(starredKey)).toMatchObject({
      data: [
        { id: 'app-a', is_starred: true },
        { id: 'app-b', is_starred: true },
        { id: 'app-c', is_starred: true },
      ],
      total: 3,
    })
  })

  it('restarts an interrupted populated app-list refresh after star/unstar mutations all fail', async () => {
    const { client, consoleQuery, fail, invalidatedKeys, mutate } = await setup()
    const appA = { id: 'app-a', name: 'App A', is_starred: false }
    const appB = { id: 'app-b', name: 'App B', is_starred: true }
    const remoteAdded = { id: 'app-remote', name: 'Remote App', is_starred: false }
    const appsKey = consoleQuery.apps.get.queryKey({ input: {} })
    const starredKey = consoleQuery.apps.starred.get.queryKey({ input: {} })

    client.setQueryData(appsKey, createPage([appA, appB]) as never)
    client.setQueryData(starredKey, createPage([appB]) as never)

    const interruptedRefresh = createDeferred<ReturnType<typeof createPage>>()
    const restartedPage = createPage([appA, appB, remoteAdded])
    const fetchApps = vi
      .fn()
      .mockReturnValueOnce(interruptedRefresh.promise)
      .mockResolvedValueOnce(restartedPage)

    const observer = new QueryObserver(client, {
      queryKey: appsKey,
      queryFn: fetchApps,
      staleTime: 0,
    })
    const unsubscribe = observer.subscribe(() => undefined)
    try {
      await vi.waitFor(() => expect(fetchApps).toHaveBeenCalledTimes(1))

      const starOptions = consoleQuery.apps.byAppId.star.post.mutationOptions()
      const unstarOptions = consoleQuery.apps.byAppId.star.delete.mutationOptions()
      const varsA = { params: { app_id: 'app-a' } }
      const varsB = { params: { app_id: 'app-b' } }

      // First toggle cancels the in-flight populated app-list refresh.
      const snapA = await mutate(starOptions, varsA)
      const snapB = await mutate(unstarOptions, varsB)
      interruptedRefresh.resolve(createPage([appA, appB]))

      // While a sibling mutation is still pending, the interrupted refresh must stay deferred.
      await fail(starOptions, new Error('Star A failed'), varsA, snapA)
      expect(invalidatedKeys()).toEqual([])
      expect(fetchApps).toHaveBeenCalledTimes(1)

      // Once the last pending mutation fails, roll back caches and restart the interrupted refresh.
      await fail(unstarOptions, new Error('Unstar B failed'), varsB, snapB)

      expect(invalidatedKeys()).toEqual([appsKey])
      await vi.waitFor(() => expect(fetchApps).toHaveBeenCalledTimes(2))
      await vi.waitFor(() => expect(client.getQueryData(appsKey)).toEqual(restartedPage))
      expect(client.getQueryData(starredKey)).toMatchObject({
        data: [{ id: 'app-b', is_starred: true }],
        total: 1,
      })
    } finally {
      unsubscribe()
      observer.destroy()
    }
  })

  it('preserves collaborator-updated app metadata when unstar fails and rolls back', async () => {
    const { client, consoleQuery, fail, mutate } = await setup()
    const originalApp = {
      id: 'app-1',
      name: 'Original App',
      description: 'Original desc',
      is_starred: true,
    }
    const secondApp = {
      id: 'app-2',
      name: 'Second App',
      description: 'Second desc',
      is_starred: true,
    }
    const appsKey = consoleQuery.apps.get.queryKey({ input: {} })
    const infiniteKey = consoleQuery.apps.get.infiniteKey({
      input: () => ({}),
      initialPageParam: 1,
    })
    const starredKey = consoleQuery.apps.starred.get.queryKey({ input: {} })

    client.setQueryData(appsKey, createPage([originalApp, secondApp]) as never)
    client.setQueryData(infiniteKey, {
      pages: [createPage([originalApp, secondApp])],
      pageParams: [1],
    } as never)
    client.setQueryData(starredKey, createPage([originalApp, secondApp]) as never)

    const unstarOptions = consoleQuery.apps.byAppId.star.delete.mutationOptions()
    const variables = { params: { app_id: 'app-1' } }

    // Case 1: starred-list refetch completes with collaborator metadata while unstar is pending.
    const firstSnapshot = await mutate(unstarOptions, variables)
    expect(client.getQueryData(starredKey)).toMatchObject({
      data: [{ id: 'app-2', is_starred: true }],
      total: 1,
    })

    const collaboratorV1 = {
      id: 'app-1',
      name: 'Collaborator V1',
      description: 'Updated by collaborator',
      is_starred: true,
    }
    const fetchStarred = vi.fn().mockResolvedValue(createPage([collaboratorV1, secondApp]))
    const starredObserver = new QueryObserver(client, {
      queryKey: starredKey,
      queryFn: fetchStarred,
      staleTime: 0,
    })
    const unsubscribeStarred = starredObserver.subscribe(() => undefined)
    try {
      await vi.waitFor(() => expect(fetchStarred).toHaveBeenCalledTimes(1))
      await vi.waitFor(() =>
        expect(client.getQueryData(starredKey)).toMatchObject({
          data: [collaboratorV1, secondApp],
          total: 2,
        }),
      )

      await fail(unstarOptions, new Error('Network error'), variables, firstSnapshot)

      expect(client.getQueryData(starredKey)).toMatchObject({
        data: [collaboratorV1, secondApp],
        total: 2,
      })
      expect(client.getQueryData(appsKey)).toMatchObject({
        data: [originalApp, secondApp],
      })
      expect(client.getQueryData(infiniteKey)).toMatchObject({
        pages: [createPage([originalApp, secondApp])],
      })
    } finally {
      unsubscribeStarred()
      starredObserver.destroy()
    }

    // Case 2: All Apps refetch completes while Starred did not refetch -> restore Starred from latest cached item.
    const secondSnapshot = await mutate(unstarOptions, variables)
    expect(client.getQueryData(starredKey)).toMatchObject({
      data: [{ id: 'app-2', is_starred: true }],
      total: 1,
    })

    const collaboratorV2 = {
      id: 'app-1',
      name: 'Collaborator V2',
      description: 'Updated in All Apps',
      is_starred: true,
    }
    const fetchApps = vi.fn().mockResolvedValue(createPage([collaboratorV2, secondApp]))
    const appsObserver = new QueryObserver(client, {
      queryKey: appsKey,
      queryFn: fetchApps,
      staleTime: 0,
    })
    const unsubscribeApps = appsObserver.subscribe(() => undefined)
    try {
      await vi.waitFor(() => expect(fetchApps).toHaveBeenCalledTimes(1))
      await vi.waitFor(() =>
        expect(client.getQueryData(appsKey)).toMatchObject({
          data: [collaboratorV2, secondApp],
        }),
      )

      await fail(unstarOptions, new Error('Network error'), variables, secondSnapshot)

      expect(client.getQueryData(starredKey)).toMatchObject({
        data: [collaboratorV2, secondApp],
        total: 2,
      })
      expect(client.getQueryData(appsKey)).toMatchObject({
        data: [collaboratorV2, secondApp],
      })
      // Infinite All Apps query keeps its existing item fields and patches only is_starred.
      expect(client.getQueryData(infiniteKey)).toMatchObject({
        pages: [createPage([originalApp, secondApp])],
      })
    } finally {
      unsubscribeApps()
      appsObserver.destroy()
    }
  })

  it.each([
    { order: 'last read', oldRevision: undefined, newRevision: undefined, oldReadAt: 1 },
    { order: 'app revision', oldRevision: 10, newRevision: 20, oldReadAt: 3 },
    { order: 'last read within one revision', oldRevision: 20, newRevision: 20, oldReadAt: 1 },
  ])(
    'uses the latest workflow snapshot by $order when adding apps to filtered favorites',
    async ({ oldRevision, newRevision, oldReadAt }) => {
      const { client, consoleQuery, mutate } = await setup()
      const apps = [
        {
          id: 'published',
          name: 'Published',
          mode: 'workflow',
          workflow: { id: 'snapshot', type: 'workflow' },
          updated_at: newRevision,
        },
        { id: 'draft', name: 'Draft', mode: 'advanced-chat' },
        { id: 'chat', name: 'Chatbot', mode: 'chat' },
      ] as const
      const starredKey = (published: boolean) =>
        consoleQuery.apps.starred.get.queryKey({ input: { query: { published } } })
      const oldDraftKey = consoleQuery.apps.get.infiniteKey({
        input: (page) => ({ query: { page: Number(page), published: false } }),
        initialPageParam: 1,
      })
      client.setQueryData(
        oldDraftKey,
        {
          pages: [
            createPage([
              {
                ...apps[0],
                workflow: null,
                updated_at: oldRevision,
                icon_url: null,
                is_starred: false,
              },
              {
                id: 'other',
                name: 'Other favorite',
                mode: 'workflow' as const,
                icon_url: null,
                is_starred: true,
              },
            ]),
          ],
          pageParams: [1],
        },
        { updatedAt: oldReadAt },
      )
      client.setQueryData(
        consoleQuery.apps.get.queryKey({ input: {} }),
        createPage(apps.map((app) => ({ ...app, icon_url: null, is_starred: false }))),
        { updatedAt: 2 },
      )
      client.setQueryData(starredKey(true), createPage([]))
      client.setQueryData(starredKey(false), createPage([]))

      await mutate(consoleQuery.apps.byAppId.star.delete.mutationOptions(), {
        params: { app_id: 'other' },
      })
      const star = consoleQuery.apps.byAppId.star.post.mutationOptions()
      for (const app of apps) await mutate(star, { params: { app_id: app.id } })

      expect(client.getQueryData(starredKey(true))).toMatchObject({
        total: 1,
        data: [{ id: 'published', workflow: apps[0].workflow }],
      })
      expect(client.getQueryData(starredKey(false))).toMatchObject({
        total: 1,
        data: [{ id: 'draft' }],
      })
    },
  )

  it('moves a favorite to the published list when a collaborator publishes during a failed unstar', async () => {
    const { client, consoleQuery, fail, mutate } = await setup()
    const draft = {
      id: 'app-1',
      name: 'Workflow',
      mode: 'workflow',
      icon_url: null,
      is_starred: true,
      workflow: null,
    } as const
    const appsKey = consoleQuery.apps.get.queryKey({ input: {} })
    const starredKey = (published: boolean) =>
      consoleQuery.apps.starred.get.queryKey({ input: { query: { published } } })
    client.setQueryData(appsKey, createPage([draft]))
    client.setQueryData(starredKey(false), createPage([draft]))
    client.setQueryData(starredKey(true), createPage([]))
    const unstar = consoleQuery.apps.byAppId.star.delete.mutationOptions()
    const variables = { params: { app_id: draft.id } }
    const snapshot = await mutate(unstar, variables)

    const workflow = { id: 'new-version', type: 'workflow' }
    client.setQueryData(appsKey, createPage([{ ...draft, workflow }]))
    const publishedFavorites = new QueryObserver(client, {
      queryKey: starredKey(true),
      queryFn: () => createPage([{ ...draft, workflow }]),
      staleTime: Infinity,
    })
    const unsubscribe = publishedFavorites.subscribe(() => undefined)
    try {
      await fail(unstar, new Error('Unstar failed'), variables, snapshot)
      expect(client.getQueryData(appsKey)).toMatchObject({ data: [{ is_starred: true, workflow }] })
      expect(client.getQueryData(starredKey(false))).toMatchObject({ data: [], total: 0 })
      expect(client.getQueryData(starredKey(true))).toMatchObject({
        data: [{ id: draft.id, workflow }],
        total: 1,
      })
    } finally {
      unsubscribe()
    }
  })

  it('restores both draft favorites when overlapping unstars and the recovery read fail', async () => {
    const { client, consoleQuery, mutate, fail } = await setup()
    const drafts = ['A', 'B'].map((id) => ({
      id,
      name: id,
      mode: 'workflow' as const,
      workflow: null,
      icon_url: null,
      is_starred: true,
    }))
    const all = consoleQuery.apps.get.queryKey({ input: {} })
    const favorites = consoleQuery.apps.starred.get.queryKey({
      input: { query: { published: false } },
    })
    client.setQueryData(all, createPage(drafts))
    client.setQueryData(favorites, createPage(drafts))
    const offline = new Error('Offline')
    const read = vi.fn().mockRejectedValue(offline)
    const observer = new QueryObserver(client, {
      queryKey: favorites,
      queryFn: read,
      retry: false,
      staleTime: Infinity,
    })
    const unsubscribe = observer.subscribe(() => undefined)
    try {
      const unstar = consoleQuery.apps.byAppId.star.delete.mutationOptions()
      const a = { params: { app_id: 'A' } }
      const b = { params: { app_id: 'B' } }
      const first = await mutate(unstar, a)
      const second = await mutate(unstar, b)
      await fail(unstar, offline, a, first)
      await fail(unstar, offline, b, second)
      expect(read).toHaveBeenCalledOnce()
      expect(client.getQueryData(favorites)).toEqual(createPage(drafts))
      expect(client.getQueryData(all)).toEqual(createPage(drafts))
    } finally {
      unsubscribe()
    }
  })

  it('restores a favorite when its creator and tag UUID filters use different spellings', async () => {
    const { client, consoleQuery, mutate, fail } = await setup()
    const creatorId = 'abcf79b5-8606-4a1c-a3b1-c3f02393307d'
    const tagId = 'ed50885b-55b8-4e70-a844-b855c660a28d'
    const chat = {
      id: 'chat',
      name: 'Chat',
      mode: 'chat' as const,
      icon_url: null,
      is_starred: true,
      created_by: creatorId,
      tags: [{ id: tagId, name: 'Sales', type: 'app' }],
    }
    const favorites = consoleQuery.apps.starred.get.queryKey({
      input: {
        query: { creator_ids: [creatorId.toUpperCase()], tag_ids: [`{${tagId.toUpperCase()}}`] },
      },
    })
    client.setQueryData(favorites, createPage([chat]))
    const unstar = consoleQuery.apps.byAppId.star.delete.mutationOptions()
    const variables = { params: { app_id: chat.id } }
    const token = await mutate(unstar, variables)
    expect(client.getQueryData(favorites)).toEqual(createPage([]))
    await fail(unstar, new Error('Offline'), variables, token)
    expect(client.getQueryData(favorites)).toEqual(createPage([chat]))
  })

  it('matches the first 30 Unicode code points when restoring or adding a searched favorite', async () => {
    const { client, consoleQuery, mutate, fail } = await setup()
    const prefix = '🧭'.repeat(29)
    const match = {
      id: 'match',
      name: `${prefix}A`,
      mode: 'chat' as const,
      icon_url: null,
      is_starred: true,
    }
    const other = { ...match, id: 'other', name: `${prefix}B`, is_starred: false }
    const favorites = consoleQuery.apps.starred.get.queryKey({
      input: { query: { name: `${match.name}X` } },
    })
    client.setQueryData(consoleQuery.apps.get.queryKey({ input: {} }), createPage([match, other]))
    client.setQueryData(favorites, createPage([match]))
    const unstar = consoleQuery.apps.byAppId.star.delete.mutationOptions()
    const variables = { params: { app_id: match.id } }
    const token = await mutate(unstar, variables)
    await fail(unstar, new Error('Offline'), variables, token)
    await mutate(consoleQuery.apps.byAppId.star.post.mutationOptions(), {
      params: { app_id: other.id },
    })
    expect(client.getQueryData(favorites)).toEqual(createPage([match]))
  })

  it('keeps the unpublished lists empty when they both refresh during a failed unstar', async () => {
    const { client, consoleQuery, fail, mutate } = await setup()
    const draft = {
      id: 'app-1',
      name: 'Workflow',
      mode: 'workflow',
      icon_url: null,
      is_starred: true,
      workflow: null,
    } as const
    const appsKey = consoleQuery.apps.get.infiniteKey({
      input: (page) => ({ query: { page: Number(page), published: false } }),
      initialPageParam: 1,
    })
    const favoritesKey = consoleQuery.apps.starred.get.queryKey({
      input: { query: { published: false } },
    })
    client.setQueryData(appsKey, { pages: [createPage([draft])], pageParams: [1] })
    client.setQueryData(favoritesKey, createPage([draft]))
    const unstar = consoleQuery.apps.byAppId.star.delete.mutationOptions()
    const variables = { params: { app_id: draft.id } }
    const snapshot = await mutate(unstar, variables)

    const favorites = new QueryObserver(client, {
      queryKey: favoritesKey,
      queryFn: () => createPage([]),
      staleTime: Infinity,
    })
    const displayedTotals: number[] = []
    const unsubscribe = favorites.subscribe(({ data }) => {
      if (data) displayedTotals.push(data.total)
    })
    try {
      await client.infiniteQuery({
        queryKey: appsKey,
        queryFn: () => createPage([]),
        initialPageParam: 1,
        getNextPageParam: () => undefined,
      })
      await favorites.refetch()
      await fail(unstar, new Error('Unstar failed'), variables, snapshot)

      expect(client.getQueryData(appsKey)).toMatchObject({ pages: [{ data: [], total: 0 }] })
      expect(client.getQueryData(favoritesKey)).toMatchObject({ data: [], total: 0 })
      expect(displayedTotals).not.toContain(1)
    } finally {
      unsubscribe()
    }
  })

  it('requires all selected tag IDs before inserting a starred app into a tag-filtered starred cache', async () => {
    const { client, consoleQuery, mutate } = await setup()
    const tagA = { id: 'tag-a', name: 'Tag A', type: 'app' }
    const tagB = { id: 'tag-b', name: 'Tag B', type: 'app' }
    const appOnlyA = { id: 'app-only-a', name: 'Only A', is_starred: false, tags: [tagA] }
    const appBothAB = {
      id: 'app-both-ab',
      name: 'Both AB',
      is_starred: false,
      tags: [tagA, tagB],
    }
    const appsKeyA = consoleQuery.apps.get.queryKey({ input: { query: { tag_ids: ['tag-a'] } } })
    const starredKeyAB = consoleQuery.apps.starred.get.queryKey({
      input: { query: { tag_ids: ['tag-a', 'tag-b'] } },
    })

    client.setQueryData(appsKeyA, createPage([appOnlyA, appBothAB]) as never)
    client.setQueryData(starredKeyAB, createPage([]) as never)

    const starOptions = consoleQuery.apps.byAppId.star.post.mutationOptions()

    await mutate(starOptions, { params: { app_id: 'app-only-a' } })
    expect(client.getQueryData(appsKeyA)).toMatchObject({
      data: [
        { id: 'app-only-a', is_starred: true },
        { id: 'app-both-ab', is_starred: false },
      ],
    })
    expect(client.getQueryData(starredKeyAB)).toMatchObject({
      data: [],
      total: 0,
    })

    await mutate(starOptions, { params: { app_id: 'app-both-ab' } })
    expect(client.getQueryData(starredKeyAB)).toMatchObject({
      data: [{ id: 'app-both-ab', is_starred: true }],
      total: 1,
    })
  })
})

describe('API key capacity policies', () => {
  it.each(['app', 'dataset', 'agent'] as const)(
    'preserves %s capacity on creation and refreshes it after rejection',
    async (kind) => {
      const { client, consoleQuery, success, invalidateQueries } = await setup()
      const appInput = { params: { resource_id: 'app-1' } }
      const agentInput = { params: { agent_id: 'agent-1' } }
      const entries = {
        app: {
          key: consoleQuery.apps.byResourceId.apiKeys.get.queryKey({ input: appInput }),
          options: consoleQuery.apps.byResourceId.apiKeys.post.mutationOptions(),
          variables: appInput,
        },
        dataset: {
          key: consoleQuery.datasets.apiKeys.get.queryKey(),
          options: consoleQuery.datasets.apiKeys.post.mutationOptions(),
          variables: { body: {} },
        },
        agent: {
          key: consoleQuery.agent.byAgentId.apiKeys.get.queryKey({ input: agentInput }),
          options: consoleQuery.agent.byAgentId.apiKeys.post.mutationOptions(),
          variables: agentInput,
        },
      }
      const { key, options, variables } = entries[kind]
      const created = {
        id: 'key-1',
        token: 'secret',
        type: kind,
        dataset_ids: [],
        knowledge_space_ids: [],
      }
      client.setQueryData(key, { data: [], max_keys: 3 })
      await success(options, created, variables)
      expect(client.getQueryData(key)).toEqual({ data: [created], max_keys: 3 })

      invalidateQueries.mockClear()
      const context: MutationFunctionContext = { client, meta: undefined }
      await (options.onError as MutationCallback)(
        new Error('Limit exceeded'),
        variables,
        undefined,
        context,
      )
      expect(client.getQueryState(key)?.isInvalidated).toBe(true)
      const expectedKeys =
        kind === 'agent'
          ? [consoleQuery.agent.byAgentId.apiAccess.get.queryKey({ input: agentInput }), key]
          : [kind === 'dataset' ? consoleQuery.datasets.apiKeys.get.key() : key]
      expect(invalidateQueries.mock.calls.map(([filters]) => filters?.queryKey)).toEqual(
        expectedKeys,
      )
    },
  )
})
