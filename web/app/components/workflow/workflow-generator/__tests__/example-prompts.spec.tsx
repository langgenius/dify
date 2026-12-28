import type { ReactNode } from 'react'
import { ORPCError } from '@orpc/client'
import {
  focusManager,
  onlineManager,
  QueryClient,
  QueryClientProvider,
} from '@tanstack/react-query'
import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useTranslation } from 'react-i18next'
import { toast } from '@/app/notifications'
import { createErrorToastCaches } from '@/app/query-error-toast'
import { consoleClient } from '@/service/console'
import ExamplePrompts from '../example-prompts'

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleClientResponses } = await import('@/test/console/service-responses')
  const { createConsoleQuery } = await import('@/service/console/query-policies')
  const client = withConsoleClientResponses(actual.consoleClient, {
    'workflowGenerate.suggestions.post': vi.fn(),
  })
  return {
    ...actual,
    consoleClient: client,
    consoleQuery: createConsoleQuery(client),
  }
})

const mockFetch = vi.mocked(consoleClient.workflowGenerate.suggestions.post)

const createTestClient = () => new QueryClient(createErrorToastCaches())

const renderWithClient = (ui: ReactNode, queryClient = createTestClient()) => ({
  queryClient,
  ...render(<QueryClientProvider client={queryClient}>{ui}</QueryClientProvider>),
})

describe('ExamplePrompts', () => {
  beforeEach(() => {
    mockFetch.mockReset().mockResolvedValue({ suggestions: [] })
  })

  afterEach(() => {
    focusManager.setFocused(undefined)
    onlineManager.setOnline(true)
    vi.useRealTimers()
    vi.restoreAllMocks()
  })

  describe('AI suggestions', () => {
    it('trims, filters empty suggestions, and invokes onSelect', async () => {
      const user = userEvent.setup()
      const onSelect = vi.fn()
      mockFetch.mockResolvedValue({
        suggestions: [' Build a triage bot ', '', '   ', 'Summarize PDFs'],
      })
      renderWithClient(<ExamplePrompts mode="workflow" onSelect={onSelect} />)

      expect(await screen.findByRole('button', { name: 'Build a triage bot' })).toBeInTheDocument()
      expect(screen.getByRole('button', { name: 'Summarize PDFs' })).toBeInTheDocument()
      expect(mockFetch).toHaveBeenCalledWith(
        { body: { mode: 'workflow', language: 'en-US', count: 4 } },
        expect.objectContaining({ signal: expect.any(AbortSignal) }),
      )
      await user.click(screen.getByRole('button', { name: 'Build a triage bot' }))
      expect(onSelect).toHaveBeenCalledWith('Build a triage bot')
      expect(
        screen.queryByRole('button', { name: /workflowGenerator\.examples\.workflow\.summarize/i }),
      ).not.toBeInTheDocument()
    })

    it('falls back to static workflow prompts on empty response and retries on next open', async () => {
      const toastErrorSpy = vi.spyOn(toast, 'error').mockImplementation(() => '')
      const queryClient = createTestClient()
      mockFetch.mockResolvedValueOnce({ suggestions: ['   ', ''] })

      const { unmount } = renderWithClient(
        <ExamplePrompts mode="workflow" onSelect={vi.fn()} />,
        queryClient,
      )

      expect(
        await screen.findByRole('button', {
          name: /workflowGenerator\.examples\.workflow\.summarize/i,
        }),
      ).toBeInTheDocument()
      expect(mockFetch).toHaveBeenCalledTimes(1)
      expect(toastErrorSpy).not.toHaveBeenCalled()

      await act(async () => {
        focusManager.setFocused(false)
        focusManager.setFocused(true)
        onlineManager.setOnline(false)
        onlineManager.setOnline(true)
        await new Promise((resolve) => setTimeout(resolve, 0))
      })
      expect(mockFetch).toHaveBeenCalledTimes(1)

      unmount()

      mockFetch.mockResolvedValueOnce({ suggestions: ['Recovered suggestion'] })
      renderWithClient(<ExamplePrompts mode="workflow" onSelect={vi.fn()} />, queryClient)

      expect(
        await screen.findByRole('button', { name: 'Recovered suggestion' }),
      ).toBeInTheDocument()
      expect(mockFetch).toHaveBeenCalledTimes(2)
    })

    it('falls back to the static chatflow list for advanced-chat mode', async () => {
      mockFetch.mockResolvedValue({ suggestions: [] })
      renderWithClient(<ExamplePrompts mode="advanced-chat" onSelect={vi.fn()} />)

      expect(
        await screen.findByRole('button', {
          name: /workflowGenerator\.examples\.chatflow\.support/i,
        }),
      ).toBeInTheDocument()
      expect(
        screen.queryByRole('button', { name: /workflowGenerator\.examples\.workflow\.summarize/i }),
      ).not.toBeInTheDocument()
    })

    it('silently falls back to static prompts without retrying or toasting on error and retries on next open', async () => {
      const toastErrorSpy = vi.spyOn(toast, 'error').mockImplementation(() => '')
      const queryClient = createTestClient()
      mockFetch.mockRejectedValueOnce(
        new ORPCError('INTERNAL_SERVER_ERROR', {
          status: 500,
          data: { code: 'provider_quota_exceeded', message: 'Server failed' },
        }),
      )

      const { unmount } = renderWithClient(
        <ExamplePrompts mode="workflow" onSelect={vi.fn()} />,
        queryClient,
      )

      expect(
        await screen.findByRole('button', {
          name: /workflowGenerator\.examples\.workflow\.summarize/i,
        }),
      ).toBeInTheDocument()
      expect(mockFetch).toHaveBeenCalledTimes(1)
      expect(toastErrorSpy).not.toHaveBeenCalled()

      await act(async () => {
        focusManager.setFocused(false)
        focusManager.setFocused(true)
        onlineManager.setOnline(false)
        onlineManager.setOnline(true)
        await new Promise((resolve) => setTimeout(resolve, 0))
      })
      expect(mockFetch).toHaveBeenCalledTimes(1)

      unmount()

      mockFetch.mockResolvedValueOnce({ suggestions: ['After recovery'] })
      renderWithClient(<ExamplePrompts mode="workflow" onSelect={vi.fn()} />, queryClient)

      expect(await screen.findByRole('button', { name: 'After recovery' })).toBeInTheDocument()
      expect(mockFetch).toHaveBeenCalledTimes(2)
    })

    it('reuses cached suggestions on reopen even after a long idle period and does not refetch on focus or reconnect', async () => {
      vi.useFakeTimers()
      const queryClient = createTestClient()
      mockFetch.mockResolvedValue({ suggestions: ['Cached workflow idea'] })

      const { unmount } = renderWithClient(
        <ExamplePrompts mode="workflow" onSelect={vi.fn()} />,
        queryClient,
      )

      await act(async () => {
        await vi.advanceTimersByTimeAsync(0)
      })
      expect(screen.getByRole('button', { name: 'Cached workflow idea' })).toBeInTheDocument()
      expect(mockFetch).toHaveBeenCalledTimes(1)

      await act(async () => {
        focusManager.setFocused(false)
        focusManager.setFocused(true)
        onlineManager.setOnline(false)
        onlineManager.setOnline(true)
        await vi.advanceTimersByTimeAsync(0)
      })
      expect(mockFetch).toHaveBeenCalledTimes(1)

      unmount()
      act(() => {
        vi.advanceTimersByTime(60 * 60 * 1000)
      })

      renderWithClient(<ExamplePrompts mode="workflow" onSelect={vi.fn()} />, queryClient)
      expect(screen.getByRole('button', { name: 'Cached workflow idea' })).toBeInTheDocument()
      expect(mockFetch).toHaveBeenCalledTimes(1)
    })
  })

  describe('cancellation', () => {
    it('aborts an in-flight request when the modal unmounts', () => {
      let receivedSignal: AbortSignal | undefined
      mockFetch.mockImplementation((_input, options) => {
        receivedSignal = options?.signal
        return new Promise((_resolve, reject) => {
          options?.signal?.addEventListener('abort', () =>
            reject(new DOMException('Aborted', 'AbortError')),
          )
        })
      })

      const { unmount } = renderWithClient(<ExamplePrompts mode="workflow" onSelect={vi.fn()} />)
      expect(receivedSignal).toBeDefined()
      expect(receivedSignal?.aborted).toBe(false)

      unmount()
      expect(receivedSignal?.aborted).toBe(true)
    })

    it('restarts cleanly when reopened after canceling and ignores a late response', async () => {
      const queryClient = createTestClient()
      const requests: {
        signal: AbortSignal | undefined
        resolve: (value: { suggestions: string[] }) => void
      }[] = []
      mockFetch.mockImplementation(
        (_input, options) =>
          new Promise((resolve) => {
            requests.push({ signal: options?.signal, resolve })
          }),
      )

      const first = renderWithClient(
        <ExamplePrompts mode="workflow" onSelect={vi.fn()} />,
        queryClient,
      )
      expect(requests).toHaveLength(1)
      expect(requests[0]!.signal?.aborted).toBe(false)

      first.unmount()
      expect(requests[0]!.signal?.aborted).toBe(true)

      const second = renderWithClient(
        <ExamplePrompts mode="workflow" onSelect={vi.fn()} />,
        queryClient,
      )
      expect(requests).toHaveLength(2)
      expect(requests[1]!.signal?.aborted).toBe(false)

      await act(async () => {
        requests[0]!.resolve({ suggestions: ['stale suggestion'] })
      })
      expect(screen.getByRole('button', { name: /examples\.refresh/ })).toBeDisabled()
      expect(screen.queryByRole('button', { name: 'stale suggestion' })).not.toBeInTheDocument()

      await act(async () => {
        requests[1]!.resolve({ suggestions: ['current suggestion'] })
      })
      expect(await screen.findByRole('button', { name: 'current suggestion' })).toBeInTheDocument()
      second.unmount()
    })
  })

  describe('refresh', () => {
    it('disables refresh and shows skeletons while loading, then renders the fresh suggestions', async () => {
      let resolveRefresh!: (value: { suggestions: string[] }) => void
      mockFetch.mockResolvedValueOnce({ suggestions: ['first set'] }).mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveRefresh = resolve
          }),
      )
      const user = userEvent.setup()
      renderWithClient(<ExamplePrompts mode="workflow" onSelect={vi.fn()} />)
      await screen.findByRole('button', { name: 'first set' })

      const refreshButton = screen.getByRole('button', {
        name: /workflowGenerator\.examples\.refresh/i,
      })
      await user.click(refreshButton)

      expect(refreshButton).toBeDisabled()
      expect(screen.getByRole('status', { name: 'common.loading' })).toBeInTheDocument()

      await act(async () => {
        resolveRefresh({ suggestions: ['second set'] })
      })

      expect(await screen.findByRole('button', { name: 'second set' })).toBeInTheDocument()
      expect(refreshButton).toBeEnabled()
      expect(mockFetch).toHaveBeenCalledTimes(2)
    })

    it('keeps previous suggestions when refresh returns empty or fails without showing a toast', async () => {
      const toastErrorSpy = vi.spyOn(toast, 'error').mockImplementation(() => '')
      const queryClient = createTestClient()
      mockFetch
        .mockResolvedValueOnce({ suggestions: ['keep me'] })
        .mockResolvedValueOnce({ suggestions: ['   '] })
        .mockRejectedValueOnce(
          new ORPCError('BAD_REQUEST', {
            status: 400,
            data: { code: 'provider_quota_exceeded', message: 'Quota exceeded' },
          }),
        )
        .mockResolvedValueOnce({ suggestions: ['chatflow idea'] })
      const user = userEvent.setup()
      const { rerender, unmount } = renderWithClient(
        <ExamplePrompts mode="workflow" onSelect={vi.fn()} />,
        queryClient,
      )
      await screen.findByRole('button', { name: 'keep me' })

      const refreshButton = screen.getByRole('button', {
        name: /workflowGenerator\.examples\.refresh/i,
      })
      await user.click(refreshButton)
      await waitFor(() => expect(refreshButton).toBeEnabled())
      expect(screen.getByRole('button', { name: 'keep me' })).toBeInTheDocument()

      await user.click(refreshButton)
      await waitFor(() => expect(refreshButton).toBeEnabled())
      expect(screen.getByRole('button', { name: 'keep me' })).toBeInTheDocument()
      expect(mockFetch).toHaveBeenCalledTimes(3)
      expect(toastErrorSpy).not.toHaveBeenCalled()

      await act(async () => {
        focusManager.setFocused(false)
        focusManager.setFocused(true)
        onlineManager.setOnline(false)
        onlineManager.setOnline(true)
        await new Promise((resolve) => setTimeout(resolve, 0))
      })
      expect(mockFetch).toHaveBeenCalledTimes(3)

      rerender(
        <QueryClientProvider client={queryClient}>
          <ExamplePrompts mode="advanced-chat" onSelect={vi.fn()} />
        </QueryClientProvider>,
      )
      expect(await screen.findByRole('button', { name: 'chatflow idea' })).toBeInTheDocument()
      expect(mockFetch).toHaveBeenCalledTimes(4)

      rerender(
        <QueryClientProvider client={queryClient}>
          <ExamplePrompts mode="workflow" onSelect={vi.fn()} />
        </QueryClientProvider>,
      )
      expect(screen.getByRole('button', { name: 'keep me' })).toBeInTheDocument()
      expect(mockFetch).toHaveBeenCalledTimes(4)

      unmount()
      renderWithClient(<ExamplePrompts mode="workflow" onSelect={vi.fn()} />, queryClient)
      expect(screen.getByRole('button', { name: 'keep me' })).toBeInTheDocument()
      expect(mockFetch).toHaveBeenCalledTimes(4)
    })
  })

  describe('cache keys', () => {
    it('caches suggestions separately by language and fetches when language changes', async () => {
      const { i18n } = useTranslation()
      const previousLanguage = i18n.language
      const queryClient = createTestClient()
      mockFetch
        .mockResolvedValueOnce({ suggestions: ['English idea'] })
        .mockResolvedValueOnce({ suggestions: ['Japanese idea'] })

      try {
        const { rerender } = renderWithClient(
          <ExamplePrompts mode="workflow" onSelect={vi.fn()} />,
          queryClient,
        )
        expect(await screen.findByRole('button', { name: 'English idea' })).toBeInTheDocument()

        i18n.language = 'ja-JP'
        rerender(
          <QueryClientProvider client={queryClient}>
            <ExamplePrompts mode="workflow" onSelect={vi.fn()} />
          </QueryClientProvider>,
        )
        expect(await screen.findByRole('button', { name: 'Japanese idea' })).toBeInTheDocument()
        expect(screen.queryByRole('button', { name: 'English idea' })).not.toBeInTheDocument()
        expect(mockFetch).toHaveBeenCalledTimes(2)
        expect(mockFetch).toHaveBeenNthCalledWith(
          2,
          { body: { mode: 'workflow', language: 'ja-JP', count: 4 } },
          expect.any(Object),
        )

        i18n.language = 'en-US'
        rerender(
          <QueryClientProvider client={queryClient}>
            <ExamplePrompts mode="workflow" onSelect={vi.fn()} />
          </QueryClientProvider>,
        )
        expect(await screen.findByRole('button', { name: 'English idea' })).toBeInTheDocument()
        expect(mockFetch).toHaveBeenCalledTimes(2)
      } finally {
        i18n.language = previousLanguage
      }
    })

    it('caches suggestions separately by mode when switching modes while mounted', async () => {
      const queryClient = createTestClient()
      mockFetch
        .mockResolvedValueOnce({ suggestions: ['workflow idea'] })
        .mockResolvedValueOnce({ suggestions: ['chatflow idea'] })

      const { rerender } = renderWithClient(
        <ExamplePrompts mode="workflow" onSelect={vi.fn()} />,
        queryClient,
      )
      expect(await screen.findByRole('button', { name: 'workflow idea' })).toBeInTheDocument()

      rerender(
        <QueryClientProvider client={queryClient}>
          <ExamplePrompts mode="advanced-chat" onSelect={vi.fn()} />
        </QueryClientProvider>,
      )
      expect(await screen.findByRole('button', { name: 'chatflow idea' })).toBeInTheDocument()
      expect(screen.queryByRole('button', { name: 'workflow idea' })).not.toBeInTheDocument()
      expect(mockFetch).toHaveBeenCalledTimes(2)

      rerender(
        <QueryClientProvider client={queryClient}>
          <ExamplePrompts mode="workflow" onSelect={vi.fn()} />
        </QueryClientProvider>,
      )
      expect(await screen.findByRole('button', { name: 'workflow idea' })).toBeInTheDocument()
      expect(mockFetch).toHaveBeenCalledTimes(2)
    })
  })
})
