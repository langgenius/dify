import type { AgentAppPagination } from '@dify/contracts/api/console/agent/types.gen'
import type { ApiBasedExtensionResponse } from '@dify/contracts/api/console/api-based-extension/types.gen'
import type { AppSiteResponse } from '@dify/contracts/api/console/apps/types.gen'
import type { TagResponse as Tag } from '@dify/contracts/api/console/tags/types.gen'
import type { MutationFunctionContext, QueryFunctionContext } from '@tanstack/react-query'
import type { consoleQuery as ConsoleQuery } from '@/service/console'
import { MutationCache, MutationObserver, QueryClient, QueryObserver } from '@tanstack/react-query'
import { afterEach, assert, beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import { createExternalAgentCapabilities } from '@/test/console/external-agents'
import { createFeaturesFixture } from '@/test/console/features-fixture'
import { createDeferred } from '@/test/deferred'
import { createAgentFixture } from '@/test/fixtures/agent'
import { createAppDetailFixture, createAppSiteFixture } from '@/test/fixtures/app'
import { createMutationInvalidation } from './mutation-invalidation'
import { normalizeConsoleOpenAPIRequestURL, normalizeConsoleOpenAPIURL } from './openapi-url'

const clients: QueryClient[] = []
const createQueryClient = (...args: ConstructorParameters<typeof QueryClient>) => {
  const client = new QueryClient(...args)
  clients.push(client)
  return client
}

const detachFallbacks: Array<() => void> = []

/** A client with the app's background refresh after every console mutation. */
const createQueryClientWithFallback = (
  config: ConstructorParameters<typeof QueryClient>[0] = {},
) => {
  const invalidation = createMutationInvalidation()
  const client = createQueryClient({
    ...config,
    mutationCache: new MutationCache({
      onSuccess: (_data, _variables, _result, mutation) => invalidation.onMutationSuccess(mutation),
    }),
  })
  detachFallbacks.push(invalidation.attach(client))
  return client
}

// The fallback skips data written after the request succeeded; reads before it get an older time.
const nextMillisecond = () => new Promise((resolve) => setTimeout(resolve, 2))

afterEach(() => {
  for (const detach of detachFallbacks.splice(0)) detach()
  for (const client of clients.splice(0)) client.clear()
  vi.restoreAllMocks()
  vi.doUnmock('../base')
  vi.doUnmock('@/utils/client')
})

const loadConsoleQuery = async () => {
  vi.resetModules()
  vi.doMock('@/utils/client', () => ({ isClient: true, isServer: false }))
  const module = await import('@/service/console')
  return module.consoleQuery
}

const loadConsoleQueryWithRequest = async (request: ReturnType<typeof vi.fn>) => {
  vi.resetModules()
  vi.doMock('@/utils/client', () => ({ isClient: true, isServer: false }))
  vi.doMock('../base', () => ({ request }))
  const module = await import('@/service/console')
  return module.consoleQuery
}

const loadConsoleQueryWithFetch = async () => {
  vi.resetModules()
  vi.doUnmock('../base')
  vi.doMock('@/utils/client', () => ({ isClient: true, isServer: false }))
  const module = await import('@/service/console')
  return module.consoleQuery
}

const createMutationContext = (queryClient: QueryClient): MutationFunctionContext => ({
  client: queryClient,
  meta: undefined,
})

const createTag = (overrides: Partial<Tag> = {}): Tag => ({
  id: 'tag-1',
  name: 'Frontend',
  type: 'app',
  binding_count: '1',
  ...overrides,
})

const createApiBasedExtension = (
  overrides: Partial<ApiBasedExtensionResponse> = {},
): ApiBasedExtensionResponse => ({
  id: 'extension-1',
  name: 'Weather',
  api_endpoint: 'https://api.example.com/weather',
  api_key: 'secret-key',
  ...overrides,
})

type AgentMutationResponse = Parameters<
  NonNullable<ReturnType<typeof ConsoleQuery.agent.post.mutationOptions>['onSuccess']>
>[0]
type AgentComposerMutationResponse = Parameters<
  NonNullable<
    ReturnType<typeof ConsoleQuery.agent.byAgentId.composer.put.mutationOptions>['onSuccess']
  >
>[0]
type AgentPublishMutationResponse = Parameters<
  NonNullable<
    ReturnType<typeof ConsoleQuery.agent.byAgentId.publish.post.mutationOptions>['onSuccess']
  >
>[0]
type WorkflowAgentComposerMutationResponse = Parameters<
  NonNullable<
    ReturnType<
      typeof ConsoleQuery.apps.byAppId.workflows.draft.nodes.byNodeId.agentComposer.saveToRoster.post.mutationOptions
    >['onSuccess']
  >
>[0]
const createAgent = (overrides: Partial<AgentMutationResponse> = {}): AgentMutationResponse =>
  createAgentFixture({ role: 'Assistant', ...overrides })

const createComposerState = (
  overrides: Partial<AgentComposerMutationResponse> = {},
): AgentComposerMutationResponse => ({
  active_config_is_published: false,
  active_config_snapshot: {
    id: 'snapshot-1',
    version: 1,
  },
  draft: {
    agent_id: 'agent-1',
    draft_type: 'draft',
    id: 'draft-1',
    updated_at: 1710000100,
  },
  agent: {
    active_config_snapshot_id: 'snapshot-1',
    description: 'Agent description',
    hidden_app_backed: false,
    id: 'agent-1',
    name: 'Agent',
    scope: 'roster',
    status: 'active',
  },
  agent_soul: {
    config_note: '',
    schema_version: 1,
  },
  hidden_app_backed: false,
  save_options: ['save_to_current_version', 'save_as_new_version'],
  variant: 'agent_app',
  ...overrides,
})

const createAgentPublishResponse = (
  overrides: Partial<AgentPublishMutationResponse> = {},
): AgentPublishMutationResponse => ({
  publication_kind: 'update',
  active_config_snapshot: {
    id: 'snapshot-1',
    version: 1,
  },
  active_config_snapshot_id: 'snapshot-1',
  draft: {
    agent_id: 'agent-1',
    draft_type: 'draft',
    id: 'draft-1',
    updated_at: 1710000200,
  },
  result: 'success',
  ...overrides,
})

const createWorkflowComposerState = (
  overrides: Partial<WorkflowAgentComposerMutationResponse> = {},
): WorkflowAgentComposerMutationResponse => ({
  agent: {
    active_config_snapshot_id: 'snapshot-1',
    description: 'Agent description',
    hidden_app_backed: false,
    id: 'agent-1',
    name: 'Agent',
    scope: 'roster',
    status: 'active',
  },
  agent_soul: {
    config_note: '',
    schema_version: 1,
  },
  debug_conversation_has_messages: overrides.debug_conversation_has_messages ?? false,
  debug_conversation_message_count: overrides.debug_conversation_message_count ?? 0,
  hidden_app_backed: false,
  binding: {
    agent_id: 'agent-1',
    binding_type: 'roster_agent',
    current_snapshot_id: 'snapshot-1',
    id: 'binding-1',
    node_id: 'node-1',
    workflow_id: 'workflow-1',
  },
  node_job: {
    continue_agent_session: true,
    mode: 'tell_agent_what_to_do',
    schema_version: 1,
    session_generation: '',
    workflow_prompt: '',
  },
  save_options: ['node_job_only', 'save_as_new_agent'],
  soul_lock: {
    can_unlock: false,
    locked: true,
  },
  variant: 'workflow',
  ...overrides,
})

// Scenario: base URL selection and warnings.
describe('consoleQuery transport context', () => {
  it.each([undefined, 4000])(
    'decodes workspace features with a Workflow Agent text limit of %s',
    async (limit) => {
      const { workflow_agent_text_variable_character_limit: _defaultLimit, ...legacyFeatures } =
        createFeaturesFixture()
      const response = {
        ...legacyFeatures,
        ...(limit === undefined ? {} : { workflow_agent_text_variable_character_limit: limit }),
      }
      const fetch = vi.spyOn(globalThis, 'fetch').mockResolvedValue(Response.json(response))
      const consoleQuery = await loadConsoleQueryWithFetch()
      const queryClient = createQueryClient()

      await expect(queryClient.query(consoleQuery.features.get.queryOptions())).resolves.toEqual(
        response,
      )
      expect(fetch).toHaveBeenCalledOnce()
    },
  )

  it('uploads icon files as multipart data and forwards progress through the Console transport', async () => {
    const file = new File(['GIF89a'], 'icon.gif', { type: 'image/gif' })
    const response = { id: 'uploaded-icon', name: file.name, size: file.size }
    const request = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(response), {
        status: 201,
        headers: { 'content-type': 'application/json' },
      }),
    )
    const consoleQuery = await loadConsoleQueryWithRequest(request)
    const onUploadProgress = vi.fn()
    const mutation = new MutationObserver(
      createQueryClient(),
      consoleQuery.files.upload.post.mutationOptions({ context: { onUploadProgress } }),
    )
    await expect(mutation.mutate({ body: { file } })).resolves.toEqual(response)
    const outgoing = request.mock.calls[0]?.[2]?.request as Request
    expect(request.mock.calls[0]?.[2]?.onUploadProgress).toBe(onUploadProgress)
    expect(outgoing.url).toContain('/files/upload')
    expect(outgoing.headers.get('content-type')).toContain('multipart/form-data; boundary=')
    const form = await outgoing.formData()
    expect(Array.from(form.keys())).toEqual(['file'])
    const uploaded = form.get('file')
    if (!(uploaded instanceof File)) throw new TypeError('Expected an uploaded icon')
    expect(uploaded.name).toBe(file.name)
    expect(uploaded.type).toBe(file.type)
    expect(await uploaded.text()).toBe('GIF89a')
  })

  it('uploads external agent test files with a page session as multipart data', async () => {
    const file = new File(['test content'], 'notes.txt', { type: 'text/plain' })
    const response = {
      lease_id: 'lease-1',
      filename: file.name,
      media_type: file.type,
      size: file.size,
      expires_at: '2099-01-01T00:00:00Z',
    }
    const request = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(response), {
        status: 201,
        headers: { 'content-type': 'application/json' },
      }),
    )
    const consoleQuery = await loadConsoleQueryWithRequest(request)
    const mutation = new MutationObserver(
      createQueryClient(),
      consoleQuery.externalAgents.byAgentId.testFiles.post.mutationOptions(),
    )
    // The generated input omits the multipart body accepted by this existing endpoint.
    await expect(
      mutation.mutate({
        params: { agent_id: 'agent-1' },
        body: { file, page_session_id: 'page-1' },
      }),
    ).resolves.toEqual(response)
    const outgoing = request.mock.calls[0]?.[2]?.request as Request
    expect(outgoing.url).toContain('/external-agents/agent-1/test-files')
    expect(outgoing.headers.get('content-type')).toContain('multipart/form-data; boundary=')
    const form = await outgoing.formData()
    expect(Array.from(form.keys()).sort()).toEqual(['file', 'page_session_id'])
    expect(form.get('page_session_id')).toBe('page-1')
    const uploaded = form.get('file')
    if (!(uploaded instanceof File)) throw new TypeError('Expected an uploaded test file')
    expect(uploaded.name).toBe(file.name)
    expect(uploaded.type).toBe(file.type)
    expect(await uploaded.text()).toBe('test content')
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it.each([undefined, 'existing-workflow'])(
    'uploads ifpkg bytes with overwrite target %s',
    async (appId) => {
      const bytes = new Uint8Array([0x50, 0x4b, 0x03, 0x04, 0x00, 0xff])
      const file = new File([bytes], 'agent.ifpkg', { type: 'application/zip' })
      const request = vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ id: 'import-1', status: 'completed' }), {
          status: 200,
          headers: { 'content-type': 'application/json' },
        }),
      )
      const consoleQuery = await loadConsoleQueryWithRequest(request)
      const mutation = new MutationObserver(
        createQueryClient(),
        consoleQuery.apps.imports.post.mutationOptions(),
      )
      await mutation.mutate({ body: { file, ...(appId ? { app_id: appId } : {}) } })

      const outgoing = request.mock.calls[0]?.[2]?.request as Request
      expect(outgoing.url).toContain('/apps/imports')
      expect(outgoing.headers.get('content-type')).toContain('multipart/form-data; boundary=')
      const form = await outgoing.formData()
      expect(Array.from(form.keys()).sort()).toEqual(appId ? ['app_id', 'file'] : ['file'])
      expect(form.get('app_id')).toBe(appId ?? null)
      const uploaded = form.get('file')
      expect(uploaded).toBeInstanceOf(File)
      if (!(uploaded instanceof File)) throw new TypeError('Expected an uploaded archive')
      expect(uploaded.name).toBe('agent.ifpkg')
      expect(new Uint8Array(await uploaded.arrayBuffer())).toEqual(bytes)
    },
  )

  it('preserves archive bytes and the download filename for App exports', async () => {
    const bytes = new Uint8Array([0x50, 0x4b, 0x03, 0x04, 0x00, 0xff])
    const request = vi.fn().mockResolvedValue(
      new Response(bytes, {
        status: 200,
        headers: {
          'content-type': 'application/zip',
          'content-disposition': 'attachment; filename="agent.ifpkg"',
        },
      }),
    )
    const consoleQuery = await loadConsoleQueryWithRequest(request)
    const options = consoleQuery.apps.byAppId.export.get.queryOptions({
      input: { params: { app_id: 'app-1' } },
    })
    const result = await options.queryFn({
      signal: new AbortController().signal,
    } as QueryFunctionContext)

    expect(result).toBeInstanceOf(File)
    if (!(result instanceof File)) throw new TypeError('Expected an archive download')
    expect(result.name).toBe('agent.ifpkg')
    expect(result.type).toBe('application/zip')
    expect(new Uint8Array(await result.arrayBuffer())).toEqual(bytes)
  })

  it('preserves agent audition audio bytes and the provider content type', async () => {
    const bytes = new Uint8Array([0x52, 0x49, 0x46, 0x46, 0x00, 0xff])
    const request = vi
      .fn()
      .mockResolvedValue(new Response(bytes, { headers: { 'content-type': 'audio/wav' } }))
    const consoleQuery = await loadConsoleQueryWithRequest(request)
    const mutation = new MutationObserver(
      createQueryClient(),
      consoleQuery.agent.byAgentId.textToAudio.post.mutationOptions(),
    )
    const audio = await mutation.mutate({
      params: { agent_id: 'agent-1' },
      body: { text: 'Preview this voice', voice: 'echo' },
    })

    const outgoing = request.mock.calls[0]?.[2]?.request as Request
    expect(outgoing.url).toContain('/agent/agent-1/text-to-audio')
    expect(outgoing.method).toBe('POST')
    expect(await outgoing.json()).toEqual({ text: 'Preview this voice', voice: 'echo' })
    assert(audio instanceof Blob)
    expect(audio.type).toBe('audio/wav')
    expect(new Uint8Array(await audio.arrayBuffer())).toEqual(bytes)
  })

  it('sends provider_id in query params and JSON body when deleting an MCP provider', async () => {
    const request = vi.fn().mockResolvedValue(Response.json({ result: 'success' }))
    const consoleQuery = await loadConsoleQueryWithRequest(request)
    const mutation = new MutationObserver(
      createQueryClient(),
      consoleQuery.workspaces.current.toolProvider.mcp.delete.mutationOptions(),
    )

    await expect(mutation.mutate({ body: { provider_id: 'provider-uuid-1' } })).resolves.toEqual({
      result: 'success',
    })

    const outgoing = request.mock.calls[0]?.[2]?.request as Request
    const url = new URL(outgoing.url)
    expect(outgoing.method).toBe('DELETE')
    expect(url.pathname).toContain('/workspaces/current/tool-provider/mcp')
    expect(url.searchParams.get('provider_id')).toBe('provider-uuid-1')
    expect(await outgoing.json()).toEqual({ provider_id: 'provider-uuid-1' })
  })

  it('should forward keepalive context to the base request transport', async () => {
    const request = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({}), {
        status: 200,
        headers: {
          'content-type': 'application/json',
        },
      }),
    )
    const consoleQuery = await loadConsoleQueryWithRequest(request)
    const queryOptions = consoleQuery.agent.byAgentId.buildDraft.get.queryOptions({
      input: {
        params: {
          agent_id: 'agent-1',
        },
      },
      context: {
        keepalive: true,
      },
    })

    await expect(
      queryOptions.queryFn({ signal: new AbortController().signal } as QueryFunctionContext),
    ).resolves.toEqual({})

    expect(request).toHaveBeenCalledWith(
      expect.stringContaining('/agent/agent-1/build-draft'),
      expect.objectContaining({
        keepalive: true,
      }),
      expect.objectContaining({
        fetchCompat: true,
      }),
    )
  })

  it('should not report query cancellation as a transport error', async () => {
    const request = vi.fn().mockRejectedValue(new DOMException('Aborted', 'AbortError'))
    const errorSpy = vi.spyOn(console, 'error').mockImplementation(() => {})
    const consoleQuery = await loadConsoleQueryWithRequest(request)
    const queryOptions = consoleQuery.datasets.get.queryOptions({
      input: { query: { limit: 30, page: 1 } },
    })

    await Promise.resolve(
      queryOptions.queryFn({ signal: new AbortController().signal } as QueryFunctionContext),
    ).catch(() => undefined)

    expect(errorSpy).not.toHaveBeenCalled()
  })

  it('should continue reporting non-cancellation transport errors', async () => {
    const networkError = new TypeError('Network failed')
    const request = vi.fn().mockRejectedValue(networkError)
    const errorSpy = vi.spyOn(console, 'error').mockImplementation(() => {})
    const consoleQuery = await loadConsoleQueryWithRequest(request)
    const queryOptions = consoleQuery.datasets.get.queryOptions({
      input: { query: { limit: 30, page: 1 } },
    })

    await Promise.resolve(
      queryOptions.queryFn({ signal: new AbortController().signal } as QueryFunctionContext),
    ).catch(() => undefined)

    expect(errorSpy).toHaveBeenCalledWith(networkError)
  })

  it('should serialize trial app dataset ids as repeated query params', async () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(
        JSON.stringify({
          data: [],
          has_more: false,
          limit: 20,
          page: 1,
          total: 0,
        }),
        {
          status: 200,
          headers: {
            'content-type': 'application/json',
          },
        },
      ),
    )
    const consoleQuery = await loadConsoleQueryWithFetch()
    const queryOptions = consoleQuery.trialApps.byAppId.datasets.get.queryOptions({
      input: {
        params: {
          app_id: 'app-1',
        },
        query: {
          ids: ['id-1', 'id-2'],
        },
      },
    })

    await queryOptions.queryFn({ signal: new AbortController().signal } as QueryFunctionContext)

    expect(fetchSpy).toHaveBeenCalledTimes(1)
    const resource = fetchSpy.mock.calls[0]![0]
    const requestURL = new URL(resource instanceof Request ? resource.url : resource.toString())
    expect(requestURL.searchParams.getAll('ids')).toEqual(['id-1', 'id-2'])
    expect(requestURL.searchParams.has('ids[0]')).toBe(false)
    expect(requestURL.searchParams.has('ids[1]')).toBe(false)
  })

  it('sends all selected Agent tags as repeated keys when searching workflow invite options', async () => {
    const fetchSpy = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValue(Response.json({ data: [], has_more: false, limit: 20, page: 1, total: 0 }))
    const consoleQuery = await loadConsoleQueryWithFetch()
    const queryOptions = consoleQuery.agent.inviteOptions.get.queryOptions({
      input: { query: { app_id: 'workflow-1', keyword: 'Research', tag_ids: ['tag-1', 'tag-2'] } },
    })

    await queryOptions.queryFn({ signal: new AbortController().signal } as QueryFunctionContext)

    const resource = fetchSpy.mock.calls[0]![0]
    const url = new URL(resource instanceof Request ? resource.url : resource.toString())
    expect(url.searchParams.getAll('tag_ids')).toEqual(['tag-1', 'tag-2'])
    expect(url.searchParams.has('tag_ids[0]')).toBe(false)
    expect(url.searchParams.has('tag_ids[1]')).toBe(false)
    expect(url.searchParams.get('app_id')).toBe('workflow-1')
    expect(url.searchParams.get('keyword')).toBe('Research')
  })

  it('sends every External Agent tag as a repeated key together with the existing roster filters', async () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      Response.json({
        items: [],
        total: 0,
        enabled_count: 0,
        disabled_count: 0,
        limit: 20,
        page: 1,
      }),
    )
    const consoleQuery = await loadConsoleQueryWithFetch()
    const options = consoleQuery.externalAgents.get.queryOptions({
      input: {
        query: {
          keyword: 'Review',
          connected_by_me: true,
          enabled: false,
          tag_ids: ['research', 'finance'],
        },
      },
    })
    await options.queryFn({ signal: new AbortController().signal } as QueryFunctionContext)
    const resource = fetchSpy.mock.calls[0]![0]
    const url = new URL(resource instanceof Request ? resource.url : resource.toString())
    expect(url.pathname).toBe('/console/api/external-agents')
    expect(url.searchParams.getAll('tag_ids')).toEqual(['research', 'finance'])
    expect(url.searchParams.has('tag_ids[0]')).toBe(false)
    expect(url.searchParams.get('keyword')).toBe('Review')
    expect(url.searchParams.get('connected_by_me')).toBe('true')
    expect(url.searchParams.get('enabled')).toBe('false')
  })

  it('should serialize KnowledgeFS creator ids as repeated query params', async () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify({ data: [], has_more: false, limit: 30, page: 1 }), {
        status: 200,
        headers: {
          'content-type': 'application/json',
        },
      }),
    )
    const consoleQuery = await loadConsoleQueryWithFetch()
    const queryOptions = consoleQuery.knowledgeFs.spaces.get.queryOptions({
      input: {
        query: {
          creator_ids: ['creator-1', 'creator-2'],
          limit: 30,
          page: 1,
        },
      },
    })

    await queryOptions.queryFn({ signal: new AbortController().signal } as QueryFunctionContext)

    expect(fetchSpy).toHaveBeenCalledTimes(1)
    const resource = fetchSpy.mock.calls[0]![0]
    const requestURL = new URL(resource instanceof Request ? resource.url : resource.toString())
    expect(requestURL.searchParams.getAll('creator_ids')).toEqual(['creator-1', 'creator-2'])
    expect(requestURL.searchParams.has('creator_ids[0]')).toBe(false)
    expect(requestURL.searchParams.has('creator_ids[1]')).toBe(false)
  })

  it('should serialize dataset filters as repeated query params', async () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify({ data: [], has_more: false, limit: 30, page: 1, total: 0 }), {
        status: 200,
        headers: {
          'content-type': 'application/json',
        },
      }),
    )
    const consoleQuery = await loadConsoleQueryWithFetch()
    const queryOptions = consoleQuery.datasets.get.queryOptions({
      input: {
        query: {
          creator_ids: ['creator-1', 'creator-2'],
          limit: 30,
          page: 1,
          tag_ids: ['tag-1', 'tag-2'],
        },
      },
    })

    await queryOptions.queryFn({ signal: new AbortController().signal } as QueryFunctionContext)

    expect(fetchSpy).toHaveBeenCalledTimes(1)
    const resource = fetchSpy.mock.calls[0]![0]
    const requestURL = new URL(resource instanceof Request ? resource.url : resource.toString())
    expect(requestURL.searchParams.getAll('creator_ids')).toEqual(['creator-1', 'creator-2'])
    expect(requestURL.searchParams.getAll('tag_ids')).toEqual(['tag-1', 'tag-2'])
    expect(requestURL.searchParams.has('creator_ids[0]')).toBe(false)
    expect(requestURL.searchParams.has('tag_ids[0]')).toBe(false)
  })

  it('should request KnowledgeFS documents through the control-space contract', async () => {
    const request = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ data: [], next_cursor: null }), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      }),
    )
    const consoleQuery = await loadConsoleQueryWithRequest(request)
    const queryOptions =
      consoleQuery.knowledgeFs.spaces.byControlSpaceId.documents.get.queryOptions({
        input: {
          params: {
            control_space_id: 'space-1',
          },
          query: { cursor: 'cursor-1' },
        },
      })

    const result = await queryOptions.queryFn({
      signal: new AbortController().signal,
    } as QueryFunctionContext)

    expect(result).toEqual({ data: [], next_cursor: null })
    expect(request).toHaveBeenCalledWith(
      expect.stringContaining('/knowledge-fs/spaces/space-1/documents?cursor=cursor-1'),
      expect.any(Object),
      expect.objectContaining({ fetchCompat: true }),
    )
  })
})

// Scenario: console OpenAPI query arrays follow backend parser expectations.
describe('normalizeConsoleOpenAPIURL', () => {
  it.each(['contact-options', 'contacts'])(
    'serializes %s batch IDs as repeated parameters for the backend getlist parser',
    (resource) => {
      const url = normalizeConsoleOpenAPIURL(
        `https://example.com/console/api/workspaces/current/human-input/v2/${resource}/batch?contact_ids%5B1%5D=contact-2&contact_ids%5B0%5D=contact-1&keyword=kept`,
      )
      const searchParams = new URL(url).searchParams

      expect(searchParams.getAll('contact_ids')).toEqual(['contact-1', 'contact-2'])
      expect(searchParams.has('contact_ids[0]')).toBe(false)
      expect(searchParams.has('contact_ids[1]')).toBe(false)
      expect(searchParams.get('keyword')).toBe('kept')
    },
  )

  it('does not rewrite contact IDs on other endpoints', () => {
    const url =
      'https://example.com/console/api/workspaces/current/human-input/v2/contacts?contact_ids%5B0%5D=contact-1'

    expect(normalizeConsoleOpenAPIURL(url)).toBe(url)
  })

  it('should serialize repeated-only query arrays as repeated params', () => {
    const url = normalizeConsoleOpenAPIURL(
      'https://example.com/console/api/agent/agent-1/logs?sources%5B1%5D=debug&sources%5B0%5D=api&statuses%5B0%5D=success&keyword=test',
    )
    const searchParams = new URL(url).searchParams

    expect(searchParams.getAll('sources')).toEqual(['api', 'debug'])
    expect(searchParams.getAll('statuses')).toEqual(['success'])
    expect(searchParams.get('keyword')).toBe('test')
    expect(searchParams.has('sources[0]')).toBe(false)
    expect(searchParams.has('statuses[0]')).toBe(false)
  })

  it('should serialize app list query arrays as repeated params', () => {
    const url = normalizeConsoleOpenAPIURL(
      'https://example.com/console/api/apps?tag_ids%5B0%5D=tag-1&creator_ids%5B0%5D=user-1',
    )
    const searchParams = new URL(url).searchParams

    expect(searchParams.getAll('tag_ids')).toEqual(['tag-1'])
    expect(searchParams.getAll('creator_ids')).toEqual(['user-1'])
    expect(searchParams.has('tag_ids[0]')).toBe(false)
    expect(searchParams.has('creator_ids[0]')).toBe(false)
  })

  it('should serialize KnowledgeFS list query arrays as repeated params', () => {
    const url = normalizeConsoleOpenAPIURL(
      'https://example.com/console/api/knowledge-fs/spaces?tag_ids%5B0%5D=tag-1&creator_ids%5B0%5D=user-1',
    )
    const searchParams = new URL(url).searchParams

    expect(searchParams.getAll('tag_ids')).toEqual(['tag-1'])
    expect(searchParams.getAll('creator_ids')).toEqual(['user-1'])
    expect(searchParams.has('tag_ids[0]')).toBe(false)
    expect(searchParams.has('creator_ids[0]')).toBe(false)
  })

  it('should serialize dataset list query arrays as repeated params', () => {
    const url = normalizeConsoleOpenAPIURL(
      'https://example.com/console/api/datasets?tag_ids%5B0%5D=tag-1&creator_ids%5B0%5D=user-1',
    )
    const searchParams = new URL(url).searchParams

    expect(searchParams.getAll('tag_ids')).toEqual(['tag-1'])
    expect(searchParams.getAll('creator_ids')).toEqual(['user-1'])
    expect(searchParams.has('tag_ids[0]')).toBe(false)
    expect(searchParams.has('creator_ids[0]')).toBe(false)
  })

  it('should serialize snippet list query arrays as repeated params', () => {
    const url = normalizeConsoleOpenAPIURL(
      'https://example.com/console/api/workspaces/current/customized-snippets?tag_ids%5B0%5D=tag-1&creators%5B0%5D=user-1',
    )
    const searchParams = new URL(url).searchParams

    expect(searchParams.getAll('tag_ids')).toEqual(['tag-1'])
    expect(searchParams.getAll('creators')).toEqual(['user-1'])
    expect(searchParams.has('tag_ids[0]')).toBe(false)
    expect(searchParams.has('creators[0]')).toBe(false)
  })

  it('should serialize plugin category tags as repeated params', () => {
    const url = normalizeConsoleOpenAPIURL(
      'https://example.com/console/api/workspaces/current/plugin/tool/list?tags%5B1%5D=rag&tags%5B0%5D=search',
    )
    const searchParams = new URL(url).searchParams

    expect(searchParams.getAll('tags')).toEqual(['search', 'rag'])
    expect(searchParams.has('tags[0]')).toBe(false)
  })

  // Without repeated keys the API sees no IDs and clears every annotation of the app.
  it('should serialize annotation batch delete IDs as repeated params', () => {
    const url = normalizeConsoleOpenAPIURL(
      'https://example.com/console/api/apps/app-1/annotations?annotation_id%5B0%5D=a-1&annotation_id%5B1%5D=a-2',
    )
    const searchParams = new URL(url).searchParams

    expect(searchParams.getAll('annotation_id')).toEqual(['a-1', 'a-2'])
    expect(searchParams.has('annotation_id[0]')).toBe(false)
  })

  it('appends provider_id query param for MCP provider DELETE without overwriting existing params or non-DELETE methods', async () => {
    const deleteReq = new Request(
      'https://example.com/console/api/workspaces/current/tool-provider/mcp',
      {
        method: 'DELETE',
        body: JSON.stringify({ provider_id: 'provider-uuid-1' }),
        headers: { 'content-type': 'application/json' },
      },
    )
    const deleteUrl = await normalizeConsoleOpenAPIRequestURL(deleteReq)
    expect(new URL(deleteUrl).searchParams.get('provider_id')).toBe('provider-uuid-1')

    const postReq = new Request(
      'https://example.com/console/api/workspaces/current/tool-provider/mcp',
      {
        method: 'POST',
        body: JSON.stringify({ provider_id: 'provider-uuid-1' }),
        headers: { 'content-type': 'application/json' },
      },
    )
    expect(await normalizeConsoleOpenAPIRequestURL(postReq)).toBe(postReq.url)
  })
})

describe('consoleQuery agent query retries', () => {
  it.each([
    [404, 1],
    [500, 4],
  ])('retries status %s for the configured attempt count', async (status, attempts) => {
    const { createHttpError } = await import('@/service/http-error')
    const error = createHttpError(new Response(null, { status }))
    const request = vi.fn().mockRejectedValue(error)
    const consoleQuery = await loadConsoleQueryWithRequest(request)
    const queryClient = createQueryClient()
    await expect(
      queryClient.query(
        consoleQuery.agent.byAgentId.get.queryOptions({
          input: { params: { agent_id: 'agent-1' } },
          retryDelay: 0,
        }),
      ),
    ).rejects.toBe(error)
    expect(request).toHaveBeenCalledTimes(attempts)
  })
})

describe('consoleQuery external agent capabilities', () => {
  it('reads capabilities from the Console API', async () => {
    const capabilities = createExternalAgentCapabilities({ enabled: false })
    const request = vi.fn().mockResolvedValue(Response.json(capabilities))
    const consoleQuery = await loadConsoleQueryWithRequest(request)
    const queryClient = createQueryClient()

    await expect(
      queryClient.query(consoleQuery.externalAgents.capabilities.get.queryOptions()),
    ).resolves.toEqual(capabilities)
    expect(request).toHaveBeenCalledTimes(1)
    const outgoing = request.mock.calls[0]?.[2]?.request as Request
    expect(new URL(outgoing.url).pathname).toBe('/console/api/external-agents/capabilities')
    expect(outgoing.method).toBe('GET')
  })
})

describe('consoleQuery education defaults', () => {
  it('should not retry education status failures', async () => {
    const request = vi.fn().mockRejectedValue(new Error('education status failed'))
    const consoleQuery = await loadConsoleQueryWithRequest(request)
    const queryClient = createQueryClient({
      defaultOptions: {
        queries: { retry: 2 },
      },
    })

    await expect(
      queryClient.query(consoleQuery.account.education.get.queryOptions()),
    ).rejects.toThrow('education status failed')

    expect(request).toHaveBeenCalledTimes(1)
  })

  it.each(['success', 'failed'])(
    'updates education cache freshness after activation reports %s',
    async (message) => {
      const consoleQuery = await loadConsoleQuery()
      const queryClient = createQueryClient()
      const key = consoleQuery.account.education.get.queryKey()
      const cached = {
        is_student: false,
        allow_refresh: false,
        can_redeem_discount: false,
        expire_at: null,
        result: false,
      }
      queryClient.setQueryData(key, cached)
      const unrelatedKey = ['unrelated-account-data']
      queryClient.setQueryData(unrelatedKey, { name: 'User' })
      const mutation = new MutationObserver(
        queryClient,
        consoleQuery.account.education.post.mutationOptions({
          mutationFn: async () => ({ message }),
        }),
      )
      await mutation.mutate({
        body: { institution: 'Dify University', role: 'Student', token: 'education-token' },
      })
      expect(queryClient.getQueryData(key)).toEqual(cached)
      expect(queryClient.getQueryState(key)?.isInvalidated).toBe(message === 'success')
      expect(queryClient.getQueryState(unrelatedKey)?.isInvalidated).toBe(false)
    },
  )
})

describe('consoleQuery account profile mutation defaults', () => {
  it('should invalidate the account profile after a profile update', async () => {
    const consoleQuery = await loadConsoleQuery()
    const queryClient = createQueryClient()
    const invalidateQueries = vi.spyOn(queryClient, 'invalidateQueries')

    await consoleQuery.account.profile.patch.mutationOptions().onSuccess!(
      {
        id: 'user-1',
        name: 'Test User',
        email: 'test@example.com',
        avatar_url: null,
        is_password_set: true,
        timezone: 'Pacific/Midway',
      },
      { body: { timezone: 'Pacific/Midway' } },
      undefined,
      createMutationContext(queryClient),
    )

    expect(invalidateQueries).toHaveBeenCalledWith({
      queryKey: consoleQuery.account.profile.get.key(),
    })
  })
})

describe('consoleQuery app mutation defaults', () => {
  it('should merge the reset token into the exact app site without replacing other detail fields', async () => {
    const consoleQuery = await loadConsoleQuery()
    const queryClient = createQueryClient()
    const input = { params: { app_id: 'app-1' } }
    const detailKey = consoleQuery.apps.byAppId.get.queryKey({ input })
    const otherKey = consoleQuery.apps.byAppId.get.queryKey({
      input: { params: { app_id: 'app-2' } },
    })
    const original = createAppDetailFixture({ site: createAppSiteFixture() })
    const other = createAppDetailFixture({ id: 'app-2' })
    queryClient.setQueryData(detailKey, original)
    queryClient.setQueryData(otherKey, other)
    const response: AppSiteResponse = {
      app_id: 'app-1',
      code: 'new-site-code',
      customize_token_strategy: 'fixed',
      default_language: 'en-US',
      prompt_public: false,
      show_workflow_steps: false,
      title: 'Unrelated response field',
      use_icon_as_answer_icon: false,
    }

    await consoleQuery.apps.byAppId.site.accessTokenReset.post.mutationOptions().onSettled!(
      response,
      null,
      input,
      undefined,
      createMutationContext(queryClient),
    )

    expect(queryClient.getQueryData(detailKey)).toEqual({
      ...original,
      site: { ...original.site, code: response.code, access_token: response.code },
    })
    expect(queryClient.getQueryData(otherKey)).toEqual(other)
    expect(queryClient.getQueryState(detailKey)?.isInvalidated).toBe(true)
    expect(queryClient.getQueryState(otherKey)?.isInvalidated).toBe(false)
    expect(original.site?.access_token).toBe('site-token')
  })

  it.each(['api', 'site'] as const)(
    'keeps complete detail and other apps when updating %s access',
    async (kind) => {
      const consoleQuery = await loadConsoleQuery()
      const queryClient = createQueryClient()
      const input = { params: { app_id: 'app-1' } }
      const detailKey = consoleQuery.apps.byAppId.get.queryKey({ input })
      const otherKey = consoleQuery.apps.byAppId.get.queryKey({
        input: { params: { app_id: 'app-2' } },
      })
      const original = createAppDetailFixture({ enable_api: true, enable_site: true })
      const other = createAppDetailFixture({ id: 'app-2' })
      queryClient.setQueryData(detailKey, original)
      queryClient.setQueryData(otherKey, other)
      const updated = createAppDetailFixture({
        name: 'Unrelated response field',
        enable_api: false,
        enable_site: false,
      })
      const context = createMutationContext(queryClient)

      if (kind === 'api') {
        await consoleQuery.apps.byAppId.apiEnable.post.mutationOptions().onSettled!(
          updated,
          null,
          { ...input, body: { enable_api: false } },
          undefined,
          context,
        )
      } else {
        await consoleQuery.apps.byAppId.siteEnable.post.mutationOptions().onSettled!(
          updated,
          null,
          { ...input, body: { enable_site: false } },
          undefined,
          context,
        )
      }

      expect(queryClient.getQueryData(detailKey)).toEqual({
        ...original,
        [kind === 'api' ? 'enable_api' : 'enable_site']: false,
        updated_at: updated.updated_at,
      })
      expect(queryClient.getQueryData(otherKey)).toEqual(other)
      expect(queryClient.getQueryState(detailKey)?.isInvalidated).toBe(true)
      expect(queryClient.getQueryState(otherKey)?.isInvalidated).toBe(false)
    },
  )

  it('preserves app access state when saving fails', async () => {
    const consoleQuery = await loadConsoleQuery()
    const queryClient = createQueryClient()
    const params = { app_id: 'app-1' }
    const key = consoleQuery.apps.byAppId.get.queryKey({ input: { params } })
    const detail = createAppDetailFixture({ enable_site: true })
    queryClient.setQueryData(key, detail)
    const mutation = new MutationObserver(
      queryClient,
      consoleQuery.apps.byAppId.siteEnable.post.mutationOptions({
        mutationFn: async () => {
          throw new Error('Save failed')
        },
      }),
    )
    await expect(mutation.mutate({ params, body: { enable_site: false } })).rejects.toThrow(
      'Save failed',
    )
    expect(queryClient.getQueryData(key)).toEqual(detail)
    expect(queryClient.getQueryState(key)?.isInvalidated).toBe(false)
  })

  it('should write an updated app into its exact detail cache', async () => {
    const consoleQuery = await loadConsoleQuery()
    const queryClient = createQueryClient()
    const detailQueryKey = consoleQuery.apps.byAppId.get.queryKey({
      input: { params: { app_id: 'app-1' } },
    })
    const otherDetailQueryKey = consoleQuery.apps.byAppId.get.queryKey({
      input: { params: { app_id: 'app-2' } },
    })
    const updatedApp = createAppDetailFixture({
      enable_api: false,
      enable_site: false,
      name: 'Updated app',
    })
    queryClient.setQueryData(detailQueryKey, { ...updatedApp, name: 'Old app' })
    queryClient.setQueryData(otherDetailQueryKey, { ...updatedApp, id: 'app-2', name: 'Other app' })

    const mutationOptions = consoleQuery.apps.byAppId.put.mutationOptions()
    await mutationOptions.onSuccess!(
      updatedApp,
      {
        params: { app_id: 'app-1' },
        body: { name: updatedApp.name },
      },
      undefined,
      createMutationContext(queryClient),
    )

    expect(queryClient.getQueryData(detailQueryKey)).toEqual(updatedApp)
    expect(queryClient.getQueryData(otherDetailQueryKey)).toEqual({
      ...updatedApp,
      id: 'app-2',
      name: 'Other app',
    })
  })

  it.each([undefined, 'existing-app'])(
    'should wait for the app list after a completed import (overwrite: %s)',
    async (appId) => {
      const consoleQuery = await loadConsoleQuery()
      const queryClient = createQueryClient()
      const invalidateQueries = vi
        .spyOn(queryClient, 'invalidateQueries')
        .mockImplementation(() => new Promise(() => {}))
      const mutationOptions = consoleQuery.apps.imports.post.mutationOptions()

      const result = mutationOptions.onSuccess!(
        {
          id: 'import-1',
          status: 'completed',
          app_id: 'app-1',
          current_dsl_version: '',
          imported_dsl_version: '',
          error: '',
        },
        { body: { mode: 'yaml-content', yaml_content: 'app: demo', app_id: appId } },
        undefined,
        createMutationContext(queryClient),
      )

      expect(result).toBeInstanceOf(Promise)
      // Starred and recent apps refresh through the fallback, quota and roster agents through
      // the domains the import declares.
      expect(invalidateQueries.mock.calls.map(([filters]) => filters?.queryKey)).toEqual([
        consoleQuery.apps.get.key(),
      ])
      expect(mutationOptions.meta?.alsoInvalidate).toEqual(['features', 'agent'])
    },
  )

  it('should keep app lists intact while an import awaits confirmation', async () => {
    const consoleQuery = await loadConsoleQuery()
    const queryClient = createQueryClient()
    const invalidateQueries = vi.spyOn(queryClient, 'invalidateQueries')
    const mutationOptions = consoleQuery.apps.imports.post.mutationOptions()

    mutationOptions.onSuccess!(
      {
        id: 'import-1',
        status: 'pending',
        current_dsl_version: '1.0.0',
        imported_dsl_version: '2.0.0',
        error: '',
      },
      { body: { mode: 'yaml-content', yaml_content: 'app: demo' } },
      undefined,
      createMutationContext(queryClient),
    )

    expect(invalidateQueries).not.toHaveBeenCalled()
  })

  it('should keep a star mutation pending until visible app lists synchronize', async () => {
    const consoleQuery = await loadConsoleQuery()
    const queryClient = createQueryClient()
    const invalidationResolvers: Array<() => void> = []
    const invalidateQueries = vi.spyOn(queryClient, 'invalidateQueries').mockImplementation(
      () =>
        new Promise<void>((resolve) => {
          invalidationResolvers.push(resolve)
        }),
    )
    const mutationOptions = consoleQuery.apps.byAppId.star.post.mutationOptions()

    const synchronization = mutationOptions.onSuccess!(
      { result: 'success' },
      { params: { app_id: 'app-1' } },
      undefined,
      createMutationContext(queryClient),
    )
    let synchronized = false
    void Promise.resolve(synchronization).then(() => {
      synchronized = true
    })
    await Promise.resolve()

    expect(synchronized).toBe(false)
    expect(invalidateQueries).toHaveBeenCalledWith({
      queryKey: consoleQuery.apps.get.key(),
    })
    expect(invalidateQueries).toHaveBeenCalledWith({
      queryKey: consoleQuery.apps.starred.get.key(),
    })
    expect(invalidateQueries).toHaveBeenCalledTimes(2)

    invalidationResolvers.forEach((resolve) => resolve())
    await synchronization

    expect(synchronized).toBe(true)
  })

  async function startWorkflowDeletionGuard() {
    const query = await loadConsoleQuery()
    const { isAppDeletingOrDeleted } = await import('@/service/app-deletion')
    const client = createQueryClient()
    const result = createDeferred<void>()
    const mutation = new MutationObserver(client, {
      ...query.apps.byAppId.delete.mutationOptions(),
      mutationFn: () => result.promise,
    })
    const unsubscribe = mutation.subscribe(() => {})
    const appId = 'deleted-from-another-surface'
    const completion = mutation.mutate({ params: { app_id: appId } })
    await vi.waitFor(() => expect(isAppDeletingOrDeleted(appId)).toBe(true))
    unsubscribe()
    return { appId, completion, isAppDeletingOrDeleted, result }
  }

  it('settles the workflow deletion guard after the initiating observer leaves on success', async () => {
    const { appId, completion, isAppDeletingOrDeleted, result } = await startWorkflowDeletionGuard()
    result.resolve()
    await completion
    expect(isAppDeletingOrDeleted(appId)).toBe(true)
  })

  it('clears the workflow deletion guard after the initiating observer leaves on failure', async () => {
    const { appId, completion, isAppDeletingOrDeleted, result } = await startWorkflowDeletionGuard()
    result.reject(new Error('Delete failed'))
    await expect(completion).rejects.toThrow('Delete failed')
    expect(isAppDeletingOrDeleted(appId)).toBe(false)
  })

  it('should wait for deleted app lists to synchronize without waiting for quota', async () => {
    const consoleQuery = await loadConsoleQuery()
    const queryClient = createQueryClient()
    const invalidationResolvers: Array<() => void> = []
    const invalidateQueries = vi
      .spyOn(queryClient, 'invalidateQueries')
      .mockImplementation((filters) => {
        if (JSON.stringify(filters?.queryKey) === JSON.stringify(consoleQuery.features.get.key()))
          return new Promise<void>(() => {})

        return new Promise<void>((resolve) => {
          invalidationResolvers.push(resolve)
        })
      })
    const mutationOptions = consoleQuery.apps.byAppId.delete.mutationOptions()

    const synchronization = mutationOptions.onSuccess!(
      undefined,
      { params: { app_id: 'app-1' } },
      undefined,
      createMutationContext(queryClient),
    )
    let synchronized = false
    void Promise.resolve(synchronization).then(() => {
      synchronized = true
    })
    await Promise.resolve()

    expect(synchronized).toBe(false)
    expect(invalidateQueries).toHaveBeenCalledWith({
      queryKey: consoleQuery.apps.get.key(),
    })
    expect(invalidateQueries).toHaveBeenCalledWith({
      queryKey: consoleQuery.apps.starred.get.key(),
    })
    // Recent apps, quota, and log export results refresh through the fallback, which is never awaited.
    expect(invalidateQueries).toHaveBeenCalledTimes(2)
    expect(mutationOptions.meta?.alsoInvalidate).toEqual([
      'features',
      'workspaces.current.logExports',
    ])

    invalidationResolvers.forEach((resolve) => resolve())
    await synchronization

    expect(synchronized).toBe(true)
  })

  it('should invalidate the owning API key cache after app and dataset mutations', async () => {
    const consoleQuery = await loadConsoleQuery()
    const queryClient = createQueryClient()
    const invalidateQueries = vi
      .spyOn(queryClient, 'invalidateQueries')
      .mockImplementation(() => new Promise(() => {}))
    const context = createMutationContext(queryClient)

    const results = [
      consoleQuery.apps.byResourceId.apiKeys.post.mutationOptions().onSuccess!(
        {
          id: 'app-key-1',
          token: 'app-token',
          type: 'app',
          dataset_ids: [],
          knowledge_space_ids: [],
        },
        { params: { resource_id: 'app-1' } },
        undefined,
        context,
      ),
      consoleQuery.datasets.apiKeys.post.mutationOptions().onSuccess!(
        {
          id: 'dataset-key-1',
          token: 'dataset-token',
          type: 'dataset',
          dataset_ids: [],
          knowledge_space_ids: [],
        },
        { body: {} },
        undefined,
        context,
      ),
      consoleQuery.apps.byResourceId.apiKeys.byApiKeyId.delete.mutationOptions().onSuccess!(
        undefined,
        { params: { resource_id: 'app-1', api_key_id: 'app-key-1' } },
        undefined,
        context,
      ),
      consoleQuery.datasets.apiKeys.byApiKeyId.delete.mutationOptions().onSuccess!(
        undefined,
        { params: { api_key_id: 'dataset-key-1' } },
        undefined,
        context,
      ),
    ]

    // Creates first cancel reads of their list, then write the new key and refresh in the
    // background, so the dialog shows the one-time secret at once; deletes wait for the list
    // the key leaves.
    await expect(results[0]).resolves.toBeUndefined()
    await expect(results[1]).resolves.toBeUndefined()
    for (const result of results.slice(2)) expect(result).toBeInstanceOf(Promise)
    expect(invalidateQueries).toHaveBeenCalledWith({
      queryKey: consoleQuery.apps.byResourceId.apiKeys.get.queryKey({
        input: { params: { resource_id: 'app-1' } },
      }),
    })
    expect(invalidateQueries).toHaveBeenCalledWith({
      queryKey: consoleQuery.datasets.apiKeys.get.key(),
    })
    expect(invalidateQueries).toHaveBeenCalledTimes(4)
  })
})

// Scenario: oRPC mutation defaults own shared Agent roster cache behavior.
describe('consoleQuery agent mutation defaults', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it.each(['creation', 'deletion'])(
    'invalidates agent keys and leaves access status to the fallback after key %s',
    async (operation) => {
      const consoleQuery = await loadConsoleQuery()
      const queryClient = createQueryClient()
      const invalidateQueries = vi.spyOn(queryClient, 'invalidateQueries')
      const context = createMutationContext(queryClient)
      if (operation === 'creation') {
        await consoleQuery.agent.byAgentId.apiKeys.post.mutationOptions().onSuccess!(
          {
            id: 'key-1',
            token: 'app-secret',
            type: 'app',
            dataset_ids: [],
            knowledge_space_ids: [],
          },
          { params: { agent_id: 'agent-1' } },
          undefined,
          context,
        )
      } else {
        await consoleQuery.agent.byAgentId.apiKeys.byApiKeyId.delete.mutationOptions().onSuccess!(
          undefined,
          { params: { agent_id: 'agent-1', api_key_id: 'key-1' } },
          undefined,
          context,
        )
      }
      expect(invalidateQueries).toHaveBeenCalledWith({
        queryKey: consoleQuery.agent.byAgentId.apiKeys.get.queryKey({
          input: { params: { agent_id: 'agent-1' } },
        }),
      })
      expect(invalidateQueries).not.toHaveBeenCalledWith({
        queryKey: consoleQuery.agent.byAgentId.apiAccess.get.queryKey({
          input: { params: { agent_id: 'agent-1' } },
        }),
      })
    },
  )

  it('should wait for the roster list after creating an agent', async () => {
    const consoleQuery = await loadConsoleQuery()
    const queryClient = createQueryClient()
    const invalidateQueries = vi.spyOn(queryClient, 'invalidateQueries')
    const createdAgent = createAgent()

    const mutationOptions = consoleQuery.agent.post.mutationOptions()
    await mutationOptions.onSuccess!(
      createdAgent,
      {
        body: {
          name: createdAgent.name,
          description: createdAgent.description,
          role: createdAgent.role ?? 'Assistant',
        },
      },
      undefined,
      createMutationContext(queryClient),
    )

    expect(invalidateQueries).toHaveBeenCalledWith({
      queryKey: consoleQuery.agent.get.key(),
    })
    // Invite options are in the agent domain and refresh through the fallback.
    expect(invalidateQueries).not.toHaveBeenCalledWith({
      queryKey: consoleQuery.agent.inviteOptions.get.key(),
    })
  })

  it('should cache copied agent detail and wait for the roster list after copying an agent', async () => {
    const consoleQuery = await loadConsoleQuery()
    const queryClient = createQueryClient()
    const invalidateQueries = vi.spyOn(queryClient, 'invalidateQueries')
    const copiedAgent = createAgent({ id: 'copied-agent', name: 'Agent copy' })

    const mutationOptions = consoleQuery.agent.byAgentId.copy.post.mutationOptions()
    await mutationOptions.onSuccess!(
      copiedAgent,
      {
        params: {
          agent_id: 'source-agent',
        },
        body: {},
      },
      undefined,
      createMutationContext(queryClient),
    )

    expect(
      queryClient.getQueryData(
        consoleQuery.agent.byAgentId.get.queryKey({
          input: {
            params: {
              agent_id: copiedAgent.id,
            },
          },
        }),
      ),
    ).toEqual(copiedAgent)
    expect(invalidateQueries).toHaveBeenCalledWith({
      queryKey: consoleQuery.agent.get.key(),
    })
    expect(invalidateQueries).not.toHaveBeenCalledWith({
      queryKey: consoleQuery.agent.inviteOptions.get.key(),
    })
  })

  it('should cache workflow composer state after copying a roster agent into an inline agent', async () => {
    const consoleQuery = await loadConsoleQuery()
    const queryClient = createQueryClient()
    const invalidateQueries = vi.spyOn(queryClient, 'invalidateQueries')
    const composerState = createWorkflowComposerState({
      binding: {
        agent_id: 'inline-agent-1',
        binding_type: 'inline_agent',
        current_snapshot_id: 'inline-snapshot-1',
        id: 'binding-1',
        node_id: 'node-1',
        workflow_id: 'workflow-1',
      },
    })

    const mutationOptions =
      consoleQuery.apps.byAppId.workflows.draft.nodes.byNodeId.agentComposer.copyFromRoster.post.mutationOptions()
    await mutationOptions.onSuccess!(
      composerState,
      {
        params: {
          app_id: 'app-1',
          node_id: 'node-1',
        },
        body: {
          source_agent_id: 'roster-agent-1',
        },
      },
      undefined,
      createMutationContext(queryClient),
    )

    expect(
      queryClient.getQueryData(
        consoleQuery.apps.byAppId.workflows.draft.nodes.byNodeId.agentComposer.get.queryKey({
          input: {
            params: {
              app_id: 'app-1',
              node_id: 'node-1',
            },
          },
        }),
      ),
    ).toEqual(composerState)
    expect(invalidateQueries).not.toHaveBeenCalledWith({
      queryKey: consoleQuery.agent.get.key(),
    })
    expect(invalidateQueries).not.toHaveBeenCalledWith({
      queryKey: consoleQuery.agent.inviteOptions.get.key(),
    })
  })

  it('should cache workflow composer state after saving workflow node composer', async () => {
    const consoleQuery = await loadConsoleQuery()
    const queryClient = createQueryClient()
    const composerState = createWorkflowComposerState({
      binding: {
        agent_id: 'inline-agent-1',
        binding_type: 'inline_agent',
        current_snapshot_id: 'inline-snapshot-1',
        id: 'binding-1',
        node_id: 'node-1',
        workflow_id: 'workflow-1',
      },
    })

    const mutationOptions =
      consoleQuery.apps.byAppId.workflows.draft.nodes.byNodeId.agentComposer.put.mutationOptions()
    await mutationOptions.onSuccess!(
      composerState,
      {
        params: {
          app_id: 'app-1',
          node_id: 'node-1',
        },
        body: {
          variant: 'workflow',
          save_strategy: 'node_job_only',
        },
      },
      undefined,
      createMutationContext(queryClient),
    )

    expect(
      queryClient.getQueryData(
        consoleQuery.apps.byAppId.workflows.draft.nodes.byNodeId.agentComposer.get.queryKey({
          input: {
            params: {
              app_id: 'app-1',
              node_id: 'node-1',
            },
          },
        }),
      ),
    ).toEqual(composerState)
  })

  it('should cache snippet composer state after saving the inline agent', async () => {
    const consoleQuery = await loadConsoleQuery()
    const queryClient = createQueryClient()
    const composerState = createWorkflowComposerState({
      binding: {
        agent_id: 'snippet-inline-agent-1',
        binding_type: 'inline_agent',
        current_snapshot_id: 'snippet-inline-snapshot-1',
        id: 'binding-1',
        node_id: 'node-1',
        workflow_id: 'workflow-1',
      },
    })

    const mutationOptions =
      consoleQuery.snippets.bySnippetId.workflows.draft.nodes.byNodeId.agentComposer.put.mutationOptions()
    await mutationOptions.onSuccess!(
      composerState,
      {
        params: {
          snippet_id: 'snippet-1',
          node_id: 'node-1',
        },
        body: {
          variant: 'workflow',
          save_strategy: 'node_job_only',
        },
      },
      undefined,
      createMutationContext(queryClient),
    )

    expect(
      queryClient.getQueryData(
        consoleQuery.snippets.bySnippetId.workflows.draft.nodes.byNodeId.agentComposer.get.queryKey(
          {
            input: {
              params: {
                snippet_id: 'snippet-1',
                node_id: 'node-1',
              },
            },
          },
        ),
      ),
    ).toEqual(composerState)
  })

  it('should cache workflow composer state and wait for the roster list and saved agent after saving inline agent to roster', async () => {
    const consoleQuery = await loadConsoleQuery()
    const queryClient = createQueryClient()
    const invalidateQueries = vi.spyOn(queryClient, 'invalidateQueries')
    const composerState = createWorkflowComposerState()

    const mutationOptions =
      consoleQuery.apps.byAppId.workflows.draft.nodes.byNodeId.agentComposer.saveToRoster.post.mutationOptions()
    await mutationOptions.onSuccess!(
      composerState,
      {
        params: {
          app_id: 'app-1',
          node_id: 'node-1',
        },
        body: {
          variant: 'workflow',
          save_strategy: 'save_to_roster',
          new_agent_name: 'Saved Agent',
          description: 'Agent description',
          role: 'Assistant',
        },
      },
      undefined,
      createMutationContext(queryClient),
    )

    expect(
      queryClient.getQueryData(
        consoleQuery.apps.byAppId.workflows.draft.nodes.byNodeId.agentComposer.get.queryKey({
          input: {
            params: {
              app_id: 'app-1',
              node_id: 'node-1',
            },
          },
        }),
      ),
    ).toEqual(composerState)
    expect(invalidateQueries).toHaveBeenCalledWith({
      queryKey: consoleQuery.agent.get.key(),
    })
    // Invite options refresh through the fallback for the declared agent domain.
    expect(mutationOptions.meta?.alsoInvalidate).toEqual(['agent'])
    expect(invalidateQueries).toHaveBeenCalledWith({
      queryKey: consoleQuery.agent.byAgentId.get.queryKey({
        input: {
          params: {
            agent_id: 'agent-1',
          },
        },
      }),
    })
  })

  it('should cache snippet composer state and wait for the roster list and saved agent after saving inline agent to roster', async () => {
    const consoleQuery = await loadConsoleQuery()
    const queryClient = createQueryClient()
    const invalidateQueries = vi.spyOn(queryClient, 'invalidateQueries')
    const composerState = createWorkflowComposerState()

    const mutationOptions =
      consoleQuery.snippets.bySnippetId.workflows.draft.nodes.byNodeId.agentComposer.saveToRoster.post.mutationOptions()
    await mutationOptions.onSuccess!(
      composerState,
      {
        params: {
          snippet_id: 'snippet-1',
          node_id: 'node-1',
        },
        body: {
          variant: 'workflow',
          save_strategy: 'save_to_roster',
          new_agent_name: 'Saved Agent',
          description: 'Agent description',
          role: 'Assistant',
        },
      },
      undefined,
      createMutationContext(queryClient),
    )

    expect(
      queryClient.getQueryData(
        consoleQuery.snippets.bySnippetId.workflows.draft.nodes.byNodeId.agentComposer.get.queryKey(
          {
            input: {
              params: {
                snippet_id: 'snippet-1',
                node_id: 'node-1',
              },
            },
          },
        ),
      ),
    ).toEqual(composerState)
    expect(invalidateQueries).toHaveBeenCalledWith({
      queryKey: consoleQuery.agent.get.key(),
    })
    // Invite options refresh through the fallback for the declared agent domain.
    expect(mutationOptions.meta?.alsoInvalidate).toEqual(['agent'])
    expect(invalidateQueries).toHaveBeenCalledWith({
      queryKey: consoleQuery.agent.byAgentId.get.queryKey({
        input: {
          params: {
            agent_id: 'agent-1',
          },
        },
      }),
    })
  })

  it.each([true, false])(
    'preserves roster publication and reference data when renaming an agent with published state %s',
    async (isPublished) => {
      const consoleQuery = await loadConsoleQuery()
      const queryClient = createQueryClient()
      const agent = {
        ...createAgent(),
        active_config_is_published: isPublished,
        hidden_app_backed: false,
        is_starred: false,
        published_reference_count: 1,
        published_references: [{ app_id: 'workflow-1', app_name: 'Research Workflow' }],
      }
      const otherAgent = {
        ...createAgent({ id: 'agent-2', name: 'Other Agent' }),
        active_config_is_published: false,
        hidden_app_backed: false,
        is_starred: false,
        published_reference_count: 0,
      }
      const rosterPage = {
        data: [agent, otherAgent],
        has_more: false,
        limit: 30,
        page: 1,
        publication_counts: { drafts: isPublished ? 1 : 2, published: isPublished ? 1 : 0 },
        total: 2,
      } satisfies AgentAppPagination
      const listQueryKey = consoleQuery.agent.get.queryKey({
        input: { query: { page: 1, limit: 30 } },
      })
      const infiniteQueryKey = consoleQuery.agent.get.infiniteOptions({
        input: (pageParam) => ({ query: { page: Number(pageParam), limit: 30 } }),
        initialPageParam: 1,
        getNextPageParam: (lastPage) => (lastPage.has_more ? lastPage.page + 1 : undefined),
      }).queryKey
      queryClient.setQueryData(listQueryKey, rosterPage)
      queryClient.setQueryData(infiniteQueryKey, { pages: [rosterPage], pageParams: [1] })
      const updatedAgent = createAgent({ name: 'Updated Agent' })

      await consoleQuery.agent.byAgentId.put.mutationOptions().onSuccess!(
        updatedAgent,
        { params: { agent_id: agent.id }, body: { name: updatedAgent.name } },
        undefined,
        createMutationContext(queryClient),
      )

      const expectedPage = {
        ...rosterPage,
        data: [{ ...agent, name: updatedAgent.name }, otherAgent],
      }
      expect(queryClient.getQueryData(listQueryKey)).toEqual(expectedPage)
      expect(queryClient.getQueryData(infiniteQueryKey)).toEqual({
        pages: [expectedPage],
        pageParams: [1],
      })
      expect(
        queryClient.getQueryData(
          consoleQuery.agent.byAgentId.get.queryKey({
            input: { params: { agent_id: agent.id } },
          }),
        ),
      ).toEqual(updatedAgent)
    },
  )

  it('should leave invite option lists to the fallback after updating an agent', async () => {
    const consoleQuery = await loadConsoleQuery()
    const queryClient = createQueryClient()
    const invalidateQueries = vi.spyOn(queryClient, 'invalidateQueries')
    const updatedAgent = createAgent({ name: 'Updated Agent' })

    const mutationOptions = consoleQuery.agent.byAgentId.put.mutationOptions()
    await mutationOptions.onSuccess!(
      updatedAgent,
      {
        params: {
          agent_id: updatedAgent.id,
        },
        body: {
          name: updatedAgent.name,
          role: updatedAgent.role ?? 'Assistant',
        },
      },
      undefined,
      createMutationContext(queryClient),
    )

    expect(invalidateQueries).not.toHaveBeenCalledWith({
      queryKey: consoleQuery.agent.inviteOptions.get.key(),
    })
  })

  it('refreshes visible agent icons without clearing them and drops inactive invite lists on publication', async () => {
    const consoleQuery = await loadConsoleQuery()
    const queryClient = createQueryClient()
    const invalidateQueries = vi.spyOn(queryClient, 'invalidateQueries')
    const removeQueries = vi.spyOn(queryClient, 'removeQueries')
    const inviteOptionsQueryKey = consoleQuery.agent.inviteOptions.get.queryKey({
      input: {
        query: {
          app_id: 'app-1',
          limit: 8,
          page: 1,
        },
      },
    })
    queryClient.setQueryData(inviteOptionsQueryKey, {
      data: [
        {
          active_config_is_published: true,
          active_config_snapshot: null,
          active_config_snapshot_id: 'snapshot-1',
          agent_kind: 'dify_agent',
          app_id: null,
          archived_at: null,
          archived_by: null,
          created_at: 1,
          created_by: null,
          description: 'Agent description',
          existing_node_ids: [],
          hidden_app_backed: false,
          icon: null,
          icon_background: null,
          icon_type: null,
          id: 'agent-1',
          in_current_workflow_count: 0,
          is_in_current_workflow: false,
          name: 'Agent',
          published_node_reference_count: 0,
          published_reference_count: 0,
          published_references: [],
          role: '',
          scope: 'roster',
          source: 'workflow',
          status: 'active',
          updated_at: 1,
          updated_by: null,
          workflow_id: null,
          workflow_node_id: null,
        },
      ],
      has_more: false,
      limit: 8,
      page: 1,
      total: 1,
    })
    const visibleOptions = consoleQuery.agent.inviteOptions.get.queryOptions({
      input: { query: { limit: 100 } },
      staleTime: Infinity,
    })
    const initial = queryClient.getQueryData(inviteOptionsQueryKey)
    assert.isDefined(initial)
    const retained = { ...initial, data: initial.data.map((agent) => ({ ...agent, icon: '🦊' })) }
    const refresh = createDeferred<typeof initial>()
    queryClient.setQueryData(visibleOptions.queryKey, retained)
    const observer = new QueryObserver(queryClient, {
      ...visibleOptions,
      queryFn: () => refresh.promise,
    })
    onTestFinished(observer.subscribe(() => {}))
    const composerQueryKey = consoleQuery.agent.byAgentId.composer.get.queryKey({
      input: {
        params: {
          agent_id: 'agent-1',
        },
      },
    })
    queryClient.setQueryData(
      composerQueryKey,
      createComposerState({
        active_config_snapshot: {
          id: 'snapshot-previous',
          version: 1,
        },
        agent_soul: {
          config_note: 'Keep the cached composer state',
          schema_version: 1,
        },
      }),
    )
    const publishResponse = createAgentPublishResponse({
      active_config_snapshot: {
        id: 'snapshot-2',
        version: 2,
      },
      active_config_snapshot_id: 'snapshot-2',
      draft: {
        agent_id: 'agent-1',
        draft_type: 'draft',
        id: 'draft-1',
        updated_at: 1710000300,
      },
    })

    const mutationOptions = consoleQuery.agent.byAgentId.publish.post.mutationOptions()
    await mutationOptions.onSuccess!(
      publishResponse,
      {
        params: {
          agent_id: 'agent-1',
        },
        body: {},
      },
      undefined,
      createMutationContext(queryClient),
    )

    expect(invalidateQueries).not.toHaveBeenCalledWith({
      queryKey: consoleQuery.agent.get.key(),
    })
    expect(invalidateQueries).toHaveBeenCalledWith({
      queryKey: consoleQuery.agent.inviteOptions.get.key(),
    })
    expect(queryClient.getQueryData(inviteOptionsQueryKey)).toBeUndefined()
    expect(queryClient.getQueryData(visibleOptions.queryKey)).toEqual(retained)
    refresh.resolve(initial)
    await expect.poll(() => queryClient.getQueryData(visibleOptions.queryKey)).toEqual(initial)
    expect(removeQueries).toHaveBeenCalledWith({
      queryKey: consoleQuery.agent.inviteOptions.get.key(),
      type: 'inactive',
    })
    expect(queryClient.getQueryData(composerQueryKey)).toEqual(
      expect.objectContaining({
        active_config_is_published: true,
        active_config_snapshot: publishResponse.active_config_snapshot,
        agent_soul: {
          config_note: 'Keep the cached composer state',
          schema_version: 1,
        },
        draft: publishResponse.draft,
      }),
    )
  })

  it('should invalidate roster list but keep invite options stable after saving an agent draft', async () => {
    const consoleQuery = await loadConsoleQuery()
    const queryClient = createQueryClient()
    const invalidateQueries = vi.spyOn(queryClient, 'invalidateQueries')
    const composerQueryKey = consoleQuery.agent.byAgentId.composer.get.queryKey({
      input: {
        params: {
          agent_id: 'agent-1',
        },
      },
    })
    const savedComposerState = createComposerState({
      agent_soul: {
        config_note: 'Saved composer state',
        schema_version: 1,
      },
    })

    const mutationOptions = consoleQuery.agent.byAgentId.composer.put.mutationOptions()
    await mutationOptions.onSuccess!(
      savedComposerState,
      {
        params: {
          agent_id: 'agent-1',
        },
        body: {
          variant: 'agent_app',
          save_strategy: 'save_to_current_version',
          agent_soul: {
            schema_version: 1,
          },
        },
      },
      undefined,
      createMutationContext(queryClient),
    )

    expect(invalidateQueries).toHaveBeenCalledWith({
      queryKey: consoleQuery.agent.get.key(),
    })
    expect(invalidateQueries).not.toHaveBeenCalledWith({
      queryKey: consoleQuery.agent.inviteOptions.get.key(),
    })
    expect(queryClient.getQueryData(composerQueryKey)).toEqual(savedComposerState)
  })

  it.each([
    { scenario: 'an added candidate', changed: true },
    { scenario: 'a prompt-only edit', changed: false },
  ])(
    'refreshes exact Call agent references only if the candidate list changed ($scenario)',
    async ({ changed }) => {
      const consoleQuery = await loadConsoleQuery()
      const queryClient = createQueryClient()
      const params = { agent_id: 'agent-1' }
      const composer = consoleQuery.agent.byAgentId.composer
      const composerKey = composer.get.queryKey({ input: { params } })
      const references = composer.callAgents.references.get
      const referencesKey = references.queryKey({ input: { params } })
      const otherReferencesKey = references.queryKey({ input: { params: { agent_id: 'agent-3' } } })
      const existing = { kind: 'dify', agent_id: 'agent-2' } as const
      const added = { kind: 'external', agent_id: 'agent-4' } as const
      const initialReferences = {
        items: [
          { target: { kind: existing.kind, id: existing.agent_id }, state: 'available' as const },
        ],
      }
      const refreshedReferences = {
        items: [
          ...initialReferences.items,
          { target: { kind: added.kind, id: added.agent_id }, state: 'available' as const },
        ],
      }
      const loadReferences = vi.fn(async () => refreshedReferences)
      queryClient.setQueryData(referencesKey, initialReferences)
      queryClient.setQueryData(otherReferencesKey, { items: [] })
      const originalSoul = { ...createComposerState().agent_soul, call_agents: [existing] }
      queryClient.setQueryData(composerKey, createComposerState({ agent_soul: originalSoul }))
      const observer = new QueryObserver(queryClient, {
        ...references.queryOptions({ input: { params } }),
        staleTime: Infinity,
        queryFn: loadReferences,
      })
      onTestFinished(observer.subscribe(() => {}))

      const saved = createComposerState({
        agent_soul: {
          ...originalSoul,
          prompt: { system_prompt: 'New prompt' },
          call_agents: changed ? [existing, added] : [{ ...existing }],
        },
      })
      await composer.put.mutationOptions().onSuccess!(
        saved,
        {
          params,
          body: { variant: 'agent_app', save_strategy: 'save_to_current_version', agent_soul: {} },
        },
        undefined,
        createMutationContext(queryClient),
      )

      expect(queryClient.getQueryData(composerKey)).toEqual(saved)
      expect(queryClient.getQueryState(otherReferencesKey)?.isInvalidated).toBe(false)
      await expect
        .poll(() => queryClient.getQueryData(referencesKey))
        .toEqual(changed ? refreshedReferences : initialReferences)
      expect(loadReferences).toHaveBeenCalledTimes(changed ? 1 : 0)
    },
  )

  it('should clear deleted agent queries and declare tag catalogs and log export results for the fallback', async () => {
    const consoleQuery = await loadConsoleQuery()
    const queryClient = createQueryClient()
    const invalidateQueries = vi.spyOn(queryClient, 'invalidateQueries')
    const deletedAgent = createAgent()
    const otherAgent = createAgent({ id: 'agent-2' })
    const deletedAgentDetailQueryKey = consoleQuery.agent.byAgentId.get.queryKey({
      input: {
        params: {
          agent_id: deletedAgent.id,
        },
      },
    })
    const deletedAgentComposerQueryKey = consoleQuery.agent.byAgentId.composer.get.queryKey({
      input: {
        params: {
          agent_id: deletedAgent.id,
        },
      },
    })
    const otherAgentDetailQueryKey = consoleQuery.agent.byAgentId.get.queryKey({
      input: {
        params: {
          agent_id: otherAgent.id,
        },
      },
    })
    queryClient.setQueryData(deletedAgentDetailQueryKey, deletedAgent)
    queryClient.setQueryData(deletedAgentComposerQueryKey, createComposerState())
    queryClient.setQueryData(otherAgentDetailQueryKey, otherAgent)

    const mutationOptions = consoleQuery.agent.byAgentId.delete.mutationOptions()
    await mutationOptions.onSuccess!(
      {},
      {
        params: {
          agent_id: deletedAgent.id,
        },
      },
      undefined,
      createMutationContext(queryClient),
    )

    // Invite options refresh through the fallback; the agent's tags lose their usage.
    expect(invalidateQueries).not.toHaveBeenCalledWith({
      queryKey: consoleQuery.agent.inviteOptions.get.key(),
    })
    expect(mutationOptions.meta?.alsoInvalidate).toEqual(['tags', 'workspaces.current.logExports'])
    expect(queryClient.getQueryData(deletedAgentDetailQueryKey)).toBeUndefined()
    expect(queryClient.getQueryData(deletedAgentComposerQueryKey)).toBeUndefined()
    expect(queryClient.getQueryData(otherAgentDetailQueryKey)).toEqual(otherAgent)
  })
})

// Scenario: oRPC mutation defaults own shared Web app access cache behavior.
describe('consoleQuery Web app access mutation defaults', () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('should invalidate access data, app and Agent details after updating Web app access', async () => {
    const consoleQuery = await loadConsoleQuery()
    const queryClient = createQueryClient()
    const invalidateQueries = vi.spyOn(queryClient, 'invalidateQueries')

    const mutationOptions = consoleQuery.apps.byAppId.webappAccess.put.mutationOptions()
    await mutationOptions.onSuccess!(
      { result: 'success' },
      {
        params: { app_id: 'app-1' },
        body: { access_mode: 'private' },
      },
      undefined,
      createMutationContext(queryClient),
    )

    expect(invalidateQueries).toHaveBeenCalledWith({
      queryKey: consoleQuery.enterprise.webAppAuth.getWebAppAccessMode.key(),
    })
    expect(invalidateQueries).toHaveBeenCalledWith({
      queryKey: consoleQuery.apps.byAppId.webappAccess.subjects.get.key(),
    })
    expect(invalidateQueries).toHaveBeenCalledWith({
      queryKey: consoleQuery.apps.byAppId.get.key(),
    })
    expect(invalidateQueries).toHaveBeenCalledWith({
      queryKey: consoleQuery.agent.byAgentId.get.key(),
    })
    // App lists refresh through the fallback for the mutation's own domain.
    expect(invalidateQueries).not.toHaveBeenCalledWith({
      queryKey: consoleQuery.apps.get.key(),
    })
  })

  it('should wait for the app detail before finishing a Web app access update', async () => {
    const consoleQuery = await loadConsoleQuery()
    const queryClient = createQueryClient()
    const appDetailKey = JSON.stringify(consoleQuery.apps.byAppId.get.key())
    let resolveAppDetail!: () => void
    vi.spyOn(queryClient, 'invalidateQueries').mockImplementation((filters) =>
      JSON.stringify(filters?.queryKey) === appDetailKey
        ? new Promise<void>((resolve) => {
            resolveAppDetail = resolve
          })
        : Promise.resolve(),
    )

    let finished = false
    const update = Promise.resolve(
      consoleQuery.apps.byAppId.webappAccess.put.mutationOptions().onSuccess!(
        { result: 'success' },
        { params: { app_id: 'app-1' }, body: { access_mode: 'private' } },
        undefined,
        createMutationContext(queryClient),
      ),
    ).then(() => {
      finished = true
    })
    await new Promise((resolve) => setTimeout(resolve, 0))
    expect(finished).toBe(false)

    resolveAppDetail()
    await update
    expect(finished).toBe(true)
  })
})

describe('consoleQuery App Deploy cache behavior', () => {
  it.each([
    ['api', 'active'],
    ['site', 'active'],
    ['api', 'reopened'],
    ['site', 'reopened'],
  ] as const)(
    'keeps the saved %s switch in %s deployment reads when refreshing fails',
    async (accessPoint, view) => {
      const consoleQuery = await loadConsoleQuery()
      const client = createQueryClient({
        defaultOptions: { queries: { staleTime: Infinity, retry: false } },
      })
      const params = { app_id: 'app-1', environment_id: 'staging' }
      const staging = {
        deployment_id: 'deployment-staging',
        environment: {
          id: 'staging',
          display_name: 'Staging',
          description: '',
          status: 'ENVIRONMENT_STATUS_READY' as const,
        },
        access: { enable_api: true, enable_site: true },
      }
      const production = {
        ...staging,
        deployment_id: 'deployment-production',
        environment: { ...staging.environment, id: 'production' },
      }
      const deployments = consoleQuery.enterprise.appDeploy.deploymentService
      const list = deployments.listEnvironmentDeployments.queryOptions({
        input: { params: { app_id: params.app_id } },
        queryFn: async () => {
          throw new Error('Deployment list unavailable')
        },
      })
      const detail = deployments.getEnvironmentDeployment.queryOptions({
        input: { params },
        queryFn: async () => {
          throw new Error('Deployment detail unavailable')
        },
      })
      const otherApp = deployments.listEnvironmentDeployments.queryOptions({
        input: { params: { app_id: 'app-2' } },
      })
      const otherEnvironment = deployments.getEnvironmentDeployment.queryOptions({
        input: { params: { ...params, environment_id: 'production' } },
      })
      client.setQueryData(list.queryKey, { environment_deployments: [staging, production] })
      client.setQueryData(detail.queryKey, { environment_deployment: staging })
      client.setQueryData(otherApp.queryKey, { environment_deployments: [staging] })
      client.setQueryData(otherEnvironment.queryKey, { environment_deployment: production })
      const listObserver = new QueryObserver(client, list)
      const detailObserver = new QueryObserver(client, detail)
      const unsubscribe =
        view === 'active'
          ? [listObserver.subscribe(() => {}), detailObserver.subscribe(() => {})]
          : []

      try {
        const access = consoleQuery.enterprise.appDeploy.accessService
        const savedApi = {
          enabled: false,
          base_url: 'https://api.example.com/v1',
          api_key_count: 1,
        }
        const savedSite = {
          enabled: false,
          code: 'site-1',
          app_base_url: 'https://app.example.com',
          access_mode: 'public',
        }
        const accessTarget =
          accessPoint === 'api'
            ? {
                saved: savedApi,
                runMutation: () =>
                  new MutationObserver(
                    client,
                    access.updateEnvironmentApi.mutationOptions({
                      mutationFn: async () => savedApi,
                    }),
                  ).mutate({ params, body: { enabled: false } }),
                queryKey: access.getEnvironmentApi.queryOptions({ input: { params } }).queryKey,
              }
            : {
                saved: savedSite,
                runMutation: () =>
                  new MutationObserver(
                    client,
                    access.updateEnvironmentSite.mutationOptions({
                      mutationFn: async () => savedSite,
                    }),
                  ).mutate({ params, body: { enabled: false } }),
                queryKey: access.getEnvironmentSite.queryOptions({ input: { params } }).queryKey,
              }

        await accessTarget.runMutation()
        expect(client.getQueryData(accessTarget.queryKey)).toEqual(accessTarget.saved)

        if (view === 'reopened') {
          unsubscribe.push(
            listObserver.subscribe(() => {}),
            detailObserver.subscribe(() => {}),
          )
          await Promise.all([
            listObserver.refetch({ cancelRefetch: false }),
            detailObserver.refetch({ cancelRefetch: false }),
          ])
        }

        const savedDeployment = {
          ...staging,
          access: { enable_api: accessPoint !== 'api', enable_site: accessPoint !== 'site' },
        }
        expect(listObserver.getCurrentResult()).toMatchObject({
          isRefetchError: true,
          data: { environment_deployments: [savedDeployment, production] },
        })
        expect(detailObserver.getCurrentResult()).toMatchObject({
          isRefetchError: true,
          data: { environment_deployment: savedDeployment },
        })
        expect(client.getQueryData(otherApp.queryKey)).toEqual({
          environment_deployments: [staging],
        })
        expect(client.getQueryData(otherEnvironment.queryKey)).toEqual({
          environment_deployment: production,
        })
      } finally {
        unsubscribe.forEach((stop) => stop())
        client.clear()
      }
    },
  )

  it.each(['create', 'delete'] as const)(
    'refreshes environment keys and, through the fallback, their count after %s',
    async (action) => {
      const consoleQuery = await loadConsoleQuery()
      const client = createQueryClientWithFallback({
        defaultOptions: { queries: { staleTime: Infinity } },
      })
      const params = { app_id: 'app-1', environment_id: 'staging' }
      const key = { created_at: 1, id: 'key-1', token: 'secret', type: 'api' }
      let keys = action === 'create' ? [] : [key]
      const list = {
        ...consoleQuery.enterprise.appDeploy.accessService.listEnvironmentApiKeys.queryOptions({
          input: { params },
        }),
        queryFn: async () => ({ data: keys }),
      }
      const summary = {
        ...consoleQuery.enterprise.appDeploy.accessService.getEnvironmentApi.queryOptions({
          input: { params },
        }),
        queryFn: async () => ({
          enabled: true,
          base_url: 'https://api.example.com/v1',
          api_key_count: keys.length,
        }),
      }
      await Promise.all([client.query(list), client.query(summary)])
      await nextMillisecond()

      if (action === 'create') {
        const mutation = new MutationObserver(client, {
          ...consoleQuery.enterprise.appDeploy.accessService.createEnvironmentApiKey.mutationOptions(),
          mutationFn: async () => {
            keys = [key]
            return key
          },
        })
        await mutation.mutate({ params })
      } else {
        const mutation = new MutationObserver(client, {
          ...consoleQuery.enterprise.appDeploy.accessService.deleteEnvironmentApiKey.mutationOptions(),
          mutationFn: async () => {
            keys = []
            return {}
          },
        })
        await mutation.mutate({ params: { ...params, api_key_id: key.id } })
      }

      expect((await client.query(list)).data).toEqual(keys)
      await vi.waitFor(() =>
        expect(client.getQueryState(summary.queryKey)?.isInvalidated).toBe(true),
      )
      expect((await client.query(summary)).api_key_count).toBe(keys.length)
    },
  )

  it.each(['deploy', 'undeploy'] as const)(
    'refreshes deployment reads and, through the fallback, app environments after %s',
    async (action) => {
      const consoleQuery = await loadConsoleQuery()
      const client = createQueryClientWithFallback({
        defaultOptions: { queries: { staleTime: Infinity } },
      })
      const params = { app_id: 'app-1', environment_id: 'staging', workflow_id: 'workflow-1' }
      const environment = {
        id: 'staging',
        display_name: 'Staging',
        description: '',
        status: 'ENVIRONMENT_STATUS_READY' as const,
      }
      const deployment = { environment, access: { enable_api: true, enable_site: true } }
      const readList = vi.fn(async () => ({ environment_deployments: [deployment] }))
      const readDetail = vi.fn(async () => ({ environment_deployment: deployment }))
      const readEnvironments = vi.fn(async () => ({ data: [environment] }))
      const list = {
        ...consoleQuery.enterprise.appDeploy.deploymentService.listEnvironmentDeployments.queryOptions(
          { input: { params: { app_id: params.app_id } } },
        ),
        queryFn: readList,
      }
      const detail = {
        ...consoleQuery.enterprise.appDeploy.deploymentService.getEnvironmentDeployment.queryOptions(
          { input: { params: { app_id: params.app_id, environment_id: params.environment_id } } },
        ),
        queryFn: readDetail,
      }
      const environments = {
        ...consoleQuery.enterprise.appDeploy.deploymentService.listAppEnvironments.queryOptions({
          input: { params: { app_id: params.app_id } },
        }),
        queryFn: readEnvironments,
      }
      await Promise.all([client.query(list), client.query(detail), client.query(environments)])
      await nextMillisecond()
      const response = {
        operation: {
          id: 'operation-1',
          status: 'DEPLOYMENT_OPERATION_STATUS_IN_PROGRESS' as const,
          type: 'DEPLOYMENT_OPERATION_TYPE_DEPLOY' as const,
        },
      }

      if (action === 'deploy') {
        await new MutationObserver(client, {
          ...consoleQuery.enterprise.appDeploy.deploymentService.deployWorkflow.mutationOptions(),
          mutationFn: async () => response,
        }).mutate({ params, body: { environment_variable_groups: [] } })
      } else {
        await new MutationObserver(client, {
          ...consoleQuery.enterprise.appDeploy.deploymentService.undeployWorkflow.mutationOptions(),
          mutationFn: async () => ({
            operation: {
              ...response.operation,
              type: 'DEPLOYMENT_OPERATION_TYPE_UNDEPLOY' as const,
            },
          }),
        }).mutate({ params })
      }

      await vi.waitFor(() =>
        expect(client.getQueryState(environments.queryKey)?.isInvalidated).toBe(true),
      )
      await Promise.all([client.query(list), client.query(detail), client.query(environments)])
      expect(readList).toHaveBeenCalledTimes(2)
      expect(readDetail).toHaveBeenCalledTimes(2)
      // Every deployment write refreshes the deploy service's reads in the background.
      expect(readEnvironments).toHaveBeenCalledTimes(2)
    },
  )
})

// Scenario: oRPC mutation defaults own shared tag cache behavior.
describe('consoleQuery tag mutation defaults', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('should add created tags to the matching list query cache', async () => {
    const consoleQuery = await loadConsoleQuery()
    const queryClient = createQueryClient()
    const appListKey = consoleQuery.tags.get.queryKey({
      input: {
        query: {
          type: 'app',
        },
      },
    })
    const knowledgeListKey = consoleQuery.tags.get.queryKey({
      input: {
        query: {
          type: 'knowledge',
        },
      },
    })
    const existingAppTag = createTag({ id: 'tag-1', name: 'Existing' })
    const existingKnowledgeTag = createTag({
      id: 'knowledge-tag-1',
      name: 'Knowledge',
      type: 'knowledge',
    })
    const createdTag = createTag({ id: 'tag-2', name: 'Created' })

    queryClient.setQueryData(appListKey, [existingAppTag])
    queryClient.setQueryData(knowledgeListKey, [existingKnowledgeTag])

    const mutationOptions = consoleQuery.tags.post.mutationOptions()
    await mutationOptions.onSuccess!(
      createdTag,
      {
        body: {
          name: createdTag.name,
          type: 'app',
        },
      },
      undefined,
      createMutationContext(queryClient),
    )

    expect(queryClient.getQueryData(appListKey)).toEqual([createdTag, existingAppTag])
    expect(queryClient.getQueryData(knowledgeListKey)).toEqual([existingKnowledgeTag])
  })

  it('should update matching tags across cached list queries', async () => {
    const consoleQuery = await loadConsoleQuery()
    const queryClient = createQueryClient()
    const appListKey = consoleQuery.tags.get.queryKey({
      input: {
        query: {
          type: 'app',
        },
      },
    })
    const knowledgeListKey = consoleQuery.tags.get.queryKey({
      input: {
        query: {
          type: 'knowledge',
        },
      },
    })
    const targetTag = createTag({ id: 'tag-1', name: 'Before' })
    const otherTag = createTag({ id: 'tag-2', name: 'Other' })
    const knowledgeTag = createTag({
      id: 'knowledge-tag-1',
      name: 'Knowledge',
      type: 'knowledge',
    })

    queryClient.setQueryData(appListKey, [targetTag, otherTag])
    queryClient.setQueryData(knowledgeListKey, [knowledgeTag])

    const updatedTag = createTag({
      ...targetTag,
      name: 'After',
      binding_count: '5',
    })
    const mutationOptions = consoleQuery.tags.byTagId.patch.mutationOptions()
    const invalidateQueries = vi.spyOn(queryClient, 'invalidateQueries')
    await mutationOptions.onSuccess!(
      updatedTag,
      {
        params: {
          tag_id: targetTag.id,
        },
        body: {
          name: 'Ignored Client Name',
        },
      },
      undefined,
      createMutationContext(queryClient),
    )

    expect(queryClient.getQueryData(appListKey)).toEqual([updatedTag, otherTag])
    expect(queryClient.getQueryData(knowledgeListKey)).toEqual([knowledgeTag])
    // Tagged resources refresh through the fallback for the declared domains.
    expect(invalidateQueries).not.toHaveBeenCalled()
    expect(mutationOptions.meta?.alsoInvalidate).toEqual(
      expect.arrayContaining(['apps', 'agent', 'datasets']),
    )
  })

  it('should remove deleted tags across cached list queries', async () => {
    const consoleQuery = await loadConsoleQuery()
    const queryClient = createQueryClient()
    const appListKey = consoleQuery.tags.get.queryKey({
      input: {
        query: {
          type: 'app',
        },
      },
    })
    const knowledgeListKey = consoleQuery.tags.get.queryKey({
      input: {
        query: {
          type: 'knowledge',
        },
      },
    })
    const deletedTag = createTag({ id: 'tag-1', name: 'Delete me' })
    const remainingTag = createTag({ id: 'tag-2', name: 'Keep me' })
    const knowledgeTag = createTag({
      id: 'knowledge-tag-1',
      name: 'Knowledge',
      type: 'knowledge',
    })

    queryClient.setQueryData(appListKey, [deletedTag, remainingTag])
    queryClient.setQueryData(knowledgeListKey, [knowledgeTag])

    const mutationOptions = consoleQuery.tags.byTagId.delete.mutationOptions()
    const invalidateQueries = vi.spyOn(queryClient, 'invalidateQueries')
    await mutationOptions.onSuccess!(
      undefined,
      {
        params: {
          tag_id: deletedTag.id,
        },
      },
      undefined,
      createMutationContext(queryClient),
    )

    expect(queryClient.getQueryData(appListKey)).toEqual([remainingTag])
    expect(queryClient.getQueryData(knowledgeListKey)).toEqual([knowledgeTag])
    // Tagged resources refresh through the fallback for the declared domains.
    expect(invalidateQueries).not.toHaveBeenCalled()
    expect(mutationOptions.meta?.alsoInvalidate).toEqual(
      expect.arrayContaining(['apps', 'agent', 'datasets']),
    )
  })
})

// Scenario: oRPC mutation defaults own shared API Extension cache behavior.
describe('consoleQuery apiBasedExtension mutation defaults', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('should add created API Extension to the list query cache', async () => {
    const consoleQuery = await loadConsoleQuery()
    const queryClient = createQueryClient()
    const listKey = consoleQuery.apiBasedExtension.get.queryKey()
    const existingExtension = createApiBasedExtension({ id: 'extension-1', name: 'Existing' })
    const createdExtension = createApiBasedExtension({ id: 'extension-2', name: 'Created' })

    queryClient.setQueryData(listKey, [existingExtension])

    const mutationOptions = consoleQuery.apiBasedExtension.post.mutationOptions()
    await mutationOptions.onSuccess!(
      createdExtension,
      {
        body: {
          name: createdExtension.name,
          api_endpoint: createdExtension.api_endpoint,
          api_key: createdExtension.api_key,
        },
      },
      undefined,
      createMutationContext(queryClient),
    )

    expect(queryClient.getQueryData(listKey)).toEqual([createdExtension, existingExtension])
  })

  it('should update matching API Extension in the list query cache', async () => {
    const consoleQuery = await loadConsoleQuery()
    const queryClient = createQueryClient()
    const listKey = consoleQuery.apiBasedExtension.get.queryKey()
    const targetExtension = createApiBasedExtension({ id: 'extension-1', name: 'Before' })
    const otherExtension = createApiBasedExtension({ id: 'extension-2', name: 'Other' })
    const updatedExtension = createApiBasedExtension({ ...targetExtension, name: 'After' })

    queryClient.setQueryData(listKey, [targetExtension, otherExtension])

    const mutationOptions = consoleQuery.apiBasedExtension.byId.post.mutationOptions()
    await mutationOptions.onSuccess!(
      updatedExtension,
      {
        params: {
          id: targetExtension.id,
        },
        body: {
          name: 'Ignored Client Name',
          api_endpoint: targetExtension.api_endpoint,
          api_key: '[__HIDDEN__]',
        },
      },
      undefined,
      createMutationContext(queryClient),
    )

    expect(queryClient.getQueryData(listKey)).toEqual([updatedExtension, otherExtension])
  })

  it('should remove deleted API Extension from the list query cache', async () => {
    const consoleQuery = await loadConsoleQuery()
    const queryClient = createQueryClient()
    const listKey = consoleQuery.apiBasedExtension.get.queryKey()
    const deletedExtension = createApiBasedExtension({ id: 'extension-1', name: 'Delete me' })
    const remainingExtension = createApiBasedExtension({ id: 'extension-2', name: 'Keep me' })

    queryClient.setQueryData(listKey, [deletedExtension, remainingExtension])

    const mutationOptions = consoleQuery.apiBasedExtension.byId.delete.mutationOptions()
    await mutationOptions.onSuccess!(
      {},
      {
        params: {
          id: deletedExtension.id,
        },
      },
      undefined,
      createMutationContext(queryClient),
    )

    expect(queryClient.getQueryData(listKey)).toEqual([remainingExtension])
  })
})

describe('workspace skill deletion cache', () => {
  it.each([true, false])(
    'refreshes agent bindings through the fallback after deletion (active: %s)',
    async (active) => {
      const consoleQuery = await loadConsoleQuery()
      const client = createQueryClientWithFallback({
        defaultOptions: { queries: { staleTime: Infinity, retry: false } },
      })
      const input = { params: { agent_id: 'agent-1' } }
      const queryKey = consoleQuery.workspaces.current.agents.byAgentId.skills.get.queryKey({
        input,
      })
      const previousBindings = { agent_id: 'agent-1', skill_ids: ['skill-1'], data: [] }
      const emptyBindings = { agent_id: 'agent-1', skill_ids: [], data: [] }
      client.setQueryData(queryKey, previousBindings)
      const queryFn = vi.fn(async () => emptyBindings)
      const observer = new QueryObserver(client, { queryKey, queryFn })
      let unsubscribe = active ? observer.subscribe(() => {}) : undefined
      await nextMillisecond()
      const onSuccess = vi.fn()
      const mutation = new MutationObserver(
        client,
        consoleQuery.workspaces.current.skills.bySkillId.delete.mutationOptions({
          mutationFn: async () => ({ id: 'skill-1', deleted: true }),
          onSuccess,
        }),
      )

      try {
        await mutation.mutate({
          params: { skill_id: 'skill-1' },
          body: { confirmation_name: 'Skill' },
        })
        if (!active) unsubscribe = observer.subscribe(() => {})
        await vi.waitFor(() => expect(observer.getCurrentResult().data).toEqual(emptyBindings))
        expect(queryFn).toHaveBeenCalledTimes(1)
        expect(onSuccess).toHaveBeenCalledTimes(1)
      } finally {
        unsubscribe?.()
        client.clear()
      }
    },
  )

  it('preserves cached bindings when deletion fails', async () => {
    const consoleQuery = await loadConsoleQuery()
    const client = createQueryClient()
    const queryKey = consoleQuery.workspaces.current.agents.byAgentId.skills.get.queryKey({
      input: { params: { agent_id: 'agent-1' } },
    })
    const bindings = { agent_id: 'agent-1', skill_ids: ['skill-1'], data: [] }
    client.setQueryData(queryKey, bindings)
    const mutation = new MutationObserver(
      client,
      consoleQuery.workspaces.current.skills.bySkillId.delete.mutationOptions({
        mutationFn: async () => {
          throw new Error('Deletion failed')
        },
      }),
    )
    try {
      await expect(mutation.mutate({ params: { skill_id: 'skill-1' }, body: {} })).rejects.toThrow(
        'Deletion failed',
      )
      expect(client.getQueryData(queryKey)).toEqual(bindings)
      expect(client.getQueryState(queryKey)?.isInvalidated).toBe(false)
    } finally {
      client.clear()
    }
  })
})

describe('consoleQuery resourceAccessTokens mutation defaults', () => {
  const createdToken = { data: [], token: 'token' }
  const tokenList = { data: [], has_more: false, limit: 20, page: 1, total: 0 }

  it('should refresh the token list after a token is created, updated, or deleted', async () => {
    const consoleQuery = await loadConsoleQuery()
    const queryClient = createQueryClient()
    const context = createMutationContext(queryClient)
    const invalidateQueries = vi.spyOn(queryClient, 'invalidateQueries').mockResolvedValue()
    const tokens = consoleQuery.resourceAccessTokens

    await tokens.post.mutationOptions().onSettled!(
      createdToken,
      null,
      { body: { name: 'Token', resources: [] } },
      undefined,
      context,
    )
    await tokens.byTokenId.patch.mutationOptions().onSettled!(
      tokenList,
      null,
      { params: { token_id: 'token-1' }, body: { name: 'Token', resources: [] } },
      undefined,
      context,
    )
    await tokens.byTokenId.relations.byRelationId.delete.mutationOptions().onSettled!(
      undefined,
      null,
      { params: { token_id: 'token-1', relation_id: 'relation-1' } },
      undefined,
      context,
    )

    expect(invalidateQueries).toHaveBeenCalledTimes(3)
    expect(invalidateQueries).toHaveBeenCalledWith({ queryKey: tokens.get.key() })
  })

  it('removes every relation for a deleted token from matching list caches', async () => {
    const consoleQuery = await loadConsoleQuery()
    const client = createQueryClient()
    const tokens = consoleQuery.resourceAccessTokens
    const key = (keyword?: string) =>
      tokens.get.queryKey({ input: { query: { keyword, page: 1, limit: 20 } } })
    const deleted = {
      token_id: 'token-1',
      relation_id: 'relation-1',
      created_at: 1,
      masked_token: 'masked',
      name: 'Token',
      resource_type: 'app' as const,
      resource_id: 'app-1',
      resource_name: 'App',
      track_id: 'track-1',
    }
    const remaining = { ...deleted, token_id: 'token-2', relation_id: 'relation-3' }
    const unaffected = { ...tokenList, data: [remaining], total: 1 }
    client.setQueryData(key(), {
      ...tokenList,
      data: [deleted, { ...deleted, relation_id: 'relation-2' }, remaining],
      total: 2,
    })
    client.setQueryData(key('Token'), { ...tokenList, data: [deleted], total: 1 })
    client.setQueryData(key('Other'), unaffected)

    const mutation = new MutationObserver(
      client,
      tokens.byTokenId.relations.byRelationId.delete.mutationOptions({
        mutationFn: async () => undefined,
      }),
    )
    await mutation.mutate({
      params: { token_id: deleted.token_id, relation_id: deleted.relation_id },
    })

    expect(client.getQueryData(key())).toEqual(unaffected)
    expect(client.getQueryData(key('Token'))).toEqual(tokenList)
    expect(client.getQueryData(key('Other'))).toEqual(unaffected)
    expect(client.getQueryState(key('Other'))?.isInvalidated).toBe(true)
  })

  it('should leave the token list alone when the mutation fails', async () => {
    const consoleQuery = await loadConsoleQuery()
    const queryClient = createQueryClient()
    const invalidateQueries = vi.spyOn(queryClient, 'invalidateQueries').mockResolvedValue()

    await consoleQuery.resourceAccessTokens.byTokenId.relations.byRelationId.delete.mutationOptions()
      .onSettled!(
      undefined,
      new Error('failed'),
      { params: { token_id: 'token-1', relation_id: 'relation-1' } },
      undefined,
      createMutationContext(queryClient),
    )

    expect(invalidateQueries).not.toHaveBeenCalled()
  })
})
