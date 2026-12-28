import type { ReactNode } from 'react'
import { QueryClient, QueryClientProvider, useMutation } from '@tanstack/react-query'
import { act, renderHook, waitFor } from '@testing-library/react'
import { createElement } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import { createDeferred } from '@/test/deferred'
import { usePluginAuthAction } from '../../hooks/use-plugin-auth-action'
import { AuthCategory } from '../../types'

const mockSetPluginDefaultCredential = vi.fn().mockResolvedValue({})
const mockUpdatePluginCredential = vi.fn().mockResolvedValue({})
const toastMocks = vi.hoisted(() => ({
  call: vi.fn(),
  dismiss: vi.fn(),
  update: vi.fn(),
  promise: vi.fn(),
}))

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
vi.mock('../../hooks/use-credential', () => ({
  useSetPluginDefaultCredentialHook: () =>
    useMutation({ mutationFn: (id: string) => mockSetPluginDefaultCredential(id) }),
  useUpdatePluginCredentialHook: () =>
    useMutation({ mutationFn: (body: unknown) => mockUpdatePluginCredential(body) }),
}))

const pluginPayload = {
  category: AuthCategory.tool,
  provider: 'test-provider',
}

function createWrapper() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  return function Wrapper({ children }: { children: ReactNode }) {
    return createElement(QueryClientProvider, { client: queryClient }, children)
  }
}

describe('usePluginAuthAction', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('should handle set default credential', async () => {
    const mockOnUpdate = vi.fn()
    const { result } = renderHook(() => usePluginAuthAction(pluginPayload, mockOnUpdate), {
      wrapper: createWrapper(),
    })

    await act(async () => {
      await result.current.handleSetDefault('cred-1')
    })

    expect(mockSetPluginDefaultCredential).toHaveBeenCalledWith('cred-1')
    expect(toastMocks.call).toHaveBeenCalledWith(expect.objectContaining({ type: 'success' }))
    expect(mockOnUpdate).toHaveBeenCalled()
  })

  it('should handle rename credential', async () => {
    const mockOnUpdate = vi.fn()
    const { result } = renderHook(() => usePluginAuthAction(pluginPayload, mockOnUpdate), {
      wrapper: createWrapper(),
    })

    await act(async () => {
      await result.current.handleRename({
        credential_id: 'cred-1',
        name: 'New Name',
      })
    })

    expect(mockUpdatePluginCredential).toHaveBeenCalledWith({
      credential_id: 'cred-1',
      name: 'New Name',
    })
    expect(toastMocks.call).toHaveBeenCalledWith(expect.objectContaining({ type: 'success' }))
    expect(mockOnUpdate).toHaveBeenCalled()
  })

  it('prevents concurrent actions until the pending default change completes', async () => {
    const defaultChange = createDeferred<object>()
    mockSetPluginDefaultCredential.mockReturnValueOnce(defaultChange.promise)
    const { result } = renderHook(() => usePluginAuthAction(pluginPayload), {
      wrapper: createWrapper(),
    })
    let pending: Promise<void>
    act(() => {
      pending = result.current.handleSetDefault('cred-1')
    })
    await waitFor(() => expect(result.current.doingAction).toBe(true))

    await act(async () => {
      await result.current.handleSetDefault('cred-2')
      await result.current.handleRename({ credential_id: 'cred-2', name: 'New name' })
    })
    expect(mockSetPluginDefaultCredential).toHaveBeenCalledExactlyOnceWith('cred-1')
    expect(mockUpdatePluginCredential).not.toHaveBeenCalled()

    await act(async () => {
      defaultChange.resolve({})
      await pending
    })
    await waitFor(() => expect(result.current.doingAction).toBe(false))
  })

  it('reports nothing itself and accepts another action after a failure', async () => {
    mockSetPluginDefaultCredential.mockRejectedValueOnce(new Error('Request rejected'))
    const mockOnUpdate = vi.fn()
    const { result } = renderHook(() => usePluginAuthAction(pluginPayload, mockOnUpdate), {
      wrapper: createWrapper(),
    })
    await act(() => result.current.handleSetDefault('cred-1'))
    expect(toastMocks.call).not.toHaveBeenCalled()
    expect(mockOnUpdate).not.toHaveBeenCalled()

    await act(() => result.current.handleSetDefault('cred-1'))
    expect(mockSetPluginDefaultCredential).toHaveBeenCalledTimes(2)
    expect(mockOnUpdate).toHaveBeenCalledOnce()
  })
})
