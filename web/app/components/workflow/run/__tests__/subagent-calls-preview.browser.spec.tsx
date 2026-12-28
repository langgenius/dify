import type { ConsoleCallLogDetail } from '@dify/contracts/api/console/apps/types.gen'
import { page } from 'vite-plus/test/browser'
import { snapshotResponseItem } from '@/app/components/base/chat/chat/snapshot-response-item'
import { createNodeTracing } from '@/app/components/workflow/__tests__/fixtures'
import {
  BlockEnum,
  NodeRunningStatus,
  WorkflowRunningStatus,
} from '@/app/components/workflow/types'
import { TEST_APP_ID } from '@/test/console/ids'
import { apiError, hold, networkError } from '@/test/fake-api'
import { normalizeId } from '../../hooks/preview-call-status'
import { recordAgentTraceLog } from '../../hooks/use-workflow-run-event/use-workflow-agent-log'
import { updateDraftCallCache } from '../subagent-calls/use-call-logs'
import TracingPanel from '../tracing-panel'
import { expectDownload, renderTracing, setupSubagentCallsApi } from './subagent-calls-test-utils'
import {
  analyst,
  draftFileId,
  graphAttemptId,
  inventoryCall,
  nodeExecutionId,
  otherExecutionId,
  retainedPreviewCall,
  successfulCall,
} from './subagent-calls.fixtures'

vi.unmock('react-i18next')

// boundary: the shared download helper owns native browser download delivery.
vi.mock('@/utils/download', () => ({ downloadBlob: vi.fn() }))

const fake = setupSubagentCallsApi()

it('updates an open Chatflow preview as the same answer receives new call frames', async () => {
  const agent = createNodeTracing({
    id: nodeExecutionId,
    node_id: 'agent-node',
    title: 'Research agent',
    node_type: BlockEnum.Agent,
    status: NodeRunningStatus.Running,
  })
  const answer = {
    id: 'answer',
    content: '',
    isAnswer: true,
    workflowProcess: { status: WorkflowRunningStatus.Running, tracing: [{ ...agent }] },
  }
  const frame = (call: ConsoleCallLogDetail) => {
    recordAgentTraceLog(answer.workflowProcess.tracing, {
      id: call.call_id,
      node_execution_id: agent.id,
      node_id: agent.node_id,
      label: 'Agent call',
      status: call.status,
      metadata: { type: 'agent_call' },
      data: call,
    })
    return snapshotResponseItem(answer).workflowProcess.tracing
  }
  const queued: ConsoleCallLogDetail = {
    call_id: successfulCall.call_id,
    target_id: analyst.id,
    target_kind: 'dify',
    created_at: successfulCall.created_at,
    status: 'queued',
    status_details: { lifecycle_status: 'queued' },
    reply_state: 'pending',
  }
  const list = [agent]
  const screen = await renderTracing({ list, previewTracing: frame(queued) })
  await screen.getByRole('button', { name: /Research agent/i }).click()
  await screen.getByRole('button', { name: /Subagent calls\s*1/i }).click()
  await expect
    .element(screen.getByRole('button', { name: /Schedule analyst.*Queued/i }))
    .toBeVisible()

  const running = frame({
    ...queued,
    status: 'running',
    status_details: { lifecycle_status: 'running' },
  })
  await screen.rerender(<TracingPanel list={list} previewTracing={running} />)
  await expect
    .element(screen.getByRole('button', { name: /Schedule analyst.*Running/i }))
    .toBeVisible()
  await screen.rerender(<TracingPanel list={list} previewTracing={frame(successfulCall)} />)
  await expect
    .element(screen.getByRole('button', { name: /Schedule analyst.*Success/i }))
    .toBeVisible()
  await screen.rerender(<TracingPanel list={list} previewTracing={frame(inventoryCall)} />)
  await expect.element(screen.getByRole('button', { name: /Subagent calls\s*2/i })).toBeVisible()
  await expect
    .element(screen.getByRole('button', { name: /Inventory checker.*Failed/i }))
    .toBeVisible()
})

it('shows queued calls with their live identity and hides forbidden targets without a directory lookup', async () => {
  const queued: ConsoleCallLogDetail = {
    call_id: successfulCall.call_id,
    target_id: analyst.id,
    target_kind: 'dify',
    target_name: 'Original analyst',
    target_icon: { icon_type: 'emoji', icon: '🦊' },
    created_at: successfulCall.created_at,
    status: 'queued',
    status_details: { lifecycle_status: 'queued' },
    reply_state: 'pending',
  }
  const forbidden: ConsoleCallLogDetail = {
    ...queued,
    call_id: 'denied',
    status: 'not_executed',
    status_details: { lifecycle_status: 'not_executed', reason: 'forbidden' },
  }
  const agent = createNodeTracing({
    id: nodeExecutionId,
    node_id: 'agent-node',
    node_type: BlockEnum.Agent,
    title: 'Research agent',
  })
  const screen = await renderTracing({
    list: [agent],
    previewTracing: [{ ...agent, subagentCalls: [queued, forbidden] }],
  })
  await screen.getByRole('button', { name: /Research agent/i }).click()
  await screen.getByRole('button', { name: /Subagent calls\s*2/i }).click()
  const row = screen.getByRole('button', { name: /Original analyst.*Queued/i })
  await expect.element(row).toMatchTextContent(/🦊/)
  const denied = screen.getByRole('button', { name: /Agent.*Not executed/i })
  await expect.element(denied).toBeVisible()
  await expect.element(denied).not.toMatchTextContent(/🦊/)
  expect(fake.console.agent.byAgentId.get).not.toHaveBeenCalled()
})

it('keeps concurrent Chatflow tasks and continuations separate and truncates long labels visually', async () => {
  const longName = '📦核对报价和交货期'.repeat(7)
  const task: ConsoleCallLogDetail = {
    ...successfulCall,
    target_execution: undefined,
    target_kind: 'temporary',
    task_name: 'Quote comparison',
    context_id: 'quotes',
  }
  const agent = createNodeTracing({
    id: nodeExecutionId,
    node_id: 'agent-node',
    node_type: BlockEnum.Agent,
    title: 'Research agent',
  })
  const screen = await renderTracing({
    list: [agent],
    previewTracing: [
      {
        ...agent,
        subagentCalls: [
          task,
          { ...task, context_id: 'shipping', call_id: 'parallel', task_name: longName },
          { ...task, call_id: 'follow-up', previous_call_id: task.call_id },
          { ...task, call_id: 'unnamed', context_id: 'old', task_name: '   ' },
        ],
      },
    ],
  })
  await page.viewport(400, 740)
  await screen.getByRole('button', { name: /Research agent/i }).click()
  await screen.getByRole('button', { name: /Subagent calls\s*4/i }).click()
  await expect.element(screen.getByText('Temporary agent: Quote comparison').nth(1)).toBeVisible()
  await expect.element(screen.getByText('Temporary agent')).toBeVisible()
  const label = screen.getByText(`Temporary agent: ${longName}`)
  await expect.element(label).toBeVisible()
  const element = label.element()
  expect(element.scrollWidth).toBeGreaterThan(element.clientWidth)
  expect(getComputedStyle(element).whiteSpace).toBe('nowrap')
  expect(getComputedStyle(element).textOverflow).toBe('ellipsis')
  expect(getComputedStyle(element).textTransform).toBe('none')
})

it('updates a subagent call in place during editor preview and enriches it after the node finishes', async () => {
  const streamedCall: ConsoleCallLogDetail = {
    call_id: successfulCall.call_id,
    target_id: analyst.id,
    target_kind: 'dify',
    created_at: '2026-12-14T02:00:00Z',
    status: 'running',
    status_details: { lifecycle_status: 'running' },
    reply_state: 'pending',
    input: retainedPreviewCall.input,
  }
  const draftAgent = createNodeTracing({
    id: graphAttemptId,
    node_execution_id: graphAttemptId,
    node_id: 'agent-node',
    node_type: BlockEnum.Agent,
    title: 'Research agent',
    status: NodeRunningStatus.Running,
  })
  const preview = { workflowDraftAppId: TEST_APP_ID }
  const draft =
    fake.console.apps.byAppId.workflows.draft.nodes.byNodeId.lastRun.byNodeExecutionId.agentCalls
  const draftCalls = draft.get
  const screen = await renderTracing({
    ...preview,
    list: [{ ...draftAgent, subagentCalls: [streamedCall] }],
  })

  await screen.getByRole('button', { name: /Research agent/i }).click()
  await screen.getByRole('button', { name: /Subagent calls\s*1/i }).click()
  const running = screen.getByRole('button', { name: /Schedule analyst.*Running/i })
  await running.click()
  await expect.element(running).toHaveAttribute('aria-expanded', 'true')
  await expect.element(screen.getByRole('code')).toMatchTextContent(/Find\s+the\s+current\s+stock/)
  const publishedRun = fake.console.apps.byAppId.workflowAppLogs.byWorkflowRunId
  expect(publishedRun.agentCallNodeExecutions.get).not.toHaveBeenCalled()
  expect(publishedRun.nodeExecutions.byNodeExecutionId.agentCalls.get).not.toHaveBeenCalled()
  expect(draftCalls).not.toHaveBeenCalled()

  const streamedResult: ConsoleCallLogDetail = {
    ...streamedCall,
    status: 'succeeded',
    status_details: retainedPreviewCall.status_details,
    reply_state: 'received',
    output: retainedPreviewCall.output,
  }
  await screen.rerender(
    <TracingPanel {...preview} list={[{ ...draftAgent, subagentCalls: [streamedResult] }]} />,
  )
  await expect
    .element(screen.getByRole('button', { name: /Schedule analyst.*Success/i }))
    .toHaveAttribute('aria-expanded', 'true')
  await expect
    .element(screen.getByRole('code').nth(1))
    .toMatchTextContent(/Stock\s+confirmed:\s+120\s+units/)
  expect(draftCalls).not.toHaveBeenCalled()

  await screen.rerender(
    <TracingPanel
      {...preview}
      list={[
        {
          ...draftAgent,
          status: NodeRunningStatus.Succeeded,
          subagentCalls: [streamedResult],
        },
      ]}
    />,
  )
  await expect
    .element(screen.getByRole('link', { name: 'Open agent logs' }))
    .toHaveAttribute(
      'href',
      `/agents/${analyst.id}/logs?conversation_id=${successfulCall.target_execution!.conversation_id}&message_id=${successfulCall.target_execution!.message_id}`,
    )
  const draftParams = {
    app_id: TEST_APP_ID,
    node_id: draftAgent.node_id,
    node_execution_id: draftAgent.id,
  }
  expect(draftCalls).toHaveBeenCalledWith({
    params: draftParams,
    query: expect.objectContaining({ historical: false, limit: 100 }),
  })
  expect(draftCalls).toHaveBeenCalledWith({
    params: draftParams,
    query: expect.objectContaining({ call_id: streamedResult.call_id }),
  })
  await screen.getByRole('button', { name: 'stock.csv', exact: true }).click()
  await expectDownload('stock.csv', 'Stock,120')
  expect(draft.byCallId.files.byFileId.get).toHaveBeenCalledExactlyOnceWith({
    params: { ...draftParams, call_id: streamedResult.call_id, file_id: draftFileId },
  })
})

it('opens only the matching Chatflow preview execution without querying published or Workflow draft logs', async () => {
  const previewCall = {
    ...successfulCall,
    target_execution: undefined,
    status: 'stopped' as const,
    status_details: {
      lifecycle_status: 'stopped' as const,
      stop_confirmed_at: '2026-12-14T02:00:02Z',
    },
    status_message: 'Stopped because the parent run ended.',
  }
  const agent = createNodeTracing({
    id: nodeExecutionId,
    node_execution_id: graphAttemptId,
    node_id: 'agent-node',
    title: 'Research agent',
    node_type: BlockEnum.Agent,
    status: NodeRunningStatus.Stopped,
  })
  const screen = await renderTracing({
    previewTracing: [
      createNodeTracing({ ...agent, id: graphAttemptId, subagentCalls: [previewCall] }),
    ],
    list: [
      {
        ...agent,
        title: 'Earlier execution',
        id: otherExecutionId,
        node_execution_id: otherExecutionId,
      },
      agent,
    ],
  })
  await screen.getByRole('button', { name: /Earlier execution/i }).click()
  await expect
    .element(screen.getByRole('button', { name: /Subagent calls/i }))
    .not.toBeInTheDocument()
  await screen.getByRole('button', { name: /Research agent/i }).click()
  await screen.getByRole('button', { name: /Subagent calls\s*1/i }).click()
  await screen.getByRole('button', { name: /Schedule analyst.*Stopped/i }).click()
  await expect.element(screen.getByText(previewCall.status_message)).toBeVisible()
  await expect
    .element(screen.getByRole('code').first())
    .toMatchTextContent(/Check\s+the\s+available\s+supply/)
  expect(
    fake.console.apps.byAppId.workflowAppLogs.byWorkflowRunId.agentCallNodeExecutions.get,
  ).not.toHaveBeenCalled()
  expect(
    fake.console.apps.byAppId.workflows.draft.nodes.byNodeId.lastRun.byNodeExecutionId.agentCalls
      .get,
  ).not.toHaveBeenCalled()
})

it('allows a stopped draft with no live calls to recover from a failed call list', async () => {
  const draft =
    fake.console.apps.byAppId.workflows.draft.nodes.byNodeId.lastRun.byNodeExecutionId.agentCalls
  draft.get.mockImplementationOnce(() => {
    throw apiError({ status: 503, message: 'Unavailable' })
  })
  const agent = createNodeTracing({
    id: nodeExecutionId,
    node_type: BlockEnum.Agent,
    title: 'Stopped agent',
    status: NodeRunningStatus.Stopped,
  })
  const screen = await renderTracing({ workflowDraftAppId: TEST_APP_ID, list: [agent] })
  await screen.getByRole('button', { name: /Stopped agent/i }).click()
  const retry = screen.getByRole('button', { name: 'Retry' })
  const pending = hold(draft.get)
  await retry.click()
  await pending.arrived
  await expect.element(retry).toBeDisabled()
  await expect.element(retry).toHaveFocus()
  pending.reject(networkError())
  await expect.element(retry).toBeEnabled()
  await expect.element(retry).toHaveFocus()
  await retry.click()
  await expect.element(screen.getByRole('button', { name: /Subagent calls\s*1/i })).toBeVisible()
  await expect.element(retry).not.toBeInTheDocument()
})

it('keeps streamed calls readable if the completed draft cannot load its retained list', async () => {
  const draft =
    fake.console.apps.byAppId.workflows.draft.nodes.byNodeId.lastRun.byNodeExecutionId.agentCalls
  draft.get.mockImplementationOnce(() => {
    throw networkError()
  })
  const agent = createNodeTracing({
    id: nodeExecutionId,
    node_type: BlockEnum.Agent,
    title: 'Research agent',
    status: NodeRunningStatus.Succeeded,
    subagentCalls: [successfulCall],
  })
  const screen = await renderTracing({ workflowDraftAppId: TEST_APP_ID, list: [agent] })
  await screen.getByRole('button', { name: /Research agent/i }).click()
  await screen.getByRole('button', { name: /Subagent calls\s*1/i }).click()
  await screen.getByRole('button', { name: /Schedule analyst.*Success/i }).click()
  await expect.element(screen.getByRole('code').nth(1)).toMatchTextContent(/Stock\s+confirmed/)
  expect(draft.get).toHaveBeenCalledTimes(2)
})

it('uses the persisted draft execution for a stopped Agent with no binding metadata', async () => {
  const agent = createNodeTracing({
    id: nodeExecutionId,
    node_execution_id: graphAttemptId,
    node_id: 'agent-node',
    title: 'Stopped agent',
    node_type: BlockEnum.Agent,
    status: NodeRunningStatus.Stopped,
    process_data: null,
  })
  const screen = await renderTracing({ workflowDraftAppId: TEST_APP_ID, list: [agent] })
  await screen.getByRole('button', { name: /Stopped agent/i }).click()
  await screen.getByRole('button', { name: /Subagent calls\s*1/i }).click()
  await screen.getByRole('button', { name: /Schedule analyst.*Success/i }).click()
  const draft =
    fake.console.apps.byAppId.workflows.draft.nodes.byNodeId.lastRun.byNodeExecutionId.agentCalls
  expect(draft.get).toHaveBeenCalledWith({
    params: { app_id: TEST_APP_ID, node_id: agent.node_id, node_execution_id: nodeExecutionId },
    query: expect.objectContaining({ historical: false }),
  })
  await expect.element(screen.getByRole('code').nth(1)).toMatchTextContent(/Stock\s+confirmed/)
})

it('keeps a confirmed draft stop when expanding a call returns older detail', async () => {
  const pending: ConsoleCallLogDetail = {
    ...retainedPreviewCall,
    status: 'stopped',
    status_details: { lifecycle_status: 'stopped', stop_confirmed_at: null },
  }
  const draft =
    fake.console.apps.byAppId.workflows.draft.nodes.byNodeId.lastRun.byNodeExecutionId.agentCalls
  draft.get
    .mockImplementationOnce(() => ({ page: { items: [pending] } }))
    .mockImplementationOnce(() => ({ detail: pending }))
  const agent = createNodeTracing({
    id: nodeExecutionId,
    node_id: 'agent-node',
    node_type: BlockEnum.Agent,
    title: 'Research agent',
    status: NodeRunningStatus.Stopped,
  })
  const screen = await renderTracing({ workflowDraftAppId: TEST_APP_ID, list: [agent] })
  await screen.getByRole('button', { name: /Research agent/i }).click()
  await screen.getByRole('button', { name: /Subagent calls\s*1/i }).click()
  await expect
    .element(screen.getByRole('button', { name: /Schedule analyst.*Stop unconfirmed/i }))
    .toBeVisible()

  const confirmed = {
    call_id: pending.call_id,
    node_id: agent.node_id,
    node_execution_id: agent.id,
    graph_node_execution_id: graphAttemptId,
    status: 'stopped' as const,
    stop_requested_at: '2026-12-14T02:00:01Z',
    stop_confirmed_at: '2026-12-14T02:00:04Z',
    terminal_at: '2026-12-14T02:00:04Z',
  }
  updateDraftCallCache(
    screen.queryClient,
    TEST_APP_ID,
    agent,
    new Map([[normalizeId(pending.call_id), confirmed]]),
  )
  const row = screen.getByRole('button', { name: /Schedule analyst.*Stopped/i })
  await expect.element(row).toBeVisible()

  await screen.rerender(
    <TracingPanel
      workflowDraftAppId={TEST_APP_ID}
      list={[
        {
          ...agent,
          previewCallStatuses: { [normalizeId(pending.call_id)]: confirmed },
        },
      ]}
    />,
  )
  await row.click()
  await expect.element(screen.getByRole('code').nth(1)).toMatchTextContent(/Stock\s+confirmed/)
  await expect.element(row).toHaveAttribute('aria-expanded', 'true')
})
