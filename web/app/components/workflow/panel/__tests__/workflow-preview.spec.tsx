import type { ComponentProps } from 'react'
import type { Shape } from '../../store/workflow'
import type { HumanInputFilledFormData, HumanInputFormData } from '@/types/workflow'
import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import copy from 'copy-to-clipboard'
import { useNodes } from 'reactflow'
import {
  createNode,
  createNodeTracing,
  createStartNode,
  createTriggerNode,
  createWorkflowRunningData,
} from '@/app/components/workflow/__tests__/fixtures'
import { UserActionButtonType } from '@/app/components/workflow/nodes/human-input/types'
import { BlockEnum, InputVarType, WorkflowRunningStatus } from '@/app/components/workflow/types'
import { useWorkflowGeneratorStore } from '@/app/components/workflow/workflow-generator/store'
import { toast } from '@/app/notifications'
import { consoleQuery } from '@/service/console'
import { submitHumanInputForm } from '@/service/workflow'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createRouterTestRenderer } from '@/test/navigation'
import { renderWorkflowEditor as renderWorkflowEditorWithoutRouter } from '@/test/workflow-editor'
import WorkflowPreview from '../workflow-preview'

const renderWorkflowEditor = createRouterTestRenderer(renderWorkflowEditorWithoutRouter)

vi.mock('@/config', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/config')>()),
  ENABLE_FEATURE_PREVIEW: true,
  ENABLE_HITL_IM: true,
}))

vi.mock('copy-to-clipboard', () => ({ default: vi.fn() }))
const getChildExecutions = vi.hoisted(() =>
  vi.fn<
    typeof import('@/service/console').consoleClient.apps.byAppId.workflowRuns.byRunId.nodeExecutions.byNodeExecutionId.children.get
  >(),
)
const getTraceRun = vi.hoisted(() =>
  vi.fn<
    typeof import('@/service/console').consoleClient.apps.byAppId.traceRuns.bySourceKind.bySourceId.get
  >(),
)
const getCallStatuses = vi.hoisted(() =>
  vi.fn<
    typeof import('@/service/console').consoleClient.apps.byAppId.workflowRuns.byWorkflowRunId.agentCallStatuses.get
  >(),
)
const preflight = vi.hoisted(() =>
  vi.fn<
    typeof import('@/service/console').consoleClient.apps.byAppId.workflows.draft.testCredentials.preflight.post
  >(),
)
const credentialInfo = vi.hoisted(() => vi.fn())
const getPauseDetails = vi.hoisted(() =>
  vi.fn<
    typeof import('@/service/console').consoleClient.workflow.byWorkflowRunId.pauseDetails.get
  >(),
)
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleClientResponses, withConsoleResponses } =
    await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleClient: withConsoleClientResponses(actual.consoleClient, {
      'apps.byAppId.workflowRuns.byWorkflowRunId.agentCallStatuses.get': getCallStatuses,
    }),
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'apps.byAppId.traceRuns.bySourceKind.bySourceId.get': getTraceRun,
      'apps.byAppId.workflowRuns.byRunId.nodeExecutions.byNodeExecutionId.children.get':
        getChildExecutions,
      'apps.byAppId.workflows.draft.testCredentials.preflight.post': preflight,
      'workspaces.current.toolProvider.builtin.byProvider.credential.info.get': credentialInfo,
      'workflow.byWorkflowRunId.pauseDetails.get': getPauseDetails,
    }),
  }
})
vi.mock('@/service/workflow', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/service/workflow')>()),
  submitHumanInputForm: vi.fn(),
}))
vi.mock('react-i18next', async () => {
  const actual = await vi.importActual<typeof import('react-i18next')>('react-i18next')
  const { createInstance } = await vi.importActual<typeof import('i18next')>('i18next')
  const { createReactI18nextMock } = await import('@/test/i18n-mock')
  const { default: translations } = await import('@/i18n/locales/en-US/workflow.json')
  const i18n = createInstance()
  await i18n.init({
    lng: 'en-US',
    fallbackLng: false,
    keySeparator: false,
    resources: { 'en-US': { workflow: translations } },
  })
  return {
    ...actual,
    ...createReactI18nextMock(),
    Trans: (props: ComponentProps<typeof actual.Trans>) => <actual.Trans {...props} i18n={i18n} />,
  }
})

const renderPreview = (options: Parameters<typeof renderWorkflowEditor>[1] = {}) =>
  renderWorkflowEditor(<WorkflowPreview />, options)
const mockSubmitHumanInputForm = vi.mocked(submitHumanInputForm)

// Preload the real renderer so output assertions wait for preview state changes.
beforeAll(async () => {
  await import('@/app/components/base/markdown/streamdown-wrapper')
})

type PreviewRun = NonNullable<Shape['workflowRunningData']>
const createPreviewRunningData = (overrides: Partial<PreviewRun> = {}): PreviewRun => ({
  ...createWorkflowRunningData(),
  ...overrides,
})

type WorkflowResult = NonNullable<ReturnType<typeof createWorkflowRunningData>['result']>

const createWorkflowResult = (overrides: Partial<WorkflowResult> = {}): WorkflowResult => ({
  status: WorkflowRunningStatus.Running,
  inputs_truncated: false,
  process_data_truncated: false,
  outputs_truncated: false,
  ...overrides,
})

const createHumanInputFormData = (
  overrides: Partial<HumanInputFormData> = {},
): HumanInputFormData => ({
  form_id: 'form-1',
  node_id: 'human-node-1',
  node_title: 'Need Approval',
  form_content: 'Before {{#$output.reason#}} after',
  inputs: [
    {
      type: InputVarType.paragraph,
      output_variable_name: 'reason',
      default: { type: 'constant', value: '', selector: [] },
    },
  ],
  actions: [{ id: 'approve', title: 'Approve', button_style: UserActionButtonType.Primary }],
  form_token: 'token-1',
  resolved_default_values: {},
  display_in_ui: true,
  expiration_time: 2_000_000_000,
  ...overrides,
})

const createHumanInputFilledFormData = (
  overrides: Partial<HumanInputFilledFormData> = {},
): HumanInputFilledFormData => ({
  form_id: 'form-1',
  node_id: 'node-1',
  node_title: 'Previous approval',
  rendered_content: 'Already approved',
  action_id: 'approve',
  action_text: 'Approve',
  ...overrides,
})

const createConnectionTool = (id = 'tool-1', data: Record<string, unknown> = {}) =>
  createNode({
    id,
    data: {
      type: BlockEnum.Tool,
      title: `Tool ${id}`,
      provider_id: 'provider',
      provider_name: 'Test Provider',
      provider_type: 'builtin',
      tool_name: 'search',
      tool_parameters: {},
      tool_configurations: {},
      credential_source: 'end_user',
      end_user_auth: { allowed_credential_types: ['api-key'] },
      test_credential_id: 'key-1',
      ...data,
    },
  })

function ConnectionGraph() {
  const nodes = useNodes()
  return <output aria-label="Connection graph">{JSON.stringify(nodes)}</output>
}
const readConnectionGraph = () =>
  JSON.parse(screen.getByLabelText('Connection graph').textContent) as ReturnType<
    typeof createNode
  >[]

const connectionReadiness = (status: 'connected' | 'invalid' = 'connected') => ({
  ready: status === 'connected',
  credentials: [
    { node_id: 'tool-1', node_ids: ['tool-1'], credential_id: 'key-1', status, check: null },
  ],
})

const renderConnectionPreview = ({
  startNode = createStartNode(),
  nodes = [createConnectionTool()],
  sync = vi.fn(async () => ({ hash: 'hash', updatedAt: 1 })),
  handleRun = vi.fn(),
  initialStoreState = {},
}: {
  startNode?: ReturnType<typeof createStartNode>
  nodes?: ReturnType<typeof createNode>[]
  sync?: () => Promise<{ hash: string; updatedAt: number } | null>
  handleRun?: (params: unknown) => void
  initialStoreState?: Partial<Shape>
} = {}) => {
  const { queryClient } = createConsoleQueryWrapper({
    workspacePermissionKeys: ['credential.use', 'credential.create', 'credential.manage'],
  })
  queryClient.setQueryData(consoleQuery.workspaces.current.tools.builtin.get.queryKey(), [])
  queryClient.setQueryData(
    consoleQuery.workspaces.current.toolProvider.builtin.byProvider.credential.schema.byCredentialType.get.queryKey(
      {
        input: { params: { provider: 'provider', credential_type: 'api-key' } },
      },
    ),
    [],
  )
  const rendered = renderWorkflowEditor(
    <>
      <WorkflowPreview />
      <ConnectionGraph />
    </>,
    {
      resource: { kind: 'app', appId: 'app-1', mode: 'workflow' },
      nodes: [startNode, ...nodes],
      edges: [],
      initialStoreState: {
        showDebugAndPreviewPanel: true,
        showInputsPanel: true,
        ...initialStoreState,
      },
      hooksStoreProps: { handleRun, doSyncWorkflowDraft: sync },
      queryClient,
    },
  )
  return { ...rendered, sync, handleRun }
}

beforeEach(() => {
  getTraceRun.mockImplementation(async ({ params }) => ({
    status: 'not_collected',
    source_kind: params.source_kind,
    source_id: params.source_id,
  }))
  getChildExecutions.mockReset()
  getCallStatuses.mockReset()
  getPauseDetails.mockReset()
  mockSubmitHumanInputForm.mockReset().mockResolvedValue({ result: 'success' })
  vi.mocked(copy).mockReset().mockResolvedValue(true)
  vi.spyOn(toast, 'success')
  useWorkflowGeneratorStore.setState({ isOpen: false })
  preflight.mockReset().mockResolvedValue({ ready: true, credentials: [] })
  credentialInfo.mockReset().mockResolvedValue({
    credentials: [
      {
        id: 'key-1',
        name: 'Workspace key',
        provider: 'provider',
        credential_type: 'api-key',
        is_default: true,
      },
    ],
    supported_credential_types: ['api-key'],
    allow_custom_token: true,
  })
})
afterEach(() => vi.restoreAllMocks())

const createFailedRun = (error: string) =>
  createPreviewRunningData({
    result: createWorkflowResult({ status: WorkflowRunningStatus.Failed, error: 'Run failed' }),
    tracing: [createNodeTracing({ title: 'Summarize', status: 'failed', error })],
  })

it.each([
  { mode: 'workflow' as const, error: 'Variable summary not found' },
  { mode: 'advanced-chat' as const, error: 'Variable summary not found' },
  { mode: 'workflow' as const, error: "Variable 'summary' does not exist" },
  { mode: 'workflow' as const, error: "Variable ['upstream', 'output'] does not exist" },
])('opens refine for $mode when failed with "$error"', async ({ mode, error }) => {
  const user = userEvent.setup()
  renderPreview({
    resource: { kind: 'app', appId: 'app-1', mode, collaborationEnabled: false },
    initialStoreState: { workflowRunningData: createFailedRun(error) },
  })

  await user.click(screen.getByRole('button', { name: /workflowGenerator\.refineTitle/i }))

  expect(useWorkflowGeneratorStore.getState()).toMatchObject({
    isOpen: true,
    intent: 'refine',
    mode,
    currentAppMode: mode,
    currentAppId: 'app-1',
    initialInstruction: expect.stringContaining(error),
  })
})

it('does not offer workflow refinement for a provider failure', () => {
  renderPreview({
    resource: { kind: 'app', appId: 'app-1', mode: 'workflow', collaborationEnabled: false },
    initialStoreState: { workflowRunningData: createFailedRun('Provider quota exceeded') },
  })

  expect(
    screen.queryByRole('button', { name: /workflowGenerator\.refineTitle/i }),
  ).not.toBeInTheDocument()
})

it('validates the real input form before starting a run and clears the preview state on close', async () => {
  const user = userEvent.setup()
  const handleRun = vi.fn()
  const { store } = renderPreview({
    nodes: [
      createStartNode({
        data: {
          variables: [
            {
              type: InputVarType.textInput,
              variable: 'query',
              label: 'Question',
              required: true,
              max_length: 100,
            },
          ],
        },
      }),
    ],
    initialStoreState: { showInputsPanel: true, showDebugAndPreviewPanel: true },
    hooksStoreProps: { handleRun },
  })
  const run = screen.getByRole('button', { name: 'workflow.singleRun.startRun' })
  await user.click(run)
  expect(handleRun).not.toHaveBeenCalled()
  await user.type(screen.getByRole('textbox', { name: /Question/ }), 'What is Dify?')
  await user.click(run)
  expect(handleRun).toHaveBeenCalledWith({ inputs: { query: 'What is Dify?' }, files: [] })
  expect(
    screen.queryByRole('button', { name: 'workflow.singleRun.startRun' }),
  ).not.toBeInTheDocument()
  act(() =>
    store.setState({
      workflowRunningData: createPreviewRunningData({ resultText: 'Streaming answer' }),
    }),
  )
  expect(await screen.findByText('Streaming answer')).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'common.operation.close' }))
  expect(store.getState().showDebugAndPreviewPanel).toBe(false)
  expect(store.getState().workflowRunningData).toBeUndefined()
  expect(preflight).not.toHaveBeenCalled()
})

it('waits for draft saving and credential preflight before starting a Workflow test run', async () => {
  const user = userEvent.setup()
  let finishSaving!: (value: { hash: string; updatedAt: number }) => void
  let finishPreflight!: (value: ReturnType<typeof connectionReadiness>) => void
  const sync = vi.fn(
    () =>
      new Promise<{ hash: string; updatedAt: number }>((resolve) => {
        finishSaving = resolve
      }),
  )
  preflight.mockImplementation(
    () =>
      new Promise((resolve) => {
        finishPreflight = resolve
      }),
  )
  const { handleRun } = renderConnectionPreview({ sync })

  expect(screen.getByText('Test Run')).toBeVisible()
  expect(screen.getByRole('region', { name: 'share.connections.configure.title' })).toBeVisible()
  const run = screen.getByRole('button', { name: 'workflow.singleRun.startRun' })
  await user.click(run)
  expect(sync).toHaveBeenCalledOnce()
  expect(preflight).not.toHaveBeenCalled()
  expect(handleRun).not.toHaveBeenCalled()
  expect(run).toHaveAttribute('aria-disabled', 'true')

  await act(async () => finishSaving({ hash: 'saved', updatedAt: 1 }))
  await waitFor(() => expect(preflight).toHaveBeenCalledWith({ params: { app_id: 'app-1' } }))
  expect(handleRun).not.toHaveBeenCalled()
  await act(async () => finishPreflight(connectionReadiness()))
  await waitFor(() => expect(handleRun).toHaveBeenCalledExactlyOnceWith({ inputs: {}, files: [] }))
  expect(
    screen.queryByRole('button', { name: 'workflow.singleRun.startRun' }),
  ).not.toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'share.connections.configure.title' })).toBeVisible()
})

it('validates required inputs before saving and checking test credentials', async () => {
  const user = userEvent.setup()
  preflight.mockResolvedValue(connectionReadiness())
  const { sync, handleRun } = renderConnectionPreview({
    startNode: createStartNode({
      data: {
        variables: [
          {
            type: InputVarType.textInput,
            variable: 'query',
            label: 'Question',
            required: true,
            max_length: 100,
          },
        ],
      },
    }),
  })
  const run = screen.getByRole('button', { name: 'workflow.singleRun.startRun' })
  await user.click(run)
  expect(sync).not.toHaveBeenCalled()
  expect(preflight).not.toHaveBeenCalled()
  expect(handleRun).not.toHaveBeenCalled()

  await user.type(screen.getByRole('textbox', { name: /Question/ }), 'What is Dify?')
  await user.click(run)
  await waitFor(() =>
    expect(handleRun).toHaveBeenCalledWith({ inputs: { query: 'What is Dify?' }, files: [] }),
  )
})

it.each([
  {
    failure: 'invalid' as const,
    setupPreflight: () => preflight.mockResolvedValue(connectionReadiness('invalid')),
    syncResult: { hash: 'saved', updatedAt: 1 },
    bannerRole: 'status' as const,
    bannerText: 'share.connections.apiKeys.warning',
    preflightCalls: 1,
  },
  {
    failure: 'request-error' as const,
    setupPreflight: () => preflight.mockRejectedValue(new Error('preflight unavailable')),
    syncResult: { hash: 'saved', updatedAt: 1 },
    bannerRole: 'alert' as const,
    bannerText: 'common.api.actionFailed',
    preflightCalls: 1,
  },
  {
    failure: 'save-error' as const,
    setupPreflight: () => preflight.mockResolvedValue(connectionReadiness('invalid')),
    syncResult: null,
    bannerRole: 'alert' as const,
    bannerText: 'common.api.actionFailed',
    preflightCalls: 0,
  },
])(
  'keeps connection setup and does not run after $failure',
  async ({ setupPreflight, syncResult, bannerRole, bannerText, preflightCalls }) => {
    const user = userEvent.setup()
    setupPreflight()
    const sync = vi.fn(async () => syncResult)
    const { handleRun } = renderConnectionPreview({ sync })

    await user.click(screen.getByRole('button', { name: 'workflow.singleRun.startRun' }))
    const setup = screen.getByRole('region', { name: 'share.connections.configure.title' })
    expect(await within(setup).findByRole(bannerRole)).toHaveTextContent(bannerText)
    expect(screen.getByRole('button', { name: 'workflow.singleRun.startRun' })).toBeDisabled()
    expect(handleRun).not.toHaveBeenCalled()
    expect(preflight).toHaveBeenCalledTimes(preflightCalls)
  },
)

it('saves only the selected independent authentication root and leaves reuse and workspace nodes out of setup', async () => {
  const user = userEvent.setup()
  const sync = vi.fn(async () => ({ hash: 'saved', updatedAt: 1 }))
  preflight.mockResolvedValue({
    ready: false,
    credentials: [
      ...connectionReadiness().credentials,
      {
        node_id: 'tool-2',
        node_ids: ['tool-2'],
        credential_id: null,
        status: 'disconnected',
        check: null,
      },
    ],
  })
  renderConnectionPreview({
    nodes: [
      createConnectionTool('tool-1', { test_credential_id: undefined }),
      createConnectionTool('tool-2', { test_credential_id: undefined }),
      createConnectionTool('reuse', { credential_source: 'reuse_node', reuse_node_id: 'tool-1' }),
      createConnectionTool('workspace', { credential_source: 'workspace' }),
    ],
    sync,
  })
  const setup = screen.getByRole('region', { name: 'share.connections.configure.title' })
  const rows = within(setup).getAllByRole('listitem', { name: 'Test Provider' })
  expect(rows).toHaveLength(2)
  expect(within(setup).queryByText('Tool reuse')).not.toBeInTheDocument()
  expect(within(setup).queryByText('Tool workspace')).not.toBeInTheDocument()
  const selector = await within(rows[0]!).findByRole('button', {
    name: /share.connections.setup.selectConnection/,
  })
  await user.click(selector)
  const picker = await screen.findByRole('dialog', { name: 'plugin.auth.authorization' })
  const option = await within(picker).findByRole('button', { name: /^Workspace key/ })
  expect(option).toBeEnabled()
  await user.click(option)
  await waitFor(() =>
    expect(readConnectionGraph().find((node) => node.id === 'tool-1')?.data).toHaveProperty(
      'test_credential_id',
      'key-1',
    ),
  )
  await waitFor(() => expect(sync).toHaveBeenCalledOnce())
  await waitFor(() => expect(preflight).toHaveBeenCalledOnce())
  expect(readConnectionGraph().find((node) => node.id === 'tool-2')?.data).toMatchObject({
    credential_source: 'end_user',
  })
  expect(readConnectionGraph().find((node) => node.id === 'tool-2')?.data).not.toHaveProperty(
    'test_credential_id',
  )
})

it.each([WorkflowRunningStatus.Running, WorkflowRunningStatus.Paused])(
  'prevents credential changes during an existing %s run',
  async (status) => {
    const user = userEvent.setup()
    renderConnectionPreview({
      initialStoreState: {
        showInputsPanel: false,
        workflowRunningData: createPreviewRunningData({ result: createWorkflowResult({ status }) }),
      },
    })
    const configure = screen.getByRole('button', { name: 'share.connections.configure.title' })
    await user.click(configure)
    const dialog = await screen.findByRole('dialog', { name: 'share.connections.configure.title' })
    expect(await within(dialog).findByRole('button', { name: /Workspace key/ })).toHaveAttribute(
      'aria-disabled',
      'true',
    )
    expect(preflight).not.toHaveBeenCalled()
  },
)

it.each([
  { isListening: true, status: WorkflowRunningStatus.Running, label: 'appLog.status.running' },
  { isListening: false, status: WorkflowRunningStatus.Succeeded, label: 'appLog.status.succeeded' },
  { isListening: false, status: WorkflowRunningStatus.Failed, label: 'appLog.status.failed' },
])(
  'opens details for a listening or completed run without output: $status',
  ({ isListening, status, label }) => {
    renderPreview({
      initialStoreState: {
        isListening,
        workflowRunningData: createPreviewRunningData({
          result: createWorkflowResult({ status, files: [] }),
          resultText: '',
        }),
      },
    })
    expect(screen.getByRole('status')).toHaveTextContent(label)
  },
)

it('opens pending human input on pause and submits the token with the entered response', async () => {
  const user = userEvent.setup()
  renderPreview({
    initialStoreState: {
      workflowRunningData: createPreviewRunningData({
        result: createWorkflowResult({ status: WorkflowRunningStatus.Paused, files: [] }),
        humanInputFormDataList: [createHumanInputFormData()],
        humanInputFilledFormDataList: [createHumanInputFilledFormData()],
      }),
    },
  })
  expect(screen.getByText('Need Approval')).toBeInTheDocument()
  expect(await screen.findByText('Already approved', {}, { timeout: 5000 })).toBeInTheDocument()
  await user.type(screen.getByRole('textbox', { name: 'Before' }), 'Looks good')
  await user.click(screen.getByRole('button', { name: 'Approve' }))
  await waitFor(() =>
    expect(mockSubmitHumanInputForm).toHaveBeenCalledWith(
      'token-1',
      {
        inputs: { reason: 'Looks good' },
        action: 'approve',
        form_version: undefined,
      },
      undefined,
    ),
  )
})

it('loads the approval URL for the live run after it pauses and details are opened', async () => {
  const user = userEvent.setup()
  getPauseDetails.mockResolvedValue({
    paused_at: '2026-10-28T00:00:00Z',
    paused_nodes: [
      {
        node_id: 'approval-node',
        node_title: 'Review request',
        pause_type: {
          type: 'human_input',
          form_id: 'approval-form',
          form_version: '2',
          backstage_input_url: 'https://approval.example.com/form/live-approval-token',
        },
      },
    ],
  })
  const { queryClient } = createConsoleQueryWrapper()
  queryClient.setQueryData(
    consoleQuery.apps.byAppId.traceRuns.bySourceKind.bySourceId.get.queryKey({
      input: {
        params: { app_id: 'app-1', source_kind: 'workflow', source_id: 'live-preview-run' },
      },
    }),
    { status: 'not_collected', source_kind: 'workflow', source_id: 'live-preview-run' },
  )
  const { store } = renderPreview({
    queryClient,
    initialStoreState: {
      workflowRunningData: createPreviewRunningData({
        result: createWorkflowResult({ id: 'live-preview-run' }),
      }),
    },
  })

  await user.click(screen.getByText('runLog.detail'))
  expect(screen.getByRole('status')).toHaveTextContent('appLog.status.running')
  expect(getPauseDetails).not.toHaveBeenCalled()

  act(() => {
    store.setState({
      workflowRunningData: createPreviewRunningData({
        result: createWorkflowResult({
          id: 'live-preview-run',
          status: WorkflowRunningStatus.Paused,
        }),
      }),
    })
  })
  await user.click(screen.getByText('runLog.detail'))

  const approval = await screen.findByRole('link', {
    name: '/human-input/live-approval-token common.operation.opensInNewTab',
  })
  expect(approval).toHaveAttribute('href', '/human-input/live-approval-token')
  expect(
    screen.getByText('workflowHumanInput.nodes.humanInput.log.reasonContent'),
  ).toBeInTheDocument()
  expect(getPauseDetails).toHaveBeenCalledWith({ params: { workflow_run_id: 'live-preview-run' } })
})

it('copies the completed output from the result tab', async () => {
  const user = userEvent.setup()
  renderPreview({
    initialStoreState: {
      workflowRunningData: createPreviewRunningData({
        result: createWorkflowResult({ status: WorkflowRunningStatus.Succeeded }),
        resultText: 'final answer',
      }),
    },
  })
  await user.click(screen.getByText('runLog.result'))
  expect(screen.getByText('final answer')).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'common.operation.copy' }))
  expect(copy).toHaveBeenCalledWith('final answer')
  expect(toast.success).toHaveBeenCalledWith('common.actionMsg.copySuccessfully')
})

it.each([false, true])('shows progress while waiting for run data, listening=%s', (isListening) => {
  renderPreview({ initialStoreState: { isListening, workflowRunningData: undefined } })
  expect(screen.getByRole('progressbar', { name: 'common.loading' })).toBeInTheDocument()
})

it.each([
  { status: WorkflowRunningStatus.Stopped, label: 'workflow.tracing.status.stopped' },
  { status: WorkflowRunningStatus.StopUnconfirmed, label: 'agentV2.toolCalls.stopUnconfirmed' },
])(
  'shows $status in an empty trace and keeps partial output without a failure',
  async ({ status, label }) => {
    const user = userEvent.setup()
    renderPreview({
      initialStoreState: {
        workflowRunningData: createPreviewRunningData({
          result: createWorkflowResult({ status, error: 'User requested stop' }),
          tracing: [],
          resultText: 'Partial answer',
        }),
      },
    })
    expect(screen.getByText(label)).toBeInTheDocument()
    expect(screen.queryByRole('progressbar')).not.toBeInTheDocument()
    await user.click(screen.getByText('runLog.result'))
    expect(screen.getByText(label)).toBeInTheDocument()
    expect(screen.getByText('Partial answer')).toBeInTheDocument()
    expect(screen.queryByText('User requested stop')).not.toBeInTheDocument()
  },
)

it.each([true, false])(
  'confirms a stopped draft call while its Agent stays collapsed (streamed call: %s)',
  async (streamed) => {
    vi.useFakeTimers()
    onTestFinished(() => {
      vi.useRealTimers()
    })
    const confirmedAt = '2026-12-25T01:49:56Z'
    const pending = {
      call_id: 'audit',
      node_id: 'agent',
      node_execution_id: 'execution',
      graph_node_execution_id: 'graph-attempt',
      stop_requested_at: '2026-12-25T01:49:52Z',
    }
    getCallStatuses
      .mockResolvedValueOnce({
        workflow_run_id: 'draft-run',
        next_call_id: null,
        items: [{ ...pending, status: 'running', stop_confirmed_at: null, terminal_at: null }],
      })
      .mockResolvedValue({
        workflow_run_id: 'draft-run',
        next_call_id: null,
        items: [
          {
            ...pending,
            status: 'stopped',
            stop_confirmed_at: confirmedAt,
            terminal_at: confirmedAt,
          },
        ],
      })
    const { store } = renderPreview({
      resource: { kind: 'app', appId: 'app-1', mode: 'workflow' },
      initialStoreState: {
        showDebugAndPreviewPanel: true,
        showInputsPanel: false,
        workflowRunningData: createPreviewRunningData({
          result: createWorkflowResult({ id: 'draft-run', status: WorkflowRunningStatus.Stopped }),
          tracing: [
            createNodeTracing({
              id: 'execution',
              node_id: 'agent',
              node_type: BlockEnum.Agent,
              title: 'Audit agent',
              status: 'stopped',
              subagentCalls: streamed
                ? [
                    {
                      call_id: 'audit',
                      target_id: 'temporary-agent',
                      target_kind: 'temporary',
                      created_at: '2026-12-25T01:49:50Z',
                      status: 'running',
                      status_details: { lifecycle_status: 'running' },
                      reply_state: 'pending',
                    },
                  ]
                : undefined,
            }),
          ],
        }),
      },
    })
    const agent = screen.getByRole('button', { name: /Audit agent/ })
    const trace = () => store.getState().workflowRunningData?.tracing?.[0]
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0)
    })
    expect(agent).toHaveAttribute('aria-expanded', 'false')
    expect(getCallStatuses.mock.calls[0]?.[0]).toEqual({
      params: { app_id: 'app-1', workflow_run_id: 'draft-run' },
      query: { limit: 100 },
    })
    expect(trace()?.previewCallStatuses?.audit?.status).toBe('running')
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000)
    })
    expect(trace()?.previewCallStatuses?.audit).toMatchObject({
      status: 'stopped',
      stop_confirmed_at: confirmedAt,
    })
    expect(trace()?.subagentCalls?.[0]?.status).toBe(streamed ? 'stopped' : undefined)
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000)
    })
    expect(getCallStatuses).toHaveBeenCalledTimes(2)
    expect(agent).toHaveAttribute('aria-expanded', 'false')
  },
)

it.each([WorkflowRunningStatus.Failed, WorkflowRunningStatus.Stopped])(
  'does not keep loading the trace of a run that %s before its first node',
  async (status) => {
    const user = userEvent.setup()
    const { store } = renderPreview({
      initialStoreState: {
        workflowRunningData: createPreviewRunningData({
          result: createWorkflowResult(),
          tracing: [],
        }),
      },
    })
    await user.click(screen.getByText('runLog.tracing'))
    expect(screen.getByRole('progressbar', { name: 'common.loading' })).toBeInTheDocument()

    act(() =>
      store.setState({
        workflowRunningData: {
          ...store.getState().workflowRunningData!,
          result: createWorkflowResult({ status }),
        },
      }),
    )
    await user.click(screen.getByText('runLog.tracing'))
    expect(screen.queryByRole('progressbar')).not.toBeInTheDocument()
    expect(screen.getByText('common.noData')).toBeInTheDocument()
  },
)

it('keeps the input form available until a run exists, then exposes results and node traces', async () => {
  const user = userEvent.setup()
  const { store } = renderPreview({ initialStoreState: { showInputsPanel: true } })
  for (const tab of ['result', 'detail', 'tracing'])
    await user.click(screen.getByText(`runLog.${tab}`))
  expect(screen.getByRole('button', { name: 'workflow.singleRun.startRun' })).toBeInTheDocument()
  act(() =>
    store.setState({
      workflowRunningData: createPreviewRunningData({
        result: createWorkflowResult({ status: WorkflowRunningStatus.Succeeded }),
        tracing: [createNodeTracing({ title: 'Prepare response' })],
        resultText: 'Ready',
      }),
    }),
  )
  await user.click(screen.getByText('runLog.result'))
  expect(screen.getByText('Ready')).toBeInTheDocument()
  expect(screen.queryByText(/common.chat.think/)).not.toBeInTheDocument()
  await user.click(screen.getByText('runLog.detail'))
  expect(screen.getByRole('status')).toHaveTextContent('appLog.status.succeeded')
  await user.click(screen.getByText('runLog.tracing'))
  expect(screen.getByText('Prepare response')).toBeInTheDocument()
  act(() =>
    store.setState({
      workflowRunningData: { ...store.getState().workflowRunningData!, resultText: '' },
    }),
  )
  await user.click(screen.getByText('runLog.result'))
  await user.click(screen.getByRole('button', { name: 'runLog.resultEmpty.link' }))
  expect(screen.getByRole('status')).toHaveTextContent('appLog.status.succeeded')
})

it('combines node reasoning and marks it complete when the answer begins streaming', async () => {
  const user = userEvent.setup()
  const { store } = renderPreview({
    initialStoreState: {
      workflowRunningData: createPreviewRunningData({
        resultText: '',
        reasoningContent: { 'llm-1': 'thinking a', 'llm-2': 'thinking b' },
      }),
    },
  })
  await user.click(screen.getByText('runLog.result'))
  expect(screen.getAllByText(/common.chat.thinking/)).toHaveLength(1)
  expect(screen.getByText('thinking a')).toBeInTheDocument()
  expect(screen.getByText('thinking b')).toBeInTheDocument()
  act(() =>
    store.setState({
      workflowRunningData: { ...store.getState().workflowRunningData!, resultText: 'The answer' },
    }),
  )
  expect(await screen.findByText(/common.chat.thought/)).toBeInTheDocument()
  expect(screen.queryByText(/common.chat.thinking/)).not.toBeInTheDocument()
  expect(screen.getByText('The answer')).toBeInTheDocument()
})

it('opens the trace from the partial-success warning', async () => {
  const user = userEvent.setup()
  renderPreview({
    initialStoreState: {
      workflowRunningData: createPreviewRunningData({
        result: createWorkflowResult({ status: 'partial-succeeded', exceptions_count: 1 }),
        tracing: [createNodeTracing({ title: 'Recoverable error' })],
        resultText: 'Ready',
      }),
    },
  })
  await user.click(screen.getByText('runLog.detail'))
  await user.click(screen.getByRole('button', { name: /TRACING/ }))
  expect(screen.getByText('Recoverable error')).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: /TRACING/ })).not.toBeInTheDocument()
})

it('loads nested tool traces using the editor app identity and preview run ID', async () => {
  const user = userEvent.setup()
  getChildExecutions.mockResolvedValue({ data: [] })
  renderPreview({
    resource: { kind: 'app', appId: 'preview-app', mode: 'workflow' },
    initialStoreState: {
      workflowRunningData: createPreviewRunningData({
        result: createWorkflowResult({
          id: 'preview-run',
          status: WorkflowRunningStatus.Succeeded,
        }),
        resultText: 'Completed',
        tracing: [
          createNodeTracing({
            id: 'preview-tool',
            node_type: BlockEnum.Tool,
            title: 'Nested workflow',
            status: 'succeeded',
            expand: true,
            extras: { workflow_tool: true },
          }),
        ],
      }),
    },
  })

  await user.click(
    await screen.findByRole('button', {
      name: (name, element) => name === 'runLog.tracing' && !element.hasAttribute('aria-pressed'),
    }),
  )
  expect(await screen.findByText('common.noData')).toBeInTheDocument()
  expect(getChildExecutions).toHaveBeenCalledWith({
    params: {
      app_id: 'preview-app',
      run_id: 'preview-run',
      node_execution_id: 'preview-tool',
    },
  })
})

it('shows the test run destination from its execution identity', async () => {
  const { queryClient } = createConsoleQueryWrapper()
  queryClient.setQueryData(
    consoleQuery.apps.byAppId.traceRuns.bySourceKind.bySourceId.get.queryKey({
      input: { params: { app_id: 'app-1', source_kind: 'workflow', source_id: 'preview-run' } },
    }),
    {
      status: 'accepted',
      source_kind: 'workflow',
      source_id: 'preview-run',
      provider: 'langfuse',
      trace_url: 'https://traces.example.com/preview-run',
    },
  )
  renderPreview({
    queryClient,
    initialStoreState: {
      workflowRunningData: createPreviewRunningData({
        result: createWorkflowResult({
          id: 'preview-run',
          status: WorkflowRunningStatus.Succeeded,
        }),
      }),
    },
  })
  expect(
    await screen.findByRole('link', {
      name: 'app.tracing.run.viewTrace common.operation.opensInNewTab',
    }),
  ).toHaveAttribute('href', 'https://traces.example.com/preview-run')
})

describe('Evaluation guidance', () => {
  const evaluationHref = '/app/app-1/evaluation'
  const queryGuidance = () =>
    screen.queryByRole('link', { name: 'evaluation.testRunGuidance.action' })
  const renderFinishedRun = ({
    status = WorkflowRunningStatus.Succeeded,
    resultText = 'billing',
    href = evaluationHref,
    nodes = [createStartNode()],
  }: {
    status?: WorkflowRunningStatus
    resultText?: string
    href?: string | null
    nodes?: ReturnType<typeof createNode>[]
  } = {}) =>
    renderWorkflowEditor(<WorkflowPreview evaluationHref={href ?? undefined} />, {
      nodes,
      initialStoreState: {
        workflowRunningData: createPreviewRunningData({
          resultText,
          result: createWorkflowResult({ status, outputs: '{"category":"billing"}' }),
        }),
      },
    })

  it('links to Evaluation below a succeeded result', async () => {
    const user = userEvent.setup()
    renderFinishedRun()
    await user.click(screen.getByRole('button', { name: 'runLog.result' }))

    expect(await screen.findByText('billing')).toBeInTheDocument()
    expect(queryGuidance()).toHaveAttribute('href', evaluationHref)
  })

  it('links to Evaluation in the detail tab when structured output opens it automatically', () => {
    renderFinishedRun({ resultText: '' })

    expect(screen.getByRole('button', { name: 'runLog.detail' })).toHaveAttribute(
      'aria-pressed',
      'true',
    )
    expect(queryGuidance()).toHaveAttribute('href', evaluationHref)
  })

  it.each([
    ['the run is still running', { status: WorkflowRunningStatus.Running }],
    ['the run failed', { status: WorkflowRunningStatus.Failed }],
    ['the run is paused', { status: WorkflowRunningStatus.Paused }],
    ['Evaluation is unavailable', { href: null }],
    ['a trigger starts the workflow', { nodes: [createTriggerNode(BlockEnum.TriggerWebhook)] }],
  ])('does not link to Evaluation when %s', async (_, options) => {
    const user = userEvent.setup()
    renderFinishedRun(options)

    for (const name of ['runLog.result', 'runLog.detail']) {
      const tab = screen.getByRole('button', { name })
      await user.click(tab)
      expect(tab).toHaveAttribute('aria-pressed', 'true')
      expect(queryGuidance()).not.toBeInTheDocument()
    }
  })
})
