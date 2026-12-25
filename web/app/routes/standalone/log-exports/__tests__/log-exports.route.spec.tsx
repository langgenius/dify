import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { StrictMode } from 'react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import { apiError, hold, setupFakeApi } from '@/test/fake-api'
import { Component as LogExportDownloadPage } from '../log-exports.route'

const ids = {
  workspaceId: 'cc92669f-d4ce-4799-8cc3-6ec9eed35c35',
  appId: '7e1a04c1-db70-4b2c-8339-a0059a999bc1',
  taskId: '01929139-f338-7ee9-9a54-0f37d0271ab4',
}

const downloadUrlMock = vi.hoisted(() => vi.fn())
vi.mock('@/utils/download', () => ({
  downloadUrl: downloadUrlMock,
}))

const fake = setupFakeApi(() => ({
  console: {
    refreshToken: {
      post: () => ({ result: 'success' }),
    },
    apps: {
      byAppId: {
        conversationLogExports: {
          byTaskId: {
            downloadUrl: {
              post: () => ({
                download_url: `https://storage.example.test/conversation/${ids.taskId}.csv`,
                expires_at: '2026-12-25T06:00:00Z',
              }),
            },
          },
        },
        workflowLogExports: {
          byTaskId: {
            downloadUrl: {
              post: () => ({
                download_url: `/files/log-exports/workflow/${ids.taskId}?sign=abc`,
                expires_at: '2026-12-25T06:00:00Z',
              }),
            },
          },
        },
      },
    },
    agent: {
      byAgentId: {
        logExports: {
          byTaskId: {
            downloadUrl: {
              post: () => ({
                download_url: `https://storage.example.test/agent/${ids.taskId}.csv`,
                expires_at: '2026-12-25T06:00:00Z',
              }),
            },
          },
        },
      },
    },
  },
}))

function renderPage(initialPath: string) {
  const queryClient = new QueryClient({
    defaultOptions: {
      mutations: { retry: false },
    },
  })
  const router = createMemoryRouter(
    [
      { path: '/log-exports/:workspaceId/:kind/:appId/:taskId', Component: LogExportDownloadPage },
      { path: '/app/:appId/logs', element: <div data-testid="app-logs" /> },
      { path: '/agents/:agentId/logs', element: <div data-testid="agent-logs" /> },
      { path: '/', element: <div data-testid="home" /> },
    ],
    { initialEntries: [initialPath] },
  )
  const view = render(
    <StrictMode>
      <QueryClientProvider client={queryClient}>
        <RouterProvider router={router} />
      </QueryClientProvider>
    </StrictMode>,
  )
  return { ...view, router }
}

beforeEach(() => {
  downloadUrlMock.mockReset()
})

afterEach(() => {
  vi.restoreAllMocks()
  for (const frame of document.querySelectorAll('iframe[name^="log-export-"]')) frame.remove()
})

describe('LogExportDownloadPage', () => {
  it.each([
    [
      'conversation',
      `https://storage.example.test/conversation/${ids.taskId}.csv`,
      `/app/${ids.appId}/logs`,
    ],
    [
      'workflow',
      `http://localhost:5001/files/log-exports/workflow/${ids.taskId}?sign=abc`,
      `/app/${ids.appId}/logs`,
    ],
    ['agent', `https://storage.example.test/agent/${ids.taskId}.csv`, `/agents/${ids.appId}/logs`],
  ] as const)(
    'requests a download URL once under StrictMode for %s exports via a hidden iframe and supports downloading again',
    async (kind, expectedUrl, expectedLogsPath) => {
      const user = userEvent.setup()
      renderPage(`/log-exports/${ids.workspaceId}/${kind}/${ids.appId}/${ids.taskId}`)

      await waitFor(() => {
        expect(downloadUrlMock).toHaveBeenCalledTimes(1)
      })
      const firstCall = downloadUrlMock.mock.calls[0]?.[0] as {
        url: string
        target: string
        rel: string
        referrerPolicy: string
      }
      expect(firstCall).toEqual({
        url: expectedUrl,
        target: expect.stringMatching(/^log-export-/),
        rel: '',
        referrerPolicy: 'no-referrer',
      })
      const frame = document.querySelector<HTMLIFrameElement>(`iframe[name="${firstCall.target}"]`)
      expect(frame).not.toBeNull()
      expect(frame?.hidden).toBe(true)
      expect(frame?.getAttribute('sandbox')).toBe('allow-downloads')

      expect(screen.getByText('appLog.export.progressReady')).toBeInTheDocument()
      expect(screen.getAllByRole('button')).toHaveLength(1)
      expect(screen.getByRole('link', { name: 'appLog.title' })).toHaveAttribute(
        'href',
        expectedLogsPath,
      )

      await user.click(screen.getByRole('button', { name: 'common.operation.download' }))
      await waitFor(() => {
        expect(downloadUrlMock).toHaveBeenCalledTimes(2)
      })
    },
  )

  it.each([
    ['conversation', 404, 'appLog.export.downloadExpired'],
    ['workflow', 409, 'appLog.export.downloadNotReady'],
    ['agent', 404, 'appLog.export.downloadExpired'],
    ['workflow', 403, 'appLog.export.downloadForbidden'],
    ['workflow', 500, 'appLog.export.downloadFailed'],
  ] as const)(
    'shows an in-place error with retry on %s %i without redirecting away',
    async (kind, status, expectedKey) => {
      const user = userEvent.setup()
      const post =
        kind === 'conversation'
          ? fake.console.apps.byAppId.conversationLogExports.byTaskId.downloadUrl.post
          : kind === 'workflow'
            ? fake.console.apps.byAppId.workflowLogExports.byTaskId.downloadUrl.post
            : fake.console.agent.byAgentId.logExports.byTaskId.downloadUrl.post
      post.mockRejectedValueOnce(apiError({ status, message: 'Error' }))

      const path = `/log-exports/${ids.workspaceId}/${kind}/${ids.appId}/${ids.taskId}`
      const { router } = renderPage(path)

      expect(await screen.findByRole('alert')).toHaveTextContent(expectedKey)
      expect(router.state.location.pathname).toBe(path)
      expect(downloadUrlMock).not.toHaveBeenCalled()

      const pendingRetry =
        kind === 'conversation'
          ? hold(fake.console.apps.byAppId.conversationLogExports.byTaskId.downloadUrl.post)
          : kind === 'workflow'
            ? hold(fake.console.apps.byAppId.workflowLogExports.byTaskId.downloadUrl.post)
            : hold(fake.console.agent.byAgentId.logExports.byTaskId.downloadUrl.post)
      const retryButton = screen.getByRole('button', { name: 'common.operation.retry' })
      await user.click(retryButton)
      await pendingRetry.arrived
      // Keeps the error block and Retry button mounted and focused while the retry request is in flight.
      expect(screen.getByRole('alert')).toHaveTextContent(expectedKey)
      expect(retryButton).toHaveAttribute('aria-disabled', 'true')
      expect(retryButton).toHaveFocus()

      pendingRetry.release()
      await waitFor(() => {
        expect(downloadUrlMock).toHaveBeenCalledTimes(1)
      })
      expect(screen.getByText('appLog.export.progressReady')).toBeInTheDocument()
    },
  )

  it('automatically refreshes the session on 401 and completes the download', async () => {
    fake.console.apps.byAppId.workflowLogExports.byTaskId.downloadUrl.post.mockRejectedValueOnce(
      apiError({ status: 401, code: 'unauthorized', message: 'Unauthorized' }),
    )

    renderPage(`/log-exports/${ids.workspaceId}/workflow/${ids.appId}/${ids.taskId}`)

    await waitFor(() => {
      expect(downloadUrlMock).toHaveBeenCalledTimes(1)
    })
    expect(fake.console.refreshToken.post).toHaveBeenCalledTimes(1)
    expect(
      fake.console.apps.byAppId.workflowLogExports.byTaskId.downloadUrl.post,
    ).toHaveBeenCalledTimes(2)
    expect(screen.getByText('appLog.export.progressReady')).toBeInTheDocument()
  })

  it('stays in loading state when 401 refresh also fails so baseFetch redirects to signin', async () => {
    fake.console.apps.byAppId.workflowLogExports.byTaskId.downloadUrl.post.mockRejectedValueOnce(
      apiError({ status: 401, code: 'unauthorized', message: 'Unauthorized' }),
    )
    fake.console.refreshToken.post.mockRejectedValueOnce(
      apiError({ status: 401, code: 'unauthorized', message: 'Refresh expired' }),
    )

    renderPage(`/log-exports/${ids.workspaceId}/workflow/${ids.appId}/${ids.taskId}`)

    await waitFor(() => {
      expect(fake.console.refreshToken.post).toHaveBeenCalledTimes(1)
    })
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(screen.getByText('appLog.export.loading')).toBeInTheDocument()
    expect(downloadUrlMock).not.toHaveBeenCalled()
  })

  it('shows an error instead of hanging when a post-refresh retry still returns 401', async () => {
    const post = fake.console.apps.byAppId.workflowLogExports.byTaskId.downloadUrl.post
    post.mockRejectedValueOnce(
      apiError({ status: 401, code: 'unauthorized', message: 'Unauthorized' }),
    )
    post.mockRejectedValueOnce(
      apiError({ status: 401, code: 'unauthorized', message: 'Still unauthorized' }),
    )

    renderPage(`/log-exports/${ids.workspaceId}/workflow/${ids.appId}/${ids.taskId}`)

    expect(await screen.findByRole('alert')).toHaveTextContent('appLog.export.downloadFailed')
    expect(screen.getByRole('button', { name: 'common.operation.retry' })).toBeInTheDocument()
    expect(downloadUrlMock).not.toHaveBeenCalled()
  })

  it('ignores a settled download response after unmounting', async () => {
    const pendingDownload = hold(
      fake.console.apps.byAppId.workflowLogExports.byTaskId.downloadUrl.post,
    )

    const { unmount } = renderPage(
      `/log-exports/${ids.workspaceId}/workflow/${ids.appId}/${ids.taskId}`,
    )

    await pendingDownload.arrived
    unmount()
    pendingDownload.release()
    await Promise.resolve()
    await Promise.resolve()

    expect(downloadUrlMock).not.toHaveBeenCalled()
  })

  it.each([
    `/log-exports/invalid/workflow/${ids.appId}/${ids.taskId}`,
    `/log-exports/${ids.workspaceId}/unknown/${ids.appId}/${ids.taskId}`,
    `/log-exports/${ids.workspaceId}/workflow/invalid/${ids.taskId}`,
    `/log-exports/${ids.workspaceId}/workflow/${ids.appId}/invalid`,
  ])('rejects invalid route %s without calling the API', (invalidPath) => {
    renderPage(invalidPath)

    expect(screen.getByRole('alert')).toHaveTextContent('appLog.export.downloadExpired')
    expect(screen.getByRole('link', { name: 'common.operation.back' })).toHaveAttribute('href', '/')
    expect(
      fake.console.apps.byAppId.workflowLogExports.byTaskId.downloadUrl.post,
    ).not.toHaveBeenCalled()
  })
})
