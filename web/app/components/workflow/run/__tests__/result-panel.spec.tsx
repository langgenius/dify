import type { AgentLogItemWithChildren, NodeTracing } from '@/types/workflow'
import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { renderWorkflowComponent as render } from '../../__tests__/workflow-test-env'
import { BlockEnum, NodeRunningStatus, WorkflowRunningStatus } from '../../types'
import ResultPanel from '../result-panel'

const createNodeInfo = (overrides: Partial<NodeTracing> = {}): NodeTracing => ({
  id: 'trace-node-1',
  index: 0,
  predecessor_node_id: '',
  node_id: 'node-1',
  node_type: BlockEnum.Code,
  title: 'Code',
  inputs: {},
  inputs_truncated: false,
  process_data: {},
  process_data_truncated: false,
  outputs_truncated: false,
  status: NodeRunningStatus.Succeeded,
  elapsed_time: 0,
  metadata: {
    iterator_length: 0,
    iterator_index: 0,
    loop_length: 0,
    loop_index: 0,
  },
  created_at: 0,
  created_by: {
    id: 'user-1',
    name: 'User',
    email: 'user@example.com',
  },
  finished_at: 1,
  details: undefined,
  retryDetail: undefined,
  agentLog: undefined,
  iterDurationMap: undefined,
  loopDurationMap: undefined,
  ...overrides,
})

const createLogDetail = (id: string): NodeTracing =>
  createNodeInfo({
    id: `trace-${id}`,
    node_id: id,
    title: id,
  })

const createAgentLog = (label: string): AgentLogItemWithChildren => ({
  node_execution_id: `execution-${label}`,
  message_id: `message-${label}`,
  node_id: `node-${label}`,
  parent_id: undefined,
  label,
  status: 'success',
  data: {},
  metadata: {},
  children: [],
})

describe('ResultPanel', () => {
  it('renders supplied actions only for a failed workflow run', async () => {
    const user = userEvent.setup()
    const onFixRun = vi.fn()
    const { rerender } = render(
      <ResultPanel
        status={WorkflowRunningStatus.Failed}
        workflowRunId="failed-run"
        renderFailureActions={(runId) => (
          <button type="button" onClick={() => onFixRun(runId)}>
            Recover run
          </button>
        )}
      />,
    )
    await user.click(screen.getByRole('button', { name: 'Recover run' }))
    expect(onFixRun).toHaveBeenCalledWith('failed-run')
    rerender(
      <ResultPanel
        status={WorkflowRunningStatus.Succeeded}
        workflowRunId="successful-run"
        renderFailureActions={(runId) => (
          <button type="button" onClick={() => onFixRun(runId)}>
            Recover run
          </button>
        )}
      />,
    )
    expect(screen.queryByRole('button', { name: 'Recover run' })).not.toBeInTheDocument()
  })

  it('should render status, editors, alerts, error strategy tip, and metadata', async () => {
    render(
      <ResultPanel
        nodeInfo={createNodeInfo()}
        inputs={JSON.stringify({ topic: 'AI' })}
        inputs_truncated
        process_data={JSON.stringify({ step: 1 })}
        process_data_truncated
        outputs={{ answer: 'done' }}
        outputs_truncated
        outputs_full_content={{ download_url: 'https://example.com/output.json' }}
        status={NodeRunningStatus.Succeeded}
        error="boom"
        elapsed_time={2.5}
        total_tokens={40619}
        created_at={1710000000}
        created_by="Alice"
        steps={3}
        showSteps
        exceptionCounts={1}
        execution_metadata={{ error_strategy: 'default-value' }}
        isListening
        workflowRunId="run-1"
      />,
    )

    expect(screen.getByText('WORKFLOW.COMMON.INPUT')).toBeInTheDocument()
    expect(screen.getByText('WORKFLOW.COMMON.PROCESSDATA')).toBeInTheDocument()
    expect(screen.getByText('WORKFLOW.COMMON.OUTPUT')).toBeInTheDocument()
    const editors = await screen.findAllByRole<HTMLTextAreaElement>('textbox')
    const values = editors.map((editor) => {
      const value = JSON.parse(editor.value)
      // Accept either serialized JSON inputs or already-decoded data.
      return typeof value === 'string' ? JSON.parse(value) : value
    })
    expect(values).toEqual([{ topic: 'AI' }, { step: 1 }, { answer: 'done' }])
    editors.forEach((editor) => expect(editor).toHaveAttribute('readonly'))
    expect(
      screen.getAllByText('workflowDebug.debug.variableInspect.largeDataNoExport'),
    ).toHaveLength(3)
    expect(
      screen.getByText('workflow.nodes.common.errorHandle.defaultValue.inLog'),
    ).toBeInTheDocument()
    expect(screen.getByText('Alice')).toBeInTheDocument()
    expect(screen.getAllByText('2.500s')).toHaveLength(2)
    expect(
      screen.getAllByText('agentRoster.external.overview.testRun.tokens:{"value":"40619"}'),
    ).toHaveLength(2)
    expect(
      screen.getByRole('link', {
        name: 'workflowDebug.debug.variableInspect.export common.operation.opensInNewTab',
      }),
    ).toHaveAttribute('href', 'https://example.com/output.json')
  })

  it('opens iteration and loop details with their execution durations', async () => {
    const user = userEvent.setup()
    const handleShowIterationResultList = vi.fn()
    const handleShowLoopResultList = vi.fn()
    const details = [[createLogDetail('iter-1')]]

    const { rerender } = render(
      <ResultPanel
        nodeInfo={createNodeInfo({
          node_type: BlockEnum.Iteration,
          details,
          iterDurationMap: { 0: 3 },
        })}
        status={NodeRunningStatus.Running}
        handleShowIterationResultList={handleShowIterationResultList}
      />,
    )

    await user.click(
      screen.getByRole('button', { name: /workflowLogic.nodes.iteration.iteration/ }),
    )
    expect(handleShowIterationResultList).toHaveBeenCalledWith(details, { 0: 3 })

    rerender(
      <ResultPanel
        nodeInfo={createNodeInfo({
          node_type: BlockEnum.Loop,
          details,
          loopDurationMap: { 0: 5 },
        })}
        status={NodeRunningStatus.Running}
        handleShowLoopResultList={handleShowLoopResultList}
      />,
    )

    await user.click(screen.getByRole('button', { name: /workflowLogic.nodes.loop.loop/ }))
    expect(handleShowLoopResultList).toHaveBeenCalledWith(details, { 0: 5 }, {})
  })

  it('opens retry and agent/tool details for supported node types', async () => {
    const user = userEvent.setup()
    const onShowRetryDetail = vi.fn()
    const handleShowAgentOrToolLog = vi.fn()
    const retryDetail = [createLogDetail('retry-1')]
    const agentLog = [createAgentLog('tool-call')]

    const { rerender } = render(
      <ResultPanel
        nodeInfo={createNodeInfo({
          node_type: BlockEnum.Code,
          retryDetail,
        })}
        status={NodeRunningStatus.Succeeded}
        onShowRetryDetail={onShowRetryDetail}
      />,
    )

    await user.click(screen.getByRole('button', { name: /workflow.nodes.common.retry.retries/ }))
    expect(onShowRetryDetail).toHaveBeenCalledWith(retryDetail)

    rerender(
      <ResultPanel
        nodeInfo={createNodeInfo({
          node_type: BlockEnum.Agent,
          agentLog,
        })}
        status={NodeRunningStatus.Succeeded}
        handleShowAgentOrToolLog={handleShowAgentOrToolLog}
      />,
    )

    await user.click(
      screen.getByRole('button', { name: /workflowAgent.nodes.agent.strategy.label/ }),
    )
    expect(screen.queryByText('1 Action Logs')).not.toBeInTheDocument()
    expect(handleShowAgentOrToolLog).toHaveBeenCalledWith({
      message_id: 'trace-node-1',
      children: agentLog,
    })

    rerender(
      <ResultPanel
        nodeInfo={createNodeInfo({
          node_type: BlockEnum.AgentV2,
          agentLog,
        })}
        status={NodeRunningStatus.Succeeded}
        handleShowAgentOrToolLog={handleShowAgentOrToolLog}
      />,
    )

    expect(screen.getByText('1 Action Logs')).toBeVisible()
    expect(screen.queryByText('workflowDebug.debug.variableInspect.largeDataNoExport')).toBeNull()
    await user.click(screen.getByRole('button', { name: /runLog.detail/ }))
    expect(handleShowAgentOrToolLog).toHaveBeenCalledTimes(2)
    expect(handleShowAgentOrToolLog).toHaveBeenLastCalledWith({
      message_id: 'trace-node-1',
      children: agentLog,
    })

    rerender(
      <ResultPanel
        nodeInfo={createNodeInfo({
          node_type: BlockEnum.Tool,
          agentLog,
        })}
        status={NodeRunningStatus.Succeeded}
        handleShowAgentOrToolLog={handleShowAgentOrToolLog}
      />,
    )

    await user.click(
      screen.getByRole('button', { name: /workflowAgent.nodes.agent.strategy.label/ }),
    )
    expect(handleShowAgentOrToolLog).toHaveBeenLastCalledWith({
      message_id: 'trace-node-1',
      children: agentLog,
    })
  })

  it('shows a notice without a details button when all saved actions were truncated', () => {
    const { rerender } = render(
      <ResultPanel
        nodeInfo={createNodeInfo({
          node_type: BlockEnum.AgentV2,
          agentLog: [],
          execution_metadata: { agent_log: { action_logs: [], action_logs_truncated: true } },
        })}
        status={NodeRunningStatus.Succeeded}
        handleShowAgentOrToolLog={vi.fn()}
      />,
    )

    expect(screen.getByText('workflowDebug.debug.variableInspect.largeDataNoExport')).toBeVisible()
    expect(screen.queryByRole('button', { name: /runLog.detail/ })).not.toBeInTheDocument()

    // Read-only panels without an action-log callback must not show a dangling truncation notice.
    rerender(
      <ResultPanel
        nodeInfo={createNodeInfo({
          node_type: BlockEnum.AgentV2,
          agentLog: [],
          execution_metadata: { agent_log: { action_logs: [], action_logs_truncated: true } },
        })}
        status={NodeRunningStatus.Succeeded}
      />,
    )

    expect(
      screen.queryByText('workflowDebug.debug.variableInspect.largeDataNoExport'),
    ).not.toBeInTheDocument()

    // Unformatted executions that still carry saved action_logs must not misreport zero saved actions.
    rerender(
      <ResultPanel
        nodeInfo={createNodeInfo({
          node_type: BlockEnum.AgentV2,
          agentLog: undefined,
          execution_metadata: {
            agent_log: {
              action_logs: [
                {
                  message_id: 'tool-1',
                  label: 'Lookup',
                  status: 'succeeded',
                  data: { tool_input: 'a', tool_output: 'b' },
                },
              ],
              action_logs_truncated: true,
            },
          },
        })}
        status={NodeRunningStatus.Succeeded}
        handleShowAgentOrToolLog={vi.fn()}
      />,
    )

    expect(
      screen.queryByText('workflowDebug.debug.variableInspect.largeDataNoExport'),
    ).not.toBeInTheDocument()
  })

  it('should still render the output editor while the node is running even without outputs', () => {
    render(
      <ResultPanel nodeInfo={createNodeInfo()} inputs="{}" status={NodeRunningStatus.Running} />,
    )

    expect(screen.getByText('WORKFLOW.COMMON.OUTPUT')).toBeInTheDocument()
  })

  it('shows an external agent wait as running while preserving human-input pauses', () => {
    const { rerender } = render(<ResultPanel status="paused" external_wait />)

    expect(screen.getByRole('status')).toHaveTextContent('appLog.status.running')
    expect(screen.queryByText('appLog.status.paused')).not.toBeInTheDocument()
    expect(screen.getByText('agentRoster.external.workflow.waiting')).toBeInTheDocument()
    expect(screen.getByText('WORKFLOW.COMMON.OUTPUT')).toBeInTheDocument()

    rerender(<ResultPanel status="paused" external_wait human_input_wait />)

    expect(screen.getByRole('status')).toHaveTextContent('appLog.status.paused')
    expect(screen.queryByText('appLog.status.running')).not.toBeInTheDocument()
  })
})
