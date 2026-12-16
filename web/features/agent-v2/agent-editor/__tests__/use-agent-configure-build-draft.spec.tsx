import type { PropsWithChildren } from 'react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook, waitFor } from '@testing-library/react'
import { createHttpError } from '@/service/http-error'
import { useAgentConfigureBuildDraftData } from '../use-agent-configure-build-draft'

const mocks = vi.hoisted(() => ({
  request: vi.fn(),
  toastError: vi.fn(),
}))

vi.mock('@/app/notifications', () => ({
  toast: { error: mocks.toastError },
}))

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'agent.byAgentId.buildDraft.get': mocks.request,
    }),
  }
})

function setup() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  const setSoulSourceOverride = vi.fn()
  const wrapper = ({ children }: PropsWithChildren) => (
    <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  )
  const hook = renderHook(
    () =>
      useAgentConfigureBuildDraftData({
        agentId: 'agent-1',
        activeVersionId: 'version-1',
        isBuildMode: true,
        isViewingVersion: false,
        setSoulSourceOverride,
        soulSourceOverride: null,
      }),
    { wrapper },
  )

  return { ...hook, queryClient, setSoulSourceOverride }
}

describe('build draft refresh errors', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mocks.request.mockReset()
  })

  it('returns to the normal draft without a toast when a later refresh finds no build draft', async () => {
    mocks.request.mockResolvedValueOnce({ draft: { id: 'build-draft-1' } })
    const { result, setSoulSourceOverride } = setup()
    await waitFor(() => expect(result.current.isActive).toBe(true))
    expect(mocks.request).toHaveBeenCalledExactlyOnceWith({ params: { agent_id: 'agent-1' } })

    const notFound = createHttpError(new Response(null, { status: 404 }))
    mocks.request.mockRejectedValueOnce(notFound)
    await act(async () => {
      const refreshed = await result.current.refetch()
      expect(refreshed.error).toBe(notFound)
    })

    await waitFor(() => expect(result.current.soulSource).toBe('draft'))
    expect(setSoulSourceOverride).toHaveBeenCalledWith('draft')
    expect(mocks.toastError).not.toHaveBeenCalled()
  })

  it('still notifies when refreshing the build draft fails unexpectedly', async () => {
    mocks.request.mockResolvedValueOnce({ draft: { id: 'build-draft-1' } })
    const { result, setSoulSourceOverride } = setup()
    await waitFor(() => expect(result.current.isActive).toBe(true))
    expect(mocks.request).toHaveBeenCalledExactlyOnceWith({ params: { agent_id: 'agent-1' } })

    const serverError = createHttpError(new Response(null, { status: 500 }))
    mocks.request.mockRejectedValueOnce(serverError)
    await act(async () => {
      const refreshed = await result.current.refetch()
      expect(refreshed.error).toBe(serverError)
    })

    await waitFor(() =>
      expect(mocks.toastError).toHaveBeenCalledExactlyOnceWith('common.api.actionFailed'),
    )
    expect(setSoulSourceOverride).not.toHaveBeenCalled()
  })

  it('stays silent when resetting the build draft cancels its running refresh', async () => {
    mocks.request.mockResolvedValueOnce({ draft: { id: 'build-draft-1' } })
    const { result, queryClient } = setup()
    await waitFor(() => expect(result.current.isActive).toBe(true))

    let rejectRefresh!: (error: Error) => void
    mocks.request.mockReturnValueOnce(
      new Promise((_resolve, reject) => {
        rejectRefresh = reject
      }),
    )
    await act(async () => {
      const refresh = result.current.refetch()
      queryClient.removeQueries()
      rejectRefresh(new DOMException('signal is aborted without reason', 'AbortError'))
      await refresh
    })

    expect(mocks.request).toHaveBeenCalledTimes(2)
    expect(mocks.toastError).not.toHaveBeenCalled()
  })
})
