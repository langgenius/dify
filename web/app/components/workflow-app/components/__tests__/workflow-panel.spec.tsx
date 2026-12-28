import type {
  GetAppsByAppIdWorkflowsData,
  GetAppsByAppIdWorkflowsResponse,
  WorkflowResponse,
} from '@dify/contracts/api/console/apps/types.gen'
import type { Shape } from '@/app/components/workflow/store/workflow'
import type { consoleClient } from '@/service/console'
import type { fetchRunDetail, fetchTracingList } from '@/service/log'
import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { FeaturesProvider } from '@/app/components/base/features/context'
import { createStartNode } from '@/app/components/workflow/__tests__/fixtures'
import DatasetsDetailProvider from '@/app/components/workflow/datasets-detail-store/provider'
import { useStore } from '@/app/components/workflow/store/workflow'
import { toast } from '@/app/notifications'
import { AppToaster } from '@/app/notifications/app-toaster'
import { EventEmitterContextProvider } from '@/context/event-emitter-provider'
import { seedModelProviderQueries } from '@/test/console/model-provider'
import { createConsoleQueryWrapper, seedAppDetail } from '@/test/console/query-data'
import { seedToolProviders } from '@/test/console/tool-providers'
import { createDeferred } from '@/test/deferred'
import { captureDownloads } from '@/test/download'
import { createAppDetailFixture } from '@/test/fixtures/app'
import { createWorkflowResponseFixture } from '@/test/fixtures/workflow-response'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import { renderWorkflowEditor as renderWorkflowEditorWithoutRouter } from '@/test/workflow-editor'
import WorkflowPanel from '../workflow-panel'

const navigation = createTestNavigation({
  url: '/app/app-123/workflow',
  params: { appId: 'app-123' },
})
const renderWorkflowEditor = createRouterTestRenderer(renderWorkflowEditorWithoutRouter, navigation)

const api = vi.hoisted(() => ({
  exportDSL: vi.fn<typeof consoleClient.apps.byAppId.export.get>(),
  externalTrace: vi.fn<typeof consoleClient.apps.byAppId.traceRuns.bySourceKind.bySourceId.get>(),
  run: vi.fn<typeof fetchRunDetail>(),
  tracing: vi.fn<typeof fetchTracingList>(),
  history:
    vi.fn<
      (input: {
        params: GetAppsByAppIdWorkflowsData['path']
        query: GetAppsByAppIdWorkflowsData['query']
      }) => Promise<GetAppsByAppIdWorkflowsResponse>
    >(),
  update:
    vi.fn<
      typeof import('@/service/console').consoleClient.apps.byAppId.workflows.byWorkflowId.patch
    >(),
  remove:
    vi.fn<
      typeof import('@/service/console').consoleClient.apps.byAppId.workflows.byWorkflowId.delete
    >(),
  retireDebugWorkspaces:
    vi.fn<
      typeof import('@/service/console').consoleClient.apps.byAppId.advancedChat.workflows.draft.conversations.workspaces.retire.post
    >(),
}))
vi.mock('@/service/log', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/service/log')>()),
  fetchRunDetail: api.run,
  fetchTracingList: api.tracing,
}))
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses, withConsoleClientResponses } =
    await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'apps.byAppId.export.get': api.exportDSL,
      'apps.byAppId.workflows.get': api.history,
      'apps.byAppId.workflows.byWorkflowId.patch': api.update,
      'apps.byAppId.workflows.byWorkflowId.delete': api.remove,
      'apps.byAppId.traceRuns.bySourceKind.bySourceId.get': (input) => api.externalTrace(input),
      'workspaces.current.agentProviders.get': async () => [],
      'apps.byAppId.workflows.draft.environmentVariables.get': async () => ({ items: [] }),
    }),
    consoleClient: withConsoleClientResponses(actual.consoleClient, {
      'workspaces.current.triggers.get': async () => [],
      'apps.byAppId.workflows.draft.variables.get': async () => ({ items: [], total: 0 }),
      'apps.byAppId.advancedChat.workflows.draft.conversations.workspaces.retire.post': (input) =>
        api.retireDebugWorkspaces(input),
    }),
  }
})
const version = (overrides: Partial<WorkflowResponse> = {}): WorkflowResponse =>
  createWorkflowResponseFixture({
    id: 'release-1',
    version: '2026-06-01T00:00:00Z',
    marked_name: 'First release',
    graph: { nodes: [], edges: [] },
    created_by: { id: 'user-1', name: 'Alice', email: 'alice@example.com' },
    updated_by: { id: 'user-1', name: 'Alice', email: 'alice@example.com' },
    ...overrides,
  })
let versions: WorkflowResponse[]
const nodes = [createStartNode({ id: 'start', data: { title: 'User input', variables: [] } })]
const logItem = { id: 'log-1', content: 'Answer', isAnswer: true, workflow_run_id: 'run-1' }
function OpenPanels() {
  const showLog = useStore((s) => s.setMessageLogItem)
  const showPreview = useStore((s) => s.setShowDebugAndPreviewPanel)
  const showGlobals = useStore((s) => s.setShowGlobalVariablePanel)
  return (
    <>
      <button type="button" onClick={() => showLog(logItem)}>
        Open message log
      </button>
      <button type="button" onClick={() => showPreview(true)}>
        Open preview
      </button>
      <button type="button" onClick={() => showGlobals(true)}>
        Open global variables
      </button>
    </>
  )
}
function setup(
  initialStoreState: Partial<Shape> = {},
  mode: 'workflow' | 'advanced-chat' = 'workflow',
  {
    appDetail,
    features = {},
  }: {
    appDetail?: Parameters<typeof createAppDetailFixture>[0]
    features?: NonNullable<Parameters<typeof createConsoleQueryWrapper>[0]>['features']
  } = {},
) {
  const { queryClient } = createConsoleQueryWrapper({
    appDslVersion: '0.6.0',
    features,
    systemFeatures: { deployment_edition: 'COMMUNITY' },
  })
  seedModelProviderQueries(queryClient)
  seedToolProviders(queryClient, {
    builtInTools: [],
    customTools: [],
    workflowTools: [],
    mcpTools: [],
  })
  seedAppDetail(
    queryClient,
    createAppDetailFixture({
      id: 'app-123',
      mode,
      workflow: { id: 'release-1', type: 'workflow' },
      ...appDetail,
    }),
  )
  const rendered = renderWorkflowEditor(
    <NuqsTestingAdapter>
      <FeaturesProvider>
        <EventEmitterContextProvider>
          <DatasetsDetailProvider nodes={nodes}>
            <OpenPanels />
            <WorkflowPanel />
            <AppToaster timeout={0} />
          </DatasetsDetailProvider>
        </EventEmitterContextProvider>
      </FeaturesProvider>
    </NuqsTestingAdapter>,
    {
      queryClient,
      nodes,
      historyStore: { nodes, edges: [] },
      initialStoreState,
      resource: { kind: 'app', appId: 'app-123', mode },
    },
  )
  return { ...rendered, user: userEvent.setup() }
}
let originalUrl: string
beforeEach(() => {
  api.exportDSL.mockReset().mockResolvedValue({ data: 'kind: app' })
  api.externalTrace.mockReset().mockResolvedValue({
    status: 'accepted',
    source_kind: 'workflow',
    source_id: 'run-1',
    provider: 'langfuse',
    trace_url: 'https://cloud.langfuse.com/trace/run-1',
  })
  originalUrl = window.location.href
  window.history.replaceState({}, '', '/app/app-123/workflow')
  versions = [version()]
  api.run.mockReset().mockResolvedValue({
    id: 'run-1',
    version: '1',
    graph: { nodes: [], edges: [] },
    inputs: '{}',
    inputs_truncated: false,
    status: 'succeeded',
    outputs: '{}',
    outputs_truncated: false,
    elapsed_time: 1,
    total_tokens: 24,
    total_steps: 2,
    created_by_role: 'account',
    created_by_account: { id: 'user-1', name: 'Alice', email: 'alice@example.com' },
    created_at: 1700000000,
    finished_at: 1700000001,
  })
  api.tracing.mockReset().mockResolvedValue({ data: [] })
  api.retireDebugWorkspaces.mockReset().mockResolvedValue(undefined)
  api.history.mockReset().mockImplementation(async () => ({
    items: versions,
    page: 1,
    limit: 10,
    has_more: false,
  }))
  api.update.mockReset().mockImplementation(async ({ body }) => {
    const updated = version({
      marked_name: body.marked_name ?? '',
      marked_comment: body.marked_comment ?? '',
    })
    versions = [updated]
    return createWorkflowResponseFixture({
      marked_name: body.marked_name ?? '',
      marked_comment: body.marked_comment ?? '',
      id: updated.id,
    })
  })
  api.remove.mockReset().mockImplementation(async () => {
    versions = []
  })
})
afterEach(() => {
  window.history.replaceState({}, '', originalUrl)
  act(() => toast.dismiss())
})

it('loads this app’s version history and protects the published version from deletion', async () => {
  const { user } = setup({ showWorkflowVersionHistoryPanel: true })
  expect(await screen.findByText('First release')).toBeInTheDocument()
  expect(api.history).toHaveBeenCalledWith({
    params: { app_id: 'app-123' },
    query: { page: 1, limit: 10, user_id: undefined, named_only: false },
  })
  expect(screen.getByText('workflowHistory.versionHistory.latest')).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'common.operation.more' }))
  expect(
    screen.queryByRole('menuitem', { name: 'common.operation.delete' }),
  ).not.toBeInTheDocument()
})

it('edits and deletes an older version through this app’s real history actions', async () => {
  versions = [version({ id: 'old-release' })]
  api.update.mockImplementation(async ({ body }) => {
    versions = [
      version({
        marked_name: body.marked_name ?? '',
        marked_comment: body.marked_comment ?? '',
        id: 'old-release',
      }),
    ]
    return createWorkflowResponseFixture({
      marked_name: body.marked_name ?? '',
      marked_comment: body.marked_comment ?? '',
      id: 'old-release',
    })
  })
  const { user } = setup({ showWorkflowVersionHistoryPanel: true })
  await screen.findByText('First release')
  await user.click(screen.getByRole('button', { name: 'common.operation.more' }))
  await user.click(
    await screen.findByRole('menuitem', { name: 'workflowHistory.versionHistory.editVersionInfo' }),
  )
  const dialog = await screen.findByRole('dialog', {
    name: 'workflowHistory.versionHistory.editVersionInfo',
  })
  const title = within(dialog).getByRole('textbox', {
    name: 'workflowHistory.versionHistory.editField.title',
  })
  await user.clear(title)
  await user.type(title, 'Renamed release')
  await user.type(
    within(dialog).getByRole('textbox', {
      name: 'workflowHistory.versionHistory.editField.releaseNotes',
    }),
    'Updated notes',
  )
  await user.click(within(dialog).getByRole('button', { name: 'common.operation.save' }))
  expect(await screen.findByText('Renamed release')).toBeInTheDocument()
  expect(api.update).toHaveBeenCalledExactlyOnceWith({
    params: { app_id: 'app-123', workflow_id: 'old-release' },
    body: { marked_name: 'Renamed release', marked_comment: 'Updated notes' },
  })
  await user.click(screen.getByRole('button', { name: 'common.operation.more' }))
  await user.click(await screen.findByRole('menuitem', { name: 'common.operation.delete' }))
  const confirm = await screen.findByRole('alertdialog')
  await user.click(within(confirm).getByRole('button', { name: 'common.operation.delete' }))
  await waitFor(() =>
    expect(api.remove).toHaveBeenCalledExactlyOnceWith({
      params: { app_id: 'app-123', workflow_id: 'old-release' },
    }),
  )
  await waitFor(() => expect(screen.queryByText('Renamed release')).not.toBeInTheDocument())
})

it('exports a specific workflow version and ignores concurrent export clicks', async () => {
  const downloads = captureDownloads()
  const pendingExport = createDeferred<{ data: string }>()
  api.exportDSL.mockReturnValueOnce(pendingExport.promise)
  const { user } = setup({ showWorkflowVersionHistoryPanel: true }, 'workflow', {
    appDetail: { name: 'My App' },
  })
  await screen.findByText('First release')
  await user.click(screen.getByRole('button', { name: 'common.operation.more' }))
  await user.click(await screen.findByRole('menuitem', { name: 'app.exportApp' }))
  await waitFor(() =>
    expect(api.exportDSL).toHaveBeenCalledExactlyOnceWith({
      params: { app_id: 'app-123' },
      query: { include_secret: false, workflow_id: 'release-1' },
    }),
  )
  await user.click(screen.getByRole('button', { name: 'common.operation.more' }))
  await user.click(await screen.findByRole('menuitem', { name: 'app.exportApp' }))
  expect(api.exportDSL).toHaveBeenCalledTimes(1)
  await act(async () => pendingExport.resolve({ data: 'kind: app' }))
  await waitFor(() => expect(downloads).toHaveLength(1))
  expect(downloads[0]!.filename).toBe('My App.yml')
  expect(await downloads[0]!.blob.text()).toBe('kind: app')
})

it('reopens a closed message log on its default detail tab', async () => {
  const { user } = setup()
  await user.click(screen.getByRole('button', { name: 'Open message log' }))
  expect(await screen.findByRole('tab', { name: 'runLog.detail' })).toHaveAttribute(
    'aria-selected',
    'true',
  )
  expect(api.run).toHaveBeenCalledWith({ kind: 'app', appId: 'app-123' }, 'run-1')
  expect(
    await screen.findByRole('link', {
      name: 'app.tracing.run.viewTrace common.operation.opensInNewTab',
    }),
  ).toHaveAttribute('href', 'https://cloud.langfuse.com/trace/run-1')
  expect(api.externalTrace).toHaveBeenCalledWith({
    params: { app_id: 'app-123', source_kind: 'workflow', source_id: 'run-1' },
  })
  await user.click(screen.getByRole('tab', { name: 'runLog.tracing' }))
  expect(screen.getByRole('tab', { name: 'runLog.tracing' })).toHaveAttribute(
    'aria-selected',
    'true',
  )
  await user.click(screen.getByRole('button', { name: 'common.operation.close' }))
  await waitFor(() =>
    expect(screen.queryByRole('tab', { name: 'runLog.detail' })).not.toBeInTheDocument(),
  )
  await user.click(screen.getByRole('button', { name: 'Open message log' }))
  expect(await screen.findByRole('tab', { name: 'runLog.detail' })).toHaveAttribute(
    'aria-selected',
    'true',
  )
})

async function openAndClosePreview(mode: 'workflow' | 'advanced-chat', separatorName: string) {
  const { user } = setup({}, mode)
  await user.click(screen.getByRole('button', { name: 'Open preview' }))
  expect(await screen.findByRole('separator', { name: separatorName })).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'common.operation.close' }))
  await waitFor(() =>
    expect(screen.queryByRole('separator', { name: separatorName })).not.toBeInTheDocument(),
  )
}

async function openGlobalVariables(mode: 'workflow' | 'advanced-chat') {
  const { user } = setup({}, mode)
  await user.click(screen.getByRole('button', { name: 'Open global variables' }))
  expect(await screen.findByText('workflow.globalVar.title')).toBeInTheDocument()
}

it('opens and closes the test run preview in workflow mode without retiring debug workspaces', async () => {
  await openAndClosePreview('workflow', 'workflow.singleRun.testRun')
  expect(api.retireDebugWorkspaces).not.toHaveBeenCalled()
})

it('opens, closes, and retires debug workspaces for the debug preview in advanced-chat mode', async () => {
  await openAndClosePreview('advanced-chat', 'workflow.common.debugAndPreview')
  expect(api.retireDebugWorkspaces).toHaveBeenCalledExactlyOnceWith({
    params: { app_id: 'app-123' },
  })
})

it('exposes the system variables belonging to workflow mode', async () => {
  await openGlobalVariables('workflow')
  expect(screen.getByText((_, node) => node?.textContent === 'sys.timestamp')).toBeInTheDocument()
  expect(
    screen.getByText('workflow.globalVar.fieldsDescription.triggerTimestamp'),
  ).toBeInTheDocument()
  expect(
    screen.queryByText((_, node) => node?.textContent === 'sys.conversation_id'),
  ).not.toBeInTheDocument()
})

it('exposes the system variables belonging to advanced-chat mode', async () => {
  await openGlobalVariables('advanced-chat')
  expect(
    screen.getByText((_, node) => node?.textContent === 'sys.conversation_id'),
  ).toBeInTheDocument()
  expect(
    screen.getByText((_, node) => node?.textContent === 'sys.dialog_count'),
  ).toBeInTheDocument()
  expect(
    screen.queryByText('workflow.globalVar.fieldsDescription.triggerTimestamp'),
  ).not.toBeInTheDocument()
})

describe('Evaluation guidance after a succeeded test run', () => {
  const openSucceededRun = async (options: Parameters<typeof setup>[2]) => {
    setup(
      {
        showDebugAndPreviewPanel: true,
        workflowRunningData: {
          task_id: 'task-1',
          tracing: [],
          result: {
            status: 'succeeded',
            inputs_truncated: false,
            process_data_truncated: false,
            outputs_truncated: false,
          },
        },
      },
      'workflow',
      options,
    )
    expect(await screen.findByRole('button', { name: 'runLog.detail' })).toHaveAttribute(
      'aria-pressed',
      'true',
    )
  }
  const viewer = { permission_keys: ['app.acl.view_layout', 'app.acl.test_and_run'] }

  it.each([
    ['is enabled', { evaluation_enabled: true }],
    ['can be unlocked by upgrading', { evaluation_upgrade_available: true }],
  ])('links to this app’s Evaluation when it %s', async (_, features) => {
    await openSucceededRun({ appDetail: viewer, features })
    expect(screen.getByRole('link', { name: 'evaluation.testRunGuidance.action' })).toHaveAttribute(
      'href',
      '/app/app-123/evaluation',
    )
  })

  it.each([
    ['Evaluation is unavailable', { appDetail: viewer }],
    [
      'the member can test but not view the app layout',
      {
        appDetail: { permission_keys: ['app.acl.test_and_run'] },
        features: { evaluation_enabled: true },
      },
    ],
    [
      'the workflow is a Custom Evaluator',
      {
        appDetail: { ...viewer, workflow_kind: 'evaluation' as const },
        features: { evaluation_enabled: true },
      },
    ],
  ])('does not link to Evaluation when %s', async (_, options) => {
    await openSucceededRun(options)
    expect(
      screen.queryByRole('link', { name: 'evaluation.testRunGuidance.action' }),
    ).not.toBeInTheDocument()
  })
})
