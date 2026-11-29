import type { consoleClient } from '@/service/console'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { API_PREFIX } from '@/config'
import { consoleQuery } from '@/service/console'
import { createHttpError } from '@/service/http-error'
import { createQueryClientWrapper } from '@/test/console/query-client'
import { createDeferred } from '@/test/deferred'
import { createTestQueryClient } from '@/test/query-client'
import { LogExportDownloadPage } from '../download-page'

const api = vi.hoisted(() => ({
  current: vi.fn<typeof consoleClient.workspaces.current.summary.get>(),
  workspaces: vi.fn<typeof consoleClient.workspaces.get>(),
  switchWorkspace: vi.fn<typeof consoleClient.workspaces.switch.post>(),
  conversationStatus:
    vi.fn<typeof consoleClient.apps.byAppId.conversationLogExports.byTaskId.get>(),
  workflowStatus: vi.fn<typeof consoleClient.apps.byAppId.workflowLogExports.byTaskId.get>(),
  agentStatus: vi.fn<typeof consoleClient.agent.byAgentId.logExports.byTaskId.get>(),
  reload: vi.fn(),
}))

// boundary: Script workspace and export lookups without replacing generated options or Query.
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'workspaces.current.summary.get': api.current,
      'workspaces.get': api.workspaces,
      'workspaces.switch.post': api.switchWorkspace,
      'apps.byAppId.conversationLogExports.byTaskId.get': api.conversationStatus,
      'apps.byAppId.workflowLogExports.byTaskId.get': api.workflowStatus,
      'agent.byAgentId.logExports.byTaskId.get': api.agentStatus,
    }),
  }
})

const workspaceId = 'workspace-1'
const currentWorkspace = {
  id: workspaceId,
  name: 'Current Workspace',
  credits: null,
  plan: null,
  role: 'owner' as const,
}
const otherWorkspace = { id: 'workspace-2', name: 'Other Workspace', current: false }
const appId = 'app-1'
const taskId = 'task-1'
const downloadName = 'common.operation.download'
const changeName = 'common.operation.change'

function renderPage(
  kind: Parameters<typeof LogExportDownloadPage>[0]['kind'],
  target = workspaceId,
  queryClient = createTestQueryClient(),
) {
  return render(
    <LogExportDownloadPage workspaceId={target} kind={kind} appId={appId} taskId={taskId} />,
    { wrapper: createQueryClientWrapper(queryClient) },
  )
}

beforeEach(() => {
  vi.resetAllMocks()
  api.current.mockResolvedValue(currentWorkspace)
  api.workspaces.mockResolvedValue({
    workspaces: [{ id: workspaceId, name: 'Current Workspace', current: true }, otherWorkspace],
  })
  const ready = { task_id: taskId, status: 'ready' as const }
  api.conversationStatus.mockResolvedValue(ready)
  api.workflowStatus.mockResolvedValue(ready)
  api.agentStatus.mockResolvedValue(ready)
  vi.stubGlobal('location', { ...window.location, reload: api.reload })
})

afterEach(() => vi.unstubAllGlobals())

it.each([
  [
    'conversation',
    `/apps/${appId}/conversation-log-exports`,
    api.conversationStatus,
    { app_id: appId },
  ],
  ['workflow', `/apps/${appId}/workflow-log-exports`, api.workflowStatus, { app_id: appId }],
  ['agent', `/agent/${appId}/log-exports`, api.agentStatus, { agent_id: appId }],
] as const)(
  'links a ready %s export in the current workspace to its download endpoint',
  async (kind, path, status, params) => {
    renderPage(kind)

    expect(await screen.findByRole('link', { name: downloadName })).toHaveAttribute(
      'href',
      `${API_PREFIX}${path}/${taskId}/file`,
    )
    expect(status).toHaveBeenCalledWith({ params: { ...params, task_id: taskId } })
    expect(api.workspaces).not.toHaveBeenCalled()
    expect(api.switchWorkspace).not.toHaveBeenCalled()
  },
)

it('reloads only after the user confirms a successful switch to the export workspace', async () => {
  const user = userEvent.setup()
  const queryClient = createTestQueryClient()
  queryClient.setQueryData(consoleQuery.workspaces.current.summary.get.queryKey(), {
    ...currentWorkspace,
    id: otherWorkspace.id,
    name: otherWorkspace.name,
  })
  const freshWorkspace = createDeferred<typeof currentWorkspace>()
  api.current.mockReturnValue(freshWorkspace.promise)
  const switched =
    createDeferred<Awaited<ReturnType<typeof consoleClient.workspaces.switch.post>>>()
  api.switchWorkspace.mockReturnValue(switched.promise)
  renderPage('workflow', otherWorkspace.id, queryClient)

  await waitFor(() => expect(api.current).toHaveBeenCalledOnce())
  expect(api.workflowStatus).not.toHaveBeenCalled()
  freshWorkspace.resolve(currentWorkspace)
  const change = await screen.findByRole('button', { name: changeName })
  expect(screen.getByText(otherWorkspace.name, { exact: false })).toBeInTheDocument()
  expect(screen.queryByRole('link', { name: downloadName })).not.toBeInTheDocument()
  expect(api.workflowStatus).not.toHaveBeenCalled()
  expect(api.switchWorkspace).not.toHaveBeenCalled()

  await user.click(change)
  expect(api.switchWorkspace).toHaveBeenCalledWith({ body: { tenant_id: otherWorkspace.id } })
  expect(api.reload).not.toHaveBeenCalled()

  switched.resolve({ result: 'success', new_tenant: { id: otherWorkspace.id } })
  await waitFor(() => expect(api.reload).toHaveBeenCalledOnce())
})

it('offers neither download nor switching to a workspace absent from membership', async () => {
  renderPage('workflow', 'nonmember-workspace')

  expect(await screen.findByRole('alert')).toBeInTheDocument()
  expect(screen.queryByRole('link', { name: downloadName })).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: changeName })).not.toBeInTheDocument()
  expect(api.workflowStatus).not.toHaveBeenCalled()
  expect(api.switchWorkspace).not.toHaveBeenCalled()
})

it.each(['pending', 'missing'] as const)(
  'withholds the download link for a %s task',
  async (state) => {
    if (state === 'pending')
      api.workflowStatus.mockResolvedValue({ task_id: taskId, status: state })
    else api.workflowStatus.mockRejectedValue(createHttpError(new Response(null, { status: 404 })))
    renderPage('workflow')

    expect(await screen.findByRole('alert')).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: downloadName })).not.toBeInTheDocument()
  },
)
