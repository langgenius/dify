import type { WorkflowRunDetailResponse } from '@/models/log'
import type { WorkflowRunOwner } from '@/service/log'
import { ORPCError } from '@orpc/client'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { createNodeTracing } from '@/app/components/workflow/__tests__/fixtures'
import { renderWorkflowComponent as render } from '@/app/components/workflow/__tests__/workflow-test-env'
import MessageLogModal from '../message-log-modal'

const { fetchRunDetail, fetchTracingList, executions, calls } = vi.hoisted(() => ({
  fetchRunDetail: vi.fn(),
  fetchTracingList: vi.fn(),
  executions: vi.fn(),
  calls: vi.fn(),
}))
vi.mock('@/service/log', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/service/log')>()),
  fetchRunDetail,
  fetchTracingList,
}))
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'apps.byAppId.workflowAppLogs.byWorkflowRunId.agentCallNodeExecutions.get': executions,
      'apps.byAppId.workflowAppLogs.byWorkflowRunId.nodeExecutions.byNodeExecutionId.agentCalls.get':
        calls,
      'apps.byAppId.traceRuns.bySourceKind.bySourceId.get': () => ({ status: 'not_collected' }),
    }),
  }
})
const isExpectedRun = (owner: WorkflowRunOwner, runId: string) =>
  owner.kind === 'app' &&
  (owner.appId === 'inspected-app' || owner.appId === 'app-1') &&
  (runId === 'run-1' || runId === 'run-2')

beforeEach(() => {
  fetchRunDetail.mockImplementation(
    async (owner: WorkflowRunOwner, runId: string): Promise<WorkflowRunDetailResponse> => {
      if (!isExpectedRun(owner, runId))
        throw new Error(`Unexpected detail: ${JSON.stringify(owner)} ${runId}`)
      return {
        id: runId,
        version: '1',
        graph: { nodes: [], edges: [] },
        inputs: '{}',
        inputs_truncated: false,
        outputs: 'message output',
        outputs_truncated: false,
        status: 'succeeded',
        elapsed_time: 1,
        total_tokens: 3,
        total_steps: 1,
        created_by_role: 'account',
        created_by_account: { id: 'user', name: 'Alice', email: 'alice@example.com' },
        created_at: 1710000000,
        finished_at: 1710000001,
      }
    },
  )
  fetchTracingList.mockImplementation(async (owner: WorkflowRunOwner, runId: string) => {
    if (!isExpectedRun(owner, runId))
      throw new Error(`Unexpected tracing: ${JSON.stringify(owner)} ${runId}`)
    return { data: [createNodeTracing({ title: 'Message execution' })] }
  })
})
const log = { id: 'message-1', content: 'Message', isAnswer: true, workflow_run_id: 'run-1' }

it.each([undefined, { ...log, workflow_run_id: undefined }])(
  'omits the viewer without a workflow run: %j',
  (currentLogItem) => {
    const { container } = render(
      <MessageLogModal
        source="preview"
        appId="app-1"
        width={800}
        onCancel={vi.fn()}
        currentLogItem={currentLogItem}
      />,
    )
    expect(container).toBeEmptyDOMElement()
    expect(fetchRunDetail).not.toHaveBeenCalled()
    expect(fetchTracingList).not.toHaveBeenCalled()
  },
)

it.each([false, true])(
  'selects the message run and closes its viewer (fixed=%s)',
  async (fixedWidth) => {
    const user = userEvent.setup()
    const onCancel = vi.fn()
    function Viewer() {
      const [open, setOpen] = useState(true)
      return (
        open && (
          <MessageLogModal
            source="preview"
            appId="inspected-app"
            width={800}
            onCancel={() => {
              onCancel()
              setOpen(false)
            }}
            currentLogItem={log}
            defaultTab="TRACING"
            fixedWidth={fixedWidth}
          />
        )
      )
    }
    render(<Viewer />)
    expect(await screen.findByRole('tab', { name: 'runLog.tracing' })).toHaveAttribute(
      'aria-selected',
      'true',
    )
    expect(screen.queryByRole('tab', { name: 'runLog.result' })).not.toBeInTheDocument()
    expect(await screen.findByText('Message execution')).toBeInTheDocument()
    expect(fetchRunDetail).toHaveBeenCalledWith({ kind: 'app', appId: 'inspected-app' }, 'run-1')
    expect(fetchTracingList).toHaveBeenCalledWith({ kind: 'app', appId: 'inspected-app' }, 'run-1')
    await user.click(screen.getByRole('button', { name: 'common.operation.close' }))
    expect(onCancel).toHaveBeenCalledTimes(1)
    expect(screen.queryByText('Message execution')).not.toBeInTheDocument()
  },
)

it('dismisses the fixed viewer on an outside click but not an inside click', async () => {
  const user = userEvent.setup()
  const onCancel = vi.fn()
  render(
    <>
      <button type="button">Outside viewer</button>
      <MessageLogModal
        source="preview"
        appId="app-1"
        width={800}
        onCancel={onCancel}
        currentLogItem={log}
        fixedWidth
      />
    </>,
  )
  await user.click(await screen.findByRole('heading', { name: 'appLog.runDetail.title' }))
  expect(onCancel).not.toHaveBeenCalled()
  await user.click(screen.getByRole('button', { name: 'Outside viewer' }))
  expect(onCancel).toHaveBeenCalledTimes(1)
})

it('renders the fixed viewer in place inside its own container', async () => {
  const { container } = render(
    <MessageLogModal
      source="preview"
      appId="app-1"
      width={800}
      onCancel={vi.fn()}
      currentLogItem={log}
      fixedWidth
    />,
  )
  const dialog = await screen.findByRole('dialog', { name: 'appLog.runDetail.title' })
  expect(container).toContainElement(dialog)
})

it('shows the selected preview message’s streamed calls in Conversation Log tracing', async () => {
  const user = userEvent.setup()
  const execution = createNodeTracing({
    id: 'execution',
    node_id: 'agent-node',
    node_type: 'agent',
    title: 'Preview Agent',
  })
  fetchTracingList.mockResolvedValueOnce({ data: [execution] })
  render(
    <MessageLogModal
      source="preview"
      appId="app-1"
      width={400}
      fixedWidth
      onCancel={vi.fn()}
      defaultTab="TRACING"
      currentLogItem={{
        ...log,
        workflowProcess: {
          status: 'succeeded',
          tracing: [
            {
              ...execution,
              subagentCalls: [
                {
                  call_id: 'child',
                  target_id: 'temporary',
                  target_kind: 'temporary',
                  created_at: '2026-12-14T02:00:00Z',
                  status: 'succeeded',
                  status_details: { lifecycle_status: 'succeeded' },
                  reply_state: 'received',
                  input: 'Check stock',
                  output: 'Available',
                },
              ],
            },
          ],
        },
      }}
    />,
  )
  await user.click(await screen.findByRole('button', { name: /Preview Agent/ }))
  await user.click(await screen.findByRole('button', { name: /subagentCalls.title.*1/ }))
  await user.click(await screen.findByRole('button', { name: /temporaryAgent/ }))
  expect(await screen.findByDisplayValue('Check stock')).toBeVisible()
  expect(await screen.findByDisplayValue('Available')).toBeVisible()
  expect(executions).not.toHaveBeenCalled()
})

const publishedViewer = (runId: string, fixedWidth = false) => (
  <MessageLogModal
    source="published"
    appId="app-1"
    width={400}
    fixedWidth={fixedWidth}
    onCancel={vi.fn()}
    defaultTab="TRACING"
    currentLogItem={{ ...log, id: `message-${runId}`, workflow_run_id: runId }}
  />
)

function publishedExecution(runId: string) {
  return createNodeTracing({
    id: `execution-${runId}`,
    node_execution_id: 'graph-attempt',
    node_id: 'agent-node',
    node_type: 'agent',
    title: `Agent ${runId}`,
  })
}

// spec: agent-v2-conversation-runtime/read-calls-for-one-published-chatflow-turn
it.each([false, true])(
  'looks up only the selected published turn across old and new records (fixed=%s)',
  async (fixedWidth) => {
    const user = userEvent.setup()
    fetchTracingList.mockImplementation((_owner, runId: string) =>
      Promise.resolve({ data: [publishedExecution(runId)] }),
    )
    executions.mockImplementation(({ params }) => ({
      data: [{ node_execution_id: `execution-${params.workflow_run_id}`, node_id: 'agent-node' }],
    }))
    const child = {
      target_kind: 'temporary',
      target_id: 'temporary',
      status: 'succeeded',
      status_details: { lifecycle_status: 'succeeded' },
      created_at: '2026-12-14T02:00:00Z',
      reply_state: 'received',
    }
    calls
      .mockReturnValueOnce({ page: { items: [{ ...child, call_id: 'old' }] } })
      .mockReturnValueOnce({
        page: {
          items: [
            { ...child, call_id: 'new' },
            { ...child, call_id: 'other' },
          ],
        },
      })
    const { rerender } = render(publishedViewer('run-1', fixedWidth))
    for (const turn of [1, 2]) {
      const runId = `run-${turn}`
      if (turn === 2) rerender(publishedViewer(runId, fixedWidth))
      await user.click(await screen.findByRole('button', { name: new RegExp(`Agent ${runId}`) }))
      expect(
        await screen.findByRole('button', { name: new RegExp(`subagentCalls.title.*${turn}`) }),
      ).toBeVisible()
      const params = { app_id: 'app-1', workflow_run_id: runId }
      expect(executions).toHaveBeenNthCalledWith(turn, { params })
      expect(calls).toHaveBeenNthCalledWith(turn, {
        params: { ...params, node_execution_id: `execution-${runId}` },
        query: { historical: false, limit: 100 },
      })
    }
  },
)

it.each(['empty', 'denied'])(
  'omits calls when the published execution index is %s',
  async (result) => {
    const user = userEvent.setup()
    fetchTracingList.mockResolvedValueOnce({ data: [publishedExecution('run-1')] })
    if (result === 'denied') executions.mockRejectedValueOnce(new ORPCError('FORBIDDEN'))
    else executions.mockReturnValueOnce({ data: [] })
    render(publishedViewer('run-1'))
    await user.click(await screen.findByRole('button', { name: /Agent run-1/ }))
    await waitFor(() => expect(executions).toHaveBeenCalledOnce())
    expect(calls).not.toHaveBeenCalled()
    expect(screen.queryByRole('button', { name: /subagentCalls.title/ })).not.toBeInTheDocument()
  },
)
