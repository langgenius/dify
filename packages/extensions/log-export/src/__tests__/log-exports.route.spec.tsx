import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { StrictMode } from 'react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import { toast } from '@/app/notifications'
import { createErrorToastCaches } from '@/app/query-error-toast'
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

const originalLocation = window.location
const locationAssignMock = vi.fn()
const locationReplaceMock = vi.fn()

const fake = setupFakeApi(() => ({
  console: {
    refreshToken: {
      post: () => ({ result: 'success' }),
    },
    workspaces: {
      switch: {
        post: ({ body }) => ({
          result: 'success',
          new_tenant: { id: body.tenant_id },
        }),
      },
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
    ...createErrorToastCaches(),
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
  return { ...view, queryClient, router }
}

beforeEach(() => {
  downloadUrlMock.mockReset()
  locationAssignMock.mockReset()
  locationReplaceMock.mockReset()
  vi.stubGlobal('location', {
    href: originalLocation.href,
    origin: originalLocation.origin,
    pathname: originalLocation.pathname,
    search: originalLocation.search,
    hash: originalLocation.hash,
    assign: locationAssignMock,
    replace: locationReplaceMock,
  })
})

afterEach(() => {
  vi.stubGlobal('location', originalLocation)
  vi.restoreAllMocks()
  for (const frame of document.querySelectorAll('iframe[name^="log-export-"]')) frame.remove()
})

function holdDownloadUrl(kind: 'conversation' | 'workflow' | 'agent') {
  return kind === 'conversation'
    ? hold(fake.console.apps.byAppId.conversationLogExports.byTaskId.downloadUrl.post)
    : kind === 'workflow'
      ? hold(fake.console.apps.byAppId.workflowLogExports.byTaskId.downloadUrl.post)
      : hold(fake.console.agent.byAgentId.logExports.byTaskId.downloadUrl.post)
}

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
    'requests a download URL once under StrictMode for %s exports, updates the persistent status region, and switches workspace when opening logs',
    async (kind, expectedUrl, expectedLogsPath) => {
      const user = userEvent.setup()
      const pendingInitial = holdDownloadUrl(kind)

      renderPage(`/log-exports/${ids.workspaceId}/${kind}/${ids.appId}/${ids.taskId}`)

      await pendingInitial.arrived
      const statusRegion = screen.getByRole('status')
      expect(statusRegion).toHaveTextContent('appLog.export.loading')
      pendingInitial.release()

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

      // Keeps the same status live region mounted across loading -> ready so assistive tech announces completion.
      expect(screen.getByRole('status')).toBe(statusRegion)
      expect(statusRegion).toHaveTextContent('appLog.export.progressReady')
      expect(screen.getAllByRole('button')).toHaveLength(2)
      expect(fake.console.workspaces.switch.post).not.toHaveBeenCalled()

      await user.click(screen.getByRole('button', { name: 'common.operation.download' }))
      await waitFor(() => {
        expect(downloadUrlMock).toHaveBeenCalledTimes(2)
      })
      expect(fake.console.workspaces.switch.post).not.toHaveBeenCalled()

      await user.click(screen.getByRole('button', { name: 'appLog.title' }))
      await waitFor(() => {
        expect(locationAssignMock).toHaveBeenCalledExactlyOnceWith(expectedLogsPath)
      })
      expect(fake.console.workspaces.switch.post).toHaveBeenCalledExactlyOnceWith({
        body: { tenant_id: ids.workspaceId },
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
    'shows an in-place error with retry on %s %i and preserves focus on the action button when retry succeeds',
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

      const statusRegion = screen.getByRole('status')
      expect(await screen.findByRole('alert')).toHaveTextContent(expectedKey)
      expect(router.state.location.pathname).toBe(path)
      expect(downloadUrlMock).not.toHaveBeenCalled()

      const pendingRetry = holdDownloadUrl(kind)
      const primaryButton = screen.getByRole('button', { name: 'common.operation.retry' })
      await user.click(primaryButton)
      await pendingRetry.arrived
      // Keeps the error block and primary button mounted and focused while the retry request is in flight.
      expect(screen.getByRole('alert')).toHaveTextContent(expectedKey)
      expect(primaryButton).toHaveAttribute('aria-disabled', 'true')
      expect(primaryButton).toHaveFocus()

      pendingRetry.release()
      await waitFor(() => {
        expect(downloadUrlMock).toHaveBeenCalledTimes(1)
      })
      // Keeps the same button and live region mounted across error -> ready so focus does not drop to body.
      expect(screen.getByRole('status')).toBe(statusRegion)
      expect(statusRegion).toHaveTextContent('appLog.export.progressReady')
      expect(primaryButton.isConnected).toBe(true)
      expect(primaryButton).toHaveFocus()
      expect(primaryButton).toHaveAccessibleName('common.operation.download')
    },
  )

  it('shows an error toast and keeps the logs button usable when switching workspaces fails', async () => {
    const user = userEvent.setup()
    const errorToast = vi.spyOn(toast, 'error').mockImplementation(() => '')
    fake.console.workspaces.switch.post.mockRejectedValueOnce(
      apiError({
        status: 403,
        code: 'account_not_link_tenant',
        message: 'Account not link tenant',
      }),
    )

    renderPage(`/log-exports/${ids.workspaceId}/workflow/${ids.appId}/${ids.taskId}`)

    await waitFor(() => {
      expect(downloadUrlMock).toHaveBeenCalledTimes(1)
    })

    const logsButton = screen.getByRole('button', { name: 'appLog.title' })
    await user.click(logsButton)

    await waitFor(() => {
      expect(errorToast).toHaveBeenCalledExactlyOnceWith(
        'requestErrors.code.account_not_link_tenant',
      )
    })
    expect(locationAssignMock).not.toHaveBeenCalled()
    expect(logsButton).not.toHaveAttribute('aria-disabled')
  })

  it('does not open the logs when the page is left while the workspace is switching', async () => {
    const user = userEvent.setup()
    const pendingSwitch = hold(fake.console.workspaces.switch.post)
    const { queryClient, unmount } = renderPage(
      `/log-exports/${ids.workspaceId}/workflow/${ids.appId}/${ids.taskId}`,
    )

    await user.click(await screen.findByRole('button', { name: 'appLog.title' }))
    await pendingSwitch.arrived
    unmount()
    pendingSwitch.release()
    await waitFor(() => {
      expect(queryClient.isMutating()).toBe(0)
    })

    expect(locationAssignMock).not.toHaveBeenCalled()
  })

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
    expect(screen.getByRole('status')).toHaveTextContent('appLog.export.progressReady')
  })

  it('hands over to sign-in with the download as the return target when the session refresh fails', async () => {
    const path = `/log-exports/${ids.workspaceId}/workflow/${ids.appId}/${ids.taskId}`
    window.location.pathname = path
    fake.console.apps.byAppId.workflowLogExports.byTaskId.downloadUrl.post.mockRejectedValueOnce(
      apiError({ status: 401, code: 'unauthorized', message: 'Unauthorized' }),
    )
    fake.console.refreshToken.post.mockRejectedValueOnce(
      apiError({ status: 401, code: 'unauthorized', message: 'Refresh expired' }),
    )

    const { queryClient } = renderPage(path)

    await waitFor(() => {
      expect(window.location.href).toBe(
        `${originalLocation.origin}/signin?redirect_url=${encodeURIComponent(path)}`,
      )
    })
    await waitFor(() => {
      expect(queryClient.isMutating()).toBe(0)
    })
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(screen.getByRole('status')).toHaveTextContent('appLog.export.loading')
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

    const { queryClient, unmount } = renderPage(
      `/log-exports/${ids.workspaceId}/workflow/${ids.appId}/${ids.taskId}`,
    )

    await pendingDownload.arrived
    const downloadMutation = queryClient
      .getMutationCache()
      .getAll()
      .find((mutation) => mutation.state.status === 'pending')
    expect(downloadMutation).toBeDefined()

    unmount()
    pendingDownload.release()
    await waitFor(() => {
      expect(downloadMutation?.state.status).toBe('success')
    })
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0))
    })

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
