import type { NodeTracing } from '@/types/workflow'
import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import WorkflowProcessItem from '@/app/components/base/chat/chat/answer/workflow-process'
import { renderWithConsoleQuery } from '@/test/console/query-data'
import { createNodeTracing } from '../../__tests__/fixtures'
import { renderWorkflowComponent } from '../../__tests__/workflow-test-env'
import { BlockEnum, WorkflowRunningStatus } from '../../types'
import TracingPanel from '../tracing-panel'

const mockRequest = vi.hoisted(() => vi.fn())

vi.mock('@/service/base', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/service/base')>()),
  request: mockRequest,
}))

// Monaco is an independent editor boundary; preserve its displayed trace content.
vi.mock('@/app/components/workflow/nodes/_base/components/editor/code-editor', () => ({
  default: ({ value }: { value: unknown }) => <pre>{JSON.stringify(value)}</pre>,
}))

const createTrace = (id: string, overrides: Partial<NodeTracing> = {}): NodeTracing =>
  createNodeTracing({
    id,
    node_id: id,
    node_type: BlockEnum.Tool,
    title: id,
    status: 'succeeded',
    extras: { workflow_tool: true, icon: { content: '✅', background: '#fff' } },
    ...overrides,
  })

describe('Workflow tool tracing', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  function createChatToolProcessItem() {
    const root = createTrace('chat-tool-execution', { expand: true })
    mockRequest.mockImplementation(() => Promise.resolve(Response.json({ data: [] })))
    return (
      <WorkflowProcessItem
        item={{ id: 'answer', isAnswer: true, content: '', workflow_run_id: 'chat-run' }}
        data={{ tracing: [root], status: WorkflowRunningStatus.Succeeded }}
        expand
      />
    )
  }

  it('exposes chat tool internals when console workflow scope is present', async () => {
    const user = userEvent.setup()
    renderWorkflowComponent(createChatToolProcessItem(), {
      resource: { kind: 'app', appId: 'chat-app', mode: 'advanced-chat' },
    })

    await user.click(await screen.findByRole('button', { name: 'runLog.tracing' }))
    await screen.findByText('common.noData')
    expect(mockRequest).toHaveBeenCalledWith(
      expect.stringContaining(
        '/apps/chat-app/workflow-runs/chat-run/node-executions/chat-tool-execution/children',
      ),
      expect.anything(),
      expect.anything(),
    )
  })

  it('hides chat tool internals when console workflow scope is absent', async () => {
    renderWithConsoleQuery(createChatToolProcessItem())

    expect(await screen.findByText('chat-tool-execution')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'runLog.tracing' })).not.toBeInTheDocument()
    expect(mockRequest).not.toHaveBeenCalled()
  })

  it.each([
    [BlockEnum.Iteration, BlockEnum.Loop],
    [BlockEnum.Loop, BlockEnum.Iteration],
  ])('preserves internal Tool details through %s → %s ancestry', async (outerType, innerType) => {
    const user = userEvent.setup()
    const metadata = { total_tokens: 0, total_price: 0, currency: 'USD' }
    const outer = createTrace('outer', {
      node_type: outerType,
      expand: true,
      execution_metadata: { ...metadata, [`${outerType}_duration_map`]: { 0: 1 } },
    })
    const inner = createTrace('inner', {
      index: 2,
      node_type: innerType,
      execution_metadata: {
        ...metadata,
        [`${outerType}_id`]: outer.node_id,
        [`${outerType}_index`]: 0,
        [`${innerType}_duration_map`]: { 0: 1 },
      },
    })
    const tool = createTrace('nested-tool', {
      index: 3,
      inputs: { request: 'Nested request' },
      outputs: { result: 'Nested result' },
      execution_metadata: {
        ...metadata,
        [`${outerType}_id`]: outer.node_id,
        [`${outerType}_index`]: 0,
        [`${innerType}_id`]: inner.node_id,
        [`${innerType}_index`]: 0,
      },
    })
    renderWithConsoleQuery(<TracingPanel list={[outer, inner, tool]} />)

    await user.click(
      screen.getByRole('button', { name: new RegExp(`workflowLogic.nodes.${outerType}`) }),
    )
    await user.click(screen.getByText(`workflow.singleRun.${outerType} 1`))
    await user.click(screen.getByText('inner'))
    await user.click(
      screen.getByRole('button', { name: new RegExp(`workflowLogic.nodes.${innerType}`) }),
    )
    await user.click(screen.getByText(`workflow.singleRun.${innerType} 1`))
    await user.click(screen.getByText('nested-tool'))
    expect(screen.getByText(/Nested request/)).toBeInTheDocument()
    expect(screen.getByText(/Nested result/)).toBeInTheDocument()
  })

  it('keeps workflow-tool tracing on the execution instead of individual retry attempts', async () => {
    const user = userEvent.setup()
    const root = createTrace('root-execution', { node_id: 'approval-tool', expand: true })
    const retry = createTrace('root-execution:retry:1', {
      node_id: root.node_id,
      status: 'retry',
      retry_index: 1,
      error: 'Approval service unavailable',
      expand: true,
    })
    mockRequest.mockImplementation(() => Promise.resolve(Response.json({ data: [] })))

    renderWithConsoleQuery(
      <TracingPanel
        list={[retry, root]}
        workflowRun={{ appId: 'root-app', runId: 'run', status: 'succeeded' }}
      />,
    )

    expect(await screen.findByRole('button', { name: 'runLog.tracing' })).toBeInTheDocument()
    await user.click(
      screen.getByRole('button', { name: /workflow.nodes.common.retry.retriesLabel/ }),
    )
    expect(await screen.findByText('Approval service unavailable')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'runLog.tracing' })).not.toBeInTheDocument()
    expect(mockRequest).not.toHaveBeenCalled()

    await user.click(screen.getByRole('button', { name: 'workflow.singleRun.back' }))
    await user.click(await screen.findByRole('button', { name: 'runLog.tracing' }))
    await screen.findByText('common.noData')
    expect(mockRequest).toHaveBeenCalledWith(
      expect.stringContaining('/node-executions/root-execution/children'),
      expect.anything(),
      expect.anything(),
    )
  })

  it('preserves parallel-group collapse state across workflow-tool tracing navigation', async () => {
    const user = userEvent.setup()
    const first = createNodeTracing({
      id: 'parallel-first',
      node_id: 'first',
      title: 'First',
      parallel_id: 'parallel',
      parallel_start_node_id: 'first',
      index: 0,
    })
    const child = createNodeTracing({
      id: 'parallel-child',
      node_id: 'child',
      title: 'Child',
      parallel_id: 'parallel',
      parallel_start_node_id: 'first',
      index: 1,
    })
    const tool = createTrace('root-execution', {
      node_id: 'approval-tool',
      title: 'Approval tool',
      index: 2,
      expand: true,
    })
    mockRequest.mockImplementation(() => Promise.resolve(Response.json({ data: [] })))

    renderWithConsoleQuery(
      <TracingPanel
        list={[first, child, tool]}
        workflowRun={{ appId: 'root-app', runId: 'run', status: 'succeeded' }}
      />,
    )

    await user.click(
      screen.getByRole('button', { name: 'workflow.common.parallel-1', expanded: true }),
    )
    expect(screen.getByText('Child')).not.toBeVisible()

    await user.click(await screen.findByRole('button', { name: 'runLog.tracing' }))
    await screen.findByText('common.noData')
    expect(
      screen.queryByRole('button', { name: 'workflow.common.parallel-1' }),
    ).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'workflow.singleRun.back' }))

    expect(screen.getByRole('button', { name: 'workflow.common.parallel-1' })).toHaveAttribute(
      'aria-expanded',
      'false',
    )
    expect(screen.getByText('Child')).not.toBeVisible()
  })

  it('loads the selected invocation lazily and drills through a child iteration to nested execution details', async () => {
    const user = userEvent.setup()
    const root = createTrace('root-execution', { title: 'Approval tool', expand: true })
    const iteration = createTrace('iteration-execution', {
      node_id: 'iteration-node',
      title: 'Approval batch',
      node_type: BlockEnum.Iteration,
      execution_metadata: {
        total_tokens: 0,
        total_price: 0,
        currency: 'USD',
        iteration_duration_map: { 0: 1 },
      },
    })
    const nestedTool = {
      ...createTrace('nested-database-id', {
        index: 2,
        title: 'Nested approval tool',
        execution_metadata: {
          total_tokens: 0,
          total_price: 0,
          currency: 'USD',
          iteration_id: 'iteration-node',
          iteration_index: 0,
        },
      }),
      node_execution_id: 'nested-engine-execution',
    }
    const humanInput = createTrace('human-execution', {
      node_type: BlockEnum.HumanInput,
      title: 'Human approval',
      inputs: { request: 'Review request' },
      process_data: { action: 'approve' },
      outputs: { approved_text: 'Approved result' },
    })
    mockRequest.mockImplementation((url: string) => {
      if (url.endsWith('/root-execution/children'))
        return Promise.resolve(Response.json({ data: [iteration, nestedTool] }))
      if (url.endsWith('/nested-engine-execution/children'))
        return Promise.resolve(Response.json({ data: [humanInput] }))
      throw new Error(`Unexpected request: ${url}`)
    })

    renderWithConsoleQuery(
      <TracingPanel
        list={[root]}
        workflowRun={{ appId: 'root-app', runId: 'run', status: 'succeeded' }}
      />,
    )
    expect(mockRequest).not.toHaveBeenCalled()

    await user.click(await screen.findByRole('button', { name: 'runLog.tracing' }))
    await user.click(await screen.findByText('Approval batch'))
    await user.click(
      screen.getByRole('button', { name: /workflowLogic.nodes.iteration.iterations/ }),
    )
    await user.click(screen.getByText('workflow.singleRun.iteration 1'))
    await user.click(screen.getByText('Nested approval tool'))
    await user.click(screen.getByRole('button', { name: 'runLog.tracing' }))
    await user.click(await screen.findByText('Human approval'))

    expect(screen.getByText(/Review request/)).toBeInTheDocument()
    expect(screen.getByText(/"action":"approve"/)).toBeInTheDocument()
    expect(screen.getByText(/Approved result/)).toBeInTheDocument()
    expect(mockRequest).toHaveBeenCalledWith(
      expect.stringContaining(
        '/apps/root-app/workflow-runs/run/node-executions/nested-engine-execution/children',
      ),
      expect.anything(),
      expect.anything(),
    )

    await user.click(screen.getAllByRole('button', { name: 'workflow.singleRun.back' }).at(-1)!)
    expect(screen.getByText('Nested approval tool')).toBeInTheDocument()
    expect(screen.queryByText('Human approval')).not.toBeInTheDocument()
  })

  async function refreshOpenContainerAfterHumanInput(
    containerType: typeof BlockEnum.Iteration | typeof BlockEnum.Loop,
  ) {
    const user = userEvent.setup()
    const root = createTrace('root-execution', { title: 'Approval tool', expand: true })
    const container = createTrace('batch-execution', {
      node_id: 'batch',
      title: 'Approval batch',
      node_type: containerType,
      status: 'paused',
      parallel_id: 'parallel',
      parallel_start_node_id: 'branch',
    })
    const branch = createTrace('branch-execution', {
      node_id: 'branch',
      node_type: BlockEnum.TemplateTransform,
      parallel_id: 'parallel',
      parallel_start_node_id: 'branch',
    })
    const approval = createTrace('approval-execution', {
      index: 2,
      title: 'Human approval',
      node_type: BlockEnum.HumanInput,
      status: 'paused',
      execution_metadata: {
        total_tokens: 0,
        total_price: 0,
        currency: 'USD',
        [`${containerType}_id`]: 'batch',
        [`${containerType}_index`]: 0,
      },
    })
    mockRequest.mockImplementation(() =>
      Promise.resolve(Response.json({ data: [branch, container, approval] })),
    )
    const { rerender } = renderWithConsoleQuery(
      <TracingPanel list={[root]} workflowRun={{ appId: 'app', runId: 'run', status: 'paused' }} />,
    )

    await user.click(await screen.findByRole('button', { name: 'runLog.tracing' }))
    await user.click(await screen.findByText('Approval batch'))
    await user.click(
      screen.getByRole('button', { name: new RegExp(`workflowLogic.nodes.${containerType}`) }),
    )
    await user.click(screen.getByText(`workflow.singleRun.${containerType} 1`))
    await user.click(screen.getByText('Human approval'))
    expect(
      screen.getByText('workflowHumanInput.nodes.humanInput.log.reasonContent'),
    ).toBeInTheDocument()

    mockRequest.mockImplementation(() =>
      Promise.resolve(
        Response.json({
          data: [
            branch,
            {
              ...container,
              status: 'succeeded',
              execution_metadata: {
                total_tokens: 0,
                total_price: 0,
                currency: 'USD',
                [`${containerType}_duration_map`]: { 0: 2 },
                loop_variable_map: { 0: { decision: 'Updated loop variables' } },
              },
            },
            { ...approval, status: 'succeeded', outputs: { decision: 'Approved result' } },
            createTrace('next-execution', {
              index: 3,
              title: 'After approval',
              node_type: BlockEnum.TemplateTransform,
              execution_metadata: approval.execution_metadata,
            }),
          ],
        }),
      ),
    )
    rerender(
      <TracingPanel
        list={[root]}
        workflowRun={{ appId: 'app', runId: 'run', status: 'succeeded' }}
      />,
    )

    expect(await screen.findByText(/Approved result/)).toBeInTheDocument()
    expect(screen.getByText('After approval')).toBeInTheDocument()
    expect(screen.getByText('2.00s')).toBeInTheDocument()
    expect(
      screen.queryByText('workflowHumanInput.nodes.humanInput.log.reasonContent'),
    ).not.toBeInTheDocument()
    expect(screen.getByText(`workflow.singleRun.${containerType} 1`)).toBeInTheDocument()
  }

  it('refreshes an open source iteration after its human input is submitted', async () => {
    await refreshOpenContainerAfterHumanInput(BlockEnum.Iteration)
    expect(screen.queryByText(/Updated loop variables/)).not.toBeInTheDocument()
  })

  it('refreshes an open source loop after its human input is submitted', async () => {
    await refreshOpenContainerAfterHumanInput(BlockEnum.Loop)
    expect(screen.getByText(/Updated loop variables/)).toBeInTheDocument()
  })
})
