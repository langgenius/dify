import type { ReactNode } from 'react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, waitFor } from '@testing-library/react'
import { createElement } from 'react'
import { renderEditorHook as renderHook } from '@/app/components/workflow/editor-resource/__tests__/render'
import { consoleQuery } from '@/service/console'
import { createHttpError, httpErrorFromResponse } from '@/service/http-error'
import { createDeferred } from '@/test/deferred'
import { createAppDetailFixture } from '@/test/fixtures/app'
import { useWorkflowDslExport } from '../use-workflow-dsl-export'

const toastMocks = vi.hoisted(() => ({
  call: vi.fn(),
  dismiss: vi.fn(),
  update: vi.fn(),
  promise: vi.fn(),
}))

// boundary: toast notifications are a global side-effect sink asserted directly by this hook contract.
vi.mock('@/app/notifications', () => ({
  toast: Object.assign(toastMocks.call, {
    success: vi.fn((message: string, options?: Record<string, unknown>) =>
      toastMocks.call({ type: 'success', message, ...options }),
    ),
    error: vi.fn((message: string, options?: Record<string, unknown>) =>
      toastMocks.call({ type: 'error', message, ...options }),
    ),
    warning: vi.fn((message: string, options?: Record<string, unknown>) =>
      toastMocks.call({ type: 'warning', message, ...options }),
    ),
    info: vi.fn((message: string, options?: Record<string, unknown>) =>
      toastMocks.call({ type: 'info', message, ...options }),
    ),
    dismiss: toastMocks.dismiss,
    update: toastMocks.update,
    promise: toastMocks.promise,
  }),
}))

const mockDoSyncWorkflowDraft = vi.fn()
const mockExportAppConfig = vi.fn()
const mockFetchEnvironmentVariables = vi.fn()
const mockDownloadBlob = vi.fn()

// boundary: console transport for environment-variable lookup and DSL download.
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'apps.byAppId.export.get': (...args: unknown[]) => mockExportAppConfig(...args),
      'apps.byAppId.workflows.draft.environmentVariables.get': (...args: unknown[]) =>
        mockFetchEnvironmentVariables(...args),
    }),
  }
})

// boundary: browser download API is observed without triggering real file downloads.
vi.mock('@/utils/download', () => ({
  downloadBlob: (...args: unknown[]) => mockDownloadBlob(...args),
}))

let queryClient: QueryClient
const wrapper = ({ children }: { children: ReactNode }) =>
  createElement(QueryClientProvider, { client: queryClient }, children)

describe('useWorkflowDslExport', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    queryClient = new QueryClient({
      defaultOptions: {
        queries: { staleTime: Infinity, retry: false },
        mutations: { retry: false },
      },
    })
    queryClient.setQueryData(
      consoleQuery.apps.byAppId.get.queryKey({ input: { params: { app_id: 'app-1' } } }),
      createAppDetailFixture({ id: 'app-1', name: 'Workflow App' }),
    )
    mockDoSyncWorkflowDraft.mockReset().mockResolvedValue(undefined)
    mockExportAppConfig.mockReset().mockResolvedValue({ data: 'yaml-content' })
    mockFetchEnvironmentVariables.mockReset().mockResolvedValue({ items: [] })
  })

  it('exports with the latest name from the detail query', async () => {
    const { result } = renderHook(() => useWorkflowDslExport(mockDoSyncWorkflowDraft), {
      resource: { kind: 'app', appId: 'app-1', mode: 'workflow' },
      wrapper,
    })
    const beforeRename = result.current
    act(() => {
      queryClient.setQueryData(
        consoleQuery.apps.byAppId.get.queryKey({ input: { params: { app_id: 'app-1' } } }),
        createAppDetailFixture({ id: 'app-1', name: 'Renamed workflow' }),
      )
    })
    await waitFor(() => expect(result.current).not.toBe(beforeRename))
    await act(async () => {
      await result.current.exportDSL()
    })
    expect(mockDownloadBlob).toHaveBeenCalledWith({
      data: expect.any(Blob),
      fileName: 'Renamed workflow.yml',
    })
  })

  it('does not export a stale draft after synchronization reports a failure', async () => {
    mockDoSyncWorkflowDraft.mockImplementation(async (_options, callback) => {
      callback.onError()
      return null
    })
    const { result } = renderHook(() => useWorkflowDslExport(mockDoSyncWorkflowDraft), {
      resource: { kind: 'app', appId: 'app-1', mode: 'workflow' },
      wrapper,
    })
    await act(async () => {
      expect(await result.current.exportDSL()).toBe(false)
    })
    expect(mockExportAppConfig).not.toHaveBeenCalled()
    expect(mockDownloadBlob).not.toHaveBeenCalled()
    expect(toastMocks.call).toHaveBeenCalledTimes(1)
    expect(toastMocks.call).toHaveBeenCalledWith({ type: 'error', message: 'app.exportFailed' })
  })

  it('shows the translated reason when the draft sync before export fails', async () => {
    mockDoSyncWorkflowDraft.mockImplementation(async (_options, callback) => {
      callback.onError(
        createHttpError(
          { status: 409, statusText: '', headers: new Headers() },
          { code: 'draft_workflow_not_sync', message: 'Draft is invalid' },
        ),
      )
      return null
    })
    const { result } = renderHook(() => useWorkflowDslExport(mockDoSyncWorkflowDraft), {
      resource: { kind: 'app', appId: 'app-1', mode: 'workflow' },
      wrapper,
    })
    await act(async () => {
      expect(await result.current.exportDSL()).toBe(false)
    })
    expect(toastMocks.call).toHaveBeenCalledExactlyOnceWith({
      type: 'error',
      message: 'requestErrors.code.draft_workflow_not_sync',
    })
  })

  it('allows export when draft synchronization is skipped for read-only access', async () => {
    mockDoSyncWorkflowDraft.mockResolvedValue(null)
    const { result } = renderHook(() => useWorkflowDslExport(mockDoSyncWorkflowDraft), {
      resource: { kind: 'app', appId: 'app-1', mode: 'workflow' },
      wrapper,
    })
    await act(async () => {
      expect(await result.current.exportDSL()).toBe(true)
    })
    expect(mockDownloadBlob).toHaveBeenCalledTimes(1)
  })

  it('downloads package bytes unchanged when the server returns a binary file', async () => {
    const file = new File([new Uint8Array([0x50, 0x4b, 0xff])], 'workflow.ifpkg')
    mockExportAppConfig.mockResolvedValue(file)
    const { result } = renderHook(() => useWorkflowDslExport(mockDoSyncWorkflowDraft), {
      resource: { kind: 'app', appId: 'app-1', mode: 'workflow' },
      wrapper,
    })

    await act(async () => {
      expect(await result.current.exportDSL(true)).toBe(true)
    })

    expect(mockExportAppConfig).toHaveBeenCalledWith({
      params: { app_id: 'app-1' },
      query: { include_secret: true },
    })
    expect(mockDownloadBlob).toHaveBeenCalledWith({ data: file, fileName: 'workflow.ifpkg' })
  })

  it('exports workflow dsl and downloads the yaml blob when no secret env is present', async () => {
    const { result } = renderHook(() => useWorkflowDslExport(mockDoSyncWorkflowDraft), {
      resource: { kind: 'app', appId: 'app-1', mode: 'workflow' },
      wrapper,
    })

    await act(async () => {
      expect(await result.current.exportDraft()).toEqual({ status: 'exported' })
    })

    expect(mockFetchEnvironmentVariables).toHaveBeenCalledWith({ params: { app_id: 'app-1' } })
    expect(mockDoSyncWorkflowDraft).toHaveBeenCalled()
    expect(mockExportAppConfig).toHaveBeenCalledWith({
      params: { app_id: 'app-1' },
      query: { include_secret: false },
    })
    expect(mockDownloadBlob).toHaveBeenCalledWith(
      expect.objectContaining({
        data: expect.any(Blob),
        fileName: 'Workflow App.yml',
      }),
    )
  })

  it('downloads workflow DSL containing portable Agent packages unchanged', async () => {
    const agentDSL = `version: 0.7.0
agent_packages:
  agent_1:
    schema_version: 1
workflow:
  graph:
    nodes:
      - data:
          type: agent
          version: '2'
          agent_binding:
            binding_type: inline_agent
            package_ref: agent_1
`
    mockExportAppConfig.mockReset().mockResolvedValue({ data: agentDSL })
    const { result } = renderHook(() => useWorkflowDslExport(mockDoSyncWorkflowDraft), {
      resource: { kind: 'app', appId: 'app-1', mode: 'workflow' },
      wrapper,
    })

    await act(async () => {
      await result.current.exportDSL()
    })

    const [{ data, fileName }] = mockDownloadBlob.mock.calls[0] as [
      { data: Blob; fileName: string },
    ]
    expect(await data.text()).toBe(agentDSL)
    expect(fileName).toBe('Workflow App.yml')
  })

  it('returns confirmation-required when secret environment variables exist', async () => {
    const secretVars = [
      { id: 'env-1', name: 'API_KEY', value_type: 'secret', value: 'secret-token' },
    ]
    mockFetchEnvironmentVariables.mockResolvedValue({ items: secretVars })

    const { result } = renderHook(() => useWorkflowDslExport(mockDoSyncWorkflowDraft), {
      resource: { kind: 'app', appId: 'app-1', mode: 'workflow' },
      wrapper,
    })

    await act(async () => {
      expect(await result.current.exportDraft()).toEqual({
        status: 'confirmation-required',
        secretEnvList: secretVars,
      })
    })

    expect(mockExportAppConfig).not.toHaveBeenCalled()
  })

  it('notifies when export fails', async () => {
    mockExportAppConfig.mockRejectedValue(
      await httpErrorFromResponse(
        new Response(JSON.stringify({ message: 'Package contains unusable Skill' }), {
          status: 500,
        }),
      ),
    )

    const { result } = renderHook(() => useWorkflowDslExport(mockDoSyncWorkflowDraft), {
      resource: { kind: 'app', appId: 'app-1', mode: 'workflow' },
      wrapper,
    })

    await act(async () => {
      expect(await result.current.exportDSL()).toBe(false)
    })

    expect(toastMocks.call).toHaveBeenCalledWith({
      type: 'error',
      message: 'app.exportFailed',
      description: 'Package contains unusable Skill',
    })
  })

  it('notifies when exportDraft cannot load the workflow draft variables', async () => {
    mockFetchEnvironmentVariables.mockRejectedValue(new Error('draft fetch failed'))

    const { result } = renderHook(() => useWorkflowDslExport(mockDoSyncWorkflowDraft), {
      resource: { kind: 'app', appId: 'app-1', mode: 'workflow' },
      wrapper,
    })

    await act(async () => {
      expect(await result.current.exportDraft()).toEqual({ status: 'failed' })
    })

    expect(toastMocks.call).toHaveBeenCalledWith({
      type: 'error',
      message: 'app.exportFailed',
      description: 'draft fetch failed',
    })
    expect(mockExportAppConfig).not.toHaveBeenCalled()
  })

  it('ignores repeated exportDSL attempts while synchronization and download are in flight', async () => {
    const sync = createDeferred<void>()
    const deferred = createDeferred<{ data: string }>()
    mockDoSyncWorkflowDraft.mockReturnValue(sync.promise)
    mockExportAppConfig.mockReturnValue(deferred.promise)

    const { result } = renderHook(() => useWorkflowDslExport(mockDoSyncWorkflowDraft), {
      resource: { kind: 'app', appId: 'app-1', mode: 'workflow' },
      wrapper,
    })
    let firstExportPromise!: Promise<boolean>

    act(() => {
      firstExportPromise = result.current.exportDSL()
    })
    expect(mockDoSyncWorkflowDraft).toHaveBeenCalledTimes(1)
    expect(mockExportAppConfig).not.toHaveBeenCalled()

    await act(async () => {
      expect(await result.current.exportDSL()).toBe(false)
      expect(await result.current.exportDraft()).toEqual({ status: 'failed' })
    })
    expect(mockDoSyncWorkflowDraft).toHaveBeenCalledTimes(1)
    expect(mockFetchEnvironmentVariables).not.toHaveBeenCalled()

    await act(async () => {
      sync.resolve()
    })
    expect(mockExportAppConfig).toHaveBeenCalledTimes(1)

    await act(async () => {
      expect(await result.current.exportDSL()).toBe(false)
    })
    expect(mockExportAppConfig).toHaveBeenCalledTimes(1)

    await act(async () => {
      deferred.resolve({ data: 'yaml-content' })
      expect(await firstExportPromise).toBe(true)
    })
  })

  it('ignores repeated exportDraft attempts while secret check is in flight and cancels on unmount', async () => {
    const varsDeferred = createDeferred<{ items: unknown[] }>()
    mockFetchEnvironmentVariables.mockReturnValue(varsDeferred.promise)

    const { result, unmount } = renderHook(() => useWorkflowDslExport(mockDoSyncWorkflowDraft), {
      resource: { kind: 'app', appId: 'app-1', mode: 'workflow' },
      wrapper,
    })

    let firstCheck!: ReturnType<typeof result.current.exportDraft>
    act(() => {
      firstCheck = result.current.exportDraft()
    })

    await act(async () => {
      expect(await result.current.exportDraft()).toEqual({ status: 'failed' })
      expect(await result.current.exportDSL()).toBe(false)
    })
    expect(mockFetchEnvironmentVariables).toHaveBeenCalledTimes(1)

    unmount()
    await act(async () => {
      varsDeferred.resolve({ items: [] })
      expect(await firstCheck).toEqual({ status: 'cancelled' })
    })
    expect(mockDoSyncWorkflowDraft).not.toHaveBeenCalled()
    expect(mockExportAppConfig).not.toHaveBeenCalled()
    expect(toastMocks.call).not.toHaveBeenCalled()
  })
})
